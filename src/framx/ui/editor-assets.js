// The bin contains this edit's sources and this session's imports. Only placed layers enter history.
import { tx } from "./i18n.js";
import { api, clock, facts, h, icon, secs, toast } from "./api.js";
import { hiddenIn, putLayer } from "./draft.js";
import { clamp, PLACES, round3 } from "./editor-utils.js";
import { mediaURL } from "./stage-media.js";

const dragType = "application/x-framx-asset";
const actions = [
  ["clip", tx("assets.insert"), tx("assets.insertAfterTheCurrentShot")],
  ["overlay", tx("ui.overlay"), tx("assets.layerAtThePlayheadKeepingThe")],
  ["music", tx("ui.audio"), tx("assets.addSoundAtThePlayhead")],
];
const supports = (item, mode) => mode==="music" ? item.audio : item.video || item.still;
const names = {clip:tx("assets.insert"),overlay:tx("ui.overlay"),music:tx("ui.audio")};
const defaultAction = f => !f.video && !f.still ? "music" : f.still ? "overlay" : "clip";

function sourceItem(row) {
  const path = row.source || row.path;
  if (!path || !row.media_id || row.sequence) return null;
  const still = row.kind==="image" || !!row.still;
  return {path,name:row.name || path.split("/").pop(),media_id:row.media_id,
    still,video:!!row.kind && !still,audio:!row.kind || row.has_audio, picture:row.picture,
    duration:row.source_duration, source_fps:row.source_fps, alpha:row.alpha};
}
function videoRow(f) {
  const base = { i:null, source:f.path, media_id:f.media_id, label:f.name, picture:f.picture, alpha:f.alpha,
    words:[], first:null, last:null, transition:null, removed:false };
  return f.still ? {...base,kind:"image",d:3,newD:3} :
    {...base,kind:"clip",in:0,out:round3(Math.min(f.duration || 5,5)),source_duration:f.duration,source_fps:f.source_fps,speed:1};
}

