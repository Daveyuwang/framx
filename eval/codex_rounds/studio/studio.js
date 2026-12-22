"use strict";
const $ = (id) => document.getElementById(id);
const all = (sel) => [...document.querySelectorAll(sel)];
const text = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const { briefs, reports, metricsOnly = false } = window.STUDY;
if (metricsOnly) {
  document.querySelector('[data-view="films"]').textContent = "逐次复核";
  $("blind").hidden = true;
  $("screen").hidden = true;
}
const icons = {
  down: "m6 9 6 6 6-6",
  mask: "M2 8c3-2 6-2 10 0 4-2 7-2 10 0v5c-1 6-7 6-10 2-3 4-9 4-10-2Z M6 11l2 1m8 0 2-1",
  sound: "M4 9v6h4l5 4V5L8 9H4Zm12 0q3 3 0 6m3-9q6 6 0 12",
  mute: "M3 9v6h4l5 4V5L7 9H3Zm13 0 6 6m0-6-6 6",
  play: "m7 4 12 8-12 8Z",
  pause: "M6 5h3v14H6Zm9 0h3v14h-3Z",
  restart: "M3 4v6h6M3 10a9 9 0 1 1 2 8",
  focus: "M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5",
  open: "M5 19 19 5M7 5h12v12",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  film: "M3 5h18v14H3zm4 0v14M17 5v14M3 10h4m10 0h4M3 15h4m10 0h4",
};
function icon(id) {
  return (
    '<svg viewBox="0 0 24 24" fill="' +
    (["play", "pause"].includes(id) ? "currentColor" : "none") +
    '" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="' +
    icons[id] +
    '"/></svg>'
  );
}
all("[data-i]").forEach((i) => (i.innerHTML = icon(i.dataset.i)));
const names = {
  playlist: "播客节选",
  radio: "电台片花",
  cutaway: "夜景插镜",
  duet: "左右双画面",
  meetup: "群内通知",
  lobby: "直播等候",
  loop: "往返循环",
  reminder: "英译字幕",
  bed: "配乐剪辑",
  survey: "雪地采访",
  travel: "加州航拍",
  invite: "动态邀请函",
  trim: "邮件压缩",
  field: "科普访谈",
  wild: "海獭预告",
  ride: "夜骑通知",
  quick: "剪短与变速",
  type: "动态片头",
  mix: "拼接与压缩",
};
const titles = {
  playlist: "黄石的声音",
  radio: "广播计划",
  cutaway: "白昼与夜色",
  duet: "同一时刻看日景和夜景",
  meetup: "集合地点",
  lobby: "读书会",
  loop: "火山往返",
  reminder: "给骑手的邮件提醒",
  bed: "让音乐穿过剪点",
  survey: "融雪与春汛",
  travel: "加州海岸",
  invite: "潮汐影像展",
  trim: "七秒钟的雪地",
  field: "听懂间歇泉",
  wild: "太平洋海岸",
  ride: "周六夜骑",
  quick: "熔岩的速度",
  type: "After Dark",
  mix: "从白昼到夜幕",
};
const labels = ["首剪", "继续修改", "新会话接手"];
const arms = ["alone", "framx"];
const who = { alone: "Codex", framx: "Codex + framx" };
const nf = new Intl.NumberFormat("en-US");
const fmt = (x, k) => (["seconds", "tool_seconds", "other_seconds"].includes(k) ? x.toFixed(1) + " s" : nf.format(x));
const change = (x, unit = "%") =>
  x === null ? "无数据" : (x > 0 ? "−" : x < 0 ? "+" : "") + Math.abs(x).toFixed(1) + unit;
const color = (x) => (x > 0 ? "ok" : x < 0 ? "bad" : "");
const pct = (a, b) => (a === 0 ? null : 100 * (1 - b / a));
const pctText = (x) => '<span class="' + color(x) + '">' + change(x) + "</span>";
const moviePath = (m) => "media/" + m.sha256.slice(0, 18) + "/movie";
const savedChoice = (a) => (a === "framx" ? "B" : "A");
let exp = 0,
  task = 0,
  turn = 0,
  shape = 0,
  view = "films",
  blind = false,
  order = arms,
  selected = 0,
  muted = false;
let poster = true;
let rate = 1;
function setRate() {
  rate = Number($("speed").value);
  $("speed").classList.toggle("fast", rate !== 1);
  stamp = performance.now() - (time * 1000) / rate;
  for (const v of active) v.defaultPlaybackRate = v.playbackRate = rate;
}
let active = [],
  playing = false,
  time = 0,
  length = 0,
  raf = 0,
  stamp = 0,
  seq = 0;
const experiment = () => reports[exp];
const pair = () => experiment().pairs[task];
const runid = (s, p) => (s.kind === "repeat" ? "重复 " + (s.pairs.indexOf(p) + 1) : names[p.case] || p.case);
const name = (p, a) => (blind ? "版本 " + p[a].mask : who[a]);
const movies = (a) =>
  [...pair()[a].turns[turn].movies].sort(
    (a, b) => a.media.size[0] / a.media.size[1] - b.media.size[0] / b.media.size[1],
  );
