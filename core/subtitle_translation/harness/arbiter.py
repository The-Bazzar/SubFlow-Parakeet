"""Thin CLI and compatibility facade for harness verification gates and bundle import."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from ..process import capture_command
from .bundle_import import ImportedHarnessBundle, import_verified_bundle, write_translated_metadata
from .bundle_verify import (
    _derive_whole_translation,
    _looks_like_placeholder,
    _parse_part_selection,
    _validate_metadata_output,
    _validate_part_output,
    _verify_bundle_detailed,
    extract_part_tail_context,
    inspect_partial_bundle,
    run_verify_bundle,
)
from .inspect_frame import (
    DEFAULT_MAX_INSPECT_FRAMES,
    INSPECT_FRAME_TIMEOUT_SECONDS,
    _parse_crop_spec,
    build_inspect_frame_filter,
    run_inspect_frame,
)
from .lint import MAX_REPORTED_ERRORS, lint_bundle_deliverables, lint_english_source
from .review_gate import (
    _build_frozen_transcript,
    _chapters_from_manifest,
    _parse_source_review_submission,
    _units_from_manifest,
    _write_sentence_parts,
    prepare_skipped_knowledge_sentences,
    run_commit_review,
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="subtitle-translation _harness-tool")
    subparsers = parser.add_subparsers(dest="action", required=True)
    commit_sub = subparsers.add_parser("commit-review")
    commit_sub.add_argument("--job-dir", required=True)
    verify_sub = subparsers.add_parser("verify-bundle")
    verify_sub.add_argument("--job-dir", required=True)
    verify_sub.add_argument(
        "--parts",
        default=None,
        help="Optional 1-based part selector (e.g. '1-5' or '1,2,3') for batch validation",
    )
    inspect_sub = subparsers.add_parser("inspect-frame")
    inspect_sub.add_argument("--job-dir", required=True)
    inspect_sub.add_argument("--at", type=float, required=True)
    inspect_sub.add_argument("--crop", default=None)
    args = parser.parse_args(argv)
    job_dir = Path(args.job_dir).expanduser().resolve()
    if args.action == "commit-review":
        result = run_commit_review(job_dir)
    elif args.action == "verify-bundle":
        result = run_verify_bundle(job_dir, parts=args.parts)
    else:
        result = run_inspect_frame(job_dir, at=args.at, crop=args.crop)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


__all__ = [
    "DEFAULT_MAX_INSPECT_FRAMES",
    "INSPECT_FRAME_TIMEOUT_SECONDS",
    "ImportedHarnessBundle",
    "MAX_REPORTED_ERRORS",
    "_build_frozen_transcript",
    "_chapters_from_manifest",
    "_derive_whole_translation",
    "_looks_like_placeholder",
    "_parse_crop_spec",
    "_parse_part_selection",
    "_parse_source_review_submission",
    "_units_from_manifest",
    "_validate_metadata_output",
    "_validate_part_output",
    "_verify_bundle_detailed",
    "_write_sentence_parts",
    "build_inspect_frame_filter",
    "capture_command",
    "extract_part_tail_context",
    "import_verified_bundle",
    "inspect_partial_bundle",
    "lint_bundle_deliverables",
    "lint_english_source",
    "main",
    "prepare_skipped_knowledge_sentences",
    "run_commit_review",
    "run_inspect_frame",
    "run_verify_bundle",
    "write_translated_metadata",
]
