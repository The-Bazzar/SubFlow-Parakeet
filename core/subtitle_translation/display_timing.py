"""Export-only subtitle display timing smoothing (gap bridging, tail hold, scene cuts).

Raw acoustic word/event boundaries in `.beautified.json` remain untouched so
proofreading, MFA caches, and re-exports stay lossless. Display timing adjustments
are computed strictly as a pure projection during ASS/SRT export.
"""

from __future__ import annotations

import bisect
import copy
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

TEvent = TypeVar("TEvent")

_EPS = 1e-9
_CUT_END_GUARD_SECONDS = 0.05
_MIN_OVERLAP_SURVIVAL_SECONDS = 0.05


def _parse_nonnegative_float(
    values: Mapping[str, str],
    key: str,
    default: float,
    *,
    maximum: float | None = None,
) -> float:
    raw = str(values.get(key, "") or "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
    except ValueError as error:
        raise ValueError(f"{key} must be a finite number") from error
    if not math.isfinite(parsed) or parsed < 0.0:
        raise ValueError(f"{key} must be a non-negative finite number")
    if maximum is not None and parsed > maximum:
        raise ValueError(f"{key} must be <= {maximum}")
    return parsed


def _parse_bool(values: Mapping[str, str], key: str, default: bool) -> bool:
    raw = str(values.get(key, "") or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{key} must be 0/1 or a boolean value")


@dataclass(frozen=True)
class DisplayTimingConfig:
    """Configuration controlling export-only subtitle display timing (Aegisub TPP / SubtitleEdit inspired)."""

    gap_bridge_seconds: float = 0.0
    tail_hold_seconds: float = 0.0
    min_duration_seconds: float = 0.0
    min_gap_seconds: float = 0.08
    respect_scene_cuts: bool = True
    lead_in_seconds: float = 0.0
    target_cps: float = 0.0
    max_duration_seconds: float = 0.0
    scene_snap_seconds: float = 0.0

    @property
    def enabled(self) -> bool:
        return (
            self.gap_bridge_seconds > 0.0
            or self.tail_hold_seconds > 0.0
            or self.min_duration_seconds > 0.0
            or self.lead_in_seconds > 0.0
            or self.target_cps > 0.0
            or self.scene_snap_seconds > 0.0
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None) -> DisplayTimingConfig:
        """Load display timing settings from env.

        When `env` is None or omits these keys, smoothing defaults to disabled (0.0)
        so existing callers and tests expecting raw acoustic export remain unchanged.
        """
        if env is None:
            return cls()
        return cls(
            gap_bridge_seconds=_parse_nonnegative_float(
                env, "SUBTITLE_GAP_BRIDGE_SECONDS", 0.0, maximum=5.0
            ),
            tail_hold_seconds=_parse_nonnegative_float(
                env, "SUBTITLE_TAIL_HOLD_SECONDS", 0.0, maximum=3.0
            ),
            min_duration_seconds=_parse_nonnegative_float(
                env, "SUBTITLE_MIN_DURATION_SECONDS", 0.0, maximum=3.0
            ),
            min_gap_seconds=_parse_nonnegative_float(
                env, "SUBTITLE_MIN_GAP_SECONDS", 0.08, maximum=1.0
            ),
            respect_scene_cuts=_parse_bool(env, "SUBTITLE_RESPECT_SCENE_CUTS", True),
            lead_in_seconds=_parse_nonnegative_float(
                env, "SUBTITLE_LEAD_IN_SECONDS", 0.0, maximum=0.5
            ),
            target_cps=_parse_nonnegative_float(
                env, "SUBTITLE_TARGET_CPS", 0.0, maximum=40.0
            ),
            max_duration_seconds=_parse_nonnegative_float(
                env, "SUBTITLE_MAX_DURATION_SECONDS", 0.0, maximum=15.0
            ),
            scene_snap_seconds=_parse_nonnegative_float(
                env, "SUBTITLE_SCENE_SNAP_SECONDS", 0.0, maximum=0.5
            ),
        )


@dataclass(frozen=True)
class DisplayTimingStats:
    bridged_count: int = 0
    tail_held_count: int = 0
    overlap_fixed_count: int = 0
    scene_cut_clamped_count: int = 0
    lead_in_count: int = 0
    scene_cut_snapped_count: int = 0

    @property
    def changed(self) -> bool:
        return (
            self.bridged_count > 0
            or self.tail_held_count > 0
            or self.overlap_fixed_count > 0
            or self.scene_cut_clamped_count > 0
            or self.lead_in_count > 0
            or self.scene_cut_snapped_count > 0
        )


def load_scene_cuts(scenes_json_path: str | Path | None) -> tuple[float, ...]:
    """Load sorted finite scene-change timestamps from a sidecar `.scenes.json`."""
    if not scenes_json_path:
        return ()
    path = Path(scenes_json_path)
    if not path.is_file():
        return ()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    rows = payload.get("scene_changes") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return ()
    cuts: list[float] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_time = row.get("time")
        if isinstance(raw_time, (int, float)) and not isinstance(raw_time, bool):
            t_val = float(raw_time)
            if math.isfinite(t_val) and t_val > 0.0:
                cuts.append(t_val)
    cuts.sort()
    return tuple(cuts)


def _first_cut_in_range(sorted_cuts: Sequence[float], low: float, high: float) -> float | None:
    if not sorted_cuts or high < low:
        return None
    idx = bisect.bisect_left(sorted_cuts, low)
    if idx < len(sorted_cuts) and sorted_cuts[idx] <= high:
        return sorted_cuts[idx]
    return None


def _nearest_cut_within(sorted_cuts: Sequence[float], ts: float, radius: float) -> float | None:
    if not sorted_cuts or radius <= 0.0:
        return None
    idx = bisect.bisect_left(sorted_cuts, ts)
    best: float | None = None
    best_dist = radius + _EPS
    for pos in (idx - 1, idx):
        if 0 <= pos < len(sorted_cuts):
            dist = abs(sorted_cuts[pos] - ts)
            if dist <= best_dist:
                best_dist = dist
                best = sorted_cuts[pos]
    return best


def _last_cut_in_range(sorted_cuts: Sequence[float], low: float, high: float) -> float | None:
    if not sorted_cuts or high < low:
        return None
    idx = bisect.bisect_right(sorted_cuts, high) - 1
    if idx >= 0 and sorted_cuts[idx] >= low:
        return sorted_cuts[idx]
    return None


def _readable_char_count(ev: Any) -> int:
    text = str(getattr(ev, "zh", "") or getattr(ev, "en", "") or "").strip()
    return sum(1 for ch in text if ch.isalnum())


def apply_display_timing(
    events: Sequence[TEvent],
    config: DisplayTimingConfig,
    *,
    scene_cuts: Sequence[float] = (),
) -> tuple[list[TEvent], DisplayTimingStats]:
    """Return display-smoothed shallow copies of `events` without mutating inputs.

    Rules (adapted from Aegisub TPP / SubtitleEdit BeautifyTimeCodes + scene-cut protection):
    1. Optional lead-in (`lead_in_seconds`) pulls cue start slightly earlier after silence,
       clamped by `prev_display_end + min_gap_seconds` and any preceding scene cut.
    2. Optional shot-change snapping (`scene_snap_seconds`) snaps cue starts falling inside
       a hard-cut forbidden zone directly onto the cut frame.
    3. Accidental overlaps (`speech_end > next_start`) are trimmed to `next_start`
       provided the event still keeps positive duration (`> 0.05s`).
    4. Short gaps (`0 <= gap <= gap_bridge_seconds`) bridge directly to `next_start`
       for continuous subtitle blocks, unless a hard scene cut lies inside the gap
       (when `respect_scene_cuts=True`), in which case display ends cleanly on the cut.
    5. Longer pauses (`gap > gap_bridge_seconds`) and the final subtitle apply
       `tail_hold_seconds`, `min_duration_seconds`, and optional CPS-based reading duration
       (`target_cps`), capped by `max_duration_seconds`, `next_start - min_gap_seconds`, and scene cuts.
    """
    if not events or not config.enabled:
        return list(events), DisplayTimingStats()

    sorted_cuts: tuple[float, ...] = ()
    if config.respect_scene_cuts and scene_cuts:
        sorted_cuts = tuple(
            sorted(float(c) for c in scene_cuts if math.isfinite(c) and float(c) > 0.0)
        )

    total = len(events)
    any_events: Sequence[Any] = events
    # Pass 1: compute adjusted start times (lead-in + optional shot-change start snapping)
    adjusted_starts: list[float] = [float(ev.start) for ev in any_events]
    lead_in_count = 0
    scene_cut_snapped_count = 0

    if config.lead_in_seconds > 0.0 or (config.scene_snap_seconds > 0.0 and sorted_cuts):
        for idx, ev in enumerate(any_events):
            raw_start = adjusted_starts[idx]
            raw_end = float(ev.end)
            prev_raw_end = float(any_events[idx - 1].end) if idx > 0 else None
            floor = 0.0 if prev_raw_end is None else (prev_raw_end + config.min_gap_seconds)
            new_start = raw_start

            # Shot-change start snap (Netflix/TPP forbidden zone): snap start near a cut onto the cut.
            snapped = False
            if config.scene_snap_seconds > 0.0 and sorted_cuts:
                near_cut = _nearest_cut_within(sorted_cuts, raw_start, config.scene_snap_seconds)
                if (
                    near_cut is not None
                    and near_cut >= floor - _EPS
                    and near_cut < raw_end - _MIN_OVERLAP_SURVIVAL_SECONDS
                    and abs(near_cut - raw_start) > 1e-6
                ):
                    new_start = near_cut
                    scene_cut_snapped_count += 1
                    snapped = True

            # Lead-in: pull start slightly earlier when preceded by silence, never crossing a cut.
            if not snapped and config.lead_in_seconds > 0.0:
                candidate = max(floor, raw_start - config.lead_in_seconds)
                if candidate < raw_start - 1e-6:
                    blocking_cut = _last_cut_in_range(sorted_cuts, candidate, raw_start - _EPS)
                    if blocking_cut is not None:
                        candidate = max(candidate, blocking_cut)
                    if candidate < raw_start - 1e-6:
                        new_start = candidate
                        lead_in_count += 1

            adjusted_starts[idx] = new_start

    result: list[TEvent] = []
    bridged_count = 0
    tail_held_count = 0
    overlap_fixed_count = 0
    scene_cut_clamped_count = 0

    for idx, event in enumerate(events):
        ev: Any = event
        orig_start = float(ev.start)
        start = adjusted_starts[idx]
        speech_end = float(ev.end)
        next_start = adjusted_starts[idx + 1] if idx + 1 < total else None
        display_end = speech_end

        cps_desired_end = speech_end
        if config.target_cps > 0.0:
            chars = _readable_char_count(ev)
            if chars > 0:
                cps_desired_end = max(speech_end, start + (chars / config.target_cps))
        desired_hold = max(
            speech_end + config.tail_hold_seconds,
            start + config.min_duration_seconds,
            cps_desired_end,
        )
        if config.max_duration_seconds > 0.0:
            desired_hold = max(speech_end, min(desired_hold, start + config.max_duration_seconds))

        if next_start is not None:
            gap = next_start - speech_end
            if gap < -_EPS:
                # Eliminate accidental overlap (e.g. adjacent padded MFA windows).
                if next_start > start + _MIN_OVERLAP_SURVIVAL_SECONDS:
                    display_end = next_start
                    overlap_fixed_count += 1
            elif config.gap_bridge_seconds > 0.0 and gap <= config.gap_bridge_seconds + _EPS:
                cut = _first_cut_in_range(
                    sorted_cuts,
                    speech_end - _EPS,
                    next_start - _CUT_END_GUARD_SECONDS,
                )
                if cut is not None:
                    display_end = max(speech_end, cut)
                    scene_cut_clamped_count += 1
                else:
                    display_end = next_start
                    if gap > 1e-6:
                        bridged_count += 1
            else:
                ceiling = next_start - config.min_gap_seconds
                cut = _first_cut_in_range(sorted_cuts, speech_end - _EPS, ceiling)
                if cut is not None and cut < desired_hold:
                    ceiling = min(ceiling, cut)
                    scene_cut_clamped_count += 1
                display_end = max(speech_end, min(desired_hold, ceiling))
                if display_end > speech_end + 1e-6:
                    tail_held_count += 1
        else:
            desired = desired_hold
            cut = _first_cut_in_range(sorted_cuts, speech_end - _EPS, desired)
            if cut is not None and cut < desired:
                desired = cut
                scene_cut_clamped_count += 1
            display_end = max(speech_end, desired)
            if display_end > speech_end + 1e-6:
                tail_held_count += 1

        # Optional end shot-change snap: pull end slightly back onto a cut just before it to prevent 2-frame flash
        if config.scene_snap_seconds > 0.0 and sorted_cuts:
            near_end_cut = _nearest_cut_within(sorted_cuts, display_end, config.scene_snap_seconds)
            if (
                near_end_cut is not None
                and near_end_cut < display_end - 1e-6
                and near_end_cut >= speech_end - config.scene_snap_seconds
                and near_end_cut > start + _MIN_OVERLAP_SURVIVAL_SECONDS
            ):
                display_end = near_end_cut
                scene_cut_snapped_count += 1

        if abs(display_end - speech_end) > _EPS or abs(start - orig_start) > _EPS:
            cloned: Any = copy.copy(event)
            cloned.start = start
            cloned.end = display_end
            result.append(cloned)
        else:
            result.append(event)

    return result, DisplayTimingStats(
        bridged_count=bridged_count,
        tail_held_count=tail_held_count,
        overlap_fixed_count=overlap_fixed_count,
        scene_cut_clamped_count=scene_cut_clamped_count,
        lead_in_count=lead_in_count,
        scene_cut_snapped_count=scene_cut_snapped_count,
    )
