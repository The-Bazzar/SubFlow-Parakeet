"""Self-contained WSL Parakeet TDT + Silero VAD worker.

Runs inside the WSL conda environment (e.g. ``subflow-asr``) using only the
Python standard library plus ``torch``, ``soundfile``, ``silero_vad``, and
``nemo.collections.asr`` (imported lazily so pure-Python normalization and
segment-word grouping helpers can be unit-tested on Windows without GPU deps).

Modes:
  1. ``--probe``: Fast environment & cached HuggingFace model check.
  2. ``--wav <path> --output <path>``: Single-shot transcription writing a
     Subtitle-translation compatible JSON file.
  3. ``--server``: Persistent JSON-lines stdin/stdout server so batch mode
     loads the Parakeet model onto CUDA only once across multiple videos.
"""

from __future__ import annotations

import argparse
import contextlib
import gc
import importlib.util
import json
import math
import os
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

PARAKEET_V2_MODEL = "nvidia/parakeet-tdt-0.6b-v2"
PARAKEET_V3_MODEL = "nvidia/parakeet-tdt-0.6b-v3"
PARAKEET_MODELS = (PARAKEET_V2_MODEL, PARAKEET_V3_MODEL)

SAMPLE_RATE = 16000
DURATION_TOLERANCE = 1e-9
BOUNDARY_TOLERANCE_SECONDS = 0.05
ORDER_TOLERANCE_SECONDS = 1e-6
MIN_WORD_DURATION_SECONDS = 0.001
MAX_PLAUSIBLE_WORD_DURATION_SECONDS = 3.0


# --- Tokenizer (matches translate_srt.text_tokens exactly) --------------------


