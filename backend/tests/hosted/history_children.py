"""Stand-ins for the hosted parse's child (``app.hosted.tenant.history_parsing._parse``), at module
level so the pool can name them to its spawned process."""

from __future__ import annotations

import os
import time

from app.history_files import ParsedHistory


def crash(_blob: bytes, *, max_rows: int, deadline: float) -> ParsedHistory:
    os._exit(9)


def hang(_blob: bytes, *, max_rows: int, deadline: float) -> ParsedHistory:
    time.sleep(3600)
    raise AssertionError("a hung child was not killed")


def whose(_blob: bytes, *, max_rows: int, deadline: float) -> ParsedHistory:
    return ParsedHistory(str(os.getpid()), (), ())


def stuck_or_whose(blob: bytes, *, max_rows: int, deadline: float) -> ParsedHistory:
    """Stuck on a file that says so; any other is answered at once."""
    if blob == b"stuck":
        hang(blob, max_rows=max_rows, deadline=deadline)
    return whose(blob, max_rows=max_rows, deadline=deadline)
