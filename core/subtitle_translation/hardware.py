"""Cross-device hardware profiler and `subtitle-translation doctor` diagnostics (stdlib-only)."""

from __future__ import annotations

import argparse
import ctypes
import importlib.util
import json
import logging
import os
import platform
import re
import shutil
import site
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import __version__
from .secret_vault import is_keychain_ref, resolve_secret_value

logger = logging.getLogger(__name__)

_CUDA_HEADER_RE = re.compile(r"CUDA(?:\s+[A-Z0-9_-]+)?\s+Version:\s*(\d+)\.(\d+)", re.IGNORECASE)
_PLAIN_VER_RE = re.compile(r"^\s*(\d+)\.(\d+)\s*$")
_DRIVER_MAJOR_RE = re.compile(r"^\s*(\d+)(?:\.\d+)?")
_BLACKWELL_RE = re.compile(r"\b(?:RTX\s*50\d{2}|B100|B200|GB200|RTX\s*PRO\s*\d+\s*Blackwell)\b", re.IGNORECASE)


@dataclass(frozen=True)
class HardwareProfile:
    os_name: str  # "windows" | "linux" | "macos"
    arch: str  # "x86_64" | "arm64" | ...
    cpu_count: int
    ram_gb: float
    gpu_vendor: str  # "nvidia" | "apple" | "none"
    gpu_name: str
    vram_mb: int
    cuda_driver_version: str
    nvidia_driver_version: str
    torch_backend: str  # "cuda128" | "cuda124" | "cuda121" | "mps" | "cpu"
    onnx_accelerator: str  # "cuda" | "cpu"
    nvenc_available: bool
    videotoolbox_available: bool
    recommended_quantization: str  # "" | "int8"
    recommended_profile: str  # "recommended" | "lite"
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_os_name(raw_system: str | None = None) -> str:
    sys_name = (raw_system or platform.system() or "").strip().lower()
    if sys_name.startswith("win"):
        return "windows"
    if sys_name == "darwin" or sys_name.startswith("mac"):
        return "macos"
    return "linux"


def normalize_arch(raw_machine: str | None = None) -> str:
    machine = (raw_machine or platform.machine() or "").strip().lower()
    if machine in {"amd64", "x86_64", "x64"}:
        return "x86_64"
    if machine in {"arm64", "aarch64"}:
        return "arm64"
    return machine or "unknown"


def parse_cuda_version(raw: str) -> tuple[int, int] | None:
    """Extract (major, minor) CUDA version from `nvidia-smi` output or a plain 'X.Y' string."""
    text = str(raw or "").strip()
    if not text:
        return None
    m = _CUDA_HEADER_RE.search(text) or _PLAIN_VER_RE.match(text)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def cuda_version_from_driver(driver_version: str) -> tuple[int, int] | None:
    """Fallback CUDA capability estimate from NVIDIA driver major version if header text format changes."""
    m = _DRIVER_MAJOR_RE.match(str(driver_version or ""))
    if not m:
        return None
    major = int(m.group(1))
    if major >= 570:
        return (12, 8)
    if major >= 550:
        return (12, 4)
    if major >= 530:
        return (12, 1)
    return None


def select_torch_backend(
    *,
    os_name: str,
    arch: str,
    gpu_name: str,
    cuda_version: tuple[int, int] | None,
) -> str:
    """Choose the safest compatible PyTorch accelerator backend for the detected device."""
    norm_os = normalize_os_name(os_name)
    norm_arch = normalize_arch(arch)

    if cuda_version is not None:
        major, minor = cuda_version
        if major > 12 or (major == 12 and minor >= 8):
            return "cuda128"
        if _BLACKWELL_RE.search(gpu_name or ""):
            # Blackwell (sm_120) requires CUDA 12.8+; if driver is older, fall back cleanly to cpu.
            return "cpu"
        if major == 12 and minor >= 4:
            return "cuda124"
        if major == 12 and minor >= 1:
            return "cuda121"
        return "cpu"

    if norm_os == "macos" and norm_arch == "arm64":
        return "mps"
    return "cpu"


def _run_quick_cmd(argv: Sequence[str], *, timeout: float = 4.0) -> str:
    try:
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        res = subprocess.run(
            list(argv),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            **kwargs,
        )
        if res.returncode == 0:
            return res.stdout or ""
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Hardware probe skipped (%s): %s", argv[0] if argv else "", exc)
    return ""


