"""Official CLI account inspection, quota telemetry, and login/switch orchestration for AI Harness providers."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import (
    ProjectConfig,
    harness_effort_env_key,
    harness_model_env_key,
    resolve_harness_effort,
    resolve_harness_model,
)
from ..harness.adapter import is_placeholder_api_key, normalize_cli_command, sanitized_subprocess_env
from ..harness.antigravity import resolve_agy_executable
from ..harness.codex import _CODEX_PRESERVED_KEYS, _has_direct_codex_token, resolve_codex_executable
from ..harness.deepseek import _DSH_PRESERVED_KEYS, _has_dsh_credentials, resolve_dsh_executable
from ..process import _windows_creationflags, capture_command, terminate_process_tree
from .tool_updater import USER_AGENT, active_proxy_from_env

logger = logging.getLogger(__name__)

ALLOWED_HARNESS_PROVIDERS = frozenset({"antigravity", "codex", "deepseek"})
_PROVIDER_ALIASES: dict[str, str] = {
    "antigravity": "antigravity",
    "agy": "antigravity",
    "codex": "codex",
    "openai": "codex",
    "deepseek": "deepseek",
    "dsh": "deepseek",
}
_DISPLAY_NAMES: dict[str, str] = {
    "antigravity": "Antigravity CLI (agy)",
    "codex": "OpenAI Codex CLI (codex)",
    "deepseek": "DeepSeek Harness CLI (dsh)",
}
_PRESET_MODELS: dict[str, list[dict[str, str]]] = {
    "antigravity": [],
    "codex": [
        {"id": "gpt-6.2-sol", "label": "GPT-6.2 Sol (默认均衡 · gpt-6.2-sol)"},
        {"id": "gpt-6.3-astra", "label": "GPT-6.3 Astra (旗舰深度推理 · gpt-6.3-astra)"},
        {"id": "gpt-6.1-sol", "label": "GPT-6.1 Sol (gpt-6.1-sol)"},
        {"id": "gpt-6-luna", "label": "GPT-6 Luna (轻量快速 · gpt-6-luna)"},
    ],
    "deepseek": [
        {"id": "deepseek-flash", "label": "DeepSeek-V4.1-Flash (默认推荐 · deepseek-flash)"},
        {"id": "deepseek-v4-pro", "label": "DeepSeek-V4-Pro (旗舰深度推理 · deepseek-v4-pro)"},
    ],
}
_RETIRED_DEEPSEEK_MODELS = frozenset({"deepseek-chat", "deepseek-reasoner"})
_MODEL_HINTS: dict[str, str] = {
    "antigravity": "留空跟随 agy CLI 默认；下拉列表由 agy models 实时读取",
    "codex": "留空跟随 Codex 默认目录（~/.codex/config.toml 或账号默认）",
    "deepseek": "留空默认 deepseek-flash；自定义 provider 可写 provider/模型ID（请勿填已下线的 deepseek-chat）",
}
_EFFORT_OPTIONS: dict[str, list[dict[str, str]]] = {
    "antigravity": [
        {"value": "", "label": "默认（跟随 CLI）"},
        {"value": "low", "label": "low（快速）"},
        {"value": "medium", "label": "medium（均衡）"},
        {"value": "high", "label": "high（深度）"},
        {"value": "xhigh", "label": "xhigh（超高）"},
    ],
    "codex": [
        {"value": "", "label": "默认（跟随 CLI）"},
        {"value": "none", "label": "none（关闭推理）"},
        {"value": "minimal", "label": "minimal（极速）"},
        {"value": "low", "label": "low（快速）"},
        {"value": "medium", "label": "medium（均衡）"},
        {"value": "high", "label": "high（深度）"},
        {"value": "xhigh", "label": "xhigh（超高）"},
    ],
    "deepseek": [
        {"value": "", "label": "默认（跟随 CLI · high）"},
        {"value": "none", "label": "none（关闭思考）"},
        {"value": "low", "label": "low（轻量思考）"},
        {"value": "high", "label": "high（深度思考 · 推荐）"},
        {"value": "max", "label": "max（极限深度）"},
    ],
}
_EFFORT_HINTS: dict[str, str] = {
    "antigravity": "仅在「跟随 CLI 默认模型」或未带档位后缀的模型上生效；具体档位模型已内置推理深度",
    "codex": "Codex 支持 none / minimal / low / medium / high / xhigh",
    "deepseek": "DeepSeek 官方档位为 none / low / high / max（xhigh 会自动按 high 处理）",
}
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SIGNED_IN_RE = re.compile(r"Signed in as\s+([^\s()]+)(?:\s*\(([^)]+)\))?", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
_UNAUTH_HINTS = (
    "not logged in",
    "not signed in",
    "not authenticated",
    "login required",
    "unauthorized",
    "run `agy`",
)
_MODELS_CACHE_TTL_SEC = 90.0
_AUTH_SESSION_TIMEOUT_SEC = 300.0

_models_cache_lock = threading.RLock()
_models_cache: dict[tuple[str, str], tuple[float, list[dict[str, str]]]] = {}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def normalize_harness_provider(raw: str) -> str:
    """Validate and canonicalize a harness provider identifier against a strict allowlist."""
    canonical = _PROVIDER_ALIASES.get(str(raw or "").strip().lower())
    if canonical not in ALLOWED_HARNESS_PROVIDERS:
        raise ValueError("Unsupported harness provider; expected antigravity, codex, or deepseek")
    return canonical


def _first_non_empty_line(text: str) -> str:
    cleaned = _ANSI_RE.sub("", text or "")
    for line in cleaned.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def _parse_agy_usage_json(stdout: str) -> dict[str, Any]:
    empty: dict[str, Any] = {"available": False, "description": "", "groups": []}
    cleaned = _ANSI_RE.sub("", stdout or "").strip()
    if not cleaned:
        return empty
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        return empty
    if not isinstance(payload, dict):
        return empty

    cmd_data = payload.get("command")
    data = cmd_data.get("data") if isinstance(cmd_data, dict) else None
    raw_groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(raw_groups, list):
        return empty

    groups: list[dict[str, Any]] = []
    for grp in raw_groups:
        if not isinstance(grp, dict):
            continue
        buckets: list[dict[str, Any]] = []
        for raw_bucket in grp.get("buckets") or []:
            if not isinstance(raw_bucket, dict):
                continue
            raw_frac = raw_bucket.get("remaining_fraction")
            try:
                frac = max(0.0, min(1.0, float(raw_frac))) if raw_frac is not None else 0.0
            except (TypeError, ValueError):
                frac = 0.0
            buckets.append(
                {
                    "id": str(raw_bucket.get("id") or ""),
                    "name": str(raw_bucket.get("name") or ""),
                    "window": str(raw_bucket.get("window") or ""),
                    "remaining_fraction": round(frac, 4),
                    "remaining_percent": int(round(frac * 100)),
                    "reset_time": str(raw_bucket.get("reset_time") or "") or None,
                    "description": str(raw_bucket.get("description") or ""),
                }
            )
        groups.append(
            {
                "name": str(grp.get("name") or ""),
                "description": str(grp.get("description") or ""),
                "buckets": buckets,
            }
        )

    return {
        "available": bool(groups),
        "description": str(data.get("description") or "") if isinstance(data, dict) else "",
        "groups": groups,
    }


def _parse_agy_models(stdout: str) -> list[dict[str, str]]:
    models: list[dict[str, str]] = []
    seen: set[str] = set()
    cleaned = _ANSI_RE.sub("", stdout or "")
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith("fetching "):
            continue
        if "\t" in line:
            model_id, label = line.split("\t", 1)
            model_id = model_id.strip()
            label = label.strip() or model_id
        else:
            parts = line.split(None, 1)
            model_id = parts[0].strip()
            label = parts[1].strip() if len(parts) > 1 else model_id
        if not model_id or " " in model_id or model_id in seen:
            continue
        seen.add(model_id)
        models.append({"id": model_id, "label": label})
    return models


def _resolve_provider_launcher(config: ProjectConfig, provider: str) -> tuple[str | None, list[str], dict[str, str], str]:
    """Resolve trusted executable, argv launcher, sanitized env, and optional resolution error."""
    try:
        if provider == "antigravity":
            exe = resolve_agy_executable(config)
            return exe, [exe], sanitized_subprocess_env(config.values), ""
        if provider == "codex":
            exe = resolve_codex_executable(config)
            return (
                exe,
                normalize_cli_command(exe),
                sanitized_subprocess_env(config.values, preserve_keys=_CODEX_PRESERVED_KEYS),
                "",
            )
        exe = resolve_dsh_executable(config)
        return (
            exe,
            normalize_cli_command(exe),
            sanitized_subprocess_env(config.values, preserve_keys=_DSH_PRESERVED_KEYS),
            "",
        )
    except ValueError:
        path_key = (
            ("AGY_PATH_WIN" if os.name == "nt" else "AGY_PATH_LINUX")
            if provider == "antigravity"
            else ("CODEX_PATH" if provider == "codex" else "DSH_PATH")
        )
        configured = config.get(path_key, "").strip() or (
            config.get("AGY_PATH", "").strip() if provider == "antigravity" else ""
        )
        if configured:
            return (
                None,
                [],
                {},
                f".env 中的自定义路径 {path_key} 无效，已阻止自动探测；请在安装向导中清除自定义路径",
            )
        return None, [], {}, f"未检测到 {_DISPLAY_NAMES[provider]} 可执行文件，请先安装或配置路径"


def _load_agy_models(launcher: list[str], env: dict[str, str], cache_key: tuple[str, str], force_refresh: bool) -> list[dict[str, str]]:
    now = time.monotonic()
    if not force_refresh:
        with _models_cache_lock:
            cached = _models_cache.get(cache_key)
            if cached and (now - cached[0]) < _MODELS_CACHE_TTL_SEC:
                return list(cached[1])
    res = capture_command([*launcher, "models"], env=env, timeout=15)
    if res.returncode != 0:
        return []
    parsed = _parse_agy_models(res.stdout)
    if parsed:
        with _models_cache_lock:
            _models_cache[cache_key] = (now, parsed)
    return parsed


def _fetch_deepseek_models(config: ProjectConfig, force_refresh: bool) -> list[dict[str, str]]:
    presets = list(_PRESET_MODELS["deepseek"])
    api_key = ""
    for src in (config.values, os.environ):
        cand = str(src.get("DEEPSEEK_API_KEY", "")).strip()
        if cand and not is_placeholder_api_key(cand):
            api_key = cand
            break
    if not api_key:
        return presets

    cache_key = ("https://api.deepseek.com/models", "deepseek")
    now = time.monotonic()
    if not force_refresh:
        with _models_cache_lock:
            cached = _models_cache.get(cache_key)
            if cached and (now - cached[0]) < _MODELS_CACHE_TTL_SEC:
                return list(cached[1])

    proxy_url = active_proxy_from_env(config.values)
    handlers: list[Any] = []
    if proxy_url:
        handlers.append(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(
        "https://api.deepseek.com/models",
        headers={"Authorization": f"Bearer {api_key}", "User-Agent": USER_AGENT},
    )
    try:
        with opener.open(req, timeout=6.0) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError):
        return presets

    raw_items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(raw_items, list):
        return presets

    preset_labels = {item["id"]: item["label"] for item in presets}
    merged: list[dict[str, str]] = []
    seen: set[str] = set()
    for preset in presets:
        seen.add(preset["id"])
        merged.append(preset)
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if not mid or mid in seen or mid in _RETIRED_DEEPSEEK_MODELS:
            continue
        seen.add(mid)
        merged.append({"id": mid, "label": preset_labels.get(mid, f"{mid} (DeepSeek API 在线)")})
    with _models_cache_lock:
        _models_cache[cache_key] = (now, merged)
    return merged


def inspect_harness_account(
    project_dir: Path,
    workspace_dir: Path,
    provider: str,
    *,
    include_models: bool = False,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Inspect official CLI installation, signed-in account, remaining quota, and available models."""
    canonical = normalize_harness_provider(provider)
    config = ProjectConfig.load(Path(project_dir).resolve(), Path(workspace_dir).resolve())
    exe, launcher, env, resolve_err = _resolve_provider_launcher(config, canonical)

    base: dict[str, Any] = {
        "provider": canonical,
        "display_name": _DISPLAY_NAMES[canonical],
        "installed": bool(exe),
        "executable": exe,
        "version": None,
        "authenticated": False,
        "account": None,
        "auth_method": None,
        "status_text": resolve_err or None,
        "supports_browser_login": canonical in {"antigravity", "codex"},
        "supports_no_browser_login": canonical == "antigravity",
        "supports_logout": canonical in {"antigravity", "codex"},
        "usage": {"available": False, "description": "", "groups": []},
        "models": list(_PRESET_MODELS.get(canonical, [])),
        "model_hint": _MODEL_HINTS.get(canonical, ""),
        "effort_options": list(_EFFORT_OPTIONS.get(canonical, [])),
        "effort_hint": _EFFORT_HINTS.get(canonical, ""),
        "model_env_key": harness_model_env_key(canonical),
        "effort_env_key": harness_effort_env_key(canonical),
        "current_model": resolve_harness_model(config.values, canonical),
        "current_effort": resolve_harness_effort(config.values, canonical),
    }

    if not exe or not launcher:
        if canonical == "deepseek" and include_models:
            base["models"] = _fetch_deepseek_models(config, force_refresh)
        return base

    if canonical == "antigravity":
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="agy-account") as pool:
            f_ver = pool.submit(capture_command, [*launcher, "--version"], env=env, timeout=8)
            f_status = pool.submit(capture_command, [*launcher, "login", "--status"], env=env, timeout=10)
            f_usage = pool.submit(capture_command, [*launcher, "usage", "--json"], env=env, timeout=15)
            f_models = (
                pool.submit(_load_agy_models, launcher, env, (exe, "agy"), force_refresh)
                if include_models
                else None
            )

            ver_res = f_ver.result()
            status_res = f_status.result()
            usage_res = f_usage.result()
            models_list = f_models.result() if f_models is not None else []

        ver_line = _first_non_empty_line(ver_res.stdout or ver_res.stderr)
        base["version"] = ver_line or None

        status_line = _first_non_empty_line(status_res.stdout or status_res.stderr)
        combined_status = f"{status_res.stdout}\n{status_res.stderr}".lower()
        signed_in = status_res.returncode == 0 and not any(h in combined_status for h in _UNAUTH_HINTS)
        base["authenticated"] = signed_in
        base["status_text"] = status_line or ("已登录" if signed_in else "未登录")
        if signed_in:
            match = _SIGNED_IN_RE.search(status_line)
            if match:
                base["account"] = match.group(1).strip()
                base["auth_method"] = (match.group(2) or "Google OAuth").strip()
            else:
                email_match = _EMAIL_RE.search(status_line)
                if email_match:
                    base["account"] = email_match.group(0)
                base["auth_method"] = "OAuth"
            if usage_res.returncode == 0:
                base["usage"] = _parse_agy_usage_json(usage_res.stdout)
        base["models"] = models_list
        return base

    if canonical == "codex":
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="codex-account") as pool:
            f_ver = pool.submit(capture_command, [*launcher, "--version"], env=env, timeout=8)
            f_status = pool.submit(capture_command, [*launcher, "login", "status"], env=env, timeout=12)
            ver_res = f_ver.result()
            status_res = f_status.result()

        base["version"] = _first_non_empty_line(ver_res.stdout or ver_res.stderr) or None
        status_line = _first_non_empty_line(status_res.stdout or status_res.stderr)
        combined = f"{status_res.stdout}\n{status_res.stderr}".lower()
        cli_logged_in = status_res.returncode == 0 and not any(h in combined for h in _UNAUTH_HINTS)
        has_api_token = _has_direct_codex_token(config)
        base["authenticated"] = cli_logged_in or has_api_token
        if cli_logged_in:
            email_match = _EMAIL_RE.search(status_line)
            base["account"] = email_match.group(0) if email_match else None
            base["auth_method"] = "Codex OAuth"
            base["status_text"] = status_line or "已登录 Codex CLI"
        elif has_api_token:
            base["auth_method"] = "API Key (.env)"
            base["status_text"] = "已配置 OPENAI_API_KEY / CODEX_API_KEY"
        else:
            base["status_text"] = status_line or "未登录 Codex CLI"
        return base

    # deepseek (dsh)
    ver_res = capture_command([*launcher, "--version"], env=env, timeout=8)
    base["version"] = _first_non_empty_line(ver_res.stdout or ver_res.stderr) or None
    if include_models:
        base["models"] = _fetch_deepseek_models(config, force_refresh)
    has_env_key = any(
        bool(str(src.get("DEEPSEEK_API_KEY", "")).strip())
        and not is_placeholder_api_key(str(src.get("DEEPSEEK_API_KEY", "")).strip())
        for src in (config.values, os.environ)
    )
    has_creds = _has_dsh_credentials(config)
    base["authenticated"] = has_creds
    if has_env_key:
        base["auth_method"] = "DEEPSEEK_API_KEY"
        base["status_text"] = "已通过 .env / 环境变量配置 DEEPSEEK_API_KEY"
    elif has_creds:
        base["auth_method"] = "本地 ~/.dsh 凭据"
        base["status_text"] = "检测到本地 ~/.dsh 登录凭据"
    else:
        base["status_text"] = "未检测到 DEEPSEEK_API_KEY 或 ~/.dsh 凭据"
    return base


