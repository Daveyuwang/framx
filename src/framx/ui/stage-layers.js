// Handles sit on the real frame. The original player already has its titles burned in,
// so only the transparent hit regions appear until an edit activates the source view.
import { tx } from "./i18n.js";
import { h } from "./api.js";
import { drawn, frameAt, hides, putLayer, restyle, TIGHT } from "./draft.js";
import { activeWord, byWord, captionStyle, clearPlace, clearPlaces, clipTo, focusPosition, lineCue, partInLayer, speechCues,
  titlePoint, transformLayer, wholePicture } from "./stage-geometry.js";
import { drawCovers, mediaURL, releaseMedia, shown, syncMedia, unlit } from "./stage-media.js";

// libass sizes the font's line box. CSS sizes its em. Measure each local face once. This one names two heights for its lines, and
// browsers take the other.
const fontScale = new Map([["Hiragino Sans GB",.8065]]);
function em(face) {
  if (!fontScale.has(face)) {
    const ctx = document.createElement("canvas").getContext("2d");
    ctx.font = "bold 100px " + face;
    const box = ctx.measureText("Hg");
    fontScale.set(face,100/((box.fontBoundingBoxAscent + box.fontBoundingBoxDescent) || 115));
  }
  return fontScale.get(face);
}
const pc = v => (v*100)+"%";
const and = (v, pads) => "calc("+pc(v)+" + "+pads+"em * var(--pad) / var(--em))"; // a share, and so many times the edge of a box
// A round outline: CSS strokes have a point at every sharp corner. The inner ring closes the gap around a small dot.
const RING = [[48,1],[16,.5]].flatMap(([n,r])=>Array.from({length:n},(_,k)=>[Math.cos(2*Math.PI*k/n)*r,Math.sin(2*Math.PI*k/n)*r]));
const outline = reach => reach ? RING.map(at=>at.map(v=>(v*reach).toFixed(4)+"em").join(" ")+" #000").join(",") : "none";
const rect = (node, [x,y,w,h]) => Object.assign(node.style, {
  left:pc(x), top:pc(y), width:pc(w), height:pc(h), transform:"none",
});

function applyLayer(st, d, item, patch) {
  const { kind, index } = item;
  if (kind === "subtitle") {
    restyle(d.set, patch.size != null ? {size:patch.size} : {position:patch.position});
  } else if (kind === "crop") {
    const row = d.clips[index];
    if (!row.camera) {
      row.camera = { from:patch.point, to:[...patch.point], start:0, land:null, ease:"linear" };
    } else if (item.key) row.camera[item.key] = patch.point;
    else Object.assign(row.camera,{ from:patch.point, to:[...patch.point] });
  } else {
    putLayer(st,d,index,Object.fromEntries(["size","box","position"].filter(key=>patch[key] != null).map(key=>[key,patch[key]])),item.row);
  }
}

