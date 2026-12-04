"""Simulated-user evaluation of framx's learned preferences, after PRELUDE (Gao et al., NeurIPS 2024).

One simulated user, whose hidden preferences depend on a clip's purpose, reviews clips a planner cuts
from local talks and edits each until it fits; framx's own review code measures the edit cost. The
methods differ only in what the planner is told about the user:

  none    nothing
  cipher  CIPHER-1: a preference inferred from each edit, the one stored for the nearest past purpose
  framx    the framx profile: review proposals kept as typed defaults (size, fit, captions, end card, length),
          rules an agent writes from the feedback text, which apply once reviews of two different videos
          support them, retrieved by platform; settings the planner leaves out take the defaults, and a plan
          over twice the learned length is sent back once, as plan_cuts and render would
  framx-v6   the framx profile before reference cuts: defaults of other platforms shown too, every active inferred
            rule, no reference cuts or revision examples (the baseline the reference cuts are compared with)
  framx-critique  the framx profile plus each review's one-off request kept as a revision example
  framx-len  the framx profile with a simulated typed length, from before framx kept the length itself (reads old runs)
  oracle  the hidden preferences themselves

The planner runs through `claude -p` on a Claude subscription and the simulated user through `codex exec`
on a ChatGPT subscription, so the two come from different model families and no API key is used.
Settings edits are rule-based; content edits come from the simulated user and are only sentence ids,
so nothing about the preference leaks into what the methods learn from.

  python eval/simusers.py validate --sources DIR     oracle against none on three tasks, simulator noise
  python eval/simusers.py run --sources DIR          every method over all tasks, methods in parallel
  python eval/simusers.py report eval/runs/RUN       tables, preference recovery and a cost chart
"""
import argparse
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

from framx import edit, feedback

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / "preferences.json").read_text())
METHODS = ("none", "cipher", "framx-v6", "framx", "framx-critique", "framx-len", "oracle")
PLANNER = "claude-sonnet-5-5"
USER = "gpt-6.2-sol"
CODEX = os.environ.get("FRAMX_EVAL_CODEX") or shutil.which("codex") or \
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
# Subscription logins only: no API keys and none of the caller's session variables reach the CLIs.
ENV = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "LOGNAME") if k in os.environ} | {"LANG": "en_US.UTF-8",
                                                                                              "TERM": "dumb"}


# --- the two subscription models ---

def claude(system: str, prompt: str, cwd: Path) -> tuple[dict, dict]:
    """One answer from the planner model as parsed JSON, and the call's usage."""
    args = ["claude", "-p", prompt, "--model", PLANNER, "--system-prompt", system, "--tools", "",
            "--setting-sources", "project", "--disable-slash-commands", "--no-session-persistence",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers": {}}', "--output-format", "json"]
    for attempt in range(3):
        t0 = time.time()
        r = subprocess.run(args, cwd=cwd, env=ENV, capture_output=True, text=True, timeout=900)
        try:
            d = json.loads(r.stdout)
            u = d.get("usage") or {}
            usage = {"tool": "claude", "s": round(time.time() - t0, 1), "notional_usd": d.get("total_cost_usd"),
                     "tokens_in": sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                                               "cache_read_input_tokens")),
                     "tokens_out": u.get("output_tokens")}
            return first_json(d["result"]), usage
        except (ValueError, KeyError, TypeError):
            print(f"claude call failed ({r.returncode}): {(r.stderr or r.stdout)[-300:]}", file=sys.stderr)
            time.sleep(20 * (attempt + 1))
    raise RuntimeError("the planner model did not answer with JSON three times")


def codex(prompt: str, schema: dict, cwd: Path) -> tuple[dict, dict]:
    """One answer from the simulated user's model, held to a JSON schema, and the call's usage."""
    tag = f"{os.getpid()}-{time.time_ns()}"
    spec, out = cwd / f"schema-{tag}.json", cwd / f"answer-{tag}.json"
    spec.write_text(json.dumps(schema))
    args = [CODEX, "exec", "--skip-git-repo-check", "--ephemeral", "-s", "read-only", "--ignore-user-config",
            "-m", USER, "-c", "model_reasoning_effort=medium", "--output-schema", str(spec), "-o", str(out), prompt]
    try:
        for attempt in range(3):
            t0 = time.time()
            try:
                r = subprocess.run(args, cwd=cwd, env=ENV, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=600)
            except subprocess.TimeoutExpired:  # a stalled call is tried again, like a failed one
                print("codex call timed out", file=sys.stderr)
                continue
            try:
                answer = json.loads(out.read_text())
                m = re.search(r"tokens used\s*\n\s*([\d,]+)", r.stderr)
                return answer, {"tool": "codex", "s": round(time.time() - t0, 1),
                                "tokens": int(m[1].replace(",", "")) if m else None}
            except (OSError, ValueError):
                print(f"codex call failed ({r.returncode}): {r.stderr[-300:]}", file=sys.stderr)
                time.sleep(20 * (attempt + 1))
        raise RuntimeError("the simulated user did not answer three times")
    finally:
        spec.unlink(missing_ok=True)
        out.unlink(missing_ok=True)


def first_json(text: str) -> dict:
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in the answer")
    return json.JSONDecoder().raw_decode(text[start:])[0]


# --- tasks and clips ---

def tasks(seed: int = 7) -> list[dict]:
    """Every talk for every purpose, the purpose worded three ways, in a seeded shuffle."""
    out = []
    for ti, (talk, t) in enumerate(SPEC["talks"].items()):
        for ci, (ctx, c) in enumerate(SPEC["contexts"].items()):
            purpose = c["purposes"][(ti + ci) % len(c["purposes"])]
            out.append({"id": f"{talk}/{ctx}", "talk": talk, "context": ctx, "purpose": purpose,
                        "brief": f"Cut a clip from {t['title']} for a {purpose}, about {t['topic']}."})
    random.Random(seed).shuffle(out)
    return out


INDEXES = {}


