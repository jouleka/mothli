/** The reading guides (model.ts): what Mothli does, in the words people search for it. Every
 * sentence about Mothli is true of the hosted app as it is today. */
import type { ReactNode } from "react";
import { BOOKS, LIBRARY_PATH, bookPath } from "../library/model";
import { AUTHORS_PATH, COLLECTIONS, collectionPath } from "../library/shelves";
import { PLAN_DATE, READING_PLAN } from "./ReadingPlan";
import { Out, Part } from "./GuidePage";
import type { Guide } from "./model";

/** A book's title, linked to its free-library page when it has one (library/model.ts). */
function BookLink({ pg, children }: { pg: number; children: ReactNode }) {
  const book = BOOKS.find((found) => found.pg === pg);
  return book ? <a href={bookPath(book)}><em>{children}</em></a> : <em>{children}</em>;
}

const UPDATED = "2026-12-12";

const EXAMPLES = {
  recap: {
    question: "Read the recap through Chapter 3",
    answer: "Mr. Bingley has rented Netherfield, and Mrs. Bennet hopes one of her daughters might marry him. At the assembly he dances twice with Jane. His friend Mr. Darcy leaves a very different impression on Elizabeth. She overhears him telling Bingley she isn’t handsome enough to tempt him to dance. By the time the Bennets get home, Mrs. Bennet has plenty to say about both men.",
  },
  cast: {
    question: "Wait, is Lizzy the same person as Elizabeth?",
    answer: "Yes! Elizabeth Bennet is Lizzy to her family. She’s the one who overheard Darcy at the ball. Jane is her older sister, the one Bingley danced with twice.",
  },
  chat: {
    question: "Why is Mrs. Bennet so cross with Darcy?",
    answer: "Imagine hearing that your daughter is only “tolerable.” He refused to dance with Elizabeth, and Mrs. Bennet has taken it very personally.",
  },
  ahead: {
    question: "So who gets married?",
    answer: "You’re nearly as eager as Mrs. Bennet! We’ve made it to a ball. No weddings on these pages yet.",
  },
};

/** A small, hand-written sample. The folds work offline and without JavaScript. */
function AustenSample({ first }: { first: "recap" | "cast" | "chat" }) {
  const prompts = [EXAMPLES[first], ...Object.entries(EXAMPLES).filter(([key]) => key !== first).map(([, prompt]) => prompt)];
  return (
    <figure className="gd-sample">
      <figcaption>
        <img src="/book-covers/1342.webp" width="60" height="90" alt="" />
        <span>Pride and Prejudice<small>Sample through Chapter 3</small></span>
      </figcaption>
      <div className="gd-sample-prompts">
        {prompts.map(({ question, answer }) => (
          <details key={question}>
            <summary>{question}</summary>
            <p data-nosnippet="">{answer}</p>
          </details>
        ))}
      </div>
    </figure>
  );
}

