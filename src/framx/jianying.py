"""Local interchange for editors that accept plain Jianying draft JSON.

Times in both files are integer microseconds. Round shared endpoints once.
Source files remain external, generated assets travel with the draft. Never
open a desktop library or modify a registered project.
"""
from fractions import Fraction
import json
from pathlib import Path
import time
import uuid
import wave

import numpy as np

from . import sound, timeline


def _id():
    return str(uuid.uuid4()).upper()


def _us(seconds):
    return round(Fraction(str(seconds)) * 1_000_000)


def _span(start, end):
    return {"start": start, "duration": end - start}


def _dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _transform(x=0.0, y=0.0, scale=1.0, alpha=1.0):
    return {"transform": {"x": x, "y": y}, "scale": {"x": scale, "y": scale}, "rotation": 0.0,
            "alpha": alpha, "flip": {"horizontal": False, "vertical": False}}


def _keyframes(rows):
    """A move as one list for each property, from rows of (microseconds from the segment's start, x, y, scale). Straight lines join them."""
    lists = []
    for kind, column in (("PositionX", 1), ("PositionY", 2), ("ScaleX", 3), ("ScaleY", 3)):
        if len({row[column] for row in rows}) > 1:
            lists.append({"id": _id(), "material_id": "", "property_type": f"KFType{kind}", "keyframe_list": [
                {"id": _id(), "curveType": "Line", "graphID": "", "left_control": {"x": 0.0, "y": 0.0},
                 "right_control": {"x": 0.0, "y": 0.0}, "time_offset": row[0], "values": [row[column]]} for row in rows]})
    return lists


def _wave(path, samples):
    # Keep headroom for tracks that cancel one another at the mix bus.
    scale = max(1.0, float(np.abs(samples).max()))
    with wave.open(str(path), "wb") as output:
        output.setparams((2, 3, sound.RATE, len(samples), "NONE", ""))
        for at in range(0, len(samples), sound.RATE):
            pcm = np.rint(samples[at:at + sound.RATE] * (8388607 / scale)).astype("<i4")
            output.writeframesraw(pcm.view("u1").reshape(-1, 4)[:, :3].tobytes())
    return scale