export function createAssets(context,studio) {
  const { draft,el,mutate,seek,server,shell,ui } = context;
  const bin = new Map();
  const events = new AbortController();
  const {signal} = events;
  let project, busy=false, query="", playing, selected, target;
  const marker = h("output",{class:"asset-marker facts",hidden:true});
  shell.append(marker);
  const reveal = h("button",{class:"quiet small asset-reveal",type:"button",title:tx("assets.showAssets"),
    "aria-label":tx("assets.showAssets"),onclick:()=>fold(false)},icon("film"),tx("ui.assets"));
  el.timeline.querySelector(".tl-views").prepend(reveal);

  function collect() {
    const st = server.clip;
    if (project !== st.id) { bin.clear(); project=st.id; query=""; }
    for (const row of [...st.clips,...st.overlays,...st.audio]) {
      const file = sourceItem(row);
      if (!file) continue;
      const prev = bin.get(file.path);
      if (prev && prev.media_id===file.media_id) {
        prev.audio ||= file.audio;
        prev.video ||= file.video;
        prev.duration ??= file.duration;
        prev.picture ??= file.picture;
      } else bin.set(file.path,file);
    }
  }

  function remember(items) {
    collect();
    for (const item of items) if (item.path) bin.set(item.path,item);
    query = "";
    refresh();
  }
  function stop() { playing?.pause(); playing=null; }
  function refresh() {
    if (!shell.isConnected) return;
    const panel=el.script.querySelector(".asset-bin");
    if (panel) fill(panel);
  }
  function fold(value) {
    ui.binFolded = value;
    stop();
    studio.shell.drawTabs();
    const focus = value ? reveal : el.script.querySelector(".asset-pick");
    focus?.focus({preventScroll:true});
  }
  function place(files, action, pos) {
    if (!files.length || !shell.isConnected || !server.clip || ui.busy) return;
    collect();
    for (const file of files) bin.set(file.path,file);
    const items = files.filter(f=>supports(f,action || defaultAction(f)));
    if (!items.length) { toast(tx("assets.chooseAFileWithTheRight"),true); return; }
    stop();
    studio.stage.pause();
    studio.script.stopListening();
    const {total,segs} = ui.timeline;
    const at = clamp(pos ?? studio.stage.time(),0,Math.max(0,total-.1));
    const point = segs.findLast(s=>s.t<=at);
    const before = pos!=null && point && pos<point.t+point.d/2;
    let index = point?.draftIndex>=0 ? point.draftIndex+(before ? 0:1) : draft().clips.length;
    let chosen, first;
    const speech = server.clip.talk_on_screen || draft().clips.some(x=>!x.removed && x.words?.length && !x.mute);
    const placements = [];
    mutate(n=>{
      let cursor = round3(at);
      for (const f of items) {
        const kind = action || defaultAction(f);
        if (kind==="clip") {
          chosen = {kind,index};
          first ??= chosen;
          n.clips.splice(index++,0,{...videoRow(f),...hiddenIn(n,f.path)});
        } else {
          const start = cursor;
          const span = Math.min(total-start,f.duration && !f.still ? f.duration : total,kind==="overlay"?3:total);
          if (span<.04) break;
          const end = round3(start+span);
          const base = {i:null,media_id:f.media_id,name:f.name,start,end,source_duration:f.duration,removed:false};
          if (kind==="overlay") {
            chosen = {kind,index:n.overlays.length};
            n.overlays.push({...base,kind:"media",still:!!f.still,alpha:f.alpha,path:f.path,...hiddenIn(n,f.path),
              box:f.still ? [...PLACES[0][2]] : [0,0,1,1],fit:f.still ? "contain":"cover"});
            putLayer(server.clip,n,chosen.index,{},n.overlays[chosen.index]);
          } else {
            chosen = {kind,index:n.audio.length};
            n.audio.push({...base,source:f.path,role:"music",in:0,gain:n.audio.length ? -6 : 0,
              under:speech ? 18 : null,duck:0,fade_out:round3(Math.min(span/3,1.5))});
          }
          first ??= chosen;
          cursor = end;
        }
        placements.push(f);
      }
    },{redrawScript:true,redrawSide:true});
    if (!chosen) { toast(tx("assets.moveThePlayheadEarlierToLeave"),true); return; }
    ui.selectedAudio = chosen.kind==="music" ? chosen.index : null;
    ui.selectedOverlay = chosen.kind==="overlay" ? chosen.index : null;
    ui.selectedSubtitle = null;
    if (chosen.kind==="clip") ui.selected = chosen.index;
    if (studio.stage.live) {
      const start = first.kind==="clip" ? ui.timeline.segs.find(s=>s.draftIndex===first.index)?.t : at;
      seek(start ?? at);
    }
    studio.viewer.drawTime();
    if (ui.sideTab==="clip") studio.assistant.drawSide();
    if (placements.length < files.length) toast(tx("assets.only")+placements.length+tx("ui.of")+files.length+tx("assets.filesFitTheOthersAreIn"));
    else toast(placements.length===1 ? tx("assets.added")+placements[0].name+"." : tx("assets.added")+placements.length+tx("assets.files"));
  }

  async function load(read, destination) {
    if (busy || ui.busy || !server.clip) return;
    const id = server.clip.id, version = server.clip.version;
    busy=true;
    refresh();
    try {
      const files=await read();
      if (!shell.isConnected || server.clip?.id!==id || !files.length) return;
      const usable=files.filter(f=>f.media_id && (f.video || f.still || f.audio));
      if (destination && !ui.busy && server.clip.version===version) {
        const mode=destination.mode;
        const compatible=usable.every(f=>supports(f,mode));
        place(usable,compatible ? mode : null,destination.at);
      } else {
        remember(usable);
        if (!destination && !el.script.querySelector(".asset-bin")) {
          ui.scriptTab="assets";
          ui.pane="script";
          studio.script.drawScript();
          studio.shell.drawTabs();
        }
      }
      if (usable.length!==files.length) toast(tx("assets.someFilesCouldNotBeOpened"),true);
    } catch(e) { if (!signal.aborted) toast(e.message,true); }
    finally { busy=false; refresh(); }
  }
  async function copy(files) {
    const result=[];
    const projectId=server.clip.id;
    for (const file of files) {
      if (signal.aborted || server.clip?.id!==projectId) return [];
      const r=await fetch("/api/import?name="+encodeURIComponent(file.name),{
        method:"POST", signal, headers:{"X-Framx-Import":"local"},body:file,
      }).catch(e=>{ throw e instanceof TypeError ? new Error(tx("assets.couldNotCopy")+file.name) : e; }); // framx or the file is gone
      const f=await r.json().catch(()=>({}));
      if (!r.ok || !f.media_id) throw new Error(f.error || tx("assets.couldNotCopy")+file.name);
      result.push(f);
      if (shell.isConnected && server.clip?.id===projectId) bin.set(f.path,f);
    }
    return result;
  }

  function tile(f) {
    const poster = mediaURL(f)+(f.still?"":"/thumb");
    const img = h("img",{loading:"lazy",draggable:false,src:poster,alt:"",onerror:e=>e.target.hidden=true});
    const preview = h("button",{class:"asset-poster",title:tx("ui.previewPrefix")+f.name,"aria-label":tx("ui.previewPrefix")+f.name,
      onclick:()=>{
        studio.stage.pause();
        studio.script.stopListening();
        stop();
        if (selected?.isConnected) selected.remove();
        const node = f.still ? h("img",{alt:f.name}) :
          h(f.video ? "video":"audio",{controls:true,preload:"metadata",playsinline:true});
        node.onerror=()=>{if(node.isConnected) toast(tx("assets.thisFileNeedsARenderedPreview"),true);};
        node.src=mediaURL(f);
        selected=h("div",{class:"asset-player"},node,h("button",{class:"quiet icon",
          "aria-label":tx("assets.closeAssetPreview"),onclick:()=>{stop();selected.remove();preview.focus();}},icon("x")));
        preview.closest(".asset-item").append(selected);
        if (!f.still) { playing=node; node.play().catch(()=>{}); }
      }}, f.video || f.still ? img : icon("music"),!f.still ? h("span",{},icon("play")) : null);
    const info=[f.still?tx("assets.image"):f.video?tx("ui.video"):tx("ui.audio"), f.duration && !f.still && secs(f.duration)];
    const item=h("li",{class:"asset-item",draggable:"true","data-media":f.media_id, role:"listitem",
      ondragstart:e=>{e.dataTransfer.effectAllowed="copy";e.dataTransfer.setData(dragType,f.media_id);},
      ondragend:resetDrop},
      h("div",{class:"asset-meta"},preview,h("div",{},h("b",{title:f.path},f.name),h("span",{class:"hint num facts"},facts(info)))),
      h("div",{class:"asset-actions"},actions.filter(([k])=>supports(f,k)).map(([k,label,title])=>
        h("button",{type:"button",class:"small",title,"aria-label":label+" "+f.name,onclick:()=>place([f],k)},
          icon(k==="music"?"music":k==="overlay"?"layers":"plus"),label))));
    return item;
  }
  function fill(panel) {
    stop();
    collect();
    panel.classList.add("asset-bin");
    const list = h("ul",{class:"asset-list","aria-label":tx("assets.projectAssets")});
    const none = h("p",{class:"hint"},tx("assets.noFilesMatchThisSearch"));
    const drawList = () => {
      stop();
      const files=[...bin.values()].filter(f=>f.name.toLowerCase().includes(query.toLowerCase()));
      list.replaceChildren(...files.map(tile));
      none.hidden=!!files.length || !query;
    };
    const search = h("input",{type:"search","aria-label":tx("assets.searchAssets"),placeholder:tx("assets.searchAssets"),value:query,
      oninput:e=>{query=e.target.value;drawList();}});
    const pick = h("button",{type:"button",class:"asset-pick",disabled:busy,"aria-label":tx("assets.importMedia"),
      onclick:()=>load(async()=> (await api("pick",{kind:"assets"},signal)).files)},icon("plus"),busy?tx("assets.importing"):tx("assets.importMedia"));
    panel.replaceChildren(h("div",{class:"asset-drop"},pick,
      h("span",{class:"hint"},tx("assets.dropFilesToCopyThemInto"))),
      ...(bin.size>5 || query ? [search] : []),list, none,
      h("button",{class:"small quiet",onclick:()=>{stop();studio.clips.openTitle();}},icon("plus"),tx("assets.newMotionTitle")),
      h("p",{class:"hint"},tx("assets.dragOntoV1ToInsertOr")));
    drawList();
  }
  function drawBin() {
    const head=h("div",{class:"bin-head"},h("h3",{},tx("ui.assets")),
      h("button",{type:"button",class:"quiet icon","aria-label":tx("assets.hideAssets"),title:tx("assets.hideAssets"),onclick:()=>fold(true)},icon("left")));
    const panel=h("div",{class:"pane"});
    el.script.setAttribute("aria-label",tx("ui.assets"));
    studio.shell.keepPlace("script",()=>{el.script.replaceChildren(head,panel);fill(panel);});
  }

  function destination(e) {
    const lane=e.target.closest(".lane");
    const basis=lane || el.timeline.querySelector(".lane");
    if (el.stage.contains(e.target)) return {mode:"overlay",at:studio.stage.time()};
    if (!el.timeline.contains(e.target) || !basis) return null;
    const laneId=lane?.dataset.lane || "V1";
    const mode=/^[AM]/.test(laneId) ? "music" : laneId==="V1" ? "clip" : "overlay";
    const r=basis.getBoundingClientRect();
    return {mode,at:round3(clamp((e.clientX-r.left)/r.width*ui.span,0,ui.timeline.total))};
  }
  function resetDrop() {
    target?.classList.remove("asset-over");
    target=null;
    marker.hidden=true;
  }
  function canDrop(e) {
    return e.dataTransfer?.types.some(t=>t===dragType || t==="Files");
  }
  shell.addEventListener("dragover",e=>{
    if (!canDrop(e)) return;
    e.preventDefault();
    if (busy || ui.busy || !server.clip || ui.noteDialog?.open) {e.dataTransfer.dropEffect="none";return;}
    e.dataTransfer.dropEffect="copy";
    const dest=destination(e);
    resetDrop();
    target=e.target.closest(".asset-bin,.stage,.lane,.timeline");
    target?.classList.add("asset-over");
    if (!dest) return;
    marker.hidden=false;
    marker.replaceChildren(...facts([names[dest.mode],clock(dest.at)]));
    marker.style.left=clamp(e.clientX+10,4,innerWidth-marker.offsetWidth-6)+"px";
    marker.style.top=Math.max(4,e.clientY-44)+"px";
  });
  shell.addEventListener("dragleave",e=>{ if (!shell.contains(e.relatedTarget)) resetDrop(); });
  shell.addEventListener("drop",e=>{
    if (!canDrop(e)) return;
    e.preventDefault();
    resetDrop();
    if (busy || ui.busy || !server.clip || ui.noteDialog?.open) return;
    const dest=destination(e);
    if (e.dataTransfer.files.length) {
      const files=[...e.dataTransfer.files];
      load(()=>copy(files),dest);
      return;
    }
    const id=e.dataTransfer.getData(dragType);
    const file=[...bin.values()].find(f=>f.media_id===id);
    if (file && dest) place([file],supports(file,dest.mode)?dest.mode:defaultAction(file),dest.at);
  });
  return { drawBin, fill, place, remember, stop, dispose() { events.abort();stop();bin.clear(); } };
}
