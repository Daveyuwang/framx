const $ = selector => document.querySelector(selector);
const html = document.documentElement;
const tr = (en, zh) => html.lang === "en" ? en : zh;
const examples = document.querySelectorAll(".examples video");
for (const video of examples) {
  video.addEventListener("play", () => {
    for (const other of examples) if (other !== video && !other.paused) other.pause();
  });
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

for (const code of document.querySelectorAll("pre > code")) {
  const box = document.createElement("div");
  box.className = "code";
  const pre = code.parentElement;
  pre.before(box);
  const copy = document.createElement("button");
  const label = tr("Copy code","复制代码");
  copy.setAttribute("aria-label", label);
  copy.title = label;
  copy.append($("#copy").content.cloneNode(true));
  const status = document.createElement("span");
  status.setAttribute("role","status");
  let timer;
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(code.textContent.trimEnd());
      copy.classList.add("done");
      status.textContent = tr("Copied","已复制");
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
      status.textContent = tr("Select Copy","请手动复制");
    }
    clearTimeout(timer);
    timer = setTimeout(() => { copy.classList.remove("done"); status.textContent = ""; }, 1800);
  };
  const bar = document.createElement("div");
  bar.className = "code-bar";
  const shell = code.classList.contains("language-bash");
  bar.append($(shell ? "#terminal" : "#json").content.cloneNode(true),
    shell ? tr("Terminal", "终端") : "JSON", status, copy);
  box.append(bar, pre);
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

const player = $(".player");
if (player) {
  const canvas = $("canvas"), ctx = canvas.getContext("2d");
  ctx.fillStyle = "#9bc9af";
  for (let x=0;x<900;x+=5) {
    const h = 2 + Math.abs(Math.sin(x*.022)*Math.cos(x*.005)) * (7+13*Math.abs(Math.sin(x*12.7)));
    ctx.fillRect(x,22-h,3,2*h);
  }
  const seek = $("#seek"), button = $("#play");
  let start, frame;
  function draw(t) {
    const p = t / 12;
    player.style.setProperty("--progress", 100*p+"%");
    player.style.setProperty("--dusk", Math.max(0, 1.65*p-.65));
    $("#sail").setAttribute("transform", "translate("+(190+330*p)+" 209)");
    $("#disk").setAttribute("cy", 56+90*p);
    $("output").textContent = "00:"+String(Math.floor(t)).padStart(2,"0");
  }
  function stop() {
    cancelAnimationFrame(frame);
    frame = null;
    button.classList.remove("playing");
    button.setAttribute("aria-label", tr("Play illustration","播放示意动画"));
  }
  function tick(now) {
    const t = Math.min(12, (now-start)/1000);
    seek.value = t;
    draw(t);
    if (t >= 12) stop();
    else frame = requestAnimationFrame(tick);
  }
  button.onclick = () => {
    if (frame) return stop();
    start = performance.now() - (seek.valueAsNumber >= 12 ? 0 : seek.valueAsNumber*1000);
    button.classList.add("playing");
    button.setAttribute("aria-label", tr("Pause illustration","暂停示意动画"));
    frame = requestAnimationFrame(tick);
  };
  seek.oninput = () => { stop(); draw(seek.valueAsNumber); };
  document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); });
  draw(seek.valueAsNumber);
}
