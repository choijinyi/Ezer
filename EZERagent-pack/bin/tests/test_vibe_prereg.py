#!/usr/bin/env python3
"""test_vibe_prereg.py — 사전등록 원장의 결정론 보장 핀.

이 도구의 값은 "일 끝난 뒤에 성공 기준을 고치는 길을 막는다"는 한 가지다. 그래서 다음을 잰다:
  1) seal → verify 왕복, 그리고 record_id 재봉인 거부(exit 9 · 동결)
  2) payload 를 손으로 고치면 verify 불일치(exit 1)
  3) 중간 줄 삭제를 per-record verify 는 못 잡고 verify-chain 만 잡는다(이 도구의 핵심 주장)
  4) 중간 줄 변조·삽입도 사슬이 잡는다
  5) 동시 봉인 다수에도 사슬이 끊기지 않는다(여러 좌석이 동시에 도는 구조 전제)
  6) 입력 오류·없는 record 의 exit code 구분(무안내 실패 금지)
실 데몬·네트워크 무접촉 — 임시 루트에서 파일만 다룬다.
"""
import json
import os
import subprocess
import sys
import tempfile

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "EZERagent_prereg.py")
FAILED = []


def run(root, *args):
    env = dict(os.environ, EZERAGENT_ROOT=root)
    return subprocess.run(
        [sys.executable, TOOL, *args], env=env, capture_output=True, text=True
    )


def ledger(root):
    return os.path.join(root, "_round", "prereg", "ledger.jsonl")


def lines(root):
    with open(ledger(root), encoding="utf-8") as f:
        return [ln for ln in (x.rstrip("\n") for x in f) if ln]


def write_lines(root, ls):
    with open(ledger(root), "w", encoding="utf-8") as f:
        for ln in ls:
            f.write(ln + "\n")


def record(root, rid, **extra):
    p = os.path.join(root, f"{rid}.json")
    body = {"record_id": rid, "성공기준": "테스트 3건 통과", **extra}
    with open(p, "w", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False)
    return p


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def t1_seal_verify_freeze(root):
    print("[1] seal → verify 왕복 · 재봉인 거부")
    r = run(root, "seal", record(root, "pre-1"))
    check("seal exit 0", r.returncode == 0, r.stderr)
    check("seal 이 해시를 보고한다", "payload_sha256" in r.stdout, r.stdout)

    r = run(root, "verify", "pre-1")
    check("verify exit 0", r.returncode == 0, r.stderr)
    check("match true", json.loads(r.stdout)["match"] is True, r.stdout)

    # 같은 id 로 내용을 바꿔 다시 봉인 시도 → 동결.
    r = run(root, "seal", record(root, "pre-1", 성공기준="아무거나 통과"))
    check("재봉인 exit 9", r.returncode == 9, f"rc={r.returncode} {r.stderr}")
    check("동결 사유에 다음 길이 적혀 있다", "새 record_id" in r.stderr, r.stderr)
    check("원장은 한 줄 그대로", len(lines(root)) == 1, str(len(lines(root))))


