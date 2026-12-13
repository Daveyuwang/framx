"""Read-only discovery for agents making new material. Never start a renderer or contact a service."""
import importlib.util
import os
import re
import shutil
import sys
from pathlib import Path

from . import media


def _binary(override: str, command: str, defaults) -> tuple[str, str]:
    # An explicit choice takes precedence, even if that installation is broken.
    chosen = os.environ.get(override)
    candidates = [Path(chosen).expanduser()] if chosen else [shutil.which(command), *defaults]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return ("available" if os.access(candidate, os.X_OK) else "blocked"), str(candidate)
    return "missing", str(candidates[0]) if chosen else f"no {command} on PATH or in standard app locations"


def discover(brief: str = "", *, examples: bool = True, rules=()) -> dict:
    """Empty brief lists the catalogue. For a shot, include only relevant optional resources."""
    tools = []
    query = brief.casefold().strip()

    def add(name, use, state, evidence, check):
        tools.append({"name": name, "use": use, "status": state, "evidence": evidence, "check": check})

    def matches(*words):
        # Avoid treating "comparison" as a Paris shoot. Chinese terms need no spaces.
        return not query or any((re.search(r"(?<![a-z])" + word, query) if word.isascii() else word in query)
                                for word in words)

    try:
        ffmpeg = media.ffmpeg()
        add("FFmpeg", "encode and mix", "available" if shutil.which(ffmpeg) else "missing", ffmpeg,
            "Check the needed filters and codecs.")
    except (OSError, RuntimeError) as e:
        add("FFmpeg", "encode and mix", "missing", str(e), "Check the framx installation.")
    add("Python", "scripts", "available", sys.executable, "Use this interpreter or check your own.")
    for module, use in (("numpy", "procedural motion"), ("scipy", "interpolation"), ("bpy", "standalone Blender Python")):
        found = importlib.util.find_spec(module)
        add(module, use, "unverified" if found else "missing", found.origin if found else "not found by this Python",
            f"Test import {module} in the chosen interpreter.")
    apps = [Path("/Applications"), Path.home() / "Applications"]
    add("Blender", "3D, bpy and Geometry Nodes", *_binary("FRAMX_BLENDER", "blender",
        (root / "Blender.app/Contents/MacOS/Blender" for root in apps)),
        "Test a small frame with Blender's own Python.")
    if matches("houdini", "hython", "simulation", "fluid", "smoke", "模拟", "烟雾", "流体"):
        add("Houdini", "simulation", *_binary("FRAMX_HYTHON", "hython",
            (p for root in apps for p in root.glob("Houdini*/**/bin/hython"))), "Confirm licence and cost before running.")

    # These are leads, never evidence of access or permission.
    if matches("3d", "blender", "material", "photoreal", "street", "paris", "hdr", "product shot",
               "建模", "巴黎", "街景", "材质", "写实", "产品广告"):
        for name, url in (("Poly Haven", "https://polyhaven.com/"), ("ambientCG", "https://ambientcg.com/")):
            add(name, "materials and lighting", "unverified", url, "Prefer cached assets. Check terms and record credits.")
    if matches("nasa", "spacecraft", "satellite", "rocket", "航天", "卫星", "火箭"):
        add("NASA 3D Resources", "spacecraft models", "unverified", "https://science.nasa.gov/3d-resources/",
            "Check each asset's terms and credit.")
    inventory = {"scope": "framx process only. Verify access and dependencies in your own environment.",
                 "tools": tools}
    if examples:
        from . import prompts
        if not query:
            add("Video Prompts", "shot ideas and checks", "available", f"{len(prompts.shots())} offline references",
                "Use video_prompts with a brief for timing and sources.")
        elif len(brief) <= 16000 and (example := prompts.selected(prompts.search(brief, rules=rules))):
            inventory["example"] = example
    return inventory


def report(inventory: dict, *, compact=False) -> str:
    lines = [inventory["scope"]]
    for item in inventory["tools"]:
        if compact and item["name"] in ("numpy", "scipy", "bpy"):
            lines.append("{name} ({use}) [{status}]".format(**item))
            continue
        lines.append("{name} ({use}) [{status}] {evidence}. {check}".format(**item))
    if example := inventory.get("example"):
        lines.append("Optional example from {source} ({license}). Use only for an open choice. "
                     "{idea} {check}".format(**example))
    return "\n".join(lines)
