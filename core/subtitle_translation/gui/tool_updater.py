"""Pure-stdlib media toolchain resolver, version checker, in-place updater, and proxy probe.

Supports yt-dlp (stable/nightly/master), FFmpeg/ffprobe, Deno (JS runtime for yt-dlp),
and mpv. Prioritizes explicit .env paths and existing system PATH installs, with
native in-place upgrades (pip/WinGet/Scoop/deno/standalone) and proxy-aware official
binary downloads when a tool is missing or standalone mode is requested.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import shutil
import string
import subprocess
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import ProjectConfig, resolve_standard_tool_candidates
from ..process import capture_command

logger = logging.getLogger(__name__)

USER_AGENT = f"SubFlow-Parakeet-Workbench/{__version__} (+https://github.com/yt-dlp/yt-dlp)"
YTDLP_CHANNELS = ("stable", "nightly", "master")
YTDLP_REPOS = {
    "stable": "yt-dlp/yt-dlp",
    "nightly": "yt-dlp/yt-dlp-nightly-builds",
    "master": "yt-dlp/yt-dlp-master-builds",
}

TOOL_ORDER = ("ytdlp", "ffmpeg", "deno", "mpv")

TOOL_SPECS: dict[str, dict[str, str]] = {
    "ytdlp": {
        "id": "ytdlp",
        "name": "yt-dlp",
        "description": "视频下载、字幕与元数据提取引擎",
        "env_win": "YTDLP_PATH_WIN",
        "env_linux": "YTDLP_PATH_LINUX",
        "exe_win": "yt-dlp.exe",
        "exe_linux": "yt-dlp",
        "winget_id": "yt-dlp.yt-dlp",
        "scoop_pkg": "yt-dlp",
    },
    "ffmpeg": {
        "id": "ffmpeg",
        "name": "FFmpeg / ffprobe",
        "description": "音视频合流、稳轴转码与字幕硬压引擎",
        "env_win": "FFMPEG_PATH_WIN",
        "env_linux": "FFMPEG_PATH_LINUX",
        "exe_win": "ffmpeg.exe",
        "exe_linux": "ffmpeg",
        "winget_id": "Gyan.FFmpeg",
        "scoop_pkg": "ffmpeg",
    },
    "deno": {
        "id": "deno",
        "name": "Deno (JS 运行时)",
        "description": "供 yt-dlp 解决 YouTube 防爬与签名校验（推荐）",
        "env_win": "DENO_PATH_WIN",
        "env_linux": "DENO_PATH_LINUX",
        "exe_win": "deno.exe",
        "exe_linux": "deno",
        "winget_id": "DenoLand.Deno",
        "scoop_pkg": "deno",
    },
    "mpv": {
        "id": "mpv",
        "name": "mpv 播放器",
        "description": "字幕审校双击时间轴实时起播预览",
        "env_win": "MPV_PATH_WIN",
        "env_linux": "MPV_PATH_LINUX",
        "exe_win": "mpv.exe",
        "exe_linux": "mpv",
        "winget_id": "shinchiro.mpv",
        "scoop_pkg": "mpv",
    },
}

ORIGIN_LABELS: dict[str, str] = {
    "managed": "应用独立版",
    "standalone": "独立可执行版",
    "pip": "Python pip",
    "winget": "WinGet",
    "scoop": "Scoop",
    "choco": "Chocolatey",
    "deno_official": "Deno 官方目录",
    "system": "系统 PATH",
    "missing": "未安装",
}


def fallback_tools_dir() -> Path:
    """App fallback directory for missing or standalone-downloaded binaries (created on demand)."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "subtitle-translation-parakeet" / "tools"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "subtitle-translation-parakeet" / "tools"


def deno_official_bin_dir() -> Path:
    return Path.home() / ".deno" / "bin"


def active_proxy_from_env(values: Mapping[str, str]) -> str:
    enabled_raw = str(values.get("YTDLP_PROXY_ENABLED", "") or "").strip().lower()
    if enabled_raw not in {"1", "true", "yes", "on"}:
        return ""
    return str(values.get("YTDLP_PROXY", "") or "").strip()


def env_key_for_tool(tool_id: str) -> str:
    spec = TOOL_SPECS[tool_id]
    return spec["env_win"] if os.name == "nt" else spec["env_linux"]


def default_binary_for_tool(tool_id: str) -> str:
    spec = TOOL_SPECS[tool_id]
    return spec["exe_win"] if os.name == "nt" else spec["exe_linux"]


def _build_url_opener(proxy_url: str = "") -> urllib.request.OpenerDirector:
    handlers: list[Any] = []
    clean_proxy = (proxy_url or "").strip()
    if clean_proxy:
        handlers.append(urllib.request.ProxyHandler({"http": clean_proxy, "https": clean_proxy}))
    return urllib.request.build_opener(*handlers)


def _request_headers(github_token: str = "", *, accept_json: bool = False) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    if accept_json:
        headers["Accept"] = "application/vnd.github+json"
    tok = (github_token or "").strip()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    return headers


