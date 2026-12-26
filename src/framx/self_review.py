"""Opt-in visual review. The model chooses one bounded edit, never supplies a timeline."""
import copy
import json
import math
import os
import secrets
import shutil
import tempfile
import time
from pathlib import Path

from . import media, render, review, review_agent, review_frames, revision, storage, timeline
from .edit import width
from .records import fmt_clock

BUDGET = 90  # combined model seconds, no retries
PREVIEW_BUDGET = 30
MAX_BRIEF = 800
MIN_SSIM = .99
MOVES = {
    "swap": "exchange this shot with the next []",
    "pace": "retime this shot and the next to put their cut at [second], within 25% of each length",
    "frame": "crop from source [anchor_x,anchor_y,start_zoom,end_zoom], zoom 1 to 1.35, 1 resets",
    "fit": "restore the entire source with a blurred surround []",
    "place": "move existing title to [center_x,center_y], x .15 to .85, y .10 to .90",
    "time": "set existing title [start_second,end_second], leave enough reading time",
}
GUIDE = (
    "Check the intended viewer experience against the finished frames. Trace setup, reveal and ending. "
    "Look for a specific missed beat, hidden subject or competing text. Respect deliberate negative space, "
    "stillness and constraints. Choose one small edit only for a visible problem that matters to the goal. "
    "Keep if already effective, ambiguous, outside these controls or likely to lose another strength. "
)
CHECK = (
    "Compare two anonymous takes at matching times. Which better achieves the goal? "
    "Weigh subject clarity, staging, rhythm and emotional payoff. A different style alone is a tie. "
    "Set risk true if the preferred take loses a detail, hurts continuity or legibility, or violates a constraint. "
    "Use unsure if the frames cannot establish an advantage. Do not infer sound or unseen action. "
    'Return JSON {"choice":"A"|"B"|"tie"|"unsure","risk":boolean,"frame":shown F number,'
    '"reason":one short visible reason in the goal language}. '
)


def _schema(**fields):
    return dict(type="object", additionalProperties=False, required=list(fields), properties=fields)


FRAME = {"type": "integer"}
TEXT = {"type": "string"}
FEEDBACK = _schema(frame=FRAME, reason=TEXT)
EDIT = _schema(move={"type": "string", "enum": ["keep", *MOVES]}, target=TEXT, frame=FRAME,
               values={"type": "array", "items": {"type": "number"}}, reason=TEXT)
VOTE = _schema(choice={"type": "string", "enum": ["A", "B", "tie", "unsure"]}, risk={"type": "boolean"},
               frame=FRAME, reason=TEXT)


def choices(n, frames):
    rate = timeline.rate(n)
    options = {}
    pinned = {a["anchor"]["clip"] for a in n.get("audio") or []
              if a.get("anchor") and a["anchor"].get("clip") is not None}
    video = n["video"]
    for i, c in enumerate(video):
        a, b = c["start"], c["start"] + c["frames"]
        if not any(a <= f < b for f in frames):
            continue
        pair = video[i:i+2]
        moves = []
        if c["kind"] in ("clip", "image", "freeze", "sequence") and not timeline.split(c) and not c.get("camera"):
            moves.extend(("frame", "fit"))
        split_pair = (any(s.get("j_cut") or s.get("l_cut") for s in pair)
                      or (i > 0 and bool(video[i - 1].get("l_cut")))
                      or (i + 2 < len(video) and bool(video[i + 2].get("j_cut"))))
        if (len(pair) == 2 and not n["snap"]
                and all(s["kind"] in ("clip", "image", "freeze", "sequence") and s["mute"] for s in pair)
                and not any(s["transition"] for s in video[i:i+3])
                and i not in pinned and (i + 1) not in pinned and not split_pair
                and any(b <= f < b + pair[1]["frames"] for f in frames)):
            moves.extend(("swap",) if any(s.get("camera") for s in pair) else ("swap", "pace"))  # a camera keeps its timing
        if moves:
            options[f"v{i+1}"] = dict(seconds=[round(float(t / rate), 3) for t in (a, b)],
                                      fit=c["fit"], focus=c["focus"], zoom=c["zoom"], moves=moves)
    for i, o in enumerate(n["overlays"]):
        a, b = timeline.overlay_frames(o, rate)
        if o["kind"] == "text" and any(a <= f < b for f in frames):
            options[f"t{i+1}"] = dict(seconds=[o["start"], o["end"]], position=o["position"],
                                      text=o["text"][:60], moves=["place", "time"])
    return options


