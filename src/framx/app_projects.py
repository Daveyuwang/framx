"""Studio chooses project folders on the Mac. A page may confirm only a preview it obtained here."""

from collections import deque
import os
from pathlib import Path
import secrets
import subprocess
import threading

from . import projects, runs


def choose(prompt):
    result = subprocess.run(["osascript", "-e", f'POSIX path of (choose folder with prompt "{prompt}")'],
                            capture_output=True, text=True)
    if result.returncode:
        if "-128" in result.stderr:
            return None
        raise RuntimeError(f"Could not open the folder picker. {result.stderr.strip()[:200]}")
    return Path(result.stdout.rstrip("\n")).resolve(strict=True)


class Transfers:
    def __init__(self):
        self.lock = threading.Lock()
        self.previews = {}
        self.created = deque(maxlen=16)

    def _preview(self, action, source, target, **options):
        if os.path.lexists(target):
            return {"occupied": str(target)}
        identity = {p: p.stat() for p in (source, target.parent, options.get("media")) if p}
        result = action(source, target, dry_run=True, **options)
        if action is projects.restore:
            options["expected_paths"] = result["relinked"]
        token = secrets.token_urlsafe(18)
        with self.lock:
            if len(self.previews) >= 16:
                self.previews.pop(next(iter(self.previews)))
            self.previews[token] = action, source, target, options, result["manifest_sha256"], identity
        return {**result, "token": token}

    def backup(self, output, body):
        movie = Path(output)
        version = body.get("version")
        if str(movie.stat().st_mtime_ns) != version:
            raise ValueError("This movie changed. Open the latest save before backing up.")
        if not (folder := choose("Choose where to create the backup folder")):
            return {}
        plan = self._preview(projects.backup, movie, folder / f"{movie.stem} backup",
                             no_media=body.get("include_media") is False)
        if str(movie.stat().st_mtime_ns) != version:
            raise ValueError("This movie changed. Open the latest save before backing up.")
        return plan

    def restore(self):
        if not (source := choose("Choose a framx backup folder containing framx.json")):
            return {}
        _, data = projects.read_manifest(source)
        media = None
        if not data["include_media"] and data["media"]:
            if not (media := choose("This backup leaves out source files. Choose their folder")):
                return {}
        if not (folder := choose("Choose where to create the restored project folder")):
            return {}
        name = Path(data["selected"][0]).stem
        return self._preview(projects.restore, source, folder / f"{name} restored", media=media)

    def confirm(self, body):
        with self.lock:
            preview = self.previews.pop(str(body.get("token")), None)
        if not preview:
            raise ValueError("Choose the folders again to preview the project.")
        action, source, target, options, digest, identity = preview
        if any(p.resolve() != p or not os.path.samestat(p.stat(), stamp) for p, stamp in identity.items()):
            raise ValueError("A file or folder changed. Choose it again.")
        result = action(source, target, expected=digest, **options)
        if action is projects.restore:
            return {**result, "id": runs.uid(result["movie"])}
        with self.lock:
            self.created.append(target)
        return result

    def can_reveal(self, target):
        with self.lock:
            return target in self.created
