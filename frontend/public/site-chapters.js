/* War and Peace, one chapter a day (src/public/guides/WarAndPeace.tsx): who has been named up to the
 * chapter the reader chose, and how long ago. Rows for people named later stay hidden. The place is
 * kept on this device and sent nowhere. */
(window.mothliPage = window.mothliPage || []).push(function () {
  const box = document.querySelector("[data-met]");
  if (!box) return;
  const find = (selector) => box.querySelector(selector);
  const slider = find("input");
  const play = find("[data-play]");
  const read = find("[data-read]");
  const KEY = "mothli.war-and-peace";
  const roman = (n) => [[50, "L"], [40, "XL"], [10, "X"], [9, "IX"], [5, "V"], [4, "IV"], [1, "I"]]
    .reduce((out, [value, letters]) => { while (n >= value) { out += letters; n -= value; } return out; }, "");
  const chapters = JSON.parse(box.dataset.books)
    .flatMap(([name, ...words]) => words.map((count, i) => ({ label: name + ", Chapter " + roman(i + 1), words: count })));
  const total = chapters.length;
  const date = (day, options) => new Date(Date.UTC(2027, 0, day)).toLocaleDateString("en-GB", { timeZone: "UTC", ...options });

  const SVG = "http://www.w3.org/2000/svg";
  const rows = [...box.querySelectorAll("li[data-days]")].map((row) => {
    const days = row.dataset.days.split(" ").map(Number);
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");
    const path = svg.appendChild(document.createElementNS(SVG, "path"));
    row.querySelector("[data-marks]").append(svg);
    return { row, days, svg, path, name: row.firstChild.textContent, last: row.querySelector("[data-last]") };
  });
  const months = Array.from({ length: 12 }, (_, i) => {
    const day = (Date.UTC(2027, i, 1) - Date.UTC(2027, 0, 1)) / 864e5;
    const label = document.createElement("span");
    label.textContent = date(day + 1, { month: "short" });
    find("[data-months]").append(label);
    return { day, label };
  });

  const hint = read.textContent;
  const count = (since) => {
    const spoken = document.createElement("span");
    spoken.className = "gd-cast-spoken";
    spoken.textContent = since ? (since > 1 ? " chapters" : " chapter") : "named ";
    return since ? [String(since), spoken, " ago"] : [spoken, "here"];
  };

  let now = 0;
  let place = 0;
  function show(chapter) {
    now = Math.min(total, Math.max(1, Math.round(chapter)));
    read.textContent = hint;
    slider.value = now;
    const { label, words } = chapters[now - 1];
    find("[data-place]").textContent = label;
    find("[data-day]").textContent = "Chapter " + now + " of " + total + " · " + date(now, { day: "numeric", month: "long" })
      + " · about " + Math.max(1, Math.round(words / 250)) + " min";
    slider.setAttribute("aria-valuetext", label);
    for (const { row, days, svg, path, last } of rows) {
      row.hidden = days[0] > now;
      if (row.hidden) continue;
      // The drawing stops at the chosen chapter, and stretches as the book goes on.
      const past = days.filter((day) => day <= now);
      svg.setAttribute("viewBox", "0 0 " + now + " 1");
      path.setAttribute("d", past.map((day) => "M" + (day - 1) + " 0h.86v1h-.86z").join(""));
      const since = now - past.pop();
      last.replaceChildren(...count(since));
      row.classList.toggle("is-here", !since);
      row.classList.toggle("is-far", since >= 30);
    }
    nameMonths();
  }
  // On a narrow screen only every second or third month has room for its name.
  function nameMonths() {
    const room = (36 * now) / find("[data-months]").clientWidth;
    months.forEach(({ day, label: month }, i) => {
      month.hidden = now - day < room || i % Math.ceil(room / 30) > 0;
      month.style.left = (100 * day) / now + "%";
    });
  }

  let timer = 0;
  function stop() {
    cancelAnimationFrame(timer);
    timer = 0;
    play.textContent = "Play to the end";
  }
  function choose(chapter) {
    stop();
    show(chapter);
    place = now;
    try { localStorage.setItem(KEY, now); } catch { /* this visit only */ }
  }
  slider.addEventListener("input", () => choose(slider.valueAsNumber));
  for (const button of box.querySelectorAll("[data-step]")) button.onclick = () => choose(place + Number(button.dataset.step));
  play.onclick = () => {
    if (timer || now !== place) {
      stop();
      return show(place);
    }
    const from = place === total ? 1 : place;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (still && place === total) return;
    play.textContent = "Back to chapter " + place;
    if (still) return show(total);
    let began;
    const step = (time) => {
      began ??= time;
      show(from + Math.floor((time - began) / 60));
      if (now < total) timer = requestAnimationFrame(step);
      else if (place === total) stop();
    };
    timer = requestAnimationFrame(step);
  };

  // Which chapter a mark stands for.
  function point(event) {
    const hit = rows.find(({ svg }) => svg === event.target.closest("svg"));
    if (!hit) return;
    const { left, width } = hit.svg.getBoundingClientRect();
    const at = ((event.clientX - left) / width) * now + 0.5;
    const day = hit.days.filter((d) => d <= now).reduce((a, b) => (Math.abs(b - at) < Math.abs(a - at) ? b : a));
    read.textContent = hit.name + ": " + chapters[day - 1].label + " (chapter " + day + ")";
  }
  box.addEventListener("pointermove", point);
  box.addEventListener("click", point);

  const today = new Date();
  const day = (Date.UTC(2027, today.getMonth(), today.getDate()) - Date.UTC(2027, 0, 1)) / 864e5 + 1;
  find("[data-today]").hidden = today.getFullYear() < 2027;
  find("[data-today]").onclick = () => choose(day);

  find("[data-save]").onclick = () => {
    const canvas = document.createElement("canvas");
    canvas.width = 1080;
    canvas.height = 1350;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const color = (element) => getComputedStyle(element).color;
    const text = (words, x, y, font, align = "left") => { ctx.font = font; ctx.textAlign = align; ctx.fillText(words, x, y); };
    const people = rows.filter(({ row }) => !row.hidden);
    const height = Math.min(44, 1070 / people.length);
    ctx.fillStyle = getComputedStyle(box).backgroundColor;
    ctx.fillRect(0, 0, 1080, 1350);
    ctx.textBaseline = "middle";
    ctx.fillStyle = color(find("[data-place]"));
    text("War and Peace", 60, 82, "600 58px Georgia, serif");
    text("Who I’ve met by " + chapters[now - 1].label, 60, 142, "30px Georgia, serif");
    people.forEach(({ row, days, svg, name }, i) => {
      const y = 190 + (i + 0.5) * height;
      ctx.fillStyle = color(row.firstChild);
      text(name, 60, y, Math.min(22, height * 0.8) + "px Arial");
      ctx.fillStyle = color(svg);
      for (const d of days) if (d <= now) ctx.fillRect(310 + ((d - 1) * 710) / now, y - height * 0.32, Math.max(1.2, (0.86 * 710) / now), height * 0.64);
    });
    ctx.fillStyle = color(find("[data-day]"));
    text("Each mark is a chapter that names them", 60, 1304, "24px Arial");
    text("mothli.com", 1020, 1304, "30px Georgia, serif", "right");
    const link = document.createElement("a");
    link.download = "war-and-peace-chapter-" + now + ".png";
    link.href = canvas.toDataURL("image/png");
    link.click();
  };

  let kept = 0;
  try { kept = Number(localStorage.getItem(KEY)); } catch { /* nothing kept */ }
  box.hidden = false;
  show(kept || 1);
  place = now;
  addEventListener("resize", nameMonths);
});
