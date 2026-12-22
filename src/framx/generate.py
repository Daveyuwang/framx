"""Pictures and video shots made by a generation API for an edit, saved in its material folder with a record of how
each was made beside it (<file>.made.json, so a.png and a.mp4 keep their own). Optional: set FRAMX_GEN_API_KEY.
The API tested is Volcengine Ark (Seedream for pictures, Seedance for video), over plain HTTP; FRAMX_GEN_BASE_URL,
FRAMX_GEN_IMAGE_MODEL and FRAMX_GEN_VIDEO_MODEL point elsewhere, and FRAMX_GEN_EXTRA ({"image": {...}, "video":
{...}}) is merged into the request bodies. Material another tool makes gets the same support from framx when it
lands in the folder with its own .made.json.

A request is checked against what its model takes (PICTURE_MODELS, VIDEO_MODELS) before anything is counted or sent.
The ledger counts images, seconds of video and cloud narration characters (FRAMX_GEN_LIMIT, such as
"images=8,video_seconds=15,daily_images=30,daily_video_seconds=60"): per material folder in its .gen-usage.json,
and per day across folders in framx's data folder. A request takes its share before it is sent and gives it back
when the provider's reply says nothing was made, so calls made at once cannot pass the cap together. Drafts count
like any other seconds. A shot request that went out and got no reply keeps its share, since the provider may be
making it and Ark takes no key that would make sending it twice safe: framx sends no other shot for that folder
until it has found the task in the provider's list, or seen none there for ten minutes. The account's balance is
the real limit; these books guard against spending by mistake, not against an agent that deletes them."""
import base64
import fcntl
import hashlib
import json
import math
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode

import httpx

from . import feedback, media_providers
from .records import ai as ai, made as made, made_note as made_note, made_path as made_path, provenance as provenance

ARK = "https://ark.cn-beijing.volces.com/api/v3"
MODELS = {"image": "doubao-seedream-5-5-261028", "video": "doubao-seedance-2-5-260628"}
LIMITS = {"images": 8, "video_seconds": 15, "voice_chars": 1800,
          "daily_images": 30, "daily_video_seconds": 60, "daily_voice_chars": 6000}
WAIT = 300      # seconds a call waits for a video before handing back its task id
POLL = 5
DONE = ("succeeded", "failed", "expired", "cancelled")
LEDGER = ".gen-usage.json"
KNOWN = "gen-tasks.json"  # in framx's data folder: every task framx started on this Mac
IMAGES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp", ".bmp": "bmp", ".gif": "gif"}

# What each current Ark model takes, from Volcengine's API pages as read in December 2026. A model not listed here
# gets the request as asked, and the result says that framx could not check it. transparent: True from a prompt or
# with references, "one" only from a single reference that is transparent itself.
PICTURE_MODELS = {
    "doubao-seedream-5-5-261028": {"references": 10, "sizes": ("1K", "1.5K", "2K"), "pixels": (921_600, 8_294_400),
                                   "transparent": True},
    "doubao-seedream-5-0-pro-260628": {"references": 10, "sizes": ("1K", "1.5K", "2K"), "pixels": (921_600, 4_624_220),
                                       "transparent": "one"},
    "doubao-seedream-5-0-flash-260915": {"references": 10, "sizes": ("1K", "1.5K", "2K"), "pixels": (921_600, 4_624_220),
                                         "transparent": "one"},
    "doubao-seedream-4-0-260415": {"references": 14, "sizes": ("1K", "2K", "4K"), "pixels": (921_600, 16_777_216),
                                   "transparent": False},
}
PICTURE_MODELS["doubao-seedream-4-0-20260415"] = PICTURE_MODELS["doubao-seedream-4-0-260415"]  # its other documented id
# Every shot model makes sound on request and takes either a first frame, a first and a last frame, or reference
# pictures (one of the three in a request); only Seedance 2.5 makes drafts.
VIDEO_MODELS = {
    "doubao-seedance-2-5-260628": {"references": 30, "seconds": (4, 30), "resolutions": ("480p", "720p", "1080p", "4k"),
                                   "draft": True},
    "doubao-seedance-2-5-flash-261115": {"references": 10, "seconds": (4, 30), "resolutions": ("480p", "720p"),
                                         "draft": False},
    "doubao-seedance-2-0-260128": {"references": 9, "seconds": (4, 15), "resolutions": ("480p", "720p", "1080p", "4k"),
                                   "draft": False},
    "doubao-seedance-2-0-fast-260128": {"references": 9, "seconds": (4, 15), "resolutions": ("480p", "720p"),
                                        "draft": False},
    "doubao-seedance-2-0-mini-260615": {"references": 9, "seconds": (4, 15), "resolutions": ("480p", "720p"),
                                        "draft": False},
}
RATIOS = ("16:9", "4:3", "1:1", "3:4", "9:16", "21:9", "adaptive")
FINAL = ("1080p", "4k")  # what a draft's finished shot can be
DRAFT_SOUND = False      # no real call has shown that a draft's finished shot keeps the draft's sound
# Input pictures as Ark takes them: for a picture, sides over 14 pixels, at most 36 megapixels and at most 16 times
# as wide as high or as high as wide; for a shot, sides of 300 to 6000 pixels and 0.4 to 2.5 times as wide as high.
INPUT = {"picture": {"sides": (15, None), "aspect": (1 / 16, 16), "pixels": 36_000_000},
         "shot": {"sides": (300, 6000), "aspect": (0.4, 2.5), "pixels": None}}
