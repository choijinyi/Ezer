#!/usr/bin/env python3
"""test_vibe_waiver.py — 만료형 예외(waiver) 원장의 결정론 보장 핀.

이 도구의 값은 "게이트를 조용히 끄는 대신 예외를 기록으로 만들고, 그 예외가 스스로 끝난다"는
것이다. 그래서 잰다:
  1) 발급 → check 통과, 그리고 발급 조건(만료일·승인자·위험도·빈 사유) 위반은 전부 거부
  2) 기간 상한 — 상한을 넘는 만료일 거부, 상한은 env 로 바꿀 수 있고 레코드에 남는다
  3) 만료된 waiver 는 통과하지 못한다(저장된 상태가 아니라 오늘 날짜로 다시 계산)
  4) 철회 — 철회된 waiver 는 통과하지 못하고, 기존 줄은 그대로다
  5) 원장을 손대면 check 가 exit 3 — 만료일을 고쳐 예외를 살리는 길이 막힌다
  6) 동시 발급에도 번호가 겹치지 않고 사슬이 온전하다
  7) 규칙이 다르면 서로의 waiver 로 통과하지 못한다

만료 테스트는 과거 날짜 레코드를 공용 ledger 구현으로 직접 봉인해 만든다 — 도구에 '오늘'을
속이는 env 를 두지 않기 위해서다(그런 env 는 만료된 예외를 되살리는 뒷문이 된다).
"""
import datetime
import json
import os
import subprocess
import sys
import tempfile

BIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BIN, "EZERagent_waiver.py")
sys.path.insert(0, BIN)
import EZERagent_ledger as ledger  # noqa: E402

FAILED = []
TODAY = datetime.date.today()


def day(n):
    return (TODAY + datetime.timedelta(days=n)).isoformat()


def run(root, *args, env=None):
    e = dict(os.environ, EZERAGENT_ROOT=root)
    e.pop("EZERAGENT_WAIVER_MAX_DAYS", None)
    e.update(env or {})
    return subprocess.run([sys.executable, TOOL, *args], env=e, capture_output=True, text=True)


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def path(root):
    return os.path.join(root, "_round", "waiver", "ledger.jsonl")


def issue(root, rule="factcheck-manifest", expiry=None, approver="master", risk="low",
          reason="근거 파일이 아직 생성 전", remediation="내일까지 근거를 봉인한다", env=None):
    return run(root, "issue", "--rule", rule, "--reason", reason, "--approver", approver,
               "--expiry", expiry or day(7), "--remediation", remediation, "--risk", risk, env=env)


def seal_raw(root, payload):
    """도구를 거치지 않고 레코드를 봉인한다(과거 날짜 레코드를 만들기 위해)."""
    return ledger.append_sealed(path(root), lambda _e: (payload, {"waiver_id": payload["waiver_id"]}))


def t1_issue_and_rules(root):
    print("[1] 발급·check · 발급 조건")
    r = issue(root)
    check("발급 exit 0", r.returncode == 0, r.stderr)
    rec = json.loads(r.stdout)
    check("번호 형식", rec["waiver_id"] == f"WVR-{TODAY.strftime('%Y%m%d')}-001", rec["waiver_id"])
    r = run(root, "check", "--rule", "factcheck-manifest")
    check("check exit 0", r.returncode == 0, r.stderr)
    check("status valid", json.loads(r.stdout)["status"] == "valid", r.stdout)

    check("만료일 형식 오류 → 2", issue(root, expiry="내일").returncode == 2)
    check("없는 날짜 → 2", issue(root, expiry="2027-02-30").returncode == 2)
    check("과거 만료일 → 2", issue(root, expiry=day(-1)).returncode == 2)
    check("모르는 승인자 → 2", issue(root, approver="worker").returncode == 2)
    check("모르는 위험도 → 2", issue(root, risk="medium").returncode == 2)
    r = issue(root, risk="high", approver="master")
    check("고위험을 master 가 발급 → 2", r.returncode == 2, f"rc={r.returncode}")
    check("고위험을 owner 가 발급 → 0", issue(root, risk="high", approver="owner").returncode == 0)
    check("빈 사유 → 2", issue(root, reason="   ").returncode == 2)
    check("빈 해소 계획 → 2", issue(root, remediation="").returncode == 2)
    check("오늘 만료는 허용(당일 예외)", issue(root, rule="today-rule", expiry=day(0)).returncode == 0)


