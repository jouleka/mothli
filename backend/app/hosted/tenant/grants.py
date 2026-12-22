"""The exact table privileges of the hosted tenant and worker roles (ADR 0021, ADR 0024, ADR 0041
section 3).

One list per role, read by that role's startup check, the test fixtures and the deployment's role
script, so a table added for the companion is granted and checked in one place. Each role must
hold exactly its privileges: one more or one fewer refuses startup.
"""

from __future__ import annotations

TENANT_TABLE_PRIVILEGES: dict[str, frozenset[str]] = {
    "books": frozenset({"SELECT", "INSERT", "UPDATE"}),
    # DELETE on source_objects, reading_state, reader_preferences and the three marks: removing a
    # book erases what was about it (ADR 0041 part 8).
    #
    # Nothing on the story memory tables (``STORY_MEMORY_TABLES``, ADR 0044 step 7): a book's
    # notes are an edition's, the notes account's rows, and a reader's session reaches them only
    # by executing the door (``story_memory_door`` below), which hands out the rows up to the
    # reader's own place. No reader owns a memory row or corrects one.
    "source_objects": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "reading_state": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "reader_preferences": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "book_search_documents": frozenset({"SELECT", "INSERT", "DELETE"}),
    "highlights": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "annotations": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "bookmarks": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "cost_ledger": frozenset({"SELECT", "INSERT"}),
    "cost_reservations": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "jobs": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "owner_limits": frozenset({"SELECT"}),
    "owner_request_windows": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "audit_events": frozenset({"INSERT"}),
    # ADR 0041 part 1: the read map (migration 0018).
    "read_ranges": frozenset({"SELECT", "INSERT", "DELETE"}),
    "skimmed_ranges": frozenset({"SELECT", "INSERT", "DELETE"}),
    "read_position": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    # ADR 0041 part 2: conversations (migration 0019).
    "conversation_turns": frozenset({"SELECT", "INSERT", "DELETE"}),
    # ADR 0041 part 6: chapter notes (migration 0021). Companion jobs are inserted through the
    # existing grant on ``jobs``; the tenant role holds nothing on ``provider_pauses``.
    "atlas_entries": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "chapter_notes": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    # ADR 0065 (migration 0065): the reader's series and their word on who two volumes share.
    "series": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "series_books": frozenset({"SELECT", "INSERT", "DELETE"}),
    "series_links": frozenset({"SELECT", "INSERT", "DELETE"}),
    # ADR 0066 (migration 0066): the one book of the reader's free taste. Chosen once, never moved.
    "reader_tastes": frozenset({"SELECT", "INSERT"}),
    # ADR 0041 part 7: what Mothli remembers about the reader (migration 0022). Recollect jobs
    # are inserted through the existing grant on ``jobs``.
    "recollections": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "recollection_cursors": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    # ADR 0045 (migration 0037), ADR 0046: the reader's plan. Read only: a reader's session
    # never writes it.
    "reader_plans": frozenset({"SELECT"}),
    # ADR 0047 (migration 0046): the reader's answers about AI consent. Append-only: a new
    # answer is a new row, and none is ever changed or removed by a reader's session.
    "ai_consents": frozenset({"SELECT", "INSERT"}),
    # ADR 0058 (migration 0054): the reader's store subscriptions, read for where they stand
    # (``reader_plan_state``) and the plan sheet. Read only, and only the reader's own rows
    # (row-level security): a reader's session never writes one.
    "plan_subscriptions": frozenset({"SELECT"}),
    # ADR 0059 (migration 0055): the reader's history from other reading apps. Marks are never
    # updated, only added and forgotten. The worker holds nothing on either.
    "history_entries": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "history_marks": frozenset({"SELECT", "INSERT", "DELETE"}),
}

# A book's story memory (ADR 0042, ADR 0044): the tables the door reads (the first nine), what a
# chapter's events name, the old reader corrections, and a book's text cut up for search (no
# hosted code writes those two). The tenant role holds no privilege on any of them (ADR 0044 step 7); its startup check
# refuses one held on any table outside its list. ADR 0044 step 10: and the words of every name,
# which only the later-name check reads (``story_memory_later_names``).
STORY_MEMORY_TABLES = (
    "chapters", "ingested_chapters", "chapter_summaries", "entities", "aliases", "entity_state",
    "edges", "events", "themes", "event_participants", "entity_corrections", "chunks",
    "chunk_embeddings", "name_words",
)

# ADR 0060 (migration 0060): the passage index, the notes account's rows, kept once per book file.
# The tenant role holds no privilege on any of them: a reader's session reaches them only by
# executing ``passage_door`` and ``passage_shelf`` below, which hand out positions of windows the
# reader has read in full and the lengths of finished chapters, never a row. Its startup check
# refuses a privilege held on any table outside its list.
PASSAGE_INDEX_TABLES = ("passage_sets", "passage_chapters", "passages")

