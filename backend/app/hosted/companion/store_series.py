"""The local catalog's series methods over Postgres, for one owner (ADR 0065)."""

from __future__ import annotations



from app.catalog.catalog import gathered
from app.hosted.companion import OwnerBoundAdapter, as_uuid, check_position


class SeriesStore(OwnerBoundAdapter):
    __slots__ = ()

    def list_series(self):
        with self._transaction() as conn:
            rows = conn.execute(
                """SELECT one.id AS series_id,one.name,one.revision,member.book_id,member.number
                   FROM public.series AS one JOIN public.series_books AS member
                     ON (member.owner_id,member.series_id)=(one.owner_id,one.id)
                   JOIN public.books AS book ON (book.owner_id,book.id)=(member.owner_id,member.book_id)
                   WHERE one.owner_id=%s AND book.deleted_at IS NULL ORDER BY one.created_at,one.id,member.position""",
                (self._owner.value,)).fetchall()
        return gathered(rows)

    def save_series(self, series_id, *, name, books, revision):
        owner = self._owner.value
        try:
            members = [(as_uuid(book_id), number) for book_id, number in books]
        except LookupError as exc:
            raise ValueError("a book is not free to join") from exc
        with self._transaction() as conn:
            self._lock_book(conn, "series")
            if series_id is None:
                series = conn.execute("INSERT INTO public.series (owner_id,name) VALUES (%s,%s) RETURNING id",
                                      (owner, name)).fetchone()["id"]
            else:
                series = as_uuid(series_id)
                if not conn.execute(
                        """UPDATE public.series SET name=%s,revision=revision+1
                           WHERE owner_id=%s AND id=%s AND revision=%s""",
                        (name, owner, series, revision)).rowcount:
                    raise ValueError("series changed")
            conn.execute("DELETE FROM public.series_books WHERE owner_id=%s AND series_id=%s", (owner, series))
            for at, (book, number) in enumerate(members):
                # Only a live book of this reader's, in no other series.
                if not conn.execute(
                        """INSERT INTO public.series_books
                             (owner_id,book_id,book_incarnation,series_id,position,number)
                           SELECT owner_id,id,incarnation,%s,%s,%s FROM public.books
                           WHERE owner_id=%s AND id=%s AND deleted_at IS NULL FOR SHARE
                           ON CONFLICT (owner_id,book_id) DO NOTHING""",
                        (series, at, number, owner, book)).rowcount:
                    raise ValueError("a book is not free to join")
            # The reader has decided about these: what their files say is not offered again.
            conn.execute("UPDATE public.books SET series_hint=NULL WHERE owner_id=%s AND id=ANY(%s)",
                         (owner, [book for book, _number in members]))
        return str(series)

    def delete_series(self, series_id):
        with self._transaction() as conn:
            self._lock_book(conn, "series")
            return bool(conn.execute("DELETE FROM public.series WHERE owner_id=%s AND id=%s",
                                     (self._owner.value, as_uuid(series_id))).rowcount)

    def series_hints(self):
        with self._transaction() as conn:
            rows = conn.execute(
                """SELECT id,series_hint FROM public.books
                   WHERE owner_id=%s AND deleted_at IS NULL AND series_hint IS NOT NULL""",
                (self._owner.value,)).fetchall()
        return {str(row["id"]): row["series_hint"] for row in rows}

    def clear_series_hints(self, book_ids):
        with self._transaction() as conn:
            conn.execute("UPDATE public.books SET series_hint=NULL WHERE owner_id=%s AND id=ANY(%s)",
                         (self._owner.value, [as_uuid(book_id) for book_id in book_ids]))

    def series_links(self, book_id):
        with self._transaction() as conn:
            rows = conn.execute(
                """SELECT entity_id,earlier_id,earlier_entity,same,atom FROM public.series_links
                   WHERE owner_id=%s AND book_id=%s""",
                (self._owner.value, as_uuid(book_id))).fetchall()
        return [{**row, "earlier_id": str(row["earlier_id"])} for row in rows]

    def set_series_link(self, book_id, entity_id, earlier_id, earlier_entity, *, same, atom, instead=()):
        check_position(atom, "chapter")
        scope = (self._owner.value, as_uuid(book_id), entity_id, as_uuid(earlier_id))
        with self._transaction() as conn:
            self._lock_book(conn, scope[1])
            conn.execute("""DELETE FROM public.series_links
                            WHERE owner_id=%s AND book_id=%s AND entity_id=ANY(%s) AND earlier_id=%s""",
                         (*scope[:2], [entity_id, *map(str, instead)], scope[3]))
            if same is not None:
                conn.execute(
                    """INSERT INTO public.series_links (owner_id,book_id,book_incarnation,entity_id,
                                                       earlier_id,earlier_entity,same,atom)
                       SELECT owner_id,id,incarnation,%s,%s,%s,%s,%s FROM public.books
                       WHERE owner_id=%s AND id=%s AND deleted_at IS NULL
                         AND EXISTS (SELECT 1 FROM public.books AS earlier WHERE earlier.owner_id=%s
                                     AND earlier.id=%s AND earlier.deleted_at IS NULL)""",
                    (entity_id, scope[3], earlier_entity, same, atom, *scope[:2], scope[0], scope[3]))

    def series_outlines(self):
        """``{book: (manifest, chapters finished, chapter the reader is in)}`` of every book in a series,
        from the rows the shelf already has: no file is opened."""
        with self._transaction() as conn:
            rows = conn.execute(
                """SELECT member.book_id,document.ordinal,document.title,document.part_label,
                          document.char_end-document.char_start AS char_len,
                          COALESCE(CASE WHEN place.atom IS NULL THEN state.bookmark
                               ELSE LEAST(state.memory_through,state.bookmark) END,0) AS bookmark,
                          COALESCE(place.atom,0) AS atom
                   FROM public.series_books AS member
                   JOIN public.book_search_documents AS document
                     ON (document.owner_id,document.book_id,document.book_incarnation)
                       =(member.owner_id,member.book_id,member.book_incarnation)
                   LEFT JOIN public.reading_state AS state
                     ON (state.owner_id,state.book_id,state.book_incarnation)
                       =(member.owner_id,member.book_id,member.book_incarnation)
                   LEFT JOIN public.read_position AS place
                     ON (place.owner_id,place.book_id,place.book_incarnation)
                       =(member.owner_id,member.book_id,member.book_incarnation)
                   WHERE member.owner_id=%s ORDER BY member.book_id,document.ordinal""",
                (self._owner.value,)).fetchall()
        found = {}
        for row in rows:
            manifest, _bookmark, _atom = found.setdefault(
                str(row["book_id"]), ({"atoms": []}, row["bookmark"], row["atom"]))
            manifest["atoms"].append(row)
        return found
