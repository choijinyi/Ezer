//! `EZERagent set-title` 뒤의 두 순수 결정 — 제목 정화와 이름 변경 권한.
//!
//! 이름 변경 RPC(`surface.rename`)는 전부터 있었고 GUI 의 「이름 변경」이 쓴다. 없던 것은 CLI 와,
//! pane 안에서 부를 수 있게 되면서 필요해진 입력 정화·권한 규칙이다. 이 모듈은 데몬도 소켓도
//! 모른다 — CLI 와 데몬이 같은 한 벌을 쓴다(두 곳에 규칙을 베끼면 갈린다).

/// 제목으로 허용하는 최대 **문자** 수(바이트가 아니다 — 한글 제목이 ASCII 보다 먼저 잘리면 안 된다).
pub const MAX_TITLE_CHARS: usize = 120;

/// 제목 정화 — (정화된 제목) 또는 (사람이 읽을 거절 사유).
///
/// · 제어문자는 **버린다**(거절하지 않는다): 붙여넣기에 끼어 오는 줄바꿈·탭·ESC 는 사용자의 뜻이 아니고,
///   그대로 저장하면 `EZERagent list` 한 줄이 깨지고 터미널에는 ESC 가 흘러 화면을 오염시킨다.
/// · 길이는 **거절한다**(자르지 않는다): 조용히 자르면 사용자는 자기가 적지 않은 제목을 보게 되고
///   그 사실을 어디서도 알 수 없다.
/// · 빈 문자열은 **정당하다** — 자동 제목으로 되돌린다는 뜻이다(GUI 의 빈 이름 커밋과 같은 계약).
pub fn sanitize_title(raw: &str) -> Result<String, String> {
    let stripped: String = raw.chars().filter(|c| !c.is_control()).collect();
    let trimmed = stripped.trim();
    let n = trimmed.chars().count();
    if n > MAX_TITLE_CHARS {
        return Err(format!(
            "제목이 너무 길다: 제어문자를 뺀 뒤 {n}자 (최대 {MAX_TITLE_CHARS}자)"
        ));
    }
    Ok(trimmed.to_string())
}

/// 이름 변경이 허용되는가 — `surface.close` 의 신원·소유 게이트와 같은 뼈대에, 대표만 넓힌다.
///
/// · 호출자가 pane 으로 확인되지 않음(`None`): 통과. GUI·pane 밖 오너 셸·데몬 내부 경로다.
///   pane 안의 호출은 커널 peer pid 로 **항상** 자기 좌석으로 확인되므로 이 자리를 위조할 수 없다.
/// · 자기 좌석: 통과.
/// · 이 데몬에서 `master` 역할을 가진 호출자: 통과(대표는 자기 레인의 어느 좌석이든 이름 붙일 수 있다).
/// · 그 밖: 거부. 남의 좌석 이름을 바꾸면 사람이 창을 헷갈린다 — 이름은 화면에서 좌석을 가리키는 유일한 표지다.
pub fn rename_allowed(caller_surface: Option<u64>, target: u64, caller_is_master: bool) -> bool {
    match caller_surface {
        None => true,
        Some(cs) if cs == target => true,
        Some(_) => caller_is_master,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn control_characters_are_dropped_not_refused() {
        assert_eq!(sanitize_title("a\nb\tc").unwrap(), "abc");
        assert_eq!(sanitize_title("x\u{1b}[31my").unwrap(), "x[31my"); // ESC 만 사라진다
        assert_eq!(sanitize_title("끝\u{7f}\u{0}\r").unwrap(), "끝");
        assert_eq!(sanitize_title("\u{85}a\u{9b}b").unwrap(), "ab"); // C1 제어문자(8비트 CSI 포함)
    }

    #[test]
    fn surrounding_whitespace_is_trimmed_inner_kept() {
        assert_eq!(sanitize_title("  영상 편집  워커 ").unwrap(), "영상 편집  워커");
    }

    #[test]
    fn empty_is_valid_and_means_automatic_title() {
        assert_eq!(sanitize_title("").unwrap(), "");
        assert_eq!(sanitize_title(" \n\t ").unwrap(), "");
    }

    #[test]
    fn length_is_counted_in_characters_and_refused_not_cut() {
        let ok = "가".repeat(MAX_TITLE_CHARS); // 한글 120자 = 360바이트 — 바이트로 세면 틀린다
        assert_eq!(sanitize_title(&ok).unwrap().chars().count(), MAX_TITLE_CHARS);
        let over = "가".repeat(MAX_TITLE_CHARS + 1);
        let err = sanitize_title(&over).unwrap_err();
        assert!(err.contains("121") && err.contains("120"), "{err}");
        // 제어문자·바깥 공백은 길이에 세지 않는다
        assert!(sanitize_title(&format!("  {ok}\n\n  ")).is_ok());
    }

    #[test]
    fn rename_gate_truth_table() {
        // pane 밖(확인되지 않은 호출자) — GUI·오너 셸
        assert!(rename_allowed(None, 3, false));
        // 자기 좌석
        assert!(rename_allowed(Some(3), 3, false));
        // 남의 좌석: 대표만
        assert!(!rename_allowed(Some(2), 3, false));
        assert!(rename_allowed(Some(1), 3, true));
    }
}