function drawTitle(node, item, patch) {
  const { row, original, edge } = item;
  const { xy:[x,y], align } = titlePoint(patch?.position ? patch : row, original);
  const plate = row.style === "lower-third";
  const changed = plate && (row.text !== original?.text || row.size !== original?.size || patch?.size != null);
  const size = patch?.size ?? (!changed && row.size === original?.size && original?.text_size || row.size || .06);
  const face = TIGHT.test(row.text) && !/\w/.test(row.text) ? "PingFang SC" : "Arial"; // the font whose lines it has
  const content = node.firstElementChild;
  const words = drawn(original?.rows && original.text === row.text && size === original.text_size ? original.rows : row.text);
  if (plate && words.includes("\n")) {
    const [name, ...lines] = words.split("\n");
    const role = h("span", {}, lines.join("\n"));
    Object.assign(role.style, { display:"block", fontWeight:"normal", fontSize:row.role_scale+"em" });
    content.replaceChildren(h("span",{},name), role);
  } else content.replaceChildren(h("span",{},words));
  content.style.background = shown(row.background) || "";
  node.style.setProperty("--pad",row.background ? .35 : 0);
  node.style.setProperty("--em",em(face));
  node.style.setProperty("--outline",outline(row.background ? 0 : .029/em(face)));
  node.classList.toggle("centred",align === .5);
  node.classList.toggle("boxed",!!row.background);
  Object.assign(node.style, {
    left:pc(x), top:pc(y), transform:"translate("+and(-align,2*align-1)+",-50%)", fontSize:(size*edge*em(face))+"px",
    fontFamily:'"'+face+'", "Arial CJK", sans-serif', textAlign:align === 0 ? "left" : align === 1 ? "right" : "",
    fontWeight:row.bold === false ? "normal":"bold", color:shown(row.color) || "white",
  });
  node.classList.remove("block");
  if (row.background) node.classList.toggle("block",content.childElementCount > 1 || content.getClientRects().length > 1);
  if (changed) {
    // The saved fit belongs to the old words. Keep each new row together while typing.
    const { clientWidth:w, clientHeight:h } = node.parentElement;
    const lines = 1 + row.role_scale * (words.split("\n").length - 1);
    const paddingLimit = row.background && align !== .5 ? .04*w/.35 : Infinity;
    const scale = Math.min(1, .86*w/node.offsetWidth, Math.min(paddingLimit, .18*h/lines)/(size*edge));
    if (scale < 1) node.style.fontSize = (scale*size*edge*em(face))+"px";
    if (!patch?.position && typeof row.position === "string" && row.position.startsWith("bottom")) {
      const bottom = h >= 1.6*w ? .74 : .96;
      node.style.top = pc(Math.min(y, bottom - node.offsetHeight/(2*h)));
    }
  }
}
function drawCaption(node, item, patch) {
  const { style, edge, size } = item, face = style.font || "Arial";
  node.style.setProperty("--em",em(face));
  node.style.setProperty("--pad",style.background ? .345 : 0);
  node.style.setProperty("--outline",outline((style.background ? .045 : .09)/em(face)));
  node.classList.toggle("boxed",!!style.background);
  Object.assign(node.style, {
    left:pc((1+style.left-style.right)/2), top:pc(patch?.position ?? style.bottom), width:"",
    maxWidth:and(1-style.left-style.right,2), transform:"translate(-50%,"+and(-1,1)+")",
    fontSize:edge*style.size*em(face)*(patch?.size ?? size)/size+"px", color:shown(style.color),
    backgroundColor:shown(style.background) || "transparent", fontFamily:face,
  });
  const content = node.firstElementChild;
  item.fill(content);
  if (content.scrollWidth>content.clientWidth+1) // a word wider than its row is drawn smaller
    content.style.fontSize = (parseFloat(content.style.fontSize) || 1)*content.clientWidth/content.scrollWidth+"em";
  if (!style.background) return;
  // The box is as wide as its longest row. CSS gives a text that wraps all the room it has.
  const text = document.createRange();
  text.selectNodeContents(content);
  node.style.width = "calc("+Math.ceil(text.getBoundingClientRect().width)+"px + 2em * var(--pad) / var(--em))";
}

const ALONE = 2; // caption_presets.ALONE

// A line of text, or what its word effect has reached: that word on its own, large, or marked within the line.
function drawWords(content, text, words, word, look) {
  const { preset, highlight, keywords } = look || {};
  const alone = word && preset === "word-pop", said = word && drawn(word.text);
  text = drawn(text);
  content.textContent = alone ? said : text;
  content.style.color = alone && !keywords?.length && shown(highlight) || "";
  content.style.whiteSpace = alone ? "nowrap" : "";
  content.style.fontSize = alone ? ALONE+"em" : "";
  if (!word || alone || highlight === false) return;
  let at = 0;
  for (let k=0;k<word.i;k++) {
    const before = drawn(words[k].w);
    const found = text.indexOf(before,at);
    if (found>=0) at = found+before.length;
  }
  const start = text.indexOf(said,at);
  if (start<0) return;
  const mark = h("span",{},said);
  mark.style.color = shown(highlight || "#FFD60A");
  content.replaceChildren(text.slice(0,start),mark,text.slice(start+said.length));
}