def prompt(goal, options, duration):
    offered = {m for row in options.values() for m in row["moves"]}
    legend = ". ".join(f"{k} {v}" for k, v in MOVES.items() if k in offered)
    return (GUIDE + 'Return JSON {"move":"keep" or an offered move,"target":ID or "" for keep,'
            '"frame":shown F number evidencing the problem,"values":number array or [],'
            '"reason":one short concrete observation in the goal language}. Coordinates 0 to 1 from top left. '
            f"{legend}. Duration {duration}s. Audio locked. "
            f"Edit data {json.dumps(options, ensure_ascii=False, separators=(',', ':'))}\nGoal {goal}")


def _cited(answer, frames, schema):
    if (answer.keys() != schema["properties"].keys() or type(answer["frame"]) is not int
            or answer["frame"] not in frames or not isinstance(answer["reason"], str)
            or not 1 <= len(answer["reason"].strip()) <= 320):
        raise ValueError("The review did not cite a sampled frame. Your edit is unchanged.")


def _pace(items, pair, cut, rate):
    for item, shot, frames in zip(items, pair, (cut - pair[0]["start"], pair[1]["start"] + pair[1]["frames"] - cut)):
        if frames <= 0 or abs(frames - shot["frames"]) > .25 * shot["frames"]:
            raise ValueError("That change would retime too much of the shot.")
        duration = float(frames / rate)
        if shot["kind"] in ("clip", "sequence"):
            item["speed"] = (shot["out"] - shot["in"]) / duration
        else:
            item["duration"] = duration


def edit(answer, options, frames, tl, n):
    """Only edit values we independently validated. No new paths, words, filters or audio operations."""
    _cited(answer, frames, EDIT)
    move, key, v = answer["move"], answer["target"], answer["values"]
    if move == "keep":
        return None
    invalid = "The suggested edit is outside the review controls. Your edit is unchanged."
    if (not isinstance(key, str) or key not in options or move not in options[key]["moves"]
            or not isinstance(v, list) or len(v) != {"frame": 4, "time": 2, "place": 2, "pace": 1}.get(move, 0)
            or not all(type(x) in (float, int) and -1e6 < x < 1e6 and math.isfinite(x) for x in v)):
        raise ValueError(invalid)
    i, rate = int(key[1:]) - 1, timeline.rate(n)
    track = "video" if key[0] == "v" else "overlays"
    items = copy.deepcopy(tl[track])
    item, old = items[i], n[track][i]
    if track == "video":
        start, end = old["start"], old["start"] + old["frames"]
        if move in ("swap", "pace"):
            pair = n["video"][i:i+2]
            end += pair[1]["frames"]
            if move == "swap":
                items[i:i+2] = reversed(items[i:i+2])
                if i == 0 and isinstance(items[0].get("alternative"), dict) and "title" in items[0]["alternative"] \
                        and items[0]["alternative"].get("background") == "blur":
                    items[0]["alternative"].pop("background")
            else:
                _pace(items[i:i+2], pair, round(v[0] * rate), rate)
        elif move == "fit":
            item.update(fit="blur", zoom=None, focus=[.5, .5])
        elif all(0 <= x <= 1 for x in v[:2]) and all(1 <= z <= 1.35 for z in v[2:]):
            item.update(fit="crop", focus=v[:2], zoom=v[2:] if v[2:] != [1, 1] else None)
        else:
            raise ValueError(invalid)
    else:
        start, end = timeline.overlay_frames(old, rate)
        if move == "place":
            if not (.15 <= v[0] <= .85 and .1 <= v[1] <= .9):
                raise ValueError(invalid)
            item["position"] = v
        else:
            # Do not shorten a busy title below its reading time. Count wide glyphs twice.
            fades = sum(timeline.overlay_fades(old))
            readable = min(old["end"] - old["start"], width(old["text"]) / 16 + fades / 2)
            if not (0 <= v[0] < v[1] <= n["duration"] and v[1] - v[0] >= max(.5, fades, readable)):
                raise ValueError(invalid)
            item.update(start=v[0], end=v[1])
            a, b = timeline.overlay_frames(item, rate)
            if not (start <= answer["frame"] < end or a <= answer["frame"] < b):
                raise ValueError("The cited frame is outside the title change. Your edit is unchanged.")
            start, end = min(start, a), max(end, b)
    end = min(end, n["frames"])
    if not start <= answer["frame"] < end:
        raise ValueError("The cited frame is outside the edit. Your edit is unchanged.")
    return {track: items}, (start, end)


