from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import unicodedata
import urllib.parse
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Sequence

from .audio_select import resolve_audio_selection
from .config import ProjectConfig
from .hdr_ass import build_hdr_burn_ass, ffmpeg_color_passthrough_args, is_hdr_video, probe_video_stream
from .process import CommandResult, capture_command, child_environment, run_command
from .project_logging import log, logged_stage


@dataclass(frozen=True)
class StageResult:
    success: bool
    exit_code: int = 0
    outputs: Mapping[str, str] = field(default_factory=dict)
    diagnostics: tuple[str, ...] = ()
    command: tuple[str, ...] = ()

    @classmethod
    def ok(cls, **outputs: str) -> "StageResult":
        return cls(True, 0, outputs)

    @classmethod
    def fail(cls, exit_code: int, detail: str, command: Sequence[str] = ()) -> "StageResult":
        return cls(False, exit_code or 1, {}, (detail,), tuple(command))


VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".flv", ".avi", ".mov", ".m4v")


def _config_from_args(args: argparse.Namespace) -> ProjectConfig:
    return ProjectConfig.load(getattr(args, "project_dir", None))


def _absolute(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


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


def _run_failed(result: CommandResult, label: str) -> StageResult | None:
    if result.returncode == 0:
        return None
    return StageResult.fail(result.returncode, f"{label} failed with exit code {result.returncode}", result.args)


def _resolve_optional_binary(config: ProjectConfig, env_key: str, binary_name: str) -> str | None:
    """Resolve an auxiliary binary (ffmpeg / deno / node) safely without breaking mocked resolve_tool tests."""
    from .config import resolve_standard_tool_candidates

    configured = config.get(env_key, "").strip()
    if configured:
        cand = Path(configured).expanduser()
        if cand.is_file():
            return str(cand.resolve())
        if cand.is_dir():
            exe = f"{binary_name}.exe" if os.name == "nt" else binary_name
            for sub in (cand / exe, cand / "bin" / exe):
                if sub.is_file():
                    return str(sub.resolve())
        found_cfg = shutil.which(configured)
        if found_cfg:
            return found_cfg
    found = shutil.which(binary_name)
    if found:
        return found
    for fallback in resolve_standard_tool_candidates(binary_name):
        if fallback.is_file():
            return str(fallback.resolve())
    return None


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
    args: list[str] = []
    if config.flag("YTDLP_PROXY_ENABLED", False):
        proxy = config.get("YTDLP_PROXY", "").strip()
        if proxy:
            args.extend(["--proxy", proxy])
    js_rt = (config.get("YTDLP_JS_RUNTIME", "auto") or "auto").strip().lower()
    if js_rt == "deno":
        deno_bin = _resolve_optional_binary(config, "DENO_PATH_WIN" if os.name == "nt" else "DENO_PATH_LINUX", "deno")
        args.extend(["--js-runtimes", f"deno:{deno_bin}" if deno_bin else "deno"])
    elif js_rt == "node":
        node_bin = shutil.which("node")
        args.extend(["--js-runtimes", f"node:{node_bin}" if node_bin else "node"])
    elif js_rt == "auto":
        deno_bin = _resolve_optional_binary(config, "DENO_PATH_WIN" if os.name == "nt" else "DENO_PATH_LINUX", "deno")
        if deno_bin:
            args.extend(["--js-runtimes", f"deno:{deno_bin}"])
    return args


def _ytdlp_download_tuning_args(config: ProjectConfig) -> tuple[list[str], str | None]:
    """Build optional concurrency, format-sort, ffmpeg-location, rate-limit, SponsorBlock & extra args."""
    args: list[str] = []
    ffmpeg_bin = _resolve_optional_binary(config, "FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "ffmpeg")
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
        # Protect solid-black art thumbnails from being cropped blindly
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


_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_ORIGINAL_VIDEO_SEARCH_ORDER = (".mkv", ".mp4", ".webm", ".m4v", ".mov", ".flv", ".avi")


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
            f'"id": "{yt_id}"'.encode("utf-8"),
            f'"id":"{yt_id}"'.encode("utf-8"),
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
    cached_video = _find_cached_download_for_url(config.output_dir, url)
    if cached_video is not None:
        log("INFO", f"Reusing already downloaded video (skipping yt-dlp): {cached_video.name}", stage="download")
        return StageResult.ok(render_video=str(cached_video.resolve()))

    ytdlp = config.resolve_tool("YTDLP_PATH_WIN" if os.name == "nt" else "YTDLP_PATH_LINUX", "yt-dlp")
    if not ytdlp:
        return StageResult.fail(127, "yt-dlp command not found")
    cookie_args = _ytdlp_cookie_args(config)
    net_args = _ytdlp_network_and_runtime_args(config)
    tuning_args, tuning_err = _ytdlp_download_tuning_args(config)
    if tuning_err:
        return StageResult.fail(2, tuning_err)
    cache_result = run_command([ytdlp, "--rm-cache-dir"], cwd=config.output_dir, label="yt-dlp cache cleanup")
    failed = _run_failed(cache_result, "yt-dlp cache cleanup")
    if failed:
        return failed
    title_result = capture_command([ytdlp, *net_args, *cookie_args, "--get-title", url], cwd=config.output_dir)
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
    folder = config.output_dir / folder_name
    folder.mkdir(parents=True, exist_ok=True)
    existing = _find_existing_original_video(folder, folder_name)
    common = ["-o", str(folder / f"{folder_name}.%(ext)s"), *net_args, *cookie_args]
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
    result = run_command([ytdlp, *ytdlp_args], cwd=config.output_dir, label="yt-dlp")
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


def _has_nvidia() -> bool:
    nvidia = shutil.which("nvidia-smi")
    if not nvidia:
        return False
    return capture_command([nvidia, "-L"]).returncode == 0


def _has_encoder(ffmpeg: str, encoder: str) -> bool:
    result = capture_command([ffmpeg, "-hide_banner", "-encoders"])
    return result.returncode == 0 and encoder in result.stdout


_FASTSTART_EXTS = frozenset({".mp4", ".m4v", ".mov"})


def escape_ffmpeg_filter_path(path: str | Path) -> str:
    """Escape a local filesystem path for single-quoted FFmpeg filter options (e.g. ass='...')."""
    text = str(path).replace("\\", "/")
    text = text.replace(":", "\\:")
    text = text.replace("[", "\\[").replace("]", "\\]")
    text = text.replace("'", "'\\\\\\''")
    return text


def _prepare_args(
    input_path: Path,
    output_path: Path,
    video_args: Sequence[str],
    *,
    audio_codec: str = "aac",
    audio_map: str = "0:a:0?",
    audio_filter: str = "[0:a]",
) -> list[str]:
    base = [
        "-hide_banner",
        "-stats",
        "-i",
        str(input_path),
        "-pix_fmt",
        "yuv420p",
        *video_args,
    ]
    ac = (audio_codec or "aac").strip().lower()
    if ac == "copy":
        base.extend(["-map", "0:v:0", "-map", audio_map, "-c:a", "copy"])
    elif ac == "flac":
        base.extend([
            "-filter_complex",
            f"{audio_filter}aresample=async=1:out_sample_fmt=s16[aout]",
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:a",
            "flac",
        ])
    else:
        base.extend([
            "-filter_complex",
            f"{audio_filter}aresample=async=1:out_sample_fmt=s16[aout]",
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
        ])
    base.extend(["-map_metadata", "-1"])
    if output_path.suffix.lower() in _FASTSTART_EXTS:
        base.extend(["-movflags", "+faststart"])
    base.extend(["-y", str(output_path)])
    return base


@logged_stage("prepare_video")
def prepare_video(original_video: str | Path, config: ProjectConfig, *, reuse_existing: bool = True) -> StageResult:
    original = _absolute(original_video)
    if not original.is_file():
        return StageResult.fail(1, f"original video not found: {original}")
    ffmpeg = config.resolve_tool("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "ffmpeg")
    if not ffmpeg:
        return StageResult.fail(127, "ffmpeg command not found")
    base = original.stem[:-9] if original.stem.endswith(".original") else original.stem
    output = original.with_name(f"{base}.mkv")
    if output.resolve() == original.resolve():
        return StageResult.fail(1, "prepared video would overwrite the original video")
    if reuse_existing and output.is_file():
        try:
            out_stat = output.stat()
            orig_stat = original.stat()
        except OSError:
            out_stat = None
            orig_stat = None
        if out_stat is not None and orig_stat is not None and out_stat.st_size > 0 and out_stat.st_mtime >= orig_stat.st_mtime:
            if probe_video_stream(output, ffprobe=_ffprobe_path(ffmpeg)) is not None:
                log("INFO", f"prepare-video: reusing existing edit video {output.name}")
                return StageResult.ok(edit_video=str(output.resolve()))
            log("WARNING", f"prepare-video: existing {output.name} failed ffprobe validation; re-encoding")
    temporary = output.with_name(f".{output.stem}.prepare.{uuid.uuid4().hex}.mkv")
    enc_pref = (config.get("PREPARE_VIDEO_ENCODER", "auto") or "auto").strip().lower()
    raw_cq = (config.get("PREPARE_VIDEO_CQ", "22") or "22").strip()
    cq = str(max(0, min(51, int(raw_cq)))) if raw_cq.isdigit() else "22"
    audio_codec = (config.get("PREPARE_AUDIO_CODEC", "aac") or "aac").strip().lower()
    audio_sel = resolve_audio_selection(
        original,
        ffprobe=_ffprobe_path(ffmpeg),
        preferred_language=config.get("SOURCE_LANG", ""),
    )

    attempts: list[tuple[str, list[str]]] = []
    if enc_pref == "hevc_nvenc":
        if _has_nvidia() and _has_encoder(ffmpeg, "hevc_nvenc"):
            attempts.append(("hevc_nvenc", _prepare_args(original, temporary, ["-c:v", "hevc_nvenc", "-rc", "vbr", "-cq", cq, "-b:v", "0"], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
        attempts.append(("libx265", _prepare_args(original, temporary, ["-c:v", "libx265", "-crf", cq], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
    elif enc_pref == "libx264":
        attempts.append(("libx264", _prepare_args(original, temporary, ["-c:v", "libx264", "-crf", cq], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
    elif enc_pref == "libx265":
        attempts.append(("libx265", _prepare_args(original, temporary, ["-c:v", "libx265", "-crf", cq], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
    else:
        if _has_nvidia() and _has_encoder(ffmpeg, "h264_nvenc"):
            attempts.append(("h264_nvenc", _prepare_args(original, temporary, ["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", cq, "-b:v", "0"], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
        attempts.append(("libx264", _prepare_args(original, temporary, ["-c:v", "libx264", "-crf", cq], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
    last_code = 1
    try:
        for encoder, command in attempts:
            if temporary.exists():
                temporary.unlink()
            log("INFO", f'prepare-video: {encoder}')
            result = run_command([ffmpeg, *command], cwd=original.parent, label="ffmpeg")
            last_code = result.returncode
            if last_code == 0 and temporary.is_file() and temporary.stat().st_size > 0:
                temporary.replace(output)
                return StageResult.ok(edit_video=str(output.resolve()))
            if encoder.endswith("_nvenc") and len(attempts) > 1:
                log("WARNING", f"prepare-video: {encoder} failed with exit code {last_code}; falling back to CPU encoder")
        return StageResult.fail(last_code, "ffmpeg edit-video re-encode failed")
    finally:
        if temporary.exists():
            temporary.unlink()


@logged_stage("extract_audio")
def extract_audio(video: str | Path, config: ProjectConfig) -> StageResult:
    video_path = _absolute(video)
    if not video_path.is_file():
        return StageResult.fail(1, f"video file not found: {video_path}")
    ffmpeg = config.resolve_tool("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "ffmpeg")
    if not ffmpeg:
        return StageResult.fail(127, "ffmpeg command not found")
    wav_path = video_path.with_suffix(".wav")
    audio_sel = resolve_audio_selection(
        video_path,
        ffprobe=_ffprobe_path(ffmpeg),
        preferred_language=config.get("SOURCE_LANG", ""),
    )
    map_args = ["-map", audio_sel.map_spec] if audio_sel.stream_index is not None else []
    command = [
        ffmpeg,
        "-i",
        str(video_path),
        "-vn",
        *map_args,
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        str(wav_path),
        "-y",
        "-loglevel",
        "error",
    ]
    result = run_command(command, cwd=video_path.parent, label="ffmpeg audio")
    failed = _run_failed(result, "audio extraction")
    if failed:
        return failed
    if not wav_path.is_file() or wav_path.stat().st_size == 0:
        return StageResult.fail(1, f"audio extraction did not create {wav_path}", result.args)
    return StageResult.ok(wav=str(wav_path.resolve()))


def _whisperx_path(config: ProjectConfig) -> str | None:
    key = "WHISPERX_PATH_WIN" if os.name == "nt" else "WHISPERX_PATH_LINUX"
    configured = config.get(key, "").strip()
    if configured:
        return str(_absolute(configured)) if Path(configured).is_file() else shutil.which(configured)
    candidates = [
        config.project_dir / (".venv/Scripts/whisperx.exe" if os.name == "nt" else ".venv/bin/whisperx"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return shutil.which("whisperx")


@logged_stage("whisper")
def transcribe_video(video: str | Path, config: ProjectConfig, *, model: str = "", align_model: str = "", device: str = "") -> StageResult:
    from .parakeet_asr import (
        parakeet_settings_from_env,
        resolve_asr_plan,
        transcribe_wav_with_parakeet,
    )

    video_path = _absolute(video)
    if not video_path.is_file():
        return StageResult.fail(1, f"video file not found: {video_path}")
    json_path = video_path.with_suffix(".json")
    if json_path.is_file():
        return StageResult.ok(json=str(json_path))
    ffmpeg = config.resolve_tool("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "ffmpeg")
    if not ffmpeg:
        return StageResult.fail(127, "ffmpeg command not found")
    model = model or config.get("WHISPER_MODEL", "large-v3-turbo")
    align_model = align_model or config.get("WHISPER_ALIGN_MODEL", "")
    device = device or config.get("WHISPER_DEVICE", "")
    if not device:
        tb = str(config.get("TORCH_BACKEND", "auto") or "auto").strip().lower()
        device = "cuda" if tb.startswith("cuda") or (tb == "auto" and _has_nvidia()) else "cpu"
    compute_type = "float16" if device == "cuda" else "float32"
    wav_path = video_path.with_suffix(".wav")
    language = "en"
    info_path = video_path.with_suffix(".info.json")
    if info_path.is_file():
        try:
            language = str(
                json.loads(info_path.read_text(encoding="utf-8")).get("language", "en")
            ).split("-")[0].lower()
        except (OSError, json.JSONDecodeError):
            language = "en"
    language = config.get("SOURCE_LANG", "").strip() or language

    try:
        parakeet_settings = parakeet_settings_from_env(config.values)
        asr_plan = resolve_asr_plan(config.values, language, whisper_model=model)
    except ValueError as error:
        return StageResult.fail(2, str(error))

    whisperx = _whisperx_path(config)
    if asr_plan.engine == "whisperx" and not whisperx:
        return StageResult.fail(127, "WhisperX executable not found; run setup first")

    audio_sel = resolve_audio_selection(
        video_path,
        ffprobe=_ffprobe_path(ffmpeg),
        preferred_language=config.get("SOURCE_LANG", ""),
    )
    map_args = ["-map", audio_sel.map_spec] if audio_sel.stream_index is not None else []
    ffmpeg_result = run_command(
        [ffmpeg, "-i", str(video_path), "-vn", *map_args, "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", str(wav_path), "-y", "-loglevel", "error"],
        cwd=video_path.parent,
        label="ffmpeg audio",
    )
    failed = _run_failed(ffmpeg_result, "audio extraction")
    if failed:
        return failed

    try:
        if asr_plan.engine == "qwen_asr":
            from .artifacts import atomic_write_json
            from .asr import AsrSettings, preflight_asr, transcribe_wav_with_provider

            qwen_settings = AsrSettings.from_environment(
                config.values,
                project_dir=config.project_dir,
                provider_override="qwen_asr",
                model_override=asr_plan.model,
                device_override=device,
            )
            preflight_asr(qwen_settings)
            log(
                "INFO",
                f"ASR: Qwen3-ASR ({qwen_settings.model}) backend={qwen_settings.backend_name} lang={asr_plan.language}",
            )
            transcript = transcribe_wav_with_provider(
                str(wav_path),
                qwen_settings,
                source_language=asr_plan.language,
            )
            transcript["_asr_provider"] = "qwen_asr"
            transcript["_asr_model"] = qwen_settings.model
            transcript["_asr_native_word_timing"] = any(
                bool(seg.get("words")) for seg in transcript.get("segments", [])
            )
            atomic_write_json(json_path, transcript)
            return StageResult.ok(json=str(json_path.resolve()))
        if asr_plan.engine == "parakeet":
            ok, detail = transcribe_wav_with_parakeet(
                wav_path,
                json_path,
                model=asr_plan.model,
                language=asr_plan.language,
                settings=parakeet_settings,
                project_dir=config.project_dir,
            )
            if ok:
                return StageResult.ok(json=str(json_path.resolve()))
            if not parakeet_settings.fallback_whisperx or not whisperx:
                return StageResult.fail(1, detail)
            log("WARNING", f"Warning: {detail}; falling back to WhisperX ({model})")
        elif asr_plan.fallback_reason:
            log("WARNING", f"Warning: {asr_plan.fallback_reason}; falling back to WhisperX ({model})")

        if not whisperx:
            return StageResult.fail(127, "WhisperX executable not found; run setup first")
        env = child_environment(config.values)
        env["TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD"] = "1"
        token = config.get("HF_TOKEN", "") or config.get("HUGGING_FACE_HUB_TOKEN", "")
        if token:
            env["HF_TOKEN"] = token
            env["HUGGING_FACE_HUB_TOKEN"] = token
        command = [
            whisperx,
            str(wav_path),
            "--model",
            model,
            "--language",
            language,
            "--output_dir",
            str(video_path.parent),
            "--output_format",
            "json",
            "--device",
            device,
            "--batch_size",
            "8",
            "--compute_type",
            compute_type,
        ]
        if align_model:
            command += ["--align_model", align_model]
        result = run_command(command, cwd=video_path.parent, env=env, label="whisperx")
        failed = _run_failed(result, "whisperx")
        if failed:
            return failed
        if not json_path.is_file():
            return StageResult.fail(1, f"WhisperX did not create {json_path}")
        return StageResult.ok(json=str(json_path.resolve()))
    finally:
        try:
            if wav_path.exists():
                wav_path.unlink()
        except OSError:
            # A locked temporary WAV must not replace the ASR result.
            pass


def _parser_with_project(description: str, command: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=f"subtitle-translation {command}", description=description)
    parser.add_argument("--project-dir", default=None)
    return parser


def main_download(argv: Sequence[str]) -> int:
    parser = _parser_with_project("Download a YouTube video and metadata", "download")
    parser.add_argument("url")
    args = parser.parse_args(argv)
    result = download_video(args.url, _config_from_args(args))
    if result.success:
        print(f"OUTPUT_RENDER_VIDEO={result.outputs['render_video']}")
    else:
        log("ERROR", f'Error: {result.diagnostics[0]}')
    return result.exit_code


def main_prepare_video(argv: Sequence[str]) -> int:
    parser = _parser_with_project("Prepare an edit video", "prepare-video")
    parser.add_argument("original_video")
    args = parser.parse_args(argv)
    result = prepare_video(args.original_video, _config_from_args(args), reuse_existing=False)
    if result.success:
        print(f"OUTPUT_VIDEO={result.outputs['edit_video']}")
    else:
        log("ERROR", f'Error: {result.diagnostics[0]}')
    return result.exit_code


def main_whisper(argv: Sequence[str], *, command_name: str = "whisper") -> int:
    parser = _parser_with_project(
        "Run configured ASR engine (Parakeet/Qwen3-ASR/WhisperX)",
        command_name,
    )
    parser.add_argument("video")
    parser.add_argument("--lang", "--source-lang", default="")
    args = parser.parse_args(argv)
    config = _config_from_args(args)
    if args.lang:
        config = ProjectConfig(config.project_dir, {**config.values, "SOURCE_LANG": args.lang}, config.invocation_dir)
    result = transcribe_video(args.video, config)
    if result.success:
        print(f"OUTPUT_JSON={result.outputs['json']}")
    else:
        log("ERROR", f'Error: {result.diagnostics[0]}')
    return result.exit_code


def main_burn(argv: Sequence[str]) -> int:
    parser = _parser_with_project("Burn an ASS subtitle into a video", "burn")
    parser.add_argument("video")
    parser.add_argument("subtitle", nargs="?")
    parser.add_argument("-s", "--sub-file", "-SubFile", dest="subtitle_option", default="")
    parser.add_argument("-o", "--output", "-Output", default="")
    args = parser.parse_args(argv)
    subtitle = args.subtitle or args.subtitle_option
    if not subtitle:
        parser.error("a subtitle path is required")
    config = _config_from_args(args)
    try:
        extra = json.loads(config.get("BURN_EXTRA_ARGS_JSON", "[]") or "[]")
        if not isinstance(extra, list) or any(not isinstance(arg, str) for arg in extra):
            raise ValueError("BURN_EXTRA_ARGS_JSON must be a JSON array of strings")
    except (ValueError, json.JSONDecodeError) as error:
        parser.error(str(error))
    result = burn_video(args.video, subtitle, config, output=args.output,
                        backend=config.get("BURN_BACKEND", "ffmpeg"), extra_args=extra, dry_run=config.flag("DRY_RUN"))
    if result.success and result.outputs.get("burned_video"):
        print(f"OUTPUT_BURNED_VIDEO={result.outputs['burned_video']}")
    elif not result.success:
        log("ERROR", f'Error: {result.diagnostics[0]}')
    return result.exit_code


def _ffprobe_path(ffmpeg: str) -> str:
    candidate = Path(ffmpeg)
    if candidate.is_file():
        sibling = candidate.with_name("ffprobe" + candidate.suffix)
        if sibling.is_file():
            return str(sibling)
    return shutil.which("ffprobe") or "ffprobe"


def _source_bitrate_kbps(video: Path, ffprobe: str) -> int:
    for arguments in (
        ["-v", "error", "-select_streams", "v:0", "-show_entries", "stream=bit_rate", "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
        ["-v", "error", "-show_entries", "format=bit_rate", "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
    ):
        result = capture_command([ffprobe, *arguments])
        try:
            value = int(float(result.stdout.strip().splitlines()[0]))
        except (IndexError, ValueError):
            value = 0
        if value > 0:
            return max(1, (value + 999) // 1000)
    duration_result = capture_command([
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video),
    ])
    try:
        duration = float(duration_result.stdout.strip().splitlines()[0])
    except (IndexError, ValueError):
        duration = 0.0
    if duration > 0:
        return max(1, int((video.stat().st_size * 8 / duration) / 1000 + 0.999))
    return 0


def _encode_options(value: str) -> list[str]:
    result: list[str] = []
    for part in value.split(","):
        item = part.strip()
        if not item:
            continue
        if "=" not in item:
            result.extend(["-qp", item])
            continue
        key, option_value = item.split("=", 1)
        result.extend(["-b:v" if key in {"b", "b:v"} else f"-{key}", option_value])
    return result


@logged_stage("burn")
def burn_video(
    video: str | Path,
    subtitle: str | Path,
    config: ProjectConfig,
    *,
    output: str = "",
    ovc: str = "",
    ovcopts: str = "",
    oac: str = "",
    resolution: str = "",
    backend: str = "",
    extra_args: Sequence[str] = (),
    dry_run: bool = False,
) -> StageResult:
    video_path = _absolute(video)
    subtitle_path = _absolute(subtitle)
    if not video_path.is_file():
        return StageResult.fail(1, f"video file not found: {video_path}")
    if not subtitle_path.is_file():
        return StageResult.fail(1, f"subtitle file not found: {subtitle_path}")
    normalized_backend = (backend or config.get("BURN_BACKEND", "ffmpeg")).strip().lower() or "ffmpeg"
    if not extra_args:
        try:
            extra_args = json.loads(config.get("BURN_EXTRA_ARGS_JSON", "[]") or "[]")
            if not isinstance(extra_args, list) or any(not isinstance(arg, str) for arg in extra_args):
                raise ValueError("BURN_EXTRA_ARGS_JSON must be a JSON array of strings")
        except ValueError as error:
            return StageResult.fail(2, str(error))
    if normalized_backend not in {"ffmpeg", "mpv"}:
        return StageResult.fail(2, f"unsupported burn backend: {backend}")
    tool_key = (
        ("MPV_PATH_WIN" if os.name == "nt" else "MPV_PATH_LINUX")
        if normalized_backend == "mpv"
        else ("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX")
    )
    tool = config.resolve_tool(tool_key, normalized_backend)
    if not tool:
        return StageResult.fail(127, f"{normalized_backend} command not found")
    output_path = _absolute(output) if output else video_path.parent / "burned.mkv"
    ovc = ovc or config.get("BURN_OVC", "hevc_nvenc")
    ovcopts = ovcopts or config.get("BURN_OVCOPTS", "source-bitrate")
    oac = oac or config.get("BURN_OAC", "aac")
    if ovcopts.strip().lower() in {"source", "source-bitrate", "source_bitrate", "match-source", "auto"}:
        bitrate = _source_bitrate_kbps(video_path, _ffprobe_path(tool))
        if bitrate:
            prefix = "rc=vbr," if "nvenc" in ovc.lower() else ""
            ovcopts = f"{prefix}b={bitrate}k,maxrate={int(bitrate * 1.25)}k,bufsize={bitrate * 2}k"
        else:
            ovcopts = "qp=20"
    temp_hdr_ass: Path | None = None
    try:
        if normalized_backend == "mpv":
            command = [
                tool,
                str(video_path),
                f"--o={output_path}",
                f"--ovc={ovc}",
                f"--ovcopts={ovcopts}",
                f"--oac={oac}",
                f"--sub-file={subtitle_path}",
            ]
            if resolution:
                parts = resolution.lower().split("x", 1)
                if len(parts) == 2 and all(parts):
                    width, height = parts
                    command.append(
                        "--vf-add=lavfi="
                        f"[scale={width}:{height}:force_original_aspect_ratio=decrease,"
                        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2]"
                    )
        else:
            ffprobe_bin = _ffprobe_path(tool)
            video_meta = probe_video_stream(video_path, ffprobe=ffprobe_bin)
            burn_subtitle = subtitle_path
            if video_meta and is_hdr_video(video_meta):
                adapted_text = build_hdr_burn_ass(subtitle_path.read_text(encoding="utf-8-sig"), video_meta)
                temp_hdr_ass = output_path.parent / f".{subtitle_path.stem}.hdr.{uuid.uuid4().hex}.ass"
                temp_hdr_ass.write_text(adapted_text, encoding="utf-8")
                burn_subtitle = temp_hdr_ass
                log("INFO", f"HDR ({video_meta.get('color_transfer')}) detected; using temporary 203-nit reference white ASS copy")
            escaped_subtitle = escape_ffmpeg_filter_path(burn_subtitle)
            video_filter = f"ass='{escaped_subtitle}'"
            if resolution:
                parts = resolution.lower().split("x", 1)
                if len(parts) == 2 and all(parts):
                    width, height = parts
                    video_filter += f",scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
            audio_sel = resolve_audio_selection(
                video_path,
                ffprobe=ffprobe_bin,
                preferred_language=config.get("SOURCE_LANG", ""),
            )
            color_args = ffmpeg_color_passthrough_args(video_meta, encoder=ovc)
            faststart_args = ["-movflags", "+faststart"] if output_path.suffix.lower() in _FASTSTART_EXTS else []
            command = [
                tool,
                "-i",
                str(video_path),
                "-vf",
                video_filter,
                "-c:v",
                ovc,
                *color_args,
                *_encode_options(ovcopts),
                "-c:a",
                oac,
                "-map",
                "0:v:0?",
                "-map",
                audio_sel.map_spec,
                "-map",
                "0:v:1?",
                "-map_metadata",
                "0",
                "-disposition:v:1",
                "attached_pic",
                *faststart_args,
                "-y",
                str(output_path),
            ]
        command.extend(str(arg) for arg in extra_args)
        if dry_run:
            log("INFO", '[DRY RUN] ' + ' '.join(command))
            return StageResult.ok()
        result = run_command(command, cwd=video_path.parent, label=f"{normalized_backend} burn")
        if result.returncode != 0:
            return StageResult.fail(result.returncode, f"{normalized_backend} subtitle burn failed", result.args)
        if not output_path.is_file() or output_path.stat().st_size == 0:
            return StageResult.fail(1, f"ffmpeg did not create a non-empty output: {output_path}", result.args)
        return StageResult.ok(burned_video=str(output_path.resolve()))
    finally:
        if temp_hdr_ass is not None and temp_hdr_ass.exists():
            temp_hdr_ass.unlink()
