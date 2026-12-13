import { BOOKS, bookPath } from "../library/model";
import { Part } from "./GuidePage";
import type { Guide } from "./model";

type Portrait = [pg: number, slug: string, name: string, opening: string, prompt: string,
  ...moments: [chapter: number, note: string][]];

// The opening and card can circulate on their own. Keep discoveries inside the dated folds.
const portraits: Portrait[] = [
  [1342, "elizabeth-bennet", "Elizabeth Bennet",
    "Lizzy to her family, Elizabeth has a quick answer for almost everything. Listen for the moments when she tells a story twice, once to herself and once to a friend.",
    "Would you rather be the subject of a joke by Elizabeth or the first person she tells it to?",
    [3, "At the assembly Elizabeth hears Darcy dismiss her. She retells the slight with great spirit. Making her friends laugh gives her the last word in a conversation she was never invited to join."],
    [16, "Wickham offers Elizabeth a much better story about Darcy. Try separating the facts she has witnessed from the ones she accepts because Wickham is so agreeable."],
    [36, "Watch the pace of her second reading of the letter. She stops to test individual claims against things she remembers. Her gift for noticing absurdities has finally found a subject close to home."]],
  [1342, "mr-darcy", "Mr. Darcy",
    "Fitzwilliam Darcy arrives in Meryton as Mr. Bingley’s friend. He has two audiences at the ball, the people he speaks to and the people close enough to overhear.",
    "How much of a first impression would you trust if it came from an overheard conversation?",
    [3, "The room learns Darcy’s income before it knows his manners. By the end of the evening even that impressive figure cannot rescue his reputation."],
    [6, "Darcy studies Elizabeth’s eyes and listens in on her conversations. She notices the attention but reads it as criticism. Both have good reason to think the other is inspecting them."],
    [34, "Darcy thinks the difficulties he has overcome prove the strength of his affection. Hear the same speech from Elizabeth’s seat and it sounds remarkably like a list of objections to her family."]],
  [64317, "jay-gatsby", "Jay Gatsby",
    "Gatsby is Nick Carraway’s neighbour in West Egg. Try keeping two lists, one for things Nick sees Gatsby do and another for things guests say he has done.",
    "If someone threw a party enormous enough for strangers to wander in, how would you find the host?",
    [1, "Nick considers calling out to the figure on the lawn. Instead he follows the direction of the man’s arms. Our introduction to Gatsby ends with a distant green light and no words exchanged."],
    [3, "Nick talks to a stranger about the war before realising that he has found his host. Compare how ordinary their conversation sounds with the extraordinary gossip at the tables."],
    [5, "Gatsby’s great advantage ought to be his house. At tea in Nick’s small cottage a nearly toppled clock matters far more. The tour of the mansion begins only after the awkward part is over."]],
  [64317, "daisy-buchanan", "Daisy Buchanan",
    "Daisy is Nick’s cousin in East Egg. Nick keeps trying to describe the sound of her voice. Try writing down only the words she says and see what gets lost.",
    "When you remember a magnetic person, do you remember their words or how they sounded?",
    [1, "Daisy tells Nick what she wished for her daughter at birth. He is moved, then suspicious of the way she watches for his reaction. Notice how few lines separate those two responses."],
    [4, "Jordan supplies an earlier picture of Daisy, sitting in a white roadster. Her story reaches us through Nick, and the young Daisy in the car never gets to correct either narrator."],
    [5, "When Gatsby displays the shirts, Daisy buries her face in them. The shirts explain the tears in her own account. What would you have to assume to give a different explanation?"]],
  [64317, "nick-carraway", "Nick Carraway",
    "Nick tells the story of a summer he spent in New York. He opens with advice from his father about judging people. Mark the first adjective that sounds like a verdict.",
    "Who would you trust to tell your story if you could never interrupt them?",
    [1, "Nick says his habit of reserving judgement encourages confidences. Before introducing his neighbours he makes a striking exception for Gatsby, telling us how the memory feels before we know what happened."],
    [2, "At the apartment party Nick imagines watching the windows from the street. The fantasy gives him an observer’s distance even as he stays in the room and keeps drinking."],
    [3, "Nick ends by certifying his own honesty. Read back a few lines to the unfinished business of his correspondence at home. Would the recipient agree with his assessment?"]],
  [345, "mina-murray", "Mina Murray",
    "Mina is the person Jonathan Harker writes reminders for on his journey. Follow the pens, shorthand and machines in her story to see what they let her do.",
    "Which part of an ordinary travel diary would tell you most about the person waiting at home?",
    [5, "Mina tells Lucy she is practising shorthand and typing so she can work alongside Jonathan. She also wants to imitate newspaper interviewers. Her private ambitions already have a public model."],
    [9, "Jonathan entrusts his notebook to Mina. She wraps and seals it, turning a record that could satisfy her curiosity into a promise about when she will read it."],
    [17, "Mina listens to Seward’s cylinders and offers him a typed record. The words will be easier to share once the anguish audible in his voice has been left behind."]],
  [345, "count-dracula", "Count Dracula",
    "The Count is Jonathan Harker’s client in Transylvania. Before you decide how to read him, consider the rules a guest is expected to follow in a stranger’s house.",
    "What is the smallest thing a host could do to make you want to leave?",
    [2, "The Count carries luggage, lays out food and spends hours in conversation. The care is lavish. The absence of anyone else to do these jobs gradually gives it a second meaning."],
    [3, "The Count speaks of his ancestors’ battles as if he had been there. Jonathan is wary of asking too much, so the odd effect of that first-person plural goes unchallenged."],
    [4, "The dates the Count dictates for three letters give Jonathan something more chilling than a locked door. He can calculate how long his host expects him to remain useful."]],
  [345, "jonathan-harker", "Jonathan Harker",
    "Jonathan is travelling on legal business. His journal begins with the practical concerns of someone who expects to make a perfectly ordinary return trip.",
    "When a journey starts to feel wrong, what detail would make you turn back?",
    [1, "Jonathan records the trains, the food and even words he cannot understand. Looking them up in a dictionary gives him a vocabulary for a danger he is still reluctant to take seriously."],
    [2, "Working through a property transaction restores a familiar relationship between professional and client. Exploring the castle gives Jonathan a different description of his position, prisoner."],
    [3, "Jonathan risks sleeping in another part of the castle. Afterwards he tries to decide what really happened by checking small physical details, much as he once checked timetables."]],
  [84, "victor-frankenstein", "Victor Frankenstein",
    "Victor’s story comes to us through an explorer’s letters. Listen for the audience he has chosen. What sort of listener would take a warning about ambition seriously?",
    "Would a warning about an adventure make you less curious about it?",
    [4, "Walton is delighted by the stranger who understands his hunger for discovery. The stranger hears the resemblance too, and that gives him a reason to tell Walton his history."],
    [6, "Victor remembers finding Cornelius Agrippa. His father’s casual dismissal leaves him more curious, and Victor imagines a different future if someone had taken the trouble to explain."],
    [9, "The bright features Victor selected separately look dreadful to him together. Listen to how quickly the language of careful workmanship gives way to the language of escape."]],
  [25344, "hester-prynne", "Hester Prynne",
    "Hester is the woman the crowd outside the prison has gathered to see. Watch who gets to interpret her clothes and who actually made them.",
    "If everyone had to wear the same symbol, how would you make yours unmistakably your own?",
    [2, "The letter is meant to make Hester easy to read. The embroidery complicates that plan. Some onlookers are outraged that she has used a punishment to display her skill."],
    [5, "The same society that excludes Hester wants her needlework at its grandest ceremonies. The one striking exception is the bridal veil. Where does the town draw its line?"],
    [13, "Neighbours begin to read the A as Able. Notice that the power to assign its meaning still seems to belong to the people who pass her on the street."]],
  [11, "alice-in-wonderland", "Alice",
    "Alice is sitting beside her sister when a rabbit goes by. Try keeping score of the things she finds perfectly reasonable and the things she finds ridiculous.",
    "What would a talking animal have to do to make you follow it?",
    [1, "During the long fall Alice rehearses the geography she might need when she lands. There is nobody to impress, yet she is still worried about using the right words."],
    [2, "Alice tests whether she is still herself by reciting lessons. The answers come out wrong. Her next concern is whose home and toys she might have to accept instead."],
    [5, "The Caterpillar’s simple question about identity is harder than a school exercise. Alice tries to explain by imagining what changes might feel like to a creature due to become a butterfly."]],
  [1661, "sherlock-holmes", "Sherlock Holmes",
    "Holmes is the detective at Baker Street. Watson is the friend who gets to decide when we hear the explanation. Watch for the detail Watson describes and then leaves alone.",
    "If you described your front door from memory, what would a detective notice that you missed?",
    [1, "Holmes uses the staircase to distinguish seeing from observing. Later he has to reckon with someone who can observe his own habits well enough to turn the lesson around."],
    [2, "An extraordinary advertisement catches the eye. Holmes spends a surprising amount of energy inspecting a pavement and a pair of knees. Try reconstructing the problem from those observations alone."],
    [3, "Holmes reads a visitor’s clothes for signs of her work. His confidence about what she does contrasts with his reluctance to tell her everything he concludes about her case."]],
  [1524, "hamlet", "Prince Hamlet",
    "Hamlet is the son of Denmark’s late king. The court has a timetable for mourning. Try listening for the gap between what Hamlet will say in public and what he says alone.",
    "What could an actor do in silence to show a whole room that a celebration is premature?",
    [2, "The king calls Hamlet both cousin and son. Hamlet’s aside plays with kinship before he answers anyone directly. The audience gets a private channel almost as soon as he appears."],
    [5, "Hamlet asks his friends to keep silent even if he begins behaving strangely. This gives a spectator a difficult job. How much of any later oddness will count as evidence?"],
    [7, "A visiting player can summon tears for Hecuba. Hamlet uses the performance to accuse himself of inaction, then finds a practical use for the players in testing a story."]],
  [24022, "ebenezer-scrooge", "Ebenezer Scrooge",
    "Scrooge is a London businessman who keeps a close eye on the cost of a fire. Try tracking the things other people offer him without naming a price.",
    "What is the cheapest invitation someone could give you that would still make your week?",
    [1, "Scrooge’s nephew offers dinner and receives a lecture on the economics of Christmas. His good humour survives each refusal, which makes the uncle’s irritation look like very hard work."],
    [2, "The sight of Fezziwig’s party makes Scrooge defend the power of an employer to give pleasure at little expense. For a moment he sounds like someone arguing with his earlier self."],
    [3, "Scrooge asks about Tiny Tim and hears his own language about surplus population repeated back. An abstract argument sounds different when the child has a seat at the table."]],
  [69087, "hercule-poirot", "Hercule Poirot",
    "In The Murder of Roger Ackroyd, try watching how the village collects information before the detective gets to work. Who has a good reason to tell a stranger the truth?",
    "Would your neighbours learn more from your front garden or your dinner guests?",
    [3, "A vegetable comes over the wall before a proper introduction. The neighbour’s gardening troubles make it remarkably easy for the doctor to discuss retirement and old friends."],
    [7, "Flora wants an investigation despite the discomfort it might cause. Poirot takes care to establish that his client really wants an answer before accepting the case."],
    [8, "Poirot’s interest in a chair seems out of proportion to its importance. Draw the room twice, with the chair in each reported position, and compare what a visitor could see."]],
];

