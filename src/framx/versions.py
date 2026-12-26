"""Independently editable versions from a saved timeline or a finished movie."""
from concurrent.futures import CancelledError
from contextlib import suppress
import json
from pathlib import Path
import re
import subprocess

from . import auto_frame, delivery, drafts, edit, film, framing, headless, media, origin, render, review, revision, runs, sound, storage, subtitle_tracks, timeline, version_review

PROTECT_MIX = {"version": 1, "preserve": [{"track": "mix"}]}


def _sizes(sizes):
    # Three labelled samples per row, within media.grid's 20-cell limit.
    if not isinstance(sizes, list) or not 1 <= len(sizes) <= 6:
        raise ValueError("Choose one to six output sizes for a comparison sheet.")
    chosen = []
    for raw in sizes:
        size = headless.exact_size(raw) if isinstance(raw, str) else ""
        if not re.fullmatch(r"[1-9]\d{1,4}x[1-9]\d{1,4}", size):
            raise ValueError("Use 9:16, 4:5, 1:1, 16:9 or a size such as 720x1280.")
        if any(int(x) % 2 or int(x) < 16 for x in size.split("x")):
            raise ValueError(f"{size} needs even dimensions of at least 16 pixels.")
        if size in chosen:
            raise ValueError(f"{size} is already in this set. Choose each size once.")
        chosen.append(size)
    return chosen


def _layouts(layouts, sizes):
    if layouts is None:
        return {}
    if not isinstance(layouts, dict):
        raise ValueError("layouts needs a map keyed by requested size.")
    result = {}
    for name, layout in layouts.items():
        key = headless.exact_size(name)
        if key not in sizes or key in result or not isinstance(layout, dict):
            raise ValueError(f"Give one layout per requested size. Check {name}.")
        result[key] = layout
    return result


def _row(result):
    row = {k: result[k] for k in ("output", "size", "frames", "fps", "duration", "captions", "speech_captions", "status", "notes",
                                   "version", "srt", "subtitle_tracks", "reused", "open", "file_limit", "same_audio_packets", "audio_sha256",
                                   "same_srt") if k in result}
    if "media" in result:
        row["bytes"] = result["media"]["bytes"]
    if "comparison" in result:
        row["mix"] = result["comparison"]["verification"]
        row["mix_rules"] = result["comparison"]["rules"]
    if checked := result.get("check"):
        row["check"] = {k: checked[k] for k in ("scope", "read", "frames", "findings", "accepted", "notice", "error") if k in checked}
    return row


def _sheet(rows, cancel, times):
    cells = []
    for r in rows:
        w, h = r["size"]
        delivery.version(Path(r["output"]), r["version"])
        for at in times:
            cells.append((r["output"], at, f"{w}x{h}  {at:.2f} s"))
    return media.grid(cells, cols=len(times), cancel=cancel, row_height=320)


def _manifest(result):
    # This file may travel with the exports. Keep private source paths, the
    # transcript, instructions and review notes out of it.
    rows = []
    for r in result["versions"]:
        entry = {k: r[k] for k in ("size", "frames", "duration", "captions", "speech_captions", "status", "mix", "bytes", "file_limit") if k in r}
        entry.update(file=Path(r["output"]).name, check=r["check"]["scope"])
        if r.get("srt"):
            entry["subtitles"] = Path(r["srt"]).name
        rows.append(entry)
    points = [{k: p[k] for k in ("at", "frame", "reason")} for p in result.get("review_points", [])]
    return {"status": result["status"], "fit": result["fit"], "versions": rows, "review_points": points}


def _write_manifest(result):
    manifest = Path(result["directory"]) / "Delivery.json"
    with manifest.open("x", encoding="utf-8") as f:
        json.dump(_manifest(result), f, ensure_ascii=False, indent=2)
        f.write("\n")
    result["manifest"] = str(manifest)


def _master(src, version, layouts, cancel):
    """Reopen a native edit or start with the pixels and sound of the supplied file.

    Never substitute a flat movie if a native master or any dependency is stale.
    An explicitly adopted change is different. The user chose the external movie.
    """
    if render.has_edit(src):
        if saved := headless._saved(src, version, allow_adopted=True):
            return saved, "timeline"
    if layouts:
        raise ValueError("Per-shot layouts require a saved timeline. Start with fit and a size for a single movie.")
    info = media.probe(src, cancel=cancel)
    if not info["width"] or not info["duration"]:
        raise ValueError("Give a video with a picture and a duration.")
    request = {"video": [{"source": str(src), "in": 0, "out": info["duration"]}],
               "captions": False, "loudness": False}
    if info.get("subtitle_tracks"):
        request = subtitle_tracks.added(request, subtitle_tracks.inside(src, cancel), timeline.normalize(request))
    rec = {"request": request, "timeline": timeline.normalize(request), "mtime": int(version),
           "rendered_at": src.stat().st_mtime, "movie_hash": render._movie_hash(src)}
    return rec, "movie"


