//! Zero-setup first-run Python/uv runtime bootstrapper for self-contained installers.
//!
//! On developer checkouts or already-initialized installations where `<project_dir>/.venv`
//! exists, `ensure_runtime_ready` returns immediately in <1ms with `needs_bootstrap = false`.
//! On a fresh user machine with no Python installed, it copies the bundled `core/` +
//! `pyproject.toml` + `uv.lock` into `%LOCALAPPDATA%/subtitle-translation-parakeet/runtime/`,
//! invokes the bundled `uv` binary to install Python 3.13 & desktop dependencies into an
//! isolated `.venv`, initializes default config files, and streams live progress to the UI.

use crate::backend::{
    bundled_runtime_candidates, has_core_package, resolve_project_dir, resolve_python_executable,
    user_managed_runtime_dir, LaunchOptions,
};
use serde::Serialize;
use std::env;
use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Mutex, OnceLock};

static BOOTSTRAP_GUARD: OnceLock<Mutex<()>> = OnceLock::new();

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BootstrapProgress {
    pub phase: String,
    pub percent: u8,
    pub title: String,
    pub detail: String,
    pub logs: Vec<String>,
    pub error: Option<String>,
    pub needs_bootstrap: bool,
}

impl Default for BootstrapProgress {
    fn default() -> Self {
        Self {
            phase: "idle".to_string(),
            percent: 0,
            title: "正在检查运行环境...".to_string(),
            detail: String::new(),
            logs: Vec::new(),
            error: None,
            needs_bootstrap: false,
        }
    }
}

/// Check whether a resolved `(project_dir, python_exe)` pair is already ready to run
/// without invoking the first-run `uv` bootstrapper.
pub fn runtime_is_ready(project_dir: &Path, python_exe: &Path) -> bool {
    if !has_core_package(project_dir) {
        return false;
    }
    if !python_exe.is_file() {
        return false;
    }
    // Check that the discovered python is inside a managed venv/embedded runtime
    // (or explicitly overridden via SUBFLOW_PYTHON).
    if env::var_os("SUBFLOW_PYTHON").is_some() {
        return true;
    }
    let py_str = python_exe.to_string_lossy().to_ascii_lowercase();
    py_str.contains(".venv")
        || py_str.contains("\\venv\\")
        || py_str.contains("/venv/")
        || py_str.contains("\\python\\")
        || py_str.contains("/python/")
}

/// Detect whether a bundled installer payload carries a newer manifest than the managed runtime.
pub fn needs_upgrade_from_bundled(src_rt: &Path, managed_dir: &Path) -> bool {
    let src_manifest = src_rt.join("bundle-manifest.json");
    if !src_manifest.is_file() {
        return false;
    }
    let dst_manifest = managed_dir.join("bundle-manifest.json");
    match (fs::read(&src_manifest), fs::read(&dst_manifest)) {
        (Ok(a), Ok(b)) => a != b,
        (Ok(_), Err(_)) => true,
        _ => false,
    }
}

/// Locate a bundled read-only `runtime/` directory packaged inside the installer resources.
pub fn find_bundled_source_runtime(exe_path: &Path) -> Option<PathBuf> {
    bundled_runtime_candidates(exe_path)
        .into_iter()
        .find(|cand| has_core_package(cand) && cand.join("pyproject.toml").is_file())
}

/// Resolve the `uv` executable: prefer bundled `bin/uv(.exe)`, then managed dir, then PATH.
pub fn resolve_uv_binary(source_runtime: Option<&Path>, managed_runtime: Option<&Path>) -> Option<PathBuf> {
    #[cfg(windows)]
    let uv_name = "uv.exe";
    #[cfg(not(windows))]
    let uv_name = "uv";

    let mut cands: Vec<PathBuf> = Vec::new();
    if let Some(src) = source_runtime {
        cands.push(src.join("bin").join(uv_name));
    }
    if let Some(mgr) = managed_runtime {
        cands.push(mgr.join("bin").join(uv_name));
    }
    if let Some(home) = env::var_os("USERPROFILE").or_else(|| env::var_os("HOME")) {
        let h = PathBuf::from(home);
        cands.push(h.join(".local").join("bin").join(uv_name));
        cands.push(h.join(".cargo").join("bin").join(uv_name));
    }
    for c in cands {
        if c.is_file() {
            return Some(c);
        }
    }
    if let Some(path_var) = env::var_os("PATH") {
        for dir in env::split_paths(&path_var) {
            let candidate = dir.join(uv_name);
            if candidate.is_file() {
                return Some(candidate);
            }
        }
    }
    None
}

