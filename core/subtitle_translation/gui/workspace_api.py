"""Thin compatibility facade for workspace browsing, subtitle editing, artifacts, and media helpers."""

from __future__ import annotations

from .artifact_media import (
    MAX_ARTIFACT_BYTES,
    _artifact_policy,
    ffmpeg_preview_command,
    native_dialog_available,
    open_in_file_manager,
    open_native_dialog,
    read_artifact,
    resolve_media_path,
    write_artifact,
)
from .project_scanner import (
    MEDIA_EXTS,
    MIME_OVERRIDES,
    SKIP_SCAN_DIRS,
    VIDEO_EXTS,
    ConflictError,
    _classify_project_dir,
    _iso_mtime,
    _windows_drives,
    list_directory,
    scan_projects,
)
from .subtitle_studio import (
    _ass_color_to_css,
    _fast_iso_lang,
    _find_primary_bilingual_ass,
    _resolve_language_pair_fast,
    _resolve_template_path,
    _validate_completed_translation_fast,
    load_subtitle_document,
    parse_ass_styles,
    save_subtitle_document,
    validate_subtitle_patches,
)


__all__ = [
    "ConflictError",
    "MAX_ARTIFACT_BYTES",
    "MEDIA_EXTS",
    "MIME_OVERRIDES",
    "SKIP_SCAN_DIRS",
    "VIDEO_EXTS",
    "_artifact_policy",
    "_ass_color_to_css",
    "_classify_project_dir",
    "_fast_iso_lang",
    "_find_primary_bilingual_ass",
    "_iso_mtime",
    "_resolve_language_pair_fast",
    "_resolve_template_path",
    "_validate_completed_translation_fast",
    "_windows_drives",
    "ffmpeg_preview_command",
    "list_directory",
    "load_subtitle_document",
    "native_dialog_available",
    "open_in_file_manager",
    "open_native_dialog",
    "parse_ass_styles",
    "read_artifact",
    "resolve_media_path",
    "save_subtitle_document",
    "scan_projects",
    "validate_subtitle_patches",
    "write_artifact",
]
