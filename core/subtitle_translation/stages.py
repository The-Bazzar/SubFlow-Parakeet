"""Thin CLI dispatch and compatibility facade for local media/download/ASR/burn stages."""

from __future__ import annotations

import argparse
import json
import shutil
from collections.abc import Sequence

from .config import ProjectConfig
from .hdr_ass import probe_video_stream
from .process import CommandResult, capture_command, run_command
from .project_logging import log
from .stage_burn import _encode_options, _source_bitrate_kbps, burn_video
from .stage_common import (
    _FASTSTART_EXTS,
    VIDEO_EXTENSIONS,
    StageResult,
    _absolute,
    _config_from_args,
    _ffprobe_path,
    _has_encoder,
    _has_nvidia,
    _resolve_optional_binary,
    _run_failed,
    escape_ffmpeg_filter_path,
)
from .stage_download import (
    _ORIGINAL_VIDEO_SEARCH_ORDER,
    _YOUTUBE_ID_RE,
    _extract_youtube_video_id,
    _find_cached_download_for_url,
    _find_existing_original_video,
    _info_json_matches_url,
    _normalize_compare_url,
    _safe_folder_name,
    _ytdlp_cookie_args,
    _ytdlp_download_tuning_args,
    _ytdlp_network_and_runtime_args,
    download_video,
    trim_letterbox_thumbnail,
)
from .stage_media import _prepare_args, _whisperx_path, extract_audio, prepare_video, transcribe_video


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
        log("ERROR", f"Error: {result.diagnostics[0]}")
    return result.exit_code


def main_prepare_video(argv: Sequence[str]) -> int:
    parser = _parser_with_project("Prepare an edit video", "prepare-video")
    parser.add_argument("original_video")
    args = parser.parse_args(argv)
    result = prepare_video(args.original_video, _config_from_args(args), reuse_existing=False)
    if result.success:
        print(f"OUTPUT_VIDEO={result.outputs['edit_video']}")
    else:
        log("ERROR", f"Error: {result.diagnostics[0]}")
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
        log("ERROR", f"Error: {result.diagnostics[0]}")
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
    result = burn_video(
        args.video,
        subtitle,
        config,
        output=args.output,
        backend=config.get("BURN_BACKEND", "ffmpeg"),
        extra_args=extra,
        dry_run=config.flag("DRY_RUN"),
    )
    if result.success and result.outputs.get("burned_video"):
        print(f"OUTPUT_BURNED_VIDEO={result.outputs['burned_video']}")
    elif not result.success:
        log("ERROR", f"Error: {result.diagnostics[0]}")
    return result.exit_code


__all__ = [
    "CommandResult",
    "ProjectConfig",
    "StageResult",
    "VIDEO_EXTENSIONS",
    "_FASTSTART_EXTS",
    "_ORIGINAL_VIDEO_SEARCH_ORDER",
    "_YOUTUBE_ID_RE",
    "_absolute",
    "_config_from_args",
    "_encode_options",
    "_extract_youtube_video_id",
    "_ffprobe_path",
    "_find_cached_download_for_url",
    "_find_existing_original_video",
    "_has_encoder",
    "_has_nvidia",
    "_info_json_matches_url",
    "_normalize_compare_url",
    "_parser_with_project",
    "_prepare_args",
    "_resolve_optional_binary",
    "_run_failed",
    "_safe_folder_name",
    "_source_bitrate_kbps",
    "_whisperx_path",
    "_ytdlp_cookie_args",
    "_ytdlp_download_tuning_args",
    "_ytdlp_network_and_runtime_args",
    "burn_video",
    "capture_command",
    "download_video",
    "escape_ffmpeg_filter_path",
    "extract_audio",
    "main_burn",
    "main_download",
    "main_prepare_video",
    "main_whisper",
    "prepare_video",
    "probe_video_stream",
    "run_command",
    "shutil",
    "transcribe_video",
    "trim_letterbox_thumbnail",
]
