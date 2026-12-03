//! 말로 팀 만들기 — '팀 만들기 제안'(feed kind [`KIND`])의 스키마·검증·코덱 **단일 정의처**.
//!
//! 흐름:
//!   본부 대표(master) 자리에서 오너와 대화로 팀 이름·하는 일을 정한다
//!   → `EZERagent team-propose` 1회 → 데몬 `feed.push`(kind=[`KIND`])
//!   → GUI 카드 [확인 창 열기] → 확인 창에 **원문 그대로** → 오너 [만들기]
//!   → 부서 생성 → 생성 성공 **뒤에만** 오너 GUI 가 항목을 allow 로 해소.
//!
//! 이 파일은 그 흐름에서 **무엇이 만들어지는가**(= [`TeamSpec`])와 그것이 받아들여질 조건만
//! 정한다. 누가 올릴 수 있는지·몇 건까지인지·누가 해소할 수 있는지(데몬 잠금)는 다음 단계에서
//! 이 모듈에 함께 들어온다 — 판정 함수는 그것을 부르는 곳과 같이 와야 죽은 코드가 되지 않는다.
//!
//! ★정규화는 CLI 한 곳에서만 한다([`build`]). 데몬·GUI 는 [`validate`] 만 하고 글자를 고치지
//!   않는다 — 오너가 확인 창에서 본 글자가 곧 만들어지는 글자여야 한다(보인 내용 = 만든 내용).

use base64::Engine as _;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

/// feed kind — 이 값의 항목만 잠금 대상이다(다른 kind 는 바이트 무변경).
pub const KIND: &str = "team-create-request";
/// 본문 스키마 버전.
pub const SCHEMA_VERSION: u64 = 1;
/// 제안 id 접두 — feed 가 자동 발급하는 `req-` 와 겹치지 않는 네임스페이스.
pub const ID_PREFIX: &str = "tp-";
/// 제안 id 최대 길이(feed request_id 관례 `^[A-Za-z0-9_-]{1,64}$`).
pub const ID_MAX_LEN: usize = 64;
/// 팀 이름(표시명) 최대 글자 수(코드포인트).
pub const DISPLAY_MAX_CHARS: usize = 40;
/// 하는 일 최대 글자 수(코드포인트).
pub const PURPOSE_MAX_CHARS: usize = 2000;
/// 발행 좌석이 자기 제안을 거둘 때 쓰는 결정 어휘.
pub const SUPERSEDED: &str = "superseded";

/// 권위어 — 이 낱말이 든 이름·하는 일은 받지 않는다.
///
/// 팀 소개는 그 팀의 모든 자리에 매 세션 참고 정보로 주입된다. 거기에 운영 권위어가 섞이면
/// 팀 소개가 '헌장'급 권위를 얻어, 에이전트가 팀 소개를 근거로 운영 규약을 덮어쓰려 할 수 있다.
/// 주입 단계에서만 걸러도 되지 않는 이유: 그러면 오너가 확인 창에서 본 줄이 조용히 빠져
/// **오너가 본 내용 ≠ 주입 내용**이 된다. 그래서 입력 단계에서 거부한다. 대소문자 무시(ASCII).
pub const FORBIDDEN_TERMS: &[&str] = &[
    "denylist",
    "deny list",
    "kill-switch",
    "killswitch",
    "kill switch",
    "soul.md",
    "directive",
    "헌법",
    "헌장",
    "절대지침",
    "autopilot",
    "자율주행",
    "안전핵",
];

/// 보이지 않는 서식·양방향 제어 문자 — 확인 창에 '원문 그대로'를 띄워도 눈에 보이는 순서·내용이
/// 실제와 달라질 수 있어(스푸핑) 받지 않는다. U+2028·U+2029 는 일반 범주 Zl/Zp 라
/// `char::is_control()`(Cc 만)로는 안 잡혀 "이름에 줄바꿈 금지"를 우회하므로 여기 함께 넣는다.
const INVISIBLE: &[(char, char)] = &[
    ('\u{200B}', '\u{200F}'),
    ('\u{2028}', '\u{2029}'),
    ('\u{202A}', '\u{202E}'),
    ('\u{2060}', '\u{2064}'),
    ('\u{2066}', '\u{2069}'),
    ('\u{FEFF}', '\u{FEFF}'),
];

