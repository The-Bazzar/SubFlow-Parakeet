"""Zero-leak open-source repository and GitHub Release exporter for SubFlow Parakeet."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Any

FORBIDDEN_FILENAMES = frozenset({
    ".env",
    "cookies.txt",
    "providers.json",
    "providers.json.lock",
    "tavily_domains.json",
    "asr_runtime.json",
    "asr_providers.json",
    "glossary.md",
    "glossary_prompt.md",
    "translate_prompt.md",
    "proofread_prompt.md",
    "split_prompt.md",
    "template.ass",
    "batch-result.txt",
})

# Internal AI agent handoff files, dev specs/plans, manual smoke scripts, and legacy docs excluded from public OSS repo
PRUNE_FROM_PUBLIC_EXPORT: tuple[str, ...] = (
    ".agents",
    "AGENTS.md",
    "DISCIPLINE.md",
    "MIGRATION.md",
    "PARAKEET-README.md",
    "docs/superpowers",
    "docs/archive",
    "docs/releases",
    "docs/htranslate-borrow-checklist.md",
    "docs/v2.1-architecture.md",
    "scripts/export_oss_release.ps1",
    "tests/manual_mfa_smoke.py",
)

# Dev/CI-only paths additionally omitted from the end-user Windows Release ZIP
WINDOWS_USER_ZIP_EXCLUDED_PREFIXES: tuple[str, ...] = (
    ".github/",
    "apps/",
    "tests/",
)
WINDOWS_USER_ZIP_EXCLUDED_EXACT = frozenset({
    "CONTRIBUTING.md",
    "SECURITY.md",
    "scripts/export_oss_release.py",
    "scripts/export_oss_release.ps1",
    "scripts/check_all.py",
    "scripts/check_code_health.py",
    "scripts/code-health-baseline.json",
    "scripts/check_agents_md.py",
})

TEXT_EXTENSIONS = frozenset({
    ".py", ".pyw", ".qml", ".ps1", ".sh", ".bat", ".cmd", ".cs", ".rs",
    ".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".ini", ".cfg",
    ".example", ".html", ".css", ".js", ".jsx", ".ts", ".tsx", ".gitignore",
})

# Generic secret and local-machine path audit patterns (no maintainer-specific literals)
_LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("api-key-sk", re.compile(r"\b" + "sk" + r"-(?:proj-)?[A-Za-z0-9_-]{16,}\b")),
    ("api-key-tavily", re.compile(r"\b" + "tvly" + r"-[A-Za-z0-9_-]{12,}\b")),
    ("api-key-hf", re.compile(r"\b" + "hf" + r"_[A-Za-z0-9]{16,}\b")),
    ("api-key-gh", re.compile(r"\b" + "ghp" + r"_[A-Za-z0-9]{16,}\b")),
    ("api-key-google", re.compile(r"\b" + "AIza" + r"[A-Za-z0-9_-]{20,}\b")),
    (
        "local-win-user-path",
        re.compile(r"(?i)[A-Z]:\\Users\\(?!Public\b|Default\b|<[^>]+>|user\b|username\b|yourname\b)[A-Za-z0-9._-]+\\"),
    ),
)


def _active_leak_patterns() -> list[tuple[str, re.Pattern[str]]]:
    patterns = list(_LEAK_PATTERNS)
    extra_raw = os.environ.get("SUBFLOW_EXTRA_LEAK_PATTERNS", "").strip()
    if extra_raw:
        for idx, token in enumerate(t.strip() for t in extra_raw.split(";") if t.strip()):
            patterns.append((f"extra-{idx}", re.compile(re.escape(token), re.IGNORECASE)))
    return patterns

# Files whose unit tests intentionally contain synthetic fake secret strings for redaction tests
_SECRET_TEST_ALLOWLIST = frozenset({
    "tests/test_desktop_maintenance.py",
    "tests/test_oss_export.py",
})


def _is_text_candidate(path: Path) -> bool:
    if path.name in {"LICENSE", "CODEOWNERS", "MANIFEST.in", ".gitignore"}:
        return True
    return path.suffix.lower() in TEXT_EXTENSIONS


def audit_directory_for_leaks(root: Path) -> list[str]:
    """Scan an exported directory tree for forbidden secret files, keys, or personal paths."""
    root = Path(root).resolve()
    findings: list[str] = []

    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if rel.startswith(".git/") or rel == ".git":
            continue
        if path.is_dir():
            if path.name in {".venv", ".asr_work", "chroma_db", "__pycache__", "node_modules"}:
                findings.append(f"forbidden directory: {rel}")
            continue

        if path.name in FORBIDDEN_FILENAMES or path.suffix.lower() == ".log":
            findings.append(f"forbidden file: {rel}")
            continue

        if not _is_text_candidate(path):
            continue

        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError as exc:
            findings.append(f"unreadable file {rel}: {exc}")
            continue

        active_patterns = _active_leak_patterns()
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, pattern in active_patterns:
                if (label.startswith("api-key-") or label == "local-win-user-path") and rel in _SECRET_TEST_ALLOWLIST:
                    continue
                if pattern.search(line):
                    findings.append(f"{rel}:{lineno}: matched leak rule '{label}'")

    return findings


def _read_project_version(repo_root: Path) -> str:
    pyproject = repo_root / "pyproject.toml"
    if pyproject.is_file():
        m = re.search(r'(?m)^\s*version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8", errors="ignore"))
        if m:
            return m.group(1).strip()
    return "0.0.0"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _is_excluded_from_windows_user_zip(rel: str) -> bool:
    if rel in WINDOWS_USER_ZIP_EXCLUDED_EXACT:
        return True
    if any(rel.startswith(prefix) for prefix in WINDOWS_USER_ZIP_EXCLUDED_PREFIXES):
        return True
    return bool(rel.startswith("scripts/") and rel.endswith(".sh"))


def _zip_directory(
    source_dir: Path,
    zip_path: Path,
    *,
    extra_files: dict[str, Path] | None = None,
    exclude_predicate: Any = None,
) -> None:
    tmp_zip = zip_path.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(source_dir.rglob("*")):
            if file_path.is_dir():
                continue
            rel = file_path.relative_to(source_dir).as_posix()
            if rel.startswith(".git/") or rel == ".git":
                continue
            if exclude_predicate is not None and exclude_predicate(rel):
                continue
            zf.write(file_path, arcname=rel)
        if extra_files:
            for arcname, host_path in extra_files.items():
                if host_path.is_file():
                    zf.write(host_path, arcname=arcname)
    tmp_zip.replace(zip_path)


def _handle_remove_readonly(func: Any, path: str, _exc: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    func(path)


def export_clean_release(
    repo_root: Path,
    output_dir: Path,
    *,
    version: str | None = None,
    include_windows_launcher: bool = True,
    init_git: bool = False,
) -> dict[str, Any]:
    """Export Git HEAD via `git archive`, enforce zero-leak audit, and build release ZIPs + SHA256SUMS."""
    repo_root = Path(repo_root).expanduser().resolve()
    output_dir = Path(output_dir).expanduser().resolve()
    ver = (version or _read_project_version(repo_root)).lstrip("v")

    repo_stage = output_dir / "repo"
    if repo_stage.exists():
        shutil.rmtree(repo_stage, onexc=_handle_remove_readonly)
    repo_stage.mkdir(parents=True, exist_ok=True)

    # 1. Export strictly Git-tracked HEAD snapshot (physically excludes untracked/ignored local secrets)
    archive = subprocess.run(
        ["git", "-C", str(repo_root), "archive", "--format=tar", "HEAD"],
        capture_output=True,
        check=True,
    )
    with tarfile.open(fileobj=io.BytesIO(archive.stdout), mode="r:") as tf:
        tf.extractall(path=repo_stage, filter="data")

    # 2. Prune internal dev planning checklists from public bundle
    for rel in PRUNE_FROM_PUBLIC_EXPORT:
        target = repo_stage / rel
        if target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)

    # 3. Hard zero-leak audit gate
    findings = audit_directory_for_leaks(repo_stage)
    if findings:
        detail = "\n  - ".join(findings[:20])
        raise ValueError(f"OSS leak audit FAILED ({len(findings)} finding(s)):\n  - {detail}")

    # 4. Build source ZIP and optional Windows launcher ZIP
    output_dir.mkdir(parents=True, exist_ok=True)
    source_zip = output_dir / f"SubFlow-Parakeet-v{ver}-source.zip"
    _zip_directory(repo_stage, source_zip)

    created_archives: list[Path] = [source_zip]
    windows_zip_str = ""
    extra_win_files: dict[str, Path] = {}
    desktop_exe = repo_root / "dist" / "SubFlowParakeet.exe"
    if not desktop_exe.is_file():
        desktop_exe = repo_root / "dist" / "SubFlowParakeet-v4.exe"
    if include_windows_launcher and desktop_exe.is_file():
        extra_win_files["SubFlowParakeet.exe"] = desktop_exe
    if extra_win_files:
        windows_zip = output_dir / f"SubFlow-Parakeet-v{ver}-windows.zip"
        _zip_directory(
            repo_stage,
            windows_zip,
            extra_files=extra_win_files,
            exclude_predicate=_is_excluded_from_windows_user_zip,
        )
        created_archives.append(windows_zip)
        windows_zip_str = str(windows_zip)

    # 5. Write SHA256SUMS.txt
    sums_lines = [f"{_sha256_file(p)}  {p.name}" for p in created_archives]
    sums_file = output_dir / "SHA256SUMS.txt"
    sums_file.write_text("\n".join(sums_lines) + "\n", encoding="utf-8")

    # 6. Optionally initialize a clean single-commit `main` repo ready for `git push`
    if init_git:
        git_env = dict(os.environ)
        subprocess.run(["git", "init", "-b", "main"], cwd=repo_stage, check=True, capture_output=True, env=git_env)
        subprocess.run(["git", "add", "."], cwd=repo_stage, check=True, capture_output=True, env=git_env)
        commit_cmd = ["git", "commit", "-m", f"chore: initial open-source release v{ver}"]
        res = subprocess.run(commit_cmd, cwd=repo_stage, capture_output=True, text=True, env=git_env, check=False)
        if res.returncode != 0:
            # Fallback author identity for CI/fresh machines without global git user.name/email
            subprocess.run(
                [
                    "git",
                    "-c", "user.name=SubFlow Parakeet",
                    "-c", "user.email=release@subflow-parakeet.local",
                    "commit",
                    "-m", f"chore: initial open-source release v{ver}",
                ],
                cwd=repo_stage,
                check=True,
                capture_output=True,
                env=git_env,
            )

    return {
        "ok": True,
        "version": ver,
        "leak_findings": 0,
        "repo_dir": str(repo_stage),
        "source_zip": str(source_zip),
        "windows_zip": windows_zip_str,
        "sha256sums": str(sums_file),
        "git_initialized": bool(init_git),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="export_oss_release.py",
        description="Audit and export a clean, zero-leak GitHub open-source repository & Release archive",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("dist") / "oss-release",
        help="Output directory for clean repo staging and release ZIPs",
    )
    parser.add_argument("--version", default=None, help="Override version string (defaults to pyproject.toml)")
    parser.add_argument("--init-git", action="store_true", help="Initialize a clean 1-commit `main` branch in <output-dir>/repo")
    parser.add_argument("--no-windows-bundle", action="store_true", help="Skip building the Windows prebuilt-launcher ZIP")
    parser.add_argument("--audit-only", action="store_true", help="Only run leak audit against a temporary git archive export")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    if args.audit_only:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "stage"
            stage.mkdir()
            archive = subprocess.run(
                ["git", "-C", str(repo_root), "archive", "--format=tar", "HEAD"],
                capture_output=True,
                check=True,
            )
            with tarfile.open(fileobj=io.BytesIO(archive.stdout), mode="r:") as tf:
                tf.extractall(path=stage, filter="data")
            for rel in PRUNE_FROM_PUBLIC_EXPORT:
                target = stage / rel
                if target.is_file():
                    target.unlink()
                elif target.is_dir():
                    shutil.rmtree(target)
            findings = audit_directory_for_leaks(stage)
            if findings:
                print(json.dumps({"ok": False, "findings": findings}, ensure_ascii=False, indent=2), file=sys.stderr)
                return 1
            print(json.dumps({"ok": True, "findings": []}, ensure_ascii=False, indent=2))
            return 0

    try:
        result = export_clean_release(
            repo_root,
            args.output_dir,
            version=args.version,
            include_windows_launcher=not args.no_windows_bundle,
            init_git=args.init_git,
        )
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
