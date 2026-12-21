"""What an agent's tool calls cost, measured on this Mac and kept here.

- A log: one line per MCP tool call in usage.jsonl in framx's data folder, with how long the call took, the stages it
  reported, and the size of what went back to the agent. Arguments are kept as sizes; only the video, output and path
  arguments are kept as given. FRAMX_USAGE_LOG=0 turns it off.
- The static footprint: what each tool definition and the instructions add to every request that carries them.
- Attribution of a Claude Code stream-json log: which tool's results the agent's API calls kept reading, and at
  what price.
Token counts are estimates from characters and picture sizes; nothing here calls a network service."""
import base64
import contextvars
import json
import math
import os
import re
import struct
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import __version__, feedback
from .jobs import CURRENT_JOB

CURRENT: contextvars.ContextVar[dict | None] = contextvars.ContextVar("framx_usage_call", default=None)
KEEP = ("video", "output", "path")  # arguments kept as given: checks.jsonl stores the same paths
MAX_STAGES = 64
TEXT_CHARS = 3.0  # characters per token of text, an estimate
DEF_CHARS, DEF_TOKENS = 2.6, 15  # a tool definition: characters per token, plus a fixed part
LOADED_DEF = 900  # tokens of one definition that tool search loads (a tool_reference), about
CUT = 4096  # Claude Code keeps the first 4,096 characters of the instructions, and of a description loaded upfront
SEARCH_CUT = 16384  # and of a description it loads through tool search
PREFIX = "mcp__framx__"  # how Claude Code names framx's tools to the API
PRICES = {"claude-sonnet-5-5": {"input": 2.0, "write_5m": 2.5, "write_1h": 4.0, "read": 0.10, "output": 10.0}}  # $/M


def log_path() -> Path:
    return feedback.data_dir() / "usage.jsonl"


def picture_tokens(w, h) -> int:
    """Estimated tokens of a picture for Sonnet 5.5, which reads it at full size: one per 28 px square, plus 39."""
    return math.ceil(w / 28) * math.ceil(h / 28) + 39 if w and h else 0


