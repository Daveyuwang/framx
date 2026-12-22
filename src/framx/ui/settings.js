import { tx } from "./i18n.js";
import { $, AGENTS, api, h, icon, toast, topbar } from "./api.js";

// ---------- settings ----------
// The app's port changes between launches. Keep the choice in app.json and resolve System per display.
const appearanceBus = window.BroadcastChannel && new BroadcastChannel("framx-appearance");
let modeRevision = 0;
let savingMode = false;

function displayMode(mode) {
  document.documentElement.dataset.appearance = mode;
  resolveAppearance();
  const input = document.querySelector('.theme-options input[value="' + mode + '"]');
  if (input) input.checked = true;
}

async function refreshMode() {
  if (savingMode) return;
  const request = ++modeRevision;
  try {
    const { appearance } = await api("settings");
    if (request === modeRevision && appearance && appearance !== document.documentElement.dataset.appearance)
      displayMode(appearance);
  } catch { /* Keep the last working theme if the local server is unavailable. */ }
}
addEventListener("focus", refreshMode);
if (appearanceBus) appearanceBus.onmessage = refreshMode;

async function chooseMode(event) {
  preferenceRevision++;
  const group = event.target.closest("fieldset");
  const previous = document.documentElement.dataset.appearance;
  displayMode(event.target.value);
  if (savingMode) return;
  modeRevision++;
  savingMode = true;
  group.setAttribute("aria-busy", "true");
  let saved = previous;
  try {
    // Keep the preview instant and serialize writes. Skip intermediate keyboard choices.
    while (saved !== document.documentElement.dataset.appearance) {
      const next = document.documentElement.dataset.appearance;
      try {
        await api("settings", { appearance: next });
        saved = next;
      } catch (err) {
        if (next !== document.documentElement.dataset.appearance) continue;
        displayMode(saved);
        toast(tx("settings.couldNotSaveTheAppearance") + err.message, true);
        break;
      }
    }
  } finally {
    preferenceRevision++;
    savingMode = false;
    group.removeAttribute("aria-busy");
    appearanceBus?.postMessage("changed");
  }
}

// The same small landscape appears on the editor display and the memory filmstrip.
export function landscape(night) {
  const scene = h("span", { class: "landscape " + (night ? "night" : "day"), "aria-hidden": "true" });
  scene.innerHTML = `<svg viewBox="0 0 150 73" preserveAspectRatio="xMidYMid slice">
    <circle cx="98" cy="28" r="12" class="sun"/>
    <path class="far" d="M0 46 21 30 35 39 63 19 87 41 109 36 130 20 150 43V73H0Z"/>
    <path class="near" d="m0 22 18 10 25 5 31 14 22-3 21-9 12-1 21-13v48H0Z"/>
    <path class="lake" d="M0 51H150V73H0Z"/>
    <path class="glint" d="M86 53h23l-15 2 12 2-30 2 17-3zM83 63l18-2-5 2z"/>
    <path class="ridge" d="M0 43l14 5 21 2 15 5-20 1 38 7L19 73H0Zm150 0-8 5-20 6 6 1 22-3ZM87 73l29-9 10-5 24-2v16Z"/>
    <path class="birds" d="M36 18q3-1 5 2 1-4 5-4m-19-4q2 0 3 1 1-3 4-3" fill="none" stroke-width="1.4" stroke-linecap="round"/>
  </svg>`;
  return scene;
}

function appearanceOptions() {
  function preview(mode) {
    return h("span", { class: "mini-editor " + mode },
      h("span", { class: "mini-tools" }), landscape(mode === "dark"), h("span", { class: "mini-timeline" }));
  }
  return h("fieldset", { class: "theme-options", "aria-label": tx("settings.appearance"), onchange: chooseMode },
    [["system", tx("settings.system")], ["light", tx("settings.light")], ["dark", tx("settings.dark")]].map(([value, label]) =>
      h("label", { class: "theme-choice" },
        h("input", { type: "radio", name: "appearance", value, checked: document.documentElement.dataset.appearance === value }),
        h("span", { class: "theme-preview", "aria-hidden": "true" },
          preview(value === "dark" ? "dark" : "light"), value === "system" ? preview("dark") : null),
        h("span", { class: "theme-caption" }, label, icon("check")))));
}

let preferenceRevision = 0;

