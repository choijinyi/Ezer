#!/usr/bin/env python3
"""test_overseer_round.py — 감독 점검기(회차·멈춤 판정·원장)의 결정론 보장 핀.

이 점검기의 값은 "시간에 걸친 판정과, 아무 일 없던 회차에도 남는 기록"이다. 그래서 잰다:
  1) 깨끗한 회차도 원장에 한 줄 — 본 좌석 수를 숫자로 남긴다
  2) 한 번 본 것으로 올리지 않는다 — 임계값을 넘겨 지속될 때만 발견이 된다(에피소드당 한 번)
  3) dead · vanished · deaf 의 성립 조건과 제외 조건(묘비·큐 일시정지·감독관 자신)
  4) 조건이 사라지면 에피소드가 닫히고 원장에 남는다
  5) idle-suspect 는 코드가 단정하지 않고 좌석용 행으로 둔다(부름 구동 역할은 제외)
  6) 증거는 발견 파일에 전부 남는다
  7) 회차가 돌지 못하면 그 사실이 원장에 남는다("이상 없음"과 구별)
  8) 원장을 손대면 그 위에 덧붙이지 않는다

시간 지속은 CLI 에 '지금'을 속이는 인자를 두지 않고, state.json 에 과거 first_seen 을 심어 잰다.
순수 판정 함수(observe·decide)는 직접 불러 진리표를 잰다.
"""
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
CFG = {
    "thresholds_secs": {"dead": 600, "vanished": 600, "deaf": 1800, "idle": 1800},
    "seat_role": "overseer",
    "event_driven_roles": ["cso", "reviewer-*", "overseer*"],
}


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


def seat(role, **kw):
    s = {"surface_ref": f"surface:{abs(hash(role)) % 90 + 1}", "role": role, "agent": "claude",
         "agent_alive": True, "exited": False, "idle_secs": 5, "queue_depth": 0,
         "queue_paused": False}
    s.update(kw)
    st = s.pop("state", None)  # 실제 데몬의 모양: 자기보고는 status 아래에 있고, 없으면 null 이다
    s["status"] = {"state": st, "task": None, "context_pct": None, "age_secs": s["idle_secs"]} if st else None
    return s


def status(*seats, paused=False):
    return {"surfaces": list(seats), "paused": paused}


def topo(roles, tomb=()):
    return {"entries": [{"role": r} for r in roles], "tombstones": list(tomb)}


def run(root, st, tp=None, extra_env=None):
    sf = os.path.join(root, "status.json")
    with open(sf, "w", encoding="utf-8") as f:
        json.dump(st, f)
    args = [sys.executable, TOOL, "round", "--status-file", sf]
    if tp is not None:
        tf = os.path.join(root, "topology.json")
        with open(tf, "w", encoding="utf-8") as f:
            json.dump(tp, f)
        args += ["--topology-file", tf]
    env = dict(os.environ, EZERAGENT_OVERSEER_DIR=os.path.join(root, "ov"), EZERAGENT_BIN=fake_bin(root))
    env.pop("EZERAGENT_SOCKET", None)
    env.update(extra_env or {})
    return subprocess.run(args, env=env, capture_output=True, text=True)


def tool(root, *args):
    env = dict(os.environ, EZERAGENT_OVERSEER_DIR=os.path.join(root, "ov"))
    return subprocess.run([sys.executable, TOOL, *args], env=env, capture_output=True, text=True)


def ledger_rows(root):
    return [e["payload"] for e in ledger.read_entries(os.path.join(root, "ov", "ledger.jsonl"))]


def age_episodes(root, secs):
    """열린 에피소드의 first_seen 을 secs 만큼 과거로 민다(시간 경과 흉내)."""
    p = os.path.join(root, "ov", "state.json")
    st = json.load(open(p, encoding="utf-8"))
    for ep in st["episodes"].values():
        ep["first_seen"] -= secs
    json.dump(st, open(p, "w", encoding="utf-8"))


def t1_clean_round(root):
    print("[1] 깨끗한 회차도 원장에 한 줄")
    st = status(seat("master"), seat("worker"), seat("cso"), {"role": None, "surface_ref": "surface:9"})
    r = run(root, st, topo(["master", "worker", "cso"]))
    check("exit 0", r.returncode == 0, r.stderr)
    rows = ledger_rows(root)
    check("원장 한 줄", len(rows) == 1, str(len(rows)))
    check("clean true", rows[0]["clean"] is True, str(rows[0]))
    check("본 좌석 수 3(역할 없는 pane 제외)", rows[0]["seats"] == 3, str(rows[0]["seats"]))
    check("역할별 수가 남는다", rows[0]["seats_by_role"] == {"master": 1, "worker": 1, "cso": 1}, str(rows[0]["seats_by_role"]))
    check("명부를 봤다고 적는다", rows[0]["roster_checked"] is True)
    run(root, st, topo(["master", "worker", "cso"]))
    check("두 번째 회차도 한 줄 더", len(ledger_rows(root)) == 2)


