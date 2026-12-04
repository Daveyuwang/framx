"""Pictures and video shots made by a generation API for an edit, saved in its material folder with a record of how
each was made beside it (<file>.made.json, so a.png and a.mp4 keep their own). Optional: set FRAMX_GEN_API_KEY.
The API tested is Volcengine Ark (Seedream for pictures, Seedance for video), over plain HTTP; FRAMX_GEN_BASE_URL,
FRAMX_GEN_IMAGE_MODEL and FRAMX_GEN_VIDEO_MODEL point elsewhere, and FRAMX_GEN_EXTRA ({"image": {...}, "video":
{...}}) is merged into the request bodies. Material another tool makes gets the same support from framx when it
lands in the folder with its own .made.json.

Spending is capped in pictures and seconds of video, not money (FRAMX_GEN_LIMIT, such as
"images=8,video_seconds=15,daily_images=30,daily_video_seconds=60"): per material folder in its .gen-usage.json,
and per day across folders in framx's data folder. A request takes its share before it is sent and gives it back
if it fails, so calls made at once cannot pass the cap together. Drafts count like any other seconds. The
account's balance is the real limit; these books guard against spending by mistake, not against an agent that
deletes them."""
import base64
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

from . import feedback

ARK = "https://ark.cn-beijing.volces.com/api/v3"
MODELS = {"image": "doubao-seedream-5-5-261028", "video": "doubao-seedance-2-5-260628"}
LIMITS = {"images": 8, "video_seconds": 15, "daily_images": 30, "daily_video_seconds": 60}
WAIT = 300      # seconds a call waits for a video before handing back its task id
POLL = 5
DONE = ("succeeded", "failed", "expired", "cancelled")
LEDGER = ".gen-usage.json"
IMAGES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp", ".bmp": "bmp", ".gif": "gif"}


class GenError(RuntimeError):
    pass


def config() -> dict | None:
    """The generator's settings, or None when FRAMX_GEN_API_KEY is not set."""
    key = os.environ.get("FRAMX_GEN_API_KEY", "").strip()
    if not key:
        return None
    base = (os.environ.get("FRAMX_GEN_BASE_URL") or ARK).strip().rstrip("/")
    try:
        extra = json.loads(os.environ.get("FRAMX_GEN_EXTRA") or "{}")
    except ValueError as e:
        raise ValueError(f"FRAMX_GEN_EXTRA is not JSON: {e}") from None
    if not isinstance(extra, dict) or not all(isinstance(extra.get(k, {}), dict) for k in ("image", "video")):
        raise ValueError('FRAMX_GEN_EXTRA must be a JSON object such as {"image": {...}, "video": {...}}')
    limits = dict(LIMITS)
    for part in filter(None, (x.strip() for x in (os.environ.get("FRAMX_GEN_LIMIT") or "").split(","))):
        k, _, v = part.partition("=")
        if k.strip() not in LIMITS:
            raise ValueError(f"FRAMX_GEN_LIMIT: {k.strip()!r} is not one of {', '.join(LIMITS)}")
        try:
            limits[k.strip()] = max(0.0, float(v))
        except ValueError:
            raise ValueError(f"FRAMX_GEN_LIMIT: {part!r}: give a number, as in images=8") from None
    return {"base": base, "key": key, "host": urlparse(base).hostname, "extra": extra, "limits": limits,
            "image_model": os.environ.get("FRAMX_GEN_IMAGE_MODEL") or MODELS["image"],
            "video_model": os.environ.get("FRAMX_GEN_VIDEO_MODEL") or MODELS["video"]}


def describe(cfg: dict) -> dict:
    """What the app's Settings shows: never the key."""
    return {k: cfg[k] for k in ("host", "image_model", "video_model", "limits")}


# --- how a file was made ---

def made_path(file) -> Path:
    p = Path(file)
    return p.with_name(p.name + ".made.json")


def made(file) -> dict | None:
    """The record of how a file was made, written by generate or by the agent, or None."""
    path = made_path(file)
    try:
        rec = json.loads(path.read_text())
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None


