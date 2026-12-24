// Normalized coordinates match the saved edit. Only the drawing surface knows the pixel scale.
import { tx } from "./i18n.js";
import { alike, cameraWindow, clipSourceRange, eased, joinWords, said, TIGHT } from "./draft.js";
import { clamp, parseSize, round3 } from "./editor-utils.js";

export const GUIDES = [
  ["none", tx("ui.none"), null],
  ["social", tx("stageGeometry.reels"), [.08, .12, .82, .73]],
  ["shorts", tx("stageGeometry.shorts"), [.06, .10, .80, .78]],
  ["titles", tx("stageGeometry.titleSafe"), [.1, .1, .9, .9]],
];

export function shapeOf(st, d) {
  return parseSize(d.set.size === "source" ? st.source_size : d.set.size) || parseSize(st.size) || [1920,1080];
}

export function frameIn(width, height, size) {
  const ratio = Math.min(width / size[0], height / size[1]);
  return [size[0] * ratio, size[1] * ratio];
}

export function titlePoint(o, original) {
  if (Array.isArray(o.position)) return { xy:o.position, align:.5 };
  const [line, side] = (o.position || "center").split("-");
  const align = side === "left" ? 0 : side === "right" ? 1 : .5;
  const xy = original?.anchor && original.position === o.position ? original.anchor :
    [align === 0 ? .06 : align === 1 ? .94 : .5, line === "top" ? .12 : line === "bottom" ? .8 : .5];
  return { xy, align };
}

const sameFrame = (st, frame) => parseSize(st.size)?.every((v,i) => v === frame[i]);

// `laid` is the look in a new shape, as framx has worked it out for a draft.
export function captionStyle(st, d, frame, laid) {
  const [w,h] = frame;
  const style = d.set.caption_style || {};
  const prev = laid || st.caption_look, was = (laid || st.settings).caption_style || {};
  const same = laid || sameFrame(st,frame);
  const base = prev && same ? prev.size / Math.min(w,h) / (was.size || 1) : h/w > 1.5 ? .088 : .08;
  return {
    size: base * (style.size || 1), bottom: style.position ?? (same ? prev?.bottom : null) ?? (h>w ? .73 : .88),
    left: style.area?.[0] ?? (same && prev ? prev.left / w : .1),
    right: 1 - (style.area?.[1] ?? (same && prev ? 1-prev.right / w : .9)),
    font: style.font || prev?.face, color: style.color || prev?.colour || "#ffffff",
    background: style.background || (style.preset === "bold-box" ? "#11131cf2" : null),
    breaks: same && alike(was,style,["preset","size","area","font","keywords"]) && prev?.breaks || {},
  };
}

// The times at which the movie's captions keep clear of text in the picture, as [start, end, bottom]. framx finds them when it
// renders: another frame shape has none yet, and with a position of the user's own there are none.
export const clearPlaces = (st, d, frame) =>
  d.set.caption_style?.position == null && sameFrame(st,frame) && st.caption_look?.places || [];
export const clearPlace = (places, start, end) => places.find(([a,b]) => a <= (start+end)/2 && (start+end)/2 < b)?.[2];

const EFFECTS = ["word-pop","karaoke-highlight"];

// With the speech captions off, a word effect plays on the written lines.
export const byWord = set => !set.captions && EFFECTS.includes(set.caption_style?.preset);

const OPEN = "“‘「『（《【〈(\\[{", HAN = "\\u3040-\\u30ff\\u3400-\\u4dbf\\u4e00-\\u9fff\\uf900-\\ufaff";
const WORD = new RegExp(`[${OPEN}]*[${HAN}][^\\p{L}\\p{N}\\s${OPEN}]*|(?:(?![${OPEN}]+[${HAN}])[^\\s${HAN}])+`,"gu");

// A written line as a cue with timed words. A saved line has the times its words are spoken at, which move with it.
// Words typed since share its time by their length until framx renders it.
export function lineCue(st,line) {
  const {start,end,text} = line, saved = st.subtitles?.[line.i];
  if (saved?.words && saved.text === text) {
    const at = v => round3(start+(v-saved.start)*(end-start)/(saved.end-saved.start));
    return [start,end,text,saved.words.map(({w,s,e})=>({w,s:at(s),e:at(e)}))];
  }
  const long = w => [...w].reduce((n,c)=>n+(TIGHT.test(c) ? 2 : 1),1);
  const words = text.match(WORD) || [];
  const unit = (end-start)/words.reduce((n,w)=>n+long(w),0);
  let at = start;
  return [start,end,text,words.map(w=>({w,s:round3(at),e:round3(at+=unit*long(w))}))];
}

