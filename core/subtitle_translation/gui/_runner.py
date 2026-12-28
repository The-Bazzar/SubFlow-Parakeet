"""Isolated child runner bridging Windows SIGBREAK to active SIGINT handlers."""

from __future__ import annotations

import os
import signal
import sys
from collections.abc import Sequence


def _forward_break_to_sigint(_signum, frame) -> None:
    handler = signal.getsignal(signal.SIGINT)
    if callable(handler):
        handler(signal.SIGINT, frame)
        return
    if handler == signal.SIG_IGN:
        return
    raise KeyboardInterrupt


def install_windows_break_bridge() -> None:
    sigbreak = getattr(signal, "SIGBREAK", None)
    if os.name == "nt" and sigbreak is not None:
        signal.signal(sigbreak, _forward_break_to_sigint)


def main(argv: Sequence[str] | None = None) -> int:
    install_windows_break_bridge()
    from subtitle_translation import cli

    args = list(sys.argv[1:] if argv is None else argv)
    try:
        return int(cli.main(args) or 0)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