def ai(rec: dict | None) -> bool:
    """Whether a record says its file is AI-generated: true, or "true" or "yes" as an agent may write it ("False" is not)."""
    v = (rec or {}).get("ai_generated")
    return v is True or (isinstance(v, str) and v.strip().lower() in ("true", "yes"))


def made_note(file) -> str | None:
    """A few words on where a file came from, from its record."""
    rec = made(file)
    if not rec:
        return None
    if ai(rec):
        return f"AI-generated with {rec.get('model') or rec.get('tool') or 'a generator'}"
    how = rec.get("how")
    if how == "download":
        return f"downloaded from {rec.get('source') or 'the web'}" + (f", {rec['license']}" if rec.get("license") else "")
    if how == "code":
        return f"made with {rec.get('tool') or 'code'}"
    return f"made by {how}" if how else "with a record of how it was made"


def provenance(n: dict) -> str | None:
    """A measurement for check_video: the timeline's AI-generated files, and the files from a material folder with no
    record of how they were made."""
    files = [c.get("source") or c.get("image") for c in n["video"]] + [o.get("path") for o in n["overlays"]] \
        + [a["source"] for a in n["audio"]] + [c.get("background") for c in n["video"]]
    seen, found, bare = set(), [], []
    for f in files:
        if not f or not isinstance(f, str) or f.startswith("#") or f == "blur" or f in seen:
            continue
        seen.add(f)
        rec = made(f)
        if ai(rec):
            found.append(f"{Path(f).name} ({rec.get('model') or 'a generator'})")
        elif not rec and "material" in Path(f).parent.parts:
            bare.append(Path(f).name)
    if not found and not bare:
        return None
    return "material: " + "; ".join(x for x in (
        f"AI-generated: {', '.join(found)}" if found else "",
        f"no record of how they were made or where they came from (write <file>.made.json beside each): {', '.join(bare)}"
        if bare else "") if x)


# --- the books ---