// A cut, word correction or newly enabled captions may have no saved cue at this time.
// Regroup the words once per draft and keep the engine responsible for the final line breaks.
export function speechCues(st,d,tl) {
  if (!d.set.captions) return [];
  if (tl.cues?.[0]?.[3]) return tl.cues; // framx's own lines for a new shape, with their words
  const animated = EFFECTS.includes(d.set.caption_style?.preset);
  const saved = tl.cues?.length && !Object.keys(d.fixes).length;
  if (saved && !animated) return tl.cues;
  const cues = [], words = [];
  const add = group => {
    if (!group.length) return;
    words.push(...group);
    cues.push([group[0].s,group.at(-1).e,joinWords(group.map(w=>w.w)),group]);
  };
  // Lines of up to five words, each to the next pause or sentence end.
  const addRun = run => {
    let group = [];
    for (const w of run) {
      if (group.length>=5 || group.length && w.s-group.at(-1).e>.35) { add(group); group = []; }
      group.push(w);
      if (/[.?!。！？]$/.test(w.w)) { add(group); group = []; }
    }
    add(group);
  };
  if (st.caption_words?.length) {
    for (let i=0; i<st.caption_words.length; i+=5) add(st.caption_words.slice(i,i+5));
  } else {
    for (const seg of tl.segs) {
      const row = d.clips[seg.draftIndex];
      if (!row || !said(row) || row.mute || row.reverse) continue;
      const [origin] = clipSourceRange(st,row);
      const time = v => seg.t + clamp((v-origin)/(row.speed || 1),0,seg.d);
      addRun(row.words.filter(w=>w.k>=row.first && w.k<=row.last)
        .map(w=>({s:time(w.s),e:time(w.e),w:d.fixes[row.source+"|"+w.k]?.text ?? w.w})));
    }
    for (const {kind,i,words:heard} of st.track_speech || []) { // narration, or a talk in a split screen, moves with its item
      const was = st[kind][i], now = tl[kind].find(x=>x.i===i);
      if (!now) continue;
      const by = now.start-was.start-((now.in ?? 0)-(was.in ?? 0))/(now.speed || 1);
      addRun(heard.map(w=>({...w,s:w.s+by,e:w.e+by})).filter(w=>w.s<now.end && w.e>now.start));
    }
    words.sort((a,b)=>a.s-b.s);
  }
  if (!saved) return cues;
  let i = 0;
  return tl.cues.map(([s,e,text])=>{
    const group = [];
    while (i<words.length && words[i].s<e) {
      if (words[i].e>s) group.push(words[i]);
      i++;
    }
    return [s,e,text,group];
  });
}

// A word too brief to read shares the screen with a neighbour, as in the export (caption_presets.pop_events).
function readable(words, end) {
  const shown = [], brief = (from,to) => to-from<.0995;
  const join = w => { shown.at(-1).w = joinWords([shown.at(-1).w,w.w]); };
  for (const w of words) shown.length && brief(shown.at(-1).s,w.s) ? join(w) : shown.push({...w});
  if (shown.length>1 && brief(shown.at(-1).s,end)) join(shown.pop());
  return shown;
}

// Clock-based emphasis also works while paused or stepping backwards.
export function activeWord(cue, t, preset) {
  if (!cue?.[3]?.length || !EFFECTS.includes(preset)) return null;
  const words = preset === "word-pop" ? readable(cue[3],cue[1]) : cue[3];
  const i = Math.max(0, words.findLastIndex(w=>w.s<=t));
  const w = words[i];
  const span = (words[i+1]?.s ?? cue[1]) - w.s;
  const a = Math.max(.001,Math.min(.082,span*.35));
  const b = Math.max(a+.001,Math.min(.144,span*.65));
  const dt = Math.max(0,t-w.s);
  const scale = dt<a ? .82+.24*dt/a : dt<b ? 1.06-.06*(dt-a)/(b-a) : 1;
  return { i, scale, text:w.w };
}

