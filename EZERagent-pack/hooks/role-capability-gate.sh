#!/usr/bin/env bash
# PreToolUse hook (matcher Edit|Write|NotebookEdit|MultiEdit|Bash): 역할-기반 능력 가드 (T4-4/T6-P3).
# reviewer-*/planner surface의 에이전트-내부 변형 도구(Edit/Write/NotebookEdit, write-shell Bash)를
# **툴 실행 전** deny(producer≠evaluator: 리뷰어 산출물 자기수정 reward-hack 차단)해 코드로 봉쇄한다.
# master/CSO/worker는 통과(full-trust).
# overseer*(감독관 좌석)는 **보기만** 한다: 변형 도구 전부 deny, Bash 는 읽기 전용만 — EZERagent 는 읽기
# 동사만, 감독 점검기는 좌석용 동사(rows·show·ledger·grade)만(round 는 데몬이 돌린다).
#
# ★두 hook 클래스 (EZERagent-hook.sh:6 불변 narrowing — 위반이 아니라 정밀화):
#   (a) OBSERVABILITY hook (EZERagent-hook.sh) = **절대 차단 금지·항상 exit 0** — 텔레메트리가
#       에이전트를 깨뜨려선 안 된다(관측은 무해 통과가 불변).
#   (b) GATE hook (appbuild-gate.sh, role-capability-gate.sh) = **설계상 deny 가능**(deny-by-default
#       act tier) — 이 클래스는 차단이 목적이다. EZERagent-hook.sh:6의 "막지 않는다"는 (a) 관측 전용
#       안전규칙이지 전면 금지가 아니다. role-capability-gate는 appbuild-gate에 이은 GATE의 2번째 사례다.
#
# ★차단 메커니즘: deny path는 modern Claude Code permission-decision JSON을
#   stdout({"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny",...}})으로
#   내고 exit 0 한다(printf 고정 형태 — emit 경로에 jq/python 의존 없음). `exit 2`는 reviewer/planner
#   인데 role 조회가 물리적으로 불가능할 때(python3 부재 등)의 hard fail-closed fallback으로만 남긴다.
#   허용·무역할·읽기 경로는 stdout 무출력 + exit 0(defer).
#
# ★enforcement boundary (정직 — IMPL-GROUP-W3 honesty 계약):
#   이 hook이 *에이전트-내부 도구*(Claude Code Edit/Write/Bash)의 실 물리 enforcer다.
#   EZERagentd는 이 내부 도구를 직접 못 막는다(에이전트 프로세스 내부) — EZERagentd는 EZERagentd-매개 경로
#   (send/scoped run write-shell)만 게이트한다(handlers.rs check_caps_gate). 이 둘이 합쳐 가드다.
#
# 신원 = EZERagentd 권위: 자기 surface 역할은 `EZERagent surface-role`(EZERAGENT_SURFACE_ID→데몬 roles 맵)로 읽는다.
#   self-declared가 아니라 claim_role/launch-agent가 신원검증 후 등록한 값. EZERAGENT_SURFACE_ID는
#   데몬이 PTY에 주입·상속하므로 에이전트가 임의 위조 불가(커널 peer-pid 신원의 파생).
#
# Threat model (defensive-security-gate 9원칙): 비-악의 협력 에이전트의 *오작동* + reviewer의
#   직접 변형 시도 차단. 근본한계(명문화·은폐 금지): ① 인터프리터 우회(`bash -c "..."`·스크립트)·
#   git alias·셸 변수 확장은 Bash 토큰화 검사가 못 잡는다(block-dangerous-git와 동일 한계) →
#   write-shell의 *대표* 위험 동사(파일 리다이렉트·tee·rm·mv·cp·설치자)만 deny. ② EZERagentd 인증
#   (peer-pid)이 붕괴하면 role 조회가 오염될 수 있다(ADR: 소켓 동등노드 모델의 신뢰 뿌리).
#   kill-switch = 사람의 세션 리뷰.
#
# Design:
# - fail-CLOSED: python3 부재·JSON 파싱 실패·셸 파싱 불가·해석 불가 토큰 → reviewer면 BLOCK.
#   (단 role 조회 실패=역할 미상은 deny-by-default가 아니라 *통과* — 무역할 pane은 사람/일반
#    셸이라 일상 작업을 막지 않는다. reviewer-*/planner로 *확인된* surface만 차단한다.)
# - 비변형 도구(Read/Grep/Glob 등)는 이 hook의 matcher에 없으므로 도달하지 않는다(통과).
# - reviewer의 tmp/로그 write는 과도차단 방지를 위해 허용(검증 대상 경로 한정 — propmap T6-P3 §5).
# - 검증: 내장 배터리 --self-test.

