"""Real-time per-stage pipeline progress tracker parsed from structured & tool stdout logs."""

from __future__ import annotations

import re
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

STAGE_LABELS: dict[str, str] = {
    "download": "下载",
    "prepare": "稳轴转码",
    "whisper": "语音识别",
    "glossary": "词表审阅",
    "translate": "翻译断句",
    "harness": "AI Harness",
    "mfa": "MFA 对轴",
    "scene_detection": "场景检测",
    "proofread": "独立校对",
    "export": "导出字幕",
    "burn": "字幕硬压",
    "existing_ass": "已有字幕",
    "merge-ass": "合并字幕",
    "setup-asr": "安装 ASR",
    "setup-mfa": "安装 MFA",
    "init": "初始化配置",
    "batch": "批量处理",
}

STAGE_WEIGHTS: dict[str, float] = {
    "download": 14.0,
    "prepare": 11.0,
    "whisper": 20.0,
    "glossary": 10.0,
    "translate": 26.0,
    "harness": 32.0,
    "mfa": 12.0,
    "scene_detection": 6.0,
    "proofread": 12.0,
    "export": 3.0,
    "burn": 18.0,
    "existing_ass": 4.0,
}

_STAGE_ALIASES: dict[str, str] = {
    "download": "download",
    "prepare": "prepare",
    "prepare_video": "prepare",
    "prepare-video": "prepare",
    "whisper": "whisper",
    "transcribe": "whisper",
    "transcribe_video": "whisper",
    "extract_audio": "whisper",
    "glossary": "glossary",
    "source_review": "glossary",
    "glossary/source_review": "glossary",
    "translate": "translate",
    "harness": "harness",
    "mfa": "mfa",
    "scene_detection": "scene_detection",
    "proofread": "proofread",
    "export": "export",
    "postprocess": "export",
    "burn": "burn",
    "existing_ass": "existing_ass",
    "merge-ass": "merge-ass",
    "setup-asr": "setup-asr",
    "setup-mfa": "setup-mfa",
    "init": "init",
    "batch": "batch",
}

_YTDLP_PCT_RE = re.compile(
    r"\[download\]\s+(?P<pct>\d+(?:\.\d+)?)%\s+of\s+~?\s*(?P<size>[^\s]+)"
    r"(?:\s+at\s+(?P<speed>[^\s]+))?(?:\s+ETA\s+(?P<eta>[^\s]+))?"
    r"(?:.*?\(frag\s+(?P<frag>\d+/\d+)\))?",
    re.IGNORECASE,
)
_FFMPEG_DUR_RE = re.compile(r"Duration:\s*(?P<h>\d+):(?P<m>\d+):(?P<s>\d+(?:\.\d+)?)")
_FFMPEG_TIME_RE = re.compile(r"time=(?P<h>\d+):(?P<m>\d+):(?P<s>\d+(?:\.\d+)?)")
_FFMPEG_SPEED_RE = re.compile(r"speed=\s*(?P<speed>[\d.]+x)")
_CHUNK_RE = re.compile(r"transcribing\s+chunk\s+(?P<cur>\d+)\s*/\s*(?P<tot>\d+)", re.IGNORECASE)
_VAD_RE = re.compile(r"detected\s+(?P<n>\d+)\s+speech\s+chunk", re.IGNORECASE)
_FINISHED_RE = re.compile(r"finished\s+in\s+(?P<sec>\d+(?:\.\d+)?)s", re.IGNORECASE)
_HARNESS_LAUNCH_RE = re.compile(r"Launching\s+harness\s+provider=(?P<prov>[^\s]+).*?units=(?P<units>\d+)", re.IGNORECASE)
_HARNESS_PLAN_RE = re.compile(r"\[Plan\]\s*\((?P<cur>\d+)/(?P<tot>\d+)\)\s*(?P<desc>.+)")
_HARNESS_COMMIT_PARTS_RE = re.compile(r"\[Gate\]\s+commit-review\s*->\s*OK\s*\(.*?parts=(?P<parts>\d+)", re.IGNORECASE)
_HARNESS_PART_RE = re.compile(r"\[Write\]\s+out/subtitles_part_(?P<part>\d+)\.json", re.IGNORECASE)
_HARNESS_IMPORT_RE = re.compile(r"Imported\s+verified\s+harness\s+bundle:\s+sentences=(?P<s>\d+)\s+events=(?P<e>\d+)", re.IGNORECASE)
_MFA_WINDOWS_RE = re.compile(r"aligning\s+(?P<n>\d+)\s+window", re.IGNORECASE)
_SPONSORBLOCK_FOUND_RE = re.compile(r"\[SponsorBlock\]\s+Found\s+(?P<n>\d+)\s+segment", re.IGNORECASE)
_TQDM_PCT_RE = re.compile(r"(?P<pct>\d{1,3})%\s*[|━─]")
_MFA_DONE_RE = re.compile(r"Everything\s+took\s+(?P<sec>\d+(?:\.\d+)?)\s+seconds", re.IGNORECASE)
_LOG_TS_RE = re.compile(r"^(?P<iso>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?)")

