//! Local FastAPI Python daemon launcher, readiness handshake, and clean teardown.

use rand::RngCore;
use serde::{Deserialize, Serialize};
use std::env;
use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::Duration;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BackendConfig {
    pub base_url: String,
    pub token: String,
    pub version: String,
    pub pid: u32,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct SavedWindowPrefs {
    pub window_width: Option<u32>,
    pub window_height: Option<u32>,
    pub window_x: Option<i32>,
    pub window_y: Option<i32>,
    pub window_maximized: Option<bool>,
    pub minimize_to_tray: Option<bool>,
    pub project_dir: Option<String>,
    pub theme: Option<String>,
}

pub struct BackendHandle {
    pub config: BackendConfig,
    child: Option<Child>,
}

#[derive(Debug, Clone, Default)]
pub struct LaunchOptions {
    pub project_dir: Option<PathBuf>,
    pub workspace_dir: Option<PathBuf>,
    pub show_info: bool,
}

pub fn read_saved_desktop_settings_file() -> Option<SavedWindowPrefs> {
    #[cfg(windows)]
    let base = env::var_os("LOCALAPPDATA").map(PathBuf::from)?;
    #[cfg(not(windows))]
    let base = env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|h| PathBuf::from(h).join(".config")))?;

    let root = base.join("subtitle-translation-parakeet");
    for sub in ["desktop", "qt-desktop"] {
        let path = root.join(sub).join("settings.json");
        if let Ok(raw) = fs::read_to_string(path) {
            if let Ok(parsed) = serde_json::from_str::<SavedWindowPrefs>(&raw) {
                return Some(parsed);
            }
        }
    }
    None
}

pub fn has_core_package(dir: &Path) -> bool {
    dir.join("core").join("subtitle_translation").is_dir()
}

pub fn has_local_python(dir: &Path) -> bool {
    let candidates = [
        dir.join(".venv").join("Scripts").join("python.exe"),
        dir.join(".venv").join("bin").join("python"),
        dir.join("venv").join("Scripts").join("python.exe"),
        dir.join("venv").join("bin").join("python"),
        dir.join("python").join("python.exe"),
        dir.join("python").join("bin").join("python3"),
    ];
    candidates.iter().any(|p| p.is_file())
}

/// Candidate directories for a bundled self-contained runtime packaged alongside the Tauri binary.
pub fn bundled_runtime_candidates(exe_path: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    if let Some(exe_dir) = exe_path.parent() {
        out.push(exe_dir.join("runtime"));
        out.push(exe_dir.join("resources").join("runtime"));
        if let Some(parent) = exe_dir.parent() {
            // macOS .app/Contents/MacOS/exe -> .app/Contents/Resources/runtime
            out.push(parent.join("Resources").join("runtime"));
            // Linux /usr/bin/exe -> /usr/lib/subflow-parakeet/runtime
            out.push(parent.join("lib").join("subflow-parakeet").join("runtime"));
        }
    }
    out
}

pub fn user_managed_runtime_dir() -> Option<PathBuf> {
    #[cfg(windows)]
    let base = env::var_os("LOCALAPPDATA").map(PathBuf::from)?;
    #[cfg(not(windows))]
    let base = env::var_os("XDG_DATA_HOME")
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|h| PathBuf::from(h).join(".local").join("share")))?;
    Some(base.join("subtitle-translation-parakeet").join("runtime"))
}

