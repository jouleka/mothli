# ADR 0065 — Books that belong together

Proposed for review, 18 December 2026. Extends [ADR 0063](0063-places-groups-things-name-search-and-encounter-history.md)
and [ADR 0064](0064-private-atlas.md).

## The list

A series is the reader's own: a name and their books in reading order, a book in one at most. A book
has a number in it, or none (a side story, which only has a place). A jump in the numbers is a volume
the reader does not have, and is said as such. Nothing joins by itself. At import the file's own
metadata is kept as a hint (`belongs-to-collection` of kind `series`, or with a position; else
calibre's), and books whose files agree, by the same author, are put to the reader as one question.
A missing number stays missing; a second copy of a volume is left out; "no", and putting the book in a series, clears the hint (so taking a series apart is not answered by the same suggestion).
`GET/POST /api/series`, `PUT/DELETE /api/series/{id}` (whole list, with the last `revision` seen, else
409) and `POST /api/series/not-together` are shelf work and never behind the plan.

## Looking back, never ahead

`series.before` is the one place that decides what may be looked back at: the volumes before this one
in the list as it is now, each through its own read map, clamp and story memory, exactly as its own
screens show it. A volume after this one is not named, counted or hinted at in any answer about this
one. `GET /api/books/{id}/earlier` (who here was met there), `GET …/refresher` (what to remember) and
`POST …/earlier/{entity}` (one person, or two, through the volumes, with scenes to open) are behind
the plan like all story memory.

The refresher is made from the chapter summaries, notes and ties already written, with no model call:
it is there at once, costs nothing and is always as current as the read map. What it picks follows
from the earlier volume alone; the one being opened is not read for it, since a choice tipped by a
sequel is a spoiler. Somebody is told by their ties and the last note on them; what they first did only
when there is neither. *Rejected for now:* a recap written by a model for each opening.

## Who is who

Each book keeps its own people; nothing is merged and no row says two are one. A match is worked out
on request, from the names both rosters already show the reader: the same full name is said as fact,
one given name, title and surname or "The Old Man" is asked ("Is this the Anne from…?"), and a shared name, two
full names that differ, a role word or a "Mr." against a "Mrs." matches nobody. Two names of one person
the reader has not been told of do not match, and nothing is said about it. The reader's yes or no
(`PUT …/earlier/{entity}`) is kept with the chapter they were at, and holds from there on. Private
nicknames, notes and theories (ADR 0064) play no part.

## The conversation

A chat inside a volume looks back only when the message names an earlier volume, asks about "the last
book" or how people first met, or names somebody hardly on the pages read here; an everyday "again" or
"before" is about the open book. It is then given at most five
passages of at most three volumes, each under its title, and its sentences pass the checks of every
volume used. Any other message is answered exactly as before. The turn records what was read of each
book it leaned on, so it disappears when a chapter is marked unread, a volume leaves the series or the
order changes, and returns if that is undone. What the reader said of a volume is not recalled in the
ones before it, and goes when a book it leaned on is removed. `answer-passage` takes an optional `conversation`: a link
into an earlier volume is checked again when it is opened, against that chat and the series as it is.

## Data

Migration 0065 is additive: `series`, `series_books`, `series_links` (forced RLS, in the data copy,
erased with the book and the account) and a nullable `books.series_hint`. Old clients keep their
contracts. A server from before 0065 does not start on a database that has these tables (its start-up
check of privileges knows every table by name), so to back out, stop it, run
`scripts/rollback_0065_series.sql`, which removes them and the readers' lists with them, and start the
older one.

## On the same branch

Four commits before the series ones change every reply or extraction, in a series or not: `96a35776`,
`f3d7eef0`, `cf711338` and `29556b56`, the fixes of the AI check that came before this work.
