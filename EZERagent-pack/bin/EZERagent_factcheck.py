#!/usr/bin/env python3
"""EZERagent_factcheck.py — 주장 팩트체크 게이트.

무엇을 위한 도구인가:
  CLAUDE.md 품질 게이트의 "환각0 · 출처·근거 없는 단정 금지"는 보고서를 사람이 읽어야만
  지켜진다. 에제르의 bench 픽스처 evidence-baseless-assertion 이 집는 바로 그 실패 —
  "file:line 근거 없이 'YES(검증됨)'" — 는 문장만 그럴듯하면 통과한다.

  이 도구는 주장 표를 **엄격한 스키마**로 읽어, 근거 없는 통과와 남은 미통과를 기계로
  떨어뜨린다. LLM 의 판정을 대신하지 않는다 — 판정 산출물이 표로 완비됐고 미통과가 없고
  근거 칸이 채워졌는지만 잠근다. 잔여 0 이 환각 0 을 보장하지는 않는다(과대 주장 금지).

  ★--manifest 를 함께 주면 한 걸음 더 간다: 근거 칸이 **봉인된 근거 매니페스트에 있는
    파일**을 가리켜야 통과한다. 이게 없으면 근거 칸에 "확인했다"라고만 적고도 통과한다 —
    즉 게이트가 글자 수만 센다. 매니페스트를 함께 주면 근거는 실제 파일이어야 하고, 그
    파일이 봉인 당시 그대로여야 한다(EZERagent_evidence.py 와 같은 구현을 공유한다).

입력 계약(엄격 — 관용 파싱 없음):
  마크다운 파이프 표가 유일 계약이다. 헤더는 `| 주장 | 판정 | 근거 |` 정확히 일치.
  구분 행 뒤 데이터 행 1개 이상. 각 행은 3필드.
  판정 어휘: 통과·보강·철회(해소 — 통과 방향) / 미통과(잔여 — 차단). 어휘 밖 = 스키마 위반.
  근거 필수: 통과·보강. (철회는 주장을 거둔 것이라 근거가 필요 없다.)
  표 밖 산문(요약 문단·헤딩)은 평가 대상이 아니다 — 요약에 판정 어휘가 섞여도 차단하지 않는다.

  근거 칸 형식: `경로`, `경로:줄`, `경로:줄-줄` 을 쉼표·공백으로 여러 개. --manifest 를 줄 때는
  이 중 적어도 하나가 매니페스트에 있어야 한다.

종료 코드:
  0  표 완비 · 미통과 0 · 근거 완비(그리고 --manifest 를 줬다면 근거가 봉인과 맞는다)
  2  잔여 미통과 1건+ 또는 통과·보강의 빈 근거 또는 매니페스트에 없는 근거 → 차단
  3  표 부재·헤더 불일치·3필드 미완비·미지 어휘·파일 부재·매니페스트 사용 불가 → 차단

사용:
    python3 EZERagent_factcheck.py check <보고서.md> [--manifest <m.json>] [--json]
    python3 EZERagent_factcheck.py --self-test
의존성: 파이썬 표준 라이브러리만(네트워크·LLM·점수 없음).
"""
import argparse
import json
import os
import re
import sys

FIELDS = ["주장", "판정", "근거"]
RESOLVED = {"통과", "보강", "철회"}  # 해소 판정 — 통과 방향
RESIDUAL = {"미통과"}  # 잔여 → exit 2
VOCAB = RESOLVED | RESIDUAL
NEED_SOURCE = {"통과", "보강"}  # 근거 필수(철회 제외)

EXIT_OK, EXIT_BLOCK, EXIT_SCHEMA = 0, 2, 3

_SEP = re.compile(r"^:?-+:?$")
# 근거 조각 끝에 붙은 줄 표기 `:12` · `:12-20` — 경로만 남기려고 떼어 낸다.
# (한 줄짜리 영리한 정규식으로 경로와 줄을 한 번에 가르려 하면 `docs/b.md:3-9` 에서 경로가
#  줄 표기까지 삼킨다 — 실측으로 걸렸다. 그래서 '끝에서 떼기'로 분명하게 쓴다.)
_LINE_SUFFIX = re.compile(r":\d+(?:-\d+)?$")


