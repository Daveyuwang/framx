"""Local editorial rule discovery for agents. Read the review log without consuming feedback."""
from . import edit_log, habits, memory, reference_cuts, storage, taste


def _changes(row):
    """What the user changed or took up from a proposal, a line each. A review framx ran on its own teaches nothing."""
    lines = taste.told(edit_log.effective_ops(row), row)
    return lines + taste.told([], row.get("proposal_edits") or {}) if row.get("outcome") else lines


def _eligible(row):
    if row.get("kind", "review") not in ("review", "chat_edit") or row.get("outcome") not in (None, "accepted", "applied"):
        return False
    if not (row.get("source") or row.get("output")):
        return False
    if (row.get("note") or "").strip():
        return True
    # A generated summary or an unchanged save is not evidence of a user preference.
    manual = row.get("kind") != "chat_edit" and (row.get("ops") or row.get("edits"))
    requested = (row.get("instruction") or "").strip()
    return bool((manual or requested) and _changes(row))


def _evidence(rows, sources):
    """Keep the model's context bounded. Source numbers only distinguish videos in this response."""
    names, recent = {}, []
    for row in reversed(rows):
        src = sources[row["id"]]
        if src in names:
            continue
        names[src] = len(names) + 1
        detail = {"id": row["id"], "source": names[src]}
        for field in ("note", "instruction"):
            if row.get(field):
                detail[field] = reference_cuts.clip_text(row[field])[:200]
        detail["changes"] = [x[:120] for x in _changes(row)[:4]]
        recent.append(detail)
        if len(recent) == 8:
            break
    return recent


def learn_rules(purpose: str, rule: str | None = None, reviews: list[str] | None = None,
                save: bool = False) -> dict:
    """Scan one purpose or record an agent's inference. Validate and merge against one locked snapshot."""
    purpose = " ".join(purpose.split())
    if not purpose or len(purpose) > 200:
        raise ValueError("Give a purpose of 1–200 characters. Inferences cannot apply to every clip.")
    if rule is not None:
        rule = " ".join(rule.split())
        if not memory.rule_key(rule) or len(rule) > 500 or not reviews:
            raise ValueError("Give a short rule (1–500 characters) and supporting review IDs.")
    elif reviews is not None:
        raise ValueError("Include a rule when citing reviews.")
    with storage.locked():
        prof = memory.profile()
        rows = [e for e in edit_log.edits(include_chat=True) if memory.same_group(purpose, e.get("purpose")) and _eligible(e)]
        sources = {e["id"]: e.get("source") or e["output"] for e in rows}
        result = {"purpose": purpose, "preview": not save, "saved": False, "rules": []}
        scoped = [r for r in prof["rules"] if memory.same_group(purpose, r.get("purpose"))]
        general = [r for r in prof["rules"] if not r.get("purpose")]
        if rule is None:
            result["reviews"] = _evidence(rows, sources)
        elif any(e not in sources for e in reviews):
            raise ValueError("Cite only saved changes or notes for this purpose. Scan learn_rules for eligible review IDs.")

        text = rule or memory.OPENING_RULE
        key = memory.rule_key(text)
        existing = next((r for r in scoped if memory.rule_key(r["text"]) == key), None)
        if rule is None:
            # The detector below reports its own up-to-date status, even when support is withdrawn.
            result["tentative"] = [{"id": r["id"], "text": r["text"]} for r in reversed(scoped)
                                   if r is not existing and not r.get("paused") and not memory.active(r, sources)][:8]
        if (memory.inference_blocked(prof, text, purpose) or any(memory.rule_key(r["text"]) == key for r in general)
                or (existing and (memory.stated(existing) or existing.get("paused")))):
            return {**result, "skipped": "Removed, dismissed, paused or already confirmed."}
        opening = key == memory.rule_key(memory.OPENING_RULE)
        if opening:
            support = habits.opening_reviews(rows)
            if reviews and not set(reviews) <= set(support):
                raise ValueError("Those reviews do not support the opening rule.")
            if not existing and not reviews and len(support) < 2:
                return result
            if existing and existing.get("learned") != "opening_drop":
                return {**result, "skipped": "This rule was saved separately."}
            if any(r is not existing and memory.OPENING_WORDS.search(r["text"]) for r in scoped + general):
                if not existing:
                    return {**result, "skipped": "An opening preference already exists. Respect it."}
                support = []  # A newer explicit opening choice supersedes this detector's inference.
        else:
            # One citation per source. Stable iteration makes duplicate calls and reversed IDs equivalent.
            ids = set(reviews) | set((existing or {}).get("support", []))
            support = list({src: eid for eid, src in sources.items() if eid in ids}.values())

        item = existing or {"text": text, "purpose": purpose, "from": "agent", "confirmed": False,
                            "learned": "opening_drop" if opening else "agent"}
        changed = item.get("support") != support
        if save and changed:
            item["support"] = support
            if not existing:
                item = memory.add(prof, "rules", item)
            elif not support:
                # Only the detector's own unconfirmed inference can lose all its evidence.
                prof["rules"].remove(existing)
            storage.write_json(storage.data_dir() / "profile.json", prof)
            result["saved"] = True
        status = "active" if len(support) >= 2 else "tentative" if support else "withdrawn"
        result["rules"].append({"id": item.get("id"), "text": item["text"], "reviews": support,
                                "videos": len(support), "status": status})
        return result