export function widenedFollow(track) {
  return track && track.window > track.native + .01;
}

// FFmpeg follows the same piecewise linear curve, evaluated in source seconds.
export function followBox(track, time) {
  const {keys,window,native} = track;
  const i = keys.findLastIndex(([t])=>t<=time);
  let x = .5;
  if (keys.length) {
    const [start,a] = keys[Math.max(0,i)];
    const [end,b] = keys[i+1] || [start,a];
    x = a + (b-a)*clamp((time-start)/(end-start || 1),0,1);
  }
  const w = widenedFollow(track) ? window : native;
  const h = w / native;
  return [clamp(x-w/2,0,1-w),(1-h)/2,w,h];
}

// Where a part of a picture lies in the frame, in shares of it, and how far a blur over it reaches in pixels. `view` is the
// part of the picture that fills `place` in the frame. A picture that does not `fill` it lies whole inside.
export function partInFrame([x,y,w,h], view, picture, frame, fill, place = [0,0,1,1]) {
  const box = frame.map((v,i)=>v*place[i+2]/view[i+2]);
  const scale = Math[fill ? "max" : "min"](...box.map((v,i)=>v/picture[i]));
  const shown = picture.map(v=>v*scale);
  const [left,top] = [x,y].map((v,i)=>place[i] + ((box[i]-shown[i])/2 - view[i]*box[i] + v*shown[i]) / frame[i]);
  const short = Math.min(...shown);
  return { box:[left,top,w*shown[0]/frame[0],h*shown[1]/frame[1]], reach:clamp(Math.min(w*shown[0],h*shown[1]),short/48,short/6) };
}

// The same in the box of a picture over the shots, which may show only a part of it.
export function partInLayer([x,y,w,h], o, picture, frame) {
  const { whole:[left,top,across,down],part:[l,t,wide,high] } = wholePicture({ ...o,region:o.region || [0,0,1,1],picture },frame);
  const [a,b,c,d] = [Math.max(x,l),Math.max(y,t),Math.min(x+w,l+wide),Math.min(y+h,t+high)];
  if (a >= c || b >= d) return null;
  const shown = [across*o.box[2]*frame[0],down*o.box[3]*frame[1]], short = Math.min(...shown);
  return { box:[left+a*across,top+b*down,(c-a)*across,(d-b)*down], reach:clamp(Math.min(w*shown[0],h*shown[1]),short/48,short/6) };
}

// How framx lays a shot out at this second of its file. A film that is framed shot by shot has `parts`, each with the second it begins.
export const viewAt = (view, at) => view?.parts ? (view.parts.findLast(([from]) => from <= at+.0006) || view.parts[0])[1] : view;

// The part of its file's picture that framx shows of a shot. `at` is a second of the file, for a crop that moves.
export function viewPart({ part: [x,y,w,h], tracking, within: [left,top,across,down] = [0,0,1,1] }, at) {
  if (tracking) x = followBox(tracking,at-tracking.in)[0];
  return [left+x*across,top+y*down,w*across,h*down];
}

// A place in the frame while a zoom enlarges the whole frame around a point. `share` is how much of the shot has played.
export function zoomedIn([x,y,w,h], { zoom, about }, share) {
  if (!zoom) return [x,y,w,h];
  const z = zoom[0] + (zoom[1]-zoom[0])*clamp(share,0,1);
  return [about[0]+(x-about[0])*z,about[1]+(y-about[1])*z,w*z,h*z];
}

// The centre of what the frame shows of a shot, in shares of its picture, and how far it is zoomed in: where a crop by hand starts.
export function viewPoint(view, at, share) {
  const [left,top,across,down] = viewPart({...view,within:undefined},at), [x,y,wide,high] = zoomedIn(view.place,view,share);
  return [left+across*(.5-x)/wide,top+down*(.5-y)/high,view.zoom ? wide/view.place[2] : 1];
}

// When a shot's camera move starts and lands, in seconds of the shot: a shot that became shorter still shows where it lands.
export function cameraTimes({ start = 0, land }, length, fps) {
  const end = Math.min(land ?? length,length);
  return [Math.min(start,Math.max(0,end-2/fps)),end];
}

