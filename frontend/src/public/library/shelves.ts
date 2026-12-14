/** The free library's author and collection pages, built from the book pages' own data (model.ts):
 *
 * - an author page (`/library/authors/<slug>`) for everyone with at least two books here, from
 *   Project Gutenberg's catalogue record for each book (the authors, not translators or editors,
 *   with their birth and death years). An author with one book has no page of their own: the index
 *   (`/library/authors`) lists them and links straight to the book, which is the page with
 *   something to read;
 * - a collection page (`/library/collections/<slug>`) for each list below, every one chosen by a
 *   rule over facts in the data (Project Gutenberg's subject headings and bookshelves, the genres
 *   the free library browses by, the length of the text), and only written when the rule finds at
 *   least `MIN_COLLECTION` books.
 *
 * Everything is worked out at build time, so a book added later joins its author and its
 * collections by itself. Like the book pages, these are plain HTML with nothing that runs. */
import { BOOKS, LIBRARY_PATH, SLUG_PATTERN, bookPath, type Book } from "./model";

export type Author = {
  slug: string;
  name: string;
  born: number | null;
  died: number | null;
  /** Project Gutenberg's number for the author: www.gutenberg.org/ebooks/author/<n>. */
  gutenberg: number | null;
  /** Their books here, most read first. */
  books: Book[];
};

export const AUTHORS_PATH = `${LIBRARY_PATH}/authors`;
export const COLLECTIONS_PATH = `${LIBRARY_PATH}/collections`;
/** An author needs this many books here for a page of their own. */
export const MIN_AUTHOR_BOOKS = 2;
/** A collection needs this many books to be written at all. */
export const MIN_COLLECTION = 6;

export const authorPath = (author: Author) => `${AUTHORS_PATH}/${author.slug}`;

