#!/usr/bin/env python3
"""EZERagent_waiver.py — 만료형 예외(waiver) 원장.

무엇을 위한 도구인가:
  게이트에 걸렸을 때 가장 쉬운 길은 게이트를 조용히 끄는 것이다. 그러면 "왜 껐는지·누가
  허락했는지·언제 되돌릴지"가 어디에도 남지 않고, 임시 조치가 영구 상태가 된다.
  waiver 는 그 예외를 **기록으로** 만든다 — 대상 규칙·사유·승인자·만료일·해소 계획을 적어야
  발급되고, 만료일이 지나면 스스로 무효가 된다. 게이트는 이 도구의 check 로 "지금 유효한
  예외가 있는가"만 묻는다.

보장하는 것:
  · 만료일 필수 — 만료일 없는 예외는 발급되지 않는다. 발급 즉시 만료되는 날짜도 거부한다.
  · 기간 상한 — 발급일로부터 MAX_DAYS(기본 30일)를 넘는 만료일은 거부한다. 상한이 없으면
    "만료일 9999-12-31" 한 줄로 만료형이라는 말이 무의미해진다. 상한은
    EZERAGENT_WAIVER_MAX_DAYS 로 바꿀 수 있고, 적용된 상한은 레코드에 함께 남는다(감사 시
    상한을 늘려 발급했는지 보인다).
  · 연장 없음 — 만료 판정은 저장된 상태가 아니라 **매번 오늘 날짜로 다시 계산**한다. 조용한
    연장이 구조적으로 불가능하다. 더 필요하면 새 waiver 를 다시 승인받아 발급한다.
  · 고위험은 오너만 — --risk high 는 --approver owner 가 아니면 발급 거부.
  · 철회(revoke) — 잘못 발급했거나 해소가 끝났으면 철회 레코드를 덧붙인다. 기존 줄은 고치지
    않는다. 철회된 waiver 는 check 를 통과하지 못한다.
  · 봉인 사슬 — 사전등록 원장과 같은 구현(EZERagent_ledger.py)을 쓴다. check 는 먼저 원장
    전체를 검증하고, 어긋나면 어떤 waiver 도 유효로 치지 않는다(exit 3 · fail-closed).

★정직한 한계: 승인자는 **기록 필드**다. `--approver owner` 라고 적는 것을 이 도구가 인증하지는
  못한다(같은 UID 의 프로세스면 누구나 적을 수 있다). 이 도구가 만드는 것은 "누가 승인했다고
  기록됐는가"의 감사 흔적이고, 거짓 기록은 원장에 남아 나중에 드러난다. 오너의 실제 승인이
  필요한 일은 승인 피드(`EZERagent feed push`)로 받고, 그 request_id 를 --reason 에 적어 둔다.

저장: $EZERAGENT_ROOT/_round/waiver/ledger.jsonl

exit: 0 ok(check: 유효 waiver 있음) · 1 유효 waiver 없음·만료·철회됨 · 2 사용법·규칙 위반 ·
      3 원장 무결성 실패(어떤 waiver 도 신뢰하지 않는다)
"""
import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import EZERagent_ledger as ledger  # noqa: E402

ROOT = os.environ.get("EZERAGENT_ROOT") or os.getcwd()  # 개인경로 하드코딩 금지(pack scan gate)
LEDGER_PATH = os.path.join(ROOT, "_round", "waiver", "ledger.jsonl")

EXIT_OK, EXIT_NONE, EXIT_USAGE, EXIT_LEDGER = 0, 1, 2, 3

APPROVERS = ("master", "owner")
RISKS = ("low", "high")
DEFAULT_MAX_DAYS = 30
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _today():
    return datetime.date.today()


def _parse_date(s):
    if not isinstance(s, str) or not _DATE_RE.match(s):
        return None
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        return None


def _max_days():
    raw = os.environ.get("EZERAGENT_WAIVER_MAX_DAYS")
    try:
        v = int(raw) if raw is not None else DEFAULT_MAX_DAYS
    except ValueError:
        v = DEFAULT_MAX_DAYS  # 읽을 수 없는 값은 기본 상한으로(상한이 사라지는 쪽으로 떨어지지 않는다)
    return v if v >= 1 else DEFAULT_MAX_DAYS


def _payloads(entries):
    return [e.get("payload") for e in entries if isinstance(e.get("payload"), dict)]


def state_of(rec, revoked_ids, today):
    """발급 레코드의 지금 상태 — 'valid' | 'expired' | 'revoked'. 만료는 오늘 날짜로 다시 계산한다."""
    if rec.get("waiver_id") in revoked_ids:
        return "revoked"
    ed = _parse_date(rec.get("expiry"))
    if ed is None or ed < today:
        return "expired"  # 읽을 수 없는 만료일도 만료로 친다(fail-closed)
    return "valid"


