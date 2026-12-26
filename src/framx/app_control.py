"""Small, browser-free views of saved app state for the CLI and MCP."""
from datetime import datetime
import json
import os
import re
from pathlib import Path

from . import app, checks, habits, memory, review, runs, storage
from .agent_settings import resolve, settings, update_settings


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _sessions(page):
    if page.server is not None or page.models:
        return page.models
    return (app.running_instance() or {}).get("models", {})


def configure(page, *, agent="", model="", effort="", remove="", choices=False, default_agent="",
              appearance="", access="", clips="", language=""):
    """Never probe login status, launch a server or transmit credentials to inspect a preference."""
    patch = {k: v for k, v in dict(agent=default_agent, appearance=appearance, access=access,
                                  clips=clips, language=language).items() if v}
    options = {k: v for k, v in dict(model=model, effort=effort, remove=remove).items() if v}
    if (agent or options or choices) and agent not in runs.NAMES:
        raise ValueError("Specify agent as claude, codex, dsh or opencode.")
    if options:
        patch["agents"] = {agent: options}
    if patch and os.environ.get("FRAMX_NONINTERACTIVE") == "1":
        raise ValueError("Change settings from the parent session, outside the editing run.")
    sessions = _sessions(page)
    prefs = update_settings(patch, sessions) if patch else settings()
    result = {"default_agent": prefs["agent"], "appearance": prefs["appearance"],
              "access": prefs["access"], "clips": prefs["clips"], "language": prefs["language"]}
    if agent:
        info = resolve(prefs, agent, sessions.get(agent), choices=choices)
        if choices:
            info["levels"] = info.pop("by_model").get(info["model"]) or info["levels"]
        changed = {"default_agent" if k == "agent" else k for k in patch}
        result = {"agent": agent, **info, **{k: result[k] for k in changed if k in result}}
    else:
        result["agents"] = app.models(sessions, prefs, choices=False)
    return result


ROUTES = {
    "library": "", "new": "/new", "settings": "/settings",
    **{f"settings/{s}": f"/settings/{s}" for s in ("appearance", "agents", "cloud", "storage")},
    **{f"settings/agents/{a}": f"/settings/agents/{a}" for a in runs.NAMES},
    "memory": "/remembers",
    **{f"memory/{s}": f"/remembers/{s}" for s in ("saved", "suggestions", "references", "activity")},
}


def route(name):
    if name in ROUTES:
        return ROUTES[name]
    if re.fullmatch(r"(?:run/[\w-]+|review/[a-f0-9]{10}|clip/[a-f0-9]{10}(?:/(?:checks|settings|assistant|export))?)", name):
        return "/" + name
    raise ValueError("Unknown page. Use library, new, settings, memory, clip/ID, review/ID or run/ID.")


def interact(page, name, action, offset=0, item="", version="", query=""):
    if query and (action != "inspect" or name != "library"):
        raise ValueError("Search saved movies with action inspect on the library page.")
    if action == "inspect":
        if item or version:
            raise ValueError("Inspect a page first, then use its item and version for a change.")
        return inspect_page(page, name, offset, query)
    if not item or not version or offset or os.environ.get("FRAMX_NONINTERACTIVE") == "1":
        raise ValueError("Use the item and version from Memory in the parent session.")
    if name in ("memory/saved", "memory/suggestions") and action in ("pause", "resume"):
        memory.change_rule(item, version, action)
    elif name == "memory/suggestions" and action in ("dismiss", "restore"):
        habits.decide_suggestion(item, version, action)
    else:
        raise ValueError("Use pause or resume for a rule, dismiss or restore for a suggestion.")
    return {"item": item, "action": action, "saved": True}