export function slugOf(text: string): string {
  return text.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[’']/g, "")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80).replace(/-+$/, "");
}

/** "Jane Austen" -> "Austen"; "Alexandre Dumas, fils" -> "Dumas": what the index sorts by. */
export function surname(name: string): string {
  const words = name.split(",")[0].trim().split(/\s+/);
  return words[words.length - 1] ?? name;
}

/** "1775–1817", "born 1896", "died 1745", "c. 750 BC": what the catalogue records, nothing more. */
export function lifeYears(author: Pick<Author, "born" | "died">): string | null {
  const year = (value: number) => (value < 0 ? `${-value} BC` : String(value));
  if (author.born !== null && author.died !== null) return `${year(author.born)}–${year(author.died)}`;
  if (author.born !== null) return `born ${year(author.born)}`;
  if (author.died !== null) return `died ${year(author.died)}`;
  return null;
}

/** Every author with a book here, by Project Gutenberg's number for them (or their name), with
 * their books most read first. A book with no catalogue record names no one. */
export function authorsOf(books: Book[] = BOOKS): Author[] {
  const found = new Map<string, Author>();
  for (const book of books) {
    for (const person of book.authors ?? []) {
      const key = person.gutenberg ? `#${person.gutenberg}` : person.name;
      const author = found.get(key) ?? {
        slug: "", name: person.name, born: person.born, died: person.died, gutenberg: person.gutenberg, books: [],
      };
      if (!author.books.includes(book)) author.books.push(book);
      found.set(key, author);
    }
  }
  const authors = [...found.values()].sort((a, b) => b.books.length - a.books.length || a.books[0].rank - b.books[0].rank);
  const taken = new Set<string>();
  for (const author of authors) {
    let slug = slugOf(author.name) || `author-${author.gutenberg}`;
    if (taken.has(slug)) slug = `${slug}-${author.gutenberg ?? author.books[0].pg}`;
    taken.add(slug);
    author.slug = slug;
  }
  return authors;
}

export const AUTHORS: Author[] = authorsOf();

/** The authors with a page of their own: most books first. */
export const authorsWithPages = (authors: Author[] = AUTHORS) => authors.filter((author) => author.books.length >= MIN_AUTHOR_BOOKS);

/** A book's authors, each with their page when they have one. */
export function authorsOfBook(book: Book, authors: Author[] = AUTHORS): { author: Author; path: string | null }[] {
  return authors
    .filter((author) => author.books.includes(book))
    .sort((a, b) => (book.authors ?? []).findIndex((p) => p.name === a.name) - (book.authors ?? []).findIndex((p) => p.name === b.name))
    .map((author) => ({ author, path: author.books.length >= MIN_AUTHOR_BOOKS ? authorPath(author) : null }));
}

/** A title or an initial, after which a full stop doesn't end the sentence ("Dr. Jekyll", "H. G. Wells", "J.G. Reeder"). */
const ABBREVIATION = /(?:^|[\s"“(.])(?:Dr|Mr|Mrs|Ms|Mme|Mlle|St|Mt|Jr|Sr|Capt|Col|Gen|Lt|Rev|Prof|Sgt|No|Vol|vs|etc|[A-Z])\.$/;

/** Inside a quotation still open: more opening quotes than closing ones. */
const openQuote = (text: string) =>
  (text.match(/“/g)?.length ?? 0) > (text.match(/”/g)?.length ?? 0) || (text.match(/"/g)?.length ?? 0) % 2 === 1;

/** A summary's sentences: cut after ".", "!" or "?" (and a closing quote) before a capital or an
 * opening quote, but not after a title or an initial, nor inside a quoted title ("Whose Body? A…"). */
export function sentencesOf(text: string): string[] {
  const parts = text.trim().split(/(?<=[.!?]["”’]?)\s+(?=["“‘A-Z0-9])/);
  const sentences: string[] = [];
  for (const part of parts) {
    const last = sentences.length - 1;
    if (last >= 0 && (ABBREVIATION.test(sentences[last]) || openQuote(sentences[last]))) sentences[last] = `${sentences[last]} ${part}`;
    else sentences.push(part);
  }
  return sentences.filter(Boolean);
}

/** Catalogue sentences that say what kind of book it is and when, not what it is about: "X by Y is a
 * novel published in 1813", "It is a science fiction novelette written in the mid-20th century". */
const CATALOGUE_LINE = [
  /^["“][^"”]{1,240}["”][^.]{0,120}\bby\b/,
  /^(?=.{1,90}$).{1,60} by .{1,40}\.$/,
  /\b(is|was) an? (\d{4} )?([\w’'-]+ ){0,6}(novel|novella|novelette|collection|story|book|work|romance|poem|anthology|tales|satire)\b[^.]{0,80}\b(written|published|composed|by)\b/i,
];

/** One line from a book's summary (Project Gutenberg's, read by hand as spoiler-free) for a list:
 * the first sentence about the book itself, past any that only catalogue it. Summaries were cut at
 * 300 characters, so a sentence left hanging is closed with "…". */
export function summaryLine(book: Book): string {
  const sentences = sentencesOf(book.blurb);
  // Only the opening sentences catalogue the book; past them, "by" is the story's own ("visited by a ghost").
  const about = sentences.find((sentence, index) =>
    sentence.length > 30 && (index > 1 || !CATALOGUE_LINE.some((pattern) => pattern.test(sentence))));
  // When the catalogue line is all there is, the title and author it repeats are already beside it:
  // '"Emma" by Jane Austen is a novel published in 1815' -> "A novel published in 1815".
  let line = about ?? (sentences[0] ?? book.blurb).replace(
    /^["“][^"”]+["”](?:,? by [^"”]+?)? (?:is|was) (an?|the) /, (_all, article: string) => `${article.charAt(0).toUpperCase()}${article.slice(1)} `);
  if (line.length > 220) line = `${line.slice(0, 217).replace(/\s+\S*$/, "")}…`;
  else if (ABBREVIATION.test(line)) line = `${line.replace(/\s+\S+$/, "").replace(/[,;:]$/, "")}…`;
  return line;
}

const has = (list: string[] | undefined, pattern: RegExp) => (list ?? []).some((item) => pattern.test(item));

export type Collection = {
  slug: string;
  /** The page's heading. */
  title: string;
  /** The title in search results, before " · Mothli": within about 65 characters. */
  searchTitle: string;
  /** Within 160 characters; "{count}" is the number of books, "{authors}" the authors with the most
   * books in it (as many as fit). */
  description: string;
  /** What the list is, in a sentence or two. */
  intro: string;
  /** How the books were chosen: the facts the rule reads, said plainly on the page. */
  basis: string;
  test: (book: Book) => boolean;
  /** The order of the list; most read first when not given. */
  order?: (a: Book, b: Book) => number;
};

const isStory = (book: Book) =>
  !book.genres.some((genre) => ["Short stories", "Poetry", "Myths & folklore", "Plays", "Philosophy", "Essays & letters", "History", "Biography", "Travel"].includes(genre))
  && !has(book.subjects, /^Short stories|^Fables|^Fairy tales|^Folklore|^Poetry|Drama$/);

/** The lists, in the order the library shows them. A list whose rule finds fewer than
 * `MIN_COLLECTION` books is not written (and not linked). */
export const COLLECTION_RULES: Collection[] = [
  {
    slug: "short-classic-novels",
    title: "Short classic novels you can read in a weekend",
    searchTitle: "Short Classic Novels You Can Read in a Weekend",
    description: "{count} short classics to read in a weekend, by {authors}. Free online, with a who’s who by chapter.",
    intro: "Classics don’t have to be doorstops. Each of these is a novel or novella of five hours’ reading or less, the kind you can start on Friday and finish by Sunday.",
    basis: "Books on Project Gutenberg’s classics shelves whose text runs to between one and five hours at 250 words a minute (about 15,000 to 75,000 words), shortest first. Collections of short stories, poems and myths are left out.",
    test: (book) => isStory(book) && book.genres.includes("Classics") && book.minutes !== null && book.minutes >= 60 && book.minutes <= 300,
    order: (a, b) => (a.minutes ?? 0) - (b.minutes ?? 0),
  },
  {
    slug: "mystery-detective-novels",
    title: "Classic mystery and detective novels",
    searchTitle: "Classic Mystery & Detective Novels to Read Free",
    description: "{count} classic mystery and detective books, free to read online: {authors}, each with a who’s who by chapter.",
    intro: "Locked rooms, missing papers, poisoned teacups: the detectives who set the pattern, from Sherlock Holmes and Father Brown to Hercule Poirot, and the crime writers read alongside them.",
    basis: "Books Project Gutenberg catalogues as detective and mystery stories, or shelves under crime, thrillers and mystery.",
    test: (book) => book.genres.includes("Mystery & crime"),
  },
  {
    slug: "gothic-horror-classics",
    title: "Gothic and horror classics",
    searchTitle: "Gothic & Horror Classics to Read Free Online",
    description: "{count} gothic and horror classics, free to read online: {authors}, each with a who’s who by chapter.",
    intro: "Castles, curses, creatures and the dark on the stairs: the books that made the gothic novel and the ghost story, from the eighteenth century on.",
    basis: "Books Project Gutenberg catalogues as horror tales, ghost stories, gothic fiction or vampire stories, or shelves under horror or gothic fiction.",
    test: (book) => book.genres.includes("Horror & gothic"),
  },
  {
    slug: "adventure-novels",
    title: "Classic adventure novels",
    searchTitle: "Classic Adventure Novels to Read Free Online",
    description: "{count} classic adventure novels, free to read online: {authors}, each with a who’s who by chapter.",
    intro: "Shipwrecks, treasure maps, unknown islands and long journeys: the adventure stories readers have reached for since the age of sail.",
    basis: "Books Project Gutenberg catalogues as adventure stories or sea stories, or shelves under adventure.",
    test: (book) => book.genres.includes("Adventure"),
  },
  {
    slug: "science-fiction-fantasy-classics",
    title: "Classic science fiction and fantasy",
    searchTitle: "Classic Science Fiction & Fantasy to Read Free",
    description: "{count} classic science fiction and fantasy books, free to read online: {authors}, each with a who’s who by chapter.",
    intro: "Before the genre had a name: journeys to the moon and the centre of the earth, invaders from other planets, machines and marvels, and the fantasy worlds that came before Middle-earth.",
    basis: "Books Project Gutenberg catalogues as science fiction or fantasy fiction, or shelves under science fiction and fantasy.",
    test: (book) => book.genres.includes("Science fiction & fantasy"),
  },
  {
    slug: "childrens-classics",
    title: "Classic children’s books",
    searchTitle: "Classic Children’s Books to Read Free Online",
    description: "{count} classic children’s books, free to read online with a child or on your own: {authors}, each with a who’s who by chapter.",
    intro: "The stories generations have read aloud at bedtime and then reread on their own: talking animals, secret gardens, fairy tales and children who go looking for trouble.",
    basis: "Books Project Gutenberg shelves under children’s literature or catalogues as fairy tales or juvenile fiction.",
    test: (book) => book.genres.includes("Children’s") || has(book.subjects, /Juvenile fiction/) || (book.loc_class ?? []).includes("PZ"),
  },
  {
    slug: "historical-novels",
    title: "Classic historical novels",
    searchTitle: "Classic Historical Novels to Read Free Online",
    description: "{count} classic historical novels, free to read online: {authors}, each with a who’s who by chapter.",
    intro: "Novels set in an age already long gone when they were written: crusades, revolutions, sieges and court intrigue, by the writers who made the historical novel popular.",
    basis: "Books Project Gutenberg catalogues or shelves as historical fiction.",
    test: (book) => book.genres.includes("Historical fiction"),
  },
  {
    slug: "funny-classics",
    title: "Funny classic books",
    searchTitle: "Funny Classic Books to Read Free Online",
    description: "{count} funny classic books, free to read online: {authors}, each with a who’s who by chapter.",
    intro: "Classics can be funny, and these set out to be: comic novels, satires and humorous stories to read for the laughs.",
    basis: "Books Project Gutenberg catalogues as humorous stories or shelves under humour.",
    test: (book) => book.genres.includes("Humour"),
  },
  {
    slug: "myths-legends-fairy-tales",
    title: "Myths, legends and fairy tales",
    searchTitle: "Myths, Legends & Fairy Tales: Classics to Read Free",
    description: "{count} books of myths, legends, fables and fairy tales, free to read online: {authors}, each with a who’s who by chapter.",
    intro: "The oldest stories there are: Greek and Norse gods, epic heroes, Arthur’s knights, Aesop’s fables and the fairy tales collected and retold in the nineteenth century.",
    basis: "Books Project Gutenberg shelves under mythology, legends and folklore.",
    test: (book) => book.genres.includes("Myths & folklore"),
  },
  {
    slug: "russian-classics",
    title: "Russian classics in English",
    searchTitle: "Russian Classics in English: Read Free Online",
    description: "{count} Russian classics in English translation, free to read online: {authors}, each with a who’s who by chapter.",
    intro: "The great Russian novels and stories in public-domain English translations. Russian names change with the speaker (a first name, a patronymic, a nickname), which is where a who’s who by chapter helps most.",
    basis: "Books Project Gutenberg shelves under Russian literature.",
    test: (book) => has(book.shelves, /^Russian Literature$/),
  },
  {
    slug: "french-classics",
    title: "French classics in English",
    searchTitle: "French Classics in English: Read Free Online",
    description: "{count} French classics in English translation, free to read online: {authors}, each with a who’s who by chapter.",
    intro: "Musketeers, prisoners, phantoms and voyages extraordinary: French novels in public-domain English translations.",
    basis: "Books Project Gutenberg shelves under French literature.",
    test: (book) => has(book.shelves, /^French Literature$/),
  },
  {
    slug: "american-classics",
    title: "Classic American novels and stories",
    searchTitle: "Classic American Novels & Stories to Read Free",
    description: "{count} classic American novels and stories, free to read online: {authors}, each with a who’s who by chapter.",
    intro: "From the Mississippi to the Klondike: the American novels and stories of the nineteenth and early twentieth centuries.",
    basis: "Books Project Gutenberg shelves under American literature.",
    test: (book) => has(book.shelves, /^American Literature$/),
  },
  {
    slug: "classic-plays",
    title: "Classic plays, with who’s who by act and scene",
    searchTitle: "Classic Plays: Characters by Act and Scene",
    description: "{count} classic plays, free to read online: {authors}, each with its characters listed act by act and scene by scene.",
    intro: "Shakespeare, Ibsen, Wilde, Shaw, Chekhov and the Greeks: plays to read rather than see, with a who’s who that only shows the people who have spoken so far.",
    basis: "Plays whose speakers and acts or scenes Mothli can read from their own text: the names over each speech, the list of characters and the play’s own act and scene headings.",
    test: (book) => book.kind === "play",
  },
];

export type BuiltCollection = Collection & { books: Book[] };

export const collectionPath = (collection: Pick<Collection, "slug">) => `${COLLECTIONS_PATH}/${collection.slug}`;

/** The collections with enough books to be worth a page, each with its books in order. */
export function collectionsOf(books: Book[] = BOOKS, rules: Collection[] = COLLECTION_RULES): BuiltCollection[] {
  return rules
    .map((rule) => ({ ...rule, books: books.filter(rule.test).sort(rule.order ?? ((a, b) => a.rank - b.rank)) }))
    .filter((collection) => collection.books.length >= MIN_COLLECTION);
}

export const COLLECTIONS: BuiltCollection[] = collectionsOf();

/** The authors in a list, by their most-read book in it: what its description names. A co-author
 * whose every book in the list is already under a name before theirs is not named again. */
export function leadingAuthors(collection: BuiltCollection, authors: Author[] = AUTHORS): string[] {
  const theirs = (author: Author) => collection.books.filter((book) => author.books.includes(book));
  const best = (author: Author) => Math.min(...theirs(author).map((book) => book.rank));
  const named = new Set<Book>();
  const names: string[] = [];
  for (const author of authors.filter((found) => theirs(found).length).sort((a, b) => best(a) - best(b))) {
    if (theirs(author).every((book) => named.has(book))) continue;
    for (const book of theirs(author)) named.add(book);
    names.push(author.name);
  }
  return names;
}

/** The search result's description: the count, and as many of the leading authors as fit in 160
 * characters, "and more" when some are left out. */
export function collectionDescription(collection: BuiltCollection, authors: Author[] = AUTHORS): string {
  const names = leadingAuthors(collection, authors);
  const fill = (text: string) => collection.description.replace("{count}", String(collection.books.length)).replace("{authors}", text);
  for (let shown = Math.min(names.length, 5); shown >= 1; shown -= 1) {
    const text = fill(shown < names.length ? `${names.slice(0, shown).join(", ")} and more` : joinAnd(names));
    if (text.length <= 160) return text;
  }
  return fill("classic authors");
}

/** The collections a book is in. */
export const collectionsOfBook = (book: Book, collections: BuiltCollection[] = COLLECTIONS) =>
  collections.filter((collection) => collection.books.includes(book));

const NUMBER_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
export const countWords = (count: number) => NUMBER_WORDS[count] ?? String(count);

/** The title in search results (before " · Mothli"), aimed at "[author] books" searches. */
export function authorSearchTitle(author: Author): string {
  if (author.slug === "agatha-christie") return "Agatha Christie Books to Read Free · Where to Start";
  if (author.slug === "alexandre-dumas") return "Alexandre Dumas Books · Monte Cristo or The Three Musketeers?";
  for (const title of [
    `${author.name} Books: Read Free Online, with Who’s Who by Chapter`,
    `${author.name} Books: Read Free Online, Who’s Who by Chapter`,
    `${author.name} Books: Read Free Online`,
    `${author.name} Books`,
  ]) if (title.length <= 65) return title;
  return `${author.name.slice(0, 58).replace(/\s+\S*$/, "")}… Books`;
}

/** The search result's description, under 160 characters: the books by name, then reading free. */
export function authorDescription(author: Author): string {
  const count = author.books.length;
  if (author.slug === "agatha-christie") {
    return `Start with Poirot or Tommy and Tuppence. Compare ${count} free Agatha Christie books by reading time and follow each cast without seeing ahead.`;
  }
  if (author.slug === "alexandre-dumas") {
    return "Choose between The Count of Monte Cristo and The Three Musketeers. Compare reading times, read free online and check characters as you go.";
  }
  const titles = author.books.map((book) => book.short);
  for (let shown = Math.min(titles.length, 4); shown >= 1; shown -= 1) {
    const list = shown < titles.length ? `${titles.slice(0, shown).join(", ")} and more` : joinAnd(titles);
    const text = `Read ${countWords(count)} books by ${author.name} free online: ${list}. Each with a who’s who by chapter and no spoilers.`;
    if (text.length <= 160) return text;
  }
  const short = `Read ${countWords(count)} books by ${author.name} free online, each with a who’s who by chapter and no spoilers.`;
  return short.length <= 160 ? short : `Books by ${author.name.slice(0, 80)}, free to read online with a who’s who by chapter.`;
}

export function joinAnd(items: string[]): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

export const AUTHORS_TITLE = "Authors of the free classics";
export const AUTHORS_SEARCH_TITLE = "Classic Authors A–Z: Free Books Online, Who’s Who by Chapter";
export const AUTHORS_DESCRIPTION =
  "Classic authors A to Z, from Austen and Dickens to Tolstoy and Verne: their public-domain books free to read online, each with a who’s who by chapter.";
export const COLLECTIONS_TITLE = "Collections of free classics";
export const COLLECTIONS_SEARCH_TITLE = "Classic Book Lists: Mystery, Gothic, Adventure and More";
export const COLLECTIONS_DESCRIPTION =
  "Lists of classic books to read free online: short novels, mysteries, gothic horror, adventure, science fiction, children’s classics and more.";

/** The checks a bad author or collection fails at build time: a bad or repeated address, one that
 * would land on a book's own address, or a description too long for a search result. */
export function checkShelves(authors: Author[] = AUTHORS, collections: BuiltCollection[] = COLLECTIONS, books: Book[] = BOOKS): void {
  const reserved = new Set(["authors", "collections"]);
  for (const book of books) if (reserved.has(book.slug)) throw new Error(`a book's address ${bookPath(book)} is taken by an index`);
  const seen = new Set<string>();
  for (const author of authors) {
    if (!SLUG_PATTERN.test(author.slug)) throw new Error(`bad author address ${author.slug}`);
    if (seen.has(author.slug)) throw new Error(`two authors at ${author.slug}`);
    seen.add(author.slug);
    if (authorDescription(author).length > 160) throw new Error(`${author.slug}: description over 160 characters`);
  }
  const lists = new Set<string>();
  for (const collection of collections) {
    if (!SLUG_PATTERN.test(collection.slug)) throw new Error(`bad collection address ${collection.slug}`);
    if (lists.has(collection.slug)) throw new Error(`two collections at ${collection.slug}`);
    lists.add(collection.slug);
    if (collectionDescription(collection).length > 160) throw new Error(`${collection.slug}: description over 160 characters`);
    if (collection.searchTitle.length > 65) throw new Error(`${collection.slug}: search title over 65 characters`);
    if (collection.books.length < MIN_COLLECTION) throw new Error(`${collection.slug}: fewer than ${MIN_COLLECTION} books`);
  }
}
