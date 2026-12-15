/** Shared fixtures: finding a name in the cast (`storySearch.ts`), row by row, so a mobile suite
 * can replay the same rows. `found` is the shown names in order, with the alias that matched. */

export const SEARCH_CAST = [
  { name: "Elizabeth Bennet", aliases: ["Lizzy", "Eliza"], type: "character" },
  { name: "Mr. Darcy", aliases: ["Fitzwilliam Darcy"], type: "character" },
  { name: "Jane Bennet", aliases: [], type: "character" },
  { name: "Catherine de Bourgh", aliases: ["Lady Catherine"], type: "character" },
  { name: "Pemberley", aliases: [], type: "place" },
  { name: "Saint Pancras", aliases: [], type: "place" },
  { name: "Mrs. Hurst", aliases: ["Louisa"], type: "character" },
];

export const SEARCH_ROWS: { name: string; query: string; found: [string, string | null, string][] }[] = [
  { name: "an empty query finds nothing", query: "  ", found: [] },
  { name: "an alias said in full, shown through it, with no guess beside it (Louisa sounds like it)",
    query: "lizzy", found: [["Elizabeth Bennet", "Lizzy", "exact"]] },
  { name: "starts with comes before contains, then the cast's own order", query: "e",
    found: [["Elizabeth Bennet", null, "starts"], ["Jane Bennet", null, "contains"],
      ["Catherine de Bourgh", null, "contains"], ["Pemberley", null, "contains"]] },
  { name: "a later word of the name", query: "bennet",
    found: [["Elizabeth Bennet", null, "words"], ["Jane Bennet", null, "words"]] },
  { name: "each word starts a different name word", query: "eliz ben",
    found: [["Elizabeth Bennet", null, "words"]] },
  { name: "accents and punctuation do not matter", query: "Pémberley!", found: [["Pemberley", null, "exact"]] },
  { name: "honorifics compare equal", query: "mister darcy", found: [["Mr. Darcy", null, "exact"]] },
  { name: "an honorific shortened still starts the name", query: "st panc", found: [["Saint Pancras", null, "starts"]] },
  { name: "a misspelling is close", query: "Darsy", found: [["Mr. Darcy", null, "close"]] },
  { name: "a half-typed misspelling is close", query: "Elizb", found: [["Elizabeth Bennet", null, "close"]] },
  { name: "a name that sounds the same", query: "Kathryn", found: [["Catherine de Bourgh", null, "sounds"]] },
  { name: "three letters are too few to guess a spelling from", query: "dra", found: [] },
  { name: "nothing like it", query: "Wickham", found: [] },
];

/** CONTRACT B6: the same examples pass in the server's tests. */
export const PHONETIC_ROWS: [string, string][] = [
  ["darsy", "drs"], ["darcy", "drs"], ["catherine", "ktrn"], ["katherine", "ktrn"], ["knight", "nt"],
  ["wright", "rt"], ["elizabeth", "alsbt"], ["phillip", "flp"],
];