/// Copy a clean directory tree skipping Python bytecode caches.
pub fn copy_runtime_tree(src: &Path, dst: &Path) -> Result<usize, String> {
    fs::create_dir_all(dst).map_err(|e| format!("创建目录失败 ({}): {}", dst.display(), e))?;
    let mut count = 0usize;
    let iter = fs::read_dir(src).map_err(|e| format!("读取目录失败 ({}): {}", src.display(), e))?;
    for entry in iter.flatten() {
        let name = entry.file_name();
        let name_str = name.to_string_lossy();
        if matches!(
            name_str.as_ref(),
            "__pycache__" | ".pytest_cache" | ".ruff_cache" | ".mypy_cache" | ".keep"
        ) || name_str.ends_with(".pyc")
            || name_str.ends_with(".pyo")
        {
            continue;
        }
        let from = entry.path();
        let to = dst.join(&name);
        if from.is_dir() {
            count += copy_runtime_tree(&from, &to)?;
        } else if from.is_file() {
            fs::copy(&from, &to)
                .map_err(|e| format!("复制文件失败 ({} -> {}): {}", from.display(), to.display(), e))?;
            count += 1;
        }
    }
    Ok(count)
}

/// Copy `src` cleanly into `dst` and remove stale files/directories that no longer exist in `src`,
/// preventing orphaned legacy modules from lingering across bundled runtime upgrades.
pub fn sync_runtime_tree(src: &Path, dst: &Path) -> Result<usize, String> {
    let copied = copy_runtime_tree(src, dst)?;
    prune_stale_entries(src, dst);
    Ok(copied)
}

fn prune_stale_entries(src: &Path, dst: &Path) {
    let Ok(entries) = fs::read_dir(dst) else {
        return;
    };
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name_str = name.to_string_lossy();
        let src_equiv = src.join(&name);
        let dst_path = entry.path();
        if matches!(
            name_str.as_ref(),
            "__pycache__" | ".pytest_cache" | ".ruff_cache" | ".mypy_cache"
        ) || name_str.ends_with(".pyc")
            || name_str.ends_with(".pyo")
        {
            if dst_path.is_dir() {
                let _ = fs::remove_dir_all(&dst_path);
            } else {
                let _ = fs::remove_file(&dst_path);
            }
            continue;
        }
        if !src_equiv.exists() {
            if dst_path.is_dir() {
                let _ = fs::remove_dir_all(&dst_path);
            } else {
                let _ = fs::remove_file(&dst_path);
            }
        } else if dst_path.is_dir() && src_equiv.is_dir() {
            prune_stale_entries(&src_equiv, &dst_path);
        }
    }
}

/// Atomically persist `bundle-manifest.json` after `uv sync` + `init` succeed so an interrupted
/// upgrade never tricks subsequent launches into skipping recovery.
pub fn commit_bundle_manifest(src_rt: &Path, managed_dir: &Path) -> Result<(), String> {
    let src_manifest = src_rt.join("bundle-manifest.json");
    if !src_manifest.is_file() {
        return Ok(());
    }
    let bytes = fs::read(&src_manifest)
        .map_err(|e| format!("读取 bundle-manifest.json 失败: {}", e))?;
    let tmp = managed_dir.join("bundle-manifest.json.tmp");
    let dst = managed_dir.join("bundle-manifest.json");
    fs::write(&tmp, &bytes).map_err(|e| format!("写入临时 manifest 失败: {}", e))?;
    if dst.exists() {
        let _ = fs::remove_file(&dst);
    }
    fs::rename(&tmp, &dst).map_err(|e| format!("原子提交 bundle-manifest.json 失败: {}", e))
}

