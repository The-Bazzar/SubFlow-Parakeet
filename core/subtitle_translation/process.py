from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .project_logging import log

_active_processes: set[subprocess.Popen] = set()
_active_processes_lock = threading.RLock()


def _is_windowless_windows_host() -> bool:
    if os.name != "nt":
        return False
    if os.environ.get("SUBTITLE_GUI_DESKTOP") == "1":
        return True
    return Path(sys.executable).name.lower() == "pythonw.exe"


def _windows_creationflags(*, new_process_group: bool = False, force_no_window: bool = False) -> int:
    if os.name != "nt":
        return 0
    flags = 0
    if new_process_group:
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    if force_no_window or _is_windowless_windows_host():
        flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return flags


@dataclass(frozen=True)
class CommandResult:
    args: tuple[str, ...]
    returncode: int
    stdout: str = ""
    stderr: str = ""


def _pump_stream(
    pipe,
    sink_file,
    line_callback: Callable[[str], None] | None,
    activity_touch: Callable[[], None] | None = None,
) -> None:
    try:
        for raw_line in iter(pipe.readline, b""):
            if activity_touch is not None:
                activity_touch()
            if sink_file is not None:
                sink_file.write(raw_line)
                sink_file.flush()
            if line_callback is not None:
                text_line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                try:
                    line_callback(text_line)
                except Exception as error:
                    log("DEBUG", f"Managed process stream callback error: {type(error).__name__}")
    except (OSError, ValueError) as error:
        log("DEBUG", f"Managed process stream pump ended: {type(error).__name__}")
    finally:
        with contextlib.suppress(OSError):
            pipe.close()


def _watched_paths_fingerprint(paths: Sequence[Path]) -> tuple[tuple[int, int], ...]:
    fp: list[tuple[int, int]] = []
    for path in paths:
        try:
            st = path.stat()
            if path.is_dir():
                count = 0
                latest = st.st_mtime_ns
                with os.scandir(path) as entries:
                    for entry in entries:
                        count += 1
                        with contextlib.suppress(OSError):
                            est = entry.stat()
                            if est.st_mtime_ns > latest:
                                latest = est.st_mtime_ns
                fp.append((count, latest))
            else:
                fp.append((st.st_size, st.st_mtime_ns))
        except OSError:
            fp.append((-1, -1))
    return tuple(fp)


def _feed_stdin(pipe, payload: bytes) -> None:
    try:
        view = memoryview(payload)
        chunk_size = 32768
        for offset in range(0, len(view), chunk_size):
            pipe.write(view[offset : offset + chunk_size])
        pipe.flush()
    except (BrokenPipeError, OSError, ValueError) as error:
        log("DEBUG", f"Managed process stdin feed ended: {type(error).__name__}")
    finally:
        with contextlib.suppress(OSError, ValueError):
            pipe.close()


