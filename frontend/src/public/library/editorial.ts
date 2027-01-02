/** Reviewed against the matching Project Gutenberg edition, at the END of the named section.
 * Keep these edits outside classics/ so a catalogue rebuild cannot overwrite them. A note or
 * alias must be true at its own stop, even if an earlier card refers to the same person. */
import { chapterNotes } from "./chapterNotes";
import type { Book, Person } from "./model";

export const EDITORIAL_DATE = "2026-12-13";

type Entry = string | null | { role: string; also?: string[]; line?: string; updates?: string };
type Stop = {
  label: string;
  /** Original card name -> short introduction, replacement fields or null for a false match. */
  people?: Record<string, Entry>;
  /** A person the extractor missed, with evidence from this section. */
  add?: [name: string, line: string, role: string, ...aliases: string[]][];
  recap?: string;
  question?: string;
  /** A name this section repeats -> the earlier card it means, or null when it is someone else's. */
  mentions?: Record<string, string | null>;
  /** Earlier cards this section names that the extractor missed. */
  again?: string[];
};

type Review = {
  description: string;
  note?: Book["note"];
  stops: Record<number, Stop>;
};

const reviews: Record<number, Review> = {
  11: {
    description: "Follow Alice and the White Rabbit through all 12 chapters of Wonderland. Look up the characters, catch up on a chapter or take a question to your book club.",
    stops: {
      1: {
        label: "Chapter I",
        people: { Alice: "A girl bored with her sister’s book. She follows an unusually well-dressed rabbit underground." },
        add: [["White Rabbit", "…when suddenly a White Rabbit with pink eyes ran close by her.", "The anxious owner of a waistcoat and a watch. Alice hears him worrying about being late.", "Rabbit"]],
      },
      2: { label: "Chapter II", people: { Mouse: "Alice’s swimming companion. Even the mention of a cat upsets him." } },
      3: { label: "Chapter III", people: {
        Dodo: "The bird who devises a Caucus-race to dry everyone off.",
        Dinah: "Alice’s cat at home. The other animals would rather not hear about her hunting skills.",
        Lory: "A bird who claims to know better than Alice on grounds of age.",
        Duck: "One of the wet birds. The Duck wants to know exactly what the Mouse means by ‘it’.",
        Eaglet: "The young eagle who asks the Dodo to speak plain English.",
      } },
      4: {
        label: "Chapter IV", people: { "White Rabbit": null, "Miss Alice": null },
        add: [["Bill", "The first thing she heard was a general chorus of “There goes Bill!”", "The little lizard sent to investigate the Rabbit’s chimney.", "Lizard"]],
      },
      5: { label: "Chapter V", people: {
        Caterpillar: "The hookah smoker on the mushroom who asks Alice who she is.",
        Pigeon: "A mother guarding her eggs. Alice’s long neck alarms her.",
        "Father William": "The surprisingly agile old man in the poem Alice tries to recite.",
      } },
      6: {
        label: "Chapter VI", people: {
          Cat: { role: "The grinning guide who directs Alice towards the Hatter and the March Hare.", also: ["Cheshire Cat"] },
          Footman: null,
        },
        add: [["Duchess", "…the Duchess was sitting on a three-legged stool in the middle, nursing a baby…", "The recipient of an invitation to play croquet. Alice finds her in a very smoky kitchen."]],
      },
      7: { label: "Chapter VII", people: {
        Hatter: "The tea drinker with an unanswered riddle and a quarrel with Time.",
        Dormouse: "A drowsy guest who tells the story of three sisters at the bottom of a well.",
        Hare: { role: "The host who offers Alice wine at a table set only for tea.", also: ["March Hare"] },
      } },
      8: {
        label: "Chapter VIII", people: { Hearts: null },
        add: [
          ["Queen", "“I heard the Queen say only yesterday you deserved to be beheaded!”", "The impatient ruler of the croquet ground. She keeps ordering executions.", "Queen of Hearts"],
          ["King", "The King laid his hand upon her arm, and timidly said “Consider, my dear: she is only a child!”", "The Queen’s husband. He intervenes when Alice talks back.", "King of Hearts"],
          ["Knave of Hearts", "Then followed the Knave of Hearts, carrying the King’s crown on a crimson velvet cushion…", "The courtier who carries the crown in the royal procession.", "Knave"],
        ],
      },
      9: { label: "Chapter IX", people: {
        Gryphon: "The creature the Queen orders to escort Alice to the Mock Turtle.",
        "Mock Turtle": "A melancholy storyteller who remembers his schooldays under the sea.",
      } },
      11: { label: "Chapter XI", people: { Lizard: null } },
      12: { label: "Chapter XII", people: { Bill: null, Knave: null } },
    },
  },
  24022: {
    description: "Meet Scrooge, Marley and the Cratchits in A Christmas Carol. Read a short recap of each of the five staves with a question to discuss after each one.",
    stops: {
      1: {
        label: "Stave One",
        people: {
          Ghost: null, "Lord Mayor": null,
          "Mr. Scrooge": { role: "The owner of a cold counting-house who would rather work than celebrate Christmas.", also: ["Ebenezer", "Scrooge"] },
          "Mr. Marley": { role: "Scrooge’s dead business partner. He comes to warn Scrooge about the chain he is making.", also: ["Jacob", "Marley"] },
        },
        add: [["Bob Cratchit", "Bob Cratchit went down a slide on Cornhill, at the end of a lane of boys…", "Scrooge’s clerk. He has to ask for Christmas Day off.", "Bob"]],
      },
      2: { label: "Stave Two", people: {
        Spirit: { role: "The first of the three visitors Marley promised. It takes Scrooge back to his youth.", also: ["Ghost of Christmas Past"] },
        Fezziwig: "The generous employer who taught Scrooge his trade and threw a memorable party.",
        "Mrs. Fezziwig": "The hostess who dances with her husband at the warehouse party.",
        "Master Scrooge": null, Fan: "Scrooge’s younger sister. She comes to bring him home from school.",
        "Sir Roger de Coverley": null,
      } },
      3: { label: "Stave Three", people: {
        "Bob Cratchit": null, "Tiny Tim": "Bob’s youngest son. He rides home on his father’s shoulder after church.",
        "Mrs. Cratchit": "Bob’s wife. She has strong feelings about toasting his employer.",
        Peter: "The Cratchit son dressed for dinner in his father’s best shirt collar.",
        Fred: "Scrooge’s nephew. He still hopes to persuade his uncle to join the festivities.",
        Day: null, "Jacob Marley": null, "Master Peter": null, "Uncle Scrooge": null,
        Topper: "A guest at Fred’s party who plays a suspiciously successful game of blind man’s buff.",
        Martha: "The eldest Cratchit daughter. She has been working late at the milliner’s.",
        "Miss Belinda": "The Cratchits’ second daughter, busy helping with Christmas dinner.",
      } },
      4: { label: "Stave Four", people: {
        Joe: "The dealer who buys a dead man’s belongings in the back of his shop.",
        "Mrs. Dilber": "The laundress who brings a bundle of possessions to Joe.", "Mr. Cratchit": null,
      } },
    },
  },
  844: {
    description: "Keep Jack, Algernon and their invented names straight in The Importance of Being Earnest. Revisit each of the three acts with a recap and a discussion question.",
    stops: {
      1: { label: "Act I", people: {
        Algernon: "A London bachelor with a convenient invalid friend called Bunbury.",
        Lane: "Algernon’s manservant. He can explain the absence of the cucumber sandwiches.",
        Jack: "Algernon’s friend, known in London as Ernest. He wants to marry Gwendolen.",
        "Lady Bracknell": "Gwendolen’s mother. She interviews potential sons-in-law with a notebook at the ready.",
        Gwendolen: "Algernon’s cousin. She has very definite ideas about her future husband’s first name.",
      } },
      2: { label: "Act II", people: {
        "Miss Prism": "Cecily’s governess. She has strong opinions on fiction and a fondness for the rector.",
        Cecily: "Jack’s ward. She keeps a diary and has a lively interest in her guardian’s brother.",
        Chasuble: "The local rector. Two men suddenly want to engage his services for a christening.",
        Merriman: "The butler at Jack’s country house who serves tea during a tense exchange.",
      } },
    },
  },
  60976: {
    description: "Catch up on Rip Van Winkle with a story recap, character guide and discussion question. Read Washington Irving’s story free in Mothli.",
    stops: {
      1: { label: "The story", people: {
        "Rip Van Winkle": "A helpful neighbour who will gladly work on almost any farm except his own.",
        "Dame Van Winkle": "Rip’s wife. She is tired of the state of their household.",
        Wolf: "Rip’s dog and companion on his walk into the mountains.",
        "Nicholas Vedder": "The innkeeper who presides over the village gatherings.",
        "King George": "The British monarch whose portrait Rip remembers on the inn sign.",
        "General Washington": "The figure on the changed sign when Rip comes back to the village.",
        "Mr. Doolittle": null,
      } },
    },
  },
  1184: {
    description: "Follow Edmond Dantès through all 117 chapters of The Count of Monte Cristo. Look up names as you read, starting with a recap of the arrival in Marseille.",
    stops: {
      1: {
        label: "Chapter 1",
        recap: "The Pharaon returns to Marseille without her captain. Edmond explains the stop at Elba to the shipowner, who tells him he may soon have command of the ship. Danglars watches the conversation.",
        question: "How does Danglars make the same stop at Elba sound different from Edmond’s account?",
        people: {
          "Edmond Dantès": { role: "The young sailor who brings the Pharaon into port after the captain dies.", line: "…there was a great difference in the expression of the two men who thus followed the movements of Edmond Dantès." },
          "M. Morrel": "The shipowner who comes out to meet the Pharaon before she docks.",
          "M. Danglars": "The ship’s supercargo. He draws Morrel’s attention to a delay on the voyage.",
          "Captain Leclere": "The late captain of the Pharaon. Edmond followed his last orders.",
        },
      },
      2: { label: "Chapter 2", people: { "M. Dantès": "Edmond’s father. He has been living on very little while his son was at sea." } },
      3: { label: "Chapter 3", people: {
        "Mercédès": "The young woman Edmond wants to marry. She lives in the Catalan village near Marseille.",
        Fernand: "Mercédès’s cousin. He wants her to give up waiting for Edmond.", Catalan: null, "Madame Dantès": null,
      } },
      4: { label: "Chapter 4", people: { "Mademoiselle Mercédès": null } },
      6: {
        label: "Chapter 6",
        people: {
          "M. Villefort": { role: "The deputy procureur, engaged to Renée. A staunch royalist, he doesn’t use his father’s name.", also: ["M. de Villefort", "Villefort"], line: "“If the marquise will deign to repeat the words I but imperfectly caught, I shall be delighted to answer,” said M. de Villefort." },
        },
        // The marquise and Villefort both say in this chapter that Noirtier is his father.
        add: [["Noirtier", "…while the Citizen Noirtier was a Girondin, the Count Noirtier became a senator.", "Villefort’s father, a Girondin in the Revolution and later a Bonapartist.", "Count Noirtier"]],
      },
      // Below: places, nationalities and forms of address that aren't characters, and second cards
      // for people already met. Cards that would connect two identities are left as they are.
      9: { label: "Chapter 9", people: { Corsican: null, "Mademoiselle Renée": null } },
      10: { label: "Chapter 10", people: { Marseilles: null } },
      12: { label: "Chapter 12", people: {
        "M. Villefort": { updates: "M. Villefort", role: "Noirtier’s son, the deputy procureur from Marseille. Gérard is his first name.", also: ["M. de Villefort", "Villefort", "Gérard"], line: "“And if I have come, my dear father,” said Gérard, drawing closer to M. Noirtier, “do not complain, for it is for you that I came, and my journey will be your salvation.”" },
        Noirtier: { updates: "Noirtier", role: "Villefort’s father, a Bonapartist. He calls on his son in Paris.", also: ["M. Noirtier", "Count Noirtier"], line: "“Ah, ha, that’s it, is it?” said Noirtier; “and why, then, have they not laid hands on him?”" },
        "Gérard": null,
      } },
      16: { label: "Chapter 16", people: { "General Monarchy": null } },
      23: { label: "Chapter 23", people: { "La Jeune Amélie": null } },
      26: { label: "Chapter 26", people: { "Monsieur Morrel": null } },
      29: { label: "Chapter 29", people: { "M. Emmanuel": null, "Mademoiselle Julie": null } },
      34: { label: "Chapter 34", people: { "M. Albert": null } },
      35: { label: "Chapter 35", people: { "Monsieur Bertuccio": null } },
      37: { label: "Chapter 37", people: { Frenchman: null, Viscount: null } },
      38: { label: "Chapter 38", people: { Death: null } },
      40: { label: "Chapter 40", people: {
        // The extractor's line was about the island, in Chapter 18.
        "Monte Cristo": { role: "The count Albert met in Rome, now his guest at breakfast in Paris.", line: "Everyone looked at Monte Cristo with astonishment; he spoke with so much simplicity that it was evident he spoke the truth, or that he was mad." },
        Arabs: null,
      } },
      41: { label: "Chapter 41", people: { Épinay: null, Sailor: null } },
      44: { label: "Chapter 44", people: { Nîmes: null, "Palais Royal": null } },
      46: { label: "Chapter 46", people: { "Monsieur Baptistin": null } },
      47: { label: "Chapter 47", people: { "De Villefort": null } },
      52: { label: "Chapter 52", people: { Sicily: null, "Doctor Adelmonte": null } },
      59: { label: "Chapter 59", people: { "Mademoiselle Valentine de Villefort": null } },
      60: { label: "Chapter 60", people: { "Mademoiselle Noirtier de Villefort": null, "Madame Franz": null } },
      62: { label: "Chapter 62", people: { Spahis: null } },
      63: { label: "Chapter 63", people: { Parisians: null, Romans: null } },
      64: { label: "Chapter 64", people: { "Master Caderousse": null } },
      65: { label: "Chapter 65", people: { Armilly: null } },
      66: { label: "Chapter 66", people: { Tuscany: null, "Monsieur Danglars": null } },
      69: { label: "Chapter 69", people: { "Monsieur Zaccone": null } },
      74: { label: "Chapter 74", people: { "M. Nortier": null } },
      76: { label: "Chapter 76", people: { Catalane: null, "Sir Mocker": null } },
      77: { label: "Chapter 77", people: { Palikares: null, Albanian: null, "Mademoiselle Goodness": null, "Mademoiselle Silence": null, "Mademoiselle Chastity-Modesty-Innocence Danglars": null } },
      83: { label: "Chapter 83", people: { Toulon: null } },
      90: { label: "Chapter 90", people: { Yanina: null } },
      94: { label: "Chapter 94", people: { "Monsieur Procureur": null } },
      110: { label: "Chapter 110", people: { "Mr. Procureur": null } },
      111: { label: "Chapter 111", people: { "M. Procureur": null } },
      116: { label: "Chapter 116", people: { "Papal States": null } },
    },
  },
  146: {
    // The same words this page had before it was reviewed: only its names are corrected here.
    description: "A Little Princess characters, chapter by chapter. Revisit passages, find names and try a book club question. Read free in Mothli.",
    // This edition's page runs from Chapter 4, so a stop's number is three behind its chapter's.
    stops: {
      1: {
        label: "Chapter 4",
        people: {
          Sara: "A pupil at Miss Minchin’s school. Lottie calms down for her when no one else can manage it.",
          "Miss Minchin": { role: "The head of the Select Seminary, where Sara is a pupil. Miss Amelia is her sister.", also: [] },
          Lottie: { role: "One of the youngest pupils, known for her tantrums. Sara offers to be her mamma.", also: ["Miss Legh"] },
          "Miss Legh": null,
        },
        // Chapter 1 says they are sisters, so it is no surprise here.
        add: [["Miss Amelia", "Also it was true that while Lottie disliked Miss Minchin, who was cross, and Miss Amelia, who was foolishly indulgent, she rather liked Sara, little as she knew her.", "Miss Minchin’s sister, who helps her run the school. She has no luck stopping Lottie’s tantrum."]],
      },
      // Below: second cards for people already met, and a doll in a box.
      2: { label: "Chapter 5", people: { "Mademoiselle Sara": null } },
      3: { label: "Chapter 6", people: { "Miss Sara": null } },
      4: { label: "Chapter 7", people: { Doll: null } },
      // Sara makes up names for the Large Family. The book gives Donald's real one in Chapter 10,
      // his father's in Chapter 12 and his mother's in Chapter 18.
      7: { label: "Chapter 10", people: { Donald: { role: "The boy with the sixpence, from the Large Family. Guy Clarence is the name Sara made up for him.", also: ["Guy Clarence"] } } },
      9: { label: "Chapter 12", people: {
        "Mr. Carmichael": { role: "The father of the Large Family. Mr. Montmorency is the name Sara made up for him.", also: ["Carmichael", "Mr. Montmorency"] },
        "Mr. Montmorency": null,
        "Mrs. Montmorency": "The mother of the Large Family, by the name Sara made up for her.",
      } },
      10: { label: "Chapter 13", people: { "Guy Clarence": null } },
      12: { label: "Chapter 15", people: { "Miss Ermengarde": null } },
      // A misprint in this edition.
      14: { label: "Chapter 17", people: { "Mr. Carrrisford": null } },
      15: { label: "Chapter 18", people: {
        "Mrs. Carmichael": { updates: "Mrs. Montmorency", role: "The mother of the Large Family. Sara had called her Mrs. Montmorency." },
        "Miss Crewe": null,
      } },
    },
  },
  28054: {
    // The same words this page had before it was reviewed: only its names are corrected here.
    description: "The Brothers Karamazov characters, chapter by chapter. Revisit passages, find names and try a book club question. Read free in Mothli.",
    // Most null cards are a second card for someone already met; the rest are noted.
    stops: {
      1: { label: "Chapter 1", people: {
        "Fyodor Pavlovitch": { role: "A landowner, the father of the three Karamazov brothers.", also: ["Fyodor Pavlovitch Karamazov"] },
        "Adelaïda Ivanovna": "Fyodor Pavlovitch’s first wife and Mitya’s mother.",
      } },
      2: { label: "Chapter 2", people: {
        Mitya: { role: "The eldest of the three brothers. Mitya is short for Dmitri.", also: ["Dmitri Fyodorovitch", "Dmitri"] },
      } },
      3: {
        label: "Chapter 3",
        people: {
          "Ivan Fyodorovitch": "The second brother, the elder son of the second marriage.",
          "Yefim Petrovitch": { role: "The guardian who paid for Ivan and Alexey’s education.", also: ["Yefim Petrovitch Polenov"] },
        },
        add: [["Sofya Ivanovna", "He took this second wife, Sofya Ivanovna, also a very young girl, from another province…", "Fyodor Pavlovitch’s second wife, the mother of Ivan and Alexey."]],
      },
      4: { label: "Chapter 4", people: {
        Alyosha: { role: "The youngest brother, a novice at the monastery. Alyosha is short for Alexey.", also: ["Alexey Fyodorovitch Karamazov", "Alexey"] },
        Grigory: "Fyodor Pavlovitch’s old servant. He looked after all three boys.",
        Zossima: "The elder at the monastery, whom Alyosha follows.",
      } },
      5: { label: "Chapter 5", people: { "Pyotr Alexandrovitch Miüsov": "A cousin of Fyodor Pavlovitch’s first wife. He once took charge of Mitya." } },
      6: { label: "Chapter 6", people: {
        "Madame Hohlakov": "A lady who has brought her sick daughter to the elder.",
        "Father Superior": "The head of the monastery.",
        "Pyotr Alexandrovitch": { updates: "Pyotr Alexandrovitch Miüsov", role: "Mitya’s relation, a landowner with an old lawsuit against the monastery.", also: ["Pyotr Alexandrovitch Miüsov"] },
      } },
      7: { label: "Chapter 7", people: {
        "Father Païssy": "A learned monk at the hermitage.",
        Kalganov: { role: "A young relative of Miüsov.", also: ["Pyotr Fomitch Kalganov"] },
        "Father Librarian": "One of the two monks waiting in the elder’s cell.",
        // A police captain's title and a real conductor, from Fyodor Pavlovitch's pun, and a real princess.
        "Mr. Ispravnik": null, "Mr. Napravnik": null, "Princess Dashkov": null,
      } },
      8: { label: "Chapter 8", people: { Nikita: "The husband of a grieving mother who comes to the elder." } },
      9: { label: "Chapter 9", people: {
        Lise: "Madame Hohlakov’s young daughter.",
        "Doctor Herzenstube": "The doctor who treats Lise.",
      } },
      10: { label: "Chapter 10", people: {
        Rakitin: "A divinity student Alyosha knows well.",
        "Father Iosif": { updates: "Father Librarian", role: "The hermitage’s librarian.", also: ["Father Librarian"] },
      } },
      // A form of address.
      11: { label: "Chapter 11", people: { "Reverend Father": null } },
      12: { label: "Chapter 12", people: {
        Grushenka: "The woman Mitya wants to marry instead of Katerina Ivanovna.",
        "Katerina Ivanovna": { role: "A colonel’s daughter, engaged to Mitya.", also: ["Katya"] },
      } },
      13: { label: "Chapter 13", people: {
        Maximov: "A landowner of Tula. Fyodor Pavlovitch calls him von Sohn.",
        // The murdered man Fyodor Pavlovitch compares Maximov to.
        Sohn: null,
      } },
      14: { label: "Chapter 14", people: {
        "Marfa Ignatyevna": "Grigory’s wife, also a servant in the house.",
        // Isaac the Syrian, whose sayings Grigory reads.
        "Father Isaac": null,
      } },
      15: { label: "Chapter 15", add: [
        ["Lizaveta", "This Lizaveta was a dwarfish creature, “not five foot within a wee bit,” as many of the pious old women said pathetically about her, after her death.", "A homeless young woman the town looked after. She died when Smerdyakov was born.", "Lizaveta Smerdyastchaya"],
        ["Smerdyakov", "Later on, Fyodor Pavlovitch invented a surname for the child, calling him Smerdyakov, after his mother’s nickname.", "Fyodor Pavlovitch’s cook, Lizaveta’s son. Grigory and Marfa brought him up.", "Pavel Fyodorovitch"],
      ] },
      17: { label: "Chapter 17", people: { Trifonov: "A merchant the lieutenant-colonel used to lend government money to." } },
      18: { label: "Chapter 18", people: { Smerdyakov: null } },
      // An insult.
      20: { label: "Chapter 20", people: { Jesuit: null } },
      23: { label: "Chapter 23", people: {
        "Dmitri Fyodorovitch": null,
        "Agafya Ivanovna": "Katerina Ivanovna’s half-sister.",
        Grushenka: { updates: "Grushenka", role: "The woman Mitya wants to marry. Agrafena Alexandrovna is her formal name.", also: ["Agrafena Alexandrovna"], line: "“…Agrafena Alexandrovna, my angel!” she cried suddenly to some one, peeping into the next room, “come in to us…”" },
      } },
      24: { label: "Chapter 24", people: { Katya: null } },
      25: { label: "Chapter 25", people: {
        "Father Ferapont": "A strict old monk who lives apart and opposes the elders.",
        Vassya: "An old woman’s son, away in Siberia with no news for a year.",
        "Father Iona": "A monk of an earlier time, said to have lived to a hundred and five.",
        // A place.
        Obdorsk: null,
      } },
      26: { label: "Chapter 26", people: { "Alexey Fyodorovitch": null } },
      27: { label: "Chapter 27", people: { Smurov: "A left-handed schoolboy." } },
      28: { label: "Chapter 28", mentions: { "Dmitri Fyodorovitch": "Mitya" } },
      29: { label: "Chapter 29", mentions: { "Dmitri Fyodorovitch": "Mitya" } },
      30: { label: "Chapter 30", mentions: { "Dmitri Fyodorovitch": "Mitya" }, people: {
        Ilusha: "Captain Snegiryov’s young son.",
        Varvara: "One of the captain’s two daughters.",
        "Captain Snegiryov": { role: "A poor retired officer. Mitya dragged him out of a tavern by the beard.", also: ["Nikolay Ilyitch Snegiryov"] },
        "Arina Petrovna": "Captain Snegiryov’s wife.",
        // Her slip for Karamazov.
        "Mr. Tchernomazov": null,
      } },
      31: { label: "Chapter 31", mentions: { "Dmitri Fyodorovitch": "Mitya" }, people: { Nina: "The captain’s other daughter, who is disabled." } },
      33: { label: "Chapter 33", mentions: { "Dmitri Fyodorovitch": "Mitya" }, people: { "Marya Kondratyevna": "The neighbor’s daughter, who listens to Smerdyakov’s guitar." } },
      35: { label: "Chapter 35", people: { Richard: "A man in one of the stories Ivan tells." } },
      36: { label: "Chapter 36", people: {
        "Grand Inquisitor": "The old cardinal in Ivan’s poem.",
        Thou: null, "Judge Thyself": null,
      } },
      37: { label: "Chapter 37", people: { "Agrafena Alexandrovna": null } },
      39: {
        label: "Chapter 39",
        people: {
          "Alexey Fyodorovitch Karamazov": null,
          "Father Anfim": "A very old and humble monk, one of the elder’s visitors.",
          Markel: "Zossima’s elder brother.",
          "Father Mihaïl": "The warden of the hermitage.",
          // The baby a peasant mother brought in chapter 8, not Smerdyakov's mother.
          Lizaveta: null,
          // From the Bible stories Zossima remembers.
          Job: null, Joseph: null,
        },
      },
      40: { label: "Chapter 40", add: [
        ["Afanasy", "…I flew into a rage with my orderly Afanasy, and gave him two blows in the face with all my might…", "Zossima’s orderly when he was a young officer."],
        ["Mihail", "But I remember in my prayer to this day, the servant of God, Mihail, who suffered so greatly.", "The visitor who told the young Zossima his secret."],
      ] },
      41: { label: "Chapter 41", mentions: { "Alexey Fyodorovitch": "Alyosha" } },
      42: { label: "Chapter 42", people: {
        "Father Varsonofy": "The elder before Zossima.",
        // An office, with no name given.
        "Father Superintendent": null,
      } },
      44: { label: "Chapter 44", people: {
        Samsonov: { role: "The rich old merchant who is Grushenka’s protector.", also: ["Kuzma Kuzmitch"] },
        "Kuzma Kuzmitch": null,
      } },
      45: { label: "Chapter 45", people: { Porfiry: "A novice who looks after Zossima’s cell." } },
      // A village.
      46: { label: "Chapter 46", people: { "Fyodor Pavlovitch Karamazov": null, Ilyinskoe: null } },
      47: {
        label: "Chapter 47",
        people: {
          "Dmitri Karamazov": null,
          Mitya: { updates: "Mitya", role: "The eldest brother, a former lieutenant.", also: ["Dmitri Fyodorovitch", "Dmitri Karamazov", "Dmitri"], line: "“…I’m Lieutenant Dmitri Karamazov, the son of the old Karamazov whose copse you are buying.”" },
          "Father Pavel": "The priest of Ilyinskoe.",
        },
        add: [["Gorstkin", "…though the man’s name really was Lyagavy, he was never called so, as he would be grievously offended at the name, and that he must be sure to call him Gorstkin…", "The timber dealer Mitya hopes to do business with.", "Lyagavy"]],
      },
      48: { label: "Chapter 48", people: {
        Fenya: "Grushenka’s maid.",
        "Madame Belmesov": "Madame Hohlakov’s cousin.",
      }, mentions: { Varvara: null } },
      50: { label: "Chapter 50", people: {
        "Pyotr Ilyitch": { role: "A young official who lent Mitya money on his pistols.", also: ["Pyotr Ilyitch Perhotin", "Perhotin"] },
        Andrey: "The driver of the cart Mitya hires.",
        // The skull in Hamlet.
        Yorick: null,
      }, mentions: { Varvara: null } },
      51: { label: "Chapter 51", people: { Timofey: "Another driver.", "Mr. Miüsov": null } },
      52: { label: "Chapter 52", people: {
        Pole: "Grushenka’s first love, an officer who left her and has come back.",
        "Trifon Borissovitch": "The innkeeper at Mokroe.",
        "Pan Vrublevsky": "The other Pole at the inn, a very tall man.",
        Podvysotsky: "A gambler in a story the Poles tell.",
        // A village, and the author of Dead Souls.
        Mokroe: null, Gogol: null,
      } },
      53: { label: "Chapter 53", mentions: { Katya: "Katerina Ivanovna" }, people: { "Mihail Makarovitch": "The police captain." } },
      54: { label: "Chapter 54", mentions: { Varvara: null } },
      56: { label: "Chapter 56", people: { "Nikolay Parfenovitch": "The investigating lawyer." } },
      57: { label: "Chapter 57", people: { "Ippolit Kirillovitch": "The prosecutor.", "Pyotr Ilyitch Perhotin": null } },
      58: { label: "Chapter 58", people: { "Mr. Prosecutor": null, "Mr. Perhotin": null, "Mr. Karamazov": null } },
      61: { label: "Chapter 61", people: {
        Mussyalovitch: { updates: "Pole", role: "Grushenka’s first love. The lawyers find he was a veterinary surgeon in Siberia.", also: ["Pan Mussyalovitch"], line: "The little Pole turned out to be a retired official of the twelfth class, who had served in Siberia as a veterinary surgeon. His name was Mussyalovitch." },
      } },
      62: { label: "Chapter 62", people: { "Mavriky Mavrikyevitch": "The inspector of police." } },
      63: {
        label: "Chapter 63",
        people: {
          Kolya: { role: "The schoolboy Ilusha stabbed with a penknife.", also: ["Kolya Krassotkin", "Krassotkin"] },
          "Madame Krassotkin": { role: "Kolya’s mother, a widow.", also: ["Anna Fyodorovna"] },
        },
        add: [["Dardanelov", "Dardanelov was a middle-aged bachelor, who had been passionately in love with Madame Krassotkin for many years past…", "A teacher at Kolya’s school."]],
      },
      64: {
        label: "Chapter 64",
        people: {
          Krassotkin: null,
          Perezvon: "Kolya’s dog.",
          Nastya: "The elder of the two children Kolya is minding.",
          Kostya: "Nastya’s younger brother.",
        },
        add: [["Agafya", "…the Krassotkins’ servant, Agafya, had gone out to the market…", "Madame Krassotkin’s servant."]],
        mentions: { "Agafya Ivanovna": null },
      },
      // A name Kolya makes a peasant puzzle over.
      65: { label: "Chapter 65", people: { Sabaneyev: null } },
      67: {
        label: "Chapter 67",
        people: {
          "Arina Petrovna": { updates: "Arina Petrovna", role: "Captain Snegiryov’s wife.", also: ["Madame Snegiryov"], line: "He suddenly addressed Madame Snegiryov, with inexplicable excitement in his manner." },
          "Madame Snegiryov": null, "Mr. Snegiryov": null,
        },
        add: [["Kartashov", "He was a pretty boy of about eleven, called Kartashov.", "A shy schoolboy among Ilusha’s visitors."]],
      },
      // Writers and an emperor the characters talk about.
      68: { label: "Chapter 68", people: { Pushkin: null, Byelinsky: null, Napoleon: null } },
      // Places, passing words and famous names, here and below.
      70: { label: "Chapter 70", people: { Moscow: null }, mentions: { Pole: "Mussyalovitch" } },
      71: { label: "Chapter 71", mentions: { "Agrafena Alexandrovna": "Grushenka", Katya: "Katerina Ivanovna" } },
      72: { label: "Chapter 72", people: { Jew: null } },
      73: { label: "Chapter 73", people: { Bernard: null } },
      75: { label: "Chapter 75", people: { "Mr. Varvinsky": "A doctor at the hospital." } },
      77: { label: "Chapter 77", mentions: { "Dmitri Fyodorovitch": "Mitya", "Mr. Prosecutor": "Ippolit Kirillovitch" } },
      78: { label: "Chapter 78", people: { Petersburg: null, Jonah: null, "Count Mattei": null } },
      79: { label: "Chapter 79", mentions: { Katya: "Katerina Ivanovna" } },
      80: { label: "Chapter 80", people: { President: "The judge who presides over the court." } },
      81: { label: "Chapter 81", people: {
        Fetyukovitch: "The famous lawyer who defends Mitya.",
        "Madame Svyetlov": null,
        Grushenka: { updates: "Grushenka", role: "Agrafena Alexandrovna Svyetlov, a witness at Mitya’s trial.", also: ["Agrafena Alexandrovna", "Madame Svyetlov", "Grusha"], line: "“…You stated just now that you were very intimately acquainted with Madame Svyetlov.”" },
      } },
      82: { label: "Chapter 82", people: { "Doctor Varvinsky": { updates: "Mr. Varvinsky", role: "The young doctor from the hospital, a witness at the trial." } } },
      84: { label: "Chapter 84", people: { "Mr. Superintendent": null } },
      87: { label: "Chapter 87", mentions: { "Dmitri Fyodorovitch": "Mitya", "Madame Svyetlov": "Grushenka" } },
      91: { label: "Chapter 91", mentions: { "Madame Svyetlov": "Grushenka", "Mr. Prosecutor": "Ippolit Kirillovitch" } },
      93: { label: "Chapter 93", mentions: { Katya: "Katerina Ivanovna" } },
      95: { label: "Chapter 95", people: { Grusha: null }, mentions: { Katya: "Katerina Ivanovna" } },
      96: { label: "Chapter 96", people: { Troy: null } },
    },
  },
  4300: {
    // The same words this page had before it was reviewed: only its names are corrected here.
    description: "Ulysses characters, chapter by chapter. Revisit passages, find names and try a book club question. Read free in Mothli.",
    // Most null cards are a second card for someone already met; the rest are noted.
    stops: {
      1: {
        label: "Episode 1",
        people: {
          "Buck Mulligan": { role: "A medical student who shares the tower with Stephen. His first name is Malachi.", also: ["Mulligan", "Malachi"] },
          Haines: "An Englishman staying in the tower.",
          Grogan: { role: "The old woman in Mulligan’s joke about tea.", also: ["Mother Grogan"] },
          // Only the other voice in that joke.
          "Mrs Cahill": null,
        },
        add: [["Stephen Dedalus", "Stephen Dedalus, displeased and sleepy, leaned his arms on the top of the staircase…", "A young teacher who wants to be a writer. Mulligan calls him Kinch.", "Stephen", "Kinch"]],
      },
      2: {
        label: "Episode 2",
        again: ["Stephen Dedalus"],
        people: {
          "Mr Dedalus": null,
          "Mr Deasy": "The head of the school where Stephen teaches.",
          // Writers, saints, heroes of other books and public figures the characters talk about, here and below.
          Hamlet: null, Shakespeare: null,
          Talbot: "One of Stephen’s pupils.",
          Cochrane: "One of Stephen’s pupils.",
          Armstrong: "One of Stephen’s pupils.",
          Sargent: "A pupil who stays behind for help with his sums.",
          Comyn: "One of Stephen’s pupils.",
          "Mr Field": "An M.P. Mr Deasy has written to about cattle disease.",
          "Mrs MacKernan": "Stephen owes her five weeks’ board.",
          "Mr Henry Blackwood Price": "Mr Deasy’s cousin, named in his letter to the press.",
        },
      },
      3: {
        label: "Episode 3",
        again: ["Stephen Dedalus"],
        people: {
          "Uncle Richie": "Stephen’s uncle. Stephen imagines a visit to his house.",
          Arius: null, "M. Léo Taxil": null, "M. Drumont": null, "M. Millevoye": null, "Monsieur Drumont": null,
          "Mrs Florence MacCabe": "A widow on the strand. Stephen takes her for a midwife.",
          "Cousin Stephen": null,
          // A giant Stephen imagines.
          "Sir Lout": null,
        },
        add: [
          ["Aunt Sara", "Am I going to aunt Sara’s or not?", "Stephen’s aunt, Richie’s wife. Stephen’s father calls her Sally.", "Sara", "Aunt Sally"],
          ["Kevin Egan", "Son of the wild goose, Kevin Egan of Paris.", "An Irish exile Stephen met in Paris."],
          ["Patrice", "Patrice, home on furlough, lapped warm milk with me in the bar MacMahon.", "Kevin Egan’s son, a soldier Stephen knew in Paris."],
        ],
      },
      4: {
        label: "Episode 4",
        people: {
          "Mr Bloom": { role: "Leopold Bloom, who sells newspaper advertising. His wife calls him Poldy.", also: ["Mr Leopold Bloom", "Leopold", "Poldy"], line: "Mr Leopold Bloom ate with relish the inner organs of beasts and fowls." },
          "Mr Leopold Bloom": null, "M. Bloom": null,
          "Mrs Marion": null, "Mrs Marion Bloom": null,
          // A people, and a voice in Bloom's daydream.
          Greeks: null, "Mr Policeman": null,
          Citron: "An old neighbor Bloom remembers.",
          "Mr O’Rourke": "Larry O’Rourke, a publican near Bloom’s house.",
          "Mr Philip Beaufoy": { role: "The author of the prize story Bloom reads.", also: ["Mr Beaufoy"] },
          "Mr Beaufoy": null,
          "Mr Coghlan": "The photographer Milly works for.",
          "Mrs Thornton": "The midwife who came when Milly was born.",
        },
        add: [
          ["Molly", "Two letters and a card lay on the hallfloor. He stooped and gathered them. Mrs Marion Bloom.", "Bloom’s wife, a singer.", "Marion", "Mrs Marion Bloom"],
          ["Milly", "—A letter for me from Milly, he said carefully, and a card to you.", "Bloom’s daughter, just fifteen. She is away learning photography in Mullingar.", "Milly Bloom"],
          ["Blazes Boylan", "—O, Boylan, she said. He’s bringing the programme.", "The man bringing Molly the programme for her concert.", "Boylan"],
          ["Dlugacz", "Deep voice that fellow Dlugacz has.", "The pork butcher who sells Bloom a kidney."],
        ],
      },
      5: {
        label: "Episode 5",
        mentions: { Cochrane: null, "Mrs Marion": "Molly", "Mrs Marion Bloom": "Molly" },
        people: {
          "Mr Bloom": { updates: "Mr Bloom", role: "Leopold Bloom. He gets secret letters as Henry Flower.", also: ["Mr Leopold Bloom", "Leopold", "Poldy", "Henry Flower"], line: "Henry Flower Esq, c/o P. O. Westland Row, City." },
          "M’Coy": "An acquaintance who stops Bloom in the street.",
          "Bantam Lyons": "A betting man who borrows Bloom’s newspaper.",
          "Paddy Dignam": "A friend who has died. His funeral is this morning.",
          "Mrs Bandmann Palmer": "An actress. Bloom sees her name on the hoardings.",
          "Father Bernard Vaughan": "A well-known preacher.",
          "Mrs Ellis": "She kept the school Bloom went to as a small boy.",
          "Lord Iveagh": null,
          "Father Farley": "A priest Bloom once hoped would get Molly into the choir.",
          "Brother Buzz": "A church brother Bloom thinks may come around with the plate.",
          // A passing joke at the chemist's.
          "Doctor Whack": null,
          "Mr Hornblower": "The porter at the college gate.",
          "Captain Culler": "A cricketer Bloom remembers.",
        },
        add: [["Martha", "Goodbye now, naughty darling, I have such a bad headache. today. and write by return to your longing Martha", "A woman who writes secret letters to Bloom."]],
      },
      6: {
        label: "Episode 6",
        again: ["Molly", "Milly", "Blazes Boylan", "Buck Mulligan", "Aunt Sara", "Martha"],
        mentions: { "Mr Dedalus": null, "Uncle Richie": null },
        people: {
          "Richie Goulding": { updates: "Uncle Richie", role: "Stephen’s uncle. He works for a firm of solicitors.", also: ["Uncle Richie", "Richie"], line: "Richie Goulding and the legal bag. Goulding, Collis and Ward he calls the firm." },
          "Martin Cunningham": "One of the mourners in Bloom’s carriage.",
          "Mr Power": "One of the mourners in Bloom’s carriage.",
          "Simon Dedalus": "Stephen’s father, usually called Mr Dedalus.",
          "Ned Lambert": "A friend of Simon Dedalus, at the funeral.",
          Hynes: "A reporter who takes down the mourners’ names.",
          "Mr Kernan": "Tom Kernan, another of the mourners.",
          "Corny Kelleher": "The undertaker’s man at the funeral.",
          "John Henry Menton": "A solicitor. Dignam used to work in his office.",
          "Mrs Fleming": "A woman who does housework for the Blooms.",
          Rudy: "Bloom’s son, who died as a baby.",
          "Mrs Riordan": "An old woman Bloom used to know, now dead.",
          Sally: null,
          "Father Coffey": "The priest who reads the burial service.",
          "Dr Murren": "An old doctor Bloom remembers.",
          // Two statues.
          "Sir Philip Crampton": null, "Father Mathew": null,
        },
        add: [
          ["John O’Connell", "Decent fellow, John O’Connell, real good sort.", "The cemetery’s caretaker."],
          ["M’Intosh", "—M’Intosh, Hynes said scribbling. I don’t know who he is. Is that his name?", "An unknown mourner. Hynes takes the word for his coat as his name."],
        ],
      },
      7: {
        label: "Episode 7",
        again: ["Stephen Dedalus", "Mr Deasy"],
        mentions: { "Mr Dedalus": "Simon Dedalus" },
        people: {
          "Myles Crawford": "The editor in the newspaper office.",
          "Mr Crawford": null,
          // From a joke column, not the waiter of episode 11.
          Pat: null,
          "Professor MacHugh": "A Latin teacher, one of the talkers in the newspaper office.",
          "Mr O’Madden Burke": "A tall man in gray Donegal tweed, one of the talkers in the office.",
          "Mr Nannetti": "The foreman at the newspaper, who is also a city councillor.",
          Gumley: "A night watchman, minding stones for the corporation.",
          Englishman: null, Pyrrhus: null, Flood: null, "Queen Anne": null, "Uncle Toby": null, "Mr Editor": null,
          "Red Murray": "He cuts an advertisement out of the paper for Bloom.",
          "Mr Patrick Dignam": null,
          "Mr Justice Fitzgibbon": "The judge who speaks first in MacHugh’s story.",
        },
        add: [
          ["Lenehan", "Lenehan came out of the inner office with Sport’s tissues.", "A racing man and joker, always about the office."],
          ["J. J. O’Molloy", "—Good day, Myles, J. J. O’Molloy said, letting the pages he held slip limply back on the file.", "A lawyer who has lost most of his practice.", "O’Molloy"],
        ],
      },
      8: {
        label: "Episode 8",
        again: ["Molly", "Milly", "Blazes Boylan"],
        mentions: { Pat: null, "Uncle Richie": "Richie Goulding" },
        people: {
          "Nosey Flynn": "A regular at Davy Byrne’s pub.",
          "Mrs Breen": "An old friend of Molly’s, married to Denis Breen.",
          "Professor Goodwin": "An old pianist who used to accompany Molly.",
          "Davy Byrne": "The publican where Bloom has his lunch.",
          "Mrs Purefoy": "A woman three days in labor at the Holles Street hospital.",
          "Paddy Leonard": "A drinker who comes into Davy Byrne’s.",
          "Lord Howard de Walden": null,
          "Mrs Miriam Dandrade": "She once sold Bloom her old clothes.",
          "Mr Byrne": null,
          "Dr Hy Franks": "A quack doctor whose posters Bloom remembers.",
          // Bloom's slip for Mrs Purefoy.
          "Mrs Beaufoy": null,
          // Part of Russell's name, the priest in a song and the missionary in a limerick.
          "Mr Geo": null, "Father O’Flynn": null, "Mr MacTrigger": null,
          "Mr Flynn": null, "Sir Thomas Deane": null,
        },
        add: [
          ["Denis Breen", "Denis Breen in skimpy frockcoat and blue canvas shoes shuffled out of Harrison’s hugging two heavy tomes to his ribs.", "Mrs Breen’s husband, angry about a postcard someone has sent him."],
          ["Cashel Boyle O’Connor Fitzmaurice Tisdall Farrell", "—His name is Cashel Boyle O’Connor Fitzmaurice Tisdall Farrell, Mr Bloom said smiling.", "A Dublin eccentric who walks outside the lampposts."],
        ],
      },
      9: {
        label: "Episode 9",
        // "Nuncle Richie" here is Richard III.
        mentions: { "Mr Dedalus": "Stephen Dedalus", "Uncle Richie": null },
        people: {
          "John Eglinton": { role: "One of the men at the library who argue with Stephen. His own name is Magee.", also: ["Mr Magee"] },
          "Mr Best": "Another of the men at the library, young and mild.",
          "Mr Mulligan": null, "Mr Magee": null,
          "Mr Russell": { role: "The poet George Russell, who signs himself A. E.", line: "—But this prying into the family life of a great man, Russell began impatiently." },
          // Places, and names from Stephen's talk about Shakespeare.
          Oxford: null, Berlin: null, Edmund: null, Ann: null, Susan: null, Dana: null,
          Wilde: null, "King Lear": null, Penelope: null, Pericles: null, Shelley: null,
        },
        add: [["Mr Lyster", "—Mr Lyster, an attendant said from the door ajar.", "The quaker librarian."]],
      },
      10: {
        label: "Episode 10",
        again: ["Stephen Dedalus", "Blazes Boylan", "Lenehan", "J. J. O’Molloy", "Denis Breen", "Cashel Boyle O’Connor Fitzmaurice Tisdall Farrell"],
        // A tobacconist's shop, and a lord.
        mentions: { Grogan: null, Talbot: null, "Uncle Richie": "Richie Goulding" },
        people: {
          "Father Conmee": { role: "A Jesuit superior. Martin Cunningham has written to him about Dignam’s son.", line: "The superior, the very reverend John Conmee S. J. reset his smooth watch in his interior pocket…" },
          "Father Cowley": "A friend of Simon Dedalus, in trouble over a debt.",
          "Ben Dollard": "A big man with a famous bass voice.",
          "Blazes Boylan": null,
          "Miss Douce": "One of the two barmaids at the Ormond hotel.",
          "Miss Kennedy": "One of the two barmaids at the Ormond hotel.",
          Dilly: { role: "One of Stephen’s sisters. She asks their father for money.", also: ["Dilly Dedalus"] },
          "Father Conroy": "The priest who heard Dignam’s last confession.",
          Parnell: null, Creator: null,
          // From a song.
          Yorkshire: null,
          "John Wyse Nolan": "He goes with Martin Cunningham to see the subsheriff.",
          "Master Dignam": "Paddy Dignam’s son, sent out for porksteaks.",
          "Tom Rochford": "He has invented a machine that shows which music hall turn is on.",
          "John Fanning": "The subsheriff, a tall man known as Long John.",
          "Mr David Sheehy": { role: "An M.P. Father Conmee meets his wife in the street.", also: ["Mr Sheehy"] },
        },
        add: [
          ["Katey", "Katey and Boody Dedalus shoved in the door of the closesteaming kitchen.", "One of Stephen’s sisters."],
          ["Boody", "Boody stamped her foot and threw her satchel on the table.", "One of Stephen’s sisters."],
          ["Maggy", "Maggy poured yellow thick soup from the kettle into a bowl.", "One of Stephen’s sisters."],
          ["Almidano Artifoni", "Almidano Artifoni, holding up a baton of rolled music as a signal, trotted on stout trousers after the Dalkey tram.", "An Italian who wants Stephen to make a living from his voice."],
        ],
      },
      11: {
        label: "Episode 11",
        again: ["Lenehan", "Mr Kernan"],
        mentions: { Cochrane: null, Pat: null, "Mrs Marion": "Molly", "Mrs Marion Bloom": "Molly", "Mr Leopold Bloom": "Mr Bloom", "Mr Dedalus": "Simon Dedalus", "Uncle Richie": "Richie Goulding" },
        people: {
          Douce: null, Lydia: null, "Miss Kenn": null, "Mr Dollard": null, "Mr Lidwell": null,
          "Miss Douce": { updates: "Miss Douce", role: "The bronze-haired barmaid at the Ormond. Her first name is Lydia.", also: ["Lydia"], line: "Miss Douce, engaging, Lydia Douce, bowed to suave solicitor, George Lidwell, gentleman, entering." },
          "Miss Kennedy": { updates: "Miss Kennedy", role: "The golden-haired barmaid at the Ormond. Her first name is Mina.", also: ["Mina"], line: "Mina Kennedy served." },
          "George Lidwell": "A solicitor who calls in at the Ormond bar.",
          // An old friend named once, a singer's part in an opera and a word run together.
          Peake: null, Lionel: null, Mady: null,
          "Miss Martha Clifford": null,
          Martha: { updates: "Martha", role: "The woman Bloom writes to in secret. Her surname is Clifford.", also: ["Miss Martha Clifford"], line: "Miss Martha Clifford c/o P. O. Dolphin’s Barn Lane Dublin." },
        },
        add: [["Pat", "Bald Pat, bothered waiter, waited for drink orders.", "The waiter at the Ormond. He is hard of hearing."]],
      },
      12: {
        label: "Episode 12",
        again: ["Lenehan", "J. J. O’Molloy", "Denis Breen", "Kevin Egan"],
        mentions: { "Mr Flynn": "Nosey Flynn" },
        people: {
          Joe: null, Alf: null, "Jack Power": null,
          Hynes: { updates: "Hynes", role: "Joe Hynes, the reporter. He has come to see the citizen.", also: ["Joe Hynes", "Joe"], line: "…when who should I see dodging along Stony Batter only Joe Hynes." },
          "Mr Power": { updates: "Mr Power", role: "Jack Power, who comes to the pub with Martin Cunningham.", also: ["Jack"], line: "Sure enough the castle car drove up with Martin on it and Jack Power with him…" },
          // Bob Doran's wrong name for Paddy Dignam.
          "Willy Dignam": null,
          "Mrs Dignam": "Paddy Dignam’s widow.",
          "Mrs O’Dowd": "A woman at the hotel where the Blooms used to live.",
          // Members of a made-up Parliament, and names from sayings and lists.
          "Mr Allfours": null, "Mr Cowe Conacre": null, Rory: null, "Tay Pay": null,
          Jacob: null, Spinoza: null, "Father John Murphy": null, "Captain Moonlight": null, "Captain Boycott": null,
          // A street.
          Francis: null,
        },
        add: [
          ["The citizen", "…there, sure enough, was the citizen up in the corner having a great confab with himself…", "The loud nationalist in Barney Kiernan’s pub."],
          ["Garryowen", "…and that bloody mangy mongrel, Garryowen, and he waiting for what the sky would drop in the way of drink.", "The dog beside the citizen."],
          ["Alf Bergan", "Little Alf Bergan popped in round the door and hid behind Barney’s snug, squeezed up with the laughing.", "A joker who comes into the pub laughing at Denis Breen.", "Alf"],
          ["Bob Doran", "And who was sitting up there in the corner that I hadn’t seen snoring drunk blind to the world only Bob Doran.", "He is on a drinking bout. He gets Dignam’s first name wrong."],
        ],
      },
      13: {
        label: "Episode 13",
        again: ["Milly", "Martha", "Garryowen"],
        mentions: { "Mrs Marion": "Molly", "Mr Leopold Bloom": "Mr Bloom", "Uncle Richie": "Richie Goulding" },
        people: {
          "Gerty MacDowell": { role: "A young woman on the beach at Sandymount, lost in thought.", line: "Gerty MacDowell who was seated near her companions, lost in thought, gazing far away into the distance was, in very truth, as fair a specimen of winsome Irish girlhood as one could wish to see." },
          "Cissy Caffrey": "Gerty’s friend. She is minding her twin brothers.",
          "Tommy Caffrey": { role: "One of Cissy’s four-year-old twin brothers.", line: "For Tommy and Jacky Caffrey were twins, scarce four years old and very noisy and spoiled twins sometimes…" },
          "Edy Boardman": "Gerty’s friend. She has brought her baby brother.",
          "Jacky Caffrey": "The other twin.",
          Irishman: null, Peter: null, Patsy: null,
          // Gerty's daydream of herself married to Reggy.
          "Mrs Gertrude Wylie": null,
          "Madame Vera Verity": "She writes the beauty page in a magazine Gerty reads.",
          // A magazine, two figures of speech and a euphemism.
          "Princess Novelette": null, "Dame Fashion": null, "Doctor Fell": null, "Miss White": null,
          "Mr Tunney": "The grocer whose Christmas almanac Gerty keeps.",
          "Father Hughes": "A Jesuit preaching at the church near the beach.",
        },
        add: [
          ["Reggy Wylie", "Strength of character had never been Reggy Wylie’s strong point…", "The boy with the bicycle Gerty has been sweet on.", "Reggy"],
          ["Canon O’Hanlon", "…then Father Conroy handed the thurible to Canon O’Hanlon and he put in the incense and censed the Blessed Sacrament…", "The priest who leads the service at the church near the beach."],
        ],
      },
      14: {
        label: "Episode 14",
        again: ["Stephen Dedalus", "Lenehan"],
        mentions: { "Mr Mulligan": "Buck Mulligan", Pat: null, Talbot: null },
        people: {
          "Mr Malachi Mulligan": null, "Mr Candidate Mulligan": null, Malachi: null,
          "Mr Stephen": null, "Mr Canvasser Bloom": null, "Sir Leopold": null, "Mr Cautious Calmer": null,
          "Master Lenehan": null, "Master Dixon": null, "Mr Vincent": null, "Mr Candidate Lynch": null,
          "Mr Dixon": { role: "A young doctor at the maternity hospital. He has treated Bloom before.", also: ["Dixon"] },
          "Miss Callan": "A nurse at the maternity hospital.",
          // A king in the students' fable, a wardmaid and the owner of a cattle yard.
          "Lord Harry": null, Kitty: null, "Mr Gavin Low": null,
        },
        add: [
          ["Lynch", "…Dixon yclept junior of saint Mary Merciable’s with other his fellows Lynch and Madden, scholars of medicine…", "A medical student, Stephen’s companion tonight.", "Mr Lynch", "Vincent"],
          ["Madden", "…Dixon yclept junior of saint Mary Merciable’s with other his fellows Lynch and Madden, scholars of medicine…", "A medical student who has lost money on a horse."],
          ["Crotthers", "…and one from Alba Longa, one Crotthers…", "A Scottish student."],
          ["Punch Costello", "…and Costello that men clepen Punch Costello all long of a mastery of him erewhile gested…", "The drunkest of the students.", "Costello", "Frank"],
          ["Alec Bannon", "…a friend whom he had just rencountered, a young gentleman, his name Alec Bannon, who had late come to town…", "A friend Mulligan brings to the hospital.", "Bannon"],
        ],
      },
      15: {
        label: "Episode 15",
        again: ["Stephen Dedalus", "Milly", "Lenehan", "Kevin Egan", "Dlugacz", "Brother Buzz", "Mr Hornblower", "John O’Connell", "M’Intosh", "Denis Breen", "Mr Lyster", "Almidano Artifoni", "Bob Doran", "The citizen", "Lynch"],
        mentions: {
          "Mr Dedalus": "Stephen Dedalus", "Mrs Marion": "Molly", "Mrs Beaufoy": null, "Uncle Richie": "Richie Goulding", Talbot: null,
          Douce: "Miss Douce", Lydia: "Miss Douce", Alf: "Alf Bergan", "Jack Power": "Mr Power", Patsy: "Master Dignam", Malachi: "Buck Mulligan",
        },
        people: {
          Molly: null, "Mrs Bloom": null, "Henry Flower": null, "Dr Bloom": null,
          Virag: { role: "Bloom’s grandfather, who comes down the chimney in one of the visions.", also: ["Lipoti Virag"], line: "Lipoti Virag, basilicogrammate, chutes rapidly down through the chimneyflue and struts two steps to the left on gawky pink stilts." },
          Gerald: "A schoolfellow Bloom remembers.",
          "Mrs Joe Gallaher": "A friend of the Blooms, remembered from a day out.",
          "Mrs Cohen": { role: "The owner of the brothel. Her first name is Bella.", also: ["Bella"], line: "The door opens. Bella Cohen, a massive whoremistress, enters." },
          "Lorcan Sherlock": "A councillor who stands in for the lord mayor.",
          "Mrs Mervyn Talboys": { role: "One of the society ladies who accuse Bloom in a vision.", line: "Don’t do so on any account, Mrs Talboys! He should be soundly trounced!" },
          "Arthur Griffith": null, "Robinson Crusoe": null, Yeats: null,
          // An office, a place and a way of talking to God.
          "Lord Mayor": null, Stepaside: null, "Mr President": null,
        },
        add: [
          ["Zoe Higgins", "Zoe Higgins, a young whore in a sapphire slip, closed with three bronze buckles, a slim black velvet fillet round her throat, nods, trips down the steps and accosts him.", "She works in the brothel and brings Bloom inside.", "Zoe"],
          ["Florry Talbot", "With obese stupidity Florry Talbot regards Stephen.", "She works in the brothel.", "Florry"],
          ["Kitty Ricketts", "Kitty Ricketts bends her head. Her boa uncoils, slides, glides over her shoulder, back, arm, chair to the ground.", "She works in the brothel.", "Kitty"],
          ["Private Carr", "Private Carr and Private Compton turn and counterretort, their tunics bloodbright in a lampglow…", "A British soldier. His friend calls him Harry."],
          ["Private Compton", "Private Carr and Private Compton turn and counterretort, their tunics bloodbright in a lampglow…", "Private Carr’s friend, another soldier."],
          ["Major Tweedy", "Major Tweedy and the Citizen exhibit to each other medals, decorations, trophies of war, wounds.", "Molly’s father, an old soldier."],
        ],
      },
      16: {
        label: "Episode 16",
        again: ["Stephen Dedalus", "Blazes Boylan", "Buck Mulligan", "M’Intosh", "Katey", "Boody", "Maggy", "Major Tweedy"],
        mentions: { "Mr Dedalus": "Simon Dedalus", "Mr Patrick Dignam": "Paddy Dignam", "Mrs Bloom": "Molly", Pat: null, Talbot: null },
        people: {
          "Lord John Corley": { role: "An acquaintance of Stephen’s, out of work and with nowhere to sleep.", line: "Lord John Corley some called him and his genealogy came about in this wise." },
          "Skin-the-Goat": { role: "The keeper of the cabman’s shelter, if the rumor is true.", line: "…the keeper of it said to be the once famous Skin-the-Goat Fitzharris, the invincible…" },
          // The town clerk, who only looks like someone in the shelter.
          "Henry Campbell": null,
          Boody: null,
          "Captain Dalton": "A ship’s captain in the sailor’s stories.",
          Danny: "The sailor’s son, who has run off to sea.",
          "Mr Tobias": "A solicitor Bloom thinks of when he warns Stephen about the police.",
          "Mrs Maloney": "She runs a cheap lodging house.",
          "Mr Worthington": "Named in the shelter’s talk about the Galway harbour scheme.",
          "Captain John Lever": "Of the Lever Line, blamed in the talk about Irish shipping.",
          "Mr Johnny Lever": null,
          // Figures of speech, a brand of cocoa and a crank's list of great men.
          Jones: null, "Mrs Grundy": null, "Mr Doyle": null, "Dr Tibble": null, "Mr Goodbody": null,
        },
        add: [["Murphy", "—Murphy’s my name, the sailor continued. D. B. Murphy of Carrigaloe.", "A sailor in the cabman’s shelter, full of stories.", "D. B. Murphy"]],
      },
      17: {
        label: "Episode 17",
        again: ["Stephen Dedalus", "Martha", "M’Intosh", "Aunt Sara", "Major Tweedy"],
        mentions: { "Henry Flower": "Mr Bloom", Malachi: "Buck Mulligan", Patsy: "Master Dignam", "Jack Power": "Mr Power", Talbot: null, "Uncle Richie": "Richie Goulding" },
        people: {
          Mary: null, Sara: null, Marion: null, "Miss Marion Tweedy": null, Millicent: null,
          Molly: { updates: "Molly", role: "Bloom’s wife, a singer. Her maiden name is Tweedy.", also: ["Marion", "Mrs Marion Bloom", "Marion Tweedy"], line: "In 1888 frequently with major Brian Tweedy and his daughter Miss Marion Tweedy, together and separately on the lounge in Matthew Dillon’s house in Roundtown." },
          Milly: { updates: "Milly", role: "Bloom’s daughter. Her full name is Millicent.", also: ["Milly Bloom", "Millicent"], line: "…the moustache cup of imitation Crown Derby presented to him by his only daughter, Millicent (Milly)…" },
          "Queen Victoria": null, "King Brian Boru": null,
          "Brother Michael": "A brother in the infirmary at Stephen’s old school, Clongowes.",
          "Miss Kate Morkan": "Stephen’s godmother.",
          "Miss Julia Morkan": "Kate Morkan’s sister.",
          "Father Butt": "The dean of studies when Stephen was at university.",
          // City officials and a pantomime's costume makers, each named once.
          "Mr Spencer Harty": null, "Mr Ignatius Rice": null, "Miss Whelan": null, "Mrs Michael Gunn": null,
          "Mr Gilmer Johnston": "The clergyman who baptized Bloom.",
        },
        add: [["Rudolph Bloom", "Bloom, only born male transubstantial heir of Rudolf Virag (subsequently Rudolph Bloom) of Szombathely, Vienna, Budapest, Milan, London and Dublin…", "Bloom’s father, who came from Hungary. He changed his name from Virag.", "Rudolf Virag"]],
      },
      18: {
        label: "Episode 18",
        again: ["Mr Bloom", "Milly", "Blazes Boylan", "Stephen Dedalus", "Mrs Breen", "Lenehan", "Mr O’Rourke"],
        mentions: { Marion: "Molly", "Mrs Bloom": "Molly", "Mrs Marion": "Molly", "Mrs Marion Bloom": "Molly", "Jack Power": "Mr Power" },
        people: {
          Milly: null,
          Gardner: { role: "A lieutenant Molly was fond of. He died of fever in the Boer War.", line: "…where Gardner lieut Stanley G 8th Bn 2nd East Lancs Rgt of enteric fever he was a lovely fellow in khaki and just the right height over me…" },
          "Mrs Rubio": "The old servant in Molly’s home in Gibraltar.",
          "Mr Riordan": "Mrs Riordan’s husband. She talked about him a good deal.",
          "Captain Grove": "Someone Mrs Stanhope sends her regards to.",
          "Miss Stack": "She brought Bloom flowers when he hurt his foot.",
          "Mrs Mastiansky": { role: "An old neighbor of the Blooms.", line: "…the way Mrs Mastiansky told me…" },
          "Mrs Stanhope": "A friend of Molly’s father. She wrote to Molly from Paris.",
          // A shop, a weekly story, and Molly's jokes and pet names.
          Helys: null, Bull: null, Doggerina: null, "Master Poldy": null, "Master Francois Somebody": null,
          "Mrs Maybrick": null, "Lord Roberts": null, "Mrs Langtry": null,
        },
        add: [["Mulvey", "…what was his name Jack Joe Harry Mulvey was it yes I think a lieutenant he was rather fair…", "Molly’s first sweetheart, a naval officer in Gibraltar."]],
      },
    },
  },
  37106: {
    // The same words this page had before it was reviewed: only its names are corrected here.
    description: "Little Women characters, chapter by chapter. Revisit passages, find names and try a book club question. Read free in Mothli.",
    // Most null cards are a second card for someone already met; the rest are noted.
    stops: {
      1: {
        label: "Chapter I",
        people: {
          Meg: { role: "The eldest March sister, sixteen. She teaches, and misses having money.", also: ["Margaret"] },
          Amy: "The youngest March sister. She loves drawing and long words.",
          Beth: { role: "The third March sister, thirteen. She is shy and loves music.", also: ["Elizabeth"] },
        },
        add: [
          ["Jo", "“Christmas won’t be Christmas without any presents,” grumbled Jo, lying on the rug.", "The second March sister, fifteen. She loves books and hates being ladylike.", "Josephine"],
          ["Mrs. March", "As they gathered about the table, Mrs. March said, with a particularly happy face, “I’ve got a treat for you after supper.”", "The girls’ mother. They call her Marmee.", "Marmee"],
          ["Hannah", "They talked over the new plan while old Hannah cleared the table…", "The Marches’ servant, more a friend than a servant."],
          ["Aunt March", "…the needles flew as the girls made sheets for Aunt March.", "The girls’ rich old aunt. Jo is paid to keep her company."],
        ],
      },
      2: {
        label: "Chapter II",
        again: ["Jo", "Mrs. March", "Hannah", "Aunt March"],
        people: {
          Hannah: null,
          "Mr. Laurence": "The old gentleman who lives next door.",
          // Parts in the play the girls put on, and the play itself.
          Zara: null, Hagar: null, Hugo: null, "Operatic Tragedy": null,
        },
      },
      3: {
        label: "Chapter III",
        again: ["Jo", "Mrs. March", "Aunt March"],
        people: {
          Laurie: { role: "Mr. Laurence’s grandson, the boy next door.", also: ["Theodore"] },
          Sallie: { role: "One of the Gardiner daughters, a friend of Meg’s.", line: "Meg knew Sallie, and was at her ease very soon…" },
          Margaret: null, "Miss Jo": null, "Miss Josephine": null,
          "Mrs. Gardiner": { role: "Sallie’s mother. She gives the New Year’s Eve dance.", line: "Mrs. Gardiner, a stately old lady, greeted them kindly, and handed them over to the eldest of her six daughters." },
          "Mr. Gardiner": "Sallie’s father. Jo walks in on him by mistake.",
        },
        add: [["Annie Moffat", "“…Sallie’s friend, Annie Moffat, took a fancy to me, and asked me to come and spend a week with her…”", "A friend of Sallie’s who takes a fancy to Meg."]],
      },
      4: {
        label: "Chapter IV",
        again: ["Jo", "Mrs. March", "Aunt March"],
        mentions: { Margaret: "Meg" },
        people: {
          "Mr. Davis": "Amy’s schoolteacher.",
          Susie: null,
          "Mr. Cutter": "The man at the fish shop.",
          "Mrs. King": "Meg teaches her children.",
          "Mr. King": "Mrs. King’s husband.",
          // A book.
          "Uncle Tom": null,
        },
        add: [
          ["Mr. March", "When Mr. March lost his property in trying to help an unfortunate friend, the two oldest girls begged to be allowed to do something toward their own support, at least.", "The girls’ father, away with the army as a chaplain."],
          ["Uncle March", "I suspect that the real attraction was a large library of fine books, which was left to dust and spiders since Uncle March died.", "Aunt March’s late husband. He was kind to Jo."],
          ["Susie Perkins", "“…Susie Perkins came to school to-day with a lovely red carnelian ring; I wanted it dreadfully, and wished I was her with all my might…”", "A girl in Amy’s class.", "Susie"],
          ["Florence", "Now Florence’s mamma hadn’t a particle of taste, and Amy suffered deeply at having to wear a red instead of a blue bonnet…", "The March girls’ cousin. Amy has to wear her old clothes."],
        ],
      },
      5: {
        label: "Chapter V",
        again: ["Jo", "Mrs. March", "Aunt March"],
        mentions: { "Miss Jo": "Jo" },
        people: { "Mr. Brooke": "Laurie’s tutor.", Marmee: null, "Doctor Jo": null },
      },
      6: {
        label: "Chapter VI",
        again: ["Jo", "Mrs. March"],
        people: { "Miss Elizabeth": null },
        add: [["Joanna", "…she went out to do an errand, and give poor Joanna, the invalid doll, her daily exercise.", "Beth’s battered old doll."]],
      },
      7: {
        label: "Chapter VII",
        again: ["Jo"],
        mentions: { Marmee: "Mrs. March" },
        people: {
          "Miss Snow": null,
          // A schoolmaster in Dickens.
          "Dr. Blimber": null,
        },
        add: [["Jenny Snow", "…and Jenny Snow, a satirical young lady, who had basely twitted Amy upon her limeless state, promptly buried the hatchet, and offered to furnish answers to certain appalling sums.", "A girl at school who doesn’t get on with Amy."]],
      },
      8: { label: "Chapter VIII", again: ["Jo", "Aunt March"], mentions: { Marmee: "Mrs. March" } },
      9: {
        label: "Chapter IX",
        again: ["Jo", "Annie Moffat"],
        mentions: { Margaret: "Meg", Marmee: "Mrs. March" },
        people: {
          Meg: { updates: "Meg", role: "The eldest March sister. The Moffats call her Daisy.", also: ["Margaret", "Daisy"], line: "“It’s evident Daisy isn’t out yet,” said Miss Clara to Belle, with a nod." },
          "Mrs. Moffat": "Annie’s mother. Meg stays at her house for a fortnight.",
          Annie: null,
          Belle: "Annie’s sister, who is engaged to be married.",
          "Miss Belle": null,
          Hortense: "Belle’s maid. She helps dress Meg for the party.",
          "Mr. Moffat": "Annie’s father.",
          "Major Lincoln": "A guest who asks who Meg is.",
          "Miss Clara": null,
          Fisher: "A friend of Ned Moffat’s.",
        },
        add: [
          ["Clara", "…Clara, the elder sister, told her she was “the sweetest little thing she ever saw;”…", "Annie’s elder sister."],
          ["Ned Moffat", "“Here comes Ned Moffat; what does he want?” said Laurie, knitting his black brows…", "Annie’s brother.", "Ned"],
        ],
      },
      10: {
        label: "Chapter X",
        people: {
          Meg: { updates: "Meg", role: "The eldest March sister. She is Mr. Pickwick in the girls’ club.", also: ["Margaret", "Pickwick"], line: "Meg, as the eldest, was Samuel Pickwick…" },
          Jo: { updates: "Jo", role: "The second March sister. She is Mr. Snodgrass in the girls’ club.", also: ["Josephine", "Snodgrass"], line: "…Jo, being of a literary turn, Augustus Snodgrass…" },
          Beth: { updates: "Beth", role: "The third March sister. She is Mr. Tupman in the girls’ club.", also: ["Elizabeth", "Tupman"], line: "…Beth, because she was round and rosy, Tracy Tupman…" },
          Amy: { updates: "Amy", role: "The youngest March sister. She is Mr. Winkle in the girls’ club.", also: ["Winkle"], line: "…and Amy, who was always trying to do what she couldn’t, was Nathaniel Winkle." },
          Laurie: { updates: "Laurie", role: "The boy next door. He joins the girls’ club as Sam Weller.", also: ["Theodore Laurence", "Sam Weller"], line: "No one ever regretted the admittance of Sam Weller, for a more devoted, well-behaved, and jovial member no club could have." },
          // The girls' club names, on the cards above, and people, cats and hens in their newspaper.
          "Mr. Snodgrass": null, "Mr. Pickwick": null, "Mr. President": null, "Mr. Winkle": null, "Mr. Weller": null,
          "Count Antonio": null, "Aunt Cockle-top": null, "Lady Viola": null, "Mrs. Snowball Pat Paw": null,
          "Miss Oranthy Bluggage": null, "Mrs. Beth Bouncer": null,
        },
      },
      11: {
        label: "Chapter XI",
        again: ["Jo", "Aunt March", "Joanna"],
        mentions: { Margaret: "Meg", Marmee: "Mrs. March" },
        people: {
          "Miss Crocker": "An acquaintance who invites herself to Jo’s dinner.",
          Joanna: null,
          Pip: "Beth’s canary.",
          "Miss Malaprop": null,
        },
      },
      12: {
        label: "Chapter XII",
        again: ["Jo", "Ned Moffat"],
        mentions: { "Doctor Jo": "Jo", "Miss Jo": "Jo", Margaret: "Meg", Marmee: "Mrs. March" },
        people: {
          Kate: { role: "An English friend of Laurie’s, the eldest of the four Vaughns.", also: ["Kate Vaughn"] },
          Fred: { role: "One of the Vaughn twins, the lively one.", also: ["Fred Vaughn"] },
          Frank: { role: "The other Vaughn twin, who is lame.", also: ["Frank Vaughn"] },
          "Miss Kate": null, "Mr. Ned": null, "Miss Meg": null, "Miss Sallie": null, "Miss Margaret": null,
          "Mrs. Barker": "She packs the picnic lunch at the Laurences’ house.",
          // God, in Mrs. March's note.
          Friend: null,
          // People in the story the picnic party makes up.
          "Count Gustave": null, "Sir What's-his-name": null,
        },
        add: [["Grace", "“…Kate is older than you, Fred and Frank (twins) about my age, and a little girl (Grace), who is nine or ten…”", "The youngest of the Vaughns."]],
      },
      13: {
        label: "Chapter XIII",
        again: ["Jo"],
        mentions: { Margaret: "Meg" },
        people: { Laurie: { updates: "Laurie", role: "The boy next door. Jo calls him Teddy.", also: ["Theodore Laurence", "Teddy"], line: "“You and I shall be twenty-six, Teddy, Beth twenty-four, and Amy twenty-two. What a venerable party!” said Jo." } },
      },
      14: {
        label: "Chapter XIV",
        again: ["Jo", "Mrs. March"],
        mentions: { Margaret: "Meg", "Miss Josephine": "Jo", "Mr. Ned": "Ned Moffat" },
        // A rat in the garret, and a novelist.
        people: { Scrabble: null, "Miss Burney": null },
      },
      15: {
        label: "Chapter XV",
        again: ["Jo", "Aunt March", "Mr. March"],
        mentions: { Margaret: "Meg", Marmee: "Mrs. March" },
        people: { "Madam Mother": null, "Lady Something": null },
      },
      16: {
        label: "Chapter XVI",
        again: ["Jo", "Aunt March", "Mr. March"],
        mentions: { Margaret: "Meg", "Miss Meg": "Meg", Marmee: "Mrs. March" },
        people: {
          Hannah: { updates: "Hannah", role: "The Marches’ servant. She writes to Mrs. March about the girls.", also: ["Hannah Mullet"], line: "“Yours Respectful, Hannah Mullet.”" },
          // Titles in Laurie's mock army report, and a name from The Pilgrim's Progress.
          "Colonel Teddy": null, "General Laurence": null, "Major Lion": null, "Mr. Greatheart": null,
        },
      },
      17: {
        label: "Chapter XVII",
        again: ["Jo", "Mrs. March", "Aunt March"],
        people: {
          Polly: "Aunt March’s parrot.",
          "Dr. Bangs": "The Marches’ doctor.",
          "Mrs. Hummel": "The poor German mother the Marches help.",
          Lottchen: { role: "One of Mrs. Hummel’s children.", also: ["Lotty"] },
        },
        add: [
          ["Heinrich", "“…He said it was dead, and looked at Heinrich and Minna, who have got sore throats…”", "One of Mrs. Hummel’s children."],
          ["Minna", "“…He said it was dead, and looked at Heinrich and Minna, who have got sore throats…”", "One of Mrs. Hummel’s children."],
        ],
      },
      18: {
        label: "Chapter XVIII",
        again: ["Jo", "Mrs. March", "Mr. March", "Minna"],
        mentions: { Margaret: "Meg" },
        people: { Washington: null, Minna: null },
      },
      19: {
        label: "Chapter XIX",
        again: ["Jo", "Aunt March", "Uncle March"],
        mentions: { Margaret: "Meg", Friend: null },
        people: {
          Esther: { role: "Aunt March’s French maid. Her real name is Estelle.", also: ["Estelle"] },
          Frenchwoman: null,
        },
        add: [["Kitty Bryant", "“I wish my favorite playmate Kitty Bryant to have the blue silk apron and my gold-bead ring with a kiss.”", "Amy’s favorite playmate."]],
      },
      20: {
        label: "Chapter XX",
        again: ["Jo", "Mrs. March", "Aunt March"],
        people: { "Mr. Brooke": { updates: "Mr. Brooke", role: "Laurie’s tutor. His first name is John.", also: ["John"], line: "“…I call him ‘John’ now; we fell into the way of doing so at the hospital, and he likes it.”" } },
      },
      21: {
        label: "Chapter XXI",
        again: ["Jo", "Mrs. March"],
        mentions: { Margaret: "Meg", Washington: null },
        people: { "Mrs. John Brooke": null },
      },
      22: {
        label: "Chapter XXII",
        again: ["Jo", "Mrs. March"],
        mentions: { Washington: null },
        // Names in a comic verse for Beth, one of them a cat's.
        people: {
          "Mr. March": { updates: "Mr. March", role: "The girls’ father, home again from the army.", line: "Mr. March became invisible in the embrace of four pairs of loving arms…" },
          "Queen Bess": null, "Madam Purrer": null,
        },
      },
      23: {
        label: "Chapter XXIII",
        again: ["Jo", "Mrs. March", "Mr. March", "Aunt March"],
        mentions: { Annie: "Annie Moffat", Margaret: "Meg", "Mrs. John Brooke": "Meg" },
        people: { John: null, "Sister Jo": null },
      },
      24: {
        label: "Chapter XXIV",
        again: ["Jo", "Mrs. March", "Mr. March", "Aunt March", "Florence", "Kitty Bryant", "Lottchen"],
        mentions: { John: "Mr. Brooke", "Mr. Ned": "Ned Moffat", "Mrs. John Brooke": "Meg" },
        people: {
          "Mrs. Carrol": "Florence’s mother.",
          "Mr. Brooke": { updates: "Mr. Brooke", role: "Meg’s fiancé, once Laurie’s tutor.", also: ["John"], line: "John Brooke did his duty manfully for a year, got wounded, was sent home, and not allowed to return." },
          "Miss Randal": "A young lady Amy teases Laurie about.",
          Parker: "A friend of Laurie’s who admires Amy.",
          Sallie: { updates: "Sallie", role: "Meg’s friend, now married to Ned Moffat.", also: ["Sallie Gardiner", "Sallie Moffat"], line: "Ned Moffat had just married Sallie Gardiner, and Meg couldn’t help contrasting their fine house and carriage, many gifts, and splendid outfit, with her own…" },
          "Mrs. Meg": null,
          // A joke about John, and a widow in Dickens.
          "Mr. Toodles": null, "Mrs. Gummidge": null,
        },
      },
      25: {
        label: "Chapter XXV",
        again: ["Jo", "Mr. March", "Mrs. Carrol"],
        // "Mrs. Moffat" is Sallie from her wedding on.
        mentions: { John: "Mr. Brooke", Marmee: "Mrs. March", "Mr. Ned": "Ned Moffat", "Mrs. Moffat": "Sallie" },
        people: {
          "Uncle Carrol": "Florence’s father.",
          "Mr. Brooke": { updates: "Mr. Brooke", role: "Meg’s husband, once Laurie’s tutor.", also: ["John"], line: "…the only ornaments she wore were the lilies of the valley, which “her John” liked best of all the flowers that grew." },
          Meg: { updates: "Meg", role: "The eldest March sister, now married to John Brooke.", also: ["Margaret", "Mrs. Brooke"], line: "Laurie certainly could not; and, with an answering smile, he gave her his hand, saying heartily, “I promise, Mrs. Brooke!”" },
        },
      },
      26: {
        label: "Chapter XXVI",
        again: ["Jo", "Mr. March"],
        people: {
          Tudor: "An elegant friend of Laurie’s from college.",
          "Miss Amy": null,
          "Miss Eliott": "The one guest who comes to Amy’s lunch.",
          // A byword for what people will say.
          "Mrs. Grundy": null,
        },
      },
      27: {
        label: "Chapter XXVII",
        again: ["Jo"],
        mentions: { Marmee: "Mrs. March" },
        people: {
          "Prof. Sands": "He gives the lecture on the Pyramids.",
          "Dr. Jo": null,
          "Mr. Allen": "The publisher who wants Jo’s novel cut.",
        },
      },
      28: {
        label: "Chapter XXVIII",
        again: ["Jo", "Lottchen"],
        mentions: { John: "Mr. Brooke", Margaret: "Meg", "Mr. Ned": "Ned Moffat", "Mrs. Moffat": "Sallie" },
        people: {
          "Mr. Scott": "A friend John brings home to dinner.",
          // The author of a cookery book, and a man in Dickens.
          "Mrs. Cornelius": null, "Mr. Mantalini": null,
          "Uncle Teddy": null,
        },
        add: [
          ["Daisy", "“…We shall call her Daisy, so as not to have two Megs, and I suppose the mannie will be Jack, unless we find a better name,” said Amy, with aunt-like interest.", "Meg and John’s daughter. Her real name is Margaret, like her mother’s."],
          ["Demi", "“Name him Demijohn, and call him ‘Demi’ for short,” said Laurie.", "Meg and John’s son, Daisy’s twin. His real name is John Laurence.", "John Laurence"],
        ],
      },
      29: {
        label: "Chapter XXIX",
        again: ["Jo", "Aunt March"],
        mentions: { Frenchwoman: null },
        people: {
          "Aunt Carrol": null,
          Mary: null,
          "Mrs. Carrol": { updates: "Mrs. Carrol", role: "Florence’s mother, the girls’ aunt.", also: ["Aunt Carrol", "Mary"], line: "They found Aunt Carrol with the old lady, both absorbed in some very interesting subject…" },
          "Mrs. Chester": "A neighbor who is holding a fair.",
          "Miss Lamb": "One of the young ladies Jo and Amy call on.",
          "Mr. Lamb": "Miss Lamb’s brother.",
          "Mrs. Lamb": "Miss Lamb’s mother. She likes Amy.",
        },
        add: [
          ["May Chester", "“…I can do it, for I have May Chester as a model, and I’ll improve upon her…”", "Mrs. Chester’s daughter. Jo makes fun of her manners."],
          ["Tommy Chamberlain", "“…and just now you bowed and smiled in the politest way to Tommy Chamberlain, whose father keeps a grocery store…”", "A clever, bashful young man Jo likes."],
        ],
      },
      30: {
        label: "Chapter XXX",
        again: ["Jo", "May Chester"],
        mentions: { "Aunt Carrol": "Mrs. Carrol", Marmee: "Mrs. March", "Miss Jo": "Jo" },
        people: {
          Florence: { updates: "Florence", role: "The girls’ cousin, Mrs. Carrol’s daughter. She is usually called Flo.", also: ["Flo"], line: "“…Amy is more docile, will make a good companion for Flo, and receive gratefully any help the trip may give her.”" },
          "Lady Bountiful": null,
        },
      },
      31: {
        label: "Chapter XXXI",
        again: ["Jo", "Florence", "Grace"],
        // Kate Kearney, in a song.
        mentions: { Kate: null, Marmee: "Mrs. March", Mary: "Mrs. Carrol" },
        people: {
          Flo: null,
          Ward: "A friend of Mr. Lennox’s.",
          "Mr. Lennox": "A young man Amy meets on the voyage. He sends her flowers.",
          // The hero of a novel.
          "Capt. Cavendish": null,
        },
      },
      32: {
        label: "Chapter XXXII",
        again: ["Jo"],
        mentions: { Annie: "Annie Moffat", Marmee: "Mrs. March" },
        people: { "Mrs. Kirke": "A friend of Mrs. March’s in New York who needs someone to teach her children." },
      },
      33: {
        label: "Chapter XXXIII",
        again: ["Jo"],
        mentions: { Frenchwoman: null, Friend: null, Marmee: "Mrs. March" },
        people: {
          "Mr. Bhaer": { role: "A German professor who lives at Mrs. Kirke’s and gives lessons.", also: ["Professor Bhaer", "Friedrich", "Fritz"] },
          "Professor Bhaer": null, "Friedrich Bhaer": null,
          Tina: "A little girl who adores Mr. Bhaer. Her mother works in the laundry.",
          "Miss Norton": "A rich, cultivated lady in the house who is kind to Jo.",
          Kitty: "One of Mrs. Kirke’s daughters.",
          Minnie: "One of Mrs. Kirke’s daughters.",
          "Mrs. Malaprop": null,
        },
        add: [
          ["Franz", "“…Franz and Emil are jolly little lads, quite after my own heart…”", "One of Mr. Bhaer’s two orphan nephews."],
          ["Emil", "“…Franz and Emil are jolly little lads, quite after my own heart…”", "One of Mr. Bhaer’s two orphan nephews."],
        ],
      },
      34: {
        label: "Chapter XXXIV",
        again: ["Jo"],
        // Hannah More, a writer.
        mentions: { "Friedrich Bhaer": "Mr. Bhaer", "Professor Bhaer": "Mr. Bhaer", Friend: null, Hannah: null },
        people: {
          "Mr. Dashwood": "The editor of the Weekly Volcano, who buys Jo’s stories.",
          // Writers.
          "Mrs. Northbury": null, "Mrs. Sherwood": null, "Miss Edgeworth": null,
        },
      },
      35: { label: "Chapter XXXV", again: ["Jo", "Mrs. March", "Mr. March"], mentions: { John: "Mr. Brooke" } },
      36: { label: "Chapter XXXVI", again: ["Jo"], mentions: { John: "Mr. Brooke", Marmee: "Mrs. March" } },
      37: {
        label: "Chapter XXXVII",
        again: ["Jo"],
        // A church, a guest at the ball, and a joke about a dancer.
        mentions: { Flo: "Florence", Frenchwoman: null, John: null, "Mr. Pickwick": null },
        // Guests known only by their country, and famous names.
        people: { Hamlet: null, Frenchman: null, Emperor: null, "Baron Rothschild": null },
        add: [["Vladimir", "When little Vladimir finally relinquished her, with assurances that he was “desolated to leave so early,” she was ready to rest…", "The young Polish count who dances with Amy at Nice."]],
      },
      38: {
        label: "Chapter XXXVIII",
        again: ["Jo", "Daisy", "Demi", "Mr. Scott"],
        // Here the Brookes' cook.
        mentions: { John: "Mr. Brooke", Kitty: null, Marmee: "Mrs. March", "Mr. Ned": "Ned Moffat" },
        people: { "Master Demi": null, "Mrs. Scott": "Mr. Scott’s lively young wife." },
      },
      39: {
        label: "Chapter XXXIX",
        again: ["Jo"],
        mentions: { Flo: "Florence", Frenchwoman: null },
        people: { Mentor: null, Baptiste: "He drives the carriage for Amy at Nice." },
      },
      40: { label: "Chapter XL", again: ["Jo"], mentions: { John: "Mr. Brooke" } },
      41: { label: "Chapter XLI", again: ["Jo"], mentions: { Flo: "Florence", Frenchman: null, "Mrs. Grundy": null } },
      42: { label: "Chapter XLII", again: ["Jo"], mentions: { Marmee: "Mrs. March", "Master Demi": "Demi" } },
      43: {
        label: "Chapter XLIII",
        again: ["Jo", "Mrs. March", "Mr. March"],
        mentions: { John: "Mr. Brooke", "Master Demi": "Demi", "Miss Amy": "Amy", "Mrs. Moffat": "Sallie", "Professor Bhaer": "Mr. Bhaer" },
        people: {
          Amy: { updates: "Amy", role: "The youngest March sister, now married to Laurie.", also: ["Mrs. Laurence"], line: "Mr. March proudly escorted “Mrs. Laurence;” Mrs. March as proudly leaned on the arm of “my son;”…" },
          Laurie: { updates: "Laurie", role: "Mr. Laurence’s grandson, now married to Amy.", also: ["Theodore Laurence", "Teddy"], line: "“…I was right, and Laurie has found the beautiful, accomplished girl who will become his home better than clumsy old Jo…”" },
          "Mrs. Laurence": null, "Miss Marsch": null, "Father Laurence": null,
          // Figures of speech.
          David: null, "Aunt Priscilla": null,
        },
      },
      44: {
        label: "Chapter XLIV",
        again: ["Jo"],
        mentions: { "Madam Mother": "Mrs. March", "Mrs. Laurence": "Amy", "Professor Bhaer": "Mr. Bhaer" },
        people: { "Madame Récamier": null },
      },
      45: {
        label: "Chapter XLV",
        again: ["Daisy"],
        // Here a little girl Demi likes.
        mentions: { Mary: null, "Master Demi": "Demi", Washington: null },
        people: {
          Jo: { updates: "Jo", role: "The second March sister, Aunt Dodo to Meg’s twins.", also: ["Josephine", "Aunt Dodo"], line: "Aunt Amy was as yet only a name to them, Aunt Beth soon faded into a pleasantly vague memory, but Aunt Dodo was a living reality, and they made the most of her…" },
          Daisy: null, "Aunt Dodo": null,
        },
      },
      46: {
        label: "Chapter XLVI",
        again: ["Jo", "Franz", "Emil"],
        // Here Mr. Bhaer's sister.
        mentions: { Marmee: "Mrs. March", Minna: null, "Miss Marsch": "Jo", "Professor Bhaer": "Mr. Bhaer" },
      },
      47: {
        label: "Chapter XLVII",
        again: ["Mrs. March", "Mr. March", "Aunt March", "Franz", "Emil", "Demi"],
        mentions: { John: "Mr. Brooke" },
        people: {
          Jo: { updates: "Jo", role: "The second March sister, now married to Mr. Bhaer.", also: ["Josephine", "Aunt Dodo", "Mrs. Bhaer"], line: "“I don’t think I ever ought to call myself ‘Unlucky Jo’ again, when my greatest wish has been so beautifully gratified,” said Mrs. Bhaer…" },
          "Mr. Bhaer": { updates: "Mr. Bhaer", role: "The professor, now married to Jo.", also: ["Professor Bhaer", "Friedrich", "Fritz", "Father Bhaer"], line: "…no mortal boy could hold out long with Father Bhaer shining on him as benevolently as the sun…" },
          "Mrs. Bhaer": null, "Father Bhaer": null,
        },
        add: [
          ["Rob", "…two little lads of her own came to increase her happiness,—Rob, named for grandpa, and Teddy, a happy-go-lucky baby…", "Jo and Mr. Bhaer’s elder son."],
          ["Teddy", "…two little lads of her own came to increase her happiness,—Rob, named for grandpa, and Teddy, a happy-go-lucky baby…", "Jo and Mr. Bhaer’s younger son.", "Ted"],
          ["Amy’s daughter", "…so fair as that on which appeared, in tipsy capitals, the words,—“To dear Grandma, from her little Beth.”", "Amy and Laurie’s only child, named Beth after her aunt.", "Beth"],
          ["Tommy Bangs", "“…Plumfield may burn up any night, for that incorrigible Tommy Bangs will smoke sweet-fern cigars under the bed-clothes…”", "One of the boys at Jo’s school."],
        ],
      },
    },
  },
  1260: {
    // The same words this page had before it was reviewed: only its names are corrected here.
    description: "Jane Eyre characters, chapter by chapter. Revisit passages, find names and try a book club question. Read free in Mothli.",
    // Most null cards are a second card for someone already met; the rest are noted.
    stops: {
      1: {
        label: "Chapter I",
        people: {
          "Mrs. Reed": "The mother of Eliza, John and Georgiana. Jane lives in her house.",
          "Master Reed": null, "Master John": null,
          // What John calls Jane.
          "Madam Mope": null,
        },
        add: [["John Reed", "John Reed was a schoolboy of fourteen years old; four years older than I, for I was but ten…", "Mrs. Reed’s son. He bullies Jane and makes her call him Master Reed.", "Master John"]],
      },
      2: { label: "Chapter II", people: {
        "Jane Eyre": "The narrator, an orphan of ten in her aunt’s house.",
        Eliza: "One of Mrs. Reed’s two daughters.",
        Georgiana: "One of Mrs. Reed’s two daughters.",
        Abbot: "Mrs. Reed’s maid. Bessie calls her Miss Abbot.", "Miss Abbot": null,
        "Miss Jane": null,
        "Mr. Reed": "Mrs. Reed’s late husband. He was Jane’s uncle, her mother’s brother.",
      } },
      3: { label: "Chapter III", people: {
        "Mrs. Reed": { updates: "Mrs. Reed", role: "Jane’s aunt by marriage. The servants call her Missis.", also: ["Aunt Reed", "Missis"], line: "“I don’t know: I asked Aunt Reed once, and she said possibly I might have some poor, low relations called Eyre, but she knew nothing about them.”" },
        "Aunt Reed": null, "Miss Georgiana": null,
      } },
      4: { label: "Chapter IV", people: { "Uncle Reed": null } },
      // From a sermon: not a character.
      7: { label: "Chapter VII", people: { "Lord Himself": null } },
      10: {
        label: "Chapter X",
        people: {
          Bessie: { updates: "Bessie", role: "The nurse from Gateshead, now married to Robert Leaven.", also: ["Mrs. Leaven"], line: "“You’re not grown so very tall, Miss Jane, nor so very stout,” continued Mrs. Leaven." },
          "Mrs. Leaven": null, Missis: null, "Mr. John": null,
          // Eliza, the elder sister.
          "Miss Reed": null,
          "Mr. Eyre": "A visitor who once asked for Jane at Gateshead. Bessie believes he is her father’s brother.",
        },
        add: [["Robert Leaven", "“Yes; nearly five years since to Robert Leaven, the coachman; and I’ve a little girl besides Bobby there, that I’ve christened Jane.”", "The coachman at Gateshead and Bessie’s husband."]],
      },
      11: { label: "Chapter XI", people: {
        Adèle: { role: "Jane’s pupil at Thornfield. Mrs. Fairfax calls her Miss Adela.", also: ["Miss Varens", "Miss Adela"] },
        "Miss Varens": null, "Miss Adela": null, "Mademoiselle Adela": null, "Madame Fairfax": null,
        // Jane's wrong guess at her pupil's name.
        "Miss Fairfax": null,
      } },
      12: { label: "Chapter XII", people: { "Miss Adèle": null } },
      13: { label: "Chapter XIII", people: {
        "Mr. Rochester": { updates: "Mr. Rochester", role: "The master of Thornfield. Edward is his first name.", also: ["Mr. Edward"], line: "Mr. Rowland Rochester was not quite just to Mr. Edward; and perhaps he prejudiced his father against him." },
        "Mr. Edward": null, "Monsieur Edouard Fairfax de Rochester": null,
        "Mr. Rowland Rochester": { role: "Mr. Rochester’s late brother, who owned Thornfield before him.", also: ["Mr. Rowland"] },
      } },
      16: { label: "Chapter XVI", people: {
        "Miss Ingram": { role: "Blanche Ingram, the belle of a Christmas party at Thornfield some years ago.", also: ["Blanche"] },
        "Mrs. Poole": { role: "Grace Poole, who sews at Thornfield. Jane blames her for the laugh and the fire.", also: ["Grace"] },
        // The card quoted a line about his late father.
        "Lord Ingram": { role: "One of the party at Mr. Eshton’s house.", line: "“…I believe there is quite a party assembled there; Lord Ingram, Sir George Lynn, Colonel Dent, and others.”" },
      } },
      17: {
        label: "Chapter XVII",
        people: {
          Blanche: null,
          "Lord Ingram": { updates: "Lord Ingram", role: "Blanche and Mary’s brother. Theodore is his first name.", also: ["Theodore", "Tedo"], line: "“Yaas, to be sure I do,” drawled Lord Ingram; “and the poor old stick used to cry out, ‘Oh you villains childs!’…”" },
          Theodore: null, Tedo: null,
          "Lady Ingram": { role: "The mother of Blanche, Mary and Lord Ingram.", also: ["Baroness Ingram"] },
          "Baroness Ingram": null,
          // Named Mary below: the list of returning names has "Mary Ingram" wherever a later chapter says Mary Rivers.
          "Mary Ingram": null,
          Louisa: { role: "Mrs. Eshton’s second daughter.", also: ["Louisa Eshton"] },
        },
        add: [
          ["Mary", "But the three most distinguished—partly, perhaps, because the tallest figures of the band—were the Dowager Lady Ingram and her daughters, Blanche and Mary.", "Blanche’s quieter sister.", "Mary Ingram"],
          ["Amy Eshton", "Of her daughters, the eldest, Amy, was rather little: naïve, and child-like in face and manner, and piquant in form…", "Mrs. Eshton’s eldest daughter.", "Amy"],
        ],
      },
      18: { label: "Chapter XVIII", people: {
        "Monsieur Rochester": null,
        // Amy and Louisa.
        "Misses Eshton": null,
        // Lady Lynn: the book gives her this title once.
        "Mrs. Lynn": null,
      } },
      21: { label: "Chapter XXI", people: {
        Robert: null, "Madam Reed": null,
        // Mrs. Reed's own family name.
        Gibson: null,
      } },
      22: {
        label: "Chapter XXII",
        // The bride Mr. Rochester jokes about, and a queen he compares her to.
        people: { "Mrs. Rochester": null, "Queen Boadicea": null },
        add: [["Mr. Gibson", "…Georgiana entreated me to stay till she could get off to London, whither she was now at last invited by her uncle, Mr. Gibson, who had come down to direct his sister’s interment and settle the family affairs.", "Mrs. Reed’s brother."]],
      },
      24: { label: "Chapter XXIV", people: {
        // Jane's teasing name for Mr. Rochester.
        "King Ahasuerus": null,
        "John Eyre": { updates: "Mr. Eyre", role: "Jane’s uncle in Madeira. He wrote to Mrs. Reed that he wanted to adopt Jane.", line: "…I remembered what, in the hurry of events, dark and bright, I had wholly forgotten—the letter of my uncle, John Eyre, to Mrs. Reed: his intention to adopt me and make me his legatee." },
      } },
      // The first chapter to name her.
      26: { label: "Chapter XXVI", add: [["Bertha Mason", "Bertha Mason is mad; and she came of a mad family; idiots and maniacs through three generations!", "Mr. Rochester’s wife and Mr. Mason’s sister, hidden at Thornfield.", "Mrs. Rochester"]] },
      // Hope is the feeling, not a person.
      27: { label: "Chapter XXVII", people: { Hope: null, Rowland: null, "Miss Mason": null } },
      29: {
        label: "Chapter XXIX",
        people: {
          "Jane Eyre": { updates: "Jane Eyre", role: "The narrator. She tells the Rivers family that her name is Jane Elliott.", also: ["Jane", "Miss Elliott"], line: "“Don’t make her talk any more now, St. John,” said Diana, as I paused; “she is evidently not yet fit for excitement. Come to the sofa and sit down now, Miss Elliott.”" },
          "Miss Elliott": null,
          // The card quoted a line about his late father.
          "Mr. Rivers": { role: "St. John Rivers, a clergyman. Diana and Mary are his sisters.", also: ["St. John"], line: "Mr. Rivers now closed his book, approached the table, and, as he took a seat, fixed his blue pictorial-looking eyes full on me." },
          Diana: { role: "One of St. John’s two sisters.", also: ["Diana Rivers"] },
          "Rev. Robert Brocklehurst": null,
        },
        add: [["Mary Rivers", "“And his sisters are called Diana and Mary Rivers?”", "One of St. John’s two sisters, more reserved than Diana."]],
      },
      31: { label: "Chapter XXXI", people: {
        "Miss Oliver": { updates: "Miss Oliver", role: "Rosamond, Mr. Oliver’s only daughter. She furnished Jane’s cottage.", also: ["Rosamond"], line: "“Not to-night, Miss Rosamond, not to-night.”" },
        "Miss Rosamond": null,
      } },
      32: { label: "Chapter XXXII", people: { Rosamond: null } },
      33: { label: "Chapter XXXIII", people: { "John Rivers": null, "John Eyre": null } },
      // Mr. Rochester's pet name for Jane, and a language.
      37: { label: "Chapter XXXVII", people: { Janet: null, Hindostanee: null } },
      // From a verse of scripture: not a character.
      38: { label: "Chapter XXXVIII", people: { Lamb: null } },
    },
  },
  599: {
    // The same words this page had before it was reviewed: only its names are corrected here.
    description: "Vanity Fair characters, chapter by chapter. Revisit passages, find names and try a book club question. Read free in Mothli.",
    // Two people on one card, or a card with a line about someone else of the same name.
    stops: {
      1: { label: "Chapter I", people: {
        "Miss Sedley": "A merchant’s daughter, going home after six years at Miss Pinkerton’s school.",
        // The letter and "her elder sister" make them two people from the first page.
        "Miss Pinkerton": { role: "The head of the school on Chiswick Mall. Jemima is her younger sister.", also: [] },
        Jemima: { role: "Miss Pinkerton’s kinder younger sister, who does the work of the house.", also: ["Miss Jemima Pinkerton"] },
        "Miss Briggs": "One of Amelia’s schoolfellows.",
      } },
      8: {
        label: "Chapter VIII", people: { "Miss Crawley": null },
        add: [["Miss Rose Crawley", "\"Miss Crawley, Miss Rose Crawley,\" said Mr. Crawley, \"your laughter strikes me as being exceedingly out of place.\"", "One of Sir Pitt’s two daughters. Becky has come to teach them."]],
      },
      9: {
        label: "Chapter IX",
        add: [["Miss Crawley", "…though the Baronet proposed to borrow this money of her on mortgage, Miss Crawley declined the offer, and preferred the security of the funds.", "Sir Pitt’s rich, unmarried half-sister. Rose, his daughter, is a different Miss Crawley."]],
      },
      // The companion takes over the schoolgirl's card: every later "Miss Briggs" is this one.
      11: { label: "Chapter XI", people: {
        "Miss Briggs": { updates: "Miss Briggs", role: "Miss Crawley’s companion. The Miss Briggs at school with Amelia was someone else.", line: "\"When I come into the country,\" she says (for she has a great deal of humour), \"I leave my toady, Miss Briggs, at home.\"" },
      } },
      19: { label: "Chapter XIX", people: {
        James: { role: "Mrs. Bute Crawley’s son.", line: "When my poor James was in the smallpox, did I allow any hireling to nurse him?" },
      } },
      28: { label: "Chapter XXVIII", people: {
        "Peggy O'Dowd": { role: "Major O’Dowd’s wife, the Mrs. O’Dowd who looks after Amelia.", line: "\"'Deed then they are, and bigger, Peggy,\" the Major said." },
      } },
      35: { label: "Chapter XXXV", people: {
        Mary: { role: "The landlord’s little girl, a favourite of Amelia’s.", line: "\"Go downstairs, little Mary,\" said he presently to the child, \"I want to speak to Mrs. Osborne.\"" },
      } },
      39: { label: "Chapter XXXIX", people: {
        Betsy: { role: "Miss Horrocks, the butler’s daughter, now housekeeper at Queen’s Crawley.", line: "\"Law, Betsy, how could you go for to tell such a wicked story!\" said Hester, the little kitchen-maid late on her promotion…" },
      } },
      47: {
        label: "Chapter XLVII",
        people: {
          "George Gaunt": { role: "Lord Steyne’s younger son, called home from Vienna to marry. Lord Gaunt is his brother.", also: ["Lord George Gaunt"], line: "…the Lord George Gaunt was desired to return from Vienna, where he was engaged in waltzing and diplomacy, and to contract a matrimonial alliance with the Honourable Joan…" },
          "Father Mole": { role: "Lady Steyne’s priest. Lord Steyne likes to set him arguing with the boys’ tutor.", line: "…setting the boys' tutor, the Reverend Mr. Trail (now my Lord Bishop of Ealing) on her ladyship's director, Father Mole, over their wine…" },
        },
        add: [["Lord Gaunt", "My Lord Gaunt married, as every person who frequents the Peerage knows, the Lady Blanche Thistlewood, a daughter of the noble house of Bareacres…", "Lord Steyne’s elder son and heir, married to Lady Blanche. George Gaunt is his brother."]],
      },
      50: { label: "Chapter L", people: {
        "Mr. Brown": { role: "The name on the address Amelia gives when she advertises for pupils.", also: [], line: "Amelia passes the door wistfully many a time, in hopes that Mr. Brown will have some news to give her, but he never beckons her in." },
      } },
      55: { label: "Chapter LV", people: {
        "Mr. Trotter": { role: "Becky’s footman.", line: "\"I shawn't,\" said Trotter the footman; \"turn out yourself.\"" },
      } },
      59: { label: "Chapter LIX", people: {
        Polly: { role: "Mary Clapp, Amelia’s young confidante.", line: "She and her young confidante, Miss Mary, had talked over the matter most fully, the very night of the Major's visit, beyond which time the impetuous Polly could not refrain from talking of the discovery which she had made…" },
      } },
      61: { label: "Chapter LXI", people: {
        Rosa: { role: "The Bullocks’ little daughter, and Georgy’s cousin.", line: "\"Rosa, go and kiss your dear cousin,\" Mrs. Frederick said." },
      } },
    },
  },
  141: {
    // The same words this page had before it was reviewed: only its names are corrected here.
    description: "Mansfield Park characters, chapter by chapter. Revisit passages, find names and try a book club question. Read free in Mothli.",
    stops: {
      // The first page marries off all three sisters, so their married names are no surprise here.
      1: {
        label: "Chapter I",
        people: {
          "Sir Thomas": "The baronet at Mansfield Park. He marries Miss Maria Ward.",
          "Miss Ward": { role: "One of three sisters. She becomes Mrs. Norris.", also: [] },
          "Miss Frances": "The sister who marries a lieutenant of marines. She becomes Mrs. Price, and her family call her Fanny.",
        },
        add: [["Miss Maria Ward", "About thirty years ago Miss Maria Ward, of Huntingdon, with only seven thousand pounds, had the good luck to captivate Sir Thomas Bertram, of Mansfield Park…", "The sister who marries Sir Thomas. She becomes Lady Bertram.", "Miss Maria"]],
      },
      // The extractor's line was about her mother, the Fanny of Chapter I.
      2: { label: "Chapter II", people: {
        Fanny: { role: "Mrs. Price’s eldest daughter, who comes to live at Mansfield Park.", also: ["Fanny Price"], line: "Fanny Price was at this time just ten years old, and though there might not be much in her first appearance to captivate, there was, at least, nothing to disgust her relations." },
      } },
      // Here "Mr. Price" is William, who has a card. Every later one is his father, met in Chapter XXXVIII.
      25: { label: "Chapter XXV", people: { "Mr. Price": null } },
      38: {
        label: "Chapter XXXVIII",
        add: [["Mr. Price", "With an acknowledgment that he had quite forgot her, Mr. Price now received his daughter…", "Fanny’s father, at home in Portsmouth."]],
      },
    },
  },
  834: {
    // The same words this page had before it was reviewed: only its names are corrected here.
    description: "The Memoirs of Sherlock Holmes characters, chapter by chapter. Revisit passages, find names and try a book club question. Read free in Mothli.",
    // Two stories have a father and a son on one card.
    stops: {
      1: { label: "Chapter I", people: { "Dr. Watson": "Holmes’s friend, who tells most of these stories." } },
      5: {
        label: "Chapter V",
        people: {
          "Mr. Trevor": { role: "Victor Trevor’s father, a wealthy landowner at Donnithorpe in Norfolk.", also: [], line: "…a maid came out to say that there was a man at the door who wanted to see Mr. Trevor." },
        },
        add: [["Victor Trevor", "“You never heard me talk of Victor Trevor?” he asked. “He was the only friend I made during the two years I was at college.", "Holmes’s college friend, who invites him to stay at his father’s house."]],
      },
      7: {
        label: "Chapter VII",
        people: {
          "Alec Cunningham": { role: "Old Mr. Cunningham’s son.", also: ["Mr. Alec Cunningham", "Mr. Alec"], line: "“You’ll want it,” said young Alec Cunningham. “Why, I don’t see that we have any clue at all.”" },
        },
        add: [["Mr. Cunningham", "Old Mr. Cunningham was at that window—the second on the left—and he saw the fellow get away just to the left of that bush.", "The leading man of the neighbourhood, by Colonel Hayter’s account. Alec is his son."]],
      },
    },
  },
  12: {
    description: "Follow Alice through the looking-glass with character notes, recaps and discussion questions for all 12 chapters, including Shaking and Waking.",
    stops: {
      1: { label: "Chapter I", people: {
        Alice: "The girl who steps through the drawing-room mirror and tries to help the chess pieces.",
        Lily: "The White Queen’s little daughter, crying on the table.",
      } },
      2: { label: "Chapter II", people: {
        Red: null, "Tiger-lily": "The first flower to answer Alice in the garden.",
        Rose: "A flower with strong opinions about Alice’s appearance.",
      } },
      3: { label: "Chapter III", people: {
        Gnat: "The insect who talks with Alice about the names of Looking-Glass creatures.",
        Fawn: "Alice’s walking companion in the wood where things have no names.",
        Guard: "The man on the train who wants to see Alice’s ticket.",
      } },
      4: { label: "Chapter IV", people: {
        Tweedledum: "One of the two brothers. He wants satisfaction for a broken rattle.",
        Tweedledee: "The brother who recites the poem about the Walrus and the Carpenter.",
        Walrus: "A persuasive host who invites the oysters to take a walk.",
        Carpenter: "The Walrus’s companion on the beach.", Oysters: null,
      } },
      5: { label: "Chapter V", people: { Sheep: "The knitting shopkeeper who hands Alice a pair of needles." } },
      6: { label: "Chapter VI", people: { "Humpty Dumpty": "An egg on a wall who insists he can make words mean exactly what he chooses." } },
      7: { label: "Chapter VII", people: {
        Unicorn: "The Lion’s opponent, who has always thought children were fabulous monsters.",
        Lion: "The Unicorn’s rival for the White King’s crown.", Messenger: null,
        Haigha: "One of the White King’s messengers. Alice notices his extraordinary way of moving.",
        Hatta: "The messenger who has just come out of prison.",
      } },
      8: { label: "Chapter VIII", people: { "White Knight": "An inventor and uncertain horseman who accompanies Alice to the last brook." } },
      9: { label: "Chapter IX", people: { Queens: null, Nobody: null, Frog: "An old Frog who takes Alice’s questions about the door very literally." } },
    },
  },
  1524: {
    description: "Follow Hamlet, Ophelia and the court at Elsinore through all 20 scenes. Choose an act and scene for a cast list, a recap and a question for discussion.",
    stops: {
      1: { label: "Act I, Scene I", people: {
        Barnardo: "A guard arriving for the night watch. He wants Horatio to see what he saw.",
        Francisco: "The sentry Barnardo relieves at midnight.",
        Horatio: "Hamlet’s friend and a scholar. The guards ask him to address the apparition.",
        Marcellus: "An officer on the watch who has brought Horatio along to witness the strange sight.",
      } },
      2: { label: "Act I, Scene II", people: {
        Claudius: "The new king of Denmark. He has married his late brother’s widow.",
        Hamlet: "Son of the late king. He is still in mourning and wants to return to Wittenberg.",
        Gertrude: "Hamlet’s mother, the queen. She asks him to stay at court.",
        Laertes: "Polonius’s son. He asks the king’s permission to return to France.",
        Polonius: "Laertes’s father, who has reluctantly agreed to his son’s departure.",
        Cornelius: "An envoy sent to the king of Norway with Voltemand.",
        Voltemand: "Cornelius’s fellow envoy. Claudius gives them written instructions for Norway.",
      } },
    },
  },
  1661: {
    description: "Revisit all 12 stories in The Adventures of Sherlock Holmes. Pick a finished case for the characters, a short recap and a question about the clues.",
    stops: {
      1: { label: "Chapter I", people: {
        "Sherlock Holmes": "The Baker Street detective. He takes a royal commission to recover a photograph.",
        "Dr. Watson": "The doctor who tells the story. A call on an old friend draws him into the case.",
        "Irene Adler": "A retired opera singer who possesses a photograph the king wants back.",
        "Count Von Kramm": "The name the masked visitor gives when he arrives at Baker Street.",
        "Mr. Godfrey Norton": "A lawyer who visits Irene Adler frequently.",
      } },
      2: { label: "Chapter II", people: {
        "Mr. Wilson": "A pawnbroker with striking red hair. His second job has abruptly disappeared.",
        "Vincent Spaulding": "Wilson’s assistant. He drew his employer’s attention to a newspaper advertisement.",
      } },
      8: { label: "Chapter VIII", people: {
        "Miss Stoner": "Helen, the visitor who comes to Baker Street early in the morning in fear for her life.",
        Julia: "Helen’s twin sister. Her final words have stayed with Helen for two years.",
        "Dr. Roylott": "The sisters’ stepfather. He lives at Stoke Moran.",
      } },
      9: { label: "Chapter IX", people: { Berkshire: null } },
    },
  },
  64317: {
    description: "Look up Nick, Daisy, Tom and Gatsby by chapter. Get a short recap and a book club question for each of the nine chapters, with later events hidden.",
    stops: {
      1: {
        label: "Chapter I",
        recap: "Nick rents a small house in West Egg. Across the bay, dinner with Daisy and Tom keeps getting interrupted by the telephone. Back home, Nick sees his neighbour Gatsby reach out towards a green light.",
        question: "Nick says he reserves judgment. Which of his descriptions at dinner makes you doubt him?",
        people: {
          "Mr. Gatsby": "Nick’s next-door neighbour in West Egg. Nick sees him alone on the lawn after dinner.",
          "Tom Buchanan": "Daisy’s husband. Nick knew him at college, where Tom was a football star.",
          Daisy: "Nick’s second cousin once removed. She lives with Tom and their daughter in East Egg.",
          "Miss Baker": { role: "Daisy’s friend, a competitive golfer. She tells Nick who keeps calling Tom.", also: ["Jordan"] },
          "Mr. Carraway": { role: "Nick tells the story. He has come east to learn the bond business.", also: ["Nick"] },
          "New Haven": null,
        },
      },
      2: {
        label: "Chapter II",
        recap: "Tom takes Nick off the train to meet Myrtle at her husband’s garage. In the city, Myrtle changes her dress and hosts a party. When she repeats Daisy’s name, Tom breaks her nose.",
        question: "What changes about Myrtle between the garage and the apartment, apart from her clothes?",
        people: {
          "Myrtle Wilson": { role: "Mrs. Wilson is George’s wife. She meets Tom in New York and invites her sister to the apartment.", also: ["Myrtle"], line: "“Yes, but listen,” said Myrtle Wilson, nodding her head up and down, “at least you didn’t marry him.”" },
          "Mrs. Wilson": null,
          Catherine: "Myrtle’s sister. She offers Nick her own explanation for why Tom and Myrtle stay married.",
          "Mr. McKee": "A photographer from the flat downstairs who studies Myrtle as a possible subject.",
          "Mrs. McKee": "The photographer’s wife. She admires Myrtle’s dress and wants a picture of her in it.",
          "Doctor Eckleburg": "The huge eyes above the ash heaps belong to an optician’s faded advertisement.",
          "Mrs. Eberhardt": "The woman Myrtle mentions who makes house calls to look after people’s feet.",
        },
        add: [["George Wilson", "George Wilson emerged with two chairs from his office door.", "Myrtle’s husband. He runs the garage among the ash heaps and hopes to buy Tom’s car.", "George", "Wilson"]],
      },
      3: {
        label: "Chapter III",
        recap: "At Gatsby’s party, Nick hears rumour after rumour about his host. He tells a stranger he hasn’t even seen the host. The stranger is Gatsby. Later, Gatsby asks to speak to Jordan alone.",
        question: "Why is the man in the library so astonished that the books are real?",
        people: {
          "Jordan Baker": { updates: "Miss Baker", role: "The Miss Baker Nick met at Daisy’s dinner. She helps him look for their elusive host." },
          Lucille: "A party guest who tells Jordan about the replacement dress Gatsby sent her.",
          "Mr. Vladmir Tostoff": "The composer whose piece the orchestra announces at Gatsby’s party.",
          "Mr. Mumble": "Nick’s joke about three introductions he can’t make out.",
          "Mrs. Claud Roosevelt": "The woman Owl Eyes says brought him to the party.",
          "Mrs. Sigourney Howard": "Jordan’s aunt. Jordan tells Nick to look for her aunt’s name in the phone book.",
        },
        add: [["Owl Eyes", "“Don’t ask me,” said Owl Eyes, washing his hands of the whole matter.", "Nick’s nickname for the bespectacled man marvelling at the books in Gatsby’s library."]],
      },
      4: {
        label: "Chapter IV",
        recap: "On the drive to lunch, Gatsby gives Nick an account of his past, complete with a medal and a photograph. Jordan fills in a missing piece. Gatsby once knew Daisy in Louisville and wants Nick to invite her to tea.",
        question: "Which detail in Gatsby’s story convinces Nick? Did it convince you?",
        people: {
          "Mr. Wolfshiem": { role: "Gatsby’s lunch companion. Gatsby credits him with fixing the 1919 World Series.", also: ["Meyer"] },
          Montenegro: null,
          Katspaugh: "A man in the middle of a story Mr. Wolfshiem is telling as Nick meets him.",
          "Doctor Webster Civet": "One of the East Egg names Nick remembers from his summer list of Gatsby’s guests.",
          "Mr. Chrystie": "Nick mentions him while trying to remember who accompanied Mrs. Chrystie to the parties.",
          "Mrs. Ulysses Swett": "Nick remembers her car running over a guest’s hand in the drive.",
          "Mr. Albrucksburger": "A party guest Nick lists with Miss Haag, his fiancée.",
          "Miss Haag": "Mr. Albrucksburger’s fiancée, in Nick’s roll call of summer visitors.",
          "Miss Claudia Hip": "A guest who came with a man rumoured to be her chauffeur.",
          "Mr. Buchanan": { updates: "Tom Buchanan", role: "Tom, Daisy’s husband. Nick runs into him at lunch and tries to introduce Gatsby." },
          Rosy: "Rosy Rosenthal, whose last night Mr. Wolfshiem recalls over lunch.",
        },
      },
      5: {
        label: "Chapter V",
        recap: "Gatsby nearly abandons the tea party before Daisy arrives. After an awkward start at Nick’s cottage, the three cross the lawn to Gatsby’s mansion. A pile of beautiful shirts brings Daisy to tears.",
        question: "How does the green light look different to Nick now that Daisy is standing beside Gatsby?",
        people: {
          "Mr. Klipspringer": "A guest so often at the mansion that Nick calls him the boarder. Gatsby asks him to play piano.",
          "Mr. Dan Cody": "The man in the photograph over Gatsby’s desk. Gatsby says he was his best friend years ago.",
        },
      },
      6: {
        label: "Chapter VI",
        recap: "Nick goes back to the day James Gatz met Dan Cody. In the present, Tom and Daisy come to a party. Gatsby wants Daisy to erase the intervening years, and Nick questions whether the past can be repeated.",
        question: "What does Gatsby think a perfect evening would have looked like for Daisy?",
        people: {
          "James Gatz": { updates: "Mr. Gatsby", role: "Gatsby’s birth name. He chose Jay Gatsby when he rowed out to Dan Cody’s yacht." },
          "Miss Baedeker": "A guest who has had too much to drink at the party Tom and Daisy attend.",
          "Mr. Sloane": "One of the riders who stop at Gatsby’s house with Tom.",
          "Mrs. Buchanan": { updates: "Daisy", role: "Daisy, introduced to Gatsby’s guests alongside Tom, whom Gatsby calls the polo player." },
        },
      },
      7: {
        label: "Chapter VII",
        recap: "At the Plaza, Gatsby presses Daisy to tell Tom she never loved him. On the drive home, Gatsby’s car strikes and kills Myrtle. Gatsby tells Nick that Daisy was driving and that he will take the blame.",
        question: "What can Nick actually see through the kitchen window, and what does he infer?",
        people: { Michaelis: "The café owner near Wilson’s garage. He witnesses the accident and stays to help.", "Mr. Nobody": null },
      },
      8: {
        label: "Chapter VIII",
        recap: "Gatsby tells Nick how he first fell in love with Daisy. He spends the day waiting for a call. Nick returns to find Gatsby dead in the pool and George Wilson’s body nearby.",
        question: "Why does Nick choose this morning to pay Gatsby the only compliment he remembers giving him?",
        people: { "Camp Taylor": null },
      },
      9: {
        label: "Chapter IX",
        recap: "Nick tries to bring Gatsby’s friends together for the funeral. Gatsby’s father comes with a photograph and a boyhood schedule. Almost none of the party guests come. Nick decides to go home to the Midwest.",
        question: "What does the schedule in the old book tell you that the mansion never could?",
        people: {
          "Mr. Gatz": { role: "Gatsby’s father. He shows Nick the plans his son made for himself as a boy.", also: ["Henry"] },
          "General Resolves": null, "Miss This-or-That": null,
        },
      },
    },
  },
  1342: {
    description: "Lost track of the Bennets? Pick your chapter in Pride and Prejudice to check names and relationships. Try all 61 chapter recaps or read the novel free.",
    stops: {
      1: {
        label: "Chapter I",
        recap: "Netherfield Park has a new tenant. Mrs. Bennet knows his income, his marital status and exactly what her husband should do next. Mr. Bennet would much rather tease her.",
        question: "Which parent tells us more about the daughters, and which tells us more about themselves?",
        people: {
          "Mr. Bingley": "The wealthy bachelor renting Netherfield. Mrs. Bennet already has a wedding in mind.",
          "Mr. Bennet": "Father of five daughters. His wife wants him to call on their new neighbour.",
          Lizzy: "The daughter Mr. Bennet singles out for her quick mind.",
          "Sir William": "He and Lady Lucas are planning a visit to the new tenant.",
          "Lady Lucas": "A neighbour whose plans make Mrs. Bennet all the more eager to send her husband over.",
          "Mrs. Long": "The neighbour who brings Mrs. Bennet the news about Netherfield.",
          "Mr. Morris": "The man with whom Bingley makes the arrangement to take Netherfield.",
        },
      },
      2: {
        label: "Chapter II",
        recap: "Mr. Bennet has quietly made the visit his family wanted. He lets everyone argue about how to meet Bingley before he gives away his secret.",
        question: "Who gets the most enjoyment out of the surprise?",
        people: {
          "Mrs. Bennet": "Mother of five girls. She wants an introduction so her daughters can meet Bingley.",
          Lydia: "The youngest Bennet daughter. She takes particular pride in being the tallest.",
          Kitty: "The daughter whose cough is getting on her mother’s nerves.",
        },
      },
      3: {
        label: "Chapter III",
        recap: "At the assembly, Bingley dances twice with Jane. His friend Darcy refuses Bingley’s suggestion that he dance with Elizabeth. She overhears his verdict and turns it into a story for her friends.",
        question: "Which details of the evening does Mrs. Bennet choose to tell her husband first?",
        people: {
          Elizabeth: { updates: "Lizzy", role: "The Bennet daughter who overhears Darcy dismiss her at the assembly. Her family calls her Lizzy.", also: ["Elizabeth Bennet"] },
          "Mr. Darcy": "Bingley’s wealthy friend. His refusal to dance with Elizabeth makes him unpopular with her mother.",
          "Miss Bingley": "Bingley’s unmarried sister. Darcy dances with her at the assembly.",
          "Miss Bennet": { role: "Bingley dances twice with Jane, the eldest Bennet daughter.", also: ["Jane"] },
          "Miss Lucas": "Bingley’s first partner at the assembly.",
          "Mrs. Hurst": "Bingley’s married sister. She comes to the assembly with her husband.",
          "Mr. Hurst": "Bingley’s brother-in-law, one of the five people in the Netherfield party.",
          "Miss King": "One of the partners on Mrs. Bennet’s very precise list of Bingley’s dances.",
        },
      },
      5: {
        label: "Chapter V",
        recap: "The Lucas and Bennet families compare notes on the ball. Charlotte finds some excuse for Darcy’s pride. Elizabeth says she could forgive it if he hadn’t hurt hers.",
        question: "How does Mary distinguish pride from vanity?",
        people: {
          Jane: null,
          "Mr. Robinson": "The man who asked Bingley which of the local young women he found prettiest.",
          Charlotte: { updates: "Miss Lucas", role: "Elizabeth’s close friend and the eldest Lucas daughter. She takes a kinder view of Darcy.", also: ["Charlotte Lucas"] },
          Mary: "The Bennet sister who turns a conversation about the ball into a definition of pride.",
        },
      },
      6: { label: "Chapter VI", people: {
        "Colonel Forster": "The man Elizabeth is talking to when she notices Darcy listening.",
        "Miss Eliza": null,
        "Miss Elizabeth Bennet": { updates: "Elizabeth", role: "Lizzy, also called Miss Eliza. Darcy has begun to notice her eyes." },
      } },
      7: { label: "Chapter VII", people: {
        "Mrs. Philips": "Mrs. Bennet’s sister in Meryton. Her nieces visit regularly for news.",
        "Captain Carter": "An officer Lydia admires and hopes to see before he goes to London.",
        "Miss Watson": "Lydia passes along gossip about how often the officers visit her.",
        Catherine: { updates: "Kitty", role: "Kitty, one of the two younger Bennet sisters who love hearing about the officers." },
        "Mr. Philips": "The Bennet girls’ uncle, an attorney in Meryton.",
        "Mr. Jones": "The apothecary called to see Jane at Netherfield.",
      } },
      13: { label: "Chapter XIII", people: {
        "Mr. Collins": "Mr. Bennet’s cousin, the clergyman in line to inherit Longbourn.",
        "Lady Catherine": "Mr. Collins’s patron. She has given him the living at Hunsford.",
      } },
      15: { label: "Chapter XV", people: { "Mr. Wickham": "A newcomer to the militia whom Mr. Denny introduces in Meryton." } },
      36: { label: "Chapter XXXVI", people: { "Mr. Darc": null } },
      53: { label: "Chapter LIII", people: { "Mrs. Gardine": null } },
    },
  },
  345: {
    description: "Whose diary are you reading? Follow Dracula’s journals and letters by chapter, with a cast guide, 27 recaps and questions for your book club.",
    stops: {
      1: {
        label: "Chapter I",
        recap: "Jonathan records train times, meals and reminders for Mina on his way to Castle Dracula. The closer he gets, the more alarmed people seem by his destination. A second carriage meets him at the pass.",
        question: "When does the diary first start to sound less like a travel journal?",
        people: {
          Slovaks: null, "Herr Englishman": null,
          "Count Dracula": "Jonathan’s host. He sends a letter with instructions for the last leg of the journey.",
        },
        add: [
          ["Jonathan Harker", "“Yes,” I said, “Jonathan Harker.”", "The traveller keeping this journal. He’s on his way to meet the Count.", "Jonathan", "Herr Englishman"],
          ["Mina", "get recipe for Mina.", "The person Jonathan thinks of when he tastes a dish he wants to bring home."],
        ],
      },
      2: {
        label: "Chapter II",
        recap: "The Count and Jonathan go over the purchase of Carfax, an English estate. An incident with a shaving mirror unsettles Jonathan. When he tries the castle doors, he finds no way out.",
        question: "What makes Jonathan suspect that the Count is doing the servants’ work himself?",
        people: { "Jonathan Harker": null, "Peter Hawkins": "Jonathan’s employer in England. Ill health kept him from making the trip himself." },
      },
      3: {
        label: "Chapter III",
        recap: "Jonathan watches the Count climb down the castle wall. Ignoring a warning about where to sleep, he explores another wing and encounters three women in the moonlight.",
        question: "Which details make Jonathan question whether he was awake?",
        people: { Hamlet: null, "Herr Leutner": "A correspondent in Varna. Jonathan sees the name on one of the Count’s letters." },
      },
      4: {
        label: "Chapter IV",
        recap: "The Count dictates three letters for Jonathan to date in advance. Jonathan tries to send word out on his own and finds the Count lying in a box in the ruined chapel. He resolves to risk the castle wall.",
        question: "Why might a letter in Jonathan’s own handwriting mislead the person who receives it?",
        people: { Transylvania: null, Szgany: null },
      },
      5: {
        label: "Chapter V",
        recap: "The story moves from Jonathan’s journal to letters between Mina and Lucy. Lucy receives three proposals in one day. Dr. Seward turns back to his work, and Quincey invites his friends to meet.",
        question: "What do the men’s messages to one another add to Lucy’s version of the day?",
        people: {
          "Dr. Seward": "The doctor in charge of an asylum. He records his observations on a phonograph.",
          Arthur: { role: "Lucy’s choice among her three suitors. Quincey calls him Art.", also: ["Arthur Holmwood", "Art"] },
          "Mr. Holmwood": null,
          Mina: { updates: "Mina", role: "Jonathan’s fiancée. She practises shorthand and exchanges letters with Lucy.", also: ["Mina Murray"] },
          "Mr. Morris": { role: "Lucy’s American suitor and an old friend of Arthur’s.", also: ["Quincey", "Morris"] },
          "Miss Lucy": { role: "Mina’s friend. She writes about the three marriage proposals she receives in a single day.", also: ["Lucy Westenra"] },
          "M. Renfield": { role: "A patient Dr. Seward chooses to study closely after a difficult day." },
        },
      },
      6: { label: "Chapter VI", people: {
        Lucy: null, "Sir Oracle": null,
        "Lord Godalming": "Arthur Holmwood’s father. His illness has delayed Arthur’s trip to Whitby.",
        Geordie: "A name Mr. Swales uses to make his point about unreliable inscriptions on graves.",
        "Mr. Swales": "The old sailor Mina meets among the gravestones overlooking Whitby harbour.",
        "Mrs. Westenra": "Lucy’s mother, who is worried about her daughter’s sleepwalking.",
      } },
      7: { label: "Chapter VII", people: { "M. Caffyn": "The surgeon called to examine the body aboard the ship at Whitby." } },
      8: { label: "Chapter VIII", people: { Sirs: null, "Sister Agatha": "The nursing sister who writes to Mina from Budapest with news of Jonathan." } },
      9: { label: "Chapter IX", people: {
        Amsterdam: null, Art: null, "Van Helsing": "Seward’s former teacher in Amsterdam. Seward asks him to examine Lucy.",
      } },
      10: { label: "Chapter X", people: { "Dame Nature": null } },
      13: { label: "Chapter XIII", people: { "King Laugh": null } },
      17: { label: "Chapter XVII", people: { "Un-Dead": null } },
      22: { label: "Chapter XXII", people: { Death: null } },
      25: { label: "Chapter XXV", people: { "Judge Moneybag": null, "M. Vice Consul": null } },
      26: { label: "Chapter XXVI", people: { Deil: null } },
    },
  },
  25344: {
    description: "Meet Hester Prynne and the crowd around the scaffold in The Scarlet Letter. Check names, 24 chapter recaps and discussion questions as you read.",
    stops: {
      2: {
        label: "Chapter II",
        recap: "Hester walks from the prison to the scaffold carrying her infant. The crowd is almost as shocked by the care she has taken with the embroidered A as by the offence it marks.",
        question: "What can the crowd tell us about the letter, and what can only Hester tell us?",
        people: {
          "Hester Prynne": "The young mother made to stand before the town with a scarlet letter sewn to her dress.",
          "Mistress Hibbins": "A widow mentioned as someone the crowd might have expected to see punished.",
        },
      },
      3: {
        label: "Chapter III",
        recap: "Hester recognises a stranger at the edge of the crowd. He signals for silence. Above her, the ministers urge her to name the child’s father, but she refuses.",
        question: "How many different things is Hester being asked to keep secret or reveal?",
        people: {
          "Mr. Dimmesdale": { role: "Hester’s young minister. The elders press him to question her in public." },
          "Master Dimmesdale": null, "Brother Dimmesdale": null,
          "Governor Bellingham": "The governor watching the punishment from the balcony above the scaffold.",
          "Mr. Wilson": "The senior minister who asks Dimmesdale to appeal to Hester.",
          "Master Prynne": "Hester’s absent husband, described to the stranger by a man in the crowd.",
        },
      },
      4: {
        label: "Chapter IV",
        recap: "The physician who enters Hester’s cell is the man she recognised in the crowd. He asks her to keep his identity secret. She agrees, but still refuses to name the father.",
        question: "How does the balance of power change when Hester and the physician are alone?",
        people: {
          "Roger Chillingworth": "The name Hester’s husband uses when he enters the jail as a physician.",
          "Master Brackett": "The jailer who brings in a physician when he cannot calm Hester.",
        },
      },
      6: { label: "Chapter VI", people: { Pearl: "Hester’s daughter. Her mother chose the name for something precious bought at great cost." } },
      8: { label: "Chapter VIII", people: { "Reverend Arthur Dimmesdale": { updates: "Mr. Dimmesdale", role: "The minister who spoke to Hester on the scaffold. She appeals to him on Pearl’s behalf." } } },
      24: { label: "Chapter XXIV", people: { "Mr. Surveyor Pue": null } },
    },
  },
  84: {
    description: "Follow the letters and changing narrators in Frankenstein. Find out who’s speaking, revisit the opening and check characters up to your chapter.",
    stops: {
      1: {
        label: "Letter 1",
        recap: "Walton writes home from St Petersburg. He has spent years preparing for a voyage towards the North Pole and imagines what he might discover there.",
        question: "What does Walton hope his sister will understand about his ambition?",
        people: {
          Margaret: { role: "Walton’s sister in England. The letters are addressed to her as Mrs. Saville.", also: ["Mrs. Saville"] },
          "Mrs. Saville": null, "Uncle Thomas": "His collection of voyage books fed Walton’s childhood dreams of exploration.",
        },
        add: [["R. Walton", "Your affectionate brother, R. Walton", "Margaret’s brother and the writer of these letters. He is preparing for a polar voyage.", "Walton"]],
      },
      4: {
        label: "Letter 4",
        recap: "The crew see a huge figure driving a sledge over the ice. The next day they rescue a different traveller. Walton promises to record the stranger’s story as nearly as possible in his own words.",
        question: "Why might the rescued traveller be the friend Walton has been hoping to find?",
        people: { "Captain Walton": { updates: "R. Walton", role: "The letter writer, now listening to the rescued stranger aboard his ship." } },
      },
      6: { label: "Chapter 2", people: { Victor: "The young narrator of the Geneva story. He wants to discover the hidden laws of nature." } },
      7: { label: "Chapter 3", people: {
        Elizabeth: "Victor’s childhood companion, Elizabeth Lavenza. She falls ill with scarlet fever.",
        "M. Waldman": "The chemistry professor whose lecture fires Victor’s imagination.",
        "M. Krempe": "The professor at Ingolstadt who dismisses Victor’s earlier reading.",
      } },
      9: { label: "Chapter 5", people: {
        "Henry Clerval": "Victor’s friend from Geneva. He arrives at Ingolstadt just when Victor needs looking after.",
        Frankenstein: { updates: "Victor", role: "Victor’s surname. You hear it when his friend greets him outside the inn." },
      } },
    },
  },
  2542: {
    description: "Meet Nora, Torvald, Mrs Linde and the visitors to the Helmer home in A Doll’s House. Includes recaps and discussion questions for all three acts.",
    stops: {
      1: {
        label: "Act I",
        recap: "Nora tells an old friend how she secretly paid for the journey that saved Torvald’s health. A visitor from the bank knows more about the loan than Nora expected. His job now matters very much to her.",
        question: "What does the way Nora handles the macaroons tell us about the way this marriage works?",
        people: {
          Nora: "Torvald’s wife. She has been quietly paying off the cost of their trip to Italy.",
          Helmer: { role: "Nora’s husband, the new bank manager. He has very firm opinions about borrowing.", also: ["Torvald", "Torvald Helmer"] },
          Maid: "She takes the Christmas tree from Nora and announces visitors at the door.",
          "Mrs Linde": { role: "Nora’s widowed friend from school. She has come to town looking for work.", also: ["Christine"] },
          Krogstad: "A bank employee who arranged Nora’s loan. He wants her to help him keep his post.",
          Rank: { role: "A physician and close friend who calls at the Helmers’ home every day.", also: ["Doctor Rank"] },
          Nurse: "She looks after the Helmer children and brings them home from their walk.",
        },
      },
    },
  },
  3825: {
    description: "Follow Eliza Doolittle, Higgins and Pickering in Pygmalion. Read recaps and book club questions for all five acts.",
    stops: {
      1: {
        label: "Act I",
        recap: "A crowd shelters from the rain in Covent Garden. A flower seller thinks a stranger taking notes might get her into trouble. He turns out to be recording the way she speaks.",
        question: "Why does the crowd care so much about what goes into the notebook?",
        people: {
          Freddy: "The young man sent out to find a cab. He knocks over the flower seller’s basket.",
          Pickering: { role: "The gentleman interested in Indian dialects. He has travelled to England to meet Higgins.", also: ["Colonel Pickering"] },
          Higgins: { role: "The note taker. He can place a Londoner’s accent within a few streets.", also: ["Henry Higgins"] },
        },
      },
      2: {
        label: "Act II",
        recap: "The flower seller comes to Higgins offering to pay for lessons so she can work in a shop. Pickering offers to cover the cost if Higgins can make good on his boast.",
        question: "How does the future Liza asks for differ from the one the two men imagine?",
        people: {
          Liza: { role: "The flower seller from Covent Garden. She wants speech lessons to qualify for a better job.", also: ["Liza Doolittle", "Eliza"] },
          "Mrs. Pearce": "Higgins’s housekeeper. She asks what will happen to Liza after the lessons.",
          Doolittle: { role: "Liza’s father, a dustman who turns up at Higgins’s house.", also: ["Alfred Doolittle"] },
        },
      },
      3: { label: "Act III", people: { "Mrs. Higgins": "Henry’s mother. He chooses her afternoon at home for a test of Liza’s conversation." } },
    },
  },
  43: {
    description: "Follow Utterson’s investigation in Dr Jekyll and Mr Hyde. Find characters, short recaps and book club questions for all ten chapters.",
    stops: {
      1: {
        label: "Chapter 1",
        recap: "On their Sunday walk, Enfield shows Utterson a door. He once saw a man trample a child, then use that door to fetch a cheque bearing somebody else’s respectable name.",
        question: "Which questions do the two men agree to stop asking?",
        people: {
          "Mr. Utterson": "The lawyer who takes a quiet walk with his relative Enfield every Sunday.",
          "Mr. Enfield": "Utterson’s walking companion. A door reminds him of a disturbing incident he witnessed.",
        },
        add: [["Hyde", "It was a man of the name of Hyde.", "The man in Enfield’s story. Enfield struggles to describe what unsettles him about Hyde."]],
      },
      2: {
        label: "Chapter 2",
        recap: "Jekyll’s will gives Hyde an extraordinary claim on his property. Utterson tries to learn more from Dr. Lanyon, then keeps watch at the door until he can speak to Hyde himself.",
        question: "How much of what Utterson suspects comes from the document itself?",
        people: {
          "Henry Jekyll": { role: "Utterson’s old friend and client. His unusual will worries the lawyer.", also: ["Dr. Jekyll", "Jekyll", "Harry"] },
          Poole: "Jekyll’s butler. He explains the orders the household has been given about Hyde.",
          "Mr. Hyde": { updates: "Hyde", role: "The man Enfield described. Utterson recognises his name from Jekyll’s will." },
          "Dr. Lanyon": "An old friend of both men who has fallen out with Jekyll over science.",
          Harry: null, "Mr. Seek": null, "Dr. Fell": null, "Master Hyde": null,
        },
      },
      4: { label: "Chapter 4", people: { "Sir Danvers Carew": "The elderly gentleman carrying a letter addressed to Utterson.", "Inspector Newcomen": "The Scotland Yard inspector who accompanies Utterson to Soho." } },
      5: { label: "Chapter 5", people: { "Mr. Guest": "Utterson’s head clerk, whose particular interest is handwriting." } },
    },
  },
  69087: {
    description: "Follow The Murder of Roger Ackroyd through all 27 chapters. Revisit each chapter’s clues, cast and discussion question without seeing later answers.",
    stops: {
      1: {
        label: "Chapter I",
        recap: "The doctor returns home after a call to Mrs. Ferrars. At breakfast, his sister has already heard the news. She has a theory about the death and very little patience with his caution.",
        question: "Which facts did the doctor observe himself, and which came through the village?",
        people: {
          Caroline: "The narrator’s sister. She has a remarkable network of informants without leaving the house.",
          "Mrs. Ferrars": "The widow whose death brings the doctor out early in the morning.",
          Annie: "The parlourmaid who supplies Caroline with news before breakfast.",
          "Mr. Ferrars": "The late husband of Mrs. Ferrars. Caroline and her brother disagree about how he died.",
          "Mr. Kipling": null,
        },
      },
      2: { label: "Chapter II", people: {
        "Mr. Ackroyd": null, "General Stores": null,
        "Roger Ackroyd": { role: "The wealthy owner of Fernly Park. He wants a private word with the doctor.", also: [] },
        "Dr. Sheppard": { role: "James, the village doctor who is telling the story. Caroline is his sister.", also: ["James"] },
        "Mrs. Ackroyd": "Roger’s late wife. She already had a son when they married.",
        "Mrs. Cecil Ackroyd": "Roger’s sister-in-law, the widow of his younger brother.",
        "Miss Russell": "The housekeeper at Fernly Park. She calls on the doctor with a troublesome knee.",
        "Miss Ganett": "A neighbour with an appetite for local news to rival Caroline’s.",
      } },
      3: { label: "Chapter III", people: {
        "Ralph Paton": "Roger’s stepson. Caroline has news of his whereabouts.",
        Flora: "Roger’s niece, the daughter of Mrs. Cecil Ackroyd.", "Miss Flora": null,
        "Mr. Porrott": "The name the doctor has heard for his mysterious new neighbour.",
      } },
      4: { label: "Chapter IV", people: { "Hector Blunt": "The big-game hunter staying at Fernly Park.", "King Charles": null, "George Eliot": null } },
      5: { label: "Chapter V", people: { Parker: "The butler at Fernly Park.", "Geoffrey Raymond": "Roger Ackroyd’s secretary." } },
      16: { label: "Chapter XVI", people: { "Mah Jong": null } },
    },
  },
  71865: {
    description: "Keep track of Clarissa, Peter, Septimus and Rezia in Mrs Dalloway. Follow the shifts between people in the opening London scenes of Virginia Woolf’s novel.",
    stops: {
      4: {
        label: "Chapter 1",
        recap: "Clarissa sets out for flowers for her party and remembers Bourton. A car backfires outside the florist’s. Attention passes from one Londoner to another, then turns skywards as a plane writes in smoke.",
        question: "What does the same noise mean to Clarissa and to Septimus?",
        people: {
          "Clarissa Dalloway": { role: "Mrs. Dalloway is buying flowers for her party. Her morning walk brings back memories of Bourton.", also: ["Clarissa"] },
          "Mrs. Dalloway": null,
          "Mr. Dalloway": { role: "Clarissa’s husband, Richard. Lady Bruton has invited him to lunch.", also: ["Richard"] },
          "Peter Walsh": "An old friend from Bourton. Clarissa still hears his teasing remarks in her head.",
          "Septimus Warren Smith": "Rezia’s husband. The stopped car and the writing in the sky seem charged with meaning for him.",
          Rezia: { role: "Septimus’s Italian wife. She tries to draw his attention to the world around him.", also: ["Lucrezia"] },
          "Dr. Holmes": "The doctor who advises Rezia to get her husband interested in things outside himself.",
          "Hugh Whitbread": "An old friend Clarissa meets in the park on her way to the flower shop.",
          "Miss Pym": "The florist who helps Clarissa choose flowers for the evening.",
        },
      },
      6: { label: "Chapter 3", people: { Gods: null, "Sir Somebody Something": null } },
    },
  },
  36: {
    description: "Track the witnesses on Horsell Common in The War of the Worlds. Revisit the first sightings and look up names by book and chapter as you read.",
    stops: {
      1: {
        label: "Book One, Chapter I",
        recap: "The narrator looks back on a time when almost nobody on Earth took the possibility of life on Mars seriously. Through Ogilvy’s telescope he watches a flash on the planet.",
        question: "What makes the ordinary life around the observatory feel so fragile?",
        people: { Ogilvy: "The astronomer who invites the narrator to watch Mars from his observatory." },
      },
      2: { label: "Book One, Chapter II", people: { Henderson: "The journalist Ogilvy finds after discovering the cylinder on Horsell Common." } },
      3: { label: "Book One, Chapter III", people: { "Lord Hilton": "The lord of the manor. Ogilvy wants his help in keeping the crowd back from the pit." } },
      8: { label: "Book One, Chapter VIII", people: { "Major Eden": "An officer reported missing after inspecting the common." } },
      15: { label: "Book One, Chapter XV", people: { Martian: null, Staines: null } },
      17: { label: "Book One, Chapter XVII", people: { Stanmore: null } },
    },
  },
  996: {
    description: "Don Quixote characters, chapter by chapter, without spoilers. Includes recaps and book club questions for the first eight chapters, up to the windmills.",
    stops: {
      1: {
        label: "Part I, Chapter I",
        recap: "A country gentleman of nearly fifty reads books of chivalry day and night until he believes every word. He decides to become a knight-errant, cleans up his great-grandfather’s rusty armour and gives his horse a grand name. He chooses a name for himself too, and a lady to love who knows nothing about it.",
        question: "He breaks his homemade helmet, mends it and decides not to test it again. What does that tell you about him?",
        people: { "La Mancha": null, "Master Nicholas": null },
        add: [
          ["Don Quixote", "…till at last he made up his mind to call himself “Don Quixote,” whence, as has been already said, the authors of this veracious history have inferred that his name must have been beyond a doubt Quixada…", "A country gentleman who has read so many books about knights that he decides to become one."],
          ["Dulcinea del Toboso", "…he decided upon calling her Dulcinea del Toboso—she being of El Toboso—a name, to his mind, musical, uncommon, and significant…", "The name he gives a farm-girl he once loved. As far as anyone can tell, she never knew.", "Aldonza Lorenzo"],
          ["Rocinante", "…he decided upon calling him Rocinante, a name, to his thinking, lofty, sonorous, and significant of his condition as a hack before he became what he now was…", "Don Quixote’s horse, all skin and bone. It takes four days to choose his name."],
          ["Master Nicholas", "Master Nicholas, the village barber, however, used to say that neither of them came up to the Knight of Phœbus…", "The village barber. In the argument over the best knight, he backs the Knight of Phœbus.", "the barber"],
        ],
      },
      2: {
        label: "Part I, Chapter II",
        recap: "Don Quixote slips out before dawn in July and rides all day without an adventure. It troubles him that nobody has knighted him yet. At nightfall he reaches an inn, takes it for a castle and eats his supper with his helmet still tied on.",
        question: "The people at the inn laugh at Don Quixote, but they also feed him and help him drink. Is that kindness, or are they enjoying the show?",
        people: { "Don Quixote": null, "Dulcinea del Toboso": null, "Sir Castellan": null },
        add: [["The landlord", "Don Quixote, observing the respectful bearing of the Alcaide of the fortress (for so innkeeper and inn seemed in his eyes), made answer, “Sir Castellan, for me anything will suffice…”", "The fat, peaceable innkeeper. Don Quixote takes him for the governor of a castle.", "Sir Castellan"]],
      },
      3: {
        label: "Part I, Chapter III",
        recap: "Don Quixote asks the landlord to knight him and stands guard over his armour in the inn yard. Two carriers try to clear it off the water trough, and he strikes them both down. The landlord hurries through a ceremony, reading from his account book, and lets him go without paying.",
        question: "The landlord knows the ceremony is a joke. Does that make Don Quixote any less of a knight?",
        people: { Toledo: null },
        add: [
          ["La Tolosa", "She answered with great humility that she was called La Tolosa, and that she was the daughter of a cobbler of Toledo…", "One of the two women from the inn door. She fastens on Don Quixote’s sword."],
          ["La Molinera", "He asked her name, and she said it was La Molinera, and that she was the daughter of a respectable miller of Antequera…", "The other woman from the inn door. She buckles on Don Quixote’s spur."],
        ],
      },
      4: {
        label: "Part I, Chapter IV",
        recap: "On his way home for money, shirts and a squire, Don Quixote stops a farmer flogging his shepherd boy and makes him swear to pay the boy’s wages. Once the knight is out of sight, the farmer ties the boy up and flogs him again. Don Quixote then challenges some traders over Dulcinea’s beauty, falls with his horse and is beaten by a muleteer.",
        question: "Don Quixote rides away sure that he has righted a wrong. What should he have noticed before he left?",
        people: { "Sir Knight": null, "Master Andres": "A shepherd boy of about fifteen. His master flogs him for losing sheep and owes him nine months’ pay." },
        add: [["Juan Haldudo", "“…for he is Juan Haldudo the Rich, of Quintanar.”", "The farmer who employs Andres. He swears to pay the boy and breaks his word at once."]],
      },
      5: {
        label: "Part I, Chapter V",
        recap: "A neighbour finds Don Quixote on the ground, reciting a ballad, and takes him home on his ass. The niece and the housekeeper blame the books of chivalry. The curate promises to burn them the next day.",
        question: "“I know who I am,” says Don Quixote. What do you think he means?",
        people: { Mantua: null, Emperor: null },
        add: [
          ["Pedro Alonso", "“Señor—sinner that I am!—cannot your worship see that I am not Don Rodrigo de Narvaez nor the Marquis of Mantua, but Pedro Alonso your neighbour…”", "The neighbour who brings Don Quixote home. He waits for dark so that nobody sees the state he is in."],
          ["Pero Perez", "“What does your worship think can have befallen my master, Señor Licentiate Pero Perez?” for so the curate was called…", "The village priest and a great friend of Don Quixote. He wants the books burned.", "the curate"],
          ["The housekeeper", "“See there! plague on it!” cried the housekeeper at this: “did not my heart tell the truth as to which foot my master went lame of?…”", "She runs Don Quixote’s home. She blames his books for turning his mind."],
          ["The niece", "The niece said the same, and, more: “You must know, Master Nicholas”—for that was the name of the barber—“it was often my uncle’s way to stay two days and nights together poring over these unholy books…”", "She lives with Don Quixote, her uncle, and has seen him attack the walls with his sword."],
        ],
      },
      6: {
        label: "Part I, Chapter VI",
        recap: "While Don Quixote sleeps, the curate and the barber go through his library one book at a time. Several are spared, among them Amadis of Gaul and a book by Cervantes himself. Many more go out of the window, ready for a bonfire.",
        question: "The curate condemns these books, but he has clearly read and enjoyed some of them. Is he a fair judge?",
        people: { Apollo: null, "Queen Pintiquiniestra": null },
        add: [
          ["Miguel de Cervantes", "“The ‘Galatea’ of Miguel de Cervantes,” said the barber.", "The author of Don Quixote. The curate calls him an old friend and spares his book."],
        ],
      },
      7: {
        label: "Part I, Chapter VII",
        recap: "The housekeeper burns the books, and the library is walled up. Don Quixote is told that a magician took the room and everything in it, and he believes it. He spends fifteen quiet days at home, talks his neighbour Sancho Panza into being his squire, and they leave one night without a word to anyone.",
        question: "The story about the magician is meant to cure Don Quixote. What does it do instead?",
        people: { "Sancho Panza": "A poor farm labourer with a wife and children. He becomes a squire on the promise of an island to govern." },
      },
      8: {
        label: "Part I, Chapter VIII",
        recap: "Don Quixote charges at windmills he takes for giants, and a sail sends him and Rocinante rolling across the plain. The next day he attacks two friars, sure that they are stealing a princess in a coach. The chapter stops in the middle of a sword fight, because the author says he can find no more of the story.",
        question: "Why might Cervantes break off just as the swords are about to fall?",
        people: {
          Biscayan: { role: "A squire travelling with the lady’s coach. He won’t let Don Quixote send it back to El Toboso.", line: "One of the squires in attendance upon the coach, a Biscayan, was listening to all Don Quixote was saying…" },
          Friston: "The magician Don Quixote blames for his missing books, and now for turning giants into windmills.",
        },
      },
      15: { label: "Part I, Chapter XV", people: { Rocinante: null } },
      25: { label: "Part I, Chapter XXV", people: { "Mistress Niece": null } },
    },
  },
  145: {
    description: "Middlemarch characters, chapter by chapter, without spoilers. Includes recaps and book club questions for the twelve chapters of Book One, “Miss Brooke”.",
    stops: {
      1: {
        label: "Chapter I",
        recap: "Dorothea and Celia Brooke live at Tipton Grange with their uncle. Celia asks if they can divide their mother’s jewels at last. Dorothea tells her to take them all, then finds she can’t part with an emerald ring and bracelet. Two guests are coming to dinner: Sir James Chettam, and a learned clergyman the sisters have never seen.",
        question: "Dorothea wants nothing to do with the jewels until an emerald catches the light. Is Celia right to think her inconsistent?",
        people: {
          Dorothea: { role: "The elder Brooke sister, not yet twenty. Clever and very religious, she wants a life with a great purpose.", also: ["Miss Brooke", "Dodo"] },
          "Miss Brooke": null,
          Celia: { role: "Dorothea’s younger sister, said to have more common sense. She is in awe of her but keeps her own opinions.", also: ["Kitty"] },
          "Mr. Brooke": "Dorothea and Celia’s uncle and guardian, a bachelor of nearly sixty. Nobody can predict what he will think.",
          "Mrs. Cadwallader": "The Rector’s wife. It takes some courage for Mr. Brooke to go against her.",
          "Sir James Chettam": "A handsome, agreeable baronet. He says “Exactly” to Dorothea’s remarks even when she isn’t sure of them.",
          "Reverend Edward Casaubon": "A wealthy clergyman known for his learning. He has spent years on a great work of religious history.",
          "Madame Poincon": null, "Mr. Peel": null,
        },
      },
      2: {
        label: "Chapter II",
        recap: "At dinner Sir James offers to send Dorothea a horse to try, and she tells him she is giving up riding. She would rather listen to Mr. Casaubon, who needs someone to read to him because his eyes are tired. Afterwards Celia says how ugly he is. Dorothea says he has a great soul.",
        question: "Dorothea sees a great soul. Celia sees two white moles with hairs on them. Which of them is looking more carefully?",
        people: {
          "Mr. Casaubon": { updates: "Reverend Edward Casaubon", role: "Edward Casaubon, clergyman and scholar. He says he lives too much with the dead. Dorothea admires him." },
          "Monsieur Liret": "A clergyman whose talks on religious history Dorothea admired before she met Mr. Casaubon.", Sancho: null, "Sir Humphry Davy": null,
        },
      },
      3: {
        label: "Chapter III",
        recap: "Mr. Casaubon tells Dorothea about his life’s work, which is meant to show that all the world’s myths come from one original revelation. She begins to hope that he will marry her. Sir James brings her a puppy she doesn’t want, then delights her by offering to build cottages from her plans.",
        question: "Mr. Casaubon shows no interest in the cottages, and Dorothea tries to talk herself out of minding. Would you have minded?",
        people: { "Miss Pippin": null },
        add: [["Lovegood", "Sir James saw all the plans, and took one away to consult upon with Lovegood.", "He is helping Sir James with the cottages, and thinks Dorothea’s plan is a very good one."]],
      },
      4: {
        label: "Chapter IV",
        recap: "Celia tells Dorothea what everyone else can see: Sir James wants to marry Dorothea, not Celia. Dorothea is mortified. At home, her uncle has news from Lowick. Mr. Casaubon has asked if he may propose, and Dorothea says she will accept him.",
        question: "Mr. Brooke lists his doubts about the match, then hands over the letter. Did he do enough?",
        add: [["Tantripp", "“Pray do not make that mistake any longer, Dodo. When Tantripp was brushing my hair the other day, she said that Sir James’s man knew from Mrs. Cadwallader’s maid that Sir James was to marry the eldest Miss Brooke.”", "Dorothea and Celia’s maid. She passes on what the other servants are saying."]],
      },
      5: {
        label: "Chapter V",
        recap: "Mr. Casaubon proposes in a long, formal letter. Dorothea sobs over it, then writes out her answer three times so that her handwriting will be good enough for him. The next day Celia complains about the way he eats his soup, and learns that they are engaged. The wedding will be within six weeks.",
        question: "Read Mr. Casaubon’s letter again. What does he say he wants from a wife, and what does he offer her?",
      },
      6: {
        label: "Chapter VI",
        recap: "Mrs. Cadwallader hears about the engagement from Celia, then drives to Freshitt Hall to tell Sir James. He is shocked and hurt. She tells him that Celia admires him and may be the better match. He had been about to ride to the Grange. He goes off in another direction instead, then changes his mind and decides to call there after all.",
        question: "George Eliot puts Mrs. Cadwallader’s matchmaking under a microscope. What do you think Mrs. Cadwallader gets out of it?",
        people: {
          Rector: { role: "Mrs. Cadwallader’s husband, Humphrey. She complains that he finds everybody charming.", also: ["Humphrey"] },
          "Master Fitchett": null, "Lord Tapir": null, "Lord Megatherium": null,
          "Lady Chettam": "Sir James’s mother. She is away from home when Mrs. Cadwallader brings the news of the engagement.",
          "Mrs. Fitchett": "The lodge-keeper at Tipton Grange. Her hens have started eating their own eggs.",
          "Mrs. Carter": "The cook at Tipton Grange. Mrs. Cadwallader wants her own young cook to learn pastry from her.",
        },
      },
      7: {
        label: "Chapter VII",
        recap: "Mr. Casaubon spends much of the engagement at the Grange, and finds that he feels less passion than the poets had led him to expect. Dorothea asks to learn Latin and Greek so that she can read to him, and he starts by teaching her the Greek alphabet. Her uncle thinks such deep studies are too much for a woman.",
        question: "Dorothea wants to be useful to Mr. Casaubon, but she also wants to be wise herself. Do you think he has noticed?",
        people: { Milton: null },
      },
      8: {
        label: "Chapter VIII",
        recap: "Sir James still thinks the marriage is a terrible mistake. He asks the Rector, Mr. Cadwallader, to talk to Mr. Brooke and have it put off, but Mr. Cadwallader sees no reason to interfere. Sir James goes on building Dorothea’s cottages anyway, and finds that he enjoys being her friend.",
        question: "The Rector admits it would be different if Dorothea were his own daughter. Should he have spoken up?",
        people: {
          Middlemarch: null,
          "Mr. Cadwallader": { updates: "Rector", role: "The Rector, Mrs. Cadwallader’s easy-going husband. He loves fishing and thinks well of almost everybody.", also: ["the Rector", "Humphrey"] },
        },
      },
      9: {
        label: "Chapter IX",
        recap: "Dorothea visits Lowick Manor, her future home. Celia finds it gloomy. Dorothea would change nothing, and is only sorry that the villagers need so little help. In the garden they meet Will Ladislaw, a young cousin whom Mr. Casaubon supports. Will decides that Dorothea must be unpleasant, and laughs aloud once they have gone.",
        question: "Dorothea almost wishes that the people of Lowick were worse off, so that she could help them. What do you make of that?",
        people: {
          "Mr. Ladislaw": { role: "Mr. Casaubon’s young second cousin. Mr. Casaubon pays his way, but Will won’t choose a profession.", also: ["Mr. Will Ladislaw"] },
          "Mr. Tucker": "The middle-aged curate at Lowick. He answers all Dorothea’s questions about the village.",
        },
        add: [["Aunt Julia", "“That is a young relative of mine, a second cousin: the grandson, in fact,” he added, looking at Dorothea, “of the lady whose portrait you have been noticing, my aunt Julia.”", "Mr. Casaubon’s aunt and Will’s grandmother, seen in a miniature at Lowick. Her marriage was unfortunate.", "Julia"]],
      },
      10: {
        label: "Chapter X",
        recap: "Will leaves for the Continent. As the wedding gets closer, Mr. Casaubon is puzzled that he doesn’t feel happier. He hurts Dorothea by saying that he would feel freer in Rome if she had a companion. At a dinner party she talks to the new doctor, Mr. Lydgate, who finds her a little too earnest. Soon afterwards she is married and on her way to Rome.",
        question: "Mr. Casaubon tends to think that other people were made for his benefit. The narrator says that this trait “claims some of our pity”. Does it have yours?",
        people: {
          "Mrs. Casaubon": { updates: "Dorothea", role: "Dorothea, now Mr. Casaubon’s wife. She hopes to find her great purpose in helping with his work.", also: ["Dorothea"] },
          "Miss Celia": null,
          "Mr. Lydgate": "The new young doctor in Middlemarch. He is well connected, has studied in Paris and is full of new ideas.",
          "Mr. Bulstrode": "A Middlemarch banker, Mr. Vincy’s brother-in-law. He hopes to put Mr. Lydgate in charge of the new hospital.",
          "Mr. Vincy": "A red-faced manufacturer and the new mayor of Middlemarch.",
          "Miss Vincy": "The mayor’s daughter. Mr. Brooke doesn’t think a manufacturer’s daughter should meet his nieces at dinner.",
          "Mr. Standish": "An old lawyer who works for the landowners and swears like one. He wants no experiments tried on him.",
          "Mr. Chichely": "A middle-aged bachelor and keen sportsman. He would choose Miss Vincy over either of the Brooke sisters.",
          "Mrs. Renfrew": "A colonel’s widow. Her illness puzzles the doctors and fascinates Lady Chettam.",
          Hicks: "Lady Chettam’s last doctor, now dead. She never knew him to be wrong.",
        },
      },
      11: {
        label: "Chapter XI",
        recap: "Mr. Lydgate is already fascinated by Rosamond Vincy, though he doesn’t mean to marry for years. Then the story goes back to October and the Vincys’ house in Middlemarch, before the two have met. Rosamond is tired of the young men she knows and curious about the new doctor. Her brother Fred comes down late to breakfast and teases her, and they agree to ride to their uncle Featherstone’s the next day.",
        question: "Rosamond corrects her mother’s English and objects to her brother’s breakfast. What is she trying to get away from?",
        people: {
          "Rosamond Vincy": { updates: "Miss Vincy", role: "Mr. Vincy’s daughter, once the star of Mrs. Lemon’s school. She won’t marry any Middlemarch young man.", also: ["Rosy", "Miss Rosamond"] },
          "Miss Rosy": null,
          "Mrs. Vincy": "Rosamond and Fred’s cheerful mother, an innkeeper’s daughter. She can’t see much wrong with Fred.",
          "Mr. Featherstone": "A rich old widower, uncle by marriage to Fred and Rosamond. Mrs. Vincy hopes he will leave them something.",
          "Mr. Wrench": "The Vincys’ doctor. He doesn’t think much of Mr. Lydgate.",
          "Mrs. Lemon": "She runs the chief girls’ school in the county and holds Rosamond up as an example.",
          "Mr. Peacock": "The doctor whose practice Mr. Lydgate has taken over.",
          "Miss Morgan": "The Vincys’ governess. She teaches the younger girls.",
        },
        add: [["Fred Vincy", "“Knock at Mr. Fred’s door again, Pritchard, and tell him it has struck half-past ten.”", "Rosamond’s brother, home from college without a degree. He gets up late and plays the flute badly.", "Fred"],
          ["Mary Garth", "“Mary Garth can bear being at Stone Court, because she likes that better than being a governess,” said Rosamond, folding up her work.", "She lives at Stone Court with old Mr. Featherstone. Mrs. Vincy is afraid he will leave Mary some money."]],
      },
      12: {
        label: "Chapter XII",
        recap: "At Stone Court, Mr. Featherstone says he has heard that Fred is borrowing money and promising to repay it out of the land he hopes to inherit. He tells Fred to bring a letter from Mr. Bulstrode, saying that Mr. Bulstrode doesn’t believe it. Mary Garth tells Rosamond that she wouldn’t marry Fred if he asked her. Then Mr. Lydgate arrives and hands Rosamond her riding whip. Their eyes meet, and she rides home planning their married life.",
        question: "Rosamond is sure that they have both fallen in love. What does the chapter tell you about Mr. Lydgate’s side of it?",
        people: {
          "Mary Garth": { updates: "Mary Garth", line: "“No, thank you, Mrs. Waule,” said Mary Garth. “I dislike hearing scandal too much to wish to repeat it.”", role: "She looks after Mr. Featherstone at Stone Court. She is honest, sharp and quick to take Fred’s side." },
          "Miss Garth": null, John: null,
          "Peter Featherstone": { updates: "Mr. Featherstone", role: "Fred and Rosamond’s rich uncle by marriage, at Stone Court. He enjoys tormenting people about his will." },
          "Mrs. Waule": "Mr. Featherstone’s sister, a widow who always wears black crape. She has come to complain about Fred.",
          Solomon: "Another of the Featherstones, brother to Peter and Mrs. Waule. The gossip about Fred’s debts came through him.",
          "Mrs. Bulstrode": "Mr. Vincy’s sister, married to the banker.",
        },
      },
      15: { label: "Chapter XV", people: { Tertius: "Mr. Lydgate’s first name." } },
      28: { label: "Chapter XXVIII", people: { Julia: null } },
      29: { label: "Chapter XXIX", people: { Dodo: null } },
      45: { label: "Chapter XLV", people: { Rosy: null } },
      48: { label: "Chapter XLVIII", people: { Tantripp: null } },
      50: { label: "Chapter L", people: { James: null } },
      54: { label: "Chapter LIV", people: { Elinor: "Mrs. Cadwallader’s first name." } },
    },
  },
  2600: {
    description: "War and Peace characters, chapter by chapter, without spoilers. Recaps and book club questions for all of Book One, to go with reading a chapter a day.",
    note: ["This translation has 365 chapters, and many others have 361. If your Part One has 25 chapters, its Chapters 7 to 25 are X to XXVIII here.", "Read one a day in 2027", "/guides/war-and-peace-one-chapter-a-day"],
    stops: {
      1: {
        label: "Book One, Chapter I",
        recap: "It is July 1805 in St. Petersburg. Anna Pávlovna Schérer is giving a party, and Prince Vasíli Kurágin is the first guest to arrive. They talk about Buonaparte and war. Then she suggests a wife for his expensive son Anatole: Princess Mary Bolkónskaya, who is rich and unhappy at home.",
        question: "Prince Vasíli calls his children “the bane of my life”. Do you believe him, or is he only making conversation?",
        people: {
          "Prince Vasíli": { role: "An important man at court. He is looking for a good post for his son, and for a rich wife for Anatole.", also: ["Prince Vasíli Kurágin"], line: "With these words she greeted Prince Vasíli Kurágin, a man of high rank and importance, who was the first to arrive at her reception." },
          "Prince Vasíli Kurágin": null,
          Anatole: "Prince Vasíli’s youngest son. He costs his father forty thousand rubles a year.",
          "Anna Pávlovna": { role: "The hostess, a maid of honour to the Dowager Empress. She makes a point of being enthusiastic.", also: ["Anna Pávlovna Schérer", "Annette"] },
          "Prince Bolkónski": { role: "Princess Mary’s father. He is rich, clever and hard to live with, according to Anna Pávlovna.", line: "He is the well-known Prince Bolkónski who had to retire from the army under the late Emperor, and was nicknamed ‘the King of Prussia.’ He is very clever but eccentric, and a bore." },
          "Baron Funke": "He is in the running for a post in Vienna that Prince Vasíli wants for his own son.",
          "Princess Mary Bolkónskaya": { role: "A rich man’s daughter, unhappy at home in the country. Anna Pávlovna thinks she would do for Anatole.", line: "“They say old maids have a mania for matchmaking, and though I don’t feel that weakness in myself as yet, I know a little person who is very unhappy with her father. She is a relation of yours, Princess Mary Bolkónskaya.”" },
        },
        add: [["Hippolyte", "Hippolyte is at least a quiet fool, but Anatole is an active one. That is the only difference between them.", "Anatole’s elder brother. Their father calls both of them fools, and Hippolyte the quiet one."]],
      },
      2: {
        label: "Book One, Chapter II",
        recap: "The drawing room fills up. Every guest has to be introduced to Anna Pávlovna’s old aunt, and nobody wants to be. The little princess has brought her needlework and charms the whole room. Then Pierre comes in, big and shy. The sight of him alarms his hostess, and he walks away from the aunt while she is still talking.",
        question: "Pierre walks away from the aunt, then keeps his hostess talking when she wants to go. Is he rude, or does he just not know the rules?",
        people: {
          "Count Bezúkhov": "Pierre’s father, a great man in the days of Catherine the Great. He is dying in Moscow.",
          "Monsieur Pierre": null, Annette: null,
          Mortemart: { role: "A French viscount who has left his country. Anna Pávlovna is proud to have him at her party.", also: ["Vicomte de Mortemart"] },
        },
        add: [
          ["Pierre", "But in spite of this lowest-grade greeting, a look of anxiety and fear, as at the sight of something too large and unsuited to the place, came over her face when she saw Pierre enter.", "Count Bezúkhov’s illegitimate son, just back from his education abroad. This is his first party in Russia.", "Monsieur Pierre"],
          ["Lise", "“Soyez tranquille, Lise, you will always be prettier than anyone else,” replied Anna Pávlovna.", "Young Bolkónski’s wife, pretty, talkative and expecting a baby. Her husband is going to the war.", "the little princess", "Princess Bolkónskaya"],
          ["Hélène", "Prince Vasíli’s daughter, the beautiful Hélène, came to take her father to the ambassador’s entertainment; she wore a ball dress and her badge as maid of honor.", "Prince Vasíli’s daughter. Everyone in Petersburg talks about how beautiful she is."],
          ["Abbé Morio", "Anna Pávlovna in dismay detained him with the words: “Do you know the Abbé Morio? He is a most interesting man.”", "A guest with a scheme for perpetual peace. Pierre finds it interesting but doesn’t think it would work."],
        ],
      },
      3: {
        label: "Book One, Chapter III",
        recap: "Anna Pávlovna serves up the vicomte and then the abbé to her guests, like special dishes. The vicomte tells a story about Bonaparte and the Duc d’Enghien, while Hélène sits and smiles. Pierre and the abbé start talking in earnest about peace in Europe, so Anna Pávlovna hurries over to stop them.",
        question: "Anna Pávlovna minds that Pierre and the abbé are talking “too eagerly and too naturally”. What does she think a party is for?",
        people: {
          Bonaparte: { role: "Napoleon, the ruler of France. Anna Pávlovna calls him Antichrist, and her guests talk of little else.", also: ["Napoleon", "Buonaparte"] },
          "Prince Hippolyte": { updates: "Hippolyte", role: "Prince Vasíli’s elder son. He looks like his beautiful sister, yet is very ugly. He hates ghost stories.", also: ["Hippolyte"], line: "“Because I hate ghost stories,” said Prince Hippolyte in a tone which showed that he only understood the meaning of his words after he had uttered them." },
          "Mademoiselle George": "The Paris actress in the vicomte’s story. Both Bonaparte and the Duc d’Enghien visit her.",
          "Princess Hélène": { updates: "Hélène", role: "Prince Vasíli’s beautiful daughter. She hardly needs to speak. She smiles, and everyone admires her.", also: ["Hélène"] },
        },
        add: [["Duc d’Enghien", "The vicomte said that the Duc d’Enghien had perished by his own magnanimity, and that there were particular reasons for Buonaparte’s hatred of him.", "A French duke, put to death by Bonaparte. The vicomte knew him, and the party is discussing his murder."]],
      },
      4: {
        label: "Book One, Chapter IV",
        recap: "Prince Andrew Bolkónski arrives. Everyone bores him, his wife Lise most of all, until he sees Pierre. As Prince Vasíli leaves, Anna Mikháylovna hurries after him and begs him to get her son Borís into the Guards. Her father once helped Prince Vasíli’s career, and in the end he agrees.",
        question: "Prince Vasíli thinks of influence as money that runs out if you spend it. Why does he spend some of it on Anna Mikháylovna?",
        people: {
          "Prince Andrew": { role: "Lise’s husband and Princess Mary’s brother. Society bores him, but he is fond of Pierre.", also: ["Prince Andrew Bolkónski", "André"] },
          "Prince Andrew Bolkónski": null,
          Borís: "Anna Mikháylovna’s only son. She will do almost anything to get him a place in the Guards.",
          "Anna Mikháylovna": { role: "A princess from one of the best families, but poor. She won’t give up until Prince Vasíli helps her son.", also: ["Princess Drubetskáya"] },
          "Princess Drubetskáya": null, Vicomte: null, "Prince Golítsyn": null,
          "General Kutúzov": { role: "The new Commander in Chief of the army. Prince Andrew is going to the war as his aide-de-camp.", also: ["Kutúzov", "Michael Ilariónovich Kutúzov"] },
        },
      },
      5: {
        label: "Book One, Chapter V",
        recap: "The talk turns to the execution of the Duc d’Enghien. Pierre shocks everyone by calling it a political necessity and Napoleon a great man. They all turn on him at once, until Prince Andrew comes to his rescue. Then Prince Hippolyte tells a story with no point to it, and the party can breathe again.",
        question: "Pierre says what he really thinks and horrifies the room. Hippolyte tells a pointless story and everyone is grateful. Which of them would you rather sit next to?",
        people: { "Monsieur Buonaparte": null, "Madame Elizabeth": null },
      },
      6: {
        label: "Book One, Chapter VI",
        recap: "The guests go home, and Prince Hippolyte makes a great fuss over Lise and her shawl. Pierre goes on to Prince Andrew’s house. Prince Andrew asks which career he has chosen, and Pierre still doesn’t know. Prince Andrew says he is going to the war because the life he leads here doesn’t suit him.",
        question: "Pierre would fight in a war for freedom, but not in this one. Prince Andrew is going because he doesn’t like his life. Whose thinking makes more sense to you?",
        people: { "Mlle Schérer": null },
      },
      7: {
        label: "Book One, Chapter VII",
        recap: "Lise joins them and complains that her husband is going to the war and leaving her in the country with his father and sister. She is pregnant and afraid. In front of Pierre, she asks Prince Andrew why he has changed towards her. He tells her to stop, and says a cold, polite good night.",
        question: "Prince Andrew kisses Lise’s hand “as he would have done to a stranger”. Whose side were you on in this quarrel?",
      },
      8: {
        label: "Book One, Chapter VIII",
        recap: "Over supper Prince Andrew tells Pierre never to marry. He feels trapped by drawing rooms, gossip and balls. Pierre, who thinks his friend is close to perfect, is amazed. Prince Andrew then asks him to give up his wild evenings with Anatole Kurágin, and Pierre gives his word of honour not to go tonight.",
        question: "Prince Andrew calls his wife “an excellent woman” and wishes he had never married. What do you think he is really angry about?",
      },
      9: {
        label: "Book One, Chapter IX",
        recap: "Pierre goes to Anatole’s after all, and finds drunken guests, a young bear and a bet. Dólokhov drinks a whole bottle of rum sitting on a third-floor window ledge. He starts to slip, but gets back in. Pierre wants to try it too. Anatole distracts him, and Pierre dances round the room with the bear.",
        question: "In the cab, Pierre finds several reasons why his word of honour doesn’t count. Have you ever used one of them?",
        people: {
          Dólokhov: "An officer with little money who lives with Anatole. A duellist, and a gambler who nearly always wins.",
          Englishman: null,
          Anatole: { updates: "Anatole", role: "Prince Vasíli’s younger son. His parties are wild, and Pierre can’t stay away from them.", also: ["Anatole Kurágin"], line: "Reaching the large house near the Horse Guards’ barracks, in which Anatole lived, Pierre entered the lighted porch, ascended the stairs, and went in at the open door." },
        },
        add: [["Stevens", "Anatole kept on refilling Pierre’s glass while explaining that Dólokhov was betting with Stevens, an English naval officer, that he would drink a bottle of rum sitting on the outer ledge of the third floor window with his legs hanging out.", "An English naval officer at Anatole’s party. He takes Dólokhov’s bet and loses his money."]],
      },
      10: {
        label: "Book One, Chapter X",
        recap: "In Moscow the Rostóvs are celebrating the name day of the countess and her youngest daughter. A visitor brings gossip: Pierre and his friends tied a policeman to a bear and put them both in a canal. Pierre has been sent back to Moscow. His father is dying, and nobody knows who will inherit the fortune.",
        question: "The count can’t stop laughing about the policeman and the bear. The ladies call it dreadful, then laugh as well. Did you?",
        people: {
          "Countess Rostóva": "The mother of the Rostóv family, about forty-five. She has had twelve children, and visitors tire her out.",
          Bóry: null,
          "Countess Apráksina": "Someone the callers at the Rostóvs’ like to talk about.",
          "Count Cyril Vladímirovich": { updates: "Count Bezúkhov", role: "Pierre’s father and Borís’s godfather, hugely rich. He has many children, and Pierre is his favourite.", also: ["Count Bezúkhov", "Count Cyril"] },
          "Dr. Lorrain": "The doctor who has come from Petersburg to treat Count Bezúkhov.",
          "Count Cyril": null,
          Dólokhov: { updates: "Dólokhov", role: "Anatole’s friend. He has been degraded to the ranks for his part in the joke with the bear.", line: "Dólokhov has been degraded to the ranks and Bezúkhov’s son sent back to Moscow." },
          Borís: { updates: "Borís", role: "Anna Mikháylovna’s only son. He has his place in the Guards, and stayed in Moscow to get his equipment.", line: "The matter was mentioned to the Emperor, an exception made, and Borís transferred into the regiment of Semënov Guards with the rank of cornet." },
          Pierre: { updates: "Pierre", role: "Count Bezúkhov’s illegitimate son. He has been sent back to Moscow after the joke with the bear.", also: ["Monsieur Pierre"], line: "“…He has lost count of his children, but this Pierre was his favorite.”" },
        },
        add: [
          ["Count Rostóv", "“What a nice figure the policeman must have cut, my dear!” shouted the count, dying with laughter.", "The countess’s cheerful husband. He calls everybody “my dear” and invites them all to dinner.", "the count"],
          ["Dmítri Vasílevich", "“Well, Dmítri, you’ll see that things are all as they should be? That’s right! The great thing is the serving, that’s it.”", "He manages all Count Rostóv’s affairs, including today’s dinner for eighty.", "Dmítri"],
          ["Márya Lvóvna Karágina", "“Márya Lvóvna Karágina and her daughter!” announced the countess’ gigantic footman in his bass voice, entering the drawing room.", "A tall, proud-looking caller at the Rostóvs’. She brings the story of Pierre and the bear."],
        ],
      },
      11: {
        label: "Book One, Chapter XI",
        recap: "The young people burst in on the visitors. Natásha, who is thirteen, has a doll in her skirts and laughs so much that even the prim visitor joins in. With her are her brothers Nicholas and Pétya, her cousin Sónya, and Borís, who makes calm little jokes about the doll. Natásha runs out again and Borís follows her.",
        question: "Borís knows just what to say about the doll. Nicholas blushes and can’t think of anything. Which of them do you take to?",
        people: { Pétya: "The youngest Rostóv boy, plump, rosy and hardly able to stop himself laughing." },
        add: [
          ["Natásha", "“Do you see?... My doll... Mimi... You see...” was all Natásha managed to utter (to her everything seemed funny).", "The Rostóvs’ youngest daughter, thirteen and full of life. Today is her name day."],
          ["Nicholas", "Nicholas was short with curly hair and an open expression. Dark hairs were already showing on his upper lip, and his whole face expressed impetuosity and enthusiasm.", "The Rostóvs’ eldest son, a student. He and Borís have been friends since they were children."],
          ["Sónya", "…Sónya, the count’s fifteen-year-old niece, and little Pétya, his youngest boy, had all settled down in the drawing room…", "Count Rostóv’s niece, who is fifteen. She comes in with the Rostóv children."],
        ],
      },
      12: {
        label: "Book One, Chapter XII",
        recap: "Nicholas is leaving university to join the hussars. His father jokes about it but is clearly upset. Nicholas flirts with Julie Karágina until Sónya, who adores him, leaves the room close to tears, and he goes after her. The countess says that her children tell her everything, and that Natásha is in love with Borís.",
        question: "What Véra says about her upbringing is true, and yet everyone feels awkward. Why do you think that is?",
        people: {
          Sónya: { updates: "Sónya", role: "Count Rostóv’s niece, small, dark and as graceful as a kitten. She is in love with her cousin Nicholas.", line: "Sónya was a slender little brunette with a tender look in her eyes which were veiled by long lashes, thick black plaits coiling twice round her head…" },
          Nicholas: { updates: "Nicholas", role: "The Rostóvs’ eldest son and Borís’s childhood friend. He is leaving university to join the hussars.", line: "“It’s not at all from friendship,” declared Nicholas, flaring up and turning away as if from a shameful aspersion." },
          "Countess Véra": "The Rostóvs’ eldest daughter. She is handsome and well behaved, and makes everyone uncomfortable.",
        },
        add: [
          ["Julie Karágina", "…engaged the smiling Julie in a confidential conversation without at all noticing that his involuntary smile had stabbed the heart of Sónya, who blushed and smiled unnaturally.", "Márya Lvóvna Karágina’s daughter. She likes Nicholas and tells him that parties are dull without him.", "Julie"],
          ["Schubert", "“Schubert, the colonel of the Pávlograd Hussars, is dining with us today. He has been here on leave and is taking Nicholas back with him. It can’t be helped!” said the count…", "The colonel of the hussar regiment that Nicholas is joining."],
        ],
      },
      13: {
        label: "Book One, Chapter XIII",
        recap: "Natásha hides among the plants in the conservatory and watches Nicholas make up with Sónya and kiss her. Then she calls Borís in, asks him to kiss her doll, and kisses him herself. He says that in four years he will ask for her hand. She counts the years on her fingers and is delighted.",
        question: "Borís says “Settled!”, but we don’t hear his answer when Natásha asks “Till death itself?” How serious do you think he is?",
        people: { Natásha: { updates: "Natásha", role: "The Rostóvs’ youngest daughter. At thirteen she kisses Borís, and he says he’ll propose in four years.", line: "“You are in love with me?” Natásha broke in." } },
      },
      14: {
        label: "Book One, Chapter XIV",
        recap: "Véra scolds the two young couples for having secrets, and they shout a rude nickname at her. In the next room the countess and Anna Mikháylovna talk as old friends. Anna Mikháylovna can’t afford to equip Borís for the army. She decides to take him to see his rich godfather, the dying Count Bezúkhov.",
        question: "Anna Mikháylovna says she doesn’t mind what people think of her. Do you admire her for it?",
        people: {
          "Count Orlóv": null, "Princess So-and-So": null,
          "Anna Mikháylovna": { updates: "Anna Mikháylovna", role: "The countess’s old friend, a widow and poor. She will ask almost anyone for help for her son Borís.", also: ["Princess Drubetskáya"], line: "“Ah, my love,” answered Anna Mikháylovna, “God grant you never know what it is to be left a widow without means and with a son you love to distraction!”" },
        },
        add: [["Tarás", "…We will see how Tarás distinguishes himself today. He says Count Orlóv never gave such a dinner as ours will be!”", "He is preparing the Rostóvs’ name-day dinner, and has promised the count something special."]],
      },
      15: {
        label: "Book One, Chapter XV",
        recap: "Anna Mikháylovna takes Borís to Count Bezúkhov’s house. The porter says the count is seeing nobody, but she walks in as a relation. Prince Vasíli is staying there, and is afraid that she wants a share of the fortune. She tells him she is thinking only of the count’s soul, settles into an armchair and sends Borís to find Pierre.",
        question: "Borís expects nothing but humiliation from this visit, and goes for his mother’s sake. Would you have gone in with her?",
        people: {
          "Count Rostóv": { updates: "Count Rostóv", role: "Ilyá Rostóv, the countess’s husband. Prince Vasíli calls him stupid. Anna Mikháylovna says he is very kind.", also: ["Ilyá Rostóv"] },
          "Prince Vasíli Sergéevich": null,
        },
      },
      16: {
        label: "Book One, Chapter XVI",
        recap: "Pierre is back in his father’s house, where the three princesses treat him like a leper and Prince Vasíli won’t let him see the count. Borís finds him upstairs, pretending to be Napoleon, and tells him that he and his mother want nothing from the count. Pierre is embarrassed, then decides that they will be friends.",
        question: "Borís says that neither he nor his mother would ever ask the count for anything. Is he telling the truth, as far as he knows it?",
        people: { "Ilyá Rostóv": null, "Madame Jacquot": null, "Mr. Pitt": null },
        add: [
          ["The eldest princess", "The eldest princess paused in her reading and silently stared at him with frightened eyes…", "The eldest of Count Bezúkhov’s three nieces, who live in his house. She does not want Pierre there."],
          ["Olga", "Olga went out. Pierre stood looking at the sisters; then he bowed and said: “Then I will go to my rooms. You will let me know when I can see him.”", "Another of the count’s three nieces. She is sent to see if his beef tea is ready."],
        ],
      },
      17: {
        label: "Book One, Chapter XVII",
        recap: "The countess is upset about her friend’s troubles. She asks her husband for five hundred rubles, and he orders seven hundred in nice clean notes. When Anna Mikháylovna comes back, the countess gives her the money for Borís’s outfit. They weep together, because they are old friends and because their youth is over.",
        question: "The count thinks Tarás was well worth the thousand rubles he paid for him. The countess blushes as she gives a friend seven hundred. How does each of them feel about money?",
        people: { Dmítri: null },
      },
      18: {
        label: "Book One, Chapter XVIII",
        recap: "Everyone is waiting for Márya Dmítrievna, whom all Moscow respects and fears. She arrives, gives Natásha a pair of ruby earrings and scolds Pierre about the bear. At dinner Berg talks to Véra about love, Natásha gazes at Borís, and Sónya suffers because Nicholas is sitting with Julie.",
        question: "Berg talks only about himself, and his listeners somehow don’t mind. Would you?",
        people: {
          "Márya Dmítrievna": { role: "A lady of about fifty who says exactly what she thinks. She calls Natásha her Cossack.", also: ["Márya Dmítrievna Akhrosímova"] },
          Shinshín: { role: "The countess’s cousin, an old bachelor with a sharp tongue. He enjoys teasing Berg.", also: ["Peter Nikoláevich"] },
          "Lieutenant Berg": { role: "A neat, polite Guards officer, attentive to Véra. His favourite subject is his own career.", also: ["Berg", "Alphonse Kárlovich"], line: "This was Lieutenant Berg, an officer in the Semënov regiment with whom Borís was to travel to join the army, and about whom Natásha had teased her elder sister Véra, speaking of Berg as her “intended.”" },
        },
      },
      19: {
        label: "Book One, Chapter XIX",
        recap: "The men argue about the war. Nicholas declares that Russians must die or conquer, then feels awkward about it. Natásha’s little brother dares her to ask what the pudding is. She calls the question down the whole table and won’t give up, and even Márya Dmítrievna laughs.",
        question: "Nicholas feels awkward after his speech about the war. Natásha shouts about pudding and enjoys it. What makes the difference?",
        people: { "Julie Karágina": null },
      },
      20: {
        label: "Book One, Chapter XX",
        recap: "Natásha finds Sónya sobbing in the passage. Nicholas leaves in a week, and Véra has said that he will never be allowed to marry his cousin. Natásha cries with her, then cheers her up. Later Natásha gets Pierre to dance, and everyone gathers to watch the count and Márya Dmítrievna dance the Daniel Cooper.",
        question: "The servants crowd the doorways to watch the count dance. What makes this party so different from Anna Pávlovna’s?",
      },
      21: {
        label: "Book One, Chapter XXI",
        recap: "Count Bezúkhov has another stroke and can’t recover. Prince Vasíli tells the eldest princess, Catiche, that a will leaves everything to Pierre, and an unsent letter asks the Emperor to make him the count’s lawful son. If they are found, the other heirs get nothing. Catiche says the paper is in a portfolio under the count’s pillow.",
        question: "Prince Vasíli says he only wants to carry out the count’s wishes. Was there a point in the conversation when you stopped believing him?",
        people: {
          Moscow: null, "Military Governor": null, "Princess Catherine Semënovna": null,
          Catiche: { updates: "The eldest princess", role: "The count’s eldest niece, Catherine. She knows where the will is, and she hates Anna Mikháylovna.", also: ["Princess Catherine Semënovna", "the eldest princess"] },
        },
        add: [["Dmítri Onúfrich", "…I have just been talking to Dmítri Onúfrich” (the family solicitor) “and he says the same.”", "The Bezúkhov family’s solicitor. Prince Vasíli has asked him about the will."]],
      },
      22: {
        label: "Book One, Chapter XXII",
        recap: "Anna Mikháylovna brings Pierre to his father’s house by the back stairs. On the way they see Prince Vasíli and Catiche talking, and Catiche slams the door on them. In the reception room everyone is suddenly very respectful to Pierre. He doesn’t understand why, and decides to do whatever he is told.",
        question: "An aide-de-camp picks up Pierre’s glove, and a lady gives him her seat. What have these people guessed that Pierre hasn’t?",
      },
      23: {
        label: "Book One, Chapter XXIII",
        recap: "The priests give the count the last sacrament in a chair. Meanwhile Prince Vasíli and Catiche go over to his empty bed, leave by a back door and come back. Later Pierre kisses his father’s hand. The count looks at his own useless arm and at Pierre’s frightened face, and smiles weakly. Pierre’s eyes fill with tears.",
        question: "The count looks at his useless arm, then at Pierre’s frightened face, and smiles. What do you see in that smile?",
        add: [["Sophie", "Sophie, the rosy, laughter-loving, youngest princess with the mole, watched him.", "The youngest of the count’s nieces, with a mole on her lip. She can’t look at Pierre without laughing."]],
      },
      24: {
        label: "Book One, Chapter XXIV",
        recap: "Anna Mikháylovna finds Catiche with the portfolio in her hand, and the two of them fight over it. The second princess rushes out to say that the count is dying. Catiche drops the portfolio, and Anna Mikháylovna runs into the bedroom with it. Prince Vasíli comes out in tears, and Pierre learns that his father is dead.",
        question: "“How often we sin, how much we deceive, and all for what?” says Prince Vasíli, in tears. Did you feel sorry for him?",
        people: { "Count Cyril Vladímirovich": { updates: "Count Cyril Vladímirovich", role: "Pierre’s father and Borís’s godfather. He has died and left a huge fortune.", also: ["Count Bezúkhov", "Count Cyril", "the old count"], line: "“It is painful, but it does one good. It uplifts the soul to see such men as the old count and his worthy son,” said she." },
          Catiche: { updates: "Catiche", role: "The old count’s eldest niece, Catherine. She fought Anna Mikháylovna for the portfolio, and lost it.", also: ["Princess Catherine Semënovna", "the eldest princess"], line: "“Come, my dear Anna Mikháylovna, let Catiche do as she pleases. You know how fond the count is of her.”" } },
      },
      25: {
        label: "Book One, Chapter XXV",
        recap: "At Bald Hills, old Prince Bolkónski gives his daughter Mary a geometry lesson, and she is too frightened to follow it. A letter from Julie Karágina says that Pierre has inherited everything and is now Count Bezúkhov. It also mentions a plan to marry Mary to Anatole. She writes back that she will accept God’s will.",
        question: "Julie calls Pierre a poor sort of fellow. Mary says he has an excellent heart. From what you have seen of him, who is right?",
        people: {
          Pierre: { updates: "Pierre", role: "Count Bezúkhov’s son. He has inherited the fortune, been made legitimate and become Count Bezúkhov himself.", also: ["Monsieur Pierre", "Count Bezúkhov"], line: "The three princesses have received very little, Prince Vasíli nothing, and it is Monsieur Pierre who has inherited all the property and has besides been recognized as legitimate; so that he is now Count Bezúkhov and possessor of the finest fortune in Russia." },
          "Princess Mary": { updates: "Princess Mary Bolkónskaya", role: "Prince Andrew’s sister, plain and very religious, with beautiful eyes. Her father’s lessons terrify her.", also: ["Princess Mary Bolkónskaya"], line: "Princess Mary went back to her room with the sad, scared expression that rarely left her and which made her plain, sickly face yet plainer." },
          "Mademoiselle Bourienne": { role: "Princess Mary’s companion, smiling and lighthearted in a gloomy house.", line: "“Ah, you are sending off a letter, Princess? I have already dispatched mine. I have written to my poor mother,” said the smiling Mademoiselle Bourienne rapidly, in her pleasant mellow tones and with guttural r’s." },
          "Count Nicholas": { updates: "Nicholas", role: "The Rostóvs’ eldest son. He has left to join the army, and Julie Karágina writes fondly about him.", also: ["Nicholas", "Nicholas Rostóv"] },
          "Prince Nicholas Andréevich": { updates: "Prince Bolkónski", role: "Father of Prince Andrew and Princess Mary, a retired general. He is strict, and every hour has its task.", also: ["Prince Bolkónski", "Prince Nicholas Andréevich Bolkónski"] },
          "Prince Nicholas Andréevich Bolkónski": null,
        },
      },
      26: {
        label: "Book One, Chapter XXVI",
        recap: "Prince Andrew and Lise arrive at Bald Hills. He is leaving for the war, and she is to stay behind, though she is expecting a baby. Lise and Mary, who have met only once before, kiss and cry. After his nap the old prince dresses while his son explains the plans for the war, and seems not to listen.",
        question: "Prince Andrew frowns when Lise and Mary kiss and cry, as if he had heard a false note. Do you hear one?",
        people: {
          Tíkhon: "The old prince’s elderly valet. He won’t wake his master early, not even when Prince Andrew arrives.",
          Lise: { updates: "Lise", role: "Prince Andrew’s wife. He is leaving her at Bald Hills with his father and sister while he goes to the war.", also: ["the little princess", "Princess Bolkónskaya"], line: "“She needs rest,” said Prince Andrew with a frown. “Don’t you, Lise? Take her to your room and I’ll go to Father. How is he? Just the same?”" },
        },
      },
      27: {
        label: "Book One, Chapter XXVII",
        recap: "Dinner is at two o’clock exactly. The old prince gets Lise talking, then turns away from her when she passes on the gossip from town. She is frightened of him. He says that Bonaparte only wins because Russia has no great generals left. Prince Andrew says Bonaparte is a great general all the same, and neither of them changes his mind.",
        question: "The old prince has his architect to dinner to prove that all men are equal. Does anyone at that table seem equal to you?",
        people: { Suvórov: "A great Russian general of the past. The old prince won’t hear a word against him." },
        add: [["Michael Ivánovich", "At dinner the prince usually spoke to the taciturn Michael Ivánovich more often than to anyone else.", "The old prince’s architect, a quiet man. He dines with the family because the prince has decided he should."]],
      },
      28: {
        label: "Book One, Chapter XXVIII",
        recap: "Prince Andrew packs for the war. Mary gives him an icon that their grandfather wore in all his wars, and he tells her that he isn’t happy, and nor is Lise. The old prince gives him a letter for Kutúzov, then shouts at him to go. Lise faints as he says goodbye.",
        question: "“Gone? That’s all right!” says the old prince, and slams the door. How do we know that it isn’t all right?",
        people: { "Countess Zúbova": { role: "An old lady Lise likes to make fun of. Prince Andrew has heard the joke about five times already.", line: "“No, but imagine the old Countess Zúbova, with false curls and her mouth full of false teeth, as if she were trying to cheat old age.... Ha, ha, ha! Mary!”" } },
      },
      // After Book One: second cards for people already met, and cards whose own line is about somebody else.
      30: { label: "Book Two, Chapter II", people: { "Father Kutúzov": null } },
      32: { label: "Book Two, Chapter IV", people: { "Nicholas Rostóv": null } },
      34: { label: "Book Two, Chapter VI", people: { Cossack: null } },
      39: { label: "Book Two, Chapter XI", people: { Hippolyte: null } },
      50: { label: "Book Three, Chapter I", people: { Hélène: null } },
      51: { label: "Book Three, Chapter II", people: { "Nicholas Bolkónski": null } },
      52: { label: "Book Three, Chapter III", people: { "Prince Nicholas": null, "Princess Elizabeth": null } },
      54: { label: "Book Three, Chapter V", people: { Bourienne: null, Marie: null, Amélie: null } },
      58: { label: "Book Three, Chapter IX", people: {
        "Prince Kurágin": null,
        "Captain Prince Andrew": null,
        "Lieutenant Drubetskóy": { updates: "Borís", role: "Borís, Anna Mikháylovna’s son, by rank and surname. Prince Andrew makes a general wait to talk to him.", also: ["Borís"] },
      } },
      63: { label: "Book Three, Chapter XIV", people: { "Emperor Napoleon": null } },
      70: { label: "Book Four, Chapter II", people: { "Count Ilyá": null } },
      84: { label: "Book Four, Chapter XVI", people: { "Monsieur Denísov": null } },
      100: { label: "Book Five, Chapter XVI", people: { "Major Denísov": null } },
      104: { label: "Book Five, Chapter XX", people: { "Lieutenant Count Rostóv": null } },
      126: { label: "Book Six, Chapter XX", people: { "Colonel Berg": null } },
      130: { label: "Book Six, Chapter XXIV", people: { "Mademoiselle Sophie": null } },
      144: { label: "Book Seven, Chapter XII", people: { "Miss Sónya": null } },
      147: { label: "Book Eight, Chapter II", people: { Frenchwoman: null } },
      151: { label: "Book Eight, Chapter VI", people: { "Márya Dmítrievna Akhrosímova": null } },
      153: { label: "Book Eight, Chapter VIII", people: { "Count Pierre": null } },
      136: { label: "Book Seven, Chapter IV", people: { "Count Peter": null } },
      166: { label: "Book Eight, Chapter XXI", people: { "Monsieur Kurágin": null } },
      167: { label: "Book Eight, Chapter XXII", people: { "Count Peter Kirílovich": null } },
      187: { label: "Book Nine, Chapter XX", people: { "Count Peter Kirílych": null } },
      192: { label: "Book Ten, Chapter II", people: { "Michael Ivánovich": null } },
      196: { label: "Book Ten, Chapter VI", people: { "Prince Kutúzov": null, "Count Kutúzov": null } },
      205: { label: "Book Ten, Chapter XV", people: { "Lieutenant Colonel Denísov": null } },
      212: { label: "Book Ten, Chapter XXII", people: { "Prince Drubetskóy": null } },
      251: { label: "Book Eleven, Chapter XXII", people: { "Count Ilyá Andréevich Rostóv": null } },
      265: { label: "Book Twelve, Chapter II", people: { "Prince Michael Ilariónovich": null } },
      270: { label: "Book Twelve, Chapter VII", people: { "Prince Andrew Nikoláevich": null } },
      346: { label: "First Epilogue, Chapter IX", people: { "General Vasíli Dmítrich Denísov": null } },
      349: { label: "First Epilogue, Chapter XII", people: { Másha: null, "Uncle Pierre": null } },
      352: { label: "First Epilogue, Chapter XV", people: { Papa: null } },
    },
  },
};

