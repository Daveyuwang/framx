// A review link is valid only on its saved output. Keep the old still in this tab for one edit session.
import { tx } from "./i18n.js";
import { h, icon, request, stamp } from "./api.js";
import { locations } from "./frame-notes.js";
import { copyForAgent, editPrompt } from "./handoff.js";
import { frameURL } from "./version-review.js";

export function createReviewPin(context, studio) {
  const { dirty, draft, goTo, server, ui } = context;
  const node = h("div", {class:"review-pin",hidden:true});
  let mark, handoff, before, dialog, jump, compare, changed = false;
  const current = () => mark && mark.id === server.clip?.id && mark.version === server.clip.version &&
    !server.clip.changed && !server.clip.replaced && !server.clip.outside?.length && !ui.newer;
  const time = () => (mark.frame + .5) / mark.fps;

  function dispose() {
    dialog?.close();
    if (before) URL.revokeObjectURL(before);
    mark = before = null;
  }
  function conflict(reason) {
    dispose();
    node.hidden = false;
    node.replaceChildren(h("span", {class:"review-conflict",role:"status"}, reason));
  }
  function sync() {
    if (!mark) return;
    if (!current()) return conflict(tx("versions.staleLink"));
    handoff.control.disabled = !!ui.busy || dirty();
    handoff.sync();
    jump.disabled = !!ui.busy || (dirty() && !ui.timeline?.timingIntact);
    compare.hidden = !changed || !before;
    compare.disabled = !!ui.busy || dirty();
  }

  function seek() {
    if (!current()) return;
    studio.stage.pause();
    goTo(time());
    studio.stage.prime(time());
  }

  function showPair() {
    if (!current() || !before || dirty()) return;
    seek();
    const title = tx("compare.compareFrames");
    const failed = h("p", {class:"version-error",role:"status",hidden:true}, tx("versions.unavailable"));
    const side = (name, src, version) => h("figure", {},
      h("figcaption", {}, name), h("img", {src, alt:name, "data-version":version, onerror:()=>{ failed.hidden=false; }}));
    dialog = h("dialog", {class:"framing-dialog review-changes", "aria-label":title,
      onkeydown:e=>e.stopPropagation(), onclose:e=>e.currentTarget.remove()},
      h("div", {class:"framing-head"}, h("h2", {}, title, "  ", mark.size, "  ", stamp(time())),
        h("button", {class:"quiet small", onclick:()=>dialog.close()}, tx("ui.close"))),
      h("div", {class:"review-pair"}, side(tx("versions.exported"), before, mark.original),
        side(tx("versions.currentSave"), frameURL(mark, mark.frame), mark.version)), failed);
    document.body.append(dialog);
    dialog.showModal();
  }

  function open(panel) {
    const match = /^review-(\d+)-(\d+)-(video|overlay|subtitle|audio|frame)-(\d+)$/.exec(panel);
    if (!match) return;
    const [, frame, version, kind, number] = match;
    const st = server.clip;
    const index = +number;
    const tracks = {video:st.clips, overlay:st.overlays, audio:st.audio, subtitle:st.subtitles};
    if (!st.fps || !(+frame < st.frames) || version !== st.version || st.changed || st.replaced ||
        st.outside?.length || (kind !== "frame" && !tracks[kind]?.[index])) return conflict(tx("versions.staleLink"));
    if (dirty() || st.draft || st.waiting) return conflict(tx("versions.draftConflict"));

    mark = { id:st.id, version, original:version, frame:+frame, fps:st.fps, size:st.size.replace("x"," × ") };
    const first = mark;
    request(frameURL(mark, mark.frame)).then(r=>r.ok ? r.blob() : null).then(blob=>{
      if (first !== mark || !blob) return;
      before = URL.createObjectURL(blob);
      sync();
    }).catch(()=>{});  // A missing still must never prevent saving.
    handoff = copyForAgent(()=>{
      if (!current() || dirty() || ui.busy) return;
      const target = kind !== "frame" && !changed ? ` Check ${kind} index ${index} (zero based).` : "";
      return editPrompt(server.clip, "Use prepare_edit on that movie with marks=" + JSON.stringify(locations([mark]))
        + " to inspect this exact output frame." + target + " Leave the other sizes untouched. Ask me what to change before editing.");
    }, st.library);
    handoff.control.className = "quiet small";
    jump = h("button", {type:"button", class:"quiet small num", onclick:seek,
      title:tx("versions.backToFrame") + tx("frameNotes.frame") + mark.frame},
      icon("mark"), mark.size, "  ", stamp(time()));
    compare = h("button", {type:"button",class:"small",onclick:showPair}, tx("compare.compareFrames"));
    node.hidden = false;
    node.replaceChildren(jump, compare, handoff.control, handoff.fallback);
    sync();
    seek();
    if (kind === "video") studio.viewer.showPassage(index === draft().cardI ? -1 : index);
    if (kind === "audio" || kind === "overlay") studio.viewer.showSetting(`[data-${kind}="${index}"]`);
    if (kind === "subtitle") {
      ui.selectedAudio = ui.selectedOverlay = null;
      ui.selectedSubtitle = index;
      studio.viewer.drawTime();
      studio.viewer.showSetting(".subtitle-editor textarea");
    }
  }

  function saved(st) {
    if (!current()) return;
    if (st.id !== mark.id || st.fps !== mark.fps || st.frames !== server.clip.frames ||
        st.size !== server.clip.size || !ui.timeline?.timingIntact) return conflict(tx("versions.timingChanged"));
    changed = true;
    mark.version = st.version;
    return seek;
  }
  return {node, open, sync, saved, dispose};
}
