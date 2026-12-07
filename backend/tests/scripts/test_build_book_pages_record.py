"""Offline checks for what the book-page build reads from a book's Project Gutenberg catalogue
record (scripts/build_book_pages.py, ``record_facts``): the facts the author and collection pages
are built from. No network."""
from scripts.build_book_pages import author_name, record_facts

RECORD = b"""<?xml version="1.0" encoding="utf-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:dcterms="http://purl.org/dc/terms/"
  xmlns:pgterms="http://www.gutenberg.org/2009/pgterms/" xmlns:marcrel="http://id.loc.gov/vocabulary/relators/"
  xmlns:dcam="http://purl.org/dc/dcam/">
  <pgterms:ebook rdf:about="ebooks/2600">
    <dcterms:creator>
      <pgterms:agent rdf:about="2009/agents/136">
        <pgterms:name>Tolstoy, Leo, graf</pgterms:name>
        <pgterms:birthdate>1828</pgterms:birthdate>
        <pgterms:deathdate>1910</pgterms:deathdate>
      </pgterms:agent>
    </dcterms:creator>
    <marcrel:trl>
      <pgterms:agent rdf:about="2009/agents/1999">
        <pgterms:name>Maude, Louise</pgterms:name>
        <pgterms:birthdate>1855</pgterms:birthdate>
        <pgterms:deathdate>1939</pgterms:deathdate>
      </pgterms:agent>
    </marcrel:trl>
    <dcterms:subject><rdf:Description><rdf:value>Napoleonic Wars, 1800-1815 -- Fiction</rdf:value></rdf:Description></dcterms:subject>
    <dcterms:subject><rdf:Description><rdf:value>Russia -- History -- 1801-1825 -- Fiction</rdf:value></rdf:Description></dcterms:subject>
    <dcterms:subject><rdf:Description><rdf:value>PG</rdf:value></rdf:Description></dcterms:subject>
    <pgterms:bookshelf><rdf:Description><rdf:value>Category: Russian Literature</rdf:value></rdf:Description></pgterms:bookshelf>
    <pgterms:bookshelf><rdf:Description><rdf:value>Best Books Ever Listings</rdf:value></rdf:Description></pgterms:bookshelf>
  </pgterms:ebook>
</rdf:RDF>"""


def test_the_authors_are_the_creators_with_their_years_and_not_the_translator():
    facts = record_facts(RECORD)
    assert facts["authors"] == [{"name": "Leo Tolstoy", "born": 1828, "died": 1910, "gutenberg": 136}]


def test_subjects_class_letters_and_shelves_are_kept_apart():
    facts = record_facts(RECORD)
    assert facts["subjects"] == ["Napoleonic Wars, 1800-1815 -- Fiction", "Russia -- History -- 1801-1825 -- Fiction"]
    assert facts["loc_class"] == ["PG"]
    assert facts["shelves"] == ["Best Books Ever Listings", "Russian Literature"]


def test_an_unnamed_author_is_no_one():
    unknown = RECORD.replace(b"Tolstoy, Leo, graf", b"Unknown")
    assert record_facts(unknown)["authors"] == []


def test_no_record_or_a_broken_one_claims_nothing():
    assert record_facts(None) == {}
    assert record_facts(b"<not xml") == {}


def test_a_rank_after_the_name_goes_but_a_suffix_that_tells_people_apart_stays():
    assert author_name("Tolstoy, Leo, graf") == "Leo Tolstoy"
    assert author_name("Dumas, Alexandre, fils") == "Alexandre Dumas, fils"
    assert author_name("Wells, H. G. (Herbert George)") == "H. G. Wells"
    assert author_name("Aesop") == "Aesop"
    assert author_name("Merwin, Sam, Jr.") == "Sam Merwin, Jr."
    assert author_name("Miller, Alex. McVeigh, Mrs.") == "Alex. McVeigh Miller"
    assert author_name("Chrétien, de Troyes, active 12th century") == "Chrétien de Troyes"


def test_printed_chapters_skip_contents_titles_and_the_licence_and_require_every_number():
    from scripts.build_book_pages import printed_chapters
    from tests.api._epub import epub_ncx

    book = epub_ncx([("front.xhtml", "Contents", "Contents", "The final reveal."),
                     ("one.xhtml", "1", "Opening", "Front.</p><h2>1 Arrival</h2><p>First day."),
                     ("two.xhtml", "2", "2", "Continued.</p><h2>2 Home</h2><p>A new day.</p>"
                      '<section id="pg-footer"><p>Licence.</p></section><p>')])
    sections = printed_chapters(book, "h2", ["1", "2"])
    assert [(s["label"], s["text"]) for s in sections] == [
        ("Chapter 1", "First day.\n\nContinued."), ("Chapter 2", "A new day.")
    ]
    assert printed_chapters(book, "h2", ["1", "2", "3"]) == []
    assert printed_chapters(book, "h2", ["1"]) == []
    assert printed_chapters(book, "h2", ["2", "1"]) == []