def index(sources: Path, talk: str) -> edit.Index:
    if talk not in INDEXES:
        INDEXES[talk] = edit.Index(sources / SPEC["talks"][talk]["file"])
    return INDEXES[talk]


def source_size(idx: edit.Index) -> str:
    return f"{idx.meta['width']}x{idx.meta['height']}"


def clean(ids, n: int) -> list[int]:
    out = []
    for i in ids or []:
        try:
            i = int(i)
        except (TypeError, ValueError):
            continue
        if 0 <= i < n and i not in out:
            out.append(i)
    return out


def cuts_of(idx: edit.Index, ids: list[int]) -> list[list[float]]:
    """Sentences played in this order as cuts: runs of consecutive sentences become one cut, with the
    edges framx places for them."""
    runs = []
    for i in ids:
        if runs and i == runs[-1][1] + 1:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    S = idx.sentences
    return [edit.span(idx.words, S[a]["w0"], S[b]["w1"]) for a, b in runs]


def seconds(idx: edit.Index, ids: list[int]) -> float:
    return sum(e - s for s, e in cuts_of(idx, ids))


def settings(plan: dict, idx: edit.Index, defaults: dict) -> dict:
    """The planner's settings as render would resolve them: what it leaves out comes from the defaults."""
    src = source_size(idx)
    size = plan.get("size") or defaults.get("size") or "source"
    size = size if re.fullmatch(r"\d{2,5}x\d{2,5}", str(size)) else src
    captions = plan.get("captions")
    captions = defaults.get("captions", True) if captions is None else bool(captions)
    fit = plan.get("fit") if plan.get("fit") in ("crop", "pad") else defaults.get("fit") or "crop"
    return {"size": size, "fit": None if size == src else fit,
            "captions": captions, "end_card": [str(x).strip() for x in plan.get("end_card") or [] if str(x).strip()][:4],
            "focus": None, "length": None}


def user_settings(before: dict, ctx: dict, talk: dict, src: str) -> dict:
    """The simulated user's settings edits, by rule: its size, fit and captions; its end card policy,
    where any card the planner wrote counts as naming the talk."""
    st, after = ctx["style"], dict(before)
    after.update(size=st["size"], fit=None if st["size"] == src else st["fit"], captions=st["captions"])
    if st["end_card"] == "none":
        after["end_card"] = []
    elif not before["end_card"]:
        after["end_card"] = list(talk["card"])
    return after


# --- the planner, the simulated user and the learners ---

PLAN_SYSTEM = """You plan short clips cut from recorded talks for an editing tool. You receive a brief, the clip's purpose, the size of the source picture, notes about this user's preferences (or none), and the talk's transcript as numbered sentences with start time and duration. Choose whole sentences to play, in output order, and the picture settings. Reply with one JSON object only:
{"sentences": [sentence ids in play order], "size": "WIDTHxHEIGHT" or null, "fit": "crop" or "pad" or null, "captions": true or false or null, "end_card": ["line", ...]}
size is the output picture size; fit says how to fill a new shape, by cropping the picture or by adding bars; captions burns in captions; end_card holds the lines of a closing title card, empty for none. Use null for a setting you have no reason to choose: the tool then uses its default, which is the user's saved preference when there is one, else the source size, crop and captions on."""

INFER_SYSTEM = 'You infer a user\'s lasting editing preferences from the changes they made to a clip. Reply with one JSON object only: {"preference": "..."}'

RULES_SYSTEM = ('You are the editing assistant in framx. After the user reviews a clip, you turn what their changes '
                'show into short lasting rules for future clips, following the feedback text. Reply with one JSON object '
                'only: {"rules": [{"text": "...", "replaces": ["rule ids it merges or restates", ...]}]}')

USER_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["satisfied", "sentences"],
               "properties": {"satisfied": {"type": "boolean"}, "sentences": {"type": "array", "items": {"type": "integer"}}}}

CRITIQUE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["satisfied", "sentences", "critique"],
                   "properties": {"satisfied": {"type": "boolean"}, "sentences": {"type": "array", "items": {"type": "integer"}},
                                  "critique": {"type": "string"}}}


def transcript(idx: edit.Index, times=True) -> str:
    return "\n".join(f"[{s['i']}] " + (f"{s['s']:.1f}s " if times else "") + f"({s['e'] - s['s']:.1f} s) {s['text']}"
                     for s in idx.sentences)


def oracle_text(ctx: dict) -> str:
    st = ctx["style"]
    card = ("no end card" if st["end_card"] == "none"
            else "end on a title card with the speaker's name and the talk's title")
    return (f"{ctx['content']} Make it about {ctx['length']} seconds long. Picture: {st['size']}, "
            f"{'cropped' if st['fit'] == 'crop' else 'with bars'} to fill that shape, captions "
            f"{'on' if st['captions'] else 'off'}, {card}.")


def plan_clip(idx: edit.Index, task: dict, memory: str, cwd: Path) -> tuple[dict, dict]:
    prompt = (f"Brief: {task['brief']}\nPurpose: {task['purpose']}\nSource picture: {source_size(idx)}\n"
              f"Notes about this user's preferences:\n{memory or 'none'}\n\n"
              f"Transcript ({len(idx.sentences)} sentences; [id] start (duration) text):\n{transcript(idx)}")
    return claude(PLAN_SYSTEM, prompt, cwd)


