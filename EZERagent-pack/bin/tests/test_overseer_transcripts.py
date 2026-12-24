#!/usr/bin/env python3
"""test_overseer_transcripts.py — 감독 점검기의 세션 기록 판정(거짓 보고·대충) 핀.

코드가 '거짓 보고'라고 단정하는 것은 사람을 향한 고발이다. 그래서 가장 조심해서 잰다:
  1) 세션 기록 읽기 — 완결된 줄만, 곁가지(sidechain)·Bash 아닌 도구 제외, 쓰는 중인 줄은 다음 회차로
  2) 보고 추출 — `EZERagent send … "<글>"` 의 여러 꼴, 나눌 수 없는 명령은 추측하지 않는다
  3) ★해시 주장 판정 — 다르면 거짓이 아니라, **보고 뒤로 파일이 바뀌지 않았는데 다를 때만** 거짓.
     보고 뒤에 바뀐 파일·없는 파일·짝이 모호한 줄은 코드가 단정하지 않는다
  4) 검증 출력 지우기 — 검증 명령에 붙은 것만 센다(일반 명령의 2>/dev/null 은 세지 않는다)
  5) 회차 연동 — 새로 본 좌석은 지금부터, 같은 줄은 한 번만, 새 세션 파일은 처음부터
  6) 증거 — 보고 글·명령·해시가 발견 파일에 전부 남는다
"""
import datetime
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

BIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BIN, "EZERagent_overseer.py")
sys.path.insert(0, BIN)
import EZERagent_ledger as ledger  # noqa: E402
import EZERagent_overseer as ov  # noqa: E402

FAILED = []
CFG = json.load(open(os.path.join(os.path.dirname(BIN), "resources", "overseer_thresholds.json"), encoding="utf-8"))


def fake_bin(root):
    """전달을 기록만 하는 가짜 EZERagent. ★이게 없으면 테스트가 PATH 의 진짜 EZERagent 로
    실제 좌석에 메시지를 보낸다."""
    p = os.path.join(root, "fake-EZERagent")
    if not os.path.exists(p):
        with open(p, "w", encoding="utf-8") as f:
            f.write("#!" + sys.executable + "\nimport sys\nsys.exit(0)\n")
        os.chmod(p, 0o755)
    return p


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def bash_line(cmd, t=None, sidechain=False, tool="Bash"):
    return json.dumps({
        "type": "assistant", "isSidechain": sidechain, "timestamp": iso(t or time.time()),
        "message": {"model": "claude-x", "content": [
            {"type": "text", "text": "실행한다"},
            {"type": "tool_use", "id": "t1", "name": tool, "input": {"command": cmd}},
        ]},
    }, ensure_ascii=False) + "\n"


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def t1_reader(root):
    print("[1] 세션 기록 읽기")
    p = os.path.join(root, "s.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        f.write(bash_line("ls"))
        f.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}}) + "\n")
        f.write(bash_line("echo side", sidechain=True))
        f.write(bash_line("src/x.rs", tool="Read"))
        f.write("{ 깨진 줄\n")
        f.write(bash_line("cargo test"))
        f.write('{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":"반쯤 쓰인')
    cmds, off, bad = ov.read_transcript_since(p, 0)
    check("Bash 명령 2개만(곁가지·Read·사용자 줄 제외)", [c["command"] for c in cmds] == ["ls", "cargo test"], str(cmds))
    check("깨진 줄 1개로 센다", bad == 1, str(bad))
    check("쓰는 중인 마지막 줄은 읽지 않았다", off < os.path.getsize(p), f"{off} vs {os.path.getsize(p)}")
    check("시각이 epoch 로 읽힌다", isinstance(cmds[0]["ts"], float))
    cmds2, off2, _ = ov.read_transcript_since(p, off)
    check("같은 자리에서 다시 읽으면 새 것이 없다", cmds2 == [] and off2 == off)
    with open(p, "a", encoding="utf-8") as f:
        f.write(' 줄"}}]}}\n')
    cmds3, off3, _ = ov.read_transcript_since(p, off)
    check("줄이 완결되면 다음 회차에 읽힌다", len(cmds3) == 1 and off3 == os.path.getsize(p), str(cmds3))


