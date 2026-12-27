//! SubFlow Parakeet v4 — Tauri 2 native shell (WebView2 + System Tray + FastAPI sidecar).

mod backend;
mod external_tools;

use backend::{BackendConfig, BackendHandle, LaunchOptions, SavedWindowPrefs};
use external_tools::{ExternalToolStatus, ExternalToolsConfig, LaunchToolResult};
use std::env;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::window::{Color, ProgressBarState, ProgressBarStatus};
use tauri::{AppHandle, Emitter, Manager, PhysicalPosition, PhysicalSize, RunEvent, State, WebviewWindow, WindowEvent};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[cfg(windows)]
fn attach_parent_console_for_cli() {
    const STD_OUTPUT_HANDLE: u32 = (-11i32) as u32;
    const FILE_TYPE_UNKNOWN: u32 = 0;
    const ATTACH_PARENT_PROCESS: u32 = 0xFFFF_FFFF;
    extern "system" {
        fn GetStdHandle(nStdHandle: u32) -> isize;
        fn GetFileType(hFile: isize) -> u32;
        fn AttachConsole(dwProcessId: u32) -> i32;
    }
    unsafe {
        let h = GetStdHandle(STD_OUTPUT_HANDLE);
        // Only attach parent console when stdout is NOT already redirected to a pipe/file.
        if h == 0 || h == -1 || GetFileType(h) == FILE_TYPE_UNKNOWN {
            let _ = AttachConsole(ATTACH_PARENT_PROCESS);
        }
    }
}

enum BackendSlot {
    Starting,
    Ready(BackendHandle),
    Failed(String),
    Stopped,
}

struct AppState {
    backend: Arc<(Mutex<BackendSlot>, Condvar)>,
    minimize_to_tray: AtomicBool,
    is_quitting: AtomicBool,
}

impl AppState {
    fn take_backend_for_shutdown(&self) -> Option<BackendHandle> {
        let (lock, cvar) = &*self.backend;
        let prev = lock
            .lock()
            .ok()
            .map(|mut guard| std::mem::replace(&mut *guard, BackendSlot::Stopped));
        cvar.notify_all();
        match prev {
            Some(BackendSlot::Ready(handle)) => Some(handle),
            _ => None,
        }
    }
}

fn parse_launch_options_from(args: &[String]) -> LaunchOptions {
    let mut opts = LaunchOptions::default();
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--project-dir" => {
                if let Some(val) = args.get(i + 1) {
                    opts.project_dir = Some(PathBuf::from(val));
                    i += 1;
                }
            }
            "--workspace" => {
                if let Some(val) = args.get(i + 1) {
                    opts.workspace_dir = Some(PathBuf::from(val));
                    i += 1;
                }
            }
            "--info" | "--version" | "-V" => {
                opts.show_info = true;
            }
            _ => {}
        }
        i += 1;
    }
    opts
}

fn parse_launch_options() -> LaunchOptions {
    let args: Vec<String> = env::args().skip(1).collect();
    parse_launch_options_from(&args)
}

#[tauri::command]
async fn get_backend_config(state: State<'_, AppState>) -> Result<BackendConfig, String> {
    let slot = state.backend.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let (lock, cvar) = &*slot;
        let mut guard = lock.lock().map_err(|_| "后端状态锁异常".to_string())?;
        loop {
            match &*guard {
                BackendSlot::Starting => {
                    guard = cvar.wait(guard).map_err(|_| "等待后端状态异常".to_string())?;
                }
                BackendSlot::Ready(h) => return Ok(h.config.clone()),
                BackendSlot::Failed(msg) => return Err(msg.clone()),
                BackendSlot::Stopped => return Err("本地 Python 后端已关闭".to_string()),
            }
        }
    })
    .await
    .map_err(|e| format!("读取本地后端配置失败: {}", e))?
}

