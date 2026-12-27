"""Publish a new, editable movie only after its picture and audio streams can be decoded."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import quote

from .sample_files import save_sample as save_sample
from . import (capcheck, captioning, checks, crop_checks, file_size, hand_edits, media, ocr, partial, render, revision, saved_comparison,
               sound_checks, storage, subtitle_tracks, timeline, timeline_diff)


def chat_link(path):
    """Ready-to-copy local link. The structured result keeps the unescaped filesystem path."""
    name = Path(path).name
    label = name if all(ch.isalnum() or ch in ".-_ " for ch in name) else Path(name).suffix[1:].upper()
    target = "".join(ch if ch.isalnum() else quote(ch) for ch in str(path))
    return f"[{label}]({target})"


def version(path, expected=None):
    version = str(path.stat().st_mtime_ns)
    if expected is not None and str(expected) != version:
        raise ValueError(f"{path.name} changed. Run prepare_edit again and use the new version.")
    return version


def samples(spans, duration, bookends=False):
    """Up to nine pictures spread over actual cuts. Include a look at the opening and closing frames."""
    if not spans:
        return []
    mid = [(a+b)/2 for a, b in spans]
    if bookends or len(mid) == 1:
        mid = [spans[0][0] + min(0.1, (spans[0][1]-spans[0][0])/4), *mid,
               spans[-1][1] - min(0.1, (spans[-1][1]-spans[-1][0])/4)]
    if len(mid) > 9:
        mid = [mid[round((len(mid)-1)*i/8)] for i in range(9)]
    return sorted(set(round(max(0, min(t, duration)), 3) for t in mid))


def review_times(n, spans, titles):
    """Show the changed words and the first unlabelled frame as well as shot interiors."""
    fps = float(timeline.rate(n))
    times = samples(spans, n["duration"], True)
    extra = []
    for title in titles[:3]:
        a, b = captioning.text_frames(title["start"], title["end"], timeline.rate(n))
        extra.extend([a-1, a, (a+b)//2, b-1, b])
    for layer in n["overlays"]:
        if layer["kind"] == "media" and not layer["still"]:
            a, b = timeline.overlay_frames(layer, timeline.rate(n))
            extra.extend([a-1, a, b-1, b, (a+b)//2])
    if any(c.get("motion") for c in n["video"]):
        extra += [round(fps * t) for t in (.38, .9)]
    # If a title or insert exposes the actual first or last frame, show
    # that instead of a second, near-identical bookend. Never remove a
    # shot interior or the two frames on either side of an edit.
    if extra and spans and not any(o.get("fade") for o in n["overlays"]):
        for k, span, i in [(0, spans[0], 0), (n["frames"]-1, spans[-1], -1)]:
            if k in extra and span[1]-span[0] >= .4 and len(times) > 1:
                times[i] = round((k + .25)/fps, 4)
    for k in extra:
        value = round((k + .25)/fps, 4)
        if 0 <= k < n["frames"] and len(times) < 12 and all(int(t*fps) != k for t in times):
            times.append(value)
    return sorted(times)


def editable(n, request, title_points=()):
    """The same operations should be visible when exporting and when reopening a cut."""
    from . import recut
    from .panels import detect

    state = {"video_slots": len(n["video"]), "text_fields": sum(1 for _ in timeline.text_fields(request)),
             "can_recut": recut.can_recut(n, request), "can_order": recut.can_order(n, request),
             "title_edit_points": list(title_points)}
    if view := detect(request):
        state["panels"] = view
    return state


def movie_path(output):
    """Resolve directory aliases, never follow a symlink at a destination."""
    raw = Path(output).expanduser()
    return raw.parent.resolve() / raw.name


def destination(output):
    out = movie_path(output)
    if out.suffix.lower() not in (".mp4", ".mov", ".m4v"):
        raise ValueError("Give a new .mp4, .mov or .m4v output path. A .wav, .flac, .m4a or .mp3 file needs remove_silence, "
                         'voice_clean or remove="fillers".')
    for path in (out, out.with_suffix(".words.json"), out.with_suffix(".srt")):
        if path.exists() or path.is_symlink():
            raise ValueError(f"{path} already exists. Choose a new output name for this edit.")
    return out


def _verified_media(movie, n, cancel, comparison=None):
    info = media.probe(movie, cancel=cancel)
    if problem := render.unlike(info, n, movie.name):
        raise RuntimeError(problem)
    if comparison is not None:
        # compare already read this exact candidate with -xerror, checked timestamps, counted the
        # frames and read stereo samples. It decoded every frame that is not a copy of an earlier
        # export's. Never decode a third time for a count.
        data = comparison["candidate"]
        if (Path(data["path"]) != movie.resolve() or data["frames"] != n["frames"]
                or bool(data.get("samples")) != info["audio"]):
            raise RuntimeError("Comparison did not verify the expected picture and sound. No movie saved.")
        return {**info, "frames": data["frames"], "bytes": movie.stat().st_size}
    return _decode(movie, n, cancel, info)


def _decode(movie, n, cancel, info):
    result = media.capture([media.ffmpeg(), "-nostdin", "-v", "error", "-xerror", "-progress", "pipe:1",
                            "-i", str(movie), "-map", "0:v:0", "-map", "0:a?", "-fps_mode", "passthrough",
                            "-f", "null", "-"], cancel=cancel, text=True)
    counts = re.findall(r"^frame=(\d+)", result.stdout, re.M)
    if result.returncode or not counts or int(counts[-1]) != n["frames"]:
        got = counts[-1] if counts else 0
        raise RuntimeError(f"Could not verify the delivered frames ({got} of {n['frames']}). {result.stderr[-300:]}")
    return {**info, "frames": int(counts[-1]), "bytes": movie.stat().st_size}


def check_sidecars(value):
    if value not in ("all", "srt", "none"):
        raise ValueError("sidecars must be all, srt or none.")
    return value


def _publish(movie, out, record, result, previous, diff, edits, sidecars):
    words = movie.with_suffix(".words.json")
    files = []
    if sidecars == "all":
        data = json.loads(words.read_text())
        storage.write_json(words, {**data, "output": str(out)})
        files.append(words)
    subtitles = bool(result["srt"] and sidecars != "none")
    if subtitles:
        files.append(movie.with_suffix(".srt"))
    files.append(movie)
    saved = json.loads(record.read_text())
    created = []
    try:
        for src in files:
            target = out.parent / src.name
            storage.link(src, target)
            created.append((target, target.stat()))
        saved.update(output=str(out), mtime=out.stat().st_mtime_ns)
        if previous:
            saved["revision"] = saved_comparison.save(previous, saved, movie, diff, edits)
            saved["first_version"] = previous[1].get("first_version") or str(previous[0])
        render.save_record(render.record_path(out), saved)
    except BaseException:
        for target, stat in reversed(created):
            if target.is_file() and os.path.samestat(target.stat(), stat):
                target.unlink()
        raise
    return {"version": str(saved["mtime"]), "srt": str(out.with_suffix(".srt")) if subtitles else None,
            "words": {**result["words"], "path": str(out.with_suffix(".words.json"))} if sidecars == "all" else None,
            "open": _command("review", out)}


def _command(*args):
    prefix = [f"{name}={shlex.quote(path)}" for name, path in storage.library_overrides().items()]
    return " ".join([*prefix, shlex.join(["framx", *map(str, args)])])


def _audio_hash(path, cancel, span=None):
    """Hash encoded packets independently of container layout. The decoded comparison checks timing."""
    start, seconds = span or (0, None)
    cmd = [media.ffmpeg(), "-nostdin", "-v", "error", *(["-ss", f"{start:.6f}"] if start else []), "-i", str(path),
           "-map", "0:a:0", "-c", "copy", *(["-t", f"{seconds:.6f}"] if seconds else []),
           "-f", "hash", "-hash", "sha256", "-"]
    r = media.capture(cmd, text=True, cancel=cancel)
    digest = re.fullmatch(r"SHA256=([a-fA-F0-9]{64})", r.stdout.strip())
    if not r.returncode and digest:
        return digest[1]


def _continuity(base, movie, audio, subtitles, cancel, span=None):
    """Compare encoded sound with the base, or with the range of it that a trim copied."""
    evidence = {}
    if audio:
        a, b = _audio_hash(base, cancel, span), _audio_hash(movie, cancel)
        if a and b:
            evidence["same_audio_packets"] = a == b
            if a == b:
                evidence["audio_sha256"] = b
    if subtitles:
        before = base.with_suffix(".srt")
        if before.is_file() and not before.is_symlink():
            try:
                evidence["same_srt"] = render._movie_hash(before) == render._movie_hash(movie.with_suffix(".srt"))
            except OSError:
                pass
    return evidence


def continuity_text(row):
    text = []
    if row.get("same_audio_packets"):
        text.append("Encoded audio matches the base byte for byte (SHA-256).")
    if row.get("same_srt"):
        text.append("SRT matches the base byte for byte.")
    if row.get("same_video_packets"):
        text.append("Video packets and frame times match the original (SHA-256).")
    elif row.get("reused") in ("picture", "streams"):
        text.append("Picture copied without re-encoding.")
    if copied := row.get("copied_frames"):
        intervals = ", ".join(f"{a} through {b-1}" for a, b in row.get("copied_ranges", [copied]))
        text.append(f"Original picture copied for frames {intervals}. Checksums match.")
    return " ".join(text)


def _full_check(out, version, report, cancel):
    try:
        checked = capcheck.check_video(out, use_cloud=False, report=report, expected_version=version, cancel=cancel)
        checks.numbered(out, checked)
        return {"scope": "full", **{k: checked.get(k) for k in ("findings", "accepted", "notice", "measurements", "note")}}
    except (OSError, LookupError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        # The movie has already been published. Let the caller retry the check without another render.
        return {"scope": "incomplete", "error": str(exc), "retry": _command("check", out, "--no-cloud")}


def render_edit(request, out, *, previous=None, rules=None, check="media", dry_run=False, max_duration=None, max_bytes=None,
                guard=lambda: None, sidecars="all", source_mix=None, excerpt=None, require_subtitles=False, on_plan=None,
                report=lambda frac, msg: None, cancel=None, by="agent", load_reference=None, written=False, applied=None,
                typed_subtitles=None):
    """Render, verify and publish one edit. `written` marks a request the agent wrote out instead of reopening, and
    `applied` are the settings in it that come from the user's profile."""
    applied = applied or {}
    out = destination(out)
    check_sidecars(sidecars)
    request = subtitle_tracks.imported(request)
    limit = {"max_bytes": file_size.validate(max_bytes)} if max_bytes is not None else None
    if not dry_run:
        out.parent.mkdir(exist_ok=True, parents=True)
    # A private record also isolates render's word-map side effect during a planning call.
    guard()
    lost = None

    def check_plan(n, captioned):
        nonlocal lost
        if on_plan is not None:
            on_plan(n, captioned)
        if written and previous:
            lost = hand_edits.conflict(previous[1], request, n)
            if lost and not dry_run:
                changes = "\n".join(timeline_diff.as_text(lost["edits"]))
                raise ValueError(f"This timeline undoes changes saved in Studio to {previous[0].name}.\n{changes}\n"
                                 "Use the current movie as video and ask for only the new change, or use replace on its "
                                 "current version to change a field deliberately. No movie was published.")

    with TemporaryDirectory(prefix=".framx-", dir=None if dry_run else out.parent) as folder, ThreadPoolExecutor(max_workers=1) as pool:
        movie = Path(folder) / out.name
        record = Path(folder) / "render.json"
        # On the first written-caption export build the local reader while encoding. No worker on a warm cache.
        reader = None
        if (not dry_run and check == "subtitles" and isinstance(request.get("subtitles"), list)
                and 0 < len(request["subtitles"]) <= 240 and not request.get("captions")
                and isinstance(style := request.get("caption_style") or {}, dict) and style.get("preset") != "word-pop"
                and not media.swift_binary("ocr.swift", "ocr").exists()):
            reader = pool.submit(ocr.ocr_tool, cancel)
        r = render.render_timeline(request, movie, dry_run=dry_run, private_record=record, reuse_from=previous, by=by, source_mix=source_mix,
                                   typed_subtitles=typed_subtitles,
                                   use_defaults=False, max_duration=max_duration, file_limit=limit,
                                   require_subtitles=require_subtitles, on_plan=check_plan, excerpt=excerpt,
                                   report=lambda f, s: report(0.65*f, s), cancel=cancel)
        n = r["timeline"]
        spans = timeline.times(n)
        # Use the verified video frame clock. FFmpeg's container banner rounds to
        # hundredths of a second. Keep that independent reading under media.
        result = {"output": str(out), "status": "planned", "duration": n["duration"], "frames": n["frames"],
                  "spans": [[round(a, 6), round(b, 6)] for a, b in spans],
                  "size": [r["width"], r["height"]], "fps": n["fps"], "captions": r["captions"],
                  "speech_captions": r["speech_captions"],
                  "cuts": [[c["in"], c["out"]] for c in n["video"] if c["kind"] == "clip"],
                  "applied": applied, "notes": r["notes"] + r["clipped"] + r["widened"] + r["camera"] + r.get("story", [])}
        edits = timeline_diff.changes(previous[1], {"request": request, "timeline": n, "corrected": r["corrected"]}) if previous else []
        if previous:
            result.update(timeline_diff.listed(edits))
        if written and not previous:
            lost = hand_edits.lost(request, n)
        if lost:
            result["hand_edits"] = lost
        inserts = [{"path": f"/overlays/{i}", "source": o["path"], "in": o["in"],
                    "mute": o["mute"], "start": o["start"], "end": o["end"],
                    "frames": list(timeline.overlay_frames(o, timeline.rate(n)))}
                   for i, o in enumerate(n["overlays"])
                   if o["kind"] == "media" and not o["still"] and o.get("path")]
        if inserts:
            result["inserts"] = inserts
        if tracks := n.get("subtitle_tracks"):
            result["subtitle_tracks"] = subtitle_tracks.summary(tracks)
            known = previous and previous[1]["timeline"].get("subtitle_tracks") or []
            for asked, track in zip(filter(None, request["subtitle_tracks"]), tracks):
                every, left = len(asked.get("lines") or []), len(track["lines"])
                if left < every and not any(t["language"] == track["language"] and len(t["lines"]) == left for t in known):
                    result["notes"].append(f"{every - left} of {every} {track['language']} subtitle lines are outside this cut.")
        titles = [{"path": f"/overlays/{i}", **{k: o[k] for k in ("text", "position", "start", "end")}}
                  for i, o in enumerate(n["overlays"]) if o["kind"] == "text"]
        if titles:
            for title in titles:
                a, b = captioning.text_frames(title["start"], title["end"], timeline.rate(n))
                title["frames"] = [a, min(b, n["frames"])]
            result["titles"] = titles
        safe = [i for i, c in enumerate(n["video"]) if c.get("caption_safe")]
        if safe and r["captions"] and all(c.get("caption_safe") == "lower_third" for c in n["video"]):
            result["notes"].append("Checked for a caption band above existing lower thirds at shot midpoints. "
                                   "Inspect the text through each shot.")
        elif safe and r["captions"]:
            result["notes"].append(f"Room reserved above captions for graphics in video slots {safe} (zero-based). "
                                   "For phone sizes, auto fit enlarges slides by trimming verified empty margins.")
        if limit:
            result["file_limit"] = limit
            if dry_run:
                result["notes"].append("Final byte size and any quality loss can only be checked after encoding.")
            elif r["reused"] == "movie":
                result["notes"].append("The previous MP4 already fits the limit. Copied it without re-encoding.")
            elif "video_kbps" in limit:
                result["notes"].append("Re-encoded the picture to fit the byte limit. Inspect fine detail, motion and text.")
        elif not dry_run and r["reused"] == "movie":
            result["notes"].append("Saved a byte-identical MP4 with its own editable timeline.")
        if request.get("captions") is True and "captions" not in applied and not r["speech_captions"]:
            raise ValueError("No captions were found for the selected speech. They follow clips that play their own sound, "
                             'audio tracks with "role": "voice" and pictures that talk on screen. Check the transcript, the '
                             "range and the role.")
        if dry_run:
            layouts = [{"slot": i, "style": c["motion"]["style"], "rows": c["motion_rows"]}
                       for i, c in enumerate(n["video"]) if c.get("motion_rows")]
            if layouts:
                result["motion_layout"] = layouts
            if "caption_layout" in r:
                result["caption_layout"] = r["caption_layout"]
            guard()
            return result
        report(0.66, "Decoding the exported picture and audio")
        diff, same = None, ([], None)
        if previous:
            kept = timeline_diff.aligned(previous[1]["timeline"], n)
            if not load_reference:
                same = partial.unchanged(previous[0], movie, n, kept, cancel)
            diff = revision.compare(previous[0], movie, rules, lambda f, s: report(0.7+0.1*f, s), cancel,
                                    load_reference=load_reference, spans=kept, same=same)
        result.update(media=_verified_media(movie, n, cancel, diff), reused=r["reused"],
                      frame_times=review_times(n, spans, titles))
        # Some MCP clients show only text. Keep enough timing evidence there to
        # inspect a short delivery without opening a sidecar or decoding twice.
        if r["srt"]:
            with movie.with_suffix(".srt").open() as f:
                result["caption_sample"] = f.read(1300).strip()
        if any(c["kind"] == "clip" and not c["mute"] and abs(c["speed"] - 1) > 1e-6 for c in n["video"]):
            result["audio_tempo_filter"] = "atempo"
        result["editable"] = editable(n, request, r.get("title_edit_points", []))
        for key in ("copied_frames", "copied_ranges", "same_video_packets"):
            if r.get(key):
                result[key] = r[key]
        if r.get("sound"):
            result["audio"] = {k: r["sound"][k] for k in ("loudness", "peak", "change", "limited", "target") if k in r["sound"]}
        if limit and result["media"]["bytes"] > max_bytes:
            raise ValueError(f"Movie exceeds the {max_bytes:,} byte limit. No movie was published.")
        if max_duration is not None and result["media"]["duration"] > max_duration + 1e-9:
            raise ValueError(f"The exported streams run {result['media']['duration']:.3f} s, over the "
                             f"{max_duration:g} s limit. Shorten the cut by a frame. No movie was published.")
        copied = r.get("copied_span")
        if (source_mix or copied) and not previous:
            original = source_mix[0] if source_mix else n["video"][0]["source"]
            result.update(_continuity(original, movie, result["media"]["audio"], False, cancel, copied))
        if previous:
            result["comparison"] = saved_comparison.summary(diff)
            audio = diff["base"].get("audio") and diff["candidate"].get("audio")
            result.update(_continuity(previous[0], movie, audio, r["srt"] and sidecars != "none", cancel, copied))
        media.check_cancel(cancel)
        guard()
        destination(out)
        result.update(_publish(movie, out, record, r, previous, diff, edits, sidecars))
    result.update(status="decoded", check={"scope": "media", "notice": "Streams decoded. Speech and composition unchecked."})
    issues = []
    if check != "full" and r["reused"] not in ("picture", "movie"):
        try:
            issues += capcheck.faces_left(out, n, r.get("copied_ranges") or (), cancel)
        except (OSError, ValueError, RuntimeError) as exc:
            media.check_cancel(cancel)
            result["check"]["notice"] += f" framx could not look for faces that still show. {exc}"
    if check in ("source", "subtitles"):
        report(.8, "Checking the encoded sound" if check == "source" else "Checking each written subtitle on the encoded picture")
        issues += r.get("timeline_findings") or []
        try:
            if reader:
                reader.result()
            light = (sound_checks.source_match(out, n, cancel) if check == "source" else
                     capcheck.verify_written(out, result["version"], cancel, same[0])) or sound_checks.sound_check(out, n, cancel)
            if light:
                result["check"] = light
                issues += light.get("findings", [])
            issues += crop_checks.camera_problems(n, cancel)
        except (OSError, LookupError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            media.check_cancel(cancel)
            result["check"]["notice"] += f" The rest of the default check could not finish. {exc}"
    if issues:
        result["check"]["findings"] = issues
        result["status"] = "needs_review"
        # Entering between bars is still worth reporting, even when the
        # exact requested cut is verified against the song.
        if all(item["kind"] == "music_off_bar" for item in issues):
            result["check"]["notice"] += " Music starts or stops between bars. Keep exact timing when requested and flag the cut."
    if result["check"]["scope"] != "source" and result["media"]["audio"] and not result.get("same_audio_packets"):
        try:
            if runs := sound_checks.clip_evidence(out, n, cancel):
                result["clip_audio"] = runs
        except (OSError, LookupError, ValueError, RuntimeError, subprocess.SubprocessError):
            media.check_cancel(cancel)
    if check == "full":
        checked = _full_check(out, result["version"], lambda f, s: report(0.8+0.2*f, s), cancel)
        result.update(check=checked, status="needs_review" if checked.get("error") or checked.get("findings") else "ready")
    if result.get("comparison", {}).get("verification") in ("unknown", "fail") or r["clipped"] or lost:
        result["status"] = "needs_review"
    version(out, result["version"])
    report(1, "Finished")
    return result
