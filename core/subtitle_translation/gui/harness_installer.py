"""Official Harness CLI installation prerequisite checker and guided background installer."""

from __future__ import annotations

import contextlib
import logging
import os
import platform
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import ProjectConfig
from ..harness.adapter import is_placeholder_api_key, normalize_cli_command, sanitized_subprocess_env
from ..harness.antigravity import resolve_agy_executable
from ..harness.codex import resolve_codex_executable
from ..harness.deepseek import resolve_dsh_executable
from ..process import _windows_creationflags, capture_command, terminate_process_tree
from . import config_api
from .harness_account import inspect_harness_account, normalize_harness_provider
from .tool_updater import USER_AGENT, active_proxy_from_env

logger = logging.getLogger(__name__)

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_NODE_VER_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
_INSTALL_TIMEOUT_SEC = 480.0
_MAX_LOG_LINES = 140

_PROVIDER_INSTALL_META: dict[str, dict[str, Any]] = {
    "antigravity": {
        "display_name": "Antigravity CLI (agy)",
        "tagline": "Google 官方 CLI，支持 Google 账号登录与实时 5 小时/周配额查询",
        "package_name": None,
        "docs_url": "https://antigravity.google/docs/cli/reference",
        "path_env_win": "AGY_PATH_WIN",
        "path_env_posix": "AGY_PATH_LINUX",
        "script_url_win": "https://antigravity.google/cli/install.ps1",
        "script_url_posix": "https://antigravity.google/cli/install.sh",
        "auth_mode": "oauth",
        "auth_env_key": None,
        "auth_title": "登录 Google Antigravity 账号",
        "auth_description": "安装完成后，直接使用「浏览器登录」或「手动链接登录」完成 Google OAuth 授权即可使用。",
        "auth_portal_url": "https://antigravity.google",
        "auth_portal_label": "Antigravity 官网",
    },
    "codex": {
        "display_name": "OpenAI Codex CLI (codex)",
        "tagline": "OpenAI 官方 CLI（@openai/codex），支持 ChatGPT OAuth 登录或 OPENAI_API_KEY",
        "package_name": "@openai/codex",
        "min_node_major": 20,
        "docs_url": "https://github.com/openai/codex#readme",
        "path_env_win": "CODEX_PATH",
        "path_env_posix": "CODEX_PATH",
        "auth_mode": "oauth_or_key",
        "auth_env_key": "OPENAI_API_KEY",
        "auth_title": "登录 ChatGPT / Codex 或配置 OPENAI_API_KEY",
        "auth_description": "支持点击「浏览器登录」使用 ChatGPT 订阅额度，也可直接填入 OPENAI_API_KEY 保存到 .env。",
        "auth_portal_url": "https://platform.openai.com/api-keys",
        "auth_portal_label": "获取 OpenAI API Key",
    },
    "deepseek": {
        "display_name": "DeepSeek Harness CLI (dsh)",
        "tagline": "DeepSeek 官方 Agent Harness（@deepseek-ai/dsh），需 Node.js 24+ 与 DEEPSEEK_API_KEY",
        "package_name": "@deepseek-ai/dsh",
        "min_node_major": 24,
        "docs_url": "https://github.com/deepseek-ai/deepseek-harness#readme",
        "path_env_win": "DSH_PATH",
        "path_env_posix": "DSH_PATH",
        "auth_mode": "api_key",
        "auth_env_key": "DEEPSEEK_API_KEY",
        "auth_title": "配置 DEEPSEEK_API_KEY",
        "auth_description": "将 DeepSeek API Key 保存到 .env 后即可直接启用 dsh 无头翻译（也可在终端运行 dsh 交互登录）。",
        "auth_portal_url": "https://platform.deepseek.com/api_keys",
        "auth_portal_label": "前往 DeepSeek 开放平台",
    },
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _platform_name() -> str:
    if os.name == "nt":
        return "windows"
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return "macos"
    return "linux"


def _clean_first_line(text: str) -> str:
    cleaned = _ANSI_RE.sub("", text or "")
    for line in cleaned.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def _parse_node_major(version_text: str) -> int | None:
    match = _NODE_VER_RE.search(version_text or "")
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def _resolve_npm_executable() -> str | None:
    if os.name == "nt":
        found = shutil.which("npm.cmd") or shutil.which("npm")
        if found:
            return found
        program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        fallback = Path(program_files) / "nodejs" / "npm.cmd"
        if fallback.is_file():
            return str(fallback)
        return None
    return shutil.which("npm")


def _resolve_node_executable() -> str | None:
    found = shutil.which("node")
    if found:
        return found
    if os.name == "nt":
        program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        fallback = Path(program_files) / "nodejs" / "node.exe"
        if fallback.is_file():
            return str(fallback)
    return None


def _resolve_powershell_executable() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


def _probe_tool(executable: str | None, args: list[str]) -> tuple[bool, str | None]:
    if not executable:
        return False, None
    launcher = normalize_cli_command(executable)
    res = capture_command([*launcher, *args], timeout=6)
    if res.returncode != 0:
        return False, None
    return True, _clean_first_line(res.stdout or res.stderr) or "OK"


def _build_manual_commands(provider: str, plat: str) -> list[dict[str, str]]:
    if provider == "antigravity":
        if plat == "windows":
            return [
                {"label": "PowerShell 官方安装（推荐）", "command": "irm https://antigravity.google/cli/install.ps1 | iex"},
                {
                    "label": "命令提示符 CMD 安装",
                    "command": "curl -fsSL https://antigravity.google/cli/install.cmd -o install.cmd && install.cmd && del install.cmd",
                },
            ]
        return [{"label": "官方 Shell 安装脚本", "command": "curl -fsSL https://antigravity.google/cli/install.sh | bash"}]

    if provider == "codex":
        cmds = [{"label": "npm 全局安装（推荐）", "command": "npm install -g @openai/codex@latest"}]
        if plat == "windows":
            cmds.append(
                {
                    "label": "PowerShell 独立安装脚本",
                    "command": 'powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"',
                }
            )
        elif plat == "macos":
            cmds.append({"label": "Homebrew 安装", "command": "brew install --cask codex"})
            cmds.append({"label": "官方 Shell 独立安装脚本", "command": "curl -fsSL https://chatgpt.com/codex/install.sh | sh"})
        else:
            cmds.append({"label": "官方 Shell 独立安装脚本", "command": "curl -fsSL https://chatgpt.com/codex/install.sh | sh"})
        return cmds

    # deepseek
    return [
        {"label": "npm 全局安装（推荐，需 Node.js 24+）", "command": "npm install -g @deepseek-ai/dsh@latest"},
        {"label": "验证安装版本", "command": "dsh --version"},
    ]


def _node_install_hint(plat: str) -> str:
    if plat == "windows":
        return "winget install OpenJS.NodeJS.LTS"
    if plat == "macos":
        return "brew install node"
    return "请通过 nvm 或系统包管理器安装 Node.js 24+"


def inspect_harness_install_guide(
    project_dir: Path,
    workspace_dir: Path,
    provider: str,
) -> dict[str, Any]:
    """Probe installation status, runtime prerequisites, proxy status, and step-by-step guide."""
    canonical = normalize_harness_provider(provider)
    meta = _PROVIDER_INSTALL_META[canonical]
    plat = _platform_name()
    config = ProjectConfig.load(Path(project_dir).resolve(), Path(workspace_dir).resolve())

    proxy_url = active_proxy_from_env(config.values)
    node_exe = _resolve_node_executable()
    npm_exe = _resolve_npm_executable()
    pwsh_exe = _resolve_powershell_executable() if plat == "windows" else None
    bash_exe = shutil.which("bash") if plat != "windows" else None

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="harness-guide") as pool:
        f_account = pool.submit(
            inspect_harness_account,
            project_dir,
            workspace_dir,
            canonical,
            include_models=False,
            force_refresh=False,
        )
        f_node = pool.submit(_probe_tool, node_exe, ["--version"]) if meta["package_name"] else None
        f_npm = pool.submit(_probe_tool, npm_exe, ["--version"]) if meta["package_name"] else None

        account_info = f_account.result()
        node_ok, node_ver = f_node.result() if f_node is not None else (False, None)
        npm_ok, npm_ver = f_npm.result() if f_npm is not None else (False, None)

    prereqs: list[dict[str, Any]] = []
    can_auto_install = False
    auto_install_label = ""
    auto_install_cmd_display = ""
    auto_install_blocked_reason = ""

    if meta["package_name"]:
        min_major = int(meta.get("min_node_major") or 20)
        parsed_major = _parse_node_major(node_ver or "")
        node_meets = bool(node_ok and parsed_major is not None and parsed_major >= min_major)
        prereqs.append(
            {
                "id": "node",
                "label": f"Node.js 运行时（建议 >= {min_major}）",
                "ok": node_meets,
                "warn": bool(node_ok and not node_meets),
                "version": node_ver,
                "detail": (
                    f"已安装 {node_ver}"
                    if node_meets
                    else (
                        f"当前版本 {node_ver} 低于推荐的 Node.js {min_major}+，安装可能报错"
                        if node_ok
                        else "未检测到 Node.js，请先安装 Node.js 后点击重新检测"
                    )
                ),
                "download_url": "https://nodejs.org/",
                "install_hint": _node_install_hint(plat),
            }
        )
        prereqs.append(
            {
                "id": "npm",
                "label": "npm 全局包管理器",
                "ok": npm_ok,
                "warn": False,
                "version": npm_ver,
                "detail": f"已就绪 (v{npm_ver})" if npm_ok and npm_ver else "未检测到 npm（安装 Node.js 后会自动附带）",
                "download_url": "https://nodejs.org/",
                "install_hint": _node_install_hint(plat),
            }
        )
        pkg = str(meta["package_name"])
        pkg_spec = f"{pkg}@latest"
        can_auto_install = bool(npm_ok and npm_exe)
        auto_install_label = f"一键安装 {pkg}" if not account_info["installed"] else f"通过 npm 更新 {pkg}"
        auto_install_cmd_display = f"npm install -g {pkg_spec}"
        if not can_auto_install:
            auto_install_blocked_reason = "请先安装 Node.js / npm，再点击一键安装或使用下方官方脚本"
    else:
        shell_ok = bool(pwsh_exe) if plat == "windows" else bool(bash_exe)
        prereqs.append(
            {
                "id": "shell",
                "label": "PowerShell 脚本运行时" if plat == "windows" else "Bash 脚本运行时",
                "ok": shell_ok,
                "warn": False,
                "version": Path(pwsh_exe).name if pwsh_exe else (Path(bash_exe).name if bash_exe else None),
                "detail": "已就绪（无需额外安装 Node.js）" if shell_ok else "未检测到可用脚本运行时",
                "download_url": meta["docs_url"],
                "install_hint": "",
            }
        )
        can_auto_install = shell_ok
        auto_install_label = "一键安装 Antigravity CLI (agy)" if not account_info["installed"] else "重新安装 / 更新 agy CLI"
        auto_install_cmd_display = (
            "irm https://antigravity.google/cli/install.ps1 | iex"
            if plat == "windows"
            else "curl -fsSL https://antigravity.google/cli/install.sh | bash"
        )
        if not can_auto_install:
            auto_install_blocked_reason = "未检测到系统脚本运行时，请参考下方手动命令安装"

    auth_env_key = meta["auth_env_key"]
    env_key_configured = False
    if auth_env_key:
        raw_val = config.get(auth_env_key, "").strip() or os.environ.get(auth_env_key, "").strip()
        env_key_configured = bool(raw_val and not is_placeholder_api_key(raw_val))

    path_env_key = meta["path_env_win"] if plat == "windows" else meta["path_env_posix"]
    configured_path = config.get(path_env_key, "").strip()
    auto_detected_path: str | None = None
    if configured_path and not account_info["installed"]:
        clean_values = {
            k: v
            for k, v in config.values.items()
            if k not in {path_env_key, "AGY_PATH"}
        }
        probe_cfg = ProjectConfig(config.project_dir, clean_values, config.invocation_dir)
        try:
            if canonical == "antigravity":
                auto_detected_path = resolve_agy_executable(probe_cfg)
            elif canonical == "codex":
                auto_detected_path = resolve_codex_executable(probe_cfg)
            else:
                auto_detected_path = resolve_dsh_executable(probe_cfg)
        except ValueError:
            auto_detected_path = None

    return {
        "provider": canonical,
        "display_name": meta["display_name"],
        "tagline": meta["tagline"],
        "package_name": meta["package_name"],
        "docs_url": meta["docs_url"],
        "path_env_key": path_env_key,
        "configured_path": configured_path,
        "auto_detected_path": auto_detected_path,
        "platform": plat,
        "installed": account_info["installed"],
        "executable": account_info["executable"],
        "version": account_info["version"],
        "authenticated": account_info["authenticated"],
        "account": account_info["account"],
        "prereqs": prereqs,
        "can_auto_install": can_auto_install,
        "auto_install_label": auto_install_label,
        "auto_install_command_display": auto_install_cmd_display,
        "auto_install_blocked_reason": auto_install_blocked_reason,
        "manual_commands": _build_manual_commands(canonical, plat),
        "auth_step": {
            "mode": meta["auth_mode"],
            "title": meta["auth_title"],
            "description": meta["auth_description"],
            "env_key": auth_env_key,
            "env_key_configured": env_key_configured,
            "portal_url": meta["auth_portal_url"],
            "portal_label": meta["auth_portal_label"],
        },
        "proxy_active": bool(proxy_url),
        "proxy_url": proxy_url or None,
    }


