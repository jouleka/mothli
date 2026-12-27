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
};

type Review = {
  description: string;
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
    if (edits.size) throw new Error(where + ": missing " + [...edits.keys()].join(", "));
    for (const [name, line, role, ...also] of stop.add ?? []) {
      if (people.some(p => p.name === name)) throw new Error(where + ": duplicate " + name);
      people.push({ name, line, role, also, from: chapter, from_label: stop.label });
    }
    chapters.set(chapter, { ...source, people, recap: stop.recap, question: stop.question });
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
