"""Read reviewed shot decisions and their pinned provenance. No remote prompt text."""
import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import cache
from pathlib import Path

HERE = Path(__file__).parent
LOCAL = {"mono": "eval/showcase/mono.py", "paris": "eval/paris/README.md", "screen": "eval/showcase/cuts.py"}
DEMO = "a171e74580aacfa0e3542e5d4cda1f1fbcd225d7"


def _rows(file):
    for line in (HERE / file).read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            yield line.split("|")


@dataclass(frozen=True)
class Shot:
    key: str
    subjects: frozenset[str]
    traits: frozenset[str]
    requires: frozenset[str]
    visible: frozenset[str]
    title: str
    idea: str
    beats: tuple[str, ...]
    check: str
    source: str
    credit: str
    license: str
    url: str
    length: int | None
    shape: str | None

    def reference(self):
        return dict(id=self.key, title=self.title, idea=self.idea, check=self.check, source=self.source,
                    credit=self.credit, license=self.license, url=self.url)


@cache
def shots() -> dict[str, Shot]:
    manifest = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
    library = {}
    for key, subjects, traits, title, idea, opening, turn, end, check in _rows("shots.txt"):
        item = manifest["items"].get(key, {})
        if key in LOCAL:
            origin = dict(repo="Daveyuwang/framx", revision=DEMO, license="Apache-2.0")
            path = LOCAL[key]
        else:
            origin = manifest["sources"][item["pack"]]
            path = item["path"]
        url = "https://github.com/{repo}/blob/{revision}/".format(**origin) + path
        tags = traits.split()
        library[key] = Shot(key, frozenset(subjects.split()),
                            frozenset(t.removeprefix("+") for t in tags if not t.startswith("@")),
                            frozenset(t[1:] for t in tags if t.startswith("+")),
                            frozenset(t[1:] for t in tags if t.startswith("@")), title, idea,
                            (opening, turn, end), check, LOCAL.get(key, url), origin["repo"],
                            origin["license"], url, item.get("length"), item.get("shape"))
    return library


def normalize(text):
    return re.sub(r"[\s_\-‐‑–—]+", " ", unicodedata.normalize("NFKC", text).casefold().replace("’", "'")).strip()


@cache
def vocabulary():
    # Keep overlapping phrases across concepts, e.g. "food" and "food photography".
    lookup = {}
    for key, *aliases in _rows("terms.txt"):
        expressions = []
        for alias in sorted(set(map(normalize, aliases)), key=len, reverse=True):
            word = re.escape(alias)
            if alias == "person":  # A point of view need not put anyone on screen.
                word = r"(?<!first )(?<!third )" + word
            expressions.append(r"(?<![a-z])" + word + r"(?![a-z])" if alias.isascii() else word)
        lookup[key] = re.compile("|".join(expressions))
    return lookup


_NEGATIVE = re.compile(
    r"\b(?:do not|don't|doesn't|no(?! (?:more|less|longer|shorter) than \d)|not|without|exclude|avoid|skip|never|remove|excluding|instead of|except)\b"
    r"|不要|避免|禁止|不需要|不能|不加|不带|不拍|不露|不让|不出镜|不入镜|没有|不用|无(?!人机|线|限|边|尽|穷)|去掉|不出现|不使用|别(?!的)"
)
_CLAUSE = re.compile(r"[.,;:!?，。；：！？\n]|(?:\b(?:but|instead use|with|then|featuring|showing)\b|但是|而是|改成|只要)")
# These common English homonyms are editing instructions, not subjects.
_AMBIGUOUS = re.compile(r"\b(?:negative|white|empty|blank|more|some|breathing|colour|color|parking|office) space\b"
                        r"|\b(?:space for|street address|trailer hitch|running time|pet peeve)\b")


def concepts(text: str):
    positive, excluded = {}, set()
    for clause in _CLAUSE.split(_AMBIGUOUS.sub(" ", normalize(text))):
        if not clause.strip():
            continue
        negative = _NEGATIVE.search(clause)
        for key, pattern in vocabulary().items():
            match = pattern.search(clause)
            if not match:
                continue
            if negative and pattern.search(clause, negative.start()):
                excluded.add(key)
            else:
                positive.setdefault(key, match.group())
    return {k: v for k, v in positive.items() if k not in excluded}, excluded


@cache
def weights():
    # Inverse document frequency gives a specific subject more weight than a common mood.
    counts = Counter(term for s in shots().values() for term in s.subjects | s.traits)
    return {term: math.log1p(len(shots()) / n) for term, n in counts.items()}


# Broad categories should not eclipse a named object or form, e.g. "product shot of a camera".
BROAD = frozenset("product travel animal gadget food nature landscape street city".split())


def rank(terms: dict, excluded: set, length: float | None, shape: str | None, limit=2):
    """Require a subject or form. Use style, format and duration only to refine the choice."""
    ranked = []
    for shot in shots().values():
        hits = shot.subjects.intersection(terms)
        if not hits or excluded.intersection(shot.subjects | shot.traits | shot.visible):
            continue
        if shot.requires and not shot.requires.intersection(terms):
            continue
        details = shot.traits.intersection(terms)
        score = sum(4 + weights()[key] * .55 + (0 if key in BROAD else 3) for key in sorted(hits))
        score += sum(weights()[key] for key in sorted(details)) / math.sqrt(len(shot.traits) + 1)
        # Prefer examples where we can transfer a whole shot without importing extra context.
        score -= .45 * len(shot.subjects - hits) + .12 * len(shot.traits - details)
        if shot.length and length:
            score += .25 * min(shot.length, length) / max(shot.length, length)
        if shape and shape == shot.shape:
            score += .3
        if not shot.requires and not details:
            score += .4
        if shot.key == "paris" and not {"dream", "fold", "paris"} & terms.keys():
            # Transfer the architectural anchor only when the street actually changes.
            score -= 1.5
        elif shot.key in LOCAL:
            score += .4
        reasons = [terms[k] for k in terms if k in hits] + [terms[k] for k in terms if k in details]
        ranked.append((round(score, 6), shot, list(dict.fromkeys(reasons))[:5]))
    ranked.sort(key=lambda x: -x[0])  # stable source order breaks exact ties
    return [(shot, reasons) for _, shot, reasons in ranked[:limit]]
