#!/usr/bin/env python3
"""EZERagent_ledger.py — 봉인 사슬 원장의 공용 구현(라이브러리 · 직접 실행 대상 아님).

사전등록(EZERagent_prereg.py)과 waiver(EZERagent_waiver.py)가 같은 것을 필요로 한다:
append-only JSONL 에 한 줄씩 덧붙이되, 줄마다 payload 해시와 직전 줄 해시를 담아 나중에 손댄
흔적이 드러나게 하는 것. 두 도구가 이 규칙을 따로 들고 있으면 한쪽만 고쳐져 갈라진다 —
그래서 여기 한 곳에 둔다.

보장하는 것:
  · append — 기존 줄을 재작성하지 않는다. 한 줄 = `{..., payload, payload_sha256, prev_sha256}`.
  · 동시 쓰기 — '직전 줄 읽기 → 덧붙이기'를 파일 락 아래 한 임계영역으로 묶는다. 락이 없으면
    두 좌석이 같은 prev 를 보고 써서 사슬이 끊긴다(실측: 동시 8건에서 index 3 이 끊겼다).
    락 안에서 돌릴 판단(중복 거부·번호 발급)은 `decide` 콜백으로 받는다 — 판단과 쓰기 사이에
    틈이 있으면 같은 번호가 두 번 나간다.
  · 사슬 검증 — 줄 삭제·삽입·순서 변경을 잡는다. ★줄 하나만 따로 검증해서는 삭제를 못 잡는다
    (남은 줄은 각각 자기 payload 해시와 여전히 맞는다).
  · 전체 검증 — 사슬에 더해 줄마다 payload 해시까지 다시 계산한다.

★정직한 한계: 열쇠 없는 해시 사슬이다. 실수·무심한 손편집·부분 삭제는 드러나지만, 해시를 전부
  다시 계산해 원장을 통째로 새로 쓰는 고의 위조는 막지 못한다(같은 UID 면 누구나 계산할 수 있다).
  감사 가능성과 사고 방지를 위한 층이지 인증이 아니다.
"""
import hashlib
import json
import os
import time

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


class Refused(Exception):
    """`decide` 콜백이 쓰기를 거부할 때 올린다. `code` 는 호출 도구의 exit code 다."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def canon_hash(obj):
    """정규화 JSON(sort_keys·UTF-8) SHA-256 — 키 순서·공백과 무관한 결정론 해시."""
    canon = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def line_sha(line):
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def read_raw(path):
    """raw 줄 목록(빈 줄 제외·개행 제거). 쓰기와 **같은 바이트 기준**으로 읽어야 사슬이 맞는다."""
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                ln = raw.rstrip("\n")
                if ln:
                    out.append(ln)
    except FileNotFoundError:
        pass
    return out


def read_entries(path):
    """파싱된 entry 목록. 깨진 줄은 예외를 올린다 — 조용히 건너뛰면 변조가 숨는다."""
    return [json.loads(ln) for ln in read_raw(path)]


def append_sealed(path, decide):
    """락 아래에서 `decide(entries)` 를 불러 (payload, extra) 를 받아 한 줄을 덧붙인다.

    decide 는 지금까지의 entry 목록을 보고 쓸 내용을 정한다. 거부하려면 Refused 를 올린다.
    extra 는 줄의 최상위에 함께 실을 필드(dict)다 — 조회용 색인 키 따위.
    덧붙인 entry(dict)를 돌려준다."""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path + ".lock", "w", encoding="utf-8") as lf:
        _lock(lf)
        try:
            raw = read_raw(path)
            payload, extra = decide([json.loads(ln) for ln in raw])
            entry = dict(extra or {})
            entry.update(
                {
                    "sealed_at": now_iso(),
                    "payload_sha256": canon_hash(payload),
                    "prev_sha256": line_sha(raw[-1]) if raw else None,
                    "payload": payload,
                }
            )
            line = json.dumps(entry, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
            return entry
        finally:
            _unlock(lf)


def verify_chain(path):
    """사슬 검증. (ok, info) — ok 가 False 면 info 에 끊긴 지점이 담긴다."""
    raw = read_raw(path)
    prev = None
    for i, ln in enumerate(raw):
        try:
            entry = json.loads(ln)
        except json.JSONDecodeError as e:
            return False, {"break_index": i, "why": f"판독 실패 — {e}"}
        if not isinstance(entry, dict):
            return False, {"break_index": i, "why": "줄이 JSON 객체가 아니다"}
        declared = entry.get("prev_sha256")
        if declared != prev:
            return False, {
                "break_index": i,
                "why": "중간 삭제·삽입·변조 지점",
                "declared_prev": declared,
                "actual_prev": prev,
            }
        prev = line_sha(ln)
    return True, {"count": len(raw)}


def verify_full(path):
    """사슬 + 줄마다 payload 해시 재계산. (ok, info)."""
    ok, info = verify_chain(path)
    if not ok:
        return ok, info
    for i, ln in enumerate(read_raw(path)):
        entry = json.loads(ln)
        if canon_hash(entry.get("payload")) != entry.get("payload_sha256"):
            return False, {"break_index": i, "why": "payload 가 봉인 해시와 다르다(내용 변조)"}
    return True, info