def _read(path: Path) -> dict:
    try:
        got = json.loads(path.read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def usage(folder: Path, cfg: dict) -> dict:
    """What has been used against each limit."""
    own, day = _read(folder / LEDGER), _read(feedback.data_dir() / "gen-usage.json").get(time.strftime("%Y-%m-%d"), {})
    return {"images": own.get("images", 0), "video_seconds": own.get("video_seconds", 0),
            "daily_images": day.get("images", 0), "daily_video_seconds": day.get("video_seconds", 0)}


def left(folder: Path, cfg: dict) -> str:
    u, lim = usage(folder, cfg), cfg["limits"]
    return (f"{lim['images'] - u['images']:g} pictures and {lim['video_seconds'] - u['video_seconds']:g} s of video left for "
            f"this folder; {lim['daily_images'] - u['daily_images']:g} and {lim['daily_video_seconds'] - u['daily_video_seconds']:g} s today")


def _book(folder: Path, images: float, seconds: float, cfg: dict | None, task: dict | None = None):
    """Add (or, negative, give back) to both books under framx's lock; with cfg, refuse what would pass a limit."""
    with feedback.locked():
        _book_held(folder, images, seconds, cfg, task)


def _book_held(folder: Path, images: float, seconds: float, cfg: dict | None, task: dict | None = None):
    """_book for a caller that already holds framx's lock (it does not nest)."""
    own_path, day_path = folder / LEDGER, feedback.data_dir() / "gen-usage.json"
    own, days = _read(own_path), _read(day_path)
    today = time.strftime("%Y-%m-%d")
    day = days.setdefault(today, {})
    if cfg:
        want = {"images": images, "video_seconds": seconds, "daily_images": images, "daily_video_seconds": seconds}
        used = {"images": own.get("images", 0), "video_seconds": own.get("video_seconds", 0),
                "daily_images": day.get("images", 0), "daily_video_seconds": day.get("video_seconds", 0)}
        over = [k for k, v in want.items() if v > 0 and used[k] + v > cfg["limits"][k] + 1e-9]
        if over:
            raise ValueError("over the generator's limit (FRAMX_GEN_LIMIT): " + "; ".join(
                f"{k.replace('_', ' ')} {used[k]:g} used of {cfg['limits'][k]:g}, this asks {want[k]:g}" for k in over)
                + ". Use what you have, make the material another way, or ask the user to raise the limit")
    for book in (own, day):
        book["images"] = max(0, book.get("images", 0) + images)
        book["video_seconds"] = max(0, book.get("video_seconds", 0) + seconds)
    if task:
        own.setdefault("tasks", {})[task["id"]] = {**own.get("tasks", {}).get(task["id"], {}), **task}
    folder.mkdir(parents=True, exist_ok=True)
    feedback._write(own_path, own)
    feedback._write(day_path, {k: v for k, v in days.items() if k >= time.strftime("%Y-%m-%d", time.localtime(time.time() - 40 * 86400))})


def _task(folder: Path, task_id: str) -> dict | None:
    return _read(folder / LEDGER).get("tasks", {}).get(task_id)


# --- the API ---

def _call(cfg: dict, method: str, path: str, body: dict | None = None, timeout: float = 120) -> dict:
    try:
        r = httpx.request(method, f"{cfg['base']}{path}", json=body, timeout=timeout,
                          headers={"Authorization": f"Bearer {cfg['key']}"})
    except httpx.HTTPError as e:
        raise GenError(f"{type(e).__name__} reaching {cfg['host']}: {e}") from None
    if r.status_code != 200:
        try:
            err = r.json().get("error") or {}
            msg = f"{err.get('code', '')}: {err.get('message', '')}".strip(": ")
        except (ValueError, AttributeError):
            msg = r.text[:300]
        raise GenError(f"HTTP {r.status_code} from {cfg['host']}: {msg[:400]}")
    try:
        return r.json()
    except ValueError:
        raise GenError(f"unexpected reply from {cfg['host']}: {r.text[:300]}") from None


def _download(url: str) -> bytes:
    try:  # result links last a day: fetched at once
        r = httpx.get(url, timeout=300, follow_redirects=True)
        r.raise_for_status()
        return r.content
    except httpx.HTTPError as e:
        raise GenError(f"could not download the result: {e}") from None


def data_url(path) -> str:
    p = Path(path).expanduser()
    fmt = IMAGES.get(p.suffix.lower())
    if not fmt:
        raise ValueError(f"{p.name}: give a PNG, JPEG, WebP, BMP or GIF picture")
    return f"data:image/{fmt};base64," + base64.b64encode(p.read_bytes()).decode()


def _target(folder: Path, name: str | None, prompt: str, ext: str) -> Path:
    stem = re.sub(r"[^\w-]+", "-", (name and Path(name).stem) or "-".join(prompt.split()[:5]) or "generated").strip("-")[:60]
    path, k = folder / f"{stem or 'generated'}.{ext}", 2
    while path.exists():
        path, k = folder / f"{stem}-{k}.{ext}", k + 1
    return path


def _record(path: Path, rec: dict):
    feedback._write(made_path(path), {"how": "generate", "ai_generated": True, "tool": "framx generate", **rec,
                                      "made_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})


def picture(cfg: dict, folder, prompt: str, size: str | None = None, transparent: bool = False, name: str | None = None,
            report=lambda frac, msg: None) -> dict:
    """One picture. A transparent background needs a model that makes one (Seedream 5.5 does) and comes as a PNG."""
    folder = Path(folder).expanduser().resolve()
    body = {"model": cfg["image_model"], "prompt": prompt, "watermark": False, **({"size": size} if size else {}),
            **({"output_format": "png", "background": "transparent"} if transparent else {}), **cfg["extra"].get("image", {})}
    _book(folder, 1, 0, cfg)
    report(0.1, f"requesting picture from {cfg['host']}")
    t0 = time.time()
    try:
        j = _call(cfg, "POST", "/images/generations", body, timeout=180)
        d = (j.get("data") or [{}])[0]
        if d.get("error") or not (d.get("b64_json") or d.get("url")):
            raise GenError(f"no picture came back from {cfg['host']}: {json.dumps(d)[:300]}")
        report(0.8, "saving picture")
        data = base64.b64decode(d["b64_json"]) if d.get("b64_json") else _download(d["url"])
    except Exception:
        _book(folder, -1, 0, None)
        raise
    ext = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "webp" if data[8:12] == b"WEBP" else "jpg"
    path = _target(folder, name, prompt, ext)
    path.write_bytes(data)
    secs = round(time.time() - t0, 1)
    _record(path, {"model": cfg["image_model"], "provider": cfg["host"], "prompt": prompt, "references": [], "request": body,
                   "usage": j.get("usage"), "seconds": secs,
                   "license": f"made with {cfg['image_model']} through {cfg['host']}; use under that provider's terms"})
    report(1.0, "done")
    return {"path": str(path), "kind": "picture", "seconds": secs, "usage": j.get("usage"), "request": body}


def video(cfg: dict, folder, prompt: str | None = None, seconds: int = 5, ratio: str | None = None, draft: bool = False,
          from_draft: str | None = None, image: str | None = None, resolution: str | None = None, name: str | None = None,
          wait: float = WAIT, report=lambda frac, msg: None, cancel=None) -> dict:
    """One shot, without sound. A draft is a quick 480p look; from_draft makes the finished shot from a draft the agent
    liked (on Ark at 1080p only). image is the first frame (no real person's face), and the shot then takes its shape."""
    folder = Path(folder).expanduser().resolve()
    if from_draft:
        d = _call(cfg, "GET", f"/contents/generations/tasks/{from_draft}")
        if d.get("status") != "succeeded" or not d.get("draft"):
            raise ValueError(f"from_draft: {from_draft} is not a finished draft ({d.get('status')})")
        seconds = int(d.get("duration") or seconds)
        mine = _task(folder, from_draft) or {}
        prompt, image = mine.get("prompt"), mine.get("image")
        body = {"model": cfg["video_model"], "content": [{"type": "draft_task", "draft_task": {"id": from_draft}}],
                "resolution": resolution or "1080p", "watermark": False}
    else:
        if not prompt:
            raise ValueError("give a prompt for the shot, or from_draft")
        if not 4 <= int(seconds) <= 30:
            raise ValueError("seconds: give 4 to 30")
        seconds = int(seconds)
        content = [{"type": "text", "text": prompt}]
        if image:
            content.append({"type": "image_url", "image_url": {"url": data_url(image)}, "role": "first_frame"})
        body = {"model": cfg["video_model"], "content": content, "duration": seconds, "watermark": False,
                "generate_audio": False, "resolution": "480p" if draft else resolution or "720p",
                **({"ratio": "adaptive"} if image else {"ratio": ratio} if ratio else {}), **({"draft": True} if draft else {})}
    body.update(cfg["extra"].get("video", {}))
    shown = json.loads(json.dumps(body))
    for item in shown["content"]:
        if item.get("type") == "image_url":
            item["image_url"]["url"] = str(Path(image).expanduser().resolve())
    _book(folder, 0, seconds, cfg)
    report(0.05, f"submitting video task to {cfg['host']}")
    try:
        tid = _call(cfg, "POST", "/contents/generations/tasks", body)["id"]
    except Exception:
        _book(folder, 0, -seconds, None)
        raise
    _book(folder, 0, 0, None, {"id": tid, "kind": "draft" if draft else "video", "prompt": prompt, "seconds": seconds,
                               "image": image and str(Path(image).expanduser().resolve()), "name": name,
                               "request": shown, "submitted": time.time(), "status": "submitted"})
    return fetch(cfg, folder, tid, wait, report=report, cancel=cancel)


def fetch(cfg: dict, folder, task_id: str, wait: float = WAIT, report=lambda frac, msg: None, cancel=None) -> dict:
    """The shot a task makes, waiting up to `wait` seconds: saved once it is done, its seconds given back if it failed,
    or {"task": id, "status": ...} while it runs. Fetching it again never makes it again."""
    folder = Path(folder).expanduser().resolve()
    mine = _task(folder, task_id)
    if mine is None:
        raise ValueError(f"task {task_id} was not started for {folder}: give the folder it was started for")
    if mine.get("status") == "saved":
        return {"path": mine["path"], "kind": "video", "task": task_id, "saved_before": True}
    if mine.get("status") in DONE:  # failed before: its seconds were given back then, not again
        raise GenError(f"task {task_id} was not made ({mine['status']}); its {mine['seconds']} s were given back")
    again = (f"; the shot may still be made: call generate with folder and task={task_id} to fetch it, which never makes "
             "or counts it again")
    t0 = time.time()
    try:
        while True:
            if cancel and cancel.is_set():
                raise GenError(f"cancelled while waiting for task {task_id}{again}")
            j = _call(cfg, "GET", f"/contents/generations/tasks/{task_id}")
            elapsed = time.time() - t0
            status = j.get("status") or "running"
            if status in DONE or elapsed >= wait:
                break
            frac = min(0.88, 0.1 + 0.78 * (elapsed / max(1.0, float(wait))))
            report(frac, f"generating shot ({status}, {int(elapsed)} s)")
            time.sleep(POLL)
    except GenError as e:
        raise GenError(f"{e}{again}") from None
    status = j.get("status")
    if status not in DONE:
        return {"task": task_id, "status": status, "waited": round(time.time() - t0)}
    if status != "succeeded":
        with feedback.locked():  # another fetch of this task may have given its seconds back already
            if (_task(folder, task_id) or {}).get("status") not in DONE:
                _book_held(folder, 0, -mine["seconds"], None, {"id": task_id, "status": status})
        err = j.get("error") or {}
        raise GenError(f"the shot was not made ({status}): {err.get('message') or err or 'no reason given'}; its "
                       f"{mine['seconds']} s were given back")
    report(0.92, "downloading generated shot")
    url = (j.get("content") or {}).get("video_url")
    try:
        if not url:
            raise GenError(f"task {task_id} finished but {cfg['host']} sent no link to the shot")
        data = _download(url)
    except GenError as e:
        raise GenError(f"{e}{again}") from None
    secs = round(time.time() - mine["submitted"], 1)
    with feedback.locked():  # two fetches of one task (a wait that ran out, then generate task=...) save it once
        now = _task(folder, task_id) or {}
        if now.get("status") == "saved":
            return {"path": now["path"], "kind": "video", "task": task_id, "saved_before": True}
        path = _target(folder, mine.get("name"), mine.get("prompt") or "shot", "mp4")
        path.write_bytes(data)
        _record(path, {"model": j.get("model") or cfg["video_model"], "provider": cfg["host"], "prompt": mine.get("prompt"),
                       "references": [mine["image"]] if mine.get("image") else [], "request": mine["request"], "task": task_id,
                       "draft": bool(j.get("draft")), "from_draft": j.get("draft_task_id"), "usage": j.get("usage"),
                       "seconds": secs, "license": f"made with {j.get('model') or cfg['video_model']} through {cfg['host']}; "
                                                   "use under that provider's terms"})
        _book_held(folder, 0, 0, None, {"id": task_id, "status": "saved", "path": str(path)})
    report(1.0, "done")
    return {"path": str(path), "kind": "video", "task": task_id, "seconds": secs, "usage": j.get("usage"),
            "draft": bool(j.get("draft")), "resolution": j.get("resolution"), "request": mine["request"]}


def report(r: dict, folder, cfg: dict) -> str:
    """The result as the agent reads it."""
    if "path" not in r:
        return (f"task {r['task']} is still {r['status']} after {r['waited']} s. Call generate with folder and task={r['task']} "
                f"to fetch it when it is done; it is not made again or counted again. {left(Path(folder), cfg)}.")
    if r.get("saved_before"):
        return f"task {r['task']} was saved before as {r['path']}"
    from .media import probe
    i = probe(r["path"])
    what = (f"{i['width']}x{i['height']}" + (f", {i['duration']:.2f} s at {i['fps']:g} fps, no sound" if r["kind"] == "video" else ""))
    tokens = (r.get("usage") or {}).get("completion_tokens") or (r.get("usage") or {}).get("total_tokens")
    lines = [f"saved {r['path']} ({what}), made in {r['seconds']:g} s" + (f", {tokens:,} tokens" if tokens else ""),
             f"how it was made is in {made_path(r['path']).name} beside it (AI-generated: say so when you hand the video over)"]
    if r["kind"] == "video" and r.get("draft"):
        lines.append(f"a 480p draft, task {r['task']}: look at it, then pass from_draft={r['task']} for the finished shot "
                     "(the same seconds count again), or change the prompt")
    lines.append(left(Path(folder), cfg))
    return "\n".join(lines)