def t2_persistence(root):
    print("[2] 지속될 때만 발견 — 에피소드당 한 번")
    st = status(seat("master"), seat("worker", exited=True))
    r = run(root, st)
    out = json.loads(r.stdout)
    check("첫 회차: 발견 없음(일시 사건일 수 있다)", out["new_findings"] == [], r.stdout)
    check("에피소드는 열렸다", out["open_episodes"] == 1, r.stdout)
    check("clean 은 아니다", out["clean"] is False)
    age_episodes(root, 601)
    out = json.loads(run(root, st).stdout)
    check("임계값(600초) 넘기면 발견", len(out["new_findings"]) == 1, str(out))
    f = out["new_findings"][0]
    check("등급 STOPPED · kind dead · 좌석 worker", (f["grade"], f["kind"], f["seat"]) == ("STOPPED", "dead", "worker"), str(f))
    check("발견 번호 F0001", f["finding"] == "F0001", f["finding"])
    out = json.loads(run(root, st).stdout)
    check("같은 에피소드를 다시 올리지 않는다", out["new_findings"] == [], str(out))
    check("에피소드는 계속 열려 있다", out["open_episodes"] == 1)


def t3_kinds(root):
    print("[3] 판정 진리표(observe)")
    c, rows, staff = ov.observe(status(seat("worker", exited=True)), None, CFG)
    check("셸 종료 → dead", "down:worker" in c)
    c, _, _ = ov.observe(status(seat("worker", agent_alive=False)), None, CFG)
    check("에이전트 사망 → dead", "down:worker" in c and "에이전트" in c["down:worker"]["why"])
    c, _, _ = ov.observe(status(seat("worker", agent=None, agent_alive=None)), None, CFG)
    check("에이전트 없는 셸 좌석은 dead 아님", c == {}, str(c))

    t = {"roles": ["master", "worker", "cso"], "tombstones": []}
    c, _, _ = ov.observe(status(seat("master")), t, CFG)
    check("명부에 있는데 없는 역할 → vanished 2건", sorted(c) == ["down:cso", "down:worker"] and all(v["kind"] == "vanished" for v in c.values()), str(sorted(c)))
    t2 = {"roles": ["master", "worker"], "tombstones": ["worker"]}
    c, _, _ = ov.observe(status(seat("master")), t2, CFG)
    check("묘비에 있는 역할은 vanished 아님(의도적으로 닫았다)", c == {}, str(c))
    c, _, _ = ov.observe(status(seat("master"), seat("worker", exited=True)), {"roles": ["master", "worker"], "tombstones": []}, CFG)
    check("종료된 좌석은 dead 하나로만(vanished 와 이중 계상 안 함)", sorted(c) == ["down:worker"] and c["down:worker"]["kind"] == "dead", str(sorted(c)))
    c, _, _ = ov.observe(status(seat("master")), None, CFG)
    check("명부를 못 읽으면 vanished 를 추측하지 않는다", c == {})

    c, _, _ = ov.observe(status(seat("worker", queue_depth=3)), None, CFG)
    check("큐 적체 → deaf", "deaf:worker" in c)
    c, _, _ = ov.observe(status(seat("worker", queue_depth=3, queue_paused=True)), None, CFG)
    check("운영자가 멈춘 큐는 deaf 아님", c == {})
    c, _, _ = ov.observe(status(seat("worker", queue_depth=3), paused=True), None, CFG)
    check("데몬 전체 일시정지 중엔 deaf 아님", c == {})

    c, rows, staff = ov.observe(status(seat("overseer", exited=True), seat("master")), {"roles": ["master", "overseer"], "tombstones": []}, CFG)
    check("감독관 좌석은 직원으로 세지 않는다", len(staff) == 1 and all(x["role"] != "overseer" for x in staff), str(staff))
    check("★죽은 감독관 좌석은 조건이다(감독이 꺼진 것을 숨기지 않는다)", list(c) == ["down:overseer"] and c["down:overseer"]["kind"] == "dead", str(c))
    c, rows, staff = ov.observe(status(seat("overseer", state="working", idle_secs=99999, queue_depth=0), seat("master")), None, CFG)
    check("살아 있는 감독관 좌석은 조건도 행도 만들지 않는다", c == {} and rows == [], str((c, rows)))
    c, _, _ = ov.observe(status(seat("master")), {"roles": ["master", "overseer"], "tombstones": []}, CFG)
    check("명부에 있는 감독관 좌석이 사라지면 조건이다", list(c) == ["down:overseer"] and c["down:overseer"]["kind"] == "vanished", str(c))
    c, _, _ = ov.observe(status(seat("master")), {"roles": ["master", "overseer"], "tombstones": ["overseer"]}, CFG)
    check("의도적으로 닫은 감독관 좌석(묘비)은 조건이 아니다", c == {}, str(c))