def _user_edit_once(idx: edit.Index, task: dict, ctx: dict, ids: list[int], cwd: Path,
                    with_critique: bool = False) -> tuple[list[int], bool, str, dict]:
    lo, hi = round(ctx["length"] * 0.85), round(ctx["length"] * 1.15)
    shown = "\n".join(f"[{i}] ({idx.sentences[i]['e'] - idx.sentences[i]['s']:.1f} s) {idx.sentences[i]['text']}"
                      for i in ids) or "(nothing)"
    extra = ("\nAlso include critique: if you changed the clip, write one short editing request (at most 15 words) "
             "describing what you changed in THIS clip, as you would type in an assistant box, without stating a "
             "general rule. Leave critique empty if satisfied." if with_critique else "")
    prompt = (f"You are reviewing a clip that an editing assistant cut for you from a recorded talk. This is what you "
              f"want from clips for this purpose, which the assistant was not told:\n{ctx['content']}\n"
              f"Length: about {ctx['length']} seconds; anything from {lo} to {hi} seconds is fine.\n\n"
              f"The brief you gave: {task['brief']}\nPurpose: {task['purpose']}\n\n"
              f"The talk's transcript as numbered sentences ([id] (duration) text):\n{transcript(idx, False)}\n\n"
              f"The assistant's clip plays these sentences in this order ({seconds(idx, ids):.0f} s in all):\n{shown}\n\n"
              "Decide whether the clip already gives you what you want in content and length. If it does, return its "
              "sentence ids unchanged with satisfied true. If it does not, change it as little as you can until it "
              "does: remove, add or reorder whole sentences, and keep every sentence that already fits. Return the "
              f"sentence ids of your version in play order.{extra}")
    answer, usage = codex(prompt, CRITIQUE_SCHEMA if with_critique else USER_SCHEMA, cwd)
    critique = " ".join(str(answer.get("critique") or "").split()) if with_critique else ""
    return clean(answer.get("sentences"), len(idx.sentences)), bool(answer.get("satisfied")), critique, usage


