//! 말로 팀 만들기 — 오너가 확인 창에서 [만들기]를 누른 뒤 **실제로 팀이 서기까지**의 준비.
//!
//! 에제르의 부서 생성은 카탈로그 기반이다(`EZERagent-dept create <key>`): 카탈로그의 부서
//! 항목(표시명·계정·미션 키·작업 폴더)과 미션 파일을 읽어 격리된 부서 데몬과 빈 master 셸을
//! 세운다. 이 모듈은 오너가 승인한 [`TeamSpec`] 을 그 두 입력으로 옮긴다 — 부서 생성 자체는
//! 기존 경로가 그대로 한다(코어 재구현 금지).
//!
//! ★순서가 중요하다: 준비 → 생성 → **생성 성공 뒤에만** 피드 항목 해소. 먼저 해소하면 생성이
//!   실패했을 때 "오너가 만들기로 했는데 팀이 없다"가 기록만 남은 채 사라진다.
//!
//! ★환경을 읽는 함수와 판단하는 함수를 나눴다([`paths_from`]·[`primary_account_from`] 은 순수).
//!   테스트가 프로세스 환경변수를 흔들면 같이 도는 다른 테스트가 함께 흔들린다.

use crate::team_spec::{self, TeamSpec};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

/// 부서 생성이 읽는 두 입력의 위치.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Paths {
    /// 부서 카탈로그 JSON(`accounts`·`departments`).
    pub catalog: PathBuf,
    /// 미션 파일 디렉터리 — 부서장이 `<key>.md` 를 스스로 읽는다.
    pub missions: PathBuf,
}

/// 기본 계정 키의 관례 이름.
pub const DEFAULT_ACCOUNT: &str = "owner";

/// `EZERagent-dept` 와 **같은 규약**으로 위치를 정한다(그쪽이 진실원 — 어긋나면 생성이 조용히
/// 다른 파일을 읽는다). env 오버라이드가 있으면 그것을 쓰고, 없으면 `~/.EZERagent/` 하위.
pub fn paths_from(
    home: &Path,
    catalog_override: Option<PathBuf>,
    missions_override: Option<PathBuf>,
) -> Paths {
    Paths {
        catalog: catalog_override
            .unwrap_or_else(|| home.join(".EZERagent").join("dept-catalog.json")),
        missions: missions_override
            .unwrap_or_else(|| home.join(".EZERagent").join("dept-missions")),
    }
}

/// 실행 환경에서 위치를 읽는다(얇은 껍데기 — 판단은 [`paths_from`] 이 한다).
pub fn paths() -> Paths {
    let env_path = |k: &str| std::env::var_os(k).map(PathBuf::from).filter(|p| !p.as_os_str().is_empty());
    paths_from(
        &crate::home_dir(),
        env_path("EZERAGENT_DEPT_CATALOG"),
        env_path("EZERAGENT_DEPT_MISSIONS"),
    )
}

/// 기본 계정 키 — 빈 값은 관례 이름으로 떨어진다.
pub fn primary_account_from(env: Option<String>) -> String {
    env.filter(|s| !s.trim().is_empty())
        .unwrap_or_else(|| DEFAULT_ACCOUNT.to_string())
}

pub fn primary_account() -> String {
    primary_account_from(std::env::var("EZERAGENT_PRIMARY_ACCOUNT").ok())
}

/// 부서장이 읽는 미션 파일 본문. 오너가 확인 창에서 본 두 줄이 **그대로** 들어간다.
/// 팀 소개는 참고 정보라고 못박아 둔다 — 이 파일이 운영 규약을 덮어쓰는 근거가 되면 안 된다
/// (그래서 입력 단계에서 권위어를 거부한다 · team_spec::FORBIDDEN_TERMS).
pub fn mission_text(spec: &TeamSpec) -> String {
    format!(
        "# {}\n\n## 하는 일\n\n{}\n\n---\n\n이 문서는 오너가 확인하고 만든 팀의 소개다(제안 {}).\n\
         운영 규약·절대지침을 대체하지 않는 **참고 정보**다.\n",
        spec.display, spec.purpose, spec.id
    )
}