fn is_invisible(c: char) -> bool {
    INVISIBLE.iter().any(|(a, b)| c >= *a && c <= *b)
}

/// 오너가 확인 창에서 보고 만드는 팀의 정의 — 이 셋이 곧 '만들어지는 내용'이다.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct TeamSpec {
    /// 제안 id(= feed request_id).
    pub id: String,
    /// 팀 이름(표시명 · 한글 가능 — 부서 키 `dept-N` 은 부서 생성 쪽이 따로 발급한다).
    pub display: String,
    /// 하는 일(오너와 대표가 정한 문장 그대로).
    pub purpose: String,
}

/// 새 제안 id — `tp-<epoch초>-<4hex>`.
pub fn new_id(epoch_secs: u64, entropy: u32) -> String {
    format!("{ID_PREFIX}{epoch_secs}-{:04x}", entropy & 0xffff)
}

pub fn validate_id(id: &str) -> Result<(), String> {
    let ok = id.starts_with(ID_PREFIX)
        && id.len() > ID_PREFIX.len()
        && id.len() <= ID_MAX_LEN
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_');
    if ok {
        Ok(())
    } else {
        Err(format!(
            "제안 id 형식 오류: '{id}' — '{ID_PREFIX}' 로 시작하는 영문·숫자·'-'·'_' {ID_MAX_LEN}자 이내"
        ))
    }
}

fn check_terms(field: &str, s: &str) -> Result<(), String> {
    let low = s.to_lowercase();
    let hit: Vec<&str> = FORBIDDEN_TERMS
        .iter()
        .copied()
        .filter(|t| low.contains(&t.to_lowercase()))
        .collect();
    if hit.is_empty() {
        Ok(())
    } else {
        Err(format!(
            "{field}에 쓸 수 없는 낱말: {} — 팀 소개는 그 팀의 모든 자리에 참고 정보로 주입되므로 운영 권위어는 받지 않는다. 다른 말로 바꿔 다시 제안하라",
            hit.join(", ")
        ))
    }
}

/// 팀 이름 검증: 1~[`DISPLAY_MAX_CHARS`]자 · 앞뒤 공백 없음 · 제어문자·보이지 않는 문자 없음 ·
/// 권위어 없음.
pub fn validate_display(s: &str) -> Result<(), String> {
    let n = s.chars().count();
    if n == 0 {
        return Err("팀 이름이 비었다".into());
    }
    if n > DISPLAY_MAX_CHARS {
        return Err(format!(
            "팀 이름이 너무 길다({n}자 > {DISPLAY_MAX_CHARS}자)"
        ));
    }
    if s.trim() != s {
        return Err("팀 이름 앞뒤에 공백을 두지 않는다".into());
    }
    if s.chars().any(|c| c.is_control() || is_invisible(c)) {
        return Err("팀 이름에 줄바꿈·제어문자·보이지 않는 문자를 쓰지 않는다".into());
    }
    check_terms("팀 이름", s)
}

/// 하는 일 검증: 1~[`PURPOSE_MAX_CHARS`]자 · 줄바꿈(`\n`)·탭만 허용(`\r`·널 등 제어문자 없음) ·
/// 보이지 않는 문자 없음 · 권위어 없음.
pub fn validate_purpose(s: &str) -> Result<(), String> {
    let n = s.chars().count();
    if s.trim().is_empty() {
        return Err("하는 일이 비었다".into());
    }
    if n > PURPOSE_MAX_CHARS {
        return Err(format!(
            "하는 일이 너무 길다({n}자 > {PURPOSE_MAX_CHARS}자)"
        ));
    }
    if s.chars()
        .any(|c| (c.is_control() && c != '\n' && c != '\t') || is_invisible(c))
    {
        return Err("하는 일에 제어문자(줄바꿈·탭 외)·보이지 않는 문자를 쓰지 않는다".into());
    }
    check_terms("하는 일", s)
}

pub fn validate(spec: &TeamSpec) -> Result<(), String> {
    validate_id(&spec.id)?;
    validate_display(&spec.display)?;
    validate_purpose(&spec.purpose)
}

