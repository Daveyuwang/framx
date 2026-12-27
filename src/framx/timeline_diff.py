"""Say what changed between two saved timelines, item by item.

Each side holds the "request", what was asked, and its "timeline", the same edit with every default filled in. A change
is given in the request's own terms, and only when it plays differently: 1 and 1.0, or a default spelled out, are the
same. Clips, titles and sounds are matched by what they show or play, so removing one leaves the others unchanged.
"""
from collections import Counter
from difflib import SequenceMatcher
import json
from pathlib import Path
import re

from . import edit, media, subtitle_tracks, timeline

TRACKS = ("video", "overlays", "audio", "subtitles")
FILE = ("source", "image", "sequence")
# Not settings of the movie. The purpose says who it is for.
APART = (*TRACKS, "caption_words", "subtitle_tracks", "purpose", *timeline.KEPT)
SHOWN = 12  # rows that travel with a reply and a saved revision
NEAR = 6e-4  # what rounding to three decimals can move a time or a fraction of the frame


def changes(before: dict, after: dict) -> list[dict]:
    """Rows of {"path", "item", "before", "after"} for a value. A row with an "action" is an item that was added, removed
    or moved. Paths point into the new request, or into the old one for a removed item."""
    video, overlays, audio, subtitles = (_track(name, _items(name, before), _items(name, after)) for name in TRACKS)

    def whole(side):
        asked, played = side["request"], side["timeline"]
        size = {"size": "x".join(map(str, played["size"]))}
        return {**{k: v for k, v in asked.items() if k not in APART}, **size}, {**played, **size}

    (old, was), (new, now) = whole(before), whole(after)
    words = _spelling(*(side["timeline"].get("caption_words") or [] for side in (before, after)))
    switched = _switched(*(side["timeline"].get("subtitle_tracks") or [] for side in (before, after)))
    return [*video, *overlays, *audio, *_fields(old, new, was, now, ""), *words, *_corrected(before, after), *subtitles, *switched]


def listed(rows: list[dict]) -> dict:
    """The rows that travel with a reply, and how many there are."""
    if len(rows) > SHOWN:
        # After a cut, dozens of shifted start and end times can bury a user's
        # correction. Keep all rows for undo, but show the other changes first.
        def timing(row):
            return bool(re.fullmatch(r"/(overlays|audio|subtitles)/\d+/(start|end)", row["path"]))
        rows = sorted(rows, key=timing)
    return {"edits": rows[:SHOWN], "total_edits": len(rows)}


def is_cut(row: dict) -> bool:
    """Whether a row only says which parts of the footage play, and in what order."""
    _, track, *rest = row["path"].split("/")
    return track == "video" and (len(rest) == 1 or rest[1] in ("in", "out"))


def counted(rows: list[dict]) -> tuple[int, int]:
    """How many settings and how many items changed, however many rows each has."""
    settings, items = set(), set()
    for row in rows:
        _, track, *rest = row["path"].split("/")
        if track in TRACKS or track == "subtitle_tracks":
            items.add((track, rest[0], row.get("action") == "removed"))  # a removed item is numbered as it was
        elif track != "caption_words" and "action" not in row:  # a better transcript is no change of the user's
            settings.add(track)
    return len(settings), len(items)


def undone(before: dict, after: dict, now: dict) -> list[dict]:
    """The changes from `before` to `after` that `now` lost, because it still has what was there before."""
    def lost(x, y):  # x is a change, y a difference between now and after
        match x.get("action"):
            case "removed":  # numbered in the edit it was in, so compare what it is
                return y.get("action") == "removed" and x["item"] == y["item"]
            case "added":  # another item in its place, or other words, are not what was added
                return y["path"] == x["path"] and y.get("action") != "moved" or y["path"].startswith(
                    (x["path"] + "/text", x["path"] + "/title"))
            case "moved":
                return y.get("action") == "moved" and x["path"] == y["path"]
        return "action" not in y and x["path"] == y["path"] and near(x["before"], y["before"])

    missing = changes(now, after)
    return [x for x in changes(before, after) if any(lost(x, y) for y in missing)]


