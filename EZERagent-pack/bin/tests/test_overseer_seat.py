#!/usr/bin/env python3
"""test_overseer_seat.py — 감독 점검기와 감독관 좌석이 주고받는 절차의 핀.

점검기는 코드가 정할 수 있는 것만 정하고, 나머지는 행(row)으로 남겨 감독관 좌석이 판정한다.
여기서 틀리면 안 되는 것:
  1) 같은 관찰은 한 번만 행이 된다 · 조건이 풀리면 접는다 · 증거는 행 파일에 전부
  2) ★판정(grade)은 감독관 좌석만 적는다 — 감시받는 좌석·대표·pane 밖 호출은 거부
  3) 판정의 입력 검증과 멱등(같은 행·같은 등급은 한 번)
  4) 좌석의 판정이 다음 회차에 등급대로 전달된다(IDLE→NOW · SLOPPY→DAILY · CLEAN→원장만)
  5) 부름: 새 행이 있을 때, 최소 간격에 한 번. 좌석이 없으면 부르지 않는다
  6) 부른 뒤 답이 없으면 멈춤 — 대표가 아니라 한 단계 위로
  7) 생존 확인은 레인에 활동이 있을 때만
  8) 좌석의 모델이 정해진 모델군이 아니면 한 번 올린다
  9) 좌석의 '점검기가 멈췄다' 신고 · 거른 회차 기록 · 죽은 감독관 좌석
 10) 좌석의 줄과 회차 줄이 섞여도 원장 사슬이 성립한다

가짜 EZERagent 로 돈다 — 진짜 좌석에 메시지가 가지 않고, 호출자 확인(identify)도 가짜가 답한다.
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
SOCK = "/x/EZERagent-dept-dept-3/EZERagent.sock"


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def fake_bin(root):
    """호출을 기록한다. identify 는 FAKE_ROLES 로 답한다:
    'a,b' → 그 역할을 가진 pane · 'NOPANE' → caller_verified null · 'OLD' → 그 필드가 없는 구버전."""
    p = os.path.join(root, "fake-EZERagent")
    if not os.path.exists(p):
        with open(p, "w", encoding="utf-8") as f:
            f.write(
                "#!" + sys.executable + "\n"
                "import json, os, sys\n"
                "a = sys.argv[1:]\n"
                "open(os.environ['FAKE_LOG'], 'a', encoding='utf-8').write(json.dumps({'argv': a,"
                " 'socket': os.environ.get('EZERAGENT_SOCKET')}, ensure_ascii=False) + '\\n')\n"
                "if a[:1] == ['identify']:\n"
                "    r = os.environ.get('FAKE_ROLES', 'NOPANE')\n"
                "    out = {'socket_path': 'x', 'caller': {'surface_id': 1, 'surface_ref': 'surface:1'}}\n"
                "    if r == 'NOPANE': out['caller_verified'] = None\n"
                "    elif r != 'OLD': out['caller_verified'] = {'surface_id': 7, 'surface_ref': 'surface:7',"
                " 'roles': [x for x in r.split(',') if x]}\n"
                "    print(json.dumps(out)); sys.exit(0)\n"
                "fail = [x for x in os.environ.get('FAKE_FAIL', '').split(',') if x]\n"
                "if a[:1] and a[0] in fail:\n"
                "    sys.stderr.write('가짜 실패'); sys.exit(1)\n"
            )
        os.chmod(p, 0o755)
    return p


def env_for(root, roles="NOPANE", fail=""):
    return dict(os.environ, EZERAGENT_OVERSEER_DIR=os.path.join(root, "ov"), EZERAGENT_BIN=fake_bin(root),
                FAKE_LOG=os.path.join(root, "calls.jsonl"), FAKE_FAIL=fail, FAKE_ROLES=roles,
                EZERAGENT_SOCKET=SOCK)


def calls(root, verb=None):
    p = os.path.join(root, "calls.jsonl")
    if not os.path.exists(p):
        return []
    out = [json.loads(ln) for ln in open(p, encoding="utf-8") if ln.strip()]
    return [c for c in out if verb is None or c["argv"][:1] == [verb]]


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


def idle(role="worker"):
    return seat(role, state="working", idle_secs=2000)


def status(*seats, dept="dept-3", started_at=0):
    d = {"is_dept_lane": bool(dept), "started_at": started_at,
         "state_dir": f"/x/EZERagent-dept-{dept}" if dept else "/x/EZERagent"}
    return {"surfaces": list(seats), "paused": False, "daemon": d}


def rnd(root, st, fail=""):
    sf = os.path.join(root, "status.json")
    json.dump(st, open(sf, "w", encoding="utf-8"))
    tf = os.path.join(root, "topology.json")
    json.dump({"entries": [{"role": s["role"]} for s in st["surfaces"]], "tombstones": []}, open(tf, "w"))
    r = subprocess.run([sys.executable, TOOL, "round", "--status-file", sf, "--topology-file", tf],
                       env=env_for(root, fail=fail), capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr)
    return json.loads(r.stdout)


def tool(root, *args, roles="overseer"):
    r = subprocess.run([sys.executable, TOOL, *args], env=env_for(root, roles=roles), capture_output=True, text=True)
    return r


def state_of(root):
    return json.load(open(os.path.join(root, "ov", "state.json"), encoding="utf-8"))


def edit_state(root, fn):
    p = os.path.join(root, "ov", "state.json")
    st = json.load(open(p, encoding="utf-8"))
    fn(st)
    json.dump(st, open(p, "w", encoding="utf-8"))


def payloads(root, typ=None):
    rows = [e["payload"] for e in ledger.read_entries(os.path.join(root, "ov", "ledger.jsonl"))]
    return [p for p in rows if typ is None or p.get("type") == typ]


def shift_wake(root, secs):
    """부름을 secs 초 전에 한 것으로 만든다."""
    def f(st):
        w = st["seat_wake"]
        w["t"] -= secs
        if w.get("awaiting_since") is not None:
            w["awaiting_since"] -= secs
    edit_state(root, f)


def t1_rows(root):
    print("[1] 행 등록")
    o = rnd(root, status(seat("master"), idle()))
    check("놀기 의심이 행 R0001 이 된다", o["rows_new"] == ["R0001"] and o["rows_pending"] == 1, str(o))
    o = rnd(root, status(seat("master"), idle()))
    check("★조건이 이어지는 동안 새 행을 만들지 않는다", o["rows_new"] == [] and o["rows_pending"] == 1, str(o))
    r = tool(root, "rows")
    p = json.loads(r.stdout)
    check("rows 가 미판정 행을 보여 준다", [x["row"] for x in p["pending"]] == ["R0001"] and p["pending"][0]["seat"] == "worker", r.stdout[:200])
    r = tool(root, "show", "--row", "R0001")
    ev = json.loads(r.stdout)
    check("show --row 가 증거 전부를 보여 준다", ev["evidence"]["idle_secs"] == 2000 and ev["kind"] == "idle-suspect", r.stdout[:200])
    check("없는 행은 exit 1", tool(root, "show", "--row", "R0099").returncode == 1)
    check("번호 형식이 아니면 exit 2", tool(root, "show", "--row", "../x").returncode == 2)
    check("--finding 과 --row 를 함께 주면 exit 2", tool(root, "show", "--row", "R0001", "--finding", "F0001").returncode == 2)
    o = rnd(root, status(seat("master"), seat("worker")))
    check("조건이 풀리면 미판정 행을 접는다", o["rows_pending"] == 0 and payloads(root, "round")[-1]["rows_cleared"] == ["R0001"], str(o))
    o = rnd(root, status(seat("master"), idle()))
    check("다시 생기면 새 행이다", o["rows_new"] == ["R0002"], str(o))
    check("접힌 행의 증거 파일은 남는다", os.path.exists(os.path.join(root, "ov", "rows", "R0001.json")))
    with tempfile.TemporaryDirectory() as r2:
        old = os.environ.get("EZERAGENT_OVERSEER_DIR")
        os.environ["EZERAGENT_OVERSEER_DIR"] = os.path.join(r2, "ov")
        try:
            st = {}
            many = [{"kind": "claim-path-absent", "seat": "worker", "why": "w", "evidence": {"n": i}} for i in range(ov._ROWS_PENDING_MAX + 5)]
            new_ids, cleared = ov.register_rows(many, st, 1.0)
            check("좌석 없이 쌓인 미판정 행은 한도에서 오래된 것부터 접는다",
                  len(st["rows"]) == ov._ROWS_PENDING_MAX and cleared == ["R0001", "R0002", "R0003", "R0004", "R0005"]
                  and "R0001" not in st["rows"] and new_ids[-1] in st["rows"], str((len(st["rows"]), cleared)))
            check("밀려난 행도 증거 파일은 남는다", os.path.exists(os.path.join(r2, "ov", "rows", "R0001.json")))
        finally:
            if old is None:
                del os.environ["EZERAGENT_OVERSEER_DIR"]
            else:
                os.environ["EZERAGENT_OVERSEER_DIR"] = old


def t2_who_may_grade(root):
    print("[2] 판정은 감독관 좌석만 적는다")
    rnd(root, status(seat("master"), idle()))
    args = ("grade", "--row", "R0001", "--grade", "CLEAN")
    for who, label in (("worker", "★감시받는 좌석"), ("master", "★대표"), ("cso", "cso"), ("reviewer-codex", "리뷰어"),
                       ("NOPANE", "pane 밖 호출"), ("OLD", "구버전 데몬(확인 불가)"), ("", "역할 없는 pane")):
        r = tool(root, *args, roles=who)
        check(f"{label}: 거부(exit 1)", r.returncode == 1 and "감독관 좌석만" in r.stderr, r.stderr[:200])
    check("거부된 호출은 원장에 아무것도 남기지 않는다", payloads(root, "seat_grade") == [])
    for a in (("grade", "--checkin"), ("grade", "--twin-missed", "--why", "x")):
        check(f"{a[1]} 도 감독관 좌석만", tool(root, *a, roles="worker").returncode == 1)
    r = tool(root, *args, roles="overseer")
    check("감독관 좌석: 기록(exit 0)", r.returncode == 0 and json.loads(r.stdout)["status"] == "recorded", r.stdout + r.stderr)
    g = payloads(root, "seat_grade")
    check("누가 적었는지 남는다", len(g) == 1 and g[0]["by"] == {"surface_ref": "surface:7", "roles": ["overseer"]}, str(g))
    check("행의 좌석·종류가 함께 남는다", g[0]["seat"] == "worker" and g[0]["kind"] == "idle-suspect")
    rnd(root, status(seat("master"), idle("cso2")))
    r = tool(root, "grade", "--row", "R0002", "--grade", "CLEAN", roles="worker,overseer-2")
    check("여러 역할 중 감독관 역할이 있으면 허용(overseer-2)", r.returncode == 0, r.stderr)


def t3_validation(root):
    print("[3] 입력 검증·멱등")
    rnd(root, status(seat("master"), idle()))
    u = lambda *a: tool(root, "grade", *a).returncode  # noqa: E731
    check("아무 모드도 없으면 exit 2", u() == 2)
    check("두 모드를 함께 주면 exit 2", u("--checkin", "--row", "R0001", "--grade", "CLEAN") == 2)
    check("등급 목록 밖이면 exit 2", u("--row", "R0001", "--grade", "FINE", "--why", "x") == 2)
    check("번호 형식이 아니면 exit 2", u("--row", "1", "--grade", "CLEAN") == 2)
    check("CLEAN 이 아닌데 근거가 없으면 exit 2", u("--row", "R0001", "--grade", "IDLE") == 2)
    check("근거가 공백뿐이어도 exit 2", u("--row", "R0001", "--grade", "IDLE", "--why", "   ") == 2)
    check("신고에 근거가 없으면 exit 2", u("--twin-missed") == 2)
    check("입력 검증 실패는 데몬을 부르기 전에 끝난다", calls(root, "identify") == [], str(len(calls(root, "identify"))))
    check("없는 행은 exit 1", u("--row", "R0042", "--grade", "CLEAN") == 1)
    r1 = tool(root, "grade", "--row", "R0001", "--grade", "IDLE", "--why", "30분째  출력이\n없다")
    check("기록", r1.returncode == 0)
    check("근거의 줄바꿈·겹공백은 한 칸으로", payloads(root, "seat_grade")[0]["why"] == "30분째 출력이 없다", payloads(root, "seat_grade")[0]["why"])
    r2 = tool(root, "grade", "--row", "R0001", "--grade", "IDLE", "--why", "다른 말")
    check("★같은 행·같은 등급 두 번째는 already(exit 0) — 줄이 늘지 않는다", r2.returncode == 0 and json.loads(r2.stdout)["status"] == "already" and len(payloads(root, "seat_grade")) == 1, r2.stdout)
    r3 = tool(root, "grade", "--row", "R0001", "--grade", "CLEAN")
    check("다른 등급으로 고쳐 적는 것은 새 줄", r3.returncode == 0 and len(payloads(root, "seat_grade")) == 2)
    long = tool(root, "grade", "--twin-missed", "--why", "가" * 900)
    check("근거는 500자에서 자른다", long.returncode == 0 and len(payloads(root, "twin_missed")[0]["why"]) == 500)


def t4_grade_routing(root):
    print("[4] 좌석의 판정이 다음 회차에 전달된다")
    st = status(seat("master"), idle(), seat("overseer"))
    rnd(root, st)
    tool(root, "grade", "--row", "R0001", "--grade", "IDLE", "--why", "지시를 받고 30분째 아무 명령도 없다")
    clear_calls(root)
    o = rnd(root, st)
    f = o["new_findings"]
    check("IDLE → 발견(좌석 worker)", [(x["grade"], x["seat"]) for x in f] == [("IDLE", "worker")], str(f))
    c = calls(root, "send")
    check("이 레인의 대표에게 한 통", [x["argv"][3] for x in c] == ["master"] and c[0]["socket"] == SOCK, str(c))
    check("문구에 행 번호와 좌석의 근거가 있다", "R0001" in c[0]["argv"][4] and "30분째" in c[0]["argv"][4] and "IDLE" in c[0]["argv"][4], c[0]["argv"][4])
    check("판정된 행은 미판정에서 빠진다", o["rows_pending"] == 0 and o["seat_grades"] == [{"row": "R0001", "grade": "IDLE"}], str(o))
    fid = f[0]["finding"]
    ev = json.loads(tool(root, "show", "--finding", fid).stdout)
    check("발견 파일에 판정 줄과 by:seat 가 남는다", ev["by"] == "seat" and ev["evidence"]["row"] == "R0001", str(ev)[:200])
    clear_calls(root)
    o = rnd(root, st)
    check("★한 번 전달한 판정을 다시 전달하지 않는다", o["new_findings"] == [] and calls(root, "send") == [], str(o["new_findings"]))
    check("조건이 이어져도 판정된 행을 다시 행으로 만들지 않는다", o["rows_new"] == [] and o["rows_pending"] == 0)

    with tempfile.TemporaryDirectory() as r2:
        st2 = status(idle("master"), seat("worker"), seat("overseer"))
        rnd(r2, st2)
        tool(r2, "grade", "--row", "R0001", "--grade", "IDLE", "--why", "대표가 조용하다")
        clear_calls(r2)
        o = rnd(r2, st2)
        c = calls(r2, "send")
        check("★대표에 대한 판정은 대표가 아니라 본부로(소켓 걷어 냄)", len(c) == 1 and c[0]["socket"] is None and o["messages"][0]["dest"] == "office", str(c))

    with tempfile.TemporaryDirectory() as r3:
        rnd(r3, st)
        tool(r3, "grade", "--row", "R0001", "--grade", "SLOPPY", "--why", "검증 없이 완료라 했다")
        clear_calls(r3)
        o = rnd(r3, st)
        check("SLOPPY → 그 자리에서 알리지 않는다", calls(r3, "send") == [] and [x["grade"] for x in o["new_findings"]] == ["SLOPPY"], str(o))
        today = time.strftime("%Y-%m-%d")
        check("SLOPPY → 오늘 누계에 1건", state_of(r3)["daily"] == {today: {"head": {"worker": 1}}}, str(state_of(r3).get("daily")))

    with tempfile.TemporaryDirectory() as r4:
        rnd(r4, st)
        tool(r4, "grade", "--row", "R0001", "--grade", "CLEAN")
        clear_calls(r4)
        o = rnd(r4, st)
        check("CLEAN → 발견도 알림도 없다, 원장에 판정만", o["new_findings"] == [] and calls(r4, "send") == [] and o["seat_grades"] == [{"row": "R0001", "grade": "CLEAN"}], str(o))


def t5_wake(root):
    print("[5] 좌석 부르기")
    o = rnd(root, status(seat("master"), idle()))
    check("좌석이 없으면 부르지 않는다(행은 남는다)", calls(root, "send") == [] and o["rows_pending"] == 1 and o["seat"]["present"] is False, str(o))
    st = status(seat("master"), idle(), seat("overseer"))
    o = rnd(root, st)
    c = calls(root, "send")
    check("좌석이 생기면 밀린 행으로 부른다", len(c) == 1 and c[0]["argv"][:4] == ["send", "--queued", "--to", "overseer"], str(c))
    check("이 레인의 소켓으로", c[0]["socket"] == SOCK)
    check("문구: 건수와 읽는 법, 한 줄", "읽을 행 1건" in c[0]["argv"][4] and "rows" in c[0]["argv"][4] and "\n" not in c[0]["argv"][4], c[0]["argv"][4])
    check("원장에 WAKE 로 남는다", o["messages"] == [{"class": "WAKE", "dest": "seat", "kind": "rows", "delivered": True}], str(o["messages"]))
    clear_calls(root)
    st2 = status(seat("master"), idle(), idle("worker-2"), seat("overseer"))
    o = rnd(root, st2)
    check("최소 간격 안에는 새 행이 생겨도 다시 부르지 않는다", o["rows_new"] == ["R0002"] and calls(root, "send") == [], str(o))
    shift_wake(root, 1801)
    tool(root, "grade", "--checkin")  # 답은 했다(응답 없음과 섞이지 않게)
    o = rnd(root, st2)
    c = calls(root, "send")
    check("간격이 지나면 밀린 새 행으로 부른다", len(c) == 1 and "읽을 행 2건" in c[0]["argv"][4], str(c))
    clear_calls(root)
    shift_wake(root, 1801)
    tool(root, "grade", "--checkin")
    o = rnd(root, st2)
    check("새 행이 없으면 간격이 지나도 부르지 않는다", calls(root, "send") == [], str(calls(root, "send")))

    with tempfile.TemporaryDirectory() as r2:
        o = rnd(r2, st, fail="send")
        check("닿지 못한 부름은 부른 것이 아니다", o["messages"][0]["delivered"] is False and "seat_wake" not in state_of(r2), str(state_of(r2).get("seat_wake")))
        o = rnd(r2, st)
        check("다음 회차에 다시 시도한다", o["messages"] and o["messages"][0]["delivered"] is True, str(o["messages"]))


def t6_unanswered(root):
    print("[6] 부른 뒤 답이 없으면 멈춤")
    st = status(seat("master"), idle(), seat("overseer"))
    rnd(root, st)
    shift_wake(root, 1100)
    clear_calls(root)
    o = rnd(root, st)
    check("정해진 회차(2회차=1200초) 전에는 아니다", o["new_findings"] == [], str(o["new_findings"]))
    shift_wake(root, 200)
    o = rnd(root, st)
    f = o["new_findings"]
    check("넘기면 STOPPED(좌석 overseer)", [(x["grade"], x["kind"], x["seat"]) for x in f] == [("STOPPED", "unanswered", "overseer")], str(f))
    c = calls(root, "send")
    check("★대표가 아니라 본부로 간다", len(c) == 1 and c[0]["argv"][3] == "master" and c[0]["socket"] is None and o["messages"][0]["dest"] == "office", str(c))
    since = state_of(root)["seat_wake"]["awaiting_since"]
    st2 = status(seat("master"), idle(), idle("worker-2"), seat("overseer"))
    shift_wake(root, 1801)
    since -= 1801
    clear_calls(root)
    rnd(root, st2)
    check("다시 불러도 기다린 시각은 처음 그대로다(시계를 되돌리지 않는다)", state_of(root)["seat_wake"]["awaiting_since"] == since and len(calls(root, "send")) >= 1, str(state_of(root)["seat_wake"]))
    tool(root, "grade", "--checkin")
    o = rnd(root, st2)
    check("답이 오면 에피소드가 닫힌다", [x["key"] for x in o["closed"]] == ["unanswered:overseer"] and o["seat"]["awaiting_since"] is None, str(o["closed"]))

    with tempfile.TemporaryDirectory() as r2:
        stb = status(seat("master"), idle(), seat("overseer"), dept=None)
        rnd(r2, stb)
        shift_wake(r2, 1300)
        clear_calls(r2)
        o = rnd(r2, stb)
        c = calls(r2, "feed")
        check("본부 레인이면 오너 승인 피드로", len(c) == 1 and o["messages"][0]["dest"] == "owner", str(calls(r2)))

    with tempfile.TemporaryDirectory() as r3:
        rnd(r3, st)
        shift_wake(r3, 5000)
        o = rnd(r3, status(seat("master"), idle()))
        check("좌석이 없어졌으면 '응답 없음'이라 하지 않는다", [x["kind"] for x in o["new_findings"]] == [], str(o["new_findings"]))


def t7_proof_of_life(root):
    print("[7] 생존 확인")
    st = status(seat("master"), seat("worker"), seat("overseer"))
    o = rnd(root, st)
    check("처음에는 묻지 않는다", o["messages"] == [])
    edit_state(root, lambda s: s.update(first_round_t=s["first_round_t"] - 21601))
    o = rnd(root, st)
    c = calls(root, "send")
    check("오래 조용했고 활동이 있으면 묻는다", len(c) == 1 and c[0]["argv"][3] == "overseer" and "--checkin" in c[0]["argv"][4], str(c))
    check("kind pol", o["messages"][0]["kind"] == "pol")
    clear_calls(root)
    o = rnd(root, st)
    check("연달아 묻지 않는다", calls(root, "send") == [])
    r = tool(root, "grade", "--checkin")
    check("checkin 기록", r.returncode == 0 and len(payloads(root, "seat_checkin")) == 1)
    o = rnd(root, st)
    check("checkin 이 답이다", o["seat"]["awaiting_since"] is None, str(o["seat"]))

    with tempfile.TemporaryDirectory() as r2:
        quiet = status(seat("master", idle_secs=99999), seat("worker", idle_secs=99999), seat("cso", idle_secs=1), seat("overseer"))
        rnd(r2, quiet)
        edit_state(r2, lambda s: s.update(first_round_t=s["first_round_t"] - 99999))
        o = rnd(r2, quiet)
        check("레인에 활동이 없으면 묻지 않는다(cso 의 소리는 활동이 아니다)", o["messages"] == [], str(o["messages"]))


def transcript(root, name, model):
    p = os.path.join(root, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
        f.write(json.dumps({"type": "assistant", "message": {"model": "<synthetic>", "content": []}}) + "\n")
        if model:
            f.write(json.dumps({"type": "assistant", "message": {"model": model, "content": []}}) + "\n")
        f.write("깨진 줄 \"assistant\"\n")
    return p


def t8_model(root):
    print("[8] 좌석의 모델")
    ok = transcript(root, "haiku.jsonl", "claude-haiku-5-5")
    o = rnd(root, status(seat("master"), seat("overseer", usage={"session_file": ok})))
    check("정해진 모델군이면 조용하다", o["new_findings"] == [] and o["seat"]["model"] == "claude-haiku-5-5", str(o))
    bad = transcript(root, "big.jsonl", "claude-opus-5-6")
    st = status(seat("master"), seat("overseer", usage={"session_file": bad}))
    clear_calls(root)
    o = rnd(root, st)
    f = o["new_findings"]
    check("다른 모델이면 WRONG_MODEL", [(x["grade"], x["seat"]) for x in f] == [("WRONG_MODEL", "overseer")], str(f))
    c = calls(root, "send")
    check("★대표가 아니라 한 단계 위로", len(c) == 1 and c[0]["socket"] is None and "claude-opus-5-6" in c[0]["argv"][4], str(c))
    clear_calls(root)
    o = rnd(root, st)
    check("같은 기록·같은 모델은 한 번만", o["new_findings"] == [] and calls(root, "send") == [], str(o["new_findings"]))
    none = transcript(root, "none.jsonl", None)
    o = rnd(root, status(seat("master"), seat("overseer", usage={"session_file": none})))
    check("모델을 알 수 없으면 올리지 않는다", o["new_findings"] == [] and o["seat"]["model"] is None, str(o))
    o = rnd(root, status(seat("master"), seat("overseer", usage={"session_file": os.path.join(root, "없는파일")})))
    check("기록을 읽을 수 없어도 회차는 돈다", o["new_findings"] == [] and o["seat"]["model"] is None)
    check("seat_model 순수: 마지막 실제 모델", ov.seat_model(bad) == "claude-opus-5-6" and ov.seat_model(None) is None)


def t9_twin_and_gaps(root):
    print("[9] 점검기 신고 · 거른 회차 · 죽은 감독관 좌석")
    st = status(seat("master"), seat("worker"), seat("overseer"))
    rnd(root, st)
    r = tool(root, "grade", "--twin-missed", "--why", "원장 마지막 회차가 3시간 전이다")
    check("신고 기록", r.returncode == 0)
    clear_calls(root)
    o = rnd(root, st)
    f = o["new_findings"]
    check("신고 → STOPPED(overseer-twin)", [(x["grade"], x["kind"], x["seat"]) for x in f] == [("STOPPED", "twin-missed", "overseer-twin")], str(f))
    c = calls(root, "send")
    check("★점검기에 대한 신고도 한 단계 위로", len(c) == 1 and c[0]["socket"] is None and "3시간" in c[0]["argv"][4], str(c))

    edit_state(root, lambda s: s.update(last_round_t=s["last_round_t"] - 600 * 3.2))
    o = rnd(root, status(seat("master"), seat("worker"), started_at=1))
    check("거른 회차 수를 원장에 적는다(3.2틱 → 2회)", o["missed_ticks"] == 2, str(o["missed_ticks"]))
    check("데몬이 살아 있었으면 notes 에 따로 적는다", any("걸렀다" in n for n in o["notes"]) and payloads(root, "round")[-1]["daemon_was_up_during_gap"] is True, str(o["notes"]))
    check("거른 회차는 알림이 아니다", [m for m in o["messages"]] == [], str(o["messages"]))
    edit_state(root, lambda s: s.update(last_round_t=s["last_round_t"] - 600 * 10))
    o = rnd(root, status(seat("master"), seat("worker"), started_at=time.time() - 5))
    check("데몬이 꺼져 있던 공백은 숫자만(notes 없음)", o["missed_ticks"] == 9 and not any("걸렀다" in n for n in o["notes"]) and payloads(root, "round")[-1]["daemon_was_up_during_gap"] is False, str(o))
    o = rnd(root, status(seat("master"), seat("worker")))
    check("연달아 돈 회차는 0", o["missed_ticks"] == 0)

    with tempfile.TemporaryDirectory() as r2:
        dead = status(seat("master"), seat("worker"), seat("overseer", exited=True))
        rnd(r2, dead)
        edit_state(r2, lambda s: [e.update(first_seen=e["first_seen"] - 601) for e in s["episodes"].values()])
        clear_calls(r2)
        o = rnd(r2, dead)
        c = calls(r2, "send")
        check("죽은 감독관 좌석 → STOPPED, 본부로", [(x["grade"], x["seat"]) for x in o["new_findings"]] == [("STOPPED", "overseer")] and len(c) == 1 and c[0]["socket"] is None, str(o["new_findings"]) + str(c))
        check("죽은 좌석을 부르지 않는다", all(x["argv"][3] != "overseer" for x in c))


def t10_ledger_chain(root):
    print("[10] 좌석 줄과 회차 줄이 섞여도 사슬이 성립한다")
    st = status(seat("master"), idle(), seat("overseer"))
    rnd(root, st)
    tool(root, "grade", "--row", "R0001", "--grade", "IDLE", "--why", "x")
    tool(root, "grade", "--checkin")
    rnd(root, st)
    tool(root, "grade", "--twin-missed", "--why", "y")
    rnd(root, st)
    ok, info = ledger.verify_full(os.path.join(root, "ov", "ledger.jsonl"))
    types = [p["type"] for p in payloads(root)]
    check("사슬 검증 통과", ok, str(info))
    check("줄 순서", types == ["round", "seat_grade", "seat_checkin", "round", "twin_missed", "round"], str(types))
    p = os.path.join(root, "ov", "ledger.jsonl")
    lines = open(p, encoding="utf-8").read().splitlines()
    lines[1] = lines[1].replace('"IDLE"', '"CLEAN"')
    open(p, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    r = tool(root, "grade", "--checkin")
    check("★판정 줄을 고친 원장 위에는 덧붙이지 않는다(exit 3)", r.returncode == 3, str(r.returncode))


def main():
    for fn in (t1_rows, t2_who_may_grade, t3_validation, t4_grade_routing, t5_wake, t6_unanswered,
               t7_proof_of_life, t8_model, t9_twin_and_gaps, t10_ledger_chain):
        with tempfile.TemporaryDirectory() as root:
            fn(root)
    if FAILED:
        print(f"\nFAILED {len(FAILED)}건: {', '.join(FAILED)}")
        return 1
    print("\n전건 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
