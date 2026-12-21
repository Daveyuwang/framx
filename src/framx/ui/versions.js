// Export jobs live on the local server. Reattach after reloading the editor.
import { tx } from "./i18n.js";
import { RATIO, api, h, icon, toast } from "./api.js";
import { checkFraming } from "./framing.js";

const RATIOS = ["9:16", "4:5", "1:1", "16:9"];

export function createVersionExport() {
  const node = h("div", { class: "version-export" });
  let clip, pending, message, job, timer, epoch = 0, blocked = "";
  let selected = new Set(), fit = "blur", layouts = {}, dialog, limit = "";

  function dispose() {
    epoch++;
    dialog?.close();
    clearTimeout(timer);
  }

  async function sync(body) {
    dispose();
    const token = epoch;
    pending = body ? (body.cancel ? tx("ui.stopping") : tx("ui.starting")) : "";
    message = "";
    if (pending) draw();
    try {
      const response = await api(`clips/${clip.id}/versions`, body);
      if (token !== epoch) return;
      job = response.job;
      if (job?.status === "working") {
        selected = new Set(job.sizes);
        fit = job.fit;
        limit = job.max_bytes ? String(job.max_bytes / 1e6) : "";
        layouts = job.version === clip.version
          ? Object.fromEntries(Object.entries(job.layouts || {}).map(([s, x]) => [RATIO[s] || s, x])) : {};
        timer = setTimeout(() => sync(), 700);
      }
    } catch (err) {
      if (token !== epoch) return;
      message = err.message;
      // The server may still be working after a response was lost. Only retry the read.
      if (body || job?.status === "working") timer = setTimeout(() => sync(), 2000);
    }
    pending = "";
    draw();
  }

  function draw() {
    const working = job?.status === "working";
    const cancel = node.querySelector(".cancel-versions") === document.activeElement;
    const active = !!pending || working;
    const old = job?.version && job.version !== clip.version;
    const last = !old && !active && job?.result;
    const heading = h("h3", {}, tx("versions.videoVersions"));
    const note = h("p", { class: "hint" }, blocked || tx("versions.rebuildFromTheOriginalShotsCheck"));
    const warning = message || (job?.status === "failed" ? job.message :
      job?.status === "cancelled" ? tx("versions.stoppedFinishedVersionsStayInThe") :
      old ? tx("versions.theExportUsesAnEarlierSave") : last?.error || "");
    const error = warning && h("p", { class: "hint version-error", role: "status" }, warning,
      message && h("button", { class: "quiet small", onclick: () => sync() }, tx("versions.refresh")));
    if (active) {
      const stop = h("button", { class: "quiet small cancel-versions", disabled: !!pending || job?.stopping,
        onclick: () => sync({ cancel: job.id }) }, tx("versions.cancelExport"));
      node.replaceChildren(heading, h("p", { class: "hint" }, tx("versions.youCanReturnToTheLibrary")),
        h("div", { class: "version-progress" }, h("progress", { max: 100, value: job?.progress || 0, "aria-label": tx("versions.exportProgress") }),
          h("span", { class: "num" }, `${Math.floor(job?.progress || 0)}%`)),
        h("div", { class: "field-row" }, h("span", { class: "hint" },
          pending || (job.stopping ? tx("ui.stopping") : job.message)), stop), ...(error ? [error] : []));
      if (cancel) stop.focus({preventScroll:true});
      return;
    }
    const chosenLayouts = () => Object.fromEntries(Object.entries(layouts).filter(([s]) => selected.has(s)));
    const cap = h("input", { type:"number", min:.000001, max:9007199254, step:"any", inputmode:"decimal",
      value:limit, placeholder:tx("versions.noLimit"), disabled:!!blocked, oninput:e=>{limit=e.target.value;} });
    const limitRow = h("label", { class:"version-limit", title:tx("versions.1MbIs1000000") },
      tx("versions.limitPerVideoMb"), cap);
    const start = h("button", { type: "button", class:"primary", disabled: !!blocked || !selected.size,
      onclick: () => {
        if (!cap.reportValidity()) return;
        const size = cap.value ? { max_bytes:Math.floor(cap.valueAsNumber * 1e6) } : {};
        sync({ version: clip.version, sizes: [...selected], fit, layouts:chosenLayouts(), ...size });
      } }, tx("versions.createVersions"));
    const custom = h("p", {class:"hint"});
    function summary() {
      const changed = Object.keys(chosenLayouts());
      custom.hidden = !changed.length;
      custom.textContent = tx("versions.adjustedFramingFor") + changed.join(", ");
    }
    summary();
    const check = h("button", {type:"button", disabled: !!blocked || !selected.size, onclick: () => {
      const saved = clip;
      dialog = checkFraming({clip:saved, ratios:[...selected], fit, layouts,
        isCurrent:()=>!blocked && clip.id === saved.id && clip.version === saved.version,
        onApply:updated=>{ layouts = updated; summary(); }});
    }}, tx("ui.checkFraming"));
    const shapes = h("div", { class: "shape-choice version-shapes seg", role: "group", "aria-label": tx("versions.outputVersions") },
      RATIOS.map(ratio => h("button", { type: "button", "aria-pressed": String(selected.has(ratio)), disabled: !!blocked,
        onclick: e => {
          if (selected.has(ratio)) selected.delete(ratio); else selected.add(ratio);
          e.currentTarget.setAttribute("aria-pressed", String(selected.has(ratio)));
          check.disabled = start.disabled = !selected.size;
          summary();
        },
      }, h("span", { class: "ratio-glyph", "data-ratio": ratio, "aria-hidden": "true" }), ratio)));
    const mode = h("select", { "aria-label": tx("versions.versionFraming"), disabled: !!blocked, onchange: e => {fit = e.target.value;} },
      [["auto", tx("versions.autoExtendSimpleBackgrounds")], ["blur", tx("versions.fitOverABlurredBackground")], ["pad", tx("ui.fitWithPadding")], ["crop", tx("versions.cropToFill")]]
        .map(([key, label]) => h("option", { value: key, selected: fit === key }, label)));
    const children = [heading, note, shapes, mode, limitRow, custom, h("div",{class:"version-actions"}, check, start)];
    if (error) children.push(error);
    if (last?.versions.length) {
      if (last.status === "partial") {
        const rest = last.pending.map(s => RATIO[s] || s).join(", ");
        children.push(h("p", { class:"hint", role:"status" }, tx("versions.stillToExport") + rest));
      } else if (last.status === "needs_review") {
        children.push(h("p", { class:"hint", role:"status" }, tx("versions.someVersionsNeedReviewOpenThem")));
      }
      children.push(h("div", { class: "versions-done" },
        last.versions.map(r => {
          const size = r.size.join("x");
          const mix = r.mix === "pass" ? tx("versions.mixMatched") : r.mix === "fail" ? tx("versions.mixChanged") : tx("versions.mixUnverified");
          return h("a", { class: "version-result", href: `#/clip/${r.id}`, "aria-label": tx("versions.open") + size + tx("versions.version") },
            h("img", { src: `/api/clips/${r.id}/thumb?t=${(r.duration / 2).toFixed(2)}&v=${r.version}`, alt: "" }),
            h("span", {}, h("b", {}, RATIO[size] || size),
              r.bytes ? h("span", { class:"file-bytes num", title:r.bytes.toLocaleString()+tx("versions.bytes") },
                r.bytes < 10000 ? Math.ceil(r.bytes / 1000) + " KB" : (r.bytes / 1e6).toFixed(2) + " MB") : null,
              h("span", { class: "meta" }, size.replace("x"," × ") + " / " + mix + (r.status === "needs_review" ? tx("versions.review") : ""))), icon("right"));
        }),
        h("p", { class: "hint" }, tx("versions.openEachCutToCheckFraming")),
        ...(last.notes || []).map(s => h("p", { class: "hint" }, s)),
        h("button", { class: "quiet small", onclick: () => api("reveal", {path:last.versions[0].output})
          .catch(e=>toast(e.message,true)) }, icon("folder"), tx("versions.showVersionsInFinder"))));
    }
    node.replaceChildren(...children);
    if (cancel) (node.querySelector(".version-result") || start).focus({preventScroll:true});
  }

  function update(st, unsaved, busy) {
    const first = clip?.id !== st.id;
    const next = unsaved ? tx("versions.saveToExportYourChanges") : st.changed || st.replaced || st.outside?.length
      ? tx("versions.thisFileHasExternalChangesReopen") : busy ? tx("versions.waitForTheCurrentSave") : "";
    const changed = first || blocked !== next || clip.version !== st.version;
    if (changed) dialog?.close();
    if (first || clip.version !== st.version) layouts = {};
    clip = st;
    blocked = next;
    if (first) {
      job = message = null;
      selected = new Set();
      limit = "";
      fit = "blur";
      sync();
    }
    if (changed) draw();
    return node;
  }
  return { update, dispose };
}
