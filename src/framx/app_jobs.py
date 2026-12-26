"""Local app jobs. Let another tab reattach or stop exactly the work it displayed."""
from concurrent.futures import CancelledError
from pathlib import Path
import re
import threading

from . import delivery, edit, file_size, headless, media, passages, phrasing, runs, storage, version_review, versions
from .jobs import JobManager, TERMINAL


class LocalJobs:
    def __init__(self):
        self.jobs = JobManager(persist=False)
        self.lock = threading.Lock()
        self.latest = {}

    def _job(self, cid):
        if cid not in self.latest:
            return None
        job = self.jobs.get(self.latest[cid]["id"])
        if job is None:
            del self.latest[cid]
        return job

    def active(self):
        with self.lock:
            return [{"clip": cid, "name": self.latest[cid]["name"]} for cid in list(self.latest)
                    if (job := self._job(cid)) and job.status not in TERMINAL]

    def state(self, cid, cancel=None):
        with self.lock:
            job = self._job(cid)
            if not job:
                return {"job": None}
            if cancel is not None:
                if cancel != job.id:
                    raise ValueError("This task has already ended. Reopen the clip to check the current one.")
                if job.status not in TERMINAL:
                    job.cancel_event.set()
            data = {**self.latest[cid], "status": job.status, "progress": job.progress, "message": job.message,
                    "stopping": job.cancel_event.is_set() and job.status not in TERMINAL}
            if job.result:
                data["result"] = job.result
            return {"job": data}

    def _start(self, src, tool, message, details, fn):
        cid = runs.uid(src)
        with self.lock:
            existing = self._job(cid)
            if existing and existing.status not in TERMINAL:
                raise ValueError("This task is already running for this clip.")
            job = self.jobs.create(tool, message=message)
            self.latest[cid] = {"id": job.id, "name": src.name, **details}

        def work():
            try:
                result = fn(lambda f, text: self.jobs.update_progress(job, f, text), job.cancel_event)
                with self.lock:
                    if result.get("status") == "error":
                        self.jobs.fail(job, {"message": result["error"]}, result)
                    else:
                        self.jobs.complete(job, result)
            except CancelledError:
                with self.lock:
                    self.jobs.cancelled(job)
            except Exception as exc:
                with self.lock:
                    if job.cancel_event.is_set():
                        self.jobs.cancelled(job)
                    else:
                        self.jobs.fail(job, {"message": str(exc)})

        threading.Thread(target=work, name=job.id, daemon=True).start()
        return self.state(cid)


class VersionJobs(LocalJobs):
    def state(self, cid, cancel=None):
        data = super().state(cid, cancel)
        job = data["job"]
        if not job and cancel is None and re.fullmatch(r"[0-9a-f]{10}", cid):
            try:
                saved = storage.read_json(storage.cache_dir() / "deliveries" / f"{cid}.json")
                if saved and runs.uid(saved["source"]) == cid:
                    job = {"version": saved["version"], "status": "completed", "result": saved}
            except (OSError, ValueError, KeyError, TypeError):
                return data
        if job and job.get("result"):
            result = job["result"]
            rows = []
            for row in result["versions"]:
                path = Path(row["output"])
                try:
                    stale = delivery.version(path) != row["version"]
                except OSError:
                    stale = True
                rows.append({**row, "id": runs.uid(path), "stale": stale})
            points = version_review.current_points(rows, result.get("review_points"))
            job = {**job, "result": {**result, "versions": rows, "review_points": points}}
        return {"job": job}

    def start(self, output, body):
        src = Path(output)
        sizes, fit = body.get("sizes"), body.get("fit", "auto")
        if not body.get("version"):
            raise ValueError("Reopen the saved clip before exporting.")
        version = delivery.version(src, body["version"])
        if not isinstance(sizes, list) or not sizes or any(not isinstance(x, str) or x not in headless.SIZES for x in sizes):
            raise ValueError("Choose output shapes.")
        if len(set(sizes)) != len(sizes) or fit not in ("crop", "pad", "blur", "auto"):
            raise ValueError("Choose distinct shapes and a framing option.")
        check = body.get("check", "auto")
        if check not in ("auto", "full"):
            raise ValueError("Choose automatic or full checks.")
        layouts = versions._layouts(body.get("layouts"), versions._sizes(sizes))
        max_bytes = file_size.validate(body.get("max_bytes"))

        def produce(report, cancel):
            # Only a sibling of the known movie, never a client-supplied directory.
            name = f"{src.stem[:64]} versions"
            folder = src.parent / name
            i = 1
            while folder.exists() or folder.is_symlink():
                i += 1
                folder = src.parent / f"{name} {i}"
            return versions.deliver_versions(src, folder, sizes, version=version, fit=fit, layouts=layouts,
                                             by="user", check=check, max_bytes=max_bytes, report=report, cancel=cancel)

        return self._start(src, "deliver_versions", "Checking the saved edit",
                           {"version": version, "sizes": sizes, "fit": fit, "layouts": layouts, "check": check, "max_bytes": max_bytes}, produce)


class TranscriptJobs(LocalJobs):
    def start(self, source, expected):
        src = Path(source)
        if not expected:
            raise ValueError("Reopen Quick cut before transcribing.")
        version = delivery.version(src, expected)

        def transcribe(report, cancel):
            while not runs.INDEXING.acquire(timeout=.2):
                media.check_cancel(cancel)
            try:
                delivery.version(src, version)
                idx = headless._indexed(src, True, report, cancel)
                delivery.version(src, version)
                media.check_cancel(cancel)
                return {"sentences": len(idx.sentences)}
            finally:
                runs.INDEXING.release()

        return self._start(src, "transcript", "Waiting to transcribe on this Mac", {"version": version}, transcribe)

    def read(self, source):
        src = Path(source)
        version = delivery.version(src)
        data = self.state(runs.uid(src))
        if (data["job"] or {}).get("status") == "working":
            return data
        try:
            idx = edit.Index(src)
        except LookupError:
            return data
        if idx.meta.get("speech", True):
            if phrasing.needed(idx.meta, idx.sentences) and not data["job"]:
                return {"check_pauses": True, "version": version}
            data.update(transcript=passages.identity(idx), version=version,
                        sentences=[passages.passage(idx, n+1) for n in range(len(idx.sentences))])
            delivery.version(src, version)
        return data
