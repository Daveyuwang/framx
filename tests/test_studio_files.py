"""The installed local editor uses the same module set as the development server."""
import ast
import json
import re
import unittest

from framx.app import ASSETS, UI

SITE = UI.parents[2] / "website"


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
        def unique(entries):
            messages = {}
            for key, text in entries:
                self.assertNotIn(key, messages, f"Duplicate Studio message: {key}")
                messages[key] = text
            return messages

        en, zh = (json.loads((UI / f"{code}.json").read_text(), object_pairs_hook=unique) for code in ("en", "zh"))
        self.assertEqual(set(en), set(zh))
        used = set()
        for file in (*UI.glob("*.js"), UI / "review-card.html"):
            code = file.read_text()
            used.update(re.findall(r'\btx\("([^"]+)"', code))
            # A project label or path must never be interpreted as a message key.
            self.assertNotRegex(code, r'\b(?<!function )tx\((?!")')
        self.assertEqual(used, set(en))
        for key in en:
            self.assertTrue(zh[key].strip(), key)
            self.assertCountEqual(re.findall(r"\{\d+\}", en[key]), re.findall(r"\{\d+\}", zh[key]), key)
            if "{" in en[key]:  # Words or a number of seconds. An SVG path such as L{0} {1} is no text to translate.
                self.assertRegex(re.sub(r"\{\d+\}", "", en[key]), r"[A-Za-z]{2}|^ ?s$", key)
        for file in ("en.json", "zh.json"):
            self.assertTrue(ASSETS["/" + file].startswith("application/json"))

    def test_the_page_words_every_problem_framx_reports(self):
        sent = {}
        for path in UI.parent.glob("*.py"):
            for call in ast.walk(ast.parse(path.read_text())):
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "finding":
                    given = {k.arg: k.value for k in call.keywords}
                    sent.setdefault(given.pop("kind").value, set()).update(given.keys() - {"track"})
        code = (UI / "problems.js").read_text().partition("const PROBLEMS = {")[2].partition("\n};")[0]
        kinds = re.split(r"^  (\w+): ", code, flags=re.M)[1:]
        worded = dict(zip(kinds[::2], kinds[1::2]))
        self.assertEqual(set(worded), {*sent, "repeated_words"})  # that one only after a save
        for kind, facts in sent.items():
            for fact in facts:
                self.assertRegex(worded[kind], rf"\b{fact}\b", kind)

    def test_interface_text_has_no_middle_dots(self):
        # Facts are set apart with space or commas (docs/design-guidelines.md, Words).
        dot = re.compile(r"[·•∙⋅‧・]|&(?:middot|bull|#183|#xb7);|\\(?:u00|x|0*)b7\b", re.I)
        self.assertTrue(all(dot.search(s) for s in ("a · b", "a &middot; b", r"\u00b7", r'content:"\b7"')))
        files = [p for p in (*UI.parent.rglob("*"), *SITE.glob("*.html")) if p.suffix in (".py", ".js", ".json", ".html", ".css")]
        self.assertGreater(len(files), 100)
        found = [f"{p.name}:{i}" for p in files for i, line in enumerate(p.read_text().splitlines(), 1) if dot.search(line)]
        self.assertEqual(found, [])
