import { $, api, h, icon, loading, plural, secs, shape, toast, topbar } from "./api.js";
import { landscape } from "./settings.js";

// ---------- memory ----------
export async function remembers(view, isCurrent = () => true) {
  topbar({ nav: "remembers" });
  loading("Memory", true);
  const dirty = () => !!$("view").querySelector(".mem-form[data-dirty=true]");
  const onLeave = e => { if (dirty()) e.preventDefault(); };
  // Keep the current list on screen until its replacement is ready.
  async function refresh() {
    const data = await api("remembers");
    if (isCurrent()) memoryContent(data, view, isCurrent, refresh);
  }
  await refresh();
  if (!isCurrent()) return;
  addEventListener("beforeunload", onLeave);
  const cleanupMemory = () => removeEventListener("beforeunload", onLeave);
  cleanupMemory.canLeave = () => !dirty() || confirm("Discard the unsaved rule?");
  return cleanupMemory;
}

function memoryContent(d, view, isCurrent, refresh) {
  const p = d.profile;
  const rules = p.rules.filter(r => r.active || r.paused);
  const tentative = p.rules.filter(r => !r.active && !r.paused);
  const sections = [
    ["saved", "Saved", "bookmark", rules.length + d.defaults.length + p.glossary.length],
    ["suggestions", "Suggestions", "bulb", d.suggestions.length + tentative.length],
    ["references", "References", "film", d.examples.length],
    ["activity", "Activity", "history", d.edits.length],
  ];
  const section = sections.find(s => s[0] === view) || sections[0];
  const nav = h("nav", { class: "pref-nav", "aria-label": "Memory sections" },
    sections.map(([id, title, glyph, count]) => h("a", {
      href: id === "saved" ? "#/remembers" : "#/remembers/" + id,
      "aria-current": section[0] === id ? "page" : null,
    }, icon(glyph), title, h("span", { class: "num" }, String(count)))));
  const main = h("div", { class: "mem-content" });
  const page = h("div", { class: "page preferences memory" },
    h("div", { class: "page-head" }, h("h1", {}, "Memory"),
      h("p", {}, "Review what your agent has learned and choose what to keep.")),
    h("div", { class: "pref-layout" },
      h("aside", {}, nav, h("details", { class: "mem-info" }, h("summary", {}, "How memory works", icon("chevron")),
        h("p", {}, "Preferences and review history are stored on this Mac. Relevant preferences can be shared with your editing agent."),
        h("p", {}, "Rules apply after two source videos support them or you choose Keep. Your brief comes first. Suggested settings need approval."),
        h("p", {}, "Pausing a rule leaves it here for later. Forgetting a preference removes it from future edits. Review history is kept separately."))),
      main),
    h("datalist", { id: "remember-purposes" }, d.purposes.map(value => h("option", { value }))));
  const rows = [];
  let busy = false;
  const paths = ids => [...new Set(ids || [])].map(id => d.evidence?.[id]).filter(Boolean);
  const link = x => x.clip_id ? h("a", { href: "#/clip/" + x.clip_id }, x.name) : x.name;
  function proof(ids) {
    const list = paths(ids);
    if (!list.length) return null;
    return h("details", { class: "mem-proof" }, h("summary", {}, plural(list.length, "review"), icon("chevron")),
      list.map(x => h("div", {}, h("span", {}, link(x)), h("time", { class: "num" }, x.time))));
  }
  async function save(button, path, body, message, focusKey) {
    if (busy || !isCurrent()) return;
    busy = button.disabled = true;
    try {
      await api(path, body);
      if (!isCurrent()) return;
      const y = window.scrollY;
      const query = main.querySelector("input[type=search]")?.value;
      const group = main.querySelector(".mem-filter select")?.value;
      toast(message);
      await refresh();
      if (!isCurrent()) return;
      const search = document.querySelector(".mem-filter input");
      const scope = document.querySelector(".mem-filter select");
      if (search && (query || group)) {
        search.value = query || "";
        if (scope && [...scope.options].some(o => o.value === group)) scope.value = group;
        search.oninput();
      }
      const item = focusKey && [...document.querySelectorAll(".mem-row:not([hidden])")].find(el => el.dataset.key === focusKey);
      (item || document.querySelector(".mem-content h2"))?.focus({ preventScroll: true });
      window.scrollTo(0, y);
    } catch (err) {
      if (isCurrent()) toast(err.message, true);
    } finally {
      busy = button.disabled = false;
    }
  }
  const action = (label, path, body, message, key, glyph) => h("button", { type: "button", class: "quiet",
    onclick: e => save(e.currentTarget, path, body, message, key) }, glyph ? icon(glyph) : null, label);
  const ruleAction = (rule, label, op, message) => action(label, "rules/" + rule.id,
    { action: op, version: rule.version }, message, rule.id, {pause:"pause",resume:"play",confirm:"check"}[op]);
  let cancelForget;
  function forget(x) {
    const button = h("button", { type: "button", class: "quiet", onclick: () => {
      cancelForget?.();
      const group = button.parentElement;
      const old = [...group.childNodes];
      cancelForget = () => {
        group.replaceChildren(...old);
        group.onkeydown = null;
        cancelForget = null;
      };
      const cancel = h("button", { class: "quiet", onclick: () => { cancelForget(); button.focus(); } }, "Cancel");
      group.onkeydown = e => { if (e.key === "Escape") cancel.click(); };
      const remove = x.version ? ruleAction(x, "Forget now", "forget", "Rule removed.")
        : action("Forget now", "forget", x.ids ? { ids: x.ids } : { id: x.id }, "Removed from memory.");
      remove.className = "remove-memory";
      group.replaceChildren(cancel, remove);
      cancel.focus();
    } }, "Forget");
    return button;
  }
  function row({ key, title, info, group, reviews, actions, image, paused }) {
    const item = h("article", { class: "mem-row", "data-key": key, tabindex: -1 },
      image, h("div", { class: "mem-summary" }, h("div", { class: "mem-title" }, title),
        h("div", { class: "mem-meta" }, paused ? h("span", { class: "paused" }, "Paused") : null,
          group ? h("span", { class: "scope" }, group === "every clip" ? "Every clip" : group) : null, info, proof(reviews))),
      actions?.length ? h("div", { class: "mem-actions" }, actions) : null);
    rows.push({ item, group, text: item.querySelector(".mem-summary").textContent.toLowerCase() });
    return item;
  }
  function list(title, items, { closed = false } = {}) {
    if (!items.length) return;
    const header = h(closed ? "summary" : "h3", {}, title, h("span", { class: "num" }, String(items.length)),
      closed ? icon("chevron") : null);
    main.append(h(closed ? "details" : "section", { class: "mem-group" }, header, h("div", { class: "mem-list" }, items)));
  }
  function empty(title, body) {
    main.append(h("div", { class: "mem-empty" },
      h("div", { class: "memory-art", "aria-hidden": "true" }, landscape(false), landscape(true),
        h("span", { class: "art-badge" }, icon(section[2]))),
      h("h3", {}, title), h("p", {}, body)));
  }
  const head = h("div", { class: "mem-head" }, h("h2", { tabindex: -1 }, {
    saved: "Saved preferences", suggestions: "Suggestions", references: "Reference cuts", activity: "Review activity",
  }[section[0]]));
  main.append(head);

  function ruleForm(rule, trigger, starters = false) {
    cancelForget?.();
    const purpose = h("input", { type: "text", list: "remember-purposes", maxlength: 200,
      placeholder: "Every clip", value: rule?.purpose || "" });
    const text = h("textarea", { rows: 3, required: true, maxlength: 500,
      placeholder: "Describe a choice you want framx to repeat.", value: rule?.text || "" });
    const submit = h("button", { type: "submit", class: "primary", disabled: true }, rule ? "Save changes" : "Save rule");
    const close = () => {
      if (busy) return;
      form.remove();
      main.querySelectorAll("[inert]").forEach(el => el.inert = false);
      const intro = main.querySelector(".mem-empty");
      if (intro) intro.hidden = false;
      trigger.hidden = false;
      trigger.focus();
    };
    const validate = () => {
      submit.disabled = !text.value.trim() || busy;
      form.dataset.dirty = String(text.value !== (rule?.text || "") || purpose.value !== (rule?.purpose || ""));
    };
    const form = h("form", { class: "mem-form", oninput: validate,
      onkeydown: e => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key === "Escape") { e.preventDefault(); close(); }
        if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !submit.disabled) form.requestSubmit();
      },
      onsubmit: e => {
        e.preventDefault();
        if (!text.value.trim()) return;
        save(submit, rule ? "rules/" + rule.id : "rules", { text: text.value.trim(), purpose: purpose.value.trim(),
          action: "edit", version: rule?.version }, rule?.paused ? "Changes saved. Rule still paused." : "Rule saved.", rule?.id);
      } },
      h("h3", {}, rule ? "Edit rule" : "New rule"),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Rule"), text),
      starters ? h("div", { class: "mem-starters" }, [
        ["Opening", "Start on the strongest line and cut the greeting."],
        ["Audio", "Keep dialogue clear and lower music under speech."],
        ["Ending", "End on the last shot without a title card."],
      ].map(([label, example]) => h("button", { type: "button", onclick: () => {
        text.value = [text.value.trim(), example].filter(Boolean).join(" ").slice(0, 500);
        validate(); text.focus();
      } }, icon("plus"), label))) : null,
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Purpose (optional)"), purpose,
        h("span", { class: "hint" }, "Name a platform or audience to limit where the rule applies.")),
      h("div", { class: "mem-actions" }, h("button", { type: "button", class: "quiet", onclick: close }, "Cancel"), submit));
    trigger.hidden = true;
    // Keep a second action from redrawing the list while a rule is being edited.
    main.querySelectorAll(".mem-head, .mem-filter, .mem-row > .mem-actions").forEach(el => el.inert = true);
    validate();
    return form;
  }

  function renderRule(r) {
    const edit = h("button", { class: "quiet", onclick: () => {
      const item = edit.closest(".mem-row");
      item.append(ruleForm(r, edit));
      item.querySelector("textarea").focus();
    } }, "Edit");
    const active = r.active || r.paused;
    const control = !active ? ruleAction(r, "Keep", "confirm", "Rule confirmed.")
      : r.paused ? ruleAction(r, "Resume", "resume", "Rule resumed.") : ruleAction(r, "Pause", "pause", "Rule paused.");
    return row({ key: r.id, title: r.text, group: r.group, paused: r.paused, reviews: r.support,
      info: r.stated ? (r.from === "note" ? "Added by you" : "Confirmed") :
        r.active ? "Learned by your agent" : r.paused ? null : "Not applied yet",
      actions: [control, edit, forget(r)] });
  }

  if (section[0] === "saved") {
    const create = h("button", { class: "primary", onclick: () => {
      const intro = main.querySelector(".mem-empty");
      if (intro) intro.hidden = true;
      const form = ruleForm(null, create, !section[3]);
      head.after(form);
      form.querySelector("textarea").focus();
    } }, icon("plus"), "Add rule");
    head.append(create);
    if (!section[3]) {
      empty("Your agent can learn as you edit", "Repeat a choice in two different videos and your agent can save it as a rule. You can also add a rule yourself.");
      if (sections[1][3]) main.lastElementChild.append(h("a", { href: "#/remembers/suggestions" },
        "View " + plural(sections[1][3], "suggestion")));
    }
    list("Rules", rules.slice().reverse().map(renderRule));
    list("Settings", d.defaults.map(x => row({ key: x.id, title: x.text, group: x.group,
      reviews: p.defaults.filter(v => x.ids.includes(v.id)).flatMap(v => v.support || [v.edit]),
      info: x.field === "length" ? x.sub.split(", ").slice(1).join(", ") : null, actions: [forget(x)] })));
    list("Spellings", p.glossary.map(x => row({ key: x.id, title: x.term, info: x.was ? "Corrected from " + x.was : "All captions",
      group: "every clip", reviews: [x.edit], actions: [forget(x)] })));
  } else if (section[0] === "suggestions") {
    const suggestion = s => {
      const decide = (label, op, message) => action(label, "suggestions/decide",
        { key: s.key, version: s.version, action: op }, message, s.key);
      return row({ key: s.key, title: s.label, group: s.group, info: s.evidence, reviews: s.reviews,
        actions: s.dismissed ? [decide("Restore", "restore", "Suggestion restored.")] : [
          s.kind !== "notice" ? decide("Keep", "keep", "Saved to preferences.") : null,
          decide("Dismiss", "dismiss", "Suggestion dismissed.")] });
    };
    main.append(h("p", { class: "muted" }, "Your agent can learn rules from two different videos. Choose Keep to apply a rule sooner or save a suggested setting."));
    list("From your edits", d.suggestions.map(suggestion));
    list("Proposed rules", tentative.map(renderRule));
    if (!section[3]) empty("You’re caught up", "Repeated changes to different source videos will appear here for review.");
    list("Dismissed", (d.dismissed || []).map(suggestion), { closed: true });
  } else if (section[0] === "references") {
    referenceForm();
    list("Saved examples", d.examples.slice().reverse().map(x => {
      const cut = x.example_kind === "cut";
      const title = cut ? link({ ...x, name: x.name || x.output?.split("/").pop() || "Clip" }) : x.instruction || "Revision";
      const detail = cut ? x.note || x.digest?.opening || x.digest?.summary : (x.highlights || []).slice(0, 2).join(", ");
      const info = cut ? [x.duration && secs(x.duration), x.size && shape(x.size), x.imported && "Imported"].filter(Boolean).map(value => h("span", {}, value))
        : x.seconds?.before != null ? secs(x.seconds.before) + " → " + secs(x.seconds.after) : "Revision example";
      return row({ key: x.id, title: [title, detail ? h("p", {}, detail) : null], group: x.group, info,
        image: x.clip_id ? h("img", { src: "/api/clips/" + x.clip_id + "/thumb", alt: "", loading: "lazy" }) : null,
        actions: [forget(x)] });
    }));
    if (!d.examples.length) empty("Give your agent an example", "Import a finished video or choose Use as reference in the editor. Add a note about its pacing, framing or sound.");
  } else {
    if (d.edits.length) main.append(costChart(d.edits.slice(-40), d.proposals));
    else empty("No manual reviews yet", "After you edit and save a clip, you’ll see what changed here.");
    list("Recurring checks", d.lessons.map(x => row({ title: x.label,
      info: "Unresolved in " + x.left + " of " + plural(x.found, "video") + (x.pattern ? ". Shown to the agent" : "") })));
    list("Accepted findings", d.accepted.map(x => row({ key: x.id, title: x.clip_id ? h("a", { href: "#/clip/" + x.clip_id }, x.text) : x.text,
      info: x.scope === "purpose" ? "Applies to similar clips" : "Only for this render", actions: [forget(x)] })));
    list("Recent reviews", d.edits.slice(-40).reverse().map(x => row({ key: x.id, title: link(x),
      info: [x.time, x.purpose, "Edit cost " + x.cost.total].filter(Boolean).map(value => h("span", {}, value)) })));
  }

  if (rows.length) {
    const search = h("input", { type: "search", placeholder: "Search " + (section[0] === "saved" ? "preferences" : section[1].toLowerCase()), "aria-label": "Search memory" });
    const groups = [...new Set(rows.map(x => x.group).filter(Boolean))].sort();
    const scope = h("select", { "aria-label": "Filter by purpose" }, h("option", { value: "" }, "All purposes"),
      groups.map(g => h("option", { value: g }, g === "every clip" ? "Every clip" : g)));
    const none = h("div", { class: "mem-no-results", hidden: true }, h("p", { role: "status" }, "No matching items."),
      h("button", { class: "quiet", onclick: () => {
        search.value = scope.value = "";
        filter();
        search.focus();
      } }, "Clear filters"));
    const filter = () => {
      cancelForget?.();
      let matched = 0;
      for (const r of rows) {
        r.item.hidden = !!((scope.value && r.group !== scope.value) || !r.text.includes(search.value.trim().toLowerCase()));
        if (!r.item.hidden) matched++;
      }
      for (const group of main.querySelectorAll(".mem-group")) {
        const count = group.querySelectorAll(".mem-row:not([hidden])").length;
        group.hidden = count === 0;
        group.querySelector(":scope > :is(h3,summary) .num").textContent = String(count);
        if (!group.hidden && search.value && group.tagName === "DETAILS") group.open = true;
      }
      none.hidden = !!matched;
    };
    search.oninput = scope.onchange = filter;
    head.after(h("div", { class: "mem-filter" }, h("label", {}, icon("search"), search), groups.length ? scope : null), none);
  }
  $("view").replaceChildren(page);

  function referenceForm() {
    let importOpen = false;
    let importPath = "";
    const importForm = h("form", { class: "mem-form", hidden: true });
    const importBtn = h("button", {
      type: "button", class: "primary",
      onclick: () => { importOpen = !importOpen; importForm.hidden = !importOpen;
        importBtn.classList.toggle("primary", !importOpen);
        importBtn.textContent = importOpen ? "Cancel" : "Add reference clip…";
        if (importOpen) pickRef.focus(); },
    }, icon("plus"), "Add reference clip…");
    const fileLabel = h("span", { class: "small muted" }, "No file chosen yet.");
    const pickRef = h("button", {
      type: "button", class: "small",
      onclick: async () => {
        pickRef.disabled = true;
        try {
          const r = await api("pick", { kind: "reference" });
          const picked = r.files?.[0];
          if (picked) { importPath = picked.path; fileLabel.textContent = picked.name; saveRef.disabled = false; }
        } catch (err) { toast(err.message, true); }
        pickRef.disabled = false;
      },
    }, icon("file"), "Choose a video…");
    const refPurpose = h("input", { type: "text", list: "remember-purposes", placeholder: "LinkedIn reel for managers", "aria-label": "Purpose" });
    const refNote = h("input", { type: "text", placeholder: "Why this clip works (optional)", "aria-label": "Why this clip works" });
    const saveRef = h("button", { type: "submit", class: "primary small", disabled: true }, "Save reference");
    importForm.append(
      h("div", { class: "field-row" }, pickRef, fileLabel),
      h("div", { class: "two" },
        h("label", { class: "field" }, h("span", { class: "field-label" }, "Purpose"), refPurpose),
        h("label", { class: "field" }, h("span", { class: "field-label" }, "Note"), refNote)),
      h("div", { class: "inline" }, saveRef, h("span", { class: "hint" }, "Indexes the clip locally on this Mac to learn its hook, pacing and structure.")));
    importForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!importPath) return;
      saveRef.disabled = true;
      saveRef.textContent = "Indexing…";
      try {
        await api("examples", { path: importPath, purpose: refPurpose.value.trim(), note: refNote.value.trim() });
        toast("Saved reference clip.");
        if (isCurrent()) await refresh();
      } catch (err) {
        toast(err.message, true);
        if (isCurrent()) {
          saveRef.disabled = false;
          saveRef.textContent = "Save reference";
        }
      }
    });
    head.append(importBtn);
    main.append(importForm);
  }
}