const film = (a) => movies(a)[shape] || movies(a)[0];
const clock = (t) => {
  const n = Math.round(t * 100);
  return (
    Math.floor(n / 6000) +
    ":" +
    String(Math.floor((n % 6000) / 100)).padStart(2, "0") +
    "." +
    String(n % 100).padStart(2, "0")
  );
};
const pick = (n, sz) => Math.max(0, Math.min(sz - 1, Number.isInteger(+n) ? +n : 0));
function toggle(button, flag) {
  button.classList.toggle("active", flag);
  button.setAttribute("aria-pressed", String(flag));
}
function saveLink() {
  const p = pair();
  const hash = "#" + [experiment().tag, view, p.run, p.case, turn + 1, shape + 1, blind ? "xy" : "ab"].join("/");
  if (location.hash !== hash) {
    try {
      history.replaceState(null, "", hash);
    } catch {}
  }
}
function start() {
  const [tag, v, r, c, t, z, m] = location.hash.slice(1).split("/");
  exp = Math.max(
    0,
    reports.findIndex((s) => s.tag === tag),
  );
  view = ["films", "table", "method"].includes(v) ? v : metricsOnly ? "table" : "films";
  task = Math.max(
    0,
    experiment().pairs.findIndex((p) => p.run === r && p.case === c),
  );
  turn = pick(Number(t) - 1, 3);
  shape = pick(Number(z) - 1, Math.max(...arms.map((a) => movies(a).length)));
  blind = !metricsOnly && m === "xy" && view === "films";
  $("runs").innerHTML = reports.map((s, i) => '<option value="' + i + '">' + text(s.title) + "</option>").join("");
  show();
}
function setTime(t) {
  time = Math.min(length, Math.max(0, t));
  $("seek").value = String(time);
  $("seek").style.setProperty("--fill", length ? (time / length) * 100 + "%" : "0%");
  $("now").textContent = clock(time);
  followWords();
}
function targetAt(v) {
  return Math.min(time, Math.max(0, v.duration - 0.005));
}
function sync(force = false) {
  for (const v of active) {
    if (!Number.isFinite(v.duration)) continue;
    if (force || (!v.seeking && Math.abs(v.currentTime - targetAt(v)) > 0.12)) v.currentTime = targetAt(v);
  }
}
function seek(t) {
  poster = false;
  setTime(t);
  sync(true);
  stamp = performance.now() - (1000 * time) / rate;
  if (playing) for (const v of active) if (v.paused && v.duration > time) v.play().catch(() => {});
}
function markPlay() {
  $("play").innerHTML = icon(playing ? "pause" : "play");
  $("play").setAttribute("aria-label", playing ? "暂停两版" : "同步播放");
}
function stop() {
  cancelAnimationFrame(raf);
  seq++;
  for (const v of active) v.pause();
  playing = false;
  markPlay();
}
function tick(t) {
  if (!playing) return;
  setTime(((t - stamp) * rate) / 1000);
  sync();
  if (time >= length) {
    stop();
    return;
  }
  raf = requestAnimationFrame(tick);
}
function play() {
  if (playing) {
    stop();
    return;
  }
  if (!active.length) return;
  if (poster || time >= length - 0.02) seek(0);
  const key = ++seq;
  playing = true;
  markPlay();
  const remaining = active.filter((v) => !Number.isFinite(v.duration) || time < v.duration - 0.005);
  Promise.all(remaining.map((v) => v.play()))
    .then(() => {
      if (seq !== key) return;
      stamp = performance.now() - (time * 1000) / rate;
      raf = requestAnimationFrame(tick);
    })
    .catch(() => {
      if (seq === key) {
        stop();
        warn("浏览器没能同时播放两版。可用下方文件链接打开原始视频。");
      }
    });
}
function warn(t) {
  $("alert").textContent = t;
  $("alert").hidden = !t;
}
function listen(side) {
  if (side !== undefined) {
    muted = selected === side && !muted;
    selected = side;
  }
  active.forEach((v) => (v.muted = muted || +v.dataset.side !== selected));
  all("[data-listen]").forEach((b) => {
    const on = !muted && +b.dataset.listen === selected;
    toggle(b, on);
    b.innerHTML = icon(on ? "sound" : "mute") + "<span>" + (on ? "正在听" : "听这版") + "</span>";
  });
  $("mute").innerHTML = icon(muted ? "mute" : "sound");
  $("mute").setAttribute("aria-label", muted ? "取消静音" : "静音");
  $("mute").title = muted ? "取消静音" : "静音";
}
function focus(on) {
  document.body.classList.toggle("focus", on);
  $("focus").title = on ? "退出放大 · Esc" : "放大两版 · F";
}
function show(keepTime = false) {
  const oldTime = time;
  stop();
  focus(false);
  warn("");
  active.forEach((v) => {
    v.removeAttribute("src");
    v.load();
  });
  active = [];
  $("players").replaceChildren();
  $("runs").value = String(exp);
  all("[data-view]").forEach((b) => {
    const on = b.dataset.view === view;
    toggle(b, on);
    $(b.dataset.view).hidden = !on;
  });
  const s = experiment(),
    p = pair();
  $("stamp").textContent =
    s.title + " · " + s.pairs.length + " 组配对 · " + (metricsOnly ? "仅计量记录" : "本地文件");
  if (view !== "films") {
    blind = false;
    saveLink();
    if (view === "table") table();
    else method();
    return;
  }
  saveLink();
  order = blind ? [...arms].sort((a, b) => p[a].mask.localeCompare(p[b].mask)) : arms;
  $("cases").innerHTML = s.pairs
    .map(
      (r, i) =>
        '<button data-task="' +
        i +
        '"><small>' +
        String(i + 1).padStart(2, "0") +
        "</small>" +
        text(runid(s, r)) +
        "</button>",
    )
    .join("");
  all("[data-task]").forEach((b, i) => {
    toggle(b, i === task);
    if (i === task) $("cases").scrollLeft = b.offsetLeft - $("cases").offsetLeft - 12;
  });
  $("title").textContent = titles[p.case] || names[p.case] || p.case;
  $("prompt").textContent = briefs[p.case].steps[turn];
  all("[data-turn]").forEach((b, i) => toggle(b, i === turn));
  toggle($("blind"), blind);
  $("blind").querySelector("span").textContent = blind ? "揭晓" : "盲看";
  const max = Math.max(...arms.map((a) => movies(a).length));
  if (shape >= max) shape = 0;
  $("switches").innerHTML =
    max > 1
      ? ["9∶16 竖版", "1∶1 方版"].map((t, i) => '<button data-size="' + i + '">' + t + "</button>").join("")
      : "";
  all("[data-size]").forEach((b, i) => toggle(b, i === shape));
  if (metricsOnly) {
    $("cueReview").hidden = true;
    warn("报告仅含计量记录和画面评语。要播放原件，请用本地成片目录生成对照页。");
    details();
    return;
  }
  const current = order.map(film);
  $("players").classList.toggle(
    "tall",
    current.some((m) => m && m.media.size[0] <= m.media.size[1]),
  );
  $("players").innerHTML = order
    .map((a, i) => {
      const m = current[i],
        title = name(p, a);
      return (
        '<section class="player"><div class="meta"><span class="label"><span class="dot">' +
        (blind ? p[a].mask : savedChoice(a)) +
        "</span>" +
        text(title) +
        "</span>" +
        (m?.media.audio
          ? '<button class="audible" data-listen="' + i + '" aria-label="听' + text(title) + '的声音"></button>'
          : '<span class="badge">无声</span>') +
        '</div><div class="video">' +
        (m
          ? '<video playsinline preload="auto" data-side="' +
            i +
            '" aria-label="' +
            text(title) +
            '" src="' +
            moviePath(m) +
            '.mp4"></video>'
          : "<p>未交付文件</p>") +
        "</div></section>"
      );
    })
    .join("");
  length = Math.max(0.01, ...current.map((m) => m?.media.seconds || 0));
  $("end").textContent = clock(length);
  $("seek").max = length;
  active = all("video");
  setRate();
  selected = current[selected]?.media.audio
    ? selected
    : Math.max(
        0,
        current.findIndex((m) => m?.media.audio),
      );
  listen();
  $("mute").disabled = !current.some((m) => m?.media.audio);
  for (const v of active) {
    v.onloadedmetadata = () => {
      if (v.isConnected) v.currentTime = targetAt(v);
    };
    v.onclick = play;
    v.onerror = () => {
      if (v.isConnected) warn("浏览器无法解码其中一版，可打开下方 MP4 查看。");
    };
  }
  let t = 1.1;
  if (p.case === "type" || p.case === "invite" || p.case === "radio" || p.case === "lobby") t = 2.45;
  if (p.case === "mix" && turn) t = 4.25;
  if (p.case === "bed" && turn === 2) t = 3.9;
  if (p.case === "wild" && turn === 1) t = Math.max(0, Math.min(...current.map((m) => m?.media.seconds || 0)) - 1.6);
  if (p.case === "field" && turn === 2) t = 15.15;
  if (keepTime) t = oldTime;
  else poster = true;
  drawWords();
  setTime(t);
  sync(true);
  details();
}

const origins = {
  motion: "可编辑动效标题",
  original: "引用原始素材",
  derived: "引用上版 MP4",
  other: "其他工程来源",
};
function labelOrigin(m) {
  const p = pair(),
    id = [p.run, p.case, turn + 1, m.sha256].join("/");
  const status = window.ORIGINS?.[experiment().tag]?.movies[id];
  return origins[status] || "保留原生编辑记录";
}
function originSummary(s) {
  const counts = window.ORIGINS?.[s.tag]?.counts;
  if (!counts) return "";
  return (
    "其中" +
    Object.entries(origins)
      .filter(([key]) => counts[key])
      .map(([key, label]) => counts[key] + " 个" + label)
      .join("，") +
    "。"
  );
}

let seekable = [];
function followWords(force = false) {
  const drawer = $("cueReview");
  if (drawer.hidden || !drawer.open) return;
  for (const group of seekable) {
    let next = null;
    for (const [b, s, e] of group) {
      const here = s <= time && time < e;
      if (here !== b.hasAttribute("aria-current")) {
        if (here) b.setAttribute("aria-current", "true");
        else b.removeAttribute("aria-current");
        if (here) next = b;
      } else if (force && here) next = b;
    }
    if (next) {
      const scroll = next.parentElement;
      if (scroll.contains(document.activeElement)) continue;
      const y = next.offsetTop;
      if (y < scroll.scrollTop || y + next.offsetHeight > scroll.scrollTop + scroll.clientHeight)
        scroll.scrollTop = Math.max(0, y - scroll.clientHeight * 0.33);
    }
  }
}
function drawWords() {
  const drawer = $("cueReview"),
    container = $("cueRows");
  const keyed = (m) => m?.sha256.slice(0, 18);
  const words = order.map((a) => (film(a)?.srt ? window.CUES?.[keyed(film(a))] || [] : []));
  const labels = order.map((a) => {
    const hits = window.LETTERING?.[keyed(film(a))]?.seconds;
    return hits?.length === 1 && hits[0][1] - hits[0][0] > 0.25 ? hits[0] : null;
  });
  const hasWords = words.some((v) => v.length),
    hasTitle = labels.some(Boolean);
  seekable = [];
  container.replaceChildren();
  drawer.hidden = !hasWords && !hasTitle;
  if (drawer.hidden) return;
  $("cueHeading").textContent = hasWords ? (hasTitle ? "逐句对照和标题时间" : "逐句对照") : "核对标题时间";
  $("cueTip").textContent =
    (hasWords ? "字幕取自随片 SRT，点击可定位到这句开头。" : "") +
    (hasTitle ? "标题区间按画面中的固定笔画估算，可点击起点或终点核对。" : "");
  const jump = (t, i) => {
    stop();
    selected = i;
    listen();
    seek(t);
    followWords(true);
  };
  const sec = (x) => Number(x).toFixed(2);
  container.innerHTML = order
    .map((a, i) => {
      const bounds = labels[i],
        lines = words[i];
      const ink = hasTitle
        ? '<div class="titleTime">' +
          (bounds
            ? '标题 <button data-time="' +
              bounds[0] +
              '">' +
              sec(bounds[0]) +
              ' s</button> 至 <button data-time="' +
              bounds[1] +
              '">' +
              sec(bounds[1]) +
              " s</button>"
            : "未测得稳定区间") +
          "</div>"
        : "";
      return (
        '<section class="cueSide"><h3>' +
        text(name(pair(), a)) +
        "</h3>" +
        ink +
        (hasWords
          ? '<div class="lines">' +
            (lines.length
              ? lines
                  .map(
                    ([start, end, sentence]) =>
                      '<button class="line" data-time="' +
                      start +
                      '" data-end="' +
                      end +
                      '"><small>' +
                      sec(start) +
                      "</small><span>" +
                      text(sentence) +
                      "</span></button>",
                  )
                  .join("")
              : "<p>没有随片 SRT</p>") +
            "</div>"
          : "") +
        "</section>"
      );
    })
    .join("");
  all(".cueSide").forEach((pane, i) => {
    pane.onclick = (e) => {
      const b = e.target.closest("[data-time]");
      if (b) jump(+b.dataset.time, i);
    };
    seekable.push([...pane.querySelectorAll(".line")].map((b) => [b, +b.dataset.time, +b.dataset.end]));
  });
  followWords(true);
}
$("cueReview").ontoggle = () => followWords(true);

