"""What the user may want kept: the changes they repeat from video to video, and what one review leaves to ask."""
import json
import statistics
from pathlib import Path

from . import edit, edit_log, memory, reference_cuts, taste
from .storage import data_dir, locked, write_json


def ask(purpose: str | None, ops: list[dict]) -> dict | None:
    """The question a review asks until the user has said what clips for this platform should keep and how
    long they should be: a few reviews' changes are too weak a signal to infer either from (people keep a clip
    once it is near enough, so kept lengths run long), and one answer from the user is not. Asked after a review
    that changed what is said; the agent's tentative rules come with it as guesses, the kept length as a start."""
    if not purpose or not any(o["op"] in ("drop", "add") for o in ops):
        return None
    prof = memory.profile()
    has_rule = any(memory.stated(r) and not r.get("paused") and r.get("purpose") and memory.related(purpose, r["purpose"]) > 0
                   for r in prof["rules"])
    has_explained = any((x.get("instruction") or x.get("note")) and x.get("purpose")
                        and memory.related(purpose, x["purpose"]) > 0 for x in prof["examples"])
    content = not (has_rule or has_explained)
    length = not any(d["field"] == "length" and d.get("from") == "answer" and memory.related(purpose, d.get("purpose")) > 0
                     for d in prof["defaults"])
    if not (content or length):
        return None
    _, tentative = memory.rules_for(purpose)
    at = memory.where(purpose)
    label = (f"What should {at} keep, and what should they cut?" if content else f"About how long should {at} be?")
    return {"kind": "ask", "purpose": purpose, "group": memory.place(purpose), "label": label, "content": content, "length": length,
            "guesses": [{"id": r["id"], "text": r["text"]} for r in tentative[:3]] if content else [],
            "kept": memory.defaults(purpose).get("length") if length else None}


def proposals(idx: edit.Index | None, ops: list[dict], purpose: str | None, fixes: list[dict], note: str,
              kept: float | None = None, *, was: float | None = None, after: dict | None = None, seconds: dict | None = None,
              output: str | None = None, source: str | None = None, instruction: str = "") -> list[dict]:
    """What the user may want remembered from one review: settings they changed, the length of their version where it is not
    what it was, names they spelled, their note, and concrete revision or reference-cut examples."""
    out = []
    for op in (o for o in ops if o["op"] == "set"):
        f, v = op["field"], op["to"]
        if f == "caption_style":
            v = taste.kept_look(v)
            if v == taste.kept_look(op["from"]):
                continue
        if f == "title_style":
            v = {**(memory.defaults(purpose).get(f) or {}), **v}
        if f == "end_card":
            if bool(v) == bool(op["from"]):
                continue
            f, v = "card", bool(v)
        if (f in (*taste.DEFAULTABLE, "title_style", "card") or f in ("music", "duck") and v is not None
                or f in ("reframe", "music_fade", "snap") and v):
            out.append({"kind": "defaults", "field": f, "value": v, "purpose": purpose})
    if kept and (was is None or abs(kept - was) >= min(1, .05 * was)):
        out.append({"kind": "defaults", "field": "length", "value": round(kept, 1), "purpose": purpose})
    for x in fixes:
        term = x["term"] if "term" in x else (taste.spelling(idx, x["k"], x["w"]) if idx else None)
        if term:
            out.append({"kind": "glossary", "term": term, "was": x["was"]})
    rev = reference_cuts.revision_digest(ops, seconds, instruction or note)
    if note and (not rev or instruction):
        out.append({"kind": "rules", "text": note, "purpose": purpose, "from": "note"})
    if rev:
        # Explicit "Note for next time" is intended to transfer across videos; one-off chat requests stay opt-in.
        out.append({"kind": "examples", "example_kind": "revision", "purpose": purpose, "source": source,
                    "output": output, **rev, "default_checked": bool(note and not instruction)})
    if after:
        dig = reference_cuts.cut_digest(idx, after)
        already = bool(output and reference_cuts.reference_for(output))
        if not already and (dig.get("script") or dig.get("summary")):
            st = after.get("settings") or after
            dur = round(kept, 1) if kept else (round(after["timeline"]["duration"], 1) if after.get("timeline") else None)
            out.append({"kind": "examples", "example_kind": "cut", "purpose": purpose, "source": source,
                        "output": output, "name": Path(output).name if output else None, "duration": dur,
                        "size": st.get("size"), "captions": st.get("captions"), "caption_file": st.get("caption_file"),
                        "end_card": st.get("end_card") or [], "pinned": True, "note": note or "", "digest": dig,
                        "default_checked": False})
    q = None if (note or instruction) else ask(purpose, ops)
    return out + ([q] if q else [])