def places(before: dict, after: dict) -> dict:
    """What each item of one edit became in an edit made from it, so that changes to the first can go on the second.
    `places` lists item numbers by track, two of them for a shot that was cut in two. `gone` names what was taken out."""
    found, gone = {}, {}
    for track in TRACKS:
        old, new = ([played for _, played in _items(track, side)] for side in (before, after))
        pairs, _ = _match(track, old, new)
        parts = found[track] = [[pairs[i]] if i in pairs else [] for i in range(len(old))]
        for j in sorted(set(range(len(new))) - set(pairs.values())) if track == "video" else ():
            for i, others in enumerate(parts):
                if others and _shown(new[j], old[i]) > .5 and all(_shown(new[j], new[k]) < .5 for k in others):
                    parts[i] = sorted([*others, j])
                    break
        gone[track] = {i: _name(x) for i, x in enumerate(old) if not parts[i]}
    return {"places": found, "gone": gone}


def _shown(shot, other):
    """How much of a shot another shot shows too."""
    if "out" not in shot or "out" not in other or shot.get("source") != other.get("source"):
        return 0
    return (min(shot["out"], other["out"]) - max(shot["in"], other["in"])) / (shot["out"] - shot["in"])


def shared(before: dict, after: dict) -> float:
    """How far two normalized timelines show the same footage at the same times, from 0 to 1."""
    old, new = before["video"], after["video"]
    pairs, _ = _match("video", old, new)
    return sum(_likeness("video", old[i], new[j]) for i, j in pairs.items()) / max(len(old), len(new))


def aligned(before: dict, after: dict) -> list[tuple]:
    """Where two normalized timelines show the same moments, in order, as (first, end, shift, lag, ends). Frame k of the new
    movie shows what frame k + shift of the old one did, and its shot's sound played `lag` seconds later there. `ends` says
    that the shot stops at the same moment in both. A part between two of these that kept its length lines up as well,
    whatever it shows now."""
    fps, rows = timeline.rate(after), []
    if timeline.rate(before) != fps:
        return []
    for new in after["video"]:
        for old in before["video"]:
            if (late := _later(old, new)) is not None:
                ahead, moved = round(late * fps), old["start"] - new["start"]
                if new["kind"] == "clip" and new["speed"] == 1 and not new.get("reverse") and -new["frames"] < ahead < old["frames"]:
                    ahead = media.frames_later(new["source"], old["in"], new["in"], fps)
                first, end = max(0, -ahead), min(new["frames"], old["frames"] - ahead)
                if first < end:
                    left = _seconds(old, fps) - late - _seconds(new, fps)
                    rows.append((new["start"] + first, new["start"] + end, moved + ahead, float(moved / fps + late), abs(left * fps) < .5))
    rows.sort()
    best = []  # the longest chain that ends with each row: its frames, the row before it and where this one begins
    for k, (first, end, shift, *_) in enumerate(rows):
        frames, back, start = end - first, None, first
        for j, (_, stop, was, *_) in enumerate(rows[:k]):
            at = max(first, stop, stop + was - shift)
            if at < end and best[j][0] + end - at > frames:
                frames, back, start = best[j][0] + end - at, j, at
        best.append((frames, back, start))
    chain, k = [], max(range(len(rows)), key=lambda k: best[k][0], default=None)
    while k is not None:
        chain.append((best[k][2], *rows[k][1:]))
        k = best[k][1]
    runs, at, was = [], 0, 0
    for first, end, shift, *rest in [*reversed(chain), (after["frames"], after["frames"], before["frames"] - after["frames"])]:
        if at < first and first - at == first + shift - was:
            runs.append((at, first, was - at, float((was - at) / fps), False))
        if first < end:
            runs.append((first, end, shift, *rest))
        at, was = end, end + shift
    return runs


