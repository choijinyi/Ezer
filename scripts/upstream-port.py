#!/usr/bin/env python3
"""upstream(cys-terminal) → EZERagent 선별 포팅 도구.

왜 필요한가: EZERagent 는 cys-terminal 을 복사·리브랜딩한 제품이라 git 히스토리를
공유하지 않는다(merge 불가). upstream 이 계속 나아가 v0.15.2 가 됐고 EZERagent 는
v0.13.19 에 멈춰 있어, 모든 층에서 EZERagent 가 upstream 의 부분집합이다.
일괄 덮어쓰기는 EZERagent 고유 변경(종료 시 자동 재기동 억제·범용 보드 카탈로그)을
잃으므로, **파일 단위 선별 포팅**만이 길이다. 이 도구가 그 단일 경로다.

사용:
  upstream-port.py map  <파일...>      # 치환 결과를 stdout 으로 (검증용)
  upstream-port.py check                # 치환 지도 누락 검사(공유 파일 잔차 측정)
  upstream-port.py copy <상대경로...>   # upstream 경로 → EZERagent 로 치환 복사
  upstream-port.py plan <하위트리>      # 그 하위트리에서 아직 안 넘어온 파일 목록
"""
import os, re, subprocess, sys

UP = os.environ.get("UPSTREAM_DIR", "/home/user/idoforgod/cys-terminal")
EZ = os.environ.get("EZER_DIR", "/home/user/Ezer")

# ★순서가 계약이다 — 긴 토큰부터. cys 를 먼저 바꾸면 cysd·cysjavis 가 깨진다.
RULES = [
    ("CYSJAVIS", "EZERAGENT"), ("CYSJavis", "EZERagent"),
    ("CYSjavis", "EZERagent"), ("cysjavis", "EZERagent"),
    ("cys-terminal", "EZERagent"),
    ("CYS_", "EZERAGENT_"),
    ("javis_", "EZERagent_"),
    (r"\bcysd\b", "EZERagentd"),
    (r"\.cys\b", ".EZERagent"),
    (r"\bcys-", "EZERagent-"),
    # ★`_` 는 \b 기준으로 단어문자라 `cys_shquote`·`links_into_cys_bundle`·
    # `__cys_probe_begin_d__` 가 \bcys\b 로는 안 걸린다. 영숫자 경계로 다시 정의해
    # snake_case 한 조각으로 쓰인 cys 까지 잡는다(cysd·cysjavis 는 위에서 이미 소진).
    (r"(?<![A-Za-z0-9])cys(?![A-Za-z0-9])", "EZERagent"),
    (r"\bCys\b", "EZERagent"),
    (r"(?<![A-Za-z0-9])CYSD(?![A-Za-z0-9])", "EZERAGENTD"),
    (r"(?<![A-Za-z0-9])CYS(?![A-Za-z0-9])", "EZERAGENT"),
]
COMPILED = [(re.compile(p), r) for p, r in RULES]
# 치환 후에도 남으면 안 되는 흔적(지도 누락 탐지)
RESIDUE = re.compile(r"cysjavis|cys-terminal|CYS_|\bcysd\b|\bcys\b|\bjavis\b", re.I)

# ─────────────────────────────────────────────────────────────────────
# ★포팅 때 치환하면 안 되는 것 — EZERagent 가 의도적으로 갈라놓은 지점.
#   기계적 치환이 깨뜨리는 계약이라 파일마다 사람이 판단해야 한다.
#
# 1) JAVIS_* 환경변수 계층을 되살리지 말 것.
#    upstream 은 CYS_ → JAVIS_ → AITERM_ 3단 폴백이지만, EZERagent 는 리브랜딩 때
#    가운데 JAVIS_ 단을 **의도적으로 없앴다**(src/lib.rs:25-29 주석: "죽은 분기를
#    남겨 계약을 흐리지 않는다"). 2단(EZERAGENT_ → AITERM_)이 EZERagent 의 계약이다.
#    upstream 코드의 JAVIS_ 분기는 치환이 아니라 **삭제**가 정답이다.
#
# 2) AITERM_* 는 양쪽 공통 레거시다 — 그대로 둔다.
#
# 3) JAVIS-BENCH·JavisRadio 같은 산문 속 브랜드명은 문맥에 따라 판단한다.
#
# 4) 종료 시 OS 자동 재기동 억제(src/launchd.rs 의 bootout, src-tauri 의
#    suppress_daemon_autostart)는 **EZERagent 에만 있다**. upstream 은 아직
#    KeepAlive 뿐이므로, 그쪽 파일로 덮어쓰면 이 수정이 사라진다.
LEGACY_KEEP = ("JAVIS_", "AITERM_", "JAVIS-BENCH", "JavisRadio", "javis-learned")