#[tauri::command]
fn open_in_explorer(path: String) -> Result<(), String> {
    if path.trim().is_empty() {
        return Ok(());
    }
    let target = PathBuf::from(path.trim());
    #[cfg(windows)]
    {
        let mut cmd = Command::new("explorer.exe");
        if target.is_file() {
            cmd.arg(format!("/select,{}", target.display()));
        } else if target.is_dir() {
            cmd.arg(&target);
        } else if let Some(parent) = target.parent() {
            cmd.arg(parent);
        } else {
            return Ok(());
        }
        cmd.spawn().map_err(|e| e.to_string())?;
    }
    #[cfg(target_os = "macos")]
    {
        let mut cmd = Command::new("open");
        if target.is_file() {
            cmd.arg("-R").arg(&target);
        } else {
            cmd.arg(&target);
        }
        cmd.spawn().map_err(|e| e.to_string())?;
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let folder = if target.is_dir() {
            target.as_path()
        } else {
            target.parent().unwrap_or(target.as_path())
        };
        Command::new("xdg-open")
            .arg(folder)
            .spawn()
            .map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[tauri::command]
fn open_external(url: String) -> Result<(), String> {
    let trimmed = url.trim();
    if !(trimmed.starts_with("http://") || trimmed.starts_with("https://")) {
        return Err("仅允许打开 http:// 或 https:// 外部链接".to_string());
    }
    #[cfg(windows)]
    {
        Command::new("cmd")
            .args(["/C", "start", "", trimmed])
            .creation_flags(CREATE_NO_WINDOW)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| e.to_string())?;
    }
    #[cfg(target_os = "macos")]
    {
        Command::new("open").arg(trimmed).spawn().map_err(|e| e.to_string())?;
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        Command::new("xdg-open").arg(trimmed).spawn().map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[tauri::command]
fn detect_external_tools(config: ExternalToolsConfig) -> Vec<ExternalToolStatus> {
    external_tools::detect_all(&config)
}

#[tauri::command]
fn launch_external_tool(
    tool: String,
    file_path: String,
    subtitle_path: Option<String>,
    start_sec: Option<f64>,
    configured_path: Option<String>,
) -> Result<LaunchToolResult, String> {
    external_tools::launch_tool(
        &tool,
        &file_path,
        subtitle_path.as_deref(),
        start_sec.unwrap_or(0.0),
        configured_path.as_deref(),
    )
}

#[tauri::command]
fn set_zoom_factor(webview: WebviewWindow, factor: f64) -> Result<(), String> {
    let clamped = factor.clamp(0.75, 1.5);
    webview.set_zoom(clamped).map_err(|e| e.to_string())
}

#[tauri::command]
fn set_minimize_to_tray(state: State<'_, AppState>, enabled: bool) {
    state.minimize_to_tray.store(enabled, Ordering::Relaxed);
}

#[tauri::command]
fn set_taskbar_progress(window: WebviewWindow, state: String, value: Option<f64>) -> Result<(), String> {
    let pb = match state.as_str() {
        "none" => ProgressBarState {
            status: Some(ProgressBarStatus::None),
            progress: None,
        },
        "indeterminate" => ProgressBarState {
            status: Some(ProgressBarStatus::Indeterminate),
            progress: None,
        },
        "error" => ProgressBarState {
            status: Some(ProgressBarStatus::Error),
            progress: Some((value.unwrap_or(1.0).clamp(0.05, 1.0) * 100.0).round() as u64),
        },
        _ => ProgressBarState {
            status: Some(ProgressBarStatus::Normal),
            progress: Some((value.unwrap_or(0.0).clamp(0.0, 1.0) * 100.0).round() as u64),
        },
    };
    window.set_progress_bar(pb).map_err(|e| e.to_string())
}

struct WindowBoundsSnapshot {
    width: u32,
    height: u32,
    x: i32,
    y: i32,
    maximized: bool,
}

fn capture_main_window_bounds(app: &AppHandle) -> Option<WindowBoundsSnapshot> {
    if env::var("SUBFLOW_HEADLESS_QA").as_deref() == Ok("1") {
        return None;
    }
    let win = app.get_webview_window("main")?;
    // Never overwrite saved bounds when the window is minimized or hidden in the system tray
    if win.is_minimized().unwrap_or(false) || !win.is_visible().unwrap_or(true) {
        return None;
    }
    let maximized = win.is_maximized().unwrap_or(false);
    let scale = win.scale_factor().unwrap_or(1.0).max(0.5);
    let sz = win.inner_size().ok()?;
    let pt = win.outer_position().ok()?;
    if sz.width < 200 || sz.height < 200 || pt.x <= -30000 || pt.y <= -30000 {
        return None;
    }
    Some(WindowBoundsSnapshot {
        width: ((sz.width as f64) / scale).round() as u32,
        height: ((sz.height as f64) / scale).round() as u32,
        x: pt.x,
        y: pt.y,
        maximized,
    })
}

/// Immediately hide the window so UI disappears in <10ms, then hide tray, persist bounds,
/// and tear down the Python FastAPI daemon off the UI thread before exiting cleanly.
fn begin_fast_shutdown(app: AppHandle) {
    let state = app.state::<AppState>();
    if state.is_quitting.swap(true, Ordering::SeqCst) {
        return;
    }

    let bounds = capture_main_window_bounds(&app);

    if let Some(win) = app.get_webview_window("main") {
        let _ = win.hide();
    }

    let handle = state.take_backend_for_shutdown();
    std::thread::spawn(move || {
        // Hide tray from background thread (never call remove_tray_by_id synchronously on UI thread)
        if let Some(tray) = app.tray_by_id("main-tray") {
            let _ = tray.set_visible(false);
        }
        if let Some(mut h) = handle {
            if let Some(b) = bounds {
                h.persist_window_bounds(b.width, b.height, b.x, b.y, b.maximized);
            }
            h.stop();
        }
        app.exit(0);
    });
}

#[tauri::command]
fn force_quit(app: AppHandle) {
    begin_fast_shutdown(app);
}

fn save_main_window_bounds(app: &AppHandle, state: &AppState) {
    if let Some(b) = capture_main_window_bounds(app) {
        let (lock, _) = &*state.backend;
        if let Ok(guard) = lock.lock() {
            if let BackendSlot::Ready(handle) = &*guard {
                handle.persist_window_bounds(b.width, b.height, b.x, b.y, b.maximized);
            }
        }
    }
}

fn restore_saved_window_geometry(window: &WebviewWindow, prefs: &SavedWindowPrefs, state: &AppState) {
    if let Some(tray_pref) = prefs.minimize_to_tray {
        state.minimize_to_tray.store(tray_pref, Ordering::Relaxed);
    }

    // Match native WebView2 background color to saved theme so dark mode opens with zero white flash
    if prefs.theme.as_deref() == Some("dark") {
        let _ = window.set_background_color(Some(Color(17, 20, 25, 255)));
    } else {
        let _ = window.set_background_color(Some(Color(250, 251, 253, 255)));
    }

    let scale = window.scale_factor().unwrap_or(1.0).max(0.5);
    let w = prefs.window_width.unwrap_or(1380).max(960);
    let h = prefs.window_height.unwrap_or(880).max(620);
    let phys_w = ((w as f64) * scale).round() as u32;
    let phys_h = ((h as f64) * scale).round() as u32;
    let _ = window.set_size(PhysicalSize::new(phys_w, phys_h));

    if let (Some(x), Some(y)) = (prefs.window_x, prefs.window_y) {
        let monitors: Vec<(i32, i32, i32, i32)> = window
            .available_monitors()
            .unwrap_or_default()
            .into_iter()
            .map(|m| {
                let p = m.position();
                let s = m.size();
                (p.x, p.y, s.width as i32, s.height as i32)
            })
            .collect();

        let win_w = phys_w as i32;
        let win_h = phys_h as i32;
        let win_area = (win_w as i64).max(1) * (win_h as i64).max(1);

        let mut best_mon: Option<(i32, i32, i32, i32)> = None;
        let mut best_area: i64 = 0;
        for mon in &monitors {
            let (mx, my, mw, mh) = *mon;
            let ix = ((x + win_w).min(mx + mw) - x.max(mx)).max(0) as i64;
            let iy = ((y + win_h).min(my + mh) - y.max(my)).max(0) as i64;
            let area = ix * iy;
            if area > best_area {
                best_area = area;
                best_mon = Some(*mon);
            }
        }

        if let Some((mx, my, mw, mh)) = best_mon {
            if best_area * 5 >= win_area {
                let max_x = (mx + mw - 120).max(mx);
                let max_y = (my + mh - 80).max(my);
                let clamped_x = x.clamp(mx - (win_w / 2), max_x);
                let clamped_y = y.clamp(my, max_y);
                let _ = window.set_position(PhysicalPosition::new(clamped_x, clamped_y));
            } else {
                let _ = window.center();
            }
        } else if monitors.is_empty() && x > -4096 && y > -2160 && x < 7680 && y < 4320 {
            let _ = window.set_position(PhysicalPosition::new(x, y));
        } else {
            let _ = window.center();
        }
    } else {
        let _ = window.center();
    }

    if prefs.window_maximized.unwrap_or(false) && env::var("SUBFLOW_HEADLESS_QA").as_deref() != Ok("1") {
        let _ = window.maximize();
    }
}

fn setup_tray(app: &AppHandle) -> tauri::Result<()> {
    let show_item = MenuItem::with_id(app, "show", "显示主窗口", true, None::<&str>)?;
    let sep = PredefinedMenuItem::separator(app)?;
    let quit_item = MenuItem::with_id(app, "quit", "退出烤肉工作台", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show_item, &sep, &quit_item])?;

    let mut builder = TrayIconBuilder::with_id("main-tray")
        .tooltip("烤肉工作台 · SubFlow Parakeet v4")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id.as_ref() {
            "show" => {
                if let Some(win) = app.get_webview_window("main") {
                    let _ = win.unminimize();
                    let _ = win.show();
                    let _ = win.set_focus();
                }
            }
            "quit" => {
                begin_fast_shutdown(app.clone());
            }
            _ => {}
        })
        .on_tray_icon_event(|tray, event| match event {
            TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            }
            | TrayIconEvent::DoubleClick {
                button: MouseButton::Left,
                ..
            } => {
                let app = tray.app_handle();
                if let Some(win) = app.get_webview_window("main") {
                    let _ = win.unminimize();
                    let _ = win.show();
                    let _ = win.set_focus();
                }
            }
            _ => {}
        });

    if let Some(icon) = app.default_window_icon() {
        builder = builder.icon(icon.clone());
    }

    builder.build(app)?;
    Ok(())
}

