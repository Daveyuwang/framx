"""The framx app: brief an agent, watch it cut, change the edit on its timeline and see what framx remembers.
A small web server on 127.0.0.1 that answers only requests carrying its random key: in the first address,
then in a cookie the first page load sets."""
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
import urllib.parse
import wave
from collections import deque
from concurrent.futures import CancelledError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import (__version__, app_media, checks, cloud, drafts, edit, edit_log, habits, lessons, library_search, local_cut,
               memory, proposals, reference_cuts, review, runs, saved_comparison, sequence, storage)
from .runs import uid
from .agent_settings import settings, settings_path as settings_path, update_settings, resolve

UI = Path(__file__).with_name("ui")
# A closed list. A file placed beside the app cannot become a server route.
UI_MODULES = """
    api app carry-draft i18n clip-library compare draft draft-model draft-preview edit-list editor editor-assistant editor-checks
    editor-assets editor-blur editor-clips editor-framing editor-inspector editor-layers editor-project editor-script editor-shell
    editor-stage playhead stage-geometry stage-layers stage-media
    editor-timeline editor-utils editor-viewer follow-shots frame-notes framing handoff kept-draft live-layout memory motion-title
    new-clip problems project-backup proposal quick-cut review-pin settings speech start storyboard subtitles timeline timeline-edit version-review versions video-prompts
""".split()
ASSETS = {
    **{f"/{name}.js": "text/javascript; charset=utf-8" for name in UI_MODULES},
    "/en.json": "application/json; charset=utf-8",
    "/zh.json": "application/json; charset=utf-8",
    "/app.css": "text/css; charset=utf-8",
    "/review-card.html": "text/html; charset=utf-8",
    "/agents.svg": "image/svg+xml",
    "/inter.woff2": "font/woff2",
}
SHAPES = ("source", "1920x1080", "1080x1920", "1080x1350", "1080x1080")


def scene_size(size, purpose, *, prof=None):
    if size:
        if size not in SHAPES[1:]:
            raise ValueError("choose a shape for the new scene")
        return size
    default = memory.defaults(purpose, prof=prof).get("size")
    return default if default in SHAPES[1:] else "1920x1080"


def videos_path() -> Path:
    return storage.data_dir() / "videos.json"


def indexed(path) -> dict | None:
    try:
        meta = storage.read_json(edit.index_dir(path) / "meta.json")
    except (OSError, ValueError):
        return None
    return meta if edit.current(meta, path) else None


def videos() -> list[dict]:
    out = []
    for v in storage.read_json(videos_path(), []):
        p = Path(v["path"])
        if p.is_file():
            meta = indexed(p)
            out.append({**v, "id": uid(p), "name": p.name, "indexed": bool(meta),
                        "sentences": meta["n_sentences"] if meta else None})
    return sorted(out, key=lambda v: -v["added"])


def add_video(path: str) -> dict:
    from .media import probe
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"{path}: no such file")
    info = probe(p)
    if not info["width"] or not info["duration"]:
        raise ValueError(f"{p.name} is not a video")
    with storage.locked():
        rows = [r for r in storage.read_json(videos_path(), []) if r["path"] != str(p)]
        rows.append({"path": str(p), "added": time.time(), "duration": info["duration"],
                     "size": f"{info['width']}x{info['height']}", "audio": bool(info["audio"])})
        storage.write_json(videos_path(), rows)
    return next(v for v in videos() if v["path"] == str(p))


def clips(*, with_checks=False, query=None, clip_id=None) -> list[dict]:
    """Every video framx rendered that still exists, newest first."""
    term = library_search.query_term(query) if query is not None else None
    # A clip ID is the first 10 digits of the 12-digit render record key.
    # A single thumbnail or video range should read only the matching record.
    pattern = "*.json"
    if clip_id is not None:
        if not re.fullmatch(r"[0-9a-f]{10}", clip_id):
            return []
        pattern = clip_id + "??.json"
    out = []
    for path in (storage.cache_dir() / "renders").glob(pattern):
        try:
            rec = json.loads(path.read_text())
            o = Path(rec["output"])
            stat = o.stat()
        except (OSError, ValueError, KeyError):
            continue
        if "timeline" not in rec:
            continue
        st = rec["settings"]
        files = list(dict.fromkeys(p for c in rec["timeline"]["video"]
                                  if (p := c.get("source") or c.get("image") or (c.get("sequence") or {}).get("pattern"))))
        row = {"id": uid(o), "output": str(o), "name": o.name, "source": rec.get("source"),
               "source_name": Path(files[0]).name if len(files) == 1 else f"{len(files)} files" if files else "titles",
               "size": st.get("size"), "purpose": st.get("purpose"), "duration": round(rec["timeline"]["duration"], 2),
               "captions": st.get("captions"), "time": stat.st_mtime}
        if term and not library_search.select(row, rec, stat, term):
            continue
        if with_checks:
            report = checks.latest(path, str(stat.st_mtime_ns)) if stat.st_mtime_ns == rec.get("mtime") else None
            row.update(issues=len(report["findings"]) if report else None, draft=drafts.of(rec).get("time"))
        out.append(row)
    return sorted(out, key=lambda c: -c["time"])


def clip(cid: str) -> dict:
    found = next((c for c in clips(clip_id=cid) if c["id"] == cid), None)
    if not found:
        raise LookupError("no such clip: it may have been moved or deleted")
    return found


def clip_state(cid: str, start: str | None = None) -> dict:
    c = clip(cid)
    review.reopen(c["output"])
    st = review.state(c["output"])
    for x in st["clips"]:
        x["source_id"] = uid(x["source"]) if x["source"] else None
    spoken = next((x for x in st["clips"] if x["words"]), None)  # the transcript shown beside the clip
    first = spoken or next((x for x in st["clips"] if x["kind"] == "clip"), None)
    # Nanosecond timestamps exceed the exact integer range in a browser.
    version = str(st["version"])
    check = checks.latest(review.record_path(c["output"]), version) if str(Path(c["output"]).stat().st_mtime_ns) == version else None
    st.update(library=storage.library_overrides(), id=cid, version=version, check=check,
              source_id=first["source_id"] if first else None, runs=runs.for_output(c["output"]))
    return drafts.attach(st, review.record(c["output"]), start)


NAMING = threading.Lock()


def output_for(video: str | None, purpose: str | None, count: int = 1) -> list[str]:
    """Where a run's clips go: one name, or for several candidates the same name with -a, -b and so on."""
    # The renderer reports resolved paths. Aliases must keep the same candidate order on reload.
    folder = Path(settings()["clips"]).expanduser().resolve()
    stem = re.sub(r"[^\w-]+", "-", f"{Path(video).stem} {purpose or 'clip'}".lower()).strip("-")[:80] if video else "scene"
    taken = {o for m in runs.recent(200) for o in [m.get("output"), *(m.get("outputs") or [])]}  # not written yet
    tags = [""] if count == 1 else [f"-{chr(ord('a') + k)}" for k in range(count)]
    n = 1
    while True:
        paths = [folder / f"{stem}{'' if n == 1 else f'-{n}'}{t}.mp4" for t in tags]
        if not any(p.exists() or str(p) in taken for p in paths):
            return [str(p) for p in paths]
        n += 1


