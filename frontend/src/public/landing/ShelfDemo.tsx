const CLASSICS = [
  ["Pride and Prejudice", "pride-and-prejudice", 1342],
  ["Frankenstein", "frankenstein", 84],
  ["The Great Gatsby", "the-great-gatsby", 64317],
  ["Alice’s Adventures in Wonderland", "alices-adventures-in-wonderland", 11],
  ["Dracula", "dracula", 345],
  ["Jane Eyre", "jane-eyre", 1260],
  ["Moby Dick", "moby-dick", 2701],
  ["The Picture of Dorian Gray", "the-picture-of-dorian-gray", 174],
] as const;

export function ShelfDemo() {
  return (
    <section className="lp-library" aria-labelledby="lp-library-title">
      <div>
        <h2 id="lp-library-title">Pick a free classic</h2>
        <a href="/library">Browse the library <span aria-hidden="true">→</span></a>
      </div>
      <ul className="lp-shelf">
        {CLASSICS.map(([title, slug, cover]) => (
          <li key={slug}>
            <a href={`/library/${slug}`}>
              <img width="120" height="180" loading="lazy" src={`/book-covers/${cover}.webp`} alt={title} />
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}