function costChart(rows, propStats) {
  if (!rows.length) return h("p", { class: "muted small" }, "No reviews yet. Change a clip and save it, and the cost of each review shows here.");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Edit cost of ${rows.length} reviews, latest ${rows[rows.length - 1].cost.total}`);
  const add = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text !== undefined) n.textContent = text;
    svg.append(n);
  };
  // Plot in CSS pixels so labels stay readable on phones and bars span the panel.
  new ResizeObserver(([entry]) => {
    const W = Math.round(entry.contentRect.width);
    if (!W) return;
    svg.replaceChildren();
    svg.setAttribute("viewBox", `0 0 ${W} 180`);
    const H = 180, L = 36, B = 24;
    const max = Math.max(...rows.map((r) => r.cost.total), 1);
    const slot = (W - L - 8) / rows.length;
    const gap = slot > 6 ? 4 : slot > 2 ? 1 : 0;
    const bw = Math.min(28, Math.max(1, slot - gap));
    add("line", { x1: L, x2: W, y1: H - B, y2: H - B, class: "axis" });
    for (const v of new Set([0, Math.round(max / 2), max])) {
      add("text", { x: L - 6, y: H - B - (v / max) * (H - B - 12) + 4, "text-anchor": "end" }, String(v));
    }
    rows.forEach((r, i) => {
      const x = L + (i + 0.5) * slot - bw / 2;
      const bh = Math.max(2, (r.cost.total / max) * (H - B - 12));
      add("rect", { x, y: H - B - bh, width: bw, height: bh, rx: 3, class: `bar${i === rows.length - 1 ? " last" : ""}` });
      if (i % Math.max(1, Math.ceil(32 / slot)) === 0) {
        add("text", { x: x + bw / 2, y: H - 8, "text-anchor": "middle" }, String(i + 1));
      }
    });
  }).observe(svg);
  const last = rows[rows.length - 1];
  const avg = (xs) => Math.round(xs.reduce((a, b) => a + b.cost.total, 0) / xs.length);
  const trend = rows.length >= 6 ? ` The first three averaged ${avg(rows.slice(0, 3))} changes, the latest three ${avg(rows.slice(-3))}.` : "";
  const props = propStats?.total ? ` You accepted ${propStats.accepted} of ${propStats.total} proposals.` : "";
  const edits = [["words", "Speech"], ["settings", "Settings"], ["spellings", "Captions"], ["clips", "Timeline"]];
  return h("section", { class: "chart panel card-pad" },
    h("h3", {}, "Changes per review"), svg,
    h("p", { class: "latest-edit" }, h("b", { class: "num" }, "Latest edit cost " + last.cost.total), last.name),
    h("dl", { class: "edit-counts" }, edits.map(([key, label]) =>
      h("div", {}, h("dt", {}, label), h("dd", { class: "num" }, String(last.cost[key] || 0))))),
    h("p", { class: "muted num" }, "Edit cost counts changes to speech, settings, captions and timeline items.", trend, props));
}
