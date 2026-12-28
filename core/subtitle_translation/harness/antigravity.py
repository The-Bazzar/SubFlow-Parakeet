"""Google Antigravity CLI (agy) adapter for headless semantic workflows."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..artifacts import atomic_write_json, read_json_object
from ..config import (
    ALL_KNOWN_HARNESS_EFFORTS,
    ProjectConfig,
    harness_effort_env_key,
    harness_model_env_key,
    resolve_harness_effort,
    resolve_harness_model,
)
from ..process import capture_command, run_command
from ..project_logging import log
from .adapter import (
    DEFAULT_HARNESS_HEARTBEAT_SECONDS,
    HarnessRunResult,
    HarnessRuntimeInfo,
    format_elapsed_brief,
    resolve_harness_stall_timeout,
    sanitized_subprocess_env,
    save_harness_session_state,
)
from .display import HarnessStreamDisplay

VALID_EFFORTS = frozenset({"low", "medium", "high", "xhigh"})
_EMBEDDED_EFFORT_SUFFIX_RE = re.compile(r"-(none|low|medium|high|xhigh|max)$", re.IGNORECASE)
_CARBON_OR_CLAUDE_NO_XHIGH_RE = re.compile(r"^(?:gemini-[0-9.-]*carbon|claude-)", re.IGNORECASE)
_NETWORK_RETRY_HINTS = (
    "unexpected eof",
    "wsarecv",
    "retrying in",
    "connection reset",
    "forcibly closed",
    "deadline exceeded",
    "connection aborted",
    ": eof",
)


class _InternalLogNetworkWatcher:
    """Incrementally scan agy internal log bytes to distinguish proxy/network retries from deep thinking."""

    def __init__(self, log_path: Path) -> None:
        self._path = log_path
        self._offset = 0

    def had_recent_network_issue(self) -> bool:
        try:
            size = self._path.stat().st_size
            if size <= self._offset:
                return False
            with self._path.open("rb") as handle:
                handle.seek(self._offset)
                chunk = handle.read(min(size - self._offset, 65536))
            self._offset = size
        except OSError:
            return False
        text = chunk.decode("utf-8", errors="replace").lower()
        return any(hint in text for hint in _NETWORK_RETRY_HINTS)
_UNAUTH_HINTS = (
    "not logged in",
    "not authenticated",
    "sign in",
    "login required",
    "authentication required",
    "run `agy`",
)
_THOUGHT_KEYS = ("thought_delta", "thinking_delta", "reasoning_delta", "thought", "thinking", "reasoning")


def resolve_agy_executable(config: ProjectConfig) -> str:
    env_key = "AGY_PATH_WIN" if os.name == "nt" else "AGY_PATH_LINUX"
    configured = config.get("AGY_PATH", "").strip() or config.get(env_key, "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
        resolved = shutil.which(configured)
        if resolved:
            return resolved
        raise ValueError(f"AGY_PATH / {env_key} does not point to a valid agy executable: {configured}")

    found = shutil.which("agy")
    if found:
        return found

    if os.name == "nt":
        local_app_data = config.get("LOCALAPPDATA", "") or os.environ.get("LOCALAPPDATA", "")
        if local_app_data:
            default_win = Path(local_app_data) / "agy" / "bin" / "agy.exe"
            if default_win.is_file():
                return str(default_win.resolve())

    raise ValueError(
        "Antigravity CLI (agy) was not found; install agy or set AGY_PATH_WIN / AGY_PATH_LINUX"
    )


def _read_pyvenv_home(py_executable: Path) -> Path | None:
    """Resolve base interpreter `home` from a venv's pyvenv.cfg when present."""
    cfg = py_executable.parent.parent / "pyvenv.cfg"
    if not cfg.is_file():
        return None
    try:
        for raw_line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" not in raw_line:
                continue
            key, val = raw_line.split("=", 1)
            if key.strip().lower() == "home":
                candidate = Path(val.strip())
                if candidate.is_dir():
                    return candidate.resolve()
    except OSError:
        return None
    return None