def inspect_page(page, name, offset=0, query=""):
    """Only persisted state. Never expose a browser session key or a private, unsaved draft."""
    route(name)
    if offset < 0:
        raise ValueError("Use a nonnegative offset.")

    def batch(items):
        end = offset + 8
        return {"items": items[offset:end], **({"next": end} if len(items) > end else {})}

    def fields(row, *keys):
        return {k: row[k] for k in keys if row.get(k) is not None}

    section, _, target = name.partition("/")
    rid, _, panel = target.partition("/")
    if section == "settings":
        if rid == "agents":
            states = [runs.status(panel)] if panel else runs.statuses()
            prefs, sessions = settings(), _sessions(page)
            return {a["id"]: {**fields(a, "ready", "detail", "version"),
                              **resolve(prefs, a["id"], sessions.get(a["id"]))} for a in states}
        if rid == "cloud":
            return app.services()
        if rid == "storage":
            return {"clips": settings()["clips"], "preferences": str(storage.data_dir()), "cache": str(storage.cache_dir())}
        if rid == "appearance":
            return {"appearance": settings()["appearance"]}
        return configure(page)
    if section == "library":
        if query:
            found = app.clips(query=query)
            return {**batch([{**fields(c, "id", "output", "version", "current", "duration", "size", "matches"),
                              "saved": datetime.fromtimestamp(c["time"]).astimezone().isoformat(timespec="seconds")}
                             for c in found]), "total": len(found)}
        return {**batch([fields(c, "id", "name", "purpose", "duration", "size") for c in app.clips()]),
                "runs": [fields(m, "id", "agent", "status", "purpose") for m in runs.recent(5)]}
    if section == "new":
        return {"agent": settings()["agent"], **batch([fields(v, "id", "name", "duration", "indexed") for v in app.videos()])}
    if section == "run":
        # runs.get restores a conversation and marks in-flight runs stopped. Its owner may be another process.
        path = runs.runs_dir() / f"{rid}.json"
        if not path.is_file():
            raise LookupError(f"No saved run {rid}.")
        return fields(json.loads(path.read_text()), "id", "agent", "model", "effort", "status", "turns", "output")
    if section in ("clip", "review"):
        c = app.clip(rid)
        result = fields(c, "id", "output", "purpose", "duration", "size", "captions")
        if panel == "assistant":
            result["runs"] = [fields(m, "id", "status", "agent", "model", "effort") for m in runs.for_output(c["output"])[:5]]
        elif panel == "settings":
            result["settings"] = review.record(c["output"])["settings"]
        elif panel == "export":
            job = page.version_jobs.state(rid)["job"] or {}
            saved = job.get("result") or {}
            if saved and saved["version"] != str(Path(c["output"]).stat().st_mtime_ns):
                return {**result, "stale": True}
            result["versions"] = []
            for row in saved.get("versions", []):
                entry = fields(row, "id", "size", "stale")
                if not row["stale"]:
                    entry.update(version=row["version"], status=row["status"], check=row["check"]["scope"])
                result["versions"].append(entry)
            result["review_points"] = [fields(p, "at", "frame", "reason") for p in saved.get("review_points", [])]
        else:
            report = checks.latest(review.record_path(c["output"]), str(Path(c["output"]).stat().st_mtime_ns))
            result["issues"] = len(report["findings"]) if report else None
            if panel == "checks" and report:
                result.update(batch([fields(f, "kind", "title", "at", "end") for f in report["findings"]]))
        return result
    d = app.remembers()
    rules = d["profile"]["rules"]
    saved = [r for r in rules if r["active"] or r["paused"]]
    items = {"saved": saved + d["defaults"] + d["profile"]["glossary"],
             "suggestions": d["dismissed"] + d["suggestions"] + [r for r in rules if not r["active"] and not r["paused"]],
             "references": d["examples"], "activity": d["edits"]}
    if not rid:
        counts = {k: len(rows) for k, rows in items.items()}
        counts["suggestions"] -= len(d["dismissed"])
        return counts
    return batch([fields(x, "id", "key", "text", "label", "term", "purpose", "name", "instruction",
                         "active", "paused", "dismissed", "version", "time", "cost") for x in reversed(items[rid])])
