// Keep each destination independent and preview the same layout the encoder receives.
import { tx } from "./i18n.js";
import { h, clock, icon, request } from "./api.js";
import { TEXT_POSITIONS, cameraWindow, nameOf } from "./draft.js";

const fitLabel = { auto: tx("framing.fitAutomatically"), pad: tx("ui.fitWithPadding"), blur: tx("framing.fitOverBlur"), crop: tx("framing.autoCrop") };
const field = (name, child) => h("label", {class:"field"}, h("span", {class:"field-label"}, name), child);
const option = (key, label, selected) => h("option", {value:key, selected:key === selected}, label);
const middle = c => c.t + c.d / 2;

export function checkFraming({clip, ratios, fit, layouts, isCurrent, onApply}) {
  const draft = structuredClone(layouts);
  let ratio = ratios[0], index = 0, fraction = .5, epoch = 0, timer, controller, url;
  let refreshCrop, refreshSource, refreshBoxes = [];
  const placed = {};  // the areas and places each shape gives the shots and overlays, from its last preview
  const invalid = new Set();
  const shot = () => clip.clips[index];
  const at = () => Math.min(shot().t + shot().d * fraction, (clip.frames - .01) / clip.fps);
  const settings = h("div", {class:"framing-settings"});
  const picture = h("img", {alt:tx("framing.draftOfTheSelectedVersion"), hidden:true});
  const status = h("p", {class:"hint", role:"status"});
  const save = h("button", {class:"primary", disabled:true, onclick() {
    if (!isCurrent()) return close();
    onApply(draft);
    close();
  }}, tx("framing.useFraming"));
  const shapes = h("div", {class:"seg", role:"group", "aria-label":tx("framing.previewShape")},
    ratios.map(r => h("button", {onclick() {
      if (ratio === r) return;
      ratio = r;
      update();
    }}, r)));
  const time = h("span", {class:"num"});
  const scroll = h("input", {type:"range", min:0, max:999, value:500, "aria-label":tx("framing.timeWithinShot"),
    oninput() {
      const before = overlays().map(o => o.i).join();
      fraction = +scroll.value / 1000;
      if (before !== overlays().map(o => o.i).join()) controls();
      schedule(160);
    }});
  const cards = h("div", {class:"framing-shots", role:"group", "aria-label":tx("framing.selectAShot")},
    clip.clips.map((c, i) => h("button", {title:c.story || nameOf(c), "aria-label":tx("framing.shot") + (i+1),
      onclick() {
        index = i;
        fraction = .5;
        scroll.value = 500;
        update();
      }},
    h("img", { src:`/api/clips/${clip.id}/thumb?t=${middle(c).toFixed(3)}&v=${clip.version}`, loading:"lazy", alt:"" }),
    h("span", {}, i+1))));
  const dlg = h("dialog", {class:"framing-dialog", "aria-labelledby":"framing-title",
    onkeydown:e => e.stopPropagation(), onclose() {
      ++epoch;
      controller?.abort();
      clearTimeout(timer);
      if (url) URL.revokeObjectURL(url);
      removeEventListener("hashchange", close);
      dlg.remove();
    }},
    h("div", {class:"framing-head"}, h("h2", {id:"framing-title"}, tx("ui.checkFraming")), shapes),
    h("div", {class:"framing-work"},
      h("div", {class:"framing-monitor"},
        h("div", {class:"framing-picture"}, picture),
        h("div", {class:"field-row"}, time, scroll), cards),
      settings),
    h("div", {class:"framing-actions"}, status, h("button", {class:"quiet", onclick:close}, tx("ui.cancel")), save));
  function close() { dlg.close(); }
  function overlays() { return clip.overlays.filter(o => o.start <= at() && at() < o.end); }
  function get(kind, i) { return draft[ratio]?.[kind]?.[i] || {}; }
  function area() { return get("video", index).region || placed[ratio]?.video[index]?.region || shot().region || [0,0,1,1]; }
  function store(kind, i, changes) {
    const row = {...get(kind, i), ...changes};
    for (const key of Object.keys(row)) if (row[key] == null) delete row[key];
    const layout = draft[ratio] ||= {};
    const group = layout[kind] ||= {};
    if (Object.keys(row).length) group[i] = row;
    else delete group[i];
    if (!Object.keys(group).length) delete layout[kind];
    if (!Object.keys(layout).length) delete draft[ratio];
    if (get("video", index).focus) refreshCrop?.();
    schedule(200);
  }

  function box(label, current, change) {
    const fields = [tx("framing.left"), tx("ui.top"), tx("ui.width"), tx("ui.height")].map((caption, i) =>
      h("input", {type:"number", "aria-label":label + " " + caption.toLowerCase() + tx("ui.percent"),
        min:i<2 ? 0 : 1, max:100, step:"any", required:true,
        oninput() { change(fields.map(el => el.valueAsNumber / 100)); }}));
    const fill = () => fields.forEach((el, i) => { if (el !== document.activeElement) el.value = +(current()[i]*100).toFixed(2); });
    fill();
    refreshBoxes.push(fill);
    return h("details", {}, h("summary", {}, label + " (%)"),
      h("div", {class:"framing-box"}, fields.map((el,i) => field([tx("framing.left"),tx("ui.top"),tx("ui.width"),tx("ui.height")][i],el))));
  }
  function focusSlider(axis, i) {
    const v = get("video", index).focus[i];
    const value = h("span", {class:"num"}, Math.round(v*100) + "%");
    const el = h("input", {type:"range", min:0, max:100, value:Math.round(v*100), "aria-label":axis,
      oninput() {
        const point = [...get("video", index).focus];
        point[i] = el.valueAsNumber / 100;
        value.textContent = el.value + "%";
        store("video", index, {focus:point});
      }});
    return h("div", {class:"framing-focus"}, axis, el, value);
  }
  function cropPicker(c) {
    const sliders = [focusSlider(tx("framing.horizontal"),0),focusSlider(tx("framing.vertical"),1)];
    if (!c.picture || c.filtered || c.zoom) return sliders;
    const [w, hgt] = c.picture;
    const grip = h("div", {class:"crop-area"});
    const source = h("img", {alt:tx("framing.sourcePicture"), draggable:"false"});
    const wrap = h("div", {class:"camera-frame crop-source", style:{aspectRatio:w+"/"+hgt,width:"min(100%, "+ Math.round(190*w/hgt)+"px)"}}, source, grip);
    function refresh() {
      const [x,y,width,height] = area();
      const [l,t,r,b] = cameraWindow([w*width,hgt*height],ratio.split(":").map(Number),get("video",index).focus);
      Object.assign(grip.style,{left:(x+width*l)*100+"%",top:(y+height*t)*100+"%",
        width:width*(r-l)*100+"%",height:height*(b-t)*100+"%"});
      sliders[0].hidden = r-l > .999;
      sliders[1].hidden = b-t > .999;
      wrap.classList.toggle("crop-locked",sliders.every(n=>n.hidden));
    }
    function place(e) {
      if (!wrap.hasPointerCapture(e.pointerId)) return;
      const rect = wrap.getBoundingClientRect();
      const [x,y,width,height] = area();
      const pct = n => Math.round(100*Math.max(0,Math.min(1,n)));
      const values = [pct(((e.clientX-rect.left)/rect.width-x)/width),pct(((e.clientY-rect.top)/rect.height-y)/height)];
      const focus = [...get("video",index).focus];
      sliders.forEach((el,i)=>{
        if (el.hidden) return;
        el.querySelector("input").value = values[i];
        el.querySelector(".num").textContent = values[i]+"%";
        focus[i] = values[i]/100;
      });
      store("video",index,{focus:[...focus]});
    }
    wrap.onpointerdown = e => {
      if (e.button !== 0 || !e.isPrimary || wrap.classList.contains("crop-locked")) return;
      wrap.setPointerCapture(e.pointerId);
      place(e);
    };
    wrap.onpointermove = place;
    source.onerror = () => { wrap.hidden = true; };
    refreshCrop = refresh;
    refreshSource = () => {
      const time = c.kind === "freeze" ? c.at : c.kind === "image" ? 0 :
        c.in + (c.out-c.in) * (c.reverse ? 1-fraction : fraction);
      const path = `/api/clips/${clip.id}/frame?i=${c.i}&t=${time.toFixed(3)}&v=${clip.version}`;
      if (source.getAttribute("src") !== path) source.src = path;
    };
    refresh();
    refreshSource();
    return [wrap,...sliders];
  }
  function controls() {
    refreshCrop = refreshSource = null;
    refreshBoxes = [];
    const c = shot(), own = get("video", index);
    const mode = own.focus ? "focus" : own.fit || "";
    const parts = [h("h3", {}, tx("framing.shot") + (index+1) + tx("ui.of") + clip.clips.length),
      h("p", {class:"hint framing-name"}, c.story || nameOf(c))];
    if (c.camera || c.split || !["clip","image","freeze","sequence"].includes(c.kind)) {
      parts.push(h("p", {class:"hint"}, c.camera || c.split
        ? tx("framing.thisShotKeepsItsOwnFraming") : tx("framing.theTitleOrBackgroundAdaptsTo")));
    } else {
      const select = h("select", {"aria-label":tx("framing.shotFraming"), onchange() {
        const key = select.value;
        store("video", index, {fit:key && key !== "focus" ? key : null,
          focus:key === "focus" ? [.5,.5] : null, background:key === "pad" ? own.background : null});
        controls();
        settings.querySelector("select").focus({preventScroll:true});
      }}, option("", tx("framing.default") + fitLabel[fit] + ")", mode),
      Object.entries(fitLabel).map(([k,l])=>option(k,l,mode)), option("focus",tx("framing.chooseCropCentre"),mode));
      parts.push(field(tx("framing.shotFraming"),select));
      if (own.focus) parts.push(...cropPicker(c));
      if (own.fit === "pad") parts.push(h("label", {class:"field-row"}, tx("ui.background"),
        h("input", {type:"color", value:own.background || "#000000",
          oninput:e=>store("video",index,{background:e.target.value})})));
      parts.push(box(tx("framing.sourceArea"), area, region=>store("video",index,{region})));
    }
    for (const o of overlays()) {
      const overlay = get("overlays", o.i);
      const set = change => store("overlays",o.i,change);
      parts.push(h("h3", {class:"framing-name"}, o.name || o.text));
      if (o.kind === "text") {
        parts.push(field(tx("framing.textPosition"),h("select", {onchange:e=>set({position:e.target.value || null})},
          [["", tx("ui.original")], ...TEXT_POSITIONS].map(([key,label])=>option(key,label,overlay.position||"")))));
      } else if (Array.isArray(o.box) && !o.moving) {
        const shown = () => ({box:o.box, region:o.region, ...placed[ratio]?.overlays[o.i], ...get("overlays", o.i)});
        parts.push(box(tx("framing.overlayPosition"), () => shown().box, box=>set({...shown(),box})));
        if (o.kind === "media") parts.push(box(tx("framing.overlayArea"), () => shown().region || [0,0,1,1],
          region=>set({...shown(),region})));
      } else parts.push(h("p", {class:"hint"}, tx("framing.theMovingOverlayKeepsItsPath")));
    }
    parts.push(h("button", {class:"quiet small framing-reset", onclick() {
      delete draft[ratio];
      invalid.delete(ratio);
      update();
    }}, icon("undo"), tx("framing.reset") + ratio));
    settings.replaceChildren(...parts);
  }
  function update() {
    [...shapes.children].forEach((btn,i)=>btn.setAttribute("aria-pressed",String(ratios[i] === ratio)));
    [...cards.children].forEach((btn,i)=>btn.setAttribute("aria-pressed",String(i === index)));
    controls();
    schedule(0);
  }
  function schedule(delay) {
    const token = ++epoch;
    clearTimeout(timer);
    controller?.abort();
    save.disabled = true;
    picture.style.opacity = ".45";
    status.textContent = tx("framing.renderingFrame");
    time.textContent = clock(at());
    scroll.setAttribute("aria-valuetext",clock(at()));
    timer = setTimeout(async () => {
      try {
        refreshSource?.();
        controller = new AbortController();
        const res = await request(`/api/clips/${clip.id}/framing`, {
          method:"POST", headers:{"Content-Type":"application/json"}, signal:controller.signal,
          body:JSON.stringify({version:clip.version,size:ratio,layout:draft[ratio],fit,at:at()}),
        });
        if (!res.ok) throw Error((await res.json()).error);
        const blob = await res.blob();
        if (token !== epoch) return;
        placed[ratio] = JSON.parse(res.headers.get("X-Framx-Layout"));
        refreshBoxes.forEach(fill => fill());
        refreshCrop?.();
        if (url) URL.revokeObjectURL(url);
        picture.src = url = URL.createObjectURL(blob);
        await picture.decode();
        if (token !== epoch) return;
        picture.style.opacity = "1";
        picture.hidden = false;
        invalid.delete(ratio);
        save.disabled = invalid.size > 0;
        status.textContent = invalid.size ? tx("framing.checkTheFramingFor") + [...invalid].join(", ") : tx("framing.onlyThisVersionChanges");
      } catch (err) {
        if (token === epoch) {
          picture.hidden = true;
          invalid.add(ratio);
          status.textContent = err.message;
        }
      }
    }, delay);
  }

  addEventListener("hashchange", close, {once:true});
  document.body.append(dlg);
  dlg.showModal();
  update();
  return dlg;
}