function geometry(node, item, patch) {
  if (item.kind === "title") drawTitle(node,item,patch);
  else if (item.kind === "subtitle") drawCaption(node,item,patch);
  else rect(node,patch?.box || item.box);
}

function shape(root, node, item, corner) {
  const frame = root.getBoundingClientRect();
  const r = node.getBoundingClientRect();
  const box = item.box || [(r.x-frame.x)/frame.width, (r.y-frame.y)/frame.height, r.width/frame.width, r.height/frame.height];
  return { ...item, corner, box, frame };
}

// Bring a picture to this time of the movie, and return the second of its file that it shows.
function syncPicture(node, row, time, playing, fps) {
  const media = node.firstElementChild;
  if (media?.tagName !== "VIDEO") return 0;
  const speed = row.speed || 1, past = time-row.start;
  const elapsed = (playing ? past : (frameAt(past,fps)+.5)/fps-.0002)*speed; // as in stage-media.js
  const start = row.in || 0;
  const span = row.source_duration - start, at = start + (row.loop && span>0 ? elapsed%span : elapsed);
  syncMedia(media,at,speed,playing,0);
  return at;
}

export function createLayers(root, context, studio, controls) {
  const { draft, el, mutate, server, ui } = context;
  const nodes = new Map();
  const xGuide = h("i", { class: "stage-line x", hidden:true });
  const yGuide = h("i", { class: "stage-line y", hidden:true });
  root.append(xGuide,yGuide);
  const clearLines = () => { xGuide.hidden = yGuide.hidden = true; };
  let drag = null;
  let last = null;
  let cues = [];

  function select(item, focus) {
    const { kind,index } = item;
    ui.selectedAudio = null;
    ui.selectedSubtitle = kind === "subtitle" ? index : null;
    ui.selectedOverlay = ["title","picture"].includes(kind) ? index : null;
    if (kind === "crop") ui.selected = index;
    ui.sideTab = ui.prevSideTab = "clip";
    ui.pane = "side";
    studio.viewer.drawTime();
    if (focus) {
      if (kind === "subtitle") studio.viewer.showSetting(index != null ? ".subtitle-editor textarea" : '[data-sec="captions"] > summary');
      else if (kind !== "crop") studio.viewer.showSetting('[data-overlay="' + index + '"]');
    }
    studio.shell.drawTabs();
  }

  function commit(node, item, patch, keyboard = false) {
    if (!patch || ui.busy) return;
    select(item,false);
    mutate(d => applyLayer(server.clip,d,item,patch), { redrawSide:true, redrawScript:item.kind === "crop" });
    const selector = item.kind === "crop" ? '[data-sec="framing"]' :
      item.kind === "subtitle" ? (item.index != null ? '[data-sec="subtitles"]' : '[data-sec="captions"]') : '[data-sec="overlays"]';
    const section = el.side.querySelector(selector);
    if (section) {
      section.open = true;
      const target = section.querySelector('[data-overlay="' + item.index + '"]') || section;
      const pane = section.closest(".pane");
      if (pane) {
        const top = target.getBoundingClientRect().top - pane.getBoundingClientRect().top;
        if (top < 0 || top + target.offsetHeight > pane.clientHeight) pane.scrollTop += top-36;
      }
    }
    if (keyboard && node.isConnected) node.focus({ preventScroll:true });
  }

  function end(cancelled) {
    if (!drag) return;
    const { node, id, base, patch, moved } = drag;
    drag = null;
    if (node.hasPointerCapture(id)) node.releasePointerCapture(id);
    clearLines();
    node.classList.remove("transforming");
    if (moved) {
      if (!cancelled && patch) commit(node,base,patch);
      else geometry(node,base);
      controls.transient(false);
    } else if (!cancelled) select(base,true);
  }

  function begin(e, node) {
    if (ui.busy || drag || !e.isPrimary || e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    controls.pause();
    node.setPointerCapture(e.pointerId);
    const base = shape(root,node,node.layer,e.target.dataset.corner);
    drag = { node,id:e.pointerId,base,x:e.clientX,y:e.clientY };
  }

  function move(e) {
    if (drag?.id !== e.pointerId) return;
    const { node,x,y,base } = drag;
    const { width,height } = base.frame;
    if (!drag.moved) {
      if (Math.hypot(e.clientX-x,e.clientY-y) < 3) return;
      drag.moved = true;
      node.classList.add("transforming");
      controls.transient(true);
    }
    const patch = drag.patch = transformLayer(base,(e.clientX-x)/width,(e.clientY-y)/height,
      e.altKey ? [0,0] : [Math.min(.03,5/width),Math.min(.03,5/height)]);
    geometry(node,base,patch);
    xGuide.hidden = patch.mark[0] == null;
    yGuide.hidden = patch.mark[1] == null;
    if (!xGuide.hidden) xGuide.style.left = pc(patch.mark[0]);
    if (!yGuide.hidden) yGuide.style.top = pc(patch.mark[1]);
  }

  function keydown(e, node) {
    if (ui.busy || drag || e.metaKey || e.ctrlKey) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      select(node.layer,true);
      return;
    }
    const delta = { ArrowLeft:[-1,0], ArrowRight:[1,0], ArrowUp:[0,-1], ArrowDown:[0,1],
      "+":[1,1], "=":[1,1], "-":[-1,-1] }[e.key];
    if (!delta) return;
    e.preventDefault();
    e.stopPropagation();
    controls.pause();
    const [dx,dy] = delta;
    const amount = e.shiftKey ? .05 : .005;
    const base = shape(root,node,node.layer,dx && dy ? "se" : null);
    if (base.kind === "subtitle" && !dy) return;
    commit(node,base,transformLayer(base,amount*dx,amount*dy),true);
  }

  function layer(id, item, label) {
    let node = nodes.get(id);
    if (node && node.dataset.kind !== item.kind) {
      releaseMedia(node);
      node.remove();
      node = null;
    }
    if (!node) {
      node = h("div", { class:"stage-layer", role:"button", tabindex:0, "data-layer":id, "data-kind":item.kind,
        title:tx("stageLayers.dragToMoveDragACorner") },
        h("span", { class:"layer-content" }),
        ["nw","ne","se","sw"].map(corner=>h("i", { "aria-hidden":"true", "data-corner":corner })));
      node.addEventListener("pointerdown", e=>begin(e,node));
      node.addEventListener("pointermove",move);
      node.addEventListener("pointerup", e=>{ if (drag?.id===e.pointerId) end(false); });
      for (const type of ["pointercancel","lostpointercapture"]) node.addEventListener(type,e=>{
        if (drag?.id===e.pointerId) end(true);
      });
      node.addEventListener("keydown",e=>keydown(e,node));
      node.addEventListener("click",e=>{ if (!e.detail) select(node.layer,true); });
      root.append(node);
      nodes.set(id,node);
    }
    node.setAttribute("aria-label",label);
    node.layer = item;
    return node;
  }

  function draw(t, frame, dims, playing, live, crop, margins, enabled) {
    const d = draft(), st = server.clip, tl = ui.timeline;
    const edge = Math.min(...dims);
    const now = t+.0006, here = x => now>=x.start && now<x.end; // the times may be rounded to milliseconds
    const tid = crop ? [] : tl.overlays.filter(here);
    const lined = byWord(d.set); // shows one line at a time
    const sid = crop ? [] : tl.subtitles.filter(here).slice(lined ? -1 : 0);
    if (last?.tl !== tl) cues = lined ? tl.subtitles.map(line=>lineCue(st,line)) : speechCues(st,d,tl);
    const preset = d.set.caption_style?.preset;
    const stacked = preset === "bilingual-stack";
    const cue = !crop && live && (lined || d.set.captions && (stacked || !sid.length)) && cues.findLast(([s,e])=>now>=s && now<e);
    const speech = !lined && cue;
    const word = activeWord(cue,now,preset);
    const key = [tid.map(x=>x.draftOverlayIndex),sid.map(x=>x.index),speech?.[0],word?.i,crop?.index,crop?.key,
      ui.selectedOverlay,ui.selectedSubtitle,edge,live,enabled,playing,margins.join(",")].join("|");
    const unchanged = last?.key === key && last.tl === tl; // undo draws once before the new timeline is derived
    last = { key,tl };
    if (!unchanged) {
      const keep = new Set();
      root.classList.toggle("composed",live);
      root.classList.toggle("layer-editing",!playing && enabled);
      const put = (id, item, label, selected) => {
        keep.add(id);
        const node = layer(id,{ ...item,edge,margins },label);
        node.tabIndex = playing || !enabled ? -1 : 0;
        node.classList.toggle("active",selected && !playing);
        if (drag?.node !== node || !drag.moved) geometry(node,node.layer);
        return node;
      };
      if (crop) put("crop",crop,tx("ui.sourceCrop"),true);
      for (const o of tid) {
        const index = o.draftOverlayIndex;
        if (o.kind === "waveform" || o.panel_box || o.moving || o.filtered) continue;
        const text = o.kind === "text";
        const item = { kind:text ? "title" : "picture",index,row:o,original:o.laid || st.overlays[o.i],size:o.size ?? .06,box:o.box };
        const node = put("overlay-"+index,item,text ? tx("stageLayers.moveTitle") + o.text : tx("stageLayers.move") + o.name,ui.selectedOverlay === index);
        // As in the movie: pictures in their order, then subtitles (1000 in app.css), titles and pictures above the captions.
        // A blended picture takes that place itself. In a layer with a place it would mix with nothing, and its outline would mix too.
        const place = index + (text ? 2000 : o.above_captions ? 3000 : 1), blended = o.blend && o.blend !== "normal";
        node.style.zIndex = blended ? "auto" : place;
        if (!text && live && mediaURL(o)) {
          const url = mediaURL(o);
          if (node.firstElementChild.getAttribute("src") !== url) {
            releaseMedia(node);
            const picture = o.still ? h("img", {alt:"",draggable:false}) :
              h("video", {playsinline:true,muted:true,preload:"auto"});
            picture.className = unlit(o) ? "layer-content alpha" : "layer-content";
            picture.addEventListener("error",()=>controls.failed(picture));
            picture.src = url;
            node.querySelector("span")?.remove();
            node.prepend(picture);
          }
          const backed = o.fit === "pad" || o.fit === "blur"; // like a shot, over black until it is rendered
          const { whole:[left,top,width,height] = [],part } = o.region ? wholePicture(o,dims) : {};
          Object.assign(node.firstElementChild.style, { objectFit:o.fit === "cover" ? "cover" : "contain",
            objectPosition:focusPosition(o,dims), background:backed ? o.background?.startsWith("#") ? shown(o.background) : "#000" : "",
            mixBlendMode:o.blend === "add" ? "plus-lighter" : o.blend || "", zIndex:blended ? place : "",
            transform:blended ? "translateZ(0)" : "", // or Safari mixes it with no video
            ...(o.region ? { position:"absolute",left:pc(left),top:pc(top),width:pc(width),height:pc(height),clipPath:clipTo(part) } :
              { position:blended ? "relative" : "",left:"",top:"",width:"",height:"",clipPath:"" }) });
        } else if (!text && !live && node.querySelector("img,video")) {
          releaseMedia(node);
          node.prepend(h("span",{class:"layer-content"}));
          node.querySelectorAll(".draft-cover").forEach(x=>{ x.hidden = true; });
        }
        node.firstElementChild.style.opacity = o.opacity ?? 1;
      }
      const usual = captionStyle(st,d,frame,tl.caption_look), places = clearPlaces(st,d,frame);
      const clear = (start,end) => ({...usual,bottom:clearPlace(places,start,end) ?? usual.bottom});
      for (const line of sid) {
        const {index,text} = line, saved = st.subtitles?.[line.i];
        const translation = stacked && d.set.captions, style = saved ? clear(saved.start,saved.end) : usual;
        const written = translation ? {...style,size:style.size*.78} : style, rows = x => drawn(style.breaks[x] ?? x);
        const fill = content => {
          const [top,...rest] = stacked && !translation ? text.split("\n") : [];
          if (!rest.length) return drawWords(content,rows(text),cue?.[3],word,d.set.caption_style);
          const under = h("span",{class:"under"},rows(rest.join("\n")));
          if (TIGHT.test(top)) under.style.fontFamily = "PingFang SC";
          content.replaceChildren(rows(top),under);
        };
        put("subtitle-"+index,{ kind:"subtitle",index,style:written,size:d.set.caption_style?.size || 1,fill },
          tx("stageLayers.moveSubtitles"),ui.selectedSubtitle === index);
      }
      if (speech) {
        const lift = stacked && tl.subtitles.length ? Math.max(1,...sid.map(x=>x.text.split("\n").length)) : 0;
        const style = tl.cues === st.cues ? clear(speech[0],speech[1]) : usual; // the saved lines, while they hold
        const spoken = lift ? {...style,bottom:style.bottom - (lift*.93+.2)*style.size*Math.min(...frame)/frame[1]} : style;
        put("cue",{kind:"subtitle",index:null,style:spoken,size:d.set.caption_style?.size || 1,
          fill:content=>drawWords(content,speech[2],speech[3],word,d.set.caption_style)},tx("stageLayers.moveCaptions"),false);
      }
      for (const [id,node] of nodes) if (!keep.has(id)) {
        if (drag?.node === node) end(true);
        releaseMedia(node);
        node.remove();
        nodes.delete(id);
      }
    }
    if (!live) return;
    for (const id of ["cue",...sid.map(x=>"subtitle-"+x.index)]) {
      const content = nodes.get(id)?.firstElementChild;
      if (content) content.style.scale = word && preset === "word-pop" ? String(word.scale) : "";
    }
    for (const o of tid) {
      const node = nodes.get("overlay-"+o.draftOverlayIndex);
      if (!node) continue;
      if (o.kind === "media") {
        const at = syncPicture(node,o,t,playing,st.fps), content = node.firstElementChild;
        drawCovers(node.covers ??= [],hides(st,d,d.overlays[o.draftOverlayIndex]).areas,at,content,
          (area,picture)=>partInLayer(area,o,picture,[root.clientWidth,root.clientHeight]),x=>content.after(x));
        for (const x of node.covers) x.style.zIndex = content.style.zIndex || "auto"; // below the corners, above a blended picture
      }
      if (o.fade) {
        const [a,b] = Array.isArray(o.fade) ? o.fade : [o.fade,o.fade];
        node.firstElementChild.style.opacity = (o.opacity ?? 1)*Math.min(1,a ? (t-o.start)/a : 1,b ? (o.end-t)/b : 1);
      }
    }
  }
  function clear() {
    end(true);
    last = null;
    for (const node of nodes.values()) { releaseMedia(node); node.remove(); }
    nodes.clear();
  }
  return { draw, clear, cancel() { if (!drag) return false; end(true); return true; } };
}