def _collect_sandbox_runtime_read_paths(job_dir: Path) -> list[Path]:
    """Collect minimal read-only runtime directories required for local Python/FFmpeg gates inside agy's sandbox.

    On Windows, agy's terminal sandbox blocks reads inside the user's profile directory (e.g.
    `%APPDATA%\\uv\\python\\...`, `%LOCALAPPDATA%\\Programs\\Python\\...`, or WinGet FFmpeg) unless
    explicitly mounted via `read_file(<abs-path>)`. Mounting these read-only prevents first-call
    `Access is denied` (`拒绝访问`) failures when invoking `_harness-tool`.
    """
    candidates: list[Path] = []
    manifest_py: Path | None = None
    manifest_ffmpeg = ""
    manifest_video = ""
    manifest_source_json = ""

    manifest_path = job_dir / "job_manifest.json"
    if manifest_path.is_file():
        try:
            manifest = read_json_object(manifest_path)
            raw_py = str(manifest.get("python_executable") or "").strip()
            if raw_py:
                manifest_py = Path(raw_py)
            manifest_ffmpeg = str(manifest.get("ffmpeg_executable") or "").strip()
            manifest_video = str(manifest.get("video_path") or "").strip()
            manifest_source_json = str(manifest.get("source_json_path") or "").strip()
        except (OSError, ValueError):
            pass

    for py_path in (manifest_py, Path(sys.executable)):
        if py_path is None:
            continue
        try:
            resolved_py = py_path.resolve()
        except OSError:
            continue
        # Virtualenv root (`.venv`) or interpreter directory
        if resolved_py.parent.name.lower() in {"scripts", "bin"}:
            candidates.append(resolved_py.parent.parent)
        else:
            candidates.append(resolved_py.parent)
        home_dir = _read_pyvenv_home(resolved_py)
        if home_dir is not None:
            candidates.append(home_dir)

    for prefix in (sys.prefix, sys.base_prefix):
        if prefix:
            candidates.append(Path(prefix))

    # Editable/source package directory (`core/`) in case the repo lives under the user's profile
    candidates.append(Path(__file__).resolve().parents[2])

    if manifest_ffmpeg:
        ff_resolved = shutil.which(manifest_ffmpeg) if not Path(manifest_ffmpeg).is_file() else manifest_ffmpeg
        if ff_resolved:
            candidates.append(Path(ff_resolved).resolve().parent)

    if manifest_video:
        vid_path = Path(manifest_video)
        if vid_path.is_file():
            candidates.append(vid_path.resolve())

    if manifest_source_json:
        src_path = Path(manifest_source_json)
        if src_path.is_file():
            candidates.append(src_path.resolve())

    # Deduplicate while preserving order and excluding filesystem/profile roots
    home_resolved = Path.home().resolve()
    unique: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if not resolved.exists():
            continue
        if resolved == resolved.parent or resolved == home_resolved:
            continue
        key = resolved.as_posix().lower() if os.name == "nt" else resolved.as_posix()
        if key not in seen:
            seen.add(key)
            unique.append(resolved)
    return unique


def build_session_settings(job_dir: Path) -> dict[str, Any]:
    """Build a session-scoped settings.json using agy's official permission resource syntax.

    - Grants write access strictly to `job_dir/out` (exact directory path, no `/**` glob).
    - Mounts required Python/package/FFmpeg runtime directories read-only so sandboxed
      `_harness-tool` calls succeed on the first try without Windows user-profile `Access denied`.
    - Allows only this job's `commit-review`, `verify-bundle`, and `inspect-frame` commands
      via `command(regex:...)`.
    """
    resolved = job_dir.resolve()
    out_dir = (resolved / "out").as_posix()
    escaped_token = re.escape(resolved.name)

    allow: list[str] = [f"write_file({out_dir})"]
    for runtime_path in _collect_sandbox_runtime_read_paths(resolved):
        allow.append(f"read_file({runtime_path.as_posix()})")
    allow.extend(
        [
            f"command(regex:.*_harness-tool\\s+commit-review\\s+--job-dir\\s+.*{escaped_token}.*)",
            f"command(regex:.*_harness-tool\\s+verify-bundle\\s+--job-dir\\s+.*{escaped_token}.*)",
            f"command(regex:.*_harness-tool\\s+inspect-frame\\s+--job-dir\\s+.*{escaped_token}.*)",
        ]
    )
    return {"permissions": {"allow": allow}}


