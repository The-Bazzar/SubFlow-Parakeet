"""Unified cross-platform local verification gate for SubFlow Parakeet.

Runs all repository checks in order from any OS without requiring make/just:
  1. AST code-health ratchet (scripts/check_code_health.py)
  2. Doc relative-path check (scripts/check_agents_md.py)
  3. Ruff static correctness check
  4. Pyright static type check
  5. OpenAPI TypeScript contract drift check (scripts/export_openapi.py --check)
  6. Python pytest suite
  7. Desktop v4 frontend typecheck, Vitest, and renderer production build
  8. Desktop v4 Tauri Rust cargo test and clippy (-D warnings)
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GateStep:
    name: str
    cmd: list[str]
    cwd: Path


def resolve_repo_python(root: Path) -> Path:
    candidates = [
        root / ".venv" / "Scripts" / "python.exe",
        root / ".venv" / "bin" / "python",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return Path(sys.executable)


def resolve_tool(name: str, extra_dirs: list[Path] | None = None) -> str:
    found = shutil.which(name)
    if found:
        return found
    for directory in extra_dirs or []:
        for suffix in (".exe", ".cmd", ""):
            cand = directory / f"{name}{suffix}"
            if cand.is_file():
                return str(cand)
    return name


def build_gate_steps(
    root: Path,
    *,
    fast: bool = False,
    skip_python_tests: bool = False,
    skip_frontend: bool = False,
    skip_rust: bool = False,
) -> list[GateStep]:
    py = str(resolve_repo_python(root))
    app_dir = root / "apps" / "desktop-v4"
    cargo_manifest = str(app_dir / "src-tauri" / "Cargo.toml")
    cargo_bin = resolve_tool("cargo", [Path.home() / ".cargo" / "bin"])
    pnpm_bin = resolve_tool("pnpm")

    steps: list[GateStep] = [
        GateStep("AST code health ratchet", [py, "scripts/check_code_health.py"], root),
        GateStep("Repository doc path check", [py, "scripts/check_agents_md.py"], root),
        GateStep("Ruff static lint", [py, "-m", "ruff", "check", "core", "scripts", "tests"], root),
        GateStep("Pyright static type check", [py, "-m", "pyright"], root),
        GateStep("OpenAPI TypeScript contract check", [py, "scripts/export_openapi.py", "--check"], root),
    ]

    if not skip_python_tests:
        steps.append(GateStep("Python pytest suite", [py, "-m", "pytest"], root))

    if not skip_frontend and app_dir.is_dir():
        steps.append(GateStep("Frontend TypeScript check", [pnpm_bin, "run", "typecheck"], app_dir))
        steps.append(GateStep("Frontend Vitest suite", [pnpm_bin, "run", "test"], app_dir))
        if not fast:
            steps.append(GateStep("Frontend renderer build", [pnpm_bin, "run", "build:renderer"], app_dir))

    if not skip_rust and (app_dir / "src-tauri" / "Cargo.toml").is_file():
        steps.append(GateStep("Rust cargo test", [cargo_bin, "test", "--manifest-path", cargo_manifest], root))
        steps.append(
            GateStep(
                "Rust cargo clippy",
                [cargo_bin, "clippy", "--manifest-path", cargo_manifest, "--all-targets", "--", "-D", "warnings"],
                root,
            )
        )

    return steps


def run_steps(steps: list[GateStep]) -> int:
    env = os.environ.copy()
    cargo_dir = Path.home() / ".cargo" / "bin"
    if cargo_dir.is_dir():
        sep = os.pathsep
        current_path = env.get("PATH", "")
        if str(cargo_dir) not in current_path.split(sep):
            env["PATH"] = f"{cargo_dir}{sep}{current_path}"

    total = len(steps)
    started_all = time.monotonic()
    for idx, step in enumerate(steps, 1):
        print(f"\n[{idx}/{total}] === {step.name} ===", flush=True)
        print(f"  cwd: {step.cwd}", flush=True)
        print(f"  cmd: {' '.join(step.cmd)}", flush=True)
        t0 = time.monotonic()
        try:
            proc = subprocess.run(step.cmd, cwd=str(step.cwd), env=env)
        except FileNotFoundError as exc:
            print(f"  FAILED: executable not found ({exc})", file=sys.stderr, flush=True)
            return 127
        elapsed = time.monotonic() - t0
        if proc.returncode != 0:
            print(
                f"  FAILED ({step.name}) with exit code {proc.returncode} in {elapsed:.1f}s",
                file=sys.stderr,
                flush=True,
            )
            return proc.returncode
        print(f"  PASSED ({elapsed:.1f}s)", flush=True)

    total_elapsed = time.monotonic() - started_all
    print(f"\nAll {total} verification gates passed in {total_elapsed:.1f}s.", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="Repository root")
    parser.add_argument("--fast", action="store_true", help="Skip frontend production bundle build")
    parser.add_argument("--skip-python-tests", action="store_true", help="Skip Python pytest suite")
    parser.add_argument("--skip-frontend", action="store_true", help="Skip pnpm frontend checks")
    parser.add_argument("--skip-rust", action="store_true", help="Skip Rust cargo test & clippy")
    args = parser.parse_args(argv)

    steps = build_gate_steps(
        args.root.resolve(),
        fast=args.fast,
        skip_python_tests=args.skip_python_tests,
        skip_frontend=args.skip_frontend,
        skip_rust=args.skip_rust,
    )
    return run_steps(steps)


if __name__ == "__main__":
    raise SystemExit(main())
