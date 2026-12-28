"""Compatibility alias for `subtitle_translation.whisper_worker`."""

import sys

from subtitle_translation import whisper_worker as _impl

sys.modules[__name__] = _impl
