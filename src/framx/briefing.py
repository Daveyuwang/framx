"""What an agent reads before it plans a video, and after the user has reviewed one."""
import statistics
from pathlib import Path

from . import edit_log, habits, memory, reference_cuts, taste
from .storage import data_dir, locked, read_json, write_json

RULES_SHOWN = 5          # rules per platform a planner sees when no user brief is stated
INFERRED_WITH_BRIEF = 2  # max agent-inferred rules shown alongside a user-stated platform brief
REF_CUTS_SHOWN = 2       # approved reference cuts per platform a planner sees
REVISIONS_SHOWN = 2      # concrete before/after revision pairs per platform a planner sees


def _extra_default_lines(active_now: dict, scope: str | None, note: tuple[float, int] | None) -> list[str]:
    out = []
    if "card" in active_now:
        out.append(f"end card: {'close on a title card' if active_now['card'] else 'no end card'} for {memory.where(scope)}")
    if "music" in active_now:
        out.append(f"music: {active_now['music']:g} dB under the voices for {memory.where(scope)}; render sets a music "
                   "track that gives no level there")
    if "reframe" in active_now:
        out.append(f"crops {taste.show('reframe', active_now['reframe'])} for {memory.where(scope)}; render applies it to clips "
                   "you give no focus")
    if "duck" in active_now or "music_fade" in active_now:
        bits = ([f"the music {taste.show('duck', active_now['duck'])} between the voices"] if "duck" in active_now else []) \
            + ([f"fades out {taste.show('music_fade', active_now['music_fade'])}"] if "music_fade" in active_now else [])
        out.append(f"music: {' and '.join(bits)} for {memory.where(scope)}; render applies it to music tracks that do not say")
    if "title_style" in active_now:
        out.append(f"titles: {taste.show('title_style', active_now['title_style'])} for {memory.where(scope)}; framx gives this look to a "
                   "title that sets none of size, color, background and bold")
    if "snap" in active_now:
        out.append(f"beat snapping: snap cuts to the {active_now['snap']} of the music for {memory.where(scope)} when cutting to a track")
    if note:
        said = "the length the user asked for" if note[1] == 0 else \
            f"the median of {note[1]} reviewed clip{'' if note[1] == 1 else 's'}"
        out.append(f"length: about {note[0]:g} s for {memory.where(scope)}, {said}. Plan to it; render refuses cuts over twice as long unless you "
                   "pass length because the user asked for a longer clip")
    return out


