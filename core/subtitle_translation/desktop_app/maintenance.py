"""Maintenance, diagnostics, crash-guard, and CLI interfaces for the native Qt desktop workbench."""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import platform
import re
import subprocess
import sys
import threading
import traceback
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import __version__
from ..gui.jobs import default_gui_state_dir
from ..hardware import detect_hardware_profile, run_doctor
from .settings import (
    DesktopSettings,
    desktop_config_dir,
    desktop_log_file,
    desktop_settings_file,
    load_desktop_settings,
    resolve_default_workspace,
    save_desktop_settings,
)

logger = logging.getLogger(__name__)

APP_USER_MODEL_ID = "SubFlow.Parakeet.Workbench"
CRASH_LOG_MAX_BYTES = 512 * 1024
CRASH_LOG_KEEP_BYTES = 256 * 1024
DIAG_LOG_TAIL_BYTES = 128 * 1024
DIAG_MAX_RECENT_JOBS = 12

_CRASH_GUARD_INSTALLED = False

_SECRET_KV_RE = re.compile(
    r"(?i)(\b[A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|COOKIE|AUTH)[A-Z0-9_]*\b\s*[=:]\s*)([^\s\"'`,;}{]+)"
)
_BEARER_RE = re.compile(r"(?i)(Bearer\s+)([A-Za-z0-9._~+/=-]{8,})")
_TOKEN_PREFIX_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{12,}|tvly-[A-Za-z0-9_-]{8,}|hf_[A-Za-z0-9]{12,}|ghp_[A-Za-z0-9]{12,}|AIza[A-Za-z0-9_-]{16,})\b"
)


def desktop_crash_log_file() -> Path:
    """Return the path to the persistent unhandled-exception crash log."""
    return desktop_config_dir() / "crash.log"


def set_windows_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> bool:
    """Register an explicit Windows AppUserModelID so taskbar pinning and progress bind to this app."""
    if os.name != "nt":
        return False
    try:
        rc = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(str(app_id))
        return int(rc) == 0
    except (OSError, AttributeError, ValueError, TypeError) as exc:
        logger.debug("SetCurrentProcessExplicitAppUserModelID skipped: %s", exc)
        return False


def redact_secrets(text: str) -> str:
    """Scrub API keys, bearer tokens, cookies, and credential assignments from diagnostic text."""
    if not text:
        return ""
    masked = _BEARER_RE.sub(r"\1<REDACTED>", text)
    masked = _TOKEN_PREFIX_RE.sub("<REDACTED>", masked)
    masked = _SECRET_KV_RE.sub(r"\1<REDACTED>", masked)
    return masked


def _rotate_log_if_needed(path: Path, max_bytes: int = CRASH_LOG_MAX_BYTES, keep_bytes: int = CRASH_LOG_KEEP_BYTES) -> None:
    try:
        if not path.is_file():
            return
        size = path.stat().st_size
        if size <= max_bytes:
            return
        raw = path.read_bytes()
        path.write_bytes(raw[-keep_bytes:])
    except OSError as exc:
        logger.debug("Crash log rotation skipped: %s", exc)


def record_crash(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: Any,
    *,
    thread_name: str = "MainThread",
    show_dialog: bool = False,
) -> Path:
    """Append a structured, secret-redacted traceback entry to crash.log."""
    log_path = desktop_crash_log_file()
    stamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    entry = (
        f"\n=== CRASH {stamp} | v{__version__} | Python {platform.python_version()} | Thread {thread_name} ===\n"
        f"{redact_secrets(tb_text)}"
    )
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        _rotate_log_if_needed(log_path)
        with log_path.open("a", encoding="utf-8", errors="replace") as fh:
            fh.write(entry)
    except OSError as exc:
        logger.debug("Failed to append crash log: %s", exc)

    if (
        show_dialog
        and os.name == "nt"
        and os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen"
    ):
        try:
            summary = redact_secrets(f"{exc_type.__name__}: {exc_value}")
            msg = (
                "烤肉工作台遇到未处理异常。\n\n"
                f"{summary}\n\n"
                f"完整日志已保存至：\n{log_path}"
            )
            ctypes.windll.user32.MessageBoxW(None, msg, "烤肉工作台 运行异常", 0x10)
        except (OSError, AttributeError, TypeError, ValueError) as exc:
            logger.debug("Native crash dialog skipped: %s", exc)

    return log_path


