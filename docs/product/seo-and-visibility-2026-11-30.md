# Search and visibility: what shipped, and what's left

30 November 2026. Read from `main` at 335848d against the live site, https://mothli.com.

## A. For the owner

**Where it stood.** mothli.com was live and readable without JavaScript (the front page and the four small-print pages are written out by the server). Crawlers, including GPTBot, ClaudeBot and PerplexityBot, all got 200. But there was no sitemap, robots.txt was only Cloudflare's content-signal comments, and canonical addresses were relative. Pages had no link-preview image, no Twitter card and no structured data. The title, "A little company between the pages", had none of the words people search for. Search engines had five pages to index, four of them legal pages. `www.mothli.com` does not resolve at all.

**What this branch adds:**

- **Every public page's head.** Absolute canonical URL, robots directives, full Open Graph and Twitter `summary_large_image` tags, and a 1200 × 630 link-preview image (`frontend/public/mothli-card.png`).
- **A front page that says what it is in search results.** Title: "Mothli: Spoiler-Free AI Reading Companion & EPUB Reader". Description: "…an AI reading companion that only knows the book as far as you’ve read…"
- **Structured data on the front page.** `Organization`, `WebSite` and `WebApplication` (free offer, feature list). No ratings or reviews, since there are none to cite.
- **13 new public pages** (guides, comparisons and their two indexes), written out as plain HTML at build time, with `Article`, `BreadcrumbList` and `FAQPage` data. No script runs on them. Each page lists its questions visibly, and the same questions go into its `FAQPage` data.
- **`/sitemap.xml`, `/robots.txt` and `/llms.txt`**, generated at build time from the same list, so they cannot drift.
- **Links from the front page's footer** to Guides and Compare, so the new pages are found and crawled.

| Page | Searches it is written for |
|---|---|
| `/guides/spoiler-free-book-recaps` | spoiler free book summary / recap, story so far, remind me what happened in a book |
| `/guides/character-list-without-spoilers` | who is [character] without spoilers, [book] character list, forgot who a character is |
| `/guides/ai-reading-companion` | AI reading companion / assistant, chat with a book, AI that doesn't spoil books |
| `/guides/read-epub-online` | read epub online, epub reader online free, read epub on iPhone without app, mobi/azw3/fb2 reader |
| `/guides/free-classic-books-online` | read classic books free online, public domain books, Project Gutenberg reader |
| `/guides/get-back-into-a-book` | how to get back into a book, forgot what happened in a book I stopped reading |
| `/compare/best-ai-reading-companions` | best AI reading app 2026, spoiler-free AI book app, AI book companion |
| `/compare/kindle-x-ray` | Kindle X-Ray alternative, X-Ray for EPUB / sideloaded books, Ask This Book outside the US |
| `/compare/chatgpt` | ChatGPT book summary without spoilers, can ChatGPT spoil a book |
| `/compare/bookpal` | BookPal alternative (Android, web) |
| `/compare/readwise-reader` | Readwise Reader / Ghostreader alternative for fiction |

**What the pages deliberately don't claim.** The reading-history import (Goodreads, StoryGraph, Kindle clippings…) is not offered on mothli.com yet (`main.tsx`: hosted mode has no history import), so no page mentions it. Add `/guides/import-goodreads` and similar pages when it ships; the research says that cluster has high search interest. The comparisons also say where Mothli costs more and has no trial (BookPal is $9.99/$59.99 with a 7-day trial).

## B. Things only you can do (sign-ins)

In order of value. Each item says what I can do once you're signed in, in Claude's browser pane or the `cf` CLI.

