"""framx init, doctor and skill, in a home folder of their own: each harness's config as it would be written, what was
there kept, nothing written twice or with a secret in it, and doctor's checks against a real server."""
import json
import os
import stat
import sys
import time
import tomllib
from pathlib import Path
from unittest import mock

from framx import creative, doctor, init, skill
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
        env = {"HOME": str(self.home), "PATH": f"{self.home / 'bin'}:/usr/bin:/bin", "FRAMX_CLOUD_API_KEY": SECRET,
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

        self.assertEqual(self.calls.read_text().split(), ["mcp", "add", "--scope", "user", "framx", "--", *cmd])
        codex = tomllib.loads((h / ".codex" / "config.toml").read_text())
        self.assertEqual((codex["model"], codex["mcp_servers"]["other"]["command"]), ("gpt-6.2-sol", "other"))
        self.assertEqual({k: codex["mcp_servers"]["framx"][k] for k in ("command", "args", "tool_timeout_sec")},
                         {"command": cmd[0], "args": ["mcp"], "tool_timeout_sec": 1800})
        self.assertIn("FRAMX_GEN_API_KEY", codex["mcp_servers"]["framx"]["env_vars"])  # passed by name
        self.assertIn("HF_HUB_OFFLINE", codex["mcp_servers"]["framx"]["env_vars"])
        oc = json.loads((h / ".config" / "opencode" / "opencode.json").read_text())
        self.assertEqual((oc["theme"], sorted(oc["mcp"]["servers"])), ("dark", ["framx", "other"]))
        self.assertEqual(oc["mcp"]["servers"]["framx"],
                         {"type": "local", "command": cmd, "timeout": {"startup": 30000, "catalog": 30000, "execution": 1800000}})
        plugin = h / ".gemini" / "config" / "plugins" / "framx"
        self.assertEqual(json.loads((plugin / "plugin.json").read_text())["name"], "framx")
        self.assertEqual(json.loads((plugin / "mcp_config.json").read_text()),
                         {"mcpServers": {"framx": {"command": cmd[0], "args": ["mcp"], "timeoutSeconds": 1800}}})
        self.assertEqual((plugin / "skills" / "framx" / "SKILL.md").read_text(), skill.text())
        self.assertTrue((plugin / "skills" / "framx" / "references" / "timelines.md").is_file())
        patch = (h / ".dsh" / "cordis.patch.yml").read_text()
        self.assertTrue(patch.startswith("# my patches\n- insert:\n    - id: mcp-framx\n"), patch)
        self.assertIn("toolCallTimeoutMs: 1800000", patch)
        self.assertNotIn("[]", patch)
        dsh = next(x for x in r["harnesses"] if x["harness"] == "dsh")
        self.assertIn("FRAMX_CLOUD_API_KEY will not reach framx under dsh", " ".join(dsh["notes"]))
        self.assertEqual((h / ".agents" / "skills" / "framx" / "SKILL.md").read_text(), skill.text())
        self.assertEqual((h / ".agents" / "skills" / skill.TASK / "SKILL.md").read_text(), skill.TASK_FILE.read_text())
        self.assertTrue((h / ".agents" / "skills" / "framx" / "references" / "captions.md").is_file())
        self.assertEqual((h / ".claude" / "skills" / "framx" / "SKILL.md").read_text(), skill.text("claude", plugin=False))
        self.assertIn("argument-hint:", (h / ".claude" / "skills" / "framx" / "SKILL.md").read_text())
        for name in ("config.toml", "opencode.json", "cordis.patch.yml"):  # each file copied before it changed
            self.assertEqual(len(list(h.rglob(f"{name}.before-framx-*"))), 1, name)
        self.assertFalse([p for p, t in self.files().items() if SECRET in t])

        before = self.files()
        r = init.run(["codex", "opencode", "antigravity", "dsh", "generic"])
        self.assertEqual({x["harness"]: (x["status"], x["changed"]) for x in r["harnesses"]},
                         {n: ("already", []) for n in ("codex", "opencode", "antigravity", "dsh", "generic")})
        self.assertEqual(self.files(), before)

    def test_codex_can_refresh_discovery_without_replacing_a_plugin_or_custom_launcher(self):
        config = self.home / ".codex" / "config.toml"
        config.parent.mkdir(exist_ok=True)
        text = '[plugins."framx@framx"]\nenabled = true\n'
        config.write_text(text)
        cache = config.parent / "plugins/cache/framx/framx/old/skills"
        legacy = cache / "framx/SKILL.md"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("legacy guide")
        shared = self.home / ".agents" / "skills" / skill.TASK / "SKILL.md"
        check = next(c for c in doctor.harnesses() if c["name"] == "harness codex")
        self.assertIsNone(check["ok"])
        self.assertIn(skill.TASK, check["detail"])
        self.assertFalse(shared.exists())
        first = init.run(["codex"])["harnesses"][0]
        self.assertEqual(first["status"], "updated")
        self.assertEqual(shared.read_bytes(), skill.TASK_FILE.read_bytes())
        self.assertEqual(config.read_text(), text)
        self.assertEqual(legacy.read_text(), "legacy guide")
        again = init.run(["codex"])["harnesses"][0]
        self.assertEqual((again["status"], again["changed"]), ("manual", []))  # the plugin's own copy is still the old one
        self.assertIn("plugin add framx@framx`", " ".join(again["notes"]))
        check = next(c for c in doctor.harnesses() if c["name"] == "harness codex")
        self.assertIsNone(check["ok"])
        self.assertIn("plugin add framx@framx`", check["detail"])

    def test_every_copy_of_the_instructions_that_codex_reads_is_compared(self):
        config = self.home / ".codex" / "config.toml"
        config.parent.mkdir(exist_ok=True)
        config.write_text('[marketplaces.framx]\nsource_type = "git"\n\n[plugins."framx@framx"]\nenabled = true\n')
        cache, shared = config.parent / "plugins/cache/framx/framx/1.2.3/skills", self.home / ".agents" / "skills"
        skill.install(cache, "codex")
        skill.install(shared)
        guide = "framx/references/timelines.md"  # the entry for video requests is the same in both versions
        (shared / guide).write_text("an older guide")
        done = init.run(["codex"])["harnesses"][0]
        self.assertEqual((done["status"], done["changed"]), ("updated", [str(shared / guide)]))
        self.assertEqual((shared / guide).read_text(), skill.reference("timelines"))
        self.assertEqual(init.run(["codex"])["harnesses"][0]["status"], "already")

        (cache / guide).write_text("an older guide")
        left = init.run(["codex"])["harnesses"][0]
        self.assertEqual((left["status"], left["changed"]), ("manual", []))
        self.assertIn("(1.2.3)", " ".join(left["notes"]))
        self.assertIn("plugin marketplace upgrade framx`", " ".join(left["notes"]))
        self.assertEqual((cache / guide).read_text(), "an older guide")  # the cache is Codex's to write

    def test_shell_drift_never_runs_an_unrelated_binary_or_suggests_it_for_setup(self):
        other = self.home / "bin" / "framx"
        other.write_text(f'#!/bin/sh\ntouch "{self.home / "ran"}"\n')
        other.chmod(0o755)
        local = self.home / "Install with spaces" / "bin"
        local.mkdir(parents=True)
        target = local / "framx"
        target.write_text("#!/bin/sh\nexit 0\n")
        target.chmod(0o755)
        (self.home / ".codex").mkdir()
        with mock.patch.object(init.sys, "executable", str(local / "python")):
            report = {c["name"]: c for c in doctor.harnesses()}
            self.assertIsNone(report["shell CLI"]["ok"])
            self.assertIn(str(other), report["shell CLI"]["detail"])
            self.assertIn(f"'{target}' init --harness codex", report["harness codex"]["fix"])
            self.assertIn(f"'{target}' doctor", init.run(["codex"], dry_run=True)["next"])
            self.assertFalse((self.home / "ran").exists())
            other.unlink()
            self.assertIn("No framx", init.shell_cli()[1])
            other.symlink_to(target)
            self.assertEqual(init.shell_cli(), ("framx", ""))

    def test_current_codex_plugin_already_has_both_skills(self):
        config = self.home / ".codex" / "config.toml"
        config.parent.mkdir(exist_ok=True)
        config.write_text('[plugins."framx@local"]\nenabled = true\n')
        skill.install(config.parent / "plugins/cache/local/framx/current/skills", "codex")
        p = init.run(["codex"])["harnesses"][0]
        self.assertEqual(p["status"], "already")
        self.assertFalse(p["changed"])
        self.assertFalse((self.home / ".agents").exists())

    def test_a_registration_already_there_and_the_users_launch_script_are_kept(self):
        h = self.home
        launch = h / ".config" / "framx" / "launch"
        launch.parent.mkdir(parents=True)
        launch.write_text('#!/bin/sh\nexec /somewhere/framx "$@"\n')
        launch.chmod(launch.stat().st_mode | stat.S_IXUSR)
        self.assertEqual(init.server_command(), [str(launch), "mcp"])
        (h / ".claude").mkdir()
        (h / ".claude" / "settings.json").write_text(json.dumps({"enabledPlugins": {"framx@framx": True}}))
        (h / ".codex").mkdir()
        (h / ".codex" / "config.toml").write_text('[mcp_servers.framx]\ncommand = "framx"\ntool_timeout_sec = 60\n')
        (h / ".config" / "opencode").mkdir(parents=True)
        mine = {"mcp": {"servers": {"framx": {"type": "local", "command": ["/bin/bash", "with-cloud.sh", "framx", "mcp"]}}}}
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
        (h / ".gemini" / "config" / "plugins" / "framx").mkdir(parents=True)
        (h / ".gemini" / "config" / "plugins" / "framx" / "plugin.json").write_text('{"name": "someone-else"}')
        before = self.files()
        r = {x["harness"]: x for x in init.run(["opencode", "codex", "dsh", "antigravity"])["harnesses"]}
        self.assertEqual({k: v["status"] for k, v in r.items()}, dict.fromkeys(r, "manual"))
        self.assertIn('"framx": {"type": "local"', r["opencode"]["notes"][0])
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
        self.assertIn("[mcp_servers.framx]", (dots / "config.toml").read_text())
        self.assertEqual(stat.S_IMODE((dots / "config.toml").stat().st_mode), 0o600)

        cc, xdg = h / "cc", h / "xdg"
        (cc).mkdir()
        (cc / "settings.json").write_text(json.dumps({"enabledPlugins": {"framx@framx": True}}))
        (xdg / "opencode").mkdir(parents=True)
        (xdg / "opencode" / "opencode.json").write_text("{}")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(cc), "XDG_CONFIG_HOME": str(xdg)}):
            r = {x["harness"]: x for x in init.run(["claude", "opencode"])["harnesses"]}
        self.assertEqual((r["claude"]["status"], r["opencode"]["status"]), ("already", "added"))
        self.assertIn("framx", json.loads((xdg / "opencode" / "opencode.json").read_text())["mcp"])  # version unknown
        self.assertFalse((h / ".config" / "opencode").exists())

    def test_an_entry_init_wrote_follows_framx_and_a_users_own_one_is_reported(self):
        h = self.home
        (h / ".codex").mkdir()
        (h / ".codex" / "config.toml").write_text('[mcp_servers.framx]\ncommand = "/gone/.venv/bin/framx"\nargs = ["mcp"]\n'
                                                  'tool_timeout_sec = 1800\n\n[other]\nx = 1\n')
        (h / ".dsh").mkdir()
        (h / ".dsh" / "cordis.patch.yml").write_text(init.DSH_ENTRY.format(command='"/gone/framx"', args='["mcp"]', ms=1800000))
        (h / ".config" / "opencode").mkdir(parents=True)
        (h / ".config" / "opencode" / "opencode.json").write_text(json.dumps(
            {"mcp": {"servers": {"framx": {"type": "local", "command": ["/bin/bash", "/gone/with-cloud.sh", "framx", "mcp"]}}}}))
        plugin = h / ".gemini" / "config" / "plugins" / "framx"
        plugin.mkdir(parents=True)
        (plugin / "plugin.json").write_text('{"name": "framx"}')
        mine = {"mcpServers": {"framx": {"command": "/gone/framx", "args": ["mcp"], "env": {"FRAMX_DATA": "/data"}}}}
        (plugin / "mcp_config.json").write_text(json.dumps(mine))
        cmd = init.server_command()
        r = {x["harness"]: x for x in init.run(["codex", "dsh", "opencode", "antigravity"])["harnesses"]}
        self.assertEqual({k: v["status"] for k, v in r.items()},
                         {"codex": "updated", "dsh": "updated", "opencode": "stale", "antigravity": "updated"})
        codex = tomllib.loads((h / ".codex" / "config.toml").read_text())
        self.assertEqual((codex["mcp_servers"]["framx"]["command"], codex["other"]["x"]), (cmd[0], 1))
        self.assertIn(f"command: {json.dumps(cmd[0])}", (h / ".dsh" / "cordis.patch.yml").read_text())
        self.assertIn("/gone/with-cloud.sh", (h / ".config" / "opencode" / "opencode.json").read_text())  # the user's wrapper
        self.assertIn("does not exist", " ".join(r["opencode"]["notes"]))
        got = json.loads((plugin / "mcp_config.json").read_text())["mcpServers"]["framx"]
        self.assertEqual((got["command"], got["env"]), (cmd[0], {"FRAMX_DATA": "/data"}))  # the user's env block stays
        self.assertEqual({c["name"]: c["ok"] for c in doctor.harnesses()}.get("harness opencode"), None)

        launch = h / ".config" / "framx" / "launch"  # made after the first init, as the docs tell dsh users to
        launch.parent.mkdir(parents=True, exist_ok=True)
        launch.write_text('#!/bin/sh\nexec framx "$@"\n')
        launch.chmod(0o755)
        r = {x["harness"]: x["status"] for x in init.run(["codex", "dsh"])["harnesses"]}
        self.assertEqual(r, {"codex": "updated", "dsh": "updated"})
        self.assertIn(str(launch), (h / ".dsh" / "cordis.patch.yml").read_text())

    def test_claude_keeps_an_entrys_env_and_never_loses_framx_when_moving_it(self):
        h = self.home
        (h / ".claude.json").write_text(json.dumps({"mcpServers": {"framx": {
            "type": "stdio", "command": "/gone/framx", "args": ["mcp"], "env": {"FRAMX_GEN_API_KEY": SECRET}}}}))
        r = init.run(["claude"])["harnesses"][0]
        self.assertEqual(r["status"], "manual")  # claude mcp add would drop the env, and init puts no key in a command
        self.assertIn("with your env again", " ".join(r["notes"]))
        self.assertFalse(self.calls.exists())
        self.assertNotIn(SECRET, json.dumps(r))

        (h / ".claude.json").write_text(json.dumps({"mcpServers": {"framx": {"command": "/gone/framx", "args": ["mcp"]}}}))
        failed_once = h / "failed-once"
        (h / "bin" / "claude").write_text(f'#!/bin/sh\necho "$@" >> "{self.calls}"\nif [ "$2" = add ] && [ ! -e "{failed_once}" ]; '
                                          f'then touch "{failed_once}"; echo "no network" >&2; exit 1; fi\n')
        r = init.run(["claude"])["harnesses"][0]
        cmd = init.server_command()
        self.assertEqual((r["status"], r["changed"]), ("failed", []))
        self.assertIn("the old entry is back", " ".join(r["notes"]))
        self.assertNotIn("now runs", " ".join(r["notes"]))
        self.assertEqual(self.calls.read_text().splitlines(), [
            "mcp remove --scope user framx", "mcp add --scope user framx -- " + " ".join(cmd),
            "mcp add --scope user framx -- /gone/framx mcp"])

        self.calls.unlink()
        (h / "bin" / "claude").write_text(f'#!/bin/sh\necho "$@" >> "{self.calls}"\n[ "$2" = remove ] && exit 1\nexit 0\n')
        r = init.run(["claude"])["harnesses"][0]
        self.assertEqual((r["status"], r["changed"]), ("failed", []))
        self.assertIn("still runs /gone/framx mcp", " ".join(r["notes"]))
        self.assertNotIn("now runs", " ".join(r["notes"]))
        self.assertEqual(self.calls.read_text().splitlines(), ["mcp remove --scope user framx"])  # no add after it

    def test_claude_moves_an_entry_init_wrote_and_a_dry_run_says_the_same(self):
        (self.home / ".claude.json").write_text(json.dumps(
            {"mcpServers": {"framx": {"command": "/gone/framx", "args": ["mcp"], "env": {}}}}))
        cmd = init.server_command()
        dry = init.run(["claude"], dry_run=True)["harnesses"][0]
        self.assertFalse(self.calls.exists())
        real = init.run(["claude"])["harnesses"][0]
        self.assertEqual((dry["status"], real["status"]), ("would update", "updated"))
        self.assertEqual((dry["changed"], dry["notes"]), (real["changed"], real["notes"]))
        self.assertIn(f"it now runs {' '.join(cmd)}", " ".join(real["notes"]))
        self.assertEqual(self.calls.read_text().splitlines(), ["mcp remove --scope user framx",
                                                               "mcp add --scope user framx -- " + " ".join(cmd)])

    def test_a_bare_framx_on_path_is_the_users_own_and_doctor_says_ok(self):
        (self.home / ".claude.json").write_text(json.dumps({"mcpServers": {"framx": {"command": "framx", "args": ["mcp"]}}}))
        self.assertFalse(init.ours(["framx", "mcp"]) or init.ours(["python3", "-m", "framx", "mcp"]))
        self.assertTrue(init.ours(["/x/.venv/bin/framx", "mcp"]) and init.ours(["/usr/bin/python3", "-m", "framx", "mcp"]))
        self.assertEqual(init.run(["claude"])["harnesses"][0]["status"], "already")
        self.assertFalse(self.calls.exists())
        self.assertTrue({c["name"]: c for c in doctor.harnesses()}["harness claude"]["ok"])

        self.assertFalse(init.ours(["/Users/me/scripts/launch", "mcp"]))  # a launch script of the user's own
        self.assertTrue(init.ours([str(self.home / ".config" / "framx" / "launch"), "mcp"]))
        self.assertEqual([init.short_timeout(x) for x in ({}, {"tool_timeout_sec": 0}, {"tool_timeout_sec": False},
                                                          {"tool_timeout_sec": 1800})],
                         ["60 s", "0 s", "false, not a number of seconds", None])
        venvs = [self.home / v / "bin" / "python" for v in ("old", "new")]  # two venvs share one interpreter
        for v in venvs:
            v.parent.mkdir(parents=True)
            v.symlink_to(sys.executable)
        self.assertTrue(init.stale(init.Plan("x", True), [str(venvs[0]), "-m", "framx", "mcp"],
                                   [str(venvs[1]), "-m", "framx", "mcp"]))

        link = self.home / ".local" / "bin" / "framx"  # uv tool install's symlink to the framx init would write
        link.parent.mkdir(parents=True)
        link.symlink_to(init.server_command()[0])
        (self.home / ".claude.json").write_text(json.dumps({"mcpServers": {"framx": {"command": str(link), "args": ["mcp"]}}}))
        self.assertEqual(init.run(["claude"])["harnesses"][0]["status"], "already")
        self.assertFalse(self.calls.exists())

    def test_init_again_adds_the_settings_that_a_newer_framx_reads(self):
        """Codex passes on only the variables in this list. setup.md asks to run init again after an update."""
        config = self.home / ".codex" / "config.toml"
        config.parent.mkdir()
        cmd = init.server_command()[0]

        def entry(command, names):
            return (f'[mcp_servers.framx]\ncommand = "{command}"\nargs = ["mcp"]\ntool_timeout_sec = 1800\n'
                    f'env_vars = {names}\n\n[mcp_servers.other]\ncommand = "other"\n')
        old = ('["HOME", "PATH", "FRAMX_DATA", "FRAMX_CACHE", "FRAMX_NO_BROWSER", "FRAMX_CLOUD_BASE_URL", "FRAMX_CLOUD_API_KEY", '
               '"FRAMX_CLOUD_MODEL", "FRAMX_CLOUD_EXTRA", "FRAMX_GEN_API_KEY", "FRAMX_GEN_BASE_URL", "FRAMX_GEN_IMAGE_MODEL", '
               '"FRAMX_GEN_VIDEO_MODEL", "FRAMX_GEN_LIMIT", "FRAMX_GEN_EXTRA"]')  # as 0.3.1 to 0.9.2 wrote it
        for command in (cmd, "/gone/framx"):
            config.write_text(entry(command, old))
            self.assertEqual(init.run(["codex"])["harnesses"][0]["status"], "updated")
            self.assertEqual(config.read_text(), entry(cmd, json.dumps(init.ENV_NAMES)))
        self.assertLess({"FRAMX_GEN_PROVIDER", "FRAMX_VOICE_PROVIDER", "HF_HUB_OFFLINE", "FRAMX_USAGE_LOG"}, set(init.ENV_NAMES))
        for mine in (entry(cmd, '["PATH", "FRAMX_GEN_API_KEY"]'), entry("/my/own/start-framx", old)):
            config.write_text(mine)
            init.run(["codex"])
            self.assertEqual(config.read_text(), mine)

    def test_odd_but_valid_configs_never_stop_init_or_doctor(self):
        h = self.home
        (h / ".codex").mkdir()
        multi = '[mcp_servers.framx]\ncommand = "/gone/framx"\nargs = [\n  "mcp",\n]\n'
        (h / ".codex" / "config.toml").write_text(multi)
        (h / ".claude").mkdir()
        (h / ".claude" / "settings.json").write_text(json.dumps({"enabledPlugins": ["framx@framx"]}))
        (h / ".dsh").mkdir()
        r = {x["harness"]: x for x in init.run(["claude", "codex", "dsh"])["harnesses"]}
        self.assertEqual({k: v["status"] for k, v in r.items()}, {"claude": "failed", "codex": "manual", "dsh": "added"})
        self.assertIn("AttributeError", r["claude"]["notes"][0])
        self.assertNotIn("now runs", " ".join(r["codex"]["notes"]))
        self.assertEqual((h / ".codex" / "config.toml").read_text(), multi)
        doctor.harnesses()

        (h / ".codex" / "config.toml").write_text('[ mcp_servers.framx ]  # mine\ncommand = "/gone/framx"\nargs = ["mcp"]\n')
        r = init.run(["codex"])["harnesses"][0]
        self.assertEqual(r["status"], "updated")
        self.assertEqual(tomllib.loads((h / ".codex" / "config.toml").read_text())["mcp_servers"]["framx"]["command"],
                         init.server_command()[0])
        dotted = 'mcp_servers.framx.command = "/gone/framx"\nmcp_servers.framx.args = ["mcp"]\n'
        (h / ".codex" / "config.toml").write_text(dotted)
        r = init.run(["codex"])["harnesses"][0]
        self.assertEqual(r["status"], "manual")
        self.assertNotIn("now runs", " ".join(r["notes"]))
        self.assertEqual((h / ".codex" / "config.toml").read_text(), dotted)

        (h / ".codex" / "config.toml").write_text('[mcp_servers.framx]\ncommand = "/gone/framx"\nargs = ["mcp"]\n'
                                                  'tool_timeout_sec = "1800"\n')
        r = init.run(["codex"])["harnesses"][0]
        self.assertEqual(r["status"], "updated")
        self.assertIn('tool_timeout_sec is "1800", not a number', " ".join(r["notes"]))
        self.assertIn("codex timeout", {c["name"] for c in doctor.harnesses()})
        (h / ".codex" / "config.toml").write_text('plugins = true\n[mcp_servers]\nframx = "x"\n')
        self.assertEqual(init.run(["codex"])["harnesses"][0]["status"], "failed")
        doctor.harnesses()
        (h / ".codex" / "config.toml").write_text('mcp_servers = "x"\n')
        self.assertNotEqual(init.run(["codex"])["harnesses"][0]["status"], "added")
        doctor.harnesses()
        (h / ".codex" / "config.toml").write_text('[mcp_servers.framx]\ncommand = "/gone/framx"\nargs = ["mcp"]\n'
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

    def test_dsh_counts_only_framxs_own_row_and_changes_only_it(self):
        import yaml
        patch = self.home / ".dsh" / "cordis.patch.yml"
        patch.parent.mkdir()
        cmd = init.server_command()
        others = ("# - insert:\n#     - id: mcp-framx\n- insert:\n    - id: mcp-framx-old\n      name: 'id: mcp-framx'\n"
                  "    - {name: \"id: mcp-framx, x\"}\n")
        patch.write_text(others)
        self.assertIsNone(init._dsh_row(others))
        self.assertNotIn("dsh timeout", {c["name"] for c in doctor.harnesses()})
        self.assertEqual(init.run(["dsh"])["harnesses"][0]["status"], "added")
        text = patch.read_text()
        self.assertTrue(text.startswith(others) and init._dsh_row(text)["command"] == cmd[0], text)

        rows = lambda: [r for op in yaml.safe_load(patch.read_text()) for r in op["insert"]]
        for flow in ("- insert:\n    - {id: mcp-framx, name: x, config: {command: /a/framx, args: [mcp]}}\n",
                     "- insert:\n    - {\n        id: mcp-framx,\n        config: {command: /a/framx, args: [mcp]},\n      }\n"):
            patch.write_text(flow)  # a row in flow style, on one line or several: moved, not added twice
            self.assertIn("dsh timeout", {c["name"] for c in doctor.harnesses()})
            r = init.run(["dsh"])["harnesses"][0]
            self.assertEqual(r["status"], "updated", flow)
            self.assertEqual([(x["id"], x["config"]["command"], x["config"]["args"]) for x in rows()],
                             [("mcp-framx", cmd[0], cmd[1:])])
            self.assertIn("60 s tool timeout", " ".join(r["notes"]))

        siblings = ("- insert:\n    - id: mcp-framx\n      config:\n        command: '/gone/framx'\n        args:\n          - mcp\n"
                    "    - id: mcp-other\n      config:\n        command: other\n        args: [\"x\"]\n"
                    "        toolCallTimeoutMs: 5000\n")
        patch.write_text(siblings)  # the row after framx's keeps its own command, and its timeout is not framx's
        self.assertIn("dsh timeout", {c["name"] for c in doctor.harnesses()})
        self.assertEqual(init.run(["dsh"])["harnesses"][0]["status"], "updated")
        self.assertEqual([(x["id"], x["config"]["command"], x["config"]["args"]) for x in rows()],
                         [("mcp-framx", cmd[0], cmd[1:]), ("mcp-other", "other", ["x"])])

        parked = ("# my patches\n- insert:\n    - id: mcp-framx\n      config:\n        command: /old/framx\n        args:\n"
                  "          - mcp\n        # raised for long indexing\n        toolCallTimeoutMs: 1800000\n"
                  "# parked, back after the trip:\n# - insert:\n#     - id: mcp-github\n- id: ui-chat\n  config: {a: 1}\n")
        patch.write_text(parked)  # comments after framx's args, in its row and past it, stay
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

        override = ("- insert:\n    - id: mcp-framx\n      config: {command: /old/framx, args: [mcp], toolCallTimeoutMs: 1800000}\n"
                    "- id: mcp-framx\n  config: {command: /dev/framx, args: [mcp]}\n")
        patch.write_text(override)  # dsh applies the later entry for the id: init does not edit the row it overrides
        r = init.run(["dsh"])["harnesses"][0]
        self.assertEqual(r["status"], "manual")
        self.assertIn("2 entries with id mcp-framx", r["notes"][0])
        self.assertEqual(patch.read_text(), override)

        lone = "- id: mcp-framx\n  config: {command: /old/framx, args: [mcp]}\n"
        patch.write_text(lone)  # an override with no row of framx's own to apply to: not one init may edit
        self.assertEqual(init.run(["dsh"])["harnesses"][0]["status"], "manual")
        self.assertEqual(patch.read_text(), lone)
        self.assertNotIn("dsh timeout", {c["name"] for c in doctor.harnesses()})

        lines = ["- id: x", "  config:", "    k0: &a0 [1, 1]"] + [f"    k{i}: &a{i} [*a{i - 1}, *a{i - 1}]" for i in range(1, 22)]
        t0 = time.time()  # aliases are walked once each, not once per path to them
        self.assertIsNone(init._dsh_row("\n".join(lines) + "\n"))
        self.assertLess(time.time() - t0, 2)

    def test_a_framx_whose_path_has_an_emoji_is_written_and_read_whole(self):
        h, emoji = self.home, ["/Users/me/Clips \U0001F3AC/framx/.venv/bin/framx", "mcp"]
        (h / ".dsh").mkdir()
        (h / ".codex").mkdir()
        with mock.patch.object(init, "server_command", return_value=emoji):
            r = {x["harness"]: x["status"] for x in init.run(["dsh", "codex"])["harnesses"]}
            self.assertEqual(r, {"dsh": "added", "codex": "added"})
            self.assertEqual(init._dsh_row((h / ".dsh" / "cordis.patch.yml").read_text())["command"], emoji[0])
            self.assertEqual(tomllib.loads((h / ".codex" / "config.toml").read_text())["mcp_servers"]["framx"]["command"],
                             emoji[0])
            (h / ".dsh" / "cordis.patch.yml").write_text(init.DSH_ENTRY.format(  # as an earlier init escaped it
                command=json.dumps(emoji[0]), args=json.dumps(emoji[1:]), ms=1800000))
            r = init.run(["dsh"])
            self.assertEqual(r["harnesses"][0]["status"], "already")
            init.report(r).encode()
            (h / ".dsh" / "cordis.patch.yml").write_text(init.DSH_ENTRY.format(command='"/old/framx"', args='["mcp"]', ms=1800000))
            (h / ".codex" / "config.toml").write_text('[mcp_servers.framx]\ncommand = "/old/framx"\nargs = ["mcp"]\n')
            r = {x["harness"]: x["status"] for x in init.run(["dsh", "codex"])["harnesses"]}
            self.assertEqual(r, {"dsh": "updated", "codex": "updated"})  # an entry moved to the emoji path reads back whole
            self.assertEqual(init._dsh_row((h / ".dsh" / "cordis.patch.yml").read_text())["command"], emoji[0])
            self.assertEqual(tomllib.loads((h / ".codex" / "config.toml").read_text())["mcp_servers"]["framx"]["command"],
                             emoji[0])

        for odd in ("a\x7fb", "a\x80b", "a\x85b", "a\u2028b", "a\u2029b"):  # raw, one of TOML and YAML refuses or folds it
            path = [f"/Users/me/{odd}/framx", "mcp"]
            (h / ".dsh" / "cordis.patch.yml").write_text(init.DSH_ENTRY.format(command='"/old/framx"', args='["mcp"]', ms=1800000))
            (h / ".codex" / "config.toml").write_text('[mcp_servers.framx]\ncommand = "/old/framx"\nargs = ["mcp"]\n')
            with mock.patch.object(init, "server_command", return_value=path):
                r = {x["harness"]: x["status"] for x in init.run(["dsh", "codex"])["harnesses"]}
                self.assertEqual(r, {"dsh": "updated", "codex": "updated"}, repr(odd))
                self.assertEqual(init.run(["dsh", "codex"])["harnesses"][1]["status"], "already", repr(odd))  # moves again
            self.assertEqual(init._dsh_row((h / ".dsh" / "cordis.patch.yml").read_text())["command"], path[0])
            self.assertEqual(tomllib.loads((h / ".codex" / "config.toml").read_text())["mcp_servers"]["framx"]["command"],
                             path[0])

    def test_opencode_1_gets_servers_directly_under_mcp(self):
        oc = self.home / ".config" / "opencode" / "opencode.json"
        oc.parent.mkdir(parents=True)
        fake = self.home / "bin" / "opencode"
        v1_entry = {"type": "local", "command": init.server_command(), "timeout": 1800000}
        v2_entry = {"type": "local", "command": init.server_command(),
                    "timeout": {"startup": 30000, "catalog": 30000, "execution": 1800000}}
        for version, where, expected in (("0.15.31", ["mcp", "framx"], v1_entry),
                                         ("1.4.0", ["mcp", "framx"], v1_entry),
                                         ("2.2.5", ["mcp", "servers", "framx"], v2_entry)):
            oc.write_text('{"theme": "dark"}')
            fake.write_text(f'#!/bin/sh\necho "opencode v{version}"\n')
            fake.chmod(0o755)
            self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "added")
            got = json.loads(oc.read_text())
            for k in where:
                got = got[k]
            self.assertEqual(got, expected, version)
        oc.write_text(json.dumps({"mcp": {"servers": {"framx": {"type": "local", "command": init.server_command()}}}}))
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
        for mine in ({"type": "local", "command": ["/gone/framx", "mcp"]}, {"type": "local", "command": ["framx", "mcp"]}):
            oc.write_text(json.dumps({"mcp": {"framx": mine}}))  # OpenCode 2 still reads OpenCode 1's place: found there
            r = init.run(["opencode"])["harnesses"][0]
            got = json.loads(oc.read_text())["mcp"]
            self.assertEqual((r["status"], list(got)), ("updated" if mine["command"][0] == "/gone/framx" else "already", ["framx"]))
        oc.write_text(json.dumps({"mcp": {"servers": {"other": {"type": "local", "command": ["o"]}},
                                          "framx": {"type": "local", "command": ["/gone/framx", "mcp"]}}}))
        r = init.run(["opencode"])["harnesses"][0]  # framx in OpenCode 1's place next to a servers table: moved there
        got = json.loads(oc.read_text())["mcp"]
        self.assertEqual((r["status"], got["framx"]["command"], sorted(got["servers"])), ("updated", init.server_command(), ["other"]))
        for switch in ({"framx": {"enabled": False}}, {"framx": None}, {"servers": {"framx": {"enabled": True}}}):
            oc.write_text(json.dumps({"mcp": switch}))  # a framx entry that starts nothing is not a registration
            r = init.run(["opencode"])["harnesses"][0]
            self.assertEqual(r["status"], "manual", switch)
            self.assertEqual(json.loads(oc.read_text()), {"mcp": switch})
        oc.write_text(json.dumps({"mcp": {"framx": {"type": "remote", "url": "http://localhost:9/mcp"}}}))
        self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "already")  # a remote framx starts a server

        jc = oc.parent / "opencode.jsonc"  # read after opencode.json, so a framx there is the one that counts
        old = {"mcp": {"framx": {"type": "local", "command": ["/old/framx", "mcp"]}}}
        for theirs, status in (('{ "tools": {"framx_render": false} }', "updated"),  # names framx, registers nothing
                               ('{ "mcp": {"framx": {"enabled": true}} } // a switch', "updated"),
                               ('{ // framx lives in opencode.json\n "theme": "dark", }', "updated"),
                               ('{ /* mine */ "mcp": {"servers": {"framx": {"type": "local", "command": %s},},}, }'
                                % json.dumps(init.server_command()), "already"),
                               ('{ "mcp": {"framx": {"type": "local", "command": ["/old/framx", "mcp"]}} }', "manual"),
                               ('{ "mcp": {"framx": ', "manual")):  # not readable, and it names framx
            oc.write_text(json.dumps(old))
            jc.write_text(theirs)
            (self.home / ".agents" / "skills" / "framx" / "SKILL.md").unlink(missing_ok=True)
            r = init.run(["opencode"])["harnesses"][0]
            self.assertEqual(r["status"], status, theirs)
            self.assertEqual(jc.read_text(), theirs)
            self.assertTrue((self.home / ".agents" / "skills" / "framx" / "SKILL.md").exists())
        self.assertEqual(init._jsonc('\ufeff{"a": "x // not a comment, }", "b": [1, 2, /* c */ ], "d": "\\"//", // e\n}'),
                         {"a": "x // not a comment, }", "b": [1, 2], "d": '"//'})
        oc.unlink()  # opencode.jsonc alone: read the same way
        jc.write_text('{ "mcp": {"framx": {"type": "local", "command": %s}, // mine\n}, }' % json.dumps(init.server_command()))
        self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "already")
        jc.write_text('{ "theme": "dark" }')
        self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "manual")
        jc.unlink()
        fake.write_text('#!/bin/sh\necho "opencode v1.4.0"\n')
        oc.write_text(json.dumps({"mcp": {"other": {"enabled": False}}}))  # a known OpenCode 1 decides, not the shape
        self.assertEqual(init.run(["opencode"])["harnesses"][0]["status"], "added")
        self.assertEqual(json.loads(oc.read_text())["mcp"]["framx"], v1_entry)

    def test_a_server_that_writes_to_stdout_fails_doctor(self):
        noisy = self.home / "noisy"
        noisy.write_text(f'#!/bin/sh\necho "loading framx settings"\nexec "{sys.executable}" -m framx "$@"\n')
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
            "    - id: mcp-framx\n"
            "      name: '@deepseek-ai/dsh-mcp-client'\n"
            "      config:\n"
            "        serverName: framx\n"
            "        transport: stdio\n"
            "        command: /gone/framx\n"
            "        args:\n"
            "          - mcp\n"
            "        toolCallTimeoutMs: 60000\n"
        )
        (h / ".config" / "opencode").mkdir(parents=True)
        (h / ".config" / "opencode" / "opencode.json").write_text(json.dumps(
            {"mcp": {"servers": {"framx": {"type": "local", "command": init.server_command()}}}}))
        plugin = h / ".gemini" / "config" / "plugins" / "framx"
        plugin.mkdir(parents=True)
        (plugin / "plugin.json").write_text('{"name": "framx"}')
        (plugin / "mcp_config.json").write_text(json.dumps(
            {"mcpServers": {"framx": {"command": init.server_command()[0], "args": ["mcp"], "timeoutSeconds": 180}}}))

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

    def test_sound_graphics_discovery_includes_the_editable_audio_timeline(self):
        for brief in ("audio-reactive graphic", "做一条音乐律动短片", "生成声波", "music visualizer"):
            items = creative.discover(brief, examples=False)["tools"]
            tool = next(item for item in items if item["name"] == "edit_video")
            self.assertIn('sync="mix"', tool["check"])
            self.assertIn("timeline.audio", tool["check"])
            self.assertIn("replace_text", tool["check"])

    def test_optional_shot_example_is_local_relevant_and_can_be_skipped(self):
        for brief, expected in (("巴黎街景", "paris/README.md"), ("product commercial", "mono.py"),
                                ("录屏操作演示", "cuts.py")):
            result = creative.discover(brief)
            example = result["example"]
            self.assertIn(expected, example["source"])
            self.assertIn(example["check"], creative.report(result, compact=True))
            self.assertIn(example["idea"], creative.report(result))
        for brief in ("", "comparison of two captions", "correct a name", "巴黎街景，不要参考", "Paris without examples"):
            self.assertNotIn("example", creative.discover(brief))
        skip = creative.report(creative.discover("cinematic Paris street", examples=False))
        self.assertNotIn("Optional example", skip)
        self.assertNotIn("video-prompts", skip)
        self.assertIn("Blender", skip)

    def test_creative_discovery_does_not_launch_tools_or_affect_readiness(self):
        binary = self.home / "My Blender"
        binary.write_text(f"#!/bin/sh\ntouch '{self.home}/ran'\n")
        with mock.patch.dict(os.environ, FRAMX_BLENDER=str(binary), FRAMX_HYTHON=str(self.home / "missing")):
            ordinary = doctor.run(live=False)
            self.assertNotIn("creative", ordinary)
            result = doctor.run(live=False, creative=True)
            self.assertEqual(result["ok"], ordinary["ok"])
            tools = {t["name"]: t for t in result["creative"]["tools"]}
            self.assertEqual(tools["Blender"]["status"], "blocked")
            self.assertEqual(tools["Houdini"]["status"], "missing")
            binary.chmod(0o755)
            report = doctor.report(doctor.run(live=False, creative=True))
            self.assertIn("[available] " + str(binary), report)
            self.assertFalse((self.home / "ran").exists())

    def test_doctor_starts_the_server_as_a_harness_would_and_reports_each_check(self):
        r = doctor.run()
        by = {c["name"]: c for c in r["checks"]}
        self.assertTrue(by["MCP server"]["ok"], by["MCP server"])
        self.assertRegex(by["MCP server"]["detail"], r"answered with (9|10) tools")
        self.assertIn("prepare_edit and edit_video", by["MCP server"]["detail"])
        self.assertEqual(r["chat_editing"]["available"], ["prepare_edit", "edit_video", "deliver_versions"])
        self.assertEqual(r["chat_editing"]["missing"], [])
        self.assertIn("new chat", doctor.report(r))
        self.assertIn("2025-11-25", by["MCP server"]["detail"])
        self.assertIn("2026-07-28", by["MCP server"]["detail"])
        self.assertTrue(by["ffmpeg"]["ok"] and by["data folder"]["ok"] and by["cache folder"]["ok"])
        self.assertTrue(r["ok"], [c for c in r["checks"] if c["ok"] is False])
        json.dumps(r)
        broken = doctor.handshake([str(self.home / "no-such-framx"), "mcp"])
        self.assertFalse(broken["ok"])
        self.assertIn("did not answer over MCP", broken["detail"])
        self.assertIn("NOT ready", doctor.report({**r, "ok": False}))


