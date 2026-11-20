"""The review page: the user changes a rendered video by its words and settings, vidx renders it again,
logs what changed and offers what to remember. A small web server on 127.0.0.1, reachable only with the
random key in its address."""
import hashlib
import json
import os
import re
import secrets
import subprocess
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import edit, feedback
from .render import record_path, render

PAGE = Path(__file__).with_name("review.html")
CONTEXT = 12  # words shown around each cut, so its edges can move out by a few words


def record(output) -> dict:
    out = Path(output).expanduser().resolve()
    path = record_path(out)
    if not out.exists() or not path.exists():
        raise LookupError(f"{output} was not rendered by vidx: render it first")
    rec = json.loads(path.read_text())
    if "settings" not in rec:
        raise LookupError(f"{output} was rendered by an older vidx: render it again to review it")
    return rec


def state(out: str) -> dict:
    """Everything the page shows: the cuts with their words and a few around them, the settings, the profile."""
    rec = record(out)
    st, idx = rec["settings"], edit.Index(rec["source"])
    words, cuts, t = idx.words, [], 0.0
    for s, e in st["cuts"]:
        k = edit.edges(words, s, e)
        cut = {"s": s, "e": e, "t": round(t, 3), "first": None, "last": None, "words": []}
        if k:
            cut.update(first=k[0], last=k[1], words=[
                {"k": j, "w": words[j]["w"], "s": words[j]["on"], "e": words[j]["off"],
                 "fixed": words[j].get("src") == "user", "unsure": edit.unsure(words[j])}
                for j in range(max(0, k[0] - CONTEXT), min(len(words), k[1] + CONTEXT + 1))])
        cuts.append(cut)
        t += e - s
    m = idx.meta
    return {"output": out, "name": Path(out).name, "source_name": Path(rec["source"]).name, "version": rec["mtime"],
            "source_size": f"{m['width']}x{m['height']}", "duration": rec["card"][1] if rec.get("card") else round(t, 3),
            "settings": {k: v for k, v in st.items() if k != "cuts"}, "cuts": cuts,
            "reviews": len(feedback.edits(out)), "profile": feedback.profile()}


def save(out: str, body: dict, lock: threading.Lock) -> dict:
    """Apply the page's changes, render again to the same file, log the review and propose what to keep."""
    rec = record(out)
    before, idx = rec["settings"], edit.Index(rec["source"])
    fixes = []
    for k, text in (body.get("fixes") or {}).items():
        k, text = int(k), " ".join(str(text).split())
        if text and 0 <= k < len(idx.words) and text != idx.words[k]["w"]:
            fixes.append(idx.fix(k, text))
    if fixes:
        idx = edit.Index(rec["source"])
    cuts = []
    for c in body["cuts"]:
        if c.get("first") is None:
            cuts.append([float(c["s"]), float(c["e"])])
        elif 0 <= int(c["first"]) <= int(c["last"]) < len(idx.words):
            cuts.append(edit.span(idx.words, int(c["first"]), int(c["last"])))
        else:
            raise ValueError("each cut needs a first word before its last word")
    st = body["settings"]
    card = [x.strip() for x in st.get("end_card") or [] if x.strip()]
    length = float(st["length"]) if st.get("length") not in (None, "") else None
    if length:  # the pauses absorb small differences; a card takes 1 to 3 s of the total
        cuts = edit.fit(idx, cuts, length - 2.0 if card else length)
    with lock:
        r = render(idx, cuts, out, captions=bool(st.get("captions")), size=st.get("size") or "source",
                   fit=st.get("fit") or "crop", focus=st.get("focus"), end_card=card, length=length,
                   purpose=before.get("purpose"))
    after = record(out)["settings"]
    ch = feedback.changes(idx, before, after, fixes)
    note = " ".join(str(body.get("note") or "").split())
    props = feedback.proposals(idx, ch["ops"], before.get("purpose"), fixes, note)
    entry = feedback.log({"output": out, "source": rec["source"], "purpose": before.get("purpose"), "before": before,
                          "after": after, "ops": ch["ops"], "cost": ch["cost"], "note": note, "proposals": props})
    for p in props:
        p["edit"] = entry["id"]
    problems = [p for p in edit.check(idx, r["cuts"]) if "overlaps" in p or "cuts into" in p]
    return {"state": state(out), "edit": entry["id"], "changes": [feedback.say(o) for o in ch["ops"]],
            "cost": ch["cost"], "proposals": props, "problems": problems}


