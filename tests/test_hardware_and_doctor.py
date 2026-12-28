"""Unit tests for cross-device hardware auto-detection, doctor diagnostics, and adaptive PyTorch/ASR setup."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path

from subtitle_translation import cli
from subtitle_translation.asr.runtime import resolve_torch_backend, torch_install_spec
from subtitle_translation.hardware import (
    HardwareProfile,
    detect_hardware_profile,
    format_doctor_report,
    parse_cuda_version,
    recommended_env_defaults,
    run_doctor,
    select_torch_backend,
)


class HardwareDetectionTests(unittest.TestCase):
    def test_parse_cuda_version_handles_standard_and_invalid_inputs(self) -> None:
        self.assertEqual(parse_cuda_version("CUDA Version: 12.8"), (12, 8))
        self.assertEqual(parse_cuda_version("| NVIDIA-SMI 621.01  KMD Version: 621.01  CUDA UMD Version: 13.5 |"), (13, 5))
        self.assertEqual(parse_cuda_version("| NVIDIA-SMI 566.03  Driver Version: 566.03  CUDA Version: 12.6 |"), (12, 6))
        self.assertEqual(parse_cuda_version("12.1"), (12, 1))
        self.assertIsNone(parse_cuda_version("no cuda here"))
        self.assertIsNone(parse_cuda_version(""))

    def test_select_torch_backend_adapts_across_gpu_generations_and_os(self) -> None:
        # RTX 50 series Blackwell requires cu128
        self.assertEqual(
            select_torch_backend(os_name="windows", arch="x86_64", gpu_name="NVIDIA GeForce RTX 5070 Laptop GPU", cuda_version=(12, 8)),
            "cuda128",
        )
        # RTX 40/30 series on CUDA 12.6 driver selects cuda124 (avoids forcing driver upgrade)
        self.assertEqual(
            select_torch_backend(os_name="windows", arch="x86_64", gpu_name="NVIDIA GeForce RTX 4070", cuda_version=(12, 6)),
            "cuda124",
        )
        # RTX 30/20 series on CUDA 12.2 driver selects cuda121
        self.assertEqual(
            select_torch_backend(os_name="linux", arch="x86_64", gpu_name="NVIDIA GeForce RTX 3060", cuda_version=(12, 2)),
            "cuda121",
        )
        # Too-old CUDA 11.x driver falls back safely to cpu
        self.assertEqual(
            select_torch_backend(os_name="windows", arch="x86_64", gpu_name="NVIDIA GeForce GTX 1060", cuda_version=(11, 8)),
            "cpu",
        )
        # Apple Silicon macOS selects mps
        self.assertEqual(
            select_torch_backend(os_name="macos", arch="arm64", gpu_name="Apple M3 Pro", cuda_version=None),
            "mps",
        )
        # Intel macOS or CPU-only Windows/Linux selects cpu
        self.assertEqual(
            select_torch_backend(os_name="macos", arch="x86_64", gpu_name="", cuda_version=None),
            "cpu",
        )
        self.assertEqual(
            select_torch_backend(os_name="windows", arch="x86_64", gpu_name="", cuda_version=None),
            "cpu",
        )

    def test_recommended_env_defaults_vary_by_hardware_and_install_profile(self) -> None:
        rtx_profile = HardwareProfile(
            os_name="windows",
            arch="x86_64",
            cpu_count=16,
            ram_gb=32.0,
            gpu_vendor="nvidia",
            gpu_name="NVIDIA GeForce RTX 5070 Laptop GPU",
            vram_mb=8192,
            cuda_driver_version="12.8",
            nvidia_driver_version="572.16",
            torch_backend="cuda128",
            onnx_accelerator="cuda",
            nvenc_available=True,
            videotoolbox_available=False,
            recommended_quantization="",
            recommended_profile="recommended",
            summary="NVIDIA GeForce RTX 5070 Laptop GPU · CUDA 12.8 · NVENC",
        )
        env_full = recommended_env_defaults(rtx_profile, install_profile="full")
        self.assertEqual(env_full["ASR_ENGINE"], "parakeet")
        self.assertEqual(env_full["PARAKEET_BACKEND"], "onnx")
        self.assertEqual(env_full["PARAKEET_OFFLINE"], "0")
        self.assertEqual(env_full["PARAKEET_QUANTIZATION"], "")
        self.assertEqual(env_full["TORCH_BACKEND"], "cuda128")
        self.assertEqual(env_full["MFA_ENABLED"], "1")
        self.assertEqual(env_full["MFA_BACKEND"], "auto")

        cpu_profile = HardwareProfile(
            os_name="windows",
            arch="x86_64",
            cpu_count=8,
            ram_gb=16.0,
            gpu_vendor="none",
            gpu_name="",
            vram_mb=0,
            cuda_driver_version="",
            nvidia_driver_version="",
            torch_backend="cpu",
            onnx_accelerator="cpu",
            nvenc_available=False,
            videotoolbox_available=False,
            recommended_quantization="int8",
            recommended_profile="lite",
            summary="CPU 8 核 · ONNX int8 轻量模式",
        )
        env_lite = recommended_env_defaults(cpu_profile, install_profile="lite")
        self.assertEqual(env_lite["PARAKEET_QUANTIZATION"], "int8")
        self.assertEqual(env_lite["TORCH_BACKEND"], "cpu")
        self.assertEqual(env_lite["MFA_ENABLED"], "0")

    def test_torch_install_spec_and_resolve_backend(self) -> None:
        pkgs_128, idx_128 = torch_install_spec("cuda128")
        self.assertIn("torch==2.8.0+cu128", pkgs_128)
        self.assertEqual(idx_128, "https://download.pytorch.org/whl/cu128")

        pkgs_124, idx_124 = torch_install_spec("cuda124")
        self.assertTrue(any("+cu124" in p for p in pkgs_124))
        self.assertEqual(idx_124, "https://download.pytorch.org/whl/cu124")

        pkgs_121, idx_121 = torch_install_spec("cuda121")
        self.assertTrue(any("+cu121" in p for p in pkgs_121))
        self.assertEqual(idx_121, "https://download.pytorch.org/whl/cu121")

        pkgs_mps, idx_mps = torch_install_spec("mps")
        self.assertEqual(pkgs_mps, ["torch>=2.5,<2.9", "torchaudio>=2.5,<2.9"])
        self.assertIsNone(idx_mps)

        pkgs_cpu, idx_cpu = torch_install_spec("cpu")
        self.assertIn("torch==2.8.0", pkgs_cpu)
        self.assertEqual(idx_cpu, "https://download.pytorch.org/whl/cpu")

        self.assertEqual(resolve_torch_backend("cpu"), "cpu")
        self.assertEqual(resolve_torch_backend("mps"), "mps")
        self.assertEqual(resolve_torch_backend("cuda124"), "cuda124")
        with self.assertRaises(ValueError):
            resolve_torch_backend("rocm999")

    def test_detect_hardware_and_doctor_cli_json(self) -> None:
        profile = detect_hardware_profile()
        self.assertIn(profile.os_name, {"windows", "linux", "macos"})
        self.assertIn(profile.torch_backend, {"cuda128", "cuda124", "cuda121", "mps", "cpu"})
        self.assertTrue(bool(profile.summary))

        repo_root = Path(__file__).resolve().parent.parent
        report = run_doctor(repo_root)
        self.assertIn("hardware", report)
        self.assertIn("checks", report)
        self.assertIn("recommended_env", report)
        text = format_doctor_report(report)
        self.assertIn("SubFlow Parakeet Doctor", text)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["--project-dir", str(repo_root), "doctor", "--json"])
        parsed = json.loads(buf.getvalue())
        self.assertIn("hardware", parsed)
        self.assertIn("checks", parsed)
        self.assertEqual(rc, 0 if parsed["ok"] else 1)

    def test_find_windows_cudnn9_dll_and_doctor_parakeet_gpu_check(self) -> None:
        import tempfile
        from unittest.mock import patch

        from subtitle_translation import hardware as hw_mod
        from subtitle_translation.hardware import find_windows_cudnn9_dll

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            venv_dir = root / "asr-parakeet"
            dll_path = venv_dir / "Lib" / "site-packages" / "nvidia" / "cudnn" / "bin" / "cudnn64_9.dll"
            self.assertIsNone(find_windows_cudnn9_dll(parakeet_venv_dir=venv_dir, env={}))

            dll_path.parent.mkdir(parents=True, exist_ok=True)
            dll_path.write_bytes(b"MZ")
            self.assertEqual(find_windows_cudnn9_dll(parakeet_venv_dir=venv_dir, env={}), dll_path)

            # Register managed Parakeet runtime pointing to venv_dir and verify doctor check
            (root / "asr_runtime.json").write_text(
                json.dumps({"schema_version": 1, "providers": {"parakeet": {"venv_dir": str(venv_dir)}}}),
                encoding="utf-8",
            )
            fake_win_cuda = HardwareProfile(
                os_name="windows",
                arch="x86_64",
                cpu_count=16,
                ram_gb=32.0,
                gpu_vendor="nvidia",
                gpu_name="NVIDIA GeForce RTX 4080",
                vram_mb=16384,
                cuda_driver_version="12.8",
                nvidia_driver_version="572.16",
                torch_backend="cuda128",
                onnx_accelerator="cuda",
                nvenc_available=True,
                videotoolbox_available=False,
                recommended_quantization="",
                recommended_profile="recommended",
                summary="RTX 4080",
            )
            with (
                patch.object(hw_mod, "detect_hardware_profile", return_value=fake_win_cuda),
                patch.object(hw_mod, "find_windows_cudnn9_dll", return_value=dll_path),
            ):
                rep_ok = run_doctor(root)
            gpu_check_ok = next(c for c in rep_ok["checks"] if c["name"] == "parakeet_gpu")
            self.assertEqual(gpu_check_ok["status"], "ok")
            self.assertTrue(gpu_check_ok["ok"])

            with (
                patch.object(hw_mod, "detect_hardware_profile", return_value=fake_win_cuda),
                patch.object(hw_mod, "find_windows_cudnn9_dll", return_value=None),
            ):
                rep_warn = run_doctor(root)
            gpu_check_warn = next(c for c in rep_warn["checks"] if c["name"] == "parakeet_gpu")
            self.assertEqual(gpu_check_warn["status"], "warn")
            self.assertFalse(gpu_check_warn["ok"])
            self.assertIn("cudnn64_9.dll", gpu_check_warn["detail"])


if __name__ == "__main__":
    unittest.main()