def convert(text: str) -> str:
    for rx, rep in COMPILED:
        text = rx.sub(rep, text)
    return text


def map_path(rel: str) -> str:
    """upstream 상대경로 → EZERagent 상대경로."""
    rel = rel.replace("cysjavis-pack/", "EZERagent-pack/")
    head, tail = os.path.split(rel)
    tail = tail.replace("javis_", "EZERagent_").replace("cys-", "EZERagent-")
    if tail in ("cys.rs", "cys"):
        tail = "EZERagent.rs" if tail.endswith(".rs") else "EZERagent"
    if tail in ("cysd.rs", "cysd"):
        tail = "EZERagentd.rs" if tail.endswith(".rs") else "EZERagentd"
    return os.path.join(head, tail) if head else tail


def is_text(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return b"\0" not in f.read(8192)
    except OSError:
        return False


def git_files(root: str):
    out = subprocess.run(["git", "-C", root, "ls-files"], capture_output=True, text=True)
    return [l for l in out.stdout.splitlines() if l]


def cmd_check():
    """두 저장소에 다 있는 파일에 지도를 적용해 잔차를 측정한다."""
    ezset = set(git_files(EZ))
    worst = []
    for rel in git_files(UP):
        tgt = map_path(rel)
        if tgt not in ezset:
            continue
        p = os.path.join(UP, rel)
        if not is_text(p):
            continue
        try:
            conv = convert(open(p, encoding="utf-8", errors="replace").read())
        except OSError:
            continue
        left = len(RESIDUE.findall(conv))
        if left:
            worst.append((left, rel))
    worst.sort(reverse=True)
    print(f"공유 파일 중 치환 잔차가 남는 파일: {len(worst)}개")
    for n, rel in worst[:15]:
        print(f"  {n:5d}  {rel}")
    return 0 if not worst else 1


def cmd_plan(subtree: str):
    ezset = set(git_files(EZ))
    missing = [r for r in git_files(UP)
               if r.startswith(subtree) and map_path(r) not in ezset]
    for r in missing:
        print(f"{r}\t→\t{map_path(r)}")
    print(f"# {len(missing)} 개 미포팅", file=sys.stderr)
    return 0


def cmd_copy(rels):
    n = 0
    for rel in rels:
        src, tgt = os.path.join(UP, rel), os.path.join(EZ, map_path(rel))
        if not os.path.exists(src):
            print(f"✗ 원본 없음: {rel}", file=sys.stderr); continue
        os.makedirs(os.path.dirname(tgt), exist_ok=True)
        if is_text(src):
            try:
                raw = open(src, encoding="utf-8").read()
            except UnicodeDecodeError:
                open(tgt, "wb").write(open(src, "rb").read())
                os.chmod(tgt, os.stat(src).st_mode & 0o777)
                print(f"· UTF-8 아님 → 원본 그대로: {rel}", file=sys.stderr)
                n += 1
                continue
            data = convert(raw)
            open(tgt, "w", encoding="utf-8").write(data)
            left = RESIDUE.findall(data)
            if left:
                print(f"⚠ 잔차 {len(left)}건: {map_path(rel)}", file=sys.stderr)
        else:
            open(tgt, "wb").write(open(src, "rb").read())
        os.chmod(tgt, os.stat(src).st_mode & 0o777)
        n += 1
    print(f"{n} 개 복사", file=sys.stderr)
    return 0


def main():
    if len(sys.argv) < 2:
        print(__doc__); return 2
    c, rest = sys.argv[1], sys.argv[2:]
    if c == "check": return cmd_check()
    if c == "plan":  return cmd_plan(rest[0] if rest else "")
    if c == "copy":  return cmd_copy(rest)
    if c == "map":
        for r in rest:
            sys.stdout.write(convert(open(os.path.join(UP, r), encoding="utf-8").read()))
        return 0
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main())
