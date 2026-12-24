// Find a past edit by what survives in the exported movie. Keep private phrases out of URLs.
import { tx } from "./i18n.js";
import { api, clock, h, icon, mins, plural, shape, when } from "./api.js";

let filter = "all";
let lastSearch = null;
const labels = { all: tx("clipLibrary.allClips"), issues: tx("clipLibrary.needsReview"), unchecked: tx("clipLibrary.unchecked"), passed: tx("ui.checksPassed") };
const kinds = { speech: tx("clipLibrary.dialogue"), caption: tx("clipLibrary.caption"), subtitle: tx("clipLibrary.subtitle"), text: tx("clipLibrary.text"), title: tx("clipLibrary.title") };
const state = c => c.issues == null ? "unchecked" : c.issues ? "issues" : "passed";

function moment(c, m, phrase) {
  const text = m.text;
  const i = text.toLowerCase().indexOf(phrase.toLowerCase());
  const excerpt = i < 0 ? text : [text.slice(0, i), h("mark", {}, text.slice(i, i+phrase.length)), text.slice(i+phrase.length)];
  return h("a", { class: "clip-match", href: address(c, m), title: text },
    h("span", { class: "num" }, icon("sourceLink"), clock(m.at), h("span", {}, kinds[m.kind])),
    h("span", { class: "match-text" }, excerpt));
}

function address(c, m) {
  const target = "#/clip/" + c.id;
  if (!m) return target + (filter === "all" ? "" : "/checks");
  const moment = Number.isInteger(m.frame) ? "frame-" + m.frame : "at-" + Math.round(m.at * 1000);
  return target + "/" + moment + "-" + c.version;
}

function tile(c, phrase) {
  const status = state(c);
  const first = c.matches?.[0];
  const time = first ? "&t=" + Math.min(first.at + 0.3, (first.at + first.end) / 2) : "";
  return h("article", { class: "library-item" },
    h("a", { class: "tile", href: address(c, filter === "all" ? first : null) },
      h("div", { class: "thumb" }, h("img", { src: `/api/clips/${c.id}/thumb?v=${c.time}${time}`, alt: "", loading: "lazy" }),
        h("span", { class: "duration num" }, mins(Math.ceil(c.duration)))),
      h("b", { title: c.name }, c.name.replace(/\.[^.]+$/, "")),
      h("span", { class: "meta num" }, h("span", {}, shape(c.size)), h("span", {}, when(c.time))),
      h("span", { class: "status-line" }, h("span", { class: `dot ${status === "issues" ? "warn" : status === "passed" ? "ok" : ""}` }),
        c.issues ? tx("ui.toReview", plural(c.issues, tx("ui.issue"))) : labels[status]),
      c.draft ? h("span", { class: "unsaved" }, tx("clipLibrary.unsavedChanges")) : null),
    h("a", { class: "quick-review", href: `#/review/${c.id}`, "aria-label": tx("clipLibrary.reviewCardFor", c.name) }, icon("film"), tx("ui.review")),
    first ? h("div", { class: "clip-matches" }, c.matches.map(m => moment(c, m, phrase))) : null);
}

export function clipLibrary(clips) {
  const entry = history.state?.i;
  const filters = h("select", { class: "clip-filter", "aria-label": tx("clipLibrary.filterClipsByCheckResult"),
    onchange: e => { filter = e.target.value; limit = 30; draw(); } },
    Object.entries(labels).map(([key, label]) => h("option", { value: key, selected: key === filter }, label)));
  const search = h("input", { type: "search", placeholder: tx("clipLibrary.searchClipsTitlesOrDialogue"), "aria-label": tx("clipLibrary.searchClips"),
    maxlength: 160, autocomplete: "off", value: lastSearch?.entry === entry ? lastSearch?.value || "" : "", oninput: find });
  const grid = h("div", { class: "clips" });
  const count = h("span", { class: "muted", role: "status" });
  const more = h("button", { class: "quiet", onclick: () => { limit += 30; draw(); } }, tx("clipLibrary.showMoreClips"));
  const notice = h("p", { class: "muted", role: "status", hidden: true });
  let limit = 30, results = clips, timer, pending;
  function stop() {
    clearTimeout(timer);
    pending?.abort();
    pending = null;
  }
  function find() {
    stop();
    limit = 30;
    const phrase = search.value.trim();
    lastSearch = { entry, value: search.value };
    notice.hidden = true;
    results = clips;
    if (phrase) {
      // Name matches respond immediately. Only return short timed excerpts from the local server.
      results = clips.filter(c => [c.name, c.purpose, c.source_name].some(s => s?.toLowerCase().includes(phrase.toLowerCase())));
      const request = pending = new AbortController();
      timer = setTimeout(async () => {
        try {
          const data = await api("find-clips", { query: phrase }, request.signal);
          if (!request.signal.aborted) results = data.clips;
        } catch (err) {
          if (request.signal.aborted) return;
          notice.textContent = err.message;
          notice.hidden = false;
        }
        if (request.signal.aborted) return;
        pending = null;
        draw();
      }, 170);
    }
    draw();
  }
  function draw() {
    const phrase = search.value.trim();
    const matches = results.filter(c => filter === "all" || state(c) === filter);
    count.textContent = pending ? tx("clipLibrary.searching") : plural(matches.length, tx("ui.clipCount"));
    more.hidden = limit >= matches.length;
    grid.replaceChildren(...matches.slice(0, limit).map(c => tile(c, phrase)));
    if (!matches.length && !pending && notice.hidden) grid.append(h("p", { class: "muted" }, phrase ? tx("clipLibrary.noClipsMatchYourSearch") : {
      issues: tx("clipLibrary.noChecksHaveFlaggedAnIssue"), unchecked: tx("clipLibrary.everyClipHasBeenChecked"), passed: tx("clipLibrary.noClipsHavePassedYet"),
    }[filter]));
  }
  find();
  const panel = h("section", { class: "section library" }, h("div", { class: "section-head" }, h("h2", {}, tx("clipLibrary.recentClips")), count,
    h("label", { class: "library-search" }, icon("search"), search), filters), notice, grid, h("div", {}, more));
  return { panel, stop };
}
