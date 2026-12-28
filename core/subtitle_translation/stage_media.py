"""Media preparation, audio extraction, and ASR transcription stages."""

from __future__ import annotations

import json
import os
import shutil
import uuid
from collections.abc import Sequence
from pathlib import Path

from .audio_select import resolve_audio_selection
from .config import ProjectConfig
from .events import emit_artifact, emit_stage_progress
from .facade_compat import resolve_module_compat
from .hdr_ass import probe_video_stream
from .process import child_environment, run_command
from .project_logging import log, logged_stage
from .stage_common import (
    _FASTSTART_EXTS,
    StageResult,
    _absolute,
    _ffprobe_path,
    _has_encoder,
    _has_nvidia,
    _run_failed,
)

_STAGES_MODULE = "subtitle_translation.stages"
_ORIG_RUN_COMMAND = run_command
_ORIG_PROBE_VIDEO_STREAM = probe_video_stream
_ORIG_HAS_NVIDIA = _has_nvidia
_ORIG_HAS_ENCODER = _has_encoder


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
    run_fn = resolve_module_compat(_STAGES_MODULE, "run_command", run_command, _ORIG_RUN_COMMAND)
    probe_fn = resolve_module_compat(_STAGES_MODULE, "probe_video_stream", probe_video_stream, _ORIG_PROBE_VIDEO_STREAM)
    has_nvidia_fn = resolve_module_compat(_STAGES_MODULE, "_has_nvidia", _has_nvidia, _ORIG_HAS_NVIDIA)
    has_encoder_fn = resolve_module_compat(_STAGES_MODULE, "_has_encoder", _has_encoder, _ORIG_HAS_ENCODER)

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
            if probe_fn(output, ffprobe=_ffprobe_path(ffmpeg)) is not None:
                log("INFO", f"prepare-video: reusing existing edit video {output.name}")
                emit_stage_progress("prepare", 95, detail=f"复用已有代理视频 {output.name}")
                emit_artifact("OUTPUT_VIDEO", output.resolve(), stage="prepare")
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
        if has_nvidia_fn() and has_encoder_fn(ffmpeg, "hevc_nvenc"):
            attempts.append(("hevc_nvenc", _prepare_args(original, temporary, ["-c:v", "hevc_nvenc", "-rc", "vbr", "-cq", cq, "-b:v", "0"], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
        attempts.append(("libx265", _prepare_args(original, temporary, ["-c:v", "libx265", "-crf", cq], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
    elif enc_pref == "libx264":
        attempts.append(("libx264", _prepare_args(original, temporary, ["-c:v", "libx264", "-crf", cq], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
    elif enc_pref == "libx265":
        attempts.append(("libx265", _prepare_args(original, temporary, ["-c:v", "libx265", "-crf", cq], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
    else:
        if has_nvidia_fn() and has_encoder_fn(ffmpeg, "h264_nvenc"):
            attempts.append(("h264_nvenc", _prepare_args(original, temporary, ["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", cq, "-b:v", "0"], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
        attempts.append(("libx264", _prepare_args(original, temporary, ["-c:v", "libx264", "-crf", cq], audio_codec=audio_codec, audio_map=audio_sel.map_spec, audio_filter=audio_sel.filter_spec)))
    last_code = 1
    try:
        for encoder, command in attempts:
            if temporary.exists():
                temporary.unlink()
            log("INFO", f'prepare-video: {encoder}')
            emit_stage_progress("prepare", 4, detail=f"使用 {encoder} 稳轴转码…")
            result = run_fn([ffmpeg, *command], cwd=original.parent, label="ffmpeg")
            last_code = result.returncode
            if last_code == 0 and temporary.is_file() and temporary.stat().st_size > 0:
                temporary.replace(output)
                emit_artifact("OUTPUT_VIDEO", output.resolve(), stage="prepare")
                return StageResult.ok(edit_video=str(output.resolve()))
            if encoder.endswith("_nvenc") and len(attempts) > 1:
                log("WARNING", f"prepare-video: {encoder} failed with exit code {last_code}; falling back to CPU encoder")
        return StageResult.fail(last_code, "ffmpeg edit-video re-encode failed")
    finally:
        if temporary.exists():
            temporary.unlink()


@logged_stage("extract_audio")
def extract_audio(video: str | Path, config: ProjectConfig) -> StageResult:
    run_fn = resolve_module_compat(_STAGES_MODULE, "run_command", run_command, _ORIG_RUN_COMMAND)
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
    result = run_fn(command, cwd=video_path.parent, label="ffmpeg audio")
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


_ORIG_WHISPERX_PATH = _whisperx_path


@logged_stage("whisper")
def transcribe_video(video: str | Path, config: ProjectConfig, *, model: str = "", align_model: str = "", device: str = "") -> StageResult:
    from .parakeet_asr import (
        parakeet_settings_from_env,
        resolve_asr_plan,
        transcribe_wav_with_parakeet,
    )

    run_fn = resolve_module_compat(_STAGES_MODULE, "run_command", run_command, _ORIG_RUN_COMMAND)
    has_nvidia_fn = resolve_module_compat(_STAGES_MODULE, "_has_nvidia", _has_nvidia, _ORIG_HAS_NVIDIA)
    whisperx_fn = resolve_module_compat(_STAGES_MODULE, "_whisperx_path", _whisperx_path, _ORIG_WHISPERX_PATH)

    video_path = _absolute(video)
    if not video_path.is_file():
        return StageResult.fail(1, f"video file not found: {video_path}")
    json_path = video_path.with_suffix(".json")
    if json_path.is_file():
        emit_stage_progress("whisper", 95, detail=f"复用已有听录 {json_path.name}")
        emit_artifact("OUTPUT_JSON", json_path.resolve(), stage="whisper")
        return StageResult.ok(json=str(json_path))
    ffmpeg = config.resolve_tool("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "ffmpeg")
    if not ffmpeg:
        return StageResult.fail(127, "ffmpeg command not found")
    model = model or config.get("WHISPER_MODEL", "large-v3-turbo")
    align_model = align_model or config.get("WHISPER_ALIGN_MODEL", "")
    device = device or config.get("WHISPER_DEVICE", "")
    if not device:
        tb = str(config.get("TORCH_BACKEND", "auto") or "auto").strip().lower()
        device = "cuda" if tb.startswith("cuda") or (tb == "auto" and has_nvidia_fn()) else "cpu"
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

    whisperx = whisperx_fn(config)
    if asr_plan.engine == "whisperx" and not whisperx:
        return StageResult.fail(127, "WhisperX executable not found; run setup first")

    audio_sel = resolve_audio_selection(
        video_path,
        ffprobe=_ffprobe_path(ffmpeg),
        preferred_language=config.get("SOURCE_LANG", ""),
    )
    map_args = ["-map", audio_sel.map_spec] if audio_sel.stream_index is not None else []
    emit_stage_progress("whisper", 5, detail="提取 16kHz 单声道音频…")
    ffmpeg_result = run_fn(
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
            emit_stage_progress("whisper", 12, detail=f"启动 Qwen3-ASR ({qwen_settings.model})…")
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
            emit_artifact("OUTPUT_JSON", json_path.resolve(), stage="whisper")
            return StageResult.ok(json=str(json_path.resolve()))
        if asr_plan.engine == "parakeet":
            emit_stage_progress("whisper", 12, detail=f"加载 Parakeet ({asr_plan.model})…")
            ok, detail = transcribe_wav_with_parakeet(
                wav_path,
                json_path,
                model=asr_plan.model,
                language=asr_plan.language,
                settings=parakeet_settings,
                project_dir=config.project_dir,
            )
            if ok:
                emit_artifact("OUTPUT_JSON", json_path.resolve(), stage="whisper")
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
        emit_stage_progress("whisper", 12, detail=f"运行 WhisperX ({model})…")
        result = run_fn(command, cwd=video_path.parent, env=env, label="whisperx")
        failed = _run_failed(result, "whisperx")
        if failed:
            return failed
        if not json_path.is_file():
            return StageResult.fail(1, f"WhisperX did not create {json_path}")
        emit_artifact("OUTPUT_JSON", json_path.resolve(), stage="whisper")
        return StageResult.ok(json=str(json_path.resolve()))
    finally:
        try:
            if wav_path.exists():
                wav_path.unlink()
        except OSError:
            # A locked temporary WAV must not replace the ASR result.
            pass
