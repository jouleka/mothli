import { BOOKS, bookPath, readHref } from "../library/model";
import { Part } from "./GuidePage";
import type { Guide } from "./model";
import data from "./war-and-peace.json";

const book = BOOKS.find((found) => found.pg === 2600)!;
const FAMILIES = { r: "Rostóvs", b: "Bolkónskis", k: "Kurágins", "": "Everyone else" };
/** The same parts under the names most other editions give them. */
const VOLUMES = [["One", 3], ["Two", 5], ["Three", 3], ["Four", 4]].flatMap(([volume, parts]) =>
  Array.from({ length: Number(parts) }, (_, i) => `Volume ${volume}, Part ${["One", "Two", "Three", "Four", "Five"][i]}`));
const named = (who: string) => data.people.find(({ name }) => name === who)!.days.length;
const total = data.books.reduce((sum, part) => sum + part.words.length, 0);

/** Chapter 1 is 1 January 2027, a year of 365 days. */
export const dateOf = (chapter: number) =>
  new Date(Date.UTC(2027, 0, chapter)).toLocaleDateString("en-GB", { day: "numeric", month: "long", timeZone: "UTC" });

const schedule = data.books.map(({ name, words }, i) => {
  const first = 1 + data.books.slice(0, i).reduce((sum, part) => sum + part.words.length, 0);
  return { name, other: VOLUMES[i] ?? "Epilogue, Part " + (i === 15 ? "One" : "Two"), first, chapters: words.length,
    minutes: Math.round(words.reduce((sum, count) => sum + count, 0) / words.length / 250) };
});

export const WAR_CARD = {
  path: "/war-and-peace-card.png",
  width: 1200,
  height: 630,
  alt: "War and Peace, one chapter a day. A row of marks for each person, one for every chapter that names them.",
};

export const WAR_AND_PEACE: Guide = {
  path: "/guides/war-and-peace-one-chapter-a-day",
  section: "guides",
  title: "War and Peace, one chapter a day",
  searchTitle: "War and Peace, One Chapter a Day: 365-Day Schedule",
  description: "War and Peace has 365 chapters. Read one a day from 1 January, and see who you have met so far and how long ago, with nothing from later chapters.",
  lede: "War and Peace has 365 chapters. Start on 1 January, read one a day, and you finish on 31 December. The hard part is remembering who everybody is.",
  updated: "2026-12-27",
  body: () => <>
    <Part title="Who have you met so far?">
      <p>Set the slider to the last chapter you finished. You’ll see the people you have met, the chapters that name them, and how long ago that was. Nothing from later chapters is shown.</p>
      <div className="gd-cast" data-met data-books={JSON.stringify(data.books.map(({ name, words }) => [name, ...words]))} hidden>
        <p className="gd-cast-place"><strong data-place /><span data-day /></p>
        <div className="gd-cast-pick">
          <button type="button" className="gd-action" data-step="-1" aria-label="One chapter back">−</button>
          <input type="range" min={1} max={total} defaultValue={1} aria-label="Last chapter you finished" />
          <button type="button" className="gd-action" data-step="1" aria-label="One chapter on">+</button>
        </div>
        <ul className="gd-cast-key" aria-label="Families">
          {Object.entries(FAMILIES).map(([key, name]) => <li key={key} data-family={key}>{name}</li>)}
        </ul>
        <div className="gd-cast-row gd-cast-head" aria-hidden="true"><span /><span data-months /><span>Last named</span></div>
        <ol>
          {data.people.map(({ name, family, days }) => (
            <li key={name} className="gd-cast-row" data-family={family} data-days={days.join(" ")} hidden><span>{name}</span><span data-marks /><span data-last /></li>
          ))}
        </ol>
        <p className="gd-cast-read" data-read>Point at a mark, or tap it, to see the chapter.</p>
        <p>
          <button type="button" className="gd-action" data-today hidden>Go to today’s chapter</button>
          <button type="button" className="gd-action" data-save>Save as a picture</button>
          <button type="button" className="gd-action" data-play>Play to the end</button>
        </p>
        <p className="pp-quiet">“Play to the end” runs through all 365 chapters. It shows only names, but it does show when somebody stops being mentioned.</p>
      </div>
      <p>
        Forgotten who somebody is? <a href={bookPath(book)}>Look them up in the who’s who</a>. Choose your chapter there too, and it stops at that chapter.
        It has a recap and a book club question for every chapter of Book One. You can <a href={readHref(book)}>read the whole novel free in Mothli</a>.
      </p>
    </Part>
    <Part title="The schedule for 2027">
      <div className="gd-table-wrap">
        <table className="gd-table gd-table--stack">
          <thead><tr><th scope="col">Part</th><th scope="col">Starts</th><th scope="col">Chapters</th><th scope="col">Time a day</th></tr></thead>
          <tbody>
            {schedule.map(({ name, other, first, chapters, minutes }) => (
              <tr key={name}>
                <th scope="row">{name}<br /><span className="pp-quiet">{other}</span></th>
                <td data-label="Starts">{dateOf(first)}</td>
                <td data-label="Chapters">{chapters}</td>
                <td data-label="Time a day">about {minutes} minutes</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Part>
    <Part title="If your copy has 361 chapters">
      <p>
        We use the translation by Louise and Aylmer Maude on Project Gutenberg, which has 365 chapters. Many other editions have 361. The words are all there,
        but a few chapters are divided in different places. Part One has 25 chapters in those editions and 28 here. Volume Two, Part Two has 21 there and 22 here.
      </p>
      <p>So the two are never more than four chapters apart. Start each part on its date in the schedule, and you’ll have four days to spare.</p>
    </Part>
    <Part title="How we made the picture">
      <p>
        A program looked for the names of 44 people in every chapter. A name like “the old count” counts when it’s clear who is meant. A plain “the count” or “he”
        doesn’t. Some names belong to more than one person, so AI checked those passages, and we corrected the list.
      </p>
      <p>
        By our count, Pierre is named in {named("Pierre")} of the 365 chapters, Prince Andrew in {named("Prince Andrew")} and Napoleon in {named("Napoleon")}. One person is missing for 172 chapters in a row
        and then comes back.
      </p>
    </Part>
  </>,
  faq: [
    {
      question: "How long does a chapter of War and Peace take to read?",
      answer: "About six minutes on average, at 250 words a minute. The longest chapter in this translation has about 4,000 words, or 16 minutes. The shortest takes less than a minute.",
    },
    {
      question: "Can I start later than 1 January?",
      answer: "Yes. The dates only help if you want to finish with the year. Start any day, and use the chapter number on the slider instead of the date.",
    },
  ],
  related: ["/guides/reading-plan-calculator", "/guides/character-list-without-spoilers", "/guides/get-back-into-a-book"],
};
