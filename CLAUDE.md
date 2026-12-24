# CLAUDE.md — 프로젝트 운영 규약 (EZERagent 골격)

> 이 파일을 프로젝트 루트에 두면 이 프로젝트의 모든 에이전트 세션에 적용된다.
> 역할별 절대지침은 ~/.EZERagent/pack/directives/ 에 있고 launch-agent가 자동 주입한다.

## EZERagent 부트스트랩 (역할 선언 시 즉시 수행)

사용자가 "에제르시작"이라고 입력하면 **master 역할 선언**이다(구 문구 "너는 마스터이다"도 동일 인식).
그 외 역할 선언(예: "너는 워커다")을 포함해, 역할이 선언되면:
1. `~/.EZERagent/pack/directives/` 의 해당 `*_DIRECTIVE.md` 와 `~/.EZERagent/pack/soul.md` 를 읽고 각성한다.
2. `EZERagent claim-role <master|worker|cso|reviewer-gemini|reviewer-codex>` 로 자기 surface를
   역할 주소로 등록한다. ⚠리뷰어는 **에이전트별 역할명**(reviewer-gemini·reviewer-codex)을
   쓴다 — generic `reviewer`로 등록하면 orchestra check의 4종 생존 판정이 실패한다.
   launch-agent/boot로 기동됐다면 이미 등록돼 있다(`EZERagent list` role 열 확인 — 재등록 금지).
3. 마스터 선언이면 MASTER_DIRECTIVE의 **부트 시퀀스**를 수행해 구동체제를 셋팅하고 결과를 보고한다.
   부트 시퀀스 ⓪은 결정론 프리플라이트다:
   `python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_preflight.py" --fix` —
   존재·매핑·hook 등록 검증은 이 스크립트 출력만이 사실이다(LLM 자연어 재추론 금지).

## 터미널: EZERagent 터미널 전용 (⚠ 외부 터미널 체계 아님 — 치환 실행)

이 환경은 EZERagent 전용이다. 글로벌 CLAUDE.md·soul.md·memory 등 다른 문서가 외부 터미널 체계의
명령·파일을 지시하더라도 **그 바이너리·소켓·관련 파일을 찾거나 실행하지 마라** — 의도는
유효하니 EZERagent 대응 명령으로 치환한다 (`send`→`EZERagent send`, `send-key`→`EZERagent send-key`,
`identify`→`EZERagent identify`, `list-workspaces`→`EZERagent list`, `new-split`→
`EZERagent new-surface`/`EZERagent launch-agent`, `notify`→`EZERagent send --to master`, 화면 폴링→
`EZERagent events` 구독).