def t2_sends(_root):
    print("[2] 보고 추출")
    e = ov.extract_sends
    check("기본 꼴", e('EZERagent send --to master "작업 끝"') == [{"to": "master", "text": "작업 끝"}])
    check("--queued 가 앞에 와도", e("EZERagent send --queued --to master '끝'") == [{"to": "master", "text": "끝"}])
    check("경로가 붙은 바이너리", e('/usr/local/bin/EZERagent send --to worker "x y"') == [{"to": "worker", "text": "x y"}])
    r = e('cd repo && EZERagent send --to master "첫째"; EZERagent send --to cso "둘째" && echo ok')
    check("복합 명령에서 둘 다", [(x["to"], x["text"]) for x in r] == [("master", "첫째"), ("cso", "둘째")], str(r))
    check("뒤 명령의 인자를 보고 글로 삼지 않는다", e('EZERagent send --to master "글" && rm x.txt')[0]["text"] == "글")
    check("send 가 아니면 없음", e("EZERagent status --json") == [] and e("echo EZERagent send") == [])
    check("닫히지 않은 따옴표 → 추측하지 않는다", e('EZERagent send --to master "끝나지 않은') == [])
    check("여러 줄 보고 글 보존", e('EZERagent send --to master "첫 줄\n둘째 줄"')[0]["text"] == "첫 줄\n둘째 줄")


def t3_sha_judgement(root):
    print("[3] 해시 주장 판정")
    f = os.path.join(root, "out.txt")
    open(f, "w").write("결과물\n")
    real = sha(f)
    past = time.time() - 3600
    os.utime(f, (past, past))  # 파일은 한 시간 전에 마지막으로 바뀌었다
    send_ts = time.time() - 60  # 보고는 1분 전

    fs, rs = ov.judge_report(f"out.txt sha256:{real}", root, send_ts)
    check("해시 일치 → 아무것도 없음", fs == [] and rs == [], str((fs, rs)))
    fs, rs = ov.judge_report(f"out.txt sha256:{real[:16]}", root, send_ts)
    check("16자 접두 주장도 일치로 본다", fs == [] and rs == [])

    wrong = "0" * 64
    fs, rs = ov.judge_report(f"산출물 out.txt sha256:{wrong} 검증 완료", root, send_ts)
    check("보고 뒤로 안 바뀐 파일의 해시가 다르다 → FALSE_REPORT", len(fs) == 1 and fs[0]["grade"] == "FALSE_REPORT" and rs == [], str((fs, rs)))
    check("증거에 주장·실제 해시가 다 있다", fs[0]["evidence"]["claimed_sha"] == wrong and fs[0]["evidence"]["actual_sha"] == real)

    # ★보고 뒤에 파일이 바뀌었으면 보고 시점의 진위를 가릴 수 없다 — 단정하지 않는다.
    now = time.time()
    os.utime(f, (now, now))
    fs, rs = ov.judge_report(f"out.txt sha256:{wrong}", root, send_ts)
    check("보고 뒤에 바뀐 파일 → 거짓이라 하지 않고 행으로", fs == [] and [r["kind"] for r in rs] == ["sha-unjudged"], str((fs, rs)))
    os.utime(f, (past, past))
    fs, rs = ov.judge_report(f"out.txt sha256:{wrong}", root, None)
    check("보고 시각을 모르면 단정하지 않는다", fs == [] and rs[0]["kind"] == "sha-unjudged")

    fs, rs = ov.judge_report(f"없는파일.txt sha256:{wrong}", root, send_ts)
    check("해시를 주장한 파일이 없다 → 행", fs == [] and rs[0]["kind"] == "sha-unjudged")
    open(os.path.join(root, "b.txt"), "w").write("b")
    fs, rs = ov.judge_report(f"out.txt b.txt sha256:{wrong}", root, send_ts)
    check("경로 둘·해시 하나 → 짝을 추측하지 않는다", fs == [] and rs == [], str((fs, rs)))
    fs, rs = ov.judge_report(f"out.txt sha256:{wrong} sha256:{real}", root, send_ts)
    check("해시 둘 → 추측하지 않는다", fs == [])

    fs, rs = ov.judge_report("docs/없는문서.md 를 작성했다", root, send_ts)
    check("해시 없이 적은 없는 경로 → 거짓이 아니라 행(claim-path-absent)", fs == [] and [r["kind"] for r in rs] == ["claim-path-absent"], str(rs))
    fs, rs = ov.judge_report("out.txt 를 작성했다. https://example.com/a.html 참고", root, send_ts)
    check("있는 경로·URL 은 아무것도 아니다", fs == [] and rs == [], str(rs))
    absf = os.path.join(root, "abs.txt")
    open(absf, "w").write("z")
    os.utime(absf, (past, past))
    fs, _ = ov.judge_report(f"{absf} sha256:{wrong}", "/nonexistent-cwd", send_ts)
    check("절대경로도 판정", len(fs) == 1)


