"""Compatibility alias for `subtitle_translation.batch.runtime`."""

import sys

from subtitle_translation.batch import runtime as _impl

sys.modules[__name__] = _impl
