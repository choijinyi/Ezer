// 팀 만들기 제안 카드의 순수 계산 — main.ts 의 refreshFeed 가 이 함수들에 배선만 한다(DOM은 호출측).
//
// 이 카드는 다른 승인 항목과 두 가지가 다르다.
//   ① [허용]을 눌러 항목만 닫으면 팀은 서지 않는다. 그래서 허용 버튼 자리에 [확인 창 열기]를
//      두고, 확인 창의 [만들기]가 create_team_from_proposal(생성 → 성공 뒤 해소)을 부른다.
//   ② 본문이 JSON 이라 그대로 보여 주면 오너가 읽을 수 없다. 확인 창에는 '팀 이름'과 '하는 일'
//      두 줄을 **원문 그대로** 띄운다 — 이 기능 전체가 "보인 내용 = 만든 내용"에 걸려 있다.
//
// 한도·검증의 정본은 Rust lib(`src/team_spec.rs`)이고 데몬이 다시 검증한다. 여기 값은 **표시용**
// 이며, 판독에 실패하면 카드를 만들기 경로로 보내지 않는다(fail-closed).

// feed kind — Rust `team_spec::KIND` 와 같은 값이어야 한다(teamproposal.test.ts 가 대조한다).
export const TEAM_KIND = "team-create-request";
// 본문 스키마 버전 — Rust `team_spec::SCHEMA_VERSION`.
export const TEAM_SCHEMA_VERSION = 1;

export type TeamProposal = { id: string; display: string; purpose: string };

// 카드 본문(JSON)에서 보여 줄 세 값을 꺼낸다. 키가 정확히 넷이 아니거나 버전이 다르거나
// 문자열이 아니면 null — 확인 창은 아는 값만 그리므로, 모르는 모양을 추측해 그리지 않는다.
export function parseTeamBody(body: string): TeamProposal | null {
  let v: unknown;
  try {
    v = JSON.parse(body);
  } catch {
    return null;
  }
  if (typeof v !== "object" || v === null || Array.isArray(v)) return null;
  const o = v as Record<string, unknown>;
  const keys = Object.keys(o).sort();
  if (keys.join(",") !== "display,id,purpose,v") return null;
  if (o.v !== TEAM_SCHEMA_VERSION) return null;
  if (typeof o.id !== "string" || typeof o.display !== "string" || typeof o.purpose !== "string") {
    return null;
  }
  return { id: o.id, display: o.display, purpose: o.purpose };
}

// 확인 창 본문 — 오너가 읽고 판단하는 글자. 원문을 고치지 않는다(자르기·줄바꿈 정리 금지).
export function confirmText(p: TeamProposal): string {
  return `팀 이름: ${p.display}\n\n하는 일:\n${p.purpose}`;
}

// 카드에 접어 보여 줄 한 줄 요약(제목 옆). 긴 '하는 일'은 여기서만 줄인다 — 확인 창은 전문이다.
export function cardSummary(p: TeamProposal, max = 80): string {
  const one = p.purpose.replace(/\s+/g, " ").trim();
  return one.length <= max ? one : `${one.slice(0, max - 1)}…`;
}
