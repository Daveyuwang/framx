"""Lightweight MCP App card (SEP-1865, io.modelcontextprotocol/ui) for clip review and check summaries.

The card is one self-contained page, ui/review-card.html with the app's own words: pictures as data URIs, and
nothing from the network but the typeface a host sends for it. The review tool's result stays under 100 KB (one poster and the cut as
segments). The frames the card scrubs through come from the app-only tool, whose results never reach the model.
Playback and word-level editing stay in framx's local editor, which the card opens.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from mcp.server.apps import Apps, ResourceCsp

from . import __version__

APP_URI = "ui://framx/review-card.html"
REVIEW_META = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [{"type": "aux_pane", "title": "framx Review"}],
    },
}
APP_ONLY_META = {"ui": {"visibility": ["app"]}}


def card_page() -> str:
    """The card with what it shares with the app: the messages it uses, in both languages, and the names for problems."""
    ui = Path(__file__).with_name("ui")
    problems = re.sub(r"^(import .*\n|export )", "", (ui / "problems.js").read_text(), flags=re.M)
    page = (ui / "review-card.html").read_text().replace("__FRAMX_PROBLEMS__", problems)
    keys, words = sorted(set(re.findall(r'\btx\("([^"]+)"', page))), {}
    for language in ("en", "zh"):
        said = json.loads((ui / f"{language}.json").read_text())
        words[language] = {key: said[key] for key in keys}
    return page.replace("__FRAMX_WORDS__", json.dumps(words, ensure_ascii=False)).replace("__FRAMX_VERSION__", __version__)


REVIEW_CARD_HTML = card_page()
POSTER_LIMIT = 66_000  # bytes of JPEG, which keeps the review tool's result under 100 KB
SCRUB_FRAMES = 12


def _data_uri(jpg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii")


def _stills(path: Path, times: list[float], width: int) -> list[bytes]:
    """JPEGs of a video at the given times, `width` pixels wide, cached by the file's size and time."""
    from . import storage
    from .media import frames

    st = path.stat()
    folder = storage.cache_dir() / "thumbs"
    files = [folder / f"{hashlib.sha1(f'{path}|{st.st_size}|{st.st_mtime_ns}|{t:.2f}|{width}'.encode()).hexdigest()[:16]}.jpg"
             for t in times]
    missing = [k for k, f in enumerate(files) if not f.exists()]
    if missing:
        folder.mkdir(parents=True, exist_ok=True)
        for k, (_, jpg) in zip(missing, frames(path, [times[k] for k in missing], width)):
            files[k].write_bytes(jpg)
    return [f.read_bytes() for f in files]


def _scrub_times(segments: list[dict], duration: float) -> list[float]:
    """Where the card's scrubber looks: spread over the edit by length, with every clip seen at least once."""
    count = min(SCRUB_FRAMES, max(4, round(duration * 2)))
    segs = [s for s in segments if s["d"] > 0]
    if not segs or len(segs) > count:
        times = [(k + 0.5) * duration / count for k in range(count)]
    else:
        spare, total = count - len(segs), sum(s["d"] for s in segs)
        shares = [spare * s["d"] / total for s in segs]
        counts = [1 + int(x) for x in shares]
        for k in sorted(range(len(segs)), key=lambda k: int(shares[k]) - shares[k])[:count - sum(counts)]:
            counts[k] += 1
        times = [s["t"] + (j + 0.5) * s["d"] / n for s, n in zip(segs, counts) for j in range(n)]
    return sorted({round(min(max(t, 0.0), max(0.0, duration - 0.05)), 2) for t in times})