/// 카탈로그에 이 팀의 부서 항목을 넣는다(있던 내용은 보존하고 합친다).
///
/// 통째로 덮어쓰지 않는 이유: 이 파일은 오너가 손으로 만든 부서들도 들고 있다. 한 번의 팀
/// 만들기가 그것을 날리면 안 된다. 쓰기는 임시 파일 뒤 rename — 반쯤 쓰인 카탈로그는 모든 부서
/// 생성을 막는다.
pub fn upsert_catalog(
    catalog: &Path,
    key: &str,
    display: &str,
    account: &str,
    cwd: &str,
) -> Result<(), String> {
    let mut root: Value = match std::fs::read_to_string(catalog) {
        Ok(t) => serde_json::from_str(&t)
            .map_err(|e| format!("부서 카탈로그가 JSON 이 아니다({}): {e}", catalog.display()))?,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => json!({}),
        Err(e) => {
            return Err(format!(
                "부서 카탈로그를 읽지 못했다({}): {e}",
                catalog.display()
            ))
        }
    };
    if !root.is_object() {
        return Err(format!(
            "부서 카탈로그가 JSON 객체가 아니다({})",
            catalog.display()
        ));
    }
    // 계정 항목이 없으면 관례 경로로 만든다. `$HOME` 을 글자 그대로 둔다 — 카탈로그를 읽는
    // 쪽이 전개하므로, 전개된 절대경로를 박아 두면 집 폴더가 바뀐 기계에서 어긋난다.
    let accounts = root
        .as_object_mut()
        .unwrap()
        .entry("accounts")
        .or_insert_with(|| json!({}));
    if !accounts.is_object() {
        return Err("부서 카탈로그의 accounts 가 객체가 아니다".into());
    }
    let accounts = accounts.as_object_mut().unwrap();
    accounts
        .entry(account.to_string())
        .or_insert_with(|| json!(format!("$HOME/.EZERagent/claude-{account}")));

    let departments = root
        .as_object_mut()
        .unwrap()
        .entry("departments")
        .or_insert_with(|| json!({}));
    if !departments.is_object() {
        return Err("부서 카탈로그의 departments 가 객체가 아니다".into());
    }
    departments.as_object_mut().unwrap().insert(
        key.to_string(),
        json!({
            "display": display,
            "account": account,
            "mission_key": key,
            "cwd": cwd,
        }),
    );

    let text = serde_json::to_string_pretty(&root).map_err(|e| e.to_string())?;
    write_atomic(catalog, text.as_bytes())
}

/// 임시 파일에 쓰고 rename — 쓰는 중에 죽어도 기존 파일이 온전히 남는다.
fn write_atomic(path: &Path, bytes: &[u8]) -> Result<(), String> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)
            .map_err(|e| format!("디렉터리를 만들지 못했다({}): {e}", dir.display()))?;
    }
    let tmp = path.with_extension(format!("tmp-{}", std::process::id()));
    std::fs::write(&tmp, bytes).map_err(|e| format!("임시 파일 쓰기 실패({}): {e}", tmp.display()))?;
    std::fs::rename(&tmp, path).map_err(|e| {
        let _ = std::fs::remove_file(&tmp);
        format!("파일 교체 실패({}): {e}", path.display())
    })
}

/// 미션 파일 + 카탈로그 항목을 준비하고, `EZERagent-dept create <key>` 에 넘길 키를 돌려준다.
/// 키 = 제안 id — 제안 하나가 부서 하나이고, 같은 제안을 두 번 준비해도 같은 자리에 같은 내용이
/// 들어간다(부서 생성 쪽의 mission_key 멱등 판정이 중복 생성을 막는다).
pub fn prepare(paths: &Paths, spec: &TeamSpec, account: &str, cwd: &str) -> Result<String, String> {
    team_spec::validate(spec)?;
    std::fs::create_dir_all(&paths.missions).map_err(|e| {
        format!(
            "미션 디렉터리를 만들지 못했다({}): {e}",
            paths.missions.display()
        )
    })?;
    let mission = paths.missions.join(format!("{}.md", spec.id));
    write_atomic(&mission, mission_text(spec).as_bytes())?;
    upsert_catalog(&paths.catalog, &spec.id, &spec.display, account, cwd)?;
    Ok(spec.id.clone())
}