def protection(result, rendered):
    guard = result["picture_guard"]
    if result["verification"] not in ("pass", "not_requested"):
        return "A requested protection could not be verified."
    if not guard["clock_equal"] or not guard["mix_equal"] or not result["alignment"]:
        return "The frame times or decoded sound changed."
    if "base" in result and any(result["base"][k] != result["candidate"][k] for k in ("width", "height", "fps", "frames")):
        return "The delivered size or frame rate changed."
    if not guard["outside_exact"] and (guard["outside_min_ssim"] or 0) < MIN_SSIM:
        return "Picture quality outside the edit could not be preserved."
    if "title_context_min_ssim" in guard and (guard["title_context_min_ssim"] or 0) < MIN_SSIM:
        return "The picture around the title could not be preserved."
    if guard.get("swap_min_ssim", 1) < MIN_SSIM:
        return "The reordered shots did not preserve all the original pictures."
    if rendered["clipped"]:
        return "The candidate has unresolved delivery problems."
    start, end = guard["window_frames"]
    if not result["changes"]:
        return "No visible improvement was detected."
    for c in result["changes"]:
        if c["kind"] == "detail_loss" and max(guard.get("title_context_min_ssim") or 0,
                                             guard.get("swap_min_ssim", 0)) >= MIN_SSIM:
            continue
        if c["track"] != "picture" or c["kind"] != "replace":
            return "The comparison flagged a change to delivery quality or timing."
        a, b = c["after_frames"]
        if not start <= a < b <= end:
            return "Picture changes extend beyond the intended edit."
        if (gap := guard.get("title_gap_frames")) and a < gap[1] and gap[0] < b:
            return "The picture changed between the old and new title times."
    return "" if any(c["kind"] == "replace" for c in result["changes"]) else "No visible improvement was detected."


def preferred(answer, frames, changed, candidate):
    _cited(answer, frames, VOTE)
    return (answer["choice"] == candidate and answer["risk"] is False
            and any(a <= answer["frame"] < b for a, b in changed))


def second_look(proposal, ask, n, changed, evidence, *, matched_shots=False):
    frames = review_frames.pick(n, 6, changed=changed, evidence=evidence)
    paths = [proposal.before, proposal.movie]
    candidate = secrets.choice("AB")
    if candidate == "A":
        paths.reverse()
    proposal.run.emit("step", id="self-review", state="running", doing="Comparing both cuts in random order")
    context = ("Both takes contain the same shots in different orders. Every moved frame was matched. "
               "Judge the sequence, not apparent omissions between samples. " if matched_shots else "")
    vote = ask(CHECK + context + f"Duration {n['duration']}s. Goal {proposal.request_text}", VOTE, paths, frames)
    return vote if preferred(vote, frames, changed, candidate) else None