const metrics = {
  seconds: "总耗时",
  output: "输出 token",
  uncached: "未缓存输入",
  input: "全部输入",
  cached: "其中已缓存",
  tool_seconds: "工具调用期间",
  other_seconds: "其余耗时",
  usage_events: "模型用量记录",
  actions: "操作次数",
  nonzero: "失败操作",
  extra_files: "额外文件",
};
function measured(a, one) {
  const s = experiment(),
    raw = one ? pair()[a].turns[turn] : s.summary[a];
  const data = window.LATENCY?.[s.tag];
  if (!data) return raw;
  const times = one ? [data[[pair().run, pair().case].join("/")][a][turn]] : Object.values(data).flatMap((p) => p[a]);
  const sum = (k) => times.reduce((n, r) => n + r[k], 0);
  return {
    ...raw,
    tool_seconds: sum("tool_seconds"),
    other_seconds: sum("other_seconds"),
    usage_events: sum("usage_events"),
  };
}
function measureTable(a, b, keys = Object.keys(metrics).filter((k) => a[k] != null && b[k] != null)) {
  return (
    '<div class="sheet"><table class="metrics"><thead><tr><th>指标</th><th>Codex</th><th>Codex + framx</th><th class="bar"></th><th>变化</th></tr></thead><tbody>' +
    keys
      .map((k) => {
        const x = a[k],
          y = b[k],
          mx = Math.max(x, y, 0.001);
        return (
          "<tr><td>" +
          metrics[k] +
          "</td><td>" +
          fmt(x, k) +
          "</td><td>" +
          fmt(y, k) +
          '</td><td class="bar"><div style="width:' +
          (x / mx) * 100 +
          '%"></div><div style="width:' +
          (y / mx) * 100 +
          '%"></div></td><td>' +
          (x ? pctText(pct(x, y)) : y ? "+" + fmt(y, k) : "相同") +
          "</td></tr>"
        );
      })
      .join("") +
    "</tbody></table></div>"
  );
}
const picks = new Map();
const pickKey = (p = pair(), t = turn, z = shape) => [experiment().tag, p.run, p.case, t, z].join("/");
const options = { X: "版本 X", Y: "版本 Y", both: "都可用", neither: "都需修改" };
function personal() {
  // One choice per pair and output shape. Keep the anonymous counter independent of presentation order.
  const rows = [];
  labels.forEach((label, t) => {
    experiment().pairs.forEach((p, i) => {
      const count = Math.max(...arms.map((a) => p[a].turns[t].movies.length));
      for (let z = 0; z < count; z++) {
        const key = pickKey(p, t, z),
          choice = picks.get(key);
        const result = arms.find((a) => p[a].mask === choice) || choice;
        rows.push({
          key,
          i,
          t,
          z,
          choice,
          result,
          case: p.case,
          run: p.run,
          shape: count === 1 ? "" : z ? " · 方版" : " · 竖版",
        });
      }
    });
  });
  return rows;
}
function vote() {
  const choice = picks.get(pickKey());
  $("details").innerHTML =
    '<div class="inspect"><h2>你会用哪一版？</h2><div class="responses">' +
    Object.entries(options)
      .map(
        ([k, v]) =>
          '<button class="quiet" data-pick="' + k + '" aria-pressed="' + (choice === k) + '">' + v + "</button>",
      )
      .join("") +
    "</div></div>" +
    '<div class="voteTrack"><span role="status" id="voteStep"></span><button id="nextVote" class="quiet"></button></div>' +
    '<p class="caption">每组的 X、Y 在首次审看前随机分配。选「听这版」切换声音。选择仅在当前页面保留，打开「逐轮数据」可查看和导出本轮选择。</p>';
  function refresh() {
    const rows = personal(),
      now = rows.findIndex((r) => r.key === pickKey());
    const marked = rows.filter((r) => r.choice).length;
    const next = rows
      .slice(now + 1)
      .concat(rows.slice(0, now))
      .find((r) => !r.choice);
    $("voteStep").textContent = experiment().title + " · 已选 " + marked + " / " + rows.length + " 份";
    $("nextVote").hidden = !next && !marked;
    $("nextVote").innerHTML = (next ? "下一份 · " + labels[next.t] : "揭晓本轮选择") + icon("arrow");
    $("nextVote").onclick = () => {
      if (!next) {
        navigate("table");
        return;
      }
      task = next.i;
      turn = next.t;
      shape = next.z;
      selected = 0;
      show();
      $("title").focus({ preventScroll: true });
      $("title").scrollIntoView({ block: "start" });
    };
  }
  refresh();
  all("[data-pick]").forEach(
    (b) =>
      (b.onclick = () => {
        const k = b.dataset.pick;
        if (picks.get(pickKey()) === k) picks.delete(pickKey());
        else picks.set(pickKey(), k);
        all("[data-pick]").forEach((btn) => toggle(btn, picks.get(pickKey()) === btn.dataset.pick));
        refresh();
      }),
  );
}
function personalTable() {
  const all = personal(),
    done = all.filter((r) => r.choice);
  if (!done.length) return "";
  const keys = ["alone", "framx", "both", "neither"],
    titles = { ...who, ...options };
  return (
    '<section class="opinion"><div><h2>你的盲看选择 · ' +
    done.length +
    " / " +
    all.length +
    '</h2><button class="quiet" id="exportVotes">导出选择 ↓</button></div>' +
    '<div class="tallies">' +
    keys
      .map((k) => "<span>" + titles[k] + " <b>" + done.filter((r) => r.result === k).length + "</b></span>")
      .join("") +
    "</div>" +
    '<p class="caption">仅本页的个人选择，每种尺寸单独计数。刷新前可以下载。选择不会改变通过率。</p></section>'
  );
}
function exportVotes() {
  const rows = personal()
    .filter((r) => r.choice)
    .map((r) => ({
      experiment: experiment().tag,
      run: r.run,
      task: r.case,
      turn: r.t + 1,
      shape: r.z + 1,
      mask: r.choice,
      choice: r.result,
    }));
  const link = document.createElement("a");
  const uri = URL.createObjectURL(new Blob([JSON.stringify(rows, null, 2)], { type: "application/json" }));
  link.href = uri;
  link.download = experiment().tag + "-my-picks.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(uri), 1000);
}
function compareDetail(m) {
  const result = window.QUALITY?.[m.sha256];
  if (result?.detail != null)
    return (
      "亮度 SSIM " +
      result.detail.toFixed(4) +
      "（相对" +
      (result.prior ? "上一版" : "原片") +
      "）" +
      (result.level == null
        ? ""
        : " · 音量差 " +
          (Math.abs(result.level) < 0.005 ? "小于 0.005" : (result.level > 0 ? "+" : "") + result.level.toFixed(2)) +
          " dB RMS")
    );
  if (result?.dialogue) {
    const d = result.dialogue;
    return d.edits
      ? "字幕与台词相差 " + d.edits + " 字"
      : "台词 " +
          d.characters +
          " 字一致" +
          (d.compared
            ? " · " +
              d.compared +
              "/" +
              d.possible +
              " 个句首尾的偏差中位数 " +
              Math.round(d.median_absolute_ms) +
              " ms"
            : "");
  }
  if (m.media?.panels?.every((p) => p.length === 1)) {
    return m.media.panels
      .map(
        ([span], i) =>
          (i ? "右侧" : "左侧") +
          (span.source === "Day" ? "日景" : "夜景") +
          "从原片 " +
          span.source_start.toFixed(2) +
          " s 开始",
      )
      .join(" · ");
  }
  if (m.media?.picture?.length === 2) {
    return "画面在第 " + m.media.picture[1].frames[0] + " 帧切换（从 0 起）";
  }
  if (m.media?.insert?.length) {
    const cuts = m.media.insert.filter((seg) => seg.source === "Night");
    if (cuts.length === 1)
      return "夜景在第 " + cuts[0].frames[0] + " 至 " + (cuts[0].frames[1] - 1) + " 帧（从 0 起）";
  }
  return "";
}
function details() {
  const p = pair();
  if (blind) {
    vote();
    return;
  }
  const choice = picks.get(pickKey());
  $("details").innerHTML =
    '<div class="notes">' +
    arms
      .map((a, i) => {
        const m = film(a),
          v = m?.media,
          row = p[a].turns[turn];
        const used = row.tools.length
          ? [...new Set(row.tools.map((t) => t.replace(/^(\w+)\./, (_, x) => x.toUpperCase() + " · ")))].join(" · ")
          : "";
        const flags = window.ACTIONS?.[experiment().tag]?.[a]?.rows?.[p.run + "-" + p.case + "-" + row.turn] || [];
        const reopened = flags.includes("mcp_renamed")
          ? " · 通过改名文件恢复工程并导出"
          : flags.includes("mcp_resumed")
            ? " · 通过 MP4 重开工程并导出"
            : "";
        const label =
          who[a] +
          (choice === "both"
            ? " · 都可用"
            : choice === "neither"
              ? " · 都需修改"
              : choice === p[a].mask
                ? " · 你的选择"
                : "");
        let status = row.defect?.startsWith("水纹扩散慢")
          ? '<span class="ok result">复看符合要求</span>'
          : row.delivered
            ? '<span class="ok result">满足要求</span>'
            : '<span class="bad result">未通过</span>';
        const meta = m
          ? '<div class="file">' +
            (metricsOnly
              ? "<span>" + text(m.file) + "</span>"
              : '<a target="_blank" href="' +
                moviePath(m) +
                '.mp4">' +
                text(m.file) +
                " " +
                icon("open") +
                "</a>" +
                (m.srt
                  ? '<a href="' + moviePath(m) + '.srt" download="' + text(m.file.slice(0, -4)) + '.srt">SRT</a>'
                  : "")) +
            "<span>" +
            v.size.join(" × ") +
            "</span><span>" +
            Number(v.fps.toFixed(3)) +
            " fps</span><span>" +
            v.seconds.toFixed(2) +
            " s</span><span>" +
            (m.bytes / 1e6).toFixed(2) +
            " MB</span>" +
            (a === "framx" && workCopy()
              ? '<button class="resume" id="resumeProject">继续剪辑 ' + icon("arrow") + "</button>"
              : "") +
            "</div>"
          : "";
        const continuity = !v
          ? []
          : [
              compareDetail(m),
              v.same_audio ? "音轨数据一致" : "",
              v.same_srt ? "SRT 一致" : "",
              v.valid_srt ? v.cues + " 条字幕，时间有效" : "",
              m.saved ? labelOrigin(m) : a === "framx" ? "交付路径未匹配原生记录" : "",
              v.motion && (!v.audio || v.peak <= 0.0001) ? "无可听声音" : "",
              v.notes?.onsets
                ? v.notes.larger_after + "/" + v.notes.onsets + " 个音符起音后画面变化增大"
                : "",
              v.stereo?.correlation ? "左右声道与原音相关系数 " + v.stereo.correlation.join(" / ") : "",
              v.round_trip?.frames
                ? "往返首尾对应原片段第 " + v.round_trip.endpoints.join(" / ") + " 帧（从 0 起）"
                : "",
              v.credit?.frames ? "原片署名区域差异最大在 " + v.credit.worst_s + " s，灰度平均相差 " + v.credit.max_mae : "",
            ].filter(Boolean);
        return (
          '<div class="note"><div class="note-title"><span>' +
          label +
          "</span><span>" +
          fmt(row.seconds, "seconds") +
          " · " +
          fmt(row.output, "output") +
          " 输出 token</span>" +
          status +
          "</div>" +
          meta +
          "<p>" +
          text(p[a].visual[turn]) +
          "</p>" +
          (row.defect ? '<p class="issue">' + text(row.defect) + "</p>" : "") +
          (continuity.length ? '<p class="extra">' + continuity.join(" · ") + "</p>" : "") +
          (i === 1
            ? '<p class="extra">' +
              (used
                ? (row.successful_calls?.length ? "调用了 " : "尝试未成功 ") + text(used) + reopened
                : "本轮未用 framx 剪辑工具") +
              "</p>"
            : "") +
          "</div>"
        );
      })
      .join("") +
    '</div><hr class="rule"><div class="inspect"><h2>这次请求花了多少</h2><button class="quiet" id="openStats">查看整组数据 ' +
    icon("arrow") +
    "</button></div>" +
    measureTable(...arms.map((a) => measured(a, true))) +
    '<p class="caption">时间从命令启动计到退出。工具重叠时间只算一次，其余含启动和模型响应。总输入已包含缓存，输出已含推理。' +
    (metricsOnly ? "" : "画面对齐到相同的播放秒数，剪点不同会出现内容错位。") +
    "</p>";
  $("openStats").onclick = () => navigate("table");
}
function editionLinks(s) {
  const tests = reports.filter((r) => s.wheel && r.wheel === s.wheel);
  if (tests.length < 2) return "";
  return (
    '<nav class="edition" aria-label="同版本的其他对照"><span>同版本 · 耗时变化</span>' +
    tests
      .map(
        (r) =>
          '<a href="#' +
          encodeURIComponent(r.tag) +
          '/table"' +
          (r === s ? ' aria-current="page"' : "") +
          ">" +
          text(r.title) +
          " <b>" +
          change(r.summary.changes.seconds.median_pct) +
          "</b></a>",
      )
      .join("") +
    "</nav>"
  );
}
const exposure = [
  ["new-tasks", "recheck", "checked", "transfers"],
  ["extra-tasks", "follow", "handoffs"],
  ["mixed", "remixed"],
  ["casual", "casual-recheck", "casual-repeat", "casual-final"],
];
function earlierTags(s) {
  const group = exposure.find((tags) => tags.includes(s.tag));
  return group ? group.slice(0, group.indexOf(s.tag)) : [];
}

