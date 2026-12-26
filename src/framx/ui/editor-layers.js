import { tx } from "./i18n.js";
import { api, clock, h, icon, mins, plural, secs, shape, toast, when } from "./api.js";
import { createBackup } from "./project-backup.js";
import { editList } from "./edit-list.js";
import { captionStyle, clearPlaces, shapeOf, titlePoint } from "./stage-geometry.js";
import { clipChanged, deriveTimeline, hides, nextFrame, putLayer, restyle, said, TEXT_POSITIONS } from "./draft.js";
import { HOLD, PLACES, REV_BY, round2, round3, sentenceCase } from "./editor-utils.js";
import { cutInTwo } from "./timeline-edit.js";

const TITLE_BOX = "#101620C8"; // the box framx puts behind a label in a corner

export function createLayers(context, studio) {
  const {
    dirty, draft, draftField, el, mutate, numberValue, seek, server, shell, toggleViewer, ui, versionExport,
  } = context;

  function slider(value, min, max, apply, say, label) {
    const out = h("output", { class: "num" }, say(value));
    const input = h("input", { type: "range", min, max, step: 1, "aria-label": label, ...draftField(value, apply, Number) });
    input.addEventListener("input", () => { out.textContent = say(+input.value); });
    return h("div", { class: "range" }, h("span", {}, tx("layers.volume")), input, out);
  }

  function soundForm(speech) {
    const st = server.clip;
    const d = draft();
    const derived = ui.timeline || deriveTimeline(st, d);
    const derivedAudio = new Map((derived?.audio || []).map((x) => [x.draftAudioIndex, x]));
    const rows = d.audio.map((a, idx) => {
      const under = a.under !== null && a.under !== undefined;
      const da = derivedAudio.get(idx);
      let pinBlock = null;
      if (!a.removed && a.pin) {
        const unpinBtn = h("button", {
          class: "small", type: "button",
          onclick: () => {
            mutate((n) => {
              const live = deriveTimeline(server.clip, n).audio.find((x) => x.draftAudioIndex === idx);
              n.audio[idx].pin = null;
              if (live && !live.lost && live.end > live.start) {
                n.audio[idx].start = live.start;
                n.audio[idx].end = live.end;
                if (live.in != null) n.audio[idx].in = live.in;
              } else {
                n.audio[idx].start = null;
                n.audio[idx].end = null;
                n.audio[idx].in = n.audio[idx].request_in ?? server.clip.audio[n.audio[idx].i]?.request_in ?? 0;
              }
            }, { redrawScript: true, redrawSide: true });
            el.side.querySelector(`[data-audio="${idx}"]`)?.focus({ preventScroll: true });
          },
        }, tx("layers.keepAtFixedTime"));
        if (da?.lost) {
          const reason = a.anchor?.reason ? `: ${sentenceCase(a.anchor.reason)}` : ".";
          pinBlock = [
            h("p", { class: "notice warn", role: "note" }, tx("layers.soundLostItsMoment", reason)),
            h("div", { class: "sound-pin" }, unpinBtn),
          ];
        } else {
          const ownerIdx = da?.ownerDraftIndex;
          const clipNum = ownerIdx != null ? ownerIdx + 1 : (a.anchor?.clip != null ? a.anchor.clip + 1 : null);
          pinBlock = h("div", { class: "sound-pin num" },
            h("span", {}, tx("layers.pinnedAt", clipNum ? tx("layers.toClip", clipNum) : "", mins(a.pin.at))),
            ownerIdx != null ? h("button", {
              class: "small", type: "button",
              onclick: () => {
                const live = deriveTimeline(server.clip, draft()).audio.find((x) => x.draftAudioIndex === idx);
                if (live?.ownerDraftIndex != null) studio.viewer.showPassage(live.ownerDraftIndex);
              },
            }, tx("ui.showClip", clipNum)) : null,
            unpinBtn);
        }
      }
      return h("div", { class: `sound${a.removed ? " removed" : ""}`, role: "group", tabindex: -1,
        "data-audio": idx, "aria-label": tx("layers.audioTrack", idx + 1, a.name) },
        h("div", { class: "sound-head" }, icon("music"), h("b", { title: a.name }, a.name),
          h("span", { class: "meta num" }, a.tempo ? `${Math.round(a.tempo)} BPM` : a.role === "music" ? "" : a.role),
          h("button", { class: a.removed ? "quiet small" : "quiet icon", type: "button",
            "aria-label": a.removed ? tx("ui.restore") : tx("ui.removeItem", a.name), title: a.removed ? null : tx("ui.removeItem", a.name),
            onclick: () => {
              mutate((n) => { n.audio[idx].removed = !n.audio[idx].removed; }, { redrawScript: true, redrawSide: true });
              el.side.querySelector(`[data-audio="${idx}"] .sound-head button`)?.focus({ preventScroll: true });
            },
          }, a.removed ? tx("ui.restore") : icon("trash"))),
        pinBlock,
        a.removed ? null : [
          under
            ? slider(a.under, 0, 60,
              (n, v) => { n.audio[idx].under = v; },
              (v) => tx("ui.dbUnderTheVoices", v), tx("layers.howFarSitsUnderTheVoices", a.name))
            : slider(a.gain, -60, 24,
              (n, v) => { n.audio[idx].gain = v; },
              (v) => `${v > 0 ? "+" : ""}${v} dB`, tx("layers.levelOf", a.name)),
          under ? h("label", { class: "check" }, h("input", {
            type: "checkbox", checked: !!a.duck,
            onchange: (e) => mutate((n) => { n.audio[idx].duck = e.target.checked ? 12 : 0; }),
          }), tx("layers.comeUpBetweenTheVoices")) : null,
          h("label", { class: "check num fade-out" }, h("span", {}, tx("layers.fadeOut")), h("input", {
            type: "number", min: 0, max: 30, step: 0.5, "aria-label": tx("layers.fadeOutOfSeconds", a.name),
            ...draftField(a.fade_out, (n, v) => { n.audio[idx].fade_out = v; }, Number),
          }), tx("ui.secondsUnit")),
        ]);
    });
    const add = h("button", {
      type: "button",
      onclick: async () => {
        add.disabled = true;
        try {
          const r = await api("pick", { kind: "music" });
          if (!shell.isConnected) return;
          if (r.files.length) {
            studio.assets.remember(r.files);
            mutate((n) => {
              for (const f of r.files) {
                n.audio.push({ i: null, name: f.name, source: f.path, media_id: f.media_id, source_duration: f.duration, role: "music", under: speech ? 18 : null, gain: 0, duck: 0, fade_out: 1.5, removed: false });
              }
            }, { redrawSide: true });
          } else {
            add.disabled = false;
          }
        } catch (err) { if (shell.isConnected) toast(err.message, true); add.disabled = false; }
      },
    }, icon("plus"), tx("ui.addMusic"));
    const level = st.sound.loudness !== null && st.sound.loudness !== undefined
      ? h("p", { class: "hint num" }, tx("layers.theWholeClipPlaysAtLufs", st.sound.loudness.toFixed(1), st.sound.peak.toFixed(1))) : null;
    const canClean = st.talk_on_screen || d.clips.some(c=>!c.removed && c.kind==="clip" && !c.mute)
      || d.audio.some(a=>a.role==="voice" && !a.removed);
    const clean = canClean || d.set.voice_clean ? h("label", {class:"opt"}, h("input", {
      type:"checkbox", checked:!!d.set.voice_clean,
      onchange:e=>mutate(n=>{ n.set.voice_clean=e.target.checked; },{redrawSide:true}),
    }), tx("layers.cleanVoice")) : null;
    return [clean, d.set.voice_clean ? h("p", {class:"hint"},tx("layers.cleanPreview")) : null,
      rows, h("div", { class: "add-list" }, add), level];
  }

  function selectSubtitle(index) {
    const line = draft().subtitles[index];
    if (!line || ui.busy) return;
    const fps = server.clip.fps || 30;
    const first = line.start === server.clip.subtitles?.[line.i]?.start ? line.frame : null;
    const t = first != null ? first / fps : nextFrame(line.start, fps);
    if (shell.classList.contains("focus-view")) { studio.viewer.seekTimeline(t); return; }
    studio.stage.pause();
    if (studio.stage.live || (ui.timeline?.timingIntact && t < server.clip.duration)) seek(t);
    studio.stage.prime(t);
    ui.selectedAudio = ui.selectedOverlay = null;
    ui.selectedSubtitle = index;
    studio.viewer.drawTime();
    studio.viewer.showSetting(".subtitle-editor textarea");
  }

  function previewSubtitle(index) {
    const { start, end } = draft().subtitles[index];
    const fps = server.clip.fps || 30;
    const first = Math.max(0, Math.floor((start - .5) * fps));
    const last = Math.ceil((Math.min(end, ui.timeline.total) + .5) * fps);
    studio.clips.openRangePreview([first, last], null, { title: tx("layers.subtitlePreview"), onFullPreview: () => studio.viewer.openDraftPreview() });
  }

  function validSubtitles() {
    const bad = ui.timeline?.subtitles.find(line => line.problem && line.rough);
    if (!bad) return true;
    if (shell.classList.contains("focus-view")) toggleViewer();
    selectSubtitle(bad.index);
    return false;
  }

  // Keep the items removed with a shot available even when their entire track is now empty.
  function removedItems() {
    const d = draft();
    return ["overlays", "subtitles", "audio"].flatMap((track) => d[track].flatMap((row, index) =>
      row.removed && row.placed?.removed ? [{ track, index, name: row.text?.trim() || row.name || tx("timeline.newSubtitle") }] : []));
  }

  function restoreItem() {
    const [item] = removedItems();
    if (!item) return;
    mutate((n) => { n[item.track][item.index].removed = false; }, { redrawSide: true });
  }

  // A fixed item starting past the end of a shorter cut would never play.
  function lateItems() {
    const { audio, overlays, subtitles, total } = ui.timeline || deriveTimeline(server.clip, draft());
    return [...overlays.map((o) => ["overlay", o.draftOverlayIndex, o]), ...subtitles.map((line) => ["subtitle", line.index, line]),
      ...audio.map((a) => ["audio", a.draftAudioIndex, a])].filter(([, , item]) => !item.pin && item.start >= total)
      .map(([track, index, { text, name }]) => ({ track, index, name: text?.trim() || name || tx("timeline.newSubtitle") }));
  }

  function showLate({ track, index }) {
    if (track === "subtitle") selectSubtitle(index);
    else studio.viewer.showSetting(`[data-${track}="${index}"]`);
    el.timeline.querySelector(".clip.selected:not(.v)")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  function validLayers() {
    const [late] = lateItems();
    if (!late) return validSubtitles();
    if (shell.classList.contains("focus-view")) toggleViewer();
    showLate(late);
    toast(tx("layers.startsAfterTheVideoEnds", late.name), true);
    return false;
  }

  const lateNotice = h("div", { class: "notice warn late-items", role: "status", hidden: true });
  let lateShown = "[]";
  function drawLate() {
    const late = lateItems(), [first, ...others] = late, now = JSON.stringify(late);
    if (now === lateShown) return; // it speaks up once
    const more = late.length > JSON.parse(lateShown).length;
    lateShown = now;
    lateNotice.hidden = !first;
    if (first) lateNotice.replaceChildren(
      h("p", {}, others.length ? tx("layers.itemsPastTheEnd", first.name, plural(others.length, tx("layers.otherItem")))
        : tx("layers.startsAfterTheVideoEnds", first.name)),
      h("button", { class: "small", type: "button", onclick: () => showLate(first) }, tx("layers.showItem")));
    if (more && !el.side.contains(document.activeElement)) lateNotice.scrollIntoView({ block: "nearest" });
  }

  function addSubtitleHere() {
    if (ui.busy || !validSubtitles()) return;
    studio.stage.pause();
    const { total, subtitles } = ui.timeline;
    const start = Math.round(Math.max(0, Math.min(studio.stage.time(), total - .1)) * 1000) / 1000;
    const next = subtitles.find(line => line.start > start);
    const end = Math.round(Math.min(total, start + 3, next?.start ?? total) * 1000) / 1000;
    ui.selectedSubtitle = draft().subtitles.length;
    mutate(n => { n.subtitles.push({ start, end, text: "", i: null }); });
    studio.viewer.showSetting(".subtitle-editor textarea");
  }

  function removeSubtitle(index) {
    if (ui.busy) return;
    const sorted = ui.timeline.subtitles;
    const pos = sorted.findIndex(line => line.index === index);
    const next = (sorted[pos + 1] || sorted[pos - 1])?.index;
    ui.selectedSubtitle = next == null ? null : next > index ? next - 1 : next;
    mutate(n => { n.subtitles.splice(index, 1); });
    studio.viewer.showSetting(next == null ? "[data-add-subtitle]" : ".subtitle-editor textarea");
  }

  // Show percentages in Inspector, fractions in the shared timeline.
  function fraction(label, name, value, min, max, apply, valid = () => true, sync = null) {
    const parse = text => {
      const v = numberValue(text);
      return v >= min && v <= max && valid(v/100) ? v : undefined;
    };
    return h("label",{},label+" %",h("input",{
      type:"number",min,max,step:.1,"aria-label": name+tx("ui.percent"),
      ...draftField(round2(value*100),(n,v)=>apply(n,Number((v/100).toFixed(3))),parse,sync),
    }));
  }
  const shown = i => studio.layout.layer(i);
  const put = (n,i,values) => putLayer(server.clip,n,i,values,shown(i));
  const textPoint = i => titlePoint(shown(i),shown(i).laid || server.clip.overlays[shown(i).i]).xy;
  function textMetrics(i,sync) {
    const coord = (key,k) => fraction(key,tx("layers.title")+key,textPoint(i)[k],0,100,(n,v)=>{
      put(n,i,{position:textPoint(i).with(k,v)});
    },undefined,sync);
    return h("div",{class:"layer-fields"},coord("X",0),coord("Y",1),
      fraction(tx("ui.size"),tx("layers.titleSize"),shown(i).size ?? .06,1,40,(n,v)=>put(n,i,{size:v})));
  }
  function textLook(o, i) {
    const colour = o.color || "#FFFFFF"; // The picker has no transparency. A see-through colour keeps its own.
    const toggle = (label, checked, apply) => h("label", { class: "check" }, h("input", {
      type: "checkbox", checked, onchange: e => mutate(n => apply(n.overlays[i], e.target.checked)),
    }), label);
    return h("div", { class: "inline" },
      h("label", { class: "check" }, h("input", {
        type: "color", ...draftField(colour.slice(0, 7).toLowerCase(), (n, v) => {
          n.overlays[i].color = v.toUpperCase() + colour.slice(7);
        }),
      }), tx("layers.colour")),
      toggle(tx("inspector.onABox"), !!o.background, (row, on) => {
        row.background = on ? server.clip.overlays[row.i]?.background || server.clip.title_style?.background || TITLE_BOX : null;
      }),
      toggle(tx("layers.bold"), o.bold !== false, (row, on) => { row.bold = on; }));
  }
  function pictureMetrics(i,sync) {
    const names = ["X","Y",tx("ui.width"),tx("ui.height")];
    return h("div",{class:"layer-fields"},names.map((key,k)=>fraction(key,tx("layers.picture")+key,shown(i).box[k],
      k<2 ? 0 : .1,100,(n,v)=>put(n,i,{box:shown(i).box.with(k,v)}),
      v=>shown(i).box[(k+2)%4]+v<=1.00001,sync)));
  }
  function subtitleMetrics() {
    const d = draft(), st = server.clip;
    const look = captionStyle(st,d,shapeOf(st,d),ui.timeline?.caption_look);
    return h("div",{class:"layer-fields"},
      fraction(tx("ui.bottom"),tx("layers.subtitleBottom"),look.bottom,10,100,(n,v)=>restyle(n.set,{position:v}),
        undefined,()=>el.side.querySelector("[data-clear]")?.remove()),
      fraction(tx("ui.size"),tx("layers.subtitleSize"),d.set.caption_style?.size ?? 1,50,200,(n,v)=>restyle(n.set,{size:v})));
  }
  function clearNote() { // why some lines sit elsewhere
    const [place] = clearPlaces(server.clip,draft(),shapeOf(server.clip,draft()));
    return place && h("p",{class:"hint","data-clear":true},tx("layers.clearOfText",clock(place[0])));
  }

  // What was saved to run longer than the video does now ends with it.
  const endOf = (o) => (o.start < ui.timeline?.total ? Math.min(o.end, ui.timeline.total) : o.end);

  function layerControls(o, i) {
    const text = o.kind === "text";
    const time = (key, label, name) => h("label", {}, label, h("input", {
      type: "number", min: 0, step: 0.1, "aria-label": name,
      ...draftField(round2(key === "end" ? endOf(o) : o.start), (n, v) => { n.overlays[i][key] = v; },
        value => Number(value) >= 0 ? numberValue(value) : undefined),
    }));
    const times = h("div", { class: "layer-fields layer-times" },
      time("start", tx("subtitles.startS"), text ? tx("layers.startOfTextSeconds", i + 1) : tx("layers.startOfSeconds", o.name)),
      time("end", tx("subtitles.endS"), text ? tx("layers.endOfTextSeconds", i + 1) : tx("layers.endOfSeconds", o.name)));
    if (o.kind === "waveform") return times;
    const presets = text ? TEXT_POSITIONS : PLACES;
    const place = h("select", {
      "aria-label": text ? tx("layers.whereTextSits", i + 1) : tx("layers.whereSits", o.name),
      onchange: () => {
        const preset = presets.find(([key]) => key === place.value);
        if (!preset) return;
        mutate(n => put(n, i, text ? { position: preset[0] } : { box: [...preset[2]] }), { redrawSide: true });
        el.side.querySelector(`[data-overlay="${i}"] .layer-position select`)?.focus({ preventScroll: true });
      },
    }, h("option", { value: "", disabled: true }, tx("ui.custom")),
    presets.map(([key, label]) => h("option", { value: key }, label)));
    // Numeric changes keep focus while the selected preset follows the new coordinates.
    const sync = () => {
      const { position, box } = shown(i);
      const match = text ? position : PLACES.find(([, , fixed]) => fixed.every((v,k) => box[k] === v))?.[0];
      place.value = typeof match === "string" ? match : "";
    };
    sync();
    times.append(h("label", { class: "layer-position" }, tx("layers.position"), place));
    if (o.kind === "media") {
      const modes = [["normal", tx("layers.normal")], ["multiply", tx("layers.multiply")],
        ["screen", tx("layers.screen")], ["add", tx("layers.add")]];
      times.append(h("label", {}, tx("layers.blend"), h("select", {
        onchange: e => mutate(n => { n.overlays[i].blend = e.target.value; }),
      }, modes.map(([v, label]) => h("option", { value: v, selected: v === (o.blend || "normal") }, label)))));
    }
    const faces = o.kind === "media" && !o.sequence && h("label", { class: "opt" }, h("input", {
      type: "checkbox", checked: hides(server.clip, draft(), o).faces,
      onchange: e => {
        mutate(n => { n.overlays[i].hide = { ...structuredClone(hides(server.clip, n, n.overlays[i])), faces: e.target.checked }; }, { redrawSide: true });
        el.side.querySelector(`[data-overlay="${i}"] .opt input`)?.focus({ preventScroll: true });
      },
    }), tx("blur.blurFaces"));
    const metrics = text ? !o.panel_box && textMetrics(i, sync)
      : o.kind === "media" && !o.moving && pictureMetrics(i, sync);
    return [times, metrics, faces, text && textLook(o, i)];
  }

  // A new item is gone once removed. One that left with its shot is only put away.
  function removeOrRestore(i) {
    mutate((n) => {
      const row = n.overlays[i];
      if (row.i === null && !row.removed) n.overlays.splice(i, 1);
      else row.removed = !row.removed;
    }, { redrawSide: true });
  }

  function textForm() {
    const rows = draft().overlays.map((o, idx) => (o.kind !== "text" ? null : h("div", {
      class: `sound${o.removed ? " removed" : ""}`, role: "group", tabindex: -1,
      "data-overlay": idx, "aria-label": tx("layers.textOverlay", idx + 1),
    },
      h("div", { class: "sound-head" }, o.removed ? h("b", {}, o.text.trim() || tx("layers.newText")) // it can have left with its shot
        : h("span", { class: "meta num" }, o.i === null ? tx("layers.newText") : tx("ui.range", clock(o.start), clock(endOf(o)))),
        h("button", {
          class: "quiet small", type: "button",
          onclick: () => removeOrRestore(idx),
        }, o.removed ? tx("ui.restore") : tx("ui.remove"))),
      o.removed ? null : h(o.style === "lower-third" || o.text.includes("\n") ? "textarea" : "input", {
        "data-field": "overlay", placeholder: tx("layers.whatTheTextSays"), "aria-label": tx("layers.textOnScreen", idx + 1),
        ...draftField(o.text, (n, v) => { n.overlays[idx].text = v; }),
      }),
      !o.removed && layerControls(o, idx)))).filter(Boolean);
    const add = h("button", {
      type: "button",
      onclick: () => {
        const dur = ui.timeline?.total || server.clip.duration || 0;
        const t = Math.max(0, Math.min(studio.stage.time(), dur - 0.1)), end = round3(Math.min(dur, t + 3));
        mutate((n) => {
          n.overlays.push({ i: null, kind: "text", text: "", start: t, end: Math.max(t + 0.1, end), position: "top",
            ...server.clip.title_style, removed: false });
        }, { redrawSide: true });
        [...document.querySelectorAll('input[data-field="overlay"]')].pop()?.focus();
      },
    }, icon("plus"), tx("layers.addTextAtThePlayhead"));
    return { rows, add };
  }

  // The clip under the playhead in the saved render, and its row in the draft while that row is unchanged.
  function atPlayhead() {
    const st = server.clip, t = studio.stage.time();
    if (studio.stage.live) {
      const s = ui.timeline.segs.findLast(x=>x.t<=t);
      const r = s?.draftIndex ?? -1;
      const saved = s && st.clips[s.k];
      return { t, r, saved:saved && {...saved,t:s.t}, intact:!!saved && !clipChanged(st,draft().clips[r]) };
    }
    const saved = [...st.clips].reverse().find((x) => t >= x.t && t < x.t + x.d);
    const d = draft();
    const r = saved ? d.clips.findIndex((x) => x.i === saved.i && !x.removed) : -1;
    return { t, saved, r, intact: r >= 0 && !clipChanged(st, d.clips[r]) };
  }

  function holdFrame() {
    const { t, saved, r, intact } = atPlayhead();
    if (!saved || saved.kind === "title" || saved.kind === "color") { toast(tx("layers.moveThePlayheadOntoAVideo"), true); return; }
    if (saved.kind === "sequence") { toast(tx("layers.toHoldASequenceFrameAdd"), true); return; }
    if (saved.kind !== "clip") { toast(tx("layers.thatClipIsAStillAlready"), true); return; }
    if (!intact) { toast(tx("layers.saveTheChangesToThisClip"), true); return; }
    const { fps } = server.clip, passed = Math.round((t - saved.t) * fps), played = (frames) => frames / fps * (saved.speed || 1);
    const cut = round3(saved.in + played(passed)), middle = played(passed + .5);
    // The picture on screen: a frame of the movie shows the last one that is due before its middle.
    const at = round3((saved.reverse ? saved.out - middle : saved.in + middle) - .001);
    const name = saved.source.split("/").pop();
    mutate((n) => {
      const row = n.clips[r];
      const hold = { i: null, kind: "freeze", source: row.source, media_id: row.media_id, picture: row.picture, at, d: HOLD, newD: HOLD,
        words: [], first: null, last: null, transition: null, removed: false,
        ...Object.fromEntries(["hide", "look", "split", "filtered", "own_fit", "own_focus", "background"]
          .filter((key) => row[key]).map((key) => [key, structuredClone(row[key])])) };
      let parts = null; // the clip split at the held frame, so the hold sits where the playhead is
      let first = cut - row.in < 0.1; // the hold goes before the clip and comes in as the clip did
      if (said(row)) {
        const k = row.words.findLast((w) => w.k >= row.first && w.k <= row.last && w.s <= at)?.k;
        first ||= k === undefined;
        if (!first && k < row.last) parts = cutInTwo(server.clip, n, row, { last: k }, { first: k + 1 });
      } else if (!first && !saved.reverse && row.out - cut >= 0.1) parts = cutInTwo(server.clip, n, row, { out: cut }, { in: cut });
      if (first) [hold.transition, row.transition] = [row.transition, null];
      if (parts) n.clips.splice(r, 1, parts[0], hold, parts[1]);
      else n.clips.splice(first ? r : r + 1, 0, hold);
    }, { redrawScript: true, redrawSide: true });
    toast(tx("layers.holdsTheFrameAtForS", clock(t), HOLD, studio.shell.hasScriptPane() ? tx("layers.changeHowLongUnderClips") : tx("layers.changeHowLongInInspector")));
  }

  async function addFiles() {
    let files;
    try { files = (await api("pick", { kind: "more" })).files; } catch (err) { toast(err.message, true); return; }
    if (!files.length || !shell.isConnected) return;
    studio.assets.place(files,"clip");
  }

  async function addPicture() {
    let files;
    try { files = (await api("pick", { kind: "picture" })).files; } catch (err) { toast(err.message, true); return; }
    if (!files.length || !shell.isConnected) return;
    studio.assets.place(files.slice(0,1),"overlay");
  }

  function pictureForm() {
    const rows = draft().overlays.map((o, idx) => (o.kind === "text" ? null : h("div", {
      class: `sound${o.removed ? " removed" : ""}`, role: "group", tabindex: -1,
      "data-overlay": idx, "aria-label": tx("layers.overlay", idx + 1, o.name),
    },
      h("div", { class: "sound-head" }, h("span", {}, h("b", {}, o.name), h("span", { class: "meta num" }, o.i === null ? tx("layers.newMedia") : "")),
        h("button", {
          class: "quiet small", type: "button",
          onclick: () => removeOrRestore(idx),
        }, o.removed ? tx("ui.restore") : tx("ui.remove"))),
      !o.removed && layerControls(o, idx)))).filter(Boolean);
    const busy = !!ui.busy;
    return { rows, adds: [
      h("button", { type: "button", disabled: busy, onclick: addPicture }, icon("plus"), tx("layers.addAPictureAtThePlayhead")),
      h("button", { type: "button", disabled: busy, onclick: holdFrame }, icon("pause"), tx("layers.holdTheFrameAtThePlayhead")),
      h("button", { type: "button", disabled: busy, onclick: addFiles }, icon("film"), tx("layers.addAClipFromAnotherFile")),
    ] };
  }

  function versionsForm() {
    const st = server.clip;
    const row = (rev, note, action) => h("div", { class: "ver-row", "data-save": rev.id || "now" },
      h("span", { class: "k" }, rev.id || tx("layers.now")),
      h("span", {}, h("b", {}, REV_BY[rev.by] || rev.by),
        h("span", { class: "meta num" }, `${secs(rev.duration)}, ${shape(rev.size)}, ${plural(rev.clips, tx("ui.clipCount"))}, ${when(rev.time)}`), note),
      action);
    return h("div", { class: "items" }, row({ ...st.saved, duration: st.duration, size: st.size, clips: st.clips.length }),
      st.history.map(rev => row(rev, [
        rev.draft ? h("span", { class: "meta" }, tx("layers.unsavedChangesHereLastEdited", when(rev.draft))) : null,
        rev.outside?.length ? h("span", { class: "meta" }, tx("layers.hadChangesMadeOutsideFramxRevert", rev.outside.join("; "))) : null],
        h("button", {
          class: "quiet small", type: "button", disabled: ui.busy,
          onclick: () => studio.project.revertTo(rev.id),
        }, tx("ui.revert")))));
  }

  // What each save changed. framx rebuilds the earlier timelines for this, so it waits until the list is open.
  let saves = null;
  async function listSaves(section) {
    const { version } = server.clip;
    if (!section.open) return;
    if (saves?.version !== version) saves = { version, found: api(`clips/${server.clipId}/history`) };
    try {
      const { version: read, saves: found } = await saves.found;
      if (read !== version || section.querySelector(".saves")) return;
      for (const [id, changes] of Object.entries(found)) {
        section.querySelector(`[data-save="${id}"]`)?.append(h("div", { class: "saves" },
          !changes ? h("p", { class: "hint" }, tx("layers.filesMoved"))
            : changes.total_edits ? editList(changes) : h("p", { class: "hint" }, tx("layers.noTimelineChanges"))));
      }
    } catch (err) {
      saves = null;
      if (section.isConnected) toast(err.message, true);
    }
  }

  const backup = createBackup();
  const backupForm = () => backup(server.clip, dirty(), !!ui.busy);

  function exportForm() {
    const done = ui.exported?.clip === server.clipId && ui.exported.version === server.clip.version ? ui.exported.result : null;
    const unsaved = dirty();
    const go = h("button", {
      type: "button", disabled: !!ui.busy || !!ui.exporting || unsaved,
      onclick: async () => {
        ui.exporting = true;
        studio.assistant.drawSide();
        try {
          const result = await api(`clips/${server.clipId}/export`, {});
          if (!shell.isConnected) return;
          ui.exported = { clip: server.clipId, version: server.clip.version, result };
        } catch (err) { if (shell.isConnected) toast(err.message, true); }
        ui.exporting = false;
        if (shell.isConnected) studio.assistant.drawSide();
      },
    }, ui.exporting ? [h("span", { class: "spin" }), tx("layers.exporting")] : [icon("film"), done ? tx("layers.exportAgain") : tx("layers.exportProject")]);
    return [
      versionExport.update(server.clip, unsaved, !!ui.busy),
      backupForm(),
      h("h3", {}, tx("layers.editingProject")),
      h("p", { class: "hint" }, unsaved
        ? tx("layers.saveToExportYourProject")
        : tx("layers.exportsFcpxmlOpentimelineioAndAnySubtitles")),
      h("div", { class: "button-row" }, go, done ? h("button", {
        class: "quiet", type: "button",
        onclick: () => api("reveal", { path: done.fcpxml }).catch((err) => toast(err.message, true)),
      }, icon("folder"), tx("ui.showInFinder")) : null),
      done ? h("div", { class: "changes" }, h("p", { class: "hint" }, tx("layers.whatDiffersFromTheRender")),
        h("ul", {}, done.notes.map((x) => h("li", {}, x)))) : null,
    ];
  }

  return {
    addSubtitleHere, atPlayhead, backupForm, drawLate, exportForm, lateNotice, pictureForm, previewSubtitle, removedItems, removeSubtitle,
    restoreItem, selectSubtitle,
    soundForm, textForm, subtitleMetrics, clearNote, validLayers, listSaves, versionsForm,
  };
}
