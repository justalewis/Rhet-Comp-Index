/* cited-by.js — fills in the OpenAlex half of a "who cites this?" lookup.
 *
 * Two places use it:
 *   - the /cited-by page, where #openalex-citers loads on page load;
 *   - article pages, where <details class="openalex-check"> loads the first
 *     time a reader opens it.
 * Both call /api/cited-by/openalex, which matches OpenAlex's citers back to
 * Pinakes articles. Loading from the browser keeps crawlers (which don't run
 * scripts) from spending the server's OpenAlex budget.
 */
(function () {
  "use strict";

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

  function citerItem(a) {
    var li = el("li", "citation-item");
    var by = el("span", "citation-byline");
    var authors = (a.authors || "").split(/[;,]/)[0].trim();
    var multi = /[;,]/.test(a.authors || "");
    by.textContent = (authors ? authors + (multi ? " et al." : "") : "") +
                     (a.pub_date ? " (" + a.pub_date.slice(0, 4) + ")" : "");
    li.appendChild(by);
    var link = el("a", "citation-title", a.title || "(untitled)");
    link.href = "/article/" + a.id;
    li.appendChild(link);
    li.appendChild(el("span", "citation-journal", a.journal || ""));
    return li;
  }

  function render(box, data) {
    box.textContent = "";
    if (!data.available) {
      box.appendChild(el("p", "citation-empty",
        "OpenAlex didn't answer this time, so these results are Pinakes's own data only. Try again later."));
      return;
    }
    if (!data.found) {
      box.appendChild(el("p", "citation-empty", "OpenAlex has no record of this DOI."));
      return;
    }
    var fresh = data.in_pinakes.filter(function (a) { return !a.in_pinakes_refs; });
    var confirmed = data.in_pinakes.length - fresh.length;
    if (fresh.length) {
      box.appendChild(el("p", "citedby-note",
        "OpenAlex finds " + plural(fresh.length, "more article", "more articles") +
        " in Pinakes that cite this. Pinakes's reference data doesn't have " +
        (fresh.length === 1 ? "it" : "them") + ", usually because the publisher deposited no reference list."));
      var ol = el("ol", "citation-list");
      fresh.forEach(function (a) { ol.appendChild(citerItem(a)); });
      box.appendChild(ol);
    } else {
      box.appendChild(el("p", "citedby-note",
        "OpenAlex finds no citing articles in Pinakes beyond the ones Pinakes already has."));
    }
    var tail = el("p", "citedby-note");
    var bits = [];
    if (confirmed) bits.push("OpenAlex confirms " + confirmed + " of the Pinakes citers.");
    if (data.outside_count) bits.push(plural(data.outside_count, "citing work is", "citing works are") +
                                      " outside Pinakes's journals.");
    tail.textContent = bits.join(" ") + (data.outside_count ? " " : "");
    if (data.outside_count && data.openalex_url) {
      var a = el("a", null, "See them on OpenAlex ↗");
      a.href = data.openalex_url; a.target = "_blank"; a.rel = "noopener";
      tail.appendChild(a);
    }
    if (bits.length) box.appendChild(tail);
  }

  function load(box) {
    if (box.getAttribute("data-loaded")) return;
    box.setAttribute("data-loaded", "1");
    var doi = box.getAttribute("data-doi");
    fetch("/api/cited-by/openalex?doi=" + encodeURIComponent(doi), {credentials: "same-origin"})
      .then(function (r) {
        if (r.status === 429) return {available: false};
        return r.json();
      })
      .then(function (data) { render(box, data || {available: false}); })
      .catch(function () { render(box, {available: false}); });
  }

  document.addEventListener("DOMContentLoaded", function () {
    var page = document.getElementById("openalex-citers");
    if (page) load(page);
    Array.prototype.forEach.call(document.querySelectorAll("details.openalex-check"), function (d) {
      d.addEventListener("toggle", function () {
        if (d.open) load(d.querySelector("[data-doi]"));
      });
    });
  });
})();