def describe(answer):
    shot = int(answer["target"][1:])
    move, v = answer["move"], answer["values"]
    if move == "title":
        return (f"Set title {shot} to {v[2]:.1%} of the short edge at {v[4]:.0%} across and {v[5]:.0%} down, "
                f"from {v[0]:g} to {v[1]:g} seconds.")
    if move == "time":
        return f"Show title {shot} from {v[0]:g} to {v[1]:g} seconds."
    if move == "place":
        return f"Move title {shot} to {v[0]:.0%} across and {v[1]:.0%} down the frame."
    if move == "swap":
        return f"Swap shots {shot} and {shot + 1}."
    if move == "pace":
        return f"Retime shots {shot} and {shot + 1} to cut at {v[0]:g} seconds."
    if move == "fit":
        return f"Show the entire picture in shot {shot}."
    return f"Reframe shot {shot} around {v[0]:.0%} across and {v[1]:.0%} down."


def run(proposal, n, *, feedback_only=False):
    """Inspect the handoff. Only requests for a comparison may stage a new cut."""
    job = proposal.run
    started = time.monotonic()
    goal = proposal.request_text
    stats = proposal.stats
    with job.cond:
        media.check_cancel(job.cancel_event)
        if job.meta["status"] != "working":
            job.set(status="working")

    def step(label):
        job.emit("step", id="self-review", state="running", doing=label)

    def ask(text, schema, paths, frames):
        proposal._check_base()
        return send(text, schema, review_frames.sheet(n, paths, frames, job.cancel_event))

    def send(text, schema, image):
        proposal.check_files()
        used = sum(t["seconds"] for t in stats["turns"])
        limit = PREVIEW_BUDGET if proposal.original_brief else BUDGET
        if used >= limit:
            raise ValueError("Review timed out. Your edit is unchanged.")
        answer, usage = review_agent.ask(job.meta, text, schema, image, job.cancel_event, limit - used)
        stats["turns"].append(usage)
        media.check_cancel(job.cancel_event)
        proposal.check_files()
        if proposal.original_brief and usage["seconds"] >= PREVIEW_BUDGET:
            raise ValueError("Review timed out. Your edit is unchanged.")
        return answer

    def finish(reason, decision="kept"):
        media.check_cancel(job.cancel_event)
        stats.update(decision=decision, seconds=round(time.monotonic() - started, 3))
        job.emit("step", id="self-review", state="done", review=stats)
        return reason

    step("Preparing frames")
    take = None
    if proposal.original_brief:
        from . import review_intent, review_preview
        stats.update(mode="brief", previews=0, cached=False)
        intent = review_intent.read(goal)
        offers = review_intent.options(n, intent)
        if not offers:
            return finish("Kept your edit. No isolated visual change suited this brief.")
    else:
        frames = review_frames.pick(n)
        if not feedback_only:
            options = choices(n, frames)
            if not options or len(options) > 24:
                return finish("No clear shot or title to isolate. Your edit is unchanged.")
    proposal.prepare_base()
    if proposal.saved:
        from .picture_checks import changed_since
        rec = proposal._before_record
        if (changed_since(n, rec.get("rendered_at", 0), rec.get("source_files"))
                or rec.get("movie_hash") != render._movie_hash(proposal.before)
                or (rec["timeline"]["frames"], rec["timeline"]["fps"]) != (n["frames"], n["fps"])):
            raise ValueError("The material no longer matches this cut. Render a fresh MP4 before visual review.")
    if feedback_only:
        step("Reviewing the cut")
        context = f"Original brief for context: {proposal.brief}\n" if proposal.brief and len(proposal.brief) <= MAX_BRIEF else ""
        question = (
            "Answer the user's question about the finished cut in their language. Cite a visible example. "
            "If the samples are inconclusive, explain why. Do not infer sound, unseen action or intent. "
            'Return JSON {"frame":shown F number,"reason":answer of at most 320 characters}. '
            f"Duration {n['duration']}s. {context}User request: {goal}"
        )
        answer = ask(question, FEEDBACK, [proposal.before], frames)
        _cited(answer, frames, FEEDBACK)
        at = float(answer["frame"] / timeline.rate(n))
        return finish(f"{answer['reason'].strip()} ({fmt_clock(at)})", "feedback")
    if proposal.original_brief:
        step("Previewing the change locally")
        takes = review_preview.previews(n, proposal.timeline, proposal.before, offers, intent, job.cancel_event)
        proposal.check_files()
        stats["previews"] = len(takes) - 1
        if len(takes) < 2:
            return finish("Kept your edit. No clear difference to compare.")
        frames = list(takes[0].pictures)
        options = choices(n, frames)
        step("Comparing anonymous previews against the original brief")
        take, answer = review_preview.vote(proposal, n, takes, send)
        if not take:
            return finish("Kept your edit. No clear, safe gain in the previews.", "declined")
    else:
        step("Checking the cut against your goal")
        answer = ask(prompt(goal, options, n["duration"]), EDIT, [proposal.before], frames)
    change = (review_intent.apply(take.option, answer["frame"], options, frames, proposal.timeline, n) if take
              else edit(answer, options, frames, proposal.timeline, n))
    if not change:
        return finish("Kept your edit. " + answer["reason"])
    if not take and stats["turns"][0]["seconds"] >= BUDGET:
        raise ValueError("Review timed out. Your edit is unchanged.")
    delta, window = change
    if not take and answer["move"] == "place":
        overlay = n["overlays"][int(answer["target"][1:]) - 1]
        if not review_frames.title_fits(n, overlay, answer["values"], job.cancel_event):
            return finish("The title may extend outside the frame. Kept your edit.", "blocked")
    at = float(answer["frame"] / timeline.rate(n))
    regions = ()
    if take and "overlays" in delta:
        after = timeline.normalize({**proposal.timeline, **delta})
        regions = review_frames.title_regions(n, after, job.cancel_event)
        if not regions:
            return finish("The title boundary could not be verified. Kept your edit.", "blocked")
        window = min(r[4] for r in regions), min(n["frames"], max(r[5] for r in regions))
    result, rendered = proposal.stage(delta, [dict(at=at, track="picture", label="Visual review")], window, regions)
    guard = result["picture_guard"]
    index = int(answer["target"][1:]) - 1
    if answer["move"] == "time":
        old, new = n["overlays"][index], delta["overlays"][index]
        early, late = sorted(timeline.overlay_frames(o, timeline.rate(n)) for o in (old, new))
        if early[1] < late[0]:
            guard["title_gap_frames"] = [early[1], late[0]]
    if answer["move"] == "swap" and guard["clock_equal"]:
        score = review_frames.swapped_similarity([proposal.before, proposal.movie], n, index, job.cancel_event)
        if score is not None:
            guard["swap_min_ssim"] = score
    if regions and guard["clock_equal"]:
        scores = revision.native_similarity([proposal.before, proposal.movie], n["frames"], job.cancel_event,
                                            masks=regions)
        guard["title_context_min_ssim"] = min(scores)
    elif answer["move"] in ("time", "place") and any(c["kind"] == "detail_loss" for c in result["changes"]):
        records = [proposal._before_record, json.loads(proposal.record.read_text())]
        guard["title_context_min_ssim"] = review_frames.title_context(
            [proposal.before, proposal.movie], records, index, job.cancel_event)
    if problem := protection(result, rendered):
        return finish(problem + " Kept your edit.", "blocked")
    changed = [c["after_frames"] for c in result["changes"] if c["kind"] == "replace"]
    if take:
        if (not any(a <= answer["frame"] < b for a, b in changed)
                or not review_preview.matches(take, proposal.movie, job.cancel_event)):
            return finish("The export did not confirm the preview. Kept your edit.", "blocked")
        proposal.check_files()
        vote = answer
    else:
        vote = second_look(proposal, ask, n, changed, answer["frame"], matched_shots="swap_min_ssim" in guard)
        if not vote:
            return finish("Kept your edit. The second look found no clear, safe gain.", "declined")
    sr = dict(move=answer["move"], at=at, evidence=answer["reason"],
              checked_at=float(vote["frame"] / timeline.rate(n)), turns=stats["turns"],
              values=list(answer.get("values") or []))
    if answer["move"] == "frame":
        old = n["video"][index]
        sr["before"] = {"focus": old["focus"], "zoom": old["zoom"]}
    result["self_review"] = sr
    if take:
        result["self_review"].update(mode="brief", previews=stats["previews"], cached=stats["cached"])
    proposal.summary = describe(answer)
    proposal.offer(result)
    return finish(proposal.summary, "proposed")


