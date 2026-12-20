/** A closed reading sample, shared by the web and native clients. Jane Austen,
 * Pride and Prejudice, George Allen edition digitized as Gutenberg 1342
 * (https://www.gutenberg.org/cache/epub/1342/pg1342.txt, September 2026).
 * Prose only. Line wrapping and emphasis removed. The last word of each page
 * is the bookmark, so even the context around a highlight must precede it. */
export type SampleScene = { chapter: number; text: string; highlight: string };
export type SampleQuestion = { question: string; answer: string; scene?: SampleScene };
export type SamplePerson = {
  name: string;
  note: string;
  scene: SampleScene;
  links: { name: string; relation: string }[];
};

const meeting: SampleScene = {
  chapter: 3,
  text: "Mr. Bingley was good-looking and gentlemanlike: he had a pleasant countenance, and easy, unaffected manners. His sisters were fine women, with an air of decided fashion. His brother-in-law, Mr. Hurst, merely looked the gentleman; but his friend Mr. Darcy soon drew the attention of the room by his fine, tall person, handsome features, noble mien, and the report, which was in general circulation within five minutes after his entrance, of his having ten thousand a year.",
  highlight: "his friend Mr. Darcy soon drew the attention of the room",
};
const slight: SampleScene = {
  chapter: 3,
  text: "“Which do you mean?” and turning round, he looked for a moment at Elizabeth, till, catching her eye, he withdrew his own, and coldly said, “She is tolerable: but not handsome enough to tempt me; and I am in no humour at present to give consequence to young ladies who are slighted by other men. You had better return to your partner and enjoy her smiles, for you are wasting your time with me.”\n\nMr. Bingley followed his advice. Mr. Darcy walked off; and Elizabeth remained with no very cordial feelings towards him. She told the story, however, with great spirit among her friends; for she had a lively, playful disposition, which delighted in anything ridiculous.",
  highlight: "She is tolerable: but not handsome enough to tempt me",
};
const dances: SampleScene = {
  chapter: 3,
  text: "The evening altogether passed off pleasantly to the whole family. Mrs. Bennet had seen her eldest daughter much admired by the Netherfield party. Mr. Bingley had danced with her twice, and she had been distinguished by his sisters. Jane was as much gratified by this as her mother could be, though in a quieter way. Elizabeth felt Jane’s pleasure.",
  highlight: "Mr. Bingley had danced with her twice",
};
const teasing: SampleScene = {
  chapter: 5,
  text: "“My overhearings were more to the purpose than yours, Eliza,” said Charlotte. “Mr. Darcy is not so well worth listening to as his friend, is he? Poor Eliza! to be only just tolerable.”",
  highlight: "“My overhearings were more to the purpose than yours, Eliza,” said Charlotte.",
};
const change: SampleScene = {
  chapter: 6,
  text: "Of this she was perfectly unaware: to her he was only the man who made himself agreeable nowhere, and who had not thought her handsome enough to dance with.\n\nHe began to wish to know more of her; and, as a step towards conversing with her himself, attended to her conversation with others. His doing so drew her notice. It was at Sir William Lucas’s, where a large party were assembled.\n\n“What does Mr. Darcy mean,” said she to Charlotte, “by listening to my conversation with Colonel Forster?”",
  highlight: "He began to wish to know more of her",
};

const darcy = "Mr. Darcy";
const elizabeth = "Elizabeth Bennet";
const bingley = "Mr. Bingley";
const jane = "Jane Bennet";
const charlotte = "Charlotte Lucas";

