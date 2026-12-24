// 역할(role) 기반 고정 배치의 순수 로직 (DOM 무접촉 — main.ts 의 retileByRole 이 호출).
//
// 현재 워크스페이스의 살아있는 surface 를 역할별 표준 자리로 놓는다:
//   · 왼쪽 끝 컬럼  = master **혼자**, 컬럼 전체 높이. ★master 아래에는 아무것도 두지 않는다
//                     (오너 2026-12-24: 오너가 대화하는 창의 높이를 다른 좌석이 깎지 않는다).
//   · 가운데        = worker·미분류 surface 를 같은 폭 컬럼으로 균등 분배(좌→우 순서 보존)
//   · 오른쪽 끝 컬럼 = 위에서부터 reviewer-gemini(agy) / reviewer-codex / cso / 감독관(overseer*),
//                     있는 것만 같은 높이로 쌓는다. 부름을 받아야 움직이는 조용한 좌석들의 자리다.
// 트리 위상만 새로 짠다 — divider 드래그(수동 크기 조절)는 건드리지 않는다.

export type LayoutNode =
  | { type: "split"; dir: "row" | "col"; ratio?: number; a: LayoutNode; b: LayoutNode }
  | { type: "pane"; sid: number };

// nodes 를 dir 방향으로 같은 크기로 나눈다(오른쪽으로 기운 빗 모양 트리 · 비율 1/n, 1/(n-1), …).
export function evenComb(nodes: LayoutNode[], dir: "row" | "col"): LayoutNode {
  let acc = nodes[nodes.length - 1];
  for (let i = nodes.length - 2; i >= 0; i--) {
    acc = { type: "split", dir, ratio: 1 / (nodes.length - i), a: nodes[i], b: acc };
  }
  return acc;
}

function firstWithRole(
  sids: number[],
  roleOf: Map<number, string | null>,
  match: (role: string) => boolean,
): number | null {
  for (const sid of sids) {
    const role = roleOf.get(sid);
    if (role != null && match(role)) return sid;
  }
  return null;
}

// sids 는 1개 이상이어야 한다(호출부 retileByRole 이 2개 미만이면 부르지 않는다).
export function roleLayout(sids: number[], roleOf: Map<number, string | null>): LayoutNode {
  const is = (name: string) => (role: string) => role === name;
  const master = firstWithRole(sids, roleOf, is("master"));
  const agy = firstWithRole(sids, roleOf, is("reviewer-gemini")); // 안티그래비티
  const codex = firstWithRole(sids, roleOf, is("reviewer-codex"));
  const cso = firstWithRole(sids, roleOf, is("cso"));
  const overseer = firstWithRole(sids, roleOf, (r) => r.startsWith("overseer"));
  const right = [agy, codex, cso, overseer].filter((x): x is number => x != null);
  const corners = new Set<number>(right);
  if (master != null) corners.add(master);
  const middle = sids.filter((sid) => !corners.has(sid)); // worker·미분류 전부 가운데
  const pane = (sid: number): LayoutNode => ({ type: "pane", sid });

  const columns: LayoutNode[] = [];
  if (master != null) columns.push(pane(master)); // 왼쪽 끝: master 혼자, 전체 높이
  for (const sid of middle) columns.push(pane(sid)); // 가운데: 균등 컬럼
  if (right.length) columns.push(evenComb(right.map(pane), "col")); // 오른쪽 끝: 같은 높이로 쌓기

  return evenComb(columns, "row"); // 컬럼들을 같은 폭으로 가로 배치
}
