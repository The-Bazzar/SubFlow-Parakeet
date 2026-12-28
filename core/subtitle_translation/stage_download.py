"""Video download stage: yt-dlp argument building, cache reuse, and thumbnail trimming."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import unicodedata
import urllib.parse
import uuid
from pathlib import Path

from .config import ProjectConfig
from .events import emit_artifact, emit_stage_finish, emit_stage_progress, emit_stage_start
from .facade_compat import resolve_module_compat
from .process import capture_command, run_command
from .project_logging import log
from .stage_common import (
    VIDEO_EXTENSIONS,
    StageResult,
    _resolve_optional_binary,
    _run_failed,
)

_STAGES_MODULE = "subtitle_translation.stages"
_ORIG_CAPTURE_COMMAND = capture_command
_ORIG_RUN_COMMAND = run_command
_ORIG_RESOLVE_OPTIONAL_BINARY = _resolve_optional_binary

_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_ORIGINAL_VIDEO_SEARCH_ORDER = (".mkv", ".mp4", ".webm", ".m4v", ".mov", ".flv", ".avi")


def _safe_folder_name(title: str) -> str:
    name = unicodedata.normalize("NFKD", title)
    name = re.sub(r"[\u2018\u2019\u201a\u201b\u2032\u02bc]", "", name)
    name = re.sub(r"[\u201c\u201d\u201e\u201f\u2033]", "", name)
    name = re.sub(r"[\u2010-\u2015]", "-", name)
    name = re.sub(r"[^\w. -]+", "_", name, flags=re.UNICODE)
    name = re.sub(r"[\\/:*?\"<>|]", "_", name)
    name = re.sub(r"\s+", " ", name)
    name = re.sub(r"_+", "_", name).strip(" ._")
    return name or "video"


def _ytdlp_cookie_args(config: ProjectConfig) -> list[str]:
    mode = (config.get("YTDLP_COOKIES_MODE", "auto") or "auto").strip().lower()
    if mode == "none":
        return []
    if mode == "browser":
        browser = (config.get("YTDLP_COOKIES_BROWSER", "chrome") or "chrome").strip()
        return ["--cookies-from-browser", browser] if browser else []
    if mode == "file":
        custom = config.get("YTDLP_COOKIES_FILE", "").strip()
        if custom:
            p = Path(custom).expanduser()
            if p.is_file():
                return ["--cookies", str(p.resolve())]
    cookies = config.output_dir / "cookies.txt"
    return ["--cookies", str(cookies)] if cookies.is_file() else []


def _ytdlp_network_and_runtime_args(config: ProjectConfig) -> list[str]:
    resolve_opt = resolve_module_compat(
        _STAGES_MODULE,
        "_resolve_optional_binary",
        _resolve_optional_binary,
        _ORIG_RESOLVE_OPTIONAL_BINARY,
    )
    args: list[str] = []
    if config.flag("YTDLP_PROXY_ENABLED", False):
        proxy = config.get("YTDLP_PROXY", "").strip()
        if proxy:
            args.extend(["--proxy", proxy])
    js_rt = (config.get("YTDLP_JS_RUNTIME", "auto") or "auto").strip().lower()
    if js_rt == "deno":
        deno_bin = resolve_opt(config, "DENO_PATH_WIN" if os.name == "nt" else "DENO_PATH_LINUX", "deno")
        args.extend(["--js-runtimes", f"deno:{deno_bin}" if deno_bin else "deno"])
    elif js_rt == "node":
        node_bin = shutil.which("node")
        args.extend(["--js-runtimes", f"node:{node_bin}" if node_bin else "node"])
    elif js_rt == "auto":
        deno_bin = resolve_opt(config, "DENO_PATH_WIN" if os.name == "nt" else "DENO_PATH_LINUX", "deno")
        if deno_bin:
            args.extend(["--js-runtimes", f"deno:{deno_bin}"])
    return args


def _ytdlp_download_tuning_args(config: ProjectConfig) -> tuple[list[str], str | None]:
    """Build optional concurrency, format-sort, ffmpeg-location, rate-limit, SponsorBlock & extra args."""
    resolve_opt = resolve_module_compat(
        _STAGES_MODULE,
        "_resolve_optional_binary",
        _resolve_optional_binary,
        _ORIG_RESOLVE_OPTIONAL_BINARY,
    )
    args: list[str] = []
    ffmpeg_bin = resolve_opt(config, "FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "ffmpeg")
    if ffmpeg_bin and "ffmpeg" in Path(ffmpeg_bin).name.lower():
        args.extend(["--ffmpeg-location", str(Path(ffmpeg_bin).parent)])

    raw_n = config.get("YTDLP_CONCURRENT_FRAGMENTS", "").strip()
    if raw_n:
        try:
            n_val = int(raw_n)
            if n_val > 1:
                args.extend(["-N", str(min(32, n_val))])
        except ValueError:
            pass

    sort_terms: list[str] = []
    max_res = config.get("YTDLP_MAX_RESOLUTION", "").strip()
    if max_res.isdigit() and int(max_res) > 0:
        sort_terms.append(f"res:{int(max_res)}")
    vcodec = config.get("YTDLP_PREFERRED_VCODEC", "").strip().lower()
    vcodec_map = {"av1": "vcodec:av01", "vp9": "vcodec:vp9.2", "h264": "vcodec:h264"}
    if vcodec in vcodec_map:
        sort_terms.append(vcodec_map[vcodec])
    if sort_terms:
        args.extend(["-S", ",".join(sort_terms)])

    rate_limit = config.get("YTDLP_RATE_LIMIT", "").strip()
    if rate_limit:
        args.extend(["-r", rate_limit])

    sb_mode = (config.get("YTDLP_SPONSORBLOCK_MODE", "remove") or "remove").strip().lower()
    sb_cats = (config.get("YTDLP_SPONSORBLOCK_CATEGORIES", "sponsor,selfpromo") or "sponsor,selfpromo").strip()
    if sb_mode == "remove" and sb_cats:
        args.extend(["--sponsorblock-remove", sb_cats])
    elif sb_mode == "mark" and sb_cats:
        args.extend(["--sponsorblock-mark", sb_cats])

    raw_extra = config.get("YTDLP_EXTRA_ARGS_JSON", "").strip()
    if raw_extra:
        try:
            parsed = json.loads(raw_extra)
            if not isinstance(parsed, list) or any(not isinstance(item, str) for item in parsed):
                return [], "YTDLP_EXTRA_ARGS_JSON must be a JSON array of strings"
            args.extend(item for item in parsed if item)
        except ValueError as exc:
            return [], f"invalid YTDLP_EXTRA_ARGS_JSON: {exc}"
    return args, None


def trim_letterbox_thumbnail(image_path: Path) -> bool:
    """Trim 4:3 YouTube letterbox black bars to 16:9 when top/bottom strips are strictly uniform black."""
    if not image_path.is_file():
        return False
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return False
    try:
        with Image.open(image_path) as raw:
            img = ImageOps.exif_transpose(raw).convert("RGB")
        width, height = img.size
        if height <= 0 or width <= 0:
            return False
        aspect = width / height
        if not (1.30 < aspect < 1.40):
            return False
        margin = round((height - width * 9.0 / 16.0) / 2.0)
        if margin <= 0 or margin * 2 >= height:
            return False
        top_bytes = img.crop((0, 0, width, margin)).tobytes()
        bot_bytes = img.crop((0, height - margin, width, height)).tobytes()
        bar_bytes = top_bytes + bot_bytes
        if not bar_bytes:
            return False
        n_pixels = len(bar_bytes) // 3
        bright_pixels = sum(
            1
            for i in range(0, len(bar_bytes), 3)
            if max(bar_bytes[i], bar_bytes[i + 1], bar_bytes[i + 2]) > 40
        )
        mean_bar = sum(bar_bytes) / len(bar_bytes)
        if (bright_pixels / n_pixels) >= 0.001 or mean_bar >= 12.0:
            return False
        mid_bytes = img.crop((0, margin, width, height - margin)).tobytes()
        if not mid_bytes or (sum(mid_bytes) / len(mid_bytes)) < 12.0:
            return False
        cropped = img.crop((0, margin, width, height - margin))
        tmp_path = image_path.with_name(f".{image_path.stem}.{uuid.uuid4().hex}.png")
        try:
            cropped.save(tmp_path, format="PNG")
            tmp_path.replace(image_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink()
        log("INFO", f"Trimmed 4:3 letterbox bars from thumbnail: {image_path.name} ({width}x{height} -> {cropped.width}x{cropped.height})")
        return True
    except (OSError, ValueError):
        return False


def _extract_youtube_video_id(url: str) -> str | None:
    """Extract canonical 11-character YouTube video ID from standard watch/shorts/youtu.be URLs."""
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("m."):
        host = host[2:]
    if host == "youtu.be":
        cand = parsed.path.strip("/").split("/", 1)[0]
        return cand if _YOUTUBE_ID_RE.match(cand) else None
    if host in {"youtube.com", "youtube-nocookie.com"}:
        parts = [p for p in parsed.path.split("/") if p]
        if parts and parts[0] == "watch":
            vid = urllib.parse.parse_qs(parsed.query).get("v", [""])[0].strip()
            return vid if _YOUTUBE_ID_RE.match(vid) else None
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live", "v"}:
            cand = parts[1].strip()
            return cand if _YOUTUBE_ID_RE.match(cand) else None
    return None


def _normalize_compare_url(url: str) -> str:
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
    except ValueError:
        return (url or "").strip()
    if not parsed.scheme or not parsed.netloc:
        return (url or "").strip().rstrip("/")
    path = parsed.path.rstrip("/")
    normalized = parsed._replace(
        scheme=parsed.scheme.lower(),
        netloc=parsed.netloc.lower(),
        path=path,
        fragment="",
    )
    return urllib.parse.urlunparse(normalized)


def _find_existing_original_video(folder: Path, folder_name: str) -> Path | None:
    """Return an existing non-empty `<folder_name>.original.<ext>` across all supported video extensions."""
    for ext in _ORIGINAL_VIDEO_SEARCH_ORDER:
        candidate = folder / f"{folder_name}.original{ext}"
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate
        except OSError:
            continue
    return None


def _info_json_matches_url(info_path: Path, target_url: str, yt_id: str | None) -> bool:
    """Fast check whether a yt-dlp `.info.json` belongs to the requested video URL."""
    try:
        with info_path.open("rb") as fh:
            head = fh.read(4096)
    except OSError:
        return False

    if yt_id:
        id_tokens = (
            f'"id": "{yt_id}"'.encode(),
            f'"id":"{yt_id}"'.encode(),
        )
        if not any(tok in head for tok in id_tokens):
            return False

    try:
        raw_text = info_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False

    norm_target = _normalize_compare_url(target_url)
    if not yt_id and norm_target and norm_target.split("://", 1)[-1].lower() not in raw_text.lower():
        return False

    try:
        payload = json.loads(raw_text)
    except (ValueError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict):
        return False

    if yt_id:
        info_id = str(payload.get("id") or "").strip()
        extractor = str(payload.get("extractor_key") or payload.get("extractor") or "").lower()
        webpage = str(payload.get("webpage_url") or payload.get("original_url") or "")
        if info_id == yt_id and ("youtube" in extractor or _extract_youtube_video_id(webpage) == yt_id):
            return True

    for key in ("webpage_url", "original_url"):
        val = str(payload.get(key) or "").strip()
        if val and _normalize_compare_url(val) == norm_target:
            return True
    return False


def _find_cached_download_for_url(output_dir: Path, url: str) -> Path | None:
    """Locate an already-downloaded project folder for `url` without invoking yt-dlp."""
    root = Path(output_dir)
    if not root.is_dir():
        return None
    yt_id = _extract_youtube_video_id(url)
    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        return None

    for folder in entries:
        if not folder.is_dir():
            continue
        folder_name = folder.name
        existing_video = _find_existing_original_video(folder, folder_name)
        if existing_video is None:
            continue
        info_path = folder / f"{folder_name}.info.json"
        if not info_path.is_file():
            continue
        if _info_json_matches_url(info_path, url, yt_id):
            return existing_video
    return None


def download_video(url: str, config: ProjectConfig) -> StageResult:
    started = time.monotonic()
    emit_stage_start("download", detail="检查本地下载缓存…")
    result = _download_video_impl(url, config)
    elapsed = time.monotonic() - started
    if result.success:
        render_video = result.outputs.get("render_video", "")
        if render_video:
            emit_artifact("OUTPUT_VIDEO", render_video, stage="download")
        emit_stage_finish("download", status="done", elapsed_sec=elapsed, detail=Path(render_video).name if render_video else "")
    else:
        detail = result.diagnostics[0] if result.diagnostics else "download failed"
        emit_stage_finish("download", status="failed", elapsed_sec=elapsed, detail=detail)
    return result


def _download_video_impl(url: str, config: ProjectConfig) -> StageResult:
    run_fn = resolve_module_compat(_STAGES_MODULE, "run_command", run_command, _ORIG_RUN_COMMAND)
    capture_fn = resolve_module_compat(_STAGES_MODULE, "capture_command", capture_command, _ORIG_CAPTURE_COMMAND)

    cached_video = _find_cached_download_for_url(config.output_dir, url)
    if cached_video is not None:
        log("INFO", f"Reusing already downloaded video (skipping yt-dlp): {cached_video.name}", stage="download")
        emit_stage_progress("download", 95, detail=f"复用已有原片：{cached_video.name[:40]}")
        return StageResult.ok(render_video=str(cached_video.resolve()))

    ytdlp = config.resolve_tool("YTDLP_PATH_WIN" if os.name == "nt" else "YTDLP_PATH_LINUX", "yt-dlp")
    if not ytdlp:
        return StageResult.fail(127, "yt-dlp command not found")
    cookie_args = _ytdlp_cookie_args(config)
    net_args = _ytdlp_network_and_runtime_args(config)
    tuning_args, tuning_err = _ytdlp_download_tuning_args(config)
    if tuning_err:
        return StageResult.fail(2, tuning_err)
    emit_stage_progress("download", 1, detail="清理 yt-dlp 缓存…")
    cache_result = run_fn([ytdlp, "--rm-cache-dir"], cwd=config.output_dir, label="yt-dlp cache cleanup")
    failed = _run_failed(cache_result, "yt-dlp cache cleanup")
    if failed:
        return failed
    log("INFO", "Resolving video title via yt-dlp...", stage="download")
    emit_stage_progress("download", 2, detail="解析视频标题…")
    title_result = capture_fn(
        [ytdlp, "--no-playlist", *net_args, *cookie_args, "--get-title", url],
        cwd=config.output_dir,
        timeout=90,
    )
    if title_result.returncode != 0:
        err_lines = [
            line.strip()
            for line in (title_result.stderr or title_result.stdout or "").splitlines()
            if line.strip()
        ]
        detail = next((line for line in reversed(err_lines) if line.startswith("ERROR:")), err_lines[-1] if err_lines else "")
        message = f"failed to get video title ({detail})" if detail else "failed to get video title"
        return StageResult.fail(title_result.returncode, message, title_result.args)
    title_lines = [line.strip() for line in title_result.stdout.splitlines() if line.strip()]
    if not title_lines:
        return StageResult.fail(1, "yt-dlp returned an empty video title", title_result.args)
    folder_name = _safe_folder_name(title_lines[-1])
    log("INFO", f"Resolved video title: {folder_name}", stage="download")
    emit_stage_progress("download", 4, detail=f"开始下载：{folder_name[:40]}")
    folder = config.output_dir / folder_name
    folder.mkdir(parents=True, exist_ok=True)
    existing = _find_existing_original_video(folder, folder_name)
    common = ["--no-playlist", "-o", str(folder / f"{folder_name}.%(ext)s"), *net_args, *cookie_args]
    if existing is not None:
        ytdlp_args = common + [
            "--skip-download",
            "--write-thumbnail",
            "--convert-thumbnails",
            "png",
            "--write-info-json",
            "--write-description",
            "--no-mtime",
            "--print-to-file",
            "tags",
            str(folder / f"{folder_name}.tags.txt"),
            url,
        ]
        render_video = existing
    else:
        ytdlp_args = common + [
            "--newline",
            "--embed-metadata",
            "--embed-thumbnail",
            "--write-thumbnail",
            "--convert-thumbnails",
            "png",
            "--write-info-json",
            "--write-description",
            "--no-mtime",
            *tuning_args,
            "--print-to-file",
            "tags",
            str(folder / f"{folder_name}.tags.txt"),
            url,
        ]
        render_video = None
    result = run_fn([ytdlp, *ytdlp_args], cwd=config.output_dir, label="yt-dlp")
    failed = _run_failed(result, "yt-dlp")
    if failed:
        return failed
    if render_video is None:
        for extension in VIDEO_EXTENSIONS:
            candidate = folder / f"{folder_name}{extension}"
            if candidate.is_file():
                render_video = candidate
                break
        if render_video is None:
            return StageResult.fail(1, f"downloaded video not found in {folder}")
        destination = folder / f"{folder_name}.original{render_video.suffix}"
        if destination.exists():
            destination.unlink()
        render_video.replace(destination)
        render_video = destination
    trim_letterbox_thumbnail(folder / f"{folder_name}.png")
    return StageResult.ok(render_video=str(render_video.resolve()))
