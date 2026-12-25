const $ = selector => document.querySelector(selector);
const html = document.documentElement;
const tr = (en, zh) => html.lang === "en" ? en : zh;
const examples = document.querySelectorAll(".examples video");
const stopOthers = video => { for (const v of document.querySelectorAll("video")) if (v !== video && !v.paused) v.pause(); };
for (const video of examples) {
  // The poster stays clear until someone plays the clip. Without JavaScript the browser's own controls are there.
  const play = document.createElement("button");
  play.className = "play";
  play.append($("#player").content.cloneNode(true));
  play.setAttribute("aria-label", tr("Play ","播放：") + document.getElementById(video.getAttribute("aria-labelledby")).firstChild.data.trim());
  play.onclick = () => { video.controls = true; play.remove(); video.play(); video.focus(); };
  video.controls = false;
  video.after(play);
  video.addEventListener("play", () => stopOthers(video));
}
const theme = $("#theme");
const system = matchMedia("(prefers-color-scheme: dark)");
const isDark = () => html.dataset.theme ? html.dataset.theme === "dark" : system.matches;
function setTheme(dark) {
  html.style.colorScheme = dark ? "dark" : "light";
  theme.setAttribute("aria-pressed", dark);
  for (const source of document.querySelectorAll(".screen source[data-light]")) {
    source.media = dark ? "not all" : "all";
    const link = source.closest("a");
    link.href = dark ? link.querySelector("img").src : source.srcset;
  }
}
setTheme(isDark());
system.onchange = () => setTheme(isDark());
theme.onclick = () => {
  html.dataset.theme = isDark() ? "light" : "dark";
  setTheme(isDark());
  try { localStorage.setItem("framx-docs-theme", html.dataset.theme); } catch {}
};

const viewer = $("#viewer");
const viewport = viewer.querySelector(".viewport");
const preview = viewport.querySelector("img");
const zoom = $("#zoom");
function resizePreview(enlarge, x = 0.5, y = 0.5) {
  viewport.classList.toggle("zoomed", enlarge);
  zoom.querySelector("span").textContent = enlarge ? tr("Fit to screen","适应屏幕") : tr("Zoom in","放大查看");
  if (enlarge) {
    viewport.scrollTo(preview.width * x - viewport.clientWidth / 2, preview.height * y - viewport.clientHeight / 2);
    viewport.focus({preventScroll:true});
  }
}
zoom.onclick = () => resizePreview(!viewport.classList.contains("zoomed"));
preview.onclick = e => resizePreview(!viewport.classList.contains("zoomed"), e.offsetX / preview.width, e.offsetY / preview.height);
for (const link of document.querySelectorAll(".screen a")) {
  const image = link.querySelector("img");
  link.setAttribute("aria-haspopup", "dialog");
  link.onclick = event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || !image.naturalWidth) return;
    event.preventDefault();
    preview.src = image.currentSrc;
    preview.alt = image.alt;
    // The captures use two image pixels per CSS pixel. On a phone, open
    // the tapped control at its original size so the label is readable.
    preview.style.setProperty("--native-width", image.naturalWidth / 2 + "px");
    const detail = matchMedia("(max-width: 620px)").matches;
    const point = event.target === image ? [event.offsetX / image.width, event.offsetY / image.height] : [];
    viewer.showModal();
    resizePreview(detail, ...point);
  };
}

const menu = $("#mobile");
const nav = $("#nav");
const search = $("#search");
const query = search.querySelector("input");
const results = $("#results");
$("#open-nav").onclick = () => {
  menu.append(nav);
  menu.showModal();
};
menu.onclose = () => $("#rail").append(nav);
matchMedia("(min-width: 861px)").onchange = e => { if (e.matches) menu.close(); };
for (const modal of [menu, search, viewer]) {
  modal.querySelector(".close").onclick = () => modal.close();
  modal.onclick = e => {
    if (e.target !== modal) return;
    const r = modal.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) modal.close();
  };
}