def _detect_ram_gb(os_name: str) -> float:
    if os_name == "windows":
        try:
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            windll = getattr(ctypes, "windll", None)
            if windll is not None and windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / (1024**3), 1)
        except (OSError, AttributeError, ValueError) as exc:
            logger.debug("Windows RAM lookup skipped: %s", exc)
        return 0.0

    if os_name == "macos":
        out = _run_quick_cmd(["sysctl", "-n", "hw.memsize"]).strip()
        if out.isdigit():
            return round(int(out) / (1024**3), 1)
        return 0.0

    try:
        sysconf = getattr(os, "sysconf", None)
        if callable(sysconf):
            pages = sysconf("SC_PHYS_PAGES")
            page_size = sysconf("SC_PAGE_SIZE")
            if isinstance(pages, int) and isinstance(page_size, int) and pages > 0:
                return round((pages * page_size) / (1024**3), 1)
    except (AttributeError, OSError, ValueError) as exc:
        logger.debug("POSIX RAM lookup skipped: %s", exc)
    return 0.0


def _detect_nvidia_gpu() -> tuple[str, int, str, tuple[int, int] | None]:
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return "", 0, "", None

    csv_out = _run_quick_cmd(
        [nvidia_smi, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
        timeout=5.0,
    ).strip()
    if not csv_out:
        return "", 0, "", None

    first_line = csv_out.splitlines()[0]
    parts = [p.strip() for p in first_line.split(",")]
    gpu_name = parts[0] if len(parts) >= 1 else ""
    try:
        vram_mb = int(float(parts[1])) if len(parts) >= 2 else 0
    except ValueError:
        vram_mb = 0
    driver_ver = parts[2] if len(parts) >= 3 else ""

    header_out = _run_quick_cmd([nvidia_smi], timeout=5.0)
    cuda_ver = parse_cuda_version(header_out) or cuda_version_from_driver(driver_ver)
    return gpu_name, vram_mb, driver_ver, cuda_ver


def _detect_ffmpeg_hw_encoders() -> tuple[bool, bool]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False, False
    out = _run_quick_cmd([ffmpeg, "-hide_banner", "-encoders"], timeout=5.0)
    if not out:
        return False, False
    nvenc = ("h264_nvenc" in out) or ("hevc_nvenc" in out)
    vtb = ("h264_videotoolbox" in out) or ("hevc_videotoolbox" in out)
    return nvenc, vtb


def detect_hardware_profile() -> HardwareProfile:
    """Inspect current machine OS, CPU, RAM, GPU/CUDA/MPS, and FFmpeg hardware encoders."""
    os_name = normalize_os_name()
    arch = normalize_arch()
    cpu_count = int(os.cpu_count() or 1)
    ram_gb = _detect_ram_gb(os_name)

    gpu_name, vram_mb, driver_ver, cuda_tuple = _detect_nvidia_gpu()
    gpu_vendor = "nvidia" if gpu_name else "none"
    if not gpu_name and os_name == "macos" and arch == "arm64":
        gpu_vendor = "apple"
        gpu_name = _run_quick_cmd(["sysctl", "-n", "machdep.cpu.brand_string"]).strip() or "Apple Silicon"

    torch_backend = select_torch_backend(
        os_name=os_name,
        arch=arch,
        gpu_name=gpu_name,
        cuda_version=cuda_tuple,
    )
    onnx_accelerator = "cuda" if torch_backend.startswith("cuda") else "cpu"
    nvenc_ok, vtb_ok = _detect_ffmpeg_hw_encoders()
    if gpu_vendor != "nvidia":
        nvenc_ok = False
    if os_name != "macos":
        vtb_ok = False

    recommended_quant = "" if onnx_accelerator == "cuda" else "int8"
    recommended_profile = "recommended" if onnx_accelerator == "cuda" or ram_gb >= 12.0 else "lite"
    cuda_str = f"{cuda_tuple[0]}.{cuda_tuple[1]}" if cuda_tuple else ""

    if gpu_vendor == "nvidia":
        vram_part = f" ({round(vram_mb / 1024, 1):g} GB)" if vram_mb > 0 else ""
        cuda_part = f" · CUDA {cuda_str}" if cuda_str else ""
        enc_part = " · NVENC" if nvenc_ok else ""
        summary = f"{gpu_name}{vram_part}{cuda_part} ({torch_backend}){enc_part}"
    elif gpu_vendor == "apple":
        enc_part = " · VideoToolbox" if vtb_ok else ""
        summary = f"{gpu_name} · MPS / ONNX int8{enc_part}"
    else:
        ram_part = f" · {ram_gb:g} GB RAM" if ram_gb > 0 else ""
        summary = f"CPU {cpu_count} 核{ram_part} · ONNX int8 轻量模式"

    return HardwareProfile(
        os_name=os_name,
        arch=arch,
        cpu_count=cpu_count,
        ram_gb=ram_gb,
        gpu_vendor=gpu_vendor,
        gpu_name=gpu_name,
        vram_mb=vram_mb,
        cuda_driver_version=cuda_str,
        nvidia_driver_version=driver_ver,
        torch_backend=torch_backend,
        onnx_accelerator=onnx_accelerator,
        nvenc_available=nvenc_ok,
        videotoolbox_available=vtb_ok,
        recommended_quantization=recommended_quant,
        recommended_profile=recommended_profile,
        summary=summary,
    )


def recommended_env_defaults(
    profile: HardwareProfile,
    *,
    install_profile: str = "recommended",
) -> dict[str, str]:
    """Build portable, hardware-adapted initial `.env` key overrides for newly initialized installations."""
    norm_profile = (install_profile or "recommended").strip().lower()
    enable_aligner = "1" if norm_profile == "full" else "0"
    quant = "int8" if (norm_profile == "lite" or profile.onnx_accelerator != "cuda") else ""
    return {
        "ASR_ENGINE": "parakeet",
        "PARAKEET_BACKEND": "onnx",
        "PARAKEET_OFFLINE": "0",
        "PARAKEET_QUANTIZATION": quant,
        "TORCH_BACKEND": profile.torch_backend,
        "MFA_ENABLED": enable_aligner,
        "MFA_BACKEND": "auto",
    }


def _check_tool(name: str, cmd_args: Sequence[str], *, required: bool, hint: str) -> dict[str, Any]:
    exe = shutil.which(name)
    if not exe:
        return {
            "name": name,
            "ok": not required,
            "status": "missing" if required else "optional_missing",
            "detail": f"未找到 ({hint})",
        }
    out = _run_quick_cmd([exe, *cmd_args], timeout=4.0).strip()
    first = out.splitlines()[0][:80] if out else exe
    return {
        "name": name,
        "ok": True,
        "status": "ok",
        "detail": first,
    }


def _has_env_secret_or_harness(project_dir: Path) -> tuple[bool, str]:
    env_file = project_dir / ".env"
    sem_backend = "api"
    harness_provider = "antigravity"
    if env_file.is_file():
        try:
            for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                k, v = stripped.split("=", 1)
                key = k.strip()
                val = v.strip().strip('"').strip("'")
                if key == "SEMANTIC_BACKEND" and val:
                    sem_backend = val.lower()
                elif key == "HARNESS_PROVIDER" and val:
                    harness_provider = val.lower()
        except OSError as exc:
            logger.debug("Read .env skipped in doctor: %s", exc)

    if sem_backend == "harness":
        bin_map = {"antigravity": "agy", "codex": "codex", "deepseek": "dsh"}
        cli_name = bin_map.get(harness_provider, harness_provider)
        found = bool(shutil.which(cli_name))
        return found, (f"AI Harness ({harness_provider}: {cli_name} 就绪)" if found else f"AI Harness ({cli_name} 未在 PATH 中)")

    providers_file = project_dir / "providers.json"
    if providers_file.is_file():
        try:
            data = json.loads(providers_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for _name, cfg in data.items():
                    if isinstance(cfg, dict):
                        api_key = str(cfg.get("api_key") or "").strip()
                        if is_keychain_ref(api_key):
                            api_key, _ = resolve_secret_value(api_key)
                        if api_key and not api_key.startswith(("YOUR_", "<", "sk-xxx")):
                            return True, "LLM API (providers.json 已配置)"
        except (OSError, ValueError) as exc:
            logger.debug("Read providers.json skipped in doctor: %s", exc)
    return False, "尚未配置 LLM API Key（请在 providers.json 填入密钥或改用 AI Harness）"


def find_windows_cudnn9_dll(
    *,
    parakeet_venv_dir: Path | str | None = None,
    env: Mapping[str, str] | None = None,
    include_current_python: bool | None = None,
) -> Path | None:
    """Locate `cudnn64_9.dll` across managed Parakeet venv, active Python, CUDA/CUDNN env vars, or PATH."""
    environ = os.environ if env is None else env
    candidates: list[Path] = []
    search_current_python = (parakeet_venv_dir is None) if include_current_python is None else include_current_python

    if parakeet_venv_dir:
        venv = Path(parakeet_venv_dir)
        candidates.append(venv / "Lib" / "site-packages" / "nvidia" / "cudnn" / "bin" / "cudnn64_9.dll")
        candidates.append(venv / "Lib" / "site-packages" / "torch" / "lib" / "cudnn64_9.dll")
    else:
        local_app_data = environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            default_venv = Path(local_app_data) / "subtitle-translation" / "asr-parakeet"
            candidates.append(default_venv / "Lib" / "site-packages" / "nvidia" / "cudnn" / "bin" / "cudnn64_9.dll")
            candidates.append(default_venv / "Lib" / "site-packages" / "torch" / "lib" / "cudnn64_9.dll")

    if search_current_python:
        site_roots: list[Path] = [Path(sys.prefix) / "Lib" / "site-packages"]
        try:
            for sp in site.getsitepackages():
                site_roots.append(Path(sp))
        except (AttributeError, OSError):
            pass
        for root in site_roots:
            candidates.append(root / "nvidia" / "cudnn" / "bin" / "cudnn64_9.dll")
            candidates.append(root / "torch" / "lib" / "cudnn64_9.dll")

    for env_key in ("CUDNN_PATH", "CUDA_PATH"):
        raw = str(environ.get(env_key, "") or "").strip()
        if raw:
            candidates.append(Path(raw) / "bin" / "cudnn64_9.dll")

    for cand in candidates:
        if cand.is_file():
            return cand

    path_env = environ.get("PATH")
    found = shutil.which("cudnn64_9.dll", path=path_env) if path_env else None
    return Path(found) if found else None


def run_doctor(project_dir: Path, workspace_dir: Path | None = None) -> dict[str, Any]:
    """Run an end-to-end device, toolchain, ASR, and config readiness inspection."""
    resolved_project = Path(project_dir).expanduser().resolve()
    hw = detect_hardware_profile()
    checks: list[dict[str, Any]] = []

    py_ok = sys.version_info >= (3, 10)
    checks.append({
        "name": "python",
        "ok": py_ok,
        "status": "ok" if py_ok else "error",
        "detail": f"Python {platform.python_version()} ({sys.executable})",
    })

    has_desktop_server = (
        importlib.util.find_spec("fastapi") is not None
        and importlib.util.find_spec("uvicorn") is not None
    )
    checks.append({
        "name": "desktop_ui",
        "ok": True,
        "status": "ok" if has_desktop_server else "optional_missing",
        "detail": (
            "桌面后端 (FastAPI + Uvicorn) 已就绪"
            if has_desktop_server
            else "未安装桌面后端依赖（纯 CLI 可正常使用，安装桌面后端请运行 `uv sync --extra desktop`）"
        ),
    })

    checks.append(_check_tool("uv", ["--version"], required=False, hint="https://astral.sh/uv"))
    checks.append(_check_tool("ffmpeg", ["-version"], required=True, hint="winget install Gyan.FFmpeg / brew install ffmpeg / apt install ffmpeg"))
    checks.append(_check_tool("yt-dlp", ["--version"], required=False, hint="winget install yt-dlp.yt-dlp / brew install yt-dlp"))
    checks.append(_check_tool("mpv", ["--version"], required=False, hint="可选：用于字幕双击起播预览"))

    # ASR runtime readiness
    parakeet_ready = importlib.util.find_spec("onnx_asr") is not None
    parakeet_venv_dir: str | None = None
    asr_manifest = resolved_project / "asr_runtime.json"
    if asr_manifest.is_file():
        try:
            manifest = json.loads(asr_manifest.read_text(encoding="utf-8"))
            if isinstance(manifest, dict) and isinstance(manifest.get("providers"), dict):
                pk_entry = manifest["providers"].get("parakeet")
                if isinstance(pk_entry, dict):
                    parakeet_ready = True
                    raw_venv = pk_entry.get("venv_dir")
                    if isinstance(raw_venv, str) and raw_venv.strip():
                        parakeet_venv_dir = raw_venv.strip()
        except (OSError, ValueError) as exc:
            logger.debug("Read asr_runtime.json skipped in doctor: %s", exc)
    whisperx_ready = importlib.util.find_spec("whisperx") is not None
    asr_parts: list[str] = []
    if parakeet_ready:
        asr_parts.append("Parakeet ONNX")
    if whisperx_ready:
        asr_parts.append("WhisperX")
    checks.append({
        "name": "asr",
        "ok": bool(asr_parts),
        "status": "ok" if asr_parts else "warn",
        "detail": " + ".join(asr_parts) if asr_parts else "尚未安装语音识别引擎（运行 `subtitle-translation setup-asr parakeet`）",
    })
    if hw.os_name == "windows" and hw.onnx_accelerator == "cuda" and parakeet_ready:
        cudnn_dll = find_windows_cudnn9_dll(parakeet_venv_dir=parakeet_venv_dir)
        checks.append({
            "name": "parakeet_gpu",
            "ok": cudnn_dll is not None,
            "status": "ok" if cudnn_dll is not None else "warn",
            "detail": (
                f"Parakeet ONNX CUDA / cuDNN 9 就绪 ({cudnn_dll})"
                if cudnn_dll is not None
                else "未检测到 cudnn64_9.dll，Parakeet ONNX GPU 可能静默退回 CPU（建议运行 `subtitle-translation setup-asr parakeet --device cuda` 或安装 cuDNN 9）"
            ),
        })

    sem_ok, sem_detail = _has_env_secret_or_harness(resolved_project)
    checks.append({
        "name": "semantic",
        "ok": sem_ok,
        "status": "ok" if sem_ok else "warn",
        "detail": sem_detail,
    })

    disk_free_gb = 0.0
    try:
        usage = shutil.disk_usage(workspace_dir if (workspace_dir and Path(workspace_dir).exists()) else resolved_project)
        disk_free_gb = round(usage.free / (1024**3), 1)
    except OSError as exc:
        logger.debug("Disk usage probe skipped: %s", exc)

    hard_ok = all(item["status"] != "missing" and item["status"] != "error" for item in checks)
    return {
        "ok": hard_ok,
        "version": __version__,
        "project_dir": str(resolved_project),
        "disk_free_gb": disk_free_gb,
        "hardware": hw.to_dict(),
        "recommended_env": recommended_env_defaults(hw),
        "checks": checks,
    }


def format_doctor_report(report: dict[str, Any]) -> str:
    """Render a compact, readable terminal summary for `subtitle-translation doctor`."""
    hw = report.get("hardware") or {}
    lines = [
        f"SubFlow Parakeet Doctor  (v{report.get('version', __version__)})",
        "=" * 56,
        f"Device  : {hw.get('os_name', '?')} / {hw.get('arch', '?')} · {hw.get('summary', 'unknown')}",
        f"Backend : torch={hw.get('torch_backend', 'cpu')} · onnx={hw.get('onnx_accelerator', 'cpu')} · profile={hw.get('recommended_profile', 'recommended')}",
        f"Storage : {report.get('disk_free_gb', 0)} GB free  ({report.get('project_dir', '')})",
        "-" * 56,
    ]
    badge_map = {"ok": "[ OK ]", "warn": "[WARN]", "optional_missing": "[OPT ]", "missing": "[MISS]", "error": "[FAIL]"}
    for item in report.get("checks") or []:
        badge = badge_map.get(str(item.get("status") or ""), "[INFO]")
        lines.append(f" {badge} {item.get('name', ''):<12} {item.get('detail', '')}")
    lines.append("=" * 56)
    return "\n".join(lines)


def render_doctor_rich(report: dict[str, Any], *, console: Any = None) -> None:
    """Render a colorized Rich Panel + Table summary for `subtitle-translation doctor`."""
    try:
        from rich import box
        from rich.console import Console
        from rich.markup import escape
        from rich.panel import Panel
        from rich.table import Table
    except ImportError:
        print(format_doctor_report(report), flush=True)
        return

    out = console if console is not None else Console()
    hw = report.get("hardware") or {}
    version = report.get("version", __version__)
    summary_lines = [
        f"[bold]Device :[/bold] {escape(str(hw.get('os_name', '?')))} / {escape(str(hw.get('arch', '?')))} · {escape(str(hw.get('summary', 'unknown')))}",
        (
            f"[bold]Backend:[/bold] torch=[cyan]{escape(str(hw.get('torch_backend', 'cpu')))}[/cyan] · "
            f"onnx=[cyan]{escape(str(hw.get('onnx_accelerator', 'cpu')))}[/cyan] · "
            f"profile=[magenta]{escape(str(hw.get('recommended_profile', 'recommended')))}[/magenta]"
        ),
        f"[bold]Storage:[/bold] {report.get('disk_free_gb', 0)} GB free  [dim]({escape(str(report.get('project_dir', '')))})[/dim]",
    ]
    border_style = "green" if report.get("ok") else "yellow"
    out.print(
        Panel(
            "\n".join(summary_lines),
            title=f"[bold]SubFlow Parakeet Doctor[/bold] [dim](v{escape(str(version))})[/dim]",
            border_style=border_style,
            box=box.ROUNDED,
            expand=False,
        )
    )

    table = Table(box=box.SIMPLE_HEAVY, show_header=True, header_style="bold dim")
    table.add_column("Status", width=8, no_wrap=True)
    table.add_column("Component", min_width=12, style="bold")
    table.add_column("Details")

    style_map = {
        "ok": ("[bold green]OK[/bold green]", "green"),
        "warn": ("[bold yellow]WARN[/bold yellow]", "yellow"),
        "optional_missing": ("[cyan]OPT[/cyan]", "dim"),
        "missing": ("[bold red]MISS[/bold red]", "red"),
        "error": ("[bold red]FAIL[/bold red]", "red"),
    }
    for item in report.get("checks") or []:
        status = str(item.get("status") or "")
        badge, detail_style = style_map.get(status, ("[blue]INFO[/blue]", ""))
        detail = escape(str(item.get("detail") or ""))
        rendered_detail = f"[{detail_style}]{detail}[/{detail_style}]" if detail_style else detail
        table.add_row(badge, escape(str(item.get("name") or "")), rendered_detail)
    out.print(table)


def main_doctor(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="subtitle-translation doctor",
        description="Inspect hardware acceleration, external tools, ASR/MFA, and configuration readiness",
    )
    parser.add_argument("--json", dest="as_json", action="store_true", help="Output structured JSON report")
    parser.add_argument(
        "--recommend-env",
        action="store_true",
        help="Output hardware-adapted initial .env defaults as JSON",
    )
    parser.add_argument(
        "--profile",
        default="recommended",
        choices=["recommended", "lite", "full", "headless"],
        help="Target installation profile used with --recommend-env",
    )
    parser.add_argument("--project-dir", default=None, help="Project configuration directory")
    args = parser.parse_args(list(argv) if argv is not None else None)

    project_dir = (
        Path(args.project_dir).expanduser().resolve()
        if args.project_dir
        else Path(os.environ.get("SUBTITLE_TRANSLATION_PROJECT_DIR") or Path(__file__).resolve().parents[2]).expanduser().resolve()
    )

    if args.recommend_env:
        hw = detect_hardware_profile()
        payload = {
            "hardware": hw.to_dict(),
            "env": recommended_env_defaults(hw, install_profile=args.profile),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
        return 0

    report = run_doctor(project_dir)
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    else:
        render_doctor_rich(report)
    return 0 if report.get("ok") else 1


__all__ = [
    "HardwareProfile",
    "detect_hardware_profile",
    "find_windows_cudnn9_dll",
    "format_doctor_report",
    "main_doctor",
    "normalize_arch",
    "normalize_os_name",
    "parse_cuda_version",
    "recommended_env_defaults",
    "render_doctor_rich",
    "run_doctor",
    "select_torch_backend",
]
