"""The gate in front of Mothli (ADR 0045 step 5, sections 1, 6 and 9; ADR 0046).

Reading is free; all of Mothli (the chat in a book, the home chat, the cast, a person's card,
"Story so far", what Mothli has said) needs the plan, from the first question. Where a reader
stands is ``reader_plan_state``'s alone (``SpendStore.plan``): the routes, the spend check, the
session and the worker all read it, so they cannot disagree.

The gate only says yes or no. It runs before a gated route opens the reader's catalog, source,
search or story memory and before anything is reserved; it never changes what is read, searched
or sent. A reader who is not paying is answered ``402`` with ``{"detail": {"code":
"mothli_plan", "why": null | "plan"}}``, the shape of the app's other coded refusals: ``null``
for a new reader (never had a plan or a gift), ``plan`` for one whose plan stopped; the screens
choose the words by why. It depends on the reader's own row alone, never on a book or on another
reader.

The free taste (ADR 0066), while ``HOSTED_FREE_TASTE`` is on: a ``new`` reader may choose one
book, once, whose first three chapters the cast, the cards and the story so far then show. This
module reads and writes that choice (``reader_tastes``); which routes it opens is the routes'.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException

from app.hosted.companion import OwnerBoundAdapter
from app.hosted.companion.spend import MOTHLI_PLAN, SpendStore, spend_limits
from app.hosted.tenant.models import OwnerId


def standing(dsn: str, owner_id: OwnerId) -> dict:
    """What the screens are told about the reader: ``state`` (``new``, ``paying`` or ``ended``)
    and ``why`` (``plan`` when ended, else None). No date, no amount, no count; the plan's dates
    and kind are ``GET /api/billing/plan``'s."""
    plan = SpendStore(dsn, owner_id).plan()
    return {"state": plan["state"], "why": plan["why"]}


def refusal(why: str | None) -> HTTPException:
    """The gate's answer to a reader who is not paying."""
    return HTTPException(402, {"code": MOTHLI_PLAN, "why": why})


def taste(dsn: str, owner_id: OwnerId) -> dict:
    """The reader's free taste: ``book_id``, and ``through``, the last chapter of that book it
    shows. Both None before they have chosen."""
    return _Tastes(dsn, owner_id).held()


def start_taste(dsn: str, owner_id: OwnerId, book_id: str, through: int) -> dict:
    """Choose the book, once: the first choice holds, whichever device made it, and is what is
    returned. The tenant role may add this row and never change or remove it."""
    return _Tastes(dsn, owner_id).start(book_id, through)


def warm_up_over(dsn: str, owner_id: OwnerId, joined: datetime | None) -> bool:
    """Whether the claim (``app.hosted.jobs.background_held``) would do no more background work
    for this new reader: the warm-up's days, chapters or money are used up. The same three
    counts; when they ``joined`` comes from the sign-in role, the tenant role reading no
    ``users``."""
    return _Tastes(dsn, owner_id).warm_up_over(joined)


class _Tastes(OwnerBoundAdapter):
    __slots__ = ()

    def warm_up_over(self, joined: datetime | None) -> bool:
        limits = spend_limits()
        with self._transaction() as conn:
            return conn.execute(
                "SELECT COALESCE(%(joined)s<=now()-make_interval(days=>%(days)s::integer),true)"
                " OR (SELECT COALESCE(sum(usd),0) FROM public.cost_ledger"
                "     WHERE owner_id=%(owner)s AND background)"
                "  + (SELECT COALESCE(sum(reserved_usd),0) FROM public.cost_reservations"
                "     WHERE owner_id=%(owner)s AND background AND state='reserved')>=%(notes)s"
                " OR (SELECT count(*) FROM public.jobs WHERE owner_id=%(owner)s"
                "     AND kind='story_memory' AND payload_metadata @> '{\"published\":true}'::jsonb)"
                "  >=%(chapters)s AS over",
                {"joined": joined, "owner": self._owner.value, "days": limits.warmup_days,
                 "notes": limits.warmup_notes_usd, "chapters": limits.warmup_new_chapters},
            ).fetchone()["over"]

    def held(self) -> dict:
        with self._transaction() as conn:
            return self._read(conn)

    def start(self, book_id: str, through: int) -> dict:
        with self._transaction() as conn:
            conn.execute("INSERT INTO public.reader_tastes (owner_id,book_id,through)"
                         " VALUES (%s,%s,%s) ON CONFLICT (owner_id) DO NOTHING",
                         (self._owner.value, book_id, through))
            return self._read(conn)

    def _read(self, conn) -> dict:
        row = conn.execute("SELECT book_id::text AS book_id,through FROM public.reader_tastes"
                           " WHERE owner_id=%s", (self._owner.value,)).fetchone()
        return row or {"book_id": None, "through": None}