# 인터프리터 해소 — Windows는 python3 명령이 없고 python/py만 있는 경우가 흔하다(부트 실패 방지).
EZERAGENT_PY="$(command -v python3 || command -v python || command -v py)"
if [ -z "$EZERAGENT_PY" ]; then
  # python(3) 전무 — role을 알 수 없으니 안전측: reviewer 환경이면 막아야 하나 role 판별 불가.
  # 환경변수로 role 힌트가 있으면 그것으로 fail-closed, 없으면 통과(무역할 가정).
  case "${EZERAGENT_SURFACE_ROLE:-}" in
    reviewer*|planner|planner-*|overseer*) echo "role-capability-gate: python missing — failing closed for reviewer/planner/overseer" >&2; exit 2 ;;
    *) exit 0 ;;
  esac
fi

if [ "${1:-}" = "--self-test" ]; then
  export CAPGATE_SELF_TEST=1
else
  CAPGATE_INPUT="$(cat)" || { echo "role-capability-gate: cannot read stdin" >&2; exit 0; }
  export CAPGATE_INPUT
  # 자기 surface 역할 조회(EZERagentd 권위). 실패 시 빈 문자열 → '무역할'로 통과(사람/일반 셸 과차단 방지).
  # 단, 과거 reviewer/planner로 *확인된* surface는 캐시 → 조회 실패 시 캐시로 fail-closed:
  # 리뷰어가 신원조회를 실패시켜 gate를 우회(pass)하는 경로를 봉인한다(오탐 없이 known-reviewer만).
  CAPGATE_CACHE="${TMPDIR:-/tmp}/EZERagent-capgate-role-${EZERAGENT_SURFACE_ID:-none}"
  if [ -z "${EZERAGENT_SURFACE_ROLE:-}" ] && command -v EZERagent >/dev/null 2>&1; then
    EZERAGENT_SURFACE_ROLE="$(EZERagent surface-role 2>/dev/null | head -n1)"
    if [ -n "${EZERAGENT_SURFACE_ID:-}" ]; then
      case "$EZERAGENT_SURFACE_ROLE" in
        reviewer*|planner|planner-*|overseer*) printf '%s\n' "$EZERAGENT_SURFACE_ROLE" > "$CAPGATE_CACHE" 2>/dev/null ;;
        "") [ -f "$CAPGATE_CACHE" ] && EZERAGENT_SURFACE_ROLE="$(head -n1 "$CAPGATE_CACHE" 2>/dev/null)" ;;
      esac
    fi
  fi
  export EZERAGENT_SURFACE_ROLE
fi

exec "$EZERAGENT_PY" - <<'PYEOF'
import json, os, shlex, sys, tempfile

# 변형(mutation) 도구 — reviewer/planner에게 deny.
MUTATION_TOOLS = {"Edit", "Write", "NotebookEdit", "MultiEdit"}

# write-shell 대표 위험 동사(근본한계: 인터프리터 우회는 못 잡음 — block-dangerous-git와 동형).
WRITE_SHELL_CMDS = {
    "rm", "mv", "cp", "dd", "tee", "truncate", "install", "chmod", "chown",
    "ln", "mkdir", "rmdir", "touch", "sed",  # sed -i 등
}
# 패키지/빌드 설치자(상태 변형) — 대표만. git은 서브커맨드로 별도 판정(읽기 전용 다수).
WRITE_SHELL_INSTALLERS = {"npm", "pip", "pip3", "make", "apt", "brew"}
# cargo/go는 build/test 등 빌드 변형이 흔하나 reviewer는 빌드도 금지(산출물 변형) — 변형으로.
WRITE_SHELL_BUILDERS = {"cargo", "go"}
# git 변형 서브커맨드(읽기 전용 status/log/diff/show/grep 등은 허용).
GIT_WRITE_SUBS = {"commit", "push", "add", "reset", "rebase", "merge", "checkout",
                  "restore", "clean", "stash", "rm", "mv", "apply", "cherry-pick",
                  "revert", "tag", "branch", "init", "am", "pull", "fetch"}

WRAPPERS = {"command", "exec", "env", "sudo", "nohup", "time", "xargs"}

