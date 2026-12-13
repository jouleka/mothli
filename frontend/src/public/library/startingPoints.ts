/** Only recommend editions actually on the shelf. Reading times come from those editions. */
export const startingPoints: Record<string, {
  heading: string;
  picks: [pg: number, mood: string, reason: string][];
}> = {
  "agatha-christie": {
    heading: "Which Agatha Christie book should I read first?",
    picks: [
      [863, "Meet Poirot", "Start at a country house with Hastings as your guide. Keep a list of who was awake when."],
      [61262, "One case before bed", "Pick a single puzzle and put the book down when Poirot explains it. You can start fresh tomorrow."],
      [1155, "A chase through London", "Tommy and Tuppence are broke and looking for adventure. Take this route if you like banter as much as clues."],
    ],
  },
  "alexandre-dumas": {
    heading: "How long an adventure do you want?",
    picks: [
      [1257, "A lively first read", "Follow a young swordsman who manages to arrange three duels in one afternoon. Start here for friendship and comic timing."],
      [1184, "A long, slow reckoning", "A sailor comes home with everything to look forward to. Give this one time and keep a note of who envies him and why."],
    ],
  },
  "auguste-maquet": {
    heading: "Two ways into Maquet’s work with Dumas",
    picks: [
      [1184, "Follow a single life", "Start on the waterfront in Marseille. Watch how the same homecoming means something different to each person waiting on shore."],
      [1257, "Follow a group", "Start with d’Artagnan’s disastrous introductions. See how quickly a scene changes when a stranger takes someone’s side."],
    ],
  },
  "jane-austen": {
    heading: "Which Austen suits you today?",
    picks: [
      [1342, "Family banter", "Start with the Bennets if you like family comedy. Listen for the moment Mr. Bennet lets his wife in on the joke."],
      [105, "An old decision", "Anne has had years to think about the engagement she broke off. Try this if you prefer the things people leave unsaid."],
      [158, "A confident matchmaker", "Read along with Emma and keep your own list of who likes whom. Compare it with hers."],
    ],
  },
  "gothic-horror-classics": {
    heading: "What kind of unease are you after?",
    picks: [
      [43, "A locked door", "Walk through London with a lawyer who can’t leave a strange story alone. Short enough for one dark evening."],
      [84, "A voice in the ice", "A ship picks up a stranger far from land. Listen for the moment one man’s account gives way to another’s."],
      [345, "A trail of evidence", "Piece together letters, diaries and newspaper cuttings. For a group read, give each voice to a different reader."],
    ],
  },
  "mystery-detective-novels": {
    heading: "Choose your first case",
    picks: [
      [244, "Two new flatmates", "Watch Watson trying to work out what Holmes does for a living before they investigate a case together."],
      [69087, "Village gossip", "Make two columns as you read. Put what the doctor witnesses in one and what Caroline hears in the other."],
      [1661, "Short investigations", "Try one visit to Baker Street at a time. Pause when the client finishes speaking and make your own guess."],
    ],
  },
  "short-classic-novels": {
    heading: "Pick a weekend read",
    picks: [
      [43, "One quiet evening", "A London walk, a sinister door and a lawyer with an unsettling document. Read by lamplight."],
      [64317, "Two sittings", "Spend the first sitting at the parties and the second untangling what the guests have told you. Pause after Chapter IV."],
      [36, "A Sunday afternoon", "Watch familiar English roads and railway lines become very strange indeed. Keep a map of Surrey nearby."],
    ],
  },
};