def t2_tamper_payload(root):
    print("[2] payload 변조 → verify 불일치")
    run(root, "seal", record(root, "pre-2"))
    ls = lines(root)
    e = json.loads(ls[-1])
    e["payload"]["성공기준"] = "통과 기준을 몰래 낮춘다"
    ls[-1] = json.dumps(e, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    write_lines(root, ls)
    r = run(root, "verify", "pre-2")
    check("verify exit 1", r.returncode == 1, f"rc={r.returncode} {r.stdout}")
    check("match false", json.loads(r.stdout)["match"] is False, r.stdout)


def t3_deletion_only_chain_catches(root):
    print("[3] 중간 줄 삭제 — per-record verify 는 못 잡고 사슬만 잡는다")
    for i in (1, 2, 3):
        run(root, "seal", record(root, f"del-{i}"))
    check("사슬 정상", run(root, "verify-chain").returncode == 0)
    ls = lines(root)
    del ls[1]  # 가운데 줄 삭제
    write_lines(root, ls)
    r = run(root, "verify", "del-3")
    check(
        "남은 줄의 per-record verify 는 여전히 통과한다(= 삭제를 못 잡는다)",
        r.returncode == 0,
        f"rc={r.returncode} {r.stdout}",
    )
    r = run(root, "verify-chain")
    check("verify-chain 은 exit 1", r.returncode == 1, f"rc={r.returncode}")
    check("끊긴 지점을 알려 준다", '"break_index":1' in r.stderr.replace(" ", ""), r.stderr)


def t4_insert_and_edit(root):
    print("[4] 중간 삽입·변조도 사슬이 잡는다")
    for i in (1, 2):
        run(root, "seal", record(root, f"ins-{i}"))
    ls = lines(root)
    forged = json.loads(ls[-1])
    forged["record_id"] = "ins-forged"
    forged["payload"] = {"record_id": "ins-forged", "성공기준": "끼워 넣은 기준"}
    forged["payload_sha256"] = __import__("hashlib").sha256(
        json.dumps(forged["payload"], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    write_lines(
        root,
        [ls[0], json.dumps(forged, ensure_ascii=False, sort_keys=True, separators=(",", ":")), ls[1]],
    )
    r = run(root, "verify-chain")
    check("삽입 → exit 1", r.returncode == 1, f"rc={r.returncode}")
    # 끼워 넣은 줄 자체는 자기 payload 해시와 맞을 수 있다 — 그래서 사슬이 필요하다.
    check("끼워 넣은 줄의 per-record verify 는 통과한다", run(root, "verify", "ins-forged").returncode == 0)

    # 깨진 JSON 줄도 사슬이 잡는다(조용히 건너뛰지 않는다).
    write_lines(root, [ls[0], "{ 이건 JSON 이 아니다"])
    check("깨진 줄 → exit 1", run(root, "verify-chain").returncode == 1)


def t5_concurrent_seal(root):
    print("[5] 동시 봉인 — 사슬이 끊기지 않는다")
    recs = [record(root, f"con-{i}") for i in range(8)]
    env = dict(os.environ, EZERAGENT_ROOT=root)
    procs = [
        subprocess.Popen(
            [sys.executable, TOOL, "seal", p], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
        )
        for p in recs
    ]
    codes = [(p.wait(), p.stderr.read().decode()) for p in procs]
    check("8건 모두 봉인 성공", all(c == 0 for c, _ in codes), str(codes))
    check("줄 수 8", len(lines(root)) == 8, str(len(lines(root))))
    r = run(root, "verify-chain")
    check("동시 봉인 뒤에도 사슬 ok", r.returncode == 0, r.stderr)
    check("count 8", json.loads(r.stdout)["count"] == 8, r.stdout)


def t6_usage_errors(root):
    print("[6] 입력 오류·없는 record 의 exit code 구분")
    check("없는 파일 → 3", run(root, "seal", os.path.join(root, "nope.json")).returncode == 3)
    bad = os.path.join(root, "bad.json")
    open(bad, "w").write("{ not json")
    check("깨진 JSON → 2", run(root, "seal", bad).returncode == 2)
    norid = os.path.join(root, "norid.json")
    json.dump({"성공기준": "x"}, open(norid, "w"))
    check("record_id 없음 → 2", run(root, "seal", norid).returncode == 2)
    arr = os.path.join(root, "arr.json")
    open(arr, "w").write("[]")
    check("객체 아님 → 2", run(root, "seal", arr).returncode == 2)
    check("없는 record_id verify → 3", run(root, "verify", "없는거").returncode == 3)
    check("없는 record_id show → 3", run(root, "show", "없는거").returncode == 3)
    check("빈 원장 verify-chain → 0", run(os.path.join(root, "empty"), "verify-chain").returncode == 0)


def main():
    for fn in (
        t1_seal_verify_freeze,
        t2_tamper_payload,
        t3_deletion_only_chain_catches,
        t4_insert_and_edit,
        t5_concurrent_seal,
        t6_usage_errors,
    ):
        with tempfile.TemporaryDirectory() as root:
            fn(root)
    if FAILED:
        print(f"\nFAILED {len(FAILED)}건: {', '.join(FAILED)}")
        return 1
    print("\n전건 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
