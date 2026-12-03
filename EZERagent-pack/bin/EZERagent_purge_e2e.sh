#!/usr/bin/env bash
# 격리 HOME E2E (기능2 부서 완전 폐역): EZERagent-dept down --purge-state 격리·왕복복원 + EZERagent_org destroy
# --purge-state 3디렉토리(state·pack·workdir) 동일 trash 격리 + 사후 검증기(EZERagent_purge_verify.py)
# positive/negative fixture(위양성 검증기 차단). 라이브 데몬·라이브 depts.json 무접촉(격리 HOME·stub EZERagent).
set -euo pipefail
BINDIR="$(cd "$(dirname "$0")" && pwd)"
T=$(mktemp -d)
export HOME="$T"
export EZERAGENT_PACK_DIR="$BINDIR/.."          # $ph=EZERAGENT_PACK_DIR/bin/EZERagent_phoenix.py 해소(실 phoenix 묘비 기록)
export EZERAGENT_DEPTS_JSON="$T/.EZERagent/depts.json"
export EZERAGENT_ROLE=cso EZERAGENT_TRASH_STAMP=222
# ★호출자 env 격리(2026-10-12 실측): 에이전트 좌석에서 이 스크립트를 돌리면 **1단계에서 rc 7** 로
#   죽었다 — 좌석이 물려주는 `EZERAGENT_SURFACE_ID`(예: 41) 를 stub 데몬이 모르니 EZERagent-dept 의 단일소유
#   게이트가 "stale 신원" 으로 거부한다. 격리 HOME·stub EZERagent 로도 막히지 않는 유일한 누수여서
#   여기서 끊는다(소켓 변수도 함께 — 격리 하네스가 실 데몬에 닿을 길을 남기지 않는다).
unset EZERAGENT_SURFACE_ID EZERAGENT_SOCKET EZERAGENT_GATE_LANE_SOCKET
STATE="$T/.local/state"
ROSTER="$STATE/EZERagent/phoenix/dept_roster.json"
CYSDEPT="$BINDIR/EZERagent-dept"
VERIFY="$BINDIR/EZERagent_purge_verify.py"
ORG="$BINDIR/EZERagent_org.py"

# stub EZERagent/EZERagentd (inert daemon RPC) — 라이브 데몬 무접촉. ★EZERagent-dept 가 line 20 에서 $HOME/.local/bin·
# /opt/homebrew/bin 을 PATH 앞에 재-prepend 하므로, 실 EZERagent(autostart EZERagentd)가 새지 않게 stub 을
# **$HOME/.local/bin 에 배치**(EZERagent-dept 자체 prepend 순서에서 최우선). EZERAGENT_NO_AUTOSTART 로 이중 방어.
export EZERAGENT_NO_AUTOSTART=1
mkdir -p "$T/.local/bin" "$T/bin"
cat > "$T/.local/bin/EZERagent" <<'STUB'
#!/bin/bash
case "$1" in
  identify) echo '{}';; ping) exit 1;; status) echo '{"surfaces":[]}';;
  tombstone) echo '{"dept_tombstones":[]}';; *) exit 0;;
esac
STUB
printf '#!/bin/bash\nexit 0\n' > "$T/.local/bin/EZERagentd"   # 실 EZERagentd spawn 차단(nohup 스텁)
chmod +x "$T/.local/bin/EZERagent" "$T/.local/bin/EZERagentd"
cp "$T/.local/bin/EZERagent" "$T/bin/EZERagent"; chmod +x "$T/bin/EZERagent"
export PATH="$T/.local/bin:$T/bin:$BINDIR:$PATH"   # stub 최우선, EZERagent-dept 는 BINDIR 에서 해소

fail(){ echo "E2E FAIL: $1"; rm -rf "$T"; exit 1; }

setup_depts(){
  rm -rf "$STATE"; mkdir -p "$STATE/EZERagent-dept-testdept" "$STATE/EZERagent-dept-sibling" "$T/.EZERagent"
  echo "CONVO-MEMORY" > "$STATE/EZERagent-dept-testdept/transcripts.db"
  echo "SIB-MEMORY"   > "$STATE/EZERagent-dept-sibling/transcripts.db"
  printf '' > "$STATE/EZERagent-dept-testdept/EZERagent.sock"; printf '' > "$STATE/EZERagent-dept-sibling/EZERagent.sock"
  cat > "$EZERAGENT_DEPTS_JSON" <<JSON
{"depts":{"testdept":{"socket":"$STATE/EZERagent-dept-testdept/EZERagent.sock","pack_dir":"$T/.EZERagent/pack-dept-testdept","role":"dept-master"},"sibling":{"socket":"$STATE/EZERagent-dept-sibling/EZERagent.sock","pack_dir":"$T/.EZERagent/pack-dept-sibling","role":"dept-master"}}}
JSON
}