def _later(old, new):
    """How many seconds into the old item the new one begins, when both show the same material."""
    if "out" in old and "out" in new:
        if any(old.get(k) != new.get(k) for k in ("kind", "source", "speed", "reverse")):
            return None
        return (old["out"] - new["out"] if new.get("reverse") else new["in"] - old["in"]) / new["speed"]
    return 0 if _likeness("video", old, new) > .5 else None


def _seconds(shot, fps):
    """How long a shot was asked to play. A card keeps only its length in frames."""
    return (shot["out"] - shot["in"]) / shot["speed"] if "out" in shot else float((shot["frames"]) / fps)


def as_text(rows: list[dict]) -> list[str]:
    """One line for each clip, title, sound or setting."""
    def say(v, quoted=True):
        plain = isinstance(v, str) and not (quoted and " " in v)
        return "none" if v is None else v if plain else json.dumps(v, ensure_ascii=False)

    lines, last = [], None
    for row in rows:
        if row["path"] == "/captions" and "action" in row:
            lines.append(f"/captions {row['item']} {row['action']}, as an earlier framx had this wrong in the transcript")
            continue
        track, *rest = row["path"].split("/")[1:]
        head = f"/{track}/{rest.pop(0)}" if track in TRACKS else ""
        match row.get("action"):
            case "removed":
                lines.append(f"{row['item']} removed, was {head}")
                continue
            case "moved":
                text = f"moved from {row['from']}"
            case "added":
                text = "added"
            case _:
                field = " ".join(rest) if head else row["path"]
                text = f"{field} {say(row['before'], field)} → {say(row['after'], field)}".strip()
        if head and head == last:
            lines[-1] += f", {text}"
        else:
            lines.append(" ".join(x for x in (head, row.get("item"), text) if x))
        last = head
    return lines


def _items(track, side) -> list[tuple[dict, dict]]:
    """What was asked for each item beside what plays."""
    asked = side["request"].get(track) or []
    if track == "subtitles":
        return [(x, x) for x in asked]
    played = side["timeline"].get(track) or []
    if track == "video":  # a card or a still has a length where a recording has an in and an out point
        fps = float(timeline.rate(side["timeline"]))
        played = [x if "out" in x else {**x, "duration": x["frames"] / fps} for x in played]
        if side["request"].get("fit") == "auto":  # a shot without a fit of its own has this one, whatever it comes to in the frame
            played = [x if "fit" in own else {**x, "fit": "auto"} for own, x in zip(asked, played)]
    return list(zip(asked, played))


def _track(track, old, new):
    pairs, replaced = _match(track, [x for _, x in old], [x for _, x in new])
    order = sorted(pairs)  # what kept its place among the others did not move
    kept = SequenceMatcher(None, order, [i for _, i in sorted((j, i) for i, j in pairs.items())], autojunk=False)
    stay = {order[m.a + k] for m in kept.get_matching_blocks() for k in range(m.size)}
    origin = {j: i for i, j in {**pairs, **replaced}.items()}
    rows = []
    for j, (asked, played) in enumerate(new):
        path, i = f"/{track}/{j}", origin.get(j)
        if i is None:
            rows.append({"path": path, "item": _name(played), "action": "added"})
        elif i in replaced:
            rows.append({"path": path, "before": _name(old[i][1]), "after": _name(played)})
        else:
            name = _name(played, short=True)
            if i not in stay:
                rows.append({"path": path, "item": name, "action": "moved", "from": f"/{track}/{i}"})
            for row in _fields(old[i][0], asked, old[i][1], played, path, FILE):
                own = row["path"].split("/")[3] in ("text", "title")  # the values already say which title it is
                rows.append(row if own else {"path": row.pop("path"), "item": name, **row})
    return rows + [{"path": f"/{track}/{i}", "item": _name(x), "action": "removed"}
                   for i, (_, x) in enumerate(old) if i not in pairs and i not in replaced]