let position = 0;
function highlight(n, scroll = true) {
  const rows = results.children;
  if (!rows.length) return;
  rows[position]?.setAttribute("aria-selected", "false");
  position = (n + rows.length) % rows.length;
  rows[position].setAttribute("aria-selected", "true");
  query.setAttribute("aria-activedescendant", rows[position].id);
  if (scroll) rows[position].scrollIntoView({block:"nearest"});
}
function find() {
  const words = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const term = words.join(" ");
  const ranked = [];
  for (const [path, title, group, text] of entries) {
    if (!words.length && path.includes("#")) continue;
    const command = path.includes("#cmd-");
    const fields = [title, group, text].map(s => s.toLowerCase());
    if (command && words.length === 1 && term !== "framx") fields[0] = title.slice(6);
    if (command && term === "framx") continue;
    const scores = words.map(w => [9,4,1][fields.findIndex(s => s.includes(w))]);
    if (scores.includes(undefined)) continue;
    const exact = command && [title, title.slice(6), group].includes(term);
    const phrase = fields.some(s => s.includes(term));
    const score = scores.reduce((a,b) => a+b,0) + (exact ? 50 : phrase ? 15 : 0);
    ranked.push({path, title, group, score, command, text});
  }
  results.replaceChildren();
  query.removeAttribute("aria-activedescendant");
  $("#suggestions").hidden = !!ranked.length;
  $("#count").textContent = !words.length ? tr("Browse guides","浏览指南") :
    ranked.length ? tr(ranked.length+(ranked.length === 1 ? " result" : " results"), "找到 "+ranked.length+" 个结果") :
      tr("No matches. Try another search.","没有找到相关内容，换个关键词试试。");
  for (const item of ranked.sort((a,b) => b.score-a.score)) {
    const a = document.createElement("a");
    const index = results.childElementCount;
    a.id = "hit-"+index;
    a.href = html.dataset.root+item.path;
    a.setAttribute("role","option");
    a.tabIndex = -1;
    a.onpointermove = e => {
      if (e.pointerType === "mouse" && (e.movementX || e.movementY) && index !== position) highlight(index, false);
    };
    a.onclick = () => search.close();
    const group = document.createElement("span");
    group.textContent = item.group;
    if (item.command) {
      const name = document.createElement("code");
      name.textContent = item.title;
      const purpose = document.createElement("small");
      purpose.textContent = item.text;
      group.textContent = item.group ? "MCP " + item.group : tr("CLI only","仅限命令行");
      a.append(name, group, purpose);
    } else a.append(item.title, group);
    results.append(a);
  }
  highlight(0);
  results.scrollTop = 0;
}
function openSearch() {
  menu.close();
  viewer.close();
  query.value = "";
  search.showModal();
  query.focus();
  find();
}
query.oninput = event => { if (!event.isComposing) find(); };
query.oncompositionend = find;
for (const suggestion of document.querySelectorAll("#suggestions button")) {
  suggestion.onclick = () => {
    query.value = suggestion.textContent;
    query.focus();
    find();
  };
}
query.onkeydown = e => {
  if (e.isComposing || e.keyCode === 229) return;
  if (e.key === "Escape") {
    e.preventDefault();
    search.close();
    return;
  }
  if (!results.children.length) return;
  if (["ArrowUp","ArrowDown","Enter"].includes(e.key)) {
    e.preventDefault();
    if (e.key === "Enter") results.children[position].click();
    else highlight(position + (e.key === "ArrowUp" ? -1 : 1));
  }
};
$("#open-search").onclick = openSearch;
if (!/Mac|iPhone|iPad/.test(navigator.platform)) $("kbd").textContent = "Ctrl K";
document.addEventListener("keydown", e => {
  if (e.isComposing || e.altKey) return;
  if (((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") ||
      (e.key === "/" && !e.metaKey && !e.ctrlKey && !search.open)) {
    e.preventDefault();
    if (!search.open) openSearch();
  }
});

function copyButton(text, label, box) {
  const tools = document.createElement("div"), copy = document.createElement("button"), status = document.createElement("span");
  tools.className = "copy";
  copy.setAttribute("aria-label", label);
  copy.title = label;
  copy.append($("#copy").content.cloneNode(true));
  status.setAttribute("role","status");
  let timer;
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(text());
      copy.classList.add("done");
      status.textContent = tr("Copied","已复制");
    } catch {
      getSelection().selectAllChildren(box.querySelector("code,p"));
      status.textContent = tr("Select Copy","请手动复制");
    }
    clearTimeout(timer);
    timer = setTimeout(() => { copy.classList.remove("done"); status.textContent = ""; }, 1800);
  };
  tools.append(status, copy);
  box.append(tools);
}
for (const code of document.querySelectorAll("pre > code")) {
  const box = document.createElement("div");
  box.className = "code";
  code.parentElement.before(box);
  box.append(code.parentElement);
  copyButton(() => code.textContent.trimEnd(), tr("Copy code","复制代码"), box);
}
// A quoted passage in the guides is something to say to your agent.
for (const ask of document.querySelectorAll("article blockquote")) {
  const words = ask.textContent.trim();
  ask.className = "ask";
  ask.prepend($("#ask").content.cloneNode(true));
  copyButton(() => words, tr("Copy request","复制这句话"), ask);
}
const headings = [...document.querySelectorAll("article h2")];
if (headings.length) {
  $(".contents").onclick = event => {
    if (event.target.closest("a")) $(".contents").open = false;
  };
  const links = document.querySelectorAll(".toc a");
  const language = $("#language");
  const rows = [...document.querySelectorAll("tr[id]")];
  let current;
  function track() {
    const last = scrollY > 0 && innerHeight+scrollY >= html.scrollHeight-2;
    const target = document.querySelector("article :target");
    const bounds = target?.getBoundingClientRect();
    // Near the end, multiple headings can fit without aligning with the bar.
    const visible = bounds && bounds.top >= 66 && bounds.top < innerHeight && (scrollY > 0 || last);
    const index = headings.findLastIndex(h => h.getBoundingClientRect().top <= 135);
    const i = visible ? headings.indexOf(target.closest("section").querySelector("h2")) :
      last ? headings.length-1 : Math.max(0, index);
    const row = !visible && rows.find(r => {
      const box = r.getBoundingClientRect();
      return box.top <= 150 && box.bottom > 150;
    });
    const anchor = visible ? target.id : row?.id || (index >= 0 || last ? headings[i].id : "");
    if (language.hash.slice(1) !== anchor) language.hash = anchor;
    if (current === links[i]) return;
    current?.removeAttribute("aria-current");
    current = links[i];
    current.setAttribute("aria-current","location");
  }
  window.addEventListener("scroll", track, {passive:true});
  window.addEventListener("hashchange", track);
  window.addEventListener("resize", track);
  // A language click can precede the scroll event for a new fragment.
  language.addEventListener("click", track);
  track();
}

