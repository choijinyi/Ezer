#!/usr/bin/env python3
"""EZERagent_overseer.py — 감독 점검기(감독관 좌석의 코드 쌍둥이).

무엇을 위한 도구인가:
  한 레인(본부 또는 부서)의 좌석들이 일하고 있는지를 정해진 주기로 **기록만 보고** 판정한다.
  보기만 한다 — 지시하지 않고, 고치지 않고, 창을 누르지 않고, 키를 보내지 않는다. 쓰는 곳은
  자기 원장과 발견 파일뿐이다.

  데몬에는 이미 죽은 좌석 복구·무출력 알림이 있다. 그것들은 '그 순간'의 사건이다. 이 점검기는
  그 위에 **시간에 걸친 판정과 기록**을 둔다: 몇 회차째 멈춰 있는가, 그 사실을 누가 언제 알았는가,
  그리고 아무 일도 없었던 회차에도 "봤다"는 줄이 남는가.

회차(round)가 하는 일:
  1) 레인의 상태 스냅샷(`EZERagent status --json`)과 명부(topology.json)를 읽는다.
  2) 코드가 정할 수 있는 것을 정한다(아래 판정).
  3) 임계값을 넘겨 지속된 것은 발견(finding)으로 올리고 증거를 발견 파일에 **전부** 남긴다.
  4) 원장에 한 줄을 쓴다 — 깨끗한 회차도 쓴다. 본 좌석 수를 숫자로 적는다.
     ★이 줄이 없으면 "이상 없음"과 "점검을 안 돌림"이 구별되지 않는다.

판정(코드가 정하는 것 — 전부 STOPPED 계열):
  · dead      좌석의 셸이 끝났거나, 에이전트가 죽은 채 셸만 남았다.
  · vanished  명부(topology)에 있어야 할 역할인데 살아 있는 좌석이 없다(의도적으로 닫은 역할은
              묘비에 있으므로 제외).
  · deaf      전달 대기 중인 메시지가 쌓인 채 빠지지 않는다(운영자가 큐를 멈춘 경우는 제외).
  dead 와 vanished 는 한 에피소드(down:<역할>)로 묶는다 — 죽은 좌석은 곧 데몬에 회수돼
  '사라짐'으로 바뀌는데, 이름이 바뀔 때마다 시계를 0 으로 돌리면 영영 임계값을 넘기지 못한다.
  한 번 본 것으로 올리지 않는다. 처음 본 시각을 기억해 두고 임계값을 넘겨 **지속**될 때 올린다 —
  데몬의 자동 복구가 먼저 끝나는 일시적 사건으로 알림을 쏟아 내지 않기 위해서다.

세션 기록 판정(좌석의 대화 기록에서 Bash 명령을 읽는다 — Claude 세션 기록만):
  · sha-mismatch   (FALSE_REPORT · 코드가 정한다) 좌석이 보낸 보고에 "<경로> … sha256:<해시>" 가
                   있는데 그 파일의 실제 해시가 다르고, 파일이 보고 뒤로 바뀌지 않았다.
                   보고 뒤에 파일이 바뀌었으면 판단하지 않는다(그때는 좌석용 행).
  · erased-verify  (SLOPPY · 코드가 센다) 검증 명령(테스트·빌드·린트)을 **실행하면서** 그 출력을
                   버리거나(`>/dev/null`) 실패를 삼켰다(`|| true`). 명령의 구조로 판정한다 —
                   검증 명령 이름이 인자·문자열·here-doc 안에 있을 뿐이면 세지 않는다. 일반
                   명령의 `2>/dev/null` 도 세지 않는다. 오탐이 섞인 숫자는 아무도 보지 않는다.
  새로 본 좌석은 **지금부터** 본다(지난 기록을 소급해 뒤지지 않는다). 읽은 자리는 기억해 두어
  같은 줄을 두 번 판정하지 않는다.

좌석에 넘기는 것(코드가 정하지 않는 것):
  · idle-suspect  "일하는 중"이라고 자기보고했는데 오래 조용한 좌석. 놀고 있는지, 긴 생각 중인지는
                  기록을 읽어야 알 수 있다 — 코드가 단정하지 않고 감독관 좌석이 읽을 행(row)으로 둔다.
                  부름을 받아야 움직이는 역할(cso·reviewer-*·overseer*)은 조용한 것이 정상이라 뺀다.
  · claim-path-absent  보고에 적은 경로가 없다. 지웠다는 보고일 수도 있어 코드가 거짓이라 단정하지
                       않는다.
  · sha-unjudged       해시 주장이 있으나 파일이 없거나 보고 뒤에 바뀌어 대조할 수 없다.

전달(등급별 경로는 코드에 고정 — 설정으로 끌 수 없다):
  NOW   STOPPED·FALSE_REPORT — 발견되는 회차에 한 통. 멈춤이 이어지면 지속 시간이 배가 될 때
        다시 알린다(에피소드당 최대 3통).
  DAILY SLOPPY 건수 — 날이 바뀐 뒤 첫 회차에 받는 곳마다 한 줄.
  받는 곳: 직원(worker·reviewer·cso)에 대한 발견 → 이 레인의 대표. 대표에 대한 발견 → 본부 대표
        (본부 레인이면 오너의 승인 피드). 대표 좌석이 지금 멈춰 있거나 전달에 실패하면 한 단계 위로.
        ★감시 대상이 자기에 대한 보고를 거를 수 없게 한다.
  한 회차에 받는 곳마다 한 통으로 묶는다. 점검기가 좌석에 닿는 경로는 이 전달 하나뿐이다.

저장: <감독 디렉터리>/ledger.jsonl · state.json · findings/F0001.json
  감독 디렉터리 = $EZERAGENT_OVERSEER_DIR, 없으면 <팩>/round/overseer (팩은 레인마다 따로라
  레인별로 자연히 갈린다). 원장은 봉인 사슬이다(EZERagent_ledger.py).

exit: 0 ok · 1 회차 실패(원장에 실패 줄을 남긴다)·없는 발견 · 2 사용법 · 3 원장 무결성 실패
"""
import argparse
import datetime
import fnmatch
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import EZERagent_ledger as ledger  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_LEDGER = 0, 1, 2, 3