class Review:
    """One server per process. Each rendered video gets its own page address."""

    def __init__(self):
        self.server, self.key, self.outputs, self.lock = None, secrets.token_urlsafe(16), {}, threading.Lock()

    def url(self, output, port=0) -> str:
        out = str(Path(output).expanduser().resolve())
        record(out)
        rid = hashlib.sha1(out.encode()).hexdigest()[:10]
        self.outputs[rid] = out
        if not self.server:
            self.server = ThreadingHTTPServer(("127.0.0.1", port), handler(self))
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}/r/{rid}?k={self.key}"


def open_page(url: str) -> bool:
    """Open the page in the default browser, unless VIDX_NO_BROWSER is set."""
    if os.environ.get("VIDX_NO_BROWSER"):
        return False
    subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def handler(review: Review):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # stdout belongs to the MCP connection
            pass

        def allowed(self, query: dict) -> bool:
            port = review.server.server_address[1]
            host_ok = self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")
            key = self.headers.get("X-Vidx-Key") or query.get("k", [""])[0]
            return host_ok and secrets.compare_digest(key, review.key)

        def reply(self, code: int, body: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, obj, code=200):
            self.reply(code, json.dumps(obj).encode())

        def route(self):
            url = urllib.parse.urlparse(self.path)
            query = urllib.parse.parse_qs(url.query)
            if not self.allowed(query):
                return self.reply(403, b"forbidden", "text/plain")
            m = re.fullmatch(r"/(r|api)/([0-9a-f]{10})(?:/(\w+))?", url.path)
            out = review.outputs.get(m[2]) if m else None
            if url.path == "/api/keep":
                return self.send_json({"kept": feedback.keep(self.body()["items"]), "profile": feedback.profile()})
            if url.path == "/api/forget":
                return self.send_json({"said": feedback.forget(self.body()["id"]), "profile": feedback.profile()})
            if not out:
                return self.reply(404, b"no such page", "text/plain")
            what = m[3] if m[1] == "api" else "page"
            if what == "page":
                return self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if what == "state":
                return self.send_json(state(out))
            if what == "video":
                return self.file(out, "video/mp4")
            if what == "frame":
                from .media import frames
                jpeg = frames(record(out)["source"], [float(query["t"][0])], 640)[0][1]
                return self.reply(200, jpeg, "image/jpeg")
            if what == "search":
                idx = edit.Index(record(out)["source"])
                return self.send_json([{k: s[k] for k in ("s", "e", "w0", "w1", "text")}
                                  for s in edit.rank(idx, query.get("q", [""])[0], 8)])
            if what == "save" and self.command == "POST":
                return self.send_json(save(out, self.body(), review.lock))
            return self.reply(404, b"not found", "text/plain")

        def body(self) -> dict:
            return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

        def file(self, path: str, ctype: str):
            size = os.path.getsize(path)
            start, end = 0, size - 1
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            if m and (m[1] or m[2]):
                start, end = (int(m[1]), int(m[2]) if m[2] else size - 1) if m[1] else (size - int(m[2]), size - 1)
                end = min(end, size - 1)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0 and (chunk := f.read(min(1 << 16, left))):
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def handle_one(self):
            try:
                self.route()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the browser dropped a video range it no longer needs
            except (OSError, LookupError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as e:
                self.send_json({"error": str(e)}, 400)

        do_GET = do_POST = handle_one

    return Handler