export function sampleAt(chapter: 3 | 6) {
  const later = chapter === 6;
  const people: SamplePerson[] = [
    {
      name: darcy,
      note: later
        ? "Bingley’s friend from the ball. Now he wants to know Elizabeth better. She hasn’t guessed."
        : "Bingley’s friend. Tall, handsome, rumoured to have ten thousand a year. The room admired him. His manners soon changed that.",
      scene: meeting,
      links: [
        { name: elizabeth, relation: later ? "Wants to know her better" : "Slighted her at the ball" },
        { name: bingley, relation: "Friends" },
      ],
    },
    {
      name: elizabeth,
      note: later ? "Lizzy to her family. She’s noticed Darcy listening in on her conversations and wonders what he’s up to."
        : "Lizzy to her family. She heard Darcy’s insult and turned it into a good story for her friends.",
      scene: later ? change : slight,
      links: [
        { name: darcy, relation: later ? "Caught him listening" : "Overheard his insult" },
        { name: jane, relation: "Sisters" },
        ...(later ? [{ name: charlotte, relation: "Close friends" }] : []),
      ],
    },
    {
      name: bingley, scene: dances,
      note: "The new neighbour at Netherfield. He danced every dance and thought the ball ended too soon.",
      links: [{ name: darcy, relation: "Friends" }, { name: jane, relation: "Danced twice together" }],
    },
    {
      name: jane, scene: dances,
      note: later ? "The eldest Bennet sister. Elizabeth can see how much Jane likes Bingley. Charlotte wonders if he can."
        : "The eldest Bennet sister. Just as delighted as her mother about those two dances, but much quieter about it.",
      links: [{ name: elizabeth, relation: "Sisters" }, { name: bingley, relation: "Danced twice together" }],
    },
  ];
  if (later) people.push({
    name: charlotte, scene: teasing,
    note: "Elizabeth’s friend and neighbour. She thinks Jane should give Bingley a little more encouragement.",
    links: [{ name: elizabeth, relation: "Close friends" }],
  });
  const questions: SampleQuestion[] = [
    {
      question: "What does Darcy think of Elizabeth?",
      answer: later ? "Quite a change! Now he wants to know her better. She’s noticed him listening, but hasn’t guessed why."
        : "Hardly a compliment. When Bingley suggested a dance, Darcy took one look and decided she was only “tolerable”. Elizabeth heard him.",
      scene: later ? change : slight,
    },
    later ? {
      question: "Who knows what Elizabeth heard?",
      answer: "Charlotte Lucas certainly does. She teased Elizabeth about that very word, “tolerable”, the morning after the ball.",
      scene: teasing,
    } : {
      question: "Why is Mrs. Bennet so pleased?",
      answer: "Bingley asked Jane to dance twice. Twice! Mrs. Bennet has already told her husband all about it.",
      scene: dances,
    },
    {
      question: "How does it end?",
      answer: later ? "I’m only at Chapter VI with you. Let’s leave the last page a surprise."
        : "My bookmark’s right beside yours in Chapter III. Move it to VI and ask me about Darcy again.",
    },
  ];
  return {
    name: darcy, people, questions,
    page: later
      ? "Mr. Darcy, with grave propriety, requested to be allowed the honour of her hand, but in vain. Elizabeth was determined; nor did Sir William at all shake her purpose by his attempt at persuasion."
      : "Here she was interrupted again. Mr. Bennet protested against any description of finery. She was therefore obliged to seek another branch of the subject, and related, with much bitterness of spirit, and some exaggeration, the shocking rudeness of Mr. Darcy.",
    quick: later
      ? "Remember how Darcy wouldn’t dance with Elizabeth? Now he’s asking her, and she’s the one saying no. She still has no idea how much his opinion of her has changed."
      : "The Bennets are home from the ball. Bingley danced twice with Jane, but Darcy dismissed Elizabeth within earshot. Mrs. Bennet has just got to that part of the story.",
    full: [
      "A wealthy bachelor has taken Netherfield. Mrs. Bennet hopes one of her daughters will marry him. Her husband pays the new neighbour a visit before letting on to his family.",
      "At the ball, Mr. Bingley dances twice with Jane Bennet. His friend Darcy refuses to be introduced to Elizabeth. She overhears his unflattering verdict and tells her friends the story with relish.",
      ...(later ? [
        "Jane admits to Elizabeth how much she admires Bingley. Their neighbour Charlotte thinks Jane might keep her feelings so well hidden that Bingley misses them too.",
        "At Sir William’s, Elizabeth catches Darcy listening to her conversation. He wants to know her better. She still remembers the slight. This time he asks her to dance, and she refuses.",
      ] : ["Back at Longbourn, Mrs. Bennet reports every dance to her husband. He’s had enough of partners and dresses, so she turns to the subject of Darcy’s manners."]),
    ],
  };
}
