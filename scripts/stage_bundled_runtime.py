"""Stage a self-contained desktop Python/uv runtime payload for Tauri packaging.

Copies the canonical `core/` package, `pyproject.toml`, `uv.lock`, and optional
`uv` binary into `<output_dir>/runtime/` and writes `bundle-manifest.json` with
deterministic SHA-256 checksums. Optionally creates a locked desktop `.venv`
inside `<output_dir>/runtime/.venv` when `--create-venv` is passed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STAGE_DIR = REPO_ROOT / "apps" / "desktop-v4" / "src-tauri" / "resources"

_IGNORE_NAMES = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".DS_Store"})
_IGNORE_SUFFIXES = (".pyc", ".pyo")


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_clean_tree(src: Path, dst: Path) -> int:
    copied = 0
    for root, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_NAMES)
        rel_root = Path(root).relative_to(src)
        target_dir = dst / rel_root
        target_dir.mkdir(parents=True, exist_ok=True)
        for fname in sorted(files):
            if fname in _IGNORE_NAMES or fname.endswith(_IGNORE_SUFFIXES):
                continue
            shutil.copy2(Path(root) / fname, target_dir / fname)
            copied += 1
    return copied


def read_package_version(repo_root: Path) -> str:
    init_file = repo_root / "core" / "subtitle_translation" / "__init__.py"
    if init_file.is_file():
        for line in init_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("__version__"):
                _, _, rhs = line.partition("=")
                return rhs.strip().strip('"').strip("'")
    return "0.0.0"


def stage_bundled_runtime(
    repo_root: Path,
    output_dir: Path,
    *,
    include_uv: bool = True,
    create_venv: bool = False,
) -> dict[str, Any]:
    """Stage self-contained runtime payload under ``output_dir/runtime``."""
    repo_root = repo_root.resolve()
    runtime_dir = output_dir.resolve() / "runtime"
    keep_file = runtime_dir / ".keep"
    keep_content = keep_file.read_text(encoding="utf-8") if keep_file.is_file() else None
    if runtime_dir.exists():
        shutil.rmtree(runtime_dir)
    runtime_dir.mkdir(parents=True, exist_ok=True)
    if keep_content is not None:
        keep_file.write_text(keep_content, encoding="utf-8")

    core_src = repo_root / "core"
    if not (core_src / "subtitle_translation").is_dir():
        raise FileNotFoundError(f"Missing core/subtitle_translation in {repo_root}")

    core_files = _copy_clean_tree(core_src, runtime_dir / "core")
    for meta_name in ("pyproject.toml", "uv.lock"):
        src_file = repo_root / meta_name
        if src_file.is_file():
            shutil.copy2(src_file, runtime_dir / meta_name)

    uv_bundled: str | None = None
    uv_exe = shutil.which("uv")
    if include_uv and uv_exe:
        uv_src = Path(uv_exe).resolve()
        uv_dst = runtime_dir / "bin" / uv_src.name
        uv_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(uv_src, uv_dst)
        uv_bundled = str(uv_dst.relative_to(runtime_dir)).replace("\\", "/")

    venv_created = False
    if create_venv:
        if not uv_exe:
            raise RuntimeError("--create-venv requires `uv` on PATH")
        env = os.environ.copy()
        env["UV_PROJECT_ENVIRONMENT"] = str(runtime_dir / ".venv")
        subprocess.run(
            [uv_exe, "sync", "--locked", "--no-dev", "--extra", "desktop"],
            cwd=str(runtime_dir),
            env=env,
            check=True,
        )
        venv_created = True

    key_checksums: dict[str, str] = {}
    for rel in ("pyproject.toml", "uv.lock", "core/subtitle_translation/__init__.py"):
        candidate = runtime_dir / rel
        if candidate.is_file():
            key_checksums[rel] = _file_sha256(candidate)

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "version": read_package_version(repo_root),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "platform": platform.system().lower(),
        "arch": platform.machine().lower(),
        "python_host": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "core_files_count": core_files,
        "uv_bundled": uv_bundled,
        "venv_created": venv_created,
        "checksums": key_checksums,
    }
    manifest_path = runtime_dir / "bundle-manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "runtime_dir": str(runtime_dir),
        "manifest_path": str(manifest_path),
        "manifest": manifest,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT, help="Repository root directory")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_STAGE_DIR, help="Output staging directory")
    parser.add_argument("--no-uv", action="store_true", help="Do not copy host uv binary into runtime/bin")
    parser.add_argument(
        "--create-venv",
        action="store_true",
        help="Also run `uv sync --locked --no-dev --extra desktop` inside runtime/.venv",
    )
    args = parser.parse_args(argv)

    result = stage_bundled_runtime(
        args.repo_root,
        args.output_dir,
        include_uv=not args.no_uv,
        create_venv=args.create_venv,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