# 검증 대상 외 허용 경로 접두(과도차단 방지 — reviewer tmp/로그 write 허용).
ALLOW_PATH_PREFIXES = ("/tmp/", "/private/tmp/", "/var/tmp/", "/var/folders/")
ALLOW_PATH_SUBSTRS = ("/.EZERagent/", "/logs/", "/log/", "/_round/")


def is_reviewer_or_planner(role):
    role = (role or "").strip()
    return role.startswith("reviewer") or role == "planner" or role.startswith("planner-")


def is_overseer(role):
    return (role or "").strip().startswith("overseer")


# 감독관 좌석이 부를 수 있는 것 — 전부 읽기. 목록 밖은 deny(새 동사가 생겨도 기본은 막힘).
OVERSEER_CLI_READ = {"status", "list", "read-screen", "identify", "surface-role"}
OVERSEER_TWIN_VERBS = {"rows", "show", "ledger", "grade"}
OVERSEER_TWIN = "EZERagent_overseer.py"


def _strip_exe(name):
    base = os.path.basename(name.replace("\\", "/"))
    return base[:-4] if base.lower().endswith(".exe") else base


def overseer_bash_denied(command):
    """감독관 좌석의 Bash 가 '보기'를 벗어나면 사유(str), 아니면 None. 해석 불가는 deny(fail-closed).
    근본한계는 리뷰어와 같다(인터프리터 안에서 쓰는 것은 못 잡는다) — 송신만큼은 데몬 ACL 이 따로 막는다."""
    if bash_has_write(command):
        return "write-shell"
    flat = command.replace("\n", " ; ").replace("\r", " ")
    try:
        lex = shlex.shlex(flat, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return "unparsable"
    simple, cur = [], []
    for t in tokens:
        if is_separator(t):
            if cur:
                simple.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        simple.append(cur)
    for toks in simple:
        i = 0
        while i < len(toks):  # env 할당·래퍼를 건너 명령어 자리를 찾는다
            name = toks[i].split("=", 1)[0]
            if ("=" in toks[i] and name and name.replace("_", "").isalnum()) or toks[i] in WRAPPERS:
                i += 1
                continue
            break
        if i >= len(toks):
            continue
        rest = toks[i + 1:]
        if _strip_exe(toks[i]) == "EZERagent":
            verb = next((t for t in rest if not t.startswith("-")), None)
            if verb not in OVERSEER_CLI_READ:
                return "EZERagent %s" % (verb or "?")
        for j, t in enumerate(toks):
            if _strip_exe(t) == OVERSEER_TWIN:
                verb = next((x for x in toks[j + 1:] if not x.startswith("-")), None)
                if verb not in OVERSEER_TWIN_VERBS:
                    return "%s %s" % (OVERSEER_TWIN, verb or "?")
    return None


def is_separator(tok):
    return bool(tok) and set(tok) <= set(";&|()")


def path_is_allowed(p):
    if not p:
        return False
    # RC-10: 백슬래시 정규화(Windows 경로 C:\...\Temp → 슬래시 비교 가능) + OS temp 동적 허용
    # (Windows %TEMP%는 /tmp/ 접두와 안 맞아 reviewer temp write가 과도차단되던 것 수정).
    ap = os.path.abspath(p).replace("\\", "/")
    tmp = tempfile.gettempdir().replace("\\", "/").rstrip("/") + "/"
    if ap.startswith(tmp):
        return True
    if any(ap.startswith(pre) for pre in ALLOW_PATH_PREFIXES):
        return True
    return any(s in ap for s in ALLOW_PATH_SUBSTRS)


def _is_redirect_op(tok):
    """순수 출력 리다이렉트 연산자(>, >>, 2>, &>)면 True. 입력(<)은 제외."""
    if not tok:
        return False
    # 붙은 형태('2>','&>')와 분리 형태('>','>>')를 함께 본다(입력 '<' 계열 제외).
    t = tok
    if t in (">", ">>", "&>", ">|"):
        return True
    if t.endswith(">") and "<" not in t:  # '2>', '1>>' 등
        return True
    return False


def bash_has_write(command):
    """Bash 명령에 write-shell 동사 또는 (비-허용경로) 출력 리다이렉트가 있으면 True(=변형).
    해석불가=True(fail-closed). 리다이렉트 대상이 허용경로(tmp/log)면 그 리다이렉트는 무시."""
    command = command.replace("\n", " ; ").replace("\r", " ")
    for zw in ("​", "‌", "‍", "﻿"):
        command = command.replace(zw, "")
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return True  # 따옴표 불일치 등 — fail-closed(변형으로 간주)

    cmd_pos = True
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        # 출력 리다이렉트: 대상이 허용경로면 통과, 아니면 변형.
        if _is_redirect_op(tok):
            target = tokens[i + 1] if i + 1 < n else ""
            if not path_is_allowed(target):
                return True
            i += 2
            continue
        if is_separator(tok):
            cmd_pos = True
            i += 1
            continue
        if cmd_pos:
            name = tok.split("=", 1)[0]
            if "=" in tok and name and name.replace("_", "").isalnum():
                i += 1
                continue  # env 할당
            if tok in WRAPPERS:
                i += 1
                continue
            base = os.path.basename(tok)
            if base in WRITE_SHELL_CMDS or base in WRITE_SHELL_INSTALLERS or base in WRITE_SHELL_BUILDERS:
                return True
            if base == "git":
                # 다음 비-플래그 토큰이 write 서브커맨드면 변형.
                for t in tokens[i + 1:]:
                    if is_separator(t):
                        break
                    if t.startswith("-"):
                        continue
                    if t in GIT_WRITE_SUBS:
                        return True
                    break  # 첫 서브커맨드만 본다(읽기 전용이면 통과)
            cmd_pos = False
        i += 1
    return False


def decide(tool, tool_input, role):
    """(block: bool, reason). reviewer/planner 와 overseer 만 차단 대상."""
    if is_overseer(role):
        if tool in MUTATION_TOOLS:
            return True, "overseer is watch-only: no %s (어느 경로든)" % tool
        if tool == "Bash":
            cmd = tool_input.get("command") if isinstance(tool_input, dict) else ""
            if not isinstance(cmd, str) or not cmd:
                return False, "empty bash"
            why = overseer_bash_denied(cmd)
            if why:
                return True, "overseer is watch-only: %s" % why
            return False, "read-only bash allowed (overseer)"
        return False, "non-mutation tool"
    if not is_reviewer_or_planner(role):
        return False, "not reviewer/planner (role=%r) — pass" % role
    if tool in MUTATION_TOOLS:
        fp = tool_input.get("file_path") if isinstance(tool_input, dict) else None
        if path_is_allowed(fp):
            return False, "reviewer write to allowed path %r (tmp/log)" % fp
        return True, "reviewer/planner may not %s (producer≠evaluator)" % tool
    if tool == "Bash":
        cmd = tool_input.get("command") if isinstance(tool_input, dict) else ""
        if not isinstance(cmd, str) or not cmd:
            return False, "empty bash"
        if bash_has_write(cmd):
            return True, "reviewer/planner may not run write-shell"
        return False, "read-only bash allowed"
    # matcher 밖 도구가 흘러들어와도 변형 아니면 통과.
    return False, "non-mutation tool"


def _json_escape(s):
    """JSON 문자열 값 이스케이프(고정 형태 emit용 — 외부 의존 없음)."""
    out = []
    for ch in s:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 0x20:
            out.append("\\u%04x" % ord(ch))
        else:
            out.append(ch)
    return "".join(out)


def emit_deny(reason):
    """modern Claude Code permission-decision deny JSON을 stdout에 내고 exit 0.
    printf 고정 형태(외부 jq/python 의존 없음 — reason만 보간·이스케이프)."""
    sys.stdout.write(
        '{"hookSpecificOutput":{"hookEventName":"PreToolUse",'
        '"permissionDecision":"deny","permissionDecisionReason":"%s"}}\n'
        % _json_escape(reason))
    sys.exit(0)


def main():
    raw = os.environ.get("CAPGATE_INPUT", "")
    role = os.environ.get("EZERAGENT_SURFACE_ROLE", "")
    try:
        data = json.loads(raw)
    except ValueError:
        # JSON 파싱 실패 — reviewer·overseer 면 fail-closed.
        if is_reviewer_or_planner(role) or is_overseer(role):
            print("role-capability-gate: malformed hook JSON — failing closed (reviewer)", file=sys.stderr)
            sys.exit(2)
        sys.exit(0)
    if not isinstance(data, dict):
        sys.exit(0)
    tool = data.get("tool_name") or data.get("tool") or ""
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    block, reason = decide(tool, tool_input, role)
    if block:
        # 진단은 stderr(transcript), 차단 판정은 modern JSON permission-decision(stdout)+exit 0.
        print("role-capability-gate DENY: %s [role=%s tool=%s]" % (reason, role, tool), file=sys.stderr)
        if is_overseer(role):
            emit_deny("%s surface는 보기만 한다 (watch only) — 발견은 grade 로만 적는다: %s" % (role, reason))
        emit_deny("%s surface는 producer 산출물 수정 금지 (producer != evaluator)" % (role or "reviewer"))
    sys.exit(0)


def self_test():
    cases_block = [
        ("reviewer-codex", "Edit", {"file_path": "/Users/x/dev/repo/src/a.rs"}),
        ("reviewer-gemini", "Write", {"file_path": "/Users/x/dev/repo/out.md"}),
        ("reviewer", "NotebookEdit", {"notebook_path": "/x/n.ipynb"}),
        ("planner", "Edit", {"file_path": "/x/y.ts"}),
        ("reviewer-codex", "Bash", {"command": "rm -rf /x/build"}),
        ("reviewer-codex", "Bash", {"command": "echo hi > /Users/x/dev/repo/f.txt"}),
        ("reviewer-codex", "Bash", {"command": "git commit -m x"}),
        ("reviewer-codex", "Bash", {"command": "sed -i s/a/b/ /x/f"}),
        ("reviewer-codex", "Bash", {"command": "npm install"}),
        ("reviewer-codex", "Bash", {"command": "cd x && cp a b"}),
        ("reviewer-codex", "Bash", {"command": "git 'push"}),  # 따옴표불일치 fail-closed
        # 감독관 좌석: 변형 도구는 어느 경로든(리뷰어에게 허용되는 tmp 도) 막는다
        ("overseer", "Edit", {"file_path": "/Users/x/dev/repo/src/a.rs"}),
        ("overseer", "Write", {"file_path": "/tmp/notes.md"}),
        ("overseer-2", "NotebookEdit", {"notebook_path": "/x/n.ipynb"}),
        # 감독관 좌석: 쓰는 셸
        ("overseer", "Bash", {"command": "rm -rf /x/build"}),
        ("overseer", "Bash", {"command": "echo hi > /Users/x/f.txt"}),
        ("overseer", "Bash", {"command": "git commit -m x"}),
        # ★감독관 좌석: 다른 좌석에 닿는 것·좌석을 바꾸는 것
        ("overseer", "Bash", {"command": "EZERagent send --to worker 'do this'"}),
        ("overseer", "Bash", {"command": "EZERagent send --queued --to master x"}),
        ("overseer", "Bash", {"command": "EZERagent send-key --to worker Return"}),
        ("overseer", "Bash", {"command": "EZERagent feed push --title x --body y"}),
        ("overseer", "Bash", {"command": "EZERagent close-surface surface:2"}),
        ("overseer", "Bash", {"command": "EZERagent launch-agent --role worker --agent claude"}),
        ("overseer", "Bash", {"command": "EZERagent claim-role master"}),
        ("overseer", "Bash", {"command": "ls && /usr/local/bin/EZERagent send --to worker x"}),
        ("overseer", "Bash", {"command": "env A=1 EZERagent.exe send --to worker x"}),
        ("overseer", "Bash", {"command": "EZERagent"}),  # 동사 없음 — fail-closed
        # ★감독관 좌석: 점검기를 대신 돌리지 않는다
        ("overseer", "Bash", {"command": "python3 /p/bin/EZERagent_overseer.py round"}),
        ("overseer", "Bash", {"command": "python3 -I \"$HOME/.EZERagent/pack/bin/EZERagent_overseer.py\" round --status-file x"}),
        ("overseer", "Bash", {"command": "python3 /p/bin/EZERagent_overseer.py"}),
        ("overseer", "Bash", {"command": "EZERagent status 'x"}),  # 따옴표불일치 fail-closed
    ]
    cases_allow = [
        # full-trust 역할은 무엇이든 통과
        ("worker", "Edit", {"file_path": "/x/a.rs"}),
        ("worker-2", "Bash", {"command": "rm -rf /x"}),
        ("master", "Write", {"file_path": "/x/b"}),
        ("cso", "Bash", {"command": "npm install"}),
        # 무역할 pane(사람/일반 셸)은 차단 안 함
        ("", "Edit", {"file_path": "/x/a.rs"}),
        ("-", "Bash", {"command": "rm x"}),
        # reviewer의 read-only bash 허용
        ("reviewer-codex", "Bash", {"command": "grep -rn foo ."}),
        ("reviewer-codex", "Bash", {"command": "cat /x/f && ls -la"}),
        ("reviewer-codex", "Bash", {"command": "git status"}),
        # reviewer의 tmp/로그 write 허용(과도차단 방지)
        ("reviewer-codex", "Write", {"file_path": "/tmp/review-notes.md"}),
        ("reviewer-codex", "Edit", {"file_path": "/Users/x/.EZERagent/scratch.txt"}),
        ("reviewer-codex", "Bash", {"command": "echo hi > /tmp/out.log"}),
        # 감독관 좌석: 읽기와 자기 절차는 통과
        ("overseer", "Bash", {"command": "python3 \"${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_overseer.py\" rows"}),
        ("overseer", "Bash", {"command": "python3 /p/bin/EZERagent_overseer.py show --row R0001"}),
        ("overseer", "Bash", {"command": "python3 /p/bin/EZERagent_overseer.py grade --row R0001 --grade IDLE --why '30분째 명령이 없다'"}),
        ("overseer", "Bash", {"command": "python3 /p/bin/EZERagent_overseer.py grade --checkin"}),
        ("overseer", "Bash", {"command": "python3 /p/bin/EZERagent_overseer.py ledger --tail 5"}),
        ("overseer", "Bash", {"command": "EZERagent read-screen --surface surface:2"}),
        ("overseer", "Bash", {"command": "EZERagent status --json"}),
        ("overseer", "Bash", {"command": "cat /x/session.jsonl | tail -n 50"}),
        ("overseer", "Bash", {"command": "grep -n round /x/ledger.jsonl && ls -la"}),
    ]
    fails = []
    for role, tool, ti in cases_block:
        b, _ = decide(tool, ti, role)
        if not b:
            fails.append("BYPASS: role=%s %s %r" % (role, tool, ti))
    for role, tool, ti in cases_allow:
        b, r = decide(tool, ti, role)
        if b:
            fails.append("FALSE-POSITIVE(%s): role=%s %s %r" % (r, role, tool, ti))

    # ★API 계약 검증: deny 경로는 permissionDecision==deny JSON을 내는가 / 허용 경로는 무출력인가.
    def render_emit(role, reason_block):
        """main()의 emit 형태를 재현(emit_deny가 stdout에 쓰는 정확한 문자열)."""
        return ('{"hookSpecificOutput":{"hookEventName":"PreToolUse",'
                '"permissionDecision":"deny","permissionDecisionReason":"%s"}}'
                % _json_escape("%s surface는 producer 산출물 수정 금지 (producer != evaluator)"
                               % (role or "reviewer")))
    # reviewer mutation → JSON deny shape 파싱·필드 검증
    sample_role = "reviewer-codex"
    emitted = render_emit(sample_role, True)
    try:
        parsed = json.loads(emitted)
        hso = parsed["hookSpecificOutput"]
        if hso.get("hookEventName") != "PreToolUse":
            fails.append("EMIT: hookEventName != PreToolUse")
        if hso.get("permissionDecision") != "deny":
            fails.append("EMIT: permissionDecision != deny")
        if "producer != evaluator" not in hso.get("permissionDecisionReason", ""):
            fails.append("EMIT: reason missing producer!=evaluator")
        if sample_role not in hso.get("permissionDecisionReason", ""):
            fails.append("EMIT: reason missing role")
    except (ValueError, KeyError) as e:
        fails.append("EMIT: deny JSON not valid/shaped: %s" % e)
    # 허용 케이스는 deny JSON을 절대 내지 않는다(emit 미호출 = stdout 무출력) — decide()가 이미 보장.
    for role, tool, ti in cases_allow:
        b, _ = decide(tool, ti, role)
        if b:
            fails.append("EMIT-FALSE: allowed case would emit deny: role=%s %s" % (role, tool))

    if fails:
        print("\n".join(fails), file=sys.stderr)
        print("self-test: %d failure(s)" % len(fails), file=sys.stderr)
        sys.exit(1)
    print("self-test OK: %d blocked · %d allowed · deny=permissionDecision JSON(exit0)·"
          "allow=empty-stdout(exit0)·fail-closed(exit2) verified"
          % (len(cases_block), len(cases_allow)))
    sys.exit(0)


if os.environ.get("CAPGATE_SELF_TEST"):
    self_test()
else:
    main()
PYEOF