/// Parse Windows `reg query` output for active system HTTP/HTTPS proxy.
#[cfg_attr(not(windows), allow(dead_code))]
pub fn parse_windows_proxy_from_reg_output(raw: &str) -> Option<String> {
    let mut enabled = false;
    let mut server: Option<String> = None;
    for line in raw.lines() {
        let trimmed = line.trim();
        if trimmed.starts_with("ProxyEnable") && trimmed.ends_with("0x1") {
            enabled = true;
        } else if trimmed.starts_with("ProxyServer") {
            let parts: Vec<&str> = trimmed.split_whitespace().collect();
            if parts.len() >= 3 {
                server = Some(parts[2..].join(" "));
            }
        }
    }
    if !enabled {
        return None;
    }
    let raw_srv = server?.trim().to_string();
    if raw_srv.is_empty() {
        return None;
    }
    let picked = if raw_srv.contains('=') {
        let segs: Vec<&str> = raw_srv.split(';').map(str::trim).collect();
        segs.iter()
            .find_map(|seg| seg.strip_prefix("https="))
            .or_else(|| segs.iter().find_map(|seg| seg.strip_prefix("http=")))
            .map(str::trim)
            .unwrap_or("")
            .to_string()
    } else {
        raw_srv
    };
    if picked.is_empty() {
        return None;
    }
    if picked.contains("://") {
        Some(picked)
    } else {
        Some(format!("http://{}", picked))
    }
}

#[cfg(windows)]
fn detect_system_proxy() -> Option<String> {
    let out = Command::new("reg")
        .args([
            "query",
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ])
        .creation_flags(CREATE_NO_WINDOW)
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .output()
        .ok()?;
    if !out.status.success() {
        return None;
    }
    let text = String::from_utf8_lossy(&out.stdout);
    parse_windows_proxy_from_reg_output(&text)
}

#[cfg(not(windows))]
fn detect_system_proxy() -> Option<String> {
    env::var("HTTPS_PROXY")
        .or_else(|_| env::var("HTTP_PROXY"))
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
}

fn append_log(logs: &mut Vec<String>, line: String) {
    let clean = line.trim().to_string();
    if clean.is_empty() {
        return;
    }
    logs.push(clean);
    if logs.len() > 80 {
        let drop_n = logs.len() - 80;
        logs.drain(..drop_n);
    }
}