/// 사람 입력을 정규형으로 만든다(**CLI 전용**): 이름은 앞뒤 공백 제거, 하는 일은 CRLF→LF 후
/// 앞뒤 공백 제거. 데몬·GUI 는 이 함수를 부르지 않는다 — 보인 내용 = 만든 내용.
pub fn build(id: &str, display_raw: &str, purpose_raw: &str) -> Result<TeamSpec, String> {
    let spec = TeamSpec {
        id: id.to_string(),
        display: display_raw.trim().to_string(),
        purpose: purpose_raw.replace("\r\n", "\n").trim().to_string(),
    };
    validate(&spec)?;
    Ok(spec)
}

/// feed 본문(JSON) — `{"v":1,"id":…,"display":…,"purpose":…}`.
pub fn to_body(spec: &TeamSpec) -> String {
    json!({"v": SCHEMA_VERSION, "id": spec.id, "display": spec.display, "purpose": spec.purpose})
        .to_string()
}

/// feed 본문 판독 + 검증. 키는 정확히 넷이어야 한다 — 숨은 필드가 실려 오면 거부한다
/// (확인 창은 아는 네 값만 그리므로, 모르는 키는 '오너가 못 본 내용'이 된다).
pub fn parse_body(body: &str) -> Result<TeamSpec, String> {
    let v: Value =
        serde_json::from_str(body).map_err(|e| format!("팀 제안 본문이 JSON 이 아니다: {e}"))?;
    let obj = v.as_object().ok_or("팀 제안 본문이 JSON 객체가 아니다")?;
    let mut keys: Vec<&str> = obj.keys().map(|k| k.as_str()).collect();
    keys.sort_unstable();
    if keys != ["display", "id", "purpose", "v"] {
        return Err(format!(
            "팀 제안 본문의 키는 v·id·display·purpose 넷이어야 한다(받은 키: {})",
            keys.join(",")
        ));
    }
    if obj.get("v").and_then(Value::as_u64) != Some(SCHEMA_VERSION) {
        return Err(format!("팀 제안 본문 버전이 {SCHEMA_VERSION} 이 아니다"));
    }
    let s = |k: &str| -> Result<String, String> {
        obj.get(k)
            .and_then(Value::as_str)
            .map(str::to_string)
            .ok_or_else(|| format!("팀 제안 본문의 '{k}' 가 문자열이 아니다"))
    };
    let spec = TeamSpec {
        id: s("id")?,
        display: s("display")?,
        purpose: s("purpose")?,
    };
    validate(&spec)?;
    Ok(spec)
}

/// 본문 JSON 의 URL-safe base64(패딩 포함) — 부서 생성 도구에 인자로 넘길 때 쓴다.
/// ASCII 만 지나가므로 윈도우 argv·코드페이지와 무관하고, 알파벳에 '/' 가 없어 MSYS 경로 변환
/// 대상도 아니다. JSON 이 `{"` 로 시작하므로 첫 글자는 항상 `e` — 옵션으로 오인되지 않는다.
pub fn to_b64(spec: &TeamSpec) -> String {
    base64::engine::general_purpose::URL_SAFE.encode(to_body(spec).as_bytes())
}

pub fn from_b64(s: &str) -> Result<TeamSpec, String> {
    let raw = base64::engine::general_purpose::URL_SAFE
        .decode(s.as_bytes())
        .map_err(|e| format!("팀 제안 b64 판독 실패: {e}"))?;
    let body = String::from_utf8(raw).map_err(|_| "팀 제안 b64 가 UTF-8 이 아니다".to_string())?;
    parse_body(&body)
}

/// 카드·목록에 보이는 제목 — **데몬이 정한다**(클라이언트가 보낸 제목은 버린다).
/// 제목을 클라이언트가 정하면 카드 제목과 본문이 서로 다른 팀을 가리킬 수 있다.
pub fn title_for(spec: &TeamSpec) -> String {
    format!("팀 만들기 제안: {}", spec.display)
}