PICTURE_MB, REQUEST_MB = 30, 64  # a picture for a picture up to 30 MB, for a shot under 30 MB; a shot request up to 64 MB
# Request fields framx sets from generate's own parameters, checks and counts by: FRAMX_GEN_EXTRA may not change them.
MANAGED = {"image": ("model", "prompt", "image", "size", "output_format", "background", "stream",
                     "n", "sampleCount", "sequential_image_generation", "sequential_image_generation_options", "layer_decomposition",
                     "layer_decomposition_options"),
           "video": ("model", "content", "n", "sampleCount", "duration", "resolution", "ratio", "draft", "generate_audio", "output_format")}
ROLES = {"image": "first_frame", "last_image": "last_frame", "references": "reference"}
EARLY, LATE, GIVE_UP = 5, 180, 600  # a listed task created from 5 s before a shot request that got no reply was sent
#                                     to 3 minutes after framx saw no reply (or first looked, when the process that sent
#                                     it stopped) may be its task; with none ten minutes after that, its seconds come
#                                     back. A request with pictures can take minutes to go out.


class GenError(RuntimeError):
    pass


class Unknown(GenError):
    """The request went out and no reply that framx could read came back: the provider may have done what it asked."""


def config() -> dict | None:
    """The generator's settings, or None when FRAMX_GEN_API_KEY is not set."""
    key = os.environ.get("FRAMX_GEN_API_KEY", "").strip()
    if not key:
        return None
    try:
        extra = json.loads(os.environ.get("FRAMX_GEN_EXTRA") or "{}")
    except ValueError as e:
        raise ValueError(f"FRAMX_GEN_EXTRA is not JSON: {e}") from None
    if not isinstance(extra, dict) or not all(isinstance(extra.get(k, {}), dict) for k in ("image", "video")):
        raise ValueError('FRAMX_GEN_EXTRA must be a JSON object such as {"image": {...}, "video": {...}}')
    for kind, keys in MANAGED.items():
        clash = sorted(set(extra.get(kind, {})) & set(keys))
        if clash:
            raise ValueError(f"FRAMX_GEN_EXTRA: the {kind} options {', '.join(clash)} come from generate's own parameters, "
                             "which framx checks and counts: remove them")
    return {**media_providers.configure(ARK, MODELS, extra), "key": key, "extra": extra, "limits": limits()}


def limits():
    result = dict(LIMITS)
    for part in filter(None, (x.strip() for x in (os.environ.get("FRAMX_GEN_LIMIT") or "").split(","))):
        k, _, v = part.partition("=")
        if k.strip() not in LIMITS:
            raise ValueError(f"FRAMX_GEN_LIMIT: {k.strip()!r} is not one of {', '.join(LIMITS)}")
        try:
            value = float(v)
            if not math.isfinite(value) or value < 0:
                raise ValueError
            result[k.strip()] = value
        except ValueError:
            raise ValueError(f"FRAMX_GEN_LIMIT: {part!r}: give a number, as in images=8") from None
    return result


def describe(cfg: dict) -> dict:
    """What the app's Settings shows: never the key."""
    return {k: cfg[k] for k in ("host", "image_model", "video_model", "limits", "provider")}


# --- the books ---

def _read(path: Path) -> dict:
    try:
        got = json.loads(path.read_text())
        if not isinstance(got, dict):
            raise ValueError
        return got
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise ValueError(f"Cannot verify generator use in {path.name}. Restore the usage record first.") from None


def _totals(own, day):
    result = {}
    for key in LIMITS:
        book = day if key.startswith("daily_") else own
        value = book.get(key.removeprefix("daily_"), 0) if isinstance(book, dict) else None
        if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
            raise ValueError(f"Invalid {key} in the generator usage record. Restore it before continuing.")
        result[key] = value
    return result


def usage(folder: Path, cfg: dict) -> dict:
    """What has been used against each limit."""
    own, day = _read(folder / LEDGER), _read(feedback.data_dir() / "gen-usage.json").get(time.strftime("%Y-%m-%d"), {})
    return _totals(own, day)


def left(folder: Path, cfg: dict) -> str:
    u, lim = usage(folder, cfg), cfg["limits"]
    return (f"{lim['images'] - u['images']:g} pictures and {lim['video_seconds'] - u['video_seconds']:g} s of video left for "
            f"this folder; {lim['daily_images'] - u['daily_images']:g} and {lim['daily_video_seconds'] - u['daily_video_seconds']:g} s today")


def _book(folder: Path, images: float, seconds: float, cfg: dict | None, task: dict | None = None,
          pending: dict | None = None, at: float | None = None, *, voice_chars=0):
    """Add (or, negative, give back) to both books under framx's lock; with cfg, refuse what would pass a limit."""
    with feedback.locked():
        _book_held(folder, images, seconds, cfg, task, pending, at, voice_chars=voice_chars)