echo "== 1) down testdept --purge-state (격리+묘비) + 사후 검증기 PASS =="
setup_depts
bash "$CYSDEPT" down testdept --purge-state >/dev/null 2>&1 || fail "down --purge-state rc!=0"
[ ! -d "$STATE/EZERagent-dept-testdept" ] || fail "원위치 잔존(격리 미완)"
[ -f "$STATE/EZERagent-trash/testdept-222/state/transcripts.db" ] || fail "격리 미보관(복구 불가)"
[ -f "$STATE/EZERagent-dept-sibling/transcripts.db" ] || fail "형제 손상"
python3 "$VERIFY" --dept testdept --state-root "$STATE" --depts-json "$EZERAGENT_DEPTS_JSON" \
  --dept-roster "$ROSTER" --expect-sibling sibling >/dev/null || fail "검증기 happy-path FAIL(위음성)"
echo "  → PASS"

echo "== 2) NEGATIVE ① 불완전 purge(디렉토리 고의 잔존) → 검증기 non-zero FAIL =="
setup_depts
if python3 "$VERIFY" --dept testdept --state-root "$STATE" --dept-roster "$ROSTER" --no-tombstone >/dev/null; then
  fail "불완전 purge인데 검증기 PASS(위양성)"; fi
echo "  → 기대대로 FAIL"

echo "== 3) NEGATIVE ② 묘비 소실 → 검증기 non-zero FAIL =="
setup_depts
bash "$CYSDEPT" down testdept --purge-state >/dev/null 2>&1 || true
rm -f "$ROSTER"    # 묘비 파일 고의 제거
if python3 "$VERIFY" --dept testdept --state-root "$STATE" --dept-roster "$ROSTER" --expect-sibling sibling >/dev/null; then
  fail "묘비 소실인데 검증기 PASS(위양성)"; fi
echo "  → 기대대로 FAIL"

echo "== 4) NEGATIVE ③ 형제 소실 → 검증기 오염 탐지 non-zero FAIL =="
setup_depts
bash "$CYSDEPT" down testdept --purge-state >/dev/null 2>&1 || true
rm -rf "$STATE/EZERagent-dept-sibling"    # 형제 고의 소실(무관 부서 손상 시뮬)
if python3 "$VERIFY" --dept testdept --state-root "$STATE" --dept-roster "$ROSTER" --expect-sibling sibling >/dev/null; then
  fail "형제 소실인데 검증기 PASS(오염 미탐지)"; fi
echo "  → 기대대로 FAIL"

echo "== 5) ④ 0-부서/부재 부서명 → 우아 exit(크래시 0) =="
rm -rf "$STATE"; mkdir -p "$STATE"
python3 "$VERIFY" --dept ghost --state-root "$STATE" --no-tombstone >/dev/null || fail "부재 부서명 검증기 크래시/FAIL"
bash "$CYSDEPT" down ghost --purge-state >/dev/null 2>&1 || fail "부재 부서 down --purge-state 크래시"
echo "  → 우아 처리"

echo "== 6) ⑤ 왕복: 격리분 복원 → 재창설 시 대화기억 접근 =="
setup_depts
bash "$CYSDEPT" down testdept --purge-state >/dev/null 2>&1 || true
[ ! -d "$STATE/EZERagent-dept-testdept" ] || fail "격리 전제 위반"
mv "$STATE/EZERagent-trash/testdept-222/state" "$STATE/EZERagent-dept-testdept"    # 복원(재창설 시 데몬이 재사용)
grep -q CONVO-MEMORY "$STATE/EZERagent-dept-testdept/transcripts.db" || fail "복원 후 대화기억 접근 불가"
echo "  → 복원·기억 접근 OK"