export const characterLinks = (pg: number) => portraits.filter(p => p[0] === pg)
  .map(([, slug, name]) => ({ name, path: "/guides/" + slug + "-character-guide" }));

export const CHARACTERS: Guide[] = portraits.map(([pg, slug, name, opening, prompt, ...moments]) => {
  const book = BOOKS.find(b => b.pg === pg)!;
  const path = "/guides/" + slug + "-character-guide";
  const related = characterLinks(pg).filter(p => p.path !== path).map(p => p.path);
  const stops = moments.map(([chapter, note]) => {
    const stop = book.cast.find(s => s.chapter === chapter);
    if (!stop) throw new Error("Missing stop for " + slug);
    return { label: stop.label, note };
  });
  return {
    path, section: "guides", updated: "2026-12-14",
    title: name + " in " + book.short,
    searchTitle: name + " Character Guide | " + (pg === 1661 ? "Baker Street" : book.short),
    description: "Who is " + name + " in " + book.short + "? Open three close readings as you go, with a spoiler-free question for your book club.",
    lede: opening,
    body: () => <>
      <Part title="Three moments to watch">
        <p>Open a note only after finishing that section of <a href={bookPath(book)}>{book.short}</a> by {book.author}. The numbering follows <a href={"https://www.gutenberg.org/ebooks/" + pg}>Project Gutenberg edition {pg}</a>.</p>
        <div className="gd-sample gd-sample-prompts">{stops.map(({ label, note }) =>
          <details key={label}><summary>After {label}</summary><p data-nosnippet="">{note}</p></details>
        )}</div>
      </Part>
      <Part title="Take this to your book club">
        <p>{prompt}</p>
        <button type="button" className="gd-action" data-card={name} data-book={book.short} data-prompt={prompt} hidden>Save character card</button>
      </Part>
      <Part title="Keep your place">
        <p>Return to <a href={bookPath(book)}>the full cast of {book.short}</a>. Choose the last section you finished to look up another name or revisit the text.</p>
      </Part>
    </>,
    related: [...related, "/guides/character-list-without-spoilers", "/guides/free-book-finder"].slice(0, 3),
  };
});
