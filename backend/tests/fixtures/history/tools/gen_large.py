"""Generates large, realistic import files for performance runs, so no big file has to be committed.

usage:
  python3 -I gen_large.py goodreads  OUT.csv [--rows 20000] [--review-share 0.15] [--seed 1]
  python3 -I gen_large.py clippings  OUT.txt [--rows 50000] [--seed 1]
  python3 -I gen_large.py readwise   OUT.csv [--rows 50000] [--seed 1]

Goodreads rows follow the real 24-column export (LF line ends, no BOM, ISBNs wrapped as ="...", dates yyyy/mm/dd,
ratings 0-5 with 0 = unrated, ~215 bytes per row without a review). Shelf mix is taken from real exports:
~75% read, ~20% to-read, ~4% currently-reading, ~1% a custom exclusive shelf (did-not-finish).
Titles and authors are invented (word salad); nothing comes from a real account.
"""
import argparse
import random

WORDS = ("amber lantern river quiet harbour winter orchard glass meadow silver hollow ember tide willow paper "
         "north garden letter stone salt crown fable echo marsh lark iron velvet atlas cedar thorn").split()
FIRST = "Mara Ilse Tomas Rhea Oskar Vela Ines Bram Noor Edda Cyril Juno Ansel Pia Lior Maren".split()
LAST = "Quill Ashdown Verhoeven Okafor Lindqvist Moreau Halloran Petrov Castellanos Nakamura Brennan Sorel".split()
GR_HEADER = ("Book Id,Title,Author,Author l-f,Additional Authors,ISBN,ISBN13,My Rating,Average Rating,Publisher,"
             "Binding,Number of Pages,Year Published,Original Publication Year,Date Read,Date Added,Bookshelves,"
             "Bookshelves with positions,Exclusive Shelf,My Review,Spoiler,Private Notes,Read Count,Owned Copies")


def q(value):
    return '"' + value.replace('"', '""') + '"' if any(c in value for c in ',"\n\r') else value


def isbn13(rng):
    stem = "978" + "".join(str(rng.randrange(10)) for _ in range(9))
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(stem))
    return stem + str((10 - total % 10) % 10)


def title(rng):
    words = [rng.choice(WORDS) for _ in range(rng.randint(1, 5))]
    text = " ".join(words).title()
    if rng.random() < 0.1:
        text += ", Volume %d" % rng.randint(1, 9)
    if rng.random() < 0.15:
        text += " (The %s Cycle, #%d)" % (rng.choice(WORDS).title(), rng.randint(1, 7))
    return text


def date(rng, start=2008, end=2026):
    return "%04d/%02d/%02d" % (rng.randint(start, end), rng.randint(1, 12), rng.randint(1, 28))


def goodreads(out, rows, review_share, rng):
    with open(out, "w", encoding="utf-8", newline="") as fh:
        fh.write(GR_HEADER + "\n")
        for n in range(rows):
            first, last = rng.choice(FIRST), rng.choice(LAST)
            roll = rng.random()
            shelf = "read" if roll < 0.75 else "to-read" if roll < 0.95 else "currently-reading" if roll < 0.99 else "did-not-finish"
            read = shelf == "read"
            has_isbn = rng.random() < 0.8
            i13 = isbn13(rng) if has_isbn else ""
            review = ""
            if read and rng.random() < review_share:
                paras = ["<br/><br/>".join(" ".join(rng.choice(WORDS) for _ in range(rng.randint(20, 120)))
                                           for _ in range(rng.randint(1, 4)))]
                review = paras[0]
                if rng.random() < 0.05:
                    review = review + "\n" + review  # a few reviews carry raw line breaks
            fields = [
                str(1000 + n), q(title(rng)), q("%s %s" % (first, last)), q("%s, %s" % (last, first)),
                q("%s %s" % (rng.choice(FIRST), rng.choice(LAST))) if rng.random() < 0.1 else "",
                '"=""%s"""' % (i13[3:12] + "0" if has_isbn else ""), '"=""%s"""' % i13,
                str(rng.choice([0, 0, 0, 3, 4, 4, 5]) if read else 0), "%.2f" % rng.uniform(3, 4.6),
                q(rng.choice(["Invented Press", "Paper Lantern Books", "Harbour & Sons", ""])),
                rng.choice(["Paperback", "Hardcover", "Kindle Edition", "ebook", "Audiobook"]),
                str(rng.randint(90, 1200)), str(rng.randint(1950, 2025)), str(rng.randint(1800, 2025)),
                date(rng) if read and rng.random() < 0.6 else "", date(rng),
                "" if shelf in ("read",) else shelf, "" if shelf == "read" else "%s (#%d)" % (shelf, rng.randint(1, 500)),
                shelf, q(review), "", "", str(1 if read else 0), "0",
            ]
            fh.write(",".join(fields) + "\n")


def clippings(out, rows, rng):
    books = [("%s (%s, %s)" % (title(rng), rng.choice(LAST), rng.choice(FIRST))) for _ in range(max(1, rows // 60))]
    with open(out, "w", encoding="utf-8", newline="") as fh:
        fh.write("﻿")
        for n in range(rows):
            book = rng.choice(books)
            start = rng.randint(1, 9000)
            kind = rng.choices(["Highlight", "Note", "Bookmark"], [0.85, 0.1, 0.05])[0]
            where = "Location %d-%d" % (start, start + rng.randint(0, 6)) if kind == "Highlight" else "Location %d" % start
            body = "" if kind == "Bookmark" else " ".join(rng.choice(WORDS) for _ in range(rng.randint(5, 90)))
            fh.write("%s\r\n- Your %s on page %d | %s | Added on Monday, January %d, 2024 %d:%02d:%02d AM\r\n\r\n%s\r\n==========\r\n"
                     % (book, kind, start // 15 + 1, where, rng.randint(1, 28), rng.randint(1, 12),
                        rng.randint(0, 59), rng.randint(0, 59), body))


def readwise(out, rows, rng):
    with open(out, "w", encoding="utf-8", newline="") as fh:
        fh.write("Highlight,Book Title,Book Author,Amazon Book ID,Note,Color,Tags,Location Type,Location,Highlighted at,Document tags\n")
        books = [(title(rng), "%s %s" % (rng.choice(FIRST), rng.choice(LAST))) for _ in range(max(1, rows // 40))]
        for _ in range(rows):
            t, a = rng.choice(books)
            text = " ".join(rng.choice(WORDS) for _ in range(rng.randint(5, 80)))
            note = " ".join(rng.choice(WORDS) for _ in range(rng.randint(2, 20))) if rng.random() < 0.1 else ""
            fh.write(",".join(q(x) for x in [text, t, a, "", note, "yellow", "", "location", str(rng.randint(1, 9000)),
                                              "2024-%02d-%02d 10:00:00+00:00" % (rng.randint(1, 12), rng.randint(1, 28)), ""]) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["goodreads", "clippings", "readwise"])
    parser.add_argument("out")
    parser.add_argument("--rows", type=int, default=None)
    parser.add_argument("--review-share", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    if args.kind == "goodreads":
        goodreads(args.out, args.rows or 20000, args.review_share, rng)
    elif args.kind == "clippings":
        clippings(args.out, args.rows or 50000, rng)
    else:
        readwise(args.out, args.rows or 50000, rng)