/// 생성 직전 대조 — 오너가 확인 창에서 본 제안이 **지금도 그대로 대기 중인가**.
///
/// 확인 창이 떠 있는 동안 대표 자리가 제안을 거두거나 고쳐 올렸을 수 있다. 그때 오너가 본
/// 글자가 아닌 내용으로 팀이 서면 "보인 내용 = 만든 내용"이 깨진다(TOCTOU).
pub fn match_pending(feed_list_result: &Value, spec: &TeamSpec) -> Result<(), String> {
    let items = feed_list_result
        .get("items")
        .and_then(Value::as_array)
        .ok_or("승인 피드 목록을 읽지 못했다")?;
    let it = items
        .iter()
        .find(|i| i.get("request_id").and_then(Value::as_str) == Some(spec.id.as_str()))
        .ok_or("이 팀 제안이 승인 피드에 없다 — 이미 정리됐다")?;
    if it.get("kind").and_then(Value::as_str) != Some(team_spec::KIND) {
        return Err("팀 만들기 제안 항목이 아니다".into());
    }
    if it.get("status").and_then(Value::as_str) != Some("pending") {
        return Err("이 팀 제안은 이미 처리됐거나 거둬졌다 — 새로 만들지 않는다".into());
    }
    let body = it.get("body").and_then(Value::as_str).unwrap_or("");
    if &team_spec::parse_body(body)? != spec {
        return Err("확인 창의 내용과 현재 제안이 다르다 — 카드를 다시 열어 확인하라".into());
    }
    Ok(())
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

    fn tmp(tag: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!(
            "EZERagent-teamcreate-{tag}-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos()
        ));
        std::fs::create_dir_all(&d).expect("temp dir");
        d
    }

    #[test]
    fn paths_follow_dept_tool_convention() {
        let home = Path::new("/home/someone");
        let p = paths_from(home, None, None);
        assert_eq!(p.catalog, home.join(".EZERagent/dept-catalog.json"));
        assert_eq!(p.missions, home.join(".EZERagent/dept-missions"));
        // env 오버라이드가 있으면 그것을 따른다(부서 도구와 같은 변수).
        let p2 = paths_from(home, Some("/x/cat.json".into()), Some("/y/miss".into()));
        assert_eq!(p2.catalog, PathBuf::from("/x/cat.json"));
        assert_eq!(p2.missions, PathBuf::from("/y/miss"));
    }

    #[test]
    fn primary_account_falls_back_to_convention() {
        assert_eq!(primary_account_from(None), DEFAULT_ACCOUNT);
        assert_eq!(primary_account_from(Some("  ".into())), DEFAULT_ACCOUNT);
        assert_eq!(primary_account_from(Some("jin".into())), "jin");
    }

    #[test]
    fn mission_text_carries_the_two_lines_verbatim() {
        let s = spec();
        let t = mission_text(&s);
        assert!(t.contains(&s.display), "팀 이름이 없다");
        assert!(t.contains(&s.purpose), "하는 일이 원문 그대로 들어가지 않았다");
        assert!(t.contains(&s.id), "어느 제안에서 왔는지가 없다");
        assert!(t.contains("참고 정보"), "권위 한계 고지가 없다");
    }

    /// 카탈로그는 오너가 손으로 만든 부서도 들고 있다 — 한 번의 팀 만들기가 그것을 날리면 안 된다.
    #[test]
    fn upsert_preserves_existing_catalog_content() {
        let dir = tmp("merge");
        let cat = dir.join("dept-catalog.json");
        std::fs::write(
            &cat,
            json!({
                "_doc": "오너가 손으로 적은 메모",
                "accounts": {"owner": "$HOME/.EZERagent/claude-owner", "second": "/opt/acct2"},
                "departments": {"research": {"display": "연구팀", "account": "second",
                                             "mission_key": "research", "cwd": "$HOME/work"}}
            })
            .to_string(),
        )
        .expect("write");

        upsert_catalog(&cat, "tp-1-1", "영상편집팀", "owner", "$HOME").expect("upsert");

        let v: Value = serde_json::from_str(&std::fs::read_to_string(&cat).unwrap()).unwrap();
        assert_eq!(v["_doc"], json!("오너가 손으로 적은 메모"), "모르는 키가 날아갔다");
        assert_eq!(v["accounts"]["second"], json!("/opt/acct2"), "다른 계정이 날아갔다");
        assert_eq!(
            v["departments"]["research"]["display"], json!("연구팀"),
            "기존 부서가 날아갔다"
        );
        assert_eq!(v["departments"]["tp-1-1"]["display"], json!("영상편집팀"));
        assert_eq!(v["departments"]["tp-1-1"]["mission_key"], json!("tp-1-1"));
        assert_eq!(v["departments"]["tp-1-1"]["account"], json!("owner"));
        // 이미 있는 계정 경로는 덮지 않는다.
        assert_eq!(v["accounts"]["owner"], json!("$HOME/.EZERagent/claude-owner"));

        let _ = std::fs::remove_dir_all(&dir);
    }

    /// 카탈로그가 아직 없는 기계(첫 팀)에서도 서야 한다 — 계정 항목까지 관례대로 만든다.
    /// 절대경로가 아니라 `$HOME` 을 글자 그대로 둔다: 읽는 쪽이 전개하므로 집 폴더가 바뀌어도 맞는다.
    #[test]
    fn upsert_creates_catalog_and_account_when_absent() {
        let dir = tmp("fresh");
        let cat = dir.join("nested").join("dept-catalog.json");
        upsert_catalog(&cat, "tp-2-2", "디자인팀", "jin", "$HOME/work").expect("upsert");
        let v: Value = serde_json::from_str(&std::fs::read_to_string(&cat).unwrap()).unwrap();
        assert_eq!(v["accounts"]["jin"], json!("$HOME/.EZERagent/claude-jin"));
        assert_eq!(v["departments"]["tp-2-2"]["cwd"], json!("$HOME/work"));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn upsert_refuses_broken_catalog_rather_than_overwriting() {
        let dir = tmp("broken");
        let cat = dir.join("dept-catalog.json");
        std::fs::write(&cat, "{ 이건 JSON 이 아니다").expect("write");
        let e = upsert_catalog(&cat, "k", "d", "owner", "$HOME").unwrap_err();
        assert!(e.contains("JSON"), "사유가 불명확하다: {e}");
        assert!(
            std::fs::read_to_string(&cat).unwrap().contains("이건 JSON 이 아니다"),
            "깨진 카탈로그를 덮어썼다 — 오너의 파일을 지우지 않는다"
        );
        // accounts·departments 가 객체가 아닌 경우도 거부한다(조용히 바꿔치기 금지).
        std::fs::write(&cat, json!({"accounts": []}).to_string()).expect("write");
        assert!(upsert_catalog(&cat, "k", "d", "owner", "$HOME").is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn prepare_writes_mission_and_entry() {
        let dir = tmp("prepare");
        let p = paths_from(&dir, None, None);
        let s = spec();
        let key = prepare(&p, &s, "owner", "$HOME").expect("prepare");
        assert_eq!(key, s.id, "키 = 제안 id");
        let mission = std::fs::read_to_string(p.missions.join(format!("{}.md", s.id))).expect("미션 파일");
        assert!(mission.contains(&s.purpose));
        let v: Value = serde_json::from_str(&std::fs::read_to_string(&p.catalog).unwrap()).unwrap();
        assert_eq!(v["departments"][&s.id]["display"], json!("영상편집팀"));

        // 같은 제안을 두 번 준비해도 같은 자리에 같은 내용(멱등).
        prepare(&p, &s, "owner", "$HOME").expect("두 번째");
        let v2: Value = serde_json::from_str(&std::fs::read_to_string(&p.catalog).unwrap()).unwrap();
        assert_eq!(v, v2);

        // 검증을 통과하지 못하는 spec 은 파일을 건드리기 전에 거부된다.
        let bad = TeamSpec { id: "nope".into(), display: "x".into(), purpose: "y".into() };
        assert!(prepare(&p, &bad, "owner", "$HOME").is_err());
        assert!(!p.missions.join("nope.md").exists(), "거부된 제안의 미션 파일이 생겼다");

        let _ = std::fs::remove_dir_all(&dir);
    }

    /// 확인 창이 떠 있는 동안 제안이 바뀌거나 사라질 수 있다 — 그때 만들지 않는다.
    #[test]
    fn match_pending_guards_against_changes_while_window_is_open() {
        let s = spec();
        let item = |status: &str, body: String| {
            json!({"items": [{"request_id": s.id, "kind": team_spec::KIND,
                              "status": status, "body": body}]})
        };
        assert!(match_pending(&item("pending", team_spec::to_body(&s)), &s).is_ok());

        // 이미 해소·거둬진 제안.
        let e = match_pending(&item("resolved", team_spec::to_body(&s)), &s).unwrap_err();
        assert!(e.contains("이미"), "사유가 불명확하다: {e}");

        // 같은 id 로 내용이 바뀐 제안(오너가 본 글자가 아니다).
        let changed = TeamSpec { purpose: "다른 일을 한다".into(), ..s.clone() };
        let e2 = match_pending(&item("pending", team_spec::to_body(&changed)), &s).unwrap_err();
        assert!(e2.contains("다르다"), "사유가 불명확하다: {e2}");

        // 목록에 없음 / 다른 kind / 목록 자체를 못 읽음.
        assert!(match_pending(&json!({"items": []}), &s).is_err());
        assert!(match_pending(
            &json!({"items": [{"request_id": s.id, "kind": "permission",
                               "status": "pending", "body": team_spec::to_body(&s)}]}),
            &s
        )
        .is_err());
        assert!(match_pending(&json!({}), &s).is_err());
    }
}