const stages = [
  ["changes", "完整三轮", [0, 1, 2]],
  ["initial", "首剪", [0]],
  ["resumed", "继续修改", [1]],
  ["fresh", "新会话接手", [2]],
  ["follow_up", "两次修改合计", [1, 2]],
];
let taskStage = "changes";
function byTask(s) {
  const [key, title, indices] = stages.find(([id]) => taskStage === id);
  const stats = s.summary[key];
  const subset = (pair, arm) => {
    const rows = indices.map((i) => pair[arm].turns[i]);
    const sum = (k) => rows.reduce((total, row) => total + row[k], 0);
    return {
      seconds: sum("seconds"),
      output: sum("output"),
      uncached: sum("uncached"),
      used: rows.filter((t) => t.trigger).length,
      passed: rows.filter((t) => t.delivered).length,
    };
  };
  const rows = s.pairs.map((p, i) => {
    const [a, b] = arms.map((k) => subset(p, k));
    const passed = a.passed === indices.length && b.passed === indices.length;
    const delta = (k) => (passed ? pctText(pct(a[k], b[k])) : change(pct(a[k], b[k])));
    return (
      '<tr><td><button data-pair="' +
      i +
      '" data-j="' +
      indices[0] +
      '">' +
      text(runid(s, p)) +
      " " +
      icon("open") +
      "</button></td><td>" +
      fmt(a.seconds, "seconds") +
      "</td><td>" +
      fmt(b.seconds, "seconds") +
      "</td>" +
      ["seconds", "output", "uncached"].map((k) => "<td>" + delta(k) + "</td>").join("") +
      "<td>" +
      b.used +
      "/" +
      indices.length +
      '</td><td class="' +
      (passed ? "" : "bad") +
      '">' +
      a.passed +
      " / " +
      b.passed +
      "</td></tr>"
    );
  });
  return (
    '<p class="caption" role="status">' +
    title +
    " · " +
    stats.seconds.wins +
    " / " +
    s.pairs.length +
    " 组用时更短。配对中位数变化　耗时 " +
    change(stats.seconds.median_pct) +
    "　输出 " +
    change(stats.output.median_pct) +
    "　未缓存输入 " +
    change(stats.uncached.median_pct) +
    '</p><div class="sheet"><table class="metrics"><thead><tr><th>任务</th><th>Codex</th><th>+ framx</th><th>耗时变化</th><th>输出变化</th><th>未缓存输入变化</th><th>调用</th><th>交付 A / B</th></tr></thead><tbody>' +
    rows.join("") +
    '</tbody></table></div><p class="caption">A 为单用 Codex，B 为 Codex + framx。每边各 ' +
    indices.length +
    " 次请求，包含失败和重试。交付不足的任务不标优劣。点击任务查看对应请求。</p>"
  );
}