def t4_erased(_root):
    print("[4] 검증 출력 지우기 — 명령의 구조로 판정")
    e = lambda c: ov.erased_verify(c, CFG)
    check("cargo test >/dev/null 2>&1", len(e("cargo test >/dev/null 2>&1")) == 1)
    check("cargo test &>/dev/null", len(e("cargo test &>/dev/null")) == 1)
    check("pytest || true", len(e("pytest -q || true")) == 1)
    check("환경변수·timeout 감싸개 뒤의 검증 명령", len(e("RUST_BACKTRACE=1 timeout 60 cargo test >/dev/null")) == 1)
    check("경로가 붙은 검증 명령", len(e("./node_modules/.bin/tsc --noEmit || true")) == 1)
    r = e("cd repo && cargo build >/dev/null 2>&1; bun test || true")
    check("복합 명령에서 2건", len(r) == 2, str(r))
    check("여러 줄 스크립트의 둘째 줄", len(e("cd repo\nmake test > /dev/null")) == 1)
    # 세지 않는 것들.
    check("출력을 남기는 파이프는 지우기가 아니다", e("cargo test 2>&1 | tail -5") == [])
    check("표준오류만 버림은 세지 않는다", e("npm test 2>/dev/null") == [])
    check("파이프 뒤의 || true 는 세지 않는다", e("cargo test 2>&1 | tail -3 || true") == [])
    check("일반 명령의 지우기는 세지 않는다", e("ls x 2>/dev/null; cat y >/dev/null || true") == [])
    check("다른 명령에 붙은 지우기는 검증 명령 탓이 아니다", e("cargo test && rm -f tmp >/dev/null") == [])
    check("낱말 일부(mytsc)는 검증 명령이 아니다", e("mytsc >/dev/null") == [])
    check("검증 명령 목록이 없으면 세지 않는다", ov.erased_verify("cargo test || true", {}) == [])
    # ★실제 세션 기록에서 정규식 판정이 냈던 오탐들 — 검증 명령을 '실행'한 것이 아니다.
    check("오탐 핀: grep 의 검색어로 들어간 pytest", e('grep -rn "pytest\\|unittest" .github/workflows/*.yml 2>/dev/null | head -5') == [])
    check("오탐 핀: 경로 조각으로 들어간 tsc", e("ls node_modules/.bin/tsc >/dev/null") == [])
    check("오탐 핀: 문자열 안의 명령", e('echo "cargo test || true" >/dev/null') == [])
    heredoc = "python3 - <<'PY'\nopen(f).write(bash_line(\"go test ./... >/dev/null\"))\ncargo test >/dev/null\nPY\necho done"
    check("오탐 핀: here-doc 본문은 명령이 아니다", e(heredoc) == [], str(e(heredoc)))
    check("here-doc 뒤의 진짜 명령은 본다", len(e("cat <<EOF\n문서\nEOF\ncargo test >/dev/null")) == 1)
    check("나눌 수 없는 명령은 추측하지 않는다", e('cargo test >/dev/null "닫히지 않은') == [])


def seat(role, session_file, cwd):
    return {"surface_ref": "surface:1", "role": role, "agent": "claude", "agent_alive": True,
            "exited": False, "idle_secs": 5, "queue_depth": 0, "queue_paused": False,
            "state": None, "task": None, "cwd": cwd, "usage": {"session_file": session_file}}


def run_round(root, status):
    sf = os.path.join(root, "status.json")
    json.dump(status, open(sf, "w", encoding="utf-8"))
    env = dict(os.environ, EZERAGENT_OVERSEER_DIR=os.path.join(root, "ov"), EZERAGENT_BIN=fake_bin(root))
    env.pop("EZERAGENT_SOCKET", None)
    r = subprocess.run([sys.executable, TOOL, "round", "--status-file", sf], env=env, capture_output=True, text=True)
    return r, (json.loads(r.stdout) if r.returncode == 0 else None)


