"""Validate relative repository file references in AGENTS.md, PARAKEET-README.md, and DISCIPLINE.md."""

from __future__ import annotations

import argparse
import os
import posixpath
import re
import sys
from pathlib import Path, PurePosixPath

DEFAULT_DOCS: tuple[str, ...] = (
    "README.md",
    "README_EN.md",
    "CONTRIBUTING.md",
    "docs/ARCHITECTURE.md",
    "AGENTS.md",
    "PARAKEET-README.md",
    "DISCIPLINE.md",
)

# Match explicit slash-separated repo paths (e.g. docs/v2.1-architecture.md, scripts/setup.ps1)
_PATH_REF_RE = re.compile(
    r"(?<![A-Za-z0-9_./\\:-])"
    r"(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+"
    r"\.(?:md|py|pyw|ps1|sh|bat|toml|yaml|yml|json|txt|qml|example)"
    r"(?![A-Za-z0-9_/\\-]|\.[A-Za-z0-9_])",
    re.IGNORECASE,
)
_NON_REPO_PATH_RE = re.compile(r"(?:[A-Za-z][A-Za-z0-9+.-]*://|[A-Za-z]:[\\/])[^\s`<>()\[\]\"']+")
_POSIX_ABS_RE = re.compile(r"(?<![A-Za-z0-9_.-])/(?:[A-Za-z0-9_.~-]+/)+[A-Za-z0-9_.-]+")
_INLINE_LINK_LABEL_RE = re.compile(r"\[(?:\\.|[^\[\]\\])*\](?=\()")

# Known example/illustrative or local runtime paths documented in prose rather than checked into Git
_IGNORED_PREFIXES: tuple[str, ...] = (
    "path/to/",
    ".venv/",
    ".asr_work/",
    "refs/",
    "api/",
    "out/",
    "input/",
    "work/",
    "runtime.",
)
_IGNORED_EXACT: frozenset[str] = frozenset({
    "generation/execution.json",
    "docs/superpowers/specs/2026-08-21-python-cli-rewrite-design.md",
})


def _exact_case_exists(root: Path, rel_posix: str) -> bool:
    """Verify a relative POSIX path exists on disk with exact filename casing (works on Windows NTFS)."""
    parts = [p for p in PurePosixPath(rel_posix).parts if p not in ("", ".")]
    current = root
    for part in parts:
        if not current.is_dir():
            return False
        try:
            entries = os.listdir(current)
        except OSError:
            return False
        if part not in entries:
            return False
        current = current / part
    return current.is_file()


def check_docs(root: Path, doc_names: tuple[str, ...] = DEFAULT_DOCS) -> tuple[int, int, list[str]]:
    """Return (checked_doc_count, checked_reference_count, error_lines)."""
    root = root.resolve()
    errors: list[str] = []
    doc_count = 0
    ref_count = 0

    for doc_name in doc_names:
        doc_path = root / doc_name
        if not doc_path.is_file():
            continue
        doc_count += 1
        try:
            text = doc_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as err:
            errors.append(f"{doc_name}: cannot read UTF-8 file: {err}")
            continue

        in_fence = False
        for lineno, raw_line in enumerate(text.splitlines(), 1):
            stripped = raw_line.strip()
            if stripped.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            cleaned = _INLINE_LINK_LABEL_RE.sub(" ", raw_line)
            cleaned = _NON_REPO_PATH_RE.sub(" ", cleaned)
            cleaned = _POSIX_ABS_RE.sub(" ", cleaned)

            for match in _PATH_REF_RE.finditer(cleaned):
                ref = match.group()
                if "*" in ref or "<" in ref or ">" in ref:
                    continue
                first_seg = ref.split("/", 1)[0]
                if first_seg.startswith(".") and first_seg not in {".github", ".agents"}:
                    continue
                target = posixpath.normpath(posixpath.join(str(PurePosixPath(doc_name).parent), ref))
                if target in _IGNORED_EXACT or any(target.startswith(p) for p in _IGNORED_PREFIXES):
                    continue
                ref_count += 1
                prefix = f"{doc_name}:{lineno}: {ref}:"
                if target == ".." or target.startswith("../"):
                    errors.append(f"{prefix} resolves outside repository")
                elif not _exact_case_exists(root, target):
                    errors.append(f"{prefix} missing or case-mismatch at {target}")

    return doc_count, ref_count, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="Repository root")
    args = parser.parse_args(argv)
    docs, refs, errors = check_docs(args.root)
    if errors:
        print("Repository doc path check FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  {err}", file=sys.stderr)
        return 1
    print(f"Repository doc path check passed: {docs} doc(s), {refs} relative path reference(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