def _load_verified():
    """원장을 전체 검증한 뒤 payload 목록을 돌려준다. 어긋나면 (None, info)."""
    ok, info = ledger.verify_full(LEDGER_PATH)
    if not ok:
        return None, info
    return _payloads(ledger.read_entries(LEDGER_PATH)), info


def _ledger_broken(info):
    print(
        json.dumps(
            {
                "status": "ledger_broken",
                **info,
                "note": "원장이 봉인과 어긋난다 — 어떤 waiver 도 유효로 치지 않는다(fail-closed).",
            },
            ensure_ascii=False,
            indent=2,
        ),
        file=sys.stderr,
    )
    return EXIT_LEDGER


def cmd_issue(a):
    expiry = _parse_date(a.expiry)
    if expiry is None:
        print("오류: --expiry 는 YYYY-MM-DD 형식의 실제 날짜여야 한다(만료일 없는 예외 금지)", file=sys.stderr)
        return EXIT_USAGE
    if a.approver not in APPROVERS:
        print(f"오류: --approver 는 {APPROVERS} 중 하나여야 한다", file=sys.stderr)
        return EXIT_USAGE
    if a.risk not in RISKS:
        print(f"오류: --risk 는 {RISKS} 중 하나여야 한다", file=sys.stderr)
        return EXIT_USAGE
    if a.risk == "high" and a.approver != "owner":
        print("오류: 고위험(--risk high) 예외는 owner 승인만 유효하다 — master 발급 거부", file=sys.stderr)
        return EXIT_USAGE
    for name, val in (("--rule", a.rule), ("--reason", a.reason), ("--remediation", a.remediation)):
        if not val.strip():
            print(f"오류: {name} 가 비었다 — 무엇을·왜·어떻게 되돌릴지가 빠진 예외는 발급하지 않는다", file=sys.stderr)
            return EXIT_USAGE

    today = _today()
    if expiry < today:
        print(f"오류: 만료일({expiry})이 오늘({today}) 이전이다 — 발급 즉시 만료되는 예외 금지", file=sys.stderr)
        return EXIT_USAGE
    max_days = _max_days()
    if (expiry - today).days > max_days:
        print(
            f"오류: 만료일({expiry})이 상한({max_days}일)을 넘는다 — 예외는 짧게 내고, 더 필요하면 "
            "만료 뒤 다시 승인받아 발급한다(조용한 장기 예외 금지)",
            file=sys.stderr,
        )
        return EXIT_USAGE

    # 손댄 원장 위에 새 줄을 덧붙이지 않는다 — 덧붙이면 끊긴 자리가 뒤로 묻힌다.
    ok, info = ledger.verify_full(LEDGER_PATH)
    if not ok:
        return _ledger_broken(info)

    # 번호 발급은 락 안에서 한다 — 밖에서 세면 동시 발급 두 건이 같은 번호를 받는다.
    def decide(entries):
        prefix = f"WVR-{today.strftime('%Y%m%d')}-"
        n = 0
        for p in _payloads(entries):
            wid = p.get("waiver_id", "")
            if p.get("type") == "issue" and isinstance(wid, str) and wid.startswith(prefix):
                try:
                    n = max(n, int(wid[len(prefix):]))
                except ValueError:
                    pass
        rec = {
            "type": "issue",
            "waiver_id": f"{prefix}{n + 1:03d}",
            "target_rule": a.rule,
            "reason": a.reason,
            "approver": a.approver,
            "risk": a.risk,
            "issued": today.isoformat(),
            "expiry": expiry.isoformat(),
            "max_days": max_days,
            "remediation": a.remediation,
        }
        return rec, {"waiver_id": rec["waiver_id"]}

    try:
        entry = ledger.append_sealed(LEDGER_PATH, decide)
    except json.JSONDecodeError as e:
        return _ledger_broken({"why": f"판독 실패 — {e}"})
    print(json.dumps(entry["payload"], ensure_ascii=False, indent=2))
    return EXIT_OK