def _book_held(folder: Path, images: float, seconds: float, cfg: dict | None, task: dict | None = None,
               pending: dict | None = None, at: float | None = None, *, voice_chars=0):
    """_book for a caller that already holds framx's lock (it does not nest). A task is also noted in framx's data
    folder as one this Mac started. pending is the folder's shot request whose outcome is not known yet: an entry to
    keep, or {} once it is settled. at is when a share was taken: that day's book takes it and gets it back."""
    own_path, day_path = folder / LEDGER, feedback.data_dir() / "gen-usage.json"
    own, days = _read(own_path), _read(day_path)
    day = days.setdefault(time.strftime("%Y-%m-%d", time.localtime(at)) if at else time.strftime("%Y-%m-%d"), {})
    used = _totals(own, day)
    if cfg:
        units = {"images": images, "video_seconds": seconds, "voice_chars": voice_chars}
        want = {key: units[key.removeprefix("daily_")] for key in LIMITS}
        over = [k for k, v in want.items() if v > 0 and used[k] + v > cfg["limits"][k] + 1e-9]
        if over:
            raise ValueError("over the generator's limit (FRAMX_GEN_LIMIT): " + "; ".join(
                f"{k.replace('_', ' ')} {used[k]:g} used of {cfg['limits'][k]:g}, this asks {want[k]:g}" for k in over)
                + ". Use what you have, make the material another way, or ask the user to raise the limit")
    for book in (own, day):
        book["images"] = max(0, book.get("images", 0) + images)
        book["video_seconds"] = max(0, book.get("video_seconds", 0) + seconds)
        if voice_chars:
            book["voice_chars"] = max(0, book.get("voice_chars", 0) + voice_chars)
    if task:
        own.setdefault("tasks", {})[task["id"]] = {**own.get("tasks", {}).get(task["id"], {}), **task}
    if pending is not None:
        if pending:
            own["pending"] = pending
        else:
            own.pop("pending", None)
    if task:  # the index first: after a crash before the folder's write, it gives the task to this folder alone,
        #       whose pending entry then finds it
        known_path = feedback.data_dir() / KNOWN
        known = _read(known_path)
        if task["id"] not in known:  # kept 30 days: the provider lists a task for 7
            known = {k: v for k, v in known.items() if v.get("at", 0) > time.time() - 30 * 86400}
            feedback._write(known_path, {**known, task["id"]: {"folder": str(folder), "at": time.time()}})
    folder.mkdir(parents=True, exist_ok=True)
    feedback._write(own_path, own)
    feedback._write(day_path, {k: v for k, v in days.items() if k >= time.strftime("%Y-%m-%d", time.localtime(time.time() - 40 * 86400))})


def book_voice(folder, count, at):
    """Reserve a cloud script before sending, or refund unsent characters on its original day."""
    _book(folder, 0, 0, {"limits": limits()} if count > 0 else None, at=at, voice_chars=count)


def _task(folder: Path, task_id: str) -> dict | None:
    return _read(folder / LEDGER).get("tasks", {}).get(task_id)


def _clock(t: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(t))


@contextmanager
def _sending():
    """One shot request on its way at a time on this Mac, its outcome booked before the next: so a listed task whose id
    framx does not know is never one whose reply is still coming."""
    d = feedback.data_dir()
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".gen-send.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _listed(cfg: dict, model: str, since: float) -> list[dict]:
    """The provider's shot tasks for a model back to a time, newest first as Ark lists them (each for 7 days). Listing
    is free. A reply framx cannot read, or a list too long to reach that time, raises: it does not say a task is not
    there."""
    items, page = [], 1
    while True:
        j = _call(cfg, "GET", "/contents/generations/tasks?" + urlencode(
            {"page_num": page, "page_size": 500, "filter.model": model}))
        got, total = (j.get("items"), j.get("total")) if isinstance(j, dict) else (None, None)
        if not isinstance(got, list) or not all(isinstance(t, dict) and isinstance(t.get("id"), str) and t["id"].strip()
                                                and isinstance(t.get("created_at"), (int, float)) for t in got):
            raise GenError(f"{cfg['host']} sent a task list framx cannot read: {json.dumps(j)[:200]}")
        items += got
        if len(got) < 500 and isinstance(total, int) and len(items) < total:
            raise GenError(f"{cfg['host']} sent {len(items)} of the {total} tasks it lists")
        if len(got) < 500 or (isinstance(total, int) and len(items) >= total) \
                or min(t["created_at"] for t in got) < since:  # the rest is older
            return items
        if page == 20:
            raise GenError(f"{cfg['host']} lists more than 10,000 tasks since then")
        page += 1


def _shape(ratio) -> float | None:
    """A ratio such as 16:9, or 427:240 as Ark lists a 16:9 shot at 480p, as width over height; None for adaptive."""
    w, _, h = str(ratio or "").partition(":")
    try:
        return float(w) / float(h)
    except (ValueError, ZeroDivisionError):
        return None


def _fits(t: dict, pend: dict) -> bool:
    """Whether a listed task agrees with a shot request: made from the same draft (or from none), and with the same
    length, resolution, draft flag, sound and shape where both say."""
    req = pend["request"]
    parent = next((c["draft_task"]["id"] for c in req.get("content") or [] if c.get("type") == "draft_task"), None)
    want = {"duration": pend["seconds"], "resolution": str(req.get("resolution") or "").lower() or None,
            "draft": bool(req.get("draft")), "generate_audio": req.get("generate_audio")}
    got = {**t, "resolution": str(t.get("resolution") or "").lower() or None}
    shape, listed = _shape(req.get("ratio")), _shape(t.get("ratio"))  # Ark's sizes stray up to 2.1% from their ratio
    return (t.get("draft_task_id") or None) == parent \
        and all(got.get(k) is None or v is None or got[k] == v for k, v in want.items()) \
        and (shape is None or listed is None or abs(listed / shape - 1) < 0.1)  # its ratios are 25% or more apart


def _described(t: dict) -> str:
    return (f"{t['id']} (created {_clock(t.get('created_at') or 0)}, {t.get('duration')} s at {t.get('resolution')}"
            f"{', a draft' if t.get('draft') else ''}{', with sound' if t.get('generate_audio') else ''}, {t.get('status')})")