def consensus_sentences(ballots: list[list[int]]) -> list[int]:
    """Keep sentences selected by a majority of votes, ordered by their median position across ballots."""
    if len(ballots) == 1:
        return ballots[0]
    need = len(ballots) // 2 + 1
    counts = Counter(i for b in ballots for i in b)
    kept = [i for i, c in counts.items() if c >= need]
    if not kept:
        return ballots[0]
    pos = lambda i: sorted(b.index(i) for b in ballots if i in b)
    return sorted(kept, key=lambda i: (pos(i)[len(pos(i)) // 2], i))


def user_edit(idx: edit.Index, task: dict, ctx: dict, ids: list[int], cwd: Path,
              with_critique: bool = False, votes: int = 1) -> tuple[list[int], bool, str, list[dict]]:
    if votes <= 1:
        sids, sat, crit, u = _user_edit_once(idx, task, ctx, ids, cwd, with_critique)
        return sids, sat, crit, [u]
    with ThreadPoolExecutor(votes) as ex:
        got = list(ex.map(lambda _: _user_edit_once(idx, task, ctx, ids, cwd, with_critique), range(votes)))
    usages = [g[3] for g in got]
    if sum(1 for g in got if g[1]) > votes / 2:
        return list(ids), True, "", usages
    sids = consensus_sentences([g[0] for g in got])
    crit = next((g[2] for g in got if g[2]), "")
    return sids, False, crit, usages


ANSWER_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer", "pick", "seconds"],
                 "properties": {"answer": {"type": "string"}, "pick": {"type": "string"}, "seconds": {"type": "number"}}}


def user_answer(task: dict, ctx: dict, q: dict, cwd: Path) -> tuple[dict, dict]:
    """The app's question after a review, answered as the user would: briefly, in their own words."""
    asks = []
    if q["content"]:
        guesses = "\n".join(f"[{g['id']}] {g['text']}" for g in q["guesses"]) or "(none yet)"
        asks.append(f"The app asks: \"{q['label']}\"\nIt offers its reading of your earlier changes, which you may pick "
                    f"if one says what you want:\n{guesses}\nAnswer as a busy person typing into the app would: one sentence "
                    "of at most 20 words in your own words, not a copy of the text above. If you pick a reading, put its id "
                    "in pick and its text, reworded if you like, in answer; otherwise leave pick empty.")
    if q["length"]:
        asks.append("The app also has an empty length field: \"About how long should these clips be? About __ seconds\""
                    + (f", noting that the clips you kept run about {round(q['kept'])} s" if q["kept"] else "")
                    + ". Put the length you want in seconds, or 0 to leave it empty.")
    prompt = (f"You just reviewed and corrected a clip an editing app cut for you for a {task['purpose']}. This is what "
              f"you want from clips for this purpose:\n{ctx['content']}\nLength: about {ctx['length']} seconds.\n\n"
              + "\n\n".join(asks) + ("" if q["content"] else "\nLeave answer and pick empty."))
    return codex(prompt, ANSWER_SCHEMA, cwd)


def nearest(store: list[dict], purpose: str) -> str | None:
    """CIPHER-1 retrieval: the preference stored for the past purpose closest by TF-IDF cosine, if any shares a word."""
    if not store:
        return None
    docs = [set(edit.tokens(x["purpose"])) for x in store]
    q = set(edit.tokens(purpose))
    df = Counter(t for d in [*docs, q] for t in d)
    weigh = lambda d: {t: math.log(1 + (len(docs) + 1) / df[t]) for t in d}
    wq = weigh(q)
    cos = lambda wd: (sum(wq[t] * wd[t] for t in wq if t in wd)
                      / (math.sqrt(sum(v * v for v in wq.values())) * math.sqrt(sum(v * v for v in wd.values())) or 1))
    score, k = max((cos(weigh(d)), k) for k, d in enumerate(docs))
    return store[k]["pref"] if score > 0 else None


def clip_text(idx: edit.Index, ids: list[int], st: dict) -> str:
    lines = "\n".join(f"- {idx.sentences[i]['text']}" for i in ids) or "(nothing)"
    return (f"{lines}\nsettings: size {st['size']}, fit {st['fit'] or 'none'}, captions {'on' if st['captions'] else 'off'}, "
            f"end card {' / '.join(st['end_card']) or 'none'}")


def memory_for(method: str, task: dict, ctx: dict, store: list[dict]) -> str:
    if method == "oracle":
        return oracle_text(ctx)
    if method == "cipher":
        return nearest(store, task["purpose"]) or ""
    if method == "framx-v6":
        return feedback.profile_text(task["purpose"], include_examples=False, legacy_rules=True)
    if method in ("framx", "framx-critique"):
        return feedback.profile_text(task["purpose"], include_examples=True, rationale_only=True, legacy_rules=False)
    if method == "framx-len":
        text, kept = feedback.profile_text(task["purpose"], include_examples=False, legacy_rules=True), kept_length(store, task["purpose"])
        return text + (f"\nlength: the user kept about {kept[0]:.0f} s for {kept[1]}" if kept else "")
    return ""


def kept_length(store: list[dict], purpose: str) -> tuple[float, str] | None:
    """The typed length default under test: the median length the user kept for the most related purpose."""
    scored = [(feedback.related(purpose, x["purpose"]), x) for x in store]
    best = max((r for r, _ in scored), default=0)
    if best <= 0:
        return None
    hits = sorted(x["seconds"] for r, x in scored if r == best)
    return median(hits), next(x["purpose"] for r, x in scored if r == best)


def one_round(n: int, task: dict, method: str, sources: Path, out: Path, store: list[dict],
              votes: int = 1) -> dict:
    idx, ctx, talk = index(sources, task["talk"]), SPEC["contexts"][task["context"]], SPEC["talks"][task["talk"]]
    cwd = out / "cwd"
    memory = memory_for(method, task, ctx, store)
    plan, u_plan = plan_clip(idx, task, memory, cwd)
    ids = clean(plan.get("sentences"), len(idx.sentences))
    framx_like = method.startswith("framx")
    grounded = method in ("framx", "framx-critique")
    with_critique = method == "framx-critique"
    usage = [u_plan]
    if method in ("framx-v6", "framx", "framx-critique") and (why := feedback.too_long(task["purpose"], seconds(idx, ids))):
        plan, u_again = plan_clip(idx, task, memory + f"\nplan_cuts reported on your first plan: {why}", cwd)
        ids, usage = clean(plan.get("sentences"), len(idx.sentences)), [u_plan, u_again]
    before = {"cuts": cuts_of(idx, ids), **settings(plan, idx, feedback.defaults(task["purpose"]) if framx_like else {})}
    user_ids, satisfied, critique, u_user = user_edit(idx, task, ctx, ids, cwd, with_critique=with_critique, votes=votes)
    after = {**user_settings(before, ctx, talk, source_size(idx)), "cuts": cuts_of(idx, user_ids)}
    ch = feedback.changes(idx, before, after, [])
    rec = {"round": n, "method": method, **task, "memory": memory, "plan": plan, "ids": ids, "before": before,
           "seconds": round(seconds(idx, ids), 1), "user_ids": user_ids, "satisfied": satisfied, "after": after,
           "user_seconds": round(seconds(idx, user_ids), 1), "critique": critique,
           "changes": [feedback.say(o) for o in ch["ops"]], "cost": ch["cost"], "usage": [*usage, *u_user]}
    if method == "cipher":  # CIPHER keeps an inferred preference per context; an accepted clip keeps what it used
        pref = memory or None
        if ch["ops"]:
            prompt = (f"Task: {task['brief']}\nPurpose: {task['purpose']}\n\nThe assistant's clip "
                      f"({rec['seconds']:.0f} s):\n{clip_text(idx, ids, before)}\n\nThe user's version "
                      f"({rec['user_seconds']:.0f} s):\n{clip_text(idx, user_ids, after)}\n\nChanges:\n"
                      + "\n".join(f"- {c}" for c in rec["changes"])
                      + "\n\nIn one to three short sentences, state the preference behind these changes that would help "
                        "on other clips for a similar purpose. Describe what the user wants, not this particular talk.")
            answer, usage = claude(INFER_SYSTEM, prompt, cwd)
            pref = str(answer.get("preference") or "").strip() or pref
            rec["usage"].append(usage)
        if pref:
            store.append({"purpose": task["purpose"], "brief": task["brief"], "pref": pref})
            (out / "cipher.json").write_text(json.dumps(store, indent=1))
        rec["learned"] = pref
    elif framx_like:  # the product's loop: review log, proposals the user ticks, rules the agent writes
        key = str((out / f"clip-{n:02d}.mp4").resolve())
        new = method in ("framx-v6", "framx", "framx-critique")
        # Evaluate the one-time per-platform ask() dialog consistently across framx-v6, framx, and framx-critique
        # so the critique ablation isolates rationale-bearing revision examples without dropping stated length/brief.
        q = feedback.ask(task["purpose"], ch["ops"]) if new else None
        props = feedback.proposals(idx, ch["ops"], task["purpose"], [], "", kept=rec["user_seconds"] if new else None,
                                   after=after if grounded else None, seconds=ch["seconds"], output=key,
                                   source=idx.source, instruction=critique if with_critique else "")
        if q and not any(p.get("kind") == "ask" for p in props):
            props = [*props, q]
        entry = feedback.log({"output": key, "source": idx.source, "purpose": task["purpose"], "before": before,
                              "after": after, "ops": ch["ops"], "cost": ch["cost"], "seconds": ch["seconds"],
                              "note": "", "instruction": critique if with_critique else "", "proposals": props})
        keep_props = [p for p in props if p["kind"] != "ask"
                      and (grounded or p["kind"] != "examples")
                      and not (p.get("example_kind") == "revision" and not p.get("instruction"))]
        kept = feedback.keep([{**p, "edit": entry["id"]} for p in keep_props])
        rules = []
        if ch["ops"]:
            # the simulated user cannot be asked, so every rule goes in unconfirmed, as the feedback text says
            prompt = (f"{feedback.feedback_text(key)}\n\nThe user's profile now:\n"
                      f"{feedback.profile_text(task['purpose'], include_examples=grounded, rationale_only=True, legacy_rules=not grounded)}"
                      f"\n\nWrite what these changes show for {task['purpose']} clips as at most three short rules, one "
                      "sentence each, about what to keep or cut, tone or pacing. Leave out anything specific to this "
                      "talk. List in replaces the ids of rules a new rule restates or merges. Return an empty list if the "
                      "changes show nothing lasting.")
            answer, usage = claude(RULES_SYSTEM, prompt, cwd)
            rec["usage"].append(usage)
            for rule in answer.get("rules") or []:
                text = rule.get("text") if isinstance(rule, dict) else rule
                replaces = [str(x) for x in (rule.get("replaces") or [])] if isinstance(rule, dict) else []
                try:
                    item = feedback.remember(str(text), task["purpose"], entry["id"], replaces)
                    rules.append({"id": item["id"], "text": item["text"], "replaces": replaces})
                except (ValueError, LookupError):
                    pass
        if q:  # the app asks what clips for this platform should keep until the user has said it
            answer, usage = user_answer(task, ctx, q, cwd)
            rec["usage"].append(usage)
            text, pick = " ".join(str(answer.get("answer") or "").split()), str(answer.get("pick") or "").strip()
            ids = {r["id"] for r in feedback.profile()["rules"]}
            raw_secs = answer.get("seconds")
            secs = float(raw_secs) if raw_secs and 1 <= float(raw_secs) <= 3600 else None
            feedback.answer(task["purpose"], entry["id"], text if q["content"] else "", [pick] if pick in ids else [],
                            secs if q["length"] else None)
            rec["asked"] = {"content": q["content"], "length": q["length"], "kept": q["kept"], "guesses": q["guesses"],
                            "answer": text, "pick": pick, "seconds": secs}
        rec["learned"] = {"kept": [feedback.describe(k) for k in kept], "rules": rules}
        if method == "framx-len":
            store.append({"purpose": task["purpose"], "seconds": rec["user_seconds"]})
            (out / "lengths.json").write_text(json.dumps(store, indent=1))
    return rec


def chain(method: str, out: Path, sources: Path, task_ids: list[str] | None, seed: int, votes: int = 1):
    """One method over the tasks in order; each round is saved as it finishes."""
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "cwd").mkdir(exist_ok=True)
    saved = out / ("lengths.json" if method == "framx-len" else "cipher.json")
    store = json.loads(saved.read_text()) if saved.exists() else []
    todo = [t for t in tasks(seed) if not task_ids or t["id"] in task_ids]
    default_user_data = (Path.home() / "Library" / "Application Support" / "framx").resolve()
    prev_data = feedback.DATA
    if not os.environ.get("FRAMX_DATA") and feedback.data_dir().resolve() == default_user_data:
        feedback.DATA = out / "data"
    data_dir = feedback.data_dir()
    if data_dir.is_symlink():
        raise RuntimeError(f"refusing to run simusers chain against symlinked data_dir: {data_dir}")
    if data_dir.resolve() == default_user_data:
        raise RuntimeError("refusing to run simusers chain against the default user FRAMX_DATA directory")
    backup = out / ".round-backup"
    failed_dir = out / ".round-failed"
    if backup.exists() and not data_dir.exists():
        shutil.move(str(backup), str(data_dir))
    try:
        for n, task in enumerate(todo, 1):
            path = out / f"{n:02d}.json"
            if path.exists():
                continue  # a finished round from an interrupted run
            if backup.exists():
                shutil.rmtree(backup)
            if failed_dir.exists():
                shutil.rmtree(failed_dir)
            had_data = data_dir.exists()
            if had_data:
                shutil.copytree(data_dir, backup)
            saved_store = list(store)
            saved_text = saved.read_text() if saved.exists() else None
            try:
                rec = one_round(n, task, method, sources, out, store, votes=votes)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(rec, indent=1))
                tmp.replace(path)
            except BaseException:
                store[:] = saved_store
                if saved_text is not None:
                    saved.write_text(saved_text)
                elif saved.exists():
                    saved.unlink()
                if had_data and backup.exists():
                    if data_dir.exists():
                        shutil.move(str(data_dir), str(failed_dir))
                    shutil.move(str(backup), str(data_dir))
                    if failed_dir.exists():
                        shutil.rmtree(failed_dir)
                elif not had_data and data_dir.exists():
                    shutil.rmtree(data_dir)
                raise
            else:
                if backup.exists():
                    shutil.rmtree(backup)
            print(f"{method} {n:02d} {task['id']:<16} cost {rec['cost']['total']:>4} "
                  f"(words {rec['cost']['words']}, settings {rec['cost']['settings']})", flush=True)
    finally:
        feedback.DATA = prev_data


