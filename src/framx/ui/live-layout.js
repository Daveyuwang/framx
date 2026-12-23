// In a shape that the saved edit does not have, framx lays the video out anew when it renders, and it frames new shots by what they
// show. The page asks how while the user works, so the live picture already shows it. The answer is a view of the draft and never
// changes it.
import { api } from "./api.js";
import { buildSaveBody, laidOut, reshapes, sentClips, sentLayers, unframed } from "./draft.js";

export function createLayout({ draft, el, server, shell, ui }, studio) {
  let laid = null, asked = "", timer = 0, waiting = false, plain = null;

  // Called with each timeline that the page derives from the draft.
  function apply(timeline) {
    const st = server.clip, d = draft();
    plain = timeline;
    if (laid?.st !== st) laid = null;
    if (!st || !d || !unframed(st, d)) {
      clearTimeout(timer);
      asked = "";
      waiting = false;
      return timeline;
    }
    const body = { ...buildSaveBody(st, d), version: st.version };
    const layers = reshapes(st, d.set.size) && [body.overlays, body.subtitles];
    const question = JSON.stringify([server.clipId, body.version, body.clips, body.settings, layers]);
    if (question !== asked) {
      asked = question;
      waiting = true;
      clearTimeout(timer);
      timer = setTimeout(ask, laid ? 300 : 0, question, body, d);
    }
    return laidOut(st, d, timeline, laid);
  }

  async function ask(question, body, d) {
    const st = server.clip, answers = (rows, says) => new Map(rows.map((row, k) => [row, says[k]]));
    let answer = null;
    try { answer = await api(`clips/${server.clipId}/layout`, body); } catch { /* A save names what is wrong. */ }
    if (question !== asked || !shell.isConnected) return;
    waiting = false;
    if (answer) laid = { ...answer, st, draft: d, clips: answers(sentClips(d), answer.clips), overlays: answers(sentLayers(d), answer.overlays) };
    ui.timeline = laidOut(st, draft(), plain, laid);
    studio.stage.sync();
    studio.viewer.drawTime();
    if (ui.sideTab === "clip" && !el.side.contains(document.activeElement)) studio.assistant.drawSide();
  }

  // A layer as the frame shows it.
  const layer = (index) => ui.timeline?.overlays.find((o) => o.draftOverlayIndex === index) || draft().overlays[index];

  return { apply, layer, get waiting() { return waiting; } };
}