def install_crash_guard(*, show_dialog: bool = True) -> Path:
    """Install idempotent sys & threading excepthooks so pythonw.exe never dies silently."""
    global _CRASH_GUARD_INSTALLED
    log_path = desktop_crash_log_file()
    if _CRASH_GUARD_INSTALLED:
        return log_path

    prev_sys_hook = sys.excepthook
    prev_thread_hook = getattr(threading, "excepthook", None)

    def _sys_hook(exc_type: type[BaseException], exc_value: BaseException, exc_tb: Any) -> None:
        if issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            prev_sys_hook(exc_type, exc_value, exc_tb)
            return
        record_crash(exc_type, exc_value, exc_tb, thread_name="MainThread", show_dialog=show_dialog)
        prev_sys_hook(exc_type, exc_value, exc_tb)

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        if issubclass(args.exc_type, (KeyboardInterrupt, SystemExit)):
            if callable(prev_thread_hook):
                prev_thread_hook(args)
            return
        tname = args.thread.name if args.thread is not None else "WorkerThread"
        record_crash(args.exc_type, args.exc_value, args.exc_traceback, thread_name=tname, show_dialog=False)
        if callable(prev_thread_hook):
            prev_thread_hook(args)

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
    _CRASH_GUARD_INSTALLED = True
    return log_path


