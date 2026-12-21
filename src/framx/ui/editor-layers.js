import { api, clock, h, icon, mins, plural, secs, shape, toast, when } from "./api.js";
import { captionStyle, shapeOf, titlePoint } from "./stage-geometry.js";
import { clipChanged, deriveTimeline, restyle, said, TEXT_POSITIONS } from "./draft.js";
import { HOLD, PLACES, REV_BY, round2, sentenceCase } from "./editor-utils.js";

export function createLayers(context, studio) {
  const {
    dirty, draft, draftField, el, mutate, numberValue, seek, server, shell, toggleViewer, ui, versionExport,
  } = context;

  function slider(value, min, max, apply, say, label) {
    const out = h("output", { class: "num" }, say(value));
    const input = h("input", { type: "range", min, max, step: 1, "aria-label": label, ...draftField(value, apply, Number) });
    input.addEventListener("input", () => { out.textContent = say(+input.value); });
    return h("div", { class: "range" }, h("span", {}, "Volume"), input, out);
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
        }, "Keep at fixed time");
        if (da?.lost) {
          const reason = a.anchor?.reason ? `: ${sentenceCase(a.anchor.reason)}` : ".";
          pinBlock = [
            h("p", { class: "notice warn", role: "note" }, `Sound lost its moment${reason}`),
            h("div", { class: "sound-pin" }, unpinBtn),
          ];
        } else {
          const ownerIdx = da?.ownerDraftIndex;
          const clipNum = ownerIdx != null ? ownerIdx + 1 : (a.anchor?.clip != null ? a.anchor.clip + 1 : null);
          pinBlock = h("div", { class: "sound-pin num" },
            h("span", {}, `Pinned${clipNum ? ` to clip ${clipNum}` : ""} at ${mins(a.pin.at)}`),
            ownerIdx != null ? h("button", {
              class: "small", type: "button",
              onclick: () => {
                const live = deriveTimeline(server.clip, draft()).audio.find((x) => x.draftAudioIndex === idx);
                if (live?.ownerDraftIndex != null) studio.viewer.showPassage(live.ownerDraftIndex);
              },
            }, `Show clip ${clipNum}`) : null,
            unpinBtn);
        }
      }
      return h("div", { class: `sound${a.removed ? " removed" : ""}`, role: "group", tabindex: -1,
        "data-audio": idx, "aria-label": `Audio track ${idx + 1}: ${a.name}` },
        h("div", { class: "sound-head" }, icon("music"), h("b", { title: a.name }, a.name),
          h("span", { class: "meta num" }, a.tempo ? `${Math.round(a.tempo)} BPM` : a.role === "music" ? "" : a.role),
          h("button", { class: a.removed ? "quiet small" : "quiet icon", type: "button",
            "aria-label": a.removed ? "Restore" : `Remove ${a.name}`, title: a.removed ? null : `Remove ${a.name}`,
            onclick: () => {
              mutate((n) => { n.audio[idx].removed = !n.audio[idx].removed; }, { redrawScript: true, redrawSide: true });
              el.side.querySelector(`[data-audio="${idx}"] .sound-head button`)?.focus({ preventScroll: true });
            },
          }, a.removed ? "Restore" : icon("trash"))),
        pinBlock,
        a.removed ? null : [
          under
            ? slider(a.under, 0, 60,
              (n, v) => { n.audio[idx].under = v; },
              (v) => `${v} dB under the voices`, `How far ${a.name} sits under the voices`)
            : slider(a.gain, -60, 24,
              (n, v) => { n.audio[idx].gain = v; },
              (v) => `${v > 0 ? "+" : ""}${v} dB`, `Level of ${a.name}`),
          under ? h("label", { class: "check" }, h("input", {
            type: "checkbox", checked: !!a.duck,
            onchange: (e) => mutate((n) => { n.audio[idx].duck = e.target.checked ? 12 : 0; }),
          }), " Come up between the voices") : null,
          h("label", { class: "check num fade-out" }, h("span", {}, "Fade out"), h("input", {
            type: "number", min: 0, max: 30, step: 0.5, "aria-label": `Fade out of ${a.name}, seconds`,
            ...draftField(a.fade_out, (n, v) => { n.audio[idx].fade_out = v; }, Number),
          }), "s"),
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
    }, icon("plus"), "Add music…");
    const level = st.sound.loudness !== null && st.sound.loudness !== undefined
      ? h("p", { class: "hint num" }, `The whole clip plays at ${st.sound.loudness.toFixed(1)} LUFS, peaks ${st.sound.peak.toFixed(1)} dBFS.`) : null;
    return [rows, h("div", { class: "add-list" }, add), level];
  }

  function selectSubtitle(index) {
    const line = draft().subtitles[index];
    if (!line || ui.busy) return;
    const fps = server.clip.fps || 30;
    const first = line.start === server.clip.subtitles?.[line.i]?.start ? line.frame : null;
    const t = ((first ?? Math.ceil(line.start * fps - 1e-6)) + .1) / fps;
    if (shell.classList.contains("focus-view")) { studio.viewer.seekTimeline(t); return; }
    studio.stage.pause();
    if (studio.stage.live || (ui.timeline?.timingIntact && t < server.clip.duration)) seek(t);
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
    studio.clips.openRangePreview([first, last], null, { title: "Subtitle preview", onFullPreview: () => studio.viewer.openDraftPreview() });
  }

  function validSubtitles() {
    const bad = ui.timeline?.subtitles.find(line => line.problem && line.rough);
    if (!bad) return true;
    if (shell.classList.contains("focus-view")) toggleViewer();
    selectSubtitle(bad.index);
    return false;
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
  function fraction(label, name, value, min, max, apply, valid = () => true) {
    const parse = text => {
      const v = numberValue(text);
      return v >= min && v <= max && valid(v/100) ? v : undefined;
    };
    return h("label",{},label+" %",h("input",{
      type:"number",min,max,step:.1,"aria-label": name+" percent",
      ...draftField(round2(value*100),(n,v)=>apply(n,Number((v/100).toFixed(3))),parse),
    }));
  }
  function textMetrics(o,i) {
    const { xy } = titlePoint(o,server.clip.overlays[o.i]);
    const coord = (key,k) => fraction(key,"Title "+key,xy[k],0,100,(n,v)=>{
      const row = n.overlays[i];
      const point = [...titlePoint(row,server.clip.overlays[row.i]).xy];
      point[k] = v;
      row.position = point;
    });
    return h("div",{class:"layer-fields"},coord("X",0),coord("Y",1),
      fraction("Size","Title size",o.size ?? .06,1,40,(n,v)=>{ n.overlays[i].size = v; }));
  }
  function pictureMetrics(o,i) {
    const names = ["X","Y","Width","Height"];
    return h("div",{class:"layer-fields"},names.map((key,k)=>fraction(key,"Picture "+key,o.box[k],
      k<2 ? 0 : .1,100,(n,v)=>{ n.overlays[i].box[k] = v; },
      v=>draft().overlays[i].box[(k+2)%4]+v<=1.00001)));
  }
  function subtitleMetrics() {
    const d = draft(), st = server.clip;
    const look = captionStyle(st,d,shapeOf(st,d));
    return h("div",{class:"layer-fields"},
      fraction("Bottom","Subtitle bottom",look.bottom,10,98,(n,v)=>restyle(n.set,{position:v})),
      fraction("Size","Subtitle size",d.set.caption_style?.size ?? 1,50,200,(n,v)=>restyle(n.set,{size:v})));
  }

  function textForm() {
    const time = (idx, key, label, val) => h("input", {
      type: "number", min: 0, step: 0.1, "aria-label": label,
      ...draftField(+(+val).toFixed(2), (n, v) => { n.overlays[idx][key] = v; }, (text) => Number(text) >= 0 ? numberValue(text) : undefined),
    });
    const rows = draft().overlays.map((o, idx) => (o.kind !== "text" ? null : h("div", {
      class: `sound${o.removed ? " removed" : ""}`, role: "group", tabindex: -1,
      "data-overlay": idx, "aria-label": `Text overlay ${idx + 1}`,
    },
      h("div", { class: "sound-head" }, h("span", { class: "meta num" }, o.i === null ? "New text" : `${clock(o.start)} to ${clock(o.end)}`),
        h("button", {
          class: "quiet small", type: "button",
          onclick: () => mutate((n) => {
            if (n.overlays[idx].i === null) n.overlays.splice(idx, 1);
            else n.overlays[idx].removed = !n.overlays[idx].removed;
          }, { redrawSide: true }),
        }, o.removed ? "Restore" : "Remove")),
      o.removed ? null : h("input", {
        type: "text", placeholder: "What the text says", "aria-label": `Text on screen ${idx + 1}`,
        ...draftField(o.text, (n, v) => { n.overlays[idx].text = v; }),
      }),
      o.removed ? null : h("div", { class: "times" },
        "From", time(idx, "start", `Start of text ${idx + 1}, seconds`, o.start),
        "to", time(idx, "end", `End of text ${idx + 1}, seconds`, o.end), "s, at the",
        h("select", {
          "aria-label": `Where text ${idx + 1} sits`,
          onchange: (e) => { if (e.target.value) mutate((n) => { n.overlays[idx].position = e.target.value; }); },
        }, [
          ...(Array.isArray(o.position) ? [h("option", { value: "", disabled: true, selected: true }, "Custom")] : []),
          ...TEXT_POSITIONS.map(([v, label]) =>
            h("option", { value: v, selected: !Array.isArray(o.position) && o.position === v }, label)),
        ])), o.removed || o.panel_box ? null : textMetrics(o,idx)))).filter(Boolean);
    const add = h("button", {
      type: "button",
      onclick: () => {
        const dur = ui.timeline?.total || server.clip.duration || 0;
        const end = Math.round(Math.min(dur, Math.max(0.1, studio.stage.time() + 3)) * 10) / 10;
        const t = Math.round(Math.max(0, Math.min(studio.stage.time(), end - 0.1)) * 10) / 10;
        mutate((n) => {
          n.overlays.push({ i: null, kind: "text", text: "", start: t, end: Math.max(t + 0.1, end), position: "top", removed: false });
        }, { redrawSide: true });
        [...document.querySelectorAll('input[placeholder="What the text says"]')].pop()?.focus();
      },
    }, icon("plus"), "Add text at the playhead");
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
    if (!saved || saved.kind === "title" || saved.kind === "color") { toast("Move the playhead onto a video clip first.", true); return; }
    if (saved.kind === "sequence") { toast("To hold a sequence frame, add its numbered image as a still.", true); return; }
    if (saved.kind !== "clip") { toast("That clip is a still already: change how long it lasts instead.", true); return; }
    if (!intact) { toast("Save the changes to this clip first, then hold a frame in it.", true); return; }
    const speed = saved.speed || 1;
    const at = round2(saved.reverse ? saved.out - (t - saved.t) * speed : saved.in + (t - saved.t) * speed);
    const name = saved.source.split("/").pop();
    mutate((n) => {
      const row = n.clips[r];
      const hold = { i: null, kind: "freeze", source: row.source, media_id: row.media_id, picture: row.picture, at, d: HOLD, newD: HOLD, label: `${name} held at ${at}`,
        words: [], first: null, last: null, transition: null, removed: false };
      let parts = null; // the clip split at the held frame, so the hold sits where the playhead is
      if (said(row)) {
        const k = row.words.findLast((w) => w.k >= row.first && w.k <= row.last && w.s <= at)?.k;
        if (k !== undefined && k < row.last) {
          const first = { ...row, last: k };
          delete first.l_cut;
          parts = [first, studio.clips.makeContinuation(row, { first: k + 1 })];
        }
      } else if (!saved.reverse && at - row.in >= 0.1 && row.out - at >= 0.1) {
        const first = { ...row, out: at };
        delete first.l_cut;
        parts = [first, studio.clips.makeContinuation(row, { in: at })];
      }
      if (parts) n.clips.splice(r, 1, parts[0], hold, parts[1]);
      else n.clips.splice(r + 1, 0, hold);
    }, { redrawScript: true, redrawSide: true });
    toast(`Holds the frame at ${clock(t)} for ${HOLD} s. ${studio.shell.hasScriptPane() ? "Change how long under Clips." : "Change how long in Inspector."}`);
  }

  async function addFiles() {
    let files;
    try { files = (await api("pick", { kind: "more" })).files; } catch (err) { toast(err.message, true); return; }
    if (!files.length || !shell.isConnected) return;
    const { r } = atPlayhead();
    mutate((n) => {
      const rows = files.filter((f) => f.still || f.video).map((f) => (f.still
        ? { i: null, kind: "image", source: f.path, media_id: f.media_id, picture: f.picture, d: 3, newD: 3, label: f.name }
        : { i: null, kind: "clip", source: f.path, media_id: f.media_id, picture: f.picture, source_duration: f.duration, in: 0, out: round2(Math.min(f.duration || 5, 5)), speed: 1, label: f.name })
      ).map((x) => ({ ...x, words: [], first: null, last: null, transition: null, removed: false }));
      n.clips.splice(r >= 0 ? r + 1 : n.clips.length, 0, ...rows);
    }, { redrawScript: true, redrawSide: true });
    toast(files.length === 1 ? `Added ${files[0].name} after the clip at the playhead.` : `Added ${files.length} files after the clip at the playhead.`);
  }

  async function addPicture() {
    let files;
    try { files = (await api("pick", { kind: "picture" })).files; } catch (err) { toast(err.message, true); return; }
    if (!files.length || !shell.isConnected) return;
    const dur = ui.timeline?.total || server.clip.duration || 0;
    const t = round2(Math.max(0, Math.min(studio.stage.time(), dur - 0.5)));
    mutate((n) => {
      n.overlays.push({ i: null, kind: "media", path: files[0].path, media_id: files[0].media_id, name: files[0].name, start: t,
        end: round2(Math.min(dur, t + 3)), box: [...PLACES[0][2]], still: true, removed: false });
    }, { redrawSide: true });
  }

  function pictureForm() {
    const time = (idx, key, label, val) => h("input", {
      type: "number", min: 0, step: 0.1, "aria-label": label,
      ...draftField(+(+val).toFixed(2), (n, v) => { n.overlays[idx][key] = v; }, (text) => Number(text) >= 0 ? numberValue(text) : undefined),
    });
    const rows = draft().overlays.map((o, idx) => (o.kind === "text" ? null : h("div", {
      class: `sound${o.removed ? " removed" : ""}`, role: "group", tabindex: -1,
      "data-overlay": idx, "aria-label": `Overlay ${idx + 1}: ${o.name}`,
    },
      h("div", { class: "sound-head" }, h("span", {}, h("b", {}, o.name), h("span", { class: "meta num" }, o.i === null ? " new" : "")),
        h("button", {
          class: "quiet small", type: "button",
          onclick: () => mutate((n) => {
            if (n.overlays[idx].i === null) n.overlays.splice(idx, 1);
            else n.overlays[idx].removed = !n.overlays[idx].removed;
          }, { redrawSide: true }),
        }, o.removed ? "Restore" : "Remove")),
      o.removed ? null : h("div", { class: "times" },
        "From", time(idx, "start", `Start of ${o.name}, seconds`, o.start),
        "to", time(idx, "end", `End of ${o.name}, seconds`, o.end), o.kind === "waveform" ? "s" : "s,",
        o.kind === "waveform" ? null : h("select", {
          "aria-label": `Where ${o.name} sits`,
          onchange: (e) => { const at = PLACES.find(([v]) => v === e.target.value); if (at) mutate((n) => { n.overlays[idx].box = [...at[2]]; }); },
        }, [
          ...(PLACES.some(([, , b]) => JSON.stringify(b) === JSON.stringify(o.box)) ? [] : [h("option", { value: "", disabled: true, selected: true }, "Where the agent put it")]),
          ...PLACES.map(([v, label, b]) => h("option", { value: v, selected: JSON.stringify(b) === JSON.stringify(o.box) }, label)),
        ]),
        o.kind === "media" ? h("label", {}, "Blend ", h("select", {
          onchange: (e) => mutate((n) => { n.overlays[idx].blend = e.target.value; }),
        }, ["normal", "multiply", "screen", "add"].map((v) =>
          h("option", { value: v, selected: v === (o.blend || "normal") }, v[0].toUpperCase() + v.slice(1))))) : null),
      o.removed || o.kind !== "media" || o.moving ? null : pictureMetrics(o,idx)))).filter(Boolean);
    const busy = !!ui.busy;
    return { rows, adds: [
      h("button", { type: "button", disabled: busy, onclick: addPicture }, icon("plus"), "Add a picture at the playhead…"),
      h("button", { type: "button", disabled: busy, onclick: holdFrame }, icon("pause"), "Hold the frame at the playhead"),
      h("button", { type: "button", disabled: busy, onclick: addFiles }, icon("film"), "Add a clip from another file…"),
    ] };
  }

  function versionsForm() {
    const list = server.clip?.history || [];
    if (!list.length) return [];
    return [
      h("div", { class: "items" }, list.map((rev) => h("div", { class: "ver-row" },
        h("span", { class: "k" }, rev.id),
        h("span", {}, h("b", {}, REV_BY[rev.by] || rev.by),
          h("span", { class: "meta num" }, `${secs(rev.duration)}, ${shape(rev.size)}, ${plural(rev.clips, "clip")}, ${when(rev.time)}`),
          rev.outside?.length ? h("span", { class: "meta" }, `Had changes made outside framx (${rev.outside.join("; ")}); Revert renders it without them`) : null),
        h("button", {
          class: "quiet small", type: "button", disabled: ui.busy,
          onclick: () => studio.project.revertTo(rev.id),
        }, "Revert")))),
    ];
  }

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
    }, ui.exporting ? [h("span", { class: "spin" }), "Exporting…"] : [icon("film"), done ? "Export again" : "Export project"]);
    return [
      versionExport.update(server.clip, unsaved, !!ui.busy),
      h("h3", {}, "Editing project"),
      h("p", { class: "hint" }, unsaved
        ? "Save to export your project."
        : "Exports FCPXML, OpenTimelineIO and any subtitles next to the video. The project links to your original media."),
      h("div", { class: "button-row" }, go, done ? h("button", {
        class: "quiet", type: "button",
        onclick: () => api("reveal", { path: done.fcpxml }).catch((err) => toast(err.message, true)),
      }, icon("folder"), "Show in Finder") : null),
      done ? h("div", { class: "changes" }, h("p", { class: "hint" }, "What differs from the render"),
        h("ul", {}, done.notes.map((x) => h("li", {}, x)))) : null,
    ];
  }

  return {
    addSubtitleHere, atPlayhead, exportForm, pictureForm, previewSubtitle, removeSubtitle, selectSubtitle,
    soundForm, textForm, subtitleMetrics, validSubtitles, versionsForm,
  };
}
