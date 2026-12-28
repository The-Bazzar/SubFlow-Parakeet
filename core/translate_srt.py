"""Compatibility alias for `subtitle_translation.translate_cli`."""

import sys

from subtitle_translation import translate_cli as _impl

sys.modules[__name__] = _impl
