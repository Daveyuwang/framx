"""Local app preferences shared by the browser, CLI and MCP. No provider requests."""
import json
import os
import re
from functools import lru_cache
from pathlib import Path

from . import feedback

NAMES = {"claude": "Claude Code", "codex": "Codex", "dsh": "DeepSeek Harness", "opencode": "OpenCode"}
APPEARANCES = ("system", "light", "dark")
LANGUAGES = ("system", "en", "zh")
PRESETS = {
    "claude": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
    "codex": ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.2-astra"],
    "dsh": ["deepseek-flash", "deepseek-v4-pro"],
    "opencode": ["anthropic/claude-opus-5-5", "anthropic/claude-sonnet-5-5", "openai/gpt-6.3-astra"],
}
LEVELS = ["low", "medium", "high", "xhigh", "max"]
EFFORTS = {"claude": LEVELS, "codex": LEVELS, "dsh": ["off", "low", "high", "max"], "opencode": LEVELS}
# A model is passed as a single CLI argument, never as flags or an expression in a config file.
MODEL_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_./:+@\[\]-]{0,159}")


def settings_path() -> Path:
    return feedback.data_dir() / "app.json"


def settings() -> dict:
    s = {"clips": str(Path.home() / "Movies" / "framx"), "agent": "claude", "access": "own",
         "appearance": "system", "language": "system", "agents": {}}
    path = settings_path()
    if path.exists():
        s.update(json.loads(path.read_text()))
    if s.get("access") != "full":
        s["access"] = "own"
    if s.get("appearance") not in APPEARANCES:
        s["appearance"] = "system"
    if s.get("language") not in LANGUAGES:
        s["language"] = "system"
    return s


def codex_models() -> dict:
    """Read the local CLI's visible catalog. A cache miss must not require login or a network request."""
    path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "models_cache.json"
    try:
        return _catalog(path, path.stat().st_mtime_ns)
    except OSError:
        return {}


@lru_cache(maxsize=4)
def _catalog(path: Path, modified: int) -> dict:
    try:
        entries = json.loads(path.read_text())["models"]
        return {m["slug"]: [e["effort"] for e in m["supported_reasoning_levels"]
                            if re.fullmatch("[a-z0-9_-]+", e["effort"])]
                for m in entries if m.get("visibility") == "list" and MODEL_ID.fullmatch(m["slug"]) and m["supported_reasoning_levels"]}
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return {}


def default_effort(agent):
    return "xhigh" if agent in ("claude", "codex") else "auto"


def default_model(agent: str) -> tuple[str | None, str]:
    """The model a run uses when nobody named one, and where that comes from: the user's own setting for
    the agent's command line tool, else the tool's default."""
    got = None
    try:
        if agent == "claude":
            got = json.loads((Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json").read_text()).get("model")
        elif agent == "codex":
            import tomllib
            got = tomllib.loads((Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml").read_text()).get("model")
        elif agent == "opencode":
            cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "opencode" / "opencode.json"
            got = json.loads(cfg.read_text()).get("model")
        elif agent == "dsh":
            dsh_home = Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh")).expanduser()
            for candidate in (dsh_home / "profiles" / "headless" / "cordis.patch.yml", dsh_home / "cordis.patch.yml"):
                if candidate.is_file():
                    m = re.search(r"agent-default-model[\s\S]{0,200}?\bmodel:\s*['\"]?([^\s'\"#]+)", candidate.read_text())
                    if m:
                        got = m[1]
                        break
    except (OSError, ValueError, AttributeError):
        got = None
    return (got, f"your {NAMES[agent]} setting") if isinstance(got, str) and got else (None, f"{NAMES[agent]}'s default")


def resolve(prefs: dict, agent: str, session=None, *, choices=False) -> dict:
    """One priority order for display and launch. Resolve the starting session only in Auto."""
    if agent not in NAMES:
        raise ValueError("Choose claude, codex, dsh or opencode.")
    saved = prefs["agents"].get(agent, {})
    inherited, source = (session, "the opening session") if session else default_model(agent)
    model = saved.get("model") or inherited
    effort = saved.get("effort", default_effort(agent))
    catalog = codex_models() if agent == "codex" else {}
    if effort != "auto" and catalog.get(model) and effort not in catalog[model]:
        effort = "auto"
    info = {"model": model, "effort": effort, "from": "framx" if saved.get("model") else source}
    if choices:
        info.update(auto=inherited, presets=list(catalog) or PRESETS[agent],
                    custom=saved.get("custom", []), levels=EFFORTS[agent], by_model=catalog)
    return info


def _change(prefs, agent, patch, session):
    if agent not in NAMES or not isinstance(patch, dict) or not patch or patch.keys() - {"model", "effort", "remove"}:
        raise ValueError("Choose an agent and change model, effort or remove.")
    saved = prefs["agents"].setdefault(agent, {})
    custom = saved.setdefault("custom", [])
    catalog = codex_models() if agent == "codex" else {}
    if "model" in patch and "remove" in patch:
        raise ValueError("Choose a model or remove a custom ID in one change.")
    if "model" in patch:
        model = patch["model"]
        if not isinstance(model, str) or not MODEL_ID.fullmatch(model):
            raise ValueError("Enter a model ID without spaces or flags.")
        if model == "auto":
            saved.pop("model", None)
        else:
            if agent == "opencode" and not re.fullmatch(r"[^/]+/.+", model):
                raise ValueError("OpenCode needs provider/model. Choose the variant under Reasoning effort.")
            saved["model"] = model
            if model not in (catalog or PRESETS[agent]) and model not in custom:
                custom.append(model)
    if "remove" in patch:
        model = patch["remove"]
        if model not in custom:
            raise ValueError("Only a saved custom model can be removed.")
        custom.remove(model)
        if model == saved.get("model"):
            saved.pop("model")
    if "effort" in patch:
        saved["effort"] = patch["effort"]
    model = saved.get("model")
    levels = (catalog and catalog.get(model or session or default_model(agent)[0])) or EFFORTS[agent]
    effort = saved.get("effort", default_effort(agent))
    if effort != "auto" and effort not in levels:
        if "effort" in patch:
            raise ValueError("Choose auto or " + ", ".join(levels) + ".")
        saved["effort"] = "auto"
    if agent == "opencode" and not model:
        if patch.get("effort", "auto") != "auto":
            raise ValueError("Choose a provider/model before choosing an OpenCode variant.")
        saved.pop("effort", None)


def update_settings(body: dict, sessions=None) -> dict:
    """Merge a partial patch under the cross-process lock. Validate the entire change before writing."""
    if not isinstance(body, dict) or body.keys() - {"appearance", "language", "agent", "access", "clips", "agents"}:
        raise ValueError("Unknown framx setting.")
    with feedback.locked():
        s = settings()
        for key, values in (("appearance", APPEARANCES), ("language", LANGUAGES),
                            ("agent", tuple(NAMES)), ("access", ("own", "full"))):
            if key in body:
                if body[key] not in values:
                    raise ValueError(f"Choose {key} from " + ", ".join(values) + ".")
                s[key] = body[key]
        if "clips" in body:
            folder = body["clips"]
            if not isinstance(folder, str) or not Path(folder).expanduser().is_absolute():
                raise ValueError("Give an absolute folder path for new clips.")
            s["clips"] = str(Path(folder).expanduser())
        if "agents" in body:
            if not isinstance(body["agents"], dict):
                raise ValueError("Supply changes by agent.")
            for name, patch in body["agents"].items():
                _change(s, name, patch, (sessions or {}).get(name))
        feedback._write(settings_path(), s)
    return s
