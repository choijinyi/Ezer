#!/usr/bin/env python3
"""test_vibe_evidence.py — 근거 매니페스트의 결정론 보장 핀.

이 도구의 값은 "인용한 근거가 그때 그 내용이었는지를 뒤에 증명한다"는 한 가지다. 그래서 잰다:
  1) generate → check 왕복, 그리고 없는 파일은 봉인되지 않는다(유령 근거 차단)
  2) 봉인 뒤 파일 내용이 바뀌면 check 실패, 파일이 사라지면 실패
  3) 빈 근거 매니페스트는 거부한다(근거 0건을 통과로 쓰는 공허한 게이트 차단)
  4) 루트 안 파일은 상대경로로 적힌다 — 루트를 옮겨도 대조가 된다(다른 체크아웃 생존)
  5) 루트 밖 파일은 절대경로로 적힌다
  6) 같은 파일을 두 번 줘도 file_count 가 부풀지 않는다
  7) 깨진 매니페스트·없는 매니페스트의 exit code 구분
실 데몬·네트워크 무접촉.
"""
import json
import os
import subprocess
import sys
import tempfile

TOOL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "EZERagent_evidence.py"
)
FAILED = []


def run(root, *args):
    env = dict(os.environ, EZERAGENT_ROOT=root)
    return subprocess.run([sys.executable, TOOL, *args], env=env, capture_output=True, text=True)


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def t1_roundtrip_and_ghost(root):
    print("[1] generate → check 왕복 · 유령 근거 차단")
    src = write(os.path.join(root, "docs", "근거.md"), "측정값은 411건이다\n")
    out = os.path.join(root, "_round", "evidence", "m.json")
    r = run(root, "generate", "--files", src, "--out", out)
    check("generate exit 0", r.returncode == 0, r.stderr)
    check("file_count 1", json.loads(r.stdout)["file_count"] == 1, r.stdout)

    r = run(root, "check", out)
    check("check exit 0", r.returncode == 0, r.stderr)
    check("pass true", json.loads(r.stdout)["pass"] is True, r.stdout)

    # 없는 파일이 섞이면 매니페스트를 만들지 않는다 — 유령 근거가 봉인되면 게이트가 거짓말을 한다.
    out2 = os.path.join(root, "_round", "evidence", "m2.json")
    r = run(root, "generate", "--files", src, os.path.join(root, "없는파일.md"), "--out", out2)
    check("없는 파일 섞임 → exit 1", r.returncode == 1, f"rc={r.returncode}")
    check("매니페스트를 만들지 않는다", not os.path.exists(out2))


def t2_tamper_and_delete(root):
    print("[2] 내용 변경·삭제 탐지")
    src = write(os.path.join(root, "근거.md"), "측정값은 411건이다\n")
    out = os.path.join(root, "m.json")
    run(root, "generate", "--files", src, "--out", out)

    write(src, "측정값은 500건이다\n")  # 근거를 몰래 고친다
    r = run(root, "check", out)
    check("내용 변경 → exit 1", r.returncode == 1, f"rc={r.returncode}")
    check("사유가 '바뀌었다'", "바뀌었다" in r.stderr, r.stderr)
    check("pass false", json.loads(r.stdout)["pass"] is False, r.stdout)

    os.unlink(src)
    r = run(root, "check", out)
    check("삭제 → exit 1", r.returncode == 1, f"rc={r.returncode}")
    check("사유가 '없어졌다'", "없어졌다" in r.stderr, r.stderr)


def t3_empty_manifest_refused(root):
    print("[3] 빈 근거 매니페스트 거부")
    empty = os.path.join(root, "empty.json")
    write(empty, json.dumps({"kind": "evidence-manifest", "version": 1, "files": []}))
    r = run(root, "check", empty)
    check("files 빈 배열 → exit 1", r.returncode == 1, f"rc={r.returncode}")
    check("공허한 게이트라고 알려 준다", "공허한" in r.stderr, r.stderr)

    nofiles = os.path.join(root, "nofiles.json")
    write(nofiles, json.dumps({"kind": "evidence-manifest"}))
    check("files 키 없음 → exit 1", run(root, "check", nofiles).returncode == 1)