def spawn(methods, run: Path, sources: Path, task_ids: list[str] | None, seed: int, votes: int = 1):
    """Each method in its own process with its own FRAMX_DATA, so profiles never mix."""
    procs = []
    for m in methods:
        env = dict(os.environ, FRAMX_DATA=str(run / m / "data"))
        args = [sys.executable, __file__, "chain", m, str(run / m), "--sources", str(sources),
                "--seed", str(seed), "--review-votes", str(votes)]
        if task_ids:
            args += ["--tasks", *task_ids]
        log = open(run / f"{m}.log", "a")
        procs.append((m, log, subprocess.Popen(args, env=env, stdout=log, stderr=subprocess.STDOUT)))
    for m, log, p in procs:
        print(f"{m}: exit {p.wait()}", flush=True)
        log.close()


def noise(run: Path, sources: Path, repeats: int):
    """The simulated user's spread: the same clip reviewed several times."""
    first = json.loads((run / "none" / "01.json").read_text())
    idx, ctx = index(sources, first["talk"]), SPEC["contexts"][first["context"]]
    cwd = run / "none" / "cwd"
    with ThreadPoolExecutor(repeats) as ex:
        got = list(ex.map(lambda _: _user_edit_once(idx, first, ctx, first["ids"], cwd), range(repeats)))
    words = [feedback.distance(feedback.spoken(idx, cuts_of(idx, first["ids"])), feedback.spoken(idx, cuts_of(idx, g[0])))
             for g in got]
    pairs = [feedback.distance(feedback.spoken(idx, cuts_of(idx, a[0])), feedback.spoken(idx, cuts_of(idx, b[0])))
             for k, a in enumerate(got) for b in got[k + 1:]]
    result = {"task": first["id"], "original_words_cost": first["cost"]["words"], "repeat_words_costs": words,
              "pairwise_words_between_repeats": pairs, "satisfied": [g[1] for g in got],
              "usage": [g[3] for g in got]}
    (run / "noise.json").write_text(json.dumps(result, indent=1))
    print(json.dumps({k: v for k, v in result.items() if k != "usage"}))


