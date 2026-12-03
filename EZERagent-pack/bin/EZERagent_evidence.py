#!/usr/bin/env python3
"""EZERagent_evidence.py — 근거 매니페스트.

무엇을 위한 도구인가:
  CLAUDE.md 품질 게이트의 "출처·근거 없는 단정 금지"는 근거를 **적어 두는 것만으로는** 지켜지지
  않는다. 인용한 파일이 그 뒤에 바뀌었는지, 애초에 있었는지를 아무도 다시 보지 않기 때문이다.
  이 도구는 인용한 근거 파일의 {경로, SHA-256, 크기, 줄수}를 봉인해 두고, 나중에 그 봉인을
  실제 파일과 대조한다. 하나라도 어긋나면 통과시키지 않는다(fail-closed).

  사전등록(EZERagent_prereg.py)이 "무엇을 통과로 볼지"를 미리 못박는다면, 이 도구는 "그 판단에
  쓴 근거가 그때 그 내용이었는지"를 뒤에 증명한다.

보장하는 것:
  · generate 는 없는 파일을 만나면 즉시 실패한다(exit 1) — 유령 근거가 봉인되지 않는다.
  · check 는 존재와 SHA-256 을 둘 다 본다. 빈 매니페스트는 거부한다(근거 0건을 통과로 쓰는
    공허한 게이트 차단).
  · 쓰기는 임시 파일 뒤 교체 — 반쯤 쓰인 매니페스트가 남지 않는다.
  · 경로는 **EZERAGENT_ROOT 기준 상대경로**로 적는다(루트 밖 파일만 절대경로). 절대경로로
    적으면 다른 체크아웃·다른 기계에서 매니페스트가 통째로 쓸모없어진다 — 근거는 대개 저장소
    안의 파일이라 이 차이가 실제로 갈린다.

저장: 경로를 호출자가 정한다(--out). 관례는 $EZERAGENT_ROOT/_round/evidence/<주제>.json.

exit: 0 ok · 1 실패(부재·해시 불일치·빈 근거) · 2 사용법·입력 오류 · 3 매니페스트 없음
"""
import argparse
import hashlib
import json
import os
import sys
import time

ROOT = os.environ.get("EZERAGENT_ROOT") or os.getcwd()  # 개인경로 하드코딩 금지(pack scan gate)

EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_NOTFOUND = 0, 1, 2, 3


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _rel_or_abs(abspath):
    """루트 안이면 루트 기준 상대경로, 밖이면 절대경로. 상대경로는 항상 '/' 구분자로 적는다
    (윈도우에서 만든 매니페스트를 유닉스에서 대조할 수 있게).

    ★양쪽을 realpath 로 펴서 비교한다. macOS 의 /var 는 /private/var 로 가는 심볼릭 링크라,
    펴지 않으면 루트 안의 파일이 '루트 밖'으로 판정돼 절대경로로 적힌다(같은 코드가 OS 마다
    다르게 동작하는 것이 더 나쁘다)."""
    try:
        rel = os.path.relpath(os.path.realpath(abspath), os.path.realpath(ROOT))
    except ValueError:  # 윈도우: 드라이브가 다르면 상대경로가 없다
        return abspath, False
    if rel.startswith(os.pardir + os.sep) or rel == os.pardir:
        return abspath, False
    return rel.replace(os.sep, "/"), True


def _resolve(entry):
    """매니페스트 항목의 실제 경로. relative=True 면 지금의 ROOT 기준으로 다시 푼다."""
    p = entry.get("path")
    if not isinstance(p, str) or not p:
        return None
    if entry.get("relative"):
        return os.path.join(ROOT, p.replace("/", os.sep))
    return p


def cmd_generate(a):
    entries = []
    missing = []
    seen = set()
    for raw in a.files:
        ap = os.path.abspath(raw)
        if ap in seen:  # 같은 파일을 두 번 세면 file_count 가 근거의 수를 속인다
            continue
        seen.add(ap)
        if not os.path.isfile(ap):
            missing.append(raw)
            continue
        path, relative = _rel_or_abs(ap)
        with open(ap, "rb") as f:
            line_count = sum(1 for _ in f)
        entries.append(
            {
                "path": path,
                "relative": relative,
                "sha256": _sha256_file(ap),
                "size_bytes": os.path.getsize(ap),
                "line_count": line_count,
            }
        )
    if missing:
        for m in missing:
            print(f"실패(1): 근거 파일이 없다 — {m}", file=sys.stderr)
        return EXIT_FAIL
    if not entries:
        print("실패(1): 봉인할 근거가 없다 — 근거 0건은 통과로 쓸 수 없다", file=sys.stderr)
        return EXIT_FAIL

    manifest = {
        "kind": "evidence-manifest",
        "version": 1,
        "generated_at": _now(),
        "root": ROOT,
        "file_count": len(entries),
        "files": sorted(entries, key=lambda e: e["path"]),
    }
    out = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = f"{out}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, out)
    print(
        json.dumps({"generate": "ok", "out": out, "file_count": len(entries)}, ensure_ascii=False)
    )
    return EXIT_OK