function settingSelect(key, label, options, initial, explain) {
  let current = initial;
  const hint = explain && h("p", { id: "hint-" + key }, explain(current));
  const select = h("select", { id: "setting-" + key, "aria-describedby": hint?.id,
    onchange: async () => {
      const value = select.value;
      const focused = document.activeElement === select;
      preferenceRevision++;
      select.disabled = true;
      try {
        const saved = await api("settings", { [key]: value });
        current = saved[key];
        // Reload this settings page only. Never replace an editor in a different tab.
        if (key === "language" && select.isConnected) return location.reload();
        if (hint) hint.textContent = explain(current);
        toast(label + tx("settings.saved"));
      } catch (err) { toast(err.message, true); }
      finally {
        preferenceRevision++;
        select.value = current;
        select.disabled = false;
        if (focused && document.activeElement === document.body) select.focus({preventScroll:true});
      }
    } }, options.map(([value, name]) => h("option", { value, selected: current === value }, name)));
  select.sync = value => {
    if (select.disabled || current === value) return;
    select.value = current = value;
    if (hint) hint.textContent = explain(value);
  };
  return h("div", { class: "setting-row" }, h("div", {}, h("label", { for: "setting-" + key }, label), hint),
    select);
}

function modelName(value) {
  if (!value) return tx("settings.defaultModel");
  const claude = value.match(/^claude-(opus|sonnet|haiku)-(\d+)-(\d+)$/);
  if (claude) return claude[1][0].toUpperCase() + claude[1].slice(1) + " " + claude[2] + "." + claude[3];
  const gpt = value.match(/^gpt-([\d.]+)-(astra|sol|terra|luna)$/);
  if (gpt) return "GPT-" + gpt[1] + " " + gpt[2][0].toUpperCase() + gpt[2].slice(1);
  return value;
}

export function modelSummary(config) {
  const level = config.effort === "auto" ? tx("ui.auto") : config.effort;
  return [h("span", { class: "model-name", title: config.model }, modelName(config.model)),
    h("span", { class: "effort", title: tx("settings.reasoningEffort") },
      icon("effort", tx("settings.reasoningEffort")), level)];
}

export function agentMark(id) {
  const mark = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  mark.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(mark.namespaceURI, "use");
  use.setAttribute("href", "/agents.svg#" + id);
  mark.append(use);
  return h("span", { class: "agent-mark" }, mark);
}

