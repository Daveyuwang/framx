// Explicit clipboard actions only. Never put a brief, path or server token in a URL.
import { tx } from "./i18n.js";
import { h, icon, toast } from "./api.js";

export function briefPrompt(f, source, plan) {
  const lines = [
    plan ? "Propose a video plan in this chat. Wait for my reply before making anything." :
      `Make ${f.count === 1 ? "one video" : f.count + " different cuts"} in this chat with framx. Keep the originals and save new files.`,
    f.want.trim(),
    source && `Source file ${JSON.stringify(source.path)}`,
    source && (f.talk ? "Edit by what is said." : "Edit by the pictures."),
    f.music && `Music file ${JSON.stringify(f.music.path)}`,
    ...f.more.map(m => `Additional footage ${JSON.stringify(m.path)}`),
    f.purpose.trim() && `For ${f.purpose.trim()}`,
    `Aim for ${f.length} seconds${f.count > 1 ? " each" : ""}. Follow any explicit time limits in my brief. Keep speech at its natural pace unless requested.`,
    f.size && (f.size === "source" ? "Keep the source dimensions." : `Output size ${f.size}.`),
    !plan && "Check each export. Give me the files and flag anything unresolved. Leave the editor closed.",
  ];
  return lines.filter(Boolean).join("\n");
}

export function editPrompt(clip, request, rules) {
  return [
    "Continue from this saved edit in chat. Read its timeline with prepare_edit and check the version before changing it.",
    `Movie ${JSON.stringify(clip.output)}`,
    `Version ${clip.version}`,
    request || "Ask me what to change before editing.",
    rules && `Apply and verify these revision rules with edit_video. ${JSON.stringify(rules)}`,
    "Keep the original. If you make a new export, verify it and tell me what changed. Leave the editor closed.",
  ].filter(Boolean).join("\n");
}

export function copyForAgent(request, library) {
  const custom = library && Object.keys(library).length;
  const prefix = ["$framx"];
  if (custom) {
    prefix.push("For this custom library, run framx locally with these variables on each command. "
      + "Use prepare-edit and edit-video for prepare_edit and edit_video. Leave settings unchanged.",
      "Library " + JSON.stringify(library));
  }
  function text() {
    const prompt = request();
    return prompt && [...prefix, prompt].join("\n");
  }
  const fallback = h("textarea", { readonly: true, rows: 5, hidden: true, "aria-label": tx("handoff.textForYourAgent") });
  const control = h("button", {
    type: "button", title: custom ? tx("handoff.copyInstructionsWithLocalFileAnd")
      : tx("handoff.copyInstructionsWithLocalFilePaths"), onclick: async () => {
      const snapshot = text();
      if (!snapshot) return;
      fallback.hidden = true;
      try {
        await navigator.clipboard.writeText(snapshot);
        if (control.isConnected) toast(tx("handoff.copiedPasteIntoYourAgentChat"));
      } catch {
        if (!control.isConnected || text() !== snapshot) return;
        fallback.hidden = false;
        fallback.value = snapshot;
        fallback.focus();
        fallback.select();
        toast(tx("handoff.selectCopyToUseThisText"));
      }
    },
  }, icon("copy"), tx("handoff.copyForAgent"));
  function sync() {
    if (!fallback.hidden && (control.disabled || fallback.value !== text())) fallback.hidden = true;
  }
  return { control, fallback, sync };
}
