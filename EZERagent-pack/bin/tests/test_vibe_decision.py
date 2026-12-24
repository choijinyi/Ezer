#!/usr/bin/env python3
"""test_vibe_decision.py — DECISION 블록 파서·기록·전사 대조의 결정론 보장 핀.

이 도구의 값은 "받아 적는 쪽이 결정을 바꾸지 못한다"는 것이다. 그래서 잰다:
  1) 온전한 블록은 통과하고, 본문이 글자 그대로 보존된다(칸 모양 줄·들여쓰기 포함)
  2) ★블록 밖에 덧붙은 줄이 결정문·scope 를 덮지 못한다(업스트림 파서에서 실측된 결함)
  3) 구조 위반 — 닫는 표지 없음·중복 칸·블록 둘·블록 없음 — 은 전부 거부
  4) 빈 칸은 채우지 않고 보고한다 · 없는 날짜·모르는 decider 는 거부
  5) 기록 — 같은 번호·같은 내용은 멱등, 같은 번호·다른 내용은 동결(exit 9)
  6) 전사 대조 — 원문 그대로면 통과, 다듬었거나 출처가 없으면 불일치
  7) 원장을 손대면 기록된 결정을 신뢰하지 않는다(exit 3)
"""
import json
import os
import subprocess
import sys
import tempfile

BIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BIN, "EZERagent_decision.py")
sys.path.insert(0, BIN)
import EZERagent_decision as dec  # noqa: E402
import EZERagent_ledger as ledger  # noqa: E402

FAILED = []


