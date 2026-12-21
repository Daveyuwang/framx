// Build a paper edit from the same numbered transcript a chat agent receives.
import { tx } from "./i18n.js";
import { api, h, icon, clock, plural, secs } from "./api.js";

export function pickSpeech({path, version, previous, omit, append, onApply}) {
  let selected = [], rows = [], transcript, timer, epoch = 0, anchor;
  let matches = [], current = 0, needle = "", first = 0, limit = 80;
  const video = h("video", {src:"/api/"+path+"/file", preload:"metadata", playsinline:true, "aria-label":tx("speech.listenToSource")});
  const hint = h("p", {class:"hint", role:"status"});
  const search = h("input", {type:"search", "aria-label":tx("speech.findInTranscript"), placeholder:tx("speech.findAWordOrPhrase"),
    oninput:find, onkeydown:e=>{
      if (e.key==="Enter" && !e.isComposing && matches.length) {
        e.preventDefault();
        jump(e.shiftKey ? -1 : 1);
      }
    }});
  const count = h("span", {class:"num muted", role:"status"});
  const arrows = h("div", {class:"speech-arrows", hidden:true},
    h("button",{class:"quiet icon","aria-label":tx("speech.previousMatch"),title:tx("speech.previousMatchShiftEnter"),onclick:()=>jump(-1)},icon("up")),
    h("button",{class:"quiet icon","aria-label":tx("speech.nextMatch"),title:tx("speech.nextMatchEnter"),onclick:()=>jump(1)},icon("down")));
  const lists = h("div", {class:"speech-lines", role:"group", "aria-label":tx("speech.sourceSentences")});
  const picks = h("ol", {class:"speech-picks", "aria-label":tx("speech.selectedSentencesInOrder")});
  const add = h("input", {type:"checkbox", checked:append});
  const appendField = h("label",{class:"inline"},add,tx("speech.addAfterCurrentCut"));
  const action = h("select", {"aria-label":tx("speech.sentenceAction"),hidden:true,onchange:()=>{
    stop();
    warning.hidden = true;
    anchor = null;
    render();
  }}, h("option",{value:"keep"},tx("ui.keep")), h("option",{value:"remove"},tx("ui.remove")));
  const removing = () => action.value === "remove";
  const apply = h("button", {class:"primary", disabled:true, onclick:use}, tx("speech.useSelection"));
  const play = h("button", {class:"quiet small", disabled:true, onclick:()=>playing ? stop() : preview()});
  const clear = h("button", {class:"quiet small", disabled:true, onclick() {stop(); selected=[]; anchor=null; update();}}, tx("speech.clear"));
  const orderButton = h("button", {class:"speech-order small", "aria-label":tx("speech.reviewSelectionOrder"),
    onclick() {editor.classList.toggle("order-open"); update();}});
  const overview = h("span", {class:"num"});
  const warning = h("p", {class:"hint speech-warning", role:"alert", hidden:true});
  const loading = h("div", {class:"speech-loading"}, tx("speech.openingTranscript"));
  const editor = h("div", {class:"speech-work", hidden:true},
    h("div", {class:"speech-monitor"}, h("div", {class:"speech-picture"}, video),
      h("div", {class:"field-row"}, overview, orderButton, play, clear), picks),
    h("div", {class:"speech-source"}, h("div", {class:"field-row"}, search, count, arrows), lists));
  const actions = h("div", {class:"speech-actions", hidden:true},
    append && appendField, hint, apply);
  const dialog = h("dialog", {class:"speech-dialog", "aria-labelledby":"speech-heading",
    onkeydown:e=>e.stopPropagation(), onclose() {
      clearTimeout(timer);
      resize.disconnect();
      stop();
      video.removeAttribute("src");
      video.load();
      dialog.remove();
    }},
    h("div",{class:"speech-head"},h("h2",{id:"speech-heading"},tx("ui.selectByText")), action,
      h("button",{class:"quiet icon","aria-label":tx("speech.closeTranscript"),onclick:()=>dialog.close()},icon("x"))),
    loading, editor, warning, actions);
  let playing = false, animation, listening = [];
  function stop() {
    ++epoch;
    playing = false;
    listening = [];
    video.pause();
    cancelAnimationFrame(animation);
    play.replaceChildren(icon("play"), removing() ? tx("speech.playJoins") : tx("speech.playSelection"));
    play.disabled = !selected.length;
    for (const row of lists.querySelectorAll(".speaking")) row.classList.remove("speaking");
  }
  async function preview() {
    if (!removing()) return listen(ranges());
    const key = ++epoch;
    play.disabled = true;
    try {
      const {preview} = await api(path+"/select",{version,remove:{transcript,sentences:selected}});
      if (key === epoch && dialog.open && removing()) listen(preview);
    } catch (e) {
      if (key === epoch) warn(e.message);
    } finally {
      if (key === epoch) play.disabled = !selected.length;
    }
  }
  function listen(pieces) {
    stop();
    if (!pieces.length) return;
    warning.hidden = true;
    playing = true;
    play.disabled = false;
    play.replaceChildren(icon("stop"), tx("ui.stop"));
    listening = pieces;
    function next() {
      if (!listening.length) return stop();
      video.currentTime = listening[0][0];
      video.play().catch(err => {
        if (err.name !== "AbortError") { stop(); warn(tx("speech.theBrowserCouldNotPlayThis")); }
      });
    }
    function tick() {
      if (!playing) return;
      if (!video.seeking && (video.ended || video.currentTime >= listening[0][1])) {
        listening.shift();
        next();
        if (!playing) return;
      }
      for (const row of lists.querySelectorAll("[data-index]")) {
        const [a,b] = rows[+row.dataset.index].cut;
        row.classList.toggle("speaking",video.currentTime>=a && video.currentTime<b);
      }
      animation = requestAnimationFrame(tick);
    }
    next();
    animation = requestAnimationFrame(tick);
  }
  function ranges() {
    const pieces = [];
    const numbers = removing() ? [...selected].sort((a,b)=>a-b) : selected;
    numbers.forEach((n,i) => {
      const [a,b] = rows[n-1].cut;
      if (i && numbers[i-1] === n-1) pieces.at(-1)[1] = b;
      else pieces.push([a,b]);
    });
    return pieces;
  }
  function toggle(number, extend) {
    stop();
    if (extend && anchor) {
      const step = number<anchor ? -1 : 1;
      const keep = new Set(selected);
      for (let i=anchor; i!==number+step; i+=step) keep.add(i);
      selected = [...keep];
    } else if (selected.includes(number)) {
      selected = selected.filter(n=>n!==number);
    } else selected.push(number);
    anchor = number;
    update();
  }
  function move(index, by) {
    stop();
    const [number] = selected.splice(index,1);
    selected.splice(index+by,0,number);
    anchor = null;
    update();
    const item = picks.children[index+by];
    const control = item.querySelector(by < 0 ? ".earlier" : ".later");
    (control.disabled ? item.querySelector("button") : control).focus();
  }
  function update() {
    const remove = removing();
    const numbered = remove ? [...selected].sort((a,b)=>a-b) : selected;
    editor.classList.toggle("omitting",remove);
    appendField.hidden = remove;
    apply.textContent = remove ? tx("speech.removeSelection") : tx("speech.useSelection");
    const order = new Map(selected.map((n,i)=>[n,i+1]));
    for (const row of lists.querySelectorAll("[data-index]")) {
      const rank = order.get(+row.dataset.index+1);
      const btn = row.querySelector(".speech-keep");
      btn.setAttribute("aria-pressed",String(!!rank));
      btn.setAttribute("aria-label",(remove ? tx("speech.cutOutSentence") : tx("speech.keepSentence"))+(+row.dataset.index+1));
      btn.replaceChildren(remove ? icon(rank ? "x" : "cut") : rank || icon("plus"));
    }
    const length = ranges().reduce((n,[a,b])=>n+b-a,0);
    apply.disabled = clear.disabled = !selected.length;
    play.disabled = !selected.length && !playing;
    overview.textContent = plural(selected.length,tx("ui.sentence")) + " / " + secs(length);
    if (!selected.length) editor.classList.remove("order-open");
    const ordered = editor.classList.contains("order-open");
    orderButton.setAttribute("aria-pressed",String(ordered));
    orderButton.disabled = !selected.length;
    orderButton.textContent = ordered ? tx("speech.allSentences") : selected.length + " selected";
    picks.replaceChildren(...numbered.map((n,i)=>h("li",{},
      h("button",{class:"quiet","aria-label":tx("speech.playSelectionSentence")+n,onclick:()=>listen([rows[n-1].cut])},
        h("span",{},rows[n-1].text)),
      h("div",{class:"speech-move"},
        !remove && h("button",{class:"quiet icon earlier",disabled:!i,"aria-label":tx("speech.moveSentence")+n+tx("ui.earlier"),onclick:()=>move(i,-1)},icon("up")),
        !remove && h("button",{class:"quiet icon later",disabled:i===selected.length-1,"aria-label":tx("speech.moveSentence")+n+tx("ui.later"),onclick:()=>move(i,1)},icon("down")),
        h("button",{class:"quiet icon","aria-label":(remove ? tx("speech.restoreSentence") : tx("speech.removeSentence"))+n,onclick:()=>{
          toggle(n,false);
          picks.children[Math.min(i,selected.length-1)]?.querySelector("button").focus();
        }},icon("x"))))));
    picks.hidden = !selected.length;
    hint.textContent = remove
      ? (append ? tx("speech.startsFromTheFullSourceAnd") : tx("speech.keepTheRestOfTheRecording"))
      : selected.length ? tx("speech.adjacentSentencesKeepTheirPause") : tx("speech.chooseSentencesInPlaybackOrderShift");
  }
  function find() {
    const previous = matches[current];
    needle = search.value.trim().normalize("NFKC").toLocaleLowerCase();
    matches = needle ? rows.filter(s=>s.key.includes(needle)).map(s=>s.number) : [];
    current = 0;
    render(matches[0] ?? previous);
  }
  function jump(by) {
    if (!matches.length) return;
    current = (current+by+matches.length) % matches.length;
    render(matches[current]);
  }
  function highlight(s) {
    const i = needle ? s.key.indexOf(needle) : -1;
    if (i < 0) return s.text;
    // NFKC can expand a ligature. Preserve the original spelling even when offsets differ.
    if (s.key.length !== s.text.length) return h("mark",{},s.text);
    return [s.text.slice(0,i),h("mark",{},s.text.slice(i,i+needle.length)),s.text.slice(i+needle.length)];
  }
  function render(center) {
    if (center) {
      first = Math.max(0, Math.min(rows.length-80, center-41));
      limit = first+80;
    }
    const n = matches.length;
    arrows.hidden = n<2;
    count.textContent = !needle ? plural(rows.length,tx("ui.sentence"))
      : n>1 ? (current+1)+tx("ui.of")+n : (n ? tx("speech.1Match") : tx("speech.0Matches"));
    const visible = needle && !n ? [] : rows.slice(first,limit);
    function more(before) {
      const target = before ? first-1 : limit;
      if (before) first = Math.max(0,first-80);
      else limit += 80;
      render();
      lists.querySelector('[data-index="'+target+'"] button')?.focus();
    }
    const nodes = visible.map(s=>h("div",{class:"speech-line","data-index":s.number-1,
      "aria-current":matches[current]===s.number ? "true" : null},
      h("button",{class:"quiet speech-read",title:tx("speech.playSentence")+s.number,"aria-label":tx("speech.playSentence")+s.number+" "+s.text,
        onclick:()=>listen([s.cut])},
        h("span",{class:"num"},icon("play"),clock(s.cut[0])),h("span",{},highlight(s),
          s.uncertain?.length ? h("small",{}, tx("speech.checkSpellingOf") + s.uncertain.join(", ")) : null)),
      h("button",{class:"speech-keep","aria-label":tx("speech.keepSentence")+s.number,
        onmousedown:e=>{ if (e.shiftKey) e.preventDefault(); },
        onclick:e=>toggle(s.number,e.shiftKey)})));
    if (!nodes.length) nodes.push(h("p",{class:"hint"},tx("speech.noMatchingSentencesTryFewerWords")));
    else {
      if (first) nodes.unshift(h("button",{class:"quiet small",onclick:()=>more(true)},tx("speech.showEarlier")));
      if (limit<rows.length) nodes.push(h("button",{class:"quiet small",onclick:()=>more(false)},tx("speech.showMore")));
    }
    lists.replaceChildren(...nodes);
    update();
    if (center) reveal(center);
  }
  function reveal(number) {
    const row = lists.querySelector('[data-index="'+(number-1)+'"]');
    if (row) lists.scrollTop += row.getBoundingClientRect().top - lists.getBoundingClientRect().top
      - Math.max(0,(lists.clientHeight-row.clientHeight)*.4);
  }
  const resize = new ResizeObserver(()=>{
    if (matches.length && lists.clientWidth) reveal(matches[current]);
  });
  resize.observe(lists);
  function warn(message) { warning.textContent=message; warning.hidden=false; }
  function offer(label) {
    loading.replaceChildren(h("p",{},tx("speech.findQuotesAndCutAtWord")),
      h("p",{class:"hint"},tx("speech.theFirstTranscriptionMayDownloadA")),
      h("button",{class:"primary",onclick:()=>sync({version})},label));
  }
  async function sync(body) {
    clearTimeout(timer);
    const key = ++epoch;
    warning.hidden = true;
    if (body) loading.replaceChildren(body.cancel ? tx("ui.stopping") : tx("ui.starting"));
    try {
      const result = await api(path+"/speech",body);
      if (key!==epoch || !dialog.open) return;
      const job = result.job;
      if (result.check_pauses) {
        if (result.version !== version) throw Error(tx("speech.theSourceChangedReopenQuickCut"));
        return sync({version});
      }
      if (result.sentences) {
        if (result.version !== version) throw Error(tx("speech.theSourceChangedReopenQuickCut"));
        if (!result.sentences.length) {
          loading.textContent = tx("speech.noSpeechFoundYouCanStill");
          return;
        }
        transcript = result.transcript;
        action.hidden = false;
        if (previous?.transcript === transcript) {
          selected = [...previous.sentences];
          if (omit) action.value = "remove";
        }
        rows = result.sentences.map(s=>({...s,key:s.text.normalize("NFKC").toLocaleLowerCase()}));
        loading.hidden = true;
        editor.hidden = actions.hidden = false;
        video.currentTime = rows[0].cut[0];
        stop();
        render();
        search.focus();
      } else if (job?.status === "working") {
        const focus = loading.contains(document.activeElement);
        const cancel = h("button",{class:"quiet",disabled:job.stopping,onclick:()=>sync({cancel:job.id})},tx("speech.stopTranscription"));
        loading.replaceChildren(h("progress",{max:100,value:job.progress,"aria-label":tx("speech.transcriptionProgress")}),
          h("p",{role:"status"},job.stopping ? tx("ui.stopping") : job.message),
          h("p",{class:"hint"},tx("speech.youCanCloseThisPanelAnd")),cancel);
        if (focus) cancel.focus({preventScroll:true});
        timer=setTimeout(()=>sync(),800);
      } else if (body && job?.status === "completed") {
        sync();
      } else {
        offer(tx("speech.transcribeOnThisMac"));
        if (job?.status === "failed") warn(job.message);
      }
    } catch (e) {
      if (key!==epoch) return;
      warn(e.message);
      loading.replaceChildren(h("button",{onclick:()=>sync()},tx("speech.refreshTranscript")));
    }
  }
  async function use() {
    if (!selected.length) return;
    stop();
    apply.disabled = true;
    editor.inert = action.disabled = add.disabled = true;
    const selection = {transcript,sentences:[...selected]};
    const remove = removing();
    try {
      const {ranges} = await api(path+"/select", {version, [remove ? "remove" : "selection"]:selection});
      if (dialog.open) {
        onApply(ranges,selection,!remove && add.checked,remove);
        dialog.close();
      }
    } catch (e) {
      editor.inert = action.disabled = add.disabled = apply.disabled = false;
      warn(e.message);
    }
  }
  document.body.append(dialog);
  dialog.showModal();
  sync();
  return dialog;
}