/// Resolve the project directory containing `core/subtitle_translation` and `.venv`.
pub fn resolve_project_dir(override_dir: Option<&Path>) -> PathBuf {
    if let Some(p) = override_dir {
        if p.is_dir() {
            return p.to_path_buf();
        }
    }
    if let Ok(env_dir) = env::var("SUBFLOW_PROJECT_DIR") {
        let p = PathBuf::from(env_dir.trim());
        if p.is_dir() {
            return p;
        }
    }
    if let Ok(env_dir) = env::var("SUBTITLE_TRANSLATION_PROJECT_DIR") {
        let p = PathBuf::from(env_dir.trim());
        if p.is_dir() {
            return p;
        }
    }

    // 1. Check self-contained portable bundled runtime that already includes a local Python
    if let Ok(exe) = env::current_exe() {
        for cand in bundled_runtime_candidates(&exe) {
            if has_core_package(&cand) && has_local_python(&cand) {
                return cand;
            }
        }
        // 2. Walk upwards from current executable (works for target/release/ in dev checkouts)
        let mut cur = exe.parent();
        for _ in 0..7 {
            if let Some(dir) = cur {
                if has_core_package(dir) {
                    return dir.to_path_buf();
                }
                cur = dir.parent();
            } else {
                break;
            }
        }
    }

    // 3. Walk upwards from current working directory
    if let Ok(cwd) = env::current_dir() {
        let mut cur: Option<&Path> = Some(cwd.as_path());
        for _ in 0..6 {
            if let Some(dir) = cur {
                if has_core_package(dir) {
                    return dir.to_path_buf();
                }
                cur = dir.parent();
            } else {
                break;
            }
        }
    }

    // 4. Prefer writable user-managed runtime under AppData / XDG data dir when initialized
    if let Some(managed) = user_managed_runtime_dir() {
        if has_core_package(&managed) {
            return managed;
        }
    }

    // 5. Fallback to read-only bundled runtime packaged alongside the installed binary
    //    (triggers first-run graphical bootstrap into user_managed_runtime_dir)
    if let Ok(exe) = env::current_exe() {
        for cand in bundled_runtime_candidates(&exe) {
            if has_core_package(&cand) {
                return cand;
            }
        }
    }

    // 6. Fallback to persisted desktop settings.json (supports standalone installed exe anywhere)
    if let Some(saved) = read_saved_desktop_settings_file() {
        if let Some(dir_str) = saved.project_dir {
            let p = PathBuf::from(dir_str.trim());
            if p.is_dir() {
                return p;
            }
        }
    }

    env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

pub fn resolve_python_executable(project_dir: &Path) -> PathBuf {
    if let Ok(py) = env::var("SUBFLOW_PYTHON") {
        let p = PathBuf::from(py.trim());
        if p.is_file() {
            return p;
        }
    }
    let mut candidates = vec![
        project_dir.join(".venv").join("Scripts").join("python.exe"),
        project_dir.join(".venv").join("bin").join("python"),
        project_dir.join("venv").join("Scripts").join("python.exe"),
        project_dir.join("venv").join("bin").join("python"),
        project_dir.join("python").join("python.exe"),
        project_dir.join("python").join("bin").join("python3"),
    ];
    if let Ok(exe) = env::current_exe() {
        for rt in bundled_runtime_candidates(&exe) {
            candidates.push(rt.join(".venv").join("Scripts").join("python.exe"));
            candidates.push(rt.join(".venv").join("bin").join("python"));
            candidates.push(rt.join("python").join("python.exe"));
            candidates.push(rt.join("python").join("bin").join("python3"));
        }
    }
    if let Some(managed) = user_managed_runtime_dir() {
        candidates.push(managed.join(".venv").join("Scripts").join("python.exe"));
        candidates.push(managed.join(".venv").join("bin").join("python"));
    }
    for c in candidates {
        if c.is_file() {
            return c;
        }
    }
    #[cfg(windows)]
    {
        PathBuf::from("python.exe")
    }
    #[cfg(not(windows))]
    {
        PathBuf::from("python3")
    }
}

fn generate_hex_token() -> String {
    let mut bytes = [0u8; 24];
    rand::thread_rng().fill_bytes(&mut bytes);
    let mut out = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        out.push_str(&format!("{:02x}", b));
    }
    out
}

#[derive(Deserialize)]
struct ReadyEnvelope {
    event: Option<String>,
    url: Option<String>,
    token: Option<String>,
    version: Option<String>,
    pid: Option<u32>,
}