def find_video(vid: str) -> dict:
    """A recording in the library, or a source clip of a video framx rendered."""
    v = next((v for v in videos() if v["id"] == vid), None)
    if v:
        return v
    src = None
    for c in clips():
        if c.get("source") and uid(c["source"]) == vid:
            src = c["source"]
            break
        try:
            rec = review.record(c["output"])
        except (OSError, ValueError, LookupError):
            continue
        for item in rec.get("timeline", {}).get("video") or []:
            p = item.get("source")
            if p and uid(p) == vid:
                src = p
                break
        if src:
            break
    if not src or not Path(src).is_file():
        raise LookupError("no such recording")
    return {"id": vid, "path": src, "name": Path(src).name, "indexed": bool(indexed(src))}


def transcript(vid: str, words: bool = False) -> dict:
    v = find_video(vid)
    if not v["indexed"]:
        return {**v, "sentences": None}
    idx = edit.Index(v["path"])
    if words:
        v = {**v, "words": review.word_range(idx.words, 0, len(idx.words)), "context": review.CONTEXT}
    return {**v, "sentences": [{k: s[k] for k in ("i", "s", "e", "w0", "w1", "text")} for s in idx.sentences]}


def sentence_audio(path: str, number: int) -> bytes:
    """The original sound between the same word boundaries that Add sends to the renderer."""
    from . import sound
    idx = edit.Index(path)
    if not 0 <= number < len(idx.sentences):
        raise LookupError("That sentence is no longer in the transcript.")
    s = idx.sentences[number]
    start, end = edit.span(idx.words, s["w0"], s["w1"])
    samples = sound.decode(path, start, end - start)[:round((end - start) * sound.RATE)]
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((2, 2, sound.RATE, 0, "NONE", "not compressed"))
        wav.writeframes((samples.clip(-1, 1) * 32767).astype("<i2").tobytes())
    return buffer.getvalue()


def thumb(path: str, t: float, width: int = 480) -> bytes:
    """A small picture of a video, cached by the file's path, size and time."""
    from .media import frames
    p = Path(path)
    st = p.stat()
    key = hashlib.sha1(f"{p}|{st.st_size}|{st.st_mtime_ns}|{t:.6f}|{width}|hold".encode()).hexdigest()[:16]
    cached = storage.cache_dir() / "thumbs" / f"{key}.jpg"
    if not cached.exists():
        cached.parent.mkdir(parents=True, exist_ok=True)
        picture = frames(p, [t], width)[0][1]
        with tempfile.TemporaryDirectory(dir=cached.parent) as folder:
            temp = Path(folder) / cached.name
            temp.write_bytes(picture)
            temp.replace(cached)
    return cached.read_bytes()


def remembers() -> dict:
    """The profile as the page shows it: typed defaults, rules, grounded examples, suggestions and check lessons."""
    library = clips()
    clip_ids = {c["output"]: c["id"] for c in library}
    with storage.locked():
        prof = memory.profile()
        history = edit_log.edits(include_chat=True, include_rejected=True, include_revisions=True)
        suggestions = habits.suggestions(include_dismissed=True, rows=history)
    sources = {e["id"]: e.get("source") or e.get("output") for e in history if e.get("kind") != "proposal_rejected"}
    evidence = {e["id"]: {"id": e["id"], "time": e.get("time"), "name": Path(e["output"]).name,
                          "clip_id": clip_ids.get(e["output"]), "purpose": e.get("purpose")}
                for e in history if e.get("output")}
    rows = [{**evidence[e["id"]], "cost": e["cost"]} for e in history
            if e["id"] in evidence and e.get("cost") and e.get("kind", "review") == "review"]
    for r in prof["rules"]:
        r.update(version=memory.memory_version(r), active=memory.active(r, sources),
                 videos=memory.videos_behind(r, sources), stated=memory.stated(r))
    for d in prof["defaults"]:
        d["group"] = memory.place(d.get("purpose"))
    for r in prof["rules"]:
        r["group"] = memory.place(r.get("purpose"))
    for x in prof["examples"]:
        x["group"] = memory.place(x.get("purpose"))
        if x.get("output") in clip_ids:
            x["clip_id"] = clip_ids[x["output"]]
    pats = lessons.patterns()
    lesson_rows = [{"kind": k, "found": r["found"], "fixed": r["fixed"], "left": r["left"], "pattern": k in pats,
                    "videos": r["videos"][-4:]}
                   for k, r in sorted(lessons.summary().items(), key=lambda kv: (-kv[1]["left"], -kv[1]["found"]))
                   if r["left"] > 0]
    purposes = list(dict.fromkeys(p for p in [*(c.get("purpose") for c in library),
                                              *(r.get("purpose") for r in prof["rules"]),
                                              *(d.get("purpose") for d in prof["defaults"]),
                                              *(x.get("purpose") for x in prof["examples"])] if p))
    accepted = [{"id": x["id"], "kind": x["kind"], "track": x["key"][1], "at": x["key"][2], "clip": Path(x["output"]).name, "scope": x["scope"],
                 "purpose": x["purpose"], "clip_id": clip_ids.get(x["output"])} for x in memory.accepted()]
    return {"profile": prof, "defaults": memory.display_defaults(prof), "edits": rows,
            "examples": prof["examples"], "evidence": evidence,
            "suggestions": [s for s in suggestions if not s["dismissed"]],
            "dismissed": [s for s in suggestions if s["dismissed"]],
            "lessons": lesson_rows, "proposals": habits.proposal_stats(), "purposes": purposes, "accepted": accepted}


def models(sessions: dict, prefs: dict, *, choices=True) -> dict:
    return {agent: resolve(prefs, agent, sessions.get(agent), choices=choices) for agent in runs.NAMES}


def services() -> dict:
    try:
        cfg = cloud.config()
        listener = {"configured": bool(cfg), "host": cfg and cfg["host"], "model": cfg and cfg["model"]}
    except ValueError as e:
        listener = {"configured": False, "error": str(e)}
    from . import generate
    try:
        cfg = generate.config()
        maker = {"configured": bool(cfg), **(generate.describe(cfg) if cfg else {})}
    except ValueError as e:
        maker = {"configured": False, "error": str(e)}
    speech = {"configured": False}
    if os.getenv("FRAMX_VOICE_PROVIDER", "").strip().lower() == "elevenlabs":
        try:
            limits = generate.limits()
            if os.getenv("FRAMX_VOICE_API_KEY", "").strip():
                speech = {"configured": True, "chars": limits["voice_chars"], "daily": limits["daily_voice_chars"]}
            else:
                speech["error"] = "FRAMX_VOICE_API_KEY"
        except ValueError as e:
            speech["error"] = str(e)
    return {"cloud": listener, "generator": maker, "voice_cloud": speech}


def about(*, quick=False) -> dict:
    return {"version": __version__, "data": str(storage.data_dir()), "cache": str(storage.cache_dir()),
            **services(), "settings": settings(),
            "agents": [{"id": k, "name": v, "checking": True} for k, v in runs.NAMES.items()] if quick else runs.statuses()}


