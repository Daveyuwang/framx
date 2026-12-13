// Previewing an idea never edits the text field or opts the user in.
import { api, h, icon, toast } from "./api.js";

export function videoPrompts(form, isCurrent, check) {
  let timer, generation = 0, applied = null, pending = false;
  const summary = h("span", { class: "prompt-summary", "aria-live": "polite" });
  const content = h("div", { class: "prompt-content reveal" });
  const panel = h("details", { class: "video-prompts", hidden: !!form.video,
    ontoggle: () => { if (panel.open && !content.childElementCount) update(0); },
  }, h("summary", {}, icon("bulb"), h("b", {}, "Video Prompts"), summary, icon("chevron")), content);

  function status() {
    summary.textContent = applied ? applied.withTiming ? "Idea with timing" : "Idea selected" : "Original brief";
    panel.classList.toggle("has-idea", !!applied);
    check();
  }

  function show(choices) {
    let current = applied || choices[0];
    const idea = h("div", { class: "prompt-idea" });
    const draft = () => current.withTiming ? current.enhanced : current.idea_only;
    const use = h("button", { type: "button", onclick: () => {
      applied = current === applied ? null : current;
      status();
      action();
    } });
    const copy = h("button", { type: "button", class: "quiet", onclick: async () => {
      const snapshot = draft();
      try {
        await navigator.clipboard.writeText(snapshot);
        if (isCurrent()) toast("Copied the brief and shot idea.");
      } catch {
        if (snapshot !== draft() || !isCurrent() || !content.contains(idea)) return;
        const box = h("textarea", { readonly: true, "aria-label": "Brief and shot idea", value: snapshot });
        idea.querySelector("textarea")?.remove();
        idea.append(box);
        box.focus();
        box.select();
      }
    } }, "Copy prompt");

    const tabs = choices.map(c => h("button", { type: "button", onclick: () => {
      if (current === c) return;
      current = c;
      draw();
    } }, icon("check"), c.title));
    function action() {
      tabs.forEach((t, i) => t.classList.toggle("chosen", applied === choices[i]));
      use.replaceChildren(...(current === applied ? [icon("undo"), "Use original brief"]
        : [applied ? "Use this idea instead" : "Use this idea"]));
    }
    function draw() {
      tabs.forEach((t, i) => t.setAttribute("aria-pressed", String(choices[i] === current)));
      const c = current, zh = c.lang === "zh";
      const source = h("a", { href: c.url, rel: "noopener noreferrer", target: "_blank",
        title: c.credit + " (" + c.license + ")", "aria-label": "Open source on GitHub, " + c.credit + ", " + c.license },
        c.credit.split("/")[0] + " (" + c.license + ")", icon("sourceLink"));
      const beats = h("ol", { hidden: !c.withTiming, class: "prompt-beats" }, c.beats.map(b => h("li", {},
        h("span", { class: "num" }, b.start == null ? b.label : b.start + "–" + b.end + (zh ? " 秒" : " s")),
        h("span", {}, b.action))));
      const timing = h("input", { type: "checkbox", checked: !!c.withTiming, onchange: () => {
        c.withTiming = timing.checked;
        beats.hidden = !c.withTiming;
        idea.querySelector("textarea")?.remove();
        status();
      } });
      idea.replaceChildren(h("div", { class: "prompt-sheet", lang: c.lang },
        h("div", { class: "prompt-credit" }, h("span", {}, zh ? "匹配到 " : "Matched ", c.why.join(zh ? "、" : ", ")), source),
        h("p", {}, c.idea),
        c.beats.length ? h("label", { class: "inline prompt-timing", lang: "en" }, timing, "Include suggested timing")
          : h("p", { class: "hint" }, zh ? "沿用你指定的节奏。" : "Your brief sets the timing."),
        beats,
        c.directions.length ? h("p", { class: "hint" }, c.directions.join(" ")) : null,
        h("p", { class: "prompt-check" }, h("b", {}, zh ? "看片时" : "Review"), " ", c.check)));
      action();
    }
    content.replaceChildren(tabs.length === 1 ? h("b", {}, current.title)
      : h("div", { class: "prompt-choices", role: "group", "aria-label": "Preview a shot idea" }, tabs), idea,
      h("div", { class: "button-row" }, use, copy));
    draw();
  }

  function reset(message, retry = false) {
    if (applied) toast("The idea no longer applies. Kept your original brief.");
    applied = null;
    content.replaceChildren(h("p", { class: "hint" }, message));
    if (retry) content.append(h("button", { type: "button", onclick: () => update(0) }, "Try again"));
  }

  function cancel() {
    generation++;
    clearTimeout(timer);
    pending = false;
    content.removeAttribute("aria-busy");
  }
  function update(delay = 220) {
    cancel();
    const seq = generation;
    panel.hidden = !!form.video;
    if (form.video) { applied = null; panel.open = false; }
    content.replaceChildren();
    if (form.video || (!panel.open && !applied)) { status(); return; }
    if (!form.want.trim() || !form.length || form.length < 5 || form.length > 600) {
      reset(!form.want.trim() ? "Describe a subject and what changes to find local shot ideas." : "Choose a length from 5 to 600 seconds.");
      status();
      return;
    }
    pending = true;
    content.setAttribute("aria-busy", "true");
    content.replaceChildren(h("p", { class: "hint" }, "Finding local shot ideas…"));
    check();
    timer = setTimeout(async () => {
      const { want, length, size, purpose } = form;
      try {
        const { choices, message } = await api("video-prompts", { want, length: +length, size, purpose });
        if (seq !== generation || !isCurrent()) return;
        if (applied) {
          const withTiming = applied.withTiming;
          applied = choices.find(c => c.id === applied.id) || null;
          if (applied) applied.withTiming = !!withTiming && !!applied.beats.length;
          if (!applied) toast("The idea no longer matches. Kept your original brief.");
        }
        if (choices.length) show(choices);
        else reset(message);
      } catch {
        if (seq !== generation || !isCurrent()) return;
        reset("Couldn’t load shot ideas. Your original brief is ready to use.", true);
      } finally {
        if (seq === generation && isCurrent()) { cancel(); status(); }
      }
    }, delay);
  }
  summary.textContent = "Original brief";
  return { panel, update, cancel, get pick() { return applied?.id || "off"; },
    get timing() { return !!applied?.withTiming; }, get waiting() { return pending && !!applied; } };
}
