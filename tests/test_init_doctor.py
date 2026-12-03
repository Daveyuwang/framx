"""vidx init, doctor and skill, in a home folder of their own: each harness's config as it would be written, what was
there kept, nothing written twice or with a secret in it, and doctor's checks against a real server."""
import json
import os
import stat
import sys
import time
import tomllib
from pathlib import Path
from unittest import mock

from vidx import doctor, init, skill
from tests.helpers import IsolatedTestCase

REPO = Path(__file__).resolve().parent.parent
SECRET = "sk-test-not-a-real-key-123456"


class TestInit(IsolatedTestCase):

    def setUp(self):
        super().setUp()
        self.home = self.root / "home"
        (self.home / "bin").mkdir(parents=True)
        self.calls = self.home / "claude-calls.txt"
        fake = self.home / "bin" / "claude"
        fake.write_text(f'#!/bin/sh\necho "$@" >> "{self.calls}"\n')
        fake.chmod(0o755)
        real_hf = os.environ.get("HF_HUB_CACHE") or str(Path.home() / ".cache" / "huggingface" / "hub")
        env = {"HOME": str(self.home), "PATH": f"{self.home / 'bin'}:/usr/bin:/bin", "VIDX_CLOUD_API_KEY": SECRET,
               "HF_HUB_CACHE": real_hf}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for k in ("CODEX_HOME", "DSH_HOME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR"):  # every config home init reads
            os.environ.pop(k, None)
        o = mock.patch.object(init, "OPENCODE_PATHS", ())  # not this Mac's own OpenCode
        o.start()
        self.addCleanup(o.stop)

    def files(self) -> dict:
        return {p: p.read_text(errors="replace") for p in self.home.rglob("*") if p.is_file()}

    def test_each_harness_gets_its_own_config_and_keeps_what_was_there(self):
        h = self.home
        (h / ".codex").mkdir()
        (h / ".codex" / "config.toml").write_text('model = "gpt-6.2-sol"\n\n[mcp_servers.other]\ncommand = "other"\n')
        (h / ".config" / "opencode").mkdir(parents=True)
        (h / ".config" / "opencode" / "opencode.json").write_text(json.dumps(
            {"theme": "dark", "mcp": {"servers": {"other": {"type": "local", "command": ["other"]}}}}))
        (h / ".dsh").mkdir()
        (h / ".dsh" / "cordis.patch.yml").write_text("# my patches\n[]\n")
        (h / ".gemini" / "antigravity").mkdir(parents=True)

        self.assertEqual(init.detected(), ["claude", "codex", "opencode", "antigravity", "dsh"])
        cmd = init.server_command()
        self.assertTrue(Path(cmd[0]).is_absolute() and cmd[1:] == ["mcp"], cmd)
        r = init.run()
        self.assertEqual({x["harness"]: x["status"] for x in r["harnesses"]},
                         {"claude": "added", "codex": "added", "opencode": "added", "antigravity": "added", "dsh": "added"})

        self.assertEqual(self.calls.read_text().split(), ["mcp", "add", "--scope", "user", "vidx", "--", *cmd])
        codex = tomllib.loads((h / ".codex" / "config.toml").read_text())
        self.assertEqual((codex["model"], codex["mcp_servers"]["other"]["command"]), ("gpt-6.2-sol", "other"))
        self.assertEqual({k: codex["mcp_servers"]["vidx"][k] for k in ("command", "args", "tool_timeout_sec")},
                         {"command": cmd[0], "args": ["mcp"], "tool_timeout_sec": 1800})
        self.assertIn("VIDX_GEN_API_KEY", codex["mcp_servers"]["vidx"]["env_vars"])  # passed by name
        oc = json.loads((h / ".config" / "opencode" / "opencode.json").read_text())
        self.assertEqual((oc["theme"], sorted(oc["mcp"]["servers"])), ("dark", ["other", "vidx"]))
        self.assertEqual(oc["mcp"]["servers"]["vidx"],
                         {"type": "local", "command": cmd, "timeout": {"startup": 30000, "catalog": 30000, "execution": 1800000}})
        plugin = h / ".gemini" / "config" / "plugins" / "vidx"
        self.assertEqual(json.loads((plugin / "plugin.json").read_text())["name"], "vidx")
        self.assertEqual(json.loads((plugin / "mcp_config.json").read_text()),
                         {"mcpServers": {"vidx": {"command": cmd[0], "args": ["mcp"], "timeoutSeconds": 1800}}})
        self.assertEqual((plugin / "skills" / "vidx" / "SKILL.md").read_text(), skill.text())
        self.assertTrue((plugin / "skills" / "vidx" / "references" / "timelines.md").is_file())
        patch = (h / ".dsh" / "cordis.patch.yml").read_text()
        self.assertTrue(patch.startswith("# my patches\n- insert:\n    - id: mcp-vidx\n"), patch)
        self.assertIn("toolCallTimeoutMs: 1800000", patch)
        self.assertNotIn("[]", patch)
        dsh = next(x for x in r["harnesses"] if x["harness"] == "dsh")
        self.assertIn("VIDX_CLOUD_API_KEY will not reach vidx under dsh", " ".join(dsh["notes"]))
        self.assertEqual((h / ".agents" / "skills" / "vidx" / "SKILL.md").read_text(), skill.text())
        self.assertTrue((h / ".agents" / "skills" / "vidx" / "references" / "captions.md").is_file())
        self.assertEqual((h / ".claude" / "skills" / "vidx" / "SKILL.md").read_text(), skill.text("claude", plugin=False))
        self.assertIn("argument-hint:", (h / ".claude" / "skills" / "vidx" / "SKILL.md").read_text())
        for name in ("config.toml", "opencode.json", "cordis.patch.yml"):  # each file copied before it changed
            self.assertEqual(len(list(h.rglob(f"{name}.before-vidx-*"))), 1, name)
        self.assertFalse([p for p, t in self.files().items() if SECRET in t])

        before = self.files()
        r = init.run(["codex", "opencode", "antigravity", "dsh", "generic"])
        self.assertEqual({x["harness"]: (x["status"], x["changed"]) for x in r["harnesses"]},
                         {n: ("already", []) for n in ("codex", "opencode", "antigravity", "dsh", "generic")})
        self.assertEqual(self.files(), before)

    def test_a_registration_already_there_and_the_users_launch_script_are_kept(self):
        h = self.home
        launch = h / ".config" / "vidx" / "launch"
        launch.parent.mkdir(parents=True)
        launch.write_text('#!/bin/sh\nexec /somewhere/vidx "$@"\n')
        launch.chmod(launch.stat().st_mode | stat.S_IXUSR)
        self.assertEqual(init.server_command(), [str(launch), "mcp"])
        (h / ".claude").mkdir()
        (h / ".claude" / "settings.json").write_text(json.dumps({"enabledPlugins": {"vidx@vidx": True}}))
        (h / ".codex").mkdir()
        (h / ".codex" / "config.toml").write_text('[mcp_servers.vidx]\ncommand = "vidx"\ntool_timeout_sec = 60\n')
        (h / ".config" / "opencode").mkdir(parents=True)
        mine = {"mcp": {"servers": {"vidx": {"type": "local", "command": ["/bin/bash", "with-cloud.sh", "vidx", "mcp"]}}}}
        (h / ".config" / "opencode" / "opencode.json").write_text(json.dumps(mine))
        r = {x["harness"]: x for x in init.run(["claude", "codex", "opencode"])["harnesses"]}
        self.assertEqual({k: v["status"] for k, v in r.items()}, {"claude": "already", "codex": "already", "opencode": "already"})
        self.assertFalse(self.calls.exists())
        self.assertIn("tool_timeout_sec is 60 s: set it to 1800", " ".join(r["codex"]["notes"]))
        self.assertEqual(json.loads((h / ".config" / "opencode" / "opencode.json").read_text()), mine)
        self.assertFalse((h / ".claude" / "skills").exists())  # the plugin carries the skill

        warn = {c["name"]: c for c in doctor.harnesses()}
        self.assertIsNone(warn["codex timeout"]["ok"])
        self.assertIn("tool_timeout_sec = 1800", warn["codex timeout"]["fix"])

    def test_what_init_cannot_change_safely_it_says_how_to_do_by_hand(self):
        h = self.home
        (h / ".config" / "opencode").mkdir(parents=True)
        (h / ".config" / "opencode" / "opencode.jsonc").write_text('{ // comments\n "theme": "dark" }\n')
        (h / ".codex").mkdir()
        (h / ".codex" / "config.toml").write_text("this is = = not toml\n")
        (h / ".dsh").mkdir()
        (h / ".dsh" / "cordis.patch.yml").write_text("[{id: llm, config: {}}]\n")
        (h / ".gemini" / "config" / "plugins" / "vidx").mkdir(parents=True)
        (h / ".gemini" / "config" / "plugins" / "vidx" / "plugin.json").write_text('{"name": "someone-else"}')
        before = self.files()
        r = {x["harness"]: x for x in init.run(["opencode", "codex", "dsh", "antigravity"])["harnesses"]}
        self.assertEqual({k: v["status"] for k, v in r.items()}, dict.fromkeys(r, "manual"))
        self.assertIn('"vidx": {"type": "local"', r["opencode"]["notes"][0])
        self.assertIn("- insert:", r["dsh"]["notes"][0])
        self.assertEqual(self.files(), before)

    def test_configs_kept_safe_inline_tables_symlinks_permissions_and_config_homes(self):
        h = self.home
        (h / ".codex").mkdir()
        inline = 'mcp_servers = { other = { command = "other" } }\n'
        (h / ".codex" / "config.toml").write_text(inline)
        r = init.run(["codex"])["harnesses"][0]
        self.assertEqual(r["status"], "manual")  # a table header cannot extend an inline table: Codex would not start
        self.assertEqual((h / ".codex" / "config.toml").read_text(), inline)

        dots = h / "dots"
        dots.mkdir()
        (dots / "config.toml").write_text('[mcp_servers.github.env]\nGITHUB_TOKEN = "x"\n')
        (dots / "config.toml").chmod(0o600)
        (h / ".codex" / "config.toml").unlink()
        (h / ".codex" / "config.toml").symlink_to(dots / "config.toml")
        self.assertEqual(init.run(["codex"])["harnesses"][0]["status"], "added")
        self.assertTrue((h / ".codex" / "config.toml").is_symlink())  # the dotfile itself gets the entry
        self.assertIn("[mcp_servers.vidx]", (dots / "config.toml").read_text())
        self.assertEqual(stat.S_IMODE((dots / "config.toml").stat().st_mode), 0o600)

        cc, xdg = h / "cc", h / "xdg"
        (cc).mkdir()
        (cc / "settings.json").write_text(json.dumps({"enabledPlugins": {"vidx@vidx": True}}))
        (xdg / "opencode").mkdir(parents=True)
        (xdg / "opencode" / "opencode.json").write_text("{}")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(cc), "XDG_CONFIG_HOME": str(xdg)}):
            r = {x["harness"]: x for x in init.run(["claude", "opencode"])["harnesses"]}
        self.assertEqual((r["claude"]["status"], r["opencode"]["status"]), ("already", "added"))
        self.assertIn("vidx", json.loads((xdg / "opencode" / "opencode.json").read_text())["mcp"])  # version unknown
        self.assertFalse((h / ".config" / "opencode").exists())

    def test_an_entry_init_wrote_follows_vidx_and_a_users_own_one_is_reported(self):
        h = self.home
        (h / ".codex").mkdir()
        (h / ".codex" / "config.toml").write_text('[mcp_servers.vidx]\ncommand = "/gone/.venv/bin/vidx"\nargs = ["mcp"]\n'
                                                  'tool_timeout_sec = 1800\n\n[other]\nx = 1\n')
        (h / ".dsh").mkdir()
        (h / ".dsh" / "cordis.patch.yml").write_text(init.DSH_ENTRY.format(command='"/gone/vidx"', args='["mcp"]', ms=1800000))
        (h / ".config" / "opencode").mkdir(parents=True)
        (h / ".config" / "opencode" / "opencode.json").write_text(json.dumps(
            {"mcp": {"servers": {"vidx": {"type": "local", "command": ["/bin/bash", "/gone/with-cloud.sh", "vidx", "mcp"]}}}}))
        plugin = h / ".gemini" / "config" / "plugins" / "vidx"
        plugin.mkdir(parents=True)
        (plugin / "plugin.json").write_text('{"name": "vidx"}')
        mine = {"mcpServers": {"vidx": {"command": "/gone/vidx", "args": ["mcp"], "env": {"VIDX_DATA": "/data"}}}}
        (plugin / "mcp_config.json").write_text(json.dumps(mine))
        cmd = init.server_command()
        r = {x["harness"]: x for x in init.run(["codex", "dsh", "opencode", "antigravity"])["harnesses"]}
        self.assertEqual({k: v["status"] for k, v in r.items()},
                         {"codex": "updated", "dsh": "updated", "opencode": "stale", "antigravity": "updated"})
        codex = tomllib.loads((h / ".codex" / "config.toml").read_text())
        self.assertEqual((codex["mcp_servers"]["vidx"]["command"], codex["other"]["x"]), (cmd[0], 1))
        self.assertIn(f"command: {json.dumps(cmd[0])}", (h / ".dsh" / "cordis.patch.yml").read_text())
        self.assertIn("/gone/with-cloud.sh", (h / ".config" / "opencode" / "opencode.json").read_text())  # the user's wrapper
        self.assertIn("does not exist", " ".join(r["opencode"]["notes"]))
        got = json.loads((plugin / "mcp_config.json").read_text())["mcpServers"]["vidx"]
        self.assertEqual((got["command"], got["env"]), (cmd[0], {"VIDX_DATA": "/data"}))  # the user's env block stays
        self.assertEqual({c["name"]: c["ok"] for c in doctor.harnesses()}.get("harness opencode"), None)

        launch = h / ".config" / "vidx" / "launch"  # made after the first init, as the docs tell dsh users to
        launch.parent.mkdir(parents=True, exist_ok=True)
        launch.write_text('#!/bin/sh\nexec vidx "$@"\n')
        launch.chmod(0o755)
        r = {x["harness"]: x["status"] for x in init.run(["codex", "dsh"])["harnesses"]}
        self.assertEqual(r, {"codex": "updated", "dsh": "updated"})
        self.assertIn(str(launch), (h / ".dsh" / "cordis.patch.yml").read_text())

    def test_claude_keeps_an_entrys_env_and_never_loses_vidx_when_moving_it(self):
        h = self.home
        (h / ".claude.json").write_text(json.dumps({"mcpServers": {"vidx": {
            "type": "stdio", "command": "/gone/vidx", "args": ["mcp"], "env": {"VIDX_GEN_API_KEY": SECRET}}}}))
        r = init.run(["claude"])["harnesses"][0]
        self.assertEqual(r["status"], "manual")  # claude mcp add would drop the env, and init puts no key in a command
        self.assertIn("with your env again", " ".join(r["notes"]))
        self.assertFalse(self.calls.exists())
        self.assertNotIn(SECRET, json.dumps(r))

        (h / ".claude.json").write_text(json.dumps({"mcpServers": {"vidx": {"command": "/gone/vidx", "args": ["mcp"]}}}))
        failed_once = h / "failed-once"
        (h / "bin" / "claude").write_text(f'#!/bin/sh\necho "$@" >> "{self.calls}"\nif [ "$2" = add ] && [ ! -e "{failed_once}" ]; '
                                          f'then touch "{failed_once}"; echo "no network" >&2; exit 1; fi\n')
        r = init.run(["claude"])["harnesses"][0]
        cmd = init.server_command()
        self.assertEqual((r["status"], r["changed"]), ("failed", []))
        self.assertIn("the old entry is back", " ".join(r["notes"]))
        self.assertNotIn("now runs", " ".join(r["notes"]))
        self.assertEqual(self.calls.read_text().splitlines(), [
            "mcp remove --scope user vidx", "mcp add --scope user vidx -- " + " ".join(cmd),
            "mcp add --scope user vidx -- /gone/vidx mcp"])

        self.calls.unlink()
        (h / "bin" / "claude").write_text(f'#!/bin/sh\necho "$@" >> "{self.calls}"\n[ "$2" = remove ] && exit 1\nexit 0\n')
        r = init.run(["claude"])["harnesses"][0]
        self.assertEqual((r["status"], r["changed"]), ("failed", []))
        self.assertIn("still runs /gone/vidx mcp", " ".join(r["notes"]))
        self.assertNotIn("now runs", " ".join(r["notes"]))
        self.assertEqual(self.calls.read_text().splitlines(), ["mcp remove --scope user vidx"])  # no add after it

    def test_claude_moves_an_entry_init_wrote_and_a_dry_run_says_the_same(self):
        (self.home / ".claude.json").write_text(json.dumps(
            {"mcpServers": {"vidx": {"command": "/gone/vidx", "args": ["mcp"], "env": {}}}}))
        cmd = init.server_command()
        dry = init.run(["claude"], dry_run=True)["harnesses"][0]
        self.assertFalse(self.calls.exists())
        real = init.run(["claude"])["harnesses"][0]
        self.assertEqual((dry["status"], real["status"]), ("would update", "updated"))
        self.assertEqual((dry["changed"], dry["notes"]), (real["changed"], real["notes"]))
        self.assertIn(f"it now runs {' '.join(cmd)}", " ".join(real["notes"]))
        self.assertEqual(self.calls.read_text().splitlines(), ["mcp remove --scope user vidx",
                                                               "mcp add --scope user vidx -- " + " ".join(cmd)])

    def test_a_bare_vidx_on_path_is_the_users_own_and_doctor_says_ok(self):
        (self.home / ".claude.json").write_text(json.dumps({"mcpServers": {"vidx": {"command": "vidx", "args": ["mcp"]}}}))
        self.assertFalse(init.ours(["vidx", "mcp"]) or init.ours(["python3", "-m", "vidx", "mcp"]))
        self.assertTrue(init.ours(["/x/.venv/bin/vidx", "mcp"]) and init.ours(["/usr/bin/python3", "-m", "vidx", "mcp"]))
        self.assertEqual(init.run(["claude"])["harnesses"][0]["status"], "already")
        self.assertFalse(self.calls.exists())
        self.assertTrue({c["name"]: c for c in doctor.harnesses()}["harness claude"]["ok"])

        self.assertFalse(init.ours(["/Users/me/scripts/launch", "mcp"]))  # a launch script of the user's own
        self.assertTrue(init.ours([str(self.home / ".config" / "vidx" / "launch"), "mcp"]))
        self.assertEqual([init.short_timeout(x) for x in ({}, {"tool_timeout_sec": 0}, {"tool_timeout_sec": False},
                                                          {"tool_timeout_sec": 1800})],
                         ["60 s", "0 s", "false, not a number of seconds", None])
        venvs = [self.home / v / "bin" / "python" for v in ("old", "new")]  # two venvs share one interpreter
        for v in venvs:
            v.parent.mkdir(parents=True)
            v.symlink_to(sys.executable)
        self.assertTrue(init.stale(init.Plan("x", True), [str(venvs[0]), "-m", "vidx", "mcp"],
                                   [str(venvs[1]), "-m", "vidx", "mcp"]))

        link = self.home / ".local" / "bin" / "vidx"  # uv tool install's symlink to the vidx init would write
        link.parent.mkdir(parents=True)
        link.symlink_to(init.server_command()[0])
        (self.home / ".claude.json").write_text(json.dumps({"mcpServers": {"vidx": {"command": str(link), "args": ["mcp"]}}}))
        self.assertEqual(init.run(["claude"])["harnesses"][0]["status"], "already")
        self.assertFalse(self.calls.exists())

    def test_odd_but_valid_configs_never_stop_init_or_doctor(self):
        h = self.home
        (h / ".codex").mkdir()
        multi = '[mcp_servers.vidx]\ncommand = "/gone/vidx"\nargs = [\n  "mcp",\n]\n'
        (h / ".codex" / "config.toml").write_text(multi)
        (h / ".claude").mkdir()
        (h / ".claude" / "settings.json").write_text(json.dumps({"enabledPlugins": ["vidx@vidx"]}))
        (h / ".dsh").mkdir()
        r = {x["harness"]: x for x in init.run(["claude", "codex", "dsh"])["harnesses"]}
        self.assertEqual({k: v["status"] for k, v in r.items()}, {"claude": "failed", "codex": "manual", "dsh": "added"})
        self.assertIn("AttributeError", r["claude"]["notes"][0])
        self.assertNotIn("now runs", " ".join(r["codex"]["notes"]))
        self.assertEqual((h / ".codex" / "config.toml").read_text(), multi)
        doctor.harnesses()

        (h / ".codex" / "config.toml").write_text('[ mcp_servers.vidx ]  # mine\ncommand = "/gone/vidx"\nargs = ["mcp"]\n')
        r = init.run(["codex"])["harnesses"][0]
        self.assertEqual(r["status"], "updated")
        self.assertEqual(tomllib.loads((h / ".codex" / "config.toml").read_text())["mcp_servers"]["vidx"]["command"],
                         init.server_command()[0])
        dotted = 'mcp_servers.vidx.command = "/gone/vidx"\nmcp_servers.vidx.args = ["mcp"]\n'
        (h / ".codex" / "config.toml").write_text(dotted)
        r = init.run(["codex"])["harnesses"][0]
        self.assertEqual(r["status"], "manual")
        self.assertNotIn("now runs", " ".join(r["notes"]))
        self.assertEqual((h / ".codex" / "config.toml").read_text(), dotted)

        (h / ".codex" / "config.toml").write_text('[mcp_servers.vidx]\ncommand = "/gone/vidx"\nargs = ["mcp"]\n'
                                                  'tool_timeout_sec = "1800"\n')
        r = init.run(["codex"])["harnesses"][0]
        self.assertEqual(r["status"], "updated")
        self.assertIn('tool_timeout_sec is "1800", not a number', " ".join(r["notes"]))
        self.assertIn("codex timeout", {c["name"] for c in doctor.harnesses()})
        (h / ".codex" / "config.toml").write_text('plugins = true\n[mcp_servers]\nvidx = "x"\n')
        self.assertEqual(init.run(["codex"])["harnesses"][0]["status"], "failed")
        doctor.harnesses()
        (h / ".codex" / "config.toml").write_text('mcp_servers = "x"\n')
        self.assertNotEqual(init.run(["codex"])["harnesses"][0]["status"], "added")
        doctor.harnesses()
        (h / ".codex" / "config.toml").write_text('[mcp_servers.vidx]\ncommand = "/gone/vidx"\nargs = ["mcp"]\n'
                                                  'tool_timeout_sec = 00:30:00\n')
        r = init.run(["codex"])["harnesses"][0]
        self.assertEqual(r["status"], "updated")
        self.assertIn('"00:30:00", not a number', " ".join(r["notes"]))
        self.assertIn("codex timeout", {c["name"] for c in doctor.harnesses()})
        oc = h / ".config" / "opencode" / "opencode.json"
        oc.parent.mkdir(parents=True)
        oc.write_text('{"mcp": "x"}')
        self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "manual")
        self.assertEqual(oc.read_text(), '{"mcp": "x"}')

    def test_dsh_counts_only_vidxs_own_row_and_changes_only_it(self):
        import yaml
        patch = self.home / ".dsh" / "cordis.patch.yml"
        patch.parent.mkdir()
        cmd = init.server_command()
        others = ("# - insert:\n#     - id: mcp-vidx\n- insert:\n    - id: mcp-vidx-old\n      name: 'id: mcp-vidx'\n"
                  "    - {name: \"id: mcp-vidx, x\"}\n")
        patch.write_text(others)
        self.assertIsNone(init._dsh_row(others))
        self.assertNotIn("dsh timeout", {c["name"] for c in doctor.harnesses()})
        self.assertEqual(init.run(["dsh"])["harnesses"][0]["status"], "added")
        text = patch.read_text()
        self.assertTrue(text.startswith(others) and init._dsh_row(text)["command"] == cmd[0], text)

        rows = lambda: [r for op in yaml.safe_load(patch.read_text()) for r in op["insert"]]
        for flow in ("- insert:\n    - {id: mcp-vidx, name: x, config: {command: /a/vidx, args: [mcp]}}\n",
                     "- insert:\n    - {\n        id: mcp-vidx,\n        config: {command: /a/vidx, args: [mcp]},\n      }\n"):
            patch.write_text(flow)  # a row in flow style, on one line or several: moved, not added twice
            self.assertIn("dsh timeout", {c["name"] for c in doctor.harnesses()})
            r = init.run(["dsh"])["harnesses"][0]
            self.assertEqual(r["status"], "updated", flow)
            self.assertEqual([(x["id"], x["config"]["command"], x["config"]["args"]) for x in rows()],
                             [("mcp-vidx", cmd[0], cmd[1:])])
            self.assertIn("60 s tool timeout", " ".join(r["notes"]))

        siblings = ("- insert:\n    - id: mcp-vidx\n      config:\n        command: '/gone/vidx'\n        args:\n          - mcp\n"
                    "    - id: mcp-other\n      config:\n        command: other\n        args: [\"x\"]\n"
                    "        toolCallTimeoutMs: 5000\n")
        patch.write_text(siblings)  # the row after vidx's keeps its own command, and its timeout is not vidx's
        self.assertIn("dsh timeout", {c["name"] for c in doctor.harnesses()})
        self.assertEqual(init.run(["dsh"])["harnesses"][0]["status"], "updated")
        self.assertEqual([(x["id"], x["config"]["command"], x["config"]["args"]) for x in rows()],
                         [("mcp-vidx", cmd[0], cmd[1:]), ("mcp-other", "other", ["x"])])

        parked = ("# my patches\n- insert:\n    - id: mcp-vidx\n      config:\n        command: /old/vidx\n        args:\n"
                  "          - mcp\n        # raised for long indexing\n        toolCallTimeoutMs: 1800000\n"
                  "# parked, back after the trip:\n# - insert:\n#     - id: mcp-github\n- id: ui-chat\n  config: {a: 1}\n")
        patch.write_text(parked)  # comments after vidx's args, in its row and past it, stay
        self.assertEqual(init.run(["dsh"])["harnesses"][0]["status"], "updated")
        text = patch.read_text()
        for line in ("# my patches", "# raised for long indexing", "# parked, back after the trip:", "#     - id: mcp-github"):
            self.assertIn(line + "\n", text)
        self.assertEqual(init._dsh_row(text)["command"], cmd[0])

        for before, kept in (("\ufeff# my dsh patches\n# second\n[]\n", ["# my dsh patches", "# second"]),
                             ("[] # add rows here\n", ["# add rows here"]), ("# only a comment", ["# only a comment"])):
            patch.write_text(before)  # adding keeps every comment, a byte-order mark's line too
            self.assertEqual(init.run(["dsh"])["harnesses"][0]["status"], "added", before)
            text = patch.read_text()
            self.assertTrue(all(k in text for k in kept) and init._dsh_row(text)["plain"], text)

        override = ("- insert:\n    - id: mcp-vidx\n      config: {command: /old/vidx, args: [mcp], toolCallTimeoutMs: 1800000}\n"
                    "- id: mcp-vidx\n  config: {command: /dev/vidx, args: [mcp]}\n")
        patch.write_text(override)  # dsh applies the later entry for the id: init does not edit the row it overrides
        r = init.run(["dsh"])["harnesses"][0]
        self.assertEqual(r["status"], "manual")
        self.assertIn("2 entries with id mcp-vidx", r["notes"][0])
        self.assertEqual(patch.read_text(), override)

        lone = "- id: mcp-vidx\n  config: {command: /old/vidx, args: [mcp]}\n"
        patch.write_text(lone)  # an override with no row of vidx's own to apply to: not one init may edit
        self.assertEqual(init.run(["dsh"])["harnesses"][0]["status"], "manual")
        self.assertEqual(patch.read_text(), lone)
        self.assertNotIn("dsh timeout", {c["name"] for c in doctor.harnesses()})

        lines = ["- id: x", "  config:", "    k0: &a0 [1, 1]"] + [f"    k{i}: &a{i} [*a{i - 1}, *a{i - 1}]" for i in range(1, 22)]
        t0 = time.time()  # aliases are walked once each, not once per path to them
        self.assertIsNone(init._dsh_row("\n".join(lines) + "\n"))
        self.assertLess(time.time() - t0, 2)

    def test_a_vidx_whose_path_has_an_emoji_is_written_and_read_whole(self):
        h, emoji = self.home, ["/Users/me/Clips \U0001F3AC/vidx/.venv/bin/vidx", "mcp"]
        (h / ".dsh").mkdir()
        (h / ".codex").mkdir()
        with mock.patch.object(init, "server_command", return_value=emoji):
            r = {x["harness"]: x["status"] for x in init.run(["dsh", "codex"])["harnesses"]}
            self.assertEqual(r, {"dsh": "added", "codex": "added"})
            self.assertEqual(init._dsh_row((h / ".dsh" / "cordis.patch.yml").read_text())["command"], emoji[0])
            self.assertEqual(tomllib.loads((h / ".codex" / "config.toml").read_text())["mcp_servers"]["vidx"]["command"],
                             emoji[0])
            (h / ".dsh" / "cordis.patch.yml").write_text(init.DSH_ENTRY.format(  # as an earlier init escaped it
                command=json.dumps(emoji[0]), args=json.dumps(emoji[1:]), ms=1800000))
            r = init.run(["dsh"])
            self.assertEqual(r["harnesses"][0]["status"], "already")
            init.report(r).encode()
            (h / ".dsh" / "cordis.patch.yml").write_text(init.DSH_ENTRY.format(command='"/old/vidx"', args='["mcp"]', ms=1800000))
            (h / ".codex" / "config.toml").write_text('[mcp_servers.vidx]\ncommand = "/old/vidx"\nargs = ["mcp"]\n')
            r = {x["harness"]: x["status"] for x in init.run(["dsh", "codex"])["harnesses"]}
            self.assertEqual(r, {"dsh": "updated", "codex": "updated"})  # an entry moved to the emoji path reads back whole
            self.assertEqual(init._dsh_row((h / ".dsh" / "cordis.patch.yml").read_text())["command"], emoji[0])
            self.assertEqual(tomllib.loads((h / ".codex" / "config.toml").read_text())["mcp_servers"]["vidx"]["command"],
                             emoji[0])

        for odd in ("a\x7fb", "a\x80b", "a\x85b", "a\u2028b", "a\u2029b"):  # raw, one of TOML and YAML refuses or folds it
            path = [f"/Users/me/{odd}/vidx", "mcp"]
            (h / ".dsh" / "cordis.patch.yml").write_text(init.DSH_ENTRY.format(command='"/old/vidx"', args='["mcp"]', ms=1800000))
            (h / ".codex" / "config.toml").write_text('[mcp_servers.vidx]\ncommand = "/old/vidx"\nargs = ["mcp"]\n')
            with mock.patch.object(init, "server_command", return_value=path):
                r = {x["harness"]: x["status"] for x in init.run(["dsh", "codex"])["harnesses"]}
                self.assertEqual(r, {"dsh": "updated", "codex": "updated"}, repr(odd))
                self.assertEqual(init.run(["dsh", "codex"])["harnesses"][1]["status"], "already", repr(odd))  # moves again
            self.assertEqual(init._dsh_row((h / ".dsh" / "cordis.patch.yml").read_text())["command"], path[0])
            self.assertEqual(tomllib.loads((h / ".codex" / "config.toml").read_text())["mcp_servers"]["vidx"]["command"],
                             path[0])

    def test_opencode_1_gets_servers_directly_under_mcp(self):
        oc = self.home / ".config" / "opencode" / "opencode.json"
        oc.parent.mkdir(parents=True)
        fake = self.home / "bin" / "opencode"
        v1_entry = {"type": "local", "command": init.server_command(), "timeout": 1800000}
        v2_entry = {"type": "local", "command": init.server_command(),
                    "timeout": {"startup": 30000, "catalog": 30000, "execution": 1800000}}
        for version, where, expected in (("0.15.31", ["mcp", "vidx"], v1_entry),
                                         ("1.4.0", ["mcp", "vidx"], v1_entry),
                                         ("2.2.5", ["mcp", "servers", "vidx"], v2_entry)):
            oc.write_text('{"theme": "dark"}')
            fake.write_text(f'#!/bin/sh\necho "opencode v{version}"\n')
            fake.chmod(0o755)
            self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "added")
            got = json.loads(oc.read_text())
            for k in where:
                got = got[k]
            self.assertEqual(got, expected, version)
        oc.write_text(json.dumps({"mcp": {"servers": {"vidx": {"type": "local", "command": init.server_command()}}}}))
        fake.write_text('#!/bin/sh\necho "opencode v1.4.0"\n')
        r = init.run(["opencode"])["harnesses"][0]  # what an earlier init wrote for OpenCode 1, which it does not read
        self.assertEqual(r["status"], "manual")
        self.assertIn("move them up into mcp", r["notes"][0])
        fake.unlink()
        oc.write_text("{}")
        r = init.run(["opencode"])["harnesses"][0]
        self.assertEqual(r["status"], "added")
        self.assertIn("version was not found", " ".join(r["notes"]))
        fake.write_text('#!/bin/sh\necho "opencode v2.2.5"\n')
        fake.chmod(0o755)
        for mine in ({"type": "local", "command": ["/gone/vidx", "mcp"]}, {"type": "local", "command": ["vidx", "mcp"]}):
            oc.write_text(json.dumps({"mcp": {"vidx": mine}}))  # OpenCode 2 still reads OpenCode 1's place: found there
            r = init.run(["opencode"])["harnesses"][0]
            got = json.loads(oc.read_text())["mcp"]
            self.assertEqual((r["status"], list(got)), ("updated" if mine["command"][0] == "/gone/vidx" else "already", ["vidx"]))
        oc.write_text(json.dumps({"mcp": {"servers": {"other": {"type": "local", "command": ["o"]}},
                                          "vidx": {"type": "local", "command": ["/gone/vidx", "mcp"]}}}))
        r = init.run(["opencode"])["harnesses"][0]  # vidx in OpenCode 1's place next to a servers table: moved there
        got = json.loads(oc.read_text())["mcp"]
        self.assertEqual((r["status"], got["vidx"]["command"], sorted(got["servers"])), ("updated", init.server_command(), ["other"]))
        for switch in ({"vidx": {"enabled": False}}, {"vidx": None}, {"servers": {"vidx": {"enabled": True}}}):
            oc.write_text(json.dumps({"mcp": switch}))  # a vidx entry that starts nothing is not a registration
            r = init.run(["opencode"])["harnesses"][0]
            self.assertEqual(r["status"], "manual", switch)
            self.assertEqual(json.loads(oc.read_text()), {"mcp": switch})
        oc.write_text(json.dumps({"mcp": {"vidx": {"type": "remote", "url": "http://localhost:9/mcp"}}}))
        self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "already")  # a remote vidx starts a server

        jc = oc.parent / "opencode.jsonc"  # read after opencode.json, so a vidx there is the one that counts
        old = {"mcp": {"vidx": {"type": "local", "command": ["/old/vidx", "mcp"]}}}
        for theirs, status in (('{ "tools": {"vidx_render": false} }', "updated"),  # names vidx, registers nothing
                               ('{ "mcp": {"vidx": {"enabled": true}} } // a switch', "updated"),
                               ('{ // vidx lives in opencode.json\n "theme": "dark", }', "updated"),
                               ('{ /* mine */ "mcp": {"servers": {"vidx": {"type": "local", "command": %s},},}, }'
                                % json.dumps(init.server_command()), "already"),
                               ('{ "mcp": {"vidx": {"type": "local", "command": ["/old/vidx", "mcp"]}} }', "manual"),
                               ('{ "mcp": {"vidx": ', "manual")):  # not readable, and it names vidx
            oc.write_text(json.dumps(old))
            jc.write_text(theirs)
            (self.home / ".agents" / "skills" / "vidx" / "SKILL.md").unlink(missing_ok=True)
            r = init.run(["opencode"])["harnesses"][0]
            self.assertEqual(r["status"], status, theirs)
            self.assertEqual(jc.read_text(), theirs)
            self.assertTrue((self.home / ".agents" / "skills" / "vidx" / "SKILL.md").exists())
        self.assertEqual(init._jsonc('\ufeff{"a": "x // not a comment, }", "b": [1, 2, /* c */ ], "d": "\\"//", // e\n}'),
                         {"a": "x // not a comment, }", "b": [1, 2], "d": '"//'})
        oc.unlink()  # opencode.jsonc alone: read the same way
        jc.write_text('{ "mcp": {"vidx": {"type": "local", "command": %s}, // mine\n}, }' % json.dumps(init.server_command()))
        self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "already")
        jc.write_text('{ "theme": "dark" }')
        self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "manual")
        jc.unlink()
        fake.write_text('#!/bin/sh\necho "opencode v1.4.0"\n')
        oc.write_text(json.dumps({"mcp": {"other": {"enabled": False}}}))  # a known OpenCode 1 decides, not the shape
        self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "added")
        self.assertEqual(json.loads(oc.read_text())["mcp"]["vidx"], v1_entry)

    def test_a_server_that_writes_to_stdout_fails_doctor(self):
        noisy = self.home / "noisy"
        noisy.write_text(f'#!/bin/sh\necho "loading vidx settings"\nexec "{sys.executable}" -m vidx "$@"\n')
        noisy.chmod(0o755)
        r = doctor.handshake([str(noisy), "mcp"])
        self.assertFalse(r["ok"], r)
        self.assertIn("other than JSON-RPC", r["detail"])

    def test_a_dry_run_writes_nothing(self):
        (self.home / ".dsh").mkdir()
        r = init.run(["claude", "dsh", "generic"], dry_run=True)
        self.assertEqual([x["status"] for x in r["harnesses"]], ["would add", "would add", "would add"])
        self.assertFalse(self.calls.exists())
        self.assertFalse((self.home / ".dsh" / "cordis.patch.yml").exists())
        self.assertFalse((self.home / ".agents").exists())
        with self.assertRaisesRegex(ValueError, "harness: give"):
            init.run(["vscode"])

    def test_timeout_and_multiline_yaml_and_dsh_secrets_checks(self):
        h = self.home
        (h / ".dsh").mkdir()
        (h / ".dsh" / "cordis.patch.yml").write_text(
            "- insert:\n"
            "    - id: mcp-vidx\n"
            "      name: '@deepseek-ai/dsh-mcp-client'\n"
            "      config:\n"
            "        serverName: vidx\n"
            "        transport: stdio\n"
            "        command: /gone/vidx\n"
            "        args:\n"
            "          - mcp\n"
            "        toolCallTimeoutMs: 60000\n"
        )
        (h / ".config" / "opencode").mkdir(parents=True)
        (h / ".config" / "opencode" / "opencode.json").write_text(json.dumps(
            {"mcp": {"servers": {"vidx": {"type": "local", "command": init.server_command()}}}}))
        plugin = h / ".gemini" / "config" / "plugins" / "vidx"
        plugin.mkdir(parents=True)
        (plugin / "plugin.json").write_text('{"name": "vidx"}')
        (plugin / "mcp_config.json").write_text(json.dumps(
            {"mcpServers": {"vidx": {"command": init.server_command()[0], "args": ["mcp"], "timeoutSeconds": 180}}}))

        # Multi-line YAML args is parsed and updated cleanly
        r = init.run(["dsh", "opencode", "antigravity"])
        by_h = {x["harness"]: x for x in r["harnesses"]}
        self.assertEqual(by_h["dsh"]["status"], "updated")
        self.assertIn("60 s", " ".join(by_h["dsh"]["notes"]))
        self.assertIn("not set", " ".join(by_h["opencode"]["notes"]))
        self.assertIn("180 s", " ".join(by_h["antigravity"]["notes"]))

        checks = {c["name"]: c for c in doctor.harnesses()}
        self.assertIsNone(checks["dsh timeout"]["ok"])
        self.assertIsNone(checks["dsh secrets"]["ok"])
        self.assertIsNone(checks["opencode timeout"]["ok"])
        self.assertIsNone(checks["antigravity timeout"]["ok"])

    def test_doctor_starts_the_server_as_a_harness_would_and_reports_each_check(self):
        r = doctor.run()
        by = {c["name"]: c for c in r["checks"]}
        self.assertTrue(by["MCP server"]["ok"], by["MCP server"])
        self.assertRegex(by["MCP server"]["detail"], r"answered with 2[1-4] tools")
        self.assertIn("2025-11-25", by["MCP server"]["detail"])
        self.assertIn("2026-07-28", by["MCP server"]["detail"])
        self.assertTrue(by["ffmpeg"]["ok"] and by["data folder"]["ok"] and by["cache folder"]["ok"])
        self.assertTrue(r["ok"], [c for c in r["checks"] if c["ok"] is False])
        json.dumps(r)
        broken = doctor.handshake([str(self.home / "no-such-vidx"), "mcp"])
        self.assertFalse(broken["ok"])
        self.assertIn("did not answer over MCP", broken["detail"])
        self.assertIn("NOT ready", doctor.report({**r, "ok": False}))