def _http_get_text(url: str, *, proxy_url: str = "", github_token: str = "", timeout: float = 12.0, accept_json: bool = False) -> str:
    opener = _build_url_opener(proxy_url)
    req = urllib.request.Request(url, headers=_request_headers(github_token, accept_json=accept_json))
    with opener.open(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _http_get_json(url: str, *, proxy_url: str = "", github_token: str = "", timeout: float = 12.0) -> dict[str, Any]:
    raw = _http_get_text(url, proxy_url=proxy_url, github_token=github_token, timeout=timeout, accept_json=True)
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("unexpected non-object JSON response")
    return data


def _resolve_tool_path(tool_id: str, config: ProjectConfig) -> tuple[str | None, bool]:
    """Resolve executable path and whether it came from an explicit .env override."""
    TOOL_SPECS[tool_id]
    env_key = env_key_for_tool(tool_id)
    binary = default_binary_for_tool(tool_id)
    configured = config.get(env_key, "").strip()
    if configured:
        cand = Path(configured).expanduser()
        if cand.is_dir():
            nested = cand / binary
            if nested.is_file():
                return str(nested.resolve()), True
            nested_bin = cand / "bin" / binary
            if nested_bin.is_file():
                return str(nested_bin.resolve()), True
        if cand.is_file():
            return str(cand.resolve()), True
        found_cfg = shutil.which(configured)
        if found_cfg:
            return str(Path(found_cfg).resolve()), True

    # Prefer existing system PATH install, then official default locations & fallback dir
    found_path = shutil.which(binary.removesuffix(".exe")) or shutil.which(binary)
    if found_path:
        return str(Path(found_path).resolve()), False

    for cand_path in resolve_standard_tool_candidates(binary.removesuffix(".exe")):
        if cand_path.is_file():
            return str(cand_path.resolve()), False
    return None, False


def classify_tool_origin(tool_id: str, resolved_path: str | None) -> str:
    """Classify how a resolved binary was installed so we can update it natively in-place."""
    if not resolved_path:
        return "missing"
    p = Path(resolved_path)
    low = str(p).lower().replace("/", "\\")
    managed_root = str(fallback_tools_dir()).lower().replace("/", "\\")
    if low.startswith(managed_root):
        return "managed"
    if "\\microsoft\\winget\\" in low:
        return "winget"
    if "\\scoop\\" in low:
        return "scoop"
    if "\\chocolatey\\" in low:
        return "choco"
    if tool_id == "deno" and "\\.deno\\bin\\" in low:
        return "deno_official"
    if tool_id == "ytdlp":
        # Detect Python pip/uv script vs standalone PyInstaller exe (cross-platform path safe)
        site_pkg = p.parent.parent / "Lib" / "site-packages" / "yt_dlp"
        if p.parent.name.lower() in {"scripts", "bin"} and (_sibling_python_for_pip(p) is not None or site_pkg.is_dir()):
            return "pip"
        return "standalone"
    return "system"


def _sibling_python_for_pip(exe_path: Path) -> str | None:
    for cand in (
        exe_path.parent / "python.exe",
        exe_path.parent.parent / "python.exe",
        exe_path.parent / "python",
        exe_path.parent / "python3",
    ):
        if cand.is_file():
            return str(cand)
    return None


def _parse_version_output(tool_id: str, raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    first_line = text.splitlines()[0].strip()
    if tool_id == "ytdlp":
        return first_line.split()[0]
    if tool_id == "ffmpeg":
        m = re.search(r"ffmpeg version\s+([^\s]+)", first_line, re.IGNORECASE)
        if m:
            ver = m.group(1)
            # e.g. 8.1.1-full_build-www.gyan.dev -> 8.1.1
            return ver.split("-")[0].lstrip("nN")
        return first_line[:32]
    if tool_id == "deno":
        m = re.search(r"deno\s+([0-9]+(?:\.[0-9]+)+)", first_line, re.IGNORECASE)
        return m.group(1) if m else first_line[:32]
    if tool_id == "mpv":
        m = re.search(r"mpv\s+([^\s]+)", first_line, re.IGNORECASE)
        return m.group(1).lstrip("v") if m else first_line[:32]
    return first_line[:32]


def probe_local_version(tool_id: str, resolved_path: str | None) -> str:
    if not resolved_path:
        return ""
    arg = "-version" if tool_id == "ffmpeg" else "--version"
    res = capture_command([resolved_path, arg], timeout=6.0)
    if res.returncode != 0:
        return ""
    return _parse_version_output(tool_id, res.stdout or res.stderr)


def _version_tuple(ver: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", ver or "")
    return tuple(int(n) for n in nums[:6])


def is_update_available(tool_id: str, current_ver: str, latest_ver: str) -> bool:
    cur = (current_ver or "").strip().lstrip("vV")
    lat = (latest_ver or "").strip().lstrip("vV")
    if not lat or not cur:
        return False
    if cur == lat:
        return False
    if tool_id == "ytdlp":
        # Stable is YYYY.MM.DD (3 parts), nightly/master is YYYY.MM.DD.HHMMSS (4 parts)
        ct = _version_tuple(cur)
        lt = _version_tuple(lat)
        if not ct or not lt:
            return True
        if len(ct) != len(lt):
            # Switching between stable and nightly/master counts as update available
            return True
        return lt > ct
    if tool_id == "mpv":
        # shinchiro releases use YYYYMMDD date tags while local mpv may print semver or git-YYYYMMDD
        lat_dates = re.findall(r"20\d{6}", lat)
        cur_dates = re.findall(r"20\d{6}", cur)
        if lat_dates and cur_dates:
            return int(lat_dates[0]) > int(cur_dates[0])
        if lat_dates and not cur_dates:
            # Avoid false-positive comparing semver (0.40.0) against YYYYMMDD build tag
            return False
    ct = _version_tuple(cur)
    lt = _version_tuple(lat)
    if ct and lt:
        return lt > ct
    return True


def inspect_local_tools(project_dir: Path, workspace_dir: Path) -> list[dict[str, Any]]:
    """Inspect all 4 media tools locally (concurrent, fast, no network calls)."""
    config = ProjectConfig.load(project_dir, workspace_dir)
    channel = (config.get("YTDLP_UPDATE_CHANNEL", "stable") or "stable").strip().lower()
    if channel not in YTDLP_CHANNELS:
        channel = "stable"

    def _one(tool_id: str) -> dict[str, Any]:
        spec = TOOL_SPECS[tool_id]
        resolved, is_custom = _resolve_tool_path(tool_id, config)
        origin = classify_tool_origin(tool_id, resolved)
        version = probe_local_version(tool_id, resolved)
        can_switch_standalone = bool(tool_id == "ytdlp" and origin in {"pip", "winget", "scoop", "system", "missing"})
        return {
            "id": tool_id,
            "name": spec["name"],
            "description": spec["description"],
            "envKey": env_key_for_tool(tool_id),
            "installed": bool(resolved),
            "path": resolved or "",
            "isCustom": is_custom,
            "origin": origin,
            "originLabel": ("自定义 · " + ORIGIN_LABELS.get(origin, origin)) if is_custom and origin != "missing" else ORIGIN_LABELS.get(origin, origin),
            "currentVersion": version,
            "latestVersion": "",
            "updateAvailable": False,
            "downloadUrl": "",
            "releaseUrl": "",
            "channel": channel if tool_id == "ytdlp" else "",
            "canSwitchStandalone": can_switch_standalone,
            "checkError": "",
        }

    results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="tool-probe") as pool:
        futs = {pool.submit(_one, tid): tid for tid in TOOL_ORDER}
        for fut in as_completed(futs):
            tid = futs[fut]
            try:
                results[tid] = fut.result()
            except Exception as exc:  # noqa: BLE001
                spec = TOOL_SPECS[tid]
                results[tid] = {
                    "id": tid,
                    "name": spec["name"],
                    "description": spec["description"],
                    "envKey": env_key_for_tool(tid),
                    "installed": False,
                    "path": "",
                    "isCustom": False,
                    "origin": "missing",
                    "originLabel": "探测异常",
                    "currentVersion": "",
                    "latestVersion": "",
                    "updateAvailable": False,
                    "downloadUrl": "",
                    "releaseUrl": "",
                    "channel": channel if tid == "ytdlp" else "",
                    "canSwitchStandalone": tid == "ytdlp",
                    "checkError": str(exc),
                }
    return [results[tid] for tid in TOOL_ORDER]


def _pick_release_asset(release: dict[str, Any], candidates: tuple[str, ...]) -> str:
    assets = release.get("assets") or []
    for want in candidates:
        want_low = want.lower()
        for asset in assets:
            name = str(asset.get("name") or "").lower()
            if name == want_low:
                return str(asset.get("browser_download_url") or "")
    for want in candidates:
        want_low = want.lower()
        for asset in assets:
            name = str(asset.get("name") or "").lower()
            if want_low in name:
                return str(asset.get("browser_download_url") or "")
    return ""


def fetch_latest_release_info(
    tool_id: str,
    *,
    channel: str = "stable",
    proxy_url: str = "",
    github_token: str = "",
) -> dict[str, str]:
    """Query official upstream release metadata for a single tool."""
    if tool_id == "ytdlp":
        ch = channel if channel in YTDLP_REPOS else "stable"
        repo = YTDLP_REPOS[ch]
        data = _http_get_json(
            f"https://api.github.com/repos/{repo}/releases/latest",
            proxy_url=proxy_url,
            github_token=github_token,
        )
        tag = str(data.get("tag_name") or "").strip()
        wanted = ("yt-dlp.exe",) if os.name == "nt" else ("yt-dlp_linux", "yt-dlp")
        return {
            "latestVersion": tag,
            "downloadUrl": _pick_release_asset(data, wanted),
            "releaseUrl": str(data.get("html_url") or f"https://github.com/{repo}/releases/latest"),
        }

    if tool_id == "ffmpeg":
        try:
            ver = _http_get_text(
                "https://www.gyan.dev/ffmpeg/builds/release-version",
                proxy_url=proxy_url,
                timeout=10.0,
            ).strip()
            if ver and re.match(r"^[0-9]+(?:\.[0-9]+)+", ver):
                return {
                    "latestVersion": ver,
                    "downloadUrl": "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
                    "releaseUrl": "https://www.gyan.dev/ffmpeg/builds/",
                }
        except (OSError, ValueError, KeyError, http.client.HTTPException) as exc:
            logger.debug("gyan.dev ffmpeg version check failed, falling back to GitHub API: %s", exc)
        data = _http_get_json(
            "https://api.github.com/repos/GyanD/codexffmpeg/releases/latest",
            proxy_url=proxy_url,
            github_token=github_token,
        )
        tag = str(data.get("tag_name") or "").strip().lstrip("vV")
        return {
            "latestVersion": tag,
            "downloadUrl": _pick_release_asset(data, ("essentials_build.zip", "full_build.zip"))
            or "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
            "releaseUrl": str(data.get("html_url") or "https://www.gyan.dev/ffmpeg/builds/"),
        }

    if tool_id == "deno":
        data = _http_get_json(
            "https://api.github.com/repos/denoland/deno/releases/latest",
            proxy_url=proxy_url,
            github_token=github_token,
        )
        tag = str(data.get("tag_name") or "").strip().lstrip("vV")
        wanted = ("deno-x86_64-pc-windows-msvc.zip",) if os.name == "nt" else ("deno-x86_64-unknown-linux-gnu.zip",)
        return {
            "latestVersion": tag,
            "downloadUrl": _pick_release_asset(data, wanted),
            "releaseUrl": str(data.get("html_url") or "https://github.com/denoland/deno/releases/latest"),
        }

    if tool_id == "mpv":
        data = _http_get_json(
            "https://api.github.com/repos/shinchiro/mpv-winbuild-cmake/releases/latest",
            proxy_url=proxy_url,
            github_token=github_token,
        )
        tag = str(data.get("tag_name") or data.get("name") or "").strip().lstrip("vV")
        return {
            "latestVersion": tag,
            "downloadUrl": "",
            "releaseUrl": str(data.get("html_url") or "https://github.com/shinchiro/mpv-winbuild-cmake/releases/latest"),
        }

    raise ValueError(f"unsupported tool_id: {tool_id}")


def check_all_tool_updates(project_dir: Path, workspace_dir: Path) -> list[dict[str, Any]]:
    """Inspect local tools and concurrently fetch upstream latest versions."""
    config = ProjectConfig.load(project_dir, workspace_dir)
    proxy_url = active_proxy_from_env(config.values)
    github_token = config.get("GITHUB_TOKEN", "").strip()
    channel = (config.get("YTDLP_UPDATE_CHANNEL", "stable") or "stable").strip().lower()
    if channel not in YTDLP_CHANNELS:
        channel = "stable"

    items = inspect_local_tools(project_dir, workspace_dir)
    by_id = {it["id"]: it for it in items}

    def _fetch(tid: str) -> tuple[str, dict[str, str]]:
        return tid, fetch_latest_release_info(tid, channel=channel, proxy_url=proxy_url, github_token=github_token)

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="tool-latest") as pool:
        futs = {pool.submit(_fetch, tid): tid for tid in TOOL_ORDER}
        for fut in as_completed(futs):
            tid = futs[fut]
            entry = by_id[tid]
            try:
                _tid, info = fut.result()
                latest = info.get("latestVersion") or ""
                entry["latestVersion"] = latest
                entry["downloadUrl"] = info.get("downloadUrl") or ""
                entry["releaseUrl"] = info.get("releaseUrl") or ""
                entry["updateAvailable"] = bool(entry["installed"] and is_update_available(tid, entry["currentVersion"], latest))
                entry["checkError"] = ""
            except urllib.error.HTTPError as exc:
                hint = "（GitHub API 限流，可在上方填写可选 GitHub Token）" if exc.code == 403 else f"HTTP {exc.code}"
                entry["checkError"] = f"检查失败：{hint}"
            except Exception as exc:  # noqa: BLE001
                entry["checkError"] = f"网络检查失败：{exc}"

    return [by_id[tid] for tid in TOOL_ORDER]


def test_proxy_connectivity(proxy_url: str, *, enabled: bool = True, timeout: float = 6.0) -> dict[str, Any]:
    """Test direct or proxied connectivity to YouTube and GitHub API with latency in ms."""
    effective_proxy = (proxy_url or "").strip() if enabled else ""
    targets = (
        ("YouTube", "https://www.youtube.com/generate_204"),
        ("GitHub API", "https://api.github.com/zen"),
    )

    def _probe(name: str, url: str) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            opener = _build_url_opener(effective_proxy)
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
            with opener.open(req, timeout=timeout) as resp:
                code = int(getattr(resp, "status", 200))
                resp.read(128)
            ms = int(round((time.perf_counter() - t0) * 1000))
            return {"name": name, "ok": 200 <= code < 400, "latencyMs": ms, "detail": f"HTTP {code} · {ms} ms"}
        except Exception as exc:  # noqa: BLE001
            ms = int(round((time.perf_counter() - t0) * 1000))
            return {"name": name, "ok": False, "latencyMs": ms, "detail": str(exc)[:100]}

    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="proxy-test") as pool:
        futs = [pool.submit(_probe, n, u) for n, u in targets]
        for fut in futs:
            results.append(fut.result())

    all_ok = all(r["ok"] for r in results)
    any_ok = any(r["ok"] for r in results)
    mode_lbl = f"代理 {effective_proxy}" if effective_proxy else "直连网络"
    parts = [f"{r['name']}: {'通 (' + str(r['latencyMs']) + 'ms)' if r['ok'] else '不通'}" for r in results]
    return {
        "ok": all_ok,
        "partial": any_ok and not all_ok,
        "mode": mode_lbl,
        "summary": f"{mode_lbl} — " + "  |  ".join(parts),
        "targets": results,
    }


