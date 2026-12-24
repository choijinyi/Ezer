// teamproposal.ts 순수 함수 회귀 테스트 (bun test — 신규 의존성 0).
//
// 이 카드의 위험은 둘이다. ①오너가 읽을 수 없는 JSON 을 보여 주고 승인을 받는 것,
// ②모르는 모양의 본문을 추측해 그려 '오너가 본 내용 ≠ 만든 내용'이 되는 것.
// 그래서 판독은 키·버전·타입이 모두 맞을 때만 성공하고, 확인 창 글자는 원문을 고치지 않는다.
//
// 상수(kind·버전)는 Rust lib(src/team_spec.rs)가 정본이다 — 이 파일이 그 파일을 읽어 대조한다.
import { describe, it, expect } from "bun:test";
import {
  TEAM_KIND,
  TEAM_SCHEMA_VERSION,
  parseTeamBody,
  confirmText,
  cardSummary,
} from "./teamproposal";

const good = { v: 1, id: "tp-1796000000-00ab", display: "영상편집팀", purpose: "영상을 편집한다.\n자막도 단다." };

describe("parseTeamBody — 아는 모양만 판독한다", () => {
  it("정상 본문", () => {
    expect(parseTeamBody(JSON.stringify(good))).toEqual({
      id: good.id,
      display: good.display,
      purpose: good.purpose,
    });
  });
  it("JSON 아님·객체 아님 → null", () => {
    expect(parseTeamBody("not json")).toBeNull();
    expect(parseTeamBody("[]")).toBeNull();
    expect(parseTeamBody("null")).toBeNull();
    expect(parseTeamBody("3")).toBeNull();
  });
  it("숨은 키가 있으면 null — 확인 창이 그리지 못하는 값이 섞인 것이다", () => {
    expect(parseTeamBody(JSON.stringify({ ...good, extra: "숨은 값" }))).toBeNull();
  });
  it("키 누락 → null", () => {
    const { purpose, ...rest } = good;
    void purpose;
    expect(parseTeamBody(JSON.stringify(rest))).toBeNull();
  });
  it("버전 불일치 → null", () => {
    expect(parseTeamBody(JSON.stringify({ ...good, v: 2 }))).toBeNull();
    expect(parseTeamBody(JSON.stringify({ ...good, v: "1" }))).toBeNull();
  });
  it("문자열 아닌 값 → null", () => {
    expect(parseTeamBody(JSON.stringify({ ...good, display: 42 }))).toBeNull();
  });
});

describe("confirmText — 오너가 읽는 글자", () => {
  const p = { id: good.id, display: good.display, purpose: good.purpose };
  it("두 값을 원문 그대로 담는다", () => {
    const t = confirmText(p);
    expect(t).toContain(p.display);
    expect(t).toContain(p.purpose);
  });
  it("줄바꿈을 정리하거나 자르지 않는다 — 확인 창은 전문이다", () => {
    const long = { ...p, purpose: "가".repeat(2000) };
    expect(confirmText(long)).toContain("가".repeat(2000));
    expect(confirmText(p)).toContain("\n자막도 단다.");
  });
});

describe("cardSummary — 카드 한 줄 요약만 줄인다", () => {
  const p = { id: good.id, display: good.display, purpose: good.purpose };
  it("짧으면 그대로, 길면 줄임표", () => {
    expect(cardSummary({ ...p, purpose: "짧다" })).toBe("짧다");
    const s = cardSummary({ ...p, purpose: "가".repeat(200) }, 20);
    expect(s.length).toBe(20);
    expect(s.endsWith("…")).toBe(true);
  });
  it("줄바꿈은 한 줄로 접는다", () => {
    expect(cardSummary(p)).toBe("영상을 편집한다. 자막도 단다.");
  });
});

describe("Rust lib 와 상수 일치", () => {
  it("kind·스키마 버전이 src/team_spec.rs 와 같다", async () => {
    const rust = await Bun.file(new URL("../../src/team_spec.rs", import.meta.url)).text();
    const kind = rust.match(/pub const KIND: &str = "([^"]+)"/);
    const ver = rust.match(/pub const SCHEMA_VERSION: u64 = (\d+)/);
    expect(kind?.[1]).toBe(TEAM_KIND);
    expect(Number(ver?.[1])).toBe(TEAM_SCHEMA_VERSION);
  });
});
