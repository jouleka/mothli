"""Asking the passage index (ADR 0060 sections 3 and 7): the in-book reply's lookup.

``passage_hits`` embeds a question and asks the door, as the reader, for the windows of their
books closest to it in meaning among the windows they have read in full. It answers positions only
(book, chapter, start, end), never text: the text is cut later from the reader's own copy and
checked again against what they have read (E3, E4).

Two kinds of empty answer are kept apart, so a reply falls back to today's search cleanly either
way: ``None`` when none of the books has a finished chapter in its index (nothing was asked of the
model or the door), and ``[]`` when the index answered and no read window came back.

Imported only while ``HOSTED_PASSAGE_SEARCH`` is on (``routes._passages`` and the app's start):
with the switch off, neither this module nor the model's libraries are loaded.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

from app.hosted.companion import OwnerBoundAdapter, as_uuid
from app.hosted.tenant.models import OwnerId
from app.passage_embedder import embedder_for
from app.passage_models import passage_model
from app.retrieval_passages import PASSAGE_INDEX_VERSION

# The door answers at most this many rows.
MOST = 60
# How many windows an in-book reply asks the door for (ADR 0060 section 7).
REPLY_WANT = 6
# Each of the door's two short transactions gives up after this long: a reply waits far less
# than this for its lookup, and a lookup left behind should not hold its connection long.
STATEMENT_TIMEOUT_MS = 2000

logger = logging.getLogger("mothli.passage_index")


@dataclass(frozen=True, slots=True)
class PassageHit:
    book_id: str
    atom: int
    start: int
    end: int
    distance: float


def _halfvec(vector) -> str:
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"


def _time_limit(conn) -> None:
    conn.execute("SELECT set_config('statement_timeout', %s, true)", (str(STATEMENT_TIMEOUT_MS),))


class PassageIndexDoor(OwnerBoundAdapter):
    """The reader's two ways into the index, through the tenant role (EXECUTE only)."""

    __slots__ = ()

    def finished_chapters(self, books, *, windows: str, model: str) -> dict[str, dict[int, int]]:
        """{book: {chapter: length}} for the finished chapters of each of these books' sets;
        ``books`` None means every live book of the reader's. A book with none is absent."""
        ids = None if books is None else [as_uuid(book) for book in books]
        with self._transaction() as conn:
            _time_limit(conn)
            rows = conn.execute(
                "SELECT book_id,atom,length FROM public.passage_shelf(%s::uuid[],%s,%s)",
                (ids, windows, model)).fetchall()
        shelf: dict[str, dict[int, int]] = {}
        for row in rows:
            shelf.setdefault(str(row["book_id"]), {})[row["atom"]] = row["length"]
        return shelf

    def nearest(self, books, meaning, *, windows: str, model: str, want: int) -> list[PassageHit]:
        """The door's rows for this question's numbers, closest first, at most ``want``."""
        ids = None if books is None else [as_uuid(book) for book in books]
        with self._transaction() as conn:
            _time_limit(conn)
            rows = conn.execute(
                "SELECT book_id,atom,start_offset,end_offset,distance"
                " FROM public.passage_door(%s::uuid[],%s,%s,%s::halfvec,%s)",
                (ids, windows, model, _halfvec(meaning), int(want))).fetchall()
        return [PassageHit(str(row["book_id"]), row["atom"], row["start_offset"],
                           row["end_offset"], float(row["distance"])) for row in rows]


def passage_hits(tenant_dsn: str, owner_id: OwnerId, books, question: str, limit: int, *,
                 settings, embedder=None) -> list[tuple[str, int, int, int]] | None:
    """The windows of the reader's ``books`` (a list of book ids, or None for every live book)
    closest in meaning to ``question``, among those they have read in full, closest first, at
    most ``limit`` (and at most ``MOST``): ``(book_id, chapter, start, end)``, offsets in the
    chapter's text with spaces collapsed, as the read map counts.

    ``None`` when none of the books has a finished chapter in its index: the question is not
    embedded and the door is not asked. ``[]`` when the index answered with nothing. Raises
    what the database or the model raises; the caller falls back to today's search then too.
    ``embedder`` is the model (loaded once per process for questions when None, which needs
    ``HOSTED_PASSAGE_SEARCH``)."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        return []
    model = passage_model(settings.passage_model)
    door = PassageIndexDoor(tenant_dsn, owner_id)
    if not door.finished_chapters(books, windows=PASSAGE_INDEX_VERSION, model=model.identity):
        return None
    embedder = embedder or embedder_for(settings, "question")
    if embedder.identity != model.identity:
        raise RuntimeError("the loaded model is not the configured one")
    meaning = embedder.embed_question(question)
    hits = door.nearest(books, meaning, windows=PASSAGE_INDEX_VERSION, model=model.identity,
                        want=min(limit, MOST))
    return [(hit.book_id, hit.atom, hit.start, hit.end) for hit in hits]


def reply_passages(tenant_dsn: str, owner_id: OwnerId, book_id: str, *, settings, embedder=None):
    """The in-book reply's lookup for one reader's book (``stream_read_prefix(passages=...)``):
    called with the search text, it returns ``passage_hits`` for that book alone, ``REPLY_WANT``
    at most. The reply runs it beside its own work and cuts and checks every row again."""
    def lookup(question: str):
        return passage_hits(tenant_dsn, owner_id, [book_id], question, REPLY_WANT,
                            settings=settings, embedder=embedder)
    return lookup


def warm_up(settings) -> threading.Thread:
    """Load the question model in the background at the web process's start, so the first
    question does not wait for it (a question that comes first falls back to today's search
    for that reply). A model that cannot be loaded is logged in one line and tried again by the
    next question."""
    def load() -> None:
        try:
            embedder_for(settings, "question")
        except Exception as exc:
            logger.warning("passage index: the question model could not be loaded (%s)",
                           type(exc).__name__)

    thread = threading.Thread(target=load, name="passage-model-load", daemon=True)
    thread.start()
    return thread