PICK = {"video": ("Choose a video to edit", '{"public.movie"}'),
        "reference": ("Choose a finished video as a reference", '{"public.movie"}'),
        "music": ("Choose music or other sound", '{"public.audio"}'),
        "assets": ("Choose videos, pictures or sounds", '{"public.movie", "public.image", "public.audio"}'),
        "more": ("Choose more videos and pictures to use", '{"public.movie", "public.image"}'),
        "picture": ("Choose a picture to put over the video", '{"public.image"}')}


def pick(kind="video") -> list[str]:
    """The Mac's own file picker; empty when the user cancels. "more" takes several files."""
    prompt, types = PICK[kind]
    many = " with multiple selections allowed" if kind in ("more", "assets") else ""
    script = (f'set chosen to (choose file with prompt "{prompt}" of type {types}{many})\n'
              'if class of chosen is not list then set chosen to {chosen}\nset out to ""\n'
              'repeat with f in chosen\nset out to out & POSIX path of f & linefeed\nend repeat\nout')
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if r.returncode:
        if "-128" in r.stderr:
            return []
        raise RuntimeError(f"the file picker failed: {r.stderr.strip()[:200]}")
    return [line for line in r.stdout.splitlines() if line.strip()]


def picked(path: str) -> dict:
    """What a chosen file is, for the page to place it: its length, or that it is a still picture."""
    from .media import probe
    from .timeline import IMAGES
    try:
        info = probe(path)
    except ValueError:
        return {}
    return {"still": path.lower().endswith(IMAGES), "duration": info["duration"], "video": bool(info["width"]),
            "audio": bool(info["audio"]), "picture": [info["width"], info["height"]] if info["width"] else None, "alpha": info["alpha"],
            "source_fps": None if info["alpha"] else info["fps"]}


def known_path(path: str) -> bool:
    p = Path(path).expanduser().resolve()
    ps = str(p)
    data_root = storage.data_dir().expanduser().resolve()
    clips_root = Path(settings()["clips"]).expanduser().resolve()
    outputs = [Path(c["output"]).expanduser().resolve() for c in clips()]
    return (any(ps == str(Path(v["path"]).expanduser().resolve()) for v in videos())
            or any(p == o or re.match(re.escape(f"{o.with_suffix('')} project") + r"( \d+)?(/|$)", ps) for o in outputs)
            or p.is_relative_to(data_root)
            or p == clips_root)


def app_state_path() -> Path:
    return storage.cache_dir() / "app.json"


def running_instance() -> dict | None:
    """Read the published state only while the standalone server is alive."""
    path = app_state_path()
    if not path.is_file():
        return None
    try:
        info = json.loads(path.read_text())
        pid, port, key = int(info["pid"]), int(info["port"]), str(info["key"])
        os.kill(pid, 0)
        import socket
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            pass
    except (OSError, ValueError, KeyError):
        return None
    return {"port": port, "key": key, "models": info.get("models", {})}


def running_app(route: str = "", eid: str = "") -> str | None:
    """If a standalone `framx app` process is alive on localhost, return its URL for `route`."""
    info = running_instance()
    if not info:
        return None
    port, key = info["port"], info["key"]
    q = f"k={key}" + (f"&eid={urllib.parse.quote(eid)}" if eid else "")
    return f"http://127.0.0.1:{port}/?{q}" + (f"#{route}" if route else "")