/** Match by edition, position, printed heading AND name. Stop the build on drift instead of
 * silently attaching an explanation to the wrong part of a book. */
export function applyReview(book: Book): Book {
  const review = reviews[book.pg];
  if (!review) {
    if (chapterNotes[book.pg]) throw new Error(book.slug + ": missing edition review");
    return book;
  }
  const chapters = new Map(book.cast.map(section => [section.chapter, section]));
  for (const [key, stop] of Object.entries(review.stops)) {
    const chapter = Number(key);
    const source = chapters.get(chapter);
    const where = book.slug + " / " + stop.label;
    if (!source || source.label !== stop.label) throw new Error(where + ": check the reviewed chapter");
    const edits = new Map(Object.entries(stop.people ?? {}));
    const people: Person[] = [];
    for (const person of source.people) {
      const edit = edits.get(person.name);
      edits.delete(person.name);
      if (edit === null) continue;
      if (edit === undefined) people.push(person);
      else if (typeof edit === "string") people.push({ ...person, role: edit });
      else people.push({ ...person, ...edit, ...(edit.line ? { from: chapter, from_label: stop.label } : {}) });
    }
    // The extractor missed this person here: a replacement that brings its own line stands on it.
    for (const [name, edit] of edits) {
      if (!edit || typeof edit === "string" || !edit.updates || !edit.line) continue;
      people.push({ name, also: [], ...edit, line: edit.line, from: chapter, from_label: stop.label });
      edits.delete(name);
    }
    if (edits.size) throw new Error(where + ": missing " + [...edits.keys()].join(", "));
    for (const [name, line, role, ...also] of stop.add ?? []) {
      if (people.some(p => p.name === name)) throw new Error(where + ": duplicate " + name);
      people.push({ name, line, role, also, from: chapter, from_label: stop.label });
    }
    let mentions = source.mentions;
    for (const [name, card] of Object.entries(stop.mentions ?? {})) {
      if (!mentions?.includes(name)) throw new Error(where + ": no repeated name " + name);
      mentions = [...new Set(mentions.flatMap(m => m === name ? card ?? [] : m))];
    }
    if (stop.again) mentions = [...new Set([...(mentions ?? []), ...stop.again])];
    chapters.set(chapter, { ...source, people, ...(mentions ? { mentions } : {}), recap: stop.recap, question: stop.question });
  }
  const notes = new Map(Object.entries(chapterNotes[book.pg] ?? {}));
  for (const section of chapters.values()) {
    const note = notes.get(section.label);
    if (!note) continue;
    if (section.recap) throw new Error(book.slug + ": two recaps for " + section.label);
    chapters.set(section.chapter, { ...section, recap: note[0], question: note[1] });
    notes.delete(section.label);
  }
  if (notes.size) throw new Error(book.slug + ": missing stops " + [...notes.keys()].join(", "));
  // Carry earlier spellings forward into search, never later spellings back.
  const active = new Map<string, Person>();
  for (const section of chapters.values()) {
    for (const name of review.stops[section.chapter]?.again ?? []) {
      if (!active.has(name)) throw new Error(book.slug + " / " + section.label + ": no earlier card for " + name);
    }
    for (const person of section.people) {
      if (person.updates) {
        const earlier = active.get(person.updates);
        if (!earlier) throw new Error(book.slug + ": missing earlier card for " + person.name);
        person.earlierNames = [earlier.name, ...earlier.also, ...(earlier.earlierNames ?? [])];
        active.delete(person.updates);
      }
      active.set(person.name, person);
    }
  }
  return { ...book, cast: [...chapters.values()], intro: review.description, note: review.note };
}
