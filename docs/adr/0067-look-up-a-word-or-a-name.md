# ADR 0067 — Look up a word or a name from the text

Proposed for review, 22 December 2026. Extends [ADR 0038](0038-selection-assistance-and-chapter-closeout.md)
(help with a picked passage) and [ADR 0063](0063-places-groups-things-name-search-and-encounter-history.md) (the Cast).

## What a reader sees

Picking text opens the selection sheet, as before. Under the picked text it now also shows one of:

- **A name's card.** When the text is, whole, a name or alias in the Cast, a button ("Who is Darcy?",
  "About Pemberley") opens the same card a tapped name opens. The names are the list the page already
  holds: cut at the bookmark by the server, and empty while Mothli is closed to the reader
  (`useMothliClosed`), but for the one book of a free taste (ADR 0066). There is no other gate and no new request. The near matches of the Cast's
  search are not used, or "will" would mean William. "St. James’s" is tried as picked, then without its ’s.
- **A word's meaning.** One to three of its commonest senses (two on a phone, none beside an open note),
  for every reader, with no AI call. A name takes its place, so a Rose the reader has met is not a shrub.
- **Nothing**, for a passage, an unknown word, a word cut short (’tis, th’), a word with a capital that
  WordNet never met in its texts (Peter, Bennet: most likely a name), the title "Miss", a book whose file declares a language other than
  English, or a file that does not arrive. A book that declares no language counts as English.

Tapped names, the page's own taps and hosted mode's lack of Explain, Define and Translate are unchanged.

## The dictionary

Princeton WordNet 3.0, single words only, in `frontend/public/assets/dictionary/en-1`: one JSON file
for each first two letters, 410 files, 8.3 MB, 2.6 MB compressed. Its licence allows any use while its
notice goes with every copy: it is in that folder, linked from the sheet, and in `THIRD_PARTY_NOTICES.md`.

- **Source and rebuilding.** `backend/scripts/build_dictionary.py <wordnet.zip>` writes the folder from
  NLTK's package of WordNet 3.0 (`packages/corpora/wordnet.zip` in github.com/nltk/nltk_data). It refuses
  a file whose SHA-256 is not the one it names, fetches nothing, and gives the same bytes each time.
- **Forms.** Irregular forms ("geese") are in the files with their base word and its part of speech, so a
  lookup reads one file and "wound" brings in the verb "wind", not the weather. Regular endings are
  WordNet's own rules, in `dictionary.ts`. A plural or an "-ing" or "-ed" word that has a meaning of its own
  ("laying", of eggs) shows its base word's too, when WordNet met that in its texts. "Hoped" is hope and
  "hopped" is hop: with one consonant after one vowel, the verb that ends in e is the only one taken. Four of
  WordNet's own comparatives are dropped, because they are words of their own (dryer, flatter, offer, squatter).
- **Order.** WordNet counts how often each sense was met in a sample of texts. The commonest sense of
  each word and part of speech comes first, then further senses: "rose" is to rise, the flower and the
  colour, not three ways to rise. The script writes this as one weight for each sense; the browser only
  sorts by it. The texts are American, so "colour" takes the counts of "color". Of senses counted alike, a
  sexual one comes last. No sense is shown twice.
- **Short.** A sense over 80 characters keeps the whole clauses that fit in 80, or is cut at 120 when it
  has none; the sheet shows at most 190 characters of senses, and always the first one whole.
- **Left out.** People and places, and entries of several words. Pronouns, determiners, prepositions,
  conjunctions, modal verbs and the forms of "be", unless WordNet reads them as a reader does
  ("before", "both"): it knows "his" as the plural of "hi" and "might" as strength. Abbreviations; senses
  WordNet marks or words as obscene, offensive or a slur, even when the word has no other; senses that only
  repeat the word. Seven single senses that mislead or say nothing ("do": engage in). "John" and "Maria" are
  taken as never met, though WordNet met each once or twice as a word (a toilet, a plain on the moon).
  The lists are in the script.

## Privacy

The browser asks Mothli for the file of two letters, without cookies or a referrer, and finds the word
itself. The word, the book and the reader are not in the request. `/assets/*` does not pass through the
analytics gateway (D60) and Caddy keeps no access log. The files a reader has used stay in the browser's
cache, also after signing out, as the rest of the app's code does.

## Caching

`/assets/*` is sent as immutable for a year, so changed data needs a new folder (`en-2`), never new
bytes in `en-1`. The service worker lists none of these files; it keeps each one the first time it is
used, which is what makes a lookup work offline. Another language would be another folder.

## Rejected

- **Wiktionary** (through kaikki.org): more old words, but 3.4 GB to cut down, and share-alike.
- **Open English WordNet 2026**: newer words, CC BY 4.0. Can replace 3.0 later as `en-2`.
- **A dictionary service**: tells a third party what is being read.
- **A route on Mothli's server**: would receive the word itself.
- **"No meaning found"**: it would show for most names and say nothing useful.

The iOS and Android apps draw their own selection menu, so they do not have this yet. `dictionary.ts`
and `entityNamed` (`companion/storySearch.ts`) use neither React nor the DOM, and `lookUp` takes the function
that reads a file, so another client can fetch the same files its own way.
