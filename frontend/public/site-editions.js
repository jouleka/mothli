// Keep choices local. The copied citation is the public address only.
(function () {
  const index = document.querySelector("[data-ed-search]");
  if (index) {
    const fold = s => s.toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
    const rows = Array.from(document.querySelectorAll(".ed-list li")).map(item => ({
      item, title: fold(item.querySelector("span").textContent),
      time: Number(item.dataset.minutes)
    }));
    const filter = () => {
      const words = fold(index.querySelector("input").value).trim().split(/\s+/);
      const max = Number(index.querySelector("select").value);
      let count = 0;
      for (const row of rows) {
        row.item.hidden = !!((max && row.time > max) || words.some(word => !row.title.includes(word)));
        if (!row.item.hidden) count++;
      }
      index.querySelector("[role=status]").textContent = count ? count + (count === 1 ? " reading plan" : " reading plans") : "No match. Try another title or a longer reading time.";
    };
    index.addEventListener("input", filter);
    index.hidden = false;
    filter();
    return;
  }
  const root = document.querySelector("[data-edition]");
  if (!root) return;
  const total = Number(root.dataset.edition);
  const find = selector => root.querySelector(selector);
  const stops = Array.from(document.querySelectorAll("[data-end]"), d => Number(d.dataset.end));
  const duration = minutes => [Math.floor(minutes / 60) ? Math.floor(minutes / 60) + " hr" : "", minutes % 60 ? (minutes % 60) + " min" : ""].filter(Boolean).join(" ");
  function update() {
    const speed = Number(find("[data-speed]").value);
    const budget = Number(find("[data-budget]").value);
    const progress = Number(find("[data-progress]").value);
    const start = Math.floor(total * progress / 100);
    const minutes = Math.ceil((total - start) / speed);
    const days = Math.ceil(minutes / budget);
    find("[role=status]").textContent = duration(minutes) + " left · " + days + (days === 1 ? " day" : " days");
    find("[data-pace]").textContent = (progress ? "From " + progress + "%" : "From the beginning") + " · " + speed + " words per minute · " + budget + " minutes a day";
    const schedule = new Map();
    for (const stop of stops) {
      if (stop <= start) continue;
      const day = Math.ceil((stop - start) / (speed * budget));
      schedule.set(day, Math.ceil(stop * 100 / total));
    }
    const list = find("ol");
    list.replaceChildren();
    for (const [day, percent] of schedule) {
      const li = document.createElement("li");
      const label = document.createElement("span");
      label.textContent = "Day " + day;
      li.append(label, " Reach " + percent + "%");
      list.append(li);
    }
  }
  find("[data-ed-controls]").hidden = false;
  find("[data-ed-print]").hidden = false;
  find("[data-ed-print]").onclick = () => window.print();
  root.addEventListener("input", update);
  update();
  const copy = document.querySelector("[data-copy-guide]");
  if (copy && navigator.clipboard && navigator.clipboard.writeText) {
    copy.hidden = false;
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(document.querySelector("[data-citation]").textContent);
        copy.nextElementSibling.textContent = "Guide and link copied.";
      } catch {
        copy.nextElementSibling.textContent = "Select the text above and copy it.";
      }
    };
  }
})();