def _sync(spec, sizes, src, rec):
    """Replace one unambiguous piece of writing. Keep each named version's own cut, framing and soundtrack."""
    if not isinstance(spec, dict) or set(spec) - {"old", "new", "versions"} or not isinstance(spec.get("versions", {}), dict):
        raise ValueError('Use sync_text={"old":"Day one","new":"Day two","versions":{"9:16":"/path/Phone.mp4"}}.')
    change = [spec.get("old"), spec.get("new")]
    variants = {}
    for key, filename in spec.get("versions", {}).items():
        size = headless.exact_size(key) if isinstance(key, str) else ""
        if size not in sizes or size in variants or not isinstance(filename, str) or not filename:
            raise ValueError("Give one saved movie per requested size in sync_text.versions.")
        path = Path(filename).expanduser().resolve(strict=True)
        saved = headless._saved(path, delivery.version(path))
        if "%dx%d" % tuple(saved["timeline"]["size"]) != size:
            raise ValueError(f"{path.name} has a different size from {size}. Check the saved versions.")
        if (saved["timeline"]["frames"] != rec["timeline"]["frames"] or
                timeline.rate(saved["timeline"]) != timeline.rate(rec["timeline"])):
            raise ValueError(f"{path.name} has different timing. Change it separately with edit_video and replace_text.")
        variants[size] = (path, saved)
    edits = {}
    for path, saved in [(src, rec), *variants.values()]:
        try:
            changed, field = headless._rewrite(saved["request"], change)
        except ValueError as exc:
            raise ValueError(f"Cannot sync {path.name}. {exc}") from exc
        # Allow wrapping to differ. Do not change a title if the expected caption was removed.
        text = {p: t for _, _, p, t in timeline.text_fields(saved["request"])}
        text.update(subtitle_tracks.words(saved["request"]))
        _, track, index, kind, *_ = field.split("/")
        language = saved["request"][track][int(index)]["language"] if track == "subtitle_tracks" else None
        target = (track, kind, language, edit.join(text[field].splitlines()).split())
        if path == src:
            original = target
        elif target != original:
            raise ValueError(f"{path.name} has different wording or a different track at {field}. Review it before syncing.")
        edits[path] = changed
    return variants, edits


