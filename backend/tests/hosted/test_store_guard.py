"""The bounds on what is asked of the app stores (``app.hosted.store_guard``, ADR 0058).

The break it catches: a bound that never lets go (a refused request counted, so waiting is
never enough), one account's count held against another, a reference kept in memory, or a
guard that grows without end.
"""

from __future__ import annotations

import threading
import uuid

from app.hosted.store_guard import StoreGuard, digest_of


def guard(**bounds) -> tuple[StoreGuard, list[float]]:
    now = [0.0]
    return StoreGuard(clock=lambda: now[0], **bounds), now


def test_the_apps_own_retries_are_never_refused() -> None:
    """Five tries in about eight minutes for a purchase, for three purchases at once, and a
    sending at a launch or two: under twenty in ten minutes."""
    made, now = guard()
    owner = uuid.uuid4()
    for after in (0, 30, 90, 210, 480):
        now[0] = after
        for _purchase in range(3):
            assert made.claim(owner) is None
    for launch in (500, 550):
        now[0] = launch
        assert made.claim(owner) is None


def test_requests_are_counted_per_account_over_a_sliding_window() -> None:
    made, now = guard(claims=3, claims_seconds=100)
    a, b = uuid.uuid4(), uuid.uuid4()
    for at in (0, 10, 20):
        now[0] = at
        assert made.claim(a) is None
    now[0] = 30
    assert made.claim(a) == 70                 # until the oldest leaves the window
    assert made.claim(a) == 70                 # a refusal is not counted
    assert made.claim(b) is None
    now[0] = 99.5
    assert made.claim(a) == 1                  # never told to wait no time at all
    now[0] = 100
    assert made.claim(a) is None
    assert made.claim(a) == 10


def test_distinct_unverified_references_are_counted_and_a_verified_one_is_forgotten() -> None:
    made, now = guard(unverified=2, unverified_seconds=100)
    a, b = uuid.uuid4(), uuid.uuid4()
    one, two, three = (digest_of("apple", str(index)) for index in (1, 2, 3))
    assert made.reference(a, one) is None
    now[0] = 40
    assert made.reference(a, two) is None
    assert made.reference(a, one) is None      # sent again: counted once
    assert made.reference(a, three) == 60
    assert made.reference(b, three) is None
    made.verified(a, two)
    assert made.reference(a, three) is None
    assert made.reference(a, two) == 60
    now[0] = 100                                # the first one's hour is over
    assert made.reference(a, two) is None
    made.verified(b, three)
    made.verified(b, three)                     # twice, or never counted: nothing
    made.verified(uuid.uuid4(), one)
    assert b not in made._unverified


def test_a_reference_is_kept_only_as_a_digest_and_the_same_text_in_two_stores_is_two() -> None:
    reference = "an-invented-purchase-token"
    assert digest_of("apple", reference) != digest_of("google", reference)
    assert len(digest_of("google", reference)) == 32
    assert reference.encode() not in digest_of("google", reference)
    assert len(digest_of("google", "\ud800 not even text")) == 32
    made, _now = guard()
    owner = uuid.uuid4()
    made.reference(owner, digest_of("google", reference))
    assert reference not in repr(vars(made))


def test_look_ups_are_counted_for_everyone_together() -> None:
    made, now = guard(lookups=2, lookups_seconds=60)
    assert made.look_up() is None and made.look_up() is None
    assert made.look_up() == 60
    now[0] = 59.2
    assert made.look_up() == 1
    now[0] = 60
    assert made.look_up() is None and made.look_up() is None
    assert made.look_up() == 60


def test_only_so_many_conversations_with_a_store_at_once_and_nobody_waits_for_a_place() -> None:
    made, _now = guard(in_flight=2)
    assert made.enter() and made.enter()
    refused: list[bool] = []
    thread = threading.Thread(target=lambda: refused.append(made.enter()))
    thread.start()
    thread.join(5)
    assert refused == [False]
    made.leave()
    assert made.enter() and not made.enter()


def test_a_store_that_did_not_answer_is_left_alone_for_a_while() -> None:
    made, now = guard(pause_seconds=300)
    assert not made.paused("apple")
    made.pause("apple")
    assert made.paused("apple") and not made.paused("google")
    now[0] = 299
    assert made.paused("apple")
    now[0] = 300
    assert not made.paused("apple") and made._paused == {}


def test_accounts_with_nothing_left_to_count_are_forgotten_once_there_are_many() -> None:
    made, now = guard(claims_seconds=100, unverified_seconds=100, accounts=5)
    for _ in range(6):
        owner = uuid.uuid4()
        made.claim(owner)
        made.reference(owner, digest_of("apple", "1"))
    now[0] = 50
    kept = uuid.uuid4()
    made.claim(kept)
    made.reference(kept, digest_of("apple", "2"))
    assert len(made._claims) == 7              # nothing has run out yet
    now[0] = 120
    made.claim(uuid.uuid4())
    assert set(made._claims) >= {kept} and len(made._claims) == 2
    assert set(made._unverified) == {kept}
