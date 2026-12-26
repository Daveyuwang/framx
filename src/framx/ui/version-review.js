// A column always refers to the same output frame in every saved file.
import { tx } from "./i18n.js";
import { RATIO, clock, h, icon, stamp } from "./api.js";
import { problem } from "./problems.js";
import { syncMedia } from "./stage-media.js";

function shape(row) {
  const [w,h] = row.size;
  const match = Object.keys(RATIO).find(s=>{
    const [a,b] = s.split("x");
    return a*h === b*w;
  });
  return RATIO[match] || row.size.join(" × ");
}
const reasons = { name_plate:tx("versions.namePlate"), title:tx("versions.title"), subtitle:tx("versions.longSubtitle"),
  sample:tx("versions.sample"), requested:tx("versions.requested") };
const scopes = { media:tx("versions.mediaCheck"), subtitles:tx("versions.subtitleCheck"), sound:tx("versions.soundCheck"),
  full:tx("versions.fullCheck"), incomplete:tx("versions.incomplete") };

export function frameURL(row, frame) {
  return `/api/clips/${row.id}/thumb?frame=${frame}&version=${row.version}`;
}

function issueName(f) {
  const when = f.at == null ? "" : clock(f.at) + (f.end > f.at ? tx("ui.to") + clock(f.end) : "");
  return [problem(f).title, when].filter(Boolean).join("  ");
}

function details(row) {
  const size = row.size.join("x");
  const mix = row.mix === "pass" ? tx("versions.mixMatched") : row.mix === "fail" ? tx("versions.mixChanged") : tx("versions.mixUnverified");
  return h("a", { class:"version-result", href:`#/clip/${row.id}`, "aria-label":tx("versions.open") + size + tx("versions.version") },
    h("span", {}, h("b", {}, shape(row)),
      !row.stale && row.bytes ? h("span", {class:"file-bytes num", title:row.bytes.toLocaleString() + tx("versions.bytes")},
        row.bytes < 10000 ? Math.ceil(row.bytes/1000) + " KB" : (row.bytes/1e6).toFixed(2) + " MB") : null,
      h("span", {class:"meta"}, row.stale ? tx("versions.changed") :
        size.replace("x"," × ") + " / " + mix + (row.status === "needs_review" ? tx("versions.review") : "")),
      !row.stale && h("span", {class:"meta"}, scopes[row.check?.scope] || tx("versions.incomplete"))), icon("right"));
}

