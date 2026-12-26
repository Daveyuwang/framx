// The first visit can be explored without starting an agent or creating a clip.
import { restoreBackup } from "./project-backup.js";
import { tx } from "./i18n.js";
import { api, go, h, icon, mins, toast } from "./api.js";

const ideas = [
  [tx("start.productReveal"), tx("start.makeAShortFilmAboutA")],
  [tx("start.shortFilm"), tx("start.followOneRedUmbrellaAcrossA")],
  [tx("start.howTo"), tx("start.showHowToMakeAPour")],
];

export function pickVideo(isCurrent, use) {
  const pick = h("button", { type: "button", onclick: async () => {
    pick.disabled = true;
    pick.replaceChildren(h("span", { class: "spin" }), tx("start.choosing"));
    try {
      const { video } = await api("pick", {});
      if (video && isCurrent()) await use(video);
    } catch (err) { if (isCurrent()) toast(err.message, true); }
    finally {
      pick.disabled = false;
      pick.replaceChildren(icon("plus"), tx("start.chooseAFile"));
    }
  } }, icon("plus"), tx("start.chooseAFile"));
  return pick;
}

export function editSample(isCurrent) {
  const edit = h("button", { type: "button", title: tx("start.createALocalCopyAndOpen"), onclick: async () => {
    edit.disabled = true;
    edit.replaceChildren(h("span", { class: "spin" }), tx("start.preparing"));
    try {
      const { id } = await api("sample", {});
      if (isCurrent()) go("#/clip/" + id);
    } catch (err) {
      if (isCurrent()) toast(err.message, true);
    } finally {
      edit.disabled = false;
      edit.replaceChildren(tx("start.editSample"), icon("sourceLink"));
    }
  } }, tx("start.editSample"), icon("sourceLink"));
  return edit;
}

function sample(isCurrent) {
  const video = h("video", { playsinline: true, preload: "none", src: "/api/sample/video", "aria-label": tx("start.monoM01SampleFootage") });
  const play = h("button", { class: "sample-play", type: "button", "aria-label": tx("start.playSample"), onclick: () => playFrom(0) },
    h("img", { src: "/api/sample/thumb?i=2", alt: tx("start.anOrangeMonoSpeakerWithA") }),
    h("span", { class: "num" }, icon("play"), "0:12"));
  const strip = h("div", { class: "sample-strip", role: "group", "aria-label": tx("start.playFromAShot") });
  let shots = [];
  function playFrom(time) {
    play.hidden = true;
    video.controls = true;
    video.currentTime = time;
    video.play().catch(err => {
      if (err.name !== "AbortError" && isCurrent()) {
        reset();
        toast(tx("start.playbackFailedYouCanStillOpen"), true);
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
      const label = tx("start.playShotFrom", i + 1, mins(start), name);
      strip.append(h("button", { type: "button", "aria-label": label, title: label, onclick: () => playFrom(start) },
        h("img", { src: "/api/sample/thumb?i=" + i, alt: "" })));
    });
  }).catch(() => { strip.hidden = true; });
  const edit = editSample(isCurrent);
  edit.addEventListener("click", () => video.pause());
  return h("section", { class: "starter", "aria-label": tx("start.sampleProject") },
    h("div", { class: "sample-picture" }, video, play), strip,
    h("div", { class: "field-row" },
      h("div", {}, h("h2", {}, "Mono M01"), h("p", { class: "muted" }, tx("start.4ShotsAndAScoreNo"))), edit));
}

export function examples(text) {
  const options = h("div", { class: "starters", role: "group", "aria-label": tx("start.exampleBriefs") });
  let example = "";
  for (const [name, brief] of ideas) {
    options.append(h("button", { type: "button", onclick: () => {
      example = text.value = brief;
      text.dispatchEvent(new Event("input", { bubbles: true }));
      text.focus();
      text.setSelectionRange(brief.length, brief.length);
    } }, name));
  }
  // Protect the user's own words, including an in-progress composition.
  const update = () => { options.style.visibility = text.value && text.value !== example ? "hidden" : ""; };
  update();
  text.addEventListener("input", update);
  return options;
}

export function firstVisit(isCurrent, form) {
  return h("div", { class: "page first-visit" },
    h("section", { class: "start-here" }, h("h1", {}, tx("start.whatAreYouMaking")),
      h("p", { class: "muted" }, tx("start.describeAVideoOrChooseFootage")),
      form, restoreBackup()),
    sample(isCurrent));
}