// Keep controls and unfinished IDs in place while login probes or other settings change.
function agentRow(agent, initial) {
  const id = agent.id;
  const summary = h("span", { class: "model-summary" });
  const badge = h("span", { class: "state-tag" });
  const warning = h("p", { class: "agent-warning", hidden: true });
  const details = h("dl", {});
  const connection = h("details", { class: "connection" },
    h("summary", {}, icon("chevron"), tx("settings.connectionDetails")), h("div", { class: "reveal" }, details));
  const saved = h("span", { class: "saved-state", role: "status" });
  const source = h("p", { id: "model-help-" + id });
  const model = h("select", { id: "model-" + id, "aria-describedby": source.id, onchange() {
    if (model.value === "+add") {
      model.value = selected;
      form.hidden = false;
      input.focus();
    } else save({ model: model.value }, model);
  } });
  const effort = h("select", { id: "effort-" + id, onchange: () => save({ effort: effort.value }, effort) });
  const error = h("p", { id: "model-error-" + id, role: "alert" });
  const input = h("input", { type: "text", required: true, maxlength: 160, autocomplete: "off", spellcheck: "false",
    "aria-describedby": error.id, placeholder: id === "opencode" ? "provider/model" : tx("settings.exactModelId"),
    oninput() { error.textContent = ""; },
    onkeydown(event) { if (!event.isComposing && event.key === "Escape") cancel(); } });
  function cancel() {
    input.value = "";
    error.textContent = "";
    form.hidden = true;
    model.focus();
  }
  const form = h("form", { hidden: true, class: "add-model", onsubmit(event) {
    event.preventDefault();
    const value = input.value.trim();
    if (!value || value === "auto") {
      error.textContent = tx("settings.enterAModelId");
      input.focus();
      return;
    }
    save({ model: value }, input);
  } }, h("label", { class: "field" }, tx("settings.customModelId"), input),
    h("button", { type: "submit" }, tx("settings.addAndUse")),
    h("button", { type: "button", class: "quiet", onclick: cancel }, tx("ui.cancel")), error);
  const remove = h("button", { class: "quiet", onclick: () => save({ remove: selected }, remove) }, tx("settings.removeModel"));
  const row = h("details", { class: "setup-row agent-config", id: "agent-" + id },
    h("summary", {}, agentMark(id), h("span", { class: "agent-name" }, agent.name), summary, badge, icon("chevron")),
    h("div", { class: "reveal" }, h("div", { class: "setup-info" },
      warning,
      h("div", { class: "model-fields" }, h("label", { class: "field" }, tx("settings.model"), model),
        h("label", { class: "field" }, tx("settings.reasoningEffort"), effort)),
      form, h("div", { class: "model-help" }, source, remove),
      h("div", { class: "agent-more" }, connection, saved))));
  let current, selected, savedTimer;
  function display(config) {
    current = config;
    selected = config.from === "framx" ? config.model : "auto";
    const option = (id, name) => h("option", { value: id, title: name && name !== id ? id : null }, name || id);
    const group = (title, ids) => h("optgroup", { label: title }, ids.map(id => option(id, modelName(id))));
    const custom = config.custom.filter(x => !config.presets.includes(x));
    if (selected !== "auto" && !custom.includes(selected) && !config.presets.includes(selected)) custom.push(selected);
    summary.replaceChildren(...modelSummary(config));
    model.replaceChildren(option("auto", tx("ui.auto")), group(tx("settings.presets"), config.presets),
      ...(custom.length ? [group(tx("ui.custom"), custom)] : []), option("+add", tx("settings.addModel")));
    model.value = selected;
    model.title = config.model || tx("ui.auto");
    const levels = Object.hasOwn(config.by_model, config.model) ? config.by_model[config.model] : config.levels;
    effort.replaceChildren(option("auto", tx("ui.auto")), ...levels.map(x => option(x)));
    effort.value = config.effort;
    effort.disabled = id === "opencode" && selected === "auto";
    const customID = config.custom.includes(selected);
    source.textContent = effort.disabled ? tx("settings.selectAProviderModelToSet") :
      id === "opencode" ? tx("settings.useAVariantYourProviderSupports") :
      selected === "auto" && config.auto ? (config.from === "opening session" ? tx("settings.usingTheOpeningSessions", modelName(config.auto))
        : tx("settings.usingYourOwnSetting", modelName(config.auto), agent.name)) :
      customID ? tx("settings.availabilityIsCheckedAtLaunch") : "";
    source.hidden = !source.textContent;
    remove.hidden = !customID;
    showConnection();
  }
  function showConnection() {
    const line = (label, value, code) => value ? h("div", {}, h("dt", {}, label),
      h("dd", {}, code ? h("code", {}, value) : value)) : null;
    const info = [line(tx("settings.account"), agent.ready && agent.detail?.replace(/^signed in (with a |using |with )/, "")),
      line(tx("settings.modelId"), current.model, true), line(tx("settings.version"), agent.version), line(tx("settings.executable"), agent.path, true)].filter(Boolean);
    details.replaceChildren(...info);
    connection.hidden = !info.length;
  }
  async function save(patch, trigger) {
    if (row.hasAttribute("aria-busy")) return;
    preferenceRevision++;
    clearTimeout(savedTimer);
    saved.replaceChildren();
    row.setAttribute("aria-busy", "true");
    const controls = row.querySelectorAll("input,select,button");
    controls.forEach(n => n.disabled = true);
    try {
      const result = await api("settings?models=1", { agents: { [id]: patch } });
      current = result.models[id];
      if (trigger === input || trigger === model) {
        form.hidden = true;
        error.textContent = "";
        if (trigger === input) input.value = "";
      }
      saved.replaceChildren(icon("check"), tx("ui.saved"));
      savedTimer = setTimeout(() => saved.replaceChildren(), 1600);
    } catch (err) {
      if (trigger === input) error.textContent = err.message;
      else toast(err.message, true);
    }
    finally {
      preferenceRevision++;
      row.removeAttribute("aria-busy");
      controls.forEach(n => n.disabled = false);
      display(current);
      if (document.activeElement === document.body && row.open)
        (trigger === effort ? effort : trigger === input && !form.hidden ? input : model).focus({ preventScroll: true });
    }
  }
  row.sync = (config, status) => {
    if (status) {
      agent = status;
      badge.className = "state-tag" + (agent.ready ? " ready" : agent.path ? " warn" : "");
      badge.replaceChildren(...(agent.ready ? [icon("check"), tx("ui.ready")] :
        [agent.checking ? tx("ui.checking") : agent.path ? tx("settings.checkSetup") : tx("settings.notInstalled")]));
      warning.hidden = agent.ready || !agent.detail;
      warning.textContent = warning.hidden ? "" : agent.detail;
      if (current) showConnection();
    }
    if (config && !row.hasAttribute("aria-busy") && JSON.stringify(config) !== JSON.stringify(current)) display(config);
  };
  row.sync(initial, agent);
  return row;
}

