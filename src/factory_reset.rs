//! 완전 초기화(팩토리 리셋) — 연습·사용 흔적을 **격리**하고 설치 직후 상태로 되돌린다.
//!
//! 왜 필요한가: 지금까지 "깨끗이 지우고 다시 설치"는 가이드가 알려 주는 **손 절차**뿐이었다
//! (`rm -rf ~/.EZERagent` 등). 그 절차는 두 가지가 나쁘다 — ① 되돌릴 수 없고, ② 무엇이
//! 지워지는지 실행 전에 알 수 없다. 이 모듈은 셋을 바꾼다: 지우지 않고 **휴지통으로 옮기고**,
//! 옮긴 지도를 남겨 **되돌릴 수 있게** 하며, `--plan` 으로 **쓰기 0 미리보기**를 준다.
//!
//! 설계 원칙 — "삭제는 없다".
//! 모든 대상은 `~/.local/state/EZERagent-trash/factory-reset-<타임스탬프>/` 아래로 **이동**하고,
//! 같은 폴더의 `manifest.json` 에 (원래 자리 ← 격리 자리) 지도를 남긴다. `undo` 는 그 지도를
//! 역방향으로 되돌린다. 격리본은 자동으로 비워지지 않는다 — 비우는 것은 사람의 판단이다.
//!
//! 판정(build_plan)과 실행(execute_quarantine)을 나눈 이유: `--plan` 이 보여 준 것과 실제로
//! 하는 일이 **같은 함수**에서 나와야 한다. 둘을 따로 쓰면 미리보기가 거짓말을 하게 된다.

use std::path::{Path, PathBuf};

/// 격리 대상 탐색의 뿌리들. 테스트가 가짜 홈을 주입할 수 있도록 구조체로 받는다
/// (라이브 경로를 함수 안에서 직접 읽으면 시험이 실제 홈을 건드리게 된다).
#[derive(Debug, Clone)]
pub struct ResetRoots {
    pub home: PathBuf,
    /// `~/.EZERagent` — 팩·오버레이·부서·승인 등 설정과 기억의 본가.
    pub base: PathBuf,
    /// unix `~/.local/state` (Windows 소비자는 `win_local_state` 가 흡수).
    pub state_root: PathBuf,
    /// 격리 목적지 루트 — `~/.local/state/EZERagent-trash`.
    pub trash_root: PathBuf,
    /// macOS `~/Library` (LaunchAgents·WebKit). 타 OS = None.
    pub library: Option<PathBuf>,
    /// Windows `%LOCALAPPDATA%\EZERagent` (데몬 상태). unix = None.
    pub win_local_state: Option<PathBuf>,
    /// Windows GUI WebView 데이터 `%LOCALAPPDATA%\com.EZERagent.terminal`. unix = None.
    pub win_webview_data: Option<PathBuf>,
}

impl ResetRoots {
    /// 라이브 머신의 뿌리. 홈을 못 찾으면 None — 조용한 `/` 폴백은 재앙이므로 하지 않는다.
    pub fn live() -> Option<Self> {
        let home = dirs::home_dir()?;
        let (win_local_state, win_webview_data) = if cfg!(windows) {
            let d = dirs::data_local_dir();
            (
                d.as_ref().map(|p| p.join("EZERagent")),
                d.as_ref().map(|p| p.join("com.EZERagent.terminal")),
            )
        } else {
            (None, None)
        };
        Some(ResetRoots {
            base: home.join(".EZERagent"),
            state_root: home.join(".local/state"),
            trash_root: home.join(".local/state/EZERagent-trash"),
            library: cfg!(target_os = "macos").then(|| home.join("Library")),
            win_local_state,
            win_webview_data,
            home,
        })
    }
}