def picture(data: str) -> list:
    """[width, height, bytes] of a base64 PNG or JPEG, read from its header (None where it is neither)."""
    size = len(data) * 3 // 4 - data[-2:].count("=")
    head = data[: 1 << 17]
    try:
        raw = base64.b64decode(head[: len(head) - len(head) % 4])
    except ValueError:
        return [None, None, size]
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return [*struct.unpack(">II", raw[16:24]), size]
    if raw[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(raw):
            if raw[i] != 0xFF:
                i += 1
            elif raw[i + 1] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", raw[i + 5: i + 9])
                return [w, h, size]
            elif raw[i + 1] in (0xD8, 0x01, 0xFF) or 0xD0 <= raw[i + 1] <= 0xD7:
                i += 1 if raw[i + 1] == 0xFF else 2
            else:
                i += 2 + struct.unpack(">H", raw[i + 2: i + 4])[0]
    return [None, None, size]


def sizes(args: dict) -> dict:
    """The arguments as sizes: numbers and flags as given, strings, lists and objects as their length."""
    out = {"chars": len(json.dumps(args, ensure_ascii=False, separators=(",", ":")))}
    for k, v in args.items():
        if (k in KEEP and isinstance(v, str)) or v is None or isinstance(v, (bool, int, float)):
            out[k] = v
        elif isinstance(v, (str, list, dict)):
            out[k] = len(v)
    return out


def measure(result: dict) -> dict:
    text, images = 0, []
    for c in result.get("content") or []:
        if c.get("type") == "text":
            text += len(c.get("text") or "")
        elif c.get("type") == "image":
            images.append(picture(c.get("data") or ""))
    return {"text_chars": text, "images": images}


def _kind(msg: str) -> str:
    """A progress message with its counts taken out: "chunk 2 of 9" repeats "chunk 1 of 9"."""
    return re.sub(r"\d+(\.\d+)?", "#", str(msg))


def _client(ctx, meta: dict) -> str | None:
    info = meta.get("io.modelcontextprotocol/clientInfo")
    if not isinstance(info, dict):
        known = getattr(getattr(ctx.session, "client_params", None), "client_info", None)
        info = {"name": known.name, "version": known.version} if known else {}
    return " ".join(str(x) for x in (info.get("name"), info.get("version")) if x) or None


def _error(result: dict) -> str:
    """The exception class, where the result names it: framx names its own faults; other failures are ToolError."""
    text = next((c.get("text") or "" for c in result.get("content") or [] if c.get("type") == "text"), "")
    if m := re.match(r"Error executing tool \S+: (\w+) in framx: ", text):
        return m[1]
    return "ValidationError" if re.match(r"Error executing tool \S+: \d+ validation errors? for ", text) else "ToolError"


def stage(call: dict | None, msg: str):
    """A progress report of the call being recorded, kept when it starts a new stage."""
    try:
        if call is not None and len(call["stages"]) < MAX_STAGES and (
                not call["stages"] or _kind(call["stages"][-1][1]) != _kind(msg)):
            call["stages"].append([round(time.monotonic() - call["_t0"], 2), str(msg)])
    except Exception:  # noqa: BLE001  recording never fails a call
        pass


def note(tool: str, **kw):
    """Add to the record of a call of `tool` in progress. Outside a call, or in a call of another tool that runs the
    same code (check_video draws frames again with render's code), nothing."""
    try:
        if (call := CURRENT.get()) is not None and call["tool"] == tool:
            call["notes"].update(kw)
    except Exception:  # noqa: BLE001
        pass


def failed(e: BaseException):
    """Name the exception a tool call failed with: the error result names only framx's own faults."""
    try:
        if (call := CURRENT.get()) is not None:
            call["error"] = type(e).__name__
    except Exception:  # noqa: BLE001
        pass


def _start(ctx) -> dict:
    raw = ctx.params or {}
    meta = raw.get("_meta") or {}
    return {"v": 1, "t": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "framx": __version__, "pid": os.getpid(), "run": os.environ.get("FRAMX_RUN") or None,
            "client": _client(ctx, meta), "call": meta.get("claudecode/toolUseId"), "tool": raw.get("name"),
            "task": CURRENT_JOB.get() is not None, "args": sizes(raw.get("arguments") or {}), "wall_s": None,
            "ok": True, "error": None, "out": {"text_chars": 0, "images": []}, "stages": [], "notes": {},
            "_t0": time.monotonic()}


def _finish(rec: dict, result):
    try:
        rec["wall_s"] = round(time.monotonic() - rec["_t0"], 3)
        if hasattr(result, "model_dump"):
            result = result.model_dump(by_alias=True, mode="json", exclude_none=True)
        if isinstance(result, dict):
            rec["out"] = measure(result)
            if result.get("isError"):
                rec["ok"], rec["error"] = False, rec["error"] or _error(result)
        line = json.dumps({k: v for k, v in rec.items() if k != "_t0"}, ensure_ascii=False, default=str)
        with feedback.locked(), log_path().open("a") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001  recording never fails a call
        pass


async def middleware(ctx, call_next):
    """Record each tools/call. Registered inside the tasks middleware, so a task's record times its work."""
    if ctx.method != "tools/call" or os.environ.get("FRAMX_USAGE_LOG", "").strip() == "0":
        return await call_next(ctx)
    try:
        rec = _start(ctx)
    except Exception:  # noqa: BLE001
        return await call_next(ctx)
    token, result = CURRENT.set(rec), None
    try:
        result = await call_next(ctx)
        return result
    except BaseException as e:
        rec["ok"], rec["error"] = False, type(e).__name__
        raise
    finally:
        CURRENT.reset(token)
        _finish(rec, result)  # no await: it completes even when the call is cancelled


def read(path=None, since_days: float | None = None, run: str | None = None) -> list[dict]:
    p = Path(path).expanduser() if path else log_path()
    if not p.is_file():
        return []
    after = datetime.now(timezone.utc) - timedelta(days=since_days) if since_days is not None else None
    rows = []
    with p.open() as f:
        for line in f:
            try:
                r = json.loads(line)
                if r.get("v") != 1 or (run is not None and r.get("run") != run) or (after and _when(r["t"]) < after):
                    continue
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            rows.append(r)
    return rows


def _when(t: str) -> datetime:
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def _median(xs):
    xs = sorted(xs)
    return (xs[(len(xs) - 1) // 2] + xs[len(xs) // 2]) / 2 if xs else None


def _stages(rows) -> list:
    """The three stages that took longest in all, as [message, seconds]."""
    total = defaultdict(float)
    for r in rows:
        st = r.get("stages") or []
        for i, (t, msg) in enumerate(st):
            end = st[i + 1][0] if i + 1 < len(st) else (r.get("wall_s") or t)
            total[_kind(msg)] += max(0.0, end - t)
    return [[k, round(v, 1)] for k, v in sorted(total.items(), key=lambda kv: -kv[1])[:3]]


def summary(rows: list[dict]) -> dict:
    """Per tool: calls, errors, wall time, the slowest stages and what went back to the agent."""
    by = defaultdict(list)
    for r in rows:
        by[r.get("tool")].append(r)
    out = {}
    for tool, rs in by.items():
        walls = sorted(r["wall_s"] for r in rs if r.get("wall_s") is not None)
        pics = [p for r in rs for p in (r.get("out") or {}).get("images") or []]
        texts = [(r.get("out") or {}).get("text_chars") or 0 for r in rs]
        out[tool] = {
            "calls": len(rs), "errors": sum(r.get("ok") is False for r in rs),
            "wall_s": {"median": _median(walls), "p90": walls[math.ceil(0.9 * len(walls)) - 1] if walls else None,
                       "sum": round(sum(walls), 2)},
            "stages": _stages(rs), "pictures": len(pics),
            "megapixels": round(sum(w * h for w, h, _ in pics if w and h) / 1e6, 2), "text_chars_median": _median(texts),
            "tokens_est": round(sum(texts) / TEXT_CHARS + sum(picture_tokens(w, h) for w, h, _ in pics))}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["wall_s"]["sum"]))


def static(without=()) -> dict:
    """framx's footprint in every request that carries it: each model-visible tool definition as Claude Code sends
    it to the API (compact JSON of name, description and input_schema), the instructions and the skill."""
    import asyncio

    from . import skill
    from .mcp_tasks import disabled_tools
    # Count every tool, whatever this shell hides: the server leaves out the tools FRAMX_DISABLED_TOOLS names as it
    # is imported, and the CLI imports it here first.
    hidden = disabled_tools()
    env = os.environ.pop("FRAMX_DISABLED_TOOLS", None)
    try:
        from .server import mcp
    finally:
        if env is not None:
            os.environ["FRAMX_DISABLED_TOOLS"] = env
    tools = []
    for t in asyncio.run(mcp.list_tools()):
        seen = (((t.meta or {}).get("ui") or {}).get("visibility")) or ["model"]
        if "model" not in seen:  # app-only: the agent never sees it
            continue
        d = json.dumps({"name": PREFIX + t.name, "description": t.description or "", "input_schema": t.input_schema},
                       ensure_ascii=False, separators=(",", ":"))
        desc = len(t.description or "")
        flags = [f"description {desc:,} characters: Claude Code cuts it at {SEARCH_CUT:,} even through tool search"
                 if desc > SEARCH_CUT else f"description {desc:,} characters: Claude Code cuts it at {CUT:,} when "
                 "tools load upfront (without tool search)"] if desc > CUT else []
        tools.append({"name": t.name, "chars": len(d), "tokens_est": round(len(d) / DEF_CHARS + DEF_TOKENS),
                      "description_chars": desc, "flags": flags})
    tools.sort(key=lambda x: -x["chars"])
    names = {t["name"] for t in tools}
    if unknown := [n for n in without if n not in names]:
        raise ValueError(f"Outside the advertised catalog: {', '.join(unknown)}. "
                         "Use FRAMX_MCP_FULL=1 framx usage --static to include on-demand tools.")
    kept = [t for t in tools if t["name"] not in without]
    n = len(mcp.instructions or "")
    files = skill.bundle("claude", plugin=True)
    return {"tools": tools, "total": {"tools": len(tools), "chars": sum(t["chars"] for t in tools),
                                      "tokens_est": sum(t["tokens_est"] for t in tools)},
            "hidden_here": sorted(names & hidden),
            "without": {"hidden": list(without), "tools": len(kept), "chars": sum(t["chars"] for t in kept),
                        "tokens_est": sum(t["tokens_est"] for t in kept)} if without else None,
            "instructions": {"chars": n, "flags": [f"over {CUT:,}: Claude Code cuts the instructions there, so the "
                                                   f"last {n - CUT:,} characters never reach the agent"] if n > CUT else []},
            "skill": {"SKILL.md": len(files.pop("SKILL.md")), "references": sum(len(v) for v in files.values())}}


def _ts(e: dict) -> float | None:
    try:
        return _when(e["timestamp"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def _short(name: str) -> str:
    """framx's tools by their own names, whatever the harness called the server (vidx was its earlier name)."""
    m = re.match(r"mcp__(.+)__(.+)$", name or "")
    return m[2] if m and ("framx" in m[1] or "vidx" in m[1]) else name or "?"


def _result(b: dict) -> dict:
    cc, text, images, refs = b.get("content"), 0, [], 0
    for x in [{"type": "text", "text": cc}] if isinstance(cc, str) else cc if isinstance(cc, list) else []:
        if x.get("type") == "text":
            text += len(x.get("text") or "")
        elif x.get("type") == "image" and (x.get("source") or {}).get("type") == "base64":
            images.append(picture(x["source"].get("data") or ""))
        elif x.get("type") == "tool_reference":
            refs += 1
    return {"text": text, "images": images, "refs": refs, "error": bool(b.get("is_error")),
            "est": text / TEXT_CHARS + sum(picture_tokens(w, h) for w, h, _ in images) + refs * LOADED_DEF}


def _price(model: str | None, u: dict) -> dict | None:
    """Dollars by token type at list prices; None for a model without known prices."""
    p = PRICES.get(model or "")
    if p is None:
        return None
    w1h = u.get("cacheCreationEphemeral1hInputTokens")
    w5m = u.get("cacheCreationEphemeral5mInputTokens")
    if w1h is None and w5m is None:  # the split is not given: the API's default, five minutes
        w5m, w1h = u.get("cacheCreationInputTokens") or 0, 0
    parts = {"input": (u.get("inputTokens") or 0) * p["input"],
             "cache_write": (w5m or 0) * p["write_5m"] + (w1h or 0) * p["write_1h"],
             "cache_read": (u.get("cacheReadInputTokens") or 0) * p["read"], "output": (u.get("outputTokens") or 0) * p["output"]}
    return {k: v / 1e6 for k, v in parts.items()}


def attribute(log, rows=()) -> dict:
    """Where a Claude Code run's input tokens, price and time went, by tool, from its stream-json log
    (`claude -p --output-format stream-json --verbose`).

    The main thread's API calls are its assistant events grouped by message id; a call's context is its input, cache
    writes and cache reads. What the context grows by from one call to the next is the calling turn's own output
    (thinking, text, tool inputs) and the tool results returned to it: the growth is split between them in proportion
    to estimates and scaled to sum to it exactly. Every later call reads a part again. Calls sent together run one
    after another, so each tool's time starts when the one before it ended. `rows` from usage.jsonl add framx's own
    time to the calls they share an id with."""
    calls, by_id, uses, results, pending, final = [], {}, {}, {}, 0, None
    with open(log) as f:
        for i, line in enumerate(f):
            if not line.startswith("{"):
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            kind = e.get("type")
            if kind == "system" and e.get("subtype") == "thinking_tokens" and not e.get("parent_tool_use_id"):
                pending += e.get("estimated_tokens_delta") or 0
            elif kind == "assistant" and not e.get("parent_tool_use_id"):
                m = e.get("message") or {}
                c = by_id.get(m.get("id") or i)
                if c is None:
                    u = m.get("usage") or {}
                    cw = u.get("cache_creation") or {}
                    c = by_id[m.get("id") or i] = {
                        "model": m.get("model"), "ctx": sum(u.get(k) or 0 for k in (
                            "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
                        "usage": {"inputTokens": u.get("input_tokens"), "cacheReadInputTokens": u.get("cache_read_input_tokens"),
                                  "cacheCreationInputTokens": u.get("cache_creation_input_tokens"),
                                  "cacheCreationEphemeral5mInputTokens": cw.get("ephemeral_5m_input_tokens"),
                                  "cacheCreationEphemeral1hInputTokens": cw.get("ephemeral_1h_input_tokens")},
                        "thinking": 0, "chars": 0, "uses": []}
                    calls.append(c)
                c["thinking"] += pending
                pending = 0
                for b in m.get("content") or []:
                    if b.get("type") == "text":
                        c["chars"] += len(b.get("text") or "")
                    elif b.get("type") == "tool_use":
                        c["chars"] += len(json.dumps(b.get("input"), ensure_ascii=False))
                        c["uses"].append(b.get("id"))
                        uses[b.get("id")] = {"name": _short(b.get("name")), "t": _ts(e)}
            elif kind == "user" and not e.get("parent_tool_use_id") and calls:
                content = (e.get("message") or {}).get("content")
                for b in content if isinstance(content, list) else []:
                    if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in uses:
                        results[b["tool_use_id"]] = {**_result(b), "k": len(calls) - 1, "t": _ts(e)}
            elif kind == "result":
                final = e
    n = len(calls)
    model = max((c["model"] for c in calls), key=[c["model"] for c in calls].count) if calls else None
    p = PRICES.get(model or "")
    w_price = None
    if p:  # what writing a token to the cache cost in this run
        w5 = sum(c["usage"]["cacheCreationEphemeral5mInputTokens"] or 0 for c in calls)
        w1 = sum(c["usage"]["cacheCreationEphemeral1hInputTokens"] or 0 for c in calls)
        w_price = (w5 * p["write_5m"] + w1 * p["write_1h"]) / (w5 + w1) if w5 + w1 else p["write_5m"]
    parts = defaultdict(lambda: {"added": 0.0, "reread": 0.0, "price": 0.0})

    def add(key, t, k):
        parts[key]["added"] += t
        parts[key]["reread"] += t * (n - 1 - k)
        if p:
            parts[key]["price"] += t * (w_price + (n - 2 - k) * p["read"]) / 1e6

    for k in range(n - 1):
        own = calls[k]
        est = [("thinking", own["thinking"]), ("agent text and tool inputs", own["chars"] / TEXT_CHARS)]
        est += [(uses[u]["name"], r["est"]) for u, r in results.items() if r["k"] == k]
        growth, whole = calls[k + 1]["ctx"] - calls[k]["ctx"], sum(x for _, x in est)
        if growth > 0 and whole > 0:
            for key, x in est:
                add(key, growth * x / whole, k)
        elif growth:  # nothing to split it by, or the context shrank (compacted)
            add("other", growth, k)
    start = calls[0]["ctx"] if calls else 0
    total_in = sum(c["ctx"] for c in calls)
    first = (_price(model, calls[0]["usage"]) or {}) if calls else {}
    parts["start context"] = {"added": start, "reread": start * n,
                              "price": first.get("input", 0) + first.get("cache_write", 0) + first.get("cache_read", 0)
                              + (start * (n - 1) * p["read"] / 1e6 if p else 0)}
    tools = defaultdict(lambda: {"calls": 0, "results": 0, "errors": 0, "pictures": 0, "megapixels": 0.0, "tool_s": 0.0})
    for u in uses.values():
        tools[u["name"]]["calls"] += 1
    for u, r in results.items():
        t = tools[uses[u]["name"]]
        t["results"] += 1
        t["errors"] += r["error"]
        t["pictures"] += len(r["images"])
        t["megapixels"] += sum(w * h for w, h, _ in r["images"] if w and h) / 1e6
    for c in calls:  # calls sent together run one after another
        end = None
        for t, u in sorted((results[u]["t"], u) for u in c["uses"] if u in results and results[u]["t"] is not None):
            begin = max([x for x in (uses[u]["t"], end) if x is not None], default=t)
            tools[uses[u]["name"]]["tool_s"] += max(0.0, t - begin)
            end = t
    joined = defaultdict(list)
    for r in rows:
        if r.get("call") in uses:
            joined[uses[r["call"]]["name"]].append(r)
    out_tools = {}
    for name, t in tools.items():
        a = parts.get(name, {"added": 0, "reread": 0, "price": 0})
        out_tools[name] = {**t, "megapixels": round(t["megapixels"], 2), "tool_s": round(t["tool_s"], 1),
                           "added": round(a["added"]), "reread": round(a["reread"]),
                           "share": a["reread"] / total_in if total_in else 0, "price": round(a["price"], 6) if p else None,
                           "framx_s": round(sum(r.get("wall_s") or 0 for r in joined[name]), 1) if joined[name] else None,
                           "stages": _stages(joined[name]) if joined[name] else []}
    res = (final or {}).get("usage") or {}
    logged = sum(res.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    by_model = (final or {}).get("modelUsage") or {}
    prices = {m: _price(m, u) for m, u in by_model.items()}
    price = None
    if known := [x for x in prices.values() if x]:
        price = {k: round(sum(x[k] for x in known), 6) for k in ("input", "cache_write", "cache_read", "output")}
        price |= {"total": round(sum(price.values()), 6), "logged": final.get("total_cost_usd"),
                  "unpriced": [m for m, x in prices.items() if not x]}
    tool_s = sum(t["tool_s"] for t in tools.values())
    wall = (final or {}).get("duration_ms")
    return {
        "log": str(log), "model": model, "calls": n,
        "input": {"total": total_in, "logged": logged if final else None, "matches": bool(final) and logged == total_in},
        "tokens": {"input": res.get("input_tokens"), "cache_write": res.get("cache_creation_input_tokens"),
                   "cache_read": res.get("cache_read_input_tokens"), "output": res.get("output_tokens")},
        "price": price,
        "own": {k: {"added": round(parts[k]["added"]), "reread": round(parts[k]["reread"]),
                    "share": parts[k]["reread"] / total_in if total_in else 0, "price": round(parts[k]["price"], 6) if p else None}
                for k in ("start context", "thinking", "agent text and tool inputs", "other") if k in parts},
        "tools": dict(sorted(out_tools.items(), key=lambda kv: (-kv[1]["reread"], -kv[1]["calls"]))),
        "time": {"wall_s": wall / 1000 if wall else None, "tool_s": round(tool_s, 1),
                 "model_s": round(wall / 1000 - tool_s, 1) if wall else None,
                 "api_s": (final.get("duration_api_ms") or 0) / 1000 if final else None}}


def _n(x) -> str:
    return "" if x is None else f"{x:,.0f}"


def _s(x) -> str:
    return "" if x is None else f"{x:,.2f}" if abs(x) < 10 else f"{x:,.1f}"


def summary_text(rows: list[dict], where: str) -> str:
    if not rows:
        return f"no tool calls recorded in {where}"
    s = summary(rows)
    lines = [f"{len(rows)} framx tool calls in {where}", "",
             "tool | calls | errors | wall s median | p90 | sum | pictures | MP | text chars median | tokens back (est.)",
             "--- | --- | --- | --- | --- | --- | --- | --- | --- | ---"]
    for tool, x in s.items():
        w = x["wall_s"]
        lines.append(f"{tool} | {x['calls']} | {x['errors']} | {_s(w['median'])} | {_s(w['p90'])} | {_s(w['sum'])} | "
                     f"{x['pictures']} | {x['megapixels']:.1f} | {_n(x['text_chars_median'])} | {_n(x['tokens_est'])}")
    slow = [f"- {tool}: " + ", ".join(f"{m} {t:g} s" for m, t in x["stages"]) for tool, x in s.items() if x["stages"]]
    if slow:
        lines += ["", "slowest stages, by time in all calls:", *slow]
    lines += ["", f"Tokens back are an estimate: text characters / {TEXT_CHARS:g}, a picture ceil(w/28) x ceil(h/28) "
                  "+ 39, as Sonnet 5.5 reads pictures."]
    return "\n".join(lines)


def static_text(s: dict) -> str:
    lines = ["framx's tool definitions as Claude Code sends them to the API (name, description, input_schema as "
             f"compact JSON); tokens estimated as characters / {DEF_CHARS:g} + {DEF_TOKENS}", "",
             "tool | characters | tokens (est.) | note", "--- | --- | --- | ---"]
    for t in s["tools"]:
        lines.append(f"{t['name']} | {t['chars']:,} | {t['tokens_est']:,} | {'; '.join(t['flags'])}")
    tot = s["total"]
    lines.append(f"all {tot['tools']} | {tot['chars']:,} | {tot['tokens_est']:,} |")
    if s.get("hidden_here"):
        lines.append(f"(FRAMX_DISABLED_TOOLS in this shell hides {', '.join(s['hidden_here'])} from a server started "
                     "here; the rows above count them)")
    if w := s["without"]:
        lines.append(f"without {', '.join(w['hidden'])} ({w['tools']} tools, as FRAMX_DISABLED_TOOLS would hide them) | "
                     f"{w['chars']:,} | {w['tokens_est']:,} |")
    ins = s["instructions"]
    lines += ["", f"instructions: {ins['chars']:,} characters" + (f" ({'; '.join(ins['flags'])})" if ins["flags"] else ""),
              f"skill: SKILL.md {s['skill']['SKILL.md']:,} characters, references {s['skill']['references']:,}",
              "Where tools load through tool search (Claude Code's default), a definition is sent from the call that "
              "loads it; where they load upfront, every definition is in every request."]
    return "\n".join(lines)


def attribution_text(a: dict) -> str:
    inp, pr, tm = a["input"], a["price"], a["time"]
    lines = [f"{a['log']}: {a['calls']} API calls ({a['model']}), {inp['total']:,} input tokens"
             + ("" if inp["logged"] is None else " (as the result event counts)" if inp["matches"]
                else f" (the result event counts {inp['logged']:,})")]
    if pr:
        lines.append(f"price at list prices: ${pr['total']:.2f}: input ${pr['input']:.2f}, cache writes ${pr['cache_write']:.2f}, "
                     f"cache reads ${pr['cache_read']:.2f}, output ${pr['output']:.2f}"
                     + (f" (the log says ${pr['logged']:.2f})" if pr.get("logged") is not None else "")
                     + (f"; no prices known for {', '.join(pr['unpriced'])}" if pr["unpriced"] else ""))
    if tm["wall_s"]:
        lines.append(f"time: {tm['wall_s'] / 60:.1f} min, of which tools {tm['tool_s'] / 60:.1f} min and the model "
                     f"{tm['model_s'] / 60:.1f} min")
    lines += ["", "part | calls | results | pictures | tokens added | re-read | share of input | price | tool s | framx s "
                  "| framx's slowest stages", "--- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---"]
    money = lambda x: "" if x is None else f"${x:.2f}"
    for k, x in a["own"].items():
        lines.append(f"{k} | | | | {x['added']:,} | {x['reread']:,} | {x['share']:.1%} | {money(x['price'])} | | |")
    for k, x in a["tools"].items():
        lines.append(f"{k} | {x['calls']} | {x['results']} | {x['pictures']} | {x['added']:,} | {x['reread']:,} | "
                     f"{x['share']:.1%} | {money(x['price'])} | {_s(x['tool_s'])} | {_s(x['framx_s'])} | "
                     + ", ".join(f"{m} {t:g} s" for m, t in x["stages"]))
    lines += ["", "Tokens added are estimates: each call's growth over the one before is split in proportion to the "
                  f"thinking estimate, text (characters / {TEXT_CHARS:g}) and pictures (ceil(w/28) x ceil(h/28) + 39), "
                  "and re-read counts each later call that reads them. A part's price: written to the cache once, then "
                  "read by each later call, at list prices."]
    return "\n".join(lines)