export function cameraBox(row, frame, elapsed, length, { focus, key, fps = Infinity } = {}) {
  if (!row.picture) return [0,0,1,1];
  const window = (point) => cameraWindow(row.picture,frame,point);
  let box;
  if (row.camera && !key) { // each edge moves, and the last frame shows where it lands
    const { from, to, ease, part } = row.camera, end = window(to), [start,land] = cameraTimes(row.camera,length,fps);
    const t = eased((elapsed-start) / Math.max(.001,land-1/fps-start),ease,part);
    box = window(from).map((v,i)=>v+(end[i]-v)*t);
  } else box = window(key ? row.camera[key] : Array.isArray(focus) && typeof focus[0] === "number" ? [...focus,1].slice(0,3) : [.5,.5,1]);
  const [x,y,r,b] = box;
  return [x,y,r-x,b-y];
}

// Where the whole picture of a layer lies, in shares of its box, when only a `region` of it shows there, and the part that does.
export function wholePicture({ region, picture, box, fit, focus }, frame) {
  const room = [0,1].map(i=>box[i+2]*frame[i]);
  let [x,y,w,h] = region;
  if (fit === "cover") {
    const [l,t,r,b] = cameraWindow([w*picture[0],h*picture[1]],room,[...focus || [.5,.5],1]);
    [x,y,w,h] = [x+l*w,y+t*h,(r-l)*w,(b-t)*h];
  }
  const scale = Math.min(room[0]/(w*picture[0]),room[1]/(h*picture[1])), [across,down] = picture.map((v,i)=>v*scale/room[i]);
  return { whole:[(1-w*across)/2-x*across,(1-h*down)/2-y*down,across,down], part:[x,y,w,h] };
}

// A CSS clip that leaves this part of a picture.
export const clipTo = ([x,y,w,h]) => `inset(${[y,1-x-w,1-y-h,x].map(v=>Math.max(0,100*v)+"%").join(" ")})`;

// The CSS position of a picture that fills its box around a focus point.
export function focusPosition({ picture, focus, box }, [width,height]) {
  if (!picture || !focus) return "";
  const [x,y,r,b] = cameraWindow(picture,[box[2]*width,box[3]*height],[...focus,1]);
  return [[x,r],[y,b]].map(([from,to]) => to-from < 1 ? from/(1-to+from)*100+"%" : "50%").join(" ");
}

const snap = (centre, half, guides, tolerance) => {
  let closest = tolerance;
  let line = null, value = centre;
  for (const x of guides) {
    const offset = x - (centre + (x === .5 ? 0 : x < .5 ? -half : half));
    if (Math.abs(offset) <= closest && tolerance > 0) {
      value = centre+offset;
      closest = Math.abs(offset);
      line = x;
    }
  }
  return [value,line];
};

// Start from the painted bounds, even for left- or right-aligned titles. Resizing a
// picture fixes the opposite corner and preserves the box aspect ratio.
export function transformLayer(start, dx, dy, tolerance = [0,0]) {
  const { kind, box, corner, size, margins } = start;
  let [x,y,w,h] = box;
  const mark = [null,null];
  const east = corner?.includes("e"), south = corner?.includes("s");
  if (corner) {
    const a = east ? dx : -dx;
    const b = south ? dy : -dy;
    const factor = 1 + (a*w + b*h) / (w*w + h*h || 1);
    if (kind === "title") return { size:round3(clamp(size * (factor*2-1),.01,.4)), mark };
    if (kind === "subtitle") return { size:round3(clamp(size * (factor*2-1),.5,2)), mark };
    const max = Math.min((east ? 1-x : x+w)/w,(south ? 1-y : y+h)/h);
    const min = kind === "crop" ? Math.max(start.limit[0]/w, start.limit[1]/h) : .025/Math.min(w,h);
    const scale = Math.min(max,Math.max(min,factor));
    if (!east) x += w*(1-scale);
    if (!south) y += h*(1-scale);
    w *= scale;
    h *= scale;
  } else {
    const mx = [.5, margins[0], margins[2]], my = [.5, margins[1], margins[3]];
    const [cx, v] = snap(x+w/2+dx,w/2,mx,tolerance[0]);
    const [cy, u] = snap(y+h/2+dy,h/2,my,tolerance[1]);
    x = clamp(cx-w/2,0,Math.max(0,1-w));
    y = clamp(cy-h/2,0,Math.max(0,1-h));
    mark[0] = kind === "subtitle" ? null : v;
    mark[1] = u;
    if (kind === "title") return { position:[round3(clamp(x+w/2,0,1)),round3(clamp(y+h/2,0,1))], mark };
    if (kind === "subtitle") return { position:round3(clamp(y+h,.1,.98)), mark };
  }
  if (kind === "crop") {
    const point = [round3(x + w/2), round3(y + h/2), round3(clamp(start.limit[0]*4/w,1,4))];
    return { point, box:[x,y,w,h], mark };
  }
  // Independent rounding can push the lower right corner one unit over the legal edge.
  w=round3(w);
  h=round3(h);
  return { box:[round3(clamp(x,0,1-w)),round3(clamp(y,0,1-h)),w,h], mark };
}

