# Third-party notices

The project license applies to original Mothli code. Vendored and dependency code keeps
its original license.

## Foliate JS

`frontend/src/vendor/foliate-js` is derived from
[Foliate JS](https://github.com/johnfactotum/foliate-js), Copyright John Factotum, under the MIT
License. Its license is preserved at `frontend/src/vendor/foliate-js/LICENSE`.

## PDF.js and bundled font/CMap assets

The vendored Foliate tree includes PDF.js files under
`frontend/src/vendor/foliate-js/vendor/pdfjs`. The JavaScript and CSS files carry their Apache-2.0
notices. CMap and font licenses are preserved beside those assets in `cmaps/LICENSE` and the
`standard_fonts/LICENSE_*` files.

## Package dependencies

Python and npm packages are not relicensed by this repository. Refer to their package metadata and
installed license files for applicable terms.


## Free-library cover thumbnails

The WebP files in `frontend/src/library/art` are thumbnails of the corresponding
Project Gutenberg editions. Each filename is the Gutenberg ebook number. The
source for number N is `https://gutenberg.pglaf.org/cache/epub/N/pgN.cover.medium.jpg`.

The WebP files in `frontend/public/book-covers` (the free library's book pages, `/library/<slug>`)
are thumbnails of the same covers, made by `backend/scripts/build_book_pages.py`. The lines quoted
on those pages are from the books' Project Gutenberg editions, which are in the public domain in
the United States.

## WordNet

The dictionary in `frontend/public/assets/dictionary/en-1` is made from
[WordNet 3.0](https://wordnet.princeton.edu/) by `backend/scripts/build_dictionary.py`: single words,
with their meanings shortened and some left out ([ADR 0067](docs/adr/0067-look-up-a-word-or-a-name.md)).
Its license, also kept beside the files:

```text
WordNet Release 3.0

This software and database is being provided to you, the LICENSEE, by
Princeton University under the following license.  By obtaining, using
and/or copying this software and database, you agree that you have
read, understood, and will comply with these terms and conditions.:

Permission to use, copy, modify and distribute this software and
database and its documentation for any purpose and without fee or
royalty is hereby granted, provided that you agree to comply with
the following copyright notice and statements, including the disclaimer,
and that the same appear on ALL copies of the software, database and
documentation, including modifications that you make for internal
use or for distribution.

WordNet 3.0 Copyright 2006 by Princeton University.  All rights reserved.

THIS SOFTWARE AND DATABASE IS PROVIDED "AS IS" AND PRINCETON
UNIVERSITY MAKES NO REPRESENTATIONS OR WARRANTIES, EXPRESS OR
IMPLIED.  BY WAY OF EXAMPLE, BUT NOT LIMITATION, PRINCETON
UNIVERSITY MAKES NO REPRESENTATIONS OR WARRANTIES OF MERCHANT-
ABILITY OR FITNESS FOR ANY PARTICULAR PURPOSE OR THAT THE USE
OF THE LICENSED SOFTWARE, DATABASE OR DOCUMENTATION WILL NOT
INFRINGE ANY THIRD PARTY PATENTS, COPYRIGHTS, TRADEMARKS OR
OTHER RIGHTS.

The name of Princeton University or Princeton may not be used in
advertising or publicity pertaining to distribution of the software
and/or database.  Title to copyright in this software, database and
any associated documentation shall at all times remain with
Princeton University and LICENSEE agrees to preserve same.
```

## App Store badge

The unmodified [Download on the App Store badge](https://tools.applemediaservices.com/api/badges/download-on-the-app-store/black/en-us?size=250x83)
in `frontend/public/apps/app-store.svg` belongs to Apple. Its use is subject to Apple's
[marketing guidelines](https://developer.apple.com/app-store/marketing/guidelines/).