export const FEATURE_GUIDES: Guide[] = [
  {
    path: "/guides/spoiler-free-book-recaps",
    section: "guides",
    title: "Spoiler-free book recaps that stop where you stopped",
    searchTitle: "Spoiler-Free Book Recaps: Catch Up Without Reading Ahead",
    description:
      "See a spoiler-free recap of Pride and Prejudice through Chapter 3. Learn how to catch up on your own book from the pages you’ve already read.",
    lede:
      "Put a book down for a week and the details slip. Search for a summary and the first result tells you how it ends. Mothli gives you the story so far, written only from the pages you’ve already read.",
    updated: PLAN_DATE,
    body: () => (
      <>
        <Part title="A spoiler-free recap of Pride and Prejudice">
          <p>Back after a week away? Open the recap, then ask a question about the ball.</p>
          <AustenSample first="recap" />
          <p>Reading along? Open the free <BookLink pg={1342}>Pride and Prejudice</BookLink> chapter guide.</p>
        </Part>
        <Part title="Why ordinary summaries spoil the book">
          <p>
            Chapter summaries, wiki pages and study guides are written for people who have finished the
            book. Even a page that promises to be spoiler-free usually covers a whole chapter or a whole
            part, and the line between what you have read and what you haven’t is rarely where you
            actually stopped. One careless scroll and a death, a twist or a betrayal is gone for good.
          </p>
          <p>
            General AI chatbots have the same problem. They may know the whole book, and they don’t know
            where your bookmark is. Asking one to “avoid spoilers” is a polite request, not a boundary.
          </p>
        </Part>
        <Part title="How Mothli’s recap works">
          <p>
            Mothli reads along with you. As you finish chapters, it keeps notes on what happened and who
            was involved, and every note is stamped with the chapter that revealed it. When you open
            <strong> Story so far</strong>, you get the plot up to your reading place, and nothing from
            the chapters after it.
          </p>
          <ul>
            <li><strong>It stops where you stopped.</strong> The recap moves with your bookmark, not with chapter headings in a study guide.</li>
            <li><strong>It’s about your book.</strong> The notes come from the actual text of the edition you’re reading, not a guess from the title.</li>
            <li><strong>You can ask follow-ups.</strong> “Wait, why did she leave?” Ask Mothli in the chat beside the page, and it answers from what you’ve read.</li>
          </ul>
        </Part>
        <Part title="When a recap helps most">
          <ul>
            <li>Coming back to a long novel after a break of days or weeks.</li>
            <li>Big casts: Russian novels, epic fantasy, family sagas, multi-POV thrillers.</li>
            <li>Slow-burn classics where a small early detail matters three hundred pages later.</li>
            <li>Book clubs, when you need to remember what happened before the meeting, without reading the reveal someone else already reached.</li>
          </ul>
          <p>
            For more on getting back into a book you put down, see{" "}
            <a href="/guides/get-back-into-a-book">how to get back into a book you stopped reading</a>
            {" "}or <a href={READING_PLAN.path}>calculate how many pages to read each day</a>.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Can I get a recap of a book without spoilers?",
        answer:
          "Yes. Mothli writes the story so far only from the chapters you have read, because every note it keeps is marked with the chapter that revealed it and it is only shown notes up to your reading place.",
      },
      {
        question: "Does the recap work for any book?",
        answer:
          "It works for the books you read in Mothli: your own DRM-free EPUB files, and the free public-domain classics in Mothli’s library. Books locked to another store’s app, such as Kindle purchases with copy protection, cannot be opened.",
      },
      {
        question: "Is the recap free?",
        answer:
          "Reading, highlights and the free library are free. The story so far, who’s who and the chat are part of Mothli’s paid plan, shown with prices on the front page.",
      },
    ],
    related: ["/guides/character-list-without-spoilers", "/guides/get-back-into-a-book", "/compare/chatgpt"],
  },
  {
    path: "/guides/character-list-without-spoilers",
    section: "guides",
    title: "Who was that again? A character list without spoilers",
    searchTitle: "Character List Without Spoilers: Who’s Who as You Read",
    description:
      "Forgot a character’s name? See how Mothli keeps track of the people you’ve met so far and the names they go by.",
    lede:
      "You meet a name you know you’ve seen before. Look it up online and the first line of the character page tells you what happens to them. Mothli’s who’s who only knows the people you’ve already met, as far as you’ve met them.",
    updated: UPDATED,
    body: () => (
      <>
        <Part title="Meet the Bennets">
          <AustenSample first="cast" />
          <p>Try the free <BookLink pg={1342}>Pride and Prejudice</BookLink> character guide. Pick your chapter and look up a name.</p>
        </Part>
        <Part title="The problem with character pages">
          <p>
            Fan wikis and study guides describe a character’s whole arc: who they marry, who they
            betray, whether they survive. That is useful once you have finished, and ruinous in chapter
            twelve. Even a list of “main characters” can be a spoiler when it includes someone who only
            arrives later.
          </p>
        </Part>
        <Part title="Mothli’s who’s who">
          <p>
            In every book, Mothli keeps a <strong>Cast</strong>: the people you have met so far, with a
            line about each that is true as of your reading place. As you read on, new names appear and
            the lines grow. Someone revealed as a traitor in chapter thirty is still just “the friendly
            innkeeper” while you are on chapter ten.
          </p>
          <ul>
            <li><strong>Ask by name, or by description.</strong> “Who’s the man with the scar?” works as well as a name.</li>
            <li><strong>Nicknames and titles.</strong> Elizabeth Bennet goes by Lizzy or Eliza. Ask Mothli which sister you’ve met.</li>
            <li><strong>Relationships so far.</strong> Ask how two people know each other, and the answer stays inside the pages you’ve read.</li>
          </ul>
        </Part>
        <Part title="Books where it helps most">
          <p>
            Anywhere the cast is large or the names are hard: <em>War and Peace</em>, <em>Anna Karenina</em>,{" "}
            <em>Middlemarch</em>, <em>One Hundred Years of Solitude</em>-style family trees, long fantasy series and
            ensemble thrillers. Many classics are in Mothli’s{" "}
            <a href="/guides/free-classic-books-online">free library</a>, ready to read.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "How do I look up a character without spoilers?",
        answer:
          "Read the book in Mothli and open the Cast, or ask Mothli “who is this?” in the chat. It only knows the people and events from the chapters you have read.",
      },
      {
        question: "Does Mothli know about characters I haven’t met yet?",
        answer:
          "Mothli is not shown its notes about later chapters, so it cannot tell you about them. If you ask about someone who has not appeared yet, it says so rather than guessing.",
      },
    ],
    related: ["/guides/spoiler-free-book-recaps", "/guides/ai-reading-companion", "/compare/kindle-x-ray"],
  },
  {
    path: "/guides/ai-reading-companion",
    section: "guides",
    title: "What is an AI reading companion, and what should it never do?",
    searchTitle: "What Is an AI Reading Companion? (And Why Spoilers Matter)",
    description:
      "An AI reading companion answers questions about the book you’re reading as you read it. Here’s what a good one does, and why it must know where you are.",
    lede:
      "An AI reading companion lets you ask questions beside the page. It can untangle a sentence or explain a grudge. The tricky part is keeping the answer inside your bookmark.",
    updated: UPDATED,
    body: () => (
      <>
        <Part title="Ask about the scene you just read">
          <AustenSample first="chat" />
        </Part>
        <Part title="What a reading companion is for">
          <ul>
            <li><strong>Remembering.</strong> Who is this? Where did we meet them? Why are these two angry with each other?</li>
            <li><strong>Catching up.</strong> A short story so far after a break.</li>
            <li><strong>Understanding.</strong> An old word, a period custom, a sentence that won’t parse, a reference you don’t know.</li>
            <li><strong>Talking it over.</strong> Reacting to a line you loved or hated, and having someone answer the way a friend who has read up to the same page would.</li>
          </ul>
        </Part>
        <Part title="Why it has to know where you are">
          <p>
            A chatbot that has read the whole book, or a summary of it, can’t help leaking it: in what it
            emphasises, in what it calls “important”, in a casual “before he dies”. Telling it to avoid
            spoilers asks it to hide what it knows, and it won’t always manage.
          </p>
          <p>
            Mothli is built the other way round. It keeps notes on the book chapter by chapter, each note
            stamped with the chapter that revealed it, and when you ask a question it is only given the
            notes and passages up to your bookmark. It isn’t hiding the ending. It isn’t shown it.
          </p>
        </Part>
        <Part title="What Mothli does">
          <ul>
            <li><strong>Chat beside the page</strong>, in one continuing conversation per book.</li>
            <li><strong>Cast</strong>: who’s who, as far as you’ve read (<a href="/guides/character-list-without-spoilers">more on the character list</a>).</li>
            <li><strong>Story so far</strong>: a recap that stops where you stopped (<a href="/guides/spoiler-free-book-recaps">more on recaps</a>).</li>
            <li><strong>Mark a line and react</strong>: highlight a passage, say what you think, and Mothli answers in the margin.</li>
            <li><strong>Explain a passage</strong>: select text you want explained.</li>
          </ul>
          <p>
            The first time you talk with it, Mothli tells you it is an AI. It doesn’t pretend to be a
            person, and it says so when the pages you’ve read don’t answer your question.
          </p>
        </Part>
        <Part title="What it should never do">
          <ul>
            <li>Tell you what happens next, or hint at it.</li>
            <li>Confirm or dismiss your theory using pages you haven’t read.</li>
            <li>Interrupt your reading with pop-ups or “you were right!” notifications.</li>
            <li>Make up quotes. Mothli answers from the text, and says when it can’t find something.</li>
          </ul>
        </Part>
      </>
    ),
    faq: [
      {
        question: "What is the best AI reading companion for avoiding spoilers?",
        answer:
          "Look for one that limits what the AI is given to the pages you have read, not one that merely asks the AI to avoid spoilers. Mothli keeps notes stamped with the chapter that revealed them and is only given notes up to your bookmark.",
      },
      {
        question: "Can I chat with a book using AI?",
        answer:
          "Yes. In Mothli you can ask questions about the book you are reading, react to passages and ask for explanations, in a chat beside the page. Answers come from the chapters you have read.",
      },
      {
        question: "Does Mothli use my books to train AI?",
        answer:
          "Mothli’s privacy page explains exactly what is sent to the AI company that writes its replies and what is kept. Your highlights, notes, conversations and reading position are never shared with other readers.",
      },
    ],
    related: ["/compare/chatgpt", "/compare", "/guides/spoiler-free-book-recaps"],
  },
  {
    path: "/guides/read-epub-online",
    section: "guides",
    title: "A free online EPUB reader, in your browser",
    searchTitle: "Free Online EPUB Reader: Read EPUB Files in Your Browser",
    description:
      "A free online EPUB reader: open EPUB files in any browser on phone, tablet or computer, with your place, highlights and notes synced. Nothing to install.",
    lede:
      "Mothli is a free online EPUB reader. Open a DRM-free EPUB file in your browser and read it on your phone, tablet or computer, with your place, highlights and notes kept in sync. Nothing to install, and reading is free.",
    updated: UPDATED,
    body: () => (
      <>
        <Part title="What you can read">
          <ul>
            <li><strong>EPUB</strong> files that aren’t copy-protected (DRM-free).</li>
            <li><strong>FB2, MOBI and AZW3</strong> files, zipped or not, which are converted to EPUB in your browser when you add them.</li>
            <li><strong>Free classics</strong> from Mothli’s library of public-domain books (<a href="/guides/free-classic-books-online">more on the free library</a>).</li>
          </ul>
          <p>
            Copy-protected books, such as most Kindle store purchases, can’t be opened or converted. Many
            publishers, bundles, authors’ newsletters and stores like{" "}
            <Out href="https://www.gutenberg.org/">Project Gutenberg</Out> and{" "}
            <Out href="https://standardebooks.org/">Standard Ebooks</Out> offer DRM-free EPUBs.
          </p>
        </Part>
        <Part title="Bring your reading history">
          <p>
            Got a shelf on Goodreads or StoryGraph? Import your exported list, ratings and reviews.
            You can also bring highlights from Kindle or Readwise. To read a title, add your own
            DRM-free copy or find a match in the <a href="/library">free library</a>.
          </p>
        </Part>
        <Part title="Reading in Mothli">
          <ul>
            <li><strong>On every device.</strong> Sign in anywhere and your shelf, place, highlights, notes and bookmarks are there.</li>
            <li><strong>Make it comfortable.</strong> Choose the type, size, spacing and a light or dark page.</li>
            <li><strong>Search the book</strong>, jump through the contents, and keep bookmarks.</li>
            <li><strong>Read aloud</strong> with your device’s own voices.</li>
            <li><strong>Install it like an app.</strong> Add Mothli to your home screen or dock from the browser; it keeps your place even when you’re briefly offline.</li>
          </ul>
        </Part>
        <Part title="And a companion, if you want one">
          <p>
            Reading is free. If you’d like someone to ask “who’s that again?”, Mothli’s plan adds a{" "}
            <a href="/guides/ai-reading-companion">spoiler-free AI reading companion</a> to every book on your shelf.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "What is the best free EPUB reader online?",
        answer:
          "Look for one that opens your own DRM-free files, keeps your place and highlights across devices, and needs nothing installed. Mothli does all three in any modern browser, and adds an optional spoiler-free AI companion.",
      },
      {
        question: "How can I read an EPUB file online for free?",
        answer:
          "Sign in to Mothli in any modern browser and add the EPUB to your shelf. Reading, highlights, notes and syncing your place across devices are free.",
      },
      {
        question: "Can I read EPUB books on an iPhone or Android phone without an app?",
        answer:
          "Yes. Mothli runs in the phone’s browser, and you can add it to your home screen so it opens like an app.",
      },
      {
        question: "Can Mothli open Kindle books?",
        answer:
          "Only files without copy protection. DRM-free MOBI and AZW3 files are converted to EPUB when you add them; copy-protected Kindle purchases cannot be opened.",
      },
    ],
    related: ["/guides/free-classic-books-online", "/guides/ai-reading-companion", "/compare/kindle-x-ray"],
  },
  {
    path: "/guides/free-classic-books-online",
    section: "guides",
    title: "Read free classic books online, with a companion that won’t spoil them",
    searchTitle: "Read Free Classic Books Online (Public Domain, No Spoilers)",
    description:
      "Tens of thousands of public-domain classics from Project Gutenberg, free to read in your browser: Austen, Brontë, Dickens, Tolstoy, Shelley and more.",
    lede:
      "Mothli’s free library holds the public-domain books of Project Gutenberg, with their covers, ready to add to your shelf with a tap. Reading them is free, always.",
    updated: UPDATED,
    body: () => (
      <>
        <Part title="What’s in the library">
          <p>
            The library is every book{" "}
            <Out href="https://www.gutenberg.org/">Project Gutenberg</Out> marks as public domain in the
            United States: tens of thousands of novels, stories, plays, poems and histories. Browse
            shelves, pick a mood or a genre, or search by title or author. If you live outside the United
            States, check your own country’s rules for a book before you read it.
          </p>
          <p>Try one of these classics.</p>
          <ul>
            <li><BookLink pg={1342}>Pride and Prejudice</BookLink> and <BookLink pg={158}>Emma</BookLink>, Jane Austen</li>
            <li><BookLink pg={1260}>Jane Eyre</BookLink>, Charlotte Brontë, and <BookLink pg={768}>Wuthering Heights</BookLink>, Emily Brontë</li>
            <li><BookLink pg={84}>Frankenstein</BookLink>, Mary Shelley</li>
            <li><BookLink pg={2701}>Moby-Dick</BookLink>, Herman Melville</li>
            <li><BookLink pg={145}>Middlemarch</BookLink>, George Eliot</li>
            <li><BookLink pg={1400}>Great Expectations</BookLink> and <BookLink pg={1023}>Bleak House</BookLink>, Charles Dickens</li>
            <li><BookLink pg={1399}>Anna Karenina</BookLink> and <BookLink pg={2600}>War and Peace</BookLink>, Leo Tolstoy (in English translation)</li>
            <li><BookLink pg={1184}>The Count of Monte Cristo</BookLink>, Alexandre Dumas</li>
          </ul>
        </Part>
        <Part title="Who’s who for the most-read classics">
          <p>
            The books readers reach for most each have a page of their own: read it free, see what it’s about, and open a{" "}
            who’s who one chapter at a time, so you only meet the people you’ve already met in the book. Start with the{" "}
            <a href={LIBRARY_PATH}>free classics and their who’s who</a>, or browse them by{" "}
            <a href={AUTHORS_PATH}>author</a>.
          </p>
          {COLLECTIONS.length > 0 && (
            <>
              <p>Or start from a list:</p>
              <ul>
                {COLLECTIONS.map((collection) => (
                  <li key={collection.slug}><a href={collectionPath(collection)}>{collection.title}</a> ({collection.books.length} books)</li>
                ))}
              </ul>
            </>
          )}
        </Part>
        <Part title="Why read classics with Mothli">
          <p>
            Classics are the books everyone already knows the ending of, except you. Search for help with{" "}
            <em>Anna Karenina</em> and you might learn how it ends before you’ve even met Anna.
            Mothli only knows the book as far as you’ve read, so you can ask who Vronsky is, what an
            entail was or why everyone is so cross with Mr Darcy, and hear nothing you haven’t reached.
          </p>
          <p>
            Long Victorian and Russian novels are also where the{" "}
            <a href="/guides/character-list-without-spoilers">spoiler-free who’s who</a> and the{" "}
            <a href="/guides/spoiler-free-book-recaps">story so far</a> help most.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "Where can I read classic books online for free?",
        answer:
          "Mothli’s free library has the public-domain books of Project Gutenberg, with covers, ready to read in your browser. Reading them in Mothli is free.",
      },
      {
        question: "Are the books in Mothli’s library legal to read?",
        answer:
          "They are the books Project Gutenberg marks as public domain in the United States. Copyright rules differ between countries, so readers elsewhere should check their own country’s rules.",
      },
    ],
    related: ["/guides/read-epub-online", "/guides/character-list-without-spoilers", "/guides/spoiler-free-book-recaps"],
  },
  {
    path: "/guides/get-back-into-a-book",
    section: "guides",
    title: "How to get back into a book you stopped reading",
    searchTitle: "How to Get Back Into a Book You Stopped Reading",
    description:
      "Forgot what happened in the book you put down? Five ways to pick it up again, and how to catch up on the plot and characters without spoiling the rest.",
    lede:
      "Life gets in the way, the book sits on the nightstand, and three weeks later you can’t remember why anyone is angry with anyone. Here’s how to get back in without starting over, and without spoiling the rest.",
    updated: PLAN_DATE,
    body: () => (
      <>
        <Part title="1. Reread the last few pages">
          <p>
            Go back to the start of the scene you stopped in, or one chapter at most. Your memory of the
            big picture is usually better than it feels; it’s the last few threads that need picking up.
          </p>
        </Part>
        <Part title="2. Get a recap that stops where you stopped">
          <p>
            Online summaries are written by people who have finished the book. A recap that only covers
            what you’ve read, like Mothli’s <a href="/guides/spoiler-free-book-recaps">story so far</a>,
            reminds you of the plot without the risk of reading ahead.
          </p>
        </Part>
        <Part title="3. Remind yourself who’s who">
          <p>
            Most “I’m lost” moments are really “who is this?”. Make a quick list of the people you
            remember, or use a{" "}
            <a href="/guides/character-list-without-spoilers">character list that grows as you read</a>.
          </p>
        </Part>
        <Part title="4. Look at what you marked">
          <p>
            Your own highlights and notes are the best recap of all: they’re what struck <em>you</em>. In
            Mothli they’re kept in your Notebook with the place in the book they came from.
          </p>
        </Part>
        <Part title="5. Read a little, often">
          <p>
            Ten pages a day keeps a book alive in your head far better than a hundred pages once a
            fortnight. Try the <a href={READING_PLAN.path}>reading plan calculator</a> to split the pages
            you have left across a few evenings a week and print your own bookmark.
          </p>
        </Part>
      </>
    ),
    faq: [
      {
        question: "How do I remember what happened in a book I stopped reading?",
        answer:
          "Reread the last scene, look at your highlights, and use a recap that only covers the chapters you have read, such as Mothli’s story so far, so you catch up without spoilers.",
      },
      {
        question: "Should I start a book over if I forgot what happened?",
        answer:
          "Usually not. A short recap of what you have read and a reminder of the main characters is normally enough to pick the story back up.",
      },
    ],
    related: ["/guides/spoiler-free-book-recaps", "/guides/character-list-without-spoilers", "/guides/ai-reading-companion"],
  },
];