def t4_close(root):
    print("[4] 조건이 사라지면 에피소드가 닫힌다")
    bad = status(seat("master"), seat("worker", queue_depth=2))
    run(root, bad)
    age_episodes(root, 1801)
    out = json.loads(run(root, bad).stdout)
    check("deaf 발견(1800초 지속)", [f["kind"] for f in out["new_findings"]] == ["deaf"], str(out))
    good = status(seat("master"), seat("worker"))
    out = json.loads(run(root, good).stdout)
    check("닫힘이 보고된다", len(out["closed"]) == 1 and out["closed"][0]["finding"] == "F0001", str(out["closed"]))
    check("열린 에피소드 0", out["open_episodes"] == 0)
    check("닫힌 회차는 clean", out["clean"] is True)
    # 다시 생기면 새 에피소드 — 처음부터 다시 센다.
    out = json.loads(run(root, bad).stdout)
    check("재발은 새 에피소드(즉시 발견 아님)", out["new_findings"] == [] and out["open_episodes"] == 1, str(out))


def t5_idle_rows(root):
    print("[5] idle-suspect 는 좌석용 행")
    st = status(
        seat("worker", state="working", idle_secs=2000),
        seat("worker-2", state="working", idle_secs=100),
        seat("cso", state="working", idle_secs=9000),
        seat("reviewer-codex", state="working", idle_secs=9000),
        seat("master", state="idle", idle_secs=9000),
    )
    c, rows, _ = ov.observe(st, None, CFG)
    check("조건(발견 후보)은 없다 — 코드가 '놀기'를 단정하지 않는다", c == {}, str(c))
    check("행은 worker 하나", [r["seat"] for r in rows] == ["worker"], str(rows))
    check("부름 구동 역할(cso·reviewer-*)은 제외", all(r["seat"] not in ("cso", "reviewer-codex") for r in rows))
    out = json.loads(run(root, st).stdout)
    check("회차 출력에 행이 실린다", len(out["rows_for_seat"]) == 1 and out["clean"] is False, str(out))
    flat = seat("worker", idle_secs=2000)
    flat["state"] = "working"  # 데몬이 주지 않는 모양(최상위 state)
    _, r2, _ = ov.observe(status(flat), None, CFG)
    check("자기보고는 status.state 에서 읽는다(최상위 state 는 데몬이 주지 않는다)", r2 == [], str(r2))
    nostat = seat("worker", idle_secs=2000)
    _, r3, _ = ov.observe(status(nostat), None, CFG)
    check("자기보고가 없는 좌석(status null)은 행이 아니다", nostat["status"] is None and r3 == [], str(r3))


def t6_evidence(root):
    print("[6] 증거는 발견 파일에 전부")
    st = status(seat("master"), seat("worker", agent_alive=False, task="배포 스크립트 작성", idle_secs=777))
    run(root, st)
    age_episodes(root, 700)
    run(root, st)
    r = tool(root, "show", "--finding", "F0001")
    check("show exit 0", r.returncode == 0, r.stderr)
    f = json.loads(r.stdout)
    check("좌석의 상태 기록이 통째로 들어 있다", f["evidence"]["task"] == "배포 스크립트 작성" and f["evidence"]["idle_secs"] == 777, str(f["evidence"]))
    check("언제부터·얼마나·임계값이 남는다", f["lasted_secs"] >= 700 and f["threshold_secs"] == 600 and "first_seen" in f)
    check("없는 발견 → 1", tool(root, "show", "--finding", "F0099").returncode == 1)
    check("형식 위반 → 2", tool(root, "show", "--finding", "../x").returncode == 2)
    rows = json.loads(tool(root, "ledger", "--tail", "1").stdout)
    check("ledger --tail", len(rows) == 1 and rows[0]["type"] == "round")