_HARNESS_PLAN_ZH: list[tuple[str, str, int]] = [
    ("read inputs", "读取文本与规范", 12),
    ("research terms", "查证术语与词表", 28),
    ("review source", "审阅听录原文", 46),
    ("translate and split", "翻译与智能断句", 62),
    ("metadata", "翻译视频简介", 86),
    ("verify final", "校验最终输出", 94),
]

_MFA_MILESTONES: list[tuple[str, str, int]] = [
    ("mfa audio: starting", "提取对轴音频…", 6),
    ("generating pronunciations", "G2P 发音预测…", 20),
    ("generating mfccs", "提取 MFCC 声学特征…", 34),
    ("calculating cmvn", "计算声学归一化…", 46),
    ("generating final features", "生成最终声学特征…", 52),
    ("creating corpus split", "切分对齐语料…", 58),
    ("compiling training graphs", "编译声学对齐图…", 64),
    ("performing first-pass alignment", "一阶段声学对齐…", 72),
    ("generating alignments", "生成精准时间对齐…", 78),
    ("collecting phone and word alignments", "提取词级时间戳…", 86),
    ("analyzing alignment quality", "校验对齐质量…", 92),
    ("exporting alignment textgrids", "导出 TextGrid…", 96),
]


def normalize_stage_key(raw: str | None) -> str:
    clean = (raw or "").strip().lower()
    if not clean:
        return ""
    if clean.startswith("harness"):
        return "harness"
    return _STAGE_ALIASES.get(clean, clean)


def stage_label(stage_key: str) -> str:
    norm = normalize_stage_key(stage_key)
    if norm in STAGE_LABELS:
        return STAGE_LABELS[norm]
    labels = {
        "done": "已完成",
        "succeeded": "已完成",
        "queued": "排队中",
        "stopping": "停止中",
        "force-stopping": "强制停止",
        "cancelled": "已取消",
        "failed": "失败",
        "interrupted": "已中断",
        "running": "运行中",
        "pipeline": "准备中",
    }
    return labels.get(norm, stage_key or "准备中")