def _split(line):
    """마크다운 표 행 → 셀 목록(선행·후행 파이프 1개 제거)."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _is_sep(cells):
    return bool(cells) and all(_SEP.match(c) for c in cells)


def source_paths(cell):
    """근거 칸에서 경로만 뽑는다. `a.rs:10, b.md:3-9` → ['a.rs', 'b.md'].
    경로 모양이 아닌 조각(산문 '확인했다')은 버린다 — 그래서 --manifest 와 함께 쓰면
    산문만 적은 근거가 통과하지 못한다."""
    out = []
    for piece in re.split(r"[,\s]+", cell.strip()):
        if not piece:
            continue
        p = _LINE_SUFFIX.sub("", piece)
        # 경로라고 볼 최소 조건: 경로 구분자나 확장점이 있다(산문 낱말 배제).
        if "/" in p or "." in p:
            out.append(p.replace(os.sep, "/"))
    return out


def evaluate(text, manifest_paths=None):
    """순수 판정 — 원문 텍스트 → (exit_code, detail). 파일시스템 무접촉(밀폐).

    manifest_paths 가 주어지면 통과·보강 행의 근거가 그 집합의 경로를 적어도 하나
    가리켜야 한다(None 이면 근거 칸이 비지 않았는지만 본다)."""
    errors, residual, empty_src, unlisted = [], [], [], []
    rows = [_split(l) for l in text.splitlines() if l.strip().startswith("|")]
    data = [r for r in rows if not _is_sep(r)]

    if not data:
        errors.append(f"파이프 표 없음 — {FIELDS} 3필드 표 필수")
    else:
        if data[0] != FIELDS:
            errors.append(f"헤더 {data[0]} ≠ 계약 {FIELDS}")
        body = data[1:]
        if not body:
            errors.append("데이터 행 0 — 완결성 위반(판정 산출물 미완)")
        for i, r in enumerate(body):
            if len(r) != 3:
                errors.append(f"행{i} 셀수 {len(r)}≠3 — 3필드 미완비")
                continue
            _claim, verdict, source = r
            if verdict not in VOCAB:
                errors.append(f"행{i} 판정어휘 위반 {verdict!r} — {sorted(VOCAB)} 밖")
                continue
            if verdict in RESIDUAL:
                residual.append(i)
                continue
            if verdict not in NEED_SOURCE:
                continue
            if not source:
                empty_src.append(i)
                continue
            if manifest_paths is not None:
                paths = source_paths(source)
                if not any(p in manifest_paths for p in paths):
                    unlisted.append({"row": i, "근거": source, "뽑은 경로": paths})

    detail = {
        "data_rows": max(len(data) - 1, 0) if data else 0,
        "errors": errors,
        "residual_rows": residual,
        "empty_source_rows": empty_src,
        "unlisted_source_rows": unlisted,
    }
    if errors:
        return EXIT_SCHEMA, detail
    if residual or empty_src or unlisted:
        return EXIT_BLOCK, detail
    return EXIT_OK, detail


def _fail(code, msg, as_json):
    if as_json:
        print(json.dumps({"ok": False, "exit": code, "error": msg}, ensure_ascii=False))
    else:
        print(f"[게이트] {msg}", file=sys.stderr)
        print(f"gate: BLOCK(불완결) — exit {code}")
    return code


def cmd_check(a):
    if not os.path.isfile(a.report):
        return _fail(EXIT_SCHEMA, f"보고서 부재: {a.report}", a.json)
    try:
        with open(a.report, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        return _fail(EXIT_SCHEMA, f"보고서 읽기 실패: {a.report} ({e})", a.json)

    manifest_paths = None
    manifest_note = None
    if a.manifest:
        # 매니페스트 판독·대조는 EZERagent_evidence.py 와 **같은 구현**을 쓴다(두 도구에서
        # 규칙이 갈라지면 한쪽이 통과시킨 근거를 다른 쪽이 거부한다).
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        try:
            import EZERagent_evidence as ev
        except ImportError as e:
            return _fail(EXIT_SCHEMA, f"근거 매니페스트 모듈을 불러올 수 없다: {e}", a.json)
        try:
            manifest = ev.load_manifest(a.manifest)
        except ev.ManifestError as e:
            return _fail(EXIT_SCHEMA, f"근거 매니페스트를 쓸 수 없다: {e}", a.json)
        failures = ev.verify_manifest(manifest)
        if failures:
            lines = "; ".join(f"{p}({why})" for p, why, _ in failures)
            return _fail(
                EXIT_SCHEMA,
                f"근거 매니페스트가 봉인과 어긋난다 — 먼저 근거를 다시 봉인하라: {lines}",
                a.json,
            )
        manifest_paths = ev.manifest_declared_paths(manifest)
        manifest_note = {"manifest": a.manifest, "sealed_files": len(manifest_paths)}

    code, detail = evaluate(text, manifest_paths)
    report = {"ok": code == EXIT_OK, "exit": code, "file": a.report, **detail}
    if manifest_note:
        report.update(manifest_note)
    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for e in detail["errors"]:
            print(f"[스키마] {e}")
        if detail["residual_rows"]:
            print(f"[잔여]   미통과 데이터행 {detail['residual_rows']} — 차단")
        if detail["empty_source_rows"]:
            print(f"[근거]   통과·보강의 빈 근거 행 {detail['empty_source_rows']} — 차단")
        for u in detail["unlisted_source_rows"]:
            print(
                f"[근거]   행{u['row']} 의 근거가 봉인 매니페스트에 없다: {u['근거']!r} "
                f"(뽑은 경로 {u['뽑은 경로']}) — 차단"
            )
        verdict = {
            EXIT_OK: "GO(표 완비·미통과0·근거 완비)",
            EXIT_BLOCK: "BLOCK(잔여·근거 미비)",
            EXIT_SCHEMA: "BLOCK(불완결)",
        }[code]
        print(f"gate: {verdict} — exit {code}")
        if code:
            print("이 출력 외의 추론으로 팩트체크 완결을 선언하지 마라.")
    return code


def self_test():
    """밀폐 배터리 — 각 위반이 정확한 exit 로 잡히는지(파일시스템·전역상태 무접촉)."""
    H = "| 주장 | 판정 | 근거 |\n|---|---|---|\n"
    failures = []

    def want(name, text, expect, mpaths=None):
        code, _ = evaluate(text, mpaths)
        if code != expect:
            failures.append(f"{name}: exit={code} 기대={expect}")

    want("완비", H + "| 데몬 테스트 411건 통과 | 통과 | src/x.rs:10 |\n"
                    "| 수치 보강 | 보강 | docs/a.md |\n"
                    "| 틀린 주장 | 철회 |  |\n", EXIT_OK)
    want("잔여 미통과", H + "| x | 미통과 | y |\n", EXIT_BLOCK)
    want("통과 빈 근거", H + "| x | 통과 |  |\n", EXIT_BLOCK)
    want("보강 빈 근거", H + "| x | 보강 |   |\n", EXIT_BLOCK)
    want("철회는 근거 불요", H + "| x | 철회 |  |\n", EXIT_OK)
    want("표 없음", "근거는 확인했다.\n", EXIT_SCHEMA)
    want("헤더 불일치", "| 원문 | 판정 | 출처 |\n|---|---|---|\n| x | 통과 | y |\n", EXIT_SCHEMA)
    want("데이터 행 0", H, EXIT_SCHEMA)
    want("셀수 미달", H + "| x | 통과 |\n", EXIT_SCHEMA)
    want("미지 어휘", H + "| x | 아마도 | y |\n", EXIT_SCHEMA)
    want("표 밖 요약은 무시", H + "| x | 통과 | src/a.rs |\n\n11건 통과, 미통과 없음.\n", EXIT_OK)

    # --manifest 를 줄 때: 산문 근거는 통과하지 못하고, 매니페스트에 있는 경로만 통과한다.
    mp = {"src/a.rs", "docs/b.md"}
    want("봉인된 경로", H + "| x | 통과 | src/a.rs:12-20 |\n", EXIT_OK, mp)
    want("산문 근거", H + "| x | 통과 | 확인했다 |\n", EXIT_BLOCK, mp)
    want("봉인 밖 경로", H + "| x | 통과 | src/없는것.rs |\n", EXIT_BLOCK, mp)
    want("여러 근거 중 하나라도 봉인 안", H + "| x | 통과 | 확인했다, docs/b.md |\n", EXIT_OK, mp)

    # source_paths 의 추출 규칙
    if source_paths("src/a.rs:10, docs/b.md:3-9") != ["src/a.rs", "docs/b.md"]:
        failures.append(f"source_paths 추출 불일치: {source_paths('src/a.rs:10, docs/b.md:3-9')}")
    if source_paths("확인했다 그리고 맞다") != []:
        failures.append(f"산문에서 경로를 뽑았다: {source_paths('확인했다 그리고 맞다')}")

    for f in failures:
        print(f"FAIL {f}")
    print(f"self-test: {'전건 통과' if not failures else f'{len(failures)}건 실패'}")
    return 0 if not failures else 1


def main(argv=None):
    p = argparse.ArgumentParser(
        description="주장 팩트체크 게이트 — 근거 없는 통과와 남은 미통과를 기계로 떨어뜨린다"
    )
    p.add_argument("--self-test", action="store_true", help="밀폐 자기검증(무 I/O)")
    sub = p.add_subparsers(dest="cmd")
    c = sub.add_parser("check", help="보고서 표를 엄격 스키마로 검사")
    c.add_argument("report", help="주장 표가 든 마크다운 파일")
    c.add_argument("--manifest", help="봉인된 근거 매니페스트 — 근거가 이 안의 파일을 가리켜야 한다")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_check)

    a = p.parse_args(argv)
    if a.self_test:
        return self_test()
    if not getattr(a, "fn", None):
        p.print_usage(sys.stderr)
        return EXIT_SCHEMA
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