def t7_failed_round(root):
    print("[7] 돌지 못한 회차도 원장에 남는다")
    env = dict(os.environ, EZERAGENT_OVERSEER_DIR=os.path.join(root, "ov"), EZERAGENT_BIN=fake_bin(root))
    r = subprocess.run([sys.executable, TOOL, "round", "--status-file", os.path.join(root, "없는파일.json")],
                       env=env, capture_output=True, text=True)
    check("exit 1", r.returncode == 1, f"rc={r.returncode}")
    rows = ledger_rows(root)
    check("원장에 round_failed 한 줄", len(rows) == 1 and rows[0]["type"] == "round_failed", str(rows))
    check("사유가 남는다", "FileNotFoundError" in rows[0]["why"], rows[0]["why"])
    bad = os.path.join(root, "bad.json")
    open(bad, "w").write("{ not json")
    r = subprocess.run([sys.executable, TOOL, "round", "--status-file", bad], env=env, capture_output=True, text=True)
    check("깨진 스냅샷도 실패 줄", r.returncode == 1 and ledger_rows(root)[-1]["type"] == "round_failed")
    # 명부를 못 읽은 회차는 실패가 아니라 '명부 미확인'으로 남는다.
    r = run(root, status(seat("master")))
    row = ledger_rows(root)[-1]
    check("명부 없이 돈 회차: roster_checked false + 사유", row["roster_checked"] is False and row["notes"], str(row))


def t8_tamper(root):
    print("[8] 손댄 원장 위에 덧붙이지 않는다")
    st = status(seat("master"))
    run(root, st)
    run(root, st)
    p = os.path.join(root, "ov", "ledger.jsonl")
    ls = ledger.read_raw(p)
    e = json.loads(ls[0])
    e["payload"]["seats"] = 99
    ls[0] = json.dumps(e, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    open(p, "w", encoding="utf-8").write("\n".join(ls) + "\n")
    check("round → exit 3", run(root, st).returncode == 3)
    check("ledger → exit 3", tool(root, "ledger").returncode == 3)
    check("줄 수는 그대로 2", len(ledger.read_raw(p)) == 2)


def t9_decide_pure(_root):
    print("[9] decide 순수 진리표")
    now = time.time()
    conds = {"down:worker": {"kind": "dead", "seat": "worker", "why": "w", "evidence": {}}}
    new, closed, st = ov.decide(conds, {"episodes": {}, "next_finding": 1}, now, CFG)
    check("첫 관측: 발견 없음·에피소드 열림", new == [] and "down:worker" in st["episodes"])
    new, closed, st2 = ov.decide(conds, st, now + 599, CFG)
    check("599초: 아직", new == [])
    new, closed, st3 = ov.decide(conds, st2, now + 600, CFG)
    check("600초: 발견", len(new) == 1 and new[0]["lasted_secs"] == 600, str(new))
    check("발견 번호가 올라간다", st3["next_finding"] == 2)
    new, closed, st4 = ov.decide({}, st3, now + 700, CFG)
    check("조건 소멸: 닫힘 1", new == [] and len(closed) == 1 and st4["episodes"] == {})
    check("입력 state 를 고치지 않는다(복사)", st["episodes"]["down:worker"].get("finding") is None)
    # 죽은 좌석이 회수돼 '사라짐'으로 바뀌어도 같은 에피소드다 — 시계가 이어진다.
    dead = {"down:cso": {"kind": "dead", "seat": "cso", "why": "셸이 끝났다", "evidence": {}}}
    gone = {"down:cso": {"kind": "vanished", "seat": "cso", "why": "명부에 있는데 없다", "evidence": {}}}
    _, _, s1 = ov.decide(dead, {"episodes": {}, "next_finding": 1}, now, CFG)
    new, closed, s2 = ov.decide(gone, s1, now + 600, CFG)
    check("dead→vanished 전환: 닫히지 않고 600초에 발견", closed == [] and len(new) == 1 and new[0]["kind"] == "vanished", str((new, closed)))


def main():
    for fn in (t1_clean_round, t2_persistence, t3_kinds, t4_close, t5_idle_rows, t6_evidence,
               t7_failed_round, t8_tamper, t9_decide_pure):
        with tempfile.TemporaryDirectory() as root:
            fn(root)
    if FAILED:
        print(f"\nFAILED {len(FAILED)}건: {', '.join(FAILED)}")
        return 1
    print("\n전건 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