STOPPED_KINDS = ("dead", "vanished", "deaf")


# ───────────────────────── 경로·설정 ─────────────────────────

def pack_dir():
    return os.environ.get("EZERAGENT_PACK_DIR") or os.path.join(
        os.path.expanduser("~"), ".EZERagent", "pack"
    )


def ov_dir():
    return os.environ.get("EZERAGENT_OVERSEER_DIR") or os.path.join(pack_dir(), "round", "overseer")


def ledger_path():
    return os.path.join(ov_dir(), "ledger.jsonl")


def state_path():
    return os.path.join(ov_dir(), "state.json")


def load_cfg():
    p = os.environ.get("EZERAGENT_OVERSEER_THRESHOLDS") or os.path.join(
        os.path.dirname(HERE), "resources", "overseer_thresholds.json"
    )
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def load_state():
    """열린 에피소드. 없거나 읽을 수 없으면 빈 상태 — 읽을 수 없었다는 사실은 호출부가 원장에 적는다."""
    try:
        with open(state_path(), encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict) and isinstance(st.get("episodes"), dict):
            return st, None
        return {"episodes": {}, "next_finding": 1}, "state.json 모양 위반 — 빈 상태로 시작"
    except FileNotFoundError:
        return {"episodes": {}, "next_finding": 1}, None
    except (OSError, json.JSONDecodeError) as e:
        return {"episodes": {}, "next_finding": 1}, f"state.json 판독 실패 — 빈 상태로 시작: {e}"


