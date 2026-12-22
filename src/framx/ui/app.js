// One page with hash routes. Clear each screen before showing the next.
import { tx } from "./i18n.js";
import { $, api, closePop, go, h, toast, topbar } from "./api.js";
import { editor } from "./editor.js";
import { remembers } from "./memory.js";
import { brief, home } from "./new-clip.js";
import { quickCut } from "./quick-cut.js";
import { settings } from "./settings.js";

$("pop").setAttribute("aria-label", tx("ui.word"));
let cleanup = null;
let routeSeq = 0;
async function runView(view, arg) {
  const seq = ++routeSeq;
  if (cleanup) { cleanup(); cleanup = null; }
  closePop();
  $("view").replaceChildren();
  const isCurrent = () => seq === routeSeq;
  try {
    const done = (await view(arg, isCurrent)) || null;
    if (!isCurrent()) {
      if (done) done();
      return;
    }
    cleanup = done;
    if (seq > 1) $("view").querySelector(".mem-content, .settings-content, .brief-main, .page .clips")?.classList.add("panel-enter");
  } catch (err) {
    if (!isCurrent()) return;
    $("view").replaceChildren(h("div", { class: "page narrow" },
      h("div", { class: "notice error" }, err.message),
      h("p", {}, h("a", { href: "#/" }, tx("app.backToHome")))));
  }
}

// A view with unsaved work gives its cleanup a canLeave() that asks the user. Once they agree, the next
// route goes ahead without asking again. Each entry the app shows carries its place in history (state.i), so
// staying after Back, Forward or a typed address returns to the view's own entry and keeps history as it was.
let shown = null;
let shownAt = 0;
let restoring = false;
let leaveAgreed = false;
function mayLeave() {
  if (!leaveAgreed && cleanup?.canLeave && !cleanup.canLeave()) return false;
  leaveAgreed = true;
  return true;
}

// Ask before a link changes the address, so staying leaves history as it was.
document.addEventListener("click", (e) => {
  const a = e.target.closest?.('a[href^="#"]');
  if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  if (a.getAttribute("href") !== location.hash && !mayLeave()) e.preventDefault();
});

async function route() {
  if (restoring) {  // the step back to the view's own entry after the user chose to stay
    restoring = false;
    if (location.href === shown) return;
  }
  // Back, Forward or a typed address have already moved: staying goes back to the view's entry.
  if (shown !== null && location.href !== shown && !mayLeave()) {
    // A new entry sits right after the view's own; give it that place now, so a later jump onto it is counted right.
    if (!Number.isInteger(history.state?.i)) history.replaceState({ ...history.state, i: shownAt + 1 }, "");
    restoring = true;
    history.go(shownAt - history.state.i || -1);
    return;
  }
  leaveAgreed = false;
  if (!Number.isInteger(history.state?.i)) history.replaceState({ ...history.state, i: shown === null ? 0 : shownAt + 1 }, "");
  shownAt = history.state.i;
  shown = location.href;
  const [page = "", id, panel] = location.hash.replace(/^#\/?/, "").split("/");
  const views = {
    "": home,
    new: brief,
    cut: quickCut,
    review: reviewCard,
    run: (x, isCurrent) => editor("run", x, undefined, isCurrent),
    clip: (x, isCurrent) => editor("clip", x, panel, isCurrent),
    remembers,
    settings: (x, isCurrent) => settings(x, isCurrent, panel),
  };
  const view = views[page] || home;
  await runView(view, id);
}

// Run the same self-contained card as chat, restricted to this one local clip.
async function reviewCard(id, isCurrent) {
  topbar({ crumb: [h("a", { href: "#/" }, tx("ui.library")), " / ", h("b", {}, tx("ui.review"))] });
  const frame = h("iframe", { class: "review-frame", title: tx("app.clipReview"), src: "/review-card.html" });
  const send = msg => frame.contentWindow?.postMessage({ jsonrpc: "2.0", ...msg }, location.origin);
  const url = new URL(`/#/clip/${id}`, location.origin).href;
  const payload = async scrub => ({ ...await api(`clips/${id}/card?scrub=${Number(scrub)}`), editor_url: url, localClip: id });
  async function receive(event) {
    const m = event.data;
    if (!isCurrent() || event.source !== frame.contentWindow || event.origin !== location.origin || m?.jsonrpc !== "2.0") return;
    const reply = result => send({ id: m.id, result });
    try {
      if (m.method === "ui/initialize") {
        reply({ hostCapabilities: { serverTools: {} }, hostContext: { theme: document.documentElement.dataset.theme, locale: document.documentElement.lang } });
        send({ method: "ui/notifications/tool-result", params: { structuredContent: await payload(false) } });
      } else if (m.method === "ui/notifications/size-changed") {
        frame.style.height = Math.ceil(m.params.height) + "px";
      } else if (m.method === "tools/call" && m.params.name === "framx_app_action") {
        const args = m.params.arguments;
        if (args.action === "open") {
          window.__framxStart = args.at ?? null;
          reply({ structuredContent: { opened: true } });
          go(`#/clip/${id}`);
        } else if (args.action === "done") {
          // Library reviews have no waiting chat session.
          reply({ structuredContent: { notified: 0 } });
          go("#/");
        } else if (args.action === "select") {
          reply({ structuredContent: await payload(!!args.scrub) });
        } else if (["confirm", "forget"].includes(args.action)) {
          await api(args.action, { id: args.id });
          reply({});
        }
      }
    } catch (err) {
      if (isCurrent()) {
        reply({ isError: true, content: [{ text: err.message }] });
        toast(err.message, true);
      }
    }
  }
  const theme = new MutationObserver(() => send({ method: "ui/notifications/host-context-changed",
    params: { theme: document.documentElement.dataset.theme } }));
  theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  addEventListener("message", receive);
  $("view").replaceChildren(h("section", { class: "page review-page" },
    h("h1", {}, tx("ui.review")), frame));
  return () => { theme.disconnect(); removeEventListener("message", receive); };
}

// The key reached us in the address; the server set a cookie, so drop it from the address bar.
const _params = new URLSearchParams(location.search);
window.__framxEid = _params.get("eid") || "";
window.__framxLaunch = _params.get("launch");
window.__framxStart = _params.get("start");
if (_params.has("k")) {
  _params.delete("k");
  _params.delete("launch");
  _params.delete("start");
  const query = _params.toString();
  history.replaceState(null, "", location.pathname + (query ? "?" + query : "") + location.hash);
}
addEventListener("hashchange", route);
route();