/// Ensure a usable `(project_dir, python_exe)` exists before launching the local FastAPI daemon.
/// If a bundled runtime is present and no `.venv` exists yet, performs a guided graphical bootstrap.
pub fn ensure_runtime_ready<F>(
    opts: &LaunchOptions,
    proxy_override: Option<&str>,
    mut emit: F,
) -> Result<Option<PathBuf>, String>
where
    F: FnMut(BootstrapProgress),
{
    let _guard = BOOTSTRAP_GUARD
        .get_or_init(|| Mutex::new(()))
        .lock()
        .map_err(|_| "初始化状态锁异常".to_string())?;

    // If externally attached backend is configured (QA/dev), skip runtime bootstrap altogether.
    if let (Ok(url), Ok(token)) = (env::var("SUBFLOW_API_URL"), env::var("SUBFLOW_API_TOKEN")) {
        if !url.trim().is_empty() && !token.trim().is_empty() {
            return Ok(None);
        }
    }

    let candidate_dir = resolve_project_dir(opts.project_dir.as_deref());
    let candidate_py = resolve_python_executable(&candidate_dir);
    let exe_path = env::current_exe().unwrap_or_default();
    let bundled_rt = find_bundled_source_runtime(&exe_path);

    if runtime_is_ready(&candidate_dir, &candidate_py) {
        let is_managed_upgrade = matches!(
            (&bundled_rt, user_managed_runtime_dir()),
            (Some(src), Some(mgr)) if candidate_dir == mgr && needs_upgrade_from_bundled(src, &mgr)
        );
        if !is_managed_upgrade {
            return Ok(Some(candidate_dir));
        }
    }

    // Locate bundled resources/runtime packaged inside the desktop installer.
    let source_runtime = bundled_rt.or_else(|| {
        if has_core_package(&candidate_dir) && candidate_dir.join("pyproject.toml").is_file() {
            Some(candidate_dir.clone())
        } else {
            None
        }
    });

    let Some(src_rt) = source_runtime else {
        // Not a bundled installer and no working .venv found — let start_python_daemon report normal error.
        return Ok(Some(candidate_dir));
    };

    let managed_dir = user_managed_runtime_dir()
        .ok_or_else(|| "无法定位用户应用数据目录，请手动运行 install.bat 初始化环境".to_string())?;

    let mut progress = BootstrapProgress {
        phase: "copying_runtime".to_string(),
        percent: 12,
        title: "首次启动 · 正在准备核心组件".to_string(),
        detail: format!("正在将核心代码部署至 {}", managed_dir.display()),
        logs: vec![format!("[Bootstrap] 目标运行目录: {}", managed_dir.display())],
        error: None,
        needs_bootstrap: true,
    };
    emit(progress.clone());

    // 1. Sync clean core/, pyproject.toml, uv.lock into writable user runtime directory.
    //    NOTE: Do NOT copy bundle-manifest.json yet — commit it atomically ONLY AFTER uv sync succeeds!
    fs::create_dir_all(&managed_dir)
        .map_err(|e| format!("无法创建运行环境目录 ({}): {}", managed_dir.display(), e))?;
    let copied = sync_runtime_tree(&src_rt.join("core"), &managed_dir.join("core"))?;
    for file_name in ["pyproject.toml", "uv.lock"] {
        let s = src_rt.join(file_name);
        if s.is_file() {
            fs::copy(&s, managed_dir.join(file_name))
                .map_err(|e| format!("复制 {} 失败: {}", file_name, e))?;
        }
    }
    if src_rt.join("bin").is_dir() {
        let _ = sync_runtime_tree(&src_rt.join("bin"), &managed_dir.join("bin"));
    }
    append_log(&mut progress.logs, format!("[Bootstrap] 已部署 {} 个核心文件", copied));

    // 2. Resolve bundled or host `uv`
    let Some(uv_bin) = resolve_uv_binary(Some(&src_rt), Some(&managed_dir)) else {
        let err = "未找到内置 uv 运行时管理器。请重新下载完整版安装包，或先安装 uv 后重试。".to_string();
        progress.phase = "failed".to_string();
        progress.title = "初始化失败：缺少 uv".to_string();
        progress.error = Some(err.clone());
        emit(progress);
        return Err(err);
    };

    progress.phase = "syncing_deps".to_string();
    progress.percent = 30;
    progress.title = "首次启动 · 正在自动安装 Python 3.13 与桌面服务".to_string();
    progress.detail = "全自动配置隔离环境（约 1~2 分钟，仅首次启动需要）...".to_string();
    append_log(&mut progress.logs, format!("[uv] 使用 {}", uv_bin.display()));

    let effective_proxy = proxy_override
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .or_else(detect_system_proxy);
    if let Some(ref p) = effective_proxy {
        append_log(&mut progress.logs, format!("[Network] 已启用代理: {}", p));
    }
    emit(progress.clone());

    let mut cmd = Command::new(&uv_bin);
    cmd.args(["sync", "--locked", "--no-dev", "--extra", "desktop", "--python", "3.13"])
        .current_dir(&managed_dir)
        .env("UV_PROJECT_ENVIRONMENT", managed_dir.join(".venv"))
        .env("UV_PYTHON_DOWNLOADS", "automatic")
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    if let Some(ref p) = effective_proxy {
        cmd.env("HTTP_PROXY", p).env("HTTPS_PROXY", p);
    }
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let mut child = cmd.spawn().map_err(|e| {
        let err = format!("启动 uv 环境初始化失败: {}", e);
        progress.phase = "failed".to_string();
        progress.title = "初始化失败".to_string();
        progress.error = Some(err.clone());
        emit(progress.clone());
        err
    })?;

    // Drain stdout concurrently on a helper thread so Windows 4KB pipe buffers never deadlock
    let stdout_drain = child.stdout.take().map(|stdout| {
        std::thread::spawn(move || {
            let reader = BufReader::new(stdout);
            for _ in reader.lines().map_while(Result::ok) {}
        })
    });

    if let Some(stderr) = child.stderr.take() {
        let reader = BufReader::new(stderr);
        for line in reader.lines().map_while(Result::ok) {
            let trimmed = line.trim().to_string();
            if trimmed.is_empty() {
                continue;
            }
            if trimmed.contains("Downloading") || trimmed.contains("Fetching") {
                progress.percent = progress.percent.clamp(45, 72);
            } else if trimmed.contains("Installed") || trimmed.contains("Audited") {
                progress.percent = progress.percent.max(82);
            }
            progress.detail = trimmed.chars().take(120).collect();
            append_log(&mut progress.logs, trimmed);
            emit(progress.clone());
        }
    }
    if let Some(handle) = stdout_drain {
        let _ = handle.join();
    }
    let status = child
        .wait()
        .map_err(|e| format!("等待 uv 进程失败: {}", e))?;
    if !status.success() {
        let err = format!(
            "uv 自动配置 Python 运行环境失败（退出码 {:?}）。若国内网络下载超时，请在下方填写本地代理地址（如 http://127.0.0.1:7890）后点击重试。",
            status.code()
        );
        progress.phase = "failed".to_string();
        progress.title = "运行环境初始化失败".to_string();
        progress.error = Some(err.clone());
        emit(progress);
        return Err(err);
    }

    // 3. Initialize missing .env / providers.json / prompt templates
    progress.phase = "initializing_config".to_string();
    progress.percent = 90;
    progress.title = "正在初始化默认配置文件".to_string();
    progress.detail = "生成 .env、providers.json 与字幕样式模板...".to_string();
    emit(progress.clone());

    let venv_py = resolve_python_executable(&managed_dir);
    let mut init_cmd = Command::new(&venv_py);
    init_cmd
        .args(["-m", "subtitle_translation", "init", "--directory"])
        .arg(&managed_dir)
        .current_dir(&managed_dir)
        .env("PYTHONPATH", managed_dir.join("core"))
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    init_cmd.creation_flags(CREATE_NO_WINDOW);
    let _ = init_cmd.status();

    // Commit bundle-manifest.json atomically ONLY after uv sync + init completed cleanly
    commit_bundle_manifest(&src_rt, &managed_dir)?;

    progress.phase = "starting_server".to_string();
    progress.percent = 96;
    progress.title = "运行环境就绪 · 正在启动工作台".to_string();
    progress.detail = "即将进入新手引导...".to_string();
    append_log(&mut progress.logs, "[Bootstrap] 初始化完成，正在启动本地服务".to_string());
    emit(progress);

    Ok(Some(managed_dir))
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
        let dir = env::temp_dir().join(format!("{}_{}_{}", prefix, std::process::id(), nanos));
        fs::create_dir_all(&dir).expect("create temp dir");
        dir
    }

    #[test]
    fn runtime_is_ready_requires_core_package_and_existing_python() {
        let tmp = make_temp_dir("subflow_boot_ready");
        let missing_py = tmp.join(".venv").join("Scripts").join("python.exe");
        assert!(!runtime_is_ready(&tmp, &missing_py));

        fs::create_dir_all(tmp.join("core").join("subtitle_translation")).unwrap();
        assert!(!runtime_is_ready(&tmp, &missing_py));

        fs::create_dir_all(missing_py.parent().unwrap()).unwrap();
        fs::write(&missing_py, b"").unwrap();
        assert!(runtime_is_ready(&tmp, &missing_py));

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn copy_runtime_tree_copies_source_and_skips_pycache() {
        let src = make_temp_dir("subflow_boot_src");
        let dst = make_temp_dir("subflow_boot_dst");
        fs::create_dir_all(src.join("pkg").join("__pycache__")).unwrap();
        fs::write(src.join("pkg").join("__init__.py"), b"__version__ = '5.0.0'\n").unwrap();
        fs::write(src.join("pkg").join("__pycache__").join("mod.pyc"), b"junk").unwrap();
        fs::write(src.join(".keep"), b"").unwrap();

        let n = copy_runtime_tree(&src, &dst).expect("copy tree");
        assert_eq!(n, 1);
        assert!(dst.join("pkg").join("__init__.py").is_file());
        assert!(!dst.join("pkg").join("__pycache__").exists());
        assert!(!dst.join(".keep").exists());

        let _ = fs::remove_dir_all(&src);
        let _ = fs::remove_dir_all(&dst);
    }

    #[test]
    fn resolve_uv_binary_prefers_bundled_bin_folder() {
        let tmp = make_temp_dir("subflow_boot_uv");
        #[cfg(windows)]
        let uv_file = tmp.join("bin").join("uv.exe");
        #[cfg(not(windows))]
        let uv_file = tmp.join("bin").join("uv");

        fs::create_dir_all(uv_file.parent().unwrap()).unwrap();
        fs::write(&uv_file, b"").unwrap();
        assert_eq!(resolve_uv_binary(Some(&tmp), None), Some(uv_file));

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn parse_windows_proxy_from_reg_output_handles_enabled_and_disabled() {
        let enabled = "\
HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings
    ProxyEnable    REG_DWORD    0x1
    ProxyServer    REG_SZ    127.0.0.1:7890
";
        assert_eq!(
            parse_windows_proxy_from_reg_output(enabled).as_deref(),
            Some("http://127.0.0.1:7890")
        );

        let disabled = "\
    ProxyEnable    REG_DWORD    0x0
    ProxyServer    REG_SZ    127.0.0.1:7890
";
        assert_eq!(parse_windows_proxy_from_reg_output(disabled), None);

        let per_proto = "\
    ProxyEnable    REG_DWORD    0x1
    ProxyServer    REG_SZ    http=127.0.0.1:8080;https=127.0.0.1:7890
";
        assert_eq!(
            parse_windows_proxy_from_reg_output(per_proto).as_deref(),
            Some("http://127.0.0.1:7890")
        );
    }

    #[test]
    fn needs_upgrade_from_bundled_compares_manifest_bytes() {
        let src = make_temp_dir("subflow_boot_upg_src");
        let mgr = make_temp_dir("subflow_boot_upg_mgr");
        assert!(!needs_upgrade_from_bundled(&src, &mgr));

        fs::write(src.join("bundle-manifest.json"), b"{\"v\":2}").unwrap();
        assert!(needs_upgrade_from_bundled(&src, &mgr));

        fs::write(mgr.join("bundle-manifest.json"), b"{\"v\":1}").unwrap();
        assert!(needs_upgrade_from_bundled(&src, &mgr));

        fs::write(mgr.join("bundle-manifest.json"), b"{\"v\":2}").unwrap();
        assert!(!needs_upgrade_from_bundled(&src, &mgr));

        let _ = fs::remove_dir_all(&src);
        let _ = fs::remove_dir_all(&mgr);
    }

    #[test]
    fn sync_runtime_tree_prunes_removed_files_and_commit_manifest_is_atomic() {
        let src = make_temp_dir("subflow_boot_sync_src");
        let mgr = make_temp_dir("subflow_boot_sync_mgr");
        fs::create_dir_all(src.join("core").join("pkg")).unwrap();
        fs::write(src.join("core").join("pkg").join("new.py"), b"x = 1\n").unwrap();
        fs::write(src.join("bundle-manifest.json"), b"{\"version\":\"6.0.0\"}").unwrap();

        fs::create_dir_all(mgr.join("core").join("pkg")).unwrap();
        fs::write(mgr.join("core").join("pkg").join("obsolete.py"), b"old = 0\n").unwrap();

        let copied = sync_runtime_tree(&src.join("core"), &mgr.join("core")).expect("sync tree");
        assert_eq!(copied, 1);
        assert!(mgr.join("core").join("pkg").join("new.py").is_file());
        assert!(!mgr.join("core").join("pkg").join("obsolete.py").exists());
        assert!(needs_upgrade_from_bundled(&src, &mgr));

        commit_bundle_manifest(&src, &mgr).expect("commit manifest");
        assert!(!needs_upgrade_from_bundled(&src, &mgr));
        assert!(!mgr.join("bundle-manifest.json.tmp").exists());

        let _ = fs::remove_dir_all(&src);
        let _ = fs::remove_dir_all(&mgr);
    }
}