def deliver_versions(video, directory, sizes, *, version=None, fit="auto", dry_run=False, check="auto", sync_text=None,
                     layouts=None, max_bytes=None, sidecars="all", preview_times=None, preview=None, report=lambda f, msg: None, cancel=None, by="agent"):
    """Preflight every layout, then publish each independently with its own mix comparison and checks."""
    src = Path(video).expanduser().resolve(strict=True)
    raw = Path(directory).expanduser()
    root = raw.parent.resolve() / raw.name
    if not raw.name or root.exists() or root.is_symlink():
        raise ValueError("Choose a new folder for these versions. Existing files stay untouched.")
    fit = timeline.picture_fit(fit)
    if fit not in timeline.FITS:
        raise ValueError("Choose auto, blur, pad or crop.")
    if check not in ("auto", "media", "full"):
        raise ValueError("Choose auto, media or full checks.")
    if not version and (version is not None or layouts):
        raise ValueError("Use prepare_edit on the saved movie and pass its version for layout overrides.")
    delivery.check_sidecars(sidecars)
    sizes = _sizes(sizes)
    layouts = _layouts(layouts, sizes)
    version = delivery.version(src, version)
    rec, mode = _master(src, version, layouts, cancel)
    variants, edits = {}, {}
    if sync_text is not None:
        if mode != "timeline" or layouts or fit != "auto":
            raise ValueError("Use sync_text with saved edits only, without layouts or a change of fit.")
        variants, edits = _sync(sync_text, sizes, src, rec)
    if preview_times is not None:
        framing.check_times(preview_times, rec["timeline"], len(sizes))
    guards = [(path, saved, headless.revision_guard(path, saved)) for path, saved in [(src, rec), *variants.values()]]

    def guard():
        for path, saved, verify in guards:
            verify()
            if edits and (pending := drafts.pending_movie(saved)):
                raise ValueError(f"{Path(pending).name} has unsaved changes in Studio. Save or review them before syncing.")

    guard()
    renderings = []
    result = {"directory": str(root), "source": str(src), "version": version, "fit": fit,
              "source_mode": mode, "status": "planned", "versions": [], "notes": []}
    if preview_times is not None and preview is None and (dry_run or sidecars != "all"):
        # The caller asked for specific frames but disabled inline images and
        # delivery sidecars. Return the sheet by path without adding a file there.
        def save_sheet(image):
            result["sheet"] = delivery.save_sample(image, ".jpg")

        preview = save_sheet
    if mode == "movie":
        result["notes"] += ["framx has no edit of this movie, so its titles and captions stay in the picture. Check their size and "
                            "the mix comparison.", *origin.notes([src], cancel=cancel)]
        if fit in film.NOTES and any(auto_frame.reshapes(size, rec) for size in sizes):
            result["notes"].append(film.NOTES[fit])
    elif waiting := review.unsaved(rec):
        result["notes"].append(f"The user has unsaved changes to {Path(rec['output']).name} in Studio, last edited {waiting['edited']}. "
                               "These files leave them out. To include them, make a movie with edit_video and unsaved=true, "
                               "then deliver that one.")
    if max_bytes is not None:
        result["max_bytes"] = max_bytes
    if any(c.get("camera") for c in rec["request"]["video"]):
        result["notes"].append("Shots with camera moves keep their own crop. Check both ends of each move.")
    if any(rec["request"].get(key) for key in ("overlays", "caption_file", "subtitles")):
        result["notes"].append("Review overlay positions and any custom subtitles at each size.")
    for i, size in enumerate(sizes):
        media.check_cancel(cancel)
        out = root / f"{src.stem[:64]} {size}.mp4"
        path, saved = variants.get(size, (src, rec))
        if edits and size == "%dx%d" % tuple(saved["timeline"]["size"]):
            request = {**edits[path], "size": size}
        else:
            request = framing.in_size(saved, size, fit, layouts.get(size), cancel)
            if edits:
                request, _ = headless._rewrite(request, [sync_text["old"], sync_text["new"]])
        renderings.append((out, request))
        report(.05 * i / len(sizes), f"Checking layout at {size}")
        plan = delivery.render_edit(request, out, previous=(path, saved), dry_run=True, max_bytes=max_bytes, cancel=cancel, by=by)
        if plan["frames"] != rec["timeline"]["frames"]:
            raise ValueError(f"Reframing to {size} would change the timing. Inspect the original sources.")
        if dry_run:
            result["versions"].append(_row(plan))
    if mode == "timeline" and any(len(request["video"]) > len(rec["request"]["video"]) for _, request in renderings):
        result["notes"].append(film.NOTES[fit])
    guard()
    if dry_run:
        if preview_times is not None:
            image = framing.sheet(renderings, preview_times, rec["timeline"], report, cancel)
            guard()
            preview(image)
            result["preview_times"] = preview_times
            report(1, "Preview ready")
        return result

    if preview_times is not None:
        result["preview_times"] = preview_times
    root.mkdir(parents=True, exist_ok=False)
    try:
        with revision.reference(src) as load_reference:
            return _produce(result, renderings, src, rec, sizes, guard, check, by, cancel, report, sidecars, preview, load_reference,
                            variants)
    except CancelledError:
        if result["versions"] and sidecars == "all":
            result["status"] = "cancelled"
            with suppress(OSError):
                _write_manifest(result)
        raise
    finally:
        # Never delete a finished movie or any file someone added after mkdir.
        if not result["versions"]:
            with suppress(OSError):
                root.rmdir()


