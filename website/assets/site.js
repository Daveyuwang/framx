const $ = selector => document.querySelector(selector);
const html = document.documentElement;
const tr = (en, zh) => html.lang === "en" ? en : zh;
const theme = $("#theme");
const system = matchMedia("(prefers-color-scheme: dark)");
const isDark = () => html.dataset.theme ? html.dataset.theme === "dark" : system.matches;
function setTheme(dark) {
  html.style.colorScheme = dark ? "dark" : "light";
  theme.setAttribute("aria-pressed", dark);
}
setTheme(isDark());
system.onchange = () => setTheme(isDark());
theme.onclick = () => {
  html.dataset.theme = isDark() ? "light" : "dark";
  setTheme(isDark());
  try { localStorage.setItem("framx-docs-theme", html.dataset.theme); } catch {}
};

const menu = $("#mobile");
const nav = $("#nav");
const search = $("#search");
const query = search.querySelector("input");
const results = $("#results");
const language = $("#language");
function syncHash() {
  language.hash = location.hash;
}
syncHash();
window.addEventListener("hashchange", syncHash);
$("#open-nav").onclick = () => {
  menu.append(nav);
  menu.showModal();
};
menu.onclose = () => $("#rail").append(nav);
matchMedia("(min-width: 861px)").onchange = e => { if (e.matches) menu.close(); };
for (const modal of [menu, search]) {
  modal.querySelector(".close").onclick = () => modal.close();
  modal.onclick = e => {
    if (e.target !== modal) return;
    const r = modal.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) modal.close();
  };
}

let position = 0;
function highlight(n) {
  const rows = results.children;
  if (!rows.length) return;
  rows[position]?.setAttribute("aria-selected", "false");
  position = (n + rows.length) % rows.length;
  rows[position].setAttribute("aria-selected", "true");
  query.setAttribute("aria-activedescendant", rows[position].id);
  rows[position].scrollIntoView({block:"nearest"});
}
function find() {
  const words = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const ranked = [];
  for (const [path, title, group, text] of entries) {
    if (!words.length && path.includes("#")) continue;
    const fields = [title, group, text].map(s => s.toLowerCase());
    const scores = words.map(w => [9,4,1][fields.findIndex(s => s.includes(w))]);
    if (scores.includes(undefined)) continue;
    ranked.push({path, title, group, score: scores.reduce((a,b) => a+b,0)});
  }
  results.replaceChildren();
  query.removeAttribute("aria-activedescendant");
  $("#count").textContent = !words.length ? tr("Browse guides","浏览指南") :
    ranked.length ? tr(ranked.length+" results", "找到 "+ranked.length+" 个结果") :
      tr("No matches. Try “captions” or “export”.","没有找到相关内容，试试“字幕”或“导出”。");
  for (const item of ranked.sort((a,b) => b.score-a.score)) {
    const a = document.createElement("a");
    a.id = "hit-"+results.childElementCount;
    a.href = html.dataset.root+item.path;
    a.setAttribute("role","option");
    a.tabIndex = -1;
    a.onclick = () => search.close();
    const group = document.createElement("span");
    group.textContent = item.group;
    a.append(item.title, group);
    results.append(a);
  }
  highlight(0);
  results.scrollTop = 0;
}
function openSearch() {
  menu.close();
  query.value = "";
  search.showModal();
  query.focus();
  find();
}
query.oninput = event => { if (!event.isComposing) find(); };
query.oncompositionend = find;
query.onkeydown = e => {
  if (e.isComposing || e.keyCode === 229 || !results.children.length) return;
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
  box.append(pre, copy, status);
}
const headings = [...document.querySelectorAll("article h2")];
if (headings.length) {
  $(".contents").onclick = event => {
    if (event.target.closest("a")) $(".contents").open = false;
  };
  const links = document.querySelectorAll(".toc a");
  let current;
  function track() {
    const last = window.innerHeight+window.scrollY >= html.scrollHeight-2;
    const i = last ? headings.length-1 : Math.max(0, headings.findLastIndex(h => h.getBoundingClientRect().top < 135));
    if (current === links[i]) return;
    current?.removeAttribute("aria-current");
    current = links[i];
    current.setAttribute("aria-current","location");
  }
  window.addEventListener("scroll", track, {passive:true});
  track();
}

const player = $(".player");
if (player) {
  const canvas = $("canvas"), ctx = canvas.getContext("2d");
  ctx.fillStyle = "#83d7c4";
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
