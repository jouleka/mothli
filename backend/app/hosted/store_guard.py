"""What the purchase route and the plan sheet may spend of the app stores (ADR 0058).

``POST /api/billing/store/purchases`` asks a store about whatever reference a signed-in app
sends, so a reader (or a script holding a reader's session) could make the server ask the
stores without end. Four bounds, all in this process's memory (the web runs as one process:
``deploy/compose.yaml``), and every one answered with a refusal that finishes nothing in the
app, which keeps the purchase and sends it again:

- per account, ``claims`` requests in ``claims_seconds`` (20 in 10 minutes: the app's quiet
  retries are 5 in about 8 minutes for a purchase, plus one sending at each launch): ``429``;
- per account, ``unverified`` distinct references no store has vouched for in
  ``unverified_seconds`` (10 in an hour). A reference a store answered for is forgotten at once,
  and one already counted may be sent again, so a real purchase is never held back by its own
  retries: ``429``;
- for everyone together, ``lookups`` purchases put to the stores in ``lookups_seconds`` (60 a
  minute): ``503``. This is what keeps the regular check's own calls (``app.hosted.store_check``,
  another process with its own clients and connections) well inside the stores' quotas whatever
  is sent here;
- at most ``in_flight`` conversations with a store at once, the plan sheet's asking again
  included, so a slow store holds that many of the server's threads and no more: ``503`` for a
  purchase; the plan sheet is answered from what is stored.

And one pause: when the plan sheet's asking again finds a store unreachable, nobody's plan sheet
asks that store for ``pause_seconds``; the plan is answered from what is stored, at once, and the
regular check goes on asking.

Nothing here holds a reference: an account's unverified references are kept as SHA-256 digests.
"""

from __future__ import annotations

import hashlib
import math
import threading
import time
import uuid
from collections import deque


def digest_of(store: str, reference: str) -> bytes:
    return hashlib.sha256(f"{store}:{reference}".encode("utf-8", "surrogatepass")).digest()


class StoreGuard:
    def __init__(self, *, claims: int = 20, claims_seconds: float = 600,
                 unverified: int = 10, unverified_seconds: float = 3600,
                 lookups: int = 60, lookups_seconds: float = 60, in_flight: int = 8,
                 pause_seconds: float = 300, accounts: int = 10_000,
                 clock=time.monotonic) -> None:
        self._claims_cap, self._claims_seconds = claims, claims_seconds
        self._unverified_cap, self._unverified_seconds = unverified, unverified_seconds
        self._lookups_cap, self._lookups_seconds = lookups, lookups_seconds
        self._pause_seconds = pause_seconds
        self._accounts = accounts
        self._clock = clock
        self._lock = threading.Lock()
        self._claims: dict[uuid.UUID, deque[float]] = {}
        self._unverified: dict[uuid.UUID, dict[bytes, float]] = {}
        self._lookups: deque[float] = deque()
        self._slots = threading.BoundedSemaphore(in_flight)
        self._paused: dict[str, float] = {}

    @staticmethod
    def _wait(until: float, now: float) -> int:
        return max(1, math.ceil(until - now))

    def _sweep(self, now: float) -> None:
        """Forget accounts with nothing left to count, once there are many (under the lock)."""
        if len(self._claims) > self._accounts:
            for owner in [owner for owner, times in self._claims.items()
                          if not times or times[-1] + self._claims_seconds <= now]:
                del self._claims[owner]
        if len(self._unverified) > self._accounts:
            for owner in [owner for owner, seen in self._unverified.items()
                          if all(at + self._unverified_seconds <= now for at in seen.values())]:
                del self._unverified[owner]

    def claim(self, owner: uuid.UUID) -> int | None:
        """Count one request of ``owner``'s; or the seconds to wait when it is one too many
        (which is not counted, so waiting is enough)."""
        with self._lock:
            now = self._clock()
            self._sweep(now)
            times = self._claims.setdefault(owner, deque())
            while times and times[0] + self._claims_seconds <= now:
                times.popleft()
            if len(times) >= self._claims_cap:
                return self._wait(times[0] + self._claims_seconds, now)
            times.append(now)
            return None

    def reference(self, owner: uuid.UUID, digest: bytes) -> int | None:
        """Count a reference no store has vouched for yet among ``owner``'s; or the seconds to
        wait when it would be one distinct reference too many."""
        with self._lock:
            now = self._clock()
            seen = self._unverified.setdefault(owner, {})
            for old in [key for key, at in seen.items()
                        if at + self._unverified_seconds <= now]:
                del seen[old]
            if digest in seen:
                return None
            if len(seen) >= self._unverified_cap:
                return self._wait(min(seen.values()) + self._unverified_seconds, now)
            seen[digest] = now
            return None

    def verified(self, owner: uuid.UUID, digest: bytes) -> None:
        """A store answered for the reference: it no longer counts."""
        with self._lock:
            seen = self._unverified.get(owner)
            if seen is not None:
                seen.pop(digest, None)
                if not seen:
                    del self._unverified[owner]

    def look_up(self) -> int | None:
        """Count one purchase put to a store, for everyone together; or the seconds to wait."""
        with self._lock:
            now = self._clock()
            while self._lookups and self._lookups[0] + self._lookups_seconds <= now:
                self._lookups.popleft()
            if len(self._lookups) >= self._lookups_cap:
                return self._wait(self._lookups[0] + self._lookups_seconds, now)
            self._lookups.append(now)
            return None

    def enter(self) -> bool:
        """Take one of the places for a conversation with a store, without waiting; ``leave``
        gives it back."""
        return self._slots.acquire(blocking=False)

    def leave(self) -> None:
        self._slots.release()

    def pause(self, provider: str) -> None:
        with self._lock:
            self._paused[provider] = self._clock() + self._pause_seconds

    def paused(self, provider: str) -> bool:
        with self._lock:
            until = self._paused.get(provider)
            if until is None:
                return False
            if until <= self._clock():
                del self._paused[provider]
                return False
            return True