class AntigravityStreamConsumer:
    """Incrementally parse agy stream-json lines and forward events to HarnessStreamDisplay."""

    def __init__(
        self,
        display: HarnessStreamDisplay | None = None,
        *,
        resumed: bool = False,
        on_session_id: Callable[[str], None] | None = None,
    ) -> None:
        self.display = display
        self.resumed = resumed
        self._on_session_id = on_session_id
        self._session_notified = False
        self.conversation_id = ""
        self.final_response = ""
        self.denied_actions: list[dict[str, Any]] = []
        self.tool_calls: list[dict[str, Any]] = []
        self.usage: dict[str, Any] = {}
        self.duration_seconds = 0.0
        self.model = ""
        self._started = False
        self._reply_buffers: dict[int, str] = {}
        self._thought_buffers: dict[int, str] = {}
        self._last_error_step = -1

    def _capture_conversation_id(self, candidate: Any) -> None:
        if isinstance(candidate, str) and candidate.strip() and not self.conversation_id:
            self.conversation_id = candidate.strip()
            if self._on_session_id is not None and not self._session_notified:
                self._session_notified = True
                try:
                    self._on_session_id(self.conversation_id)
                except OSError as error:
                    log("DEBUG", f"Failed to persist agy session state: {type(error).__name__}", stage="harness")

    def feed_line(self, raw_line: str) -> None:
        line = (raw_line or "").strip()
        if not line or not line.startswith("{"):
            return
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return
        if not isinstance(event, dict):
            return

        kind = event.get("event")
        self._capture_conversation_id(event.get("conversation_id"))

        if kind == "init" and isinstance(event.get("init"), dict):
            init_data = event["init"]
            if isinstance(init_data.get("model"), str):
                self.model = init_data["model"]
            if self.display is not None and not self._started:
                self._started = True
                self.display.on_start(
                    model=self.model,
                    conversation_id=self.conversation_id,
                    resumed=self.resumed,
                )
            return

        if kind == "step_update" and isinstance(event.get("step_update"), dict):
            step = event["step_update"]
            self._capture_conversation_id(step.get("conversation_id"))
            step_index = int(step.get("step_index") or 0)
            step_type = step.get("step_type")
            state = str(step.get("state") or "")

            if step_type == "agent_response":
                for tkey in _THOUGHT_KEYS:
                    chunk = step.get(tkey)
                    if isinstance(chunk, str) and chunk:
                        self._thought_buffers[step_index] = self._thought_buffers.get(step_index, "") + chunk
                text_delta = step.get("text_delta")
                if isinstance(text_delta, str) and text_delta:
                    self._reply_buffers[step_index] = self._reply_buffers.get(step_index, "") + text_delta

                if state == "DONE":
                    thought_text = self._thought_buffers.pop(step_index, "")
                    reply_text = self._reply_buffers.pop(step_index, "")
                    step_usage = step.get("usage") if isinstance(step.get("usage"), dict) else {}
                    thinking_tokens = int(step_usage.get("thinking_tokens") or 0)
                    dur = float(step.get("duration_seconds") or 0.0)
                    if self.display is not None:
                        self.display.on_think(
                            thought_text,
                            duration_seconds=dur,
                            thinking_tokens=thinking_tokens,
                            planning_only=(not reply_text.strip()),
                        )
                        if reply_text.strip():
                            self.display.on_reply(reply_text, duration_seconds=dur)
                        self.display.on_step_usage(step_index, step_usage, duration_seconds=dur)
                elif state == "ERROR":
                    self._thought_buffers.pop(step_index, None)
                    self._reply_buffers.pop(step_index, None)
                    dur = float(step.get("duration_seconds") or 0.0)
                    self._last_error_step = step_index
                    if self.display is not None:
                        self.display.on_notice(
                            "WARNING",
                            f"[Stream] 推理流中断（{dur:.0f}s，可能为代理/网络抖动），等待 agy 自动重试…",
                            record_trace=True,
                        )
                return

            if step_type == "error_message" and state == "DONE":
                if self.display is not None and step_index != self._last_error_step + 1:
                    self.display.on_notice(
                        "WARNING",
                        "[Stream] 收到 agy 错误事件，等待重连或收尾…",
                        record_trace=True,
                    )
                return

            if step_type == "tool":
                tool_name = str(step.get("tool_name") or "")
                raw_tool_info = step.get("tool_info")
                tool_info: dict[str, Any] = raw_tool_info if isinstance(raw_tool_info, dict) else {}
                raw_params = tool_info.get("parameters")
                params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
                if state == "ACTIVE":
                    if self.display is not None:
                        self.display.on_tool_active(tool_name, params)
                elif state in {"DONE", "ERROR"}:
                    dur = float(step.get("duration_seconds") or 0.0)
                    self.tool_calls.append({"name": tool_name, "state": state, "duration_seconds": dur})
                    if self.display is not None:
                        output = str(tool_info.get("output") or "")
                        raw_err = tool_info.get("error")
                        err_obj: dict[str, Any] = raw_err if isinstance(raw_err, dict) else {}
                        err_msg = str(err_obj.get("message") or "")
                        self.display.on_tool_finished(
                            tool_name,
                            params,
                            state=state,
                            duration_seconds=dur,
                            output=output,
                            error_message=err_msg,
                        )
                return

        if kind == "result" and isinstance(event.get("result"), dict):
            result = event["result"]
            if isinstance(result.get("conversation_id"), str) and result["conversation_id"]:
                self.conversation_id = result["conversation_id"]
            if isinstance(result.get("response"), str):
                self.final_response = result["response"]
            if isinstance(result.get("denied_actions"), list):
                self.denied_actions = [item for item in result["denied_actions"] if isinstance(item, dict)]
            if isinstance(result.get("usage"), dict):
                self.usage = dict(result["usage"])
            if isinstance(result.get("duration_seconds"), (int, float)):
                self.duration_seconds = float(result["duration_seconds"])

    def to_dict(self) -> dict[str, Any]:
        return {
            "conversation_id": self.conversation_id,
            "final_response": self.final_response,
            "denied_actions": self.denied_actions,
            "tool_calls": self.tool_calls,
            "usage": self.usage,
            "duration_seconds": self.duration_seconds,
            "model": self.model,
        }