class Draft:
    def __init__(self, name, folder, n, files):
        self.name, self.folder, self.timeline, self.files = name, folder, n, files
        self.uid = _id()
        self.fps = timeline.rate(n)
        self.length = self.frame(n["frames"])
        self.w, self.h = n["size"]
        self.tracks = []
        self.materials = {key: [] for key in ("videos", "texts", "audios", "speeds", "transitions",
                                               "canvases", "effects", "material_animations", "audio_fades")}
        self.by_path = {}
        self.library = []
        self.notes = []

    def frame(self, index):
        return _us(index / self.fps)

    def _media(self, path, kind, duration, width=0, height=0, has_audio=False):
        path = str(Path(path).resolve())
        if path in self.by_path:
            item = self.by_path[path]
            if kind == "photo":
                item["duration"] = max(item["duration"], duration)
            return item
        uid, local, name = _id(), _id(), Path(path).name
        item = {"id": uid, "local_material_id": local, "path": path, "duration": duration}
        if kind == "audio":
            item.update(type="extract_music", name=name, category_name="local", music_id=local, source_platform=0)
            self.materials["audios"].append(item)
        else:
            crop = {corner + "_" + axis: float(side in corner)
                    for corner in ("upper_left", "upper_right", "lower_left", "lower_right")
                    for axis, side in (("x", "right"), ("y", "lower"))}
            item.update(type=kind, material_name=name, width=width, height=height, has_audio=bool(has_audio),
                        crop=crop, crop_ratio="free", crop_scale=1.0, category_name="local")
            self.materials["videos"].append(item)
        self.by_path[path] = item
        self.library.append({"id": local, "metetype": kind, "file_Path": path, "extra_info": name,
                             "duration": duration, "width": width, "height": height,
                             "type": 0, "roughcut_time_range": _span(0, duration)})
        return item

    def _place(self, kind, label, material, start, end, source=None, speed=1, frame=None, volume=0.0,
               reverse=False, keys=()):
        start, end = max(start, 0), min(end, self.length)
        if end <= start:
            return
        target = _span(start, end)
        segment = {"id": _id(), "material_id": material["id"], "target_timerange": target,
                   "source_timerange": source, "speed": float(speed), "volume": float(volume),
                   "last_nonzero_volume": float(volume or 1), "reverse": bool(reverse), "visible": True,
                   "extra_material_refs": [], "common_keyframes": list(keys), "keyframe_refs": []}
        if frame is not None:
            segment["clip"] = frame
        if kind != "text":
            rate = {"type": "speed", "id": _id(), "speed": float(speed), "mode": 0, "curve_speed": None}
            self.materials["speeds"].append(rate)
            segment["extra_material_refs"].append(rate["id"])
        # Overlapping cues, split edits and layered sound must not overwrite one another.
        for track in self.tracks:
            if track["type"] != kind or track["name"] != label:
                continue
            last = track["segments"][-1]["target_timerange"]
            if last["start"] + last["duration"] <= start:
                track["segments"].append(segment)
                return
        self.tracks.append({"id": _id(), "type": kind, "name": label, "attribute": 0,
                            "flag": 0, "is_default_name": False, "segments": [segment]})

    def audio(self, role, at, samples):
        directory = self.folder / "Resources"
        directory.mkdir(exist_ok=True)
        path = directory / f"{len(self.materials['audios']) + 1:03d} {role}.wav"
        scale = _wave(path, samples)
        start = _us(Fraction(at, sound.RATE))
        end = _us(Fraction(at + len(samples), sound.RATE))
        audio = self._media(path, "audio", _us(Fraction(len(samples), sound.RATE)))
        self._place("audio", role, audio, start, end, _span(0, audio["duration"]), volume=scale)

    def _video(self, name, path, first, end, offset=0, speed=1, reverse=False, *, picture=None, begin=0, block=None):
        """A picture on its track. `picture` is the shot or overlay that says where it lies, from its frame `begin` on."""
        from .export import poses
        info, frame, keys = self.files(path), _transform(), []
        if picture:
            layer = picture["kind"] == "media"
            rows = poses(picture, self.timeline, range(begin, begin + end - first), info, first - begin if layer else 0, block)
            rows = [(self.frame(first + k - begin) - self.frame(first), 2 * x / self.w, 2 * y / self.h, scale) for k, scale, x, y in rows]
            frame = _transform(*rows[0][1:], picture["opacity"] if layer else 1)
            keys = _keyframes(rows)
        start, stop = self.frame(first), self.frame(end)
        source_at = _us(offset)
        need = _us((end - first) / self.fps * Fraction(str(speed)))
        still = info["still"]
        length = max(need, 3_000_000) if still else _us(info.get("duration", info["length"]))
        if not still and source_at + need > length:
            # A cut that ends between source frames may round up by part of a frame.
            # A longer hold needs a new freeze in the receiving editor.
            if source_at + need - length > self.frame(1):
                self.notes.append(f"Check the held tail of {Path(path).name}. The source ends before its slot.")
            need = length - source_at
            if need <= 0:
                raise ValueError(f"Cannot export {Path(path).name} beyond its last frame.")
        item = self._media(path, "photo" if still else "video", length, info["width"], info["height"], info.get("audio"))
        self._place("video", name, item, start, stop, _span(source_at, source_at + need), speed, frame, reverse=reverse, keys=keys)

    def _text(self, label, text, start, end, position="bottom", color="#FFFFFF", bold=True):
        if not text or end <= start:
            return
        x, y = 0, 0
        if isinstance(position, (list, tuple)):
            x, y = 2 * position[0] - 1, 1 - 2 * position[1]
        else:
            if "left" in position or "right" in position:
                x = -0.6 if "left" in position else 0.6
            if "top" in position or "bottom" in position:
                y = 0.75 if "top" in position else -0.75
        # Text style ranges count UTF-16 units in the desktop editor.
        size = 7.0 if label == "Subtitles" else 10.0
        raw = color.removeprefix("#")
        rgb = [int(raw[k:k + 2], 16) / 255 for k in range(0, 6, 2)]
        style = {"range": [0, len(text.encode("utf-16-le")) // 2], "size": size, "bold": bool(bold),
                 "fill": {"content": {"solid": {"color": rgb, "alpha": 1.0}}}}
        item = {"type": "text", "id": _id(), "content": _dump({"text": text, "styles": [style]}),
                "font_size": size, "alignment": 1, "text_color": color, "text_alpha": 1.0, "line_spacing": 0.02,
                "check_flag": 7, "letter_spacing": 0, "typesetting": 0, "line_max_width": 0.88}
        self.materials["texts"].append(item)
        self._place("text", label, item, start, end, frame=_transform(x, y))

    def finish(self, items, stills, lines, rec, ai_files, shots, block=None):
        from .export import cut_away, having, passes
        for k, item in enumerate(items):
            c, first = item["c"], item["at"]
            path = str(stills[k]) if k in stills else c.get("source") or c["image"]
            offset = item.get("in", 0)
            if c.get("reverse"):
                offset = max(0, Fraction(str(c["out"])) - (item["frames"] + item["fade"]) / self.fps * item["speed"])
            drawn = c["kind"] in ("title", "color") or c.get("motion")  # framx drew the whole frame
            self._video("Picture", path, first, first + item["frames"], offset, item.get("speed", 1),
                        c.get("reverse"), picture=None if drawn else c, begin=item["fade"], block=block)
        n = self.timeline
        for k, o in enumerate(n["overlays"], 1):
            first, end = (min(f, n["frames"]) for f in timeline.overlay_frames(o, self.fps))
            if first >= end:
                continue
            if o["kind"] == "text":
                self._text("Titles", o["text"], self.frame(first), self.frame(end), o["position"], o["color"], o["bold"])
            elif o["kind"] == "media":
                for a, b in passes(o, first, end, self.files, self.fps):
                    if b > a:
                        self._video(f"Overlay {k}", o["path"], a, b, o.get("in", 0), o.get("speed", 1), picture=o, begin=a - first, block=block)
            else:
                self.notes.append(f"Overlay {k} is a waveform. Rebuild it from the audio.")
        for s, e, text in lines:
            self._text("Subtitles", text, _us(s), min(_us(e), self.length))

        if any(c.get("transition") for c in n["video"]):
            self.notes.append("Transitions become cuts at their midpoints. Audio keeps its crossfades.")
        if any(c.get("motion") for c in n["video"]) or stills:
            self.notes.append("Cards and held frames use rendered media. Edit their contents in framx.")
        if any(c.get("stabilize") or c.get("filters") or c.get("look") or c.get("reverse") or c.get("background") == "blur" for c in n["video"]) \
                or n.get("filters"):
            self.notes.append("Check reverse playback. Recreate stabilization, colour, filters and blurred backgrounds.")
        if any(track["common_keyframes"] for tracks in self.tracks for track in tracks["segments"]):
            self.notes.append("Moves of a picture are keyframes for its position and scale. Check them against the movie.")
        if beside := cut_away(n):
            self.notes.append(f"The movie shows a part of the picture in {', '.join(beside)}. Crop the rest away.")
        if n["overlays"] or lines or n.get("caption_file"):
            self.notes.append("Check text size, placement and stacking. Styling, masks and layer animation are approximate.")
        if n.get("subtitle_tracks"):
            self.notes.append("Subtitle tracks viewers switch on are left out. The other project format saves them as .srt files.")
        if having(n, "hide"):
            self.notes.append("WARNING: faces and areas blurred in framx can be seen in this draft. Blur them there before you share it.")
        if drawn := having(n, "smooth"):
            self.notes.append(f"Turn on smooth slow motion for {', '.join(drawn)}. The draft repeats pictures there.")
        if self.materials["audios"]:
            self.notes.append("Video sound is muted. Separate WAV tracks include fades, ducking and mastering."
                              + (" Cleaned dialogue shares a single track." if n.get("voice_clean") else ""))
        if rec.get("outside"):
            self.notes.append("Changes made outside framx are absent from this draft.")
        if shots:
            self.notes.append("The draft uses the current takes. Keep the framx record for shot and version history.")
        if ai_files:
            self.notes.append("Generated media includes " + ", ".join(ai_files) + ".")
        return self._save()

    def _save(self):
        kinds = ("video", "text", "audio")
        self.tracks.sort(key=lambda t: kinds.index(t["type"]))
        for i, track in enumerate(self.tracks):
            for row in track["segments"]:
                row["render_index"] = i
                row["track_render_index"] = i
        now = time.time_ns() // 1000
        data = {"id": self.uid, "name": self.name, "duration": self.length, "fps": float(self.fps),
                "canvas_config": {"width": self.w, "height": self.h, "ratio": "original"},
                "materials": self.materials, "tracks": self.tracks, "version": 360000,
                "create_time": now, "update_time": now, "config": {"maintrack_adsorb": True},
                "color_space": 0, "keyframes": {}, "relationships": [], "render_index_track_mode_on": True}
        meta = {"draft_id": self.uid, "draft_name": self.name, "draft_fold_path": str(self.folder),
                "draft_root_path": str(self.folder.parent), "draft_materials": [{"type": 0, "value": self.library}],
                "draft_type": "", "draft_cover": "", "tm_duration": self.length, "tm_draft_create": now,
                "tm_draft_modified": now, "tm_draft_removed": 0, "draft_removable_storage_device": ""}
        content = self.folder / "draft_content.json"
        info = self.folder / "draft_meta_info.json"
        content.write_text(_dump(data), encoding="utf-8")
        info.write_text(_dump(meta), encoding="utf-8")
        return {"folder": str(self.folder), "draft_content": str(content), "draft_meta_info": str(info),
                "notes": self.notes, **{k: sum(t["type"] == k for t in self.tracks) for k in kinds}}
