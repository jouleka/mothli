/* Mothli's public pages: the one small script every page outside the app carries (index.html and
 * the pages written out at build time, guides/render.tsx). Loaded in the head, before anything is
 * painted, so a page never flashes the wrong paper.
 *
 * 1. Light or dark: the reader's own choice on this device ("mothli.theme"), else the device's
 *    setting. Any `[data-theme-toggle]` button switches it and remembers the choice.
 * 2. Once the page is read: anything marked `[data-reveal]` drifts in as it scrolls into view
 *    (never with reduced motion), and the page's own enhancements in site-*.js run.
 *
 * Nothing here is needed to read a page: without it every page is whole and in light. */
(function () {
  var KEY = "mothli.theme";
  var root = document.documentElement;
  var dark = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function saved() {
    try {
      var value = localStorage.getItem(KEY);
      return value === "dark" || value === "light" ? value : null;
    } catch (error) {
      return null;
    }
  }

  function paint(theme) {
    root.setAttribute("data-theme", theme);
    var metas = document.querySelectorAll('meta[name="theme-color"]');
    for (var i = 0; i < metas.length; i += 1) {
      if (!metas[i].hasAttribute("media")) metas[i].setAttribute("content", theme === "dark" ? "#12100c" : "#f4efe4");
    }
    var toggles = document.querySelectorAll("[data-theme-toggle]");
    for (var j = 0; j < toggles.length; j += 1) {
      toggles[j].setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    }
  }

  paint(saved() || (dark && dark.matches ? "dark" : "light"));

  if (dark && dark.addEventListener) {
    dark.addEventListener("change", function (event) {
      if (!saved()) paint(event.matches ? "dark" : "light");
    });
  }

  window.mothliTheme = {
    get: function () { return root.getAttribute("data-theme") === "dark" ? "dark" : "light"; },
    set: function (theme) {
      try { localStorage.setItem(KEY, theme); } catch (error) { /* the page still switches */ }
      root.classList.add("theme-switching");
      paint(theme);
      window.setTimeout(function () { root.classList.remove("theme-switching"); }, 420);
    },
  };

  // Also handles a header that React replaces after the initial page load.
  function closeMenu(focus) {
    var menu = document.querySelector('.st-menu[aria-expanded="true"]');
    if (!menu) return;
    menu.setAttribute("aria-expanded", "false");
    menu.closest(".st-bar").classList.remove("is-open");
    if (focus) menu.focus();
  }

  // Collapse the mobile navigation before first paint. Without JS the links stay visible.
  root.classList.add("st-ready");
  function ready() {
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") closeMenu(true);
    });
    document.addEventListener("focusin", function (event) {
      if (!event.target.closest(".st-bar")) closeMenu(false);
    });
    document.addEventListener("click", function (event) {
      var button = event.target.closest && event.target.closest(".st-menu");
      var expand = button && button.getAttribute("aria-expanded") !== "true";
      closeMenu(false);
      if (expand) {
        button.closest(".st-bar").classList.add("is-open");
        button.setAttribute("aria-expanded", "true");
        document.querySelector("#site-nav a").focus();
      }
    });
    paint(window.mothliTheme.get());
    document.addEventListener("click", function (event) {
      var button = event.target && event.target.closest ? event.target.closest("[data-theme-toggle]") : null;
      if (!button) return;
      window.mothliTheme.set(window.mothliTheme.get() === "dark" ? "light" : "dark");
    });

    var still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var marked = document.querySelectorAll("[data-reveal]");
    // Only on pages written out whole (no app script): the app draws its pages afresh, and would
    // leave a part waiting, unseen, for a reveal that never comes.
    var app = document.querySelector('script[type="module"]');
    if (!still && !app && "IntersectionObserver" in window && marked.length) {
      root.classList.add("reveal-ready");
      var seen = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          entry.target.classList.add("is-revealed");
          seen.unobserve(entry.target);
        });
      }, { rootMargin: "0px 0px -8% 0px", threshold: 0 });
      // Measure before changing any classes so a long shelf needs only one layout pass.
      var visible = Array.from(marked, function (node) {
        return node.getBoundingClientRect().top < window.innerHeight;
      });
      marked.forEach(function (node, index) {
        if (visible[index]) node.classList.add("is-revealed");
        else seen.observe(node);
      });
    }

    // A thin bar on the header once the page has scrolled, as native apps do. Looked up each time:
    // on the app's pages the header drawn first is replaced by the app's own.
    var onScroll = function () {
      var top = document.querySelector("[data-site-top]");
      if (top) top.classList.toggle("is-scrolled", window.scrollY > 8);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("pageshow", onScroll);

    var hooks = window.mothliPage || [];
    for (var h = 0; h < hooks.length; h += 1) {
      try { hooks[h](); } catch (error) { /* one enhancement failing leaves the page as written */ }
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready);
  else ready();
})();