pub fn run() {
    let launch_opts = parse_launch_options();
    if launch_opts.show_info {
        #[cfg(windows)]
        attach_parent_console_for_cli();
        let project_dir = backend::resolve_project_dir(launch_opts.project_dir.as_deref());
        let python_exe = backend::resolve_python_executable(&project_dir);
        let info = serde_json::json!({
            "app_name": "SubFlow Parakeet",
            "version": env!("CARGO_PKG_VERSION"),
            "shell": "Tauri 2 (WebView2)",
            "project_dir": project_dir,
            "python_exe": python_exe,
        });
        let text = serde_json::to_string_pretty(&info).unwrap_or_default();
        use std::io::Write;
        let _ = writeln!(std::io::stdout(), "{}", text);
        let _ = std::io::stdout().flush();
        return;
    }

    let allow_multi = env::var("SUBFLOW_ALLOW_MULTI").as_deref() == Ok("1");

    let mut builder = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(AppState {
            backend: Arc::new((Mutex::new(BackendSlot::Starting), Condvar::new())),
            minimize_to_tray: AtomicBool::new(false),
            is_quitting: AtomicBool::new(false),
        });

    if !allow_multi {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            if let Some(win) = app.get_webview_window("main") {
                let _ = win.unminimize();
                let _ = win.show();
                let _ = win.set_focus();
            }
        }));
    }

    let app = builder
        .invoke_handler(tauri::generate_handler![
            get_backend_config,
            open_in_explorer,
            open_external,
            detect_external_tools,
            launch_external_tool,
            set_zoom_factor,
            set_minimize_to_tray,
            set_taskbar_progress,
            force_quit,
        ])
        .setup(move |app| {
            let state = app.state::<AppState>();
            let backend_slot = state.backend.clone();
            let opts_for_thread = launch_opts.clone();

            // Boot local Python FastAPI daemon in parallel with WebView2 + React initialization
            std::thread::spawn(move || {
                let res = backend::start_python_daemon(&opts_for_thread);
                let (lock, cvar) = &*backend_slot;
                match res {
                    Ok(mut handle) => {
                        let should_stop = match lock.lock() {
                            Ok(mut guard) => {
                                if matches!(*guard, BackendSlot::Stopped) {
                                    true
                                } else {
                                    *guard = BackendSlot::Ready(handle);
                                    cvar.notify_all();
                                    return;
                                }
                            }
                            Err(_) => true,
                        };
                        if should_stop {
                            handle.stop();
                        }
                    }
                    Err(msg) => {
                        if let Ok(mut guard) = lock.lock() {
                            if !matches!(*guard, BackendSlot::Stopped) {
                                *guard = BackendSlot::Failed(msg);
                            }
                        }
                        cvar.notify_all();
                    }
                }
            });

            // Restore saved bounds & show window immediately (<10ms) from local settings.json
            let prefs = backend::read_saved_desktop_settings_file().unwrap_or_default();
            if let Some(win) = app.get_webview_window("main") {
                restore_saved_window_geometry(&win, &prefs, &state);
                let _ = win.show();
                if env::var("SUBFLOW_HEADLESS_QA").as_deref() != Ok("1") {
                    let _ = win.set_focus();
                }
            }

            let _ = setup_tray(app.handle());
            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() != "main" {
                return;
            }
            if let WindowEvent::CloseRequested { api, .. } = event {
                let app = window.app_handle();
                let state = app.state::<AppState>();
                if state.is_quitting.load(Ordering::SeqCst) {
                    return;
                }
                if state.minimize_to_tray.load(Ordering::Relaxed) {
                    api.prevent_close();
                    let _ = window.hide();
                    return;
                }
                api.prevent_close();
                let _ = window.emit("subflow://request-close", ());
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building SubFlow Parakeet Tauri 2 application");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            let state = app_handle.state::<AppState>();
            save_main_window_bounds(app_handle, &state);
            if let Some(mut h) = state.take_backend_for_shutdown() {
                h.stop();
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_launch_options_parses_flags_and_ignores_unknown() {
        let args: Vec<String> = [
            "--project-dir",
            "/tmp/subflow",
            "--unknown",
            "--workspace",
            "/tmp/videos",
            "--info",
        ]
        .iter()
        .map(|s| s.to_string())
        .collect();

        let opts = parse_launch_options_from(&args);
        assert_eq!(opts.project_dir, Some(PathBuf::from("/tmp/subflow")));
        assert_eq!(opts.workspace_dir, Some(PathBuf::from("/tmp/videos")));
        assert!(opts.show_info);
    }

    #[test]
    fn parse_launch_options_handles_trailing_flag_without_value() {
        let args = vec!["--project-dir".to_string()];
        let opts = parse_launch_options_from(&args);
        assert_eq!(opts.project_dir, None);
        assert!(!opts.show_info);

        let version_args = vec!["-V".to_string()];
        assert!(parse_launch_options_from(&version_args).show_info);
    }

    #[test]
    fn open_external_rejects_non_http_schemes() {
        assert!(open_external("file:///etc/passwd".to_string()).is_err());
        assert!(open_external("javascript:alert(1)".to_string()).is_err());
        assert!(open_external("cmd.exe /c calc".to_string()).is_err());
        assert!(open_external("   ".to_string()).is_err());
    }
}