def profile_text(purpose: str | None = None, *, include_examples: bool = True,
                 rationale_only: bool = True, legacy_rules: bool = False) -> str:
    prof = memory.profile()
    waived, again = memory.accepted(purpose), habits.repeated(purpose, everywhere=not purpose)
    if not (prof["defaults"] or any(not r.get("paused") for r in prof["rules"]) or prof["glossary"]
            or (include_examples and prof["examples"]) or waived or again):
        from . import lessons
        warn = lessons.warning()
        return ("no preferences yet: they come from the user's reviews of rendered videos (review, then "
                "feedback) and from rules the user confirms (remember)") + (f"\n{warn}" if warn else "")
    lines, active_now = [], memory.defaults(purpose)
    settings_kept = [d for d in prof["defaults"] if d["field"] in taste.DEFAULTABLE]
    if purpose and not legacy_rules:
        settings_kept = [d for d in settings_kept if not d.get("purpose") or memory.related(purpose, d["purpose"]) > 0]
    if settings_kept:
        lines.append("setting defaults (render uses them when you leave the setting out; passing it overrides):")
        for d in sorted(settings_kept, key=lambda d: -memory.related(purpose, d.get("purpose"))):
            on = active_now.get(d["field"]) == d["value"]
            lines.append(f"- [{d['id']}] {memory.describe(d)}" + ("" if on or not purpose else "  (not for this purpose)"))
    from . import lessons
    warn = lessons.warning()
    if purpose:
        lines += _extra_default_lines(active_now, purpose, memory.length_note(purpose))
        if warn:
            lines.append(warn)
    else:
        lines += _extra_default_lines(active_now, None, memory.length_note(None))
        seen_groups: dict[tuple, str] = {}
        for d in prof["defaults"]:
            if d["field"] not in taste.DEFAULTABLE and d.get("purpose"):
                seen_groups.setdefault(memory.group_key(d["purpose"]), d["purpose"])
        for gkey, grp_purpose in seen_groups.items():
            mine = [d for d in prof["defaults"] if d.get("purpose") and memory.group_key(d["purpose"]) == gkey]
            grp_only = {}
            for field in taste.TYPED[:-1]:
                if field in taste.DEFAULTABLE:
                    continue
                cands = [d for d in mine if d["field"] == field]
                if cands:
                    grp_only[field] = max(cands, key=lambda d: int(d["id"][1:]))["value"]
            mine_lens = [d for d in mine if d["field"] == "length"]
            len_note = None
            if mine_lens:
                said = [d for d in mine_lens if d.get("from") == "answer"]
                if said:
                    len_note = (max(said, key=lambda d: int(d["id"][1:]))["value"], 0)
                else:
                    len_note = (round(statistics.median(d["value"] for d in mine_lens), 1), len(mine_lens))
            lines += _extra_default_lines(grp_only, grp_purpose, len_note)
        if warn:
            lines.append(warn)
    if again:
        lines.append(habits.repeated_text(again, "Two or more videos were changed to this after their first version. It is not saved. Start "
                                          "from it unless the request says otherwise, and"))
    sources = edit_log.edit_sources()
    rules, tentative = memory.rules_for(purpose, sources)
    if rules:
        if purpose and not legacy_rules:
            user_rules = [r for r in rules if memory.stated(r)]
            inferred_rules = [r for r in rules if not memory.stated(r)]
            cap = INFERRED_WITH_BRIEF if user_rules else RULES_SHOWN
            shown_rules = (user_rules + inferred_rules[:cap])[:RULES_SHOWN]
        else:
            shown_rules = rules[:RULES_SHOWN if purpose else None]
        has_user_brief = any(memory.stated(r) for r in shown_rules)
        head = "rules the user's reviews and confirmations support" + (f", for {memory.where(purpose)}" if purpose else "")
        if has_user_brief and not legacy_rules:
            head += " (the user's own words and target length take precedence over agent-inferred notes)"
        lines.append(head + ":")
        lines += [f"- [{r['id']}] {memory.describe(r)}" + ("  (the user's words: they come first)" if memory.stated(r) else "")
                  for r in shown_rules]
        if purpose and len(rules) > RULES_SHOWN:
            lines.append(f"({len(rules) - RULES_SHOWN} more for {memory.where(purpose)} are left out: merge them with remember "
                         "and replaces when you next read feedback)")
    if tentative:
        lines.append(f"{len(tentative)} tentative rule{'' if len(tentative) == 1 else 's'} seen in one video's review "
                     "so far: not used for planning; feedback lists them")
    if include_examples:
        cuts, revs = reference_cuts.examples_for(purpose, rationale_only=rationale_only)
        shown_cuts = reference_cuts.distinct(cuts, REF_CUTS_SHOWN if purpose else len(cuts))
        shown_revs = reference_cuts.distinct(revs, REVISIONS_SHOWN if purpose else len(revs))
        if shown_cuts:
            lines.append("reference cuts the user approved" + (f" for {memory.where(purpose)}" if purpose else "")
                         + " (match their hook style, pacing, structure and selection bar; never copy topics or wording from earlier videos):")
            lines += [reference_cuts.as_text(x) for x in shown_cuts]
        if shown_revs:
            lines.append("recent revisions the user made" + (f" for {memory.where(purpose)}" if purpose else "")
                         + " (what they changed in earlier drafts and why):")
            lines += [reference_cuts.as_text(x) for x in shown_revs]
    if prof["glossary"]:
        lines.append("spellings index_video enforces in every video: "
                     + ", ".join(f"[{g['id']}] {g['term']}" for g in prof["glossary"]))
    if waived:
        lines.append("problems the user accepted in the framx app; check_video lists them as accepted, not fixed:")
        lines += [f"- [{x['id']}] {memory.describe(x)}" for x in waived]
    if not lines:
        return (f"no preferences for {memory.where(purpose)} yet: they come from the user's reviews of rendered videos (review, then "
                "feedback) and from rules the user confirms (remember)" if purpose else
                "no preferences yet: they come from the user's reviews of rendered videos (review, then "
                "feedback) and from rules the user confirms (remember)")
    lines.append("forget an item by its id when the user asks")
    return "\n".join(lines)


