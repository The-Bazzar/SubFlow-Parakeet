//! Native OS file manager reveal/open implementation.
//!
//! On Windows, avoids `explorer.exe /select,` CLI quoting bugs (which fail on
//! spaces, commas, brackets, or `\\?\` prefixes) by calling Win32 Shell APIs
//! (`SHOpenFolderAndSelectItems` for files, `ShellExecuteW` for folders).

use std::fs;
use std::path::{Path, PathBuf};

/// Normalize a user/backend path into a clean OS path suitable for Shell APIs.
/// Strips Windows `\\?\` verbatim prefixes (converting `\\?\UNC\` to `\\`)
/// and converts forward slashes to backslashes on Windows.
pub fn normalize_shell_path(raw: &str) -> Option<PathBuf> {
    let trimmed = raw.trim().trim_matches('"');
    if trimmed.is_empty() {
        return None;
    }
    let initial = PathBuf::from(trimmed);
    let resolved = fs::canonicalize(&initial).unwrap_or(initial);
    #[cfg(windows)]
    let text = {
        let mut s = resolved.to_string_lossy().to_string();
        if let Some(unc) = s.strip_prefix(r"\\?\UNC\") {
            s = format!(r"\\{}", unc);
        } else if let Some(stripped) = s.strip_prefix(r"\\?\") {
            s = stripped.to_string();
        }
        s.replace('/', "\\")
    };
    #[cfg(not(windows))]
    let text = resolved.to_string_lossy().to_string();

    Some(PathBuf::from(text))
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RevealTarget {
    SelectFile(PathBuf),
    OpenDir(PathBuf),
}

/// Resolve whether to highlight a file or open a directory (falling back to the
/// nearest existing parent directory if the requested path no longer exists).
pub fn resolve_reveal_target(raw: &str) -> Result<RevealTarget, String> {
    let path = normalize_shell_path(raw).ok_or_else(|| "路径为空".to_string())?;
    if path.is_file() {
        return Ok(RevealTarget::SelectFile(path));
    }
    if path.is_dir() {
        return Ok(RevealTarget::OpenDir(path));
    }
    let mut cursor: Option<&Path> = path.parent();
    while let Some(dir) = cursor {
        if dir.is_dir() {
            return Ok(RevealTarget::OpenDir(dir.to_path_buf()));
        }
        cursor = dir.parent();
    }
    Err(format!("目标路径不存在: {}", path.display()))
}

#[cfg(windows)]
mod win_shell {
    use super::RevealTarget;
    use std::ffi::c_void;
    use std::path::Path;
    use std::ptr;

    const COINIT_APARTMENTTHREADED: u32 = 0x2;
    const COINIT_DISABLE_OLE1DDE: u32 = 0x4;
    const S_OK: i32 = 0;
    const S_FALSE: i32 = 1;
    const SW_SHOWNORMAL: i32 = 1;

    #[link(name = "ole32")]
    extern "system" {
        fn CoInitializeEx(pv_reserved: *mut c_void, dw_co_init: u32) -> i32;
        fn CoUninitialize();
    }

    #[link(name = "shell32")]
    extern "system" {
        fn ILCreateFromPathW(psz_path: *const u16) -> *mut c_void;
        fn ILFree(pidl: *mut c_void);
        fn SHOpenFolderAndSelectItems(
            pidl_folder: *const c_void,
            cidl: u32,
            apidl: *const *const c_void,
            dw_flags: u32,
        ) -> i32;
        fn ShellExecuteW(
            hwnd: *mut c_void,
            lp_operation: *const u16,
            lp_file: *const u16,
            lp_parameters: *const u16,
            lp_directory: *const u16,
            n_show_cmd: i32,
        ) -> isize;
    }

    pub(crate) fn to_wide_null(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    #[cfg(test)]
    pub(crate) fn can_create_pidl(path: &Path) -> bool {
        let wide = to_wide_null(&path.to_string_lossy());
        let pidl = unsafe { ILCreateFromPathW(wide.as_ptr()) };
        if pidl.is_null() {
            return false;
        }
        unsafe {
            ILFree(pidl);
        }
        true
    }

    pub(crate) fn open_url_shell_execute(url: &str) -> Result<(), String> {
        let verb = to_wide_null("open");
        let target = to_wide_null(url);
        let rc = unsafe {
            ShellExecuteW(
                ptr::null_mut(),
                verb.as_ptr(),
                target.as_ptr(),
                ptr::null(),
                ptr::null(),
                SW_SHOWNORMAL,
            )
        };
        if rc > 32 {
            Ok(())
        } else {
            Err(format!("打开外部链接失败 (ShellExecuteW code {})", rc))
        }
    }

    fn open_folder_shell_execute(dir: &Path) -> Result<(), String> {
        let verb = to_wide_null("open");
        let target = to_wide_null(&dir.to_string_lossy());
        let rc = unsafe {
            ShellExecuteW(
                ptr::null_mut(),
                verb.as_ptr(),
                target.as_ptr(),
                ptr::null(),
                ptr::null(),
                SW_SHOWNORMAL,
            )
        };
        if rc > 32 {
            Ok(())
        } else {
            Err(format!("打开资源管理器失败 (ShellExecuteW code {}): {}", rc, dir.display()))
        }
    }

    pub fn reveal(target: RevealTarget) -> Result<(), String> {
        match target {
            RevealTarget::OpenDir(dir) => open_folder_shell_execute(&dir),
            RevealTarget::SelectFile(file) => {
                // Run COM STA Shell selection on a dedicated thread so Tauri's IPC/UI thread
                // COM apartment mode is never disturbed.
                std::thread::spawn(move || -> Result<(), String> {
                    let hr_init = unsafe {
                        CoInitializeEx(
                            ptr::null_mut(),
                            COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE,
                        )
                    };
                    let should_uninit = hr_init == S_OK || hr_init == S_FALSE;
                    let wide = to_wide_null(&file.to_string_lossy());
                    let pidl = unsafe { ILCreateFromPathW(wide.as_ptr()) };
                    let res = if !pidl.is_null() {
                        let hr = unsafe { SHOpenFolderAndSelectItems(pidl, 0, ptr::null(), 0) };
                        unsafe {
                            ILFree(pidl);
                        }
                        if hr >= 0 {
                            Ok(())
                        } else if let Some(parent) = file.parent() {
                            open_folder_shell_execute(parent)
                        } else {
                            Err(format!("定位文件失败 (HRESULT 0x{:08x})", hr as u32))
                        }
                    } else if let Some(parent) = file.parent() {
                        open_folder_shell_execute(parent)
                    } else {
                        Err(format!("无法为路径创建 Shell PIDL: {}", file.display()))
                    };
                    if should_uninit {
                        unsafe {
                            CoUninitialize();
                        }
                    }
                    res
                })
                .join()
                .map_err(|_| "打开资源管理器线程异常".to_string())?
            }
        }
    }
}

/// Strictly validate an external HTTP(S) URL so control characters, whitespace,
/// or non-HTTP schemes can never reach OS shell launchers.
pub fn validate_external_url(raw: &str) -> Result<&str, String> {
    let trimmed = raw.trim();
    let rest = trimmed
        .strip_prefix("https://")
        .or_else(|| trimmed.strip_prefix("http://"))
        .ok_or_else(|| "仅允许打开 http:// 或 https:// 外部链接".to_string())?;
    if rest.is_empty() || rest.starts_with('/') {
        return Err("外部链接缺少有效主机地址".to_string());
    }
    if trimmed.chars().any(|ch| ch.is_control() || ch.is_whitespace()) {
        return Err("外部链接包含非法控制字符或空白字符".to_string());
    }
    Ok(trimmed)
}

/// Open a validated HTTP(S) URL using native OS APIs without invoking a shell interpreter
/// (`ShellExecuteW` on Windows avoids `cmd /C start` metacharacter injection).
pub fn open_external_url(raw: &str) -> Result<(), String> {
    let safe_url = validate_external_url(raw)?;

    #[cfg(windows)]
    {
        win_shell::open_url_shell_execute(safe_url)
    }

    #[cfg(target_os = "macos")]
    {
        use std::process::Command;
        Command::new("open")
            .arg(safe_url)
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }

    #[cfg(all(unix, not(target_os = "macos")))]
    {
        use std::process::Command;
        Command::new("xdg-open")
            .arg(safe_url)
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
}

pub fn open_in_file_manager(raw: &str) -> Result<(), String> {
    if raw.trim().is_empty() {
        return Ok(());
    }
    let target = resolve_reveal_target(raw)?;

    #[cfg(windows)]
    {
        win_shell::reveal(target)
    }

    #[cfg(target_os = "macos")]
    {
        use std::process::Command;
        let mut cmd = Command::new("open");
        match target {
            RevealTarget::SelectFile(file) => {
                cmd.arg("-R").arg(&file);
            }
            RevealTarget::OpenDir(dir) => {
                cmd.arg(&dir);
            }
        }
        cmd.spawn().map(|_| ()).map_err(|e| e.to_string())
    }

    #[cfg(all(unix, not(target_os = "macos")))]
    {
        use std::process::Command;
        let folder = match target {
            RevealTarget::SelectFile(file) => file.parent().map(Path::to_path_buf).unwrap_or(file),
            RevealTarget::OpenDir(dir) => dir,
        };
        Command::new("xdg-open")
            .arg(folder)
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn make_temp_dir(prefix: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!("{}_{}_{}", prefix, std::process::id(), nanos));
        fs::create_dir_all(&dir).expect("create temp dir");
        dir
    }

    #[test]
    fn resolves_files_folders_and_handles_spaces_commas_and_cjk() {
        let root = make_temp_dir("subflow_shell_open");
        let sub = root.join("测试目录, 带空格 [Demo]");
        fs::create_dir_all(&sub).unwrap();
        let file = sub.join("视频 01, 字幕.export.bilingual.vtt");
        fs::write(&file, b"WEBVTT\n").unwrap();

        let dir_target = resolve_reveal_target(&sub.to_string_lossy()).expect("resolve dir");
        assert!(matches!(dir_target, RevealTarget::OpenDir(_)));

        // Forward-slash input must normalize cleanly
        let slash_file = file.to_string_lossy().replace('\\', "/");
        let file_target = resolve_reveal_target(&slash_file).expect("resolve file");
        match file_target {
            RevealTarget::SelectFile(p) => {
                let s = p.to_string_lossy();
                assert!(!s.starts_with(r"\\?\"));
                #[cfg(windows)]
                {
                    assert!(!s.contains('/'));
                    assert!(win_shell::can_create_pidl(&p));
                }
            }
            RevealTarget::OpenDir(_) => panic!("expected SelectFile"),
        }

        // Non-existent file falls back to existing parent directory
        let missing = sub.join("deleted_file.srt");
        let fallback = resolve_reveal_target(&missing.to_string_lossy()).expect("fallback dir");
        assert!(matches!(fallback, RevealTarget::OpenDir(_)));

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn validates_external_urls_strictly_against_injection_and_bad_schemes() {
        assert_eq!(
            validate_external_url("  https://github.com/user/repo?a=1&b=2#top  ").unwrap(),
            "https://github.com/user/repo?a=1&b=2#top"
        );
        assert!(validate_external_url("http://127.0.0.1:8080/docs").is_ok());
        assert!(validate_external_url("file:///C:/Windows/win.ini").is_err());
        assert!(validate_external_url("javascript:alert(1)").is_err());
        assert!(validate_external_url("https://example.com & calc.exe").is_err());
        assert!(validate_external_url("https://example.com\ncalc.exe").is_err());
        assert!(validate_external_url("https://").is_err());
    }
}
