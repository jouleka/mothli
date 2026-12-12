/** The comparisons (model.ts): Mothli beside the other ways readers get help with a book. What
 * they say about another product is what its own pages, or the press cited, said on the date
 * given; where something could not be checked, they say so. They say where Mothli costs more or
 * does less, too. */
import { Choose, CompareTable, Out, Part, Verdict } from "./GuidePage";
import type { Guide } from "./model";

const UPDATED = "2026-11-30";
const CHECKED = "30 November 2026";
const REVISED = "2026-12-12";
/** Mothli's own prices when these pages were written; the front page always has the current ones. */
const MOTHLI_PRICE = "Reading is free. The companion costs $12.99 a month or $79.99 a year in the US";

export const COMPARISONS: Guide[] = [
  {
    path: "/compare/best-ai-reading-companions",
    section: "compare",
    title: "The best AI reading companions in 2026, compared",
    searchTitle: "Best AI Reading Companion Apps (2026): Spoiler-Free Compared",
    description:
      "Mothli, BookPal, Kindle’s Ask This Book, Google Play Books, Inkspell, Seven Reads and ChatGPT compared: spoilers, your own books, platforms and price.",
    lede:
      "Reading apps with an AI you can ask about the book have arrived quickly. The question that separates them is simple: does the AI only know the pages you’ve read? Here’s how the main options compare, as their own pages described them on " + CHECKED + ".",
    updated: REVISED,
    body: () => (
      <>
        <Part title="What to look for">
          <ul>
            <li><strong>A real spoiler boundary.</strong> Is the AI limited to the pages you’ve read, or only asked not to spoil?</li>
            <li><strong>Your books.</strong> Can you bring your own EPUBs, or only titles from one store’s catalogue?</li>
            <li><strong>Where it runs.</strong> One phone platform, one country, or any browser?</li>
            <li><strong>Reader and companion together,</strong> or a companion app you switch to from another reader?</li>
            <li><strong>Price,</strong> and whether reading itself is free.</li>
          </ul>
          <p>
            We make Mothli, so read this with that in mind. We’ve tried to describe every product the way
            its own pages do, linked each one, and said where Mothli costs more.
          </p>
        </Part>
        <Part title="At a glance">
          <div className="gd-table-wrap">
            <table className="gd-table gd-table--stack">
              <caption className="pp-quiet">As described by each product’s own pages or the press cited, {CHECKED}.</caption>
              <thead>
                <tr><th scope="col">Product</th><th scope="col">Limited to what you’ve read?</th><th scope="col">Your own EPUBs?</th><th scope="col">Where</th></tr>
              </thead>
              <tbody>
                <tr><th scope="row">Mothli</th><td data-label="Limited to what you’ve read?" className="gd-yes"><span className="gd-mark" aria-hidden="true" />Yes: notes stamped by chapter, bounded by your bookmark</td><td data-label="Your own EPUBs?" className="gd-yes"><span className="gd-mark" aria-hidden="true" />Yes (plus FB2, MOBI, AZW3 without DRM)</td><td data-label="Where">Any browser; installable</td></tr>
                <tr><th scope="row">BookPal</th><td data-label="Limited to what you’ve read?" className="gd-yes"><span className="gd-mark" aria-hidden="true" />Yes (“Spoiler Shield”)</td><td data-label="Your own EPUBs?" className="gd-yes"><span className="gd-mark" aria-hidden="true" />Yes</td><td data-label="Where">iPhone; Android announced</td></tr>
                <tr><th scope="row">Kindle Ask This Book / Story So Far</th><td data-label="Limited to what you’ve read?" className="gd-yes"><span className="gd-mark" aria-hidden="true" />Yes, by default</td><td data-label="Your own EPUBs?" className="gd-no"><span className="gd-mark" aria-hidden="true" />No: selected Kindle store titles</td><td data-label="Where">Kindle app and devices; US</td></tr>
                <tr><th scope="row">Google Play Books “Book Insights”</th><td data-label="Limited to what you’ve read?">Recaps cover what you’ve read</td><td data-label="Your own EPUBs?">Requires an eligible Play Books title</td><td data-label="Where">Android, iOS, web; English</td></tr>
                <tr><th scope="row">Inkspell</th><td data-label="Limited to what you’ve read?" className="gd-yes"><span className="gd-mark" aria-hidden="true" />Yes, by chapter</td><td data-label="Your own EPUBs?" className="gd-yes"><span className="gd-mark" aria-hidden="true" />Yes (EPUB); you read elsewhere</td><td data-label="Where">Android; iOS waitlist</td></tr>
                <tr><th scope="row">Seven Reads</th><td data-label="Limited to what you’ve read?" className="gd-yes"><span className="gd-mark" aria-hidden="true" />Yes</td><td data-label="Your own EPUBs?" className="gd-yes"><span className="gd-mark" aria-hidden="true" />Yes (EPUB, PDF)</td><td data-label="Where">iPhone and web</td></tr>
                <tr><th scope="row">ChatGPT and other chatbots</th><td data-label="Limited to what you’ve read?" className="gd-no"><span className="gd-mark" aria-hidden="true" />No: it doesn’t know where you are</td><td data-label="Your own EPUBs?">Uploads, but sees the whole book</td><td data-label="Where">Everywhere</td></tr>
              </tbody>
            </table>
          </div>
        </Part>
        <Part title="Mothli">
          <p>
            A reader and a companion in one, in the browser. Bring your own DRM-free EPUBs or pick from a
            free library of public-domain classics. Mothli keeps notes on the book chapter by chapter,
            each stamped with the chapter that revealed it, and is only given what comes before your
            bookmark: a chat beside the page, a who’s who, and the story so far.{" "}
            {MOTHLI_PRICE}. There is no free trial of the companion.
          </p>
        </Part>
        <Part title="BookPal">
          <p>
            An iPhone app built around “TV-style” recaps that never read ahead, with a photo-of-the-page
            feature to set your place. Its site listed a free tier and Premium at $9.99 a month or $59.99
            a year with a 7-day trial, so it costs less than Mothli and you can try it first. Android was
            “coming soon”. <a href="/compare/bookpal">Mothli vs BookPal in detail</a>.{" "}
            <Out href="https://www.getbookpal.com/">getbookpal.com</Out>
          </p>
        </Part>
        <Part title="Kindle: Ask This Book, Story So Far and X-Ray">
          <p>
            Amazon’s features are built into Kindle and limited to your progress by default, but they
            cover selected Kindle store titles, and Ask This Book launched in the US Kindle iPhone app.
            X-Ray generally doesn’t work on books you add yourself.{" "}
            <a href="/compare/kindle-x-ray">Mothli vs Kindle X-Ray in detail</a>.
          </p>
        </Part>
        <Part title="Google Play Books: Book Insights">
          <p>
            Google announced Gemini-based “Catch me up” recaps and questions for Play Books titles in
            English, on Android, iOS and the web. Google requires an eligible title from its store.{" "}
            <a href="/compare/google-play-books">Mothli vs Google Play Books in detail</a>.{" "}
            <Out href="https://blog.google/products-and-platforms/platforms/google-play/book-insights-ios-million-ebooks/">Google’s announcement</Out> and{" "}
            <Out href="https://support.google.com/books/partner/answer/16994370?hl=en">eligibility rules</Out>
          </p>
        </Part>
        <Part title="Inkspell">
          <p>
            A companion app rather than a reader: you upload the EPUB, read wherever you like, and tell
            it your chapter for a glossary and recaps. Android, with iOS on a waitlist; $9.99 a month or
            $89.99 a year with a 7-day trial, as described by its maker.{" "}
            <Out href="https://theinkspell.com/">theinkspell.com</Out>
          </p>
        </Part>
        <Part title="Seven Reads">
          <p>
            The closest to Mothli in shape: a reader with a companion limited to the pages you’ve read, a
            public-domain library, and your own EPUB and PDF files, on iPhone and the web.{" "}
            <Out href="https://sevenreads.app/">sevenreads.app</Out>
          </p>
        </Part>
        <Part title="ChatGPT, Claude, Gemini and “chat with a file” tools">
          <p>
            General chatbots are excellent at many things, but they don’t know where your bookmark is,
            and many already know the whole plot of a well-known book. Upload the file and they see all
            of it. <a href="/compare/chatgpt">Why that matters, in detail</a>.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "What is the best spoiler-free AI reading app?",
        answer:
          "It depends on where you read. Mothli works in any browser with your own EPUBs and free classics, BookPal is an iPhone app, Kindle’s features cover selected Kindle store titles in the US, and Inkspell is an Android companion app. Look for one that limits the AI to the pages you have read.",
      },
      {
        question: "Is there an AI book companion that works with my own EPUB files?",
        answer:
          "Yes. Mothli, BookPal, Inkspell and Seven Reads accept your own EPUB files. Mothli also converts DRM-free FB2, MOBI and AZW3 files in the browser.",
      },
    ],
    related: [
      "/compare/kindle-x-ray", "/compare/google-play-books", "/compare/kobo", "/compare/chatgpt", "/compare/bookpal",
      "/compare/readwise-reader", "/compare/apple-books", "/compare/readest", "/compare/storygraph", "/compare/fable",
    ],
  },
  {
    path: "/compare/kindle-x-ray",
    section: "compare",
    title: "Mothli vs Kindle X-Ray, Ask This Book and Story So Far",
    searchTitle: "Kindle X-Ray Alternative for EPUBs: Mothli vs Kindle AI",
    description:
      "Kindle’s X-Ray and AI recaps cover Kindle store titles. Mothli brings a spoiler-free who’s who and story so far to your own EPUBs, in any browser, anywhere.",
    lede:
      "Where did you get your book? Kindle offers Ask This Book and Story So Far on selected store titles. Mothli works with your own DRM-free EPUBs and free classics in a browser.",
    updated: REVISED,
    body: () => (
      <>
        <Verdict>
          <Choose name="Mothli">
            <ul>
              <li>Your books are EPUBs from somewhere else: publishers, bundles, Kobo or Google exports without DRM, Standard Ebooks, Project Gutenberg.</li>
              <li>You want a <a href="/guides/character-list-without-spoilers">who’s who</a> and a <a href="/guides/spoiler-free-book-recaps">story so far</a> for those books.</li>
              <li>You switch between your phone and a computer while you read.</li>
              <li>You read books from more than one store.</li>
            </ul>
          </Choose>
          <Choose name="Kindle">
            <ul>
              <li>Your books are Kindle store purchases. Mothli can’t open copy-protected books.</li>
              <li>You read on a Kindle e-ink device and want everything on it.</li>
            </ul>
          </Choose>
        </Verdict>
        <Part title="Side by side">
          <CompareTable
            other="Kindle"
            rows={[
              ["Which books", "Your own DRM-free EPUB, FB2, MOBI and AZW3 files, and free public-domain classics", "Kindle store books. Ask This Book and Story So Far cover selected English titles"],
              ["Books you add yourself", "Yes: that’s what Mothli is for", "X-Ray generally doesn’t work on sideloaded books"],
              ["Spoilers", "Notes stamped with the chapter that revealed them; only what comes before your bookmark", "Ask This Book and Story So Far are limited to your progress by default"],
              ["Ask questions in your own words", "Yes, in a chat beside the page, in every book", "Yes, through the book menu or a highlighted passage in supported titles"],
              ["Where", "Any modern browser: phone, tablet, computer; installable", "Kindle apps and devices"],
              ["Countries", "Wherever Mothli is sold", "Ask This Book launched in the US"],
              ["Price", MOTHLI_PRICE, "No separate charge mentioned; you buy the Kindle books"],
            ]}
          />
          <p className="pp-quiet">
            See <Out href="https://www.aboutamazon.com/news/books-and-authors/kindle-recaps-feature-ebook-series-refreshers">Amazon’s guide to Kindle features</Out> (checked 12 December 2026).
            Earlier reporting checked on {CHECKED} includes{" "}
            <Out href="https://blog.the-ebook-reader.com/2025/12/16/new-ask-this-book-ai-feature-added-to-kindle-ios-app/">The eBook Reader</Out>,{" "}
            <Out href="https://bgr.com/2192985/kindle-cool-new-feature-story-so-far-june">BGR</Out> and{" "}
            <Out href="https://www.mobileread.com/forums/showthread.php?p=4150386">MobileRead</Out>. Amazon changes these features often.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Is there an X-Ray for EPUB books?",
        answer:
          "Mothli gives EPUB books a who’s who that grows as you read and a story so far that stops at your bookmark, in any browser. It works on your own DRM-free EPUBs and on free public-domain classics.",
      },
      {
        question: "Why doesn’t Kindle X-Ray work on my sideloaded book?",
        answer:
          "X-Ray depends on data Amazon prepares for books in its own store, so it generally isn’t available for books you add yourself. Mothli builds its notes from the text of the book you upload.",
      },
      {
        question: "Can I use Mothli with Kindle books?",
        answer:
          "Only with files that aren’t copy-protected. DRM-free MOBI and AZW3 files are converted to EPUB when you add them; Kindle store purchases with DRM cannot be opened.",
      },
    ],
    related: ["/compare/best-ai-reading-companions", "/compare/kobo", "/guides/character-list-without-spoilers", "/guides/read-epub-online"],
  },
  {
    path: "/compare/chatgpt",
    section: "compare",
    title: "Mothli vs ChatGPT for books without spoilers",
    searchTitle: "ChatGPT Book Questions Without Spoilers? Mothli vs ChatGPT",
    description:
      "Asking ChatGPT about a book you’re reading risks spoilers: it doesn’t know your page, and often knows the plot. How Mothli answers only from what you’ve read.",
    lede:
      "It’s tempting to ask ChatGPT, Claude or Gemini “who is this again?” halfway through a novel. They’ll often answer well, and sometimes tell you far more than you wanted. The reason is simple: they don’t know where your bookmark is.",
    updated: REVISED,
    body: () => (
      <>
        <Verdict>
          <Choose name="Mothli">
            <ul>
              <li>You’re midway through a novel and want the answer to stop at your bookmark.</li>
              <li>You’d like to read, highlight and ask questions on the same page.</li>
            </ul>
          </Choose>
          <Choose name="ChatGPT">
            <ul>
              <li>You’ve finished the book and want to discuss the ending.</li>
              <li>You want to compare books or brainstorm an essay.</li>
            </ul>
          </Choose>
        </Verdict>
        <Part title="Why general chatbots spoil books">
          <ul>
            <li><strong>They may already know the plot.</strong> Popular books, their summaries and their fan wikis are all over the internet a model learned from.</li>
            <li><strong>They don’t know your page.</strong> You can tell them, but nothing stops a reply drawing on later chapters.</li>
            <li><strong>“No spoilers” is a request, not a wall.</strong> A model asked to hide what it knows can still let it slip, in what it calls important or in a passing “before she leaves”.</li>
            <li><strong>Uploading the book doesn’t help.</strong> A “chat with your file” tool sees the whole book, ending included.</li>
          </ul>
        </Part>
        <Part title="How Mothli is different">
          <p>
            As you read, Mothli keeps notes on each chapter and marks when it learned each detail. When you ask something, it is given only
            the notes and passages from before your bookmark, and it says so when those pages don’t answer
            your question.
          </p>
        </Part>
        <Part title="Side by side">
          <CompareTable
            other="A general chatbot"
            rows={[
              ["Knows where you are in the book", "Yes: your bookmark, kept by the reader", "Only if you tell it, and it isn’t bound by it"],
              ["Uses later chapters", "Isn’t given them", "Can, from the upload or from what it already knows"],
              ["Answers about your edition", "Yes: from the text you’re reading", "From memory or the uploaded file"],
              ["Reader included", "Yes: shelf, highlights, notes, read aloud", "No"],
              ["Price", MOTHLI_PRICE, "Free and paid plans"],
            ]}
          />
          <p>
            General chatbots are still the better tool after you’ve finished a book, for essays, or for
            talking about the ending. Mothli is for while you’re reading.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Can ChatGPT summarize a book without spoilers?",
        answer:
          "You can ask it to, but it does not know where you are in the book and may already know the plot, so it can still reveal later events. A reading companion that is only given the chapters you have read, like Mothli, avoids this by design.",
      },
      {
        question: "Is Mothli built on ChatGPT?",
        answer:
          "Mothli’s replies are written by a model from an AI company named on Mothli’s privacy page. What makes Mothli spoiler-free is not the model but what it is given: only the notes and passages from before your bookmark.",
      },
    ],
    related: ["/guides/ai-reading-companion", "/compare/best-ai-reading-companions", "/guides/spoiler-free-book-recaps"],
  },
  {
    path: "/compare/bookpal",
    section: "compare",
    title: "Mothli vs BookPal: two spoiler-free reading companions",
    searchTitle: "BookPal Alternative: Mothli vs BookPal Compared",
    description:
      "BookPal and Mothli both keep their AI to the pages you’ve read. BookPal is an iPhone app and costs less; Mothli runs in any browser with a free library.",
    lede:
      "BookPal and Mothli agree on the important thing: an AI reading companion must never read ahead of you. They differ in where they run, what you can read, and what they cost.",
    updated: REVISED,
    body: () => (
      <>
        <Verdict>
          <Choose name="Mothli">
            <ul>
              <li>You read on Android, a Chromebook or a computer, or move between devices.</li>
              <li>You want reading and the companion in one place, with your highlights and notes beside the chat.</li>
              <li>You want <a href="/guides/free-classic-books-online">free classics</a> ready to read.</li>
              <li>You have FB2, MOBI or AZW3 files without DRM.</li>
            </ul>
          </Choose>
          <Choose name="BookPal">
            <ul>
              <li>You read on an iPhone and want an app from the App Store.</li>
              <li>Price matters most, or you’d like a free trial first.</li>
              <li>You like setting your place by taking a photo of a paper book’s page.</li>
            </ul>
          </Choose>
        </Verdict>
        <Part title="Side by side">
          <CompareTable
            other="BookPal"
            rows={[
              ["Spoiler boundary", "Notes stamped with the chapter that revealed them; only what comes before your bookmark", "“Spoiler Shield”, tracking your position by page"],
              ["Where", "Any modern browser: iPhone, Android, tablet, computer; installable", "iPhone; Android “coming soon”"],
              ["Your own books", "DRM-free EPUB, FB2, MOBI and AZW3", "Yes"],
              ["Free books", "A library of public-domain classics from Project Gutenberg", "The curated library is listed under Premium"],
              ["Reading itself", "Free: shelf, highlights, notes, read aloud", "Free tier"],
              ["Companion price", "$12.99 a month or $79.99 a year; no trial", "$9.99 a month or $59.99 a year; 7-day trial"],
            ]}
          />
          <p className="pp-quiet">
            BookPal details from <Out href="https://www.getbookpal.com/">getbookpal.com</Out> and its{" "}
            <Out href="https://www.producthunt.com/products/bookpal-ai-that-never-reads-ahead-of-you">Product Hunt page</Out>, {CHECKED}.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Is there a BookPal alternative for Android or the web?",
        answer:
          "Mothli runs in any modern browser, on Android, iPhone, tablets and computers, and keeps its AI to the pages you have read, like BookPal.",
      },
    ],
    related: ["/compare/best-ai-reading-companions", "/compare/kindle-x-ray", "/guides/ai-reading-companion"],
  },
  {
    path: "/compare/readwise-reader",
    section: "compare",
    title: "Mothli vs Readwise Reader and Ghostreader for novels",
    searchTitle: "Readwise Reader Alternative for Fiction: Mothli vs Ghostreader",
    description:
      "Readwise Reader’s Ghostreader helps you work with documents and highlights. Mothli lets you ask about a novel up to your bookmark.",
    lede:
      "Readwise Reader is a superb read-it-later app, and its AI, Ghostreader, helps you understand and remember what you read. Mothli is built for a different kind of reading: novels, where the worst thing an AI can do is tell you what happens next.",
    updated: REVISED,
    body: () => (
      <>
        <Verdict>
          <Choose name="Mothli">
            <ul>
              <li>You mostly read novels and want to ask about a character mid-chapter.</li>
              <li>You want a <a href="/guides/character-list-without-spoilers">who’s who</a> and <a href="/guides/spoiler-free-book-recaps">recaps</a> that stop where you stopped.</li>
              <li>You want reading itself to be free.</li>
            </ul>
          </Choose>
          <Choose name="Readwise Reader">
            <ul>
              <li>Most of your reading is articles, newsletters, research and nonfiction.</li>
              <li>You want every highlight from every app in one place, with spaced review.</li>
            </ul>
          </Choose>
        </Verdict>
        <Part title="Side by side">
          <CompareTable
            other="Readwise Reader"
            rows={[
              ["Built for", "Fiction and long books, read from start to finish", "Articles, newsletters, PDFs, EPUBs and highlights from everywhere"],
              ["AI spoiler boundary", "Only what comes before your bookmark", "Not described in its documentation"],
              ["Who’s who and story so far", "Yes, as far as you’ve read", "Not a built-in feature"],
              ["Free reading", "Yes: shelf, highlights, notes and a free classics library", "No free tier; trial"],
              ["Price", MOTHLI_PRICE, "Full Readwise costs $9.99 a month billed yearly. A third-party review lists $12.99 when billed monthly."],
            ]}
          />
          <p className="pp-quiet">
            Readwise details from <Out href="https://docs.readwise.io/reader/guides/ghostreader/overview">Readwise’s Ghostreader documentation</Out> and{" "}
            <Out href="https://www.readless.app/blog/readwise-reader-pricing-2026">a third-party pricing summary</Out>, {CHECKED}.
            We checked the annual rate on the <Out href="https://readwise.io/pricing">Readwise pricing page</Out> on 12 December 2026.
          </p>
        </Part>
      </>
    ),
    related: ["/compare/best-ai-reading-companions", "/compare/chatgpt", "/guides/read-epub-online"],
  },
  {
    path: "/compare/readest",
    section: "compare",
    title: "Mothli vs Readest: two ways to read EPUBs online",
    searchTitle: "Readest Alternative with a Spoiler-Free AI: Mothli vs Readest",
    description:
      "Readest is a free, open-source ebook reader for every platform. Mothli reads EPUBs in the browser and adds an AI companion that only knows what you’ve read.",
    lede:
      "Readest and Mothli both let you read your own EPUBs in a browser, with your place, highlights and notes synced. Readest is the broader reader, with apps for every platform and more file types. Mothli is a reader built around a spoiler-free companion for novels.",
    updated: UPDATED,
    body: () => (
      <>
        <Verdict>
          <Choose name="Mothli">
            <ul>
              <li>You read novels and want to ask “who is this again?” without being told what happens next.</li>
              <li>You want a <a href="/guides/character-list-without-spoilers">who’s who</a> and a <a href="/guides/spoiler-free-book-recaps">story so far</a> that stop at your bookmark.</li>
              <li>You want <a href="/library">free classics</a> ready to read, without setting up a catalogue.</li>
              <li>You’d rather open a browser tab than install anything.</li>
            </ul>
          </Choose>
          <Choose name="Readest">
            <ul>
              <li>You want a native app on your computer or phone, or one that’s open source.</li>
              <li>You read PDFs, comics (CBZ) or plain text as well as EPUBs.</li>
              <li>You want translation, dictionaries, side-by-side reading or deep control over the layout.</li>
              <li>You want a cheaper paid plan, or only a reader and no AI companion.</li>
            </ul>
          </Choose>
        </Verdict>
        <Part title="Side by side">
          <CompareTable
            other="Readest"
            rows={[
              ["Where", "Any modern browser: phone, tablet, computer; installable from the browser. No App Store or Google Play app", "Apps for macOS, Windows, Linux, Android and iOS, and a web version"],
              ["File types", "DRM-free EPUB; FB2, MOBI and AZW3 converted to EPUB when you add them", "EPUB, PDF, MOBI, AZW3, FB2, CBZ, TXT, HTML and Markdown"],
              ["Open source", "No", "Yes (AGPL-3.0)"],
              ["Free reading", "Yes: shelf, highlights, notes, bookmarks, read aloud, sync. Sign-in needed", "Yes: free plan with 500 MB of cloud sync storage on up to 3 devices"],
              ["Free books built in", "A library of public-domain classics from Project Gutenberg", "Connect OPDS catalogues and Calibre"],
              ["AI that answers questions about the book", "Yes, in a chat beside the page", "Not described on its pages; AI summaries are listed as being built"],
              ["Spoiler boundary", "Notes stamped with the chapter that revealed them; only what comes before your bookmark", "Not described"],
              ["Who’s who and story so far", "Yes, as far as you’ve read", "Not described"],
              ["Translation and dictionary", "No", "Yes: paragraph translation (DeepL and others) and dictionaries"],
              ["Paid plans", "Companion: $12.99 a month or $79.99 a year; no trial", "Plus $4.99 a month, Pro $9.99 a month (more storage, translation, AI tools); one-time storage packs"],
            ]}
          />
          <p className="pp-quiet">
            Readest details from <Out href="https://readest.com/">readest.com</Out>, its{" "}
            <Out href="https://readest.com/pricing">pricing page</Out> and its{" "}
            <Out href="https://github.com/readest/readest">GitHub README</Out>, {CHECKED}.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Is there a Readest alternative with an AI reading companion?",
        answer:
          "Mothli is a browser-based EPUB reader with an AI companion that is only given the chapters before your bookmark, so it can answer questions about a novel without spoiling it. Reading in Mothli is free; the companion is a paid plan.",
      },
      {
        question: "Can I read EPUB files online without installing anything?",
        answer:
          "Yes. Both Readest’s web version and Mothli open EPUB files in the browser. Mothli also converts DRM-free FB2, MOBI and AZW3 files, and has a free library of public-domain classics.",
      },
      {
        question: "Does Mothli read PDFs?",
        answer:
          "No. Mothli reads EPUB, and converts DRM-free FB2, MOBI and AZW3 files to EPUB. Readest also reads PDF, CBZ and TXT files.",
      },
    ],
    related: ["/guides/read-epub-online", "/compare/apple-books", "/compare/best-ai-reading-companions"],
  },
  {
    path: "/compare/google-play-books",
    section: "compare",
    title: "Mothli vs Google Play Books and its Book insights",
    searchTitle: "Google Play Books Alternative: Mothli vs Book Insights",
    description:
      "Google Play Books’ Book insights recaps English Play Books titles. Mothli brings a spoiler-free companion to your own EPUBs and free classics in any browser.",
    lede:
      "Google has added Book insights to Play Books: Gemini-written recaps and answers that, Google says, only draw on the text up to your current position. It covers a large catalogue of English titles from Google’s store. Mothli does a similar job for books you bring yourself.",
    updated: REVISED,
    body: () => (
      <>
        <Verdict>
          <Choose name="Mothli">
            <ul>
              <li>Your books are DRM-free EPUBs from elsewhere, or FB2, MOBI or AZW3 files.</li>
              <li>You want a <a href="/guides/character-list-without-spoilers">who’s who</a> that grows chapter by chapter as well as a recap.</li>
              <li>You want <a href="/library">free classics</a> with the companion ready on every one.</li>
              <li>Your book isn’t in English (Mothli’s companion still answers in English).</li>
            </ul>
          </Choose>
          <Choose name="Google Play Books">
            <ul>
              <li>You buy your ebooks from Google Play: Book insights is built into the app you already read in.</li>
              <li>You want a native app on Android or iPhone.</li>
              <li>You read PDFs.</li>
            </ul>
          </Choose>
        </Verdict>
        <Part title="Side by side">
          <CompareTable
            other="Google Play Books"
            rows={[
              ["Which books get the AI", "Every book on your shelf: your own DRM-free EPUBs and the free classics", "Over a million English Play Books ebooks, marked with a “Tools” badge"],
              ["Your own files", "EPUB; FB2, MOBI and AZW3 converted when you add them", "EPUB and PDF uploads for reading. Book insights requires an eligible title from Google Play."],
              ["Spoilers", "Notes stamped with the chapter that revealed them; only what comes before your bookmark", "“Designed to give spoiler-free answers” from the text up to your reading position"],
              ["Recap", "The story so far, up to your bookmark", "“Catch me up”: a recap of what you’ve read so far"],
              ["Ask questions", "Yes, in a chat beside the page", "Yes: suggested questions on a highlight, or “Ask Play Books”"],
              ["Who’s who", "Yes, growing as you read", "Not described in Google’s posts"],
              ["Languages", "Books in other languages too; the companion answers in English", "English titles"],
              ["Where", "Any modern browser; installable. No App Store or Google Play app", "Android and iOS apps, and the web reader"],
              ["Price", MOTHLI_PRICE, "No charge for Book insights mentioned; you buy the books (thousands are free)"],
            ]}
          />
          <p className="pp-quiet">
            Google Play Books details from Google’s posts of{" "}
            <Out href="https://blog.google/products-and-platforms/platforms/google-play/book-insights/">16 June 2026</Out> and{" "}
            <Out href="https://blog.google/products-and-platforms/platforms/google-play/book-insights-ios-million-ebooks/">2 September 2026</Out>, and its{" "}
            <Out href="https://support.google.com/googleplay/answer/11012086">help page on uploading files</Out>, checked {CHECKED}.
            We checked Google’s <Out href="https://support.google.com/books/partner/answer/16994370?hl=en">Book insights eligibility rules</Out> on 12 December 2026.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Does Google Play Books Book insights work on uploaded books?",
        answer:
          "Uploading a file alone doesn’t qualify it for Book insights. Google requires a purchase or rental entitlement for an eligible English EPUB. Mothli’s companion works with DRM-free EPUBs you add yourself.",
      },
      {
        question: "Is there a spoiler-free “Catch me up” for my own EPUBs?",
        answer:
          "Yes. Mothli’s story so far recaps a book up to your bookmark, and its companion answers questions using only the chapters before it, for your own DRM-free EPUBs and free classics, in any browser.",
      },
    ],
    related: ["/compare/best-ai-reading-companions", "/compare/kindle-x-ray", "/guides/spoiler-free-book-recaps"],
  },
  {
    path: "/compare/kobo",
    section: "compare",
    title: "Mothli vs Kobo: your own EPUBs and a recap that won’t spoil",
    searchTitle: "Kobo Alternative for Your EPUBs: Mothli vs Kobo’s AI Recap",
    description:
      "Kobo says it will build a short AI recap of your last reading session. Mothli already gives your own EPUBs a spoiler-free companion and who’s who in any browser.",
    lede:
      "Kobo makes some of the best e-readers, and has said it will develop a short AI recap of your last reading session in the Kobo app. Mothli lets you read your own EPUBs and free classics in the browser, with an optional companion.",
    updated: REVISED,
    body: () => (
      <>
        <Verdict>
          <Choose name="Mothli">
            <ul>
              <li>You want to ask questions in your own words, not only read a recap, and get answers from what you’ve read.</li>
              <li>You want a <a href="/guides/character-list-without-spoilers">who’s who</a> for a long novel with a big cast.</li>
              <li>You want your own EPUBs on every device without a subscription to sync them.</li>
              <li>You’re coming back to a book after weeks away: <a href="/guides/get-back-into-a-book">how Mothli helps</a>.</li>
            </ul>
          </Choose>
          <Choose name="Kobo">
            <ul>
              <li>You want an e-ink reader. Mothli runs in a browser, so on a phone, tablet or computer.</li>
              <li>You buy from the Kobo store, read through Kobo Plus, or borrow from your library.</li>
              <li>You want audiobooks alongside your ebooks.</li>
            </ul>
          </Choose>
        </Verdict>
        <Part title="Side by side">
          <CompareTable
            other="Kobo"
            rows={[
              ["AI help with the book", "A companion you can ask anything, a who’s who and a story so far, available now", "Planned: a short (about 150 words) recap of your last reading session in the Kobo app"],
              ["Spoilers", "Only what comes before your bookmark", "Kobo says it won’t risk spoilers and isn’t interested in whole-book summaries"],
              ["Your own EPUBs", "Yes, synced across your devices for free", "On eReaders by USB, Google Drive or Dropbox. In the app, imported books stay on that one device; Kobo Stack ($2.99 a month, Kobo OS 6 beta) adds uploading and syncing"],
              ["Other file types", "FB2, MOBI and AZW3 converted to EPUB", "PDF on eReaders and the iPhone app"],
              ["Where", "Any modern browser; installable. No App Store or Google Play app", "Kobo eReaders, Kobo Books for iOS and Android, Kobo Desktop, and a web reader for Kobo purchases and Kobo Plus"],
              ["Books to read", "Your own books and free public-domain classics", "The Kobo store, Kobo Plus, and library borrowing"],
              ["Price", MOTHLI_PRICE, "Kobo Plus Read $7.99 a month, Read & Listen $9.99 a month, with a 14-day trial (US)"],
            ]}
          />
          <p className="pp-quiet">
            Kobo details from its{" "}
            <Out href="https://kobowritinglife.zendesk.com/hc/en-us/articles/37446931721883-FAQ">AI FAQ for authors</Out> (updated 18 September 2026),{" "}
            <Out href="https://help.kobo.com/hc/en-us/articles/360060463753-Import-items-from-your-iOS-or-macOS-device-onto-your-Kobo-Books-app">help on importing into the app</Out>,{" "}
            <Out href="https://help.kobo.com/hc/en-us/articles/360024775093-Add-non-protected-PDF-and-ePub-files-to-your-Kobo-eReader-using-your-computer">help on adding files to an eReader</Out>, and the{" "}
            <Out href="https://www.kobo.com/us/en/p/web-reader">Web Reader</Out>,{" "}
            <Out href="https://www.kobo.com/us/en/stack">Kobo Stack</Out> and{" "}
            <Out href="https://www.kobo.com/us/en/plus">Kobo Plus</Out> pages, checked {CHECKED}.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Does Kobo have an AI recap?",
        answer:
          "Kobo’s FAQ for authors, updated in September 2026, says it will develop a feature in the Kobo app for a short, personalized recap of your last reading session, of about 150 words. Mothli’s spoiler-free story so far and companion are available now for your own EPUBs.",
      },
      {
        question: "Can I use Mothli with books from my Kobo?",
        answer:
          "Only DRM-free files. Mothli opens EPUBs without copy protection, and converts DRM-free FB2, MOBI and AZW3 files. Books bought from the Kobo store with DRM cannot be opened.",
      },
    ],
    related: ["/compare/kindle-x-ray", "/guides/get-back-into-a-book", "/compare/best-ai-reading-companions"],
  },
  {
    path: "/compare/apple-books",
    section: "compare",
    title: "Mothli vs Apple Books: a reader for every device",
    searchTitle: "Apple Books Alternative for Android & Windows: Mothli Compared",
    description:
      "Apple Books runs on Apple devices. Mothli reads your EPUBs in any browser, on Android, Windows, Chromebooks and iPhone, with a spoiler-free AI companion.",
    lede:
      "Apple Books is a free, polished reader with a big store, audiobooks and iCloud sync, on Apple’s own devices. Mothli is for when you also read on Android, Windows or a Chromebook, or want an AI companion that won’t spoil the book.",
    updated: UPDATED,
    body: () => (
      <>
        <Verdict>
          <Choose name="Mothli">
            <ul>
              <li>You read on an Android phone, a Windows laptop or a Chromebook, or move between Apple and other devices.</li>
              <li>You want an AI <a href="/guides/ai-reading-companion">reading companion</a> that only knows the pages you’ve read.</li>
              <li>You have FB2, MOBI or AZW3 files without DRM.</li>
            </ul>
          </Choose>
          <Choose name="Apple Books">
            <ul>
              <li>You only use Apple devices, and want a native app that’s free.</li>
              <li>You listen to audiobooks as well as reading.</li>
              <li>You buy from Apple’s Book Store, or read PDFs.</li>
            </ul>
          </Choose>
        </Verdict>
        <Part title="Side by side">
          <CompareTable
            other="Apple Books"
            rows={[
              ["Where", "Any modern browser: iPhone, Android, Windows, Mac, Chromebook, Linux; installable. No App Store or Google Play app", "iPhone, iPad, Mac and Apple Vision Pro; audiobooks also on Apple Watch and CarPlay"],
              ["Your own files", "DRM-free EPUB; FB2, MOBI and AZW3 converted when you add them", "PDFs and many EPUB books; iCloud for Books shows them on your other Apple devices"],
              ["AI help with the book", "A companion you can ask anything, a who’s who and a story so far", "Not described on Apple’s Books page or in the Books user guide"],
              ["Spoilers", "Notes stamped with the chapter that revealed them; only what comes before your bookmark", "Not applicable"],
              ["Reading tools", "Highlights, notes, bookmarks, search, read aloud", "Highlights and notes, reading goals, study cards, glossaries"],
              ["Audiobooks", "No", "Yes, in the same app"],
              ["Free books", "A library of public-domain classics", "Thousands of free ebooks and audiobooks"],
              ["Price", MOTHLI_PRICE, "The app is free with no subscription; books are priced individually"],
            ]}
          />
          <p className="pp-quiet">
            Apple Books details from <Out href="https://www.apple.com/apple-books/">apple.com/apple-books</Out> and the{" "}
            <Out href="https://support.apple.com/guide/books/import-books-audiobooks-or-pdfs-ibkseed72068/mac">Apple Books User Guide</Out>, {CHECKED}.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Is there an Apple Books alternative for Android or Windows?",
        answer:
          "Mothli runs in any modern browser, so it works on Android, Windows, Chromebooks and Linux as well as iPhone, iPad and Mac. Your shelf, place, highlights and notes follow you when you sign in.",
      },
      {
        question: "Can I read my Apple Books purchases in Mothli?",
        answer:
          "Only books without copy protection. Mothli opens DRM-free EPUB files you add yourself; books bought from Apple’s Book Store with DRM cannot be opened.",
      },
    ],
    related: ["/guides/read-epub-online", "/compare/readest", "/compare/best-ai-reading-companions"],
  },
  {
    path: "/compare/storygraph",
    section: "compare",
    title: "Mothli vs The StoryGraph: a reading companion and a reading tracker",
    searchTitle: "StoryGraph Alternative? Mothli vs The StoryGraph Compared",
    description:
      "The StoryGraph tracks your reading, stats and recommendations. Mothli is where you read: a free EPUB reader with an AI companion that never spoils the book.",
    lede:
      "The StoryGraph is a reading tracker: what you’ve read, charts of your habits, recommendations by mood, and reading with friends. Mothli is a reader with a companion for while you’re in the book. They do different jobs, and many readers will want both.",
    updated: REVISED,
    body: () => (
      <>
        <Verdict>
          <Choose name="Mothli">
            <ul>
              <li>You want somewhere to read your EPUBs and <a href="/library">free classics</a>, not just log them.</li>
              <li>You want to ask about a character or a plot point mid-book without seeing spoilers.</li>
              <li>You want a <a href="/guides/character-list-without-spoilers">who’s who</a> and a <a href="/guides/spoiler-free-book-recaps">story so far</a> for the book you’re in.</li>
            </ul>
          </Choose>
          <Choose name="The StoryGraph">
            <ul>
              <li>You want to log every book, see your reading in charts and set goals.</li>
              <li>You want recommendations by mood and pace, and content warnings.</li>
              <li>You want buddy reads, readalongs and book clubs, or are moving from Goodreads.</li>
            </ul>
          </Choose>
        </Verdict>
        <Part title="Side by side">
          <CompareTable
            other="The StoryGraph"
            rows={[
              ["What it’s for", "Reading the book, and asking about it as you go", "Tracking what you read, stats, and finding your next book"],
              ["Read ebooks in it", "Yes: your own EPUBs and free classics", "Not described: it tracks books you read elsewhere"],
              ["AI", "A companion that answers questions about the book you’re reading, from the pages you’ve read", "Machine-learning recommendations and reading-buddy suggestions"],
              ["Spoilers", "The companion is only given what comes before your bookmark", "In buddy reads, comments stay locked until others reach that point"],
              ["Stats, goals and challenges", "No", "Yes: charts, goals, streaks, challenges"],
              ["Import your history", "Yes, including Goodreads and StoryGraph exports", "Goodreads import; Kobo reading progress sync"],
              ["Where", "Any modern browser; installable. No App Store or Google Play app", "Its website, and apps for iPhone, iPad and Android"],
              ["Price", MOTHLI_PRICE, "Free, with a paid Plus plan for extra stats and charts"],
            ]}
          />
          <p className="pp-quiet">
            StoryGraph details from its <Out href="https://apps.apple.com/us/app/storygraph-reading-tracker/id1570489264">App Store listing</Out> and its{" "}
            <Out href="https://roadmap.thestorygraph.com/changelog/live-on-the-app-store-and-google-play-store-">changelog</Out>, {CHECKED}.
          </p>
        </Part>
        <Part title="Using both">
          <p>
            Import your StoryGraph export to get your shelf started in Mothli. The two apps don’t sync
            automatically, so keep logging your progress in The StoryGraph if you want its charts.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Can you read books in The StoryGraph?",
        answer:
          "The StoryGraph describes itself as a reading tracker with stats and recommendations; its listing doesn’t describe reading ebooks in the app. Mothli is an EPUB reader in the browser, with a spoiler-free AI companion.",
      },
      {
        question: "Can I import my StoryGraph or Goodreads history into Mothli?",
        answer:
          "Yes. Import an exported StoryGraph or Goodreads list to bring over titles, ratings and reviews. To read a book in Mothli, add your own DRM-free file or find a match in the free classics library.",
      },
    ],
    related: ["/compare/fable", "/guides/ai-reading-companion", "/compare/best-ai-reading-companions"],
  },
  {
    path: "/compare/fable",
    section: "compare",
    title: "Mothli vs Fable: spoiler-free reading on your own or in a club",
    searchTitle: "Fable App Alternative: Mothli vs Fable for Spoiler-Free Reading",
    description:
      "Fable is a social reading app with book clubs and spoiler-free discussion. Mothli is a free EPUB reader whose AI companion never reads ahead of you.",
    lede:
      "Fable is built around people: book clubs whose discussions are split into milestones, lists, goals and a feed of other readers. Mothli is built for reading on your own with a companion that only knows the pages you’ve read. Both take spoilers seriously, in different ways.",
    updated: REVISED,
    body: () => (
      <>
        <Verdict>
          <Choose name="Mothli">
            <ul>
              <li>You read on your own and want answers now, not when your club reaches the chapter.</li>
              <li>Your books are DRM-free EPUBs from elsewhere.</li>
              <li>You want a <a href="/guides/character-list-without-spoilers">who’s who</a> and a <a href="/guides/spoiler-free-book-recaps">story so far</a> that stop where you stopped.</li>
            </ul>
          </Choose>
          <Choose name="Fable">
            <ul>
              <li>You want to read with a club, or start one, and talk about the book milestone by milestone.</li>
              <li>You want lists, goals, streaks and a feed of what friends are reading.</li>
              <li>You’re moving from Goodreads, or already pay for Everand.</li>
            </ul>
          </Choose>
        </Verdict>
        <Part title="Side by side">
          <CompareTable
            other="Fable"
            rows={[
              ["What it’s for", "Reading your books with an AI companion", "Discovering, tracking and discussing books (and TV) with other readers"],
              ["Spoilers", "The companion is only given what comes before your bookmark", "Club discussions split into milestones by chapter; “spoiler-free discussion rooms”"],
              ["AI that answers questions about the book", "Yes", "Not described on Fable’s pages"],
              ["Reading in the app", "Yes: your own EPUBs and free classics", "Yes: books from Fable’s store and free classics in the Fable reader"],
              ["Your own EPUBs", "Yes; FB2, MOBI and AZW3 converted too", "Not described in Fable’s help centre"],
              ["Community", "No: your reading is private", "Clubs, posts, lists, following readers"],
              ["Import your history", "Yes, including Goodreads and StoryGraph exports", "Goodreads import"],
              ["Price", MOTHLI_PRICE, "Free; Fable Plus $5.99 a month or $49.99 a year, and included with an Everand subscription"],
            ]}
          />
          <p className="pp-quiet">
            Fable details from <Out href="https://fable.co/">fable.co</Out> and its help centre:{" "}
            <Out href="https://help.fable.co/article/73-how-do-i-create-milestones-for-my-bookclub">club milestones</Out>,{" "}
            <Out href="https://help.fable.co/article/14-free-books-with-fable-membership-fable-reader-support">free classics</Out>,{" "}
            <Out href="https://help.fable.co/article/20-webstore-books">buying books</Out>,{" "}
            <Out href="https://help.fable.co/article/142-how-much-will-fable-plus-cost">Fable Plus prices</Out> and the{" "}
            <Out href="https://help.fable.co/article/185-what-is-the-fable-everand-bundle">Everand bundle</Out>, {CHECKED}.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Is there a Fable alternative with an AI reading companion?",
        answer:
          "Mothli is an EPUB reader in the browser whose AI companion answers questions about the book using only the chapters before your bookmark. It has no clubs or social features; Fable is the better choice for reading with other people.",
      },
      {
        question: "Can I read my own EPUBs on Fable?",
        answer:
          "Fable’s help centre describes reading books bought from its store and free classics in the Fable reader, and doesn’t describe adding your own files. Mothli reads your own DRM-free EPUB files and converts FB2, MOBI and AZW3.",
      },
    ],
    related: ["/compare/storygraph", "/guides/ai-reading-companion", "/compare/best-ai-reading-companions"],
  },
];
