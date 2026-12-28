"""Compatibility alias for `subtitle_translation.batch.cache`."""

import sys

from subtitle_translation.batch import cache as _impl

sys.modules[__name__] = _impl
