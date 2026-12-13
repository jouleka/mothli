/* Search locally. Download the catalogue only on the finder page. */
(async function () {
  const root = document.querySelector("[data-picker]");
  if (!root) return;
  const find = selector => root.querySelector(selector);
  const genre = find("[data-genre]");
  const search = find("input");
  const minutes = find("[data-minutes]");
  const nights = find("[data-nights]");
  const list = find("ul");
  const more = find("[data-more]");
  const random = find("[data-random]");
  const status = find("[role=status]");
  const fold = s => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  let data;
  try {
    const response = await fetch("/classic-finder.json");
    if (!response.ok) return;
    data = await response.json();
  } catch { return; }
  const books = data.books.map(([id, title, author, time, genres, slug]) =>
    ({ id, title, author, time, genres, slug, index: fold(title + " " + author) }));
  for (const [key, name] of Object.entries(data.genres)) {
    if (books.some(b => b.genres.includes(key))) genre.add(new Option(name, key));
  }
  const length = b => Math.ceil(b.time / Number(minutes.value));
  let matches = [], last;
  function show(rows, append = false) {
    if (!append) list.replaceChildren();
    for (const book of rows) {
      const item = document.createElement("li");
      const link = document.createElement("a");
      const count = length(book);
      const plan = document.createElement("span");
      plan.textContent = book.author + " · " + count + (count === 1 ? " night" : " nights");
      const query = new URLSearchParams({library: "1", q: book.title.split(/\s+/).slice(0, 8).join(" ")});
      link.href = book.slug ? "/library/" + book.slug : "/?" + query;
      link.textContent = book.title;
      const source = document.createElement("a");
      source.href = "https://www.gutenberg.org/ebooks/" + book.id;
      source.textContent = "Project Gutenberg #" + book.id;
      item.append(link, plan, document.createTextNode(book.slug ? "Open guide · " : "Read in Mothli · "), source);
      list.append(item);
    }
    status.textContent = matches.length ? "Showing " + list.childElementCount + " of " + matches.length.toLocaleString("en-US") + " matches" : "No matches. Try a longer time or another genre.";
    more.hidden = list.childElementCount >= matches.length;
    random.disabled = matches.length < 2;
  }
  function filter() {
    const words = fold(search.value.trim()).split(/\s+/);
    matches = books.filter(b => (!genre.value || b.genres.includes(genre.value))
      && (!nights.value || length(b) <= Number(nights.value)) && words.every(w => b.index.includes(w)));
    last = undefined;
    show(matches.slice(0, 8));
  }
  root.addEventListener("input", filter);
  find("[data-reset]").onclick = () => {
    search.value = genre.value = nights.value = "";
    minutes.value = "20";
    filter();
  };
  random.onclick = () => {
    const choices = matches.filter(b => b !== last);
    last = choices[Math.floor(Math.random() * choices.length)];
    show([last]);
    more.hidden = true;
    status.textContent = "Your pick is " + last.title;
  };
  more.onclick = () => {
    const n = list.childElementCount;
    show(matches.slice(n, n + 8), true);
    list.children[n].querySelector("a").focus();
  };
  filter();
  document.querySelector("[data-fallback]").hidden = true;
  root.hidden = false;
})();