class TestSkill(IsolatedTestCase):

    def test_the_plugins_carry_the_skill_made_from_the_one_in_the_package(self):
        for harness, folder in (("claude", "plugins/claude-code/skills/framx"),
                                ("codex", "plugins/codex/skills/framx"),
                                ("generic", "plugins/antigravity/skills/framx")):
            for rel, expected in skill.installation(harness, plugin=True).items():
                path = (REPO / folder).parent / rel
                self.assertTrue(path.is_file(), f"missing {path}")
                self.assertEqual(path.read_text(), expected,
                                 f"{path} differs: sync with skill.install")
        generic = skill.text()
        self.assertNotIn("$ARGUMENTS", generic)
        self.assertIn("each tool is also a `framx` command", generic)
        self.assertIn("AGENT_SETUP.md", generic)
        target = skill.install(self.root / "skills")
        self.assertEqual(target, self.root / "skills" / "framx" / "SKILL.md")
        self.assertEqual(target.read_text(), generic)
        self.assertTrue((self.root / "skills" / "framx" / "references" / "timelines.md").is_file())

    def test_a_plugin_that_names_variables_names_all_that_init_does(self):
        """Codex passes on only these. With a key but no provider, the key would go to another company's server."""
        configs = sorted((REPO / "plugins").glob("*/*mcp*.json"))
        self.assertEqual([p.parent.name for p in configs], ["antigravity", "claude-code", "codex"])
        named = {p.parent.name: names for p in configs
                 if (names := json.loads(p.read_text())["mcpServers"]["framx"].get("env_vars"))}
        self.assertEqual(named, {"codex": init.ENV_NAMES})

    def test_the_app_keeps_a_model_only_for_the_agent_that_can_run_it(self):
        from framx.app import App
        app = App()
        for model in ("deepseek-v4-pro", "gemini-3-pro", "anthropic/claude-opus-5-5", "gpt-6.2-sol"):
            app.use_model(model)
        self.assertEqual(app.models, {"claude": "claude-opus-5-5", "codex": "gpt-6.2-sol"})

    def test_whisper_waits_for_whisper_in_any_cache_folder(self):
        from framx import index
        first = index.asr_lock()
        with mock.patch.dict(os.environ, {"FRAMX_CACHE": str(self.root / "elsewhere")}):
            self.assertEqual(index.asr_lock(), first)
        self.assertEqual(first, Path(f"/tmp/framx-asr-{os.getuid()}.lock"))
        self.assertTrue(sys.executable)
