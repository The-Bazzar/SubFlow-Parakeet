"""Batch acquisition, scheduling, caching, and runtime orchestration."""

from __future__ import annotations

import importlib
from typing import Any

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AcquisitionScheduler": (".scheduler", "AcquisitionScheduler"),
    "BatchControl": (".scheduler", "BatchControl"),
    "BatchTask": (".scheduler", "BatchTask"),
    "ResourceLimits": (".scheduler", "ResourceLimits"),
    "TaskState": (".scheduler", "TaskState"),
    "batch_stage_plan": (".runtime", "batch_stage_plan"),
    "main": (".runtime", "main"),
    "resolve_batch_burn": (".runtime", "resolve_batch_burn"),
    "validate_batch_stage_environment": (".runtime", "validate_batch_stage_environment"),
}

__all__ = sorted(_LAZY_EXPORTS)


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    module = importlib.import_module(module_name, __name__)
    return getattr(module, attr_name)
