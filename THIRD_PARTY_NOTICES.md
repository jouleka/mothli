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

## App Store badge

The unmodified [Download on the App Store badge](https://tools.applemediaservices.com/api/badges/download-on-the-app-store/black/en-us?size=250x83)
in `frontend/public/apps/app-store.svg` belongs to Apple. Its use is subject to Apple's
[marketing guidelines](https://developer.apple.com/app-store/marketing/guidelines/).