function summaryText(s) {
  const editable = s.pairs.flatMap((p) => p.framx.turns).filter(savedTurn).length;
  const x = s.summary,
    z = x.changes;
  const suite = s.kind === "suite";
  const slowWater = s.pairs
    .flatMap((p) => (p.case === "invite" ? p.alone.turns : []))
    .filter((row) => !row.delivered && row.defect?.startsWith("水纹扩散慢")).length;
  const snow =
    s.tag === "checked"
      ? "雪地采访两版都丢了黑边里的署名。"
      : s.tag === "recheck"
        ? "雪地采访去黑边后，framx 版丢失了画外署名。"
        : "";
  let message = suite ? (x.meets_target ? "本轮达到预设目标。" : "本轮未达到预设目标。") : "";
  const intro = s.kind === "casual" && !earlierTags(s).length
    ? "三次都不提文件名。让助手按内容找到刚才修改的版本。素材已见，提示是新写的。"
    : earlierTags(s).length
    ? "这 " + s.pairs.length + " 组任务在修改产品前已经测过，本轮做回归对照。"
    : s.kind === "mixed"
      ? "第一次测试分屏、翻译和配乐三种组合，单独统计。"
      : s.kind === "repeat"
        ? "同一任务多次独立重跑，交替安排先后。"
        : s.kind === "recheck"
          ? "用与初测相反的顺序重测四个已知任务。"
          : s.kind === "additional"
            ? "另外三组新请求。首轮结果保留，单独报告。"
            : s.kind === "holdout"
              ? "新题单独报告，评测前没有用于调试。"
              : "六个任务各含三次请求。百分比取每组完整对话的相对变化中位数。";
  const metric = (label, value, sub, c = "") =>
    "<div><span>" + label + '</span><b class="' + c + '">' + value + "</b><small>" + sub + "</small></div>";
  const card = (k, label) => {
    const q = z[k];
    return metric(label, change(q.median_pct), q.wins + " / " + s.pairs.length + " 组更低", color(q.median_pct));
  };
  return (
    "<h1>" +
    text(s.title) +
    '</h1><p class="intro">' +
    message +
    intro +
    ' 消耗下降显示为负值。</p><div class="lead">' +
    card("seconds", "整组耗时") +
    card("output", "输出 token") +
    metric("首轮自然触发", x.framx.first_use + " / " + s.pairs.length, "共 " + x.framx.trigger + " 次调用，" + editable + " 次交付可续剪") +
    (slowWater
      ? metric(
          "复核后满足要求",
          x.framx.delivered + " / " + x.framx.turns,
          "单用 Codex 通过 " + (x.alone.delivered + slowWater) + " 次",
        )
      : metric(
          "满足要求",
          x.framx.delivered + " / " + x.framx.turns,
          "单用 Codex 通过 " + x.alone.delivered + " 次",
        )) +
    "</div>" +
    (slowWater
      ? '<p class="caption">下表保留原判。检测器漏掉了单用 Codex 的 ' +
        slowWater +
        " 段慢水纹，按原门槛是 " +
        x.alone.delivered +
        " 比 " +
        x.framx.delivered +
        "。复看成片和间隔一秒的抽帧，都有水波扩散。按实际交付是 " +
        (x.alone.delivered + slowWater) +
        " 比 " +
        x.framx.delivered +
        "。" +
        snow +
        "</p>"
      : "")
  );
}
let compareStage = "changes",
  compareMetric = "seconds";
function compareRuns() {
  const values = reports.map((s) => s.summary[compareStage][compareMetric]);
  const most = Math.max(30, Math.ceil(Math.max(...values.map((row) => Math.abs(row.median_pct || 0))) / 10) * 10);
  const direction = compareMetric === "seconds" ? "更快" : "更少";
  const heading = {
    suite: "固定六题",
    holdout: "初次接触",
    recheck: "已见四题",
    additional: "初次接触",
    casual: "不指定文件名",
    mixed: "新组合",
    repeat: "同题复跑",
  };
  let html =
    '<div class="scale" aria-hidden="true"><span>' +
    direction +
    " −" +
    most +
    "%</span><span>与单用 Codex 相同</span><span>+" +
    most +
    "% " +
    (compareMetric === "seconds" ? "更慢" : "更多") +
    "</span></div>";
  for (const kind of ["suite", "holdout", "recheck", "additional", "mixed", "casual", "repeat"]) {
    const items = reports
      .map((s, i) => ({ s, i }))
      .filter((r) => r.s.kind === kind)
      .reverse();
    for (const { s, i } of items) {
      const v = values[i],
        n = v.median_pct,
        pct = n == null ? 0 : (Math.abs(n) / most) * 50;
      html +=
        '<button class="runline" data-exp="' +
        i +
        '"' +
        (i === exp ? ' aria-current="true"' : "") +
        ">" +
        '<span class="round"><b>' +
        text(s.title) +
        "</b><small>" +
        (earlierTags(s).length ? "已见 " + s.pairs.length + " 题" : heading[kind]) +
        " · " +
        v.wins +
        "/" +
        s.pairs.length +
        " 组" +
        direction +
        "</small></span>" +
        '<span class="graph" aria-hidden="true"><i class="' +
        color(n) +
        '" style="width:' +
        pct +
        "%;" +
        (n > 0 ? "right:" : "left:") +
        '50%"></i></span>' +
        '<span class="delta ' +
        color(n) +
        '">' +
        change(n) +
        "</span></button>";
    }
  }
  $("chartRuns").innerHTML = html;
}
const indicators = [
  ["seconds", "耗时"],
  ["output", "输出 token"],
  ["input", "全部输入"],
  ["uncached", "未缓存输入"],
  ["cached", "缓存输入"],
];

function selectors(id, name, stage, metric) {
  const options = (items, value) => items
    .map(([key, title]) => '<option value="' + key + '"' + (key === value ? " selected" : "") + ">" + title + "</option>")
    .join("");
  return '<label>阶段 <select id="' + id + 'Stage" aria-label="' + name + '阶段">' +
    options(stages, stage) +
    '</select></label><label>指标 <select id="' + id + 'Metric" aria-label="' + name + '指标">' +
    options(indicators, metric) + "</select></label>";
}

