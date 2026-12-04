"""Let an agent revise an unsaved timeline. Only an accepted proposal replaces the saved movie."""
import json
import os
import re
import shutil
import tempfile
import threading
from functools import cache
from pathlib import Path

from . import edit, feedback, review, runs, timeline
from .render import _defaults, index_of, record_path, render_timeline, review_settings, save_record, speech_of

CAPTION_LOOK = (
    "caption_style is the caption look. Give only the keys you change; a key set to null goes back to framx's "
    "default. size: 0.5 to 2, 1 is the default. position: where the bottom of the captions sits, 0.1 to 0.98 "
    "(0 top, 1 bottom). background: a box behind them, \"#RRGGBB\" or \"#RRGGBBAA\". color: the text, \"#RRGGBB\", "
    "white by default. highlight: the colour of the spoken word, or of the key words when keywords are given, "
    "\"#RRGGBB\", yellow by default (off for Chinese or Japanese speech); false for none. keywords: 1 to 30 words or short phrases to colour instead of "
    f"the spoken word. font: a font installed on this Mac, such as {', '.join(timeline.CAPTION_FONTS)}. area: [left, "
    "right], the span of the width the captions are centred in, as fractions at least 0.3 apart, such as beside a "
    "picture-in-picture. caption_file is the agent's own subtitle script: you cannot change it here, its lines "
    "stay at their output times, and the size cannot change while it is set."
)


def draft_speech(n, fixes):
    """Selected sentences in source seconds, including trims and the user's pending spellings."""
    replacements = {(str(Path(f["source"]).expanduser().resolve()), int(f["k"])): f["text"] for f in fixes}
    rows = []
    for track, idx, start, end, _, _ in speech_of(n):
        lines = []
        for sentence in idx.sentences:
            if sentence["e"] < start or sentence["s"] > end:
                continue
            words = [(k, idx.words[k]) for k in range(sentence["w0"], sentence["w1"] + 1)
                     if start <= (idx.words[k]["s"] + idx.words[k]["e"]) / 2 <= end]
            if words:
                lines.append([words[0][1]["on"], words[-1][1]["off"],
                              edit.join([replacements.get((idx.source, k), w["w"]) for k, w in words])])
        rows.append({"track": track, "source": idx.source, "lines": lines})
    return rows


def revised(tl: dict, changes: dict) -> dict:
    """The timeline with an agent's changes. Each change replaces its field, except a caption_style object, which
    changes only the keys it gives: a key set to null goes back to framx's default."""
    out = {**tl, **changes}
    look = changes.get("caption_style")
    if isinstance(look, dict):
        merged = {**(tl.get("caption_style") or {}), **look}
        out["caption_style"] = {k: v for k, v in merged.items() if v is not None} or None
    return out