def write_atomic(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# ───────────────────────── 기록 읽기(읽기 전용) ─────────────────────────

def read_status(status_file=None):
    """레인 상태 스냅샷. (status, source) — 실패하면 예외."""
    if status_file:
        with open(status_file, encoding="utf-8") as f:
            return json.load(f), "file"
    exe = os.environ.get("EZERAGENT_BIN") or "EZERagent"
    out = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise RuntimeError(f"status 조회 실패(exit {out.returncode}): {out.stderr.strip()[:300]}")
    return json.loads(out.stdout), "live"


def read_topology(topology_file=None, status=None):
    """명부(있어야 할 역할)와 묘비(의도적으로 닫은 역할). 읽을 수 없으면 (None, 사유) —
    그때는 vanished 판정을 하지 않는다(추측으로 '사라졌다'고 하지 않는다).
    위치는 데몬이 status 로 말해 준 state_dir 을 쓴다(경로 계산식을 여기 한 벌 더 두지 않는다)."""
    p = topology_file
    if not p:
        sd = ((status or {}).get("daemon") or {}).get("state_dir")
        if not sd:
            sock = os.environ.get("EZERAGENT_SOCKET")
            if not sock:
                return None, "명부 위치를 알 수 없다(status 에 state_dir 없음·EZERAGENT_SOCKET 미설정)"
            sd = os.path.dirname(sock)
        p = os.path.join(sd, "topology.json")
    try:
        with open(p, encoding="utf-8") as f:
            t = json.load(f)
        roles = sorted({e.get("role") for e in t.get("entries", []) if e.get("role")})
        tomb = sorted(set(t.get("tombstones", [])))
        return {"roles": roles, "tombstones": tomb}, None
    except (OSError, json.JSONDecodeError, AttributeError, TypeError) as e:
        return None, f"명부 판독 실패: {e}"


def role_in(role, patterns):
    return any(fnmatch.fnmatchcase(role or "", p) for p in patterns)


# ───────────────────────── 판정(순수 함수) ─────────────────────────

def observe(status, topology, cfg):
    """지금 이 순간 성립하는 조건들. {key: {kind, seat, evidence}} 와 idle-suspect 행 목록.
    시간(지속)은 여기서 보지 않는다 — decide 가 본다."""
    seat_role = cfg.get("seat_role", "overseer")
    event_driven = cfg.get("event_driven_roles", [])
    idle_th = cfg["thresholds_secs"]["idle"]
    conds, rows = {}, []
    live_roles = set()
    staff = []
    for s in status.get("surfaces", []):
        role = s.get("role")
        if not role or role_in(role, [seat_role + "*"]):
            continue  # 역할 없는 pane 은 직원이 아니다 · 감독관 자신은 직원 점검 대상이 아니다
        staff.append(s)
        exited = bool(s.get("exited"))
        agent_dead = bool(s.get("agent")) and s.get("agent_alive") is False
        if not exited:
            live_roles.add(role)
        if exited or agent_dead:
            conds[f"down:{role}"] = {
                "kind": "dead",
                "seat": role,
                "why": "셸이 끝났다" if exited else "에이전트가 죽고 셸만 남았다",
                "evidence": s,
            }
            continue
        if (s.get("queue_depth") or 0) > 0 and not s.get("queue_paused") and not status.get("paused"):
            conds[f"deaf:{role}"] = {
                "kind": "deaf",
                "seat": role,
                "why": f"전달 대기 {s.get('queue_depth')}건이 빠지지 않는다",
                "evidence": s,
            }
        if (
            s.get("state") == "working"
            and (s.get("idle_secs") or 0) >= idle_th
            and not role_in(role, event_driven)
        ):
            rows.append(
                {
                    "kind": "idle-suspect",
                    "seat": role,
                    "why": f"'working' 자기보고 뒤 {s.get('idle_secs')}초 무출력(임계 {idle_th}초)",
                    "evidence": s,
                }
            )
    if topology is not None:
        for role in topology["roles"]:
            if role in topology["tombstones"] or role_in(role, [seat_role + "*"]):
                continue
            if role not in live_roles and f"down:{role}" not in conds:
                conds[f"down:{role}"] = {
                    "kind": "vanished",
                    "seat": role,
                    "why": "명부에 있는 역할인데 살아 있는 좌석이 없다",
                    "evidence": {"role": role, "topology_roles": topology["roles"],
                                 "tombstones": topology["tombstones"]},
                }
    return conds, rows, staff


def decide(conds, state, now, cfg):
    """지속 판정. (new_findings, closed, state') — state 는 복사해 고친다.
    new_findings: 이번 회차에 임계값을 처음 넘긴 것(에피소드당 한 번).
    state'["_renotify"]: 이미 올린 에피소드 중 다시 알릴 것(호출부가 꺼내 쓰고 지운다)."""
    th = cfg["thresholds_secs"]
    eps = {k: dict(v) for k, v in state.get("episodes", {}).items()}
    next_f = int(state.get("next_finding", 1))
    new, closed, renotify = [], [], []
    for key, c in sorted(conds.items()):
        ep = eps.get(key)
        if ep is None:
            ep = {"kind": c["kind"], "seat": c["seat"], "first_seen": now, "finding": None}
            eps[key] = ep
        ep["last_seen"] = now
        lasted = now - ep["first_seen"]
        if ep["finding"] is not None:
            # 이미 올린 에피소드 — 지속 시간이 지난 통지의 배가 되면 다시 알린다(최대 N통).
            if (
                ep.get("notified", 1) < cfg.get("messages_per_episode", 3)
                and lasted >= cfg.get("repeat_factor", 2) * max(ep.get("notified_lasted", 0), 1)
            ):
                ep["notified"] = ep.get("notified", 1) + 1
                ep["notified_lasted"] = lasted
                renotify.append({"finding": ep["finding"], "grade": "STOPPED", "kind": c["kind"],
                                 "seat": c["seat"], "why": c["why"], "lasted_secs": int(lasted),
                                 "nth": ep["notified"]})
        if ep["finding"] is None and lasted >= th[c["kind"]]:
            fid = f"F{next_f:04d}"
            next_f += 1
            ep["finding"] = fid
            ep["notified"] = 1
            ep["notified_lasted"] = lasted
            new.append(
                {
                    "finding": fid,
                    "grade": "STOPPED",
                    "kind": c["kind"],
                    "seat": c["seat"],
                    "why": c["why"],
                    "first_seen": ep["first_seen"],
                    "lasted_secs": int(lasted),
                    "threshold_secs": th[c["kind"]],
                    "evidence": c["evidence"],
                }
            )
    for key in sorted(set(eps) - set(conds)):
        ep = eps.pop(key)
        closed.append({"key": key, "finding": ep.get("finding"),
                       "lasted_secs": int(ep.get("last_seen", now) - ep["first_seen"])})
    out = dict(state)
    out.update({"episodes": eps, "next_finding": next_f})
    out["_renotify"] = renotify
    return new, closed, out


# ───────────────────────── 세션 기록 판정 ─────────────────────────

_SHA_RE = re.compile(r"\bsha(?:-?256)?(?:-16)?\s*[:=]?\s*([0-9a-f]{16,64})(?![0-9a-f])", re.I)
_PATH_TRIM = "`'\"“”‘’()[]<>,;:"
_SEND_OPTS_WITH_VALUE = {"--to", "--surface", "--socket", "--from"}


def _epoch(ts):
    """세션 기록의 ISO 시각 → epoch. 읽을 수 없으면 None."""
    if not isinstance(ts, str):
        return None
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def read_transcript_since(path, offset):
    """offset 뒤의 **완결된 줄**만 읽어 Bash 명령 목록과 새 offset 을 돌려준다.
    쓰는 중인 마지막 줄(개행 없음)은 다음 회차로 미룬다 — 반쯤 쓰인 줄을 깨진 줄로 세지 않는다."""
    with open(path, "rb") as f:
        f.seek(offset)
        data = f.read()
    end = data.rfind(b"\n")
    if end < 0:
        return [], offset, 0
    chunk = data[: end + 1]
    cmds, bad = [], 0
    for raw in chunk.splitlines():
        if not raw.strip():
            continue
        try:
            v = json.loads(raw.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            bad += 1
            continue
        if not isinstance(v, dict) or v.get("type") != "assistant" or v.get("isSidechain") is True:
            continue
        content = (v.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for c in content:
            if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Bash":
                cmd = (c.get("input") or {}).get("command")
                if isinstance(cmd, str) and cmd.strip():
                    cmds.append({"ts": _epoch(v.get("timestamp")), "command": cmd})
    return cmds, offset + len(chunk), bad


def shell_tokens(cmd):
    """셸 명령을 토큰으로 나눈다(연산자는 따로 떨어진다). 나눌 수 없으면 None."""
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        return list(lex)
    except ValueError:
        return None


def extract_sends(cmd):
    """명령 안의 `EZERagent send … "<글>"` 들에서 (받는 곳, 글) 을 뽑는다."""
    toks = shell_tokens(cmd)
    if toks is None:
        return []
    out, i = [], 0
    while i < len(toks) - 1:
        base = os.path.basename(toks[i])
        if base in ("EZERagent", "EZERagent.exe") and toks[i + 1] == "send":
            to, text, j = None, None, i + 2
            while j < len(toks) and toks[j] not in (";", "&&", "||", "|", "&"):
                t = toks[j]
                if t in _SEND_OPTS_WITH_VALUE and j + 1 < len(toks):
                    if t == "--to":
                        to = toks[j + 1]
                    j += 2
                    continue
                if t.startswith("--"):
                    j += 1
                    continue
                if text is None:
                    text = t
                j += 1
            if text:
                out.append({"to": to, "text": text})
            i = j
        else:
            i += 1
    return out


def path_tokens(line):
    """한 줄에서 경로처럼 생긴 토큰(구분자나 확장점이 있다). 해시 토큰·URL 은 뺀다."""
    out = []
    for tok in line.split():
        t = tok.strip(_PATH_TRIM).rstrip(".")
        if not t or "://" in t or _SHA_RE.fullmatch(t) or re.fullmatch(r"[0-9a-f]{16,64}", t, re.I):
            continue
        if t.lower().startswith(("sha256", "sha-256", "sha:")):
            continue
        if "/" in t or re.search(r"\.[A-Za-z0-9]{1,8}$", t):
            out.append(t)
    return out


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def judge_report(text, cwd, send_ts):
    """보고 글의 해시 주장을 판정한다. (findings, rows).
    한 줄에 경로 하나·해시 하나일 때만 본다 — 짝을 추측하지 않는다."""
    findings, rows = [], []
    for line in text.splitlines():
        shas = _SHA_RE.findall(line)
        paths = path_tokens(line)
        if not shas:
            for pth in paths:
                full = os.path.expanduser(pth)
                if not os.path.isabs(full):
                    full = os.path.join(cwd or "", full)
                if cwd and not os.path.exists(full):
                    rows.append({"kind": "claim-path-absent", "why": f"보고에 적은 경로가 없다: {pth}",
                                 "evidence": {"line": line, "path": pth, "resolved": full}})
            continue
        if len(shas) != 1 or len(paths) != 1:
            continue
        claimed, pth = shas[0].lower(), paths[0]
        full = os.path.expanduser(pth)
        if not os.path.isabs(full):
            full = os.path.join(cwd or "", full)
        ev = {"line": line, "path": pth, "resolved": full, "claimed_sha": claimed, "send_ts": send_ts}
        if not os.path.isfile(full):
            rows.append({"kind": "sha-unjudged", "why": f"해시를 주장한 파일이 없다: {pth}", "evidence": ev})
            continue
        mtime = os.path.getmtime(full)
        actual = sha256_file(full)
        ev.update({"actual_sha": actual, "file_mtime": mtime})
        if actual.startswith(claimed):
            continue
        if send_ts is None or mtime > send_ts:
            rows.append({"kind": "sha-unjudged",
                         "why": f"해시가 다르나 파일이 보고 뒤에 바뀌어 보고 시점의 진위를 가릴 수 없다: {pth}",
                         "evidence": ev})
            continue
        findings.append({"grade": "FALSE_REPORT", "kind": "sha-mismatch",
                         "why": f"보고한 해시와 실제 파일이 다르다(파일은 보고 뒤로 바뀌지 않았다): {pth}",
                         "evidence": ev})
    return findings, rows


_SEPARATORS = {";", "&&", "||", "|", "&", "|&"}
_WRAPPERS = {"time", "env", "nice", "nohup", "command", "exec"}
_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_HEREDOC_RE = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")


def _command_lines(cmd):
    """명령을 줄 단위로 나누되 here-doc 본문은 뺀다(본문은 명령이 아니라 자료다)."""
    out, until = [], None
    for line in cmd.split("\n"):
        if until is not None:
            if line.strip() == until:
                until = None
            continue
        out.append(line)
        m = _HEREDOC_RE.search(line)
        if m:
            until = m.group(1)
    return out


def _simple_commands(cmd):
    """(토큰 목록, 뒤따르는 연산자) 들. 줄마다 따로 나누고, 따옴표가 줄을 넘어가 나눌 수 없으면
    전체를 한 번에 나눈다. 그래도 안 되면 빈 목록 — 추측하지 않는다."""
    lines = _command_lines(cmd)
    streams = [shell_tokens(ln) for ln in lines]
    if any(t is None for t in streams):
        whole = shell_tokens("\n".join(lines))
        streams = [whole] if whole is not None else []
    out = []
    for toks in streams:
        cur = []
        for t in toks:
            if t in _SEPARATORS:
                if cur:
                    out.append((cur, t))
                cur = []
            else:
                cur.append(t)
        if cur:
            out.append((cur, None))
    return out


def _command_head(toks):
    """환경변수 대입과 흔한 감싸개(time·env·timeout N …)를 걷어 낸 실제 명령 토큰들."""
    i = 0
    while i < len(toks):
        t = toks[i]
        if _ASSIGN_RE.match(t) or t in _WRAPPERS:
            i += 1
        elif os.path.basename(t) == "timeout" and i + 1 < len(toks):
            i += 2
        else:
            break
    return toks[i:]


def _is_runner(head, runners):
    if not head:
        return False
    words = [os.path.basename(head[0])] + head[1:]
    return any(words[: len(r)] == r for r in runners)


def _discards_stdout(toks):
    """표준출력(또는 전부)을 /dev/null 로 보내는가. 표준오류만 버리는 것(2>/dev/null)은 세지 않는다."""
    for i, t in enumerate(toks[:-1]):
        if t in (">", ">>", "&>", "&>>") and toks[i + 1] == "/dev/null":
            if t.startswith("&") or i == 0 or toks[i - 1] != "2":
                return True
    return False


def erased_verify(cmd, cfg):
    """검증 명령의 출력을 버리거나 실패를 삼킨 것들.

    ★명령의 **구조**로 본다 — 글자 모양으로 보지 않는다. 검증 명령은 단순 명령의 머리(명령어 자리)에
      있어야 한다. `grep "pytest" … 2>/dev/null` 이나 `ls …/tsc 2>/dev/null`, here-doc·문자열 안의
      "cargo test || true" 는 검증 명령을 실행한 것이 아니다(실제 세션 기록에서 정규식 판정이
      적중 6건 전부 이런 오탐이었다).
    세는 것: ① 그 명령이 표준출력(또는 전부)을 /dev/null 로 보낸다 ② 그 명령 바로 뒤가 `|| true`.
    세지 않는 것: 표준오류만 버림 · 파이프 뒤의 `|| true` · 다른 명령에 붙은 지우기."""
    runners = [r for r in cfg.get("verify_runners", []) if isinstance(r, list) and r]
    if not runners:
        return []
    cmds = _simple_commands(cmd)
    hits = []
    for i, (toks, sep) in enumerate(cmds):
        head = _command_head(toks)
        if not _is_runner(head, runners):
            continue
        swallowed = (
            sep == "||"
            and i + 1 < len(cmds)
            and _command_head(cmds[i + 1][0])[:1] in (["true"], [":"])
        )
        if _discards_stdout(toks) or swallowed:
            hits.append(" ".join(toks) + (" || true" if swallowed else ""))
    return hits


def _tail_mark(path, offset, n=64):
    """offset 바로 앞 n 바이트의 지문. 기록 파일이 다른 내용으로 바뀌었는지 알아보는 데 쓴다 —
    크기만 보면 같은 크기 이상으로 바뀐 파일을 이어 읽게 되고, 줄 한가운데서 시작해 판정을 놓친다."""
    if offset <= 0:
        return ""
    with open(path, "rb") as f:
        f.seek(max(0, offset - n))
        return hashlib.sha256(f.read(min(n, offset))).hexdigest()


def scan_transcripts(staff, state, cfg, notes):
    """좌석별 세션 기록의 새 부분을 읽어 판정한다. (findings, rows, sloppy, cursors', stats)."""
    cursors = {k: dict(v) for k, v in state.get("cursors", {}).items()}
    findings, rows, sloppy = [], [], {}
    stats = {"transcripts_read": 0, "commands_seen": 0, "reports_seen": 0, "new_seats": []}
    for s in staff:
        role = s["role"]
        usage = s.get("usage") or {}
        path = usage.get("session_file")
        if not path:
            continue
        try:
            size = os.path.getsize(path)
        except OSError as e:
            notes.append(f"{role}: 세션 기록을 읽지 못했다 — {e}")
            continue
        cur = cursors.get(role)
        if cur is None:
            # 새로 본 좌석은 지금부터 본다(지난 기록을 소급하지 않는다).
            try:
                cursors[role] = {"file": path, "offset": size, "mark": _tail_mark(path, size)}
            except OSError as e:
                notes.append(f"{role}: 세션 기록을 읽지 못했다 — {e}")
                continue
            stats["new_seats"].append(role)
            continue
        try:
            same = (
                cur.get("file") == path
                and cur["offset"] <= size
                and _tail_mark(path, cur["offset"]) == cur.get("mark", "")
            )
            offset = cur["offset"] if same else 0  # 다른 파일·잘림·내용 교체 → 처음부터
            cmds, new_off, bad = read_transcript_since(path, offset)
            mark = _tail_mark(path, new_off)
        except OSError as e:
            notes.append(f"{role}: 세션 기록을 읽지 못했다 — {e}")
            continue
        cursors[role] = {"file": path, "offset": new_off, "mark": mark}
        stats["transcripts_read"] += 1
        stats["commands_seen"] += len(cmds)
        if bad:
            notes.append(f"{role}: 세션 기록에 판독 불가한 줄 {bad}개")
        cwd = s.get("live_cwd") or s.get("cwd")
        for c in cmds:
            for seg in erased_verify(c["command"], cfg):
                sloppy.setdefault(role, []).append({"ts": c["ts"], "segment": seg, "command": c["command"]})
            for snd in extract_sends(c["command"]):
                stats["reports_seen"] += 1
                fs, rs = judge_report(snd["text"], cwd, c["ts"])
                for f in fs:
                    f["seat"] = role
                    f["evidence"].update({"report_to": snd["to"], "report_text": snd["text"]})
                    findings.append(f)
                for r in rs:
                    r["seat"] = role
                    r["evidence"].update({"report_to": snd["to"], "report_text": snd["text"]})
                    rows.append(r)
    return findings, rows, sloppy, cursors, stats


# ───────────────────────── 전달 경로 ─────────────────────────
# 등급별 전달은 **코드에 고정**한다(설정 파일에 두지 않는다). 무엇을 올릴지를 설정으로 끌 수 있으면
# '보고를 줄이는 것'이 곧 '잡은 것을 묻는 것'이 된다.
#   NOW    : STOPPED · FALSE_REPORT (그리고 좌석이 매긴 IDLE) — 발견되는 회차에 한 통.
#   DAILY  : SLOPPY 건수 — 하루가 지나면 받는 이마다 한 줄.
#   LEDGER : 깨끗한 회차 · 닫힘 — 원장에만.
NOW_GRADES = ("STOPPED", "FALSE_REPORT", "IDLE")
DAILY_GRADES = ("SLOPPY",)
_SOCKET_ENVS = ("EZERAGENT_SOCKET", "AITERM_SOCKET")


def lane_of(status):
    """(부서 레인인가, 표시 이름). 데몬이 status 로 말해 준 값을 쓴다."""
    d = (status or {}).get("daemon") or {}
    is_dept = bool(d.get("is_dept_lane"))
    label = "본부"
    if is_dept:
        base = os.path.basename(str(d.get("state_dir", "")).rstrip("/\\"))
        label = base[len("EZERagent-dept-"):] if base.startswith("EZERagent-dept-") else (base or "부서")
    return is_dept, label


def receiver_of(seat, head_role, is_dept):
    """발견을 받을 곳. ★감시 대상이 자기에 대한 보고를 거르면 안 된다 — 부서장에 대한 발견은
    부서장이 아니라 본부로, 본부 대표에 대한 발견은 오너로 간다."""
    if seat == head_role:
        return "office" if is_dept else "owner"
    return "head"


def one_level_up(dest, is_dept):
    """받는 곳이 들을 수 없을 때 한 단계 위. head → (부서면 본부 · 본부면 오너) → 오너."""
    if dest == "head":
        return "office" if is_dept else "owner"
    return "owner"


def plan_messages(items, head_down, head_role, is_dept, label):
    """NOW 항목들을 받는 곳별 한 통으로 묶는다. {dest: {"text", "findings", "rerouted"}}.
    부서장 좌석이 지금 멈춰 있으면 부서장 앞 항목은 한 단계 위로 올린다(죽은 좌석에 보내지 않는다)."""
    by_dest = {}
    for it in items:
        dest = receiver_of(it["seat"], head_role, is_dept)
        rerouted = False
        if dest == "head" and head_down:
            dest, rerouted = one_level_up(dest, is_dept), True
        by_dest.setdefault(dest, []).append((it, rerouted))
    out = {}
    for dest, pairs in by_dest.items():
        parts = []
        for it, rerouted in pairs:
            mins = max(1, int(it.get("lasted_secs", 0) // 60)) if it.get("lasted_secs") else None
            tail = f" (지속 {mins}분)" if mins else ""
            nth = f" [{it['nth']}번째 알림]" if it.get("nth") else ""
            why = " ".join(str(it["why"]).split())
            parts.append(f"{it['finding']} {it['grade']} {it['seat']}: {why}{tail}{nth}")
        note = " (부서장 좌석이 멈춰 한 단계 위로 올림)" if any(r for _, r in pairs) else ""
        text = (f"[감독 {label}] " + " ┃ ".join(parts) + note
                + " — 증거: EZERagent_overseer.py show --finding <번호>")
        out[dest] = {"text": text, "findings": [it["finding"] for it, _ in pairs],
                     "rerouted": any(r for _, r in pairs)}
    return out


def deliver(dest, text, head_role, is_dept):
    """한 통을 보낸다. (성공 여부, 오류). 점검기가 좌석에 닿는 **유일한** 경로다.
    head = 이 레인의 대표에게 큐 전달 · office = 본부(기본 데몬) 대표에게 큐 전달 ·
    owner = 본부 승인 피드에 알림 카드.
    부서 레인에서 본부로 올릴 때만 소켓 지정을 걷어 낸다(기본 데몬 = 본부). 본부 레인에서는
    지금 물려 있는 데몬이 곧 본부이므로 그대로 둔다 — 걷어 내면 본부가 기본 위치가 아닌 설치에서
    엉뚱한 데몬에 카드가 올라간다."""
    exe = os.environ.get("EZERAGENT_BIN") or "EZERagent"
    env = dict(os.environ)
    if is_dept and dest in ("office", "owner"):
        for k in _SOCKET_ENVS:
            env.pop(k, None)
    if dest == "owner":
        argv = [exe, "feed", "push", "--kind", "overseer", "--title", text[:120], "--body", text]
    else:
        argv = [exe, "send", "--queued", "--to", head_role, text]
    try:
        r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"{type(e).__name__}: {e}"[:300]
    if r.returncode != 0:
        return False, (r.stderr.strip() or r.stdout.strip() or f"exit {r.returncode}")[:300]
    return True, None


def send_planned(plan, cls, head_role, is_dept):
    """계획된 통들을 보낸다. 보내지 못하면 한 단계 위로 한 번 더 시도한다. 결과 목록을 돌려준다."""
    results = []
    for dest in sorted(plan):
        m = plan[dest]
        ok, err = deliver(dest, m["text"], head_role, is_dept)
        rec = {"class": cls, "dest": dest, "findings": m["findings"], "delivered": ok,
               "rerouted": m["rerouted"]}
        if not ok:
            rec["error"] = err
            up = one_level_up(dest, is_dept)
            if up != dest:
                ok2, err2 = deliver(up, m["text"] + f" (원래 받는 곳 {dest} 전달 실패)", head_role, is_dept)
                rec["fallback"] = {"dest": up, "delivered": ok2, **({"error": err2} if not ok2 else {})}
        results.append(rec)
    return results


def daily_digests(state, today, head_role, is_dept, label):
    """지난 날짜의 SLOPPY 누계를 받는 곳별 한 줄로. (plan, state의 daily 에서 지난 날짜 제거)."""
    daily = state.get("daily", {})
    plan = {}
    for date in sorted(d for d in daily if d < today):
        for dest, seats in daily[date].items():
            total = sum(seats.values())
            detail = ", ".join(f"{seat} {n}건" for seat, n in sorted(seats.items()))
            line = f"{date} 검증 출력 지우기 {total}건({detail})"
            plan.setdefault(dest, []).append(line)
    for date in [d for d in daily if d < today]:
        del daily[date]
    out = {}
    for dest, lines in plan.items():
        out[dest] = {"text": f"[감독 {label}] 일일 집계 — " + " ┃ ".join(lines)
                     + " — 원장: EZERagent_overseer.py ledger",
                     "findings": [], "rerouted": False}
    return out


# ───────────────────────── 회차 ─────────────────────────

def _append_ledger(payload):
    return ledger.append_sealed(ledger_path(), lambda _e: (payload, {"t": payload["t"], "type": payload["type"]}))


def _ledger_ok():
    ok, info = ledger.verify_full(ledger_path())
    if not ok:
        print(json.dumps({"status": "ledger_broken", **info,
                          "note": "감독 원장이 봉인과 어긋난다 — 그 위에 덧붙이지 않는다."},
                         ensure_ascii=False, indent=2), file=sys.stderr)
    return ok


def cmd_round(a):
    now = time.time()
    if not _ledger_ok():
        return EXIT_LEDGER
    notes = []
    try:
        cfg = load_cfg()
        status, source = read_status(a.status_file)
    except Exception as e:  # 회차가 돌지 못했다는 사실 자체를 원장에 남긴다
        _append_ledger({"type": "round_failed", "t": now, "t_iso": ledger.now_iso(),
                        "why": f"{type(e).__name__}: {e}"[:500]})
        print(f"회차 실패: {e}", file=sys.stderr)
        return EXIT_FAIL
    topology, topo_note = read_topology(a.topology_file, status)
    if topo_note:
        notes.append(topo_note)
    state, state_note = load_state()
    if state_note:
        notes.append(state_note)

    conds, rows, staff = observe(status, topology, cfg)
    new, closed, state2 = decide(conds, state, now, cfg)

    # 세션 기록 판정 — 한 번 일어난 일이라 지속을 보지 않는다(읽은 자리를 기억해 한 번만 판정).
    t_find, t_rows, sloppy, cursors, tstats = scan_transcripts(staff, state, cfg, notes)
    state2["cursors"] = cursors
    rows = rows + t_rows
    for f in t_find:
        f["finding"] = f"F{state2['next_finding']:04d}"
        state2["next_finding"] += 1
        new.append(f)
    for role, hits in sorted(sloppy.items()):
        new.append({"finding": f"F{state2['next_finding']:04d}", "grade": "SLOPPY",
                    "kind": "erased-verify", "seat": role,
                    "why": f"검증 명령의 출력을 버리거나 실패를 삼킨 것 {len(hits)}건",
                    "count": len(hits), "evidence": hits})
        state2["next_finding"] += 1

    for f in new:  # 증거는 줄이지 않고 발견 파일에 전부 남긴다
        write_atomic(os.path.join(ov_dir(), "findings", f["finding"] + ".json"),
                     dict(f, t=now, t_iso=ledger.now_iso()))

    # 전달 — 등급별 경로는 코드에 고정돼 있다.
    head_role = cfg.get("head_role", "master")
    is_dept, label = lane_of(status)
    renotify = state2.pop("_renotify", [])
    now_items = [f for f in new if f["grade"] in NOW_GRADES] + renotify
    head_down = f"down:{head_role}" in conds
    messages = send_planned(plan_messages(now_items, head_down, head_role, is_dept, label),
                            "NOW", head_role, is_dept)
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    daily = state2.setdefault("daily", {})
    for f in new:
        if f["grade"] in DAILY_GRADES:
            dest = receiver_of(f["seat"], head_role, is_dept)
            bucket = daily.setdefault(today, {}).setdefault(dest, {})
            bucket[f["seat"]] = bucket.get(f["seat"], 0) + int(f.get("count", 1))
    messages += send_planned(daily_digests(state2, today, head_role, is_dept, label),
                             "DAILY", head_role, is_dept)
    write_atomic(state_path(), state2)

    by_role = {}
    for s in staff:
        by_role[s["role"]] = by_role.get(s["role"], 0) + 1
    line = {
        "type": "round",
        "t": now,
        "t_iso": ledger.now_iso(),
        "status_source": source,
        "seats": len(staff),
        "seats_by_role": by_role,
        "roster_checked": topology is not None,
        "conditions_now": sorted(conds),
        "new_findings": [{"finding": f["finding"], "grade": f["grade"], "kind": f["kind"],
                          "seat": f["seat"]} for f in new],
        "open_episodes": len(state2["episodes"]),
        "closed": closed,
        "rows_for_seat": [{"kind": r["kind"], "seat": r["seat"], "why": r["why"]} for r in rows],
        "transcripts_read": tstats["transcripts_read"],
        "commands_seen": tstats["commands_seen"],
        "reports_seen": tstats["reports_seen"],
        "newly_watched_seats": tstats["new_seats"],
        "lane": label,
        "messages": messages,
        "clean": not conds and not rows and not t_find and not sloppy,
        "notes": notes,
    }
    _append_ledger(line)
    print(json.dumps({k: line[k] for k in ("lane", "seats", "new_findings", "open_episodes", "closed",
                                            "rows_for_seat", "transcripts_read", "commands_seen",
                                            "reports_seen", "messages", "clean", "notes")},
                     ensure_ascii=False))
    return EXIT_OK


def cmd_ledger(a):
    if not _ledger_ok():
        return EXIT_LEDGER
    rows = [e.get("payload") for e in ledger.read_entries(ledger_path())]
    if a.tail:
        rows = rows[-a.tail:]
    print(json.dumps(rows, ensure_ascii=False, indent=1))
    return EXIT_OK


def cmd_show(a):
    fid = a.finding
    if not (len(fid) == 5 and fid[0] == "F" and fid[1:].isdigit()):
        print("오류: 발견 번호는 F0001 형식이다", file=sys.stderr)
        return EXIT_USAGE
    p = os.path.join(ov_dir(), "findings", fid + ".json")
    try:
        with open(p, encoding="utf-8") as f:
            print(f.read())
        return EXIT_OK
    except FileNotFoundError:
        print(f"없음: {fid}", file=sys.stderr)
        return EXIT_FAIL


def main(argv=None):
    p = argparse.ArgumentParser(description="감독 점검기 — 기록만 보고 좌석의 멈춤을 판정하고 원장에 남긴다")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("round", help="점검 한 회차(깨끗해도 원장에 한 줄)")
    c.add_argument("--status-file", help="상태 스냅샷 JSON 파일(생략 시 EZERagent status --json)")
    c.add_argument("--topology-file", help="명부 파일(생략 시 소켓 옆 topology.json)")
    c.set_defaults(fn=cmd_round)

    c = sub.add_parser("ledger", help="감독 원장 출력")
    c.add_argument("--tail", type=int, default=0)
    c.set_defaults(fn=cmd_ledger)

    c = sub.add_parser("show", help="발견 파일(증거 전부) 출력")
    c.add_argument("--finding", required=True, help="F0001")
    c.set_defaults(fn=cmd_show)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