class App:
    """One server per process; the MCP server starts it on the first review call."""

    def __init__(self):
        from .app_jobs import TranscriptJobs, VersionJobs
        from .app_projects import Transfers
        self.server, self.key, self.lock = None, secrets.token_urlsafe(16), threading.Lock()
        self.layouts, self.laying_out = {}, threading.Lock()
        self.version_jobs = VersionJobs()
        self.transfers = Transfers()
        self.transcript_jobs = TranscriptJobs()
        self.proposals = {}
        self.models = {}  # the model of the harness session that opened the app, per agent
        self._waiter_lock = threading.Lock()
        self.sources = app_media.Sources()
        self.title_audio = deque(maxlen=32)
        self.opened = deque(maxlen=32)
        self.opened_changed = threading.Condition()
        self._waiters: dict[tuple[str, str], tuple[threading.Event, float]] = {}
        self._published = False

    def edit_state(self, cid, start=None):
        return self.sources.attach(clip_state(cid, start))

    def media_entry(self, path):
        return {"path": path, "name": Path(path).name, "media_id": self.sources.register(path), **picked(path)}

    def remember_sound(self, path):
        source = Path(path).resolve(strict=True)
        token = secrets.token_urlsafe(18)
        with self._waiter_lock:
            self.title_audio.append((token, source, saved_comparison.stamp(source.stat())))
        return token

    def chosen_sound(self, token):
        if token is None:
            return None
        with self._waiter_lock:
            for key, path, stamp in self.title_audio:
                if token == key and path.is_file() and not path.is_symlink() and saved_comparison.stamp(path.stat()) == stamp:
                    return path
        raise ValueError("That soundtrack changed or is no longer available. Choose it again.")

    def review_first_cut(self, run, target):
        """Only the new output and the agent selected at creation have permission for this one pass."""
        meta = run.meta
        path = Path(target)
        rendered = [ev.get("output") for ev in run.events if ev["kind"] == "clip"]
        if (not rendered or set(rendered) != {target} or meta.get("outputs") != [target]
                or meta.get("output") != target or path.resolve() != path
                or meta.get("turns") != 1 or run.cancel_event.is_set()):
            raise ValueError("The original handoff changed.")
        rec = review.record(target)
        if (rec.get("output") != target or rec.get("by") != "agent"
                or rec.get("rendered_at", 0) < meta["created"] or rec.get("outside")):
            raise ValueError("The first render no longer matches this run.")
        version = str(rec["mtime"])
        proposal = proposals.Proposal(target, {"version": version}, meta["want"], meta["agent"], meta["model"],
                                      saved=True, visual=True, original_brief=True)
        rid = proposal.run.id

        def expire():
            with self.lock:
                retired = self.proposals.pop(rid, None)
            if retired:
                retired.close()

        try:
            if any(meta[k] != proposal.run.meta[k] for k in ("agent", "model", "effort")):
                raise ValueError("The selected review agent changed.")
            with self.lock:
                self.proposals[rid] = proposal
                proposal.worker.start()
            expiry = threading.Timer(1800, expire)
            expiry.daemon = True
            expiry.start()
            run.emit("brief-review", id=rid, version=version, clip=uid(target))
        except Exception:
            with self.lock:
                self.proposals.pop(rid, None)
            proposal.close()
            raise

    def layout(self, rid: str, output: str, body: dict) -> dict:
        """Lay out a draft for its live picture, one at a time. Other shots or another shape end the layout under way. One that moved
        only a title waits for it, since both look at the same footage."""
        asks = json.dumps([body.get("clips"), body.get("settings")], sort_keys=True)
        asked, ended = self.layouts.get(rid) or (asks, threading.Event())
        if asked != asks:
            ended.set()
            ended = threading.Event()
        self.layouts[rid] = asks, ended
        with self.laying_out:
            try:
                return review.layout(output, body, ended)
            except CancelledError:
                raise ValueError("The draft has changed since.") from None

    def use_model(self, model: str):
        """Offer a compatible session hint to agents whose model is set to Auto."""
        m = model.split("/")[-1]  # without a provider prefix (anthropic/..., openai/...), which the agents' CLIs refuse
        low = m.lower()
        agent = "claude" if low.startswith(("claude", "sonnet", "opus", "haiku", "fable")) else \
            "codex" if low.startswith(("gpt", "codex", "o1", "o3", "o4", "o5")) else None
        if agent:
            self.models[agent] = m

    def start(self, port=0) -> int:
        if self.server is not None:
            return self.server.server_address[1]
        with self.lock:
            if not self.server:
                self.server = ThreadingHTTPServer(("127.0.0.1", port), handler(self))
                self.server.daemon_threads = True
                threading.Thread(target=self.server.serve_forever, daemon=True).start()
                threading.Thread(target=runs.statuses, daemon=True).start()  # so the first page has them ready
            return self.server.server_address[1]

    def publish(self) -> None:
        """Record this standalone app's localhost port and key (mode 0600) so MCP sessions can reuse it."""
        port = self.start()
        path = app_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"pid": os.getpid(), "port": port, "key": self.key, "models": self.models}))
        tmp.chmod(0o600)
        os.replace(tmp, path)
        self._published = True

    def unpublish(self) -> None:
        if not self._published:
            return
        path = app_state_path()
        try:
            if path.is_file() and json.loads(path.read_text()).get("pid") == os.getpid():
                path.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
        self._published = False

    def register_waiter(self, clip_id: str, eid: str):
        if not eid:
            raise ValueError("a review ID is required")
        now = time.monotonic()
        with self._waiter_lock:
            self._waiters = {k: v for k, v in self._waiters.items() if v[1] > now}
            self._waiters.setdefault((clip_id, eid), (threading.Event(), now + 1800))

    def has_waiter(self, clip_id: str, eid: str) -> bool:
        with self._waiter_lock:
            return (clip_id, eid) in self._waiters

    def wait_done(self, clip_id: str, eid: str, timeout: float) -> bool:
        with self._waiter_lock:
            row = self._waiters.get((clip_id, eid))
        if row is None:
            raise LookupError("unknown review")
        return row[0].wait(min(10, max(0, timeout)))

    def unregister_waiter(self, clip_id: str, eid: str):
        with self._waiter_lock:
            self._waiters.pop((clip_id, eid), None)

    def _review_waiters(self, clip_id: str, eid: str | None) -> list:
        """The live waiters a review of this clip can reach. Call with the waiter lock held."""
        now = time.monotonic()
        return [event for (cid, key), (event, expires) in self._waiters.items()
                if cid == clip_id and (not eid or key == eid) and expires > now]

    def reviewing(self, clip_id: str, eid: str | None = None) -> bool:
        """Whether an agent waits for this review to end, so the editor offers Done reviewing."""
        with self._waiter_lock:
            hits = self._review_waiters(clip_id, eid)
            return len(hits) == 1 and not hits[0].is_set()

    def notify_done(self, clip_id: str, eid: str | None = None) -> int:
        with self._waiter_lock:
            hits = self._review_waiters(clip_id, eid)
            if len(hits) != 1 or hits[0].is_set():
                return 0
            hits[0].set()
            return 1

    def url(self, route="", port=0, eid: str = "") -> str:
        q = f"k={self.key}" + (f"&eid={urllib.parse.quote(eid)}" if eid else "")
        return f"http://127.0.0.1:{self.start(port)}/?{q}" + (f"#{route}" if route else "")

    def clip_url(self, output, port=0, eid: str = "") -> str:
        out = str(Path(output).expanduser().resolve())
        review.reopen(out)
        return self.url(f"/clip/{uid(out)}", port, eid=eid)


