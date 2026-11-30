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

## B. Off-site setup

**Done on 30 November 2026.** The verification records are in Cloudflare DNS, each with a comment saying what it is for. Don't remove them, or the site loses its verification.

- **Google Search Console:** `mothli.com` is verified as a Domain property (TXT `google-site-verification=…`).
- **Bing Webmaster Tools:** `https://mothli.com/` is added and verified (CNAME `889979b9351ec103049e2fe234e06d08` → `verify.bing.com`, not proxied). Bing's index feeds ChatGPT search, Copilot and DuckDuckGo.
- **Ahrefs Webmaster Tools:** the "Mothli" project is verified (TXT `ahrefs-site-verification_…`), with a weekly site audit on Mondays. Web Analytics was skipped, because Mothli loads no outside scripts. Keywords Explorer needs a paid plan, so volumes were measured in Bing's Keyword Research instead (section F).
- **Cloudflare:** `www.mothli.com` is a proxied record with a 301 redirect rule to `https://mothli.com`; path and query are kept. Bot settings were checked: AI crawler blocking, AI training blocking and crawler protection are all off, and the managed robots.txt is off, so nothing blocks search or AI crawlers.

**Still to do:**

1. **Deploy** (runbook, section 3: `git pull`, then `docker compose -f deploy/compose.yaml up -d --build --wait`). Nothing in section A is live until then.
2. **After deploying:**
   - Submit `https://mothli.com/sitemap.xml` in Search Console and in Bing.
   - Request indexing of `/`, `/guides` and `/compare`.
3. **Product Hunt.** BookPal, Fantasy Read and Book Discussion all launched there. The Product Hunt connector can draft the launch once the owner's account is connected; the owner submits.
4. **Free directory listings:** AlternativeTo (as an alternative to Kindle, Readwise Reader, BookPal and Goodreads), SaaSHub, Indie Hackers. Paid but cheap: There's An AI For That (about $49 one-time). Skip Futurepedia ($497) for now. The owner creates each account and submits each listing.
5. **Social profiles** (X, Instagram, TikTok for BookTok, Bluesky, Reddit). Once they exist, add them as `sameAs` on the `Organization` in `frontend/src/public/seo.ts`.
6. **Content signals:** search and AI answers aren't restricted today. Whether to state `ai-train=no` is the owner's call.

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

## F. Measured search volumes (Bing, 30 November 2026)

These are from Bing Webmaster Tools' Keyword Research, US, English. The figures are exact-match impressions on Bing, totalled over the data Bing had: 6 June – 28 November 2026, about 25 weeks. Bing is a small share of search, so Google's figures are usually several times higher, but the proportions tend to hold.

| Search | Impressions | Trend | Page |
|---|---|---|---|
| project gutenberg | 56,209 | Rising | `/guides/free-classic-books-online`; per-book pages (in progress) |
| pride and prejudice | 29,283 | Rising | Per-book pages |
| gutenberg project | 16,804 | Rising | As "project gutenberg" |
| epub reader | 11,173 | Steady | `/guides/read-epub-online` |
| pride and prejudice jane austen | 3,423 | Rising strongly | Per-book pages |
| project gutenberg ebooks | 2,408 | Rising | Free classics |
| ebook reader | 1,892 | Flat to rising | EPUB reader |
| epub reader online | 1,295 | Slight decline | EPUB reader |
| pride and prejudice characters | 1,117 | Rising | Per-book character pages |
| open epub file | 1,015 | Flat | EPUB reader |
| readwise reader | 774 | Slight decline | `/compare/readwise-reader` |
| read epub online | 297 | Flat | EPUB reader |
| character list | 164 | Flat; mostly games | — |
| goodreads alternative | 90 | Flat | Future import guide |
| story so far | 41 (broad 2,233) | Broad rising | Recaps |

These searches had **no data on Bing**:
- spoiler free book summary
- remind me what happened in book
- ai reading companion
- ai reading assistant
- ai book app
- chat with a book
- chatgpt book summary
- kindle x-ray
- x-ray for epub
- read classic books free online
- free classic books
- read pride and prejudice online
- how to get back into a book
- bookpal app

**What it means:**

- **Traffic will come from two places.** One is the EPUB reader searches; the guide is now titled "A free online EPUB reader" to match them. The other is the classics: "project gutenberg", the titles themselves, and "[title] characters", which the per-book pages target.
- **The AI-companion searches are a new category with little search demand yet.** Those pages are still worth having:
  - they turn visitors into readers;
  - AI assistants cite them when asked to recommend apps (Bing's index feeds ChatGPT search and Copilot);
  - they rank early, before competitors arrive.
- **Recheck in Search Console four to eight weeks after deploying.** Google's own impressions for these pages are the real measure.