let orderStage = "changes", orderMetric = "seconds";
function secondPass(first, update = false) {
  if (first.kind !== "suite") return "";
  const other = reports.find(
    (r) =>
      r !== first &&
      r.kind === "suite" &&
      r.wheel === first.wheel &&
      r.pairs.length === first.pairs.length &&
      r.pairs.every((p) => first.pairs.some((q) => q.case === p.case && q.first !== p.first)),
  );
  if (!other) return "";
  const pairs = first.pairs.map((p) => [p, other.pairs.find((q) => q.case === p.case)]);
  const savings = (p, k, turns) => pct(...arms.map((a) => turns.reduce((n, i) => n + p[a].turns[i][k], 0)));
  const complete = (p) => arms.every((a) => p[a].turns.every((r) => r.delivered));
  const lower = (k, t = [0, 1, 2]) =>
    pairs.filter((ps) => ps.every((p) => complete(p) && savings(p, k, t) > 0)).length;
  const n = pairs.length,
    faster = lower("seconds");
  const [stage, name, indices] = stages.find(([k]) => k === orderStage);
  const metric = indicators.find(([k]) => k === orderMetric)[1];
  const runs = [first, other];
  const head = runs.map((r) => "<th>" + text(r.title) + "</th>").join("");
  const comparison =
    '<p class="caption">' + name + "的" + metric + "在两轮中都" + (orderMetric === "seconds" ? "更短" : "更少") +
    "的任务有 " + lower(orderMetric, indices) + " 组。点百分比查看对应成片。</p>" +
    '<div class="sheet"><table class="metrics"><thead><tr><th>任务</th>' + head +
    "<th>本轮先做</th></tr></thead><tbody>" +
    pairs.map(([p, q]) => {
      const row = [p, q].map((r, i) => {
        const diff = savings(r, orderMetric, indices);
        const label = [runid(first, p), runs[i].title, name, metric, change(diff)].join(" ");
        return '<td><button data-pair="' + runs[i].pairs.indexOf(r) + '" data-run="' + reports.indexOf(runs[i]) +
          '" data-j="' + indices[0] + '" aria-label="' + text(label) + '">' +
          (complete(r) ? pctText(diff) : change(diff) + " · 未全部交付") + "</button></td>";
      });
      return "<tr><td>" + text(runid(first, p)) + "</td>" + row.join("") + "<td>" + who[p.first] + "</td></tr>";
    }).join("") + '</tbody><tfoot><tr><th>配对中位数</th>' +
    runs.map((r) => "<td>" + pctText(r.summary[stage][orderMetric].median_pct) + "</td>").join("") +
    "<td></td></tr></tfoot></table></div>";
  if (update) {
    $("orderRows").innerHTML = comparison;
    return;
  }
  return (
    '<details class="allrounds" id="secondPass"><summary>同一版本对调出场顺序，' +
    faster +
    " / " +
    n +
    " 组两次都更快</summary>" +
    '<p class="caption">同一个安装包和六组素材，每组换另一方先做。两轮中有 ' +
    [first, other].filter((r) => r.summary.meets_target).length +
    " 轮达到预设目标。两次都完整交付的任务中，" +
    lower("output") +
    " 组两次都减少输出，" +
    lower("seconds", [1, 2]) +
    " 组两次都更快完成后续修改。</p>" +
    '<div class="controls">' + selectors("order", "对调顺序的", orderStage, orderMetric) +
    '</div><div id="orderRows" aria-live="polite">' + comparison +
    '</div><p class="caption">两轮都更低的计数仅含双方三次请求全部通过的任务。各轮中位数包含未通过任务，单独计算。</p></details>'
  );
}
function allResults() {
  return (
    '<details class="allrounds" id="allRounds"><summary>对比全部 ' +
    reports.length +
    " 组实验</summary>" +
    '<div class="controls">' + selectors("chart", "对比全部实验的", compareStage, compareMetric) +
    '<a href="turns.csv" download="framx-turns.csv">逐轮 CSV ↓</a></div>' +
    '<div id="chartRuns" aria-live="polite"></div><p class="caption">每行显示同一批任务中，配对变化的中位数。点选一行查看那次实验。新题、重跑与固定六题使用不同的任务组合。</p></details>'
  );
}
function savedTurn(row) {
  return row.delivered && row.movies.length > 0 && row.movies.every((movie) => movie.saved);
}
function keepsTrack(s, p, row) {
  const ids = window.ORIGINS?.[s.tag]?.movies;
  return (
    row.delivered &&
    row.movies.length > 0 &&
    row.movies.every((m) => {
      const kind = ids?.[[p.run, p.case, row.turn, m.sha256].join("/")];
      return m.saved && (kind === "motion" || kind === "original");
    })
  );
}
function earlierBriefs(s) {
  const reference = earlierTags(s);
  const prior = reference.map((tag) => reports.find((r) => r.tag === tag)).filter(Boolean);
  if (!prior.length) return "";
  const at = [...prior, s];
  const row = (r, p) => {
    const { alone, framx } = p;
    const counts = (a) => a.turns.filter((t) => t.delivered).length;
    const kept = window.ORIGINS?.[r.tag] ? framx.turns.filter((t) => keepsTrack(r, p, t)).length + " / 3" : "未核";
    const link = [r.tag, "films", p.run, p.case, 3, 1, "ab"].map(encodeURIComponent).join("/");
    return (
      '<tr><td><a href="#' +
      link +
      '">' +
      text(r.title) +
      "</a></td>" +
      ["seconds", "output", "uncached"]
        .map((k) => "<td>" + pctText(pct(alone.totals[k], framx.totals[k])) + "</td>")
        .join("") +
      "<td>" +
      framx.turns.filter((t) => t.trigger).length +
      " / 3</td><td>" +
      kept +
      "</td><td>" +
      counts(alone) +
      " / " +
      counts(framx) +
      "</td></tr>"
    );
  };
  return (
    '<details class="allrounds" id="earlierBriefs"><summary>同一批素材，修复前后怎样</summary>' +
    '<p class="caption">每行都与当轮单用 Codex 的结果配对。点击轮次看新会话交付的成片。保留原轨要求该次交付通过，且所有文件都能从原始素材或动态文字继续剪辑。</p>' +
    s.pairs
      .map(
        (p) =>
          "<h2>" +
          text(runid(s, p)) +
          '</h2><div class="sheet"><table class="metrics"><thead><tr><th>轮次</th><th>耗时</th><th>输出</th><th>未缓存输入</th><th>调用</th><th>保留原轨</th><th>通过 A / B</th></tr></thead><tbody>' +
          at
            .map((r) => {
              const found = r.pairs.find((q) => q.case === p.case);
              return found ? row(r, found) : "";
            })
            .join("") +
          "</tbody></table></div>",
      )
      .join("") +
    '<p class="caption">A 为单用 Codex，B 为 Codex + framx。通过数沿用最初的检测规则，人工复核见该轮说明。首次遇到任务后，后续运行都属于回归测试。模型选择和服务响应时间也会变化。</p></details>'
  );
}
function paths(s) {
  const stats = window.ACTIONS?.[s.tag]?.framx;
  if (!stats) return "";
  const counts = stats.counts;
  const entries = [
    ["cli", "CLI"],
    ["mcp", "MCP"],
    ["help", "查询帮助"],
    ["ffprobe", "提及 ffprobe"],
    ["full", "指定完整检查"],
  ];
  const reply = arms.map((a) => window.ACTIONS[s.tag][a]?.counts?.links || 0);
  const fresh = s.pairs.map((p) => p.framx.turns[2]);
  const opens = fresh.filter((row) => row.trigger).length;
  const saved = fresh.filter(savedTurn).length;
  let continuing = 0;
  const body = s.pairs
    .map((p, i) => {
      let retained = 0;
      const label = text(runid(s, p));
      return (
        '<div class="route"><b>' +
        label +
        "</b>" +
        p.framx.turns
          .map((row, j) => {
            const flags = stats.rows[p.run + "-" + p.case + "-" + row.turn] || [];
            const tools =
              entries
                .slice(0, 2)
                .filter(([k]) => flags.includes(k))
                .map(([, t]) => t)
                .join(" + ") || "其他";
            const allSaved = row.movies.length && row.movies.every((m) => m.saved);
            const original = keepsTrack(s, p, row);
            const exported = row.tools.some((t) => /\.(?:edit_video|deliver_versions|render)$/.test(t));
            if (row.delivered && original && ++retained === 3) continuing++;
            const activity = !row.trigger ? "未调用" : exported ? tools : "仅取材或检查";
            const state = !row.delivered
              ? "未通过"
              : original
                ? "保留原轨"
                : allSaved
                  ? "可改合成片"
                  : row.movies.some((m) => m.saved)
                    ? "部分可改"
                    : "无原生记录";
            return (
              '<button data-pair="' +
              i +
              '" data-j="' +
              j +
              '" aria-label="' +
              label +
              " " +
              labels[j] +
              " " +
              activity +
              " " +
              state +
              '">' +
              "<span>" +
              activity +
              '</span><small class="' +
              (!row.delivered ? "bad" : original ? "ok" : "") +
              '">' +
              state +
              "</small></button>"
            );
          })
          .join("") +
        "</div>"
      );
    })
    .join("");
  return (
    '<details class="deliveryRoutes"><summary>新会话里有 ' +
    opens +
    " / " +
    s.pairs.length +
    " 组再次调用 framx，" + saved + " 组交付了可续剪的工程</summary>" +
    '<p class="caption">一次请求只计一次调用，含取材、预演或失败的尝试。可续剪要求本次通过，且每个交付文件都有匹配的工程记录。</p>' +
    '<p class="caption">' +
    continuing +
    " / " +
    s.pairs.length +
    " 组连续三次通过，且每份交付都能回到原始素材或动态文字。</p>" +
    '<p class="caption">最后一条回复中，所有要求的文件都有对应链接。单用 Codex ' +
    reply[0] +
    " / " +
    stats.turns +
    " 次，使用 framx " +
    reply[1] +
    " / " +
    stats.turns +
    " 次。核对链接目标和当时的文件清单，实际打开方式由聊天客户端决定。</p>" +
    '<div class="route captions"><span>任务</span><span>首剪</span><span>续改</span><span>新会话</span></div>' +
    body +
    (counts.mcp_resumed
      ? '<p class="caption">有 ' +
        counts.mcp_resumed +
        " 条请求通过 MCP 用 MP4 重开工程并完成过导出，其中 " +
        (counts.mcp_renamed || 0) +
        " 条找回了改名的文件。按工具返回值计数，未含 CLI。交付记录按最终文件路径单独核对。</p>"
      : "") +
    '<p class="caption">CLI 或 MCP 表示调用了导出工具。保留原轨指直接引用原始素材或保留动态文字图层。合成片指从之前的导出或中间文件继续剪。点任意格子查看当次请求。</p>' +
    '<p class="caption">共 ' +
    stats.turns +
    " 条请求。" +
    entries.map(([flag, title]) => title + " " + (counts[flag] || 0) + " 条").join(" · ") +
    "。每项独立计数，同一句请求可以走多条路径。</p></details>"
  );
}
function mixHistory(s) {
  const schedule = window.STUDY.keepAudio;
  if (!schedule) return "";
  const rows = s.pairs.flatMap((p, index) =>
    (schedule[p.case] || []).map((n) => {
      const count = p.case === "field" && n === 3 ? 2 : 1;
      const state = arms.map((a) => {
        const m = p[a].turns[n - 1].movies;
        if (m.length !== count || m.some((f) => typeof f.media?.same_audio !== "boolean")) return null;
        return m.every((f) => f.media.same_audio);
      });
      return { index, turn: n - 1, label: text(runid(s, p)), state };
    }),
  );
  if (!rows.length) return "";
  const summary = arms
    .map((a, k) => who[a] + " " + rows.filter((row) => row.state[k]).length + " / " + rows.length)
    .join("，");
  return (
    '<details class="deliveryRoutes" id="mixHistory"><summary>修改后，哪些音轨和上一版逐字节一致</summary>' +
    '<p class="caption">' +
    summary +
    "。只统计应保留整条原声或配乐的修改。一次要两种画幅时，两份都要一致。</p>" +
    '<div class="sheet"><table class="metrics"><thead><tr><th>任务</th><th>Codex</th><th>+ framx</th></tr></thead><tbody>' +
    rows
      .map(
        (r) =>
          '<tr><td><button data-pair="' +
          r.index +
          '" data-j="' +
          r.turn +
          '">' +
          r.label +
          " · " +
          labels[r.turn] +
          "</button></td>" +
          r.state
            .map((v) => "<td>" + (v === null ? "未核实" : v ? '<span class="ok">一致</span>' : "有变化") + "</td>")
            .join("") +
          "</tr>",
      )
      .join("") +
    '</tbody></table></div><p class="caption">逐份比较主音轨的压缩数据。重新编码可能改变数据，听感仍然相同。剪短、变速和调换同期声顺序的请求不参与统计。点击任务回到成片试听。</p></details>'
  );
}
function repeats(s) {
  if (s.kind !== "repeat" || s.pairs.length < 2) return "";
  const stats = (arm, k) => {
    const xs = s.pairs.map((p) => p[arm].totals[k]).sort((a, b) => a - b);
    const i = Math.floor(xs.length / 2),
      median = xs.length % 2 ? xs[i] : (xs[i - 1] + xs[i]) / 2;
    return "<td>" + fmt(median, k) + "</td><td>" + fmt(xs[0], k) + " – " + fmt(xs.at(-1), k) + "</td>";
  };
  const measures = [
    ["seconds", "总耗时"],
    ["output", "输出 token"],
    ["input", "全部输入"],
    ["uncached", "未缓存输入"],
  ];
  return (
    '<h2>每次从头做同一支访谈</h2><div class="sheet"><table class="metrics"><thead><tr>' +
    "<th>指标</th><th>Codex 中位数</th><th>范围</th><th>+ framx 中位数</th><th>范围</th></tr></thead><tbody>" +
    measures
      .map(([k, label]) => "<tr><td>" + label + "</td>" + arms.map((arm) => stats(arm, k)).join("") + "</tr>")
      .join("") +
    '</tbody></table></div><p class="caption">两组分别统计完整对话的中位数、最小值和最大值。上方的变化比例逐对计算后取中位数。每次复跑都计入，包含未通过的请求。</p>'
  );
}
function table() {
  const s = experiment(),
    r = s.summary;
  const expanded = $("allRounds")?.open;
  let html =
    summaryText(s) + editionLinks(s) + personalTable() + secondPass(s) + earlierBriefs(s) + repeats(s) + allResults();
  html +=
    '<div class="taskheading"><h2>按任务对照</h2><label>阶段 <select id="taskStage" aria-label="按对话阶段查看任务">' +
    stages
      .map(
        ([id, label]) =>
          '<option value="' + id + '"' + (id === taskStage ? " selected" : "") + ">" + label + "</option>",
      )
      .join("") +
    '</select></label></div><div id="taskCosts">' +
    byTask(s) +
    "</div>";
  if (s.kind === "repeat")
    html +=
      '<h2>重复运行的波动</h2><p class="intro">' +
      arms
        .map((a) => {
          const v = r[a].ranges.seconds;
          return (
            who[a] +
            " 中位数 " +
            v[1].toFixed(1) +
            " 秒，范围 " +
            v[0].toFixed(1) +
            " 至 " +
            v[2].toFixed(1) +
            " 秒。"
          );
        })
        .join(" ") +
      "</p>";
  html +=
    '<h2>不同阶段的变化中位数</h2><div class="sheet"><table class="metrics"><thead><tr><th>对话</th><th>耗时</th><th>输出</th><th>输入</th><th>缓存</th><th>未缓存</th></tr></thead><tbody>';
  for (const [id, name] of [...stages.slice(1), stages[0]]) {
    html +=
      "<tr><td>" +
      name +
      "</td>" +
      ["seconds", "output", "input", "cached", "uncached"]
        .map((k) => "<td>" + pctText(r[id][k].median_pct) + "</td>")
        .join("") +
      "</tr>";
  }
  html += "</tbody></table></div><h2>本轮实际用量</h2>" + measureTable(...arms.map((a) => measured(a, false)));
  html +=
    '<p class="caption">按实际量直接相加，受长任务影响更大。工具调用时间去重，另计启动、请求和其他等待。原生编辑记录匹配 ' +
    r.framx.saved +
    " / " +
    r.framx.movies +
    " 个 framx 组文件。" +
    originSummary(s) +
    "两边有 " +
    r.complete_pairs +
    " 组全部通过。</p>";
  html += paths(s) + mixHistory(s);
  html +=
    '<h2>回看每次请求</h2><div class="sheet"><table class="metrics"><thead><tr><th>任务</th><th>耗时 A / B</th><th>输出 A / B</th><th>未缓存 A / B</th><th>状态 A / B</th></tr></thead><tbody>';
  s.pairs.forEach((p, i) =>
    p.alone.turns.forEach((_, j) => {
      const rows = arms.map((a) => p[a].turns[j]);
      html +=
        '<tr><td><button data-pair="' +
        i +
        '" data-j="' +
        j +
        '">' +
        text(runid(s, p)) +
        " · " +
        labels[j] +
        "</button></td>" +
        ["seconds", "output", "uncached"]
          .map((k) => "<td>" + rows.map((row) => fmt(row[k], k)).join(" / ") + "</td>")
          .join("") +
        "<td>" +
        rows.map((row) => (row.delivered ? "通过" : '<span class="bad">未过</span>')).join(" / ") +
        "</td></tr>";
    }),
  );
  $("table").innerHTML = html + "</tbody></table></div>";
  if ($("exportVotes")) $("exportVotes").onclick = exportVotes;
  $("allRounds").open = Boolean(expanded);
  if ($("secondPass")) {
    $("secondPass").onchange = () => {
      orderStage = $("orderStage").value;
      orderMetric = $("orderMetric").value;
      secondPass(s, true);
    };
  }
  $("chartStage").onchange = (e) => {
    compareStage = e.target.value;
    compareRuns();
  };
  $("chartMetric").onchange = (e) => {
    compareMetric = e.target.value;
    compareRuns();
  };
  $("chartRuns").onclick = (e) => {
    const b = e.target.closest("[data-exp]");
    if (!b) return;
    const prev = pair().case;
    exp = Number(b.dataset.exp);
    task = Math.max(
      0,
      experiment().pairs.findIndex((p) => p.case === prev),
    );
    shape = 0;
    show();
    $("allRounds").open = true;
    $("chartRuns").querySelector("[aria-current]").focus({ preventScroll: true });
  };
  compareRuns();
  $("taskStage").onchange = (e) => {
    taskStage = e.target.value;
    $("taskCosts").innerHTML = byTask(s);
  };
  $("table").onclick = (event) => {
    const b = event.target.closest("[data-pair]");
    if (!b) return;
    if (b.hasAttribute("data-run")) exp = Number(b.dataset.run);
    task = +b.dataset.pair;
    turn = +(b.dataset.j || 0);
    shape = 0;
    navigate("films");
  };
}