def review_card_payload(video: str | None, editor_url: str | None = None, eid: str | None = None,
                        scrub: bool = False, *, local: bool = False) -> dict[str, Any]:
    """What ui://framx/review-card.html shows. scrub adds the frames its scrubber steps through and a sharper
    poster, for the app-only tool. The library uses the movie itself and needs only small strip images."""
    from . import agent_settings, checks, edit_log, memory, review, timeline
    from . import app as app_mod
    from .media import probe

    language = agent_settings.settings()["language"]
    language = None if language == "system" else language
    all_clips = app_mod.clips(with_checks=True)
    if video:
        resolved = str(Path(video).expanduser().resolve())
        clip_row = next((c for c in all_clips if str(Path(c["output"]).resolve()) == resolved), None)
    else:
        clip_row = all_clips[0] if all_clips else None
    if clip_row is None:
        return {"clip": None, "message": "No rendered framx clip found yet.", "language": language}
    out_path = Path(clip_row["output"])
    duration = float(clip_row["duration"])
    width = height = None
    segments: list[dict] = []
    chk = None
    try:
        info = probe(out_path)
        width, height = info["width"], info["height"]
        n = review.record(out_path)["timeline"]
        segments = [{"t": round(s, 2), "d": round(e - s, 2), "kind": c["kind"]} for c, (s, e) in zip(n["video"], timeline.times(n))]
        chk = checks.latest(review.record_path(out_path), str(out_path.stat().st_mtime_ns))
    except (OSError, ValueError, LookupError):
        pass
    wide = bool(width and height and width > height * 1.2)
    poster, frames = None, None
    at = min(1.5, max(0.0, duration / 2))
    try:
        if scrub:
            times = _scrub_times(segments, duration)
            # The wide card has a 614 CSS px stage. Give it two physical pixels per CSS pixel.
            stage = min(width or 1280, 1280 if wide else 480)
            poster = _data_uri(_stills(out_path, [at], stage)[0])
            sample = min(stage, 400 if wide else 240) if local else stage
            images = _stills(out_path, times, sample)
            # Bound large app-only transfers for grainy footage without reducing the poster.
            if sample > 800 and sum(map(len, images)) > 1_500_000:
                images = _stills(out_path, times, 800)
            frames = [{"t": t, "src": _data_uri(jpg)} for t, jpg in zip(times, images)]
        else:
            for w in (640, 320) if wide else (360, 240):
                jpg = _stills(out_path, [at], min(w, width or w))[0]
                if len(jpg) <= POSTER_LIMIT:
                    poster = _data_uri(jpg)
                    break
    except Exception:  # noqa: BLE001 - a clip with no picture still gets its card
        pass
    sources = edit_log.edit_sources()
    active_rules, tentative_rules = memory.rules_for(clip_row.get("purpose"), sources)
    rules = [{"id": r["id"], "text": r["text"], "active": True} for r in active_rules[:4]] + \
            [{"id": r["id"], "text": r["text"], "active": False} for r in tentative_rules[:2]]
    found = sorted(chk["findings"], key=lambda f: float("inf") if f.get("at") is None else f["at"]) if chk else []
    payload = {
        "clip": {
            "output": clip_row["output"],
            "name": clip_row["name"],
            "purpose": clip_row.get("purpose"),
            "duration": clip_row["duration"],
            "size": clip_row.get("size"),
            "width": width,
            "height": height,
            "version": str(clip_row["time"]),
        },
        "poster": poster,
        "segments": segments,
        "editor_url": editor_url,
        "eid": eid,
        "check": {"ready": not found, "total": len(found),
                  "findings": [{k: f.get(k) for k in ("kind", "title", "at", "end", "facts")} for f in found[:10]]} if chk else None,
        "rules": rules,
        "language": language,
    }
    if frames is not None:
        payload["frames"] = frames
    return payload


def make_apps_extension() -> Apps:
    """Create the SEP-1865 MCP Apps extension carrying ui://framx/review-card.html."""
    apps = Apps()
    apps.add_html_resource(
        APP_URI,
        REVIEW_CARD_HTML,
        name="framx Review Card",
        title="framx Review",
        description="A rendered clip to review: frames to scrub through, its cut, check results and the rules behind it.",
        prefers_border=False,
        # Claude sends its typeface as @font-face rules that load from this origin.
        csp=ResourceCsp(resource_domains=["https://assets.claude.ai"]),
    )
    return apps