def rescore(run: Path, sources: Path):
    """Recompute every round's cost from its saved sentence ids and settings, after a change to the cost."""
    for path in sorted(run.glob("*/[0-9][0-9].json")):
        r = json.loads(path.read_text())
        idx = index(sources, r["talk"])
        r["before"]["cuts"], r["after"]["cuts"] = cuts_of(idx, r["ids"]), cuts_of(idx, r["user_ids"])
        ch = feedback.changes(idx, r["before"], r["after"], [])
        r["changes"], r["cost"] = [feedback.say(o) for o in ch["ops"]], ch["cost"]
        path.write_text(json.dumps(r, indent=1))


# --- report ---

def rounds(run: Path, method: str) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted((run / method).glob("[0-9][0-9].json"))]


def judge_recovery(run: Path, method: str) -> list[dict]:
    """Which hidden content preference the method's memory points to, for every purpose wording."""
    names = list(SPEC["contexts"])
    options = "\n".join(f"{chr(65 + k)}. {SPEC['contexts'][c]['content']}" for k, c in enumerate(names))
    schema = {"type": "object", "additionalProperties": False, "required": ["choice"],
              "properties": {"choice": {"type": "string", "enum": ["A", "B", "C", "none"]}}}
    store = json.loads((run / "cipher" / "cipher.json").read_text()) if method == "cipher" else []
    out = []
    for ctx in names:
        for purpose in SPEC["contexts"][ctx]["purposes"]:
            memory = (nearest(store, purpose) if method == "cipher"
                      else feedback.profile_text(purpose, include_examples=method != "framx-v6",
                                                 rationale_only=True, legacy_rules=method == "framx-v6"))
            got = "none"
            if memory:
                prompt = (f"Notes an editing assistant keeps about a user, to apply to a clip for: {purpose}\n\n{memory}\n\n"
                          f"Which of these preferences about what to keep in a clip do the notes say applies to a "
                          f"{purpose}? Judge only what the notes say for that purpose.\n{options}\n"
                          "Answer none if the notes say nothing about it or point to none of them.")
                answer, _ = codex(prompt, schema, run / method / "cwd")
                got = answer["choice"]
            out.append({"purpose": purpose, "context": ctx, "choice": got,
                        "right": got != "none" and names[ord(got) - 65] == ctx})
    return out


def chart(series: dict[str, list[int]], path: Path):
    """Cumulative edit cost per round, one line per method, as a plain SVG."""
    w, h, pad, right = 680, 360, 52, 130
    top = max(max(v) for v in series.values()) or 1
    n = max(len(v) for v in series.values())
    x = lambda i: pad + (w - pad - right) * i / max(1, n - 1)
    y = lambda v: h - pad - (h - 2 * pad) * v / top
    colors = {"none": "#8a8f98", "cipher": "#3b82c4", "framx-v6": "#c47f17", "framx": "#7556f5",
              "framx-critique": "#9a3b8e", "framx-len": "#b4462d", "oracle": "#2f8a4c"}
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" font-family="sans-serif" font-size="12">',
             f'<rect width="{w}" height="{h}" fill="#fff"/>',
             f'<line x1="{pad}" y1="{h - pad}" x2="{w - right}" y2="{h - pad}" stroke="#999"/>',
             f'<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{h - pad}" stroke="#999"/>',
             f'<text x="{(pad + w - right) / 2}" y="{h - 14}" text-anchor="middle">round</text>',
             f'<text x="14" y="{h / 2}" transform="rotate(-90 14 {h / 2})" text-anchor="middle">cumulative edit cost</text>']
    for k in range(5):
        v = top * k / 4
        parts.append(f'<text x="{pad - 6}" y="{y(v) + 4:.0f}" text-anchor="end">{v:.0f}</text>')
    for i in range(n):
        parts.append(f'<text x="{x(i):.0f}" y="{h - pad + 16}" text-anchor="middle">{i + 1}</text>')
    labels, last = [], None  # end labels, pushed apart so none overlap
    for m, v in sorted(series.items(), key=lambda kv: -kv[1][-1]):
        ly = y(v[-1]) + 4 if last is None else max(y(v[-1]) + 4, last + 15)
        labels.append((m, v, ly))
        last = ly
    for m, v, ly in labels:
        pts = " ".join(f"{x(i):.1f},{y(c):.1f}" for i, c in enumerate(v))
        color = colors.get(m, "#000")
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.5"/>')
        parts.append(f'<text x="{w - right + 8}" y="{ly:.0f}" fill="{color}">{m} {v[-1]}</text>')
    path.write_text("\n".join(parts + ["</svg>"]))


