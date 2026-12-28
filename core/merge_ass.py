"""Compatibility alias for `subtitle_translation.merge_ass`."""

import sys

from subtitle_translation import merge_ass as _impl

sys.modules[__name__] = _impl