/// 기본은 **보존**이고, 지우려면 명시해야 한다. 되돌릴 수 없는 쪽에 기본값을 두지 않는다.
#[derive(Debug, Clone, Copy, Default)]
pub struct ResetOptions {
    /// 라이선스 파일도 격리한다(기본 보존 — 구매물이라 초기화의 대상이 아니다).
    pub purge_license: bool,
    /// 직접 만든 오버레이 `~/.EZERagent/local` 도 격리한다(기본 보존 — 오너 저작물).
    pub purge_local: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Action {
    Quarantine,
    Keep,
}

#[derive(Debug, Clone)]
pub struct PlanItem {
    /// 대상 절대경로.
    pub path: PathBuf,
    pub action: Action,
    /// 사람이 읽을 사유 — `--plan` 출력과 manifest 에 그대로 실린다.
    pub reason: String,
}

#[derive(Debug, Clone)]
pub struct ResetPlan {
    pub items: Vec<PlanItem>,
    /// 이번 실행이 쓸 격리 폴더(아직 만들지 않는다).
    pub trash_dir: PathBuf,
}

impl ResetPlan {
    pub fn quarantined(&self) -> impl Iterator<Item = &PlanItem> {
        self.items.iter().filter(|i| i.action == Action::Quarantine)
    }
    pub fn kept(&self) -> impl Iterator<Item = &PlanItem> {
        self.items.iter().filter(|i| i.action == Action::Keep)
    }
}

/// 격리 폴더 이름 — 한 번의 초기화가 한 폴더다. 초 단위 타임스탬프라 연속 실행도 겹치지 않는다
/// (겹치면 execute 가 접미를 붙인다).
pub fn trash_dir_name(now_epoch_secs: u64) -> String {
    format!("factory-reset-{now_epoch_secs}")
}

/// 계획 수립. **파일시스템을 읽기만 한다**(존재 여부). 쓰기는 execute_quarantine 만 한다.
///
/// 포함: `~/.EZERagent` 의 하위 항목들 · `~/.local/state/EZERagent*` · macOS LaunchAgents plist
/// 와 WebKit 데이터 · Windows 상태/WebView 디렉터리.
/// 제외(항상 Keep): 라이선스(옵션 없으면) · `local/` 오버레이(옵션 없으면) · 격리 폴더 자신
/// (자기를 자기 안에 넣는 재귀 금지) · 사용자 프로젝트 폴더(애초에 뿌리에 없다).
pub fn build_plan(roots: &ResetRoots, opts: &ResetOptions, now_epoch_secs: u64) -> ResetPlan {
    let mut items: Vec<PlanItem> = Vec::new();
    let trash_dir = roots.trash_root.join(trash_dir_name(now_epoch_secs));

    // ① ~/.EZERagent 안을 한 겹만 펼친다. 통째로 옮기지 않는 이유: 라이선스·오버레이처럼
    //    보존해야 할 것이 그 안에 섞여 있어서, 통째 이동은 보존 계약을 지킬 수 없다.
    if roots.base.is_dir() {
        let mut entries: Vec<PathBuf> = std::fs::read_dir(&roots.base)
            .map(|rd| rd.flatten().map(|e| e.path()).collect())
            .unwrap_or_default();
        entries.sort();
        for p in entries {
            let name = p.file_name().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
            if crate::license::is_license_file_name(&name) && !opts.purge_license {
                items.push(PlanItem {
                    path: p,
                    action: Action::Keep,
                    reason: "라이선스 — 구매물이라 초기화 대상이 아니다(--purge-license 로 포함)".into(),
                });
                continue;
            }
            if name == "local" && !opts.purge_local {
                items.push(PlanItem {
                    path: p,
                    action: Action::Keep,
                    reason: "오너 저작 오버레이 — 직접 만든 지침·스킬·훅(--purge-local 로 포함)".into(),
                });
                continue;
            }
            items.push(PlanItem {
                path: p,
                action: Action::Quarantine,
                reason: "설정·기억·부서 상태".into(),
            });
        }
    }

    // ② 데몬 상태 — ~/.local/state/EZERagent* (메인 + 부서 슬러그). trash 자신은 제외.
    if roots.state_root.is_dir() {
        let mut entries: Vec<PathBuf> = std::fs::read_dir(&roots.state_root)
            .map(|rd| rd.flatten().map(|e| e.path()).collect())
            .unwrap_or_default();
        entries.sort();
        for p in entries {
            let name = p.file_name().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
            if !name.starts_with("EZERagent") {
                continue;
            }
            // ★격리 폴더를 격리하면 지난 초기화의 복구 지도가 사라진다(되돌리기 불가).
            if p == roots.trash_root {
                items.push(PlanItem {
                    path: p,
                    action: Action::Keep,
                    reason: "격리 보관함 — 지난 초기화의 복구 지도가 들어 있다".into(),
                });
                continue;
            }
            items.push(PlanItem {
                path: p,
                action: Action::Quarantine,
                reason: "데몬 상태".into(),
            });
        }
    }

    // ③ macOS: 자동 기동 등록과 GUI WebKit 데이터.
    if let Some(lib) = &roots.library {
        let plist = lib.join("LaunchAgents/com.EZERagent.EZERagentd.plist");
        if plist.exists() {
            items.push(PlanItem {
                path: plist,
                action: Action::Quarantine,
                reason: "로그인 자동 기동 등록(launchd)".into(),
            });
        }
        let webkit = lib.join("WebKit/com.EZERagent.terminal");
        if webkit.exists() {
            items.push(PlanItem {
                path: webkit,
                action: Action::Quarantine,
                reason: "앱 화면 데이터(WebKit)".into(),
            });
        }
    }

    // ④ Windows: 데몬 상태와 WebView 데이터.
    for (p, reason) in [
        (roots.win_local_state.as_ref(), "데몬 상태(%LOCALAPPDATA%)"),
        (roots.win_webview_data.as_ref(), "앱 화면 데이터(WebView2)"),
    ] {
        if let Some(p) = p {
            if p.exists() {
                items.push(PlanItem {
                    path: p.clone(),
                    action: Action::Quarantine,
                    reason: reason.into(),
                });
            }
        }
    }

    ResetPlan { items, trash_dir }
}

/// 확인 문구 정규화 — 공백과 대소문자 차이로 사람을 막지 않되, 문구 자체는 정확히 받는다.
pub fn normalize_confirm_phrase(input: &str) -> String {
    input.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// 초기화를 승인하는 정확한 문구. y/N 한 글자로는 받지 않는다 — 되돌릴 수 있다 해도
/// 전부를 옮기는 동작이라, 손이 미끄러져 일어나면 안 된다.
pub const CONFIRM_PHRASE: &str = "완전 초기화";

#[derive(Debug, Default)]
pub struct ResetReport {
    pub moved: Vec<(PathBuf, PathBuf)>,
    pub failed: Vec<(PathBuf, String)>,
    pub trash_dir: PathBuf,
}

/// 격리 실행 — 계획의 Quarantine 항목을 trash_dir 로 **이동**하고 복구 지도를 남긴다.
///
/// 이동이 실패해도(교차 파일시스템 등) 전체를 멈추지 않는다: 실패를 report 에 모아 돌려주고,
/// 성공한 것들의 지도는 반드시 남긴다 — 지도 없이 옮겨진 파일이 가장 나쁜 결과다.
pub fn execute_quarantine(plan: &ResetPlan) -> ResetReport {
    let mut report = ResetReport { trash_dir: plan.trash_dir.clone(), ..Default::default() };
    if std::fs::create_dir_all(&plan.trash_dir).is_err() {
        report.failed.push((plan.trash_dir.clone(), "격리 폴더를 만들 수 없음".into()));
        return report;
    }
    for (i, item) in plan.quarantined().enumerate() {
        // 평평한 이름 + 순번 — 원래 경로는 manifest 가 기억하므로 트리를 흉내 낼 필요가 없고,
        // 순번이 있으면 서로 다른 뿌리의 동명 항목이 덮어쓰지 않는다.
        let base = item.path.file_name().map(|s| s.to_string_lossy().into_owned())
            .unwrap_or_else(|| "unnamed".into());
        let dest = plan.trash_dir.join(format!("{i:03}-{base}"));
        match std::fs::rename(&item.path, &dest) {
            Ok(()) => report.moved.push((item.path.clone(), dest)),
            Err(e) => report.failed.push((item.path.clone(), e.to_string())),
        }
    }
    let manifest = serde_json::json!({
        "version": 1,
        "created_epoch": std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0),
        "note": "되돌리기: EZERagent factory-reset --undo <이 폴더>",
        "moved": report.moved.iter()
            .map(|(from, to)| serde_json::json!({"from": from, "to": to}))
            .collect::<Vec<_>>(),
    });
    if let Ok(s) = serde_json::to_string_pretty(&manifest) {
        let _ = std::fs::write(plan.trash_dir.join("manifest.json"), s);
    }
    report
}

/// 되돌리기 — manifest 의 지도를 역방향으로 적용한다.
/// 원래 자리에 이미 무언가 있으면 **덮지 않고 건너뛴다**(초기화 뒤 새로 만들어진 것을 지우지 않는다).
pub fn undo(trash_dir: &Path) -> Result<ResetReport, String> {
    let raw = std::fs::read_to_string(trash_dir.join("manifest.json"))
        .map_err(|e| format!("복구 지도를 읽을 수 없음: {e}"))?;
    let v: serde_json::Value =
        serde_json::from_str(&raw).map_err(|e| format!("복구 지도가 손상됨: {e}"))?;
    let moved = v.get("moved").and_then(|m| m.as_array()).cloned().unwrap_or_default();
    let mut report = ResetReport { trash_dir: trash_dir.to_path_buf(), ..Default::default() };
    for e in moved {
        let (Some(from), Some(to)) = (
            e.get("from").and_then(|x| x.as_str()).map(PathBuf::from),
            e.get("to").and_then(|x| x.as_str()).map(PathBuf::from),
        ) else {
            continue;
        };
        if from.exists() {
            report.failed.push((from, "원래 자리에 이미 무언가 있어 건너뜀".into()));
            continue;
        }
        if let Some(parent) = from.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        match std::fs::rename(&to, &from) {
            Ok(()) => report.moved.push((to, from)),
            Err(err) => report.failed.push((from, err.to_string())),
        }
    }
    Ok(report)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn roots_at(home: &Path) -> ResetRoots {
        ResetRoots {
            base: home.join(".EZERagent"),
            state_root: home.join(".local/state"),
            trash_root: home.join(".local/state/EZERagent-trash"),
            library: None,
            win_local_state: None,
            win_webview_data: None,
            home: home.to_path_buf(),
        }
    }

    /// 테스트별 고유 임시 홈 — Ezer 기존 테스트 관례(외부 크레이트 의존 없음)를 따른다.
    /// 이름이 테스트마다 달라 병렬 실행에서도 겹치지 않는다.
    struct TmpHome(PathBuf);
    impl TmpHome {
        fn new(tag: &str) -> Self {
            let p = std::env::temp_dir()
                .join(format!("EZERagent-freset-{tag}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&p);
            std::fs::create_dir_all(&p).unwrap();
            TmpHome(p)
        }
        fn path(&self) -> &Path {
            &self.0
        }
    }
    impl Drop for TmpHome {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    /// 테스트도 파일명 리터럴을 쓰지 않는다 — license.rs 가 정한 이름을 역으로 찾아 쓴다
    /// (정적 핀 계약을 테스트가 깨면 계약이 아니다).
    fn license_file_name() -> String {
        for cand in ["license", "licence", "LICENSE"] {
            for ext in [".json", ".JSON"] {
                let n = format!("{cand}{ext}");
                if crate::license::is_license_file_name(&n) {
                    return n;
                }
            }
        }
        panic!("license.rs 가 인정하는 라이선스 파일명을 찾지 못함");
    }

    fn touch_dir(p: &Path) {
        std::fs::create_dir_all(p).unwrap();
    }
    fn touch_file(p: &Path, body: &str) {
        std::fs::create_dir_all(p.parent().unwrap()).unwrap();
        std::fs::write(p, body).unwrap();
    }

    #[test]
    fn plan_keeps_license_and_local_by_default() {
        let td = TmpHome::new("keep");
        let home = td.path();
        touch_dir(&home.join(".EZERagent/pack"));
        touch_dir(&home.join(".EZERagent/local"));
        touch_file(&home.join(".EZERagent").join(license_file_name()), "{}");
        let plan = build_plan(&roots_at(home), &ResetOptions::default(), 100);
        let kept: Vec<String> = plan.kept()
            .map(|i| i.path.file_name().unwrap().to_string_lossy().into_owned())
            .collect();
        assert!(kept.contains(&"local".to_string()), "오버레이 기본 보존: {kept:?}");
        assert!(kept.contains(&license_file_name()), "라이선스 기본 보존: {kept:?}");
        let q: Vec<String> = plan.quarantined()
            .map(|i| i.path.file_name().unwrap().to_string_lossy().into_owned())
            .collect();
        assert!(q.contains(&"pack".to_string()), "팩은 격리 대상: {q:?}");
    }

    #[test]
    fn plan_includes_license_and_local_when_asked() {
        let td = TmpHome::new("purge");
        let home = td.path();
        touch_dir(&home.join(".EZERagent/local"));
        touch_file(&home.join(".EZERagent").join(license_file_name()), "{}");
        let opts = ResetOptions { purge_license: true, purge_local: true };
        let plan = build_plan(&roots_at(home), &opts, 100);
        assert_eq!(plan.kept().count(), 0, "명시하면 보존 없음");
        assert_eq!(plan.quarantined().count(), 2);
    }

    /// ★격리 보관함을 격리하면 지난 초기화의 복구 지도가 사라져 되돌리기가 영구 불가가 된다.
    #[test]
    fn plan_never_quarantines_the_trash_root_itself() {
        let td = TmpHome::new("trash");
        let home = td.path();
        touch_dir(&home.join(".local/state/EZERagent-trash/factory-reset-1"));
        touch_dir(&home.join(".local/state/EZERagent"));
        let plan = build_plan(&roots_at(home), &ResetOptions::default(), 100);
        let trash = home.join(".local/state/EZERagent-trash");
        assert!(
            plan.quarantined().all(|i| i.path != trash),
            "격리 보관함이 격리 대상에 들어갔다"
        );
        assert!(plan.kept().any(|i| i.path == trash), "보관함은 Keep 으로 명시돼야 한다");
    }

    #[test]
    fn state_root_only_matches_our_own_dirs() {
        let td = TmpHome::new("others");
        let home = td.path();
        touch_dir(&home.join(".local/state/EZERagent"));
        touch_dir(&home.join(".local/state/someone-else"));
        let plan = build_plan(&roots_at(home), &ResetOptions::default(), 100);
        assert!(
            plan.items.iter().all(|i| !i.path.ends_with("someone-else")),
            "남의 상태 디렉터리를 건드렸다"
        );
    }

    /// 격리 → 되돌리기 왕복에서 내용이 그대로여야 한다.
    #[test]
    fn quarantine_then_undo_restores_contents() {
        let td = TmpHome::new("roundtrip");
        let home = td.path();
        touch_file(&home.join(".EZERagent/pack/soul.md"), "MY-SOUL");
        let roots = roots_at(home);
        let plan = build_plan(&roots, &ResetOptions::default(), 7);
        let rep = execute_quarantine(&plan);
        assert!(rep.failed.is_empty(), "격리 실패: {:?}", rep.failed);
        assert!(!home.join(".EZERagent/pack").exists(), "원위치가 비워져야 한다");
        assert!(rep.trash_dir.join("manifest.json").is_file(), "복구 지도 필요");

        let back = undo(&rep.trash_dir).unwrap();
        assert!(back.failed.is_empty(), "되돌리기 실패: {:?}", back.failed);
        assert_eq!(
            std::fs::read_to_string(home.join(".EZERagent/pack/soul.md")).unwrap(),
            "MY-SOUL",
            "내용이 그대로 돌아와야 한다"
        );
    }

    /// 되돌릴 자리에 새로 생긴 것이 있으면 덮지 않는다 — 초기화 뒤의 작업을 지우면 안 된다.
    #[test]
    fn undo_does_not_overwrite_whats_there_now() {
        let td = TmpHome::new("nooverwrite");
        let home = td.path();
        touch_file(&home.join(".EZERagent/pack/soul.md"), "OLD");
        let roots = roots_at(home);
        let plan = build_plan(&roots, &ResetOptions::default(), 7);
        let rep = execute_quarantine(&plan);
        touch_file(&home.join(".EZERagent/pack/soul.md"), "NEW-AFTER-RESET");

        let back = undo(&rep.trash_dir).unwrap();
        assert_eq!(
            std::fs::read_to_string(home.join(".EZERagent/pack/soul.md")).unwrap(),
            "NEW-AFTER-RESET",
            "초기화 뒤 새로 만든 것을 덮었다"
        );
        assert!(!back.failed.is_empty(), "건너뛴 사실이 보고돼야 한다");
    }

    #[test]
    fn confirm_phrase_normalizes_whitespace_only() {
        assert_eq!(normalize_confirm_phrase("  완전   초기화 "), CONFIRM_PHRASE);
        assert_ne!(normalize_confirm_phrase("완전초기화"), CONFIRM_PHRASE, "붙여 쓰면 다른 문구");
        assert_ne!(normalize_confirm_phrase("y"), CONFIRM_PHRASE);
    }

    #[test]
    fn plan_is_empty_on_a_machine_with_nothing_installed() {
        let td = TmpHome::new("empty");
        let plan = build_plan(&roots_at(td.path()), &ResetOptions::default(), 1);
        assert_eq!(plan.items.len(), 0);
    }
}