def parse_stream_jsonl(text: str, *, display: HarnessStreamDisplay | None = None) -> dict[str, Any]:
    """Parse agy --output-format stream-json output into structured run telemetry."""
    consumer = AntigravityStreamConsumer(display=display)
    for raw_line in text.splitlines():
        consumer.feed_line(raw_line)
    return consumer.to_dict()


def extract_agy_model_embedded_effort(model: str) -> str:
    """Return the built-in effort tier encoded in an agy model slug (e.g. 'gemini-4-carbon-high' -> 'high')."""
    match = _EMBEDDED_EFFORT_SUFFIX_RE.search(str(model or "").strip())
    return match.group(1).lower() if match else ""


def resolve_effective_agy_effort(model: str, effort: str) -> tuple[str, str]:
    """Return ``(cli_effort, skip_or_adjust_reason)`` guaranteed not to conflict with ``agy --model``.

    ``agy`` rejects ``--effort`` whenever:
    - ``--model`` already encodes an effort suffix (e.g. ``gemini-4-carbon-high`` + ``--effort xhigh``);
    - ``--model`` is an Orchestrator model (``gemini-pro-orchestrator*``);
    - ``--effort`` is unsupported by the target base family (e.g. ``max``/``none``, or ``xhigh`` on carbon/claude).
    """
    clean_model = str(model or "").strip()
    clean_effort = str(effort or "").strip().lower()
    if not clean_effort:
        return "", ""

    embedded = extract_agy_model_embedded_effort(clean_model)
    if embedded:
        if clean_effort == embedded:
            return "", ""
        return "", f"selected model {clean_model!r} already encodes effort {embedded!r}"

    if "orchestrator" in clean_model.lower():
        return "", f"selected model {clean_model!r} does not support --effort"

    if clean_effort not in VALID_EFFORTS:
        return "", f"effort {clean_effort!r} is not supported by agy default/Gemini models"

    if clean_effort == "xhigh" and _CARBON_OR_CLAUDE_NO_XHIGH_RE.match(clean_model):
        return "high", f"clamped effort 'xhigh' -> 'high' for model {clean_model!r}"

    return clean_effort, ""


