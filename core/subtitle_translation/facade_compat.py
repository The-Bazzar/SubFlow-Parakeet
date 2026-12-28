"""Thin compatibility lookup for monkeypatchable symbols re-exported by facade modules."""

from __future__ import annotations

import sys
from typing import TypeVar

T = TypeVar("T")


def resolve_module_compat(module_name: str, name: str, current: T, original: T) -> T:
    """Resolve a symbol while honoring monkeypatches on either the defining module or a facade module.

    - If the defining submodule's own binding was patched (`current is not original`), prefer `current`.
    - Otherwise, if `module_name` is already loaded and its re-exported binding was patched
      (`facade_val is not original`), return the patched facade attribute.
    - When submodules are imported standalone without loading the facade, return `current` directly
      with zero circular-import cost.
    """
    if current is not original:
        return current
    facade = sys.modules.get(module_name)
    if facade is None:
        return current
    facade_val = getattr(facade, name, original)
    if facade_val is not original:
        return facade_val
    return current


def resolve_compat(name: str, current: T, original: T) -> T:
    """Resolve a symbol while honoring monkeypatches on the defining module or translate facade."""
    resolved = resolve_module_compat("subtitle_translation.translate_cli", name, current, original)
    if resolved is not original:
        return resolved
    return resolve_module_compat("translate_srt", name, current, original)

