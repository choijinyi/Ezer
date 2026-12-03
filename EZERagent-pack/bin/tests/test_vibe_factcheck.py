#!/usr/bin/env python3
"""test_vibe_factcheck.py — 주장 팩트체크 게이트의 결정론 보장 핀.

밀폐 판정(표 스키마·어휘·잔여)은 도구의 --self-test 가 잰다. 이 파일은 그걸 한 번 돌려 확인한
뒤, **파일과 봉인 매니페스트가 실제로 얽히는 부분**을 잰다. 거기가 이 게이트의 값이 나오는
자리다 — 매니페스트 없이 쓰면 근거 칸에 "확인했다"만 적어도 통과한다.

  1) self-test 전건 통과(밀폐 판정부)
  2) 보고서 파일 경로 처리 — 부재는 exit 3
  3) --manifest 와 함께: 봉인된 파일을 가리키는 근거만 통과, 산문·미봉인 경로는 차단
  4) 봉인 뒤 근거 파일이 바뀌면 exit 3 — 통과시키지 않고 "다시 봉인하라"고 말한다
  5) 쓸 수 없는 매니페스트(부재·깨짐·빈 근거)는 exit 3
  6) 세 도구 연결: 사전등록 봉인 → 근거 매니페스트 → 팩트체크 통과(⑥의 한 줄 이야기)
"""
import json
import os
import subprocess
import sys
import tempfile

BIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACTCHECK = os.path.join(BIN, "EZERagent_factcheck.py")
EVIDENCE = os.path.join(BIN, "EZERagent_evidence.py")
PREREG = os.path.join(BIN, "EZERagent_prereg.py")
FAILED = []


def run(root, tool, *args):
    env = dict(os.environ, EZERAGENT_ROOT=root)
    return subprocess.run([sys.executable, tool, *args], env=env, capture_output=True, text=True)


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


HEADER = "| 주장 | 판정 | 근거 |\n|---|---|---|\n"


def t1_self_test(root):
    print("[1] 밀폐 판정부 self-test")
    r = run(root, FACTCHECK, "--self-test")
    check("self-test exit 0", r.returncode == 0, r.stdout + r.stderr)
    check("전건 통과 보고", "전건 통과" in r.stdout, r.stdout)


def t2_report_path(root):
    print("[2] 보고서 파일 처리")
    rep = write(os.path.join(root, "report.md"), HEADER + "| x | 통과 | docs/a.md |\n")
    check("정상 보고서 exit 0", run(root, FACTCHECK, "check", rep).returncode == 0)
    r = run(root, FACTCHECK, "check", os.path.join(root, "없는보고서.md"))
    check("보고서 부재 → exit 3", r.returncode == 3, f"rc={r.returncode}")
    check("차단이라고 말한다", "BLOCK" in r.stdout, r.stdout)


def t3_manifest_binding(root):
    print("[3] --manifest — 근거는 봉인된 파일을 가리켜야 한다")
    src = write(os.path.join(root, "docs", "근거.md"), "데몬 테스트 411건 통과\n")
    man = os.path.join(root, "_round", "evidence", "m.json")
    r = run(root, EVIDENCE, "generate", "--files", src, "--out", man)
    check("매니페스트 생성", r.returncode == 0, r.stderr)

    ok_rep = write(
        os.path.join(root, "ok.md"), HEADER + "| 테스트 411건 통과 | 통과 | docs/근거.md:1 |\n"
    )
    r = run(root, FACTCHECK, "check", ok_rep, "--manifest", man)
    check("봉인된 경로 → exit 0", r.returncode == 0, r.stdout + r.stderr)

    prose = write(os.path.join(root, "prose.md"), HEADER + "| 테스트 통과 | 통과 | 확인했다 |\n")
    r = run(root, FACTCHECK, "check", prose, "--manifest", man)
    check("산문 근거 → exit 2", r.returncode == 2, f"rc={r.returncode} {r.stdout}")
    check("어느 행인지 알려 준다", "행0" in r.stdout, r.stdout)

    unlisted = write(
        os.path.join(root, "unlisted.md"), HEADER + "| 테스트 통과 | 통과 | src/없는것.rs:3 |\n"
    )
    r = run(root, FACTCHECK, "check", unlisted, "--manifest", man)
    check("미봉인 경로 → exit 2", r.returncode == 2, f"rc={r.returncode}")

    # --manifest 없이는 산문 근거도 통과한다 — 이 도구의 정직한 한계를 박제한다.
    r = run(root, FACTCHECK, "check", prose)
    check("매니페스트 없으면 산문도 통과(한계)", r.returncode == 0, r.stdout)