# The job worker (ADR 0024): BYPASSRLS, because it schedules across owners. Every owner's
# companion work after a claim goes through the tenant role instead (ADR 0041 section 5); the
# worker itself only claims, leases, finishes and pauses jobs (reading an owner's spend to hold
# back a capped owner's companion job), and publishes a chapter's story memory under the job's
# lease (ADR 0042 part 2).
WORKER_TABLE_PRIVILEGES: dict[str, frozenset[str]] = {
    "jobs": frozenset({"SELECT", "UPDATE"}),
    "job_attempts": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "chapters": frozenset({"SELECT", "INSERT"}),
    "chapter_summaries": frozenset({"INSERT"}),
    # Read only: the claim holds back a reader past their background guard
    # (``spend.background_guard_reached``). Every living
    # job's money is reserved, noted and settled through the tenant role (``companion/spend.py``,
    # ADR 0041 section 5); the worker's own writes went with the book job (ADR 0043).
    "cost_ledger": frozenset({"SELECT"}),
    "ingested_chapters": frozenset({"SELECT", "INSERT"}),
    "owner_limits": frozenset({"SELECT"}),
    "cost_reservations": frozenset({"SELECT"}),
    "audit_events": frozenset({"INSERT"}),
    # ADR 0041 part 6: the platform-wide pause after the provider refused the account.
    "provider_pauses": frozenset({"SELECT", "INSERT", "UPDATE"}),
    # ADR 0042 part 2: publishing one chapter's story memory. INSERT for what a chapter adds;
    # UPDATE on entity_state to close a state the chapter replaces; SELECT on what the working
    # copy was built from, which the publish reads again to refuse a copy that moved meanwhile.
    "entities": frozenset({"SELECT", "INSERT"}),
    "aliases": frozenset({"SELECT", "INSERT"}),
    "entity_state": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "edges": frozenset({"SELECT", "INSERT"}),
    "events": frozenset({"INSERT"}),
    "event_participants": frozenset({"INSERT"}),
    "themes": frozenset({"INSERT"}),
    # ADR 0044 step 10: each published name's words, for the later-name check (migration 0035).
    "name_words": frozenset({"INSERT"}),
    # ADR 0044 steps 2 and 3: which account owns the editions, to find a file's edition and to
    # make it on its first chapter.
    "notes_account": frozenset({"SELECT"}),
    # ADR 0044 step 3: a run builds into the edition of its reader's file. SELECT to read the
    # claimed book's two fingerprints and find the edition with the same; INSERT to make the
    # edition (a books row of the notes account, no file) on its first chapter. The edition's
    # notes are read with the SELECT already held on the memory tables above, below the chapter
    # being built. Nothing on source_objects: an edition never has a file, and a chapter's text
    # is read from the reader's own copy through the tenant role.
    "books": frozenset({"SELECT", "INSERT"}),
    # ADR 0045 section 5, step 6: background work follows where a reader stands with their plan.
    # The claim reads it with ``reader_plan_state`` (below), which runs as its caller and reads
    # the reader's row here and their spend in the ledger and reservations above. Read only.
    "reader_plans": frozenset({"SELECT"}),
    # ADR 0047 (migration 0046): the claim reads the reader's latest answer about AI consent
    # before any companion job of theirs starts (``consent.background_stopped_for``). Read only.
    "ai_consents": frozenset({"SELECT"}),
    # ADR 0060 (migration 0060): building the passage index. A run finds or makes its file's set
    # and holds it (UPDATE: the hold, ready_at, failed_at), reads which chapters are finished and
    # writes a chapter's windows in batches, the chapter's row with the last. It reads where a
    # chapter's stored windows start (WORKER_COLUMN_PRIVILEGES, below), never their numbers. No
    # DELETE: only the purge erases a set. The reader's file and read map are read through the
    # tenant role, as story memory's are. ADR 0062 (migration 0061): the operator's command that
    # builds the free catalogue's most-read books ahead runs as this role, with these same
    # privileges, and marks those sets kept (kept_for, kept_since) with the UPDATE above; no
    # privilege is added for it.
    "passage_sets": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "passage_chapters": frozenset({"SELECT", "INSERT"}),
    "passages": frozenset({"INSERT"}),
    # ADR 0062 (migration 0061): the catalogue books the pre-build command could not build and
    # why (a reason code and a time, no text, no owner), so later runs do not download them
    # again for a while; DELETE when one is built or rechecked. Only this role holds anything on
    # it, and only that command writes it.
    "passage_prebuild_skips": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
}

# ADR 0058: the columns of ``plan_subscriptions`` that ``reader_plan_state`` reads, which the
# worker and the operator may read and no others.
STORE_STATE_COLUMNS = frozenset({"owner_id", "provider", "status", "period_ends_at"})