class TestSkill(IsolatedTestCase):

    def test_the_plugins_carry_the_skill_made_from_the_one_in_the_package(self):
        for harness, folder in (("claude", "plugins/claude-code/skills/vidx"),
                                ("codex", "plugins/codex/skills/vidx"),
                                ("generic", "plugins/antigravity/skills/vidx")):
            for rel, expected in skill.bundle(harness, plugin=True).items():
                path = REPO / folder / rel
                self.assertTrue(path.is_file(), f"missing {path}")
                self.assertEqual(path.read_text(), expected,
                                 f"{path} differs: sync with skill.install")
        generic = skill.text()
        self.assertNotIn("$ARGUMENTS", generic)
        self.assertIn("each tool is also a `vidx` command", generic)
        self.assertIn("AGENT_SETUP.md", generic)
        target = skill.install(self.root / "skills")
        self.assertEqual(target, self.root / "skills" / "vidx" / "SKILL.md")
        self.assertEqual(target.read_text(), generic)
        self.assertTrue((self.root / "skills" / "vidx" / "references" / "timelines.md").is_file())

    def test_the_app_keeps_a_model_only_for_the_agent_that_can_run_it(self):
        from vidx.app import App
        app = App()
        for model in ("deepseek-v4-pro", "gemini-3-pro", "anthropic/claude-opus-5-5", "gpt-6.2-sol"):
            app.use_model(model)
        self.assertEqual(app.models, {"claude": "claude-opus-5-5", "codex": "gpt-6.2-sol"})

    def test_whisper_waits_for_whisper_in_any_cache_folder(self):
        from vidx import index
        first = index.asr_lock()
        with mock.patch.dict(os.environ, {"VIDX_CACHE": str(self.root / "elsewhere")}):
            self.assertEqual(index.asr_lock(), first)
        self.assertEqual(first, Path(f"/tmp/vidx-asr-{os.getuid()}.lock"))
        self.assertTrue(sys.executable)
