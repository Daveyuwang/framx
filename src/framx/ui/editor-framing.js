import { tx } from "./i18n.js";
import { h, icon, secs } from "./api.js";
import { problem } from "./problems.js";
import {
  cameraEnlargement, cameraSpeed, cameraWindow, clipDuration, deriveTimeline, EASE_LABELS, eased,
  fieldHistory, hasSourceRange, isPart, sameCamera,
} from "./draft.js";
import { clamp, FAST_MOVE, isPictureClip, parseSize, round2, round3, SOFT_ENLARGEMENT } from "./editor-utils.js";

export function createFraming(context, studio) {
  const { draft, draftField, drawDraft, el, mutate, numberValue, server, session, ui } = context;

  function framingTarget(fits = isPictureClip) {
    const d = draft();
    if (!d || !server.clip) return null;
    if (ui.selected != null && fits(d.clips[ui.selected])) return { c: d.clips[ui.selected], idx: ui.selected };
    const { r } = studio.layers.atPlayhead();
    if (r >= 0 && fits(d.clips[r])) return { c: d.clips[r], idx: r };
    const camIdx = d.clips.findIndex((c) => fits(c) && c.camera);
    if (camIdx >= 0) return { c: d.clips[camIdx], idx: camIdx };
    const firstIdx = d.clips.findIndex((c) => fits(c));
    return firstIdx >= 0 ? { c: d.clips[firstIdx], idx: firstIdx } : null;
  }

  function outputDimensions(st, set) {
    const raw = set.size === "source" ? (st.source_size || st.size) : (set.size || st.size);
    return parseSize(raw) || [1920, 1080];
  }

  // `place` names the section that shows it, since a picture can only be in one.
  function clipFrameImage(c, at, place = "") {
    const st = server.clip;
    const key = `${place}|${server.clipId}|${st.version}|${c.i}|${at.toFixed(2)}`;
    if (!ui.clipFrames.has(key)) {
      if (ui.clipFrames.size >= 12) {
        const oldest = ui.clipFrames.keys().next().value;
        ui.clipFrames.delete(oldest);
      }
      ui.clipFrames.set(key, h("img", {
        alt: tx("framing.sourceFrameOfClip", c.i + 1),
        src: `/api/clips/${server.clipId}/frame?i=${c.i}&t=${at.toFixed(2)}&v=${st.version}`,
      }));
    }
    return ui.clipFrames.get(key);
  }

  function framingForm(target) {
    const { c, idx } = target;
    const st = server.clip;
    const d = draft();
    const set = d.set;
    const outSize = outputDimensions(st, set);
    const fps = st.fps || 30;
    const getClipDur = () => {
      const dNow = draft();
      const seg = (ui.timeline || deriveTimeline(st, dNow)).segs.find((s) => s.draftIndex === idx);
      const liveClip = dNow?.clips[idx] || c;
      const orig = liveClip.i !== null && liveClip.i !== undefined ? st.clips[liveClip.i] : null;
      return seg?.d ?? clipDuration(liveClip, orig);
    };
    const clipDur = getClipDur();
    const hasSavedFrame = c.i !== null && c.i !== undefined;
    const midAt = hasSourceRange(c) ? ((c.in ?? 0) + (c.out ?? 0)) / 2 : (c.at || 0);
    const img = hasSavedFrame ? clipFrameImage(c, midAt) : null;

    if (c.camera && isPart(st, c) && sameCamera(c.camera, st.clips[c.i].camera)) { // framx divides a saved move when it saves the parts
      return [img ? h("div", { class: "camera-frame" }, img) : null, h("p", { class: "hint" }, tx("framing.saveToChangeThisPart"))];
    }
    if (!c.camera) {
      const explain = Array.isArray(c.zoom) && c.zoom.length === 2
        ? tx("framing.usesAgentZoomXToX", c.zoom[0].toFixed(1), c.zoom[1].toFixed(1))
        : tx("framing.thisClipFollowsFormatSettings");
      const pic0 = Array.isArray(c.picture) && c.picture[0] && c.picture[1] ? c.picture : (parseSize(st.source_size) || outSize);
      return [
        img ? h("div", { class: "camera-frame", style: { aspectRatio: `${pic0[0]} / ${pic0[1]}` } }, img)
          : h("p", { class: "hint" }, tx("framing.saveOnceToLoadThisClip")),
        h("p", { class: "hint" }, explain),
        h("div", { class: "button-row" }, h("button", {
          type: "button", class: "small", disabled: !!ui.busy,
          onclick: () => {
            ui.camBox = "from";
            mutate((n) => {
              n.clips[idx].camera = { from: [0.5, 0.5, 1.0], to: [0.5, 0.5, 1.15], start: 0, land: null, ease: "ease_in_out" };
            }, { redrawScript: true, redrawSide: true });
            el.side.querySelector('[data-sec="framing"] .cam-seg button')?.focus({ preventScroll: true });
          },
        }, tx("framing.addCameraMove"))),
      ];
    }

    const activeKey = ui.camBox === "to" ? "to" : "from";
    const activeName = activeKey === "from" ? tx("ui.start") : tx("ui.end");
    const getPicSize = () => {
      if (Array.isArray(c.picture) && c.picture[0] && c.picture[1]) return c.picture;
      if (img?.naturalWidth && img?.naturalHeight) return [img.naturalWidth, img.naturalHeight];
      return parseSize(st.source_size) || outSize;
    };

    const seg = h("div", { class: "seg cam-seg", role: "group", "aria-label": tx("framing.activeFramingBox") },
      [["from", tx("ui.start")], ["to", tx("ui.end")]].map(([key, label]) => h("button", {
        type: "button", "aria-pressed": String(activeKey === key),
        onclick: () => {
          if (ui.camBox === key) return;
          ui.camBox = key; studio.stage.render();
          studio.assistant.drawSide();
          el.side.querySelector(`[data-sec="framing"] .cam-seg button[aria-pressed="true"]`)?.focus({ preventScroll: true });
        },
      }, label)));

    const pathSvg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    pathSvg.setAttribute("class", "camera-path");
    pathSvg.setAttribute("aria-hidden", "true");

    const makeBox = (key) => {
      const isAct = key === activeKey;
      const name = key === "from" ? tx("ui.start") : tx("ui.end");
      const box = h("div", {
        class: `cam-box ${isAct ? "active" : "inactive"}`,
        tabindex: 0,
        role: isAct ? "group" : "button",
        "aria-label": isAct ? tx("framing.framingBox", name) : tx("framing.selectFramingBox", name),
      }, h("span", { class: "cam-tag" }, name));
      if (!isAct) {
        const pick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          ui.camBox = key; studio.stage.render();
          studio.assistant.drawSide();
          el.side.querySelector('[data-sec="framing"] .cam-box.active')?.focus({ preventScroll: true });
        };
        box.addEventListener("click", pick);
        box.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") pick(e); });
        return box;
      }
      const handles = ["nw", "ne", "sw", "se"].map((corner) => h("div", {
        class: `cam-handle ${corner}`, "data-corner": corner, "aria-hidden": "true",
      }));
      box.append(...handles);

      // Keyboard nudging on active box.
      const normCamPt = (pt) => [round3(Number(pt[0]) || 0), round3(Number(pt[1]) || 0), round2(Number(pt[2]) || 1)];
      const camPtKey = (pt) => normCamPt(pt).join(",");
      const keyEdit = fieldHistory(camPtKey(c.camera[key]), (n, val) => {
        if (n.clips[idx]?.camera) n.clips[idx].camera[key] = val.split(",").map(Number);
      });
      box.addEventListener("focus", () => {
        const pt = draft()?.clips[idx]?.camera?.[key];
        if (pt) keyEdit.sync(camPtKey(pt));
      });
      box.addEventListener("blur", () => keyEdit.finish());
      box.addEventListener("keydown", (e) => {
        if (e.metaKey || e.ctrlKey || e.altKey || ui.busy) return;
        const camNow = draft()?.clips[idx]?.camera;
        if (!camNow) return;
        const pic = getPicSize();
        const curKey = camPtKey(camNow[key]);
        const cur = [...camNow[key]];
        const moveStep = e.shiftKey ? 0.005 : 0.02;
        const zoomStep = e.shiftKey ? 0.01 : 0.05;
        let changed = false;
        if (e.key === "ArrowLeft") { cur[0] -= moveStep; changed = true; }
        else if (e.key === "ArrowRight") { cur[0] += moveStep; changed = true; }
        else if (e.key === "ArrowUp") { cur[1] -= moveStep; changed = true; }
        else if (e.key === "ArrowDown") { cur[1] += moveStep; changed = true; }
        else if (e.key === "+" || e.key === "=") { cur[2] = clamp(round2(cur[2] + zoomStep), 1, 4); changed = true; }
        else if (e.key === "-" || e.key === "_") { cur[2] = clamp(round2(cur[2] - zoomStep), 1, 4); changed = true; }
        if (!changed) return;
        e.preventDefault();
        e.stopPropagation();
        const win = cameraWindow(pic, outSize, [clamp(cur[0], 0, 1), clamp(cur[1], 0, 1), cur[2]]);
        const nextPt = [round3((win[0] + win[2]) / 2), round3((win[1] + win[3]) / 2), round2(cur[2])];
        const nextKey = nextPt.join(",");
        if (nextKey === curKey) return;
        const nextHist = keyEdit.update(session.hist, nextKey);
        if (nextHist === session.hist) return;
        session.hist = nextHist;
        drawDraft();
        refreshFraming();
      });

      // Pointer drag (pan on box, resize zoom on corner handles).
      box.addEventListener("pointerdown", (e) => {
        if (!e.isPrimary || e.button !== 0 || ui.busy) return;
        const camStart = draft()?.clips[idx]?.camera;
        if (!camStart) return;
        const frameRect = frameEl.getBoundingClientRect();
        if (!frameRect.width || !frameRect.height) return;
        const corner = e.target.closest?.(".cam-handle")?.dataset.corner || null;
        const pic = getPicSize();
        const startWin = cameraWindow(pic, outSize, camStart[key]);
        const canPan = (startWin[2] - startWin[0]) < 1 - 1e-4 || (startWin[3] - startWin[1]) < 1 - 1e-4;
        if (!corner && !canPan) return;
        e.preventDefault();
        e.stopPropagation();
        box.focus({ preventScroll: true });
        const [pw, ph] = pic;
        const [ow, oh] = outSize;
        const [fw, fh] = (pw / ph) > (ow / oh) ? [(ow / oh) / (pw / ph), 1.0] : [1.0, (pw / ph) / (ow / oh)];
        const cx = (startWin[0] + startWin[2]) / 2;
        const cy = (startWin[1] + startWin[3]) / 2;
        const startZoom = Number(camStart[key][2]) || 1;
        const startPx = (e.clientX - frameRect.left) / frameRect.width;
        const startPy = (e.clientY - frameRect.top) / frameRect.height;
        const sx = corner && corner.includes("w") ? -1 : 1;
        const sy = corner && corner.includes("n") ? -1 : 1;
        const proj0 = corner ? Math.max(0.05, ((startPx - cx) / fw) * sx + ((startPy - cy) / fh) * sy) : 1;
        const dragEdit = fieldHistory(camPtKey(camStart[key]), (n, val) => {
          if (n.clips[idx]?.camera) n.clips[idx].camera[key] = val.split(",").map(Number);
        });
        let moved = false;
        box.setPointerCapture(e.pointerId);
        const onMove = (ev) => {
          const px = (ev.clientX - frameRect.left) / frameRect.width;
          const py = (ev.clientY - frameRect.top) / frameRect.height;
          if (!moved && Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < 2) return;
          moved = true;
          let nextPt;
          if (corner) {
            const proj = Math.max(0.05, ((px - cx) / fw) * sx + ((py - cy) / fh) * sy);
            const nextZ = round2(clamp(startZoom * (proj0 / proj), 1, 4));
            const win = cameraWindow(pic, outSize, [cx, cy, nextZ]);
            nextPt = [round3((win[0] + win[2]) / 2), round3((win[1] + win[3]) / 2), nextZ];
          } else {
            const dx = px - startPx;
            const dy = py - startPy;
            const win = cameraWindow(pic, outSize, [clamp(cx + dx, 0, 1), clamp(cy + dy, 0, 1), startZoom]);
            nextPt = [round3((win[0] + win[2]) / 2), round3((win[1] + win[3]) / 2), round2(startZoom)];
          }
          const nextHist = dragEdit.update(session.hist, nextPt.join(","));
          if (nextHist === session.hist) return;
          session.hist = nextHist;
          drawDraft();
          refreshFraming();
        };
        const onUp = () => {
          dragEdit.finish();
          box.removeEventListener("pointermove", onMove);
          box.removeEventListener("pointerup", onUp);
          box.removeEventListener("pointercancel", onUp);
        };
        box.addEventListener("pointermove", onMove);
        box.addEventListener("pointerup", onUp);
        box.addEventListener("pointercancel", onUp);
      });
      return box;
    };

    const startBox = makeBox("from");
    const endBox = makeBox("to");
    const pic0 = getPicSize();
    const frameEl = h("div", { class: "camera-frame", style: { aspectRatio: `${pic0[0]} / ${pic0[1]}` } },
      img,
      pathSvg,
      activeKey === "from" ? [endBox, startBox] : [startBox, endBox]);

    const curPt = c.camera[activeKey];
    const parsePct = (text) => {
      const v = numberValue(text);
      return v !== undefined && v >= 0 && v <= 100 ? Math.round(v) : undefined;
    };
    const parseZoom = (text) => {
      const v = numberValue(text);
      return v !== undefined && v >= 1 && v <= 4 ? round2(v) : undefined;
    };
    const xField = draftField(Math.round(curPt[0] * 100), (n, pct) => {
      if (n.clips[idx]?.camera) n.clips[idx].camera[activeKey] = [round3(pct / 100), n.clips[idx].camera[activeKey][1], n.clips[idx].camera[activeKey][2]];
    }, parsePct, () => refreshFraming());
    const yField = draftField(Math.round(curPt[1] * 100), (n, pct) => {
      if (n.clips[idx]?.camera) n.clips[idx].camera[activeKey] = [n.clips[idx].camera[activeKey][0], round3(pct / 100), n.clips[idx].camera[activeKey][2]];
    }, parsePct, () => refreshFraming());
    const zField = draftField(round2(curPt[2]), (n, v) => {
      if (n.clips[idx]?.camera) n.clips[idx].camera[activeKey] = [n.clips[idx].camera[activeKey][0], n.clips[idx].camera[activeKey][1], v];
    }, parseZoom, () => refreshFraming());
    const xInput = h("input", {
      type: "number", min: 0, max: 100, step: 1,
      "aria-label": tx("framing.horizontalPositionPercent", activeName),
      ...xField,
    });
    const yInput = h("input", {
      type: "number", min: 0, max: 100, step: 1,
      "aria-label": tx("framing.verticalPositionPercent", activeName),
      ...yField,
    });
    const zInput = h("input", {
      type: "number", min: 1, max: 4, step: 0.05,
      "aria-label": tx("framing.zoomOf", activeName),
      ...zField,
    });
    const numsRow = h("div", { class: "cam-nums num" },
      h("label", {}, tx("ui.x"), xInput),
      h("label", {}, tx("ui.y"), yInput),
      h("label", {}, tx("framing.zoom"), zInput));

    const swapBtn = h("button", {
      type: "button", class: "small", disabled: !!ui.busy,
      onclick: () => {
        mutate((n) => {
          const cam = n.clips[idx]?.camera;
          if (cam) [cam.from, cam.to] = [[...cam.to], [...cam.from]];
        }, { redrawScript: true, redrawSide: true });
        el.side.querySelector('[data-sec="framing"] .cam-controls button')?.focus({ preventScroll: true });
      },
    }, tx("framing.swap"));
    const easeSel = h("select", {
      "aria-label": tx("framing.moveEase"),
      onchange: (e) => {
        mutate((n) => {
          if (n.clips[idx]?.camera) {
            n.clips[idx].camera.ease = e.target.value;
            delete n.clips[idx].camera.part; // of the ease it had
          }
        }, { redrawScript: true, redrawSide: true });
        el.side.querySelector('[data-sec="framing"] .cam-controls select')?.focus({ preventScroll: true });
      },
    }, Object.entries(EASE_LABELS).map(([v, label]) =>
      h("option", { value: v, selected: (c.camera.ease || "ease_in_out") === v }, label)));

    const timingWarn = h("p", { class: "notice warn cam-warn", hidden: true });
    const minSpan = 2 / fps;
    const validateTiming = (sVal, lVal) => {
      const liveDur = getClipDur();
      const effLand = lVal ?? liveDur;
      if (sVal < 0 || sVal >= liveDur) return tx("framing.startMustBeBeforeClipEnd", secs(liveDur));
      if (lVal !== null && lVal > liveDur + 1 / fps) return tx("framing.landMustBeInsideTheClip", secs(liveDur));
      if (effLand <= sVal) return tx("framing.landMustComeAfterStart");
      if (effLand - sVal < minSpan - 1e-4) return tx("framing.moveMustLastAtLeastS", minSpan.toFixed(2));
      return "";
    };
    const startField = draftField(c.camera.start ?? 0, (n, v) => {
      if (n.clips[idx]?.camera) n.clips[idx].camera.start = v;
    }, (text) => {
      const v = text === "" ? 0 : Number(text);
      if (!Number.isFinite(v)) return undefined;
      const curLand = draft()?.clips[idx]?.camera?.land ?? null;
      const err = validateTiming(v, curLand);
      timingWarn.textContent = err;
      timingWarn.hidden = !err;
      return err ? undefined : round2(v);
    }, () => refreshFraming());
    const startInput = h("input", {
      type: "number", min: 0, max: round2(clipDur), step: 0.1,
      "aria-label": tx("framing.moveStartSeconds"),
      ...startField,
      onblur: (e) => { startField.onblur(e); timingWarn.hidden = true; },
    });
    const landField = draftField(c.camera.land ?? null, (n, v) => {
      if (n.clips[idx]?.camera) n.clips[idx].camera.land = v;
    }, (text) => {
      const v = text === "" ? null : Number(text);
      if (v !== null && !Number.isFinite(v)) return undefined;
      const curStart = Number(draft()?.clips[idx]?.camera?.start || 0);
      const err = validateTiming(curStart, v);
      timingWarn.textContent = err;
      timingWarn.hidden = !err;
      return err ? undefined : (v === null ? null : round2(v));
    }, () => refreshFraming());
    const landInput = h("input", {
      type: "number", min: 0, max: round2(clipDur), step: 0.1,
      placeholder: clipDur.toFixed(1),
      "aria-label": tx("framing.moveLandSeconds"),
      ...landField,
      onblur: (e) => { landField.onblur(e); timingWarn.hidden = true; },
    });
    const timingRow = h("div", { class: "cam-timing num" },
      h("label", {}, tx("ui.start"), h("span", { class: "cam-unit" }, startInput, tx("ui.secondsUnit"))),
      h("label", {}, tx("framing.land"), h("span", { class: "cam-unit" }, landInput, tx("ui.secondsUnit"))));

    const warnsBox = h("div", { class: "cam-warns" });

    const actionsRow = h("div", { class: "button-row" },
      h("button", {
        type: "button", class: "small", disabled: !!ui.busy,
        onclick: () => {
          const activePos = draft().clips.slice(0, idx).filter((row) => !row.removed).length;
          studio.clips.openRangePreview(studio.clips.clipPreviewBounds(idx, 0), activePos, { title: tx("framing.framingPreviewClip", idx + 1) });
        },
      }, icon("play"), tx("framing.previewMove")),
      h("button", {
        type: "button", class: "quiet small", disabled: !!ui.busy,
        onclick: () => {
          mutate((n) => { n.clips[idx].camera = null; }, { redrawScript: true, redrawSide: true });
          el.side.querySelector('[data-sec="framing"] .sec-body button')?.focus({ preventScroll: true });
        },
      }, tx("framing.removeMove")));

    function refreshFraming() {
      const liveClip = draft()?.clips[idx];
      const cam = liveClip?.camera;
      if (!cam) return;
      const pic = getPicSize();
      const [pw, ph] = pic;
      const wFrom = cameraWindow(pic, outSize, cam.from);
      const wTo = cameraWindow(pic, outSize, cam.to);
      const place = (box, win) => Object.assign(box.style, {
        left: `${win[0] * 100}%`, top: `${win[1] * 100}%`,
        width: `${(win[2] - win[0]) * 100}%`, height: `${(win[3] - win[1]) * 100}%`,
      });
      place(startBox, wFrom);
      place(endBox, wTo);

      const actBox = activeKey === "from" ? startBox : endBox;
      const actWin = activeKey === "from" ? wFrom : wTo;
      const canPanX = (actWin[2] - actWin[0]) < 1 - 1e-4;
      const canPanY = (actWin[3] - actWin[1]) < 1 - 1e-4;
      actBox.classList.toggle("pan-x", canPanX && !canPanY);
      actBox.classList.toggle("pan-xy", canPanY);
      const pt = cam[activeKey];
      actBox.setAttribute("aria-label",
        tx("framing.framingBoxAcrossDownZoomX", activeName, Math.round(pt[0] * 100), Math.round(pt[1] * 100), Number(pt[2]).toFixed(2)));

      // Draw A-to-B path with ease-spaced dots.
      const sx = ((wFrom[0] + wFrom[2]) / 2) * pw;
      const sy = ((wFrom[1] + wFrom[3]) / 2) * ph;
      const ex = ((wTo[0] + wTo[2]) / 2) * pw;
      const ey = ((wTo[1] + wTo[3]) / 2) * ph;
      const dist = Math.hypot(ex - sx, ey - sy);
      pathSvg.setAttribute("viewBox", `0 0 ${pw} ${ph}`);
      if (dist > pw * 0.005) {
        const stroke = Math.max(2, pw * 0.004);
        const halo = stroke * 2.2;
        const r = Math.max(3, pw * 0.007);
        const ang = Math.atan2(ey - sy, ex - sx);
        const head = Math.max(10, pw * 0.025);
        const a1x = ex - head * Math.cos(ang - 0.5);
        const a1y = ey - head * Math.sin(ang - 0.5);
        const a2x = ex - head * Math.cos(ang + 0.5);
        const a2y = ey - head * Math.sin(ang + 0.5);
        const dots = [1, 2, 3, 4, 5].map((step) => {
          const eVal = eased(step / 6, cam.ease || "ease_in_out", cam.part);
          const dx = sx + (ex - sx) * eVal;
          const dy = sy + (ey - sy) * eVal;
          return `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="${(r + 1.5).toFixed(1)}" fill="var(--stage)"/>`
            + `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="${r.toFixed(1)}" fill="var(--on-stage)"/>`;
        }).join("");
        pathSvg.innerHTML =
          `<line x1="${sx.toFixed(1)}" y1="${sy.toFixed(1)}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke="var(--stage)" stroke-width="${halo.toFixed(1)}" stroke-linecap="round"/>`
          + `<line x1="${sx.toFixed(1)}" y1="${sy.toFixed(1)}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke="var(--on-stage)" stroke-width="${stroke.toFixed(1)}" stroke-linecap="round"/>`
          + `<path d="M${a1x.toFixed(1)} ${a1y.toFixed(1)} L${ex.toFixed(1)} ${ey.toFixed(1)} L${a2x.toFixed(1)} ${a2y.toFixed(1)}" fill="none" stroke="var(--stage)" stroke-width="${halo.toFixed(1)}" stroke-linecap="round" stroke-linejoin="round"/>`
          + `<path d="M${a1x.toFixed(1)} ${a1y.toFixed(1)} L${ex.toFixed(1)} ${ey.toFixed(1)} L${a2x.toFixed(1)} ${a2y.toFixed(1)}" fill="none" stroke="var(--on-stage)" stroke-width="${stroke.toFixed(1)}" stroke-linecap="round" stroke-linejoin="round"/>`
          + dots;
      } else {
        pathSvg.innerHTML = "";
      }

      const px = Math.round(pt[0] * 100);
      const py = Math.round(pt[1] * 100);
      const pz = round2(pt[2]);
      if (document.activeElement !== xInput) { xInput.value = String(px); xField.sync(px); }
      if (document.activeElement !== yInput) { yInput.value = String(py); yField.sync(py); }
      if (document.activeElement !== zInput) { zInput.value = String(pz); zField.sync(pz); }

      const liveDur = getClipDur();
      startInput.max = String(round2(liveDur));
      landInput.max = String(round2(liveDur));
      landInput.placeholder = liveDur.toFixed(1);

      // Live warnings (enlargement, fast move, subject cut).
      const warnNodes = [];
      const mag = cameraEnlargement(cam, pic, outSize);
      if (mag > SOFT_ENLARGEMENT) {
        warnNodes.push(h("p", { class: "notice warn cam-warn" },
          tx("framing.enlargesTheSourceXAboveX", mag.toFixed(1), SOFT_ENLARGEMENT)));
      }
      const spd = cameraSpeed(cam, pic, outSize, liveDur, fps);
      if (spd.mean >= FAST_MOVE) {
        warnNodes.push(h("p", { class: "notice warn cam-warn" },
          tx("framing.fastMoveOfTheFrameWidth", Math.round(spd.mean * 100))));
      }
      const cutFindings = (st.check?.findings || []).filter((f) =>
        f.kind === "subject_cut" && f.track?.kind === "video" && liveClip.i != null && f.track.index === liveClip.i);
      if (cutFindings.length) {
        if (sameCamera(cam, st.clips[liveClip.i]?.camera)) {
          for (const f of cutFindings) {
            const { title, help } = problem(f);
            warnNodes.push(h("p", { class: "notice warn cam-warn" }, h("span", {}, h("b", {}, title), " ", help)));
          }
        } else {
          warnNodes.push(h("p", { class: "hint" }, tx("framing.framingChangedSinceTheLastCheck")));
        }
      }
      warnsBox.replaceChildren(...warnNodes);

      // Keep the selected row's framing summary and section summary in sync live.
      const sumNode = el.script.querySelector(`.passage[data-k="${idx}"] .clip-framing-summary`);
      if (sumNode) sumNode.textContent = tx("ui.framingPrefix") + studio.clips.framingSummaryText(liveClip);
      studio.inspector.drawSectionValues();
    }

    if (img) img.onload = () => refreshFraming();
    refreshFraming();

    return [seg, frameEl, numsRow, h("div", { class: "cam-controls" }, swapBtn, easeSel), timingRow, timingWarn, warnsBox, actionsRow];
  }

  return { clipFrameImage, framingForm, framingTarget, outputDimensions };
}