def _spelling(old, new):
    """Corrected caption words. Words also leave and shift with the cut, which the video rows already say."""
    a, b = [x["w"] for x in old], [x["w"] for x in new]
    if not a or not b:
        return [{"path": "/caption_words", "before": len(a), "after": len(b)}] if a or b else []
    return [{"path": f"/caption_words/{j}/w", "before": edit.join(a[i:end]), "after": edit.join(b[j:stop])}
            for kind, i, end, j, stop in SequenceMatcher(None, a, b).get_opcodes() if kind == "replace"]


def _corrected(before, after):
    """Words that came back into the captions of an edit, or left them, with a better transcript of what it played before."""
    if not before.get("cues") or not after.get("corrected"):
        return []
    n, known = before["timeline"], before.get("corrected") or []
    played = [(n[h.track][h.i].get("source") or n[h.track][h.i]["path"], h.first, h.last) for h in timeline.heard(n)]
    return [{"path": "/captions", "item": f"“{text}”", "action": "added" if back else "removed"}
            for path, at, text, back in after["corrected"] if [path, at, text, back] not in known
            and any(Path(file).resolve() == Path(path).resolve() and first <= at < last for file, first, last in played)]


def _switched(old, new):
    """Tracks that a viewer switches on, by language. Lines also move with their shots, which the video rows already say."""
    def say(track):
        if track:
            k = len(track["lines"])
            return f"{track.get('title') or track['language']}, {k} line{'s' if k != 1 else ''}{', on' if track.get('default') else ''}"

    rows, left = [], list(enumerate(old))
    for j, track in enumerate(new):
        i, was = next(((i, x) for i, x in left if subtitle_tracks.tag(x["language"]) == subtitle_tracks.tag(track["language"])),
                      (None, None))
        left = [(k, x) for k, x in left if k != i]
        if say(was) != say(track):
            rows.append({"path": f"/subtitle_tracks/{j}", "before": say(was), "after": say(track)})
        elif off := (Counter(text for *_, text in track["lines"]) - Counter(text for *_, text in was["lines"])).total():
            rows.append({"path": f"/subtitle_tracks/{j}", "before": say(was), "after": f"{off} other line{'s' if off > 1 else ''}"})
    return rows + [{"path": f"/subtitle_tracks/{i}", "before": say(x), "after": None} for i, x in left]


def typed_subtitles(before, request, *, by_hand=False):
    """Request slots whose wording came from Studio. Match the lines even if the edit changed their times or order."""
    typed = set(before.get("typed_subtitles") or [])
    if not typed and not by_hand:
        return []
    old = before["request"].get("subtitles") or []
    new = request.get("subtitles") or []
    if old == new:
        return sorted(typed)
    if any(not isinstance(row, dict) or "text" not in row for row in new):
        raise ValueError("Give the text of each written subtitle.")
    pairs, _ = _match("subtitles", old, new)
    same = {j: i for i, j in pairs.items() if old[i]["text"] == new[j]["text"]}
    return [j for j in range(len(new)) if same.get(j) in typed or by_hand and j not in same]