def _settle(cfg: dict, folder: Path, pick: str | None = None) -> tuple[str | None, str | None, bool]:
    """What became of the folder's shot request that got no reply, looked up in the provider's task list. The caller
    holds _sending. Returns the task taken over for it (or None), a note for the agent, and whether the folder must
    wait. Several candidates, or a pick that is not one of them, raise: the agent or the user picks one."""
    own = _read(folder / LEDGER)
    pend = own.get("pending")
    if not pend:
        return None, None, False
    backend = media_providers.adapter(cfg)
    _same_service(backend, cfg, pend)
    if not backend.lists_jobs:
        if not pick:
            return None, ("A Vertex request may already be running. Its seconds stay counted. "
                          "Supply the full operation name as task to recover it. Do not submit it twice."), True
        if not backend.task_id({"name": pick}, pend["model"]):
            raise ValueError("Use the operation name returned by this project's video request.")
        if pick in _read(feedback.data_dir() / KNOWN):
            raise ValueError("This operation is already booked. Check the original folder.")
        # A mistyped or missing operation must not clear the unresolved reservation.
        backend.poll(_call, cfg, pend["model"], pick)
        _book(folder, 0, 0, None, {**pend, "id":pick, "status":"submitted", "submitted":pend["sent"]}, pending={})
        return pick, "Recovered the reserved video request.", False
    sent, at = pend["sent"], _clock(pend["sent"])
    last = pend.get("failed")  # when framx saw no reply
    if not last:  # the process that sent it stopped before it saw one (it held _sending till then), so by now
        last = time.time()
        with feedback.locked():
            _book_held(folder, 0, 0, None, pending={**pend, "failed": last})
    try:
        listed = _listed(cfg, pend["model"], sent - EARLY)
    except GenError as e:
        raise GenError(f"{e}. framx could not look for the task of the shot request sent at {at}, which got no reply, "
                       "and sends no other shot for this folder until it knows, so it never pays twice: try again") from None
    known, mine = _read(feedback.data_dir() / KNOWN), own.get("tasks", {})
    near = [t for t in listed if known.get(t["id"], {}).get("folder", str(folder)) == str(folder)  # not another folder's
            and t["id"] not in mine and sent - EARLY <= t["created_at"] <= last + LATE]
    claimed = [t["id"] for t in near if t["id"] in known]  # given to this folder, whose write a crash then cut short
    found = [t for t in near if _fits(t, pend)]
    other = [t for t in near if t not in found]
    if pick and pick not in [t["id"] for t in near]:
        raise ValueError(f"task {pick} was not started for {folder}, and it is not one of the tasks the provider lists from "
                         f"around the shot request sent at {at}, which got no reply: "
                         + (", ".join(map(_described, near)) if near else "it lists none"))
    if pick or claimed or len(found) == 1:
        tid = pick or (claimed[0] if claimed else found[0]["id"])
        with feedback.locked():
            _book_held(folder, 0, 0, None, {**{k: v for k, v in pend.items() if k not in ("sent", "failed")}, "id": tid,
                                            "submitted": sent, "status": "submitted", "adopted": True}, pending={})
        return tid, (f"the shot request sent at {at} got no reply but reached {cfg['host']} as task {tid}: framx took that "
                     "task over, so nothing is paid twice"), False
    if found:
        raise GenError(f"the shot request sent at {at} for this folder ({pend['seconds']} s at "
                       f"{pend['request'].get('resolution')}: {pend.get('prompt')!r}) got no reply, and {cfg['host']} lists "
                       f"{len(found)} tasks framx did not start from around then: {', '.join(map(_described, found))}. Call "
                       "generate with folder and task=<id> to take the one that is this shot; framx sends no other shot "
                       "for this folder until then")
    aside = (f" (it lists {', '.join(map(_described, other))} with other settings: if one is this shot, call generate "
             "with folder and task=<id>)") if other else ""
    if time.time() < last + GIVE_UP:
        return None, (f"the shot request sent at {at} for this folder got no reply, and {cfg['host']} lists no task for "
                      f"it yet{aside}. framx sends no other shot for this folder until it knows, so it never pays twice: "
                      f'call generate with folder and task="pending" to look again. If none appears by '
                      f"{_clock(last + GIVE_UP)}, its {pend['seconds']:g} s come back"), True
    with feedback.locked():
        _book_held(folder, 0, -pend["seconds"], None, pending={}, at=sent)
    return None, (f"no task appeared for the shot request sent at {at}, which got no reply: its {pend['seconds']:g} s "
                  "were given back"), False


# --- the API ---

# Failures after the whole request went out: the provider may have acted on it. A connection never made, or a request
# body cut short, leaves nothing for it to act on.
NO_REPLY = (httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError, httpx.CloseError, httpx.DecodingError)


def _call(cfg: dict, method: str, path: str, body: dict | None = None, timeout: float = 120) -> dict:
    """A reply's JSON. A reply that says no raises GenError; no reply, or a 200 that cannot be read, raises Unknown."""
    try:
        r = httpx.request(method, f"{cfg['base']}{path}", json=body, timeout=timeout,
                          headers={"Authorization": f"Bearer {cfg['key']}"})
    except NO_REPLY as e:
        raise Unknown(f"no reply from {cfg['host']} ({type(e).__name__}: {e or 'no detail'})") from None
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
        raise Unknown(f"unexpected reply from {cfg['host']}: {r.text[:300]}") from None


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


def _service(cfg):
    # A configured gateway URL may contain private routing information.
    return hashlib.sha256(cfg["base"].encode()).hexdigest()


def _same_service(backend, cfg, entry):
    if (entry.get("provider", "ark") != backend.name or
            (entry.get("service") and entry["service"] != _service(cfg))):
        raise ValueError("The task belongs to a different provider or project. Restore its original configuration.")


