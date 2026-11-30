/** The comparisons (model.ts): Mothli beside the other ways readers get help with a book. What
 * they say about another product is what its own pages, or the press cited, said on the date
 * given; where something could not be checked, they say so. They say where Mothli costs more or
 * does less, too. */
import { CompareTable, Out, Part } from "./GuidePage";
import type { Guide } from "./model";

const UPDATED = "2026-11-30";
const CHECKED = "30 November 2026";
/** Mothli's own prices when these pages were written; the front page always has the current ones. */
const MOTHLI_PRICE = "Reading and the free library are free. The companion is $12.99 a month or $79.99 a year (US prices on the front page when we checked)";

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
    updated: UPDATED,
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
            <table className="gd-table">
              <caption className="pp-quiet">As described by each product’s own pages or the press cited, {CHECKED}.</caption>
              <thead>
                <tr><th scope="col">Product</th><th scope="col">Limited to what you’ve read?</th><th scope="col">Your own EPUBs?</th><th scope="col">Where</th></tr>
              </thead>
              <tbody>
                <tr><th scope="row">Mothli</th><td>Yes: notes stamped by chapter, bounded by your bookmark</td><td>Yes (plus FB2, MOBI, AZW3 without DRM)</td><td>Any browser; installable</td></tr>
                <tr><th scope="row">BookPal</th><td>Yes (“Spoiler Shield”)</td><td>Yes</td><td>iPhone; Android announced</td></tr>
                <tr><th scope="row">Kindle Ask This Book / Story So Far</th><td>Yes, by default</td><td>No: selected Kindle store titles</td><td>Kindle app and devices; US</td></tr>
                <tr><th scope="row">Google Play Books “Book Insights”</th><td>Recaps cover what you’ve read</td><td>Unclear</td><td>Android, iOS, web; English</td></tr>
                <tr><th scope="row">Inkspell</th><td>Yes, by chapter</td><td>Yes (EPUB); you read elsewhere</td><td>Android; iOS waitlist</td></tr>
                <tr><th scope="row">Seven Reads</th><td>Yes</td><td>Yes (EPUB, PDF)</td><td>iPhone and web</td></tr>
                <tr><th scope="row">ChatGPT and other chatbots</th><td>No: it doesn’t know where you are</td><td>Uploads, but sees the whole book</td><td>Everywhere</td></tr>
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
            English, on Android, iOS and the web. It is the big platform to watch; we could not confirm
            whether it works on books you upload yourself.{" "}
            <Out href="https://blog.google/products-and-platforms/platforms/google-play/book-insights-ios-million-ebooks/">Google’s announcement</Out>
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
    related: ["/compare/kindle-x-ray", "/compare/chatgpt", "/compare/bookpal", "/compare/readwise-reader"],
  },
  {
    path: "/compare/kindle-x-ray",
    section: "compare",
    title: "Mothli vs Kindle X-Ray, Ask This Book and Story So Far",
    searchTitle: "Kindle X-Ray Alternative for EPUBs: Mothli vs Kindle AI",
    description:
      "Kindle’s X-Ray and AI recaps cover Kindle store titles. Mothli brings a spoiler-free who’s who and story so far to your own EPUBs, in any browser, anywhere.",
    lede:
      "Kindle’s X-Ray, and Amazon’s newer AI features Ask This Book and Story So Far, help you keep track of a book on Kindle. Mothli does the same job for the books Kindle can’t help with: your own EPUBs and free classics, in any browser.",
    updated: UPDATED,
    body: () => (
      <>
        <Part title="Side by side">
          <CompareTable
            other="Kindle"
            rows={[
              ["Which books", "Your own DRM-free EPUB, FB2, MOBI and AZW3 files, and free public-domain classics", "Kindle store books. Ask This Book and Story So Far cover selected English titles"],
              ["Books you add yourself", "Yes: that’s what Mothli is for", "X-Ray generally doesn’t work on sideloaded books"],
              ["Spoilers", "Notes stamped with the chapter that revealed them; only what comes before your bookmark", "Ask This Book and Story So Far are limited to your progress by default"],
              ["Ask questions in your own words", "Yes, in a chat beside the page, in every book", "Ask This Book: about a highlighted passage, in the Kindle iPhone app"],
              ["Where", "Any modern browser: phone, tablet, computer; installable", "Kindle apps and devices"],
              ["Countries", "Wherever Mothli is sold", "Ask This Book launched in the US"],
              ["Price", MOTHLI_PRICE, "No separate charge mentioned; you buy the Kindle books"],
            ]}
          />
          <p className="pp-quiet">
            Kindle details as reported on {CHECKED} by{" "}
            <Out href="https://blog.the-ebook-reader.com/2025/12/16/new-ask-this-book-ai-feature-added-to-kindle-ios-app/">The eBook Reader</Out>,{" "}
            <Out href="https://bgr.com/2192985/kindle-cool-new-feature-story-so-far-june">BGR</Out> and{" "}
            <Out href="https://www.mobileread.com/forums/showthread.php?p=4150386">MobileRead</Out>. Amazon changes these features often.
          </p>
        </Part>
        <Part title="Choose Kindle if…">
          <ul>
            <li>Your books are Kindle store purchases. Mothli can’t open copy-protected books.</li>
            <li>You read on a Kindle e-ink device and want everything on it.</li>
          </ul>
        </Part>
        <Part title="Choose Mothli if…">
          <ul>
            <li>Your books are EPUBs from somewhere else: publishers, bundles, Kobo or Google exports without DRM, Standard Ebooks, Project Gutenberg.</li>
            <li>You want a <a href="/guides/character-list-without-spoilers">who’s who</a> and a <a href="/guides/spoiler-free-book-recaps">story so far</a> for those books.</li>
            <li>You want to ask anything in your own words, not only about a highlighted passage.</li>
            <li>You live outside the US, or read on Android or a computer.</li>
          </ul>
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
    related: ["/compare/best-ai-reading-companions", "/guides/character-list-without-spoilers", "/guides/read-epub-online"],
  },
  {
    path: "/compare/chatgpt",
    section: "compare",
    title: "Mothli vs ChatGPT for books: why a chatbot spoils the ending",
    searchTitle: "ChatGPT Book Questions Without Spoilers? Mothli vs ChatGPT",
    description:
      "Asking ChatGPT about a book you’re reading risks spoilers: it doesn’t know your page, and often knows the plot. How Mothli answers only from what you’ve read.",
    lede:
      "It’s tempting to ask ChatGPT, Claude or Gemini “who is this again?” halfway through a novel. They’ll often answer well, and sometimes tell you far more than you wanted. The reason is simple: they don’t know where your bookmark is.",
    updated: UPDATED,
    body: () => (
      <>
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
            Mothli isn’t asked to keep a secret; it isn’t told it. As you read, it keeps notes on each
            chapter, stamped with the chapter that revealed them. When you ask something, it is given only
            the notes and passages from before your bookmark, and it says so when those pages don’t answer
            your question.
          </p>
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
    updated: UPDATED,
    body: () => (
      <>
        <Part title="Side by side">
          <CompareTable
            other="BookPal"
            rows={[
              ["Spoiler boundary", "Notes stamped with the chapter that revealed them; only what comes before your bookmark", "“Spoiler Shield”, tracking your position by page"],
              ["Where", "Any modern browser: iPhone, Android, tablet, computer; installable", "iPhone; Android “coming soon”"],
              ["Your own books", "DRM-free EPUB, FB2, MOBI and AZW3", "Yes"],
              ["Free books", "A library of public-domain classics from Project Gutenberg", "Not stated"],
              ["Reading itself", "Free: shelf, highlights, notes, read aloud", "Free tier"],
              ["Companion price", "$12.99 a month or $79.99 a year; no trial", "$9.99 a month or $59.99 a year; 7-day trial"],
            ]}
          />
          <p className="pp-quiet">
            BookPal details from <Out href="https://www.getbookpal.com/">getbookpal.com</Out> and its{" "}
            <Out href="https://www.producthunt.com/products/bookpal-ai-that-never-reads-ahead-of-you">Product Hunt page</Out>, {CHECKED}.
          </p>
        </Part>
        <Part title="Choose BookPal if…">
          <ul>
            <li>You read on an iPhone and want an app from the App Store.</li>
            <li>Price matters most, or you’d like a free trial first.</li>
            <li>You like setting your place by taking a photo of a paper book’s page.</li>
          </ul>
        </Part>
        <Part title="Choose Mothli if…">
          <ul>
            <li>You read on Android, a Chromebook or a computer, or move between devices.</li>
            <li>You want reading and the companion in one place, with your highlights and notes beside the chat.</li>
            <li>You want <a href="/guides/free-classic-books-online">free classics</a> ready to read.</li>
            <li>You have FB2, MOBI or AZW3 files without DRM.</li>
          </ul>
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
      "Readwise Reader’s Ghostreader is an AI for articles and nonfiction. Mothli is a free EPUB reader with an AI companion for novels that never spoils the plot.",
    lede:
      "Readwise Reader is a superb read-it-later app, and its AI, Ghostreader, helps you understand and remember what you read. Mothli is built for a different kind of reading: novels, where the worst thing an AI can do is tell you what happens next.",
    updated: UPDATED,
    body: () => (
      <>
        <Part title="Side by side">
          <CompareTable
            other="Readwise Reader"
            rows={[
              ["Built for", "Fiction and long books, read from start to finish", "Articles, newsletters, PDFs, EPUBs and highlights from everywhere"],
              ["AI spoiler boundary", "Only what comes before your bookmark", "Not described in its documentation"],
              ["Who’s who and story so far", "Yes, as far as you’ve read", "Not a built-in feature"],
              ["Free reading", "Yes: shelf, highlights, notes and a free classics library", "No free tier; trial"],
              ["Price", MOTHLI_PRICE, "About $9.99 a month billed yearly, or $12.99 monthly (third-party report)"],
            ]}
          />
          <p className="pp-quiet">
            Readwise details from <Out href="https://docs.readwise.io/reader/guides/ghostreader/overview">Readwise’s Ghostreader documentation</Out> and{" "}
            <Out href="https://www.readless.app/blog/readwise-reader-pricing-2026">a third-party pricing summary</Out>, {CHECKED}.
          </p>
        </Part>
        <Part title="Choose Readwise Reader if…">
          <ul>
            <li>Most of your reading is articles, newsletters, research and nonfiction.</li>
            <li>You want every highlight from every app in one place, with spaced review.</li>
          </ul>
        </Part>
        <Part title="Choose Mothli if…">
          <ul>
            <li>You mostly read novels and want an AI that can’t spoil them.</li>
            <li>You want a <a href="/guides/character-list-without-spoilers">who’s who</a> and <a href="/guides/spoiler-free-book-recaps">recaps</a> that stop where you stopped.</li>
            <li>You want reading itself to be free.</li>
          </ul>
        </Part>
      </>
    ),
    related: ["/compare/best-ai-reading-companions", "/compare/chatgpt", "/guides/read-epub-online"],
  },
];