pub fn start_python_daemon(opts: &LaunchOptions) -> Result<BackendHandle, String> {
    let project_dir = resolve_project_dir(opts.project_dir.as_deref());

    // Support attaching to an external pre-started backend during QA/dev
    if let (Ok(url), Ok(token)) = (env::var("SUBFLOW_API_URL"), env::var("SUBFLOW_API_TOKEN")) {
        if !url.trim().is_empty() && !token.trim().is_empty() {
            return Ok(BackendHandle {
                config: BackendConfig {
                    base_url: url.trim().trim_end_matches('/').to_string(),
                    token: token.trim().to_string(),
                    version: env!("CARGO_PKG_VERSION").to_string(),
                    pid: 0,
                },
                child: None,
            });
        }
    }

    let python_exe = resolve_python_executable(&project_dir);
    let token = generate_hex_token();
    let port = env::var("SUBFLOW_PORT").unwrap_or_else(|_| "0".to_string());
    let workspace = opts
        .workspace_dir
        .clone()
        .or_else(|| env::var("SUBFLOW_WORKSPACE").ok().filter(|s| !s.trim().is_empty()).map(PathBuf::from));

    let mut cmd = Command::new(&python_exe);
    cmd.arg("-m")
        .arg("subtitle_translation.gui.server")
        .arg("--host")
        .arg("127.0.0.1")
        .arg("--port")
        .arg(&port)
        .arg("--token")
        .arg(&token)
        .arg("--project-dir")
        .arg(&project_dir)
        .arg("--parent-pid")
        .arg(std::process::id().to_string());

    if let Some(ws) = workspace {
        cmd.arg("--workspace").arg(ws);
    }

    let core_dir = project_dir.join("core");
    if core_dir.is_dir() {
        let mut py_path = core_dir.to_string_lossy().to_string();
        if let Ok(existing) = env::var("PYTHONPATH") {
            if !existing.trim().is_empty() {
                #[cfg(windows)]
                let sep = ';';
                #[cfg(not(windows))]
                let sep = ':';
                py_path.push(sep);
                py_path.push_str(&existing);
            }
        }
        cmd.env("PYTHONPATH", py_path);
    }

    cmd.current_dir(&project_dir)
        .env("PYTHONUTF8", "1")
        .env("SUBTITLE_TRANSLATION_PROJECT_DIR", &project_dir)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let mut child = cmd.spawn().map_err(|e| {
        format!(
            "无法启动本地 Python 后端 ({}): {}\n请确认项目目录 {} 下已完成 .venv 安装。",
            python_exe.display(),
            e,
            project_dir.display()
        )
    })?;

    let child_pid = child.id();
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "无法读取 Python 后端标准输出管道".to_string())?;
    let stderr = child.stderr.take();

    let (tx, rx) = mpsc::channel::<Result<BackendConfig, String>>();
    let fallback_token = token.clone();

    // Drain stderr in background so buffer never deadlocks
    let stderr_tail = std::sync::Arc::new(std::sync::Mutex::new(String::new()));
    let stderr_capture = stderr_tail.clone();
    if let Some(err_pipe) = stderr {
        thread::spawn(move || {
            let reader = BufReader::new(err_pipe);
            for line in reader.lines().map_while(Result::ok) {
                if let Ok(mut buf) = stderr_capture.lock() {
                    buf.push_str(&line);
                    buf.push('\n');
                    if buf.len() > 4000 {
                        let mut cut = buf.len().saturating_sub(3000);
                        while cut < buf.len() && !buf.is_char_boundary(cut) {
                            cut += 1;
                        }
                        buf.drain(..cut);
                    }
                }
            }
        });
    }

    thread::spawn(move || {
        let reader = BufReader::new(stdout);
        let mut ready_sent = false;
        for line in reader.lines().map_while(Result::ok) {
            if ready_sent {
                // Keep draining stdout so the child Python process never hits BrokenPipeError.
                continue;
            }
            let trimmed = line.trim();
            if !trimmed.starts_with('{') {
                continue;
            }
            if let Ok(env_msg) = serde_json::from_str::<ReadyEnvelope>(trimmed) {
                if env_msg.event.as_deref() == Some("ready") {
                    if let Some(url) = env_msg.url {
                        ready_sent = true;
                        let _ = tx.send(Ok(BackendConfig {
                            base_url: url,
                            token: env_msg.token.unwrap_or_else(|| fallback_token.clone()),
                            version: env_msg
                                .version
                                .unwrap_or_else(|| env!("CARGO_PKG_VERSION").to_string()),
                            pid: env_msg.pid.unwrap_or(child_pid),
                        }));
                    }
                }
            }
        }
        if !ready_sent {
            let _ = tx.send(Err("Python 后端在就绪前意外退出".to_string()));
        }
    });

    match rx.recv_timeout(Duration::from_secs(20)) {
        Ok(Ok(config)) => Ok(BackendHandle {
            config,
            child: Some(child),
        }),
        Ok(Err(msg)) => {
            let _ = child.kill();
            let err_log = stderr_tail.lock().map(|s| s.clone()).unwrap_or_default();
            Err(format!("{}\n{}", msg, err_log.trim()))
        }
        Err(_) => {
            let _ = child.kill();
            let err_log = stderr_tail.lock().map(|s| s.clone()).unwrap_or_default();
            Err(format!("Python 后端启动超时 (20s)。\n{}", err_log.trim()))
        }
    }
}

impl BackendHandle {
    pub fn persist_window_bounds(&self, width: u32, height: u32, x: i32, y: i32, maximized: bool) {
        let url = format!("{}/api/settings", self.config.base_url);
        let payload = serde_json::json!({
            "patch": {
                "window_width": width.max(960),
                "window_height": height.max(620),
                "window_x": x,
                "window_y": y,
                "window_maximized": maximized
            }
        });
        let agent = ureq::AgentBuilder::new()
            .timeout_connect(Duration::from_millis(200))
            .timeout(Duration::from_millis(400))
            .build();
        let _ = agent
            .put(&url)
            .set("X-SubFlow-Token", &self.config.token)
            .set("Content-Type", "application/json")
            .send_string(&payload.to_string());
    }