# ADR 0045 step 6: and when the reader signed up, for a new reader's warm-up (within so many days
# of sign-up). SELECT on these two columns of ``users`` only, never the table: the worker reads
# no name, email or status. The startup check verifies every column of the table both ways.
WORKER_COLUMN_PRIVILEGES: dict[str, frozenset[str]] = {
    "users": frozenset({"id", "created_at"}),
    # ADR 0058 (migration 0054): what ``reader_plan_state`` reads of a store subscription, and
    # nothing else: never its reference (a store's purchase token) or its ids.
    "plan_subscriptions": STORE_STATE_COLUMNS,
    # ADR 0060: a run resuming a chapter reads where its stored windows start, and not their
    # numbers (it holds INSERT on the table, above, to write them).
    "passages": frozenset({"owner_id", "set_id", "atom", "start_offset"}),
}
# ADR 0045 step 6: where a reader stands, the one function the session, the spend check and the
# worker all call, so they cannot disagree (ADR 0045 section 1).
WORKER_FUNCTION_PRIVILEGES: dict[str, frozenset[str]] = {
    "reader_plan_state(uuid)": frozenset({"EXECUTE"}),
}

# ADR 0041 part 3 (migration 0020): the platform's day total is reached only through these two
# functions, which run as their owner and answer "fits" or nothing, never a sum. The tenant role
# holds no privilege on ``platform_spend_days`` itself, and PUBLIC holds none on the functions.
# ADR 0042 part 5 (migration 0026), ADR 0044 step 2 (migration 0032): an edition's story memory
# is reached by a reader only through the door, which hands out the rows up to the reader's own
# place and nothing else, for any book of theirs whose file matches an edition.
# ADR 0044 step 10 (migration 0035): the later-name check, the one other way a reader's session
# touches an edition: it answers which words of a sentence it is given name something the book
# reveals after the reader's place, and nothing else; it takes no place, only a lower ceiling.
TENANT_FUNCTION_PRIVILEGES: dict[str, frozenset[str]] = {
    "companion_platform_reserve(numeric,numeric)": frozenset({"EXECUTE"}),
    "companion_platform_adjust(date,numeric,numeric)": frozenset({"EXECUTE"}),
    # Migration 0036: whether all readers' background work today is under its budget, yes or no.
    "companion_background_open(numeric)": frozenset({"EXECUTE"}),
    "story_memory_door(uuid)": frozenset({"EXECUTE"}),
    "story_memory_later_names(uuid,integer,text[],text[],text[],text[],text[],text[])":
        frozenset({"EXECUTE"}),
    # Where a reader stands (migration 0042, ADR 0046), which runs as its caller, so row-level
    # security shows the reader only their own row and spend.
    "reader_plan_state(uuid)": frozenset({"EXECUTE"}),
    # ADR 0059 (migration 0055): an import brings the planner's numbers for history_entries up to
    # date when they cannot have seen the reader's own history; it answers only whether it did.
    # The worker holds nothing on it.
    "history_statistics_refresh()": frozenset({"EXECUTE"}),
    # ADR 0060 (migration 0060): the passage index's two ways in. The door answers the positions
    # of the read-in-full windows of the reader's own books closest to a question; the shelf, the
    # finished chapters of those books' sets. The worker holds nothing on either.
    "passage_door(uuid[],text,text,halfvec,integer)": frozenset({"EXECUTE"}),
    "passage_shelf(uuid[],text,text)": frozenset({"EXECUTE"}),
}

# ADR 0045 sections 1 and 7, step 3 (migration 0039): the billing role, used only by Polar's
# message route and, from step 4, the subscribe, cancel, keep and portal routes and the regular
# check against Polar (app/hosted/subscribe.py, app/hosted/polar_check.py). It does not bypass row-level
# security: each message's transaction is set to the account the message is for, as the tenant
# role's is set to the session's reader, so it reads and writes that one reader's plan and their
# recorded messages only. Exactly section 1's rights on its two tables, and one function: which
# account holds a subscription (or, for a new one, whether the account a message names exists and
# is not erased), the one look across accounts it needs, answered as one id.
BILLING_TABLE_PRIVILEGES: dict[str, frozenset[str]] = {
    "reader_plans": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "polar_events": frozenset({"SELECT", "INSERT"}),
    # Step 4 (migration 0040): the checkouts the subscribe route makes, read and used up when a
    # new subscription is applied. No DELETE: an erased account's rows go with the purge.
    "polar_checkouts": frozenset({"SELECT", "INSERT", "UPDATE"}),
    # ADR 0058 (migration 0054): the store subscriptions a purchase claims and the regular check
    # and the plan sheet bring up to date. DELETE, for two cases only (store_purchases._record,
    # _end_linked): a lapsed subscription that the store says was bought again for another
    # account moves to it (one row per subscription, so the old holder's goes), and a Google
    # purchase replaced by a new one (linkedPurchaseToken) goes. Row-level security holds each
    # to the account the transaction is set to; an erased account's rows go with the purge.
    "plan_subscriptions": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
}
BILLING_FUNCTION_PRIVILEGES: dict[str, frozenset[str]] = {
    "polar_reader(text,uuid)": frozenset({"EXECUTE"}),
    # Step 4: the stored subscriptions the regular check fetches from Polar, ids only.
    "polar_plans_to_check(integer)": frozenset({"EXECUTE"}),
    # ADR 0058: who holds a store subscription and whose binding token a purchase carries; and
    # the store subscriptions the regular check asks the stores about, ids only.
    "store_purchase_holders(text,text,uuid)": frozenset({"EXECUTE"}),
    "store_subscriptions_to_check(integer,integer)": frozenset({"EXECUTE"}),
}