// Transitions as the movie draws them, by the rules of FFmpeg's xfade: the styles of the old picture and of the new one, which lies
// over it, when a share `q` of the time has passed.
const percent = v => (100*v).toFixed(3)+"%";
const smooth = v => { const x = clamp(v,0,1); return x*x*(3-2*x); };
// A soft edge of length 1 from `start`. The new picture shows past it, or before it where the edge is falling.
const edge = (start, falling = false, unit = percent) => Array.from({length:11},(_,k)=>
  `rgb(0 0 0 / ${smooth(falling ? 1-k/10 : k/10).toFixed(4)}) ${unit(start+k/10)}`).join();
const wipe = side => q => [{},{ clipPath:`inset(${[0,1,2,3].map(k=>percent(k === side ? 1-q : 0)).join(" ")})` }];
const slide = (axis, way) => q => [q,q-1].map(v=>({ transform:`translate${axis}(${percent(way*v)})` }));
const sweep = way => q => [{},{ maskImage:`linear-gradient(to ${way},${edge(1-2*q)})` }];
// The old picture is gone after a fifth of the time. The colour between them is a little darker than black, or lighter than white.
const through = (beyond, flip) => q => {
  const first = q < .2, light = first ? smooth(1-5*q)*(1-q) : (1-smooth(1-1.25*q))*q, k = 1+2*beyond*(1-light);
  const look = { filter:`${flip} brightness(${light/k}) contrast(${k}) ${flip}` };
  return first ? [look,{ opacity:0 }] : [{},look];
};
const fade = q => [{},{ opacity:q }];
const TRANSITIONS = {
  fade, dissolve:fade, fadeblack:through(16/219,""), fadewhite:through(20/219,"invert(1)"),
  wipeleft:wipe(3), wiperight:wipe(1), wipeup:wipe(0), wipedown:wipe(2),
  slideleft:slide("X",-1), slideright:slide("X",1), slideup:slide("Y",-1), slidedown:slide("Y",1),
  smoothleft:sweep("right"), smoothright:sweep("left"),
  circleopen:q=>[{},{ maskImage:`radial-gradient(circle farthest-corner,${edge(3*q-1.5,true)})` }],
  circleclose:q=>[{},{ maskImage:`radial-gradient(circle farthest-corner,${edge(1.5-3*q)})` }],
  radial:q=>[{},{ maskImage:`conic-gradient(${edge(Math.PI*(2.5*q-.25)-1,true,v=>v.toFixed(4)+"rad")})` }],
  zoomin:q=>[{ transform:`scale(${1/Math.max(.001,smooth(1-2*q))})` },{ opacity:1-smooth(2-2*q) }],
};
export const drawsTransition = type => type in TRANSITIONS;
// The page has no filter for a colour table or a curve, and a plain colour is no picture to put one on.
export const drawsLook = ({ kind, look: { lut, gamma = 1, contrast = 1, brightness = 0 } }) =>
  kind !== "color" && !lut && gamma === 1 && contrast>=.2 && contrast<=10 && Math.abs(brightness)<=.3;
export const transitionLooks = (type, q) => TRANSITIONS[type](q);
