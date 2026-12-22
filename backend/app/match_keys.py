"""The keys two apps' records of one book share: a folded title and the first author's surname.

Apart from ``app.classics`` so that the hosted parse's process imports these and nothing else of
the catalogue (its HTTP client and covers): about 30 MB less in each worker.
"""

import re
import unicodedata


def fold(text):
    """Case- and accent-insensitive form used for matching: ``Brontë`` finds ``bronte``."""
    if not text:
        return ""
    # Most titles and names are plain ASCII, which decomposes to itself with no marks to drop:
    # the same answer without a Python step per letter (the catalogue, and an import's every row).
    if text.isascii():
        return text.casefold()
    plain = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in plain if not unicodedata.combining(ch)).casefold()


NOT_WORD = re.compile(r"[^\w]+", re.UNICODE)
_ASIDE = re.compile(r"\([^)]*\)|\[[^\]]*\]")


def title_key(title, *, whole=False):
    """A title reduced to what two editions of a book share: no series note, subtitle or article.
    ``whole`` keeps the subtitle, which tells the volumes of a series apart."""
    text = fold(_ASIDE.sub(" ", title or ""))
    if not whole:
        text = re.split(r"\s*[:;]\s+|\s+[-–—]\s+", text, maxsplit=1)[0]
    text = NOT_WORD.sub(" ", text).strip()
    return re.sub(r"^(the|a|an) ", "", text)


def author_key(author):
    """The surname of the first author, which survives "Austen, Jane" as well as "Jane Austen"."""
    first = re.split(r"\s*(?:;|&| and |\|)\s*", author or "", maxsplit=1)[0]
    if "," in first:
        first = first.split(",", 1)[0]
    words = NOT_WORD.sub(" ", fold(_ASIDE.sub(" ", first))).split()
    return words[-1] if words else ""
