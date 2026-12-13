"""Rebuild public Video Prompts provenance. Only maintainers need the network.

Review new licences, identifiers and shot decisions before changing a pin.
The app reads only the packaged index, never a remote instruction or URL.
"""
import argparse
import hashlib
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1] / "src/framx/prompts"
SOURCES = {
    "film": ("jnMetaCode/ai-shortfilm-prompts", "7faf58c7e0bc05887e7db4cf6b24794d7957f13b",
             "templates/index.json", "04f1310024b1a16a5b9c8c2d3803fa921f86fc971e3406d41849b70b81ff1c94", "MIT"),
    "ad": ("LichAmnesia/awesome-ad-video-prompts", "ac5b61177a81343e958f63212c4df7f25dc4c265",
           "prompts.json", "14560e28daf23aef5a955a65860ee361e32d7e2479dcf8ca66730be976b6c569", "CC BY 4.0"),
}


def build():
    sources = {}
    items = {}
    for name, (repo, commit, filename, digest, licence) in SOURCES.items():
        r = httpx.get(f"https://raw.githubusercontent.com/{repo}/{commit}/{filename}", timeout=15)
        r.raise_for_status()
        if hashlib.sha256(r.content).hexdigest() != digest:
            raise ValueError(f"unexpected contents of {repo}/{filename}")
        sources[name] = dict(repo=repo, revision=commit, license=licence)
        data = r.json()
        if name == "film":
            for row in data["templates"]:
                if row["kind"] == "genre" and row["lang"] == "en" and row["license"] == "MIT":
                    items[row["id"]] = dict(pack=name, path=row["file"])
        else:
            for section in data["sections"]:
                for row in section["prompts"]:
                    slug = row["slug"]
                    line = r.text.index(f'"slug": "{slug}"')
                    path = f"{filename}#L{r.text.count(chr(10), 0, line) + 1}"
                    items[slug] = dict(pack=name, path=path, length=int(row["duration"].rstrip("s")), shape=row["aspect"])
    reviewed = {s.split("|")[0] for s in (ROOT / "shots.txt").read_text().splitlines() if s and not s.startswith("#")}
    difference = reviewed.symmetric_difference(items.keys() | {"paris", "mono", "screen"})
    if difference:
        raise ValueError(f"missing source or review for {sorted(difference)}")
    return {"sources": sources, "items": items}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true", help="verify the checked-in index without writing")
    path = ROOT / "sources.json"
    if p.parse_args().check:
        if json.loads(path.read_text()) != build():
            raise SystemExit("Video Prompts sources have changed")
    else:
        data = build()
        # Keep one line per entry so changes to pins and coverage are easy to audit.
        entries = ",\n".join(f'    "{k}": {json.dumps(v)}' for k, v in sorted(data["items"].items()))
        sources = json.dumps(data["sources"], indent=2).replace("\n", "\n  ")
        path.write_text('{\n  "sources": ' + sources + ',\n  "items": {\n' + entries + '\n  }\n}\n')