echo "== 7) EZERagent_org destroy --purge-state (state+pack+workdir 동일 trash · workdir_owned 선언) =="
setup_depts
mkdir -p "$T/.EZERagent/pack-dept-testdept/directives" "$T/work/testdept"
echo "PACK" > "$T/.EZERagent/pack-dept-testdept/marker"
echo "WORK" > "$T/work/testdept/file.txt"
# ★D1a: workdir 격리는 소유권 선언(workdir_owned=true)이 있어야 적격 — opt-in 경로 검증
python3 -c "import json;p='$EZERAGENT_DEPTS_JSON';d=json.load(open(p));e=d['depts']['testdept'];e['cwd']='$T/work/testdept';e['workdir_owned']=True;json.dump(d,open(p,'w'))"
python3 "$ORG" destroy --dept testdept --purge --purge-workdir --purge-state >/dev/null 2>&1 || fail "EZERagent_org destroy rc!=0"
TR="$STATE/EZERagent-trash/testdept-222"
[ -f "$TR/state/transcripts.db" ] || fail "state 미격리"
[ -f "$TR/pack/marker" ]          || fail "pack 미격리"
[ -f "$TR/workdir/file.txt" ]     || fail "workdir 미격리"
[ ! -d "$STATE/EZERagent-dept-testdept" ] || fail "state 원위치 잔존"
[ ! -d "$T/.EZERagent/pack-dept-testdept" ] || fail "pack 원위치 잔존"
[ -f "$STATE/EZERagent-dept-sibling/transcripts.db" ] || fail "형제 손상"
echo "  → 3디렉토리 동일 trash 격리 확인"

echo "== 7b) [D1a] 소유 미선언 workdir → 격리 skip(state·pack만 격리·destroy rc 0) =="
setup_depts
mkdir -p "$T/.EZERagent/pack-dept-testdept" "$T/work/testdept"
echo "PACK" > "$T/.EZERagent/pack-dept-testdept/marker"
echo "WORK-SHARED" > "$T/work/testdept/file.txt"
python3 -c "import json;p='$EZERAGENT_DEPTS_JSON';d=json.load(open(p));d['depts']['testdept']['cwd']='$T/work/testdept';json.dump(d,open(p,'w'))"
OUT7B=$(python3 "$ORG" destroy --dept testdept --purge --purge-workdir --purge-state 2>&1) || fail "[D1a] 미선언 skip인데 destroy rc!=0"
echo "$OUT7B" | grep -q "workdir_shared_skip" || fail "[D1a] skip 사유(workdir_shared_skip) 미기록"
[ -f "$T/work/testdept/file.txt" ] || fail "[D1a] 미선언 workdir이 격리됨(치명 — 공유 디렉토리 강탈)"
[ ! -d "$STATE/EZERagent-trash/testdept-222/workdir" ] || fail "[D1a] trash에 workdir 생김(skip 위반)"
[ -f "$STATE/EZERagent-trash/testdept-222/state/transcripts.db" ] || fail "[D1a] state는 격리됐어야 함"
echo "  → 기대대로 workdir 보존 + state·pack 격리 + rc 0"

# ★S8 R-5: 이 단계는 **뒤집혔다.** 종전엔 "만료 격리분이 reap 에 의해 소거된다"를 확인했다 —
#   이제 reap 은 지우지 않고 오래됨만 알린다(오너 지시 2026-10-12: 삭제는 오너 명령뿐). 그래서 같은
#   픽스처로 **살아남는 것**과 **알리는 것**을 확인한다(지우던 행위가 돌아오면 이 단계가 빨개진다).
echo "== 8) reap: 오래된 격리분은 알리기만 하고 **그대로 남는다**(S8) =="
setup_depts
bash "$CYSDEPT" down testdept --purge-state >/dev/null 2>&1 || true
[ -d "$STATE/EZERagent-trash/testdept-222" ] || fail "격리분 부재"
TRASH_BEFORE="$(find "$STATE/EZERagent-trash/testdept-222" | sort | sha256sum 2>/dev/null | cut -d' ' -f1 \
  || find "$STATE/EZERagent-trash/testdept-222" | sort | shasum -a 256 | cut -d' ' -f1)"
# mtime 을 20일 전으로 후퇴 → 선택기(기본 14일)에 걸린다
touch -t "$(date -v-20d +%Y%m%d%H%M 2>/dev/null || date -d '20 days ago' +%Y%m%d%H%M)" "$STATE/EZERagent-trash/testdept-222"
REAP_OUT="$(bash "$CYSDEPT" reap 2>&1 || true)"
[ -d "$STATE/EZERagent-trash/testdept-222" ] || fail "오래된 격리분이 사라졌다 — reap 이 다시 지우고 있다(S8 위반)"
echo "$REAP_OUT" | grep -q "TRASH-OLD" || fail "오래됨을 알리지 않았다(TRASH-OLD 부재): $REAP_OUT"
echo "$REAP_OUT" | grep -q "TRASH-EXPIRE" && fail "옛 소거 토큰(TRASH-EXPIRE)이 돌아왔다"
TRASH_AFTER="$(find "$STATE/EZERagent-trash/testdept-222" | sort | sha256sum 2>/dev/null | cut -d' ' -f1 \
  || find "$STATE/EZERagent-trash/testdept-222" | sort | shasum -a 256 | cut -d' ' -f1)"