def t4_relative_survives_moved_root(root):
    print("[4] 루트 안 파일은 상대경로 — 루트를 옮겨도 대조된다")
    src = write(os.path.join(root, "docs", "근거.md"), "같은 내용\n")
    out = os.path.join(root, "m.json")
    run(root, "generate", "--files", src, "--out", out)
    m = json.load(open(out, encoding="utf-8"))
    ent = m["files"][0]
    check("상대경로로 적혔다", ent["path"] == "docs/근거.md", ent["path"])
    check("relative 표시", ent["relative"] is True, str(ent))
    check("구분자는 '/'", "\\" not in ent["path"], ent["path"])

    # 루트를 옮긴다(다른 체크아웃 흉내): 매니페스트와 근거를 함께 복사하고 새 루트로 대조.
    with tempfile.TemporaryDirectory() as moved:
        write(os.path.join(moved, "docs", "근거.md"), "같은 내용\n")
        moved_m = os.path.join(moved, "m.json")
        write(moved_m, json.dumps(m, ensure_ascii=False))
        r = run(moved, "check", moved_m)
        check("옮긴 루트에서도 통과", r.returncode == 0, r.stderr)
        # 옮긴 쪽 내용이 다르면 거기서도 잡는다.
        write(os.path.join(moved, "docs", "근거.md"), "다른 내용\n")
        check("옮긴 루트에서 변경 탐지", run(moved, "check", moved_m).returncode == 1)


def t5_outside_root_absolute(root):
    print("[5] 루트 밖 파일은 절대경로")
    with tempfile.TemporaryDirectory() as outside:
        src = write(os.path.join(outside, "바깥근거.md"), "바깥\n")
        out = os.path.join(root, "m.json")
        r = run(root, "generate", "--files", src, "--out", out)
        check("generate exit 0", r.returncode == 0, r.stderr)
        ent = json.load(open(out, encoding="utf-8"))["files"][0]
        check("절대경로", os.path.isabs(ent["path"]), ent["path"])
        check("relative false", ent["relative"] is False, str(ent))
        check("대조 통과", run(root, "check", out).returncode == 0)


def t6_dedup(root):
    print("[6] 같은 파일 중복 → file_count 부풀지 않는다")
    src = write(os.path.join(root, "근거.md"), "x\n")
    out = os.path.join(root, "m.json")
    r = run(root, "generate", "--files", src, src, os.path.join(root, ".", "근거.md"), "--out", out)
    check("exit 0", r.returncode == 0, r.stderr)
    check("file_count 1", json.loads(r.stdout)["file_count"] == 1, r.stdout)


def t7_usage_errors(root):
    print("[7] exit code 구분")
    check("없는 매니페스트 → 3", run(root, "check", os.path.join(root, "nope.json")).returncode == 3)
    bad = write(os.path.join(root, "bad.json"), "{ not json")
    check("깨진 JSON → 2", run(root, "check", bad).returncode == 2)
    arr = write(os.path.join(root, "arr.json"), "[]")
    check("객체 아님 → 2", run(root, "check", arr).returncode == 2)
    # 항목이 객체가 아니거나 해시가 없으면 실패로 센다(조용히 통과 금지).
    weird = write(
        os.path.join(root, "weird.json"),
        json.dumps({"files": ["문자열 항목", {"path": "x", "relative": True}]}),
    )
    r = run(root, "check", weird)
    check("깨진 항목 → exit 1", r.returncode == 1, f"rc={r.returncode}")
    check("실패 2건으로 센다", json.loads(r.stdout)["failures"] == 2, r.stdout)


def main():
    for fn in (
        t1_roundtrip_and_ghost,
        t2_tamper_and_delete,
        t3_empty_manifest_refused,
        t4_relative_survives_moved_root,
        t5_outside_root_absolute,
        t6_dedup,
        t7_usage_errors,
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
