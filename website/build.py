# /// script
# requires-python = ">=3.12"
# dependencies = ["jinja2==3.1.6", "markdown-it-py==4.3.0"]
# ///
"""Build the two static manuals. Run with uv run website/build.py."""
import json
import re
import shutil
import struct
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markdown_it import MarkdownIt

HERE = Path(__file__).resolve().parent
APP = HERE.parent / "src/framx"
OUT = HERE / "dist"
REPO = "https://github.com/Daveyuwang/framx"
GROUPS = [
    ("Get started", "开始使用", ["home", "quickstart", "agents"]),
    ("Editing", "剪辑指南", ["cut", "create", "review", "memory", "export"]),
    ("Reference", "查阅", ["commands", "timeline", "privacy", "help"]),
]
ORDER = [slug for _, _, slugs in GROUPS for slug in slugs]
LANGS = ("en", "zh")
MARKDOWN = MarkdownIt().enable("table")
TEMPLATE = Environment(loader=FileSystemLoader(HERE), autoescape=True,
                       undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
VERSION = re.search(r'__version__ = "([^"]+)"', (APP / "__init__.py").read_text())[1]


def command_table(body):
    """Link each result to its row in either language."""
    tokens = MARKDOWN.parse(body)
    commands = []
    row = None
    for token in tokens:
        if token.type == "tr_open":
            row = token
            cells = []
        elif token.type == "th_open":
            row = None
        elif row and token.type == "inline":
            cells.append(token.content.strip("`"))
        elif row and token.type == "tr_close":
            name, *tool, purpose = cells
            if not re.fullmatch("[a-z-]+", name) or len(tool) > 1:
                raise ValueError(f"Invalid command row: {cells}")
            row.attrSet("id", "cmd-" + name)
            commands.append((name, tool[0] if tool else "", purpose))
            row = None
    return MARKDOWN.renderer.render(tokens, MARKDOWN.options, {}), commands


def read_page(lang, slug):
    source = (HERE / lang / f"{slug}.md").read_text().strip()
    heading, intro = source.split("\n\n", 1)
    title = heading.removeprefix("# ")
    parts = re.split(r"^## (.+?) \{#([a-z0-9-]+)\}$", intro, flags=re.M)
    if not heading.startswith("# ") or len(parts) < 4 or "\n## " in "".join(parts):
        raise ValueError(f"Check headings in {lang}/{slug}")
    sections = []
    for i in range(1, len(parts), 3):
        label, anchor, body = parts[i:i+3]
        if anchor in [s["id"] for s in sections]:
            raise ValueError(f"Duplicate anchor {anchor} in {lang}/{slug}")
        commands = []
        if slug == "commands" and anchor in {"tools", "local"}:
            html, commands = command_table(body.strip())
        else:
            html = MARKDOWN.render(body.strip())
        sections.append(dict(label=label, id=anchor, html=html, commands=commands))
    return dict(slug=slug, title=title, desc=parts[0].strip(), sections=sections)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")


def plain(html):
    return " ".join(unescape(re.sub("<[^>]+>", " ", html)).split())


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == "id":
                if value in self.ids:
                    raise ValueError(f"Duplicate HTML id: {value}")
                self.ids.add(value)
            elif key in {"href", "src", "poster"}:
                self.urls.append(value)


def validate_links():
    pages = {}
    for path in OUT.rglob("*.html"):
        page = Links()
        page.feed(path.read_text())
        pages[path] = page
    for path, page in pages.items():
        for url in page.urls:
            parts = urlsplit(url)
            if parts.scheme == "https":
                continue
            target = (path.parent / parts.path).resolve() if parts.path else path
            if target.is_dir():
                target /= "index.html"
            if (not target.is_relative_to(OUT) or not target.is_file()
                    or (parts.fragment and parts.fragment not in pages[target].ids)):
                raise ValueError(f"Broken link in {path}: {url}")


def build():
    books = {lang: {slug: read_page(lang, slug) for slug in ORDER[1:]} for lang in LANGS}
    for slug in ORDER[1:]:
        en, zh = ([(s["id"], [c[:2] for c in s["commands"]])
                   for s in books[lang][slug]["sections"]] for lang in LANGS)
        if en != zh:
            raise ValueError(f"Language switch needs matching section IDs in {slug}")

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    for name in ("index.html", "assets/style.css", "assets/site.js", "assets/mark.svg"):
        dest = OUT / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / name, dest)
    for name in ("inter.woff2", "OFL-Inter.txt"):
        shutil.copyfile(APP / "ui" / name, OUT / "assets" / name)
    screens = {}
    for name in ("shots", "shots-light", "editor", "editor-light", "review-card", "agent-settings",
                 "new-clip", "video-prompts", "video-prompts-zh", "memory"):
        source = HERE.parent / "docs" / f"{name}.png"
        with source.open("rb") as image:
            # Read the PNG's intrinsic dimensions so the page can reserve space before loading.
            image.seek(16)
            screens[name] = struct.unpack(">II", image.read(8))
        shutil.copyfile(source, OUT / "assets" / source.name)
    examples = HERE.parent / "docs" / "examples"
    (OUT / "examples").mkdir()
    for name in ("afterglow", "dawn", "night-watch", "studio", "cupola", "two-views", "drift"):
        for ext in (["mp4"] if name == "drift" else ["jpg", "mp4"]):
            shutil.copyfile(examples / f"{name}.{ext}", OUT / "examples" / f"{name}.{ext}")
    for lang, pages in books.items():
        def tr(en, zh):
            return zh if lang == "zh" else en

        pages["home"] = dict(slug="home", title=tr("Overview", "文档首页"),
                             desc=tr("Make and edit video in chat, then pick up the same edit on your Mac.",
                                     "在对话里做视频、剪片，随时在 Mac 上接着改。"), sections=[])
        groups = [(tr(en, zh), slugs) for en, zh, slugs in GROUPS]
        index = []
        for i, slug in enumerate(ORDER):
            page = pages[slug]
            home = slug == "home"
            path = Path(lang) if home else Path(lang) / slug
            prefix = "../" if home else "../../"
            group = next(label for label, keys in groups if slug in keys)
            data = TEMPLATE.get_template("page.html").render(
                lang=lang, tr=tr, page=page, pages=pages, home=home, group=group, groups=groups,
                prefix=prefix, root=prefix+lang+"/", repo=REPO, version=VERSION, screens=screens,
                prev=pages[ORDER[i-1]] if i else None,
                next=pages[ORDER[i+1]] if i+1 < len(ORDER) else None)
            write(OUT / path / "index.html", data)
            if not home:
                index.append([slug+"/", page["title"], group, page["desc"]])
                for section in page["sections"]:
                    body = section["html"].split("<table>")[0] if section["commands"] else section["html"]
                    index.append([slug+"/#"+section["id"], section["label"], page["title"], plain(body)])
                    for name, tool, purpose in section["commands"]:
                        index.append([slug+"/#cmd-"+name, "framx "+name, tool, purpose])
        write(OUT / lang / "search.js", "const entries = " + json.dumps(index, ensure_ascii=False) + ";")
    validate_links()
    print(f"Built {len(ORDER)} pages in each language for framx {VERSION}.")


if __name__ == "__main__":
    build()
