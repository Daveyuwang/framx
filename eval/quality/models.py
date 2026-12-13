"""Run a single, tool-free benchmark trial. Only public prompts and synthetic pictures."""
import base64
import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

CODEX = "gpt-6.3-astra"
CLAUDE = "claude-opus-5-5"


def digest(content):
    return hashlib.sha256(content if isinstance(content, bytes) else content.encode()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(".partial")
    pending.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    pending.replace(path)


def read(path):
    return json.loads(path.read_text())


def fields(**properties):
    return {"type": "object", "properties": properties, "additionalProperties": False, "required": list(properties)}


def _codex(folder, schema, images, text):
    save(folder / "schema.json", schema)
    cmd = ["codex", "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check", "--sandbox", "read-only",
           "-m", CODEX, "-c", 'model_reasoning_effort="high"', "--json",
           "--output-schema", "schema.json", "-o", "answer.json"]
    for i, data in enumerate(images):
        name = f"{chr(65 + i)}.jpg"
        (folder / name).write_bytes(data)
        cmd.extend(["--image", name])
    return [*cmd, "-"], text


def _claude(images, text):
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                "data": base64.b64encode(picture).decode("ascii")}} for picture in images]
    content.append({"type": "text", "text": text})
    message = {"type": "user", "message": {"role": "user", "content": content}}
    return ["claude", "-p", "--model", CLAUDE, "--effort", "high", "--input-format", "stream-json",
            "--output-format", "stream-json", "--verbose", "--tools", "", "--strict-mcp-config",
            "--permission-mode", "dontAsk", "--setting-sources", "", "--settings", '{"disableAllHooks":true}',
            "--no-session-persistence"], json.dumps(message) + "\n"


def _record(events, folder, model):
    if model == CODEX:
        used_tools = [event["item"]["type"] for event in events if event.get("type") == "item.completed"
                      and event["item"]["type"] not in ("agent_message", "reasoning")]
        usage = next((e["usage"] for e in events if e.get("type") == "turn.completed"), {})
        answer = folder / "answer.json"
        text = answer.read_text().strip() if answer.is_file() else ""
        return text, usage, dict(tools=used_tools)
    result = next((e for e in events if e.get("type") == "result" and not e.get("is_error")), {})
    used_tools = [p["name"] for event in events if event.get("type") == "assistant"
                  for p in event["message"]["content"] if p["type"] == "tool_use"]
    served = sorted(result.get("modelUsage", {}))
    usage = {k: v for k, v in result.get("usage", {}).items() if k.endswith("_tokens") and isinstance(v, int)}
    return result.get("result", ""), usage, dict(tools=used_tools, served=served)


def run(model, prompt, schema, images=(), timeout=300):
    if model not in (CODEX, CLAUDE):
        raise ValueError(model)
    record = dict(model=model, effort="high", prompt_sha256=digest(prompt),
                  image_sha256=[digest(image) for image in images])
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        args, stdin = (_codex(folder, schema, images, prompt) if model == CODEX else _claude(images, prompt))
        env = {k: v for k, v in os.environ.items() if k not in
               {"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "FRAMX_GEN_API_KEY"}}
        start = time.monotonic()
        try:
            proc = subprocess.run(args, input=stdin, capture_output=True, cwd=folder, env=env, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return dict(record, status="timeout", seconds=timeout)
        record["seconds"] = round(time.monotonic() - start, 3)
        events = []
        for line in proc.stdout.splitlines():
            if line.startswith("{"):
                events.append(json.loads(line))
        raw, usage, extra = _record(events, folder, model)
        record.update(usage=usage, **extra)
        if not raw and not usage:
            # Leave raw diagnostic logs out of the public trial files. They can contain local paths.
            errors = [str(e.get("message") or e.get("result") or e.get("error"))
                      for e in events if e.get("type") == "error" or e.get("is_error") or e.get("type") == "turn.failed"]
            print("No answer", model, (errors or [proc.stderr[-220:]])[-1][:350], flush=True)
            return dict(record, status="blocked", exit=proc.returncode)
        if extra["tools"] or (model == CLAUDE and extra["served"] != [model]):
            return dict(record, status="protocol_error")
        raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        try:
            result = json.loads(raw)
        except ValueError:
            return dict(record, status="invalid", raw=raw)
        return dict(record, status="answered", answer=result)


def trial(path, model, prompt, schema, images=()):
    """Resume infrastructure failures, never a completed answer, invalid response or timeout."""
    if path.exists():
        data = read(path)
        if ((data["prompt_sha256"], data["model"]) != (digest(prompt), model)
                or data["image_sha256"] != [digest(x) for x in images]):
            raise ValueError(f"trial input changed at {path}")
        if data["status"] != "blocked":
            return data
        if len(data.get("failures", [])) >= 2:
            raise RuntimeError(f"Unresolved infrastructure failure at {path}")
        failures = [*data.pop("failures", []), data]
    else:
        failures = []
    result = run(model, prompt, schema, images)
    if failures:
        result["failures"] = failures
    save(path, result)
    print(path.name, result["status"], result["seconds"], flush=True)
    if result["status"] == "blocked":
        raise RuntimeError(f"Check the model connection before resuming {path.name}")
    return result