def t2_max_days(root):
    print("[2] 기간 상한")
    r = issue(root, expiry=day(31))
    check("31일 → 2(기본 상한 30)", r.returncode == 2, f"rc={r.returncode}")
    check("거부 문구가 길을 알려 준다", "다시 승인" in r.stderr, r.stderr)
    check("30일 → 0", issue(root, expiry=day(30)).returncode == 0)
    check("9999-12-31 → 2", issue(root, expiry="9999-12-31").returncode == 2)
    r = issue(root, rule="long", expiry=day(60), env={"EZERAGENT_WAIVER_MAX_DAYS": "90"})
    check("상한을 90 으로 올리면 60일 발급", r.returncode == 0, r.stderr)
    check("적용된 상한이 레코드에 남는다", json.loads(r.stdout)["max_days"] == 90, r.stdout)
    # 읽을 수 없는 상한 값은 기본 상한으로 떨어진다(상한이 사라지지 않는다).
    for bad in ("무제한", "0", "-5"):
        r = issue(root, rule="bad", expiry=day(31), env={"EZERAGENT_WAIVER_MAX_DAYS": bad})
        check(f"상한 {bad!r} → 기본 상한 적용(2)", r.returncode == 2, f"rc={r.returncode}")


def t3_expiry_recomputed(root):
    print("[3] 만료 — 오늘 날짜로 다시 계산")
    seal_raw(root, {"type": "issue", "waiver_id": "WVR-20260101-001", "target_rule": "old-rule",
                    "reason": "r", "approver": "master", "risk": "low",
                    "issued": day(-20), "expiry": day(-1), "max_days": 30, "remediation": "m"})
    r = run(root, "check", "--rule", "old-rule")
    check("어제 만료 → exit 1", r.returncode == 1, f"rc={r.returncode}")
    out = json.loads(r.stderr)
    check("expired_count 1", out["expired_count"] == 1, r.stderr)
    check("연장 금지 안내", "조용한 연장 금지" in out["note"], r.stderr)
    # 만료된 것과 유효한 것이 섞여 있으면 유효한 쪽으로 통과한다.
    issue(root, rule="old-rule")
    check("새로 발급하면 다시 통과", run(root, "check", "--rule", "old-rule").returncode == 0)
    # 읽을 수 없는 만료일은 만료로 친다(fail-closed).
    seal_raw(root, {"type": "issue", "waiver_id": "WVR-20260101-002", "target_rule": "weird",
                    "reason": "r", "approver": "master", "risk": "low",
                    "issued": day(-1), "expiry": "언젠가", "remediation": "m"})
    check("읽을 수 없는 만료일 → exit 1", run(root, "check", "--rule", "weird").returncode == 1)
    rows = json.loads(run(root, "list").stdout)
    states = {r_["waiver_id"]: r_["_state"] for r_ in rows}
    check("list 가 상태를 주석한다", states.get("WVR-20260101-001") == "expired", str(states))


def t4_revoke(root):
    print("[4] 철회")
    wid = json.loads(issue(root).stdout)["waiver_id"]
    check("철회 전 통과", run(root, "check", "--rule", "factcheck-manifest").returncode == 0)
    before = ledger.read_raw(path(root))
    r = run(root, "revoke", "--id", wid, "--reason", "근거 봉인 완료 — 예외 불필요")
    check("철회 exit 0", r.returncode == 0, r.stderr)
    after = ledger.read_raw(path(root))
    check("기존 줄은 그대로(한 줄만 늘었다)", after[: len(before)] == before and len(after) == len(before) + 1)
    r = run(root, "check", "--rule", "factcheck-manifest")
    check("철회 뒤 exit 1", r.returncode == 1, f"rc={r.returncode}")
    check("revoked_count 1", json.loads(r.stderr)["revoked_count"] == 1, r.stderr)
    check("두 번 철회 → 2", run(root, "revoke", "--id", wid, "--reason", "x").returncode == 2)
    check("없는 id 철회 → 1", run(root, "revoke", "--id", "WVR-00000000-999", "--reason", "x").returncode == 1)
    check("빈 사유 철회 → 2", run(root, "revoke", "--id", wid, "--reason", " ").returncode == 2)


