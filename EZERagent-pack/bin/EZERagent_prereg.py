#!/usr/bin/env python3
"""EZERagent_prereg.py — 사전등록(pre-registration) 원장.

무엇을 위한 도구인가:
  CLAUDE.md 품질 게이트의 "환각0 · 실측 검증"은 **성공 기준을 일 끝난 뒤에 쓰면** 지킬 수 없다.
  무엇을 어떻게 검증하면 통과인지를 **일 시작 전에** 적어 봉인해 두면, 뒤에 와서 기준을 고치는
  길이 막힌다. 이 도구는 그 봉인을 결정론으로 집행한다 — 자연어 약속이 아니라 해시다.

보장하는 것:
  · append-only — seal 은 한 줄을 덧붙일 뿐 기존 줄을 재작성하지 않는다(감사 가능).
  · 동결(freeze) — 이미 봉인된 record_id 를 다시 seal 하려는 시도는 거부한다(exit 9).
    "사후 변경 금지"의 집행이다. 기준을 바꿔야 하면 새 record_id 로 올리고 이전 것을 남겨 둔다.
  · 봉인 무결성 — 줄마다 payload 의 정규화 JSON SHA-256 을 함께 저장한다. verify 가 저장된
    payload 로 해시를 다시 계산해 대조하므로, 줄을 손으로 고치면 불일치(exit 1).
  · 사슬 — 줄마다 직전 줄의 SHA-256(prev_sha256)을 담는다. verify-chain 이 전수 순회해 중간
    줄의 삭제·삽입·변조를 잡는다. ★per-record verify 로는 삭제를 잡을 수 없다 — 남은 줄은 각각
    자기 payload 해시와 여전히 맞기 때문이다. 삭제 탐지는 이 줄-간 사슬만이 한다.
  · 동시 봉인 — seal 은 파일 락 아래에서 '직전 줄 읽기 → 덧붙이기'를 한 임계영역으로 묶는다.
    락이 없으면 두 좌석이 같은 순간에 봉인할 때 둘 다 같은 prev 를 보고 써서 사슬이 끊긴다
    (에제르는 여러 좌석이 동시에 도는 구조라 이 경합이 가정이 아니라 일상이다).

저장: $EZERAGENT_ROOT/_round/prereg/ledger.jsonl (JSONL · 한 줄 = 봉인 record 1건)
      EZERAGENT_ROOT 미설정이면 현재 작업 폴더를 루트로 본다(워크스페이스 루트에서 호출).

exit: 0 ok · 1 verify 불일치(변조) · 2 사용법·입력 오류 · 3 없음 · 9 동결(재봉인 거부)
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import EZERagent_ledger as ledger  # noqa: E402 — 봉인 사슬의 공용 구현(waiver 와 같은 규칙을 쓴다)

ROOT = os.environ.get("EZERAGENT_ROOT") or os.getcwd()  # 개인경로 하드코딩 금지(pack scan gate)
LEDGER_PATH = os.path.join(ROOT, "_round", "prereg", "ledger.jsonl")

EXIT_OK, EXIT_VERIFY_FAIL, EXIT_USAGE, EXIT_NOTFOUND, EXIT_FROZEN = 0, 1, 2, 3, 9


def _find(record_id):
    for e in ledger.read_entries(LEDGER_PATH):
        if e.get("record_id") == record_id:
            return e
    return None


def cmd_seal(a):
    try:
        with open(a.record, encoding="utf-8") as f:
            rec = json.load(f)
    except FileNotFoundError:
        print(f"없음: {a.record}", file=sys.stderr)
        return EXIT_NOTFOUND
    except json.JSONDecodeError as e:
        print(f"오류: record JSON 판독 실패: {e}", file=sys.stderr)
        return EXIT_USAGE
    if not isinstance(rec, dict):
        print("오류: record 는 JSON 객체여야 한다", file=sys.stderr)
        return EXIT_USAGE
    rid = rec.get("record_id")
    if not rid or not isinstance(rid, str):
        print("오류: record 에 문자열 record_id 필드가 필요하다", file=sys.stderr)
        return EXIT_USAGE

    # ★'이미 봉인됐나' 확인은 락 안에서 한다(ledger.append_sealed 의 decide). 밖에서 확인하면 두
    #   좌석이 같은 record_id 를 동시에 봉인한다.
    def decide(entries):
        if any(e.get("record_id") == rid for e in entries):
            raise ledger.Refused(
                EXIT_FROZEN,
                f"동결(9): record_id {rid} 은 이미 봉인됐다 — 재봉인 거부(사후 변경 금지). "
                "기준을 바꿔야 하면 새 record_id 로 올리고 이전 것을 남겨 둔다",
            )
        return rec, {"record_id": rid}

    try:
        entry = ledger.append_sealed(LEDGER_PATH, decide)
    except ledger.Refused as r:
        print(str(r), file=sys.stderr)
        return r.code
    print(
        json.dumps(
            {"seal": "ok", "record_id": rid, "payload_sha256": entry["payload_sha256"]},
            ensure_ascii=False,
        )
    )
    return EXIT_OK


def cmd_verify(a):
    try:
        entry = _find(a.record_id)
    except json.JSONDecodeError as e:
        print(f"변조(1): 원장에 판독 불가한 줄이 있다 — {e}", file=sys.stderr)
        return EXIT_VERIFY_FAIL
    if entry is None:
        print(f"없음: {a.record_id} — 원장에 봉인 기록이 없다", file=sys.stderr)
        return EXIT_NOTFOUND
    recomputed = ledger.canon_hash(entry.get("payload"))
    sealed = entry.get("payload_sha256")
    ok = recomputed == sealed
    print(
        json.dumps(
            {
                "verify": a.record_id,
                "match": ok,
                "sealed_sha256": sealed,
                "recomputed_sha256": recomputed,
            },
            ensure_ascii=False,
        )
    )
    return EXIT_OK if ok else EXIT_VERIFY_FAIL


def cmd_verify_chain(_a):
    """사슬 무결성 전수 검증 — 줄마다 prev_sha256 이 직전 줄의 실제 raw SHA-256 과 맞는지 본다.
    중간 줄 삭제·삽입·변조가 있으면 그 지점에서 끊겨 exit 1."""
    ok, info = ledger.verify_chain(LEDGER_PATH)
    if not ok:
        print(
            json.dumps({"verify_chain": "broken", **info}, ensure_ascii=False),
            file=sys.stderr,
        )
        return EXIT_VERIFY_FAIL
    if info["count"] == 0:
        print(json.dumps({"verify_chain": "empty", "count": 0, "ok": True}, ensure_ascii=False))
        return EXIT_OK
    print(json.dumps({"verify_chain": "ok", "count": info["count"]}, ensure_ascii=False))
    return EXIT_OK


def cmd_show(a):
    try:
        entry = _find(a.record_id)
    except json.JSONDecodeError as e:
        print(f"변조(1): 원장에 판독 불가한 줄이 있다 — {e}", file=sys.stderr)
        return EXIT_VERIFY_FAIL
    if entry is None:
        print(f"없음: {a.record_id}", file=sys.stderr)
        return EXIT_NOTFOUND
    print(json.dumps(entry, ensure_ascii=False, indent=1))
    return EXIT_OK


def main(argv=None):
    p = argparse.ArgumentParser(
        description="사전등록 원장 — 성공 기준을 일 시작 전에 봉인한다(append-only·SHA-256·동결)"
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("seal", help="record.json 을 원장에 봉인 추가(재봉인 거부)")
    c.add_argument("record", help="봉인할 record JSON 경로(record_id 필드 필수)")
    c.set_defaults(fn=cmd_seal)

    c = sub.add_parser("verify", help="봉인 해시 재계산 대조(exit 0 일치 / 1 불일치)")
    c.add_argument("record_id")
    c.set_defaults(fn=cmd_verify)

    c = sub.add_parser("verify-chain", help="사슬 전수 검증(중간 삭제·삽입 탐지)")
    c.set_defaults(fn=cmd_verify_chain)

    c = sub.add_parser("show", help="봉인 entry 출력")
    c.add_argument("record_id")
    c.set_defaults(fn=cmd_show)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