_EXTRACTED_COOKIES_RE = re.compile(r"Extracted\s+(\d+)\s+cookies?\s+from\b", re.IGNORECASE)
_VIDEO_COOKIE_DOMAINS: tuple[str, ...] = ("youtube.com", "youtu.be", "bilibili.com")
_ALLOWED_COOKIE_BROWSERS: dict[str, str] = {
    "brave": "brave",
    "chrome": "chrome",
    "chromium": "chromium",
    "edge": "edge",
    "firefox": "firefox",
    "opera": "opera",
    "safari": "safari",
    "vivaldi": "vivaldi",
    "whale": "whale",
}
_SAFE_PROFILE_CHAR_MAP: dict[str, str] = {
    ch: ch for ch in (string.ascii_letters + string.digits + " _.-")
}


def _is_video_cookie_domain(raw_domain: str) -> bool:
    """Return True only for exact video platform hosts or their proper subdomains."""
    host = raw_domain.removeprefix("#HttpOnly_").strip().lower().lstrip(".")
    if not host:
        return False
    return any(host == suffix or host.endswith(f".{suffix}") for suffix in _VIDEO_COOKIE_DOMAINS)


def _sanitize_browser_cookie_spec(raw_browser: str) -> str | None:
    """Reconstruct a validated yt-dlp ``browser[:profile]`` token from strict allowlists."""
    cleaned = (raw_browser or "chrome").strip()
    if not cleaned or cleaned.startswith("-"):
        return None
    raw_name, has_sep, raw_profile = cleaned.partition(":")
    safe_name = _ALLOWED_COOKIE_BROWSERS.get(raw_name.strip().lower())
    if safe_name is None:
        return None
    if not has_sep:
        return safe_name
    prof = raw_profile.strip()
    if not prof or len(prof) > 80 or prof.startswith("-") or ".." in prof:
        return None
    rebuilt_chars: list[str] = []
    for ch in prof:
        mapped = _SAFE_PROFILE_CHAR_MAP.get(ch)
        if mapped is None:
            return None
        rebuilt_chars.append(mapped)
    return f"{safe_name}:{''.join(rebuilt_chars)}"