[ "$TRASH_BEFORE" = "$TRASH_AFTER" ] || fail "알리면서 격리분 안을 바꿨다(표식 파일 등) — 무접촉 위반"
echo "  → 오래됨 알림 OK · 격리분 무접촉 OK"

echo "== 9) [F1a] EZERagent_org destroy: down 실패(exit3) 삼킴 방지 → destroy 비0+incomplete+state 잔존 =="
setup_depts
# stub EZERagent-dept: down --purge-state 를 exit 3(state 격리 실패)로 시뮬(state 미이동). $T/.local/bin 우선.
cat > "$T/.local/bin/EZERagent-dept" <<'STUBDEPT'
#!/bin/bash
if [ "$1" = "down" ]; then echo "[stub] down $* → state 격리 실패 시뮬" >&2; exit 3; fi
exit 0
STUBDEPT
chmod +x "$T/.local/bin/EZERagent-dept"
# ★D1c: destroy가 EZERagent-dept를 PATH가 아닌 자기 디렉토리에서 해소하므로 스텁은 EZERAGENT_DEPT_BIN으로 주입
OUT9=$(EZERAGENT_DEPT_BIN="$T/.local/bin/EZERagent-dept" python3 "$ORG" destroy --dept testdept --purge --purge-workdir --purge-state 2>&1) && RC9=0 || RC9=$?
rm -f "$T/.local/bin/EZERagent-dept"
[ "$RC9" != "0" ] || fail "[F1a] down exit3인데 destroy rc=0(삼킴 — 부분성공 오보)"
echo "$OUT9" | grep -q "incomplete" || fail "[F1a] destroy 출력에 incomplete 없음"
[ -d "$STATE/EZERagent-dept-testdept" ] || fail "[F1a] state가 실제로는 안 옮겨졌는데 잔존 아님(전제 오류)"
echo "  → 기대대로 destroy 비0+incomplete(down 실패 정직 전파)"

echo "== 10) [F1b] 검증기 배선: down이 false-success(exit0·미격리)여도 사후 검증기가 포착 → destroy 비0 =="
setup_depts
# stub EZERagent-dept: down --purge-state 를 exit 0 으로 보고하되 state 를 옮기지 않음(무음 false success).
cat > "$T/.local/bin/EZERagent-dept" <<'STUBDEPT2'
#!/bin/bash
if [ "$1" = "down" ]; then echo "[stub] down $* → 성공 보고하나 미격리(false success)" >&2; exit 0; fi
exit 0
STUBDEPT2
chmod +x "$T/.local/bin/EZERagent-dept"
OUT10=$(EZERAGENT_DEPT_BIN="$T/.local/bin/EZERagent-dept" python3 "$ORG" destroy --dept testdept --purge --purge-workdir --purge-state 2>&1) && RC10=0 || RC10=$?
rm -f "$T/.local/bin/EZERagent-dept"
[ "$RC10" != "0" ] || fail "[F1b] down false-success인데 destroy rc=0(검증기 미배선 — 부활창 오보)"
echo "$OUT10" | grep -qi "검증\|verify\|incomplete" || fail "[F1b] 검증 실패 신호 없음"
echo "  → 기대대로 destroy 비0(사후 검증기가 미격리 포착)"

echo "== 11) [F2] traversal 부서명 거부: down 'sibling/../x' --purge-state → 비0 + 네임스페이스 밖 무접촉 =="
# ★진짜 exploit 벡터: EZERagent-dept-sibling(실재)/../x 는 pwd -P가 $STATE/x(네임스페이스 밖)로 탈출한다.
# 가드 없으면 mv $STATE/x → trash(대화기억 아닌 임의 디렉토리 강탈). 가드 있으면 진입부에서 거부.
setup_depts
mkdir -p "$STATE/x"; echo "OUTSIDE" > "$STATE/x/keep.txt"   # 네임스페이스 밖 표적
bash "$CYSDEPT" down 'sibling/../x' --purge-state >/dev/null 2>&1 && fail "[F2] traversal 부서명이 rc0(가드 부재 — mv 대참사 위험)" || true
[ -f "$STATE/x/keep.txt" ] || fail "[F2] 네임스페이스 밖 $STATE/x 가 격리됨(traversal 성공 — 치명)"
echo "  → 기대대로 거부(비0)+표적 무접촉"

echo "ALL PURGE E2E PASS (라이브 무접촉)"; rm -rf "$T"