def _unchecked(model: str) -> str:
    return f"framx does not know {model}, so it sent the request as asked, without checking what that model takes"


def _pictures(given: list[tuple[str, str]], kind: str, model: str | None) -> list[dict]:
    """The input pictures ([(parameter, path)]) with their role and data URL, refused before anything is counted when
    the provider would refuse one. With model None, one framx does not know, only the file itself is checked."""
    from PIL import Image
    rules, out = INPUT[kind], []
    for param, p in given:
        path = Path(p).expanduser()
        try:
            with Image.open(path) as im:
                w, h = im.size
                alpha = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
        except FileNotFoundError:
            raise ValueError(f"{param}: {p} does not exist") from None
        except OSError:
            raise ValueError(f"{param}: {path.name} is not a picture framx can read") from None
        url = data_url(path)
        if model:
            mb = path.stat().st_size / 1e6
            (lo, hi), (narrow, wide), most = rules["sides"], rules["aspect"], rules["pixels"]
            if mb > PICTURE_MB or (kind == "shot" and mb >= PICTURE_MB):
                raise ValueError(f"{param}: {path.name} is {mb:.1f} MB; {model} takes pictures "
                                 f"{'under' if kind == 'shot' else 'up to'} {PICTURE_MB} MB")
            if min(w, h) < lo or (hi and max(w, h) > hi):
                raise ValueError(f"{param}: {path.name} is {w}x{h}; {model} takes pictures with sides of "
                                 + (f"{lo} to {hi} pixels" if hi else f"at least {lo} pixels"))
            if not narrow <= w / h <= wide:
                raise ValueError(f"{param}: {path.name} is {w}x{h}, {w / h:.3g} times as wide as high; {model} takes "
                                 f"{narrow:.3g} to {wide:g} times")
            if most and w * h > most:
                raise ValueError(f"{param}: {path.name} is {w}x{h}; {model} takes up to {most / 1e6:g} megapixels")
        out.append({"role": ROLES[param], "path": str(path.resolve()), "url": url, "alpha": alpha})
    return out


def _size(size: str, spec: dict, model: str) -> str:
    """A picture size the model takes, as it spells it: a named size, or WIDTHxHEIGHT within its pixel range."""
    named = {s.lower(): s for s in spec["sizes"]}
    if size.strip().lower() in named:
        return named[size.strip().lower()]
    m, (lo, hi) = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", size), spec["pixels"]
    if m and lo <= int(m[1]) * int(m[2]) <= hi and 1 / 16 <= int(m[1]) / int(m[2]) <= 16:
        return f"{int(m[1])}x{int(m[2])}"
    raise ValueError(f"size {size}: {model} makes {', '.join(spec['sizes'])}, or WIDTHxHEIGHT of {lo:,} to {hi:,} pixels "
                     "(such as 1280x720 or 2048x2048) at most 16 times as wide as high or as high as wide")