class Proposal:
    def __init__(self, output, body, text, agent, model):
        self.output = Path(output).resolve()
        self.body = body
        self.request_text = " ".join(str(text or "").split())
        self.summary = ""
        self.accepted = None
        self.accept_attempted = False
        self.discarded = False
        rec = review._current_render(output, body)
        self.source = rec.get("source")
        self.purpose = rec.get("settings", {}).get("purpose")
        tl, _ = _defaults(review._edited_timeline(rec, body, cache(edit.Index)), False)
        self.timeline = tl
        normalized = timeline.normalize(tl)
        has_voices = any(c["kind"] == "clip" and not c["mute"] for c in normalized["video"]) or \
            any(a["role"] == "voice" for a in normalized["audio"])
        music = next((a["under"] for a in normalized["audio"] if a["role"] == "music" and a["under"] is not None), None) if has_voices else None
        orig_unmuted = {c.get("source") for c in rec["timeline"]["video"] if c.get("kind") == "clip" and not c.get("mute")}
        cur_unmuted = {c.get("source") for c in normalized["video"] if c["kind"] == "clip" and not c["mute"]}
        if music is not None and rec["settings"].get("music") is None and not (rec.get("sound") or {}).get("voices") \
                and not any(a["role"] == "voice" for a in normalized["audio"]) and cur_unmuted <= orig_unmuted:
            music = None
        self.manual_source = next((c["source"] for c in normalized["video"] if c["kind"] == "clip"), None)
        self.manual_settings = review_settings(tl, normalized, tl["captions"], music)
        self.manual_duration = normalized["duration"]
        speech = draft_speech(normalized, body.get("fixes") or [])
        purpose = tl.get("purpose")  # without one, no platform's preferences apply, as in a render
        prefs = (f"The user's preferences for this purpose, as the profile tool gives them. Use them to decide how to "
                 f"make the requested change; change nothing else in the draft to match them. Settings you leave out "
                 f"of changes are not filled from these defaults here: give the value you want. The kept defaults as "
                 f"values: {json.dumps(feedback.defaults(purpose), ensure_ascii=False)}\n{feedback.profile_text(purpose)}\n"
                 if purpose else "")
        workspace = tempfile.TemporaryDirectory(dir=self.output.parent, prefix=".framx-proposal-")
        self.movie = Path(workspace.name) / ("candidate" + self.output.suffix)
        self.record = self.movie.with_suffix(".json")
        self.run = runs.new_run(agent, rec.get("source") or output, text, tl.get("purpose"),
                                tl.get("length"), tl.get("size"), str(self.movie),
                                model=model, workspace=workspace)
        prompt = (
            "Revise this unsaved framx timeline. It is the editor's current cut, in playback order. "
            "Preserve every choice outside the requested change. Use the source transcript, frames, or audio "
            "to locate the cut. Source in/out are seconds in the original recording. Do not render, write files, "
            "change preferences or correct the source index. The app will render your answer privately. "
            "Return JSON only, with keys changes (only changed top-level timeline fields; for a changed track, "
            "give its complete array), at (seconds in the revised OUTPUT where the viewer should hear or see "
            "the change), and summary (a short sentence). For a question, reply with empty changes and a summary.\n"
            f"{CAPTION_LOOK}\n"
            f"Timeline: {json.dumps(tl, ensure_ascii=False)}\n"
            f"Speech in the draft [first word onset, last word end, words], in SOURCE seconds: {json.dumps(speech, ensure_ascii=False)}\n"
            "For a spoken ending, place the out point just after the requested words, ahead of the next sound. "
            "Use these indexed timings for speech, and look up other passages when needed.\n"
            f"Unsaved word corrections: {json.dumps(body.get('fixes') or [], ensure_ascii=False)}\n"
            f"{prefs}"
            f"Review note: {body.get('note') or ''}\nRequested change: {text}"
        )

        if len(prompt.encode()) > 64000:
            (self.run.folder / "draft.txt").write_text(prompt)
            prompt = "Read draft.txt in the current directory. Revise that draft and return the requested JSON."
        self.worker = threading.Thread(target=runs._guard, args=(self.run, lambda: runs.turn(self.run, prompt, text, self.finish)),
                                       daemon=True)

    def finish(self, answer):
        message = "The agent did not return an editable timeline. Try the request again."
        try:
            proposal = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip(), flags=re.I))
        except ValueError:
            raise ValueError(message) from None
        if not isinstance(proposal, dict) or not isinstance(proposal.get("changes"), dict):
            raise ValueError(message)
        summary = str(proposal.get("summary") or "Proposed edit.")
        self.summary = summary
        if proposal["changes"]:
            self.run.emit("step", id="proposal-render", state="running", doing="Rendering the proposed edit")
            try:
                at = float(proposal.get("at") or 0)
                result = render_timeline(revised(self.timeline, proposal["changes"]), self.movie,
                                         private_record=self.record, fixes=self.body.get("fixes") or [], use_defaults=False)
            except (TypeError, KeyError, AttributeError, IndexError, OverflowError, ValueError) as err:
                raise ValueError(f"The agent returned an invalid timeline: {err}") from err
            self.run.emit("proposal", at=max(0, min(at, result["duration"]) - 2))
        return summary

    def accept(self):
        if self.accepted is not None:
            return self.accepted
        if self.run.meta["status"] != "done" or not self.record.is_file():
            raise ValueError("The proposed edit is not ready.")
        self.accept_attempted = True
        old = review._current_render(str(self.output), self.body)  # refused if the saved file changed since
        rec = json.loads(self.record.read_text())
        # Both movies share a filesystem. Publish the actual preview bytes, including its exact timestamp.
        rec.update(output=str(self.output), mtime=self.movie.stat().st_mtime_ns)
        # Stage the history and keep the original files available until all replacements succeed.
        saved_record = record_path(self.output)
        staged_record = saved_record.with_name(f".{saved_record.stem}.{self.run.id}.stage")
        srt = self.output.with_suffix(".srt")
        candidate_srt = self.movie.with_suffix(".srt")
        paths = [(self.movie, self.output)]
        if candidate_srt.exists() or old.get("cues"):
            paths.append((candidate_srt if candidate_srt.exists() else None, srt))
        paths.append((staged_record, saved_record))
        words = self.output.with_name(self.output.stem + ".words.json")  # every word as it plays in the accepted edit
        candidate_words = self.movie.with_name(self.movie.stem + ".words.json")
        staged_words = words.with_name(f".{words.name}.{self.run.id}.stage")
        if candidate_words.exists() or words.exists():
            paths.append((staged_words if candidate_words.exists() else None, words))
        backups = []
        try:
            staged_record.write_bytes(saved_record.read_bytes())
            save_record(staged_record, rec)
            if candidate_words.exists():
                feedback._write(staged_words, {**json.loads(candidate_words.read_text()), "output": str(self.output)})
            for source, target in paths:
                backup = target.with_name(f".{target.name}.{self.run.id}.bak")
                existed = target.exists()
                if existed:
                    try:
                        os.link(target, backup)
                    except OSError:
                        shutil.copy2(target, backup)
                backups.append((source, target, backup if existed else None))
                if source:
                    source.replace(target)
                else:
                    target.unlink(missing_ok=True)
        except OSError:
            for source, target, backup in reversed(backups):
                if source and not source.exists() and target.exists():
                    target.replace(source)
                if backup:
                    backup.replace(target)
            raise
        finally:
            staged_record.unlink(missing_ok=True)
            staged_words.unlink(missing_ok=True)
            for _, _, backup in backups:
                if backup:
                    backup.unlink(missing_ok=True)
        # Attribute only the edits already present at handoff to the human reviewer, while recording
        # the user's instruction and accepted proposal delta so later clips learn why the cut changed.
        self.accepted = {"problems": rec["clipped"]}
        try:
            fixes = review.apply_fixes(self.body, cache(edit.Index))
            idx = index_of(rec["source"]) if rec.get("source") and rec.get("source") == self.manual_source else None
            prop_ch = feedback.changes(idx, self.manual_settings, rec["settings"], [])
            self.accepted.update(review.log_review(str(self.output), old, self.manual_settings,
                                                   rec["timeline"]["duration"], self.body, fixes, final_rec=rec,
                                                   instruction=self.request_text, outcome="accepted",
                                                   proposal_summary=self.summary, proposal_ops=prop_ch["ops"],
                                                   after_source=self.manual_source))
        except (OSError, LookupError, ValueError) as err:
            self.accepted["warning"] = f"Saved the cut. Could not record all review details: {err}"
        return self.accepted

    def mark_discard(self) -> bool:
        """Reserve discarding under the app lock; returns True if a rejection should be logged."""
        should_log = (not self.discarded and not self.accept_attempted and self.accepted is None
                      and self.run.meta["status"] == "done" and self.record.is_file())
        self.discarded = True
        return should_log

    def finish_discard(self, should_log: bool) -> dict | None:
        """Close the proposal; returns the logged rejection, if any."""
        row = None
        if should_log:
            try:
                row = feedback.log_proposal_rejection(str(self.output), self.source, self.purpose,
                                                      self.request_text, self.summary)
            except OSError:
                pass
        self.close()
        return row

    def discard(self):
        """Log a finished proposal the user chose not to use ('Keep my draft'), then clean up."""
        self.finish_discard(self.mark_discard())

    def close(self):
        runs.cancel(self.run)
        if self.worker.ident is not None:
            self.worker.join()
        runs.LIVE.pop(self.run.id, None)
        self.run.workspace.cleanup()
