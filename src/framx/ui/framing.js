// Keep each destination independent and preview the same layout the encoder receives.
import { h, clock, icon } from "./api.js";
import { TEXT_POSITIONS, cameraWindow } from "./draft.js";

const fitLabel = { auto: "Fit automatically", pad: "Fit with padding", blur: "Fit over blur", crop: "Auto crop" };
const field = (name, child) => h("label", {class:"field"}, h("span", {class:"field-label"}, name), child);
const option = (key, label, selected) => h("option", {value:key, selected:key === selected}, label);
const middle = c => c.t + c.d / 2;

export function checkFraming({clip, ratios, fit, layouts, isCurrent, onApply}) {
  const draft = structuredClone(layouts);
  let ratio = ratios[0], index = 0, fraction = .5, epoch = 0, timer, controller, url;
  let refreshCrop, refreshSource;
  const invalid = new Set();
  const shot = () => clip.clips[index];
  const at = () => Math.min(shot().t + shot().d * fraction, (clip.frames - .01) / clip.fps);
  const settings = h("div", {class:"framing-settings"});
  const picture = h("img", {alt:"Draft of the selected version", hidden:true});
  const status = h("p", {class:"hint", role:"status"});
  const save = h("button", {class:"primary", disabled:true, onclick() {
    if (!isCurrent()) return close();
    onApply(draft);
    close();
  }}, "Use framing");
  const shapes = h("div", {class:"seg", role:"group", "aria-label":"Preview shape"},
    ratios.map(r => h("button", {onclick() {
      if (ratio === r) return;
      ratio = r;
      update();
    }}, r)));
  const time = h("span", {class:"num"});
  const scroll = h("input", {type:"range", min:0, max:999, value:500, "aria-label":"Time within shot",
    oninput() {
      const before = overlays().map(o => o.i).join();
      fraction = +scroll.value / 1000;
      if (before !== overlays().map(o => o.i).join()) controls();
      schedule(160);
    }});
  const cards = h("div", {class:"framing-shots", role:"group", "aria-label":"Select a shot"},
    clip.clips.map((c, i) => h("button", {title:c.story || c.label, "aria-label":"Shot " + (i+1),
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
    h("div", {class:"framing-head"}, h("h2", {id:"framing-title"}, "Check framing"), shapes),
    h("div", {class:"framing-work"},
      h("div", {class:"framing-monitor"},
        h("div", {class:"framing-picture"}, picture),
        h("div", {class:"field-row"}, time, scroll), cards),
      settings),
    h("div", {class:"framing-actions"}, status, h("button", {class:"quiet", onclick:close}, "Cancel"), save));
  function close() { dlg.close(); }
  function overlays() { return clip.overlays.filter(o => o.start <= at() && at() < o.end); }
  function get(kind, i) { return draft[ratio]?.[kind]?.[i] || {}; }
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

  function box(label, initial, change) {
    const fields = ["Left", "Top", "Width", "Height"].map((caption, i) =>
      h("input", {type:"number", "aria-label":label + " " + caption.toLowerCase() + " percent",
        value:+(initial[i]*100).toFixed(2), min:i<2 ? 0 : 1, max:100, step:"any", required:true,
        oninput() { change(fields.map(el => el.valueAsNumber / 100)); }}));
    return h("details", {}, h("summary", {}, label + " (%)"),
      h("div", {class:"framing-box"}, fields.map((el,i) => field(["Left","Top","Width","Height"][i],el))));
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
    const sliders = [focusSlider("Horizontal",0),focusSlider("Vertical",1)];
    if (!c.picture || c.filtered || c.zoom) return sliders;
    const [w, hgt] = c.picture;
    const grip = h("div", {class:"crop-area"});
    const source = h("img", {alt:"Source picture", draggable:"false"});
    const wrap = h("div", {class:"camera-frame crop-source", style:{aspectRatio:w+"/"+hgt,width:"min(100%, "+ Math.round(190*w/hgt)+"px)"}}, source, grip);
    const region = () => get("video",index).region || c.region || [0,0,1,1];
    function refresh() {
      const [x,y,width,height] = region();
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
      const [x,y,width,height] = region();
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
    const c = shot(), own = get("video", index);
    const mode = own.focus ? "focus" : own.fit || "";
    const parts = [h("h3", {}, "Shot " + (index+1) + " of " + clip.clips.length),
      h("p", {class:"hint framing-name"}, c.story || c.label)];
    if (c.camera || c.split || !["clip","image","freeze","sequence"].includes(c.kind)) {
      parts.push(h("p", {class:"hint"}, c.camera || c.split
        ? "This shot keeps its own framing." : "The title or background adapts to this shape."));
    } else {
      const select = h("select", {"aria-label":"Shot framing", onchange() {
        const key = select.value;
        store("video", index, {fit:key && key !== "focus" ? key : null,
          focus:key === "focus" ? [.5,.5] : null, background:key === "pad" ? own.background : null});
        controls();
        settings.querySelector("select").focus({preventScroll:true});
      }}, option("", "Default (" + fitLabel[fit] + ")", mode),
      Object.entries(fitLabel).map(([k,l])=>option(k,l,mode)), option("focus","Choose crop centre",mode));
      parts.push(field("Shot framing",select));
      if (own.focus) parts.push(...cropPicker(c));
      if (own.fit === "pad") parts.push(h("label", {class:"field-row"}, "Background",
        h("input", {type:"color", value:own.background || "#000000",
          oninput:e=>store("video",index,{background:e.target.value})})));
      parts.push(box("Source area", own.region || c.region || [0,0,1,1], region=>store("video",index,{region})));
    }
    for (const o of overlays()) {
      const overlay = get("overlays", o.i);
      const set = change => store("overlays",o.i,change);
      parts.push(h("h3", {class:"framing-name"}, o.name || o.text));
      if (o.kind === "text") {
        parts.push(field("Text position",h("select", {onchange:e=>set({position:e.target.value || null})},
          [["", "Original"], ...TEXT_POSITIONS].map(([key,label])=>option(key,label,overlay.position||"")))));
      } else if (Array.isArray(o.box) && !o.moving) {
        parts.push(box("Overlay position", overlay.box || o.box, box=>set({box})));
        if (o.kind === "media") parts.push(box("Overlay area", overlay.region || o.region || [0,0,1,1], region=>set({region})));
      } else parts.push(h("p", {class:"hint"}, "The moving overlay keeps its path."));
    }
    parts.push(h("button", {class:"quiet small framing-reset", onclick() {
      delete draft[ratio];
      invalid.delete(ratio);
      update();
    }}, icon("undo"), "Reset " + ratio));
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
    status.textContent = "Rendering frame…";
    time.textContent = clock(at());
    scroll.setAttribute("aria-valuetext",clock(at()));
    timer = setTimeout(async () => {
      try {
        refreshSource?.();
        controller = new AbortController();
        const res = await fetch(`/api/clips/${clip.id}/framing`, {
          method:"POST", headers:{"Content-Type":"application/json"}, signal:controller.signal,
          body:JSON.stringify({version:clip.version,size:ratio,layout:draft[ratio],fit,at:at()}),
        });
        if (!res.ok) throw Error((await res.json()).error);
        const blob = await res.blob();
        if (token !== epoch) return;
        if (url) URL.revokeObjectURL(url);
        picture.src = url = URL.createObjectURL(blob);
        await picture.decode();
        if (token !== epoch) return;
        picture.style.opacity = "1";
        picture.hidden = false;
        invalid.delete(ratio);
        save.disabled = invalid.size > 0;
        status.textContent = invalid.size ? "Check the framing for " + [...invalid].join(", ") : "Only this version changes.";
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