def _sound(path) -> bool | None:
    """Whether a file has sound to hear: an audio track that is not silent. None when ffmpeg cannot read the file,
    which is saved all the same."""
    import numpy as np

    from .media import capture, ffmpeg, probe
    try:
        if not probe(path)["audio"]:
            return False
        r = capture([ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-f", "f32le", "-"])  # at the file's own rate
    except (ValueError, OSError):
        return None
    a = np.frombuffer(r.stdout, np.float32)  # every channel's samples, not mixed down
    return None if r.returncode else bool(a.size) and float(np.abs(a).max()) > 1e-3


def _inputs(mine: dict) -> list[dict]:
    """A task's input pictures with their roles (a task booked before roles were kept had at most a first frame)."""
    return mine.get("inputs") or ([{"role": "first_frame", "path": mine["image"]}] if mine.get("image") else [])


def picture(cfg: dict, folder, prompt: str, size: str | None = None, transparent: bool = False, name: str | None = None,
            report=lambda frac, msg: None, references=None) -> dict:
    """One picture, from a prompt and any reference pictures whose subject or look it keeps. A transparent background
    needs a model that makes one (Seedream 5.5 does) and comes as a PNG."""
    folder = Path(folder).expanduser().resolve()
    model, refs = cfg["image_model"], list(references or [])
    spec = PICTURE_MODELS.get(model)
    if spec:
        if len(refs) > spec["references"]:
            raise ValueError(f"references: {model} takes up to {spec['references']} pictures, not {len(refs)}")
        if size:
            size = _size(size, spec, model)
    given = _pictures([("references", r) for r in refs], "picture", spec and model)
    if spec and transparent:
        if not spec["transparent"]:
            raise ValueError(f"transparent: {model} makes no transparent pictures; {MODELS['image']} does")
        if spec["transparent"] == "one" and (len(given) != 1 or not given[0]["alpha"]):
            raise ValueError(f"transparent: {model} makes a transparent picture only from one reference picture that is "
                             f"transparent itself; {MODELS['image']} makes one from a prompt")
    urls, paths = [g["url"] for g in given], [g["path"] for g in given]
    body = {"model": model, "prompt": prompt, "watermark": False, **({"size": size} if size else {}),
            **({"image": urls[0] if len(urls) == 1 else urls} if urls else {}),
            **({"output_format": "png", "background": "transparent"} if transparent else {}), **cfg["extra"].get("image", {})}
    backend = media_providers.adapter(cfg)
    route, body = backend.image_request(body)
    shown = {**body, **({"image": paths[0] if len(paths) == 1 else paths} if paths else {})}
    t0 = time.time()
    _book(folder, 1, 0, cfg, at=t0)
    report(0.1, f"requesting picture from {cfg['host']}")
    try:
        j = _call(cfg, "POST", route, body, timeout=180)
        if not isinstance(j, dict):
            raise Unknown(f"unexpected reply from {cfg['host']}: {json.dumps(j)[:300]}")
        j = backend.image_reply(j)
        data = j.get("data")
        d = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
        if d.get("error") or not (d.get("b64_json") or d.get("url")):
            usage = j.get("usage")
            if backend.name != "ark":
                raise Unknown(f"{cfg['host']} returned no usable picture")
            if isinstance(usage, dict) and usage.get("generated_images"):
                raise Unknown(f"{cfg['host']} counted a picture as made but sent none: {json.dumps(j.get('data'))[:300]}")
            raise GenError(f"no picture came back from {cfg['host']}: {json.dumps(j.get('data'))[:300]}")
    except Unknown as e:
        raise GenError(f"{e} after the picture request went out: the provider may have made the picture and charged for "
                       "it, so it stays counted. A picture comes only in that reply, so there is nothing to fetch: ask "
                       "again for it") from None
    except Exception:
        _book(folder, -1, 0, None, at=t0)
        raise
    report(0.8, "saving picture")
    try:
        data = base64.b64decode(d["b64_json"], validate=True) if d.get("b64_json") else _download(d["url"])
        if backend.name != "ark":
            from io import BytesIO
            from PIL import Image
            try:
                with Image.open(BytesIO(data)) as picture_file:
                    picture_file.verify()
            except (OSError, SyntaxError):
                raise GenError("The returned image is unreadable") from None
    except (GenError, ValueError) as e:
        raise GenError(f"{e}: the provider made the picture, so it stays counted; ask again for it") from None
    ext = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "webp" if data[8:12] == b"WEBP" else "jpg"
    path = _target(folder, name, prompt, ext)
    path.write_bytes(data)
    secs = round(time.time() - t0, 1)
    _record(path, {"model": model, "provider": cfg["host"], "prompt": prompt, "references": paths,
                   "inputs": [{"role": g["role"], "path": g["path"]} for g in given], "request": shown,
                   "usage": j.get("usage"), "seconds": secs,
                   "license": f"made with {model} through {cfg['host']}; use under that provider's terms"})
    report(1.0, "done")
    return {"path": str(path), "kind": "picture", "seconds": secs, "usage": j.get("usage"), "request": shown,
            "notes": [] if spec or backend.name != "ark" else [_unchecked(model)]}


def video(cfg: dict, folder, prompt: str | None = None, seconds: int | None = None, ratio: str | None = None, draft: bool = False,
          from_draft: str | None = None, image: str | None = None, resolution: str | None = None, name: str | None = None,
          wait: float = WAIT, report=lambda frac, msg: None, cancel=None, references=None, last_image: str | None = None,
          audio: bool = False) -> dict:
    """One shot. A draft is a quick 480p look without sound; from_draft makes the finished shot from a draft the agent
    liked (on Ark at 1080p or 4k). image is the first frame and last_image the last (no real person's face), and the
    shot then takes the first one's shape; references are pictures whose subject or look the shot keeps instead.
    audio asks the model for sound made with the shot."""
    folder = Path(folder).expanduser().resolve()
    refs = list(references or [])
    backend = media_providers.adapter(cfg)
    if not cfg.get("video_model"):
        raise ValueError("The OpenAI adapter makes pictures. Select ark or vertex for video.")
    if from_draft and not backend.lists_jobs:
        raise ValueError("Only Ark can finish a draft. Use a new prompt with Veo.")
    if seconds is None:
        seconds = backend.seconds
    if from_draft:
        if image or last_image or refs or draft or ratio:
            raise ValueError("from_draft: the finished shot keeps the draft's prompt, pictures, length and shape: pass only "
                             "from_draft, and resolution for 4k")
        if audio:
            raise ValueError("audio: a draft's finished shot keeps the draft's sound, and framx makes drafts without sound: "
                             "for a shot with sound, ask for it without draft")
        where = _read(feedback.data_dir() / KNOWN).get(from_draft, {}).get("folder")  # a draft made for another folder
        mine = _task(folder, from_draft) or (where and _task(Path(where), from_draft)) or {}
        if mine:
            _same_service(backend, cfg, mine)
        if where and not mine and _read(Path(where) / LEDGER).get("pending"):
            raise ValueError(f"from_draft: the booking of {from_draft} for {where} was cut short: call generate with that "
                             'folder and task="pending" to finish it, then ask for the finished shot')
        if prompt and mine.get("prompt") and prompt != mine["prompt"]:
            raise ValueError("from_draft: the finished shot keeps the draft's prompt: for another prompt, make a new draft")
        model = (mine.get("request") or {}).get("model") or cfg["video_model"]
        spec, res = VIDEO_MODELS.get(model), (resolution or "1080p").lower()
        if spec and not spec["draft"]:
            raise ValueError(f"from_draft: {model} makes no drafts")
        if spec and res not in FINAL:
            raise ValueError(f"resolution {resolution}: a draft's finished shot is {' or '.join(FINAL)}")
        d = _call(cfg, "GET", f"/contents/generations/tasks/{from_draft}")
        if d.get("status") != "succeeded" or not d.get("draft"):
            raise ValueError(f"from_draft: {from_draft} is not a finished draft ({d.get('status')})")
        seconds = int(d.get("duration") or seconds)
        prompt, image, inputs, audio = mine.get("prompt"), mine.get("image"), _inputs(mine), bool(mine.get("audio"))
        body = {"model": model, "content": [{"type": "draft_task", "draft_task": {"id": from_draft}}], "resolution": res,
                "watermark": False}
        shown = json.loads(json.dumps(body))
    else:
        model = cfg["video_model"]
        spec = VIDEO_MODELS.get(model)
        if not prompt:
            raise ValueError("give a prompt for the shot, or from_draft")
        if last_image and not image:
            raise ValueError("last_image: give image too, the picture the shot starts on")
        if refs and image:
            raise ValueError("references: a shot takes reference pictures or a first (and last) frame, not both: keep the "
                             "pictures in references, or start the shot from image")
        if audio and draft and not DRAFT_SOUND:
            raise ValueError("audio: framx makes drafts without sound, since no real call has shown that a draft's finished "
                             "shot keeps it: leave out draft for a shot with sound")
        seconds, res = int(seconds), "480p" if draft else (resolution or "720p").lower()
        if spec:
            lo, hi = spec["seconds"]
            if draft and not spec["draft"]:
                raise ValueError(f"draft: {model} makes no drafts; "
                                 + ", ".join(m for m, s in VIDEO_MODELS.items() if s["draft"]) + " does")
            if not lo <= seconds <= hi:
                raise ValueError(f"seconds: {model} makes shots of {lo} to {hi} s")
            if res not in spec["resolutions"]:
                raise ValueError(f"resolution {resolution}: {model} makes {', '.join(spec['resolutions'])}")
            if ratio and not image and ratio not in RATIOS:
                raise ValueError(f"ratio {ratio}: give one of {', '.join(RATIOS)}")
            if len(refs) > spec["references"]:
                raise ValueError(f"references: {model} takes up to {spec['references']} pictures, not {len(refs)}")
        elif seconds < 1:
            raise ValueError("seconds: give the shot's length in whole seconds")
        given = [("image", image)] * bool(image) + [("last_image", last_image)] * bool(last_image) \
            + [("references", r) for r in refs]
        pictures = _pictures(given, "shot", spec and model)
        content = [{"type": "text", "text": prompt}] + [
            {"type": "image_url", "image_url": {"url": x["url"]}, "role": "reference_image" if x["role"] == "reference"
             else x["role"]} for x in pictures]
        body = {"model": model, "content": content, "duration": seconds, "watermark": False, "generate_audio": bool(audio),
                "resolution": res, **({"ratio": "adaptive"} if image and backend.name == "ark" else {"ratio": ratio} if ratio else {}),
                **({"draft": True} if draft else {})}
        shown = json.loads(json.dumps(body))
        for item, x in zip(shown["content"][1:], pictures):
            item["image_url"]["url"] = x["path"]
        inputs = [{"role": x["role"], "path": x["path"]} for x in pictures]
        image = image and inputs[0]["path"]
    body.update(cfg["extra"].get("video", {}))
    shown.update(json.loads(json.dumps(cfg["extra"].get("video", {}))))  # the request as sent, pictures as paths
    route, body = backend.video_request(body)
    if backend.name == "vertex":
        instance = {"prompt": prompt, **({"image": image} if image else {})}
        shown = {**body, "instances": [instance]}
    size = len(json.dumps(body)) if (spec or backend.name == "vertex") and inputs else 0
    if size > REQUEST_MB * 1e6:
        raise ValueError(f"the pictures come to {size / 1e6:.0f} MB as sent, and {cfg['host']} takes a request of up to "
                         f"{REQUEST_MB} MB: send fewer or smaller pictures")
    entry = {"kind": "draft" if draft else "video", "model": model, "prompt": prompt, "seconds": seconds, "name": name,
             "provider": backend.name, "service": _service(cfg),
             "image": image, "inputs": inputs, "audio": bool(audio), "request": shown}
    notes = [] if spec or backend.name != "ark" else [_unchecked(model)]
    with _sending():
        got, note, waiting = _settle(cfg, folder)
        if waiting:
            raise GenError(note)
        if not got:
            report(0.05, f"submitting video task to {cfg['host']}")
            sent = time.time()
            _book(folder, 0, seconds, cfg, pending={**entry, "sent": sent}, at=sent)
            try:
                reply = _call(cfg, "POST", route, body)
                tid = backend.task_id(reply, model) if isinstance(reply, dict) else None
                if not tid:
                    raise Unknown(f"{cfg['host']} sent no task id ({json.dumps(reply)[:200]})")
            except Unknown as e:
                _book(folder, 0, 0, None, pending={**entry, "sent": sent, "failed": time.time()})
                if not backend.lists_jobs:
                    raise GenError(f"{e}. The request may still be running. Its {seconds} s stay counted. "
                                   "Supply its full Vertex operation name as task. Do not repeat the request.") from None
                raise GenError(f"{e} after the shot request went out: the provider may be making the shot, so its "
                               f"{seconds} s stay counted. framx looks for its task before it sends another shot for this "
                               'folder: call generate with folder and task="pending" to look now') from None
            except Exception:
                _book(folder, 0, -seconds, None, pending={}, at=sent)
                raise
            _book(folder, 0, 0, None, {**entry, "id": tid, "submitted": sent, "status": "submitted"}, pending={})
    if got:  # the earlier request's shot, not this one's
        same = (_task(folder, got) or {}).get("request") == shown
        note += (": it is the shot this call asks for (the same prompt, settings and picture paths)" if same
                 else ". This call's own request was not sent: ask again for it")
        try:
            r = fetch(cfg, folder, got, wait, report=report, cancel=cancel)
        except GenError as e:
            raise GenError(f"{note}. {e}") from None
        return {**r, "notes": [note]}
    r = fetch(cfg, folder, tid, wait, report=report, cancel=cancel)
    return {**r, "notes": [*([note] if note else []), *notes]}


def fetch(cfg: dict, folder, task_id: str, wait: float = WAIT, report=lambda frac, msg: None, cancel=None) -> dict:
    """The shot a task makes, waiting up to `wait` seconds: saved once it is done, its seconds given back if it failed,
    or {"task": id, "status": ...} while it runs. Fetching it again never makes it again. task_id "pending" looks for
    the task of the folder's shot request that got no reply; while the folder waits on that request, another task id
    is taken over for it if the provider lists that task from around then."""
    folder = Path(folder).expanduser().resolve()
    note = None
    if task_id == "pending" or (_task(folder, task_id) is None and _read(folder / LEDGER).get("pending")):
        with _sending():
            got, note, _ = _settle(cfg, folder, None if task_id == "pending" else task_id)
        if task_id == "pending" and not got:
            return {"note": note or "no shot request for this folder is waiting for a reply"}
        task_id = got or task_id
    try:
        r = _fetch(cfg, folder, task_id, wait, report, cancel)
    except GenError as e:
        raise GenError(f"{note}. {e}" if note else str(e)) from None
    return {**r, "notes": [note]} if note else r


def _fetch(cfg: dict, folder: Path, task_id: str, wait: float, report, cancel) -> dict:
    mine = _task(folder, task_id)
    if mine is None:
        raise ValueError(f"task {task_id} was not started for {folder}: give the folder it was started for")
    backend = media_providers.adapter(cfg)
    _same_service(backend, cfg, mine)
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
            j = backend.poll(_call, cfg, mine.get("model"), task_id)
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
                _book_held(folder, 0, -mine["seconds"], None, {"id": task_id, "status": status}, at=mine.get("submitted"))
        err = j.get("error") or {}
        raise GenError(f"the shot was not made ({status}): {err.get('message') or err or 'no reason given'}; its "
                       f"{mine['seconds']} s were given back")
    report(0.92, "downloading generated shot")
    content = j.get("content") or {}
    try:
        if content.get("b64"):
            try:
                data = base64.b64decode(content["b64"], validate=True)
            except (ValueError, TypeError):
                raise GenError("Video bytes were incomplete.") from None
            if data[4:8] != b"ftyp":
                raise GenError("The returned shot is not an MP4.")
        elif content.get("video_url"):
            data = _download(content["video_url"])
        else:
            raise GenError(f"task {task_id} finished but {cfg['host']} sent no link to the shot")
    except GenError as e:
        raise GenError(f"{e}{again}") from None
    secs = round(time.time() - mine["submitted"], 1)
    inputs = _inputs(mine)
    with feedback.locked():  # two fetches of one task (a wait that ran out, then generate task=...) save it once
        now = _task(folder, task_id) or {}
        if now.get("status") == "saved":
            return {"path": now["path"], "kind": "video", "task": task_id, "saved_before": True}
        path = _target(folder, mine.get("name"), mine.get("prompt") or "shot", "mp4")
        path.write_bytes(data)
        sound = _sound(path)
        _record(path, {"model": j.get("model") or mine.get("model") or cfg["video_model"], "provider": cfg["host"],
                       "prompt": mine.get("prompt"), "references": [x["path"] for x in inputs], "inputs": inputs,
                       "sound": sound, "request": mine["request"], "task": task_id, "draft": bool(j.get("draft")),
                       "from_draft": j.get("draft_task_id"), "usage": j.get("usage"), "seconds": secs,
                       "license": f"made with {j.get('model') or mine.get('model') or cfg['video_model']} through "
                                  f"{cfg['host']}; use under that provider's terms"})
        _book_held(folder, 0, 0, None, {"id": task_id, "status": "saved", "path": str(path)})
    report(1.0, "done")
    return {"path": str(path), "kind": "video", "task": task_id, "seconds": secs, "usage": j.get("usage"),
            "draft": bool(j.get("draft")), "resolution": j.get("resolution"), "sound": sound, "request": mine["request"]}


def report(r: dict, folder, cfg: dict) -> str:
    """The result as the agent reads it."""
    lines = list(r.get("notes") or [])
    if "note" in r:
        return "\n".join([*lines, r["note"], left(Path(folder), cfg)])
    if "path" not in r:
        return "\n".join([*lines, f"task {r['task']} is still {r['status']} after {r['waited']} s. Call generate with folder "
                                  f"and task={r['task']} to fetch it when it is done; it is not made again or counted "
                                  f"again. {left(Path(folder), cfg)}."])
    if r.get("saved_before"):
        return "\n".join([*lines, f"task {r['task']} was saved before as {r['path']}"])
    from .media import probe
    i = probe(r["path"])
    what = f"{i['width']}x{i['height']}" + (
        f", {i['duration']:.2f} s at {i['fps']:g} fps, "
        + {True: "with sound", False: "no sound"}.get(r.get("sound"), "sound not checked")
        if r["kind"] == "video" else "")
    tokens = (r.get("usage") or {}).get("completion_tokens") or (r.get("usage") or {}).get("total_tokens")
    lines += [f"saved {r['path']} ({what}), made in {r['seconds']:g} s" + (f", {tokens:,} tokens" if tokens else ""),
              f"how it was made is in {made_path(r['path']).name} beside it (AI-generated: say so when you hand the video over)"]
    if r["kind"] == "video" and r.get("draft"):
        lines.append(f"a 480p draft, task {r['task']}: look at it, then pass from_draft={r['task']} for the finished shot "
                     "(the same seconds count again), or change the prompt")
    lines.append(left(Path(folder), cfg))
    return "\n".join(lines)
