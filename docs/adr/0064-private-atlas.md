# ADR 0064 — Connections and private Atlas notes

Proposed for review, 16 December 2026. Extends [ADR 0063](0063-places-groups-things-name-search-and-encounter-history.md).

## Knowing a connection

Both clients request a server snapshot with POST `/api/books/{id}/atlas`, the current
page anchor and an optional earlier chapter. Chapter facts require complete consecutive
coverage through the anchor, the server bookmark and durable memory. This is stricter
than the ordinary Cast completion threshold. The server folds identities as of that
chapter and returns dated observations for all four kinds. A later label need not
supersede an earlier one. A future invalidation is invisible.

The client draws a small neighborhood and dates each observation. With no selected
name, rank by the sum of 1 / (1 + chapters since reveal) over active, visible ties.
The map can include a same-chapter event with both participants, even if the narrator omits a name. Passages come from the existing encounters request, with
`atlas: true` and the same optional historical chapter. Shared mentions indicate
proximity in the text only. No historical request moves the reader or runs extraction.

## My take

POST `/api/books/{id}/atlas/personal` accepts a complete replacement for one visible
entity or unordered pair, with a page anchor and the last visible revision (zero to
start). A conflicting write returns 409. An identical retry is safe. Each version is
bound to the reading pass, source position and the read ranges held when written.
At the same position the most complete still-read context wins. Rewriting a note
or clearing it after marking a chapter unread preserves versions hidden by that gap.
A clear removes visible text through that point and retains a blank revision.
Clearing a never-edited margin does nothing.
A new reading pass starts clean.

Unlike a published correction (ADR 0039), nothing here rewrites identity, evidence,
name matching or the search index. Nicknames participate only in local Cast and map
search. These entries are separate from Notebook, saved replies and recollections.
Never supply them to prompts, mark replay or offline caches. Reading and writing them
requires a connection. Retry an interrupted edit from the open editor.

Hosted migration 0063 adds a forced-RLS table under the owner's reading state, covered
by account export and cascading deletion. The existing clients keep their endpoint
contracts. To back out, disable the new routes and revert the clients. Retain the migration, role grants, deletion and export support to preserve
reader contributions. No new provider, processing job or pricing change.
