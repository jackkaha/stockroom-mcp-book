/* Book site behaviour: reading progress, sidebar toggle, TOC search,
   and active-chapter highlighting. No dependencies. */
(function () {
  "use strict";

  /* ---------- reading progress bar ---------- */
  var fill = document.getElementById("progress-fill");
  var ticking = false;
  function updateProgress() {
    var doc = document.documentElement;
    var max = doc.scrollHeight - doc.clientHeight;
    var pct = max > 0 ? (doc.scrollTop / max) * 100 : 0;
    fill.style.width = pct + "%";
    ticking = false;
  }
  function onScroll() {
    if (!ticking) {
      window.requestAnimationFrame(updateProgress);
      ticking = true;
    }
    updateActiveChapter();
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  updateProgress();

  /* ---------- sidebar toggle (mobile) ---------- */
  var toggle = document.getElementById("toc-toggle");
  toggle.addEventListener("click", function () {
    var open = document.body.classList.toggle("sidebar-open");
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
  });
  // Tapping a TOC link on mobile closes the sidebar again.
  document.querySelectorAll(".toc a").forEach(function (a) {
    a.addEventListener("click", function () {
      document.body.classList.remove("sidebar-open");
      toggle.setAttribute("aria-expanded", "false");
    });
  });

  /* ---------- TOC search: filter + Enter jumps to first match ---------- */
  var search = document.getElementById("toc-search");
  var hint = document.getElementById("search-hint");
  var tocItems = Array.prototype.slice.call(
    document.querySelectorAll(".toc li"));

  function firstVisibleLink() {
    // First visible entry whose OWN heading text matches the query
    // (a parent chapter kept visible only because a child matches does
    // not count — Enter must land on the matching heading itself).
    var q = search.value.trim().toLowerCase();
    var items = document.querySelectorAll(".toc li:not(.hidden)");
    for (var i = 0; i < items.length; i++) {
      var a = items[i].querySelector("a");
      if (a && (!q || a.textContent.toLowerCase().indexOf(q) !== -1)) {
        return a;
      }
    }
    return null;
  }

  function filterToc() {
    var q = search.value.trim().toLowerCase();
    var matches = 0;
    tocItems.forEach(function (li) {
      // Match on the entry's own heading text only, not its descendants',
      // so a chapter does not "match" a query that only hits a section.
      var own = li.querySelector("a").textContent.toLowerCase();
      var show = !q || own.indexOf(q) !== -1;
      li.classList.toggle("hidden", !show);
      if (show && q) matches++;
    });
    // A matching sub-section keeps its parent chapter visible, and a
    // matching chapter keeps its sub-sections visible.
    tocItems.forEach(function (li) {
      if (li.classList.contains("toc-chapter")) {
        var anyChildVisible = Array.prototype.some.call(
          li.querySelectorAll("li"), function (c) {
            return !c.classList.contains("hidden");
          });
        if (anyChildVisible) li.classList.remove("hidden");
      }
    });
    if (q) {
      hint.textContent = matches === 0
        ? "No matching headings."
        : matches + (matches === 1 ? " match" : " matches") +
          " — press Enter to jump to the first.";
    } else {
      hint.textContent = "";
    }
  }

  search.addEventListener("input", filterToc);
  search.addEventListener("keydown", function (e) {
    if (e.key !== "Enter") return;
    var link = firstVisibleLink();
    if (!link) return;
    e.preventDefault();
    var target = document.querySelector(link.getAttribute("href"));
    if (!target) return;
    target.scrollIntoView({ behavior: "smooth", block: "start" });
    target.classList.remove("flash");
    // restart the highlight animation
    void target.offsetWidth;
    target.classList.add("flash");
    setTimeout(function () { target.classList.remove("flash"); }, 2100);
    document.body.classList.remove("sidebar-open");
    toggle.setAttribute("aria-expanded", "false");
  });

  /* ---------- active chapter in the TOC while scrolling ---------- */
  var headings = Array.prototype.slice.call(
    document.querySelectorAll(".content h2, .content h3"));
  var tocLinks = {};
  document.querySelectorAll(".toc a").forEach(function (a) {
    tocLinks[a.getAttribute("href").slice(1)] = a;
  });
  var currentId = null;
  function updateActiveChapter() {
    var best = null;
    var bestTop = -Infinity;
    headings.forEach(function (h) {
      var top = h.getBoundingClientRect().top;
      if (top <= 120 && top > bestTop) { bestTop = top; best = h; }
    });
    if (!best && headings.length) best = headings[0];
    if (!best) return;
    if (best.id === currentId) return;
    currentId = best.id;
    document.querySelectorAll(".toc a.active").forEach(function (a) {
      a.classList.remove("active");
    });
    var link = tocLinks[currentId];
    if (link) link.classList.add("active");
  }
  updateActiveChapter();
})();
