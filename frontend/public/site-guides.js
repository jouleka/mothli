/* The guides and comparisons (src/public/guides/GuidePage.tsx): what the page adds once it is
 * read, run by public/site.js. Each page is whole without it.
 *
 * - The contents beside the words (`[data-toc]`) mark the part being read.
 * - The folded contents on a phone close again once a part is chosen from them. */
(window.mothliPage = window.mothliPage || []).push(function () {
  var toc = document.querySelector("[data-toc]");
  if (toc && "IntersectionObserver" in window) {
    var links = Array.prototype.slice.call(toc.querySelectorAll('a[href^="#"]'));
    var byId = {};
    var parts = [];
    links.forEach(function (link) {
      var id = decodeURIComponent(link.getAttribute("href").slice(1));
      var heading = document.getElementById(id);
      if (!heading) return;
      byId[id] = link;
      parts.push(heading);
    });
    var mark = function (id) {
      links.forEach(function (link) { link.classList.toggle("is-current", link === byId[id]); });
    };
    // The part being read is the last heading above a line a third of the way down the screen.
    var pick = function () {
      var line = window.innerHeight * 0.33;
      var current = null;
      for (var i = 0; i < parts.length; i += 1) {
        if (parts[i].getBoundingClientRect().top <= line) current = parts[i].id;
      }
      mark(current);
    };
    var queued = false;
    window.addEventListener("scroll", function () {
      if (queued) return;
      queued = true;
      window.requestAnimationFrame(function () { queued = false; pick(); });
    }, { passive: true });
    pick();
  }

  var folds = document.querySelectorAll(".gd-toc-fold");
  for (var f = 0; f < folds.length; f += 1) {
    (function (fold) {
      fold.addEventListener("click", function (event) {
        var link = event.target && event.target.closest ? event.target.closest("a") : null;
        if (link) fold.open = false;
      });
    })(folds[f]);
  }
});