export function reviewVersions(result, opened) {
  const { versions:rows, review_points:saved = [], finding_points:reports = [] } = result;
  const points = saved.filter(p=>p.row == null || !rows[p.row].stale);
  // A revised file's finding no longer applies. Other sizes can still show the same moment.
  if (!points.length && saved.length) {
    const {frame, at, targets} = saved[0];
    points.push({frame, at, targets, reason:"sample"});
  }
  const node = h("div", {class:"versions-done"});
  const list = h("div", {class:"review-issues"});
  for (const [i, row] of rows.entries()) {
    if (row.stale) continue;
    if (row.check?.error) list.append(h("p", {class:"hint version-error"}, shape(row) + "  ", row.check.error));
    for (const [j, issue] of (row.check?.findings || []).entries()) {
      const report = reports.find(p=>p.row === i && p.finding === j);
      const title = shape(row) + "  " + issueName(issue);
      const { help } = problem(issue);
      list.append(h("div", {}, report ? h("button", {type:"button", class:"quiet small",
        onclick:()=>open(report)}, icon("expand"), title) : h("b", {}, title),
        h("p", {class:"hint"}, help || issue.detail)));
    }
  }
  const available = rows.some(row=>!row.stale);
  const compact = available && points.length && view(points[0]);
  if (compact) node.append(compact.node);
  if (list.childElementCount) node.append(h("details", {class:"review-report"},
    h("summary", {}, tx("versions.allFindings", list.childElementCount)), list));
  node.append(...rows.map(details));
  return node;

  function open(point) {
    const large = view(point, true);
    const name = tx("versions.compareSizes");
    const dialog = h("dialog", {class:"framing-dialog review-dialog", "aria-label":name,
      onkeydown:e=>e.stopPropagation(), onclose() {
        large.stop();
        dialog.remove();
        if (compact && node.isConnected && compact.current() !== large.current()) compact.choose(large.current());
      }}, h("div", {class:"framing-head"}, h("h2", {}, name),
        h("button", {class:"quiet small", onclick:()=>dialog.close()}, tx("ui.close"))), large.node);
    document.body.append(dialog);
    opened(dialog);
    dialog.showModal();
  }

  function view(start, large = false) {
    let point, playing = false, animation, run = 0;
    const pictures = h("div", {class:"review-pictures"});
    const tabs = h("div", {class:"review-times seg", role:"group", "aria-label":tx("versions.moments")});
    const why = h("strong", {class:"review-reason", "aria-live":"polite"});
    const notice = h("p", {role:"status", class:"hint version-error", hidden:true});
    const elapsed = h("span", {class:"num"});
    const play = h("button", {type:"button", class:"small", onclick:playContext});
    const enlarge = h("button", {type:"button", class:"small", onclick:()=>open(point)},
      icon("expand"), tx("versions.compareSizes"));
    const header = h("div", {class:"field-row"}, why, large ? elapsed : enlarge);
    const node = h("div", {class:"review-column"}, header,
      large ? h("div", {class:"inline"}, tabs, play) : tabs, pictures, notice);
    const previews = [];
    const buttons = points.map(p=>{
      const btn = h("button", {type:"button", class:"num", title:stamp(p.at) + tx("frameNotes.frame") + p.frame,
        onclick:()=>choose(p)}, clock(p.at));
      tabs.append(btn);
      return btn;
    });

    function choose(p) {
      stop();
      point = p;
      notice.hidden = true;
      const selected = points.includes(p) ? p : points.find(q=>q.row === p.row && q.finding === p.finding);
      buttons.forEach((button,i)=>button.setAttribute("aria-pressed", String(points[i] === selected)));
      const issue = p.row == null ? null : rows[p.row].check.findings[p.finding];
      why.textContent = issue ? shape(rows[p.row]) + "  " + issueName(issue) : reasons[p.reason];
      elapsed.textContent = stamp(p.at);
      pictures.replaceChildren();
      previews.length = 0;
      for (const [i, row] of rows.entries()) {
        if (row.stale) continue;
        const title = shape(row);
        const image = h("img", {src:frameURL(row, p.frame), alt:title, onerror:failed});
        const video = large && h("video", {playsinline:true, preload:"none", hidden:true, onerror:failed,
          src:`/api/clips/${row.id}/video?version=${row.version}`});
        if (video) previews.push({video, image, row});
        const target = p.targets[i] || {kind:"frame",index:0};
        const href = `#/clip/${row.id}/review-${p.frame}-${row.version}-${target.kind}-${target.index}`;
        const label = tx("versions.openAt", title, stamp(p.at)) + tx("frameNotes.frame") + p.frame;
        pictures.append(h("a", {class:"review-still", href, title:label,
          onclick:()=>node.closest("dialog")?.close(), "aria-label":label},
          h("span", {}, image, video), title));
      }
    }

    function stop() {
      ++run;
      cancelAnimationFrame(animation);
      playing = false;
      for (const {video, image} of previews) {
        video.pause();
        video.hidden = true;
        image.hidden = false;
      }
      play.replaceChildren(icon("play"), tx("versions.playContext"));
      if (point) elapsed.textContent = stamp(point.at);
    }

    function failed(e) {
      if (e && !pictures.contains(e.target)) return;
      stop();
      notice.textContent = tx("versions.unavailable");
      notice.hidden = false;
    }

    async function playContext() {
      if (playing) return stop();
      const token = ++run;
      const main = previews.find(p=>p.row === rows[point.row]) || previews[0];
      const issue = point.row == null ? null : main.row.check.findings[point.finding];
      const from = Math.max(0, point.at - 4, (issue?.at ?? point.at) - 1.5);
      const until = Math.min(main.row.duration, from + 8, (issue?.end ?? point.at) + 1.5);
      const master = main.video;
      function tick() {
        if (token !== run) return;
        if (master.ended || master.currentTime >= until) return stop();
        elapsed.textContent = stamp(master.currentTime);
        for (const {video} of previews) {
          if (video !== master) syncMedia(video, master.currentTime, 1, !master.seeking, 0);
        }
        animation = requestAnimationFrame(tick);
      }
      playing = true;
      play.replaceChildren(icon("pause"), tx("versions.backToFrame"));
      try {
        await Promise.all(previews.map(({video,image})=>{
          video.muted = video !== master;
          video.hidden = false;
          image.hidden = true;
          video.currentTime = from;
          return video.play();
        }));
        tick();
      } catch {
        if (run === token) failed();
      }
    }
    choose(start);
    return {node, stop, choose, current:()=>point};
  }
}