def t5_tamper(root):
    print("[5] 원장을 손대면 어떤 waiver 도 믿지 않는다")
    seal_raw(root, {"type": "issue", "waiver_id": "WVR-20260101-001", "target_rule": "r1",
                    "reason": "r", "approver": "master", "risk": "low",
                    "issued": day(-20), "expiry": day(-1), "max_days": 30, "remediation": "m"})
    issue(root, rule="r2")
    check("만료된 r1 은 통과 못 함", run(root, "check", "--rule", "r1").returncode == 1)

    # 만료일을 미래로 고쳐 예외를 되살리려는 손편집.
    ls = ledger.read_raw(path(root))
    e = json.loads(ls[0])
    e["payload"]["expiry"] = day(20)
    ls[0] = json.dumps(e, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with open(path(root), "w", encoding="utf-8") as f:
        f.write("\n".join(ls) + "\n")
    r = run(root, "check", "--rule", "r1")
    check("고친 만료일 → exit 3", r.returncode == 3, f"rc={r.returncode} {r.stdout}")
    check("손대지 않은 r2 도 통과 못 함(fail-closed)", run(root, "check", "--rule", "r2").returncode == 3)
    check("list 도 exit 3", run(root, "list").returncode == 3)
    check("손댄 원장 위에 발급하지 않는다", issue(root, rule="r3").returncode == 3)
    check("손댄 원장 위에 철회하지 않는다",
          run(root, "revoke", "--id", "WVR-20260101-001", "--reason", "x").returncode == 3)


def t6_concurrent(root):
    print("[6] 동시 발급 — 번호가 겹치지 않는다")
    env = dict(os.environ, EZERAGENT_ROOT=root)
    env.pop("EZERAGENT_WAIVER_MAX_DAYS", None)
    procs = [
        subprocess.Popen(
            [sys.executable, TOOL, "issue", "--rule", f"c{i}", "--reason", "r", "--approver", "master",
             "--expiry", day(3), "--remediation", "m"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        for i in range(8)
    ]
    outs = [(p.wait(), p.stdout.read().decode(), p.stderr.read().decode()) for p in procs]
    check("8건 모두 발급", all(c == 0 for c, _, _ in outs), str([(c, e) for c, _, e in outs]))
    ids = [json.loads(o)["waiver_id"] for c, o, _ in outs if c == 0]
    check("번호 8개가 모두 다르다", len(set(ids)) == 8, str(sorted(ids)))
    ok, info = ledger.verify_full(path(root))
    check("사슬 온전", ok, str(info))


def t7_rule_isolation(root):
    print("[7] 규칙별 격리")
    issue(root, rule="rule-a")
    check("rule-a 통과", run(root, "check", "--rule", "rule-a").returncode == 0)
    r = run(root, "check", "--rule", "rule-b")
    check("rule-b 는 exit 1", r.returncode == 1, f"rc={r.returncode}")
    check("status none", json.loads(r.stderr)["status"] == "none", r.stderr)
    check("빈 원장 check → 1", run(os.path.join(root, "empty"), "check", "--rule", "x").returncode == 1)


def t8_honest_limit(root):
    print("[8] 정직한 한계 — 해시까지 다시 계산한 위조는 못 잡는다")
    seal_raw(root, {"type": "issue", "waiver_id": "WVR-20260101-001", "target_rule": "r1",
                    "reason": "r", "approver": "master", "risk": "low",
                    "issued": day(-20), "expiry": day(-1), "max_days": 30, "remediation": "m"})
    check("만료 상태에서 exit 1", run(root, "check", "--rule", "r1").returncode == 1)
    # 마지막 줄의 만료일을 고치고 payload 해시까지 다시 계산한다(열쇠가 없으니 누구나 할 수 있다).
    ls = ledger.read_raw(path(root))
    e = json.loads(ls[-1])
    e["payload"]["expiry"] = day(20)
    e["payload_sha256"] = ledger.canon_hash(e["payload"])
    ls[-1] = json.dumps(e, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with open(path(root), "w", encoding="utf-8") as f:
        f.write("\n".join(ls) + "\n")
    r = run(root, "check", "--rule", "r1")
    check("해시까지 맞춘 위조는 통과한다(한계 — 인증이 아니라 사고 방지 층)", r.returncode == 0,
          f"rc={r.returncode} — 이 줄이 실패하면 도구가 강해진 것이니 문서의 한계 문단을 고쳐라")


def main():
    for fn in (t1_issue_and_rules, t2_max_days, t3_expiry_recomputed, t4_revoke, t5_tamper,
               t6_concurrent, t7_rule_isolation, t8_honest_limit):
        with tempfile.TemporaryDirectory() as root:
            fn(root)
    if FAILED:
        print(f"\nFAILED {len(FAILED)}건: {', '.join(FAILED)}")
        return 1
    print("\n전건 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