def proposal_stats(purpose: str | None = None) -> dict:
    """Count accepted and discarded proposals (optionally filtered to a purpose group)."""
    rows = [e for e in edit_log.edits(include_rejected=True)
            if not purpose or (e.get("purpose") and memory.related(purpose, e["purpose"]) > 0)]
    accepted = sum(1 for e in rows if e.get("outcome") == "accepted")
    rejected = sum(1 for e in rows if e.get("kind") == "proposal_rejected")
    return {"accepted": accepted, "rejected": rejected, "total": accepted + rejected}


def opening_reviews(rows):
    """One latest decision per source. Restoring an opening withdraws that video's support."""
    openings = {}
    for e in rows:
        src = e.get("source") or e.get("output")
        cuts = (e.get("before") or {}).get("cuts") or []
        if not src or not cuts or e.get("kind") == "proposal_rejected":
            continue
        start = cuts[0][0]
        for op in edit_log.effective_ops(e):
            if op.get("s") is None:
                continue
            if op["op"] == "drop" and abs(op["s"] - start) <= 1.5:
                # A direct chat render has no reviewer decision. Its request still informs semantic review.
                if e.get("kind") != "chat_edit":
                    openings[src] = e["id"]
            elif op["op"] == "add" and op["s"] <= start + 1.5:
                openings.pop(src, None)
    return list(openings.values())


def suggestions(*, include_dismissed=False, rows=None) -> list[dict]:
    """Use the last explicit decision per source and setting, never one vote per save. Reviews of videos with no
    purpose add up to a suggestion for every clip."""
    prof = memory.profile()
    dismissed = set(prof["dismissed"])
    if rows is None:
        rows = edit_log.edits(include_rejected=True, include_chat=True, include_revisions=True)
    from_chat = {e["id"] for e in rows if e.get("kind") == "revision"}
    sources = {e["id"]: e.get("source") or e.get("output") for e in rows if e.get("kind") != "proposal_rejected"}
    groups: dict[tuple, list[dict]] = {}
    for e in rows:
        groups.setdefault(memory.group_key(e.get("purpose")), []).append(e)
    out = []
    for group_rows in groups.values():
        purpose = group_rows[-1].get("purpose")
        group_name = memory.where(purpose)
        current = memory.defaults(purpose)
        rules = [r for r in memory.rules_for(purpose, sources)[0] if purpose or not r.get("purpose")]

        def offer(key, kind, label, evidence, **extra):
            if key in dismissed and not include_dismissed:
                return
            item = dict(key=key, group=memory.place(purpose), purpose=purpose, kind=kind, label=label,
                        reviews=evidence, dismissed=key in dismissed, **extra)
            item["version"] = memory.memory_version(item)
            out.append(item)

        settings, lengths, discarded, began = {}, {}, {}, {}
        for e in group_rows:
            eid = e["id"]
            if e.get("kind") == "proposal_rejected":
                if e.get("output"):
                    discarded[e["output"]] = eid
                continue
            src = sources.get(eid)
            if not src:
                continue
            before = e.get("before") or {}
            ops = edit_log.effective_ops(e)
            for name, value, first in (c for op in ops if op.get("op") == "set" for c in taste.chosen(op, before)):
                votes = settings.setdefault(name, {})
                votes.pop(src, None)
                if value != began.setdefault((name, src), first):  # taken back, it is no choice
                    votes[src] = (value, eid)

            sec = e.get("final_seconds") or e.get("seconds") or {}
            prior, final = sec.get("before"), sec.get("after")
            if prior and final and prior > 0 and final > 0:
                if final <= 0.8 * prior:
                    lengths[src] = (final, eid)
                elif final > prior:
                    lengths.pop(src, None)

        for name, votes in settings.items():
            field, _, key = name.partition(".")
            near, picks, look = taste.NEAR.get(name, 0), list(votes.values()), taste.kept_look(current.get(field)) if key else None
            if len(picks) < 2 or field == "size" and not purpose:  # the shape, like the length, depends on where a clip goes
                continue
            value = max((v for v, _ in reversed(picks)), key=lambda v: sum(taste.close(v, w, near) for w, _ in picks))
            ids = [eid for v, eid in picks if taste.close(v, value, near)]
            existing = look if key else current.get(field)
            if len(ids) < 2 or 2 * len(ids) <= len(picks) or taste.close(value, (look or {}).get(key) if key else existing, near):
                continue
            keep_as = taste.kept_look({**(look or {}), key: value}) if key else value
            prefix = f"setting:{group_name}:{name}:"
            hidden = next((k for k in dismissed if k.startswith(prefix) and taste.close(json.loads(k[len(prefix):]), value, near)), None)
            offer(hidden or prefix + json.dumps(value), "default", f"{taste.LABEL[field]} {taste.show(field, keep_as)}", ids,
                  choice=[name, value], videos=len(picks), after_first=bool(from_chat & set(ids)),
                  **({"replaces": existing} if existing is not None else {}),
                  item=dict(kind="defaults", field=field, value=keep_as, purpose=purpose))

        openings = opening_reviews(group_rows)
        paused = any(r.get("paused") and memory.rule_key(r["text"]) == memory.rule_key(memory.OPENING_RULE)
                     and memory.same_group(r.get("purpose"), purpose) for r in prof["rules"])
        if len(openings) >= 2 and not paused and not any(memory.OPENING_WORDS.search(r["text"]) for r in rules):
            key = memory.dismissed_opening(dismissed, purpose) or f"opening_drop:{group_name}"
            offer(key, "rule", memory.OPENING_RULE, openings, item=dict(kind="rules", text=memory.OPENING_RULE, purpose=purpose))

        said = any(d["field"] == "length" and d.get("from") == "answer" and
                   (not d.get("purpose") or memory.same_group(purpose, d["purpose"])) for d in prof["defaults"])
        if purpose and len(lengths) >= 2 and not said:
            med = max(1, round(statistics.median(v for v, _ in lengths.values())))
            offer(f"length_short:{group_name}", "length", f"length about {med} s", [eid for _, eid in lengths.values()],
                  seconds=med)

        if purpose and len(discarded) >= 2:
            offer(f"proposal_reject:{group_name}", "notice", f"revisit the brief for {group_name}", list(discarded.values()))
    return out


