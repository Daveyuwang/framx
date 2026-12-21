// The first visit can be explored without starting an agent or creating a clip.
import { api, go, h, icon, mins, toast } from "./api.js";

const ideas = [
  ["Product reveal", "Make a short film about a pocket speaker. Start close on the turning dial, cut to the grille on a bass hit, then pull back to reveal the whole speaker. Hold the final shot."],
  ["Short film", "Follow one red umbrella across a rainy city. Let it disappear behind a tram, then find it again in a café window. Use street sound instead of a voiceover."],
  ["How-to", "Show how to make a pour-over coffee. Open on the finished cup, then show the grind, the bloom and the pour. Use short labels for each step."],
];

export function pickVideo(isCurrent, use) {
  const pick = h("button", { type: "button", onclick: async () => {
    pick.disabled = true;
    pick.replaceChildren(h("span", { class: "spin" }), "Choosing…");
    try {
      const { video } = await api("pick", {});
      if (video && isCurrent()) await use(video);
    } catch (err) { if (isCurrent()) toast(err.message, true); }
    finally {
      pick.disabled = false;
      pick.replaceChildren(icon("plus"), "Choose a file…");
    }
  } }, icon("plus"), "Choose a file…");
  return pick;
}

export function editSample(isCurrent) {
  const edit = h("button", { type: "button", title: "Create a local copy and open it in the editor", onclick: async () => {
    edit.disabled = true;
    edit.replaceChildren(h("span", { class: "spin" }), "Preparing…");
    try {
      const { id } = await api("sample", {});
      if (isCurrent()) go("#/clip/" + id);
    } catch (err) {
      if (isCurrent()) toast(err.message, true);
    } finally {
      edit.disabled = false;
      edit.replaceChildren("Edit sample", icon("sourceLink"));
    }
  } }, "Edit sample", icon("sourceLink"));
  return edit;
}

function sample(isCurrent) {
  const video = h("video", { playsinline: true, preload: "none", src: "/api/sample/video", "aria-label": "Mono M01 sample footage" });
  const play = h("button", { class: "sample-play", type: "button", "aria-label": "Play sample", onclick: () => playFrom(0) },
    h("img", { src: "/api/sample/thumb?i=2", alt: "An orange Mono speaker with a silver dial" }),
    h("span", { class: "num" }, icon("play"), "0:12"));
  const strip = h("div", { class: "sample-strip", role: "group", "aria-label": "Play from a shot" });
  let shots = [];
  function playFrom(time) {
    play.hidden = true;
    video.controls = true;
    video.currentTime = time;
    video.play().catch(err => {
      if (err.name !== "AbortError" && isCurrent()) {
        reset();
        toast("Playback failed. You can still open the sample in the editor.", true);
      }
    });
  }
  function reset() {
    video.controls = false;
    play.hidden = false;
    for (const btn of strip.children) btn.removeAttribute("aria-current");
  }
  video.addEventListener("ended", reset);
  video.addEventListener("timeupdate", () => {
    if (!play.hidden) return;
    const at = shots.findLastIndex(shot => shot.start <= video.currentTime);
    [...strip.children].forEach((btn, i) => {
      if (i === at) btn.setAttribute("aria-current", "true");
      else btn.removeAttribute("aria-current");
    });
  });
  api("sample").then(data => {
    if (!isCurrent()) return;
    shots = data.shots;
    shots.forEach(({ name, start }, i) => {
      const label = `Play shot ${i + 1} from ${mins(start)}, ${name}`;
      strip.append(h("button", { type: "button", "aria-label": label, title: label, onclick: () => playFrom(start) },
        h("img", { src: "/api/sample/thumb?i=" + i, alt: "" })));
    });
  }).catch(() => { strip.hidden = true; });
  const edit = editSample(isCurrent);
  edit.addEventListener("click", () => video.pause());
  return h("section", { class: "starter", "aria-label": "Sample project" },
    h("div", { class: "sample-picture" }, video, play), strip,
    h("div", { class: "field-row" },
      h("div", {}, h("h2", {}, "Mono M01"), h("p", { class: "muted" }, "4 shots and a score. No agent needed.")), edit));
}

export function firstVisit(isCurrent, next, draft) {
  const text = h("textarea", { "aria-label": "Video brief", rows: 3, value: draft,
    placeholder: "Open on a close-up of the dial. Pull back to reveal the whole speaker…" });
  const options = h("div", { class: "starters", role: "group", "aria-label": "Example briefs" });
  let example = "";
  for (const [name, brief] of ideas) {
    options.append(h("button", { type: "button", onclick: () => {
      example = text.value = brief;
      text.focus();
      text.setSelectionRange(brief.length, brief.length);
    } }, name));
  }
  // Protect the user's own words, including an in-progress composition.
  const update = () => { options.style.visibility = text.value && text.value !== example ? "hidden" : ""; };
  update();
  text.addEventListener("input", update);
  const choose = pickVideo(isCurrent, v => next(v.id, text.value));
  choose.className = "quiet";
  const start = h("button", { type: "submit", class: "primary" }, "New clip", icon("right"));
  const form = h("form", { class: "start-brief", onsubmit(e) {
    e.preventDefault();
    next("description", text.value);
  } }, text, h("div", { class: "field-row" }, choose, start));
  text.addEventListener("keydown", e => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing) form.requestSubmit();
  });
  return h("div", { class: "page first-visit" },
    h("section", { class: "start-here" }, h("h1", {}, "What are you making?"),
      h("p", { class: "muted" }, "Describe a video or choose footage on your Mac."),
      form, options,
      h("p", { class: "hint" }, "Continue here or copy the brief to your agent. Quick cut works offline.")),
    sample(isCurrent));
}
