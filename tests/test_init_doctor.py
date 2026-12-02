"""vidx init, doctor and skill, in a home folder of their own: each harness's config as it would be written, what was
there kept, nothing written twice or with a secret in it, and doctor's checks against a real server."""
import json
import os
import stat
import sys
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
        env = {"HOME": str(self.home), "PATH": f"{self.home / 'bin'}:/usr/bin:/bin", "VIDX_CLOUD_API_KEY": SECRET}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for k in ("CODEX_HOME", "DSH_HOME"):
            os.environ.pop(k, None)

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
        self.assertEqual(oc["mcp"]["servers"]["vidx"], {"type": "local", "command": cmd})
        plugin = h / ".gemini" / "config" / "plugins" / "vidx"
        self.assertEqual(json.loads((plugin / "plugin.json").read_text())["name"], "vidx")
        self.assertEqual(json.loads((plugin / "mcp_config.json").read_text()),
                         {"mcpServers": {"vidx": {"command": cmd[0], "args": ["mcp"], "timeoutSeconds": 1800}}})
        self.assertEqual((plugin / "skills" / "vidx" / "SKILL.md").read_text(), skill.text())
        patch = (h / ".dsh" / "cordis.patch.yml").read_text()
        self.assertTrue(patch.startswith("# my patches\n- insert:\n    - id: mcp-vidx\n"), patch)
        self.assertIn("toolCallTimeoutMs: 1800000", patch)
        self.assertNotIn("[]", patch)
        dsh = next(x for x in r["harnesses"] if x["harness"] == "dsh")
        self.assertIn("VIDX_CLOUD_API_KEY will not reach vidx under dsh", " ".join(dsh["notes"]))
        self.assertEqual((h / ".agents" / "skills" / "vidx" / "SKILL.md").read_text(), skill.text())
        self.assertEqual((h / ".claude" / "skills" / "vidx" / "SKILL.md").read_text(), skill.text())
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

    def test_a_dry_run_writes_nothing(self):
        (self.home / ".dsh").mkdir()
        r = init.run(["claude", "dsh", "generic"], dry_run=True)
        self.assertEqual([x["status"] for x in r["harnesses"]], ["would add", "would add", "would add"])
        self.assertFalse(self.calls.exists())
        self.assertFalse((self.home / ".dsh" / "cordis.patch.yml").exists())
        self.assertFalse((self.home / ".agents").exists())
        with self.assertRaisesRegex(ValueError, "harness: give"):
            init.run(["vscode"])

    def test_doctor_starts_the_server_as_a_harness_would_and_reports_each_check(self):
        r = doctor.run()
        by = {c["name"]: c for c in r["checks"]}
        self.assertTrue(by["MCP server"]["ok"], by["MCP server"])
        self.assertRegex(by["MCP server"]["detail"], r"answered with 2[12] tools")
        self.assertTrue(by["ffmpeg"]["ok"] and by["data folder"]["ok"] and by["cache folder"]["ok"])
        self.assertTrue(r["ok"], [c for c in r["checks"] if c["ok"] is False])
        json.dumps(r)
        broken = doctor.handshake([str(self.home / "no-such-vidx"), "mcp"])
        self.assertFalse(broken["ok"])
        self.assertIn("did not answer over MCP", broken["detail"])
        self.assertIn("NOT ready", doctor.report({**r, "ok": False}))


class TestSkill(IsolatedTestCase):

    def test_the_plugins_carry_the_skill_made_from_the_one_in_the_package(self):
        for harness, path in (("claude", "plugins/claude-code/skills/vidx/SKILL.md"), ("codex", "plugins/codex/skills/vidx/SKILL.md")):
            self.assertEqual((REPO / path).read_text(), skill.text(harness),
                             f"{path} differs: write it again with vidx skill --harness {harness} > {path}")
        generic = skill.text()
        self.assertNotIn("$ARGUMENTS", generic)
        self.assertIn("each tool is also a `vidx` command", generic)
        self.assertIn("AGENT_SETUP.md", generic)
        target = skill.install(self.root / "skills")
        self.assertEqual(target, self.root / "skills" / "vidx" / "SKILL.md")
        self.assertEqual(target.read_text(), generic)

    def test_the_app_keeps_a_model_only_for_the_agent_that_can_run_it(self):
        from vidx.app import App
        app = App()
        for model in ("deepseek-v4-pro", "gemini-3-pro", "anthropic/claude-opus-5-5", "gpt-6.2-sol"):
            app.use_model(model)
        self.assertEqual(app.models, {"claude": "anthropic/claude-opus-5-5", "codex": "gpt-6.2-sol"})

    def test_whisper_waits_for_whisper_in_any_cache_folder(self):
        from vidx import index
        first = index.asr_lock()
        with mock.patch.dict(os.environ, {"VIDX_CACHE": str(self.root / "elsewhere")}):
            self.assertEqual(index.asr_lock(), first)
        self.assertEqual(first, Path(f"/tmp/vidx-asr-{os.getuid()}.lock"))
        self.assertTrue(sys.executable)