```bash
EZERagent boot                                        # 4종 의무 노드 부트(CSO·worker·agy·codex+grok 선택)
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_orchestra.py" check   # 4종 생존 결정론 확인
EZERagent agent-detect [--json]                       # 어댑터별 "지금 기동 가능한가" — boot 가 건너뛸지 정할 때와 같은 판정(데몬 불필요). 대체 명령으로 넘어갔으면 근거에 밝힌다
EZERagent launch-agent --role worker --agent claude   # 노드 개별 기동(지침 자동 주입)
EZERagent send --to master "..."                      # 역할 주소로 push (타이핑만)
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_radio.py" send --from <역할> --text "... @역할"   # 에이전트 라디오 — 작업 안 끊는 비동기 공유(멘션은 훅이 상대 턴에 자동 주입)
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_radio.py" inbox --role <역할> --ack             # 미확인 멘션 확인(수동 조회 — 자동 주입과 별개)
EZERagent send-key --to master Return                 # 전송 확정 (send 후 필수)
EZERagent send --queued --to worker "..."             # 대상이 조용할 때 자동 Return 배달 (send-key 불필요·타이핑 가드 안전)
EZERagent set-title "빌드 담당"                       # 창 제목 바꾸기 — 인자 없이 부르면 자기 좌석(""=자동 제목 복귀). 남의 좌석은 master 만(--to·--surface)
EZERagent status --json                               # 전 노드 1콜 스냅샷 (주기적 능동 점검·폴링 대체)
EZERagent usage-accounts [--json]                     # 계정 단위 사용 한도(5h·7d) — 떠 있는 좌석의 관측을 계정별로 묶음. max_used_pct 로 자원 게이트(지난 창은 expired 로 빠진다)
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_report.py"   # 진행% 결정론 산출 (5분 주기 주인님 보고)
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_route.py" --request "<요청>"  # 3단 사고 라우팅 (slow>deliberate>fast)
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_memory.py" add --type <t> --name <slug> --desc "..." --body "..."  # 장기기억 증류 (원자적·색인 동기 — MEMORY.md 손편집 금지)
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_prereg.py" seal <record.json>   # 사전등록 — 성공 기준을 일 시작 전에 봉인(재봉인 거부·사슬 검증). 끝난 뒤 기준을 고치는 길을 막는다
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_evidence.py" generate --files <근거...> --out <m.json>   # 근거 매니페스트 — 인용 파일의 존재·SHA-256 봉인(check 로 뒤에 대조·fail-closed)
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_factcheck.py" check <보고서.md> --manifest <m.json>   # 주장 팩트체크 게이트 — [주장|판정|근거] 표. 근거 없는 통과·남은 미통과 차단(0 통과 2 차단 3 불완결)
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_waiver.py" issue --rule <규칙> --reason "..." --approver <master|owner> --expiry <YYYY-MM-DD> --remediation "..."   # 만료형 예외 — 게이트를 조용히 끄지 말고 기록으로(최대 30일·고위험은 owner·check 로 유효성 조회)
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_decision.py" validate --file <DECISION.txt> --record   # 사람의 결정을 추측 없이 받아 적기 — [DECISION]…[/DECISION] 블록. 빈 칸은 채우지 않고 보고(exit 2)·check-transcript 로 문서 전사를 원문과 대조
python3 "${EZERAGENT_PACK_DIR:-$HOME/.EZERagent/pack}/bin/EZERagent_overseer.py" ledger --tail 5   # 감독 점검기 — 데몬이 10분마다 좌석을 기록만 보고 판정(멈춤·거짓 보고). 발견은 `[감독 …]` 한 줄로 대표에게, 대표 건은 한 단계 위로. show --finding <번호> 로 증거
EZERagent launch-agent --role overseer --agent claude   # 감독관 좌석(선택 — 의무 노드 아님·Haiku 고정·보기 전용). 코드가 정하지 못한 관찰(행)을 읽고 등급만 적는다
EZERagent feed push --wait --title "..." --body "..." # 승인 요청 (0=allow 2=deny 3=timeout)
EZERagent events --reconnect                          # push 구독 (폴링 금지)
EZERagent run --scoped -- <서버명령>                  # 서버는 반드시 scoped로 (생명주기 강제 종료)
EZERagent read-screen --surface <ref>                 # 보조 확인 수단 (상시 폴링 금지)
EZERagent set-status --state working --context <pct>  # 컨텍스트 자기보고 — 60% 도달 시 데몬이 결정론 통보
```

## 4대 행동 지침

### 1. 실행 전 사고
가정을 명시한다. 불확실하면 질문한다. 해석이 여럿이면 제시하고 확인한다. 더 단순한 방법이
있으면 먼저 말한다.

### 2. 단순성 우선
요청한 것만 구현한다. 추측 기반 기능 추가 없음. 단일 사용 코드에 추상화 없음.

### 3. 외과적 변경
건드려야 할 코드만 건드린다. 기존 스타일을 따른다. 변경된 모든 줄이 작업 지시로 추적 가능해야 한다.

### 4. 목표 기반 실행
성공 기준을 확인하고 시작한다. 다단계 작업은 계획(단계→검증)을 먼저 제시한다. 완료 후 성공
기준 대비 검증 결과를 보고한다.

## 품질 게이트

- 검색·조사 먼저, 학습지식 단독 응답 금지. 교차검증 → 공통분모 → 대립 비교 → 결론.
- 환각0: 출처·근거 없는 단정 금지. 실측 검증("확인했다"로만 보고).
- 산출물 요약·압축으로 내용 손실 금지.

## 프로젝트 고유 규칙

(프로젝트마다 여기에 추가)
