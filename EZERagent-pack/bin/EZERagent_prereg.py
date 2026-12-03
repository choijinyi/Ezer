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
import hashlib
import json
import os
import sys
import time

ROOT = os.environ.get("EZERAGENT_ROOT") or os.getcwd()  # 개인경로 하드코딩 금지(pack scan gate)
LEDGER_DIR = os.path.join(ROOT, "_round", "prereg")
LEDGER_PATH = os.path.join(LEDGER_DIR, "ledger.jsonl")
LOCK_PATH = LEDGER_PATH + ".lock"

EXIT_OK, EXIT_VERIFY_FAIL, EXIT_USAGE, EXIT_NOTFOUND, EXIT_FROZEN = 0, 1, 2, 3, 9

try:  # unix
    import fcntl

    def _lock(f):
        fcntl.flock(f, fcntl.LOCK_EX)

    def _unlock(f):
        fcntl.flock(f, fcntl.LOCK_UN)

except ImportError:  # Windows — msvcrt 바이트락(파일 닫힘 시 해제되므로 _unlock 은 no-op 안전)
    import msvcrt

    def _lock(f):
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        except OSError:
            pass

    def _unlock(f):
        pass


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _canon_hash(obj):
    """payload 의 정규화 JSON(sort_keys·UTF-8) SHA-256 — 키 순서·공백과 무관한 결정론 해시."""
    canon = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _line_sha(line):
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def _read_raw():
    """원장의 raw 줄 목록(빈 줄 제외·개행 제거). seal 의 prev_sha256 계산과 **같은 바이트
    기준**으로 읽어야 사슬 해시 재계산이 일치한다."""
    out = []
    try:
        with open(LEDGER_PATH, encoding="utf-8") as f:
            for raw in f:
                ln = raw.rstrip("\n")
                if ln:
                    out.append(ln)
    except FileNotFoundError:
        pass
    return out


def _entries():
    """파싱된 봉인 entry 목록. 깨진 줄은 여기서 예외를 올린다 — 조용히 건너뛰면 변조가 숨는다."""
    return [json.loads(ln) for ln in _read_raw()]


def _find(record_id):
    for e in _entries():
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

    os.makedirs(LEDGER_DIR, exist_ok=True)
    # ★'이미 봉인됐나' 확인부터 '덧붙이기'까지가 한 임계영역이어야 한다. 밖에서 확인하면 두
    #   좌석이 같은 record_id 를 동시에 봉인하거나, 같은 prev 를 보고 써서 사슬이 끊긴다.
    with open(LOCK_PATH, "w", encoding="utf-8") as lf:
        _lock(lf)
        try:
            if _find(rid):
                print(
                    f"동결(9): record_id {rid} 은 이미 봉인됐다 — 재봉인 거부(사후 변경 금지). "
                    "기준을 바꿔야 하면 새 record_id 로 올리고 이전 것을 남겨 둔다",
                    file=sys.stderr,
                )
                return EXIT_FROZEN
            raw = _read_raw()
            prev_sha = _line_sha(raw[-1]) if raw else None
            entry = {
                "record_id": rid,
                "sealed_at": _now(),
                "payload_sha256": _canon_hash(rec),
                "prev_sha256": prev_sha,
                "payload": rec,
            }
            line = json.dumps(entry, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            with open(LEDGER_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
        finally:
            _unlock(lf)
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
    recomputed = _canon_hash(entry.get("payload"))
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
    raw = _read_raw()
    if not raw:
        print(json.dumps({"verify_chain": "empty", "count": 0, "ok": True}, ensure_ascii=False))
        return EXIT_OK
    prev_line_sha = None
    for i, ln in enumerate(raw):
        try:
            entry = json.loads(ln)
        except json.JSONDecodeError as e:
            print(f"사슬 끊김(1): {i}번째 줄 판독 실패 — {e}", file=sys.stderr)
            return EXIT_VERIFY_FAIL
        declared = entry.get("prev_sha256")
        if declared != prev_line_sha:
            print(
                json.dumps(
                    {
                        "verify_chain": "broken",
                        "break_index": i,
                        "record_id": entry.get("record_id", "?"),
                        "declared_prev": declared,
                        "actual_prev": prev_line_sha,
                        "hint": "중간 삭제·삽입·변조 지점",
                    },
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
            return EXIT_VERIFY_FAIL
        prev_line_sha = _line_sha(ln)
    print(json.dumps({"verify_chain": "ok", "count": len(raw)}, ensure_ascii=False))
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
