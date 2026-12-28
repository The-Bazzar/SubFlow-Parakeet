"""Compatibility alias for `subtitle_translation.batch.scheduler`."""

import sys

from subtitle_translation.batch import scheduler as _impl

sys.modules[__name__] = _impl