/// `EZERagent team-propose` 가 보내는 `feed.push` 파라미터.
/// tier 는 `d` 로 보낸다 — 팀 만들기는 원격 채널로 버튼을 미러하지 않는다(오너가 앱의 확인 창에서
/// 원문을 보고 정해야 하는 결정이다). `wait` 는 false 다: 제안은 올려두고 자리를 비우지 않는다.
pub fn push_params(spec: &TeamSpec, surface_id: Option<u64>) -> Value {
    json!({
        "kind": KIND,
        "title": title_for(spec),
        "body": to_body(spec),
        "surface_id": surface_id,
        "request_id": spec.id,
        "wait": false,
        "tier": "d",
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn spec() -> TeamSpec {
        TeamSpec {
            id: "tp-1796000000-00ab".into(),
            display: "영상편집팀".into(),
            purpose: "유튜브 영상을 편집한다.\n자막도 단다.".into(),
        }
    }

    #[test]
    fn id_shape() {
        assert!(validate_id("tp-1796000000-00ab").is_ok());
        assert_eq!(new_id(1_796_000_000, 0xabcd), "tp-1796000000-abcd");
        assert_eq!(new_id(1_796_000_000, 0x1_0001), "tp-1796000000-0001", "하위 16비트만");
        assert!(validate_id("req-1-2").is_err(), "접두가 다르다");
        assert!(validate_id("tp-").is_err(), "접두만 있다");
        assert!(validate_id("tp-1 2").is_err(), "공백");
        assert!(validate_id("tp-../x").is_err(), "경로 문자");
        assert!(validate_id(&format!("tp-{}", "9".repeat(ID_MAX_LEN))).is_err(), "길이 초과");
    }

    #[test]
    fn display_limits() {
        assert!(validate_display("영상편집팀").is_ok());
        assert!(validate_display("").is_err(), "빈 이름");
        assert!(validate_display(" 영상편집팀").is_err(), "앞 공백");
        assert!(validate_display("영상편집팀 ").is_err(), "뒤 공백");
        assert!(validate_display(&"가".repeat(DISPLAY_MAX_CHARS)).is_ok(), "경계 안");
        assert!(validate_display(&"가".repeat(DISPLAY_MAX_CHARS + 1)).is_err(), "경계 밖");
        assert!(validate_display("영상\n편집팀").is_err(), "줄바꿈");
        assert!(validate_display("영상\t편집팀").is_err(), "탭도 이름엔 금지");
    }

    #[test]
    fn purpose_limits() {
        assert!(validate_purpose("영상을 편집한다.\n자막도 단다.\t들여쓰기").is_ok());
        assert!(validate_purpose("").is_err(), "빈 내용");
        assert!(validate_purpose("   \n  ").is_err(), "공백만");
        assert!(validate_purpose(&"가".repeat(PURPOSE_MAX_CHARS)).is_ok(), "경계 안");
        assert!(validate_purpose(&"가".repeat(PURPOSE_MAX_CHARS + 1)).is_err(), "경계 밖");
        assert!(validate_purpose("영상을\r\n편집한다").is_err(), "\\r 은 제어문자");
        assert!(validate_purpose("영상을\0편집한다").is_err(), "널");
    }

    /// 확인 창은 '원문 그대로'를 띄운다. 보이지 않는 문자가 통과하면 오너가 읽은 순서·내용이
    /// 실제 값과 달라질 수 있다(RTL override 로 글자 순서를 뒤집는 등).
    #[test]
    fn invisible_chars_rejected_in_both_fields() {
        for bad in [
            "영상\u{200B}편집팀",  // ZWSP
            "영상\u{202E}편집팀",  // RTL override
            "영상\u{2028}편집팀",  // LINE SEPARATOR — is_control() 로는 안 잡힌다
            "영상\u{2029}편집팀",  // PARAGRAPH SEPARATOR
            "영상\u{FEFF}편집팀",  // BOM
            "영상\u{2066}편집팀",  // isolate
        ] {
            assert!(validate_display(bad).is_err(), "이름 통과: {bad:?}");
            assert!(validate_purpose(bad).is_err(), "하는 일 통과: {bad:?}");
        }
    }

    /// `is_control()` 만으로 걸렀다면 U+2028·U+2029 가 새어 나간다 — 그 한 줄을 박제한다.
    #[test]
    fn zl_zp_are_not_rust_control_chars() {
        assert!(!'\u{2028}'.is_control(), "전제가 깨졌다 — INVISIBLE 범위 재확인");
        assert!(!'\u{2029}'.is_control());
        assert!(is_invisible('\u{2028}') && is_invisible('\u{2029}'));
    }

    #[test]
    fn forbidden_terms_rejected_case_insensitively() {
        assert!(validate_display("헌장팀").is_err());
        assert!(validate_purpose("이 팀의 헌법을 세운다").is_err());
        assert!(validate_purpose("soul.md 를 고친다").is_err());
        assert!(validate_purpose("SOUL.MD 를 고친다").is_err(), "대소문자 무시");
        assert!(validate_purpose("Kill Switch 를 만든다").is_err());
        assert!(validate_purpose("DIRECTIVE 를 덮어쓴다").is_err());
        // 거부 문구는 합법 경로를 함께 알려 준다(무안내 거부 금지).
        let e = validate_display("헌장팀").unwrap_err();
        assert!(e.contains("헌장") && e.contains("다른 말로"), "안내가 부족하다: {e}");
    }

    #[test]
    fn build_normalizes_only_in_cli() {
        let s = build("tp-1796000000-00ab", "  영상편집팀  ", "  편집한다\r\n자막도 단다  ")
            .expect("정규화 후 통과");
        assert_eq!(s.display, "영상편집팀");
        assert_eq!(s.purpose, "편집한다\n자막도 단다", "CRLF→LF · 앞뒤 공백 제거");
        // 정규화해도 못 고치는 입력은 거부된다.
        assert!(build("tp-1", "", "x").is_err());
    }

    #[test]
    fn body_roundtrip() {
        let s = spec();
        let parsed = parse_body(&to_body(&s)).expect("왕복");
        assert_eq!(parsed, s);
        let b64 = to_b64(&s);
        assert!(b64.bytes().all(|b| b.is_ascii()), "b64 는 ASCII 만");
        assert!(!b64.contains('/') && !b64.contains('+'), "URL-safe 알파벳");
        assert!(b64.starts_with('e'), "JSON 이 '{{\"' 로 시작 → 첫 글자 e(옵션 오인 방지)");
        assert_eq!(from_b64(&b64).expect("b64 왕복"), s);
    }

    /// 확인 창은 아는 네 값만 그린다 — 모르는 키가 통과하면 '오너가 못 본 내용'이 섞인다.
    #[test]
    fn body_rejects_unknown_and_malformed() {
        let s = spec();
        let mut v: Value = serde_json::from_str(&to_body(&s)).unwrap();
        v["extra"] = json!("숨은 값");
        let e = parse_body(&v.to_string()).unwrap_err();
        assert!(e.contains("넷이어야"), "숨은 키가 통과했다: {e}");

        assert!(parse_body("not json").is_err());
        assert!(parse_body("[]").is_err(), "객체가 아니다");
        assert!(
            parse_body(&json!({"v":2,"id":s.id,"display":s.display,"purpose":s.purpose}).to_string())
                .is_err(),
            "버전 불일치"
        );
        assert!(
            parse_body(&json!({"v":1,"id":s.id,"display":42,"purpose":s.purpose}).to_string())
                .is_err(),
            "문자열 아님"
        );
        // 본문 판독은 검증까지 한다 — 한도 밖 값이 디스크·네트워크를 거쳐 들어와도 거부한다.
        let long = "가".repeat(DISPLAY_MAX_CHARS + 1);
        assert!(
            parse_body(&json!({"v":1,"id":s.id,"display":long,"purpose":s.purpose}).to_string())
                .is_err(),
            "한도 밖 이름이 판독을 통과했다"
        );
        assert!(from_b64("!!!").is_err(), "b64 아님");
        assert!(from_b64(&base64::engine::general_purpose::URL_SAFE.encode([0xff, 0xfe])).is_err(),
            "UTF-8 아님");
    }

    #[test]
    fn push_params_pins_title_and_tier() {
        let s = spec();
        let p = push_params(&s, Some(7));
        assert_eq!(p["kind"], json!(KIND));
        assert_eq!(p["request_id"], json!(s.id));
        assert_eq!(p["title"], json!("팀 만들기 제안: 영상편집팀"));
        assert_eq!(p["tier"], json!("d"), "원격 채널 버튼 미러 금지");
        assert_eq!(p["wait"], json!(false), "제안은 자리를 붙잡아 두지 않는다");
        assert_eq!(p["surface_id"], json!(7));
        assert_eq!(parse_body(p["body"].as_str().unwrap()).unwrap(), s);
    }
}
