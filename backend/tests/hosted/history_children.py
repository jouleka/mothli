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
