#!/usr/bin/env python3
"""EZERagent_decision.py — DECISION 블록 파서·기록·전사 대조.

무엇을 위한 도구인가:
  결정은 사람이 하고 에이전트는 받아 적는다. 문제는 받아 적는 쪽이 빈 칸을 추측으로 채우거나,
  문장을 다듬거나, 적용 범위를 넓혀 적는 순간 결정권이 조용히 에이전트에게 넘어온다는 것이다.
  이 도구는 그 경계를 기계로 지킨다:
    · validate — 결정 블록의 의무 칸이 하나라도 비면 차단하고 **빈 칸을 보고한다**(채우지 않는다).
    · --record — 통과한 결정을 봉인 원장에 남긴다. 같은 번호로 다른 내용을 다시 적을 수 없다.
    · check-transcript — 문서에 옮겨 적은 결정문이 기록된 원문과 **글자 그대로** 같은지 본다.

블록 형식(엄격 — 추측하지 않는다):
    [DECISION]
    decision_id: DEC-YYYYMMDD-NNN
    decider: owner            # owner | master(위임 범위 안)
    scope: <반영할 문서·절>
    effective_date: YYYY-MM-DD
    decision:
    <결정문 원문 — 여러 줄>
    [/DECISION]

  ★경계 규칙 — 이 도구의 핵심이다.
    · 블록은 `[DECISION]` 으로 열고 `[/DECISION]` 으로 닫는다. **블록 밖의 글은 읽지 않는다.**
      닫는 표지가 없으면 거부한다 — 결정문이 어디서 끝나는지 추측하지 않는다.
    · `decision:` 줄이 본문을 연다. 그 뒤로 닫는 표지까지는 전부 원문이다. 본문 안의
      `scope: ...` 처럼 칸 모양을 한 줄도 **칸으로 다시 읽지 않는다.**
    · 같은 칸이 두 번 나오면 거부한다. 블록이 둘이면 거부한다.
    (나중 값이 앞 값을 덮게 두면, 블록 뒤에 덧붙은 한 줄이 결정문과 scope 를 통째로 바꾼다 —
     이 도구가 막으려는 바로 그 일을 도구가 저지르게 된다.)
    · 본문은 앞뒤의 빈 줄만 떼고 줄 안의 글자는 건드리지 않는다.

저장: $EZERAGENT_ROOT/_round/decision/ledger.jsonl (봉인 사슬 — EZERagent_ledger.py)

★정직한 한계: decider 는 블록에 적힌 값이다. 이 도구는 그 블록을 실제로 오너가 썼는지 인증하지
  못한다. 지키는 것은 '받아 적는 과정'이다 — 빈 칸 추측·문장 손질·범위 바꿔치기.

exit: 0 ok · 1 전사 불일치·없는 결정 · 2 의무 칸 결손·형식 위반·사용법 · 3 원장 무결성 실패 ·
      9 동결(같은 decision_id 로 다른 내용 재기록 거부)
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
LEDGER_PATH = os.path.join(ROOT, "_round", "decision", "ledger.jsonl")

EXIT_OK, EXIT_MISMATCH, EXIT_INVALID, EXIT_LEDGER, EXIT_FROZEN = 0, 1, 2, 3, 9

FIELDS = ("decision_id", "decider", "scope", "effective_date", "decision")
HEADER_KEYS = ("decision_id", "decider", "scope", "effective_date")
BODY_KEY = "decision"
OPEN, CLOSE = "[DECISION]", "[/DECISION]"
DECIDERS = ("owner", "master")
_ID_RE = re.compile(r"^DEC-(\d{4})(\d{2})(\d{2})-\d{3}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_KV_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$")


def _real_date(y, m, d):
    try:
        datetime.date(int(y), int(m), int(d))
        return True
    except ValueError:
        return False


def parse_block(text):
    """(fields, errors) — 순수 함수. errors 가 비어야 fields 를 믿을 수 있다.

    구조 위반(블록 없음·닫는 표지 없음·중복 칸·블록 둘)은 errors 에 담는다. 칸 결손은 여기서
    판정하지 않는다(validate 의 일)."""
    fields, errors = {}, []
    state = "outside"  # outside → header → body → done
    body = []
    blocks = 0
    for raw in text.splitlines():
        stripped = raw.strip()

        if state == "body":
            if stripped == CLOSE:
                state = "done"
            else:
                body.append(raw)  # 원문 그대로(칸 모양 줄도 다시 읽지 않는다)
            continue

        if stripped.startswith(OPEN):
            blocks += 1
            if blocks > 1:
                errors.append("블록이 둘 이상이다 — 한 번에 결정 하나만 받는다")
                break
            state = "header"
            stripped = stripped[len(OPEN):].strip()
            if not stripped:
                continue
        if state != "header":
            continue  # 블록 밖(앞·뒤)의 글은 읽지 않는다
        if stripped == CLOSE:
            errors.append("`decision:` 본문 없이 블록이 닫혔다")
            state = "done"
            continue
        m = _KV_RE.match(stripped)
        if not m:
            continue
        key = m.group(1).lower()
        if key in HEADER_KEYS:
            if key in fields:
                errors.append(f"칸이 두 번 나왔다: {key} — 어느 쪽이 결정인지 추측하지 않는다")
            else:
                fields[key] = m.group(2).strip()
        elif key == BODY_KEY:
            inline = m.group(2)
            body = [inline] if inline else []
            state = "body"
        # 모르는 키는 무시한다(칸으로 승격시키지 않는다).

    if blocks == 0:
        errors.append(f"`{OPEN}` 블록이 없다")
    elif state == "body":
        errors.append(f"닫는 표지 `{CLOSE}` 가 없다 — 결정문이 어디서 끝나는지 추측하지 않는다")
    elif state == "header":
        errors.append(f"`decision:` 본문과 닫는 표지 `{CLOSE}` 가 없다")
    if state in ("body", "done") and body is not None:
        # 앞뒤의 빈 줄만 뗀다. 줄 안의 글자(들여쓰기 포함)는 건드리지 않는다.
        while body and not body[0].strip():
            body.pop(0)
        while body and not body[-1].strip():
            body.pop()
        if body:
            fields[BODY_KEY] = "\n".join(body)
    return fields, errors


def validate(fields):
    """(missing, invalid) — 둘 다 비면 유효. 빈 칸은 보고만 하고 채우지 않는다."""
    missing = [f for f in FIELDS if not fields.get(f)]
    invalid = []
    did = fields.get("decision_id")
    if did:
        m = _ID_RE.match(did)
        if not m:
            invalid.append("decision_id(형식 DEC-YYYYMMDD-NNN 위반)")
        elif not _real_date(*m.groups()):
            invalid.append("decision_id(날짜 부분이 실제 날짜가 아니다)")
    if fields.get("decider") and fields["decider"] not in DECIDERS:
        invalid.append(f"decider(허용: {DECIDERS})")
    eff = fields.get("effective_date")
    if eff:
        if not _DATE_RE.match(eff):
            invalid.append("effective_date(형식 YYYY-MM-DD 위반)")
        elif not _real_date(*eff.split("-")):
            invalid.append("effective_date(실제 날짜가 아니다)")
    return missing, invalid


def _blocked(errors, missing, invalid):
    print(
        json.dumps(
            {
                "status": "blocked",
                "structure": errors,
                "missing": missing,
                "invalid": invalid,
                "note": "빈 칸·형식 위반을 추측으로 채우지 않는다 — 결정한 사람에게 되묻는다. "
                "답이 없으면 반영을 미루고 보고한다(해석해서 반영하지 않는다).",
            },
            ensure_ascii=False,
            indent=2,
        ),
        file=sys.stderr,
    )
    return EXIT_INVALID


def _ledger_broken(info):
    print(
        json.dumps(
            {"status": "ledger_broken", **info,
             "note": "원장이 봉인과 어긋난다 — 기록된 결정을 신뢰하지 않는다(fail-closed)."},
            ensure_ascii=False, indent=2,
        ),
        file=sys.stderr,
    )
    return EXIT_LEDGER


def _read_input(a):
    if a.file:
        with open(a.file, encoding="utf-8") as f:
            return f.read()
    if a.text is not None:
        return a.text
    return sys.stdin.read()


def cmd_validate(a):
    try:
        text = _read_input(a)
    except OSError as e:
        print(f"오류: 입력을 읽지 못했다: {e}", file=sys.stderr)
        return EXIT_INVALID
    fields, errors = parse_block(text)
    missing, invalid = validate(fields) if not errors else ([], [])
    if errors or missing or invalid:
        return _blocked(errors, missing, invalid)

    record = {f: fields[f] for f in FIELDS}
    if not a.record:
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return EXIT_OK

    ok, info = ledger.verify_full(LEDGER_PATH)
    if not ok:
        return _ledger_broken(info)
    already = {"hit": False}

    def decide(entries):
        for e in entries:
            if e.get("decision_id") == record["decision_id"]:
                if e.get("payload") == record:
                    already["hit"] = True
                    raise ledger.Refused(EXIT_OK, "already")
                raise ledger.Refused(
                    EXIT_FROZEN,
                    f"동결(9): {record['decision_id']} 은 이미 다른 내용으로 기록됐다 — 같은 번호의 "
                    "결정을 고쳐 적지 않는다. 결정이 바뀌었으면 새 decision_id 로 받는다",
                )
        return record, {"decision_id": record["decision_id"]}

    try:
        ledger.append_sealed(LEDGER_PATH, decide)
    except ledger.Refused as r:
        if not already["hit"]:
            print(str(r), file=sys.stderr)
            return r.code
    out = dict(record)
    out["recorded"] = True
    out["already_recorded"] = already["hit"]
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return EXIT_OK


def _find(decision_id):
    """(record | None, ledger_error | None)."""
    ok, info = ledger.verify_full(LEDGER_PATH)
    if not ok:
        return None, info
    for e in ledger.read_entries(LEDGER_PATH):
        if e.get("decision_id") == decision_id and isinstance(e.get("payload"), dict):
            return e["payload"], None
    return None, None


def cmd_show(a):
    rec, broken = _find(a.decision_id)
    if broken:
        return _ledger_broken(broken)
    if rec is None:
        print(f"없음: {a.decision_id} — 기록된 결정이 없다", file=sys.stderr)
        return EXIT_MISMATCH
    print(json.dumps(rec, ensure_ascii=False, indent=2))
    return EXIT_OK


def cmd_check_transcript(a):
    """문서에 옮겨 적은 결정문이 기록된 원문과 글자 그대로 같은가.
    줄바꿈 표기(CRLF/LF)만 맞춰 비교한다 — 그 밖의 다듬기는 전부 불일치다."""
    rec, broken = _find(a.decision_id)
    if broken:
        return _ledger_broken(broken)
    if rec is None:
        print(f"없음: {a.decision_id} — 기록된 결정이 없다(먼저 validate --record)", file=sys.stderr)
        return EXIT_MISMATCH
    try:
        with open(a.file, encoding="utf-8") as f:
            doc = f.read().replace("\r\n", "\n")
    except OSError as e:
        print(f"오류: 문서를 읽지 못했다: {e}", file=sys.stderr)
        return EXIT_INVALID
    has_id = a.decision_id in doc
    has_text = rec["decision"].replace("\r\n", "\n") in doc
    result = {
        "check_transcript": a.decision_id,
        "file": a.file,
        "cites_decision_id": has_id,
        "verbatim_text_present": has_text,
        "pass": has_id and has_text,
    }
    if has_id and has_text:
        print(json.dumps(result, ensure_ascii=False))
        return EXIT_OK
    result["note"] = (
        "결정문은 기록된 원문을 글자 그대로 옮기고 출처(decision_id)를 함께 적는다 — "
        "다듬거나 요약한 문장은 전사가 아니다. 원문은 `show` 로 본다"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2), file=sys.stderr)
    return EXIT_MISMATCH


def main(argv=None):
    p = argparse.ArgumentParser(
        description="DECISION 블록 — 사람의 결정을 추측 없이 받아 적는다(검증·기록·전사 대조)"
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("validate", help="블록 검증(빈 칸·형식 위반=exit 2, 채우지 않고 보고)")
    g = c.add_mutually_exclusive_group()
    g.add_argument("--file", help="DECISION 블록이 든 파일")
    g.add_argument("--text", help="DECISION 블록 텍스트")
    c.add_argument("--record", action="store_true", help="통과 시 봉인 원장에 기록")
    c.set_defaults(fn=cmd_validate)

    c = sub.add_parser("show", help="기록된 결정 원문 출력")
    c.add_argument("decision_id")
    c.set_defaults(fn=cmd_show)

    c = sub.add_parser("check-transcript", help="문서에 옮긴 결정문이 원문과 글자 그대로 같은가")
    c.add_argument("decision_id")
    c.add_argument("--file", required=True, help="결정을 반영한 문서")
    c.set_defaults(fn=cmd_check_transcript)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
