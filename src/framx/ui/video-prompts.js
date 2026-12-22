// Read-only view. Loaded on the first search.
import { tx } from "./i18n.js";
import { h, icon, toast } from "./api.js";

export function showIdeas(content, visible, { choices, message, lang, spec, directions }, brief) {
  if (!choices.length) {
    content.replaceChildren(h("p", { class: "hint" }, message));
    return;
  }
  const zh = lang === "zh";
  const idea = h("div", { class: "prompt-idea" });
  const tabs = choices.map(choice => h("button", { type: "button", lang, onclick: () => draw(choice) }, choice.title));

  function draw(c) {
    tabs.forEach((t, i) => t.setAttribute("aria-pressed", String(choices[i] === c)));
    const source = h("a", { href: c.url, rel: "noopener noreferrer", target: "_blank",
      title: c.credit + " (" + c.license + ")", "aria-label": tx("videoPrompts.openSourceOnGithub") + c.credit + ", " + c.license },
      c.credit.split("/")[0] + " (" + c.license + ")", icon("sourceLink"));
    const beats = h("ol", { hidden: !c.withTiming, class: "prompt-beats" }, c.beats.map(b => h("li", {},
      h("span", { class: "num" }, b.span), h("span", {}, b.action))));
    const timing = h("input", { type: "checkbox", checked: !!c.withTiming, onchange: () => {
      c.withTiming = timing.checked;
      beats.hidden = !c.withTiming;
      idea.querySelector("textarea")?.remove();
    } });
    function draft() {
      const steps = c.withTiming ? c.beats.map(b => b.span + " " + b.action) : [];
      const extra = [...steps, ...directions].join(zh ? "\n" : " ");
      return brief + "\n\n" + spec + c.idea + (extra ? "\n" + extra : "");
    }
    const copy = h("button", { type: "button", class: "quiet", onclick: async () => {
      const snapshot = draft();
      try {
        await navigator.clipboard.writeText(snapshot);
        if (visible() && content.contains(copy)) toast(tx("videoPrompts.copiedTheDescriptionAndShotIdea"));
      } catch {
        if (!visible() || !content.contains(copy) || snapshot !== draft()) return;
        const box = h("textarea", { readonly: true, "aria-label": tx("videoPrompts.briefAndShotIdea"), value: snapshot });
        idea.querySelector("textarea")?.remove();
        idea.append(box);
        box.focus();
        box.select();
      }
    } }, tx("videoPrompts.copyPrompt"));
    idea.replaceChildren(h("div", { class: "prompt-sheet", lang },
      h("div", { class: "prompt-credit" }, h("span", {}, zh ? "匹配到 " : tx("videoPrompts.matched"), c.why.join(zh ? "、" : ", ")), source),
      h("p", {}, c.idea),
      c.beats.length ? h("label", { class: "inline prompt-timing", lang: "en" }, timing, tx("videoPrompts.includeSuggestedTiming"))
        : h("p", { class: "hint" }, zh ? "沿用你指定的节奏。" : tx("videoPrompts.yourBriefSetsTheTiming")),
      beats,
      directions.length ? h("p", { class: "hint" }, directions.join(" ")) : null,
      h("p", { class: "prompt-check" }, h("b", {}, zh ? "看片时" : tx("ui.review")), " ", c.check),
      h("div", { class: "button-row", lang: "en" }, copy, h("span", { class: "hint" }, tx("videoPrompts.yourDescriptionStaysUnchanged")))));
  }
  content.replaceChildren(tabs.length === 1 ? h("b", { lang }, choices[0].title)
    : h("div", { class: "prompt-choices", role: "group", "aria-label": tx("videoPrompts.previewAShotIdea") }, tabs), idea);
  draw(choices[0]);
}
