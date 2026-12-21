"""Send the same arguments from an agent shell and an MCP client.

The server's annotated function registry defines flags, defaults, validation,
and help. Only import the SDK for commands that actually need it.
"""
import argparse
import base64
import json
import sys
import threading

from mcp import Client

from . import delivery, server


def _reader(name, schema):
    """Decode shell words without changing the type of a quoted path or title."""
    variants = schema.get("anyOf", [schema])
    types = {v.get("type") for v in variants} - {"null"}
    if types == {"string"}:
        return str
    if types == {"integer"}:
        return int
    if types == {"number"}:
        return float

    def parse(text):
        try:
            return json.loads(text)
        except ValueError as exc:
            if "string" in types:
                return text
            raise argparse.ArgumentTypeError(f"{name} needs JSON.") from exc

    return parse


def flags(tool):
    name, schema = tool["name"], tool["inputSchema"]
    parser = argparse.ArgumentParser(prog=f"framx call {name}", description=tool["description"],
                                     allow_abbrev=False, argument_default=argparse.SUPPRESS)
    for key, field in schema["properties"].items():
        flags = list(dict.fromkeys(("--" + key.replace("_", "-"), "--" + key)))
        options = {"dest": key, "help": field.get("description", ""), "required": key in schema.get("required", [])}
        kinds = {v.get("type") for v in field.get("anyOf", [field])} - {"null"}
        if kinds == {"boolean"}:
            options["action"] = argparse.BooleanOptionalAction
        else:
            options["type"] = _reader(key, field)
        # Leave optional arguments out. The registered handler supplies all defaults
        # and gives the same enum errors and range checks on both transports.
        parser.add_argument(*flags, **options)
    return parser


def arguments(name, words, read_json):
    if name == "list":
        raise ValueError("Use framx tools to list names.")
    tool = server.mcp.describe(name)
    if words and words[0].startswith("-") and words[0] != "-":
        return vars(flags(tool).parse_args(words))
    if len(words) > 1:
        raise ValueError("Give one JSON object or use flags. See framx call " + name + " --help.")
    if not words:
        return {}
    return json.load(sys.stdin) if words[0] == "-" else read_json(words[0])


async def invoke(name, args):
    if not isinstance(args, dict):
        raise ValueError("Give one JSON object of tool arguments.")
    token = server.CLI_TOOL.set(name)
    try:
        async with Client(server.mcp) as client:
            result = await client.call_tool(name, args)
    finally:
        server.CLI_TOOL.reset(token)
    data = result.model_dump(mode="json", by_alias=True, exclude_none=True)
    # Keep images and audio as private, directly inspectable files.
    for block in data["content"]:
        if block["type"] in ("image", "audio"):
            suffix = {"image/png": ".png", "image/jpeg": ".jpg", "audio/wav": ".wav"}.get(block["mimeType"], ".bin")
            block["path"] = delivery.save_sample(base64.b64decode(block.pop("data")), suffix)
    return data


def serve_open_page(name, args):
    app = server.APP
    if name in ("app", "review") and app and app.server and not args.get("wait"):
        print("Serving the editor. Press Ctrl-C to close.", file=sys.stderr)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        finally:
            app.unpublish()