function serviceRow(glyph, label, config, summary, detail, setup) {
  return h("details", { class: "setup-row" },
    h("summary", {}, icon(glyph), h("div", {}, label, h("p", {}, summary)),
      h("span", { class: "state-tag" + (config.configured ? " ready" : config.error ? " warn" : "") },
        config.configured ? tx("ui.on") : config.error ? tx("settings.checkSetup") : tx("ui.off")), icon("chevron")),
    h("div", { class: "reveal" }, h("div", { class: "setup-info" }, config.configured ? detail :
      h("p", {}, config.error || tx("settings.toEnableSetTheseVariablesAnd"), h("code", {}, setup)))));
}

export async function settings(target, isCurrent, agentId) {
  topbar({ nav: "settings" });
  const page = h("div", { class: "page preferences settings-page" });
  const main = h("div", { class: "settings-content" });
  const nav = h("nav", { class: "pref-nav", "aria-label": tx("settings.settingsSections") });
  const sidebar = h("aside", {}, nav);
  const sections = [];
  let destination;
  function section(glyph, label, ...content) {
    const heading = h("h2", { tabindex: -1 }, label);
    const block = h("section", { class: "settings-section" }, heading, ...content);
    const jump = h("button", { class: "quiet", onclick: () => {
      heading.focus({ preventScroll: true });
      block.scrollIntoView({ block: "start" });
      destination = { block, y: scrollY };
      markCurrent();
    } }, icon(glyph), label);
    nav.append(jump);
    main.append(block);
    sections.push({ block, jump, glyph });
  }
  page.append(h("div", { class: "page-head" }, h("h1", {}, tx("ui.settings"))),
    h("div", { class: "pref-layout" }, sidebar, main));
  section("appearance", tx("settings.appearance"), h("p", { class: "section-note" }, tx("settings.systemFollowsYourMac")),
    appearanceOptions(),
    h("div", { class: "setup-list" },
      settingSelect("language", tx("settings.language"),
        [["system", tx("settings.system")], ["en", "English"], ["zh", "简体中文"]],
        document.documentElement.dataset.language)));
  const pending = h("p", { class: "inline muted", role: "status" }, h("span", { class: "spin" }), tx("settings.checkingAgents"));
  main.append(pending);
  $("view").replaceChildren(page);
  const d = await api("about?quick=1");
  if (!isCurrent()) return;
  pending.remove();
  sidebar.append(h("p", { class: "app-version num" }, icon("mark"), "framx " + d.version));
  const rows = d.agents.map(a => agentRow(a, d.models[a.id]));
  const agents = h("div", { class: "setup-list" }, rows);
  let revision = 0;
  function sync(result, rev) {
    if (!isCurrent()) return;
    // Login probes can finish after a faster preference patch. Keep only their status in that case.
    const current = rev === preferenceRevision;
    rows.forEach((row, i) => row.sync(current && result.models[d.agents[i].id], result.agents?.[i]));
    if (!current) return;
    for (const key of ["access", "agent", "language"]) $("setting-" + key).sync(result.settings[key]);
    const folder = main.querySelector(".folders code");
    if (folder.textContent !== result.settings.clips) folder.textContent = result.settings.clips;
    if (!savingMode && result.settings.appearance !== document.documentElement.dataset.appearance) displayMode(result.settings.appearance);
  }
  const refresh = h("button", { class: "quiet", onclick: async () => {
    refresh.disabled = true;
    refresh.replaceChildren(h("span", { class: "spin" }), tx("ui.checking"));
    try {
      const request = ++revision, rev = preferenceRevision;
      const result = await api("about?fresh=1");
      if (isCurrent() && request === revision) {
        sync(result, rev);
        toast(tx("settings.agentStatusUpdated"));
      }
    } catch (err) { toast(err.message, true); }
    finally {
      refresh.replaceChildren(icon("refresh"), tx("ui.checkAgain"));
      refresh.disabled = false;
    }
  } }, icon("refresh"), tx("ui.checkAgain"));
  section("agents", tx("settings.agents"), h("p", { class: "section-note" }, tx("settings.modelAndEffortChangesApplyTo")),
    h("div", { class: "setup-list" },
    settingSelect("agent", tx("settings.defaultAgent"), Object.entries(AGENTS), d.settings.agent),
    settingSelect("access", tx("settings.toolAccess"), [["own", tx("settings.agentPermissions")], ["full", tx("settings.fullAccess")]], d.settings.access,
      access => access === "own" ? tx("settings.actionsThatNeedApprovalAreBlocked") :
        tx("settings.allowsCommandsDownloadsFileChangesAnd"))),
    h("div", { class: "setup-head" }, h("h3", {}, tx("settings.agentStatus")), refresh),
    agents);
  const c = d.cloud, g = d.generator || {}, lim = g.limits || {}, speech = d.voice_cloud || {};
  const mediaModels = [g.image_model, g.video_model].filter(Boolean).join(tx("settings.and"));
  section("cloud", tx("settings.cloudServices"), h("div", { class: "setup-list" },
    serviceRow("waveform", tx("settings.cloudListener"), c,
      c.configured ? c.model + tx("settings.on") + c.host : tx("settings.optionalSecondCheckForUnclearSpeech"),
      tx("settings.whenLocalTranscriptsDisagreeFramxSends"),
      "FRAMX_CLOUD_BASE_URL, FRAMX_CLOUD_API_KEY, FRAMX_CLOUD_MODEL"),
    serviceRow("film", tx("settings.generator"), g,
      g.configured ? mediaModels + tx("settings.on") + g.host : tx("settings.createImagesAndShortVideoShots"),
      g.configured && !g.video_model ? tx("settings.imagesOnly", lim.images, lim.daily_images)
        : tx("settings.eachMaterialFolderAllowsImagesAnd", lim.images, lim.video_seconds, lim.daily_images, lim.daily_video_seconds),
      tx("settings.framxGenApiKeyRequiredFramx")),
    serviceRow("waveform", tx("settings.voiceProvider"), speech, tx("settings.localByDefault"),
      tx("settings.voiceCosts", speech.chars, speech.daily),
      "FRAMX_VOICE_PROVIDER=elevenlabs, FRAMX_VOICE_API_KEY, FRAMX_VOICE_ID")));
  section("storage", tx("settings.storage"),
    h("div", { class: "setup-list folders" }, [[tx("settings.newClips"), d.settings.clips], [tx("settings.preferencesAndReviews"), d.data],
      [tx("settings.transcriptsAndRenders"), d.cache]].map(([label, path], i) =>
      h("div", { class: "setting-row" }, h("b", {}, label), h("code", {}, path),
        i < 2 ? h("button", { class: "quiet", "aria-label": tx("settings.show") + label.toLowerCase() + tx("settings.inFinder"),
          onclick: e => api("reveal", { path: e.currentTarget.parentElement.querySelector("code").textContent }).catch(err => toast(err.message, true)) }, icon("folder"), tx("settings.showAction")) : null))));
  function markCurrent() {
    const top = $("top").getBoundingClientRect().bottom + 32;
    const index = sections.findLastIndex(({ block }) => block.getBoundingClientRect().top <= top);
    const bottom = scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
    // Both final sections can share the same scroll offset on a tall display.
    if (destination?.y !== scrollY) destination = null;
    const active = destination ? sections.findIndex(s => s.block === destination.block)
      : bottom && scrollY > 0 ? sections.length - 1 : Math.max(0, index);
    sections.forEach(({ jump }, i) => {
      if (i === active) jump.setAttribute("aria-current", "location");
      else jump.removeAttribute("aria-current");
    });
  }
  const agentTarget = target === "agents" && agentId && $("agent-" + agentId);
  if (agentTarget) agentTarget.open = true;
  sections.find(s => s.glyph === target)?.jump.click();
  if (agentTarget) {
    const bounds = agentTarget.getBoundingClientRect();
    if (bounds.bottom > innerHeight - 16) agentTarget.scrollIntoView({ block: "center" });
  }
  markCurrent();
  // A CLI or MCP patch can arrive from another process. Never reload a draft or poll agent logins.
  api("about").then(result => {
    if (isCurrent() && !revision) rows.forEach((row, i) => row.sync(null, result.agents[i]));
  }).catch(err => { if (isCurrent()) toast(err.message, true); });
  let checking = false, synced = preferenceRevision;
  const timer = setInterval(async () => {
    if (checking || document.hidden || refresh.disabled) return;
    checking = true;
    const request = revision, rev = preferenceRevision;
    try {
      const prefs = await api("settings");
      if (!isCurrent() || (synced === rev && JSON.stringify(prefs) === JSON.stringify(d.settings))) return;
      const result = await api("settings?models=1");
      if (request === revision && rev === preferenceRevision && !page.querySelector('[aria-busy],select:disabled:not([id^="effort-"])')) {
        sync(result, rev);
        synced = rev;
        d.settings = result.settings;
      }
    } catch { /* Keep the last saved state while the local server is offline. */ }
    finally { checking = false; }
  }, 2500);
  addEventListener("scroll", markCurrent, { passive: true });
  addEventListener("resize", markCurrent);
  return () => {
    clearInterval(timer);
    removeEventListener("scroll", markCurrent);
    removeEventListener("resize", markCurrent);
  };
}
