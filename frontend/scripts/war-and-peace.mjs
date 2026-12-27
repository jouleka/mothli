/* Who is named in each chapter of War and Peace, for the picture on /guides/war-and-peace-one-chapter-a-day.
 * node scripts/war-and-peace.mjs pg2600.txt > src/public/guides/war-and-peace.json
 * The text is https://www.gutenberg.org/cache/epub/2600/pg2600.txt, which has 365 chapters. */
import { readFileSync } from "node:fs";

// The name on the picture (as the reader first knows it, so no later marriage or title), the family,
// how the text names them, the chapters where those words mean somebody else, and the chapters that
// name them only by surname or first name. The passages with shared names were read.
// "The count" and "he" are not counted, nor is "young Bolkónski" in the first chapter, before anyone
// says he is Prince Andrew.
const PEOPLE = [
  ["Pierre", "", /Pierre\b|Peter Kiríl/, [], [55, 80, 119, 151, 241]],
  ["Prince Andrew", "b", /(?<!St\. |Saint )\bAndrew\b(?! Sevast)/, [], [51, 57, 70, 187, 203, 241]],
  ["Natásha", "r", /Natásha\b|Natalie\b/, [], [10, 124, 131, 147, 175]],
  ["Nicholas Rostóv", "r", /(?<!Prince |[Ll]ittle |Saint |St\. |Uncle )\bNicholas\b(?! Andréevich| Bolkónski| Iván)|(?<!Count |Ilyá |Pétya |Andréevich )\bRostóv\b|Nikólenka/,
    [108, 120, 125, 132, 183, 190, 243, 251, 259, 306, 333]], // his father, the Rostóv household, a saint's icon, Prince Andrew's son
  ["Princess Mary", "b", /\b(Princess|[Cc]ountess) Mary\b/, [], [151, 207, 353]],
  ["Old Prince Bolkónski", "b", /\b[Oo]ld prince\b|\b[Oo]ld Prince (Nicholas )?Bolkónski|Prince Nicholas (Andréevich|Bolkónski)|^At Bald Hills|King of Prussia\.’/, [77]], // the baby
  ["Sónya", "r", /Sónya\b/],
  ["Pétya", "r", /Pétya\b/, [9, 348, 353], [318]], // Anatole's name for Pierre, and a baby
  ["Count Rostóv", "r", /\bCount Rostóv\b|\bIlyá (Rostóv|Andréevich)|\b[Oo]ld count\b/, [24, 104, 203, 236, 265, 269, 330], [11, 207]], // Nicholas, and other old counts
  ["Countess Rostóva", "r", /\bCountess Rostóva\b|\bold countess\b/, [117, 147, 152, 165, 166, 175]], // her daughters
  ["Véra", "r", /Véra\b/],
  ["Berg", "", /\bBerg\b/],
  ["Borís", "", /Borís\b|\bDrubetskóy\b/],
  ["Anna Mikháylovna", "", /Anna Mikháylovna\b|Princess Drubetskáya\b/, [192]], // Julie
  ["Julie Karágina", "", /\bJulie\b/],
  ["Hélène", "k", /Hélène\b|Countess Bezúkhova\b/, [25, 347]], // Julie's joke, and Natásha
  ["Anatole", "k", /Anatole\b/, [], [184, 279]],
  ["Prince Vasíli", "k", /Prince Vasíli\b/, [], [58]],
  ["Hippolyte", "k", /Hippolyte\b/],
  ["Anna Pávlovna", "", /Anna Pávlovna\b/],
  ["Lise", "b", /\bLise\b|[Ll]ittle [Pp]rincess\b/],
  ["Mlle Bourienne", "", /Bourienne\b/],
  ["Tíkhon", "", /Tíkhon\b/, [301, 303, 304, 305]], // Tíkhon Shcherbáty
  ["Dólokhov", "", /Dólokhov\b/],
  ["Denísov", "", /Denísov\b/],
  ["Márya Dmítrievna", "", /Márya Dmítrievna\b/],
  ["Shinshín", "", /Shinshín\b/],
  ["Count Bezúkhov", "", /\bCyril\b|\bCount Bezúkhov\b/, [51, 55, 86, 94, 97, 119, 126, 184, 240, 291]], // Pierre, and other Cyrils
  ["Napoleon", "", /Napoleon\b|\bBu?onaparte\b/],
  ["Kutúzov", "", /Kutúzov\b/],
  ["Emperor Alexander", "", /\bAlexand(er|re)\b(?! the Great)/, [350]], // Prince Alexander Golítsyn
  ["Nesvítski", "", /Nesvítski\b/],
  ["Zherkóv", "", /Zherkóv\b/],
  ["Bilíbin", "", /Bilíbin\b/],
  ["Lavrúshka", "", /Lavrúshka\b/],
  ["Bagratión", "", /Bagratión\b/],
  ["Captain Túshin", "", /Túshin\b/],
  ["Timókhin", "", /Timókhin\b/],
  ["Speránski", "", /Speránski\b/],
  ["Alpátych", "", /Alpátych\b/],
  ["Count Rostopchín", "", /Rostopchín\b/],
  ["Dron", "", /\bDron\b/],
  ["Karatáev", "", /Karatáev\b/],
  ["Murat", "", /\bMurat\b/],
];

const text = readFileSync(process.argv[2], "utf8").replace(/\r\n/g, "\n").split("*** END OF")[0];
// Each part's heading in the book itself (the table of contents lists all its chapters together).
const parts = [...text.matchAll(/^(BOOK [A-Z]+: \d{4}|FIRST EPILOGUE|SECOND EPILOGUE)[^\n]*\n+CHAPTER I\n\n+(?! *CHAPTER)/gm)];
const chapters = parts.flatMap((part, i) => {
  const name = part[1].split(":")[0].toLowerCase().replace(/\b[a-z]/g, letter => letter.toUpperCase());
  return text.slice(part.index, parts[i + 1]?.index).split(/^CHAPTER [IVXL]+$/m).slice(1)
    .map((body, k) => ({ name, number: k + 1, body: body.replace(/_/g, "").replace(/\s+/g, " ").trim() }));
});
if (chapters.length !== 365) throw new Error(`${chapters.length} chapters, not 365`);

const books = [];
for (const { name, body } of chapters) {
  if (books.at(-1)?.name !== name) books.push({ name, words: [] });
  books.at(-1).words.push(body.split(" ").length);
}
const people = PEOPLE.map(([name, family, pattern, others = [], surname = []]) => ({
  name, family, days: chapters.flatMap(({ body }, i) => (pattern.test(body) && !others.includes(i + 1)) || surname.includes(i + 1) ? [i + 1] : []),
})).sort((a, b) => a.days[0] - b.days[0] || b.days.length - a.days.length);
process.stdout.write(`{"books":[\n${books.map(row => JSON.stringify(row)).join(",\n")}\n],"people":[\n${people.map(row => JSON.stringify(row)).join(",\n")}\n]}\n`);