def _count_netscape_cookies(path: Path) -> tuple[int, int]:
    total = 0
    youtube = 0
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#") and not line.startswith("#HttpOnly_"):
            continue
        cols = line.split("\t")
        if len(cols) < 7:
            continue
        total += 1
        if _is_video_cookie_domain(cols[0]):
            youtube += 1
    return total, youtube


def _classify_browser_cookie_output(browser_spec: str, combined_output: str) -> dict[str, Any]:
    match = _EXTRACTED_COOKIES_RE.search(combined_output)
    if match:
        count = int(match.group(1))
        if count > 0:
            return {
                "ok": True,
                "mode": "browser",
                "browser": browser_spec,
                "cookie_count": count,
                "youtube_cookie_count": 0,
                "error_code": "",
                "summary": f"已成功从 {browser_spec} 自动读取 {count} 条 Cookies。",
                "hint": "下载视频时 yt-dlp 将自动携带该浏览器登录态，无需手动导出 cookies.txt。",
            }
        return {
            "ok": False,
            "mode": "browser",
            "browser": browser_spec,
            "cookie_count": 0,
            "youtube_cookie_count": 0,
            "error_code": "empty_cookies",
            "summary": f"已连接 {browser_spec}，但未提取到有效 Cookies（0 条）。",
            "hint": "请确认已在该浏览器的当前档案（Profile）中登录 YouTube / B 站后再试。",
        }

    low = combined_output.lower()
    if "could not copy" in low and "cookie" in low:
        return {
            "ok": False,
            "mode": "browser",
            "browser": browser_spec,
            "cookie_count": 0,
            "youtube_cookie_count": 0,
            "error_code": "db_locked",
            "summary": f"无法复制 {browser_spec} 的 Cookies 数据库（文件正被浏览器独占锁定）。",
            "hint": "请完全退出该浏览器（含系统托盘后台驻留）后重试；或改用 Firefox（开着也能直读）或切换「从指定文件加载」模式。",
        }
    if "dpapi" in low or "app-bound" in low or "v20" in low:
        return {
            "ok": False,
            "mode": "browser",
            "browser": browser_spec,
            "cookie_count": 0,
            "youtube_cookie_count": 0,
            "error_code": "dpapi_abe",
            "summary": f"无法解密 {browser_spec} 的 Cookies（Windows Chromium 127+ 启用了 App-Bound Encryption 加密）。",
            "hint": "这是 Windows 上 Chrome / Edge 127+ 的系统级加密限制。推荐改用 Firefox 自动读取，或用浏览器插件（如 Get cookies.txt LOCALLY）导出后选择「从指定文件加载」。",
        }
    if "could not find" in low or "unsupported browser" in low or "no such file" in low:
        return {
            "ok": False,
            "mode": "browser",
            "browser": browser_spec,
            "cookie_count": 0,
            "youtube_cookie_count": 0,
            "error_code": "browser_not_found",
            "summary": f"未找到 {browser_spec} 的浏览器配置目录或 Cookies 数据库。",
            "hint": "请确认本机已安装该浏览器并至少打开过一次，或核对冒号后的 Profile 名称是否正确（留空表示默认档案）。",
        }

    err_line = next(
        (ln.strip() for ln in combined_output.splitlines() if "error:" in ln.lower()),
        "",
    )
    return {
        "ok": False,
        "mode": "browser",
        "browser": browser_spec,
        "cookie_count": 0,
        "youtube_cookie_count": 0,
        "error_code": "extract_failed",
        "summary": f"读取 {browser_spec} Cookies 失败" + (f"：{err_line[:160]}" if err_line else "。"),
        "hint": "请检查 yt-dlp 是否为最新版（推荐 Nightly 通道），或尝试改用 Firefox / cookies.txt 文件模式。",
    }