def open_page(url: str) -> bool:
    """Open the page in the default browser, unless FRAMX_NO_BROWSER is set."""
    if os.environ.get("FRAMX_NO_BROWSER"):
        return False
    try:
        return subprocess.run(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=3).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # stdout belongs to the MCP connection
            pass

        @property
        def port(self) -> int:
            return app.server.server_address[1]

        def host_ok(self) -> bool:
            host = self.headers.get("Host")
            # A browser sends the cookie to every port of this Mac. Pages there have it too, but not our origin.
            return (host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")
                    and self.headers.get("Origin", f"http://{host}") == f"http://{host}")

        def key_ok(self, query: dict) -> bool:
            jar = dict(c.strip().split("=", 1) for c in (self.headers.get("Cookie") or "").split(";") if "=" in c)
            key = query.get("k", [""])[0] or self.headers.get("X-Framx-Key") or jar.get(f"framx{self.port}", "")
            return secrets.compare_digest(key, app.key)

        def reply(self, code: int, body: bytes, ctype="application/json", headers=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "SAMEORIGIN")  # Studio frames its review card
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, obj, code=200):
            self.reply(code, json.dumps(obj).encode())

        def body(self) -> dict:
            return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

        def route(self):
            url = urllib.parse.urlparse(self.path)
            query, path = urllib.parse.parse_qs(url.query), url.path
            if not self.host_ok():
                return self.reply(403, b"forbidden", "text/plain")
            if path in ASSETS:
                if path == "/review-card.html":
                    from .mcp_app import card_page
                    return self.reply(200, card_page().encode(), ASSETS[path])
                return self.reply(200, (UI / path[1:]).read_bytes(), ASSETS[path])
            if not self.key_ok(query):
                return self.reply(403, b"Open framx with the address `framx app` printed.", "text/plain; charset=utf-8")
            if path == "/":
                cookie = f"framx{self.port}={app.key}; Path=/; HttpOnly; SameSite=Strict"
                # Both values are allowlisted before embedding them in the local page.
                prefs = settings()
                page = (UI / "index.html").read_bytes().replace(b"{{appearance}}", prefs["appearance"].encode())
                page = page.replace(b"{{language}}", prefs["language"].encode())
                return self.reply(200, page, "text/html; charset=utf-8", [("Set-Cookie", cookie)])
            parts = path.strip("/").split("/")
            if parts[0] != "api" or len(parts) < 2:
                return self.reply(404, b"not found", "text/plain")
            post = self.command == "POST"
            what, rid, sub = parts[1], parts[2] if len(parts) > 2 else None, parts[3] if len(parts) > 3 else None
            if what in ("home", "agents"):
                prefs = settings()
                data = {"settings": prefs}
                if what == "home":
                    review.follow_renames()
                    data.update(library=storage.library_overrides(), videos=videos(), clips=clips(with_checks=True),
                                runs=runs.recent(12), exports=app.version_jobs.active())
                if what == "agents" or not query.get("quick"):
                    data.update(agents=runs.statuses(), models=models(app.models, prefs, choices=False))
                return self.send_json(data)
            if what == "restore" and post:
                return self.send_json(app.transfers.restore())
            if what == "transfer" and post:
                return self.send_json(app.transfers.confirm(self.body()))
            if what == "find-clips" and post:
                return self.send_json({"clips": clips(with_checks=True, query=self.body().get("query") or "")})
            if what == "about":
                if query.get("fresh"):
                    runs.statuses(fresh=True)
                info = about(quick=bool(query.get("quick")))
                return self.send_json({**info, "models": models(app.models, info["settings"])})
            if what == "settings":
                prefs = update_settings(self.body(), app.models) if post else settings()
                if query.get("models"):
                    return self.send_json({"settings": prefs, "models": models(app.models, prefs)})
                return self.send_json(prefs)
            if what == "source" and rid and not post:
                path, proof, *frames = app.sources.lookup(rid)
                if sub == "thumb":
                    if proof != saved_comparison.stamp(path.stat()):
                        raise ValueError("The source changed. Reopen this clip.")
                    return self.reply(200, thumb(str(path), 0), "image/jpeg")
                from .media import photo
                shown = sequence.movie(json.loads(*frames), hevc="hevc" in query) if frames else Path(photo(path))  # as the movie has it
                return self.file(str(shown), proof=proof if shown == path else None, ctype=app_media.TYPES[shown.suffix.lower()])
            if what == "import" and post:
                if self.headers.get("X-Framx-Import") != "local" or self.headers.get("Origin") != "http://" + self.headers["Host"]:
                    return self.reply(403, b"Open this project in the local editor.", "text/plain")
                size = int(self.headers.get("Content-Length") or 0)
                target = app_media.import_file(self.rfile, query.get("name", [""])[0], size,
                                               Path(settings()["clips"]).expanduser() / "Assets")
                return self.send_json(app.media_entry(target))
            if what == "pick" and post:
                request = self.body()
                kind = request.get("kind", "video")
                chosen = pick(kind if kind in PICK else "video")
                if kind == "video":
                    return self.send_json({"video": add_video(chosen[0]) if chosen else None})
                if kind == "music" and request.get("forTitle") is True:
                    return self.send_json({"files": [{"name": Path(f).name, "sound": app.remember_sound(f), **picked(f)}
                                                     for f in chosen]})
                return self.send_json({"files": [app.media_entry(f) for f in chosen]})
            if what == "videos" and post and not rid:
                return self.send_json({"video": add_video(self.body()["path"])})
            if what == "motion-title" and post:
                form = self.body()
                soundtrack = app.chosen_sound(form.get("sound"))
                if rid == "preview":
                    return self.reply(200, local_cut.title_plan(form, preview=True, soundtrack=soundtrack), "video/mp4")
                if not rid:
                    movie = local_cut.new_title(Path(settings()["clips"]).expanduser().resolve(), form, soundtrack=soundtrack)
                    return self.send_json({"id": uid(movie)})
            if what == "sample":
                if post and not rid:
                    self.body()
                    movie = local_cut.sample(Path(settings()["clips"]).expanduser().resolve())
                    return self.send_json({"id": uid(movie)})
                if not post and rid == "video":
                    return self.file(str(local_cut.MOVIE))
                if not post and rid == "thumb":
                    shot = local_cut.SHOTS[int(query["i"][0])]
                    return self.reply(200, thumb(str(local_cut.MOVIE), shot["frame"]), "image/jpeg")
                if not post and not rid:
                    return self.send_json({"shots": local_cut.SHOTS})
            if what == "videos" and rid:
                v = find_video(rid)
                if sub == "info":
                    from .media import probe
                    info = probe(v["path"])
                    return self.send_json({"name": v["name"], "duration": info["duration"], "fps": info["fps"],
                                           "audio": info["audio"], "source": v["path"], "library": storage.library_overrides(),
                                           "version": str(Path(v["path"]).stat().st_mtime_ns),
                                           "size": f'{info["width"]}×{info["height"]}'})
                if sub == "speech":
                    if not post:
                        return self.send_json(app.transcript_jobs.read(v["path"]))
                    body = self.body()
                    if body.get("cancel"):
                        return self.send_json(app.transcript_jobs.state(rid, cancel=body["cancel"]))
                    return self.send_json(app.transcript_jobs.start(v["path"], body.get("version")))
                if sub == "select" and post:
                    from . import delivery, passages
                    body = self.body()
                    delivery.version(Path(v["path"]), body.get("version"))
                    idx = edit.Index(v["path"])
                    if "remove" in body:
                        ranges, _ = passages.removals(idx, body["remove"])
                        return self.send_json({"ranges": ranges, "preview": passages.join_preview(ranges, idx.meta["duration"])})
                    return self.send_json({"ranges": passages.resolve(idx, body.get("selection"))})
                if sub == "cut" and post:
                    body = self.body()
                    movie = local_cut.cut(Path(settings()["clips"]).expanduser().resolve(), v["path"],
                                          body.get("ranges"), body.get("version"),
                                          captions=body.get("captions", False), transcript=body.get("transcript"))
                    return self.send_json({"id": uid(movie)})
                if sub == "sentence-audio":
                    return self.reply(200, sentence_audio(v["path"], int(query["i"][0])), "audio/wav")
                if sub == "file":
                    return self.file(v["path"])
                if sub == "thumb":
                    t = float(query["t"][0]) if query.get("t") else min(30.0, v.get("duration", 10.0) * 0.1)
                    if not 0 <= t <= v.get("duration", 86400):
                        raise ValueError("Choose a time in the source video.")
                    return self.reply(200, thumb(v["path"], t), "image/jpeg")
                return self.send_json(transcript(rid, words=query.get("words") == ["1"]))
            if what == "video-prompts" and post and not rid:
                from . import prompts
                data = self.body()
                purpose = " ".join(str(data.get("purpose") or "").split()) or None
                # One snapshot per request. An audience's shape and rules must agree even during a save.
                profile = memory.profile()
                size = scene_size(data.get("size"), purpose, prof=profile)
                rules = memory.brief_rules(purpose, prof=profile)
                choices = prompts.preview(data.get("want"), data.get("length"), size, rules)
                return self.reply(200, json.dumps(choices, ensure_ascii=False, separators=(",", ":")).encode())
            if what == "runs" and post and not rid:
                return self.send_json(self.new_run(self.body()))
            if what == "proposals" and rid:
                if sub == "discard" and post:
                    superseded = self.body().get("superseded") is True
                    should_log, row = False, None
                    with app.lock:
                        closing = app.proposals.pop(rid, None)
                        if closing:
                            if parent := app.proposals.get(getattr(closing, "parent_id", None)):
                                parent.repairing = False
                            should_log = closing.mark_discard() and not superseded
                    if closing:
                        row = closing.finish_discard(should_log)
                    return self.send_json({"ok": True, "ask": review.asked(row) if row else None})
                if sub == "repair" and post:
                    text = str(self.body().get("text") or "").strip()
                    with app.lock:
                        parent = app.proposals.get(rid)
                        if not parent:
                            raise LookupError("This proposal has expired.")
                        if parent.repairing:
                            raise ValueError("A repair is already in progress.")
                        parent.repairing = True
                    try:
                        retry = parent.retry(text, app.models.get(parent.run.meta["agent"]))
                        with app.lock:
                            if app.proposals.get(rid) is not parent:
                                retry.close()
                                raise LookupError("This proposal has expired.")
                            retry.parent_id = rid
                            app.proposals[retry.run.id] = retry
                            retry.worker.start()
                    except Exception:
                        with app.lock:
                            parent.repairing = False
                        raise
                    return self.send_json({"id": retry.run.id})
                if sub == "accept" and post:
                    with app.lock:
                        proposal = app.proposals.get(rid)
                        if not proposal:
                            raise LookupError("This proposal has expired.")
                        rec = review.record(proposal.output)
                        result = proposal.accept()
                        drafts.keep(rec, drafts.timeline_id(rec), None)  # part of the accepted edit now
                        app.proposals.pop(rid, None)
                    try:
                        state = app.edit_state(uid(proposal.output))
                    finally:
                        proposal.close()
                    return self.send_json({**result, "state": state})
                with app.lock:
                    proposal = app.proposals.get(rid)
                if not proposal:
                    raise LookupError("This proposal has expired.")
                if not post and proposal.run.meta["status"] == "done" and proposal.comparison:
                    if sub == "comparison":
                        return self.send_json(proposal.comparison)
                    if sub in ("before", "video"):
                        return self.file(str(proposal.before if sub == "before" else proposal.movie))
                raise ValueError("Unknown proposal action.")
            if what == "runs" and rid:
                run = runs.get(rid)
                if sub == "events":
                    return self.events(run, int(self.headers.get("Last-Event-ID") or query.get("from", ["-1"])[0]) + 1)
                if sub == "ask" and post:
                    runs.ask(run, self.body().get("text", ""))
                    return self.send_json({"ok": True})
                if sub == "cancel" and post:
                    runs.cancel(run)
                    return self.send_json({"ok": True})
                return self.send_json(run.view())
            if what == "clips" and rid:
                if sub == "opened":
                    # Separate from Done reviewing. Each press needs confirmation from its own editor tab.
                    ticket = (rid, self.body()["ticket"] if post else query["ticket"][0])
                    with app.opened_changed:
                        if post:
                            app.opened.append(ticket)
                            app.opened_changed.notify_all()
                        else:
                            app.opened_changed.wait_for(lambda: ticket in app.opened, timeout=2.5)
                        opened = ticket in app.opened
                    return self.send_json({"opened": opened})
                if sub == "wait":
                    if post:
                        body = self.body()
                        if body.get("close"):
                            app.unregister_waiter(rid, body["eid"])
                        else:
                            clip(rid)
                            app.register_waiter(rid, body["eid"])
                        return self.send_json({"ok": True})
                    done = app.wait_done(rid, query["eid"][0], float(query.get("timeout", ["5"])[0]))
                    return self.send_json({"done": done})
                if sub == "framing" and post:
                    from . import framing
                    body = self.body()
                    image, placed = framing.preview(clip(rid)["output"], body.get("size"), body.get("fit", "auto"),
                                                    body.get("version"), body.get("layout"), body.get("at"))
                    return self.reply(200, image, "image/jpeg", [("X-Framx-Layout", json.dumps(placed))])
                if sub == "versions":
                    if not post:
                        return self.send_json(app.version_jobs.state(rid))
                    body = self.body()
                    if body.get("cancel"):
                        return self.send_json(app.version_jobs.state(rid, cancel=body["cancel"]))
                    return self.send_json(app.version_jobs.start(clip(rid)["output"], body))
                c = clip(rid)
                if sub is None:
                    return self.send_json({**app.edit_state(rid, query.get("start", [None])[0]), "reviewing": app.reviewing(rid, query.get("eid", [None])[0])})
                if sub == "card" and not post:
                    from .mcp_app import review_card_payload
                    return self.send_json(review_card_payload(c["output"], scrub=query.get("scrub") == ["1"], local=True))
                if sub == "comparison" and not post:
                    rec = review.record(c["output"])
                    if query.get("version") != [str(rec["mtime"])] or not rec.get("revision"):
                        raise ValueError("This edit changed. Reopen the saved clip to compare versions.")
                    data = saved_comparison.read(rec, playback=True)
                    if not data["available"]:
                        raise ValueError(data["reason"])
                    data["base"]["id"] = uid(rec["revision"]["base"]["output"])
                    data["candidate"]["id"] = rid
                    return self.send_json(data)
                if sub == "video":
                    return self.file(c["output"], proof=query.get("proof", [None])[0], version=query.get("version", [None])[0])
                if sub == "thumb" and "frame" in query:
                    from . import delivery, timeline
                    path = Path(c["output"])
                    version = delivery.version(path, query.get("version", [""])[0])
                    rec = review.record(path)
                    n = rec["timeline"]
                    frame = int(query["frame"][0])
                    if str(rec["mtime"]) != version or not 0 <= frame < n["frames"]:
                        raise ValueError("Reopen the saved clip to choose a frame.")
                    t = float((frame + .5) / timeline.rate(n))
                    image = thumb(str(path), t, min(960, n["size"][0]))
                    delivery.version(path, version)
                    return self.reply(200, image, "image/jpeg")
                if sub == "thumb":  # the rendered video at a time, by default near its start
                    t = float(query["t"][0]) if query.get("t") else min(1.5, c["duration"] / 2)
                    return self.reply(200, thumb(c["output"], min(t, max(0.0, c["duration"] - 0.05))), "image/jpeg")
                if sub == "frame":  # a clip's source at a time, before any crop
                    from .sequence import frame_at
                    from .media import frames
                    video = review.record(c["output"])["timeline"]["video"][int(query.get("i", ["0"])[0])]
                    at = float(query["t"][0])
                    path = video.get("source") or video["image"]
                    if seq := video.get("sequence"):
                        path, at = str(frame_at(seq, at)), 0
                    return self.reply(200, frames(path, [at], 640)[0][1], "image/jpeg")
                if sub == "search":
                    if not c.get("source"):
                        raise LookupError("this clip has no spoken source recording to search")
                    idx = edit.Index(c["source"])
                    return self.send_json([{k: s[k] for k in ("s", "e", "w0", "w1", "text")}
                                           for s in edit.rank(idx, query.get("q", [""])[0], 8)])
                if sub == "preview" and post:
                    return self.preview(c["output"], self.body())
                if sub == "layout" and post:
                    return self.send_json(app.layout(rid, c["output"], self.body()))
                if sub == "draft" and post:
                    body, rec = self.body(), review.record(c["output"])
                    if body.get("settle"):  # changes from an earlier version
                        drafts.settle(rec)
                    else:
                        app.sources.confirm(body.get("changes"))
                        drafts.keep(rec, body.get("start"), body.get("changes"), body.get("save"))
                    return self.send_json({"ok": True})
                if sub == "save" and post:
                    body = self.body()
                    r = review.save(c["output"], body, app.lock)
                    if body.get("check"):
                        from .capcheck import check_video
                        try:
                            check_video(c["output"], expected_version=r["state"]["version"])
                        except Exception as err:
                            # Rendering and the review log have already succeeded. Retry just the check.
                            r["check_error"] = str(err)
                    r["state"] = app.edit_state(rid)
                    r["notified"] = app.notify_done(rid, body.get("eid"))
                    return self.send_json(r)
                if sub == "done" and post:
                    body = self.body()
                    return self.send_json({"ok": True, "notified": app.notify_done(rid, body.get("eid"))})
                if sub == "backup" and post:
                    return self.send_json(app.transfers.backup(c["output"], self.body()))
                if sub == "export" and post:
                    from .export import export
                    with app.lock:  # not while a save renders this clip again
                        return self.send_json(export(c["output"]))
                if sub == "history" and not post:
                    return self.send_json(review.history(c["output"]))
                if sub == "revert" and post:
                    r = review.revert(c["output"], str(self.body().get("id") or ""), app.lock)
                    r["state"] = app.edit_state(rid)
                    return self.send_json(r)
                if sub == "check":
                    output = Path(c["output"])
                    if post:
                        from .capcheck import check_video
                        result = check_video(output, expected_version=self.body().get("version"))
                        return self.send_json({"check": result, "report": checks.as_text(result)})
                    return self.send_json({"check": checks.latest(review.record_path(output), str(output.stat().st_mtime_ns))})
                if sub == "ask" and post:
                    return self.send_json(self.change(c, self.body()))
            if what == "defaults":
                purpose = query.get("purpose", [None])[0]
                return self.send_json({**memory.defaults(purpose), "group": memory.place(purpose),
                                       "rules": memory.brief_rules(purpose)})
            if what == "remembers":
                return self.send_json(remembers())
            if what == "keep" and post:
                return self.send_json({"kept": reference_cuts.keep(self.body()["items"]), "profile": memory.profile()})
            if what == "examples" and post:
                b = self.body()
                if b.get("clip_id"):
                    target = clip(b["clip_id"])["output"]
                    item = reference_cuts.add_reference(target, purpose=b.get("purpose"), note=b.get("note") or "")
                elif b.get("path"):
                    with runs.INDEXING:
                        item = reference_cuts.add_reference(b["path"], purpose=b.get("purpose"), note=b.get("note") or "")
                else:
                    raise ValueError("give clip_id or path to save a reference cut")
                return self.send_json({"example": item, "profile": memory.profile()})
            if what == "rules" and post:
                b = self.body()
                if rid:
                    memory.change_rule(rid, b.get("version"), b.get("action"), b.get("text"), b.get("purpose"))
                    return self.send_json({"ok": True})
                item = memory.remember(b.get("text") or "", purpose=b.get("purpose") or None,
                                       replaces=b.get("replaces") or (), confirmed=True, origin="note")
                return self.send_json({"rule": item, "profile": memory.profile()})
            if what == "suggestions" and rid == "decide" and post:
                b = self.body()
                habits.decide_suggestion(b.get("key"), b.get("version"), b.get("action"))
                return self.send_json({"ok": True})
            if what == "suggestions" and rid == "dismiss" and post:
                memory.dismiss(self.body().get("key") or "")
                return self.send_json({"ok": True})
            if what == "confirm" and post:
                return self.send_json({"rule": memory.confirm(self.body()["id"]), "profile": memory.profile()})
            if what == "answer" and post:  # the user's answer to a review's content question
                b = self.body()
                kept = memory.answer(b.get("purpose"), b.get("edit"), b.get("text") or "", b.get("replaces") or (), b.get("seconds"))
                return self.send_json({"kept": kept, "profile": memory.profile()})
            if what == "forget" and post:
                b = self.body()
                if "ids" in b:
                    memory.forget_defaults(b["ids"])
                    return self.send_json({"ok": True})
                return self.send_json({"said": memory.forget(b["id"]), "profile": memory.profile()})
            if what == "exceptions" and post:  # the user accepts a problem of a clip's check, or declines the agent's ask
                b = self.body()
                if b.get("action") not in ("accept", "decline"):
                    raise ValueError("action: accept or decline")
                return self.send_json({"check": checks.decide(clip(str(b.get("clip") or ""))["output"], b.get("version"),
                                                              b.get("key"), b["action"] == "accept", b.get("scope") or "clip")})
            if what == "reveal" and post:
                target = Path(self.body()["path"]).expanduser().resolve()
                if not (app.transfers.can_reveal(target) or known_path(str(target))):
                    raise ValueError("framx shows only its own videos and folders in Finder")
                if target == Path(settings()["clips"]).expanduser().resolve():
                    target.mkdir(parents=True, exist_ok=True)
                subprocess.run(["open", "-R", str(target)] if target.is_file() else ["open", str(target)], check=False)
                return self.send_json({"ok": True})
            return self.reply(404, b"not found", "text/plain")

        def new_run(self, b: dict) -> dict:
            # Do not turn a stale preview tab into a paid run with different instructions.
            if b.get("video_prompt") is not None or b.get("compare_prompt") or b.get("prompt_timing"):
                raise ValueError("Video Prompts is preview-only. Reload New clip and review the description.")
            want = str(b.get("want") or "").strip()
            video = None
            if b.get("video") is not None:
                video = next((v["path"] for v in videos() if v["id"] == b["video"]), None)
                if not video:
                    raise LookupError("choose a video in the library")
            elif not want:
                raise ValueError("choose a video or describe the clip")
            more = [str(Path(f).expanduser()) for f in b.get("more") or []]
            music = str(Path(b["music"]).expanduser()) if b.get("music") else None
            for f in [*more, *([music] if music else [])]:
                if not Path(f).is_file():
                    raise FileNotFoundError(f"{f}: no such file")
            agent = b.get("agent") or settings()["agent"]
            size = b.get("size") or None
            if size not in (None, *SHAPES):
                raise ValueError(f"unknown shape {size}")
            length = float(b["length"]) if b.get("length") not in (None, "") else None
            if length is not None and not 5 <= length <= 600:
                raise ValueError("give a length between 5 and 600 seconds")
            purpose = " ".join(str(b.get("purpose") or "").split()) or None
            if not video:
                size = scene_size(size, purpose)
            count = int(b.get("count") or 1)
            if not 1 <= count <= 5:
                raise ValueError("ask for 1 to 5 clips")
            auto = b.get("review_first_cut", False)
            if type(auto) is not bool:
                raise ValueError("Choose whether to review the first cut.")
            if auto:
                from . import review_agent, self_review
                if (count != 1 or agent not in review_agent.AGENTS or not 0 < len(want) <= self_review.MAX_BRIEF
                        or (video and b.get("talk") is not False) or b.get("propose") or length and length > 20):
                    raise ValueError("Use one short visual clip and a brief of up to 800 characters with Codex or Claude Code.")
            with NAMING:  # two runs started together get two files
                run = runs.new_run(agent, video, want, purpose, length, size, output_for(video, purpose, count),
                                   model=app.models.get(agent), more=more, music=music, talk=b.get("talk") is not False,
                                   propose=not video and b.get("propose") is True)
                if b.get("access") == "own" and run.meta.get("access") == "full":
                    # Keep the permissions shown at submit, even if another tab enabled full access.
                    run.set(access="own")
                if auto:
                    target = run.meta["output"]
                    run.after_render = lambda finished: app.review_first_cut(finished, target)
            runs.start(run)
            return {"id": run.id}

        def change(self, c: dict, b: dict) -> dict:
            """Ask for a change to a clip: continue its last run's session, or start a new one from the clip."""
            visual = b.get("self_review", False)
            original = b.get("original_brief", False)
            if type(original) is not bool or original and not visual:
                raise ValueError("Original brief requires self-review.")
            if type(visual) is not bool or visual and not ("draft" in b or "saved_version" in b):
                raise ValueError("A self-review needs the exact saved version or draft.")
            text = " ".join(str(b.get("text") or "").split())
            if not text:
                raise ValueError("say what to change")
            if "marks" in b and ("saved_version" not in b or b["marks"] is None):
                raise ValueError("Frame notes need a saved version.")
            if "draft" in b or "saved_version" in b:
                saved = "saved_version" in b
                if saved and "draft" in b:
                    raise ValueError("Choose one base for the comparison.")
                body = {"version": b["saved_version"]} if saved else b["draft"]
                if not isinstance(body, dict) or not body.get("version"):
                    raise ValueError("Reopen the clip to send its current draft.")
                if not saved and not isinstance(body.get("clips"), list):
                    raise ValueError("Include the current draft's clips.")
                agent = b.get("agent") or settings()["agent"]
                proposal = proposals.Proposal(c["output"], body, text, agent, app.models.get(agent),
                                              saved=saved, rules=b.get("rules"), visual=visual, original_brief=original, marks=b.get("marks"),
                                              allow_visual_review=b.get("allow_visual_review") is True)
                with app.lock:
                    app.proposals[proposal.run.id] = proposal
                    proposal.worker.start()
                return {"id": proposal.run.id}
            if "rules" in b:
                raise ValueError("A protected edit needs a saved version or draft.")
            last = next((m for m in runs.for_output(c["output"]) if m.get("agent")), None)
            same_agent = not b.get("agent") or b["agent"] == (last or {}).get("agent")
            if last and runs.get(last["id"]).meta.get("session") and same_agent:
                run = runs.get(last["id"])
                runs.ask(run, text, c["output"])
                return {"id": run.id}
            st = review.record(c["output"])["settings"]
            agent = b.get("agent") or settings()["agent"]
            run = runs.new_run(agent, c["source"] or c["output"], text, st.get("purpose"), st.get("length"), st.get("size"),
                               c["output"], base={"clip": c["id"]}, model=app.models.get(agent))
            runs.start(run)
            return {"id": run.id}

        def events(self, run: runs.Run, n: int):
            """Server-sent events: every event of the run from n on, then new ones until the run finishes."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            active = ("starting", "indexing", "working")
            terminal = ("stopped", "cancelled")
            while True:
                with run.cond:
                    finished = run.meta["status"] not in active and (
                        run.meta["status"] in terminal or (bool(run.events) and run.events[-1].get("kind") == "done"))
                    if n >= len(run.events) and not finished:
                        run.cond.wait(15)
                    batch = run.events[n:]
                    finished = run.meta["status"] not in active and (
                        run.meta["status"] in terminal or (bool(run.events) and run.events[-1].get("kind") == "done"))
                for ev in batch:
                    self.wfile.write(f"id: {ev['n']}\ndata: {json.dumps(ev)}\n\n".encode())
                n += len(batch)
                if finished and n >= len(run.events):
                    self.wfile.flush()
                    return
                if not batch:
                    self.wfile.write(b": still here\n\n")
                self.wfile.flush()

        def preview(self, output: str, body: dict):
            with tempfile.TemporaryDirectory(prefix="framx-preview-") as tmp:
                movie = Path(tmp) / "preview.mp4"
                timing = review.preview(output, body, movie, app.lock)
                boundary = secrets.token_hex(16)
                fields = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{json.dumps(value)}\r\n'
                                 for name, value in timing.items())
                head = (fields + f'--{boundary}\r\nContent-Disposition: form-data; name="video"; filename="preview.mp4"\r\n'
                        'Content-Type: video/mp4\r\n\r\n').encode()
                tail = f"\r\n--{boundary}--\r\n".encode()
                self.send_response(200)
                self.send_header("Content-Type", f"multipart/form-data; boundary={boundary}")
                self.send_header("Content-Length", str(len(head) + movie.stat().st_size + len(tail)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(head)
                with movie.open("rb") as video:
                    shutil.copyfileobj(video, self.wfile)
                self.wfile.write(tail)

        def file(self, path: str, proof=None, version=None, ctype=None):
            with open(path, "rb") as media:
                stat = os.fstat(media.fileno())
                if version is not None and version != str(stat.st_mtime_ns):
                    raise ValueError("The video changed. Reopen it to add a frame note.")
                if proof is not None and proof != saved_comparison.stamp(stat):
                    raise ValueError("The source changed. Reopen this clip." if ctype else "The video changed. Reopen the comparison.")
                return self.stream(media, stat.st_size, ctype)

        def stream(self, media, size, ctype=None):
            ctype = ctype or ("video/webm" if media.name.lower().endswith(".webm") else "video/mp4")
            rng = self.headers.get("Range")
            rng_clean = (rng or "").strip()
            single_bytes = rng_clean.startswith("bytes=") and "," not in rng_clean
            if size == 0:
                if single_bytes:
                    return self.reply(416, b"", "text/plain", [("Content-Range", "bytes */0")])
                return self.reply(200, b"", ctype, [("Accept-Ranges", "bytes")])
            start, end = 0, size - 1
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng_clean)
            if m and (m[1] or m[2]):
                if m[1]:
                    start = int(m[1])
                    end = int(m[2]) if m[2] else size - 1
                else:
                    suffix = int(m[2])
                    if suffix == 0:
                        return self.reply(416, b"", "text/plain", [("Content-Range", f"bytes */{size}")])
                    start, end = max(0, size - suffix), size - 1
                end = min(end, size - 1)
                if start >= size or start > end:
                    return self.reply(416, b"", "text/plain", [("Content-Range", f"bytes */{size}")])
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            elif single_bytes:
                return self.reply(416, b"", "text/plain", [("Content-Range", f"bytes */{size}")])
            else:
                self.send_response(200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", ctype)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            media.seek(start)
            left = end - start + 1
            while left > 0 and (chunk := media.read(min(1 << 16, left))):
                self.wfile.write(chunk)
                left -= len(chunk)

        def handle_one(self):
            try:
                self.route()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the browser closed a video range or an event stream it no longer needs
            except Exception as e:
                known = isinstance(e, (OSError, LookupError, ValueError, RuntimeError, subprocess.SubprocessError))
                if not known:  # without an answer the page would say that framx stopped
                    traceback.print_exc()
                try:
                    self.send_json({"error": str(e) if known else f"framx made an error ({type(e).__name__}: {e})"}, 400 if known else 500)
                except OSError:
                    pass

        do_GET = do_POST = handle_one

    return Handler
