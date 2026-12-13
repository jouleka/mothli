/* The optional calculator on the reading guide. The worked example also stands on its own. */
(window.mothliPage = window.mothliPage || []).push(function () {
  const plan = document.querySelector("[data-plan]");
  if (!plan) return;
  const total = plan.querySelector('[name="total"]');
  const read = plan.querySelector('[name="read"]');
  const weeks = plan.querySelector('[name="weeks"]');
  const days = plan.querySelector('[name="days"]');
  const pace = plan.querySelector("[data-pace]");
  const next = plan.querySelector("[data-next]");
  const targets = plan.querySelector("ol");
  const print = plan.querySelector("button");

  function update() {
    const start = read.valueAsNumber;
    const left = total.valueAsNumber - start;
    targets.replaceChildren();
    next.textContent = "";
    print.disabled = true;
    if (!total.validity.valid || !read.validity.valid || left < 0) {
      pace.textContent = !total.validity.valid
        ? "Enter a whole number of pages from 1 to 99,999."
        : "Enter whole pages read, from 0 to " + total.value + ".";
      return;
    }
    if (left === 0) {
      pace.textContent = "You finished the book!";
      return;
    }

    // Round cumulative progress so each reading day differs by at most one page.
    // If there are fewer pages than available days, finish early at one page a day.
    const sessions = Math.min(left, Number(weeks.value) * Number(days.value));
    const through = (day) => start + Math.ceil(left * day / sessions);
    const low = Math.floor(left / sessions);
    const high = Math.ceil(left / sessions);
    pace.textContent = (low === high ? high : low + "–" + high) + (high === 1 ? " page" : " pages") + " per reading day";
    next.textContent = high === 1 ? "Start with page " + (start + 1) : "Start with pages " + (start + 1) + "–" + through(1);
    for (let week = 1; week <= Math.ceil(sessions / days.value); week++) {
      const item = document.createElement("li");
      item.textContent = "Week " + week;
      const target = document.createElement("span");
      target.textContent = "Page " + through(Math.min(week * days.value, sessions));
      item.append(target);
      targets.append(item);
    }
    print.disabled = false;
  }

  plan.addEventListener("input", update);
  print.addEventListener("click", () => window.print());
  update();
  plan.hidden = false;
});