class ManifestError(Exception):
    """매니페스트 자체를 쓸 수 없는 경우(부재·판독 실패·모양 위반). `code` 가 exit code 다."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def load_manifest(path):
    """매니페스트를 판독한다. 쓸 수 없는 모양이면 ManifestError. 팩트체크 게이트도 이 함수를
    쓴다 — 매니페스트 판독 규칙이 두 도구에서 갈라지지 않게 한 곳에 둔다."""
    try:
        with open(path, encoding="utf-8") as f:
            manifest = json.load(f)
    except FileNotFoundError as e:
        raise ManifestError(EXIT_NOTFOUND, f"없음: {path}") from e
    except json.JSONDecodeError as e:
        raise ManifestError(EXIT_USAGE, f"매니페스트 JSON 판독 실패: {e}") from e
    if not isinstance(manifest, dict):
        raise ManifestError(EXIT_USAGE, "매니페스트는 JSON 객체여야 한다")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise ManifestError(
            EXIT_FAIL,
            "매니페스트에 근거가 없다 — 근거 0건을 통과로 쓰는 공허한 게이트는 거부한다",
        )
    return manifest


def verify_manifest(manifest):
    """봉인과 실제 파일을 대조해 실패 목록 [(적힌 경로, 사유, 지금 해시)] 을 돌려준다."""
    failures = []
    for ent in manifest.get("files", []):
        if not isinstance(ent, dict):
            failures.append(("(항목이 객체가 아니다)", "모양 위반", None))
            continue
        path = _resolve(ent)
        want = ent.get("sha256")
        if not path or not os.path.isfile(path):
            failures.append((ent.get("path"), "없어졌다", None))
            continue
        if not isinstance(want, str) or not want:
            failures.append((ent.get("path"), "봉인 해시가 없다", None))
            continue
        got = _sha256_file(path)
        if got != want:
            failures.append((ent.get("path"), "내용이 바뀌었다", got))
    return failures


def manifest_declared_paths(manifest):
    """매니페스트에 적힌 경로 집합(적힌 그대로 · 상대경로는 '/' 구분자)."""
    return {
        e["path"]
        for e in manifest.get("files", [])
        if isinstance(e, dict) and isinstance(e.get("path"), str)
    }


def cmd_check(a):
    try:
        manifest = load_manifest(a.manifest)
    except ManifestError as e:
        prefix = "실패(1)" if e.code == EXIT_FAIL else "오류"
        print(f"{prefix}: {e}", file=sys.stderr)
        return e.code
    files = manifest["files"]
    failures = verify_manifest(manifest)
    print(
        json.dumps(
            {
                "check": a.manifest,
                "file_count": len(files),
                "pass": not failures,
                "failures": len(failures),
            },
            ensure_ascii=False,
        )
    )
    if failures:
        for path, why, got in failures:
            detail = f" (지금 해시 {got})" if got else ""
            print(f"실패(1): {why} — {path}{detail}", file=sys.stderr)
        return EXIT_FAIL
    return EXIT_OK


def main(argv=None):
    p = argparse.ArgumentParser(
        description="근거 매니페스트 — 인용한 파일의 존재·내용을 봉인하고 뒤에 대조한다(fail-closed)"
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("generate", help="파일 목록 → 매니페스트(경로·SHA-256·크기·줄수 봉인)")
    c.add_argument("--files", nargs="+", required=True, help="근거 파일 경로 목록")
    c.add_argument("--out", required=True, help="출력 매니페스트 경로")
    c.set_defaults(fn=cmd_generate)

    c = sub.add_parser("check", help="매니페스트 대조 — 존재·SHA-256 일치(불일치=exit 1)")
    c.add_argument("manifest")
    c.set_defaults(fn=cmd_check)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