def t4_stale_manifest(root):
    print("[4] 봉인 뒤 근거가 바뀌면 통과시키지 않는다")
    src = write(os.path.join(root, "docs", "근거.md"), "411건\n")
    man = os.path.join(root, "m.json")
    run(root, EVIDENCE, "generate", "--files", src, "--out", man)
    rep = write(os.path.join(root, "r.md"), HEADER + "| x | 통과 | docs/근거.md |\n")
    check("봉인 직후 통과", run(root, FACTCHECK, "check", rep, "--manifest", man).returncode == 0)

    write(src, "500건\n")  # 근거를 몰래 고친다
    r = run(root, FACTCHECK, "check", rep, "--manifest", man)
    check("바뀐 근거 → exit 3", r.returncode == 3, f"rc={r.returncode}")
    check("다시 봉인하라고 말한다", "다시 봉인" in r.stderr, r.stderr)


def t5_unusable_manifest(root):
    print("[5] 쓸 수 없는 매니페스트")
    rep = write(os.path.join(root, "r.md"), HEADER + "| x | 통과 | docs/a.md |\n")
    r = run(root, FACTCHECK, "check", rep, "--manifest", os.path.join(root, "없음.json"))
    check("부재 → exit 3", r.returncode == 3, f"rc={r.returncode}")
    bad = write(os.path.join(root, "bad.json"), "{ not json")
    check("깨짐 → exit 3", run(root, FACTCHECK, "check", rep, "--manifest", bad).returncode == 3)
    empty = write(os.path.join(root, "empty.json"), json.dumps({"files": []}))
    check("빈 근거 → exit 3", run(root, FACTCHECK, "check", rep, "--manifest", empty).returncode == 3)


def t6_three_tools_chain(root):
    print("[6] 세 도구 연결 — 사전등록 → 근거 봉인 → 팩트체크")
    # ① 일 시작 전: 무엇을 통과로 볼지 봉인한다.
    rec = write(
        os.path.join(root, "rec.json"),
        json.dumps(
            {"record_id": "pre-chain-1", "성공기준": "데몬 테스트 411건 통과를 근거로 보고한다"},
            ensure_ascii=False,
        ),
    )
    check("사전등록 봉인", run(root, PREREG, "seal", rec).returncode == 0)

    # ② 일하면서: 근거 파일을 봉인한다.
    src = write(os.path.join(root, "docs", "측정.md"), "test result: ok. 411 passed\n")
    man = os.path.join(root, "_round", "evidence", "chain.json")
    check("근거 봉인", run(root, EVIDENCE, "generate", "--files", src, "--out", man).returncode == 0)

    # ③ 보고 전: 주장마다 판정과 근거가 있는지 기계가 본다.
    rep = write(
        os.path.join(root, "보고.md"),
        "## 결과\n\n"
        + HEADER
        + "| 데몬 테스트 411건 통과 | 통과 | docs/측정.md:1 |\n"
        + "| 아는 선행 실패 1건 | 보강 | docs/측정.md |\n"
        + "| 처음 적었던 과장 | 철회 |  |\n"
        + "\n요약: 2건 해소, 1건 철회. 미통과 없음.\n",
    )
    r = run(root, FACTCHECK, "check", rep, "--manifest", man, "--json")
    check("연결 전체 통과", r.returncode == 0, r.stdout + r.stderr)
    if r.returncode == 0:
        out = json.loads(r.stdout)
        check("데이터 행 3", out["data_rows"] == 3, r.stdout)
        check("봉인 파일 수 보고", out["sealed_files"] == 1, r.stdout)

    # ④ 사전등록·근거 봉인은 그대로 대조된다(사슬·해시).
    check("사전등록 사슬 ok", run(root, PREREG, "verify-chain").returncode == 0)
    check("근거 대조 ok", run(root, EVIDENCE, "check", man).returncode == 0)

    # ⑤ 미통과가 하나라도 남으면 차단된다 — 보고 전 단계에서 걸린다.
    bad = write(
        os.path.join(root, "미완.md"),
        HEADER + "| 측정 못한 주장 | 미통과 | - |\n| x | 통과 | docs/측정.md |\n",
    )
    r = run(root, FACTCHECK, "check", bad, "--manifest", man)
    check("잔여 미통과 → exit 2", r.returncode == 2, f"rc={r.returncode}")


def main():
    for fn in (
        t1_self_test,
        t2_report_path,
        t3_manifest_binding,
        t4_stale_manifest,
        t5_unusable_manifest,
        t6_three_tools_chain,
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