@dataclass
class HarnessInstallSession:
    id: str
    provider: str
    status: str  # running | succeeded | failed | cancelled
    message: str = ""
    logs: list[str] = field(default_factory=list)
    started_at: str = ""
    finished_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _download_official_installer_script(url: str, *, suffix: str, proxy_url: str) -> Path:
    handlers: list[Any] = []
    if proxy_url:
        handlers.append(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with opener.open(req, timeout=25.0) as resp:
        payload = resp.read()
    fd, raw_path = tempfile.mkstemp(prefix="subflow-harness-install-", suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(raw_path)
        raise
    return Path(raw_path)


class HarnessInstallManager:
    """Run official Harness CLI installations in the background with live log streaming."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, HarnessInstallSession] = {}
        self._processes: dict[str, subprocess.Popen[Any]] = {}
        self._cancelled_ids: set[str] = set()

    def get_session(self, provider: str) -> dict[str, Any] | None:
        canonical = normalize_harness_provider(provider)
        with self._lock:
            sess = self._sessions.get(canonical)
            return sess.to_dict() if sess is not None else None

    def is_running(self, provider: str) -> bool:
        canonical = normalize_harness_provider(provider)
        with self._lock:
            sess = self._sessions.get(canonical)
            return bool(sess is not None and sess.status == "running")

    def start_install(
        self,
        project_dir: Path,
        workspace_dir: Path,
        provider: str,
        *,
        on_update: Callable[[dict[str, Any]], None] | None = None,
        on_complete: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        canonical = normalize_harness_provider(provider)
        meta = _PROVIDER_INSTALL_META[canonical]
        plat = _platform_name()
        config = ProjectConfig.load(Path(project_dir).resolve(), Path(workspace_dir).resolve())
        proxy_url = active_proxy_from_env(config.values)

        with self._lock:
            existing = self._sessions.get(canonical)
            if existing is not None and existing.status == "running":
                raise RuntimeError("当前提供商正在安装中，请等待完成或先取消")

        # Validate required local runner synchronously before spawning background worker
        npm_exe: str | None = None
        pwsh_exe: str | None = None
        bash_exe: str | None = None
        if meta["package_name"]:
            npm_exe = _resolve_npm_executable()
            if not npm_exe:
                raise ValueError("未检测到 npm，请先安装 Node.js")
        elif plat == "windows":
            pwsh_exe = _resolve_powershell_executable()
            if not pwsh_exe:
                raise ValueError("未检测到 PowerShell 运行时")
        else:
            bash_exe = shutil.which("bash")
            if not bash_exe:
                raise ValueError("未检测到 bash 运行时")

        session = HarnessInstallSession(
            id=uuid.uuid4().hex[:12],
            provider=canonical,
            status="running",
            message=f"正在准备安装 {meta['display_name']}...",
            logs=[],
            started_at=_utc_now_iso(),
            finished_at=None,
        )
        with self._lock:
            self._sessions[canonical] = session

        def _notify() -> None:
            if on_update is not None:
                with self._lock:
                    snap = session.to_dict()
                on_update(snap)

        def _append_log(line: str) -> None:
            cleaned = _ANSI_RE.sub("", line or "").rstrip()
            if not cleaned:
                return
            with self._lock:
                session.logs.append(cleaned)
                if len(session.logs) > _MAX_LOG_LINES:
                    session.logs = session.logs[-_MAX_LOG_LINES:]

        def _worker() -> None:
            proc: subprocess.Popen[bytes] | None = None
            temp_script: Path | None = None
            try:
                env = sanitized_subprocess_env(config.values)
                if proxy_url:
                    env["HTTP_PROXY"] = proxy_url
                    env["HTTPS_PROXY"] = proxy_url
                    env["http_proxy"] = proxy_url
                    env["https_proxy"] = proxy_url
                    env["npm_config_proxy"] = proxy_url
                    env["npm_config_https_proxy"] = proxy_url
                    _append_log(f"[Proxy] 已启用代理：{proxy_url}")

                if meta["package_name"] and npm_exe:
                    pkg = str(meta["package_name"])
                    pkg_spec = f"{pkg}@latest"
                    cmd = [*normalize_cli_command(npm_exe), "install", "-g", pkg_spec]
                    with self._lock:
                        session.message = f"正在通过 npm 安装 {pkg_spec}..."
                    _append_log(f"$ npm install -g {pkg_spec}")
                else:
                    script_url = str(meta["script_url_win"] if plat == "windows" else meta["script_url_posix"])
                    suffix = ".ps1" if plat == "windows" else ".sh"
                    with self._lock:
                        session.message = "正在下载官方安装脚本..."
                    _append_log(f"[Download] {script_url}")
                    _notify()
                    temp_script = _download_official_installer_script(script_url, suffix=suffix, proxy_url=proxy_url)
                    if plat == "windows" and pwsh_exe:
                        cmd = [pwsh_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(temp_script)]
                    elif bash_exe:
                        cmd = [bash_exe, str(temp_script)]
                    else:
                        raise RuntimeError("No shell runtime available")
                    with self._lock:
                        session.message = "正在执行官方安装脚本..."
                    _append_log(f"[Run] {Path(cmd[0]).name} {temp_script.name}")

                _notify()

                if os.name == "nt":
                    launched = subprocess.Popen(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        env=env,
                        creationflags=_windows_creationflags(
                            new_process_group=True,
                            force_no_window=True,
                        ),
                    )
                else:
                    launched = subprocess.Popen(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        env=env,
                        start_new_session=True,
                    )
                proc = launched
                with self._lock:
                    if session.id in self._cancelled_ids:
                        terminate_process_tree(launched)
                        return
                    self._processes[canonical] = launched

                if launched.stdout is not None:
                    last_push = time.monotonic()
                    for raw_line in iter(launched.stdout.readline, b""):
                        text_line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                        _append_log(text_line)
                        now = time.monotonic()
                        if now - last_push >= 0.25:
                            last_push = now
                            _notify()
                    with contextlib.suppress(OSError):
                        launched.stdout.close()

                try:
                    rc = int(launched.wait(timeout=_INSTALL_TIMEOUT_SEC))
                except subprocess.TimeoutExpired:
                    terminate_process_tree(launched)
                    with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                        launched.wait(timeout=3)
                    rc = 124

                needs_probe_clear = False
                path_key = meta["path_env_win"] if plat == "windows" else meta["path_env_posix"]
                with self._lock:
                    cancelled = session.id in self._cancelled_ids
                    if cancelled:
                        session.status = "cancelled"
                        session.message = "已取消安装"
                        session.finished_at = _utc_now_iso()
                    elif rc == 0:
                        needs_probe_clear = bool(config.get(path_key, "").strip())
                    elif rc == 124:
                        session.status = "failed"
                        session.message = f"安装超时（超过 {max(1, _INSTALL_TIMEOUT_SEC // 60)} 分钟），请检查网络连接或代理设置"
                        session.finished_at = _utc_now_iso()
                    else:
                        session.status = "failed"
                        session.message = f"安装进程退出异常（退出码 {rc}），请查看下方日志或尝试手动命令"
                        session.finished_at = _utc_now_iso()

                if not cancelled and rc == 0:
                    if needs_probe_clear:
                        fresh_probe = inspect_harness_account(project_dir, workspace_dir, canonical, include_models=False)
                        if not fresh_probe["installed"]:
                            with contextlib.suppress(OSError, ValueError):
                                config_api.save_env_values(project_dir, updates={path_key: ""})
                                _append_log(f"[Config] 已自动清除失效的 {path_key} 自定义覆盖，改为自动探测")
                    with self._lock:
                        session.status = "succeeded"
                        session.message = f"{meta['display_name']} 安装完成，正在刷新检测..."
                        session.finished_at = _utc_now_iso()
            except urllib.error.URLError as exc:
                _append_log(f"[Error] 下载官方安装脚本失败：{exc}")
                with self._lock:
                    session.status = "failed"
                    session.message = "下载官方安装脚本失败，请检查网络连接或在「下载与压制」中开启代理"
                    session.finished_at = _utc_now_iso()
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                _append_log(f"[Error] 安装命令执行失败：{type(exc).__name__}: {exc}")
                with self._lock:
                    session.status = "failed"
                    session.message = "启动或执行安装命令失败，请参考下方手动安装命令"
                    session.finished_at = _utc_now_iso()
            finally:
                if temp_script is not None:
                    with contextlib.suppress(OSError):
                        temp_script.unlink()
                with self._lock:
                    if proc is not None and self._processes.get(canonical) is proc:
                        self._processes.pop(canonical, None)
                    final_snap = session.to_dict()
                _notify()
                if on_complete is not None:
                    on_complete(canonical, final_snap)

        _notify()
        threading.Thread(target=_worker, name=f"harness-install-{canonical}", daemon=True).start()
        return session.to_dict()

    def cancel(self, provider: str) -> dict[str, Any] | None:
        canonical = normalize_harness_provider(provider)
        with self._lock:
            session = self._sessions.get(canonical)
            proc = self._processes.pop(canonical, None)
            if session is not None and session.status == "running":
                self._cancelled_ids.add(session.id)
                session.status = "cancelled"
                session.message = "已取消安装"
                session.finished_at = _utc_now_iso()
        if proc is not None:
            terminate_process_tree(proc)
        return session.to_dict() if session is not None else None

    def cancel_all(self) -> None:
        with self._lock:
            providers = list(self._processes.keys())
        for provider in providers:
            self.cancel(provider)