def _match(track, old, new) -> tuple[dict, dict]:
    """Pair old items with new ones. Equal items in the same order come first, then the most alike between them, then
    those that moved. What still stands in the same place in both lists was replaced."""
    def key(x):
        if track == "subtitles":
            return x["text"]
        skip = ("start", "frames") if "out" in x else ("start",)  # where a clip lands depends on the clips before it
        return json.dumps({k: v for k, v in x.items() if track != "video" or k not in skip}, sort_keys=True)

    same = SequenceMatcher(None, list(map(key, old)), list(map(key, new)), autojunk=False)
    pairs = {m.a + k: m.b + k for m in same.get_matching_blocks() for k in range(m.size)}
    ends = [(-1, -1), *pairs.items(), (len(old), len(new))]
    slots = [(set(range(a + 1, c)), set(range(b + 1, d))) for (a, b), (c, d) in zip(ends, ends[1:])]

    def pair(left, right, least):
        for score, _, i, j in sorted(((_likeness(track, old[i], new[j]), -abs(i - j), i, j) for i in left for j in right), reverse=True):
            if score > least and i in left and j in right:
                pairs[i] = j
                left.remove(i)
                right.remove(j)

    for left, right in slots:
        pair(left, right, 0)
    left, right = (set().union(*side) for side in zip(*slots))
    pair(left, right, .5)
    replaced = {i: j for a, b in slots for i, j in zip(sorted(a & left), sorted(b & right))} if track in ("video", "audio") else {}
    return pairs, replaced


def _words(x):
    return x.get("text") or x.get("title")


def _likeness(track, x, y) -> float:
    """How much two items look like one item before and after an edit, from 0 to 1."""
    file = lambda v: v.get("path") or v.get("source") or v.get("image")
    if x.get("kind") != y.get("kind") or file(x) != file(y):
        return 0
    if track == "video" and "out" in x:
        return (min(x["out"], y["out"]) - max(x["in"], y["in"])) / max(x["out"] - x["in"], y["out"] - y["in"])
    keys = x.keys() | y.keys()
    alike = (1 + sum(near(x.get(k), y.get(k)) for k in keys)) / (1 + len(keys))  # one for the material
    if _words(x) == _words(y):
        return alike
    # Other words can be the same title edited, in its place on the video track or over the same time.
    return min(alike, .5) if track == "video" or x["start"] < y["end"] and y["start"] < x["end"] else 0


def _name(x, short=False) -> str:
    if words := _words(x):
        text = json.dumps(" / ".join(words) if isinstance(words, list) else words, ensure_ascii=False)
        return text if len(text) <= 60 else text[:58] + '…"'
    file = x.get("path") or x.get("source") or x.get("image")
    if not file:
        return x.get("color") or x.get("kind")
    span = f" [{x['in']:g}–{x['out']:g}]" if "out" in x else f" [{x['at']:g}]" if "at" in x else ""
    return Path(file).name + ("" if short else span)


def near(a, b) -> bool:
    off = lambda v: v is None or v is False or v in ("", [], {})  # zero is a value of its own
    if off(a) and off(b):
        return True
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(near(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(map(near, a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= NEAR
    colour = lambda v: v.lower() if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6,8}", v) else v
    return colour(a) == colour(b)


def _fields(old, new, was, now, path, skip=()):
    """Compare two requests. "was" and "now" are the same items with their defaults."""
    for key in [*old, *(k for k in new if k not in old)]:
        a, b = old.get(key), new.get(key)
        if key in skip or near(a, b) or key in was and key in now and near(was[key], now[key]):
            continue
        yield from _values(was.get(key) if a is None else a, now.get(key) if b is None else b, _join(path, key))


def _values(a, b, path):
    if near(a, b):
        return
    if isinstance(a, dict) and isinstance(b, dict):
        for key in [*a, *(k for k in b if k not in a)]:
            yield from _values(a.get(key), b.get(key), _join(path, key))
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and not isinstance(a[0], (int, float)):
        for i, pair in enumerate(zip(a, b)):
            yield from _values(*pair, f"{path}/{i}")
    else:
        yield {"path": path, "before": _short(a), "after": _short(b)}


def _join(path, key):
    return path + "/" + key.replace("~", "~0").replace("/", "~1")


def _short(value):
    if isinstance(value, float):
        return int(value) if value.is_integer() else round(value, 6)
    if isinstance(value, (list, dict)) and len(json.dumps(value)) > 140:
        return f"{len(value)} items"
    return value[:139] + "…" if isinstance(value, str) and len(value) > 140 else value