def format_duration_short(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return ""
    sec = int(round(seconds))
    if sec < 60:
        return f"{sec}s"
    m, s = divmod(sec, 60)
    if m < 60:
        return f"{m}m{s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m"


def _hms_to_seconds(h: str, m: str, s: str) -> float:
    return int(h) * 3600.0 + int(m) * 60.0 + float(s)


def build_planned_stages(command: str, raw_stages: Sequence[str] | None = None) -> list[str]:
    """Normalize planned stage sequence and ensure export stage is represented when applicable."""
    out: list[str] = []
    for item in (raw_stages or [command]):
        key = normalize_stage_key(item)
        if not key or key in {"pipeline", "run"}:
            continue
        if key not in out:
            out.append(key)

    if command == "pipeline" and not out:
        out = ["download", "prepare", "whisper", "harness", "mfa", "scene_detection", "export"]

    # Real pipeline / translate / proofread runs always end with subtitle export before optional burn
    if command in {"pipeline", "translate", "proofread"} and "export" not in out and "existing_ass" not in out:
        if "burn" in out:
            out.insert(out.index("burn"), "export")
        else:
            out.append("export")
    return out


class StageProgressTracker:
    """Stateful per-job stage & sub-progress tracker driven by live worker log entries."""

    def __init__(self, command: str, planned_stages: Sequence[str] | None = None) -> None:
        self.command = command
        keys = build_planned_stages(command, planned_stages)
        self._stages: list[dict[str, Any]] = [
            {
                "key": k,
                "label": stage_label(k),
                "status": "pending",  # pending | running | done | failed | skipped | cancelled
                "percent": 0,
                "detail": "",
                "elapsed_sec": None,
            }
            for k in keys
        ]
        self._stage_start_mono: dict[str, float] = {}
        self._stage_start_ts: dict[str, float] = {}
        self._job_start_mono: float = time.monotonic()
        self._last_log_ts: float | None = None
        self._current_key: str | None = None
        self._media_duration_sec: float = 0.0
        self._download_dest_count: int = 0
        self._download_stream_pct: float = 0.0
        self._prepare_encoder: str = ""
        self._harness_parts_done: int = 0
        self._harness_total_parts: int = 0
        self._harness_units: int = 0

    def _find_stage(self, key: str) -> dict[str, Any] | None:
        for st in self._stages:
            if st["key"] == key:
                return st
        return None

    def _ensure_stage(self, key: str) -> dict[str, Any]:
        existing = self._find_stage(key)
        if existing is not None:
            return existing
        st = {
            "key": key,
            "label": stage_label(key),
            "status": "pending",
            "percent": 0,
            "detail": "",
            "elapsed_sec": None,
        }
        # Insert dynamically discovered stage cleanly before export/burn if applicable
        insert_at = len(self._stages)
        if key not in {"export", "burn"}:
            for idx, item in enumerate(self._stages):
                if item["key"] in {"export", "burn"}:
                    insert_at = idx
                    break
        self._stages.insert(insert_at, st)
        return st

    def _mark_done(self, key: str, elapsed_override: float | None = None) -> bool:
        st = self._find_stage(key)
        if st is None:
            return False
        changed = False
        if st["status"] != "done":
            st["status"] = "done"
            changed = True
        if st["percent"] != 100:
            st["percent"] = 100
            changed = True
        if elapsed_override is not None:
            st["elapsed_sec"] = round(float(elapsed_override), 1)
            changed = True
        elif st["elapsed_sec"] is None:
            if self._last_log_ts is not None and key in self._stage_start_ts:
                st["elapsed_sec"] = round(max(0.0, self._last_log_ts - self._stage_start_ts[key]), 1)
                changed = True
            elif key in self._stage_start_mono:
                st["elapsed_sec"] = round(max(0.0, time.monotonic() - self._stage_start_mono[key]), 1)
                changed = True
        if self._current_key == key:
            self._current_key = None
        return changed

    def _activate_stage(self, key: str, detail: str = "") -> bool:
        st = self._ensure_stage(key)
        changed = False
        if self._current_key and self._current_key != key:
            prev = self._find_stage(self._current_key)
            if prev is not None and prev["status"] == "running":
                self._mark_done(self._current_key)
                changed = True
        # Mark any earlier pending stages as skipped only if they appear before the newly started stage
        # (e.g. cached video skipped download/prepare)
        idx = self._stages.index(st)
        for earlier in self._stages[:idx]:
            if earlier["status"] == "pending":
                earlier["status"] = "skipped"
                earlier["percent"] = 100
                changed = True

        if st["status"] != "running":
            st["status"] = "running"
            if key not in self._stage_start_mono:
                self._stage_start_mono[key] = time.monotonic()
            if self._last_log_ts is not None and key not in self._stage_start_ts:
                self._stage_start_ts[key] = self._last_log_ts
            changed = True
        if detail and st["detail"] != detail:
            st["detail"] = detail
            changed = True
        self._current_key = key
        return changed

    def _set_progress(self, key: str, percent: int | None = None, detail: str | None = None) -> bool:
        st = self._ensure_stage(key)
        changed = False
        if st["status"] != "running":
            changed = self._activate_stage(key) or changed
        if percent is not None:
            clamped = max(0, min(99, int(percent)))
            # Keep progress monotonic inside a stage unless explicitly moving upward
            if clamped > int(st["percent"] or 0):
                st["percent"] = clamped
                changed = True
        if detail is not None and detail != st["detail"]:
            st["detail"] = detail
            changed = True
        return changed

    def feed_event(self, event: Mapping[str, Any]) -> tuple[bool, bool]:
        """Consume one structured JSONL event from ``events.py``; authoritative over regex log scraping."""
        kind = str(event.get("kind") or "").strip().lower()
        raw_stage = str(event.get("stage") or "").strip()
        norm_stage = normalize_stage_key(raw_stage) if raw_stage else ""
        detail = str(event.get("detail") or "").strip()
        stage_changed = False
        prog_changed = False

        if kind == "stage_start" and norm_stage:
            existing = self._find_stage(norm_stage)
            if existing is None or existing["status"] != "done":
                stage_changed = self._activate_stage(norm_stage, detail) or stage_changed
            return stage_changed, prog_changed

        if kind == "stage_progress":
            target_key = norm_stage or self._current_key or ""
            if target_key:
                raw_pct = event.get("percent")
                pct = int(raw_pct) if isinstance(raw_pct, (int, float)) else None
                prog_changed = self._set_progress(target_key, pct, detail or None) or prog_changed
            return stage_changed, prog_changed

        if kind == "stage_finish" and norm_stage:
            raw_elapsed = event.get("elapsed_sec")
            elapsed = float(raw_elapsed) if isinstance(raw_elapsed, (int, float)) else None
            ev_status = str(event.get("status") or "done").strip().lower()
            st = self._ensure_stage(norm_stage)
            if ev_status in {"done", "skipped"}:
                if ev_status == "skipped":
                    st["status"] = "skipped"
                    st["percent"] = 100
                    stage_changed = True
                else:
                    stage_changed = self._mark_done(norm_stage, elapsed_override=elapsed) or stage_changed
            elif ev_status in {"failed", "cancelled"}:
                st["status"] = ev_status
                if elapsed is not None:
                    st["elapsed_sec"] = round(elapsed, 1)
                if detail:
                    st["detail"] = detail
                if self._current_key == norm_stage:
                    self._current_key = None
                stage_changed = True
            return stage_changed, prog_changed

        if kind == "warning" and detail:
            target_key = norm_stage or self._current_key or ""
            if target_key:
                prog_changed = self._set_progress(target_key, None, detail) or prog_changed
            return stage_changed, prog_changed

        return stage_changed, prog_changed

    def feed_entry(self, entry: Mapping[str, Any]) -> tuple[bool, bool]:
        """Consume one parsed log entry; returns (stage_transitioned, subprogress_changed)."""
        raw_stage = str(entry.get("stage") or "").strip()
        msg = str(entry.get("message") or entry.get("text") or "").strip()
        low = msg.lower()
        if not msg and not raw_stage:
            return False, False

        raw_ts = str(entry.get("timestamp") or "").strip()
        if raw_ts:
            m_ts = _LOG_TS_RE.match(raw_ts)
            if m_ts:
                try:
                    from datetime import datetime

                    self._last_log_ts = datetime.fromisoformat(m_ts.group("iso")).timestamp()
                except ValueError:
                    pass

        stage_changed = False
        prog_changed = False

        norm_stage = normalize_stage_key(raw_stage) if raw_stage and raw_stage.lower() != "run" else ""

        # ── Global media duration capture (used by prepare / scene_detection / burn) ──
        dur_m = _FFMPEG_DUR_RE.search(msg)
        if dur_m:
            dur = _hms_to_seconds(dur_m.group("h"), dur_m.group("m"), dur_m.group("s"))
            if dur > 1.0:
                self._media_duration_sec = dur

        # ── 1. Download detection (yt-dlp logs under stage='run' or raw stdout) ──
        if (
            norm_stage == "download"
            or "yt-dlp:" in low
            or "yt-dlp cache cleanup" in low
            or msg.startswith(("[youtube]", "[download]", "[hlsnative]", "[SponsorBlock]", "[Merger]", "[ModifyChapters]", "[EmbedThumbnail]", "[ThumbnailsConvertor]"))
        ):
            if self._current_key != "download":
                stage_changed = self._activate_stage("download", "准备下载…") or stage_changed
            if "yt-dlp cache cleanup" in low:
                prog_changed = self._set_progress("download", 1, "清理 yt-dlp 缓存…") or prog_changed
            elif "resolving video title" in low:
                prog_changed = self._set_progress("download", 2, "解析视频标题…") or prog_changed
            elif "downloading webpage" in low or "[jsc:" in low or "extracting url" in low:
                prog_changed = self._set_progress("download", 3, "解析视频信息与格式…") or prog_changed
            elif (sb_m := _SPONSORBLOCK_FOUND_RE.search(msg)):
                prog_changed = self._set_progress("download", 5, f"检测到 {sb_m.group('n')} 段广告片段") or prog_changed
            elif msg.startswith("[download] Destination:"):
                self._download_dest_count += 1
                self._download_stream_pct = 0.0
                label = "下载视频轨…" if self._download_dest_count == 1 else "下载音频轨…"
                base_pct = 6 if self._download_dest_count == 1 else 86
                prog_changed = self._set_progress("download", base_pct, label) or prog_changed
            elif (dl_m := _YTDLP_PCT_RE.search(msg)):
                raw_pct = float(dl_m.group("pct"))
                self._download_stream_pct = raw_pct
                scaled = 6 + int(round(raw_pct * 0.8)) if self._download_dest_count <= 1 else 86 + int(round(raw_pct * 0.1))
                parts = [f"{raw_pct:.1f}%"]
                speed = dl_m.group("speed")
                eta = dl_m.group("eta")
                frag = dl_m.group("frag")
                if speed and speed.lower() != "unknown":
                    parts.append(speed)
                if eta and eta.lower() != "unknown" and eta != "00:00":
                    parts.append(f"剩余 {eta}")
                if frag:
                    parts.append(f"分片 {frag}")
                prog_changed = self._set_progress("download", min(96, scaled), " · ".join(parts)) or prog_changed
            elif msg.startswith("[Merger]"):
                prog_changed = self._set_progress("download", 97, "合并音视频流…") or prog_changed
            elif msg.startswith("[ModifyChapters]"):
                prog_changed = self._set_progress("download", 98, "切除 SponsorBlock 广告片段…") or prog_changed
            elif msg.startswith(("[Metadata]", "[EmbedThumbnail]")):
                prog_changed = self._set_progress("download", 99, "写入封面与元数据…") or prog_changed
            return stage_changed, prog_changed

        # Run started marks end of download phase when download was running
        if raw_stage.lower() == "run" and "run started;" in low and self._current_key == "download":
            stage_changed = self._mark_done("download") or stage_changed

        # ── 2. Explicit Loguru stage transitions ──
        if norm_stage in {"prepare", "whisper", "glossary", "translate", "harness", "mfa", "scene_detection", "proofread", "export", "burn"}:
            # Special case: finish_timing wraps scene_detection in real pipeline logs;
            # never re-activate mfa when finish_timing: finished arrives right after scene_detection!
            if norm_stage == "mfa" and "finish_timing: finished" in low:
                fin = _FINISHED_RE.search(msg)
                elapsed = float(fin.group("sec")) if fin else None
                mfa_st = self._find_stage("mfa")
                if mfa_st is not None and mfa_st["status"] != "done":
                    stage_changed = self._mark_done("mfa", elapsed_override=elapsed) or stage_changed
                return stage_changed, prog_changed

            if ": finished" in low or "finished in " in low:
                fin = _FINISHED_RE.search(msg)
                elapsed = float(fin.group("sec")) if fin else None
                stage_changed = self._mark_done(norm_stage, elapsed_override=elapsed) or stage_changed
                return stage_changed, prog_changed

            if self._current_key != norm_stage:
                # Don't re-open a stage already marked done
                existing = self._find_stage(norm_stage)
                if existing is None or existing["status"] != "done":
                    stage_changed = self._activate_stage(norm_stage) or stage_changed

        active_key = norm_stage or self._current_key or ""

        # ── 3. Intra-stage progress parsing ──
        if active_key == "prepare":
            if "prepare-video:" in low:
                enc = msg.split(":", 1)[-1].strip()
                self._prepare_encoder = enc
                prog_changed = self._set_progress("prepare", 4, f"使用 {enc} 稳轴转码…") or prog_changed
            elif (tm := _FFMPEG_TIME_RE.search(msg)) and self._media_duration_sec > 1.0:
                cur_s = _hms_to_seconds(tm.group("h"), tm.group("m"), tm.group("s"))
                pct = max(1, min(99, int(round((cur_s / self._media_duration_sec) * 100))))
                sp_m = _FFMPEG_SPEED_RE.search(msg)
                sp = f" · {sp_m.group('speed')}" if sp_m else ""
                enc = f"{self._prepare_encoder} · " if self._prepare_encoder else ""
                prog_changed = self._set_progress("prepare", pct, f"{enc}{pct}%{sp}") or prog_changed

        elif active_key == "whisper":
            if "ffmpeg audio: starting" in low:
                prog_changed = self._set_progress("whisper", 5, "提取 16kHz 单声道音频…") or prog_changed
            elif msg.startswith("ASR:"):
                model_hint = msg[4:].strip().split(" via ")[0].strip()[:36]
                prog_changed = self._set_progress("whisper", 10, f"加载 {model_hint}…") or prog_changed
            elif (vad_m := _VAD_RE.search(msg)):
                prog_changed = self._set_progress("whisper", 15, f"VAD 切分 {vad_m.group('n')} 段语音") or prog_changed
            elif (ch_m := _CHUNK_RE.search(msg)):
                cur, tot = int(ch_m.group("cur")), max(1, int(ch_m.group("tot")))
                pct = 15 + int(round((cur / tot) * 83))
                prog_changed = self._set_progress("whisper", pct, f"识别第 {cur}/{tot} 段 ({int(round(cur / tot * 100))}%)") or prog_changed
            elif (tq_m := _TQDM_PCT_RE.search(msg)):
                pct = 15 + int(round(min(100, int(tq_m.group("pct"))) * 0.83))
                prog_changed = self._set_progress("whisper", pct, f"识别进度 {tq_m.group('pct')}%") or prog_changed

        elif active_key == "harness":
            if (lh_m := _HARNESS_LAUNCH_RE.search(msg)):
                self._harness_units = int(lh_m.group("units"))
                prog_changed = self._set_progress("harness", 5, f"启动 {lh_m.group('prov').upper()}（{self._harness_units} 句）") or prog_changed
            elif (pl_m := _HARNESS_PLAN_RE.search(msg)):
                cur, tot = int(pl_m.group("cur")), max(1, int(pl_m.group("tot")))
                desc_raw = pl_m.group("desc").strip()
                desc_low = desc_raw.lower()
                zh_desc = desc_raw[:28]
                pct = int(round(((cur - 0.5) / tot) * 92))
                for needle, label_zh, fixed_pct in _HARNESS_PLAN_ZH:
                    if needle in desc_low:
                        zh_desc = label_zh
                        pct = fixed_pct
                        break
                prog_changed = self._set_progress("harness", pct, f"步骤 {cur}/{tot} · {zh_desc}") or prog_changed
            elif "[Search] querying:" in msg:
                prog_changed = self._set_progress("harness", None, "联网查证专有名词与出处…") or prog_changed
            elif "[Write] out/glossary.md" in msg:
                prog_changed = self._set_progress("harness", 38, "已生成术语词表 glossary.md") or prog_changed
            elif "[Write] out/source_review.json" in msg:
                prog_changed = self._set_progress("harness", 52, "已完成原文审阅 source_review.json") or prog_changed
            elif (cm_m := _HARNESS_COMMIT_PARTS_RE.search(msg)):
                self._harness_total_parts = max(1, int(cm_m.group("parts")))
                prog_changed = self._set_progress("harness", 58, f"Phase 1 通过，共 {self._harness_total_parts} 个待译分片") or prog_changed
            elif (pt_m := _HARNESS_PART_RE.search(msg)):
                self._harness_parts_done = max(self._harness_parts_done, int(pt_m.group("part")))
                est_total_parts = (
                    self._harness_total_parts
                    if self._harness_total_parts > 0
                    else (max(self._harness_parts_done, (self._harness_units + 39) // 40) if self._harness_units else max(3, self._harness_parts_done))
                )
                frac = min(1.0, self._harness_parts_done / max(1, est_total_parts))
                pct = 62 + int(round(frac * 24))
                label = (
                    f"已完成翻译分片 {self._harness_parts_done}/{est_total_parts}"
                    if self._harness_total_parts > 0
                    else f"已完成翻译分片 Part {self._harness_parts_done}"
                )
                prog_changed = self._set_progress("harness", pct, label) or prog_changed
            elif "[Write] out/metadata.json" in msg:
                prog_changed = self._set_progress("harness", 90, "已生成中文简介与元数据") or prog_changed
            elif "[Heartbeat]" in msg:
                prog_changed = self._set_progress("harness", None, msg.replace("[Heartbeat]", "").strip()) or prog_changed
            elif "[Network]" in msg or "[Stream]" in msg or "[Watchdog]" in msg:
                detail_txt = re.sub(r"^\[(?:Network|Stream|Watchdog)\]\s*", "", msg).strip()
                prog_changed = self._set_progress("harness", None, detail_txt) or prog_changed
            elif "Resuming interrupted Phase 1" in msg:
                prog_changed = self._set_progress("harness", 12, "自动续接上次中断的 Phase 1 会话…") or prog_changed
            elif "Resuming partial harness bundle" in msg:
                prog_changed = self._set_progress("harness", 58, "自动续传上次已完成分片…") or prog_changed
            elif (imp_m := _HARNESS_IMPORT_RE.search(msg)):
                prog_changed = self._set_progress("harness", 98, f"已导入 {imp_m.group('s')} 句 / {imp_m.group('e')} 条字幕") or prog_changed

        elif active_key == "mfa":
            if (md := _MFA_DONE_RE.search(msg)):
                stage_changed = self._mark_done("mfa", elapsed_override=float(md.group("sec"))) or stage_changed
            elif "finished exporting textgrids" in low:
                prog_changed = self._set_progress("mfa", 99, "TextGrid 导出完成") or prog_changed
            elif (mw := _MFA_WINDOWS_RE.search(msg)):
                prog_changed = self._set_progress("mfa", 12, f"对齐 {mw.group('n')} 个句段窗口…") or prog_changed
            else:
                for needle, desc_zh, pct in _MFA_MILESTONES:
                    if needle in low:
                        prog_changed = self._set_progress("mfa", pct, desc_zh) or prog_changed
                        break

        elif active_key == "scene_detection":
            if "scene detection:" in low:
                prog_changed = self._set_progress("scene_detection", 12, "分析视频镜头切点…") or prog_changed
            elif (tm := _FFMPEG_TIME_RE.search(msg)) and self._media_duration_sec > 1.0:
                cur_s = _hms_to_seconds(tm.group("h"), tm.group("m"), tm.group("s"))
                pct = max(12, min(99, int(round((cur_s / self._media_duration_sec) * 100))))
                sp_m = _FFMPEG_SPEED_RE.search(msg)
                sp = f" · {sp_m.group('speed')}" if sp_m else ""
                prog_changed = self._set_progress("scene_detection", pct, f"检测镜头 {pct}%{sp}") or prog_changed

        elif active_key == "export":
            if "export_subtitles: started" in low:
                prog_changed = self._set_progress("export", 35, "导出双语 ASS / SRT…") or prog_changed
            elif "display timing:" in low:
                prog_changed = self._set_progress("export", 80, "优化起止时间与镜头贴合…") or prog_changed

        elif active_key == "burn":
            if (tm := _FFMPEG_TIME_RE.search(msg)) and self._media_duration_sec > 1.0:
                cur_s = _hms_to_seconds(tm.group("h"), tm.group("m"), tm.group("s"))
                pct = max(1, min(99, int(round((cur_s / self._media_duration_sec) * 100))))
                sp_m = _FFMPEG_SPEED_RE.search(msg)
                sp = f" · {sp_m.group('speed')}" if sp_m else ""
                prog_changed = self._set_progress("burn", pct, f"硬压成片 {pct}%{sp}") or prog_changed

        elif active_key in {"glossary", "translate", "proofread"}:
            m_frac = re.search(r"(\d+)\s*/\s*(\d+)", msg)
            if m_frac:
                cur, tot = int(m_frac.group(1)), max(1, int(m_frac.group(2)))
                if cur <= tot and tot >= 2:
                    pct = max(5, min(99, int(round((cur / tot) * 100))))
                    prog_changed = self._set_progress(active_key, pct, f"进度 {cur}/{tot} ({pct}%)") or prog_changed

        return stage_changed, prog_changed

    def finalize(self, status: str) -> None:
        """Finalize stage states when the job finishes, fails, or is cancelled."""
        now = time.monotonic()
        if status == "succeeded":
            for st in self._stages:
                if st["status"] == "running":
                    self._mark_done(st["key"])
                elif st["status"] == "pending":
                    # Any stage never reached in a succeeded run was skipped/cached
                    st["status"] = "done"
                    st["percent"] = 100
            self._current_key = None
        else:
            terminal = "cancelled" if status == "cancelled" else "failed"
            for st in self._stages:
                if st["status"] == "running":
                    st["status"] = terminal
                    if st["elapsed_sec"] is None and st["key"] in self._stage_start_mono:
                        st["elapsed_sec"] = round(max(0.0, now - self._stage_start_mono[st["key"]]), 1)
            self._current_key = None

    def snapshot(self, *, job_status: str = "running") -> dict[str, Any]:
        """Return a JSON-serializable snapshot of overall + per-stage progress."""
        now = time.monotonic()
        stages_out: list[dict[str, Any]] = []
        total_w = 0.0
        done_w = 0.0
        current_stage = None

        for st in self._stages:
            item = dict(st)
            if item["status"] == "running" and item["key"] in self._stage_start_mono:
                item["elapsed_sec"] = round(max(0.0, now - self._stage_start_mono[item["key"]]), 1)
            item["elapsed_label"] = format_duration_short(item.get("elapsed_sec"))
            stages_out.append(item)

            w = STAGE_WEIGHTS.get(item["key"], 10.0)
            total_w += w
            if item["status"] in {"done", "skipped"}:
                done_w += w
            elif item["status"] == "running":
                done_w += w * (max(0, min(100, int(item.get("percent") or 0))) / 100.0)
                current_stage = item

        if job_status == "succeeded":
            overall_pct = 100
        elif total_w > 0:
            raw_overall = int(round((done_w / total_w) * 100))
            if job_status == "running" and raw_overall == 0 and done_w > 0:
                raw_overall = 1
            overall_pct = max(0, min(99 if job_status == "running" else 100, raw_overall))
        else:
            overall_pct = 0

        cur_key = current_stage["key"] if current_stage else (self._current_key or "")
        if current_stage:
            cur_label = current_stage["label"]
            cur_pct = int(current_stage["percent"])
            cur_detail = str(current_stage.get("detail") or "")
            cur_elapsed_label = str(current_stage.get("elapsed_label") or "")
        elif job_status == "running":
            cur_label = stage_label(cur_key) if cur_key else "启动中"
            cur_pct = 0
            cur_detail = "正在初始化任务环境…"
            cur_elapsed_label = format_duration_short(max(0.0, now - self._job_start_mono))
        else:
            cur_label = stage_label(job_status)
            cur_pct = 100 if job_status == "succeeded" else 0
            cur_detail = ""
            cur_elapsed_label = ""

        done_count = sum(1 for s in stages_out if s["status"] in {"done", "skipped"})
        return {
            "overall_percent": overall_pct,
            "current_stage": cur_key,
            "current_label": cur_label,
            "current_percent": cur_pct,
            "current_detail": cur_detail,
            "current_elapsed_label": cur_elapsed_label,
            "completed_stages": done_count,
            "total_stages": len(stages_out),
            "stages": stages_out,
        }


def reconstruct_progress_from_events(
    events: Sequence[Mapping[str, Any]],
    command: str,
    status: str,
    planned_stages: Sequence[str] | None = None,
) -> dict[str, Any] | None:
    """Reconstruct stage progress summary directly from structured JSONL events."""
    if not events:
        return None
    tracker = StageProgressTracker(command, planned_stages)
    for ev in events:
        tracker.feed_event(ev)
    if status in {"succeeded", "failed", "cancelled", "interrupted"}:
        tracker.finalize(status)
    return tracker.snapshot(job_status=status)


def reconstruct_progress_from_log(
    log_path: Path,
    command: str,
    status: str,
    planned_stages: Sequence[str] | None = None,
) -> dict[str, Any] | None:
    """Reconstruct stage progress summary from an existing log file (for historical jobs)."""
    if not log_path.is_file():
        return None
    from .job_planner import parse_log_line

    tracker = StageProgressTracker(command, planned_stages)
    try:
        with log_path.open("r", encoding="utf-8", errors="replace") as handle:
            for idx, raw in enumerate(handle):
                tracker.feed_entry(parse_log_line(raw.rstrip("\r\n"), idx))
    except OSError:
        return None
    if status in {"succeeded", "failed", "cancelled", "interrupted"}:
        tracker.finalize(status)
    return tracker.snapshot(job_status=status)