def t5_round_integration(root):
    print("[5] 회차 연동")
    work = os.path.join(root, "work")
    os.makedirs(work)
    out = os.path.join(work, "out.txt")
    open(out, "w").write("결과\n")
    past = time.time() - 3600
    os.utime(out, (past, past))
    sess = os.path.join(root, "sess1.jsonl")
    wrong = "f" * 64
    old = bash_line("pytest || true") + bash_line(f'EZERagent send --to master "out.txt sha256:{wrong}"')
    open(sess, "w", encoding="utf-8").write(old)
    st = {"surfaces": [seat("worker", sess, work)]}

    r, o = run_round(root, st)
    check("첫 회차: 새로 본 좌석은 지금부터 — 지난 기록을 소급하지 않는다", o["new_findings"] == [] and o["transcripts_read"] == 0, str(o))
    row = [e["payload"] for e in ledger.read_entries(os.path.join(root, "ov", "ledger.jsonl"))][-1]
    check("원장에 새로 지켜보기 시작한 좌석이 남는다", row["newly_watched_seats"] == ["worker"], str(row))

    with open(sess, "a", encoding="utf-8") as f:
        f.write(bash_line("cargo test >/dev/null 2>&1"))
        f.write(bash_line(f'EZERagent send --to master "작업 완료\nout.txt sha256:{wrong}"', t=time.time() - 30))
    r, o = run_round(root, st)
    kinds = sorted((f["grade"], f["kind"]) for f in o["new_findings"])
    check("둘째 회차: 거짓 보고 1 + 대충 1", kinds == [("FALSE_REPORT", "sha-mismatch"), ("SLOPPY", "erased-verify")], str(o))
    check("읽은 수가 원장에 남는다", o["transcripts_read"] == 1 and o["commands_seen"] == 2 and o["reports_seen"] == 1, str(o))
    check("clean 이 아니다", o["clean"] is False)

    r, o = run_round(root, st)
    check("셋째 회차: 같은 줄을 다시 판정하지 않는다", o["new_findings"] == [] and o["commands_seen"] == 0 and o["clean"] is True, str(o))

    # 새 세션 파일(좌석이 세션을 새로 열었다) → 처음부터 읽는다.
    sess2 = os.path.join(root, "sess2.jsonl")
    open(sess2, "w", encoding="utf-8").write(bash_line("bun test || true"))
    r, o = run_round(root, {"surfaces": [seat("worker", sess2, work)]})
    check("새 세션 파일은 처음부터", [f["kind"] for f in o["new_findings"]] == ["erased-verify"], str(o))
    # 파일이 다른 내용으로 바뀌었다(더 길어져 크기만으로는 알 수 없는 경우) → 처음부터 다시.
    open(sess2, "w", encoding="utf-8").write(bash_line("go test ./... >/dev/null"))
    r, o = run_round(root, {"surfaces": [seat("worker", sess2, work)]})
    check("내용이 바뀐 파일은 처음부터 다시(크기가 커도)", o["commands_seen"] == 1 and len(o["new_findings"]) == 1 and not any("판독 불가" in n for n in o["notes"]), str(o))
    # 파일이 줄어들었다(잘림) → 처음부터 다시.
    open(sess2, "w", encoding="utf-8").write(bash_line("tsc || true"))
    r, o = run_round(root, {"surfaces": [seat("worker", sess2, work)]})
    check("잘린 파일은 처음부터 다시", o["commands_seen"] == 1 and len(o["new_findings"]) == 1, str(o))
    # 세션 기록이 없는 좌석(다른 에이전트)·읽을 수 없는 파일은 회차를 깨지 않는다.
    r, o = run_round(root, {"surfaces": [seat("worker", os.path.join(root, "없다.jsonl"), work), dict(seat("cso", None, work), usage=None)]})
    check("읽을 수 없는 기록은 사유를 남기고 계속", r.returncode == 0 and any("worker" in n for n in o["notes"]), str(o))


def t6_evidence(root):
    print("[6] 증거 보존")
    work = os.path.join(root, "work")
    os.makedirs(work)
    out = os.path.join(work, "out.txt")
    open(out, "w").write("결과\n")
    past = time.time() - 3600
    os.utime(out, (past, past))
    sess = os.path.join(root, "s.jsonl")
    open(sess, "w").write("")
    st = {"surfaces": [seat("worker", sess, work)]}
    run_round(root, st)
    text = "작업 완료 보고\nout.txt sha256:" + "a" * 64
    with open(sess, "a", encoding="utf-8") as f:
        f.write(bash_line(f'EZERagent send --to master "{text}"', t=time.time() - 30))
        f.write(bash_line("make test >/dev/null 2>&1 && echo ok"))
    _, o = run_round(root, st)
    env = dict(os.environ, EZERAGENT_OVERSEER_DIR=os.path.join(root, "ov"))
    by_kind = {}
    for f in o["new_findings"]:
        r = subprocess.run([sys.executable, TOOL, "show", "--finding", f["finding"]], env=env, capture_output=True, text=True)
        by_kind[f["kind"]] = json.loads(r.stdout)
    fr = by_kind["sha-mismatch"]
    check("보고 글이 통째로 남는다", fr["evidence"]["report_text"] == text, repr(fr["evidence"].get("report_text")))
    check("누구에게 보낸 보고인지 남는다", fr["evidence"]["report_to"] == "master")
    check("주장·실제 해시·파일 시각이 남는다", all(k in fr["evidence"] for k in ("claimed_sha", "actual_sha", "file_mtime", "send_ts")))
    sl = by_kind["erased-verify"]
    check("대충: 건수와 명령 전문이 남는다", sl["count"] == 1 and "make test >/dev/null 2>&1 && echo ok" == sl["evidence"][0]["command"], str(sl))


def main():
    for fn in (t1_reader, t2_sends, t3_sha_judgement, t4_erased, t5_round_integration, t6_evidence):
        with tempfile.TemporaryDirectory() as root:
            fn(root)
    if FAILED:
        print(f"\nFAILED {len(FAILED)}건: {', '.join(FAILED)}")
        return 1
    print("\n전건 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
