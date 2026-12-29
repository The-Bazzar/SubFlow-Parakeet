"""SQLite-backed job history, structured event log, and telemetry metrics store."""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import threading
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
from typing import Any

from ..artifacts import read_json_object
from ..model_pricing import estimate_usage_cost_usd, lookup_model_rate

SCHEMA_VERSION = 1

_HARNESS_START_RE = re.compile(r"\[(?:Start|Resume)\]\s+provider=(\S+)\s+model=(\S+)")
_HARNESS_THINK_RE = re.compile(r"\[Think\]\s+\(([0-9.]+)s(?:,\s*thinking_tokens=(\d+))?\)")
_HARNESS_DONE_RE = re.compile(
    r"\[Done\]\s+exit=\d+\s+duration=([0-9.]+)s\s+tools=\d+\s+denied=\d+\s+tokens=(\d+)\s+cache_read=(\d+)"
)
_TERMINAL_JOB_STATUSES = frozenset({"succeeded", "failed", "cancelled", "interrupted"})


def _parse_metric_extras(data_json: str | None) -> tuple[int, int]:
    """Extract (cache_read_tokens, thinking_tokens) from a job_metrics.data_json blob."""
    if not data_json:
        return 0, 0
    try:
        parsed = json.loads(str(data_json))
    except ValueError:
        return 0, 0
    if not isinstance(parsed, dict):
        return 0, 0
    cached = max(0, int(parsed.get("cache_read_tokens") or 0))
    thinking = max(0, int(parsed.get("thinking_tokens") or 0))
    return cached, thinking