def run_command(
    args: Sequence[str],
    *,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    label: str = "",
    timeout: float | None = None,
    stdout_path: str | Path | None = None,
    stderr_path: str | Path | None = None,
    on_stdout_line: Callable[[str], None] | None = None,
    on_stderr_line: Callable[[str], None] | None = None,
    stdin_text: str | None = None,
    heartbeat_interval: float | None = None,
    on_heartbeat: Callable[[float], None] | None = None,
    stall_timeout: float | None = None,
    activity_paths: Sequence[str | Path] | None = None,
) -> CommandResult:
    command = tuple(str(arg) for arg in args)
    if label:
        log("INFO", f"{label}: starting {Path(command[0]).name}")
    log("DEBUG", f"Managed process argc={len(command)} timeout={timeout}")
    process: subprocess.Popen | None = None
    stdout_file = None
    stderr_file = None
    pump_threads: list[threading.Thread] = []
    try:
        process_kwargs: dict[str, Any] = {}
        if os.name == "nt":
            process_kwargs["creationflags"] = _windows_creationflags(new_process_group=True)
        else:
            process_kwargs["start_new_session"] = True
        if stdout_path is not None:
            out_target = Path(stdout_path)
            out_target.parent.mkdir(parents=True, exist_ok=True)
            stdout_file = out_target.open("wb")
        if stderr_path is not None:
            err_target = Path(stderr_path)
            err_target.parent.mkdir(parents=True, exist_ok=True)
            stderr_file = err_target.open("wb")

        if on_stdout_line is not None:
            process_kwargs["stdout"] = subprocess.PIPE
        elif stdout_file is not None:
            process_kwargs["stdout"] = stdout_file

        if on_stderr_line is not None:
            process_kwargs["stderr"] = subprocess.PIPE
        elif stderr_file is not None:
            process_kwargs["stderr"] = stderr_file

        if stdin_text is not None:
            process_kwargs["stdin"] = subprocess.PIPE

        process = subprocess.Popen(
            list(command),
            cwd=str(cwd) if cwd is not None else None,
            env=dict(env) if env is not None else None,
            **process_kwargs,
        )
        with _active_processes_lock:
            _active_processes.add(process)
        now_start = time.monotonic()
        activity_lock = threading.Lock()
        last_stream_mono = [now_start]
        last_activity_mono = [now_start]

        def _touch_stream() -> None:
            now_tick = time.monotonic()
            with activity_lock:
                last_stream_mono[0] = now_tick
                last_activity_mono[0] = now_tick

        if on_stdout_line is not None and process.stdout is not None:
            t_out = threading.Thread(
                target=_pump_stream,
                args=(process.stdout, stdout_file, on_stdout_line, _touch_stream),
                daemon=True,
            )
            t_out.start()
            pump_threads.append(t_out)
        if on_stderr_line is not None and process.stderr is not None:
            t_err = threading.Thread(
                target=_pump_stream,
                args=(process.stderr, stderr_file, on_stderr_line, _touch_stream),
                daemon=True,
            )
            t_err.start()
            pump_threads.append(t_err)
        if stdin_text is not None and process.stdin is not None:
            t_in = threading.Thread(
                target=_feed_stdin,
                args=(process.stdin, stdin_text.encode("utf-8")),
                daemon=True,
            )
            t_in.start()
            pump_threads.append(t_in)

        use_monitor = bool(
            (heartbeat_interval and heartbeat_interval > 0 and on_heartbeat is not None)
            or (stall_timeout and stall_timeout > 0)
        )
        if not use_monitor:
            returncode = int(process.wait() if timeout is None else process.wait(timeout=timeout))
        else:
            watched = [Path(p) for p in (activity_paths or ())]
            last_fp = _watched_paths_fingerprint(watched) if watched else ()
            last_hb_mono = now_start
            deadline_mono = (now_start + float(timeout)) if timeout is not None else None
            while True:
                now_tick = time.monotonic()
                if deadline_mono is not None and now_tick >= deadline_mono:
                    raise subprocess.TimeoutExpired(command, timeout or 0)
                wait_slice = 1.0
                if heartbeat_interval and heartbeat_interval > 0:
                    wait_slice = min(wait_slice, max(0.05, float(heartbeat_interval) / 2.0))
                if stall_timeout and stall_timeout > 0:
                    wait_slice = min(wait_slice, max(0.05, float(stall_timeout) / 2.0))
                if deadline_mono is not None:
                    wait_slice = min(wait_slice, max(0.05, deadline_mono - now_tick))
                try:
                    returncode = int(process.wait(timeout=wait_slice))
                    break
                except subprocess.TimeoutExpired:
                    pass

                now_tick = time.monotonic()
                if watched:
                    cur_fp = _watched_paths_fingerprint(watched)
                    if cur_fp != last_fp:
                        last_fp = cur_fp
                        with activity_lock:
                            last_activity_mono[0] = now_tick

                with activity_lock:
                    stream_silent = now_tick - last_stream_mono[0]
                    total_silent = now_tick - last_activity_mono[0]

                if stall_timeout and stall_timeout > 0 and total_silent >= float(stall_timeout):
                    terminate_process_tree(process)
                    with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                        process.wait(timeout=5)
                    for worker in pump_threads:
                        worker.join(timeout=2.0)
                    log("WARNING", f"Managed process stalled after {total_silent:.0f}s without activity; terminated")
                    return CommandResult(command, 125, "", f"stall timeout after {int(round(total_silent))}s")

                if (
                    heartbeat_interval
                    and heartbeat_interval > 0
                    and on_heartbeat is not None
                    and stream_silent >= float(heartbeat_interval)
                    and (now_tick - last_hb_mono) >= float(heartbeat_interval)
                ):
                    last_hb_mono = now_tick
                    try:
                        on_heartbeat(stream_silent)
                    except Exception as error:
                        log("DEBUG", f"Managed process heartbeat callback error: {type(error).__name__}")
    except subprocess.TimeoutExpired as error:
        if process is not None:
            terminate_process_tree(process)
            process.wait()
        for worker in pump_threads:
            worker.join(timeout=2.0)
        return CommandResult(command, 124, "", str(error))
    except KeyboardInterrupt:
        if process is not None:
            terminate_process_tree(process)
            process.wait()
        for worker in pump_threads:
            worker.join(timeout=2.0)
        raise
    except FileNotFoundError as error:
        log("ERROR", "Managed process executable was not found")
        return CommandResult(command, 127, "", type(error).__name__)
    except OSError as error:
        log("ERROR", f"Managed process could not start: {type(error).__name__}")
        return CommandResult(command, 1, "", type(error).__name__)
    finally:
        if process is not None:
            with _active_processes_lock:
                _active_processes.discard(process)
        for worker in pump_threads:
            worker.join(timeout=2.0)
        if stdout_file is not None:
            stdout_file.close()
        if stderr_file is not None:
            stderr_file.close()
    log("ERROR" if returncode else "DEBUG", f"Managed process finished: exit={returncode}")
    return CommandResult(command, returncode)


def terminate_process_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            result = subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                creationflags=_windows_creationflags(force_no_window=True),
            )
            if result.returncode:
                process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (FileNotFoundError, ProcessLookupError, OSError):
        try:
            process.kill()
        except OSError:
            # The process can exit between the poll and kill attempts.
            pass


def terminate_active_processes() -> None:
    """Terminate commands started by this process, including their child trees."""
    with _active_processes_lock:
        processes = tuple(_active_processes)
    for process in processes:
        terminate_process_tree(process)


def capture_command(
    args: Sequence[str],
    *,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
) -> CommandResult:
    command = tuple(str(arg) for arg in args)
    try:
        run_kwargs: dict[str, Any] = {}
        if timeout is not None:
            run_kwargs["timeout"] = timeout
        if os.name == "nt":
            run_kwargs["creationflags"] = _windows_creationflags(force_no_window=True)
        completed = subprocess.run(
            list(command),
            cwd=str(cwd) if cwd is not None else None,
            env=dict(env) if env is not None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            **run_kwargs,
        )
    except subprocess.TimeoutExpired as error:
        return CommandResult(command, 124, "", str(error))
    except FileNotFoundError as error:
        return CommandResult(command, 127, "", str(error))
    except OSError as error:
        return CommandResult(command, 1, "", str(error))
    return CommandResult(
        command,
        int(completed.returncode),
        completed.stdout or "",
        completed.stderr or "",
    )


def child_environment(config_values: Mapping[str, str] | None = None) -> dict[str, str]:
    environment = dict(os.environ)
    if config_values:
        for key, value in config_values.items():
            environment.setdefault(key, value)
    return environment