def _publish(p, out):
    """Create a separate editable take. Install the movie last and never replace an existing path."""
    p.check_files()
    record = render.record_path(out)
    record.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp, tempfile.TemporaryDirectory(dir=record.parent) as cache:
        movie = Path(temp) / out.name
        shutil.copy2(p.movie, movie)
        rec = json.loads(p.record.read_text())
        rec.update(output=str(out), mtime=movie.stat().st_mtime_ns, self_review=p.comparison["self_review"])
        staged = Path(cache) / "record.json"
        staged.write_text(json.dumps(rec, ensure_ascii=False))
        files = [(staged, record)]
        for ext in (".words.json", ".srt"):
            source, dest = p.movie.with_suffix(ext), movie.with_suffix(ext)
            if source.exists():
                if ext == ".words.json":
                    dest.write_text(json.dumps({**json.loads(source.read_text()), "output": str(out)}, ensure_ascii=False))
                else:
                    shutil.copy2(source, dest)
                files.append((dest, out.with_suffix(ext)))
        p.check_files()
        written = []
        try:
            for source, target in [*files, (movie, out)]:
                media.check_cancel(p.run.cancel_event)
                storage.link(source, target)
                written.append((target, target.stat()))
        except BaseException:
            for target, stat in reversed(written):
                if target.exists() and os.path.samestat(target.stat(), stat):
                    target.unlink()
            raise
    render.remember_movie(record, rec)


