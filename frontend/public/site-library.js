/* The free library's pages (frontend/src/public/library), made easier to use once they are read.
 * Each page is whole without this: the who's who is written out as closed chapters and the index
 * lists every book. Run by public/site.js after the page is read (`window.mothliPage`).
 *
 * 1. A book page's who's who becomes a picker: "I've read up to: Chapter III" shows the people met
 *    by then, newest first, and nothing from after it. The choice is remembered for the book.
 * 2. On a phone, a "Read free" bar at the bottom once the page's own button has scrolled away.
 * 3. The index: find a book or an author, or show only short reads, novels or plays.
 *
 * Plain ES2017, no modules: the pages' policy is `script-src 'self'`. */
(function () {
  "use strict";

  var still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function all(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  }

  function plain(text) {
    return String(text).toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
  }

  function people(count) {
    return count + (count === 1 ? " person" : " people");
  }

  /* The header stays at the top; what sticks under it needs to know how tall it is. */
  function headerHeight() {
    var top = document.querySelector("[data-site-top]");
    if (!top || getComputedStyle(top).position === "static") return 0;
    return Math.round(top.getBoundingClientRect().height);
  }

  function element(tag, className, text) {
    var made = document.createElement(tag);
    if (className) made.className = className;
    if (text) made.textContent = text;
    return made;
  }

  /* ---------- 1. the who's who ---------- */
  function cast() {
    var box = document.querySelector("[data-cast]");
    if (!box) return null;
    var chapters = box.querySelector("[data-chapters]");
    var sections = all("details.lb-chapter", chapters);
    if (!sections.length) return null;

    var single = box.hasAttribute("data-single");
    var guarded = box.hasAttribute("data-guarded");
    var openCast = box.querySelector("[data-open-cast]");
    var view = box.querySelector("[data-view]");
    var picker = box.querySelector("[data-picker]");
    var tools = box.querySelector("[data-tools]");
    var select = box.querySelector("[data-upto]");
    var steps = all("[data-step]", box);
    var progress = box.querySelector("[data-progress]");
    var count = box.querySelector("[data-count]");
    var find = box.querySelector("[data-find]");
    var locked = box.querySelector("[data-locked]");
    var lockedTitle = box.querySelector("[data-locked-title]");
    var further = box.querySelector("[data-further]");
    // A legacy ordinal can point past the bookmark after correcting a chapter split.
    var key = (guarded ? "mothli.reading-guide.v2." : "mothli.whoswho.") + box.getAttribute("data-cast");
    var last = sections.length - 1;
    var current = -1;
    var total = 0;

    var labels = sections.map(function (section) { return section.getAttribute("data-label") || ""; });
    var ids = sections.map(function (section) { return section.id; });
    // Defer the cast scan until the first selection, especially on long journals.
    var cards = [];

    /* Where to open: the chapter the reader chose here before (or the first). A link to a later
     * chapter (#chapter-N, shared or from a search result) never moves the reader past where they
     * are: only "I've read further" or the picker does that. */
    function remembered() {
      var saved = guarded ? -1 : 0;
      try {
        var kept = localStorage.getItem(key);
        if (kept && ids.indexOf(kept) >= 0) saved = ids.indexOf(kept);
      } catch (error) { /* nothing remembered */ }
      var wanted = location.hash ? ids.indexOf(location.hash.slice(1)) : -1;
      return wanted >= 0 && wanted <= saved ? wanted : saved;
    }
    var opening = true;

    function remember(index) {
      try { localStorage.setItem(key, ids[index]); } catch (error) { /* this visit only */ }
    }

    function group(title, badge, note, items, fresh, animate) {
      var part = element("section", "lb-group" + (fresh ? " lb-group--new" : ""));
      var head = element("div", "lb-group-head");
      head.appendChild(element("h3", "", title));
      if (badge) head.appendChild(element("span", "lb-badge", badge));
      if (note) head.appendChild(element("span", "lb-group-note", note));
      part.appendChild(head);
      var list = element("ul", "lb-people");
      items.forEach(function (item, index) {
        var card = item.cloneNode(true);
        if (animate && !still) {
          card.classList.add("is-new");
          card.style.setProperty("--i", String(Math.min(index, 12)));
        }
        list.appendChild(card);
      });
      part.appendChild(list);
      return part;
    }

    var nobody = element("p", "lb-nobody");
    nobody.hidden = true;

    function filter() {
      var wanted = plain(find.value.trim());
      var shown = 0;
      all(".lb-group", view).forEach(function (part) {
        var here = 0;
        all(".lb-person", part).forEach(function (card) {
          var match = !wanted || plain(card.getAttribute("data-names") || "").indexOf(wanted) >= 0;
          card.hidden = !match;
          if (match) here += 1;
        });
        part.hidden = here === 0;
        shown += here;
      });
      count.textContent = !total ? "No names listed yet" : wanted
        ? shown + (shown === 1 ? " match" : " matches") + " in " + people(total)
        : people(total) + (single ? "" : " so far" + (current === last ? ", the whole cast" : ""));
      nobody.hidden = !wanted || shown > 0;
      if (wanted && !shown) {
        nobody.textContent = single
          ? "No one here is called “" + find.value.trim() + "”."
          : "No one called “" + find.value.trim() + "” yet, up to " + labels[current] + ". They may not have appeared by then.";
      }
    }

    function draw(index, animate) {
      if (index < 0 && guarded) {
        current = -1;
        view.textContent = "";
        view.hidden = tools.hidden = true;
        find.value = "";
        if (locked) locked.hidden = true;
        if (openCast) openCast.hidden = false;
        if (select) select.value = "-1";
        if (progress) progress.style.width = "0%";
        steps.forEach(function (step) { step.disabled = step.getAttribute("data-step") === "-1"; });
        if (!opening) {
          try { localStorage.removeItem(key); } catch (error) { /* this visit only */ }
        }
        return;
      }
      tools.hidden = view.hidden = false;
      index = Math.max(0, Math.min(last, index));
      while (cards.length <= index) cards.push(all(".lb-person", sections[cards.length]));
      var changed = index !== current;
      current = index;
      view.textContent = "";
      var recap = sections[index].querySelector(".lb-recap");
      if (recap) view.appendChild(recap.cloneNode(true));
      if (single) {
        total = cards[0].length;
        view.appendChild(group(chapters.querySelector(".lb-chapter-name").textContent, null, null, cards[0], false, animate));
      } else {
        var earlier = [];
        // Walk backwards from the chosen stop so a later identity never affects an earlier view.
        var replaced = new Set();
        for (var back = index; back >= 0; back -= 1) {
          cards[back].forEach(function (card) {
            if (back !== index && !replaced.has(card.getAttribute("data-names").split("|")[0])) earlier.push(card);
          });
          cards[back].forEach(function (card) {
            if (card.hasAttribute("data-updates")) replaced.add(card.getAttribute("data-updates"));
          });
        }
        total = cards[index].length + earlier.length;
        if (cards[index].length) {
          var revised = cards[index].some(function (card) { return card.hasAttribute("data-updates"); });
          view.appendChild(group((revised ? "New or updated by " : "New by the end of ") + labels[index],
            revised ? null : "New", people(cards[index].length), cards[index], true, animate && changed));
        }
        var mentions = new Set((sections[index].getAttribute("data-mentions") || "").split("|"));
        function mentioned(card) { return mentions.has(card.getAttribute("data-names").split("|")[0]); }
        var returning = earlier.filter(mentioned);
        if (returning.length) {
          view.appendChild(group("Names mentioned again", null, people(returning.length), returning, false, false));
          earlier = earlier.filter(function (card) { return !mentioned(card); });
        }
        if (earlier.length) view.appendChild(group("Met earlier", null, people(earlier.length), earlier, false, false));
        select.value = String(index);
        steps.forEach(function (step) {
          var direction = Number(step.getAttribute("data-step"));
          step.disabled = direction < 0 ? index === 0 : index === last;
        });
        if (progress) progress.style.width = ((index + 1) / sections.length) * 100 + "%";
        if (index < last) {
          locked.hidden = false;
          lockedTitle.textContent = "Everything after " + labels[index] + " is hidden, so nothing is spoiled.";
          further.textContent = "I’ve read further: show " + labels[index + 1];
        } else {
          locked.hidden = true;
        }
        // Opening the page (perhaps from a link to an earlier chapter) doesn't change what's remembered.
        if (!opening) remember(index);
      }
      find.parentNode.hidden = !total;
      view.appendChild(nobody);
      filter();
    }

    /* After a change, the newest people are at the top of the cards: bring them into view if the
     * reader has scrolled past them. */
    function showTop() {
      var offset = headerHeight() + (picker ? picker.getBoundingClientRect().height : 0) + 12;
      var top = tools.getBoundingClientRect().top;
      if (top < offset || view.getBoundingClientRect().top > window.innerHeight * 0.8) {
        window.scrollTo({ top: window.scrollY + top - offset, behavior: still ? "instant" : "smooth" });
      }
    }

    box.classList.add("is-live");
    chapters.hidden = true;
    if (picker) picker.hidden = false;
    tools.hidden = false;
    view.hidden = false;

    if (openCast) {
      openCast.addEventListener("click", function () {
        openCast.hidden = true;
        draw(0, false);
        find.focus({ preventScroll: true });
        showTop();
      });
    }
    draw(single && !openCast ? 0 : remembered(), false);
    opening = false;

    if (!single) {
      select.addEventListener("change", function () { draw(Number(select.value), true); if (current >= 0) showTop(); });
      steps.forEach(function (step) {
        step.addEventListener("click", function () {
          draw(current + Number(step.getAttribute("data-step")), true);
          showTop();
        });
      });
      further.addEventListener("click", function () {
        draw(current + 1, true);
        showTop();
      });
    }
    find.addEventListener("input", filter);
    find.addEventListener("keydown", function (event) {
      if (event.key === "Escape") { find.value = ""; filter(); }
    });
    return picker;
  }

  /* ---------- 3. the index ---------- */
  function finder() {
    var box = document.querySelector("[data-finder]");
    var list = document.querySelector("[data-books]");
    if (!box || !list) return null;
    var items = Array.prototype.filter.call(list.children, function (child) { return child.tagName === "LI"; }).map(function (item) {
      return {
        item: item,
        words: plain(item.getAttribute("data-q") || ""),
        kind: item.getAttribute("data-kind") || "novel",
        minutes: Number(item.getAttribute("data-minutes")) || 0,
      };
    });
    var input = box.querySelector("[data-find]");
    var buttons = all("[data-filter]", box);
    var shown = document.querySelector("[data-shown]");
    var empty = document.querySelector("[data-empty]");
    var heading = document.querySelector(".lb-grid-heading");
    var mode = "all";
    var pick = box.querySelector("[data-pick]");
    var result = document.querySelector("[data-recommendation]");
    var lastPick = null;

    // The suggested book always belongs to the current search. Leave the list in
    // catalogue order and the focus on the button so another roll is just a tap.
    if (pick && result) {
      var content = result.querySelector("[data-picked-book]");
      var title = result.querySelector("[data-picked-title]");
      pick.addEventListener("click", function () {
        var matches = items.filter(function (book) { return !book.item.hidden; });
        if (!matches.length) return;
        if (matches.length > 1) matches = matches.filter(function (book) { return book !== lastPick; });
        lastPick = matches[Math.floor(Math.random() * matches.length)];
        var card = lastPick.item.querySelector(".lb-card").cloneNode(true);
        card.appendChild(element("span", "lb-pick-preview", lastPick.item.getAttribute("data-preview")));
        content.textContent = "";
        content.appendChild(card);
        result.hidden = false;
        if (heading && result.getBoundingClientRect().top < headerHeight() + box.offsetHeight) {
          heading.scrollIntoView({ block: "start", behavior: still ? "instant" : "smooth" });
        }
        title.textContent = "Try " + card.querySelector(".lb-card-title").textContent + ".";
      });
      result.querySelector("[data-dismiss]").addEventListener("click", function () {
        result.hidden = true;
        pick.focus();
      });
    }

    function apply() {
      var words = plain(input.value.trim()).split(/\s+/).filter(Boolean);
      var count = 0;
      items.forEach(function (book) {
        var fits =
          mode === "all" ||
          (mode === "recaps" && book.item.hasAttribute("data-recaps")) ||
          (mode === "short" && book.minutes > 0 && book.minutes < 180) ||
          (mode === "novel" && book.kind === "novel") ||
          (mode === "play" && book.kind !== "novel");
        var match = fits && words.every(function (word) { return book.words.indexOf(word) >= 0; });
        book.item.hidden = !match;
        if (match) count += 1;
      });
      shown.textContent = count === items.length ? items.length + " books" : count + " of " + items.length + " books";
      if (heading) heading.textContent = words.length ? "Search results" : mode === "recaps" ? "Recaps for every section" : "Most read first";
      if (pick) pick.disabled = count === 0;
      if (result) result.hidden = true;
      if (empty) empty.hidden = count > 0;
    }

    function changeMode(next) {
      mode = next;
      buttons.forEach(function (button) { button.setAttribute("aria-pressed", button.getAttribute("data-filter") === mode ? "true" : "false"); });
      search();
    }

    function search() {
      // When the finder is sticky it is not the start of the list. Bring the first
      // result back into view even if the reader started half way down the page.
      var scrolled = heading && heading.getBoundingClientRect().top < headerHeight() + box.offsetHeight;
      apply();
      if (scrolled && box.offsetHeight) {
        window.scrollTo({ top: window.scrollY + heading.getBoundingClientRect().top - headerHeight() - box.offsetHeight - 12, behavior: "instant" });
      }
    }
    buttons.forEach(function (button) {
      button.addEventListener("click", function () {
        changeMode(button.getAttribute("data-filter"));
      });
    });
    if (empty) {
      var reset = empty.querySelector("[data-reset]");
      if (reset) reset.addEventListener("click", function () {
        input.value = "";
        changeMode("all");
        input.focus();
      });
    }
    input.addEventListener("input", search);
    input.addEventListener("keydown", function (event) {
      if (event.key === "Escape") { input.value = ""; search(); }
    });
    box.hidden = false;
    apply();
    return box;
  }

  /* ---------- 2. the dock, and what sticks ---------- */
  function onScroll(stickers) {
    var dock = document.querySelector("[data-dock]");
    var hero = document.getElementById("read");
    var again = document.getElementById("read-again");
    var footer = document.querySelector(".pp-footer");
    if (dock) dock.hidden = false;
    var root = document.documentElement;
    var queued = false;

    function inView(node) {
      if (!node) return false;
      var box = node.getBoundingClientRect();
      return box.bottom > 0 && box.top < window.innerHeight;
    }

    function update() {
      queued = false;
      var top = headerHeight();
      root.style.setProperty("--lb-top", top + "px");
      stickers.forEach(function (sticker) {
        if (sticker && !sticker.hidden) sticker.classList.toggle("is-stuck", sticker.getBoundingClientRect().top <= top + 1 && window.scrollY > 0);
      });
      if (dock && hero) {
        var shown = hero.getBoundingClientRect().bottom < 0 && !inView(again) && !inView(footer);
        dock.classList.toggle("is-shown", shown);
        if ("inert" in dock) dock.inert = !shown;
        else dock.setAttribute("aria-hidden", shown ? "false" : "true");
      }
    }

    function queue() {
      if (queued) return;
      queued = true;
      window.requestAnimationFrame(update);
    }

    window.addEventListener("scroll", queue, { passive: true });
    window.addEventListener("resize", queue);
    update();
  }

  (window.mothliPage = window.mothliPage || []).push(function () {
    var stickers = [cast(), finder()].filter(Boolean);
    onScroll(stickers);
  });
})();
