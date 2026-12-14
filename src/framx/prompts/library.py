"""Read reviewed shot decisions and their pinned provenance. No remote prompt text."""
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from ..reference_filter import normalize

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


@cache
def vocabulary():
    return {key: tuple(dict.fromkeys(map(normalize, aliases))) for key, *aliases in _rows("terms.txt")}


@cache
def _prefixes():
    """Index the fixed vocabulary, never the user's words. Several concepts can share a phrase."""
    root = {}
    for index, (key, aliases) in enumerate(vocabulary().items()):
        for phrase in aliases:
            node = root
            for ch in phrase:
                node = node.setdefault(ch, {})
            node.setdefault("", []).append((index, key))
    return root


def _terms(clause):
    root = _prefixes()
    for start, char in enumerate(clause):
        node, end = root.get(char), start + 1
        while node:
            if "" in node:
                word = clause[start:end]
                left = start > 0 and "a" <= clause[start - 1] <= "z"
                right = end < len(clause) and "a" <= clause[end] <= "z"
                # "First person" is a viewpoint, not someone seen on screen.
                pov = word == "person" and clause.endswith(("first ", "third "), 0, start)
                if not pov and not (word.isascii() and (left or right)):
                    for term in node[""]:
                        yield term, start, word
            node = node.get(clause[end]) if end < len(clause) else None
            end += 1


_NEGATIVE = re.compile(
    r"\b(?:do not|don't|doesn't|no(?! (?:more|less|longer|shorter) than \d)|not|without|exclude|avoid|skip|never|remove|excluding|instead of|except)\b"
    r"|不要|避免|禁止|不需要|不想要|不能|不加|不带|不拍|不露|不让|不出镜|不入镜|没有|不用|无(?!人机|线|限|边|尽|穷)|去掉|不出现|不使用"
    r"|(?<![特分区识差告个级性])别(?!的)"
)
_CLAUSE = re.compile(r"[.,;:!?，。；：！？\n]|(?:\b(?:but|instead use|with|then|featuring|showing)\b|但是|而是|改成|只要)")
# A restriction can modify a subject in the same clause. Only break at known
# boundaries, so "不要音乐和舞蹈" and "no hands or coffee" still exclude both.
_OPTION = (r"(?:背景音乐|音乐|配乐|字幕|文字|标题|字卡|旁白|音效|声音|水印|商标|转场|"
           r"人物|真人|模特|人脸|露脸|人(?:物)?出镜|人|手部|手指|手掌|手)")
_ZH_MODIFIER = re.compile(
    rf"(?:没有|不要|不加|不带|不需要|不用|别加|无|不(?=露脸))(?:出现|加|有)?(?:任何)?"
    rf"({_OPTION}(?:(?:和|或|、|以及){_OPTION})*)(?=的|[.,;:!?。；：！？]|\s(?!和|或|、|以及)|$)"
    r"|无(声|人(?!机|物|脸|像|影))(?!\s*(?:和|或|、|以及))"
)
_EN_MODIFIER = re.compile(r"\b(?:no|without) (?:people|faces|hands|music|sound|audio|captions|text)(?= (?:in|of|for) )")
# Keep a coordinated exclusion together through its last item. Ordinary commas still
# start a new instruction, e.g. "No music, a skyline at dusk".
_NEGATIVE_LIST = re.compile(
    r"\b(?:no|without|avoid|exclude|skip) (?:[a-z]+(?: [a-z]+){0,2}, *){1,12}"
    r"(?:[a-z]+(?: [a-z]+){0,2} )?(?:or|nor|and) (?=[a-z])")
_POSTFIX = re.compile(r"(?:不要|不许|不能|禁止|不准|不想|别)(?:出现|入镜|出镜|拍到|露出)"
                      r"(?:在(?:画面|镜头|视频)(?:中|里|内))?$|(?:不要|不想要|不需要|都不拍|都去掉)$|\b(?:are|is) (?:off limits|not allowed|forbidden)$")
# These common English homonyms are editing instructions, not subjects.
_AMBIGUOUS = re.compile(r"\b(?:negative|white|empty|blank|more|some|breathing|colour|color|parking|office) space\b"
                        r"|\bspace between\b(?=.{0,32}\b(?:lines|words|headings|letters|titles|captions|paragraphs)\b)"
                        r"|\b(?:space for|street address|trailer hitch|running time|pet peeve)\b")


def expand_restrictions(text):
    """Mark the end of an exclusion in the search text. Leave the user's words intact."""
    def expand(m):
        names = {"人": "人物", "手": "手部", "声": "声音"}
        terms = re.split(r"和|或|、|以及", m[1] or m[2])
        return "".join("不要" + names.get(term, term) + "," for term in terms)
    return _ZH_MODIFIER.sub(expand, text)


def concepts(text: str):
    positive, excluded = {}, set()
    text = _AMBIGUOUS.sub(" ", normalize(text))
    text = _NEGATIVE_LIST.sub(lambda m: m[0].replace(",", " "), text)
    text = _EN_MODIFIER.sub(r"\g<0>,", expand_restrictions(text))
    for clause in _CLAUSE.split(text):
        clause = clause.strip()
        if not clause:
            continue
        negative, found = _NEGATIVE.search(clause), {}
        postfix = _POSTFIX.search(clause)
        if postfix and negative and negative.start() < postfix.start():
            postfix = None  # e.g. "街景不要广告牌不要人出镜" still requests a street
        for term, start, word in _terms(clause):
            _, key = term
            if postfix or (negative and start >= negative.start()):
                excluded.add(key)
            elif term not in found or start == found[term][0]:
                # At the first occurrence the longest alias wins. Keep overlapping concepts.
                found[term] = (start, word)
        for (_, key), (_, word) in sorted(found.items()):
            positive.setdefault(key, word)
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
        # A matching action (e.g. unboxing) is stronger evidence than the setting.
        score += .6 * len(shot.requires.intersection(terms))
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
