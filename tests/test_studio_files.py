"""The installed local editor uses the same module set as the development server."""
import json
import re
import unittest

from framx.app import ASSETS, UI


class TestStudioFiles(unittest.TestCase):
    def test_local_tree_without_cycles_or_implicit_routes(self):
        scripts = {p.name for p in UI.glob("*.js") if not p.name.startswith(".")}
        self.assertEqual(scripts, {route[1:] for route in ASSETS if route.endswith(".js")})
        self.assertTrue(all((UI / name[1:]).is_file() for name in ASSETS))
        graph = {}
        for file in scripts:
            code = (UI / file).read_text()
            self.assertLessEqual(len(code.splitlines()), 800, file)
            deps = re.findall(r"""(?:^import\s+|}\s+from\s+|\bimport\s*\(\s*)["']([^"']+)["']""", code, re.M)
            self.assertTrue(all(dep.startswith("./") and dep[2:] in scripts for dep in deps), (file, deps))
            graph[file] = {dep[2:] for dep in deps}
        reached = set()

        def visit(name, stack):
            self.assertNotIn(name, stack, " -> ".join([*stack, name]))
            if name not in reached:
                reached.add(name)
                for dep in graph[name]:
                    visit(dep, [*stack, name])

        visit("app.js", [])
        self.assertEqual(reached, scripts)

    def test_studio_messages_match_in_both_languages(self):
        en, zh = (json.loads((UI / f"{code}.json").read_text()) for code in ("en", "zh"))
        self.assertEqual(set(en), set(zh))
        used = set()
        for file in UI.glob("*.js"):
            code = file.read_text()
            used.update(re.findall(r'\btx\("([^"]+)"', code))
            # A project label or path must never be interpreted as a message key.
            self.assertNotRegex(code, r'\b(?<!function )tx\((?!")')
        self.assertEqual(used, set(en))
        for key in en:
            self.assertTrue(zh[key].strip(), key)
            self.assertCountEqual(re.findall(r"\{\d+\}", en[key]), re.findall(r"\{\d+\}", zh[key]), key)
        for file in ("en.json", "zh.json"):
            self.assertTrue(ASSETS["/" + file].startswith("application/json"))