def _normalize_token_text(text: str) -> str:
    return (
        text.lower()
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201b", "'")
        .replace("\u02bc", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )


def _is_token_char(char: str) -> bool:
    return unicodedata.category(char)[0] in ("L", "N")


def _is_dash_char(char: str) -> bool:
    return unicodedata.category(char) == "Pd" or char in "\u2212"


def text_tokens(text: str) -> list[str]:
    normalized = _normalize_token_text(text)
    tokens: list[str] = []
    current: list[str] = []
    for index, char in enumerate(normalized):
        if _is_token_char(char):
            current.append(char)
            continue
        if (
            _is_dash_char(char)
            and current
            and index + 1 < len(normalized)
            and _is_token_char(normalized[index + 1])
        ):
            continue
        if (
            char == "'"
            and current
            and index + 1 < len(normalized)
            and _is_token_char(normalized[index + 1])
        ):
            current.append(char)
            continue
        if current:
            tokens.append("".join(current))
            current = []
    if current:
        tokens.append("".join(current))
    return tokens


# --- Subflow-proven Parakeet timing repairs & normalization -------------------


def repair_word_rows(
    rows: list[dict[str, Any]],
    *,
    duration: float | None = None,
) -> list[dict[str, Any]]:
    """Repair zero-duration Parakeet word clusters (start == end)."""
    if duration is not None:
        duration = float(duration)
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("duration must be finite and positive")

    repaired = [dict(row) for row in rows]
    index = 0
    while index < len(repaired):
        row = repaired[index]
        start = float(row["start"])
        end = float(row["end"])
        if end > start:
            index += 1
            continue

        run_start = index
        while index < len(repaired):
            candidate = repaired[index]
            if float(candidate["end"]) > float(candidate["start"]):
                break
            index += 1
        run_end = index

        previous = repaired[run_start - 1] if run_start > 0 else None
        following = repaired[run_end] if run_end < len(repaired) else None
        left = float(previous["end"]) if previous is not None else 0.0

        if following is not None:
            right = float(following["start"])
        elif duration is not None:
            right = duration
        else:
            raise ValueError(
                f"cannot repair zero-duration word run indices {run_start}-{run_end - 1}: "
                "trailing run requires duration"
            )

        distribute_start = run_start
        distribute_left = left
        if not (math.isfinite(distribute_left) and math.isfinite(right) and right > distribute_left):
            previous_start = float(previous["start"]) if previous is not None else None
            if (
                previous_start is not None
                and math.isfinite(previous_start)
                and math.isfinite(right)
                and right > previous_start
            ):
                distribute_start = run_start - 1
                distribute_left = previous_start
            elif following is not None:
                following_end = float(following["end"])
                if math.isfinite(distribute_left) and math.isfinite(following_end) and following_end > distribute_left:
                    run_end = run_end + 1
                    right = following_end
                else:
                    raise ValueError(
                        f"cannot repair zero-duration word run indices {run_start}-{run_end - 1}: "
                        "no positive interval is available"
                    )
            else:
                raise ValueError(
                    f"cannot repair zero-duration word run indices {run_start}-{run_end - 1}: "
                    "no positive interval is available"
                )

        count = run_end - distribute_start
        step = (right - distribute_left) / count
        for offset_idx, repair_index in enumerate(range(distribute_start, run_end)):
            word_start = distribute_left + step * offset_idx
            word_end = right if offset_idx + 1 == count else distribute_left + step * (offset_idx + 1)
            if not word_end > word_start:
                raise ValueError(
                    f"cannot repair zero-duration word run indices {run_start}-{run_end - 1}: "
                    "interval is too small"
                )
            repaired[repair_index]["start"] = word_start
            repaired[repair_index]["end"] = word_end

    if duration is not None:
        for row in repaired:
            if float(row["start"]) < 0.0:
                row["start"] = 0.0
            if float(row["end"]) > duration + DURATION_TOLERANCE:
                if float(row["end"]) <= duration + BOUNDARY_TOLERANCE_SECONDS:
                    row["end"] = duration
                else:
                    raise ValueError("word end exceeds chunk duration")
            if float(row["end"]) <= float(row["start"]):
                row["start"] = max(0.0, float(row["end"]) - MIN_WORD_DURATION_SECONDS)

    return repaired


def _bounded_time(value: Any, *, duration: float, kind: str, repairs: list[str]) -> float:
    timestamp = float(value)
    if not math.isfinite(timestamp):
        raise ValueError(f"{kind} timestamp is not finite")
    if timestamp < -BOUNDARY_TOLERANCE_SECONDS or timestamp > duration + BOUNDARY_TOLERANCE_SECONDS:
        raise ValueError(f"{kind} exceeds chunk duration ({timestamp} vs {duration})")
    clipped = max(0.0, min(timestamp, duration))
    if clipped != timestamp and f"clipped_{kind}_boundary" not in repairs:
        repairs.append(f"clipped_{kind}_boundary")
    return clipped


def normalize_chunk_payload(
    *,
    text: str,
    raw_words: list[dict[str, Any]],
    raw_segments: list[dict[str, Any]],
    duration: float,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Normalize and repair a single chunk's Parakeet words & segments."""
    if duration <= 0 or not math.isfinite(duration):
        raise ValueError("chunk duration must be finite and positive")
    repairs: list[str] = []
    clean_text = str(text or "").strip()

    words: list[dict[str, Any]] = []
    for item in raw_words:
        word_text = str(item.get("word") if "word" in item else item.get("text", "")).strip()
        if not word_text:
            continue
        words.append(
            {
                "text": word_text,
                "start": _bounded_time(item["start"], duration=duration, kind="word", repairs=repairs),
                "end": _bounded_time(item["end"], duration=duration, kind="word", repairs=repairs),
            }
        )

    segments: list[dict[str, Any]] = []
    for item in raw_segments:
        seg_text = str(item.get("segment") if "segment" in item else item.get("text", "")).strip()
        if not seg_text:
            continue
        segments.append(
            {
                "text": seg_text,
                "start": _bounded_time(item["start"], duration=duration, kind="segment", repairs=repairs),
                "end": _bounded_time(item["end"], duration=duration, kind="segment", repairs=repairs),
            }
        )

    if not clean_text and not words:
        return "", [], [], repairs

    if words:
        words = repair_word_rows(words, duration=duration)
        # Ensure strict monotonic non-overlapping starts after repair
        previous_end = 0.0
        for row in words:
            if row["start"] < previous_end:
                row["start"] = previous_end
                if "clamped_word_overlap" not in repairs:
                    repairs.append("clamped_word_overlap")
            if row["end"] <= row["start"]:
                row["end"] = min(duration, row["start"] + MIN_WORD_DURATION_SECONDS)
            previous_end = row["end"]

    if not segments and words:
        segments = [{"text": clean_text or " ".join(w["text"] for w in words), "start": words[0]["start"], "end": words[-1]["end"]}]
        repairs.append("reconstructed_segments")

    # Repair abnormally extended trailing word (known Parakeet artifact at chunk tails)
    if words and segments:
        last_word = words[-1]
        last_seg = segments[-1]
        if (
            last_word["end"] - last_word["start"] > MAX_PLAUSIBLE_WORD_DURATION_SECONDS
            and abs(last_word["end"] - duration) <= BOUNDARY_TOLERANCE_SECONDS
            and last_word["end"] - last_seg["end"] > MAX_PLAUSIBLE_WORD_DURATION_SECONDS
            and last_seg["end"] > last_word["start"] + MIN_WORD_DURATION_SECONDS
        ):
            last_word["end"] = last_seg["end"]
            repairs.append("trailing_word_segment_boundary")

    return clean_text, words, segments, repairs


# --- Exact Segment <-> Word Grouping for Subtitle-translation JSON ------------


def _finalize_segment_words(
    raw_words: list[dict[str, Any]],
    *,
    offset: float,
    min_start_ms: int,
    seg_hint_start: float,
    seg_hint_end: float,
) -> tuple[float, float, list[dict[str, Any]], int]:
    """Convert chunk-local words to monotonic millisecond-rounded global words.

    Guarantees ``word.end > word.start``, ``word.start >= previous_word.end``,
    and ``segment.start <= first_word.start <= last_word.end <= segment.end``
    so ``translate_srt.source_word_boundaries`` always accepts the result.
    """
    finalized: list[dict[str, Any]] = []
    cursor_ms = min_start_ms
    for item in raw_words:
        start_ms = max(cursor_ms, round((offset + float(item["start"])) * 1000))
        end_ms = round((offset + float(item["end"])) * 1000)
        if end_ms <= start_ms:
            end_ms = start_ms + 1
        finalized.append(
            {
                "word": item["text"],
                "start": start_ms / 1000.0,
                "end": end_ms / 1000.0,
            }
        )
        cursor_ms = end_ms

    first_word_start_ms = round(finalized[0]["start"] * 1000)
    last_word_end_ms = round(finalized[-1]["end"] * 1000)
    hint_start_ms = max(min_start_ms, round((offset + float(seg_hint_start)) * 1000))
    hint_end_ms = round((offset + float(seg_hint_end)) * 1000)
    seg_start_ms = min(hint_start_ms, first_word_start_ms)
    if seg_start_ms < min_start_ms:
        seg_start_ms = first_word_start_ms
    seg_end_ms = max(hint_end_ms, last_word_end_ms)
    if seg_end_ms <= seg_start_ms:
        seg_end_ms = last_word_end_ms
    return seg_start_ms / 1000.0, seg_end_ms / 1000.0, finalized, max(cursor_ms, seg_end_ms)


def assign_words_to_segments(
    *,
    chunk_text: str,
    words: list[dict[str, Any]],
    segments: list[dict[str, Any]],
    offset: float,
    min_start_ms: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Partition flat chunk words into Subtitle-translation segment objects.

    Matches normalized token sequences (identical to ``translate_srt.text_tokens``)
    so every emitted segment's ``words`` cover ``segment["text"]`` completely.
    """
    if not words:
        return [], min_start_ms

    # Filter out empty-text entries while retaining punctuation words attached cleanly.
    word_token_lists = [text_tokens(w["text"]) for w in words]
    all_word_tokens = [tok for toks in word_token_lists for tok in toks]

    matched_groups: list[tuple[dict[str, Any], list[dict[str, Any]]]] | None = None
    if segments:
        seg_token_lists = [text_tokens(seg["text"]) for seg in segments]
        all_seg_tokens = [tok for toks in seg_token_lists for tok in toks]
        if all_seg_tokens == all_word_tokens and all(seg_token_lists):
            groups: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
            word_idx = 0
            possible = True
            for seg, expected_tokens in zip(segments, seg_token_lists, strict=False):
                seg_words: list[dict[str, Any]] = []
                collected: list[str] = []
                while word_idx < len(words) and len(collected) < len(expected_tokens):
                    seg_words.append(words[word_idx])
                    collected.extend(word_token_lists[word_idx])
                    word_idx += 1
                # Attach any immediately trailing punctuation-only word tokens.
                while word_idx < len(words) and not word_token_lists[word_idx]:
                    seg_words.append(words[word_idx])
                    word_idx += 1
                if collected != expected_tokens or not seg_words:
                    possible = False
                    break
                groups.append((seg, seg_words))
            if possible and word_idx == len(words):
                matched_groups = groups

    if matched_groups is None:
        # Safe single-segment fallback for the chunk ensuring 100% word-to-text coverage.
        joined_text = chunk_text if text_tokens(chunk_text) == all_word_tokens else " ".join(w["text"] for w in words)
        matched_groups = [
            (
                {
                    "text": joined_text,
                    "start": words[0]["start"],
                    "end": words[-1]["end"],
                },
                words,
            )
        ]

    output_segments: list[dict[str, Any]] = []
    cursor_ms = min_start_ms
    for seg, seg_words in matched_groups:
        seg_start, seg_end, finalized_words, cursor_ms = _finalize_segment_words(
            seg_words,
            offset=offset,
            min_start_ms=cursor_ms,
            seg_hint_start=float(seg["start"]),
            seg_hint_end=float(seg["end"]),
        )
        output_segments.append(
            {
                "start": seg_start,
                "end": seg_end,
                "text": str(seg["text"]).strip(),
                "words": finalized_words,
            }
        )
    return output_segments, cursor_ms


def merge_chunks_to_transcript(
    chunk_results: list[dict[str, Any]],
    *,
    language: str,
    model: str,
) -> dict[str, Any]:
    """Assemble chunk outputs into a Subtitle-translation compatible ASR JSON."""
    all_segments: list[dict[str, Any]] = []
    repairs_summary: list[str] = []
    cursor_ms = 0
    for chunk in chunk_results:
        duration = float(chunk["duration"])
        offset = float(chunk["offset"])
        clean_text, words, segments, repairs = normalize_chunk_payload(
            text=str(chunk.get("text", "")),
            raw_words=list(chunk.get("words", [])),
            raw_segments=list(chunk.get("segments", [])),
            duration=duration,
        )
        for code in repairs:
            if code not in repairs_summary:
                repairs_summary.append(code)
        if not words:
            continue
        emitted, cursor_ms = assign_words_to_segments(
            chunk_text=clean_text,
            words=words,
            segments=segments,
            offset=offset,
            min_start_ms=cursor_ms,
        )
        all_segments.extend(emitted)

    return {
        "language": language,
        "segments": all_segments,
        "_asr_provider": "parakeet",
        "_asr_model": model,
        "_asr_native_word_timing": True,
        "_asr_repairs": repairs_summary,
    }


def make_fixed_regions(total_samples: int, max_chunk_seconds: float) -> list[tuple[int, int]]:
    chunk_samples = max(SAMPLE_RATE, int(round(max_chunk_seconds * SAMPLE_RATE)))
    regions: list[tuple[int, int]] = []
    start = 0
    while start < total_samples:
        end = min(total_samples, start + chunk_samples)
        regions.append((start, end))
        start = end
    return regions


def subdivide_speech_regions_rms(
    mono: Any,
    regions: list[tuple[int, int]],
    *,
    sample_rate: int = SAMPLE_RATE,
    target_seconds: float | None = None,
    max_seconds: float = 42.0,
    min_seconds: float = 5.0,
) -> list[tuple[int, int]]:
    """Subdivide long continuous VAD speech regions at lowest 100ms RMS energy troughs.

    Prevents Silero VAD's hard max_speech_duration_s cap from slicing active speech mid-word
    on fast-paced narration with pauses shorter than 400ms.
    """
    effective_max = min(55.0, max(10.0, float(max_seconds)))
    effective_target = (
        min(effective_max, float(target_seconds))
        if target_seconds is not None
        else min(25.0, effective_max * 0.72)
    )
    effective_min = min(float(min_seconds), effective_target * 0.5)

    frame_samples = max(1, int(round(sample_rate * 0.02)))  # 20ms frames
    max_samples = int(round(effective_max * sample_rate))
    target_samples = int(round(effective_target * sample_rate))
    min_samples = max(frame_samples, int(round(effective_min * sample_rate)))

    output: list[tuple[int, int]] = []
    for reg_start, reg_end in regions:
        if reg_end - reg_start <= max_samples:
            output.append((reg_start, reg_end))
            continue

        # Compute 20ms RMS contour only for this oversized speech region
        segment = mono[reg_start:reg_end]
        seg_len = len(segment)
        rms: list[float] = []
        offset = 0
        while offset < seg_len:
            chunk = segment[offset : min(seg_len, offset + frame_samples)]
            mean_sq = float((chunk * chunk).mean()) if hasattr(chunk, "mean") else (
                sum(float(x) * float(x) for x in chunk) / max(1, len(chunk))
            )
            rms.append(math.sqrt(max(0.0, mean_sq)))
            offset += frame_samples

        cursor = 0
        while cursor < seg_len:
            remaining = seg_len - cursor
            if remaining <= max_samples:
                output.append((reg_start + cursor, reg_end))
                break
            search_start = cursor + max(min_samples, int(target_samples * 0.6))
            search_end = min(seg_len, cursor + max_samples)
            if seg_len - search_end < int(2.0 * sample_rate) and search_end - search_start > int(4.0 * sample_rate):
                search_end = max(search_start + frame_samples, seg_len - int(2.0 * sample_rate))
            f_start = min(len(rms) - 1, search_start // frame_samples)
            f_end = min(len(rms) - 1, max(f_start, search_end // frame_samples))
            target_frame = min(f_end, max(f_start, (cursor + target_samples) // frame_samples))
            best_score = float("inf")
            best_frame = target_frame
            span = max(1, f_end - f_start)
            for idx in range(f_start, f_end + 1):
                lo = max(0, idx - 2)
                hi = min(len(rms), idx + 3)
                local_rms = sum(rms[lo:hi]) / max(1, hi - lo)
                distance_penalty = 1.0 + 0.15 * abs(idx - target_frame) / span
                score = local_rms * distance_penalty
                if score < best_score:
                    best_score = score
                    best_frame = idx
            split_rel = min(search_end, max(search_start, (best_frame + 1) * frame_samples))
            if split_rel <= cursor:
                split_rel = min(seg_len, cursor + max_samples)
            output.append((reg_start + cursor, reg_start + split_rel))
            cursor = split_rel
    return output


# --- WSL Runtime Execution (lazy GPU/NeMo imports) ----------------------------


def _emit_stderr_event(event: dict[str, Any]) -> None:
    print(json.dumps(event, ensure_ascii=False, separators=(",", ":")), file=sys.stderr, flush=True)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _cached_hf_snapshots(model_id: str) -> list[str]:
    hf_home = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface"))
    hub = hf_home / "hub" / ("models--" + model_id.replace("/", "--")) / "snapshots"
    if not hub.is_dir():
        return []
    return sorted(p.name for p in hub.iterdir() if p.is_dir())


def _package_version(dist_name: str) -> str | None:
    import importlib.metadata

    try:
        return importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _probe_wsl_gpu() -> tuple[bool, str | None]:
    import shutil
    import subprocess

    nvidia_smi = shutil.which("nvidia-smi") or ("/usr/lib/wsl/lib/nvidia-smi" if Path("/usr/lib/wsl/lib/nvidia-smi").is_file() else None)
    if not nvidia_smi:
        return False, None
    try:
        completed = subprocess.run(
            [nvidia_smi, "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, None
    if completed.returncode != 0:
        return False, None
    names = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    return bool(names), (names[0] if names else None)


def run_probe() -> dict[str, Any]:
    cuda_ok, gpu_name = _probe_wsl_gpu()
    torch_ver = _package_version("torch")
    nemo_ver = _package_version("nemo-toolkit") or _package_version("nemo_toolkit")
    info: dict[str, Any] = {
        "ok": False,
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "torch": torch_ver,
        "cuda": cuda_ok and bool(torch_ver and "+cu" in torch_ver),
        "gpu": gpu_name,
        "nemo": nemo_ver,
        "silero_vad": importlib.util.find_spec("silero_vad") is not None,
        "soundfile": importlib.util.find_spec("soundfile") is not None,
        "cached_models": {
            "v2": _cached_hf_snapshots(PARAKEET_V2_MODEL),
            "v3": _cached_hf_snapshots(PARAKEET_V3_MODEL),
        },
    }
    info["ok"] = bool(
        info["torch"]
        and info["nemo"]
        and info["silero_vad"]
        and info["soundfile"]
        and (info["cached_models"]["v2"] or info["cached_models"]["v3"])
    )
    return info


class _ParakeetRuntime:
    def __init__(self, model_name: str, device: str = "auto") -> None:
        self.model_name = model_name
        with contextlib.redirect_stdout(sys.stderr):
            import nemo.collections.asr as nemo_asr
            import torch
            from silero_vad import load_silero_vad

            self._torch = torch
            resolved_device = "cuda" if (device == "auto" and torch.cuda.is_available()) or device == "cuda" else "cpu"
            self.device = resolved_device
            self._vad_model = load_silero_vad(onnx=False)
            model = nemo_asr.models.ASRModel.from_pretrained(model_name=model_name)
            self._model = model.to(resolved_device).eval()

    def transcribe_wav(
        self,
        wav_path: Path,
        *,
        language: str = "en",
        max_chunk_seconds: float = 28.0,
        use_vad: bool = True,
    ) -> dict[str, Any]:
        import soundfile as sf
        from silero_vad import get_speech_timestamps

        if not wav_path.is_file():
            raise FileNotFoundError(f"WAV file not found: {wav_path}")
        if not 10.0 <= max_chunk_seconds <= 60.0:
            raise ValueError("max_chunk_seconds must be between 10 and 60")

        waveform, sample_rate = sf.read(str(wav_path), dtype="float32", always_2d=True)
        if sample_rate != SAMPLE_RATE:
            raise ValueError(f"Parakeet worker requires 16000 Hz WAV, got {sample_rate} Hz")
        if waveform.shape[0] == 0:
            raise ValueError("WAV audio is empty")

        mono = waveform.mean(axis=1)
        total_samples = int(mono.shape[0])

        regions: list[tuple[int, int]] = []
        if use_vad:
            audio_tensor = self._torch.from_numpy(mono)
            with contextlib.redirect_stdout(sys.stderr):
                # Do not hard-slice continuous speech inside Silero VAD; split only on
                # genuine silence/BGM (>= 400ms), then subdivide oversized regions at
                # 100ms smoothed RMS energy troughs below.
                timestamps = get_speech_timestamps(
                    audio_tensor,
                    self._vad_model,
                    threshold=0.5,
                    sampling_rate=SAMPLE_RATE,
                    min_speech_duration_ms=250,
                    max_speech_duration_s=float("inf"),
                    min_silence_duration_ms=400,
                    speech_pad_ms=250,
                    return_seconds=False,
                )
            for item in timestamps:
                start_sample = max(0, int(item["start"]))
                end_sample = min(total_samples, int(item["end"]))
                if end_sample > start_sample:
                    regions.append((start_sample, end_sample))

        if regions:
            regions = subdivide_speech_regions_rms(
                mono,
                regions,
                sample_rate=SAMPLE_RATE,
                max_seconds=max_chunk_seconds,
            )
        else:
            regions = subdivide_speech_regions_rms(
                mono,
                [(0, total_samples)],
                sample_rate=SAMPLE_RATE,
                max_seconds=max_chunk_seconds,
            )

        total_chunks = len(regions)
        _emit_stderr_event(
            {
                "type": "parakeet_progress",
                "stage": "vad",
                "chunks": total_chunks,
                "model": self.model_name,
            }
        )

        chunk_results: list[dict[str, Any]] = []
        with tempfile.TemporaryDirectory(prefix="kaorouji-parakeet-") as tmp_root:
            tmp_dir = Path(tmp_root)
            for idx, (start_sample, end_sample) in enumerate(regions, start=1):
                chunk_wav = tmp_dir / f"chunk_{idx:06d}.wav"
                chunk_audio = mono[start_sample:end_sample]
                sf.write(str(chunk_wav), chunk_audio, SAMPLE_RATE, subtype="PCM_16")
                offset = start_sample / float(SAMPLE_RATE)
                duration = (end_sample - start_sample) / float(SAMPLE_RATE)

                assert self._model is not None
                with contextlib.redirect_stdout(sys.stderr), self._torch.inference_mode():
                    hypothesis = self._model.transcribe(
                        [str(chunk_wav)],
                        batch_size=1,
                        timestamps=True,
                    )[0]

                ts = getattr(hypothesis, "timestamp", None) or {}
                chunk_results.append(
                    {
                        "chunk_id": f"chunk_{idx - 1:06d}",
                        "offset": offset,
                        "duration": duration,
                        "text": getattr(hypothesis, "text", "") or "",
                        "words": [
                            {
                                "word": item["word"],
                                "start": float(item["start"]),
                                "end": float(item["end"]),
                            }
                            for item in (ts.get("word") or [])
                        ],
                        "segments": [
                            {
                                "segment": item["segment"],
                                "start": float(item["start"]),
                                "end": float(item["end"]),
                            }
                            for item in (ts.get("segment") or [])
                        ],
                    }
                )
                chunk_wav.unlink(missing_ok=True)
                _emit_stderr_event(
                    {
                        "type": "parakeet_progress",
                        "stage": "asr",
                        "completed": idx,
                        "total": total_chunks,
                        "model": self.model_name,
                    }
                )

        transcript = merge_chunks_to_transcript(
            chunk_results,
            language=language,
            model=self.model_name,
        )
        if not transcript["segments"]:
            raise RuntimeError("Parakeet transcription produced no speech segments")
        return transcript

    def unload(self) -> None:
        self._model = None
        self._vad_model = None
        gc.collect()
        if self.device == "cuda":
            self._torch.cuda.empty_cache()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="WSL Parakeet TDT + Silero VAD worker")
    parser.add_argument("--probe", action="store_true", help="Check WSL Parakeet environment and exit")
    parser.add_argument("--server", action="store_true", help="Run as persistent JSON-lines stdin/stdout server")
    parser.add_argument("--wav", default="", help="Input 16kHz mono WAV path")
    parser.add_argument("--output", default="", help="Output JSON path")
    parser.add_argument("--model", choices=PARAKEET_MODELS, default=PARAKEET_V2_MODEL)
    parser.add_argument("--language", default="en")
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--max-chunk-seconds", type=float, default=42.0)
    parser.add_argument("--no-vad", action="store_true")
    return parser.parse_args(argv)


def _run_server(args: argparse.Namespace) -> int:
    runtime = _ParakeetRuntime(args.model, device=args.device)
    print(
        json.dumps(
            {"type": "ready", "ok": True, "model": runtime.model_name, "device": runtime.device},
            ensure_ascii=False,
        ),
        flush=True,
    )
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
                op = request.get("op")
                if op == "ping":
                    response = {"type": "pong", "ok": True}
                elif op == "shutdown":
                    runtime.unload()
                    print(json.dumps({"type": "shutdown", "ok": True}), flush=True)
                    return 0
                elif op == "transcribe":
                    result = runtime.transcribe_wav(
                        Path(request["wav"]),
                        language=str(request.get("language") or "en"),
                        max_chunk_seconds=float(request.get("max_chunk_seconds", args.max_chunk_seconds)),
                        use_vad=bool(request.get("use_vad", not args.no_vad)),
                    )
                    response = {"type": "result", "ok": True, "result": result}
                else:
                    response = {"type": "error", "ok": False, "error": f"unknown op: {op!r}"}
            except Exception as exc:
                response = {
                    "type": "error",
                    "ok": False,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                }
            print(json.dumps(response, ensure_ascii=False), flush=True)
    finally:
        runtime.unload()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.probe:
        print(json.dumps(run_probe(), ensure_ascii=False), flush=True)
        return 0
    if args.server:
        return _run_server(args)
    if not args.wav or not args.output:
        print("Error: --wav and --output are required unless --probe or --server is set", file=sys.stderr)
        return 2
    runtime = _ParakeetRuntime(args.model, device=args.device)
    try:
        payload = runtime.transcribe_wav(
            Path(args.wav),
            language=args.language,
            max_chunk_seconds=args.max_chunk_seconds,
            use_vad=not args.no_vad,
        )
        _atomic_write_json(Path(args.output), payload)
    finally:
        runtime.unload()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
