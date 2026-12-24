// rolelayout.ts 순수 함수 회귀 테스트 (bun test — 신규 의존성 0).
//
// 핀하는 것: ★master 아래에는 아무것도 없다(왼쪽 컬럼을 혼자, 전체 높이로 쓴다) · cso 와 감독관은
// 오른쪽 리뷰어 컬럼에 쌓인다 · 있는 좌석만 같은 크기로 나뉜다 · 모든 sid 가 정확히 한 번 놓인다.
import { describe, it, expect } from "bun:test";
import { roleLayout, evenComb, type LayoutNode } from "./rolelayout";

const roles = (pairs: [number, string | null][]) => new Map<number, string | null>(pairs);
const sidsOf = (n: LayoutNode): number[] => (n.type === "pane" ? [n.sid] : [...sidsOf(n.a), ...sidsOf(n.b)]);

// 최상위 row 빗을 컬럼 목록으로 푼다(각 컬럼은 pane 이거나 col 방향 묶음).
function columns(n: LayoutNode): LayoutNode[] {
  return n.type === "split" && n.dir === "row" ? [n.a, ...columns(n.b)] : [n];
}
// col 방향 묶음을 위→아래 pane sid 목록과 각 칸의 높이 비율로 푼다.
function stack(n: LayoutNode, share = 1): { sid: number; share: number }[] {
  if (n.type === "pane") return [{ sid: n.sid, share }];
  if (n.dir !== "col") throw new Error("컬럼 안에 가로 분할이 있다");
  const r = n.ratio ?? 0.5;
  return [...stack(n.a, share * r), ...stack(n.b, share * (1 - r))];
}
// 어떤 pane 의 바로 아래(같은 컬럼의 뒤 칸)에 놓인 sid 들.
function below(tree: LayoutNode, sid: number): number[] {
  for (const col of columns(tree)) {
    const s = stack(col).map((x) => x.sid);
    const i = s.indexOf(sid);
    if (i >= 0) return s.slice(i + 1);
  }
  throw new Error(`sid ${sid} 가 배치에 없다`);
}

const FULL = roles([[1, "master"], [2, "cso"], [3, "worker"], [4, "reviewer-gemini"], [5, "reviewer-codex"]]);