    pub fn stop(&mut self) {
        let Some(mut child) = self.child.take() else {
            return;
        };

        // Graceful shutdown request first (drops open WebSockets & exits uvicorn within ~60ms)
        let url = format!("{}/api/lifecycle/shutdown", self.config.base_url);
        let agent = ureq::AgentBuilder::new()
            .timeout_connect(Duration::from_millis(200))
            .timeout(Duration::from_millis(400))
            .build();
        let _ = agent
            .post(&url)
            .set("X-SubFlow-Token", &self.config.token)
            .call();

        // Allow up to 1.5s for JobManager.shutdown() to terminate child processes and persist jobs.json
        // cleanly (the window is already hidden so this adds zero perceptible UI close delay).
        for _ in 0..75 {
            if let Ok(Some(_)) = child.try_wait() {
                return;
            }
            thread::sleep(Duration::from_millis(20));
        }

        // Force-terminate process tree so zero orphan workers remain
        #[cfg(windows)]
        {
            let _ = Command::new("taskkill")
                .args(["/PID", &child.id().to_string(), "/T", "/F"])
                .creation_flags(CREATE_NO_WINDOW)
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

impl Drop for BackendHandle {
    fn drop(&mut self) {
        self.stop();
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
        let dir = env::temp_dir().join(format!("{}_{}_{}", prefix, std::process::id(), nanos));
        fs::create_dir_all(&dir).expect("create temp dir");
        dir
    }

    #[test]
    fn generate_hex_token_has_expected_length_and_entropy() {
        let a = generate_hex_token();
        let b = generate_hex_token();
        assert_eq!(a.len(), 48);
        assert!(a.chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()));
        assert_ne!(a, b);
    }

    #[test]
    fn has_core_package_and_override_project_dir() {
        let tmp = make_temp_dir("subflow_backend_proj");
        assert!(!has_core_package(&tmp));
        fs::create_dir_all(tmp.join("core").join("subtitle_translation")).unwrap();
        assert!(has_core_package(&tmp));

        let resolved = resolve_project_dir(Some(&tmp));
        assert_eq!(resolved, tmp);

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn resolve_python_executable_prefers_project_venv() {
        let tmp = make_temp_dir("subflow_backend_venv");
        #[cfg(windows)]
        let py_path = tmp.join(".venv").join("Scripts").join("python.exe");
        #[cfg(not(windows))]
        let py_path = tmp.join(".venv").join("bin").join("python");

        fs::create_dir_all(py_path.parent().unwrap()).unwrap();
        fs::write(&py_path, b"").unwrap();

        // Only assert venv resolution when SUBFLOW_PYTHON is not overriding it
        if env::var_os("SUBFLOW_PYTHON").is_none() {
            assert_eq!(resolve_python_executable(&tmp), py_path);
        }

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn saved_window_prefs_deserializes_partial_json() {
        let parsed: SavedWindowPrefs = serde_json::from_str(
            r#"{"window_width": 1440, "window_maximized": true, "theme": "dark"}"#,
        )
        .expect("parse partial prefs");
        assert_eq!(parsed.window_width, Some(1440));
        assert_eq!(parsed.window_height, None);
        assert_eq!(parsed.window_maximized, Some(true));
        assert_eq!(parsed.theme.as_deref(), Some("dark"));
    }

    #[test]
    fn bundled_runtime_candidates_cover_windows_macos_and_linux_layouts() {
        let exe = PathBuf::from("/opt/subflow/bin/subflow-parakeet");
        let cands = bundled_runtime_candidates(&exe);
        assert!(cands.iter().any(|p| p.ends_with("bin/runtime") || p.ends_with("bin\\runtime")));
        assert!(cands.iter().any(|p| p.ends_with("Resources/runtime") || p.ends_with("Resources\\runtime")));
        assert!(cands.iter().any(|p| p.ends_with("subflow-parakeet/runtime") || p.ends_with("subflow-parakeet\\runtime")));
    }

    #[test]
    fn resolve_python_executable_supports_bundled_embedded_python_dir() {
        let tmp = make_temp_dir("subflow_bundled_py");
        #[cfg(windows)]
        let embedded = tmp.join("python").join("python.exe");
        #[cfg(not(windows))]
        let embedded = tmp.join("python").join("bin").join("python3");

        fs::create_dir_all(embedded.parent().unwrap()).unwrap();
        fs::write(&embedded, b"").unwrap();

        if env::var_os("SUBFLOW_PYTHON").is_none() {
            assert_eq!(resolve_python_executable(&tmp), embedded);
        }
        let _ = fs::remove_dir_all(&tmp);
    }
}