def test_ytdlp_cookies(
    project_dir: Path,
    workspace_dir: Path,
    *,
    mode: str = "auto",
    browser: str = "chrome",
    cookies_file: str = "",
    resolved_cookies_path: Path | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Verify yt-dlp cookie extraction (browser, custom file, workspace auto, or disabled) without leaking secrets."""
    norm_mode = (mode or "auto").strip().lower()
    if norm_mode not in {"auto", "browser", "file", "none"}:
        return {
            "ok": False,
            "mode": norm_mode,
            "browser": "",
            "cookie_count": 0,
            "youtube_cookie_count": 0,
            "error_code": "invalid_mode",
            "summary": "不支持的 Cookies 模式，请选择 auto / browser / file / none。",
            "hint": "请选择 auto / browser / file / none。",
        }

    if norm_mode == "none":
        return {
            "ok": True,
            "mode": "none",
            "browser": "",
            "cookie_count": 0,
            "youtube_cookie_count": 0,
            "error_code": "",
            "summary": "当前已关闭 Cookies 认证，下载将匿名请求。",
            "hint": "公开视频可直接下载；若遇到登录墙、年龄限制或 403 风控再开启浏览器或文件模式。",
        }

    if norm_mode in {"file", "auto"}:
        target: Path
        if norm_mode == "file" and resolved_cookies_path is not None:
            target = resolved_cookies_path
        elif norm_mode == "file" and (cookies_file or "").strip():
            from .server.path_guard import validate_local_file

            try:
                target = validate_local_file(cookies_file, allowed_exts={".txt", ".cookies"})
            except ValueError as exc:
                logger.warning("Rejected cookies file path in test_ytdlp_cookies: %s", exc)
                return {
                    "ok": False,
                    "mode": norm_mode,
                    "browser": "",
                    "cookie_count": 0,
                    "youtube_cookie_count": 0,
                    "error_code": "file_missing",
                    "summary": "未找到有效的本地 Cookies 文件。",
                    "hint": "请先点击「浏览」选择导出的 .txt 格式 cookies.txt，或点击「编辑 cookies.txt」粘贴 Netscape 格式内容。",
                }
        else:
            target = Path(workspace_dir) / "cookies.txt"

        if not target.is_file():
            return {
                "ok": False,
                "mode": norm_mode,
                "browser": "",
                "cookie_count": 0,
                "youtube_cookie_count": 0,
                "error_code": "file_missing",
                "summary": f"未找到 Cookies 文件：{target.name}",
                "hint": "请先点击「浏览」选择导出的 cookies.txt，或点击「编辑 cookies.txt」粘贴 Netscape 格式内容。",
            }
        try:
            total, yt_count = _count_netscape_cookies(target)
        except OSError as exc:
            logger.warning("Failed to read cookies file %s: %s", target, exc)
            return {
                "ok": False,
                "mode": norm_mode,
                "browser": "",
                "cookie_count": 0,
                "youtube_cookie_count": 0,
                "error_code": "file_unreadable",
                "summary": "无法读取 Cookies 文件，请检查文件权限或编码格式。",
                "hint": "请检查文件权限或编码格式。",
            }
        if total == 0:
            return {
                "ok": False,
                "mode": norm_mode,
                "browser": "",
                "cookie_count": 0,
                "youtube_cookie_count": 0,
                "error_code": "file_empty",
                "summary": f"Cookies 文件存在但未解析到有效的 Netscape 条目：{target.name}",
                "hint": "请确保使用 Netscape 格式导出（每行 7 列 Tab 分隔，可用 Get cookies.txt LOCALLY 扩展导出）。",
            }
        yt_note = f"（含 {yt_count} 条 YouTube / B 站条目）" if yt_count > 0 else "（未检测到 youtube.com / bilibili.com 域名条目）"
        return {
            "ok": True,
            "mode": norm_mode,
            "browser": "",
            "cookie_count": total,
            "youtube_cookie_count": yt_count,
            "error_code": "",
            "summary": f"Cookies 文件有效：共 {total} 条记录{yt_note}。",
            "hint": "" if yt_count > 0 else "若仍遇 YouTube 403，请在已登录 YouTube 的标签页重新导出 cookies.txt。",
        }

    # norm_mode == "browser"
    safe_spec = _sanitize_browser_cookie_spec(browser)
    if safe_spec is None:
        return {
            "ok": False,
            "mode": "browser",
            "browser": "",
            "cookie_count": 0,
            "youtube_cookie_count": 0,
            "error_code": "invalid_browser",
            "summary": "浏览器名称或 Profile 参数格式不合法。",
            "hint": "示例：firefox、chrome、edge 或 chrome:Profile 1。",
        }

    tools = inspect_local_tools(project_dir, workspace_dir)
    ytdlp_path = next((str(t.get("path") or "") for t in tools if t.get("id") == "ytdlp" and t.get("installed")), "")
    if not ytdlp_path:
        return {
            "ok": False,
            "mode": "browser",
            "browser": safe_spec,
            "cookie_count": 0,
            "youtube_cookie_count": 0,
            "error_code": "ytdlp_missing",
            "summary": "未检测到 yt-dlp 可执行文件，无法测试浏览器 Cookies 读取。",
            "hint": "请先在「设置 → 环境与更新」中安装或更新 yt-dlp。",
        }

    cmd = [
        ytdlp_path,
        "--cookies-from-browser",
        safe_spec,
        "--simulate",
        "--skip-download",
        "http://127.0.0.1:1/",
    ]
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    try:
        proc = subprocess.run(cmd, **kwargs)
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "mode": "browser",
            "browser": safe_spec,
            "cookie_count": 0,
            "youtube_cookie_count": 0,
            "error_code": "timeout",
            "summary": f"读取 {safe_spec} Cookies 超时（>{int(timeout)}s）。",
            "hint": "可能系统正在弹出钥匙串授权窗口，或浏览器数据库体积过大/被锁定。",
        }
    except OSError as exc:
        logger.warning("Failed to launch yt-dlp for browser cookie probe: %s", exc)
        return {
            "ok": False,
            "mode": "browser",
            "browser": safe_spec,
            "cookie_count": 0,
            "youtube_cookie_count": 0,
            "error_code": "exec_failed",
            "summary": "启动 yt-dlp 失败，请检查 yt-dlp 路径配置是否正确。",
            "hint": "请检查 yt-dlp 路径配置是否正确。",
        }

    combined = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    return _classify_browser_cookie_output(safe_spec, combined)


def _download_with_progress(
    url: str,
    dest: Path,
    *,
    proxy_url: str = "",
    github_token: str = "",
    on_progress: Callable[[int, str], None] | None = None,
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    opener = _build_url_opener(proxy_url)
    req = urllib.request.Request(url, headers=_request_headers(github_token))
    try:
        with opener.open(req, timeout=60.0) as resp, part.open("wb") as handle:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            last_pct = -1
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                handle.write(chunk)
                downloaded += len(chunk)
                if total > 0:
                    pct = min(98, int(downloaded * 98 / total))
                    if pct != last_pct and on_progress is not None:
                        last_pct = pct
                        mb_cur = downloaded / (1024 * 1024)
                        mb_tot = total / (1024 * 1024)
                        on_progress(pct, f"下载中 {mb_cur:.1f} / {mb_tot:.1f} MB ({pct}%)")
                elif on_progress is not None and downloaded % (512 * 1024) < 65536:
                    on_progress(50, f"下载中 {downloaded / (1024 * 1024):.1f} MB…")
        part.replace(dest)
    except Exception:
        part.unlink(missing_ok=True)
        raise


def _run_streaming_command(
    cmd: list[str],
    *,
    proxy_url: str = "",
    on_log: Callable[[str], None] | None = None,
) -> int:
    env = dict(os.environ)
    if proxy_url:
        env["HTTP_PROXY"] = proxy_url
        env["HTTPS_PROXY"] = proxy_url
        env["ALL_PROXY"] = proxy_url
    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "env": env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    if on_log is not None:
        on_log("$ " + " ".join(cmd))
    proc = subprocess.Popen(cmd, **kwargs)
    assert proc.stdout is not None
    try:
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            if line and on_log is not None:
                on_log(line)
    finally:
        proc.stdout.close()
    return int(proc.wait())


def _atomic_replace_binary(downloaded_exe: Path, target_exe: Path, verify_arg: str = "--version") -> str:
    """Verify a downloaded executable runs cleanly, then atomically replace target_exe with rollback."""
    check = capture_command([str(downloaded_exe), verify_arg], timeout=10.0)
    if check.returncode != 0:
        downloaded_exe.unlink(missing_ok=True)
        raise RuntimeError(f"下载的可执行文件校验失败（exit={check.returncode}）：{(check.stderr or check.stdout)[:160]}")
    target_exe.parent.mkdir(parents=True, exist_ok=True)
    backup = target_exe.with_suffix(target_exe.suffix + ".bak")
    had_old = target_exe.is_file()
    if had_old:
        backup.unlink(missing_ok=True)
        target_exe.replace(backup)
    try:
        downloaded_exe.replace(target_exe)
        backup.unlink(missing_ok=True)
    except Exception:
        if had_old and backup.is_file() and not target_exe.is_file():
            backup.replace(target_exe)
        raise
    return (check.stdout or check.stderr or "").strip()


def update_or_install_tool(
    tool_id: str,
    project_dir: Path,
    workspace_dir: Path,
    *,
    force_standalone: bool = False,
    on_progress: Callable[[int, str], None] | None = None,
    on_log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Update an existing tool in-place according to its install origin, or install cleanly if missing."""
    if tool_id not in TOOL_SPECS:
        raise ValueError(f"unknown tool: {tool_id}")

    def _emit_prog(pct: int, msg: str) -> None:
        if on_progress is not None:
            on_progress(pct, msg)

    def _emit_log(line: str) -> None:
        if on_log is not None:
            on_log(line)

    config = ProjectConfig.load(project_dir, workspace_dir)
    proxy_url = active_proxy_from_env(config.values)
    github_token = config.get("GITHUB_TOKEN", "").strip()
    channel = (config.get("YTDLP_UPDATE_CHANNEL", "stable") or "stable").strip().lower()
    if channel not in YTDLP_CHANNELS:
        channel = "stable"

    resolved, is_custom = _resolve_tool_path(tool_id, config)
    origin = classify_tool_origin(tool_id, resolved)
    spec = TOOL_SPECS[tool_id]
    _emit_log(f"目标工具：{spec['name']}  |  来源：{ORIGIN_LABELS.get(origin, origin)}  |  路径：{resolved or '未安装'}")

    # ── 1. yt-dlp ──
    if tool_id == "ytdlp":
        use_standalone = force_standalone or origin in {"missing", "managed", "standalone"} or (origin == "pip" and channel == "master")
        if use_standalone:
            _emit_prog(5, f"正在获取 yt-dlp ({channel}) 官方发布信息…")
            info = fetch_latest_release_info("ytdlp", channel=channel, proxy_url=proxy_url, github_token=github_token)
            dl_url = info.get("downloadUrl") or ""
            if not dl_url:
                raise RuntimeError("未找到适合当前系统的 yt-dlp 官方安装包")
            target_exe = (
                Path(resolved)
                if (resolved and origin in {"managed", "standalone"} and not force_standalone)
                else (fallback_tools_dir() / default_binary_for_tool("ytdlp"))
            )
            tmp_exe = target_exe.with_suffix(".new.exe" if os.name == "nt" else ".new")
            _emit_log(f"下载通道 {channel} ({info.get('latestVersion')}) -> {target_exe}")
            _download_with_progress(dl_url, tmp_exe, proxy_url=proxy_url, github_token=github_token, on_progress=_emit_prog)
            if os.name != "nt":
                tmp_exe.chmod(0o755)
            _emit_prog(99, "正在校验可执行文件并替换…")
            ver_out = _atomic_replace_binary(tmp_exe, target_exe, "--version")
            new_ver = _parse_version_output("ytdlp", ver_out)
            _emit_log(f"yt-dlp 独立版就绪：{new_ver} ({target_exe})")
            _emit_prog(100, f"已就绪：{new_ver}")
            return {
                "ok": True,
                "toolId": tool_id,
                "path": str(target_exe),
                "version": new_ver,
                "switchedStandalone": bool(force_standalone or (origin == "pip" and channel == "master")),
                "envKey": env_key_for_tool("ytdlp"),
                "message": f"yt-dlp 已更新至 {new_ver} ({channel})",
            }

        if origin == "pip" and resolved:
            py_exe = _sibling_python_for_pip(Path(resolved))
            if not py_exe:
                raise RuntimeError("未找到对应 Python 解释器，建议改用官方独立版 yt-dlp.exe")
            _emit_prog(15, f"正在通过 pip 原地升级 yt-dlp ({channel})…")
            cmd = [py_exe, "-m", "pip", "install", "-U"]
            if channel == "nightly":
                cmd.append("--pre")
            cmd.append("yt-dlp")
            rc = _run_streaming_command(cmd, proxy_url=proxy_url, on_log=_emit_log)
            if rc != 0:
                raise RuntimeError(f"pip 升级失败 (exit={rc})")
            new_ver = probe_local_version("ytdlp", resolved)
            _emit_prog(100, f"已更新至 {new_ver}")
            return {"ok": True, "toolId": tool_id, "path": resolved, "version": new_ver, "message": f"yt-dlp (pip) 已升级至 {new_ver}"}

        if origin == "winget":
            _emit_prog(15, "正在通过 WinGet 原地升级 yt-dlp…")
            rc = _run_streaming_command(
                ["winget", "upgrade", "--id", spec["winget_id"], "-e", "--accept-source-agreements", "--accept-package-agreements"],
                proxy_url=proxy_url,
                on_log=_emit_log,
            )
            if rc != 0:
                raise RuntimeError(f"WinGet 升级返回 {rc}，可点击「改用独立版」直接从 GitHub 获取最新通道")
            new_path, _ = _resolve_tool_path("ytdlp", config)
            new_ver = probe_local_version("ytdlp", new_path)
            _emit_prog(100, f"已就绪：{new_ver}")
            return {"ok": True, "toolId": tool_id, "path": new_path or "", "version": new_ver, "message": f"yt-dlp 已升级至 {new_ver}"}

        if origin == "scoop":
            _emit_prog(15, "正在通过 Scoop 原地升级 yt-dlp…")
            rc = _run_streaming_command(["scoop", "update", spec["scoop_pkg"]], proxy_url=proxy_url, on_log=_emit_log)
            if rc != 0:
                raise RuntimeError(f"Scoop 升级失败 (exit={rc})")
            new_ver = probe_local_version("ytdlp", resolved)
            _emit_prog(100, f"已就绪：{new_ver}")
            return {"ok": True, "toolId": tool_id, "path": resolved or "", "version": new_ver, "message": f"yt-dlp 已升级至 {new_ver}"}

    # ── 2. FFmpeg / ffprobe ──
    if tool_id == "ffmpeg":
        if origin == "winget" and not force_standalone:
            _emit_prog(15, "正在通过 WinGet 原地升级 Gyan.FFmpeg…")
            rc = _run_streaming_command(
                ["winget", "upgrade", "--id", spec["winget_id"], "-e", "--accept-source-agreements", "--accept-package-agreements"],
                proxy_url=proxy_url,
                on_log=_emit_log,
            )
            new_path, _ = _resolve_tool_path("ffmpeg", config)
            new_ver = probe_local_version("ffmpeg", new_path)
            if rc != 0:
                _emit_log(f"WinGet 退出码 {rc}（若已是最新版或受限，属于正常现象）")
            _emit_prog(100, f"当前版本：{new_ver or '已处理'}")
            return {"ok": True, "toolId": tool_id, "path": new_path or "", "version": new_ver, "message": f"FFmpeg 已检查/升级：{new_ver}"}

        if origin == "scoop" and not force_standalone:
            _emit_prog(15, "正在通过 Scoop 原地升级 FFmpeg…")
            rc = _run_streaming_command(["scoop", "update", "ffmpeg"], proxy_url=proxy_url, on_log=_emit_log)
            if rc != 0:
                raise RuntimeError(f"Scoop 升级 FFmpeg 失败 (exit={rc})")
            new_ver = probe_local_version("ffmpeg", resolved)
            _emit_prog(100, f"当前版本：{new_ver}")
            return {"ok": True, "toolId": tool_id, "path": resolved or "", "version": new_ver, "message": f"FFmpeg 已升级至 {new_ver}"}

        # Missing or managed: try WinGet install on Windows if missing & not force_standalone, fallback to official Gyan.dev zip
        if origin == "missing" and not force_standalone and os.name == "nt" and shutil.which("winget"):
            _emit_prog(15, "正在通过 WinGet 安装官方推荐的 Gyan.FFmpeg…")
            rc = _run_streaming_command(
                ["winget", "install", "--id", spec["winget_id"], "-e", "--accept-source-agreements", "--accept-package-agreements"],
                proxy_url=proxy_url,
                on_log=_emit_log,
            )
            new_path, _ = _resolve_tool_path("ffmpeg", config)
            if rc == 0 and new_path:
                new_ver = probe_local_version("ffmpeg", new_path)
                _emit_prog(100, f"已安装：{new_ver}")
                return {"ok": True, "toolId": tool_id, "path": new_path, "version": new_ver, "message": f"FFmpeg 已安装：{new_ver}"}
            _emit_log("WinGet 安装未就绪，自动回退至官方 Gyan.dev 压缩包下载…")

        _emit_prog(5, "正在获取 FFmpeg 官方发布包…")
        info = fetch_latest_release_info("ffmpeg", proxy_url=proxy_url, github_token=github_token)
        dl_url = info.get("downloadUrl") or "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
        bin_dir = (Path(resolved).parent if (resolved and origin == "managed") else (fallback_tools_dir() / "ffmpeg" / "bin"))
        zip_path = fallback_tools_dir() / "ffmpeg-release.zip"
        _emit_log(f"下载 FFmpeg ({info.get('latestVersion')}) -> {bin_dir}")
        _download_with_progress(dl_url, zip_path, proxy_url=proxy_url, github_token=github_token, on_progress=_emit_prog)
        _emit_prog(98, "正在解压 ffmpeg.exe 与 ffprobe.exe…")
        bin_dir.mkdir(parents=True, exist_ok=True)
        extracted_ffmpeg: Path | None = None
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                for member in zf.namelist():
                    base = Path(member).name.lower()
                    if base in {"ffmpeg.exe", "ffprobe.exe"}:
                        tmp_out = bin_dir / f"{base}.new"
                        with zf.open(member) as src, tmp_out.open("wb") as dst:
                            shutil.copyfileobj(src, dst)
                        target_bin = bin_dir / base
                        if base == "ffmpeg.exe":
                            _atomic_replace_binary(tmp_out, target_bin, "-version")
                            extracted_ffmpeg = target_bin
                        else:
                            tmp_out.replace(target_bin)
        except zipfile.BadZipFile as exc:
            raise RuntimeError(f"FFmpeg 压缩包损坏，请检查网络或代理后重试：{exc}") from exc
        finally:
            zip_path.unlink(missing_ok=True)
        if not extracted_ffmpeg or not extracted_ffmpeg.is_file():
            raise RuntimeError("解压后的压缩包内未找到 ffmpeg.exe")
        new_ver = probe_local_version("ffmpeg", str(extracted_ffmpeg))
        _emit_prog(100, f"已就绪：{new_ver}")
        return {"ok": True, "toolId": tool_id, "path": str(extracted_ffmpeg), "version": new_ver, "message": f"FFmpeg 已更新至 {new_ver}"}

    # ── 3. Deno (JS Runtime) ──
    if tool_id == "deno":
        if resolved and origin not in {"missing", "winget", "scoop"} and not force_standalone:
            _emit_prog(15, "正在执行 deno upgrade 原地升级…")
            rc = _run_streaming_command([resolved, "upgrade"], proxy_url=proxy_url, on_log=_emit_log)
            if rc == 0:
                new_ver = probe_local_version("deno", resolved)
                _emit_prog(100, f"已升级至 {new_ver}")
                return {"ok": True, "toolId": tool_id, "path": resolved, "version": new_ver, "message": f"Deno 已升级至 {new_ver}"}
            _emit_log("deno upgrade 未成功，尝试直接拉取 GitHub 官方压缩包…")
        elif origin == "winget" and not force_standalone:
            _emit_prog(15, "正在通过 WinGet 原地升级 Deno…")
            rc = _run_streaming_command(
                ["winget", "upgrade", "--id", spec["winget_id"], "-e", "--accept-source-agreements", "--accept-package-agreements"],
                proxy_url=proxy_url,
                on_log=_emit_log,
            )
            if rc == 0:
                new_ver = probe_local_version("deno", resolved)
                _emit_prog(100, f"已升级至 {new_ver}")
                return {"ok": True, "toolId": tool_id, "path": resolved or "", "version": new_ver, "message": f"Deno 已升级至 {new_ver}"}

        _emit_prog(5, "正在获取 Deno 官方发布包…")
        info = fetch_latest_release_info("deno", proxy_url=proxy_url, github_token=github_token)
        dl_url = info.get("downloadUrl") or ""
        if not dl_url:
            raise RuntimeError("未找到适合当前系统的 Deno 官方压缩包")
        # Install directly into Deno's official default directory (~/.deno/bin/deno.exe)
        target_exe = Path(resolved) if (resolved and origin in {"deno_official", "managed"}) else (deno_official_bin_dir() / default_binary_for_tool("deno"))
        zip_path = target_exe.parent / "deno-download.zip"
        _emit_log(f"下载 Deno {info.get('latestVersion')} -> {target_exe}")
        _download_with_progress(dl_url, zip_path, proxy_url=proxy_url, github_token=github_token, on_progress=_emit_prog)
        _emit_prog(98, "正在解压并校验 deno…")
        tmp_exe = target_exe.with_suffix(".new.exe" if os.name == "nt" else ".new")
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                member = next((m for m in zf.namelist() if Path(m).name.lower() in {"deno.exe", "deno"}), None)
                if not member:
                    raise RuntimeError("Deno 压缩包中未找到可执行文件")
                with zf.open(member) as src, tmp_exe.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
        except zipfile.BadZipFile as exc:
            raise RuntimeError(f"Deno 压缩包损坏，请检查网络或代理后重试：{exc}") from exc
        finally:
            zip_path.unlink(missing_ok=True)
        if os.name != "nt":
            tmp_exe.chmod(0o755)
        ver_out = _atomic_replace_binary(tmp_exe, target_exe, "--version")
        new_ver = _parse_version_output("deno", ver_out)
        _emit_prog(100, f"已就绪：{new_ver}")
        return {"ok": True, "toolId": tool_id, "path": str(target_exe), "version": new_ver, "message": f"Deno 已安装/更新至 {new_ver}"}

    # ── 4. mpv ──
    if tool_id == "mpv":
        if origin == "scoop":
            _emit_prog(15, "正在通过 Scoop 原地升级 mpv…")
            rc = _run_streaming_command(["scoop", "update", "mpv"], proxy_url=proxy_url, on_log=_emit_log)
            if rc != 0:
                raise RuntimeError(f"Scoop 升级 mpv 失败 (exit={rc})")
            new_ver = probe_local_version("mpv", resolved)
            _emit_prog(100, f"已升级至 {new_ver}")
            return {"ok": True, "toolId": tool_id, "path": resolved or "", "version": new_ver, "message": f"mpv 已升级至 {new_ver}"}

        if os.name == "nt" and shutil.which("winget"):
            action = "upgrade" if origin == "winget" else "install"
            _emit_prog(15, f"正在通过 WinGet {'升级' if action == 'upgrade' else '安装'} mpv…")
            rc = _run_streaming_command(
                ["winget", action, "--id", spec["winget_id"], "-e", "--accept-source-agreements", "--accept-package-agreements"],
                proxy_url=proxy_url,
                on_log=_emit_log,
            )
            new_path, _ = _resolve_tool_path("mpv", config)
            new_ver = probe_local_version("mpv", new_path)
            if rc != 0 and not new_path:
                raise RuntimeError(f"WinGet 安装 mpv 失败 (exit={rc})，可手动下载后在右侧选择 mpv.exe 路径")
            _emit_prog(100, f"已就绪：{new_ver or 'OK'}")
            return {"ok": True, "toolId": tool_id, "path": new_path or "", "version": new_ver, "message": f"mpv 已就绪：{new_ver or new_path}"}

        raise RuntimeError("当前环境未检测到 WinGet/Scoop，请手动下载 mpv 后在右侧选择可执行文件路径")

    raise RuntimeError(f"不支持更新的工具：{tool_id}")
