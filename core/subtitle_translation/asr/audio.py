"""Stdlib-only 16kHz PCM audio inspection, pause-aware window planning, and cropping."""

from __future__ import annotations

import array
import math
import sys
import uuid
import wave
from pathlib import Path

from .schema import DEFAULT_WINDOW_MAX_SECONDS, DEFAULT_WINDOW_TARGET_SECONDS, HARD_WINDOW_MAX_SECONDS, AudioWindow

CANONICAL_SAMPLE_RATE = 16000
FRAME_MS = 20


def read_wav_metadata(wav_path: str | Path) -> tuple[int, int, int, int]:
    """Return (sample_rate, channels, sample_width, num_frames) for a PCM WAV file."""
    path = Path(wav_path)
    if not path.is_file():
        raise ValueError(f"WAV file not found: {path}")
    with wave.open(str(path), "rb") as handle:
        sample_rate = handle.getframerate()
        channels = handle.getnchannels()
        sample_width = handle.getsampwidth()
        num_frames = handle.getnframes()
    if sample_rate <= 0 or channels <= 0 or sample_width <= 0:
        raise ValueError(f"invalid WAV parameters: {path}")
    return sample_rate, channels, sample_width, num_frames


def _frame_rms_profile(wav_path: Path, frame_samples: int) -> list[float]:
    """Compute per-frame RMS energy profile (NumPy vectorized fast path + stdlib fallback, averaging channels)."""
    with wave.open(str(wav_path), "rb") as handle:
        channels = handle.getnchannels()
        sample_width = handle.getsampwidth()
        if sample_width != 2:
            raise ValueError(f"expected 16-bit PCM WAV, got {sample_width * 8}-bit: {wav_path}")

        try:
            import numpy as np  # type: ignore[import-not-found]
        except ImportError:
            np = None

        profile: list[float] = []
        chunk_frames = frame_samples * 500  # 10-second chunks for high throughput
        if np is not None:
            leftover_np = np.empty(0, dtype=np.float32)
            while True:
                raw = handle.readframes(chunk_frames)
                if not raw:
                    break
                pcm = np.frombuffer(raw, dtype="<i2").astype(np.float32)
                if channels > 1:
                    usable = (pcm.size // channels) * channels
                    mono_np = pcm[:usable].reshape(-1, channels).mean(axis=1)
                else:
                    mono_np = pcm
                if leftover_np.size:
                    mono_np = np.concatenate((leftover_np, mono_np))
                    leftover_np = np.empty(0, dtype=np.float32)
                full_blocks = mono_np.size // frame_samples
                if full_blocks > 0:
                    blocks = mono_np[: full_blocks * frame_samples].reshape(full_blocks, frame_samples)
                    rms_vals = np.sqrt(np.mean(blocks * blocks, axis=1))
                    profile.extend(float(v) for v in rms_vals.tolist())
                rem = mono_np.size - full_blocks * frame_samples
                if rem > 0:
                    leftover_np = mono_np[full_blocks * frame_samples :]
            if leftover_np.size:
                profile.append(float(np.sqrt(np.mean(leftover_np * leftover_np))))
            return profile

        leftover = array.array("h")
        while True:
            raw = handle.readframes(chunk_frames)
            if not raw:
                break
            samples = array.array("h")
            samples.frombytes(raw)
            if sys.byteorder != "little":
                samples.byteswap()
            if channels > 1:
                n_frames = len(samples) // channels
                mono = array.array(
                    "h",
                    (
                        int(sum(samples[i * channels + c] for c in range(channels)) / channels)
                        for i in range(n_frames)
                    ),
                )
            else:
                mono = samples
            if leftover:
                leftover.extend(mono)
                mono = leftover
                leftover = array.array("h")
            offset = 0
            limit = len(mono)
            while offset + frame_samples <= limit:
                segment = mono[offset : offset + frame_samples]
                mean_sq = sum(sample * sample for sample in segment) / frame_samples
                profile.append(math.sqrt(mean_sq))
                offset += frame_samples
            if offset < limit:
                leftover = mono[offset:]
        if leftover:
            mean_sq = sum(sample * sample for sample in leftover) / len(leftover)
            profile.append(math.sqrt(mean_sq))
    return profile


def _subdivide_span_rms(
    rms_values: list[float],
    start_sample: int,
    end_sample: int,
    *,
    sample_rate: int,
    frame_samples: int,
    target_samples: int,
    max_samples: int,
    min_samples: int,
) -> list[tuple[int, int]]:
    """Subdivide [start_sample, end_sample) into <= max_samples spans at lowest 100ms RMS troughs."""
    spans: list[tuple[int, int]] = []
    cursor = start_sample
    while cursor < end_sample:
        remaining = end_sample - cursor
        if remaining <= max_samples:
            spans.append((cursor, end_sample))
            break

        # Search for the lowest-energy pause in [search_start, search_end].
        search_start = cursor + max(min_samples, int(target_samples * 0.6))
        search_end = min(end_sample, cursor + max_samples)
        # Avoid leaving a tiny trailing sliver (< 2s) if possible.
        if end_sample - search_end < int(2.0 * sample_rate) and search_end - search_start > int(4.0 * sample_rate):
            search_end = max(search_start + frame_samples, end_sample - int(2.0 * sample_rate))

        split_sample = min(search_end, cursor + target_samples)
        if rms_values:
            f_start = min(len(rms_values) - 1, search_start // frame_samples)
            f_end = min(len(rms_values) - 1, max(f_start, search_end // frame_samples))
            target_frame = min(f_end, max(f_start, (cursor + target_samples) // frame_samples))
            # Smooth over a 5-frame (~100ms) pause window and slightly prefer splits closer to target.
            best_score = float("inf")
            best_frame = target_frame
            window_radius = 2
            span = max(1, f_end - f_start)
            for idx in range(f_start, f_end + 1):
                lo = max(0, idx - window_radius)
                hi = min(len(rms_values), idx + window_radius + 1)
                local_rms = sum(rms_values[lo:hi]) / (hi - lo)
                distance_penalty = 1.0 + 0.15 * abs(idx - target_frame) / span
                score = local_rms * distance_penalty
                if score < best_score:
                    best_score = score
                    best_frame = idx
            split_sample = min(search_end, max(search_start, (best_frame + 1) * frame_samples))

        if split_sample <= cursor:
            split_sample = min(end_sample, cursor + max_samples)
        spans.append((cursor, split_sample))
        cursor = split_sample
    return spans


def plan_audio_windows(
    wav_path: str | Path,
    *,
    target_seconds: float = DEFAULT_WINDOW_TARGET_SECONDS,
    max_seconds: float = DEFAULT_WINDOW_MAX_SECONDS,
    min_seconds: float = 5.0,
) -> list[AudioWindow]:
    """Partition audio into bounded, pause-aligned windows strictly within max_seconds.

    Guarantees:
    - Exact integer sample boundaries (`0 <= start_sample < end_sample <= num_frames`).
    - Every window duration <= min(max_seconds, HARD_WINDOW_MAX_SECONDS) so downstream
      windowed MFA (60s cap) always receives eligible coarse ranges.
    - Full coverage of audio without dropping quiet speech.
    """
    path = Path(wav_path)
    sample_rate, _channels, sample_width, num_frames = read_wav_metadata(path)
    if num_frames <= 0:
        return []
    effective_max = min(float(max_seconds), HARD_WINDOW_MAX_SECONDS)
    effective_target = min(float(target_seconds), effective_max)
    effective_min = min(float(min_seconds), effective_target * 0.5)
    duration = num_frames / sample_rate
    if duration <= effective_max:
        return [AudioWindow("win_0001", 0, num_frames, sample_rate)]

    frame_samples = max(1, int(round(sample_rate * FRAME_MS / 1000.0)))
    rms_values = _frame_rms_profile(path, frame_samples) if sample_width == 2 else []

    max_samples = int(round(effective_max * sample_rate))
    target_samples = int(round(effective_target * sample_rate))
    min_samples = max(frame_samples, int(round(effective_min * sample_rate)))

    spans = _subdivide_span_rms(
        rms_values,
        0,
        num_frames,
        sample_rate=sample_rate,
        frame_samples=frame_samples,
        target_samples=target_samples,
        max_samples=max_samples,
        min_samples=min_samples,
    )
    return [
        AudioWindow(f"win_{idx:04d}", s, e, sample_rate)
        for idx, (s, e) in enumerate(spans, start=1)
    ]


def plan_vad_rms_windows(
    wav_path: str | Path,
    speech_regions: list[tuple[int, int]] | tuple[tuple[int, int], ...],
    *,
    target_seconds: float = DEFAULT_WINDOW_TARGET_SECONDS,
    max_seconds: float = DEFAULT_WINDOW_MAX_SECONDS,
    min_seconds: float = 5.0,
    merge_gap_seconds: float = 1.5,
) -> list[AudioWindow]:
    """Two-stage anti-word-cut window planner: coarse VAD speech islands + RMS trough subdivision.

    Stage 1 (VAD) removes long non-speech / BGM stretches without imposing a hard max cut.
    Stage 2 (RMS trough) subdivides any continuous speech island exceeding `max_seconds` at
    its lowest 100ms smoothed RMS energy dip, preventing mid-word slicing on fast narration.
    """
    path = Path(wav_path)
    sample_rate, _channels, sample_width, num_frames = read_wav_metadata(path)
    if num_frames <= 0:
        return []

    cleaned: list[tuple[int, int]] = []
    for raw_start, raw_end in speech_regions:
        s = max(0, min(num_frames, int(raw_start)))
        e = max(0, min(num_frames, int(raw_end)))
        if e > s:
            cleaned.append((s, e))
    if not cleaned:
        return plan_audio_windows(
            path,
            target_seconds=target_seconds,
            max_seconds=max_seconds,
            min_seconds=min_seconds,
        )

    cleaned.sort()
    effective_max = min(float(max_seconds), HARD_WINDOW_MAX_SECONDS)
    effective_target = min(float(target_seconds), effective_max)
    effective_min = min(float(min_seconds), effective_target * 0.5)
    max_samples = int(round(effective_max * sample_rate))
    target_samples = int(round(effective_target * sample_rate))
    min_samples = max(1, int(round(effective_min * sample_rate)))
    merge_gap_samples = max(0, int(round(merge_gap_seconds * sample_rate)))

    # Merge closely spaced VAD islands as long as merged span stays <= target_samples
    # (or overlaps/abuts). Genuine long silences/BGM (> merge_gap_seconds) remain skipped.
    merged: list[tuple[int, int]] = []
    for s, e in cleaned:
        if not merged:
            merged.append((s, e))
            continue
        prev_s, prev_e = merged[-1]
        if s <= prev_e or (s - prev_e <= merge_gap_samples and (e - prev_s) <= target_samples):
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))

    needs_rms = any((e - s) > max_samples for s, e in merged)
    frame_samples = max(1, int(round(sample_rate * FRAME_MS / 1000.0)))
    rms_values = _frame_rms_profile(path, frame_samples) if (needs_rms and sample_width == 2) else []

    final_spans: list[tuple[int, int]] = []
    for s, e in merged:
        if (e - s) <= max_samples:
            final_spans.append((s, e))
        else:
            final_spans.extend(
                _subdivide_span_rms(
                    rms_values,
                    s,
                    e,
                    sample_rate=sample_rate,
                    frame_samples=frame_samples,
                    target_samples=target_samples,
                    max_samples=max_samples,
                    min_samples=min_samples,
                )
            )
    return [
        AudioWindow(f"win_{idx:04d}", s, e, sample_rate)
        for idx, (s, e) in enumerate(final_spans, start=1)
    ]


def crop_wav_window(wav_path: str | Path, destination: str | Path, start_sample: int, end_sample: int) -> Path:
    """Atomically extract [start_sample, end_sample) from a WAV file."""
    source_path = Path(wav_path)
    dest_path = Path(destination)
    if start_sample < 0 or end_sample <= start_sample:
        raise ValueError(f"invalid sample range: [{start_sample}, {end_sample})")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = dest_path.with_name(f".{dest_path.stem}.{uuid.uuid4().hex}.wav")
    try:
        with wave.open(str(source_path), "rb") as src, wave.open(str(temporary), "wb") as dst:
            params = src.getparams()
            if end_sample > params.nframes:
                raise ValueError(
                    f"sample range [{start_sample}, {end_sample}) exceeds WAV length {params.nframes}"
                )
            dst.setnchannels(params.nchannels)
            dst.setsampwidth(params.sampwidth)
            dst.setframerate(params.framerate)
            src.setpos(start_sample)
            remaining = end_sample - start_sample
            chunk_frames = max(1, params.framerate * 30)
            while remaining > 0:
                count = min(remaining, chunk_frames)
                data = src.readframes(count)
                if not data:
                    raise ValueError(f"truncated WAV while cropping {source_path}")
                dst.writeframes(data)
                remaining -= count
        temporary.replace(dest_path)
    finally:
        temporary.unlink(missing_ok=True)
    return dest_path