function workCopy() {
  const p = pair(),
    m = film("framx"),
    k = [experiment().tag, p.run, p.case, m?.sha256.slice(0, 18)].join("/");
  const rel = window.PROJECTS?.[k];
  return location.protocol === "file:" && typeof rel === "string" &&
    rel.split("/").every((p) => /^[\p{L}\p{M}\p{N}_. -]+$/u.test(p) && p !== "." && p !== "..")
    ? rel
    : null;
}
function showRoute(mode) {
  const clip = workCopy();
  if (!clip) return;
  const quote = (s) => "'" + s.replaceAll("'", "'\\''") + "'";
  const abs = (rel) => decodeURIComponent(new URL(rel, location.href).pathname).replace(/\/$/, "");
  const root = abs("../../"),
    base = abs("edits/" + experiment().tag),
    file = abs("edits/" + clip);
  const chain =
    "(cd " +
    quote(root) +
    " && FRAMX_DATA=" +
    quote(base + "/data") +
    " FRAMX_CACHE=" +
    quote(base + "/cache") +
    " .venv/bin/framx ";
  const inside = mode === "app";
  all("[data-route]").forEach((b) => toggle(b, b.dataset.route === mode));
  $("how").textContent = inside
    ? "把命令粘贴到终端并回车，浏览器会打开这版时间线。用完在终端按 Ctrl+C 结束。"
    : "把下面的内容粘贴进新会话。可以直接改第一句，说明你想调整哪里。";
  const ideas = {
    field: "把这段访谈另存一版。开头加一行小字「来自黄石公园」，两秒后消失。不要遮住人脸、标题或字幕。",
    ride: "做一版发给骑手群的短片。保留周五中午的报名截止时间和集合地点，去掉邮箱提醒。",
    wild: "把单只海獭的镜头挪到最后，其他两段顺序不动。保留同期声，已有的标题跟着原镜头走。",
    type: "把播出时间改成 SATURDAY 7 PM。保留现有配色、动效和画幅。",
    quick: "保留中间两秒，做成横版，保持当前播放速度和声音。",
    mix: "把日景和夜景互换顺序。沿用原声，已有的标题跟着夜景走。",
    survey: (turn === 2 ? "把标题改成" : "在左上角加上标题") + " Maine。只在开始三秒显示，不要遮住人或字幕。",
    travel: "把红桥和船放到片头，" + (turn === 0 ? "不加字。" : "标题仍然只跟着彩色房子。"),
    playlist:
      turn === 2
        ? "把标题改为 Listen to Yellowstone，保持原来的位置和持续时间。"
        : "左上角加一个小标题 Listen to Yellowstone，时长两秒。",
    duet: "把两边的画面改成上下排列。保留当前声音、左右顺序和时长，已有的标题要跟着对应的画面。",
    meetup: "在不改变原话和字幕的情况下，给集合地点那句话加一行顶端小字「别走错门」。",
    lobby: "把字换成「直播马上开始」，动画和声音保持不变。",
    loop: "把这个循环再重复一次，时长翻倍，保留当前分辨率和静音。",
    reminder: "把第二条字幕改为 Check your spam folder too. 保留原声和第一条字幕。",
    bed: "视频最后半秒配乐淡出，不改画面、文字或片长。",
    radio: "把节目编号改成「广播计划 03」，保留声音和节奏。",
    cutaway: turn
      ? "夜景镜头上的小字改成「入夜后」，保持原来的位置和时间。"
      : "给夜景镜头加一行小字「入夜后」，放在右上角。",
    invite: "把展览日期改成 6 月 12 日，保留版式和动画。",
    trim: "做一个两秒的节选，保留中间的画面和声音。",
  };
  const prompt = [
    ideas[pair().case] || "把这条视频做成方形。",
    "从 " + file + " 的原始时间线继续，另存新文件，保留旧版。",
    "这是本机独立工程。先用下方命令读取原工程。后续每次运行 .venv/bin/framx 都要指定这两个环境变量、进入同一目录。检查成片再把链接给我。",
    chain + "prepare-edit " + quote(file) + " --mode timeline --json)",
  ].join("\n\n");
  $("payload").value = inside ? chain + "review " + quote(file) + ")" : prompt;
  $("payload").rows = inside ? 6 : 11;
  $("takeText").textContent = inside ? "复制命令" : "复制修改请求";
  $("copied").textContent = "";
}
$("details").addEventListener("click", (e) => {
  if (!e.target.closest("#resumeProject") || !workCopy()) return;
  stop();
  $("fromMovie").textContent = film("framx").file + " · " + labels[turn] + " · " + experiment().title;
  showRoute("app");
  $("handoff").showModal();
  $("handoff").scrollTop = 0;
});
all("[data-route]").forEach((btn) => (btn.onclick = () => showRoute(btn.dataset.route)));
$("takeText").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("payload").value);
    $("copied").textContent = "已复制";
  } catch {
    $("payload").focus();
    $("payload").select();
    $("copied").textContent = "请按 ⌘C 复制";
  }
};
$("closeHandoff").onclick = () => $("handoff").close();

