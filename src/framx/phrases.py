"""Where a line of English speech breaks into captions, and a caption into rows.

Subtitle guides agree on this. Break after punctuation, or before a conjunction or a preposition. Keep together an article or an
adjective and its noun, the parts of a name, a pronoun and its verb, and a verb and its auxiliary, its "not" or its particle.
Apple's tagger tells the kind of each word (words.swift). All captions of a line are chosen together, at the least cost in all.
"""
import functools
import json
import re

from . import edit

AUXILIARIES = frozenset("am is are was were be been being have has had do does did will would can could shall should may might must "
                        "gonna wanna gotta".split())
CLAUSES = frozenset("because that when if while before after as until since although though unless whether so where why how which who "
                    "whom whose what".split())  # words that a clause starts with
WITH_VERB = frozenset("back away around off over along apart together".split())  # come | back
OBJECTS = frozenset("me him her them us myself yourself himself herself itself ourselves themselves everything everyone something "
                    "someone nothing anything".split())
LEADS = frozenset("not never just only really very so too quite almost even still always actually also pretty more most less as then "
                  "once twice maybe perhaps".split())  # adverbs that belong to what follows
SHORT = re.compile(r"(n't|'(m|re|s|ve|ll|d))$")
WORST, NEVER, BAD = 1.4, 1, .6  # what a break costs, down to -1 for the best place. From BAD on it parts words that belong together
CAPTION, ROW, EACH = 40, 26, 12  # the weight of a break between captions and between rows, and what each caption adds
GOOD = .25  # a good place counts less than a bad one, so a comma alone is no reason for one more caption
SECONDS = 1  # a caption that is spoken faster than this is hard to read


@functools.lru_cache(maxsize=64)
def classes(texts: tuple) -> list | None:
    """The kind of every word of each text, as [start, end, "Noun"], and nothing for a text in a language that this Mac has no model
    for. None without Apple's compiler."""
    from .media import ask, compile_swift
    try:
        tool = compile_swift("words.swift", "words", "breaking English captions between phrases")
        found = [json.loads(line) for line in ask([tool, "classes"], [text.replace("\n", " ") or " " for text in texts])]
        return [kinds if any(kind not in ("", "OtherWord") for *_, kind in kinds) else [] for kinds in found]
    except (RuntimeError, OSError, ValueError):
        return None


def _kinds(words: list, found: list) -> list[tuple[str, str]]:
    """The kinds that each written word begins and ends with: "we're" is a pronoun and a verb."""
    out, at = [], 0
    for word in words:
        inside = [kind for start, _, kind in found if at <= start < at + len(word)]
        out.append((inside[0], inside[-1]) if inside else ("", ""))
        at += len(word) + 1
    return out


def cost(left: str, right: str, before: tuple, after: tuple) -> float:
    """What a break between two words costs, from -1 for the best place to WORST. `before` and `after` are their kinds."""
    if left[-1:] in ",;:–—":
        return -1
    a, b = (edit.bare(word).replace("’", "'") for word in (left, right))
    kind, then = before[1], after[0]
    if kind in ("Determiner", "Conjunction", "Preposition") or a == "to":
        return WORST
    if then == "Particle" and b != "to":  # set | up
        return .9
    if (a in AUXILIARIES or SHORT.search(a) and before[0] in ("Pronoun", "Verb", "Adverb")) and kind in ("Verb", "Adverb", "Pronoun"):
        return NEVER if then in ("Verb", "Adverb") else .5 if then in ("Particle", "Preposition", "Conjunction", "") else .8
    if kind == "Pronoun" and a not in OBJECTS:
        return NEVER if then in ("Verb", "Adverb") else BAD if then in ("Noun", "Adjective", "Pronoun", "Determiner") else .1
    if (kind in ("Adjective", "Number") and then in ("Noun", "Adjective", "Number")) or kind == then == "Noun":
        return NEVER
    if kind == "Adverb" and (a in LEADS or then in ("Adjective", "Adverb", "Verb")):
        return .9 if a in LEADS else BAD
    if kind == "Verb":
        if b in OBJECTS or then == "Pronoun" and b not in CLAUSES or b in WITH_VERB and then == "Adverb":
            return .8
        if then in ("Verb", "Adverb", "Determiner", "Noun", "Adjective", "Number", "Particle"):
            return {"Verb": BAD, "Adverb": .4, "Particle": .25}.get(then, .35)
    if kind == "Noun" and b == "of":
        return .5
    if then == "Conjunction" or b in CLAUSES or then == "Pronoun":
        return -.35 if then == "Conjunction" else -.3 if b in CLAUSES else -.2
    return -.1 if then == "Preposition" else .25 if (kind, then) == ("Noun", "Verb") else 0


def costs(phrase: list, found: list) -> list[float]:
    """What a break before each word of a phrase costs (0 before the first)."""
    words = [word[2] for word in phrase]
    kinds = _kinds(words, found)
    return [0, *(cost(words[i - 1], words[i], kinds[i - 1], kinds[i]) for i in range(1, len(words)))]


def captions(phrase: list, limit: int, breaks: list, together=(), rows=2) -> list[list[list]] | None:
    """A phrase (words as (start, end, text, …)) as captions of up to `rows` rows of at most `limit` characters, or None where a word
    does not fit. `together` are the words that no break may come before, such as those inside a key phrase."""
    count, width = len(phrase), lambda i, j: edit.width(edit.join(word[2] for word in phrase[i:j]))
    weigh = lambda k, weight: breaks[k] * weight * (1 if breaks[k] > 0 else GOOD)
    best = {0: (0, 0, None)}  # the words before a break: (cost so far, where the last caption starts, where its second row starts)
    for j in range(1, count + 1):
        found = []
        for i in range(j - 1, -1, -1):
            wide, spoken = width(i, j), phrase[j - 1][1] - phrase[i][0]
            if j - i > 1 and (wide > rows * limit + 1 or spoken > (edit.CUE_SECONDS if rows > 1 else 4)):
                break
            if i not in best or i in together:
                continue
            so_far = best[i][0] + EACH + (weigh(i, CAPTION) - min(12, 40 * max(0, phrase[i][0] - phrase[i - 1][1])) if i else 0)
            if count > 3:
                so_far += 1.2 * max(0, 12 - wide) + 30 * max(0, SECONDS - spoken)
            if wide <= limit:
                found.append((so_far, i, None))
            for k in range(i + 1, j if rows > 1 else 0):
                first, second = width(i, k), width(k, j)
                if k not in together and first <= limit and second <= limit:
                    found.append((so_far + 2 + weigh(k, ROW) + .3 * abs(first - second) + 6 * (min(first, second) < 5), i, k))
        if found:
            best[j] = min(found, key=lambda one: one[0])
    if count not in best:
        return None
    out, j = [], count
    while j:
        _, i, k = best[j]
        out.append([phrase[i:k], phrase[k:j]] if k else [phrase[i:j]])
        j = i
    return out[::-1]