def pending_feedback(video=None, purpose: str | None = None) -> tuple[str, dict | None, list[str]]:
    """Read the summary, pending platform question and IDs to mark seen after delivery."""
    output = video
    seen = set(read_json(data_dir() / "seen.json", []))
    if output is not None:
        out = Path(output).expanduser().resolve()
        all_for = edit_log.edits(out, include_rejected=True, include_chat=True)
        if not all_for:
            from . import review
            try:
                review.reopen(out)  # a movie that someone renamed takes its reviews along
            except LookupError:
                if not out.exists():
                    return (f"{out}: no such file. Give the absolute path of a video framx rendered, or leave video out to "
                            "read every new review"), None, []
            all_for = edit_log.edits(out, include_rejected=True, include_chat=True)
        new = [e for e in all_for if e["id"] not in seen]
        if not new:
            n = len(all_for)
            return (f"no new review of {out.name}" + (f" ({n} seen before)" if n else "")
                    + ": the user saves changes in the framx app, which review opens"), None, []
    else:
        all_for = [e for e in edit_log.edits(include_rejected=True, include_chat=True)
                   if not purpose or (e.get("purpose") and memory.related(purpose, e["purpose"]) > 0)]
        new = [e for e in all_for if e["id"] not in seen]
        if not new:
            return "no new reviews" + (f" for {memory.where(purpose)}" if purpose else ""), None, []
    kept = {}
    for kind in ("defaults", "rules", "glossary", "examples"):
        for item in memory.profile()[kind]:
            kept.setdefault(item.get("edit"), []).append(f"[{item['id']}] {memory.describe(item)}")
    lines = []
    for e in new:
        name = Path(e["output"]).name
        if e.get("kind") == "proposal_rejected":
            lines.append(f"discarded proposal {e['id']} on {name}, {e['time']}"
                         + (f" (purpose: {e['purpose']})" if e.get("purpose") else "") + ":")
            if e.get("instruction"):
                lines.append(f'- user asked: "{e["instruction"]}"')
            if e.get("summary"):
                lines.append(f'- agent proposed: "{e["summary"]}" (user kept their own draft)')
            continue
        label_kind = "assistant edit" if e.get("kind") == "chat_edit" else "review"
        lines.append(f"{label_kind} {e['id']} of {name}, saved {e['time']}"
                     + (f" (purpose: {e['purpose']})" if e.get("purpose") else "") + ":")
        if e.get("instruction"):
            lines.append(f'- user asked the assistant: "{e["instruction"]}"'
                         + (f" ({e['outcome']})" if e.get("outcome") else ""))
        if e.get("proposal_summary"):
            lines.append(f'- accepted proposal: "{e["proposal_summary"]}"')
        if e.get("outside"):
            lines.append(f"- this save replaced the changes made outside framx ({'; '.join(e['outside'])}), which are not in "
                         "the new render: make them again and adopt it, or put them in the timeline")
        sec = e.get("final_seconds") or e.get("seconds") or {}
        if None not in (sec.get("before"), sec.get("after")) and sec["before"] != sec["after"]:
            lines.append(f"- the clip played {sec['before']:g} s of speech; the user's version plays "
                         f"{sec['after']:g} s")
        own, offered = taste.told(e["ops"], e), taste.told(e.get("proposal_ops") or [], e.get("proposal_edits") or {})
        lines += [f"- {x}" for x in own] or ([] if offered else ["- no changes"])
        lines += [f"- (from accepted proposal) {x}" for x in offered]
        c = e.get("cost") or {}
        if c:
            lines.append(f"edit cost {c['total']}: {taste.count(c['words'], 'word')} of speech, "
                         f"{taste.count(c['settings'], 'setting')}, {taste.count(c['spellings'], 'caption word')}"
                         + (f", {taste.count(c['clips'], 'timeline change')}" if c.get("clips") else ""))
        if e.get("note"):
            lines.append(f'the user\'s note: "{e["note"]}"')
        if kept.get(e["id"]):
            lines.append("kept as preferences: " + "; ".join(kept[e["id"]]))
    reviews_only = [e for e in new if e.get("kind", "review") != "proposal_rejected"]
    last_entry = reviews_only[-1] if reviews_only else new[-1]
    last, eff_purpose = last_entry["id"], last_entry.get("purpose") or purpose
    sources = edit_log.edit_sources()
    rules, tentative = memory.rules_for(eff_purpose, sources)
    pending_ask = None
    if reviews_only:
        q = habits.ask(eff_purpose, [o for e in reviews_only for o in edit_log.effective_ops(e)])
        if q and not any(p.get("kind") == "ask" for e in reviews_only for p in e.get("proposals", [])):  # the app asked already
            pending_ask = {"ask": q, "review": last, "purpose": eff_purpose}
            if q["content"]:
                lines.append(f"The user has not said yet what {memory.where(eff_purpose)} should keep. Ask them in one short question, offering "
                             "your clearest reading of these changes as a suggestion, and remember their answer with confirmed=true "
                             f"and review={last} (replaces=[the tentative rule's id] if they take one). One sentence from the user "
                             "teaches more than many reviews.")
            if q["length"]:
                lines.append(f"Ask too how long {memory.where(eff_purpose)} should be" + (f" (the clips they kept run about {q['kept']:g} s)"
                             if q["kept"] else "") + " and pass the answer to remember as seconds with the same purpose.")
        if again := habits.repeated(everywhere=True, reviews=[e["id"] for e in reviews_only]):
            lines.append(habits.repeated_text(again, "Two or more videos have now been changed to this. Please"))
        target_name = Path(last_entry["output"]).name
        lines.append(f"{target_name} is now the user's version."
                     + (" Use learn_rules with each reviewed purpose and "
                        "save=true to detect repeatable edits. For other reusable content, tone or pacing choices, "
                        "pass rule and the supporting reviews to learn_rules. Reuse tentative wording where it fits. "
                        "Two different source videos activate an inference. Skip one-offs and conflicts."
                        if any(e.get("purpose") for e in reviews_only) else "")
                     + " Use remember with confirmed=true only for explicit user decisions.")
    else:
        lines.append("Only discarded proposals were logged since the last feedback check; the user kept their previous draft. "
                     "Review what they rejected above before proposing similar edits.")
    if tentative:
        lines.append(f"tentative rules for {memory.where(eff_purpose)}:")
        lines += [f"- [{r['id']}] {r['text']} (seen in {Path(sources.get(r['support'][0]) or '?').name})" if r.get("support")
                  else f"- [{r['id']}] {r['text']}" for r in tentative[:10]]
    if rules:
        lines.append(f"rules for {memory.where(eff_purpose)}: " + "; ".join(f"[{r['id']}] {r['text']}" for r in rules[:RULES_SHOWN * 2]))
        if eff_purpose and len(rules) > RULES_SHOWN:
            lines.append(f"there are {len(rules)} rules for {memory.where(eff_purpose)}, more than {RULES_SHOWN}: merge those that "
                         "overlap with remember and replaces, keeping what they say")
    return "\n".join(lines), pending_ask, [e["id"] for e in new]


def mark_seen(ids):
    if ids:
        with locked():
            cur_seen = set(read_json(data_dir() / "seen.json", []))
            write_json(data_dir() / "seen.json", sorted(cur_seen.union(ids)))


def feedback_with_ask(output=None, purpose: str | None = None) -> tuple[str, dict | None]:
    text, pending, ids = pending_feedback(output, purpose)
    mark_seen(ids)
    return text, pending


def feedback_text(output=None, purpose: str | None = None) -> str:
    """Unseen reviews (for one rendered video, or across recent videos for a purpose); marks them seen."""
    return feedback_with_ask(output, purpose)[0]