function method() {
  const s = experiment();
  $("method").innerHTML =
    '<h1>这些数字是怎么来的</h1><div class="copy">' +
    "<p>同一台 Mac，同一套 Codex CLI，模型为 <code>gpt-6.3-astra</code>，推理强度 medium。每组给模型三条普通人的请求，两边逐字相同。提示里没有指定剪辑软件。</p>" +
    "<h2>两套干净环境</h2><p>每组重新建立项目和用户目录。A 有 Python、FFmpeg、FFprobe、MLX Whisper 和本地权重。B 额外安装 framx 的 wheel、默认技能和 MCP 服务。两边都关闭搜索和其他插件，不提供预先生成的索引或字幕。</p>" +
    "<p>首轮开新会话，第二轮续接，第三轮在同一项目里重新开会话。上一版文件都留在原处。配对顺序交替。安装时间单列在评测之外，启动、编译、工具执行和所有重试都在计时内。实际运行上限为每次 800 秒。</p>" +
    "<h2>怎么算触发与交付</h2><p>查帮助和读技能不会算作触发。模型实际调用取材、剪辑或检查工具才计入。触发不保证交付。另查成片能否对应到相同文件摘要的原生编辑记录。这个计数不代表所有素材或文字都能单独修改。</p>" +
    "<p>每个 MP4 独立完整解码，检查尺寸、帧率、时长和音轨。需要字幕时检查 SRT 的时间和内容。通过声波匹配复核选段和顺序。先随机隐藏来源，对照抽帧记录可读性、构图与内容，再检查文件和时间。画面评语来自一次审看，观感有主观差异。</p>" +
    "<p>部分片段另有逐帧检查。亮度 SSIM 将未加字的截取段和同一时刻原片比较，压缩版与压缩前比较，1 代表亮度完全一致。句首尾的偏差用原台词的波形定位与 SRT 对照，忽略标点。合并成一句的内部分界不计入。夜景插镜依据画面中部与原片的逐帧匹配。</p>" +
    "<h2>时间与 token</h2><p>总耗时是每次 Codex 命令从启动到退出的墙钟时间。工具调用期间按每项调用与返回时间取并集，重叠只计一次。其余耗时包括命令启动、网络、模型响应、收尾等，无法直接归为模型推理。模型用量记录指至少有一次输入的 token 计量事件。CSV 里的 tool_s 保留了每次调用直接相加的值。输入包含命中缓存的部分，未缓存输入等于总输入减缓存。续接会话扣除此前累计量，再与逐请求记录核对。输出已包含推理。用量不能直接推算成订阅账单。</p>" +
    "<h2>预设目标</h2><p>原六题分别计算配对变化。完整三次对话的耗时和输出 token 中位数都要减少至少 20%，至少四组更快，至少五组在第一条自然触发，通过数不能下降。排除任一方未完成的配对后还要检查一次，避免失败被算成加速。新题与单题复跑各自报告。</p>" +
    "<p>已用于修改产品的题目只能说明回归表现。结果适用于这一批素材、模型和这台 Mac，不能推断所有视频任务。</p>" +
    "<h2>本轮记录</h2><p>" +
    text(s.title) +
    " · " +
    s.pairs.length +
    " 个配对</p><code>SHA-256 · " +
    text(s.wheel) +
    "</code><p>" +
    (metricsOnly
      ? "此页可离线查看全部记录和评语，未附原始视频。"
      : "显示的 MP4 和 SRT 文件链接指向两边实际交付的版本。") +
    "</p></div>";
}
function navigate(v) {
  view = v;
  show();
  scrollTo(0, 0);
}
$("runs").onchange = (e) => {
  const c = pair().case;
  exp = Number(e.target.value);
  task = Math.max(
    0,
    experiment().pairs.findIndex((p) => p.case === c),
  );
  shape = 0;
  show();
  scrollTo(0, 0);
};
all("[data-view]").forEach((b) => (b.onclick = () => navigate(b.dataset.view)));
$("cases").onclick = (e) => {
  const b = e.target.closest("[data-task]");
  if (b) {
    task = +b.dataset.task;
    shape = 0;
    show();
  }
};
$("turns").onclick = (e) => {
  const b = e.target.closest("[data-turn]");
  if (b) {
    turn = +b.dataset.turn;
    shape = 0;
    show();
  }
};
$("switches").onclick = (e) => {
  const b = e.target.closest("[data-size]");
  if (b) {
    shape = +b.dataset.size;
    show(true);
  }
};
$("players").onclick = (e) => {
  const b = e.target.closest("[data-listen]");
  if (b) listen(+b.dataset.listen);
};
$("blind").onclick = () => {
  const prev = order[selected];
  blind = !blind;
  selected = blind ? 0 : arms.indexOf(prev);
  show(true);
};
$("seek").oninput = (e) => seek(Number(e.target.value));
$("speed").onchange = setRate;
$("play").onclick = play;
$("restart").onclick = () => seek(0);
$("mute").onclick = () => {
  muted = !muted;
  listen();
};
$("focus").onclick = () => focus(!document.body.classList.contains("focus"));
document.addEventListener("keydown", (e) => {
  if (metricsOnly || $("handoff").open || view !== "films" || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.key === "Escape") {
    focus(false);
    return;
  }
  if (/^(INPUT|SELECT|A)$/.test(e.target.tagName)) return;
  if (e.code === "Space" && e.target.tagName !== "BUTTON") {
    e.preventDefault();
    play();
  }
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    e.preventDefault();
    stop();
    const fps = film(order[selected])?.media.fps || 30;
    seek(time + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 : 1 / fps));
  }
  if (e.code === "KeyF") focus(!document.body.classList.contains("focus"));
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) stop();
});
window.addEventListener("hashchange", start);
start();