def repeated(purpose: str | None = None, *, everywhere=False, reviews=None) -> list[dict]:
    """What two or more videos were changed to and the user has not kept, as `remember` takes it: for clips like this
    purpose or everywhere, or only what one of these reviews supports. learn_rules covers the openings of a purpose."""
    out, seen, own, wide = {}, set(), memory.defaults(purpose), memory.defaults()
    for s in sorted(suggestions(), key=lambda s: -memory.related(purpose, s["purpose"])):
        if s["kind"] not in ("default", "rule") or s["kind"] == "rule" and s["purpose"] or not (
                everywhere or memory.fits(purpose, s)) or reviews is not None and not set(reviews) & set(s["reviews"]):
            continue
        name, value = s.get("choice") or ("rule", s["item"]["text"])
        field, _, key = name.partition(".")
        # for one purpose, the closest choice or kept default speaks alone
        if not everywhere and (name in seen or not s["purpose"] and own.get(field) != wide.get(field)):
            continue
        seen.add(name)
        found = out.setdefault(s["group"], {**({"purpose": s["purpose"]} if s["purpose"] else {}), "chosen_in": {}})
        n = len(s["reviews"])
        found["chosen_in"][name] = f"{n} of {taste.count(s['videos'], 'video')}" if "videos" in s else taste.count(n, "video")
        if name == "rule":
            found["rule"] = value
            continue
        kept = found.setdefault("settings", {})
        if key:  # together the chosen keys change the look that applies now
            look = kept[field] if field in kept else memory.defaults(s["purpose"]).get(field)
            value = taste.kept_look({**(look or {}), key: value})
        kept[field] = value
    return list(out.values())


def repeated_text(found: list[dict], start: str) -> str:
    return "\n".join([start + " ask once, in one short question, whether to keep it. Yes: call remember with the same purpose, "
                      "settings and rule, and confirmed=true. No: dismiss it with app on the page memory/suggestions.",
                      *("- " + json.dumps(x, ensure_ascii=False) for x in found)])


def decide_suggestion(key: str, version: str, action: str):
    """Recompute under the profile lock. Never trust a proposed preference sent by a browser."""
    with locked():
        item = next((s for s in suggestions(include_dismissed=True) if s["key"] == key), None)
        if not item or item["version"] != version:
            raise ValueError("This suggestion changed. Refresh Memory to see the latest reviews.")
        if action == "restore" and item["dismissed"]:
            prof = memory.profile()
            prof["dismissed"].remove(key)
            write_json(data_dir() / "profile.json", prof)
        elif action == "dismiss" and not item["dismissed"]:
            memory.dismiss(key)
        elif action == "keep" and not item["dismissed"] and item["kind"] != "notice":
            if item["kind"] == "length":
                memory.answer(item["purpose"], None, seconds=item["seconds"], support=item["reviews"])
            else:
                memory.keep([{**item["item"], "from": "suggestion", "support": item["reviews"]}])
        else:
            raise ValueError("Choose an available suggestion action.")
