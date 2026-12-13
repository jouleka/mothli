/** Reviewed against the matching Project Gutenberg edition, at the END of the named section.
 * Keep these edits outside classics/ so a catalogue rebuild cannot overwrite them. A note or
 * alias must be true at its own stop, even if an earlier card refers to the same person. */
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
};

type Review = {
  description: string;
  stops: Record<number, Stop>;
};

const reviews: Record<number, Review> = {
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
    description: "Lost track of the Bennets? Pick your chapter in Pride and Prejudice to check names and relationships. Try the opening recaps or read the novel free.",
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
    description: "Whose diary are you reading? Follow Dracula’s journals and letters by chapter, with a cast guide, opening recaps and questions for your book club.",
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
    description: "Meet Hester Prynne and the crowd around the scaffold in The Scarlet Letter. Check names, early chapter recaps and discussion questions as you read.",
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
    description: "Meet Nora, Torvald, Mrs Linde and the visitors to the Helmer home in Act I of A Doll’s House. Includes a first-act recap and a discussion question.",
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
    description: "Meet the flower seller, the note taker and the people sheltering in Covent Garden. Follow the names in Pygmalion by act with a question for each opening act.",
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
    description: "Follow Utterson’s investigation in Dr Jekyll and Mr Hyde. Check the cast, the story of the door and the terms of the will without reading ahead.",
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
    description: "Keep the residents of King’s Abbot straight in The Murder of Roger Ackroyd. Look up a name and revisit the opening clues without revealing the solution.",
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
};

/** Match by edition, position, printed heading AND name. Stop the build on drift instead of
 * silently attaching an explanation to the wrong part of a book. */
export function applyReview(book: Book): Book {
  const review = reviews[book.pg];
  if (!review) return book;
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
    if (edits.size) throw new Error(where + ": missing " + [...edits.keys()].join(", "));
    for (const [name, line, role, ...also] of stop.add ?? []) {
      if (people.some(p => p.name === name)) throw new Error(where + ": duplicate " + name);
      people.push({ name, line, role, also, from: chapter, from_label: stop.label });
    }
    if (!people.length && !stop.recap) chapters.delete(chapter);
    else chapters.set(chapter, { ...source, people, recap: stop.recap, question: stop.question });
  }
  // Carry earlier spellings forward into search, never later spellings back.
  const active = new Map<string, Person>();
  for (const section of chapters.values()) {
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
  return { ...book, cast: [...chapters.values()], intro: review.description };
}