class JobStore:
    """Thread-safe WAL-mode SQLite persistence for desktop jobs, events, and telemetry."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = self._open_connection()
        self._init_schema()

    def _open_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=15.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    seq INTEGER NOT NULL,
                    command TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT '',
                    started_at TEXT,
                    finished_at TEXT,
                    exit_code INTEGER,
                    error TEXT,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_jobs_seq ON jobs(seq DESC);

                CREATE TABLE IF NOT EXISTS job_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    ts TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT '',
                    percent INTEGER,
                    detail TEXT NOT NULL DEFAULT '',
                    elapsed_sec REAL,
                    status TEXT NOT NULL DEFAULT '',
                    data_json TEXT NOT NULL DEFAULT '{}',
                    FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_job_events_job_seq ON job_events(job_id, seq);

                CREATE TABLE IF NOT EXISTS job_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    ts TEXT NOT NULL DEFAULT '',
                    stage TEXT NOT NULL DEFAULT '',
                    metric_name TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    latency_ms REAL NOT NULL DEFAULT 0.0,
                    data_json TEXT NOT NULL DEFAULT '{}',
                    FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_job_metrics_job ON job_metrics(job_id);
                """
            )
            self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def close(self) -> None:
        with self._lock, contextlib.suppress(sqlite3.Error):
            self._conn.close()

    def job_count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()
            return int(row["c"]) if row is not None else 0

    def next_seq(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM jobs").fetchone()
            return int(row["m"]) + 1 if row is not None else 1

    def migrate_from_legacy_json(self, legacy_json_path: Path) -> int:
        """One-time migration from legacy ``jobs.json`` when SQLite has no jobs yet."""
        if not legacy_json_path.is_file() or self.job_count() > 0:
            return 0
        try:
            payload = read_json_object(legacy_json_path)
        except (OSError, ValueError):
            return 0
        rows = payload.get("jobs")
        if not isinstance(rows, list) or not rows:
            return 0

        valid_rows = [row for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)]
        total = len(valid_rows)
        imported = 0
        with self._lock, self._conn:
            for idx, row in enumerate(valid_rows):
                # Preserve newest-first ordering: first item in legacy list gets highest seq
                seq = total - idx
                self._upsert_job_unlocked(row, seq=seq)
                imported += 1
        return imported

    def _upsert_job_unlocked(self, job: Mapping[str, Any], *, seq: int | None = None) -> None:
        job_id = str(job["id"])
        if seq is None:
            existing = self._conn.execute("SELECT seq FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if existing is not None:
                seq = int(existing["seq"])
            else:
                row = self._conn.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM jobs").fetchone()
                seq = int(row["m"]) + 1 if row is not None else 1
        payload_json = json.dumps(dict(job), ensure_ascii=False, separators=(",", ":"))
        self._conn.execute(
            """
            INSERT INTO jobs (id, seq, command, status, stage, created_at, started_at, finished_at, exit_code, error, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                command = excluded.command,
                status = excluded.status,
                stage = excluded.stage,
                created_at = excluded.created_at,
                started_at = excluded.started_at,
                finished_at = excluded.finished_at,
                exit_code = excluded.exit_code,
                error = excluded.error,
                payload_json = excluded.payload_json
            """,
            (
                job_id,
                int(seq),
                str(job.get("command") or ""),
                str(job.get("status") or ""),
                str(job.get("stage") or ""),
                str(job.get("created_at") or ""),
                job.get("started_at"),
                job.get("finished_at"),
                job.get("exit_code"),
                job.get("error"),
                payload_json,
            ),
        )

    def upsert_job(self, job: Mapping[str, Any], *, seq: int | None = None) -> None:
        with self._lock, self._conn:
            self._upsert_job_unlocked(job, seq=seq)

    def load_jobs(self, *, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM jobs ORDER BY seq DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            try:
                parsed = json.loads(str(row["payload_json"]))
            except ValueError:
                continue
            if isinstance(parsed, dict) and isinstance(parsed.get("id"), str):
                results.append(parsed)
        return results

    def delete_job(self, job_id: str) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            return cur.rowcount > 0

    def prune_jobs(self, keep_ids: Collection[str]) -> int:
        keep = [str(j) for j in keep_ids]
        with self._lock, self._conn:
            if not keep:
                cur = self._conn.execute("DELETE FROM jobs")
                return cur.rowcount
            placeholders = ",".join("?" for _ in keep)
            cur = self._conn.execute(
                f"DELETE FROM jobs WHERE id NOT IN ({placeholders})",
                tuple(keep),
            )
            return cur.rowcount

    def append_event(self, job_id: str, seq: int, event: Mapping[str, Any]) -> None:
        data = event.get("data")
        data_dict = dict(data) if isinstance(data, Mapping) else {}
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO job_events (job_id, seq, ts, kind, stage, percent, detail, elapsed_sec, status, data_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    int(seq),
                    str(event.get("ts") or ""),
                    str(event.get("kind") or "event"),
                    str(event.get("stage") or ""),
                    int(event["percent"]) if isinstance(event.get("percent"), (int, float)) else None,
                    str(event.get("detail") or ""),
                    float(event["elapsed_sec"]) if isinstance(event.get("elapsed_sec"), (int, float)) else None,
                    str(event.get("status") or ""),
                    json.dumps(data_dict, ensure_ascii=False, separators=(",", ":")),
                ),
            )
            if str(event.get("kind") or "") == "metric":
                self._insert_metric_unlocked(job_id, event, data_dict)

    def _insert_metric_unlocked(
        self,
        job_id: str,
        event: Mapping[str, Any],
        data: Mapping[str, Any],
    ) -> None:
        prompt_t = int(data.get("prompt_tokens") or 0)
        comp_t = int(data.get("completion_tokens") or 0)
        total_t = int(data.get("total_tokens") or (prompt_t + comp_t))
        latency_ms = float(data.get("latency_ms") or 0.0)
        self._conn.execute(
            """
            INSERT INTO job_metrics (
                job_id, ts, stage, metric_name, provider, model,
                prompt_tokens, completion_tokens, total_tokens, latency_ms, data_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                str(event.get("ts") or ""),
                str(event.get("stage") or ""),
                str(data.get("metric") or "custom"),
                str(data.get("provider") or ""),
                str(data.get("model") or ""),
                prompt_t,
                comp_t,
                total_t,
                latency_ms,
                json.dumps(dict(data), ensure_ascii=False, separators=(",", ":")),
            ),
        )

    def list_events(self, job_id: str, *, offset: int = 0, limit: int = 500) -> dict[str, Any]:
        safe_offset = max(0, int(offset))
        safe_limit = max(1, min(2000, int(limit)))
        with self._lock:
            count_row = self._conn.execute(
                "SELECT COUNT(*) AS c FROM job_events WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            total = int(count_row["c"]) if count_row is not None else 0
            rows = self._conn.execute(
                """
                SELECT seq, ts, kind, stage, percent, detail, elapsed_sec, status, data_json
                FROM job_events
                WHERE job_id = ?
                ORDER BY seq ASC
                LIMIT ? OFFSET ?
                """,
                (job_id, safe_limit, safe_offset),
            ).fetchall()
        events: list[dict[str, Any]] = []
        for row in rows:
            try:
                data = json.loads(str(row["data_json"] or "{}"))
            except ValueError:
                data = {}
            events.append(
                {
                    "seq": int(row["seq"]),
                    "ts": str(row["ts"] or ""),
                    "kind": str(row["kind"] or ""),
                    "stage": str(row["stage"] or ""),
                    "percent": row["percent"],
                    "detail": str(row["detail"] or ""),
                    "elapsed_sec": row["elapsed_sec"],
                    "status": str(row["status"] or ""),
                    "data": data if isinstance(data, dict) else {},
                }
            )
        return {
            "job_id": job_id,
            "total": total,
            "offset": safe_offset,
            "events": events,
        }

    def backfill_harness_metrics_from_logs(self, jobs: Iterable[Mapping[str, Any]]) -> int:
        """Backfill ``llm_usage`` rows from existing Harness job logs for terminal jobs with zero metrics."""
        candidates: list[Mapping[str, Any]] = [
            job
            for job in jobs
            if str(job.get("status") or "") in _TERMINAL_JOB_STATUSES and str(job.get("log_file") or "").strip()
        ]
        if not candidates:
            return 0

        with self._lock:
            existing_rows = self._conn.execute(
                "SELECT DISTINCT job_id FROM job_metrics WHERE metric_name IN ('llm_usage', 'backfill_checked')"
            ).fetchall()
            already_populated = {str(r["job_id"]) for r in existing_rows}

        inserted = 0
        for job in candidates:
            job_id = str(job.get("id") or "")
            if not job_id or job_id in already_populated:
                continue
            log_path = Path(str(job.get("log_file") or ""))
            ts = str(job.get("finished_at") or job.get("created_at") or "")
            if not log_path.is_file():
                with self._lock, self._conn:
                    self._insert_metric_unlocked(job_id, {"ts": ts, "stage": ""}, {"metric": "backfill_checked"})
                continue
            try:
                text = log_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "[Done]" not in text or "tokens=" not in text:
                with self._lock, self._conn:
                    self._insert_metric_unlocked(job_id, {"ts": ts, "stage": ""}, {"metric": "backfill_checked"})
                continue

            provider = ""
            model = ""
            think_durs: list[float] = []
            think_tokens = 0
            records: list[dict[str, Any]] = []
            for line in text.splitlines():
                m_start = _HARNESS_START_RE.search(line)
                if m_start:
                    provider = m_start.group(1).strip()
                    model = m_start.group(2).strip()
                    think_durs.clear()
                    think_tokens = 0
                    continue
                m_think = _HARNESS_THINK_RE.search(line)
                if m_think:
                    with contextlib.suppress(ValueError):
                        think_durs.append(float(m_think.group(1)))
                    if m_think.group(2):
                        with contextlib.suppress(ValueError):
                            think_tokens += int(m_think.group(2))
                    continue
                m_done = _HARNESS_DONE_RE.search(line)
                if m_done:
                    dur_sec = float(m_done.group(1))
                    tokens = int(m_done.group(2))
                    cache_read = int(m_done.group(3))
                    if tokens > 0 or cache_read > 0:
                        avg_turn_ms = (
                            round((sum(think_durs) / len(think_durs)) * 1000.0, 1)
                            if think_durs
                            else 0.0
                        )
                        records.append(
                            {
                                "metric": "llm_usage",
                                "provider": provider or "harness",
                                "model": model,
                                "prompt_tokens": 0,
                                "completion_tokens": 0,
                                "total_tokens": tokens,
                                "thinking_tokens": think_tokens,
                                "cache_read_tokens": cache_read,
                                "latency_ms": avg_turn_ms,
                                "session_duration_sec": round(dur_sec, 1),
                                "backfilled": True,
                            }
                        )
                    think_durs.clear()
                    think_tokens = 0

            if not records:
                with self._lock, self._conn:
                    self._insert_metric_unlocked(job_id, {"ts": ts, "stage": ""}, {"metric": "backfill_checked"})
                continue
            with self._lock, self._conn:
                for rec in records:
                    self._insert_metric_unlocked(job_id, {"ts": ts, "stage": "harness"}, rec)
                    inserted += 1
        return inserted

    def get_job_metrics(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            metric_rows = self._conn.execute(
                """
                SELECT stage, metric_name, provider, model, prompt_tokens, completion_tokens, total_tokens, latency_ms, data_json
                FROM job_metrics
                WHERE job_id = ?
                ORDER BY id ASC
                """,
                (job_id,),
            ).fetchall()
            stage_rows = self._conn.execute(
                """
                SELECT stage, status, elapsed_sec
                FROM job_events
                WHERE job_id = ? AND kind = 'stage_finish' AND elapsed_sec IS NOT NULL
                ORDER BY seq ASC
                """,
                (job_id,),
            ).fetchall()

        llm_calls = 0
        prompt_tokens = 0
        completion_tokens = 0
        total_tokens = 0
        cache_read_tokens = 0
        thinking_tokens = 0
        total_latency_ms = 0.0
        latency_samples = 0
        estimated_cost_total = 0.0
        has_estimated_cost = False
        cache_savings_total = 0.0
        has_cache_savings = False
        models_used: set[str] = set()
        by_stage: dict[str, dict[str, Any]] = {}

        for row in metric_rows:
            if str(row["metric_name"] or "") == "llm_usage":
                llm_calls += 1
                p = int(row["prompt_tokens"] or 0)
                c = int(row["completion_tokens"] or 0)
                t = int(row["total_tokens"] or (p + c))
                lat = float(row["latency_ms"] or 0.0)
                cr, th = _parse_metric_extras(row["data_json"])
                prompt_tokens += p
                completion_tokens += c
                total_tokens += t
                cache_read_tokens += cr
                thinking_tokens += th
                if lat > 0.0:
                    total_latency_ms += lat
                    latency_samples += 1
                model = str(row["model"] or "").strip()
                if model:
                    models_used.add(model)
                    eff_prompt = p if (p > 0 or c > 0) else t
                    cost = estimate_usage_cost_usd(
                        model,
                        prompt_tokens=eff_prompt,
                        completion_tokens=c,
                        cache_read_tokens=cr,
                    )
                    if cost is not None:
                        estimated_cost_total += cost
                        has_estimated_cost = True
                    rate = lookup_model_rate(model)
                    if rate is not None and cr > 0 and rate.input_per_m > rate.cache_read_per_m:
                        eff_cached = min(eff_prompt, cr) if eff_prompt > 0 else cr
                        cache_savings_total += (eff_cached * (rate.input_per_m - rate.cache_read_per_m)) / 1_000_000.0
                        has_cache_savings = True
                st = str(row["stage"] or "other")
                bucket = by_stage.setdefault(
                    st,
                    {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "latency_ms": 0.0},
                )
                bucket["calls"] += 1
                bucket["prompt_tokens"] += p
                bucket["completion_tokens"] += c
                bucket["total_tokens"] += t
                bucket["latency_ms"] = round(float(bucket["latency_ms"]) + lat, 1)

        stage_durations: dict[str, float] = {}
        for row in stage_rows:
            st = str(row["stage"] or "")
            if st and row["elapsed_sec"] is not None:
                stage_durations[st] = round(float(row["elapsed_sec"]), 2)

        return {
            "job_id": job_id,
            "llm_calls": llm_calls,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "cache_read_tokens": cache_read_tokens,
            "thinking_tokens": thinking_tokens,
            "avg_latency_ms": round(total_latency_ms / latency_samples, 1) if latency_samples else 0.0,
            "total_latency_ms": round(total_latency_ms, 1),
            "estimated_cost_usd": round(estimated_cost_total, 4) if has_estimated_cost else None,
            "cache_savings_usd": round(cache_savings_total, 4) if has_cache_savings else None,
            "models": sorted(models_used),
            "llm_by_stage": by_stage,
            "stage_durations_sec": stage_durations,
        }

    def get_telemetry_summary(self, *, limit_jobs: int = 100) -> dict[str, Any]:
        with self._lock:
            job_rows = self._conn.execute(
                "SELECT id, command, status FROM jobs ORDER BY seq DESC LIMIT ?",
                (max(1, int(limit_jobs)),),
            ).fetchall()
            job_ids = [str(r["id"]) for r in job_rows]
            status_counts: dict[str, int] = {}
            for row in job_rows:
                st = str(row["status"] or "unknown")
                status_counts[st] = status_counts.get(st, 0) + 1

            llm_calls = 0
            prompt_tokens = 0
            completion_tokens = 0
            total_tokens = 0
            cache_read_tokens = 0
            thinking_tokens = 0
            total_latency_ms = 0.0
            latency_samples = 0
            estimated_cost_total = 0.0
            has_estimated_cost = False
            cache_savings_total = 0.0
            has_cache_savings = False
            models_used: set[str] = set()
            stage_totals: dict[str, list[float]] = {}

            if job_ids:
                placeholders = ",".join("?" for _ in job_ids)
                m_rows = self._conn.execute(
                    f"""
                    SELECT model, prompt_tokens, completion_tokens, total_tokens, latency_ms, data_json
                    FROM job_metrics
                    WHERE metric_name = 'llm_usage' AND job_id IN ({placeholders})
                    """,
                    tuple(job_ids),
                ).fetchall()
                for row in m_rows:
                    llm_calls += 1
                    p = int(row["prompt_tokens"] or 0)
                    c = int(row["completion_tokens"] or 0)
                    t = int(row["total_tokens"] or (p + c))
                    prompt_tokens += p
                    completion_tokens += c
                    total_tokens += t
                    lat = float(row["latency_ms"] or 0.0)
                    cr, th = _parse_metric_extras(row["data_json"])
                    cache_read_tokens += cr
                    thinking_tokens += th
                    if lat > 0.0:
                        total_latency_ms += lat
                        latency_samples += 1
                    model = str(row["model"] or "").strip()
                    if model:
                        models_used.add(model)
                        eff_prompt = p if (p > 0 or c > 0) else t
                        cost = estimate_usage_cost_usd(
                            model,
                            prompt_tokens=eff_prompt,
                            completion_tokens=c,
                            cache_read_tokens=cr,
                        )
                        if cost is not None:
                            estimated_cost_total += cost
                            has_estimated_cost = True
                        rate = lookup_model_rate(model)
                        if rate is not None and cr > 0 and rate.input_per_m > rate.cache_read_per_m:
                            eff_cached = min(eff_prompt, cr) if eff_prompt > 0 else cr
                            cache_savings_total += (eff_cached * (rate.input_per_m - rate.cache_read_per_m)) / 1_000_000.0
                            has_cache_savings = True

                s_rows = self._conn.execute(
                    f"""
                    SELECT stage, elapsed_sec
                    FROM job_events
                    WHERE kind = 'stage_finish' AND elapsed_sec IS NOT NULL AND job_id IN ({placeholders})
                    """,
                    tuple(job_ids),
                ).fetchall()
                for row in s_rows:
                    st = str(row["stage"] or "")
                    if st and row["elapsed_sec"] is not None:
                        stage_totals.setdefault(st, []).append(float(row["elapsed_sec"]))

        total_jobs = len(job_rows)
        succeeded = status_counts.get("succeeded", 0)
        failed = status_counts.get("failed", 0)
        terminal = succeeded + failed
        success_rate = round((succeeded / terminal) * 100.0, 1) if terminal > 0 else 100.0
        avg_stage_durations = {
            st: round(sum(vals) / len(vals), 2)
            for st, vals in sorted(stage_totals.items())
            if vals
        }

        return {
            "total_jobs": total_jobs,
            "status_counts": status_counts,
            "success_rate": success_rate,
            "llm_calls": llm_calls,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "cache_read_tokens": cache_read_tokens,
            "thinking_tokens": thinking_tokens,
            "avg_latency_ms": round(total_latency_ms / latency_samples, 1) if latency_samples else 0.0,
            "estimated_cost_usd": round(estimated_cost_total, 4) if has_estimated_cost else None,
            "cache_savings_usd": round(cache_savings_total, 4) if has_cache_savings else None,
            "models": sorted(models_used),
            "avg_stage_durations_sec": avg_stage_durations,
        }


__all__ = ["SCHEMA_VERSION", "JobStore"]