def review_copy(video, goal, agent, output, *, cancel=None, original_brief=False):
    from .proposals import Proposal
    base = Path(video).expanduser().resolve(strict=True)
    out = Path(output).expanduser().absolute()
    if not out.parent.is_dir() or out.suffix.lower() != ".mp4":
        raise ValueError("Choose a new MP4 in an existing folder.")
    out = out.parent.resolve() / out.name
    if any(os.path.lexists(path) for path in (out, out.with_suffix(".words.json"), out.with_suffix(".srt"),
                                               render.record_path(out))):
        raise ValueError("Choose a fresh output name. The movie, sidecars or render record already exist.")
    p = Proposal(base, {"version": review.record(base)["mtime"]}, goal, agent, None, saved=True, visual=True,
                 original_brief=original_brief)
    try:
        if cancel is not None:
            p.run.cancel_event = cancel
        p.worker.run()
        media.check_cancel(cancel)
        last = p.run.events[-1]
        if p.run.meta["status"] != "done":
            raise ValueError(last["text"])
        result = {**p.stats, "message": last["text"], "original": str(base),
                  "agent": agent, "model": p.run.meta["model"], "effort": p.run.meta["effort"]}
        if p.comparison:
            _publish(p, out)
            finding = p.comparison["self_review"]
            result.update(candidate=str(out), guard=p.comparison["picture_guard"],
                          **{key: finding[key] for key in ("move", "evidence", "at", "checked_at")})
        return result
    finally:
        p.close()