1. **Deploy this branch.** Nothing above is live until the images are rebuilt and deployed.
2. **Google Search Console** (https://search.google.com/search-console). Add a *Domain* property for `mothli.com`. It asks for a DNS TXT record: sign in to Cloudflare (`cf` CLI) and I can add it. Then submit `https://mothli.com/sitemap.xml` and request indexing of the front page and the two indexes.
3. **Bing Webmaster Tools** (https://www.bing.com/webmasters). Import the site from Search Console. Bing's index feeds ChatGPT search, Copilot and DuckDuckGo, so this matters for AI answers as much as for Bing. It also gives an IndexNow key, which can be wired into the build later.
4. **Cloudflare** (the `cf` CLI, signed in):
   - Add `www.mothli.com` (it doesn't resolve today) and redirect it to `https://mothli.com` with a 301.
   - Under AI Crawl Control, check that AI crawlers are not blocked. Cloudflare's managed robots.txt currently adds only comments; decide the content signals (I'd suggest `search=yes, ai-input=yes`; `ai-train` is your call).
5. **Product Hunt.** BookPal, Fantasy Read and Book Discussion all launched there. The Product Hunt connector in this session can draft the launch once your account is connected; you submit.
6. **Free directory listings:** AlternativeTo (list Mothli as an alternative to Kindle, Readwise Reader, BookPal and Goodreads), SaaSHub, Indie Hackers. Paid but cheap: There's An AI For That (about $49 one-time). Skip Futurepedia ($497) for now. Each one creates an account, so you sign up and I fill in the listing for you to submit.
7. **Ahrefs (or Similarweb) via `/mcp`.** The keyword volumes in the research are estimates from search results, not measured data. With Ahrefs connected I can measure them and re-rank the pages.
8. **Social profiles** (X, Instagram, TikTok for BookTok, Bluesky, Reddit). Once they exist, add them as `sameAs` on the `Organization` in `frontend/src/public/seo.ts`.

## C. Product changes that would help ranking and sign-ups (your call)

- **The front page's H1** is "Read with a friend in the margin." It's lovely, but it contains no search words. Search engines weigh H1 text heavily. A small line above it ("A spoiler-free AI reading companion") would carry the keyword without changing the voice.
- **A free trial of the companion.** Every close competitor offers 7 days (BookPal, Inkspell, Bookwise). ADR 0046 chose none, so this is a conversion question, not an SEO one.
- **A no-sign-up taste of the companion** (the front page's Pride and Prejudice demo is close). Show HN asks that a product be easy to try "without barriers such as signups"; the chapter-stamping mechanism is a good HN story.
- **Per-book pages for public-domain classics** (`/library/pride-and-prejudice`: read free, a who's-who by chapter, ask Mothli). This is the largest search opportunity, with very high combined volume. Seven Reads already runs this kind of page. Only do it for public-domain titles: per-title AI recaps of copyrighted books carry copyright and thin-content risk.

## D. Competitors (checked 30 November 2026)

**Direct (AI limited to what you've read):**

| Competitor | Platform | Price | Notes |
|---|---|---|---|
| BookPal | iOS | $9.99 / $59.99, trial | |
| Kindle Ask This Book / Story So Far | Kindle | Included | US only, selected store titles. X-Ray doesn't work on sideloaded books. |
| Google Play Books "Book Insights" | Play Books | Unknown | English only. The big platform to watch. |
| Inkspell | Android companion app | $9.99 / $89.99 | |
| Seven Reads | iPhone and web | Unknown | Closest in shape to Mothli: Gutenberg library, per-book SEO pages. |
| Fabulè | Web | Unknown | |
| SuperSummary Story Recap | Web | Unknown | Ranks for "spoiler free book recap". |

**Adjacent:** Readwise Reader (Ghostreader), ReadAware, Readest (strong for "read epub online"), Fable, StoryGraph, Goodreads, BookFusion, Apple Books, Kobo (AI recap announced), Libby.

**Mothli's honest differentiators:**

- Reader, companion and library in one place, in any browser.
- A spoiler mechanism you can explain (facts stamped by chapter, bounded by the bookmark), not just an instruction to the AI.
- Your own EPUBs plus FB2/MOBI/AZW3 conversion.
- Reading free forever.
- Not tied to the US or to one store.

**Weaknesses:**

- Highest companion price in the set, and no trial.
- No App Store or Play listing.
- Sign-in before trying.

## E. Measuring it

After deploying, Search Console's Pages report should show all 18 sitemap addresses indexed within a few weeks. Check the Performance report for impressions on the target searches above. Link previews can be checked with https://www.opengraph.xyz/ or by pasting a URL into Slack or iMessage. Structured data can be checked with https://search.google.com/test/rich-results.