# ADR 0041 part 8: the account purge, run once a day from the command line, never by web or
# worker. It erases a reader 30 days after they asked, so it may read and delete every row that
# carries an ``owner_id``: those tables are found in the database's own catalogue when the grants
# are made and when the role is checked, so a table a later migration adds is covered without
# anyone listing it. Beyond them it reads and updates ``users`` (to find who is due and leave a
# bare id behind) and writes one content-free audit event.
#
# ADR 0044 step 8: it also erases an edition 30 days after the last reader holding its file is
# gone. UPDATE on books, to mark an edition with no holder ("no holder since", migration 0034),
# clear the mark when a holder is back, and leave an erased edition's row as a bare id (its
# fingerprints, title and source cleared), as removing a book leaves a reader's: the notes
# account's ledger, reservations and jobs still refer to it. Its notes go with its chapters
# (the cascade of migration 0024), with the DELETE it already holds.
#
# ADR 0060 section 12: it erases a passage set 30 days after the last reader holding its file is
# gone, as an edition. UPDATE of one column of passage_sets, its "no holder since" mark, and of no
# other: the purge never changes which file, model or chapters a set is, or a run's hold on it.
# The set goes with the DELETE it already holds there (passage_sets has an owner_id). ADR 0062:
# a set kept for the free catalogue (kept_for, kept_since) it reads with the SELECT it holds and
# never marks or erases; it may update neither column.
PURGE_OWNER_TABLE_PRIVILEGES = frozenset({"SELECT", "DELETE"})
PURGE_OTHER_TABLE_PRIVILEGES: dict[str, frozenset[str]] = {
    "users": frozenset({"SELECT", "UPDATE"}),
    "audit_events": frozenset({"INSERT"}),
    "books": frozenset({"UPDATE"}),
}
PURGE_COLUMN_UPDATES: dict[str, frozenset[str]] = {
    "passage_sets": frozenset({"no_holder_since"}),
}

ALL_TABLE_PRIVILEGES = frozenset(
    {"SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"}
)


def tenant_grants() -> list[tuple[str, tuple[str, ...]]]:
    """(table, privileges) pairs in a stable order, for a script that grants them."""
    return [
        (table, tuple(sorted(privileges)))
        for table, privileges in sorted(TENANT_TABLE_PRIVILEGES.items())
    ]


def tenant_function_grants() -> list[tuple[str, tuple[str, ...]]]:
    """(function signature, privileges) pairs in a stable order, for a script that grants them."""
    return [
        (function, tuple(sorted(privileges)))
        for function, privileges in sorted(TENANT_FUNCTION_PRIVILEGES.items())
    ]


def worker_grants() -> list[tuple[str, tuple[str, ...]]]:
    """(table, privileges) pairs of the worker role in a stable order."""
    return [
        (table, tuple(sorted(privileges)))
        for table, privileges in sorted(WORKER_TABLE_PRIVILEGES.items())
    ]


def purge_table_privileges(owner_tables) -> dict[str, frozenset[str]]:
    """The purge role's exact privileges, given the tables that have an ``owner_id`` column."""
    privileges = {table: PURGE_OWNER_TABLE_PRIVILEGES for table in owner_tables}
    for table, extra in PURGE_OTHER_TABLE_PRIVILEGES.items():
        privileges[table] = privileges.get(table, frozenset()) | extra
    return privileges


def purge_grants(owner_tables) -> list[tuple[str, tuple[str, ...]]]:
    """(table, privileges) pairs of the purge role in a stable order."""
    return [
        (table, tuple(sorted(privileges)))
        for table, privileges in sorted(purge_table_privileges(owner_tables).items())
    ]


def purge_column_grants() -> list[tuple[str, tuple[str, ...]]]:
    """(table, columns) pairs the purge role may UPDATE, and no other column of those tables."""
    return [(table, tuple(sorted(columns)))
            for table, columns in sorted(PURGE_COLUMN_UPDATES.items())]