def _sign_p(wins: int, losses: int) -> float:
    """Exact two-sided binomial sign-test p-value."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    return min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n))


def _trimmed_mean(values: list[float]) -> float:
    """Mean after dropping the single largest-magnitude element (when >= 3 values)."""
    if not values:
        return 0.0
    if len(values) < 3:
        return sum(values) / len(values)
    drop = max(range(len(values)), key=lambda i: abs(values[i]))
    kept = values[:drop] + values[drop + 1:]
    return sum(kept) / len(kept)


def _paired_table(data: dict[str, list[dict]], ref_method: str, key_fn=lambda r: r["id"],
                  scope: str = "all rounds") -> list[str]:
    if ref_method not in data:
        return []
    base = {key_fn(r): r["cost"]["total"] for r in data[ref_method]}
    lines = ["", f"| method vs {ref_method} ({scope}) | lower | equal | higher | sign-test p | mean diff | trimmed diff | median diff | median cost |",
             "|---|---|---|---|---|---|---|---|---|"]
    for m, rs in data.items():
        if m == ref_method:
            continue
        diffs = [r["cost"]["total"] - base[key_fn(r)] for r in rs if key_fn(r) in base]
        if not diffs:
            continue
        costs = [r["cost"]["total"] for r in rs if key_fn(r) in base]
        lo, eq, hi = sum(d < 0 for d in diffs), sum(d == 0 for d in diffs), sum(d > 0 for d in diffs)
        mean_d, trim_d = sum(diffs) / len(diffs), _trimmed_mean(diffs)
        lines.append(f"| {m} | {lo} | {eq} | {hi} | {_sign_p(lo, hi):.3f} | {mean_d:+.1f} | {trim_d:+.1f} | "
                     f"{median(diffs):+g} | {median(costs):g} |")
    return lines


def report(run: Path, judge: bool):
    methods = [m for m in METHODS if (run / m).is_dir() and rounds(run, m)]
    data = {m: rounds(run, m) for m in methods}
    if not data:
        return
    cum = {}
    for m, rs in data.items():
        total, line = 0, []
        for r in rs:
            total += r["cost"]["total"]
            line.append(total)
        cum[m] = line
    chart(cum, run / "cumulative.svg")
    lines = ["| method | rounds | total cost | words | settings | accepted | mean cost, first per purpose | mean cost, later |",
             "|---|---|---|---|---|---|---|---|"]
    for m, rs in data.items():
        seen, first, later = set(), [], []
        for r in rs:
            (later if r["context"] in seen else first).append(r["cost"]["total"])
            seen.add(r["context"])
        mean = lambda v: f"{sum(v) / len(v):.1f}" if v else "-"
        lines.append(f"| {m} | {len(rs)} | {sum(r['cost']['total'] for r in rs)} | {sum(r['cost']['words'] for r in rs)} | "
                     f"{sum(r['cost']['settings'] for r in rs)} | {sum(r['satisfied'] for r in rs)} | {mean(first)} | {mean(later)} |")
    lines += _paired_table(data, "none")
    lines += _paired_table(data, "framx-v6")
    lines += ["", "| method | " + " | ".join(SPEC["contexts"]) + " |", "|---|" + "---|" * len(SPEC["contexts"])]
    for m, rs in data.items():
        cells = []
        for c in SPEC["contexts"]:
            costs = [r["cost"]["total"] for r in rs if r["context"] == c]
            cells.append(" ".join(str(v) for v in costs))
        lines.append(f"| {m} | " + " | ".join(cells) + " |")
    lines += ["", "Cumulative cost by round:"] + [f"- {m}: {' '.join(map(str, v))}" for m, v in cum.items()]
    usage = Counter()
    for rs in data.values():
        for r in rs:
            for u in r["usage"]:
                usage[f"{u['tool']} calls"] += 1
                usage[f"{u['tool']} seconds"] += u.get("s") or 0
                usage["claude tokens"] += (u.get("tokens_in") or 0) + (u.get("tokens_out") or 0)
                usage["codex tokens"] += u.get("tokens") or 0
                usage["claude notional usd"] += u.get("notional_usd") or 0
    lines += ["", "Usage: " + ", ".join(f"{k} {v:.0f}" if "usd" not in k else f"{k} {v:.2f}" for k, v in sorted(usage.items()))]
    lines += ["", "| method | settings cost after a purpose's first round | clip length off the hidden target, all rounds | "
              "later rounds | runaways (>2x target) |", "|---|---|---|---|---|"]
    for m, rs in data.items():
        seen, later_settings, off, off_later, runaways = set(), 0, [], [], 0
        for r in rs:
            target = SPEC["contexts"][r["context"]]["length"]
            off.append(abs(r["seconds"] - target) / target)
            if r["seconds"] > 2 * target:
                runaways += 1
            if r["context"] in seen:
                later_settings += r["cost"]["settings"]
                off_later.append(off[-1])
            seen.add(r["context"])
        off_all = f"{100 * sum(off) / len(off):.0f}%" if off else "-"
        off_lat = f"{100 * sum(off_later) / len(off_later):.0f}%" if off_later else "-"
        lines.append(f"| {m} | {later_settings} | {off_all} | {off_lat} | {runaways} |")
    prev_data = feedback.DATA
    try:
        for m in (m for m in ("framx-v6", "framx", "framx-critique", "framx-len") if m in data):
            feedback.DATA = run / m / "data"
            prof = feedback.profile()
            sources = feedback.edit_sources()
            on = [r for r in prof["rules"] if feedback.active(r, sources)]
            lines.append(f"{m} profile at the end: {len(prof['defaults'])} typed defaults, {len(prof['rules'])} rules "
                         f"({len(on)} applying), {len(prof['examples'])} examples; defaults: "
                         + "; ".join(feedback.describe(d) for d in prof["defaults"]))
            lines += [f"- [{r['id']}] ({feedback.videos_behind(r, sources)} videos) {r['text']}" for r in on]
        if judge:
            for m in (m for m in ("cipher", "framx-v6", "framx", "framx-critique") if m in data):
                path = run / f"recovery-{m}.json"
                if not path.exists():
                    feedback.DATA = run / m / "data"
                    path.write_text(json.dumps(judge_recovery(run, m), indent=1))
                got = json.loads(path.read_text())
                lines.append(f"{m} content preference recovered: {sum(g['right'] for g in got)} of {len(got)} purpose wordings "
                             f"(choices: {' '.join(g['choice'] for g in got)})")
    finally:
        feedback.DATA = prev_data
    (run / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def aggregate_report(run: Path, seed_dirs: list[Path]):
    """Pool rounds across multiple seed runs for higher statistical power and paired comparisons."""
    pooled: dict[str, list[dict]] = {}
    later_pooled: dict[str, list[dict]] = {}
    for sdir in seed_dirs:
        tag = sdir.name
        for m in METHODS:
            rs = rounds(sdir, m) if (sdir / m).is_dir() else []
            if not rs:
                continue
            seen = set()
            for r in rs:
                item = {**r, "_pair": f"{tag}:{r['id']}"}
                pooled.setdefault(m, []).append(item)
                if r["context"] in seen:
                    later_pooled.setdefault(m, []).append(item)
                seen.add(r["context"])
    if not pooled:
        return
    lines = [f"# Aggregate across {len(seed_dirs)} seeds ({', '.join(d.name for d in seed_dirs)})", "",
             "| method | total rounds | total cost | mean cost | post-first rounds | post-first mean | post-first median | post-first words mean | runaways (>2x target) |",
             "|---|---|---|---|---|---|---|---|---|"]
    for m, rs in pooled.items():
        lat = later_pooled.get(m, [])
        tot = sum(r["cost"]["total"] for r in rs)
        runaways = sum(1 for r in rs if r["seconds"] > 2 * SPEC["contexts"][r["context"]]["length"])
        lat_mean = f"{sum(r['cost']['total'] for r in lat) / len(lat):.1f}" if lat else "-"
        lat_med = f"{median([r['cost']['total'] for r in lat]):g}" if lat else "-"
        lat_w = f"{sum(r['cost']['words'] for r in lat) / len(lat):.1f}" if lat else "-"
        lines.append(f"| {m} | {len(rs)} | {tot} | {tot / len(rs):.1f} | {len(lat)} | {lat_mean} | {lat_med} | {lat_w} | {runaways} |")
    lines += _paired_table(later_pooled, "none", key_fn=lambda r: r["_pair"], scope="post-first rounds")
    lines += _paired_table(later_pooled, "framx-v6", key_fn=lambda r: r["_pair"], scope="post-first rounds")
    lines += ["", "| method (post-first mean / median) | " + " | ".join(SPEC["contexts"]) + " |",
              "|---|" + "---|" * len(SPEC["contexts"])]
    for m in pooled:
        lat = later_pooled.get(m, [])
        cells = []
        for c in SPEC["contexts"]:
            vals = [r["cost"]["total"] for r in lat if r["context"] == c]
            cells.append(f"{sum(vals) / len(vals):.1f} / {median(vals):g}" if vals else "-")
        lines.append(f"| {m} | " + " | ".join(cells) + " |")
    usage = Counter()
    for rs in pooled.values():
        for r in rs:
            for u in r.get("usage") or []:
                usage[f"{u['tool']} calls"] += 1
                usage[f"{u['tool']} seconds"] += u.get("s") or 0
                usage["claude tokens"] += (u.get("tokens_in") or 0) + (u.get("tokens_out") or 0)
                usage["codex tokens"] += u.get("tokens") or 0
                usage["claude notional usd"] += u.get("notional_usd") or 0
    if usage:
        lines += ["", "Usage: " + ", ".join(f"{k} {v:.0f}" if "usd" not in k else f"{k} {v:.2f}" for k, v in sorted(usage.items()))]
    (run / "aggregate.md").write_text("\n".join(lines) + "\n")
    print("\n" + "\n".join(lines))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "run"):
        s = sub.add_parser(name)
        s.add_argument("--sources", required=True, type=Path, help="folder with the talks named in preferences.json")
        s.add_argument("--methods", nargs="+", default=list(METHODS), choices=METHODS)
        s.add_argument("--tasks", nargs="+", help="task ids such as ted/linkedin (default: all)")
        s.add_argument("--repeats", type=int, default=3, help="validate: reviews of one clip to measure noise")
        s.add_argument("--run", type=Path, help="continue this run folder")
        s.add_argument("--seed", type=int, default=7, help="single task order seed")
        s.add_argument("--seeds", nargs="+", type=int, help="multiple task order seeds (writes seed-<N> subfolders and aggregate.md)")
        s.add_argument("--review-votes", type=int, default=1, help="parallel simulated-user votes per round for consensus")
    c = sub.add_parser("chain")
    c.add_argument("method", choices=METHODS)
    c.add_argument("out", type=Path)
    c.add_argument("--sources", required=True, type=Path)
    c.add_argument("--tasks", nargs="+")
    c.add_argument("--seed", type=int, default=7)
    c.add_argument("--review-votes", type=int, default=1)
    rs = sub.add_parser("rescore")
    rs.add_argument("run", type=Path)
    rs.add_argument("--sources", required=True, type=Path)
    r = sub.add_parser("report")
    r.add_argument("run", type=Path)
    r.add_argument("--judge", action="store_true", help="ask the simulated user's model which preference each memory holds")
    a = p.parse_args()
    if a.cmd == "chain":
        chain(a.method, a.out, a.sources, a.tasks, a.seed, votes=a.review_votes)
    elif a.cmd == "rescore":
        rescore(a.run.resolve(), a.sources)
    elif a.cmd == "report":
        run = a.run.resolve()
        seed_dirs = sorted(d for d in run.glob("seed-*") if d.is_dir())
        if seed_dirs:
            for d in seed_dirs:
                report(d, a.judge)
            aggregate_report(run, seed_dirs)
        else:
            report(run, a.judge)
    else:
        run = (a.run or HERE / "runs" / f"{time.strftime('%Y%m%d-%H%M')}-{a.cmd}").resolve()
        run.mkdir(parents=True, exist_ok=True)
        if a.cmd == "validate":
            ids = a.tasks or ["ted/linkedin", "tim/tiktok", "greta/youtube"]
            spawn([m for m in a.methods if m in ("none", "oracle")], run, a.sources, ids, a.seed, votes=a.review_votes)
            noise(run, a.sources, a.repeats)
            report(run, judge=False)
        elif a.seeds and len(a.seeds) > 1:
            seed_dirs = []
            for sd in a.seeds:
                sub_run = run / f"seed-{sd}"
                sub_run.mkdir(parents=True, exist_ok=True)
                spawn(a.methods, sub_run, a.sources, a.tasks, sd, votes=a.review_votes)
                report(sub_run, judge=False)
                seed_dirs.append(sub_run)
            aggregate_report(run, seed_dirs)
        else:
            sd = a.seeds[0] if a.seeds else a.seed
            spawn(a.methods, run, a.sources, a.tasks, sd, votes=a.review_votes)
            report(run, judge=False)
        print(f"run folder: {run}")


if __name__ == "__main__":
    main()