const demo = $(".demo");
if (demo) {
  const cuts = Object.fromEntries([...demo.querySelectorAll("video")].map(v => [v.dataset.cut, v]));
  const seek = demo.querySelector("input[type=range]"), button = demo.querySelector(".play"), clock = demo.querySelector("output");
  let video = cuts.afterglow, frame;
  function draw(t) {
    demo.style.setProperty("--at", 100 * t / 6 + "%");
    clock.textContent = "0:0" + t.toFixed(1);
    seek.value = t;
  }
  function follow() {
    draw(Math.min(6, video.currentTime));
    frame = video.paused ? null : requestAnimationFrame(follow);
  }
  function mark() {
    button.classList.toggle("playing", !video.paused);
    button.setAttribute("aria-label", video.paused ? tr("Play","播放") : tr("Pause","暂停"));
  }
  function start(from) {
    stopOthers(video);
    video.currentTime = from;
    video.play();
  }
  for (const v of Object.values(cuts)) {
    v.onplay = () => { cancelAnimationFrame(frame); follow(); mark(); };
    v.onpause = mark;
    v.onclick = () => button.click();
  }
  // The poster shows 4.5 seconds, so the first press starts the cut from the top.
  button.onclick = () => video.paused ? start(video.currentTime && !video.ended ? video.currentTime : 0) : video.pause();
  seek.oninput = () => { video.pause(); video.currentTime = seek.value; draw(+seek.value); };
  for (const choice of demo.querySelectorAll("[name=cut]")) {
    choice.onchange = () => {
      const old = video, playing = !old.paused, seen = old.currentTime;
      old.pause();
      video = cuts[choice.value];
      demo.dataset.cut = choice.value;
      for (const v of Object.values(cuts)) v.hidden = v !== video;
      if (playing) start(seen);
      else if (seen) video.currentTime = seen;
      mark();
    };
    if (choice.checked) demo.dataset.cut = choice.value;
  }
}