def _run_git_short(project_dir: Path, args: list[str]) -> str:
    try:
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        res = subprocess.run(
            ["git", "-C", str(project_dir), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.0,
            check=False,
            **kwargs,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Git metadata lookup skipped (%s): %s", " ".join(args), exc)
    return ""


def _read_pyside_versions() -> tuple[str, str]:
    try:
        import PySide6
        from PySide6 import QtCore

        return str(getattr(PySide6, "__version__", "unknown")), str(getattr(QtCore, "__version__", "unknown"))
    except ImportError:
        return "not-installed", "not-installed"


def collect_app_info(project_dir: Path, workspace_dir: Path | None = None) -> dict[str, Any]:
    """Collect structured version, runtime, Git, and maintenance path metadata (zero secrets)."""
    resolved_project = Path(project_dir).expanduser().resolve()
    resolved_workspace = (
        Path(workspace_dir).expanduser().resolve()
        if workspace_dir is not None
        else resolve_default_workspace(resolved_project, None)
    )
    git_commit = _run_git_short(resolved_project, ["rev-parse", "--short", "HEAD"]) or "unknown"
    git_branch = _run_git_short(resolved_project, ["rev-parse", "--abbrev-ref", "HEAD"]) or "unknown"
    git_dirty = bool(_run_git_short(resolved_project, ["status", "--porcelain", "--untracked-files=no"]))
    pyside_ver, qt_ver = _read_pyside_versions()
    py_ver = platform.python_version()

    root_launcher = resolved_project / "SubFlowParakeet.exe"
    dist_launcher = resolved_project / "dist" / "SubFlowParakeet.exe"
    launcher_exe = str(root_launcher) if root_launcher.is_file() else (str(dist_launcher) if dist_launcher.is_file() else "")
    hw_profile = detect_hardware_profile()

    commit_suffix = f" ({git_commit}{'*' if git_dirty else ''})" if git_commit != "unknown" else ""
    build_summary = f"v{__version__}{commit_suffix}  ·  PySide6 {pyside_ver}  ·  Python {py_ver}"

    return {
        "app_name": "烤肉工作台 · SubFlow Parakeet",
        "app_user_model_id": APP_USER_MODEL_ID,
        "version": __version__,
        "git_commit": git_commit,
        "git_branch": git_branch,
        "git_dirty": git_dirty,
        "python_version": py_ver,
        "pyside6_version": pyside_ver,
        "qt_version": qt_ver,
        "platform": platform.platform(),
        "hardware": hw_profile.to_dict(),
        "hardware_summary": hw_profile.summary,
        "project_dir": str(resolved_project),
        "workspace_dir": str(resolved_workspace),
        "config_dir": str(desktop_config_dir()),
        "settings_file": str(desktop_settings_file()),
        "log_file": str(desktop_log_file()),
        "crash_log_file": str(desktop_crash_log_file()),
        "launcher_exe": launcher_exe,
        "build_summary": build_summary,
    }


def reset_ui_settings(*, keep_workspace: bool = True, reset_appearance: bool = True) -> DesktopSettings:
    """Reset window placement, size, zoom, and splitters (and optionally theme/accent/fonts)."""
    current = load_desktop_settings()
    fresh = DesktopSettings()
    if keep_workspace:
        fresh.workspace_dir = current.workspace_dir
        fresh.project_dir = current.project_dir
    if not reset_appearance:
        fresh.theme = current.theme
        fresh.accent_preset = current.accent_preset
        fresh.ui_font = current.ui_font
        fresh.mono_font = current.mono_font
        fresh.minimize_to_tray = current.minimize_to_tray
        fresh.auto_scroll_logs = current.auto_scroll_logs
    save_desktop_settings(fresh)
    return fresh


def _read_tail_redacted(path: Path, max_bytes: int = DIAG_LOG_TAIL_BYTES) -> str | None:
    if not path.is_file():
        return None
    try:
        raw = path.read_bytes()
        if len(raw) > max_bytes:
            raw = b"... [truncated] ...\n" + raw[-max_bytes:]
        return redact_secrets(raw.decode("utf-8", errors="replace"))
    except OSError as exc:
        logger.debug("Diagnostic file read skipped (%s): %s", path, exc)
        return None


def _collect_sanitized_recent_jobs(max_jobs: int = DIAG_MAX_RECENT_JOBS) -> list[dict[str, Any]]:
    jobs_file = default_gui_state_dir() / "jobs.json"
    if not jobs_file.is_file():
        return []
    try:
        payload = json.loads(jobs_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    raw_jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(raw_jobs, list):
        return []

    safe_keys = (
        "id",
        "command",
        "status",
        "stage",
        "created_at",
        "started_at",
        "finished_at",
        "returncode",
        "summary",
        "error",
    )
    out: list[dict[str, Any]] = []
    for item in raw_jobs[:max_jobs]:
        if not isinstance(item, dict):
            continue
        cleaned: dict[str, Any] = {}
        for k in safe_keys:
            if k in item:
                val = item[k]
                cleaned[k] = redact_secrets(val) if isinstance(val, str) else val
        out.append(cleaned)
    return out


def export_diagnostics_bundle(
    project_dir: Path,
    workspace_dir: Path | None = None,
    *,
    output_path: Path | None = None,
) -> Path:
    """Create a strictly allow-listed, secret-redacted diagnostic ZIP (never bundles .env or cookies)."""
    info = collect_app_info(project_dir, workspace_dir)
    if output_path is not None:
        dest = Path(output_path).expanduser().resolve()
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = desktop_config_dir() / "diagnostics" / f"subflow-diag-{stamp}.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)

    prefs_dict = asdict(load_desktop_settings())
    recent_jobs = _collect_sanitized_recent_jobs()

    tmp_zip = dest.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("app_info.json", json.dumps(info, ensure_ascii=False, indent=2) + "\n")
        zf.writestr("desktop_settings.json", json.dumps(prefs_dict, ensure_ascii=False, indent=2) + "\n")
        zf.writestr("jobs/recent_jobs.json", json.dumps(recent_jobs, ensure_ascii=False, indent=2) + "\n")

        desktop_tail = _read_tail_redacted(desktop_log_file())
        if desktop_tail is not None:
            zf.writestr("logs/desktop.log", desktop_tail)

        crash_tail = _read_tail_redacted(desktop_crash_log_file())
        if crash_tail is not None:
            zf.writestr("logs/crash.log", crash_tail)

    tmp_zip.replace(dest)
    return dest


def _run_python_script_check(python_exe: str, script_path: Path, cwd: Path) -> dict[str, Any]:
    if not script_path.is_file():
        return {"name": script_path.name, "ok": True, "skipped": True, "detail": "script not present"}
    try:
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        res = subprocess.run(
            [python_exe, str(script_path)],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60.0,
            check=False,
            **kwargs,
        )
        out = (res.stdout or res.stderr or "").strip()
        return {
            "name": script_path.name,
            "ok": res.returncode == 0,
            "returncode": res.returncode,
            "detail": out[-600:],
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"name": script_path.name, "ok": False, "detail": str(exc)}


def run_self_check(project_dir: Path) -> dict[str, Any]:
    """Run non-interactive desktop readiness & maintenance self-checks."""
    resolved_project = Path(project_dir).expanduser().resolve()
    checks: list[dict[str, Any]] = []

    pyside_ver, qt_ver = _read_pyside_versions()
    checks.append({
        "name": "pyside6_import",
        "ok": pyside_ver != "not-installed",
        "detail": f"PySide6 {pyside_ver} (Qt {qt_ver})",
    })

    qml_dir = Path(__file__).resolve().parent / "qml"
    required_qml = [
        "Main.qml",
        "pages/DeckPage.qml",
        "pages/MonitorPage.qml",
        "pages/ModulesPage.qml",
        "pages/RackPage.qml",
        "pages/AssStudioSection.qml",
        "pages/DownloadBurnSection.qml",
        "pages/ToolUpdaterSection.qml",
    ]
    missing_qml = [rel for rel in required_qml if not (qml_dir / rel).is_file()]
    checks.append({
        "name": "qml_assets",
        "ok": len(missing_qml) == 0,
        "detail": "all core QML files present" if not missing_qml else f"missing: {', '.join(missing_qml)}",
    })

    icon_ok = (resolved_project / "assets" / "app.ico").is_file()
    checks.append({
        "name": "app_icon",
        "ok": icon_ok,
        "detail": str(resolved_project / "assets" / "app.ico"),
    })

    py_exe = sys.executable
    if os.name == "nt" and Path(py_exe).name.lower() == "pythonw.exe":
        sibling = Path(py_exe).with_name("python.exe")
        if sibling.is_file():
            py_exe = str(sibling)

    checks.append(_run_python_script_check(py_exe, resolved_project / "scripts" / "check_code_health.py", resolved_project))
    checks.append(_run_python_script_check(py_exe, resolved_project / "scripts" / "check_agents_md.py", resolved_project))

    all_ok = all(bool(item.get("ok")) for item in checks)
    return {
        "ok": all_ok,
        "version": __version__,
        "project_dir": str(resolved_project),
        "checks": checks,
    }


def build_desktop_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="SubFlowParakeet",
        description="SubFlow Parakeet Native Qt Quick Desktop Workbench & Maintenance CLI",
    )
    parser.add_argument("--project-dir", type=Path, default=None, help="Override project root directory")
    parser.add_argument("--workspace", type=Path, default=None, help="Override initial workspace directory")
    parser.add_argument("--width", type=int, default=None, help="Override initial window width")
    parser.add_argument("--height", type=int, default=None, help="Override initial window height")
    parser.add_argument("--info", "--version", dest="show_info", action="store_true", help="Print build and path info as JSON")
    parser.add_argument("--check", action="store_true", help="Run non-interactive self-check (QML + code health + docs)")
    parser.add_argument("--doctor", action="store_true", help="Run cross-device hardware, tool, and ASR/config doctor report")
    parser.add_argument("--reset-ui", action="store_true", help="Reset window geometry, zoom, and appearance defaults")
    parser.add_argument(
        "--export-diag",
        nargs="?",
        const="",
        default=None,
        metavar="ZIP_PATH",
        help="Export a sanitized diagnostic ZIP archive (excludes .env and cookies)",
    )
    return parser


def run_desktop_cli(
    argv: Sequence[str] | None = None,
    *,
    default_project_dir: Path | None = None,
    launcher: Callable[..., int] | None = None,
) -> int:
    """Unified entry point for desktop.pyw and the native Windows launcher .exe."""
    parser = build_desktop_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    project_dir = (
        args.project_dir.expanduser().resolve()
        if args.project_dir is not None
        else (
            Path(default_project_dir).expanduser().resolve()
            if default_project_dir is not None
            else Path(__file__).resolve().parents[3]
        )
    )
    workspace_dir = args.workspace.expanduser().resolve() if args.workspace is not None else None

    if args.show_info:
        info = collect_app_info(project_dir, workspace_dir)
        print(json.dumps(info, ensure_ascii=False, indent=2), flush=True)
        return 0

    if args.reset_ui:
        fresh = reset_ui_settings(keep_workspace=True)
        print(
            json.dumps(
                {
                    "ok": True,
                    "settings_file": str(desktop_settings_file()),
                    "window_width": fresh.window_width,
                    "window_height": fresh.window_height,
                    "ui_zoom": fresh.ui_zoom,
                    "theme": fresh.theme,
                },
                ensure_ascii=False,
                indent=2,
            ),
            flush=True,
        )
        return 0

    if args.export_diag is not None:
        out_path = Path(args.export_diag) if args.export_diag else None
        bundle = export_diagnostics_bundle(project_dir, workspace_dir, output_path=out_path)
        print(json.dumps({"ok": True, "diagnostics_zip": str(bundle)}, ensure_ascii=False, indent=2), flush=True)
        return 0

    if args.check:
        report = run_self_check(project_dir)
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        return 0 if report["ok"] else 1

    if args.doctor:
        doc_report = run_doctor(project_dir, workspace_dir)
        print(json.dumps(doc_report, ensure_ascii=False, indent=2), flush=True)
        return 0 if doc_report["ok"] else 1

    from . import ensure_stdio_streams, launch_desktop_app

    ensure_stdio_streams()
    resolved_workspace = resolve_default_workspace(project_dir, workspace_dir)
    if resolved_workspace.is_dir():
        os.chdir(resolved_workspace)
    elif project_dir.is_dir():
        os.chdir(project_dir)

    launch_fn = launcher or launch_desktop_app
    return launch_fn(
        project_dir=project_dir,
        workspace_dir=resolved_workspace,
        width=args.width,
        height=args.height,
    )


__all__ = [
    "APP_USER_MODEL_ID",
    "build_desktop_arg_parser",
    "collect_app_info",
    "desktop_crash_log_file",
    "export_diagnostics_bundle",
    "install_crash_guard",
    "record_crash",
    "redact_secrets",
    "reset_ui_settings",
    "run_desktop_cli",
    "run_self_check",
    "set_windows_app_user_model_id",
]