@dataclass
class HarnessAuthSession:
    id: str
    provider: str
    action: str
    status: str
    no_browser: bool
    auth_url: str | None = None
    message: str = ""
    started_at: str = ""
    finished_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _extract_best_auth_url(text: str) -> str | None:
    urls = _URL_RE.findall(_ANSI_RE.sub("", text or ""))
    if not urls:
        return None
    for url in urls:
        cleaned = url.rstrip(".,;:")
        if cleaned.lower().startswith("https://"):
            return cleaned
    return urls[0].rstrip(".,;:")


def _read_pipe_chunk(pipe: Any, size: int = 512) -> bytes:
    read1 = getattr(pipe, "read1", None)
    if callable(read1):
        data: Any = read1(size)
        return bytes(data) if data else b""
    data = pipe.read(size)
    return bytes(data) if data else b""


class HarnessAuthManager:
    """Manage interactive CLI login/logout/switch flows safely without leaking black console windows."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, HarnessAuthSession] = {}
        self._processes: dict[str, subprocess.Popen[Any]] = {}
        self._cancelled_ids: set[str] = set()

    def get_session(self, provider: str) -> dict[str, Any] | None:
        canonical = normalize_harness_provider(provider)
        with self._lock:
            sess = self._sessions.get(canonical)
            return sess.to_dict() if sess is not None else None

    def logout(self, project_dir: Path, workspace_dir: Path, provider: str) -> dict[str, Any]:
        canonical = normalize_harness_provider(provider)
        if canonical not in {"antigravity", "codex"}:
            raise ValueError(f"{_DISPLAY_NAMES[canonical]} 暂不支持 CLI 退出登录，请在 .env 中更新 API Key")

        self.cancel(canonical)
        config = ProjectConfig.load(Path(project_dir).resolve(), Path(workspace_dir).resolve())
        exe, launcher, env, resolve_err = _resolve_provider_launcher(config, canonical)
        if not exe or not launcher:
            raise ValueError(resolve_err or f"未找到 {canonical} CLI 可执行文件")

        res = capture_command([*launcher, "logout"], env=env, timeout=15)
        if res.returncode != 0:
            detail = _first_non_empty_line(res.stderr or res.stdout) or f"退出码 {res.returncode}"
            raise RuntimeError(f"退出登录失败：{detail}")

        with _models_cache_lock:
            _models_cache.clear()
        return inspect_harness_account(project_dir, workspace_dir, canonical, include_models=False, force_refresh=True)

    def start_login(
        self,
        project_dir: Path,
        workspace_dir: Path,
        provider: str,
        *,
        switch: bool = False,
        no_browser: bool = False,
        on_update: Callable[[dict[str, Any]], None] | None = None,
        on_complete: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        canonical = normalize_harness_provider(provider)
        if canonical not in {"antigravity", "codex"}:
            raise ValueError(f"{_DISPLAY_NAMES[canonical]} 暂不支持浏览器登录，请在 .env 中配置 API Key")
        use_no_browser = bool(no_browser and canonical == "antigravity")

        self.cancel(canonical)
        config = ProjectConfig.load(Path(project_dir).resolve(), Path(workspace_dir).resolve())
        exe, launcher, env, resolve_err = _resolve_provider_launcher(config, canonical)
        if not exe or not launcher:
            raise ValueError(resolve_err or f"未找到 {canonical} CLI 可执行文件")

        session = HarnessAuthSession(
            id=uuid.uuid4().hex[:12],
            provider=canonical,
            action="switch" if switch else "login",
            status="running",
            no_browser=use_no_browser,
            auth_url=None,
            message="正在退出当前账号并准备切换..." if switch else "正在启动账号登录授权...",
            started_at=_utc_now_iso(),
            finished_at=None,
        )
        with self._lock:
            self._sessions[canonical] = session

        def _notify_update() -> None:
            if on_update is not None:
                with self._lock:
                    snap = session.to_dict()
                on_update(snap)

        def _worker() -> None:
            proc: subprocess.Popen[Any] | None = None
            output_tail = ""
            try:
                if switch:
                    logout_res = capture_command([*launcher, "logout"], env=env, timeout=15)
                    if logout_res.returncode != 0:
                        logger.debug("Pre-switch logout exited with code %s", logout_res.returncode)
                    with self._lock:
                        if session.id in self._cancelled_ids:
                            return
                        session.message = (
                            "已退出原账号，正在生成手动授权链接..."
                            if use_no_browser
                            else "已退出原账号，正在打开浏览器授权新账号..."
                        )
                    _notify_update()

                cmd = [*launcher, "login", "--no-browser"] if use_no_browser else [*launcher, "login"]
                popen_kwargs: dict[str, Any] = {
                    "stdin": subprocess.PIPE if use_no_browser else subprocess.DEVNULL,
                    "stdout": subprocess.PIPE,
                    "stderr": subprocess.STDOUT,
                    "env": env,
                }
                if os.name == "nt":
                    popen_kwargs["creationflags"] = _windows_creationflags(
                        new_process_group=True,
                        force_no_window=True,
                    )
                else:
                    popen_kwargs["start_new_session"] = True

                launched = subprocess.Popen(cmd, **popen_kwargs)
                proc = launched
                with self._lock:
                    if session.id in self._cancelled_ids:
                        terminate_process_tree(launched)
                        return
                    self._processes[canonical] = launched
                    session.message = (
                        "正在获取手动授权链接..."
                        if use_no_browser
                        else "请在弹出的浏览器窗口中完成账号登录授权..."
                    )
                _notify_update()

                def _pump() -> None:
                    nonlocal output_tail
                    if proc is None or proc.stdout is None:
                        return
                    while True:
                        try:
                            chunk = _read_pipe_chunk(proc.stdout, 512)
                        except (OSError, ValueError):
                            break
                        if not chunk:
                            break
                        decoded = _ANSI_RE.sub("", chunk.decode("utf-8", errors="replace"))
                        output_tail = (output_tail + decoded)[-4000:]
                        found_url = _extract_best_auth_url(output_tail)
                        changed = False
                        with self._lock:
                            if found_url and session.auth_url != found_url:
                                session.auth_url = found_url
                                changed = True
                            if use_no_browser and found_url and session.status == "running":
                                session.status = "waiting_code"
                                session.message = "请复制下方链接到目标浏览器（或无痕窗口）登录，并将授权码粘贴提交"
                                changed = True
                        if changed:
                            _notify_update()

                pump_thread = threading.Thread(target=_pump, name=f"harness-auth-pump-{canonical}", daemon=True)
                pump_thread.start()

                try:
                    rc = int(launched.wait(timeout=_AUTH_SESSION_TIMEOUT_SEC))
                except subprocess.TimeoutExpired:
                    terminate_process_tree(launched)
                    with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                        launched.wait(timeout=3)
                    rc = 124
                pump_thread.join(timeout=2.0)

                with self._lock:
                    cancelled = session.id in self._cancelled_ids
                    if cancelled:
                        session.status = "cancelled"
                        session.message = "已取消登录流程"
                    elif rc == 0:
                        session.status = "succeeded"
                        session.message = "账号切换完成" if switch else "账号登录成功"
                    elif rc == 124:
                        session.status = "failed"
                        session.message = "授权超时（已超过 5 分钟），请重新发起登录"
                    else:
                        last_line = _first_non_empty_line("\n".join(reversed(output_tail.splitlines())))
                        session.status = "failed"
                        session.message = last_line or f"登录未完成（退出码 {rc}）"
                    session.finished_at = _utc_now_iso()
            except (OSError, ValueError, subprocess.SubprocessError):
                with self._lock:
                    session.status = "failed"
                    session.message = "启动 CLI 登录进程失败，请确认 CLI 已正确安装并重试"
                    session.finished_at = _utc_now_iso()
            finally:
                with self._lock:
                    if proc is not None and self._processes.get(canonical) is proc:
                        self._processes.pop(canonical, None)
                    final_snap = session.to_dict()
                with _models_cache_lock:
                    _models_cache.clear()
                _notify_update()
                if on_complete is not None:
                    on_complete(canonical, final_snap)

        _notify_update()
        threading.Thread(target=_worker, name=f"harness-auth-{canonical}", daemon=True).start()
        return session.to_dict()

    def submit_code(self, provider: str, code: str) -> dict[str, Any]:
        canonical = normalize_harness_provider(provider)
        clean_code = str(code or "").strip()
        if not clean_code or "\n" in clean_code or "\r" in clean_code:
            raise ValueError("请输入有效的单行授权码")
        with self._lock:
            session = self._sessions.get(canonical)
            proc = self._processes.get(canonical)
            if session is None or proc is None or proc.poll() is not None or not session.no_browser:
                raise ValueError("当前没有等待输入授权码的登录会话")
            if proc.stdin is None:
                raise ValueError("当前登录会话未开启标准输入管道")
            try:
                proc.stdin.write((clean_code + "\n").encode("utf-8"))
                proc.stdin.flush()
            except OSError as exc:
                raise RuntimeError("提交授权码失败，登录进程可能已关闭") from exc
            session.status = "running"
            session.message = "已提交授权码，正在验证登录凭据..."
            return session.to_dict()

    def cancel(self, provider: str) -> dict[str, Any] | None:
        canonical = normalize_harness_provider(provider)
        with self._lock:
            session = self._sessions.get(canonical)
            proc = self._processes.pop(canonical, None)
            if session is not None and session.status in {"running", "waiting_code"}:
                self._cancelled_ids.add(session.id)
                session.status = "cancelled"
                session.message = "已取消登录流程"
                session.finished_at = _utc_now_iso()
        if proc is not None:
            terminate_process_tree(proc)
        return session.to_dict() if session is not None else None

    def cancel_all(self) -> None:
        with self._lock:
            providers = list(self._processes.keys())
        for provider in providers:
            self.cancel(provider)
