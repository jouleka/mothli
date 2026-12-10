"""The hosted parse of a history file, in a process of its own (ADR 0059 part 6).

Reading a file is pure Python for up to the whole deadline; in the web process it holds the GIL
and every other reader's request waits behind it (two 8 MiB imports at once raised others' p95 by
about 700 ms). So hosted mode reads it in one worker process, started on first use from a fresh
interpreter (``spawn``: nothing of the web process is copied into it), replaced after
``_TASKS_PER_WORKER`` files so whatever one file left behind does not stay, and killed when it
overruns. The file goes to it and the parsed records come back through the pool's pipe: nothing is
written to disk. Local mode keeps its thread.

``time.monotonic()`` is one clock for every process on the machine (CLOCK_MONOTONIC on Linux,
mach_absolute_time on macOS), so the child keeps the upload's own deadline.
"""

from __future__ import annotations

import asyncio
import multiprocessing
import threading
import time
import weakref
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

from app.history_files import HistoryFileError, ParsedHistory, parse_history_file

_TASKS_PER_WORKER = 50
# How long past the deadline the child is waited for: it checks the clock between pieces of work,
# so a child that has not answered by then is stuck, not finishing.
_GRACE_SECONDS = 2.0

_pool: ProcessPoolExecutor | None = None
_guard = threading.Lock()
# Pools killed because a file overran. Another reader's file queued behind it lost its worker
# through no fault of its own: it is told to try again, not that it could not be read.
_overran: weakref.WeakSet[ProcessPoolExecutor] = weakref.WeakSet()


# What the child runs, named by its module: the child imports ``app.history_files`` and what it
# needs, nothing of the web app.
_parse = parse_history_file


def _the_pool() -> ProcessPoolExecutor:
    global _pool
    with _guard:
        if _pool is None:
            _pool = ProcessPoolExecutor(max_workers=1,
                                        mp_context=multiprocessing.get_context("spawn"),
                                        max_tasks_per_child=_TASKS_PER_WORKER)
        return _pool


def _discard(pool: ProcessPoolExecutor, *, kill: bool, wait: bool = False) -> None:
    """Drop a pool that overran or broke; the next file starts a fresh one. A file still queued
    behind it loses its worker (``BrokenProcessPool``) or its place (cancelled)."""
    global _pool
    with _guard:
        if _pool is pool:
            _pool = None
    if kill:
        # Python 3.14 has ``kill_workers()``; before it the pool's processes are only reachable
        # through its private map. The child is stuck past its deadline, so it is killed outright.
        for process in list((getattr(pool, "_processes", None) or {}).values()):
            process.kill()
    pool.shutdown(wait=wait, cancel_futures=True)


async def parse_apart(blob: bytes, *, max_rows: int, deadline: float) -> ParsedHistory:
    """Parse ``blob`` in the worker process by ``deadline`` (a ``time.monotonic()`` value).
    Raises the parser's own ``HistoryFileError``, ``too_slow`` for a child that overran,
    ``unreadable`` for one that died, and ``history_busy`` for a file that lost its worker or its
    place to another file's overrun; anything else the parse raised comes through as it is."""
    pool = _the_pool()
    try:
        future = pool.submit(_parse, blob, max_rows=max_rows, deadline=deadline)
    except (BrokenProcessPool, RuntimeError):
        # Another file broke or overran this pool between our taking it and submitting.
        _discard(pool, kill=True)
        raise HistoryFileError("history_busy") from None
    try:
        return await asyncio.wait_for(asyncio.wrap_future(future),
                                      max(deadline - time.monotonic(), 0) + _GRACE_SECONDS)
    except TimeoutError:
        _overran.add(pool)
        _discard(pool, kill=True)
        raise HistoryFileError("too_slow") from None
    except BrokenProcessPool:
        _discard(pool, kill=True)
        # A child that died is not told apart from the files queued behind it: each is unreadable.
        raise HistoryFileError("history_busy" if pool in _overran else "unreadable") from None
    except asyncio.CancelledError:
        # The request itself is being cancelled (the reader went away): that goes on as it is.
        if not future.cancelled() or asyncio.current_task().cancelling():
            raise
        # The pool was dropped before this file reached the worker.
        raise HistoryFileError("history_busy") from None


def shut_down() -> None:
    """At the app's shutdown: the worker goes with it."""
    global _pool
    with _guard:
        pool, _pool = _pool, None
    if pool is not None:
        _discard(pool, kill=True, wait=True)