def _produce(result, renderings, src, rec, sizes, guard, check, by, cancel, report, sidecars, preview, load_reference, variants):
    root = Path(result["directory"])
    rows = result["versions"]
    plans = []
    result["status"] = "ready" if check == "full" else "decoded"
    # These requests vary only in framing. Measure the original soundtrack
    # once for the set. A native edit continues to use its verified mix.
    source_mix = sound.original_aac(rec["timeline"], cancel=cancel) if result["source_mode"] == "movie" else None
    # An absent stream cannot pass a mix comparison. Verify its absence explicitly.
    for i, (out, request) in enumerate(renderings):
        def progress(frac, text):
            report(.05 + .9 * (i + frac) / len(sizes), f"{request['size']}  {text}")

        try:
            path, saved = variants.get(sizes[i], (src, rec))
            rules = PROTECT_MIX if media.probe(path, cancel=cancel)["audio"] else {"version": 1, "require": [{"op": "no_audio"}]}
            # An independently saved composition can have its own written lines.
            checks = ("subtitles" if saved["timeline"].get("subtitles") else "media") if check == "auto" else check
            made = delivery.render_edit(request, out, previous=(path, saved), rules=rules, guard=guard,
                                        on_plan=lambda n, _: plans.append((request, n)),
                                        source_mix=source_mix, load_reference=load_reference if path == src else None,
                                        max_bytes=result.get("max_bytes"), check=checks, sidecars=sidecars, cancel=cancel, by=by, report=progress)
            rows.append(_row(made))
            if made["status"] == "needs_review":
                result["status"] = "needs_review"
        except CancelledError:
            raise
        except (ValueError, OSError, RuntimeError, LookupError, subprocess.SubprocessError) as exc:
            # The encoder stops with RuntimeError while decoders use CancelledError.
            media.check_cancel(cancel)
            result.update(status="partial" if rows else "error", error=str(exc), pending=sizes[i:])
            break

    if rows:
        media.check_cancel(cancel)
        try:
            report(.96, "Comparing output frames")
            points, reports = version_review.moments(rows, plans[:len(rows)], result.get("preview_times"))
            result["review_points"] = points
            if reports:
                result["finding_points"] = reports
            times = [p["at"] for p in points]
            if sidecars == "all":
                sheet = _sheet(rows, cancel, times)
                link = root / "Comparison.jpg"
                with link.open("xb") as f:
                    f.write(sheet)
                result["sheet"] = str(link)
            elif preview:
                preview(_sheet(rows, cancel, times))
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
            result["notes"].append(f"Comparison sheet unavailable. {exc}")
            if result["status"] != "partial":
                result["status"] = "needs_review"
    if rows and sidecars == "all":
        try:
            _write_manifest(result)
        except OSError as exc:
            result["notes"].append(f"Could not write the delivery list. {exc}")
            if result["status"] != "partial":
                result["status"] = "needs_review"
        # Keep only the most recent set for this master in the local render cache.
        # Never import paths or editing targets from a portable Delivery.json.
        with suppress(OSError):
            storage.write_json(storage.cache_dir() / "deliveries" / f"{runs.uid(src)}.json", result, compact=True)
    report(1, "Finished")
    return result


def summary(result, *, mcp=False):
    lines = [f"{result['status']} {result['directory']}"]
    if result.get("preview_times"):
        label = "Draft frames" if result["status"] == "planned" else "Comparison times"
        lines.append(label + " in seconds " + ", ".join(f"{t:g}" for t in result["preview_times"]))
    elif points := result.get("review_points"):
        lines.append("Compare " + ", ".join(f"{p['at']:.3f} s ({p['reason'].replace('_', ' ')})" for p in points))
    for r in result["versions"]:
        mix = f", audio {r['mix']}" if r.get("mix") else ""
        size = f", {r['bytes']:,} bytes" if "bytes" in r else ""
        output = delivery.chat_link(r["output"]) if mcp and r.get("version") else r["output"]
        lines.append(f"{r['status']} {output} ({r['duration']:.3f} s{size}{mix})")
        if r.get("srt"):
            lines.append(delivery.chat_link(r["srt"]) if mcp else r["srt"])
        if evidence := delivery.continuity_text(r):
            lines.append(evidence)
        if scope := r.get("check", {}).get("scope"):
            lines.append(f"Check scope: {scope}.")
        if scope in ("subtitles", "sound"):
            lines.append(r["check"]["notice"])
        for finding in r.get("check", {}).get("findings") or []:
            if finding.get("detail") not in r["notes"]:
                lines.append(f"  {finding.get('title', 'Review')}  {finding.get('detail', '')}")
        for rule in r.get("mix_rules", []):
            if rule["state"] != "pass":
                lines.append(rule["reason"])
        if error := r.get("check", {}).get("error"):
            lines.append(error)
        lines.extend(r["notes"])
    lines.extend(result["notes"])
    for key in ("sheet", "manifest", "error"):
        if result.get(key):
            lines.append(result[key])
    if result.get("pending"):
        lines.append("Remaining sizes " + ", ".join(result["pending"]))
    if result["status"] != "planned":
        lines.append("Inspect each crop, captions and titles. Decoding alone does not verify composition.")
    return "\n".join(lines)