describe("roleLayout", () => {
  it("★master 아래에는 아무것도 없다 — 표준 5좌석", () => {
    const t = roleLayout([1, 2, 3, 4, 5], FULL);
    const cols = columns(t);
    expect(cols[0]).toEqual({ type: "pane", sid: 1 }); // 왼쪽 컬럼 = master 혼자
    expect(below(t, 1)).toEqual([]);
  });

  it("★어떤 좌석 조합에서도 master 는 컬럼을 혼자 쓴다", () => {
    const extra: [number, string | null][] = [
      [2, "cso"], [3, "worker"], [4, "reviewer-gemini"], [5, "reviewer-codex"],
      [6, "overseer"], [7, "worker-2"], [8, null], [9, "reviewer-grok"],
    ];
    // master + 나머지 좌석의 모든 부분집합(2^8)
    for (let mask = 1; mask < 1 << extra.length; mask++) {
      const picked = extra.filter((_, i) => mask & (1 << i));
      const t = roleLayout([1, ...picked.map((p) => p[0])], roles([[1, "master"], ...picked]));
      expect(columns(t)[0]).toEqual({ type: "pane", sid: 1 });
      expect(sidsOf(t).sort((a, b) => a - b)).toEqual([1, ...picked.map((p) => p[0])]); // 전부 한 번씩
    }
  });

  it("cso 는 오른쪽 리뷰어 컬럼의 리뷰어들 아래에 쌓인다(같은 높이)", () => {
    const t = roleLayout([1, 2, 3, 4, 5], FULL);
    const cols = columns(t);
    expect(cols.length).toBe(3); // master | worker | 오른쪽 묶음 — 컬럼 수는 예전과 같다
    expect(cols[1]).toEqual({ type: "pane", sid: 3 });
    const right = stack(cols[2]);
    expect(right.map((x) => x.sid)).toEqual([4, 5, 2]); // agy / codex / cso
    for (const x of right) expect(x.share).toBeCloseTo(1 / 3, 10);
  });

  it("감독관을 띄우면 cso 아래에 한 칸 더 쌓인다(overseer-2 같은 변형 포함)", () => {
    for (const name of ["overseer", "overseer-2"]) {
      const t = roleLayout([1, 2, 3, 4, 5, 6], roles([...FULL, [6, name]]));
      const right = stack(columns(t)[2]);
      expect(right.map((x) => x.sid)).toEqual([4, 5, 2, 6]);
      for (const x of right) expect(x.share).toBeCloseTo(1 / 4, 10);
      expect(below(t, 1)).toEqual([]);
    }
  });

  it("리뷰어가 없으면 cso·감독관만으로 오른쪽 컬럼을 이룬다", () => {
    const t = roleLayout([1, 2, 3], roles([[1, "master"], [2, "cso"], [3, "worker"]]));
    expect(columns(t)).toEqual([{ type: "pane", sid: 1 }, { type: "pane", sid: 3 }, { type: "pane", sid: 2 }]);
    const t2 = roleLayout([1, 2], roles([[1, "master"], [2, "cso"]]));
    expect(columns(t2)).toEqual([{ type: "pane", sid: 1 }, { type: "pane", sid: 2 }]); // 나란히 — 아래가 아니다
  });

  it("컬럼들은 같은 폭이다", () => {
    const t = roleLayout([1, 2, 3, 7, 4, 5], roles([...FULL, [7, "worker-2"]]));
    // row 빗의 비율: 1/4, 1/3, 1/2 → 네 컬럼이 각각 1/4
    const widths: number[] = [];
    let n: LayoutNode = t;
    let rest = 1;
    while (n.type === "split" && n.dir === "row") {
      const r = n.ratio ?? 0.5;
      widths.push(rest * r);
      rest *= 1 - r;
      n = n.b;
    }
    widths.push(rest);
    expect(widths.length).toBe(4);
    for (const w of widths) expect(w).toBeCloseTo(1 / 4, 10);
  });

  it("worker·미분류는 가운데에 들어온 순서대로", () => {
    const t = roleLayout([8, 1, 7, 3, 4], roles([[1, "master"], [3, "worker"], [7, "worker-2"], [8, null], [4, "reviewer-gemini"]]));
    expect(columns(t).map((c) => (c.type === "pane" ? c.sid : -1))).toEqual([1, 8, 7, 3, 4]);
  });

  it("master 가 없으면 왼쪽 컬럼 없이 나머지 규칙만 적용된다", () => {
    const t = roleLayout([2, 3, 4], roles([[2, "cso"], [3, "worker"], [4, "reviewer-codex"]]));
    const cols = columns(t);
    expect(cols[0]).toEqual({ type: "pane", sid: 3 });
    expect(stack(cols[1]).map((x) => x.sid)).toEqual([4, 2]);
  });

  it("같은 역할이 둘이면 첫 좌석만 자리에 앉고 나머지는 가운데로", () => {
    const t = roleLayout([1, 2, 9], roles([[1, "master"], [2, "cso"], [9, "cso"]]));
    expect(columns(t).map((c) => (c.type === "pane" ? c.sid : -1))).toEqual([1, 9, 2]);
  });
});

describe("evenComb", () => {
  it("하나면 그대로, 여럿이면 같은 크기", () => {
    const p = (sid: number): LayoutNode => ({ type: "pane", sid });
    expect(evenComb([p(1)], "col")).toEqual(p(1));
    const s = stack(evenComb([p(1), p(2), p(3), p(4), p(5)], "col"));
    expect(s.map((x) => x.sid)).toEqual([1, 2, 3, 4, 5]);
    for (const x of s) expect(x.share).toBeCloseTo(1 / 5, 10);
  });
});
