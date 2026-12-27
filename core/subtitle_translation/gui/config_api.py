"""Thin compatibility facade for GUI configuration management and environment diagnostics."""

from __future__ import annotations

from .config_files import (
    CONFIG_FILES,
    _resolve_config_file_path,
    list_config_files,
    load_providers,
    read_config_file,
    reset_config_file,
    save_providers,
    validate_providers,
    write_config_file,
)
from .env_inspector import (
    _probe_binary_version,
    _resolve_active_model_summary,
    _resolve_ffprobe,
    inspect_environment,
)
from .env_schema import (
    BOOLEAN_KEYS,
    ENV_LINE_RE,
    NON_NEGATIVE_INT_KEYS,
    POSITIVE_INT_KEYS,
    SECRET_MARKERS,
    SECTION_HEADER_RE,
    SELECT_OPTIONS,
    _field_type,
    _format_env_value,
    _merge_env_text,
    _parse_env_example,
    _read_example_text,
    is_placeholder_secret,
    is_secret_key,
    load_env_schema_and_values,
    save_env_values,
    sync_missing_env_keys,
    validate_env_updates,
)
from .model_discovery import fetch_provider_models


__all__ = [
    "BOOLEAN_KEYS",
    "CONFIG_FILES",
    "ENV_LINE_RE",
    "NON_NEGATIVE_INT_KEYS",
    "POSITIVE_INT_KEYS",
    "SECRET_MARKERS",
    "SECTION_HEADER_RE",
    "SELECT_OPTIONS",
    "_field_type",
    "_format_env_value",
    "_merge_env_text",
    "_parse_env_example",
    "_probe_binary_version",
    "_read_example_text",
    "_resolve_active_model_summary",
    "_resolve_config_file_path",
    "_resolve_ffprobe",
    "fetch_provider_models",
    "inspect_environment",
    "is_placeholder_secret",
    "is_secret_key",
    "list_config_files",
    "load_env_schema_and_values",
    "load_providers",
    "read_config_file",
    "reset_config_file",
    "save_env_values",
    "save_providers",
    "sync_missing_env_keys",
    "validate_env_updates",
    "validate_providers",
    "write_config_file",
]
