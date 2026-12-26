"""Books on a reader's shelf whose story notes have stopped for good (ADR 0042 part 5).

After ``jobs.UNREMEMBERED_IN_A_ROW`` chapters in a row that could not be written, no more notes are
made for that file, for any reader, and nothing starts them again. This lists the editions (the
notes account's one set of notes per file) whose last chapters are all such, while a reader has
the book. A reader who asked to delete their account counts until it is erased.

Run in the worker's container, whose role may read the notes, from the server's crontab
(``deploy/setup.sh cron``; runbook, step 6a):

    docker compose -f deploy/compose.yaml run --rm --no-deps worker python -m app.hosted.stopped_books

It writes nothing, and prints one line, ``stopped books: 1 (<edition>)``, the last to stop first:
the edition's own random id, never a title or a reader. It stops with status 1 when there is any.
"""

from __future__ import annotations

import os
import sys

import psycopg

from app.hosted.jobs import UNREMEMBERED_IN_A_ROW

_STOPPED = """
SELECT edition.id::text FROM public.books AS edition
CROSS JOIN LATERAL (
  SELECT count(*) FILTER (WHERE latest.kind='unremembered') AS lost, max(latest.recorded_at) AS at
  FROM (
    SELECT chapter.kind,chapter.recorded_at FROM public.chapters AS chapter
    JOIN public.ingested_chapters AS receipt
      ON (receipt.owner_id,receipt.book_id,receipt.book_incarnation,receipt.chapter_id)
       =(chapter.owner_id,chapter.book_id,chapter.book_incarnation,chapter.id)
    WHERE (chapter.owner_id,chapter.book_id,chapter.book_incarnation)
         =(edition.owner_id,edition.id,edition.incarnation)
      AND chapter.retracted_at IS NULL AND receipt.retracted_at IS NULL
    ORDER BY chapter.revealed_at DESC LIMIT %(row)s) AS latest) AS stop
WHERE edition.edition_of IS NOT NULL AND edition.deleted_at IS NULL AND stop.lost=%(row)s
  AND EXISTS (SELECT 1 FROM public.books AS held
              WHERE (held.file_hash,held.split_hash)=(edition.file_hash,edition.split_hash)
                AND held.deleted_at IS NULL AND held.owner_id<>edition.owner_id)
ORDER BY stop.at DESC, edition.id
"""


def main() -> int:
    dsn = os.environ.get("HOSTED_WORKER_DSN")
    if not dsn:
        print("HOSTED_WORKER_DSN is required", file=sys.stderr)
        return 2
    with psycopg.connect(dsn, connect_timeout=3) as conn:
        editions = [row[0] for row in
                    conn.execute(_STOPPED, {"row": UNREMEMBERED_IN_A_ROW}).fetchall()]
    names = f" ({', '.join(editions)})" if editions else ""
    print(f"stopped books: {len(editions)}{names}", flush=True)
    return 1 if editions else 0


if __name__ == "__main__":
    raise SystemExit(main())
