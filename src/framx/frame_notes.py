"""Resolve versioned review points on the finished movie's clock, including overlapping shots."""
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from . import captioning, media, timeline


def _text_ranges(request, n, rate, overlays):
    """Map output frames to original paths even when subtitles were sorted or the request was paged."""
    for track, i, path, text in timeline.text_fields(request):
        if track == "caption_words":
            row = n[track][i]
            span = captioning.subtitle_frames(row["s"], row["e"], rate)
        elif track == "subtitles":
            row = request[track][i]
            span = captioning.subtitle_frames(float(row["start"]), float(row["end"]), rate)
        elif track == "overlays":
            if i >= len(overlays):
                continue
            span = overlays[i]
        else:
            if i >= len(n["video"]) or n["video"][i]["kind"] != "title":
                continue
            clip = n["video"][i]
            a, b = clip["start"], clip["start"] + clip["frames"]
            # Motion titles are video frames. Plain cards use the subtitle script.
            span = (a, b) if clip.get("motion") else captioning.text_frames(float(a / rate), float(b / rate), rate)
        yield span, path, text


def resolve(marks, record):
    if not isinstance(marks, dict) or set(marks) != {"version", "frames"}:
        raise ValueError('Use marks with the saved version string and frames, e.g. {"version":"…","frames":[{"frame":15}]}.')
    if record.get("outside") or marks["version"] != str(record["mtime"]):
        raise ValueError("The saved edit changed. Select the frames again.")
    frames = marks["frames"]
    if not isinstance(frames, list) or not 1 <= len(frames) <= 8:
        raise ValueError("Select 1 to 8 frames.")
    n = record["timeline"]
    rate = timeline.rate(n)
    overlays = [captioning.text_frames(o["start"], o["end"], rate) if o["kind"] == "text" else timeline.overlay_frames(o, rate)
                for o in n["overlays"]]
    fields = list(_text_ranges(record.get("request") or {}, n, rate, overlays))
    resolved = []
    for item in frames:
        if not isinstance(item, dict) or set(item) - {"frame", "point"}:
            raise ValueError("Use a frame number and an optional point.")
        frame = item.get("frame")
        if type(frame) is not int or not 0 <= frame < n["frames"]:
            raise ValueError(f'Select an output frame from 0 to {n["frames"]-1}.')
        row = {"frame": frame, "time": float(frame / rate),
               "video": [i for i, v in enumerate(n["video"]) if v["start"] <= frame < v["start"]+v["frames"]],
               "overlays": [i for i, (a, b) in enumerate(overlays) if a <= frame < b]}
        # Return whole values. Leave long copy and very dense layers to the full timeline.
        text = {}
        for (a, b), path, value in fields:
            if a <= frame < b and isinstance(value, str) and value.strip() and len(value) <= 512:
                text[path] = value
                if len(text) == 16:
                    break
        if text:
            row["editable_text"] = text
        if "point" in item:
            point = item["point"]
            if not (isinstance(point, list) and len(point) == 2
                    and all(type(v) in (int, float) and 0 <= v <= 1 for v in point)):
                raise ValueError("A point needs [x,y] between 0 and 1 from the top left.")
            row["point"] = point
        resolved.append(row)
    return {"fps": str(rate), "frames": resolved}


def sheet(result, cancel=None):
    """Keep labels clear of the picture and leave the selected pixel visible."""
    frames = result["marks"]["frames"]
    meta = result["media"]
    cols = min(2, len(frames))
    side = 960 if len(frames) == 1 else 640 if len(frames) <= 4 else 480
    scale = side / max(meta["width"], meta["height"])
    w, h = (max(2, round(meta[k]*scale/2)*2) for k in ("width", "height"))
    stride = max(196, w) + 4
    canvas = Image.new("RGB", (stride*cols, (h+32)*((len(frames)+cols-1)//cols)), "#151619")
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.truetype(media.FONT, 15)
    for i, row in enumerate(frames):
        x, y = i % cols * stride, i // cols * (h+32)
        label = f'{i+1}   Frame {row["frame"]}    {row["time"]:.3f} s'
        draw.text((x+5, y+6), label, fill="white", font=font)
        pixels = media.output_frame(result["video"], row["frame"], result["marks"]["fps"], w, h, meta["hdr"], cancel=cancel)
        image = Image.fromarray(pixels)
        if "point" in row:
            px, py = (round(t * (s-1)) for t, s in zip(row["point"], image.size))
            pen = ImageDraw.Draw(image)
            for r, color, line in ((14, "#141517", 6), (13, "#ffffff", 4), (12, "#f04810", 2)):
                pen.ellipse((px-r, py-r, px+r, py+r), outline=color, width=line)
        canvas.paste(image, (x+(stride-w)//2, y+30))
    buf = BytesIO()
    canvas.save(buf, format="JPEG", quality=92)
    return buf.getvalue()
