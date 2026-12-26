// The Mac picks all folders. Only a one-use preview token goes back to the server.
import { api, facts, go, h, icon, plural, toast } from "./api.js";
import { tx } from "./i18n.js";

function transfer(backup) {
  const node = h("div", { class: "project-transfer", onkeydown: e => {
    if (e.key === "Escape" && preview && !pending) {
      e.stopPropagation();
      reset();
    }
  } });
  let clip, blocked, preview, saved, pending = "", message = "", include = true, generation = 0;

  function reset() {
    preview = null;
    draw();
    node.querySelector("button").focus();
  }

  async function run(confirm) {
    const turn = ++generation;
    const endpoint = confirm ? "transfer" : backup ? `clips/${clip.id}/backup` : "restore";
    const body = confirm ? { token: preview.token } : backup ? { version: clip.version, include_media: include } : {};
    message = "";
    saved = null;
    pending = !confirm ? tx("backup.checking") : backup ? tx("backup.copying") : tx("backup.restoring");
    draw();
    try {
      const data = await api(endpoint, body);
      if (generation !== turn || !node.isConnected) return;
      preview = !confirm && data.token ? data : null;
      if (data.occupied) {
        message = tx("backup.occupied", data.occupied);
        toast(tx("backup.failed"), true);
      }
      if (confirm) {
        saved = data;
        toast(backup ? tx("backup.backedUp") : tx("backup.restored"));
        if (!backup) go("#/clip/" + data.id);
      }
    } catch (error) {
      if (generation !== turn) return;
      message = [tx("backup.failed"), " ", h("span", { lang: "en" }, error.message)];
      preview = null;
    } finally {
      if (generation === turn) {
        pending = "";
        draw();
        if (node.isConnected) node.querySelector("button:not(:disabled)")?.focus();
      }
    }
  }

  function draw() {
    const rows = [];
    if (backup) rows.push(h("h3", {}, tx("backup.backup")));
    if (preview) {
      const files = preview.movies.length + preview.earlier;
      const [unit, divisor] = preview.bytes < 1e6 ? ["KB", 1e3] : preview.bytes < 1e9 ? ["MB", 1e6] : ["GB", 1e9];
      const size = (preview.bytes / divisor).toLocaleString(undefined, { maximumSignificantDigits: 3 });
      rows.push(h("p", { class: "facts num" }, facts([plural(files, tx("ui.videoCount")),
        preview.saves && plural(preview.saves, tx("backup.save")), plural(preview.media.length, tx("backup.source")),
        `${size}\u00a0${unit}`])),
        h("p", { class: "hint" }, tx("backup.newFolder", preview.directory)));
      if (preview.transcripts) rows.push(h("p", { class: "hint" }, tx("backup.transcripts")));
      if (!preview.include_media && preview.media.length)
        rows.push(h("p", { class: "hint" }, backup ? tx("backup.keepOriginals") : tx("backup.inPlace")));
      const list = [...preview.movies.map(name => name.split("/").pop()), ...preview.earlier_movies,
        ...preview.media.map(name => preview.relinked?.[name] || name)];
      rows.push(h("details", {}, h("summary", {}, tx("backup.files")),
        h("ul", {}, list.map(name => h("li", {}, name)))));
    } else if (backup) {
      rows.push(h("p", { class: "hint" }, blocked || tx("backup.description")),
        h("label", { class: "check" }, h("input", { type: "checkbox", disabled: !!pending || !!blocked, checked: include,
          onchange: e => { include = e.target.checked; } }), tx("backup.include")));
    }
    const label = backup ? tx("backup.chooseDestination") : tx("backup.chooseBackup");
    const action = preview ? backup ? tx("backup.create") : tx("backup.restore") : label;
    const primary = h("button", { type: "button", class: backup || preview ? "" : "quiet",
      disabled: !!pending || !!blocked, onclick: () => run(!!preview) },
      pending ? [h("span", { class: "spin" }), pending] : [icon(preview ? "copy" : "folder"), action]);
    const cancel = h("button", { type: "button", class: "quiet", onclick: reset }, tx("ui.cancel"));
    rows.push(h("div", { class: "button-row" }, primary, preview && !pending && cancel));
    if (message) rows.push(h("p", { role: "alert", class: "hint" }, message));
    if (backup && saved && !preview) rows.push(h("div", { class: "button-row" },
      h("span", { class: "hint" }, tx("backup.saved", saved.directory)),
      h("button", { type: "button", class: "quiet", onclick: () =>
        api("reveal", { path: saved.directory }).catch(err => toast(err.message, true)) }, icon("folder"), tx("ui.showInFinder"))));
    node.replaceChildren(...rows);
  }

  function update(next, unsaved, busy) {
    const stop = unsaved || busy ? tx("backup.saveFirst") : "";
    const changed = clip?.id !== next?.id || clip?.version !== next?.version;
    if (changed || blocked !== stop) {
      generation++;
      if (changed) saved = null;
      clip = next;
      blocked = stop;
      preview = null;
      pending = message = "";
      draw();
    }
    return node;
  }
  return update;
}

export const createBackup = () => transfer(true);
export const restoreBackup = () => transfer(false)();