def cmd_revoke(a):
    if not a.reason.strip():
        print("오류: --reason 이 비었다 — 왜 거두는지 없이 철회하지 않는다", file=sys.stderr)
        return EXIT_USAGE
    ok, info = ledger.verify_full(LEDGER_PATH)
    if not ok:
        return _ledger_broken(info)

    def decide(entries):
        ps = _payloads(entries)
        if not any(p.get("type") == "issue" and p.get("waiver_id") == a.id for p in ps):
            raise ledger.Refused(EXIT_NONE, f"없음: waiver {a.id} 가 원장에 없다")
        if any(p.get("type") == "revoke" and p.get("waiver_id") == a.id for p in ps):
            raise ledger.Refused(EXIT_USAGE, f"오류: waiver {a.id} 는 이미 철회됐다")
        rec = {
            "type": "revoke",
            "waiver_id": a.id,
            "reason": a.reason,
            "revoked": _today().isoformat(),
        }
        return rec, {"waiver_id": a.id}

    try:
        entry = ledger.append_sealed(LEDGER_PATH, decide)
    except ledger.Refused as r:
        print(str(r), file=sys.stderr)
        return r.code
    except json.JSONDecodeError as e:
        return _ledger_broken({"why": f"판독 실패 — {e}"})
    print(json.dumps(entry["payload"], ensure_ascii=False, indent=2))
    return EXIT_OK


def cmd_check(a):
    """대상 규칙에 지금 유효한 waiver 가 있으면 exit 0. 없음·만료·철회는 exit 1.
    원장이 봉인과 어긋나면 exit 3 — 손댄 원장의 waiver 는 하나도 믿지 않는다."""
    ps, info = _load_verified()
    if ps is None:
        return _ledger_broken(info)
    today = _today()
    revoked = {p.get("waiver_id") for p in ps if p.get("type") == "revoke"}
    matches = [p for p in ps if p.get("type") == "issue" and p.get("target_rule") == a.rule]
    by_state = {"valid": [], "expired": [], "revoked": []}
    for p in matches:
        by_state[state_of(p, revoked, today)].append(p)
    if by_state["valid"]:
        best = max(by_state["valid"], key=lambda p: p.get("expiry", ""))
        print(
            json.dumps(
                {"status": "valid", "waiver": best, "count": len(by_state["valid"])},
                ensure_ascii=False,
                indent=2,
            )
        )
        return EXIT_OK
    if matches:
        print(
            json.dumps(
                {
                    "status": "no_valid_waiver",
                    "rule": a.rule,
                    "expired_count": len(by_state["expired"]),
                    "revoked_count": len(by_state["revoked"]),
                    "note": "만료·철회된 예외는 통과시키지 않는다 — 더 필요하면 다시 승인받아 새로 발급한다(조용한 연장 금지).",
                },
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        return EXIT_NONE
    print(json.dumps({"status": "none", "rule": a.rule}, ensure_ascii=False), file=sys.stderr)
    return EXIT_NONE


def cmd_list(a):
    ps, info = _load_verified()
    if ps is None:
        return _ledger_broken(info)
    today = _today()
    revoked = {p.get("waiver_id") for p in ps if p.get("type") == "revoke"}
    rows = []
    for p in ps:
        if p.get("type") != "issue":
            continue
        if a.rule and p.get("target_rule") != a.rule:
            continue
        row = dict(p)
        row["_state"] = state_of(p, revoked, today)
        rows.append(row)
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return EXIT_OK


def main(argv=None):
    p = argparse.ArgumentParser(
        description="만료형 예외(waiver) — 게이트를 조용히 끄는 대신 사유·승인자·만료를 기록한다"
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("issue", help="예외 발급(만료일·승인자·해소 계획 필수)")
    c.add_argument("--rule", required=True, help="대상 규칙(예: factcheck-manifest)")
    c.add_argument("--reason", required=True, help="사유")
    c.add_argument("--approver", required=True, help="승인자(master|owner) — 고위험은 owner 만")
    c.add_argument("--expiry", required=True, help=f"만료일 YYYY-MM-DD(발급일로부터 최대 {DEFAULT_MAX_DAYS}일 · 상한은 EZERAGENT_WAIVER_MAX_DAYS)")
    c.add_argument("--remediation", required=True, help="해소 계획 — 만료 전에 무엇을 고칠지")
    c.add_argument("--risk", default="low", help="위험도(low|high)")
    c.set_defaults(fn=cmd_issue)

    c = sub.add_parser("check", help="대상 규칙에 지금 유효한 예외가 있는가(없음·만료·철회=exit 1)")
    c.add_argument("--rule", required=True)
    c.set_defaults(fn=cmd_check)

    c = sub.add_parser("revoke", help="예외 철회(잘못 발급·해소 완료) — 철회 레코드를 덧붙인다")
    c.add_argument("--id", required=True, help="waiver_id (WVR-YYYYMMDD-NNN)")
    c.add_argument("--reason", required=True, help="철회 사유")
    c.set_defaults(fn=cmd_revoke)

    c = sub.add_parser("list", help="예외 목록(지금 상태 주석 포함)")
    c.add_argument("--rule", default=None)
    c.set_defaults(fn=cmd_list)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
