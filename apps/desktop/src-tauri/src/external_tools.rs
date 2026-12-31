//! Native discovery and launch for external subtitle editors (Aegisub, Subtitle Edit)
//! and media players (mpv, PotPlayer, VLC, MPC-HC/BE, system default fallback).

use serde::{Deserialize, Serialize};
use std::env;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Debug, Clone, Default, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ExternalToolsConfig {
    pub aegisub_path: Option<String>,
    pub subtitle_edit_path: Option<String>,
    pub external_player_path: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ExternalToolStatus {
    pub id: String,
    pub name: String,
    pub installed: bool,
    pub executable: Option<String>,
    pub detected_label: String,
    pub source: String, // "configured" | "detected" | "system_default" | "missing"
    pub supports_seek: bool,
    pub download_url: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LaunchToolResult {
    pub ok: bool,
    pub tool_label: String,
    pub sought: bool,
    pub message: String,
}

fn non_empty_existing_file(raw: Option<&str>) -> Option<PathBuf> {
    let trimmed = raw?.trim().trim_matches('"');
    if trimmed.is_empty() {
        return None;
    }
    let p = PathBuf::from(trimmed);
    if p.is_file() {
        return Some(p);
    }
    find_in_path(trimmed)
}

fn find_in_path(binary_name: &str) -> Option<PathBuf> {
    let path_var = env::var_os("PATH")?;
    for dir in env::split_paths(&path_var) {
        let direct = dir.join(binary_name);
        if direct.is_file() {
            return Some(direct);
        }
        #[cfg(windows)]
        if !binary_name.to_ascii_lowercase().ends_with(".exe") {
            let with_exe = dir.join(format!("{}.exe", binary_name));
            if with_exe.is_file() {
                return Some(with_exe);
            }
        }
    }
    None
}

#[cfg(windows)]
fn first_existing(candidates: &[PathBuf]) -> Option<PathBuf> {
    candidates.iter().find(|p| p.is_file()).cloned()
}

#[cfg(windows)]
fn windows_common_roots() -> Vec<PathBuf> {
    let mut roots = Vec::new();
    for key in ["ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "USERPROFILE"] {
        if let Some(val) = env::var_os(key) {
            let p = PathBuf::from(val);
            if p.is_dir() {
                roots.push(p);
            }
        }
    }
    roots
}

fn detect_aegisub_exe(configured: Option<&str>) -> (Option<PathBuf>, &'static str) {
    if let Some(p) = non_empty_existing_file(configured) {
        return (Some(p), "configured");
    }
    for bin in ["aegisub", "aegisub64", "aegisub32"] {
        if let Some(p) = find_in_path(bin) {
            return (Some(p), "detected");
        }
    }
    #[cfg(windows)]
    {
        let mut cands = Vec::new();
        for root in windows_common_roots() {
            for rel in [
                "Aegisub\\aegisub.exe",
                "Aegisub\\aegisub64.exe",
                "Aegisub\\aegisub32.exe",
                "Aegisub\\Aegisub\\aegisub.exe",
                "Aegisub\\Aegisub\\aegisub64.exe",
                "Programs\\Aegisub\\aegisub.exe",
                "Programs\\Aegisub\\aegisub64.exe",
                "scoop\\apps\\aegisub\\current\\aegisub.exe",
                "scoop\\apps\\aegisub\\current\\aegisub64.exe",
                "Microsoft\\WinGet\\Links\\aegisub.exe",
            ] {
                cands.push(root.join(rel));
            }
        }
        cands.push(PathBuf::from("C:\\Aegisub\\aegisub.exe"));
        cands.push(PathBuf::from("C:\\Aegisub\\Aegisub\\aegisub.exe"));
        if let Some(found) = first_existing(&cands) {
            return (Some(found), "detected");
        }
    }
    #[cfg(target_os = "macos")]
    {
        let mac_app = PathBuf::from("/Applications/Aegisub.app/Contents/MacOS/aegisub");
        if mac_app.is_file() {
            return (Some(mac_app), "detected");
        }
    }
    (None, "missing")
}

fn detect_subtitle_edit_exe(configured: Option<&str>) -> (Option<PathBuf>, &'static str) {
    if let Some(p) = non_empty_existing_file(configured) {
        return (Some(p), "configured");
    }
    for bin in ["SubtitleEdit", "subtitleedit"] {
        if let Some(p) = find_in_path(bin) {
            return (Some(p), "detected");
        }
    }
    #[cfg(windows)]
    {
        let mut cands = Vec::new();
        for root in windows_common_roots() {
            for rel in [
                "Subtitle Edit\\SubtitleEdit.exe",
                "Programs\\Subtitle Edit\\SubtitleEdit.exe",
                "SubtitleEdit\\SubtitleEdit.exe",
                "scoop\\apps\\subtitleedit\\current\\SubtitleEdit.exe",
                "Microsoft\\WinGet\\Links\\SubtitleEdit.exe",
            ] {
                cands.push(root.join(rel));
            }
        }
        if let Some(found) = first_existing(&cands) {
            return (Some(found), "detected");
        }
    }
    (None, "missing")
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum PlayerFlavor {
    Mpv,
    PotPlayer,
    Vlc,
    Mpc,
    Generic,
}

fn classify_player(path: &Path) -> (PlayerFlavor, &'static str, bool) {
    let lower = path
        .file_name()
        .map(|s| s.to_string_lossy().to_ascii_lowercase())
        .unwrap_or_default();
    if lower.contains("mpv") {
        (PlayerFlavor::Mpv, "mpv", true)
    } else if lower.contains("potplayer") {
        (PlayerFlavor::PotPlayer, "PotPlayer", true)
    } else if lower.contains("vlc") {
        (PlayerFlavor::Vlc, "VLC", true)
    } else if lower.contains("mpc-hc") || lower.contains("mpc-be") {
        (PlayerFlavor::Mpc, "MPC", true)
    } else {
        (PlayerFlavor::Generic, "自定义播放器", false)
    }
}

fn detect_player_exe(configured: Option<&str>) -> (Option<PathBuf>, PlayerFlavor, &'static str, &'static str, bool) {
    if let Some(p) = non_empty_existing_file(configured) {
        let (flavor, label, seek) = classify_player(&p);
        return (Some(p), flavor, label, "configured", seek);
    }

    // 1. mpv
    if let Some(p) = find_in_path("mpv") {
        return (Some(p), PlayerFlavor::Mpv, "mpv", "detected", true);
    }
    #[cfg(windows)]
    {
        let mut mpv_cands = vec![
            PathBuf::from("C:\\mpv\\mpv.exe"),
            PathBuf::from("C:\\MPV Player\\mpv.exe"),
        ];
        for root in windows_common_roots() {
            for rel in [
                "mpv\\mpv.exe",
                "MPV Player\\mpv.exe",
                "mpv.net\\mpvnet.exe",
                "Programs\\mpv\\mpv.exe",
                "Programs\\MPV Player\\mpv.exe",
                "scoop\\apps\\mpv\\current\\mpv.exe",
                "Microsoft\\WinGet\\Links\\mpv.exe",
            ] {
                mpv_cands.push(root.join(rel));
            }
        }
        if let Some(p) = first_existing(&mpv_cands) {
            return (Some(p), PlayerFlavor::Mpv, "mpv", "detected", true);
        }

        // 2. PotPlayer
        let mut pot_cands = Vec::new();
        for root in windows_common_roots() {
            for rel in [
                "DAUM\\PotPlayer\\PotPlayerMini64.exe",
                "DAUM\\PotPlayer\\PotPlayer64.exe",
                "DAUM\\PotPlayer\\PotPlayerMini.exe",
                "DAUM\\PotPlayer\\PotPlayer.exe",
                "PotPlayer\\PotPlayerMini64.exe",
            ] {
                pot_cands.push(root.join(rel));
            }
        }
        if let Some(p) = first_existing(&pot_cands) {
            return (Some(p), PlayerFlavor::PotPlayer, "PotPlayer", "detected", true);
        }

        // 3. VLC
        let mut vlc_cands = Vec::new();
        for root in windows_common_roots() {
            vlc_cands.push(root.join("VideoLAN\\VLC\\vlc.exe"));
        }
        if let Some(p) = first_existing(&vlc_cands) {
            return (Some(p), PlayerFlavor::Vlc, "VLC", "detected", true);
        }

        // 4. MPC-HC / MPC-BE
        let mut mpc_cands = Vec::new();
        for root in windows_common_roots() {
            for rel in [
                "MPC-HC\\mpc-hc64.exe",
                "MPC-HC\\mpc-hc.exe",
                "MPC-BE x64\\mpc-be64.exe",
                "MPC-BE\\mpc-be.exe",
            ] {
                mpc_cands.push(root.join(rel));
            }
        }
        if let Some(p) = first_existing(&mpc_cands) {
            return (Some(p), PlayerFlavor::Mpc, "MPC", "detected", true);
        }
    }

    #[cfg(not(windows))]
    {
        if let Some(p) = find_in_path("vlc") {
            return (Some(p), PlayerFlavor::Vlc, "VLC", "detected", true);
        }
    }

    (None, PlayerFlavor::Generic, "系统默认播放器", "system_default", false)
}

pub fn detect_all(cfg: &ExternalToolsConfig) -> Vec<ExternalToolStatus> {
    let (aeg_exe, aeg_src) = detect_aegisub_exe(cfg.aegisub_path.as_deref());
    let (se_exe, se_src) = detect_subtitle_edit_exe(cfg.subtitle_edit_path.as_deref());
    let (pl_exe, _flavor, pl_label, pl_src, pl_seek) = detect_player_exe(cfg.external_player_path.as_deref());

    vec![
        ExternalToolStatus {
            id: "aegisub".to_string(),
            name: "Aegisub".to_string(),
            installed: aeg_exe.is_some(),
            executable: aeg_exe.map(|p| p.to_string_lossy().to_string()),
            detected_label: if aeg_src == "missing" {
                "未检测到".to_string()
            } else {
                "Aegisub".to_string()
            },
            source: aeg_src.to_string(),
            supports_seek: false,
            download_url: "https://github.com/TypesettingTools/Aegisub/releases".to_string(),
        },
        ExternalToolStatus {
            id: "subtitle_edit".to_string(),
            name: "Subtitle Edit".to_string(),
            installed: se_exe.is_some(),
            executable: se_exe.map(|p| p.to_string_lossy().to_string()),
            detected_label: if se_src == "missing" {
                "未检测到".to_string()
            } else {
                "Subtitle Edit".to_string()
            },
            source: se_src.to_string(),
            supports_seek: false,
            download_url: "https://github.com/SubtitleEdit/subtitleedit/releases".to_string(),
        },
        ExternalToolStatus {
            id: "player".to_string(),
            name: "外部视频播放器".to_string(),
            installed: true,
            executable: pl_exe.map(|p| p.to_string_lossy().to_string()),
            detected_label: pl_label.to_string(),
            source: pl_src.to_string(),
            supports_seek: pl_seek,
            download_url: "https://mpv.io/installation/".to_string(),
        },
    ]
}

fn format_hms_ms(seconds: f64) -> String {
    let total_ms = (seconds.max(0.0) * 1000.0).round() as u64;
    let ms = total_ms % 1000;
    let total_sec = total_ms / 1000;
    let s = total_sec % 60;
    let m = (total_sec / 60) % 60;
    let h = total_sec / 3600;
    format!("{:02}:{:02}:{:02}.{:03}", h, m, s, ms)
}

fn spawn_detached(cmd: &mut Command) -> Result<(), String> {
    cmd.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd.spawn().map(|_| ()).map_err(|e| format!("启动外部程序失败: {}", e))
}

fn open_with_system_default(path: &Path) -> Result<(), String> {
    #[cfg(windows)]
    {
        let mut cmd = Command::new("cmd");
        cmd.args(["/C", "start", ""])
            .arg(path);
        spawn_detached(&mut cmd)
    }
    #[cfg(target_os = "macos")]
    {
        let mut cmd = Command::new("open");
        cmd.arg(path);
        spawn_detached(&mut cmd)
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let mut cmd = Command::new("xdg-open");
        cmd.arg(path);
        spawn_detached(&mut cmd)
    }
}

pub fn launch_tool(
    tool: &str,
    file_path: &str,
    subtitle_path: Option<&str>,
    start_sec: f64,
    configured_path: Option<&str>,
) -> Result<LaunchToolResult, String> {
    let target = PathBuf::from(file_path.trim());
    if file_path.trim().is_empty() || !target.is_file() {
        return Err("目标文件不存在，请确认项目已生成对应视频或字幕文件".to_string());
    }
    let valid_sub = subtitle_path
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .filter(|p| p.is_file());

    match tool {
        "aegisub" => {
            let (exe_opt, _) = detect_aegisub_exe(configured_path);
            let Some(exe) = exe_opt else {
                return Err("未检测到 Aegisub，请在「设置 → 环境与更新 → 外部专业工具」中配置路径或下载安装".to_string());
            };
            let mut cmd = Command::new(&exe);
            cmd.arg(&target);
            spawn_detached(&mut cmd)?;
            Ok(LaunchToolResult {
                ok: true,
                tool_label: "Aegisub".to_string(),
                sought: false,
                message: format!(
                    "已在 Aegisub 中打开 {}",
                    target.file_name().unwrap_or_default().to_string_lossy()
                ),
            })
        }
        "subtitle_edit" => {
            let (exe_opt, _) = detect_subtitle_edit_exe(configured_path);
            let Some(exe) = exe_opt else {
                return Err("未检测到 Subtitle Edit，请在「设置 → 环境与更新 → 外部专业工具」中配置路径或下载安装".to_string());
            };
            let mut cmd = Command::new(&exe);
            cmd.arg(&target);
            spawn_detached(&mut cmd)?;
            Ok(LaunchToolResult {
                ok: true,
                tool_label: "Subtitle Edit".to_string(),
                sought: false,
                message: format!(
                    "已在 Subtitle Edit 中打开 {}",
                    target.file_name().unwrap_or_default().to_string_lossy()
                ),
            })
        }
        "player" => {
            let (exe_opt, flavor, label, _src, supports_seek) = detect_player_exe(configured_path);
            let want_seek = start_sec > 0.05;
            if let Some(exe) = exe_opt {
                let mut cmd = Command::new(&exe);
                match flavor {
                    PlayerFlavor::Mpv => {
                        cmd.arg("--force-window=yes");
                        if want_seek {
                            cmd.arg(format!("--start={:.3}", start_sec));
                        }
                        if let Some(sub) = &valid_sub {
                            cmd.arg(format!("--sub-file={}", sub.display()));
                        }
                        cmd.arg("--").arg(&target);
                    }
                    PlayerFlavor::PotPlayer => {
                        cmd.arg(&target);
                        if want_seek {
                            cmd.arg(format!("/seek={}", format_hms_ms(start_sec)));
                        }
                        if let Some(sub) = &valid_sub {
                            cmd.arg(format!("/sub={}", sub.display()));
                        }
                    }
                    PlayerFlavor::Vlc => {
                        if want_seek {
                            cmd.arg(format!("--start-time={:.2}", start_sec));
                        }
                        if let Some(sub) = &valid_sub {
                            cmd.arg(format!("--sub-file={}", sub.display()));
                        }
                        cmd.arg(&target);
                    }
                    PlayerFlavor::Mpc => {
                        cmd.arg(&target);
                        if want_seek {
                            let ms = (start_sec.max(0.0) * 1000.0).round() as u64;
                            cmd.arg("/start").arg(ms.to_string());
                        }
                        if let Some(sub) = &valid_sub {
                            cmd.arg("/sub").arg(sub);
                        }
                    }
                    PlayerFlavor::Generic => {
                        cmd.arg(&target);
                    }
                }
                spawn_detached(&mut cmd)?;
                return Ok(LaunchToolResult {
                    ok: true,
                    tool_label: label.to_string(),
                    sought: want_seek && supports_seek,
                    message: if want_seek && supports_seek {
                        format!("已通过 {} 跳转至 {} 播放", label, format_hms_ms(start_sec))
                    } else {
                        format!("已通过 {} 打开视频", label)
                    },
                });
            }

            open_with_system_default(&target)?;
            Ok(LaunchToolResult {
                ok: true,
                tool_label: "系统默认播放器".to_string(),
                sought: false,
                message: "已通过系统默认播放器打开视频（安装 mpv 或 PotPlayer 可支持点击时间码精准跳转）".to_string(),
            })
        }
        _ => Err(format!("不支持的外部工具类型: {}", tool)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn make_temp_file(name: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = env::temp_dir().join(format!("subflow_ext_tools_{}_{}", std::process::id(), nanos));
        fs::create_dir_all(&dir).expect("create temp dir");
        let file = dir.join(name);
        fs::write(&file, b"stub").expect("write stub file");
        file
    }

    #[test]
    fn classify_player_recognizes_known_players_and_fallback() {
        assert_eq!(classify_player(Path::new("C:\\mpv\\mpv.exe")), (PlayerFlavor::Mpv, "mpv", true));
        assert_eq!(
            classify_player(Path::new("/usr/bin/PotPlayerMini64.exe")),
            (PlayerFlavor::PotPlayer, "PotPlayer", true)
        );
        assert_eq!(classify_player(Path::new("vlc.exe")), (PlayerFlavor::Vlc, "VLC", true));
        assert_eq!(classify_player(Path::new("mpc-hc64.exe")), (PlayerFlavor::Mpc, "MPC", true));
        assert_eq!(classify_player(Path::new("mpc-be64.exe")), (PlayerFlavor::Mpc, "MPC", true));
        assert_eq!(
            classify_player(Path::new("custom_player.exe")),
            (PlayerFlavor::Generic, "自定义播放器", false)
        );
    }

    #[test]
    fn format_hms_ms_handles_zero_negative_and_hours() {
        assert_eq!(format_hms_ms(-5.0), "00:00:00.000");
        assert_eq!(format_hms_ms(0.0), "00:00:00.000");
        assert_eq!(format_hms_ms(65.432), "00:01:05.432");
        assert_eq!(format_hms_ms(3723.5), "01:02:03.500");
    }

    #[test]
    fn detect_all_honors_configured_paths_and_returns_three_entries() {
        let fake_aegisub = make_temp_file("aegisub.exe");
        let fake_player = make_temp_file("mpv.exe");

        let cfg = ExternalToolsConfig {
            aegisub_path: Some(fake_aegisub.to_string_lossy().to_string()),
            subtitle_edit_path: None,
            external_player_path: Some(fake_player.to_string_lossy().to_string()),
        };
        let statuses = detect_all(&cfg);
        assert_eq!(statuses.len(), 3);

        let aeg = statuses.iter().find(|s| s.id == "aegisub").unwrap();
        assert!(aeg.installed);
        assert_eq!(aeg.source, "configured");
        assert_eq!(aeg.executable.as_deref(), Some(fake_aegisub.to_string_lossy().as_ref()));

        let player = statuses.iter().find(|s| s.id == "player").unwrap();
        assert!(player.installed);
        assert_eq!(player.source, "configured");
        assert_eq!(player.detected_label, "mpv");
        assert!(player.supports_seek);

        let _ = fs::remove_dir_all(fake_aegisub.parent().unwrap());
        let _ = fs::remove_dir_all(fake_player.parent().unwrap());
    }

    #[test]
    fn launch_tool_rejects_missing_file_and_unknown_tool() {
        let missing = launch_tool("player", "", None, 0.0, None);
        assert!(missing.is_err());

        let nonexistent = launch_tool("aegisub", "nonexistent_subflow_file_12345.ass", None, 0.0, None);
        assert!(nonexistent.is_err());

        let dummy = make_temp_file("sample.mp4");
        let unknown = launch_tool("unknown_editor", &dummy.to_string_lossy(), None, 0.0, None);
        assert!(unknown.is_err());
        let _ = fs::remove_dir_all(dummy.parent().unwrap());
    }
}