def _resolve_agy_configured_effort(config: ProjectConfig, *, strict: bool = False) -> str:
    scoped = config.get("AGY_EFFORT", "").strip().lower()
    if scoped:
        if strict and scoped not in VALID_EFFORTS:
            raise ValueError(f"AGY_EFFORT must be one of {sorted(VALID_EFFORTS)}, got {scoped!r}")
        return scoped
    legacy = config.get("HARNESS_EFFORT", "").strip().lower()
    if legacy and strict and legacy not in ALL_KNOWN_HARNESS_EFFORTS:
        raise ValueError(f"HARNESS_EFFORT must be one of {sorted(VALID_EFFORTS)}, got {legacy!r}")
    return resolve_harness_effort(config.values, "antigravity")


class AntigravityAdapter:
    provider = "antigravity"

    def preflight(self, config: ProjectConfig) -> HarnessRuntimeInfo:
        model = resolve_harness_model(config.values, self.provider)
        configured_effort = _resolve_agy_configured_effort(config, strict=True)
        effective_effort, _ = resolve_effective_agy_effort(model, configured_effort)
        executable = resolve_agy_executable(config)
        env = sanitized_subprocess_env(config.values)

        version_res = capture_command([executable, "--version"], env=env, timeout=15)
        if version_res.returncode != 0:
            raise ValueError(
                f"Antigravity CLI version check failed (exit={version_res.returncode}): "
                f"{(version_res.stderr or version_res.stdout).strip()}"
            )
        version = (version_res.stdout or version_res.stderr).strip().splitlines()[-1].strip() if (
            version_res.stdout or version_res.stderr
        ).strip() else "unknown"

        usage_res = capture_command([executable, "usage"], env=env, timeout=20)
        combined = f"{usage_res.stdout}\n{usage_res.stderr}".lower()
        if usage_res.returncode != 0 or any(hint in combined for hint in _UNAUTH_HINTS):
            detail = (usage_res.stderr or usage_res.stdout).strip()
            raise ValueError(
                "Antigravity CLI is not authenticated; run 'agy' interactively to sign in"
                + (f" ({detail})" if detail else "")
            )

        return HarnessRuntimeInfo(
            provider=self.provider,
            executable=executable,
            version=version,
            model=model,
            effort=effective_effort,
        )

    def identity(self, config: ProjectConfig, runtime: HarnessRuntimeInfo | None = None) -> dict[str, Any]:
        model = runtime.model if runtime is not None else resolve_harness_model(config.values, self.provider)
        if runtime is not None:
            effort = runtime.effort
        else:
            effort, _ = resolve_effective_agy_effort(model, _resolve_agy_configured_effort(config, strict=False))
        return {
            "backend": "harness",
            "provider": self.provider,
            "model": model or "default",
            "effort": effort,
            "cli_version": runtime.version if runtime is not None else "",
        }

    def run_job(
        self,
        job_dir: Path,
        prompt: str,
        config: ProjectConfig,
        *,
        resume_conversation_id: str | None = None,
        timeout_seconds: float = 1800.0,
        admission_guard: Callable[[], None] | None = None,
    ) -> HarnessRunResult:
        if admission_guard:
            admission_guard()
        executable = resolve_agy_executable(config)
        settings_path = job_dir / "agy_settings.json"
        atomic_write_json(settings_path, build_session_settings(job_dir))

        if resume_conversation_id:
            attempt_tag = f"resume_{int(time.time() * 1000)}"
        elif (job_dir / "trace_initial.md").exists():
            attempt_tag = f"stage_{int(time.time() * 1000)}"
        else:
            attempt_tag = "initial"
        stream_path = job_dir / f"agy_stream_{attempt_tag}.jsonl"
        stderr_path = job_dir / f"agy_stderr_{attempt_tag}.log"
        internal_log_path = job_dir / f"agy_internal_{attempt_tag}.log"
        trace_filename = f"trace_{attempt_tag}.md"

        command: list[str] = [executable]
        if resume_conversation_id:
            command.extend(["--resume", resume_conversation_id])
        command.extend(["-p", prompt])
        model = resolve_harness_model(config.values, self.provider)
        if not model:
            legacy_model = config.get("HARNESS_MODEL", "").strip()
            if legacy_model:
                log(
                    "INFO",
                    f"Ignoring cross-provider HARNESS_MODEL={legacy_model!r} for {self.provider}; "
                    f"using CLI default (use {harness_model_env_key(self.provider)} for per-provider models)",
                    stage="harness",
                )
        if model:
            command.extend(["--model", model])
        configured_effort = _resolve_agy_configured_effort(config, strict=False)
        if not configured_effort:
            legacy_effort = config.get("HARNESS_EFFORT", "").strip().lower()
            if legacy_effort:
                log(
                    "INFO",
                    f"Ignoring cross-provider HARNESS_EFFORT={legacy_effort!r} for {self.provider}; "
                    f"use {harness_effort_env_key(self.provider)} for per-provider effort",
                    stage="harness",
                )
        effective_effort, effort_note = resolve_effective_agy_effort(model, configured_effort)
        if effort_note:
            log("INFO", f"Adjusted agy --effort ({configured_effort!r} -> {effective_effort or 'omitted'}): {effort_note}", stage="harness")
        if effective_effort:
            command.extend(["--effort", effective_effort])
        command.extend(
            [
                "--settings",
                str(settings_path),
                "--disable-slash-commands",
                "--output-format",
                "stream-json",
                "--print-timeout",
                f"{max(1, int(timeout_seconds))}s",
                "--log-file",
                str(internal_log_path),
            ]
        )

        display = HarnessStreamDisplay(self.provider, job_dir, trace_filename=trace_filename, model=model)

        def _persist_session(cid: str) -> None:
            save_harness_session_state(job_dir, provider=self.provider, conversation_id=cid, model=model)

        consumer = AntigravityStreamConsumer(
            display=display,
            resumed=bool(resume_conversation_id),
            on_session_id=_persist_session,
        )
        net_watcher = _InternalLogNetworkWatcher(internal_log_path)
        stall_timeout = resolve_harness_stall_timeout(config)

        def _on_heartbeat(silent_seconds: float) -> None:
            elapsed_lbl = format_elapsed_brief(silent_seconds)
            if net_watcher.had_recent_network_issue():
                display.on_notice(
                    "WARNING",
                    f"[Network] 检测到代理/网络抖动，agy 正在自动重连（已等待 {elapsed_lbl}）",
                )
            else:
                display.on_notice(
                    "INFO",
                    f"[Heartbeat] 模型深度思考/处理中（已静默 {elapsed_lbl}，CLI 进程活跃）",
                )

        env = sanitized_subprocess_env(config.values)
        started = time.monotonic()
        result = run_command(
            command,
            cwd=job_dir,
            env=env,
            label="harness(antigravity)",
            timeout=timeout_seconds,
            stdout_path=stream_path,
            stderr_path=stderr_path,
            on_stdout_line=consumer.feed_line,
            heartbeat_interval=DEFAULT_HARNESS_HEARTBEAT_SECONDS,
            on_heartbeat=_on_heartbeat,
            stall_timeout=stall_timeout,
            activity_paths=(internal_log_path, stream_path, job_dir / "out"),
        )
        elapsed = time.monotonic() - started
        if admission_guard:
            admission_guard()

        parsed = consumer.to_dict()
        # Fallback if a mock/test wrote directly to stream_path without triggering pipe callbacks.
        if not parsed["conversation_id"] and not parsed["tool_calls"] and stream_path.is_file():
            stream_text = stream_path.read_text(encoding="utf-8", errors="replace")
            if stream_text.strip():
                parsed = parse_stream_jsonl(stream_text, display=display)
        if parsed["conversation_id"]:
            _persist_session(parsed["conversation_id"])

        stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace") if stderr_path.is_file() else ""
        stderr_tail = "\n".join(stderr_text.splitlines()[-20:]).strip()
        total_duration = parsed["duration_seconds"] or elapsed

        display.on_finish(
            exit_code=result.returncode,
            duration_seconds=total_duration,
            tool_count=len(parsed["tool_calls"]),
            denied_actions=parsed["denied_actions"],
            usage=parsed["usage"],
        )

        return HarnessRunResult(
            exit_code=result.returncode,
            conversation_id=parsed["conversation_id"],
            final_response=parsed["final_response"],
            denied_actions=parsed["denied_actions"],
            tool_calls=parsed["tool_calls"],
            usage=parsed["usage"],
            duration_seconds=total_duration,
            stderr_tail=stderr_tail,
            timed_out=(result.returncode == 124),
            stalled=(result.returncode == 125),
        )
