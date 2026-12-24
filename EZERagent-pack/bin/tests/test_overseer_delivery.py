#!/usr/bin/env python3
"""test_overseer_delivery.py — 감독 점검기의 전달 경로 핀.

전달에서 틀리면 안 되는 것은 '누구에게 가는가'다. 감시 대상이 자기에 대한 보고를 거를 수 있으면
감독이 무의미해진다. 그래서 잰다:
  1) 받는 곳 진리표 — 직원 건은 대표에게, 대표 건은 한 단계 위로(부서→본부 · 본부→오너)
  2) 실제 호출 — 대표에게는 이 레인 소켓으로, 본부로는 소켓 지정을 걷어 내고, 오너에게는 승인 피드로
  3) 대표가 지금 멈춰 있으면 대표 앞 발견을 한 단계 위로 올린다(죽은 좌석에 보내지 않는다)
  4) 전달에 실패하면 한 단계 위로 한 번 더 시도하고, 실패를 원장에 남긴다
  5) 한 회차에 받는 곳마다 한 통 · 한 줄
  6) 멈춤이 이어지면 지속 시간이 배가 될 때 다시 알리고, 에피소드당 3통에서 멈춘다
  7) SLOPPY 는 그 자리에서 알리지 않고 날이 바뀐 뒤 한 줄로
  8) 깨끗한 회차는 아무것도 보내지 않는다

테스트는 가짜 EZERagent(호출을 기록만 한다)를 물려 돈다 — 진짜 좌석에 메시지가 가지 않는다.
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


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def fake_bin(root):
    """호출(argv·소켓 env)을 기록하는 가짜 EZERagent. FAKE_FAIL 에 든 하위 명령은 실패한다."""
    p = os.path.join(root, "fake-EZERagent")
    if not os.path.exists(p):
        with open(p, "w", encoding="utf-8") as f:
            f.write(
                "#!" + sys.executable + "\n"
                "import json, os, sys\n"
                "open(os.environ['FAKE_LOG'], 'a', encoding='utf-8').write(json.dumps({'argv': sys.argv[1:],"
                " 'socket': os.environ.get('EZERAGENT_SOCKET')}, ensure_ascii=False) + '\\n')\n"
                "fail = [x for x in os.environ.get('FAKE_FAIL', '').split(',') if x]\n"
                "if sys.argv[1:2] and sys.argv[1] in fail:\n"
                "    sys.stderr.write('가짜 실패'); sys.exit(1)\n"
            )
        os.chmod(p, 0o755)
    return p


def calls(root):
    p = os.path.join(root, "calls.jsonl")
    if not os.path.exists(p):
        return []
    return [json.loads(ln) for ln in open(p, encoding="utf-8") if ln.strip()]


def clear_calls(root):
    p = os.path.join(root, "calls.jsonl")
    if os.path.exists(p):
        os.unlink(p)


def seat(role, **kw):
    s = {"surface_ref": "surface:1", "role": role, "agent": "claude", "agent_alive": True,
         "exited": False, "idle_secs": 5, "queue_depth": 0, "queue_paused": False,
         "usage": None}
    s.update(kw)
    st = s.pop("state", None)  # 실제 데몬의 모양: 자기보고는 status 아래에 있고, 없으면 null 이다
    s["status"] = {"state": st, "task": None, "context_pct": None, "age_secs": s["idle_secs"]} if st else None
    return s


def status(*seats, dept=None):
    d = {"is_dept_lane": bool(dept),
         "state_dir": f"/x/EZERagent-dept-{dept}" if dept else "/x/EZERagent"}
    return {"surfaces": list(seats), "paused": False, "daemon": d}


def run(root, st, fail="", socket="/x/EZERagent-dept-dept-3/EZERagent.sock"):
    sf = os.path.join(root, "status.json")
    json.dump(st, open(sf, "w", encoding="utf-8"))
    tf = os.path.join(root, "topology.json")
    json.dump({"entries": [{"role": s["role"]} for s in st["surfaces"]], "tombstones": []}, open(tf, "w"))
    env = dict(os.environ, EZERAGENT_OVERSEER_DIR=os.path.join(root, "ov"), EZERAGENT_BIN=fake_bin(root),
               FAKE_LOG=os.path.join(root, "calls.jsonl"), FAKE_FAIL=fail, EZERAGENT_SOCKET=socket)
    r = subprocess.run([sys.executable, TOOL, "round", "--status-file", sf, "--topology-file", tf],
                       env=env, capture_output=True, text=True)
    return r, (json.loads(r.stdout) if r.returncode == 0 else None)


def age(root, secs):
    p = os.path.join(root, "ov", "state.json")
    st = json.load(open(p, encoding="utf-8"))
    for ep in st["episodes"].values():
        ep["first_seen"] -= secs
    json.dump(st, open(p, "w", encoding="utf-8"))


def make_down(root, st, secs=601, **kw):
    """한 회차 돌려 에피소드를 열고, 시간을 밀고, 다시 돌려 발견을 낸다."""
    run(root, st, **kw)
    age(root, secs)
    clear_calls(root)
    return run(root, st, **kw)


def t1_receivers(_root):
    print("[1] 받는 곳 진리표")
    r = ov.receiver_of
    check("부서: 워커 건 → 대표", r("worker", "master", True) == "head")
    check("부서: cso·리뷰어 건 → 대표", r("cso", "master", True) == "head" and r("reviewer-codex", "master", True) == "head")
    check("부서: 대표 건 → 본부(대표 자신에게 가지 않는다)", r("master", "master", True) == "office")
    check("본부: 워커 건 → 본부 대표", r("worker", "master", False) == "head")
    check("본부: 본부 대표 건 → 오너", r("master", "master", False) == "owner")
    u = ov.one_level_up
    check("한 단계 위: 부서 대표 → 본부", u("head", True) == "office")
    check("한 단계 위: 본부 대표 → 오너", u("head", False) == "owner")
    check("한 단계 위: 본부 → 오너 · 오너 → 오너", u("office", True) == "owner" and u("owner", False) == "owner")
    check("레인 이름: 부서", ov.lane_of(status(dept="dept-3")) == (True, "dept-3"))
    check("레인 이름: 본부", ov.lane_of(status()) == (False, "본부"))
    check("레인 정보가 없으면 본부로 본다", ov.lane_of({}) == (False, "본부"))


def t2_actual_calls(root):
    print("[2] 실제 호출")
    sock = "/x/EZERagent-dept-dept-3/EZERagent.sock"
    # 부서 워커가 멈춤 → 이 레인의 대표에게, 이 레인 소켓으로.
    r, o = make_down(root, status(seat("master"), seat("worker", exited=True), dept="dept-3"))
    c = calls(root)
    check("한 번 호출", len(c) == 1, str(c))
    check("send --queued --to master", c[0]["argv"][:4] == ["send", "--queued", "--to", "master"], str(c[0]["argv"][:4]))
    check("이 레인 소켓 그대로", c[0]["socket"] == sock, str(c[0]["socket"]))
    text = c[0]["argv"][4]
    check("한 줄이다(줄바꿈이 좌석에서 Enter 가 된다)", "\n" not in text)
    check("레인·번호·등급·좌석이 들어 있다", all(k in text for k in ("[감독 dept-3]", "F0001", "STOPPED", "worker")), text)
    check("원장에 전달 결과가 남는다", o["messages"] == [{"class": "NOW", "dest": "head", "findings": ["F0001"], "delivered": True, "rerouted": False}], str(o["messages"]))


def t3_head_is_subject(root):
    print("[3] 대표에 대한 발견은 대표에게 가지 않는다")
    r, o = make_down(root, status(seat("master", agent_alive=False), seat("worker"), dept="dept-3"))
    c = calls(root)
    check("본부로 한 통", len(c) == 1 and c[0]["argv"][:4] == ["send", "--queued", "--to", "master"], str(c))
    check("★소켓 지정을 걷어 냈다(본부 데몬으로 간다)", c[0]["socket"] is None, str(c[0]["socket"]))
    check("dest office", o["messages"][0]["dest"] == "office")
    with tempfile.TemporaryDirectory() as r2:
        r, o = make_down(r2, status(seat("master", agent_alive=False), seat("worker")), socket="/x/EZERagent/EZERagent.sock")
        c = calls(r2)
        check("본부 레인의 대표 건 → 오너 승인 피드", len(c) == 1 and c[0]["argv"][:3] == ["feed", "push", "--kind"] and "overseer" in c[0]["argv"], str(c))
        check("★본부 레인에서는 물려 있는 데몬이 곧 본부다(소켓 그대로)", c[0]["socket"] == "/x/EZERagent/EZERagent.sock", str(c[0]["socket"]))
        check("dest owner", o["messages"][0]["dest"] == "owner")


def t4_head_down_reroute(root):
    print("[4] 대표가 멈춰 있으면 직원 건도 한 단계 위로 — 한 통으로 묶는다")
    st = status(seat("master", exited=True), seat("worker", exited=True), seat("cso", exited=True), dept="dept-3")
    r, o = make_down(root, st)
    c = calls(root)
    check("한 통만 보낸다(대표 건 + 직원 건 2 = 본부로 묶음)", len(c) == 1, str([x["argv"][:4] for x in c]))
    check("본부로 간다", c[0]["socket"] is None)
    text = c[0]["argv"][4]
    check("세 발견이 한 줄에 다 있다", all(f in text for f in ("F0001", "F0002", "F0003")) and "\n" not in text, text)
    check("올려 보낸 사유가 적힌다", "한 단계 위로 올림" in text, text)
    check("원장: rerouted true", o["messages"][0]["rerouted"] is True and sorted(o["messages"][0]["findings"]) == ["F0001", "F0002", "F0003"], str(o["messages"]))


def t5_delivery_failure(root):
    print("[5] 전달 실패 → 한 단계 위로 한 번 더")
    r, o = make_down(root, status(seat("master"), seat("worker", exited=True), dept="dept-3"), fail="send")
    c = calls(root)
    check("대표에게 시도 → 본부로 재시도(둘 다 send 라 둘 다 실패)", [x["socket"] is None for x in c] == [False, True], str(c))
    m = o["messages"][0]
    check("원장에 실패와 대체 시도가 남는다", m["delivered"] is False and "가짜 실패" in m["error"] and m["fallback"]["dest"] == "office" and m["fallback"]["delivered"] is False, str(m))
    check("회차 자체는 실패가 아니다(발견은 파일에 남았다)", r.returncode == 0 and os.path.exists(os.path.join(root, "ov", "findings", "F0001.json")))
    with tempfile.TemporaryDirectory() as r2:
        # 본부 레인: 대표에게 send 실패 → 오너 피드로(feed 는 성공).
        r, o = make_down(r2, status(seat("master"), seat("worker", exited=True)), fail="send", socket="/x/EZERagent/EZERagent.sock")
        m = o["messages"][0]
        check("본부 레인: send 실패 → 오너 피드로 대체 성공", m["delivered"] is False and m["fallback"] == {"dest": "owner", "delivered": True}, str(m))
        check("대체 통에 원래 받는 곳 실패가 적힌다", "전달 실패" in calls(r2)[-1]["argv"][-1], calls(r2)[-1]["argv"][-1])
    with tempfile.TemporaryDirectory() as r3:
        # 부서 레인: 본부로 보내는 send 가 실패 → 오너 피드로. 이때도 본부 데몬으로 가야 한다.
        r, o = make_down(r3, status(seat("master", exited=True), seat("worker"), dept="dept-3"), fail="send")
        c = calls(r3)
        m = o["messages"][0]
        check("부서 레인: 본부 send 실패 → 오너 피드로 대체", m["dest"] == "office" and m["fallback"] == {"dest": "owner", "delivered": True}, str(m))
        check("부서에서 올리는 오너 피드는 본부 데몬으로(소켓 걷어 냄)", c[-1]["argv"][:2] == ["feed", "push"] and c[-1]["socket"] is None, str(c[-1]))


def t6_renotify(root):
    print("[6] 멈춤이 이어지면 다시 알린다 — 최대 3통")
    st = status(seat("master"), seat("worker", exited=True), dept="dept-3")
    make_down(root, st, secs=601)          # 1통째(지속 ~601초)
    clear_calls(root)
    age(root, 300)                         # ~901초 — 아직 배가 아니다
    run(root, st)
    check("배가 되기 전엔 다시 알리지 않는다", calls(root) == [], str(calls(root)))
    age(root, 400)                         # ~1301초 ≥ 2×601
    r, o = run(root, st)
    c = calls(root)
    check("배가 되면 2통째", len(c) == 1 and "[2번째 알림]" in c[0]["argv"][4], str(c))
    check("새 발견 번호를 만들지 않는다(같은 에피소드)", o["new_findings"] == [] and "F0001" in c[0]["argv"][4])
    clear_calls(root)
    age(root, 1400)                        # ~2700초 ≥ 2×1301
    run(root, st)
    check("3통째", len(calls(root)) == 1 and "[3번째 알림]" in calls(root)[0]["argv"][4], str(calls(root)))
    clear_calls(root)
    age(root, 99999)
    run(root, st)
    check("3통 뒤로는 더 보내지 않는다", calls(root) == [], str(calls(root)))


def t7_daily(root):
    print("[7] SLOPPY 는 하루 한 줄")
    sess = os.path.join(root, "s.jsonl")
    open(sess, "w").write("")
    st = status(seat("master"), seat("worker", usage={"session_file": sess}, cwd=root), dept="dept-3")
    run(root, st)
    line = json.dumps({"type": "assistant", "timestamp": "2026-12-24T01:00:00Z", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": "cargo test >/dev/null 2>&1; pytest || true"}}]}}) + "\n"
    open(sess, "a").write(line)
    clear_calls(root)
    r, o = run(root, st)
    check("SLOPPY 발견이 났다(2건)", [(f["grade"], f["kind"]) for f in o["new_findings"]] == [("SLOPPY", "erased-verify")], str(o["new_findings"]))
    check("그 자리에서 알리지 않는다", calls(root) == [] and o["messages"] == [], str(calls(root)))
    sp = os.path.join(root, "ov", "state.json")
    state = json.load(open(sp, encoding="utf-8"))
    today = time.strftime("%Y-%m-%d")
    check("오늘 누계에 2건이 쌓였다", state["daily"] == {today: {"head": {"worker": 2}}}, str(state.get("daily")))
    # 날이 바뀌었다(누계의 날짜를 어제로 민다).
    state["daily"] = {"2026-01-01": state["daily"][today]}
    json.dump(state, open(sp, "w", encoding="utf-8"))
    r, o = run(root, st)
    c = calls(root)
    check("날이 바뀐 뒤 첫 회차에 한 줄", len(c) == 1 and "일일 집계" in c[0]["argv"][4] and "worker 2건" in c[0]["argv"][4], str(c))
    check("class DAILY 로 원장에 남는다", o["messages"][0]["class"] == "DAILY" and o["messages"][0]["delivered"] is True, str(o["messages"]))
    clear_calls(root)
    run(root, st)
    check("한 번 보낸 집계는 다시 보내지 않는다", calls(root) == [])


def t8_clean_sends_nothing(root):
    print("[8] 깨끗한 회차·관찰만 한 회차는 보내지 않는다")
    r, o = run(root, status(seat("master"), seat("worker"), dept="dept-3"))
    check("깨끗한 회차: 호출 0", calls(root) == [] and o["messages"] == [] and o["clean"] is True)
    r, o = run(root, status(seat("master"), seat("worker", exited=True), dept="dept-3"))
    check("처음 본 멈춤(임계 전): 호출 0", calls(root) == [] and o["messages"] == [], str(calls(root)))
    row = [e["payload"] for e in ledger.read_entries(os.path.join(root, "ov", "ledger.jsonl"))][-1]
    check("원장에 레인 이름이 남는다", row["lane"] == "dept-3", str(row.get("lane")))


def t9_plan_pure(_root):
    print("[9] plan_messages 순수 진리표")
    items = [
        {"finding": "F0001", "grade": "STOPPED", "kind": "dead", "seat": "worker", "why": "셸이\n끝났다", "lasted_secs": 720},
        {"finding": "F0002", "grade": "FALSE_REPORT", "kind": "sha-mismatch", "seat": "cso", "why": "해시가 다르다"},
        {"finding": "F0003", "grade": "STOPPED", "kind": "dead", "seat": "master", "why": "에이전트 사망", "lasted_secs": 600},
    ]
    p = ov.plan_messages(items, False, "master", True, "dept-3")
    check("받는 곳 둘(대표·본부)", sorted(p) == ["head", "office"], str(sorted(p)))
    check("대표 앞: 직원 건 둘이 한 통", p["head"]["findings"] == ["F0001", "F0002"] and " ┃ " in p["head"]["text"])
    check("본부 앞: 대표 건", p["office"]["findings"] == ["F0003"])
    check("사유의 줄바꿈은 공백으로", "셸이 끝났다" in p["head"]["text"] and "\n" not in p["head"]["text"])
    check("지속 시간이 분으로 적힌다", "(지속 12분)" in p["head"]["text"], p["head"]["text"])
    p = ov.plan_messages(items, True, "master", True, "dept-3")
    check("대표가 멈췄으면 전부 본부로 한 통", sorted(p) == ["office"] and len(p["office"]["findings"]) == 3)
    p = ov.plan_messages(items, True, "master", False, "본부")
    check("본부 레인에서 대표가 멈췄으면 전부 오너로", sorted(p) == ["owner"] and len(p["owner"]["findings"]) == 3)
    check("항목이 없으면 계획도 없다", ov.plan_messages([], False, "master", True, "x") == {})


def main():
    for fn in (t1_receivers, t2_actual_calls, t3_head_is_subject, t4_head_down_reroute,
               t5_delivery_failure, t6_renotify, t7_daily, t8_clean_sends_nothing, t9_plan_pure):
        with tempfile.TemporaryDirectory() as root:
            fn(root)
    if FAILED:
        print(f"\nFAILED {len(FAILED)}건: {', '.join(FAILED)}")
        return 1
    print("\n전건 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
