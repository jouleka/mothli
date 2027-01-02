"""One limit on the connections a web process's two repositories hold at once.

Every signed-in request opens a connection to find its session and another to count itself
against the reader's request limit, and waits in the second for that reader's lock. So a browser
asking for a page of covers at once held a connection per cover: on 2 January 2027 one reader
browsing the free library held every connection PostgreSQL has, and each other request, the
worker's included, was refused on and off for an hour. Past the limit a call now waits its turn.

The app gives its sign-in and tenant repositories one semaphore between them
(``HOSTED_REQUEST_DB_CONNECTIONS``); a repository made without one (tests, the command-line
tools) has no limit. Nothing is reused between calls: a connection is opened and closed exactly
as before. Connections opened elsewhere (the companion's adapters, which have their own limit,
and the few routes that read through a thread) are not counted here.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext

import psycopg


@asynccontextmanager
async def request_connection(dsn: str, slots: asyncio.Semaphore | None,
                             **kwargs) -> AsyncIterator[psycopg.AsyncConnection]:
    """``psycopg.AsyncConnection.connect`` as a block, entered once ``slots`` has room."""
    async with slots or nullcontext():
        async with await psycopg.AsyncConnection.connect(dsn, **kwargs) as conn:
            yield conn