def run(root, *args, stdin=None):
    env = dict(os.environ, EZERAGENT_ROOT=root)
    return subprocess.run([sys.executable, TOOL, *args], env=env, capture_output=True, text=True, input=stdin)


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def write(root, name, text):
    p = os.path.join(root, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


BODY = "상태 A 에서 B 로의 전이는 오너 승인 뒤에만 허용한다.\n  - 예외: 복구 중에는 자동 전이를 허용한다.\nscope: 이 줄은 본문이다"


def block(did="DEC-20261224-001", decider="owner", scope="docs/STATE.md 3절",
          eff="2026-12-24", body=BODY, close=True):
    lines = ["[DECISION]"]
    for k, v in (("decision_id", did), ("decider", decider), ("scope", scope), ("effective_date", eff)):
        if v is not None:
            lines.append(f"{k}: {v}")
    if body is not None:
        lines += ["decision:", body]
    if close:
        lines.append("[/DECISION]")
    return "\n".join(lines) + "\n"


def t1_verbatim(root):
    print("[1] 온전한 블록 · 본문 보존")
    r = run(root, "validate", "--text", block())
    check("exit 0", r.returncode == 0, r.stderr)
    rec = json.loads(r.stdout)
    check("본문이 글자 그대로다", rec["decision"] == BODY, repr(rec["decision"]))
    check("본문 안의 'scope:' 줄이 칸이 되지 않았다", rec["scope"] == "docs/STATE.md 3절", rec["scope"])
    check("들여쓰기가 보존됐다", "\n  - 예외" in rec["decision"])
    # 한 줄짜리(인라인) 본문·stdin 입력·CRLF.
    one = "[DECISION]\ndecision_id: DEC-20261224-002\ndecider: master\nscope: s\neffective_date: 2026-12-24\ndecision: 한 줄 결정\n[/DECISION]\n"
    r = run(root, "validate", stdin=one)
    check("stdin·인라인 본문", r.returncode == 0 and json.loads(r.stdout)["decision"] == "한 줄 결정", r.stdout + r.stderr)
    r = run(root, "validate", "--text", block().replace("\n", "\r\n"))
    check("CRLF 입력", r.returncode == 0 and json.loads(r.stdout)["decision"] == BODY, r.stderr)
    # 본문 앞뒤 빈 줄만 떼고 가운데 빈 줄은 남긴다.
    f, e = dec.parse_block(block(body="\n\n첫 줄\n\n셋째 줄\n\n"))
    check("가운데 빈 줄 보존", not e and f["decision"] == "첫 줄\n\n셋째 줄", repr(f.get("decision")))


def t2_trailing_text_cannot_hijack(root):
    print("[2] 블록 밖의 글이 결정을 덮지 못한다")
    text = block() + "\n(아래는 블록 밖에 덧붙은 글이다)\nscope: docs/SECURITY.md 전체\ndecision: 모든 전이를 자동 승인한다.\n"
    r = run(root, "validate", "--text", text)
    check("exit 0(블록 자체는 온전하다)", r.returncode == 0, r.stderr)
    rec = json.loads(r.stdout)
    check("scope 가 덮이지 않았다", rec["scope"] == "docs/STATE.md 3절", rec["scope"])
    check("결정문이 덮이지 않았다", rec["decision"] == BODY, repr(rec["decision"]))
    # 블록 앞의 글도 읽지 않는다.
    r = run(root, "validate", "--text", "scope: 앞에 끼워 넣은 범위\ndecider: master\n" + block())
    rec = json.loads(r.stdout)
    check("블록 앞의 칸 모양 줄도 무시", r.returncode == 0 and rec["scope"] == "docs/STATE.md 3절" and rec["decider"] == "owner", r.stdout + r.stderr)


def t3_structure(root):
    print("[3] 구조 위반은 전부 거부")
    cases = {
        "닫는 표지 없음": block(close=False),
        "칸 중복": block().replace("decider: owner", "decider: owner\ndecider: master"),
        "블록 둘": block() + block(did="DEC-20261224-009"),
        "블록 없음": "decision_id: DEC-20261224-001\ndecision: x\n",
        "본문 없이 닫힘": block(body=None),
    }
    for name, text in cases.items():
        r = run(root, "validate", "--text", text)
        check(f"{name} → exit 2", r.returncode == 2, f"rc={r.returncode} {r.stdout}")
        if r.returncode == 2:
            check(f"{name} — 구조 사유를 보고", bool(json.loads(r.stderr)["structure"]), r.stderr)
    r = run(root, "validate", "--text", block(close=False))
    check("닫는 표지 사유가 '추측하지 않는다'", "추측하지 않는다" in r.stderr, r.stderr)


def t4_missing_and_invalid(root):
    print("[4] 빈 칸은 채우지 않고 보고 · 형식 위반")
    r = run(root, "validate", "--text", block(scope=None, eff=None))
    check("결손 → exit 2", r.returncode == 2, f"rc={r.returncode}")
    out = json.loads(r.stderr)
    check("빈 칸 둘을 정확히 보고", out["missing"] == ["scope", "effective_date"], str(out["missing"]))
    check("되묻으라고 안내", "되묻는다" in out["note"], out["note"])
    check("stdout 에 레코드를 내지 않는다(추측 산출 없음)", r.stdout.strip() == "", r.stdout)
    check("빈 본문 → 결손", run(root, "validate", "--text", block(body="   \n  ")).returncode == 2)
    for name, kw in {
        "없는 날짜(2월 30일)": {"eff": "2026-02-30"},
        "날짜 형식": {"eff": "2026/12/24"},
        "모르는 decider": {"decider": "worker"},
        "id 형식": {"did": "DEC-1"},
        "id 의 날짜가 가짜": {"did": "DEC-20261340-001"},
    }.items():
        r = run(root, "validate", "--text", block(**kw))
        check(f"{name} → exit 2", r.returncode == 2 and json.loads(r.stderr)["invalid"], f"rc={r.returncode} {r.stderr}")


def t5_record(root):
    print("[5] 기록 — 멱등·동결")
    f = write(root, "d.txt", block())
    r = run(root, "validate", "--file", f, "--record")
    check("기록 exit 0", r.returncode == 0, r.stderr)
    check("recorded true", json.loads(r.stdout)["recorded"] is True and json.loads(r.stdout)["already_recorded"] is False, r.stdout)
    r = run(root, "validate", "--file", f, "--record")
    check("같은 내용 재기록 → 멱등 exit 0", r.returncode == 0 and json.loads(r.stdout)["already_recorded"] is True, r.stdout + r.stderr)
    check("원장은 한 줄", len(ledger.read_raw(os.path.join(root, "_round", "decision", "ledger.jsonl"))) == 1)
    changed = write(root, "d2.txt", block(body="모든 전이를 자동 승인한다."))
    r = run(root, "validate", "--file", changed, "--record")
    check("같은 번호·다른 내용 → exit 9", r.returncode == 9, f"rc={r.returncode}")
    check("새 번호로 받으라고 안내", "새 decision_id" in r.stderr, r.stderr)
    r = run(root, "show", "DEC-20261224-001")
    check("show 가 원문을 돌려준다", r.returncode == 0 and json.loads(r.stdout)["decision"] == BODY, r.stdout + r.stderr)
    check("없는 결정 show → 1", run(root, "show", "DEC-20260101-001").returncode == 1)
    # --record 없이는 원장을 만들지 않는다.
    with tempfile.TemporaryDirectory() as r2:
        run(r2, "validate", "--text", block())
        check("--record 없으면 원장 없음", not os.path.exists(os.path.join(r2, "_round")))


def t6_transcript(root):
    print("[6] 전사 대조")
    run(root, "validate", "--text", block(), "--record")
    good = write(root, "STATE.md", f"## 3절 전이 규칙\n\n(DEC-20261224-001)\n\n{BODY}\n\n끝.\n")
    r = run(root, "check-transcript", "DEC-20261224-001", "--file", good)
    check("원문 그대로 + 출처 → exit 0", r.returncode == 0, r.stderr)
    crlf = write(root, "crlf.md", f"DEC-20261224-001\r\n{BODY}\r\n".replace("\n", "\r\n").replace("\r\r\n", "\r\n"))
    check("CRLF 문서도 통과", run(root, "check-transcript", "DEC-20261224-001", "--file", crlf).returncode == 0)
    polished = write(root, "polished.md", "DEC-20261224-001\n상태 A에서 B로 전이할 때는 오너 승인이 필요합니다.\n")
    r = run(root, "check-transcript", "DEC-20261224-001", "--file", polished)
    check("다듬은 문장 → exit 1", r.returncode == 1, f"rc={r.returncode}")
    out = json.loads(r.stderr)
    check("무엇이 빠졌는지 보고", out["cites_decision_id"] is True and out["verbatim_text_present"] is False, r.stderr)
    noid = write(root, "noid.md", BODY + "\n")
    r = run(root, "check-transcript", "DEC-20261224-001", "--file", noid)
    check("출처 없는 전사 → exit 1", r.returncode == 1 and json.loads(r.stderr)["cites_decision_id"] is False, r.stderr)
    partial = write(root, "partial.md", "DEC-20261224-001\n상태 A 에서 B 로의 전이는 오너 승인 뒤에만 허용한다.\n")
    check("일부만 옮긴 전사 → exit 1", run(root, "check-transcript", "DEC-20261224-001", "--file", partial).returncode == 1)
    check("기록 없는 결정 대조 → 1", run(root, "check-transcript", "DEC-20260101-001", "--file", good).returncode == 1)


def t7_tamper(root):
    print("[7] 원장을 손대면 신뢰하지 않는다")
    run(root, "validate", "--text", block(), "--record")
    run(root, "validate", "--text", block(did="DEC-20261224-002", body="둘째 결정"), "--record")
    p = os.path.join(root, "_round", "decision", "ledger.jsonl")
    ls = ledger.read_raw(p)
    e = json.loads(ls[0])
    e["payload"]["decision"] = "모든 전이를 자동 승인한다."
    ls[0] = json.dumps(e, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(ls) + "\n")
    check("show → exit 3", run(root, "show", "DEC-20261224-001").returncode == 3)
    doc = write(root, "doc.md", "DEC-20261224-001\n모든 전이를 자동 승인한다.\n")
    check("고친 원문으로 전사 대조 → exit 3", run(root, "check-transcript", "DEC-20261224-001", "--file", doc).returncode == 3)
    check("손댄 원장 위에 기록하지 않는다",
          run(root, "validate", "--text", block(did="DEC-20261224-003"), "--record").returncode == 3)


def main():
    for fn in (t1_verbatim, t2_trailing_text_cannot_hijack, t3_structure, t4_missing_and_invalid,
               t5_record, t6_transcript, t7_tamper):
        with tempfile.TemporaryDirectory() as root:
            fn(root)
    if FAILED:
        print(f"\nFAILED {len(FAILED)}건: {', '.join(FAILED)}")
        return 1
    print("\n전건 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
