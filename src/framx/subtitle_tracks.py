"""Subtitles from files, and subtitle tracks that a viewer switches on.

A track keeps its lines as they were written, beside the shots that played at those times. Each cut works out from that
where its lines show now, so they follow their shots, leave with them and come back with them."""
import codecs
import html
import json
import re
import tempfile
from itertools import groupby
from pathlib import Path

from . import edit, media

FIELDS = {"source", "language", "title", "default", "lines", "shots"}
SPEECH = "speech"  # the source of a track that says what framx hears
FILES = "an .srt, .vtt or .ass file"
CLOCK = r"((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})"
TIMING = re.compile(rf"^[ \t]*{CLOCK}[ \t]*-->[ \t]*{CLOCK}.*$", re.M)
TAGS = re.compile(r"</?(?:font|c|v|lang|ruby|rt)\b[^<>]*>|<[\d:.]+>|\{\\[^}]*\}", re.I)  # looks and karaoke times
STYLED = re.compile(r"</?[biu]>", re.I)
LIGHT = ("", "0", "100", "200", "300", "400", "500")  # what an .ass script says of text that is not bold, italic or underlined
JOINER = "\u2060"  # shows nothing, and keeps ffmpeg from reading a < or a backslash as markup
# ISO 639-1 to the three letters an MP4 track has room for
CODES = dict(pair.split(":") for pair in """af:afr am:amh ar:ara az:aze be:bel bg:bul bn:ben bs:bos ca:cat cs:ces cy:cym da:dan
    de:deu el:ell en:eng es:spa et:est eu:eus fa:fas fi:fin fr:fra ga:gle gl:glg gu:guj he:heb hi:hin hr:hrv hu:hun hy:hye
    id:ind is:isl it:ita ja:jpn ka:kat kk:kaz km:khm kn:kan ko:kor lo:lao lt:lit lv:lav mk:mkd ml:mal mn:mon mr:mar ms:msa
    my:mya nb:nob ne:nep nl:nld nn:nno no:nor pa:pan pl:pol pt:por ro:ron ru:rus si:sin sk:slk sl:slv sq:sqi sr:srp sv:swe
    sw:swa ta:tam te:tel th:tha tl:tgl tr:tur uk:ukr ur:urd uz:uzb vi:vie zh:zho""".split())


def written(path) -> str:
    """What a subtitle file says. Some programs on Windows save it in UTF-16."""
    raw = Path(path).read_bytes()
    try:
        return raw.decode("utf-16" if raw[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE) else "utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"Could not read {Path(path).name}. Save it as UTF-8 text.") from None


def read(path) -> list[list]:
    """The lines of a subtitle file as [start, end, text], in its own seconds. Italics, bold and underlining stay as tags."""
    file = Path(str(path)).expanduser()
    if not file.is_absolute() or not file.is_file():
        raise ValueError(f"No subtitle file at {str(path)!r}. Give the full path of {FILES}.")
    lines = _timed(_script(file) if file.suffix.lower() in (".ass", ".ssa") else _parsed(written(file)))
    if not lines:
        raise ValueError(f"No timed lines in {file.name}. Give {FILES}.")
    return lines


def _timed(lines):
    return sorted(line for line in lines if line[2] and line[0] < line[1])


def _script(file):
    """The lines of an .ass script. One drawn again over its own glow, or picture by picture along a path, stays one line."""
    from .timeline import ass_shown, read_ass
    _, styles, rows = read_ass(file)
    lines, last = [], {}
    for _, start, end, style, text in sorted(rows, key=lambda row: row[1:3]):
        text = _flat(ass_shown(_tagged(text, style, styles))[0])
        plain = STYLED.sub("", text)
        if plain in last and start <= last[plain][1] + .01:
            last[plain][1] = max(last[plain][1], end)
        else:
            lines.append([start, end, text])
            last[plain] = lines[-1]
    return lines


def _tagged(text, style, styles):
    """A Dialogue line with its italics, bold and underlining as tags beside the overrides that switch them."""
    def look(name):
        return {tag: styles.get(name, {}).get(field, "0") for tag, field in (("b", "bold"), ("i", "italic"), ("u", "underline"))}

    def tags():
        return "".join(f"<{'/' if value in LIGHT else ''}{tag}>" for tag, value in now.items())

    def switched(block):
        for tag, value, other in re.findall(r"\\(?:([biu])(\d*)|r([^\\}]*))(?=[\\}])", block[0]):
            now.update({tag: value or look(style)[tag]} if tag else look(other.strip() or style))
        return block[0] + tags()
    now = look(style)
    return tags() + re.sub(r"\{[^}]*\}", switched, text)


def _flat(text):
    """The text with each stretch of one style in tags of its own, row by row. ffmpeg mixes up styles that lie inside each other."""
    on, rows = set(), []
    for row in text.split("\n"):
        runs = []
        for part in re.split(f"({STYLED.pattern})", row, flags=re.I):
            if STYLED.fullmatch(part):
                (on.discard if part[1] == "/" else on.add)(part[-2].lower())
            elif part:
                runs.append((sorted(on), part))
        rows.append("".join("".join(f"<{tag}>" for tag in tags) + "".join(part for _, part in same)
                            + "".join(f"</{tag}>" for tag in tags[::-1]) for tags, same in groupby(runs, key=lambda run: run[0])))
    return "\n".join(filter(None, rows))


def _parsed(text):
    """Cues by their timing rows. A cue ends at a blank row, or at the next cue's number where blank rows are missing."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    web, cues, lines = text.startswith("WEBVTT"), list(TIMING.finditer(text)), []
    for cue, after in zip(cues, [*cues[1:], None]):
        body, *rest = re.split(r"\n[ \t]*\n", text[cue.end() + 1:after.start() if after else len(text)], maxsplit=1)
        rows = body.rstrip("\n").split("\n")
        if after and not rest and rows[-1].strip().isdigit():
            rows.pop()
        rows = [re.sub(r"<([biu])\.[^<>]*>", r"<\1>", html.unescape(row)) if web else row for row in rows]  # <i.name> has a class
        rows = [" ".join(TAGS.sub("", row).split()) for row in rows]
        lines.append([_seconds(cue[1]), _seconds(cue[2]), "\n".join(filter(None, rows))])
    return lines


def _seconds(clock):
    *hours, minutes, seconds = clock.replace(",", ".").split(":")
    return round(int(*hours or [0]) * 3600 + int(minutes) * 60 + float(seconds), 3)


def imported(request):
    """Copy the lines of subtitle files into the request, so that reopening the edit never needs them again."""
    if not isinstance(request, dict):
        return request
    if isinstance(request.get("subtitles"), str):  # drawn on the picture as plain text
        request = {**request, "subtitles": [{"start": start, "end": end, "text": STYLED.sub("", text)}
                                            for start, end, text in read(request["subtitles"])]}
    if any(track.get("source") not in (None, SPEECH) for track in _listed(request)):
        request = {**request, "subtitle_tracks": [_from_file(track) for track in _listed(request)]}
    return request


def _listed(request):
    tracks = request.get("subtitle_tracks") or []
    if not isinstance(tracks, list) or not all(track is None or isinstance(track, dict) for track in tracks):
        raise ValueError('Give subtitle_tracks as a list, e.g. [{"source":"/talk.en.srt","language":"en"}].')
    return [track for track in tracks if track]  # null takes one out


def _from_file(track):
    if track.get("source") in (None, SPEECH):
        return track
    if track.get("lines"):
        raise ValueError("Give each of subtitle_tracks a source file or lines.")
    return {**{k: v for k, v in track.items() if k != "source"}, "lines": read(track["source"])}


def code(language) -> str:
    """The three-letter code of a language tag such as en, jpn or zh-Hans."""
    first, *rest = str(language or "").replace("_", "-").lower().split("-")
    if not re.fullmatch("[a-z]{3}", first) and first not in CODES or not all(re.fullmatch("[a-z0-9]{1,8}", part) for part in rest):
        raise ValueError(f"Give each of subtitle_tracks a language such as en, ja or zh-Hans. Got {language!r}.")
    return CODES.get(first, first)


def tag(language) -> str:
    """A language tag to compare. An MP4 says eng where an edit says en."""
    return "-".join([code(language), *str(language).replace("_", "-").lower().split("-")[1:]])


def _rows(track, what):
    """A track's lines as [start, end, text]. They may also be spelled out like written subtitles."""
    lines = [] if track.get("source") == SPEECH else track.get("lines")
    if not isinstance(lines, list):
        raise ValueError(f"{what}: give source, the path of {FILES}.")
    rows = []
    for k, line in enumerate(lines):
        start, end, text = (line.get("start"), line.get("end"), line.get("text")) if isinstance(line, dict) else \
            line if isinstance(line, (list, tuple)) and len(line) == 3 else (None, None, None)
        if any(type(t) not in (int, float) for t in (start, end)) or not 0 <= start < end or not str(text or "").strip():
            raise ValueError(f'{what} line {k}: give {{"start": s, "end": s, "text": "..."}}, with the end after the start.')
        rows.append([start, end, "\n".join(filter(None, (" ".join(row.split()) for row in str(text).splitlines())))])
    return sorted(rows)


def added(request, tracks, clock=None):
    """Join tracks to an edit. `clock` is the edit or recording they are timed to. A track in a language the edit already
    has takes that one's place, and an empty list removes them all."""
    new = _listed(imported({"subtitle_tracks": tracks}))
    named = {tag(track.get("language")) for track in new}
    if clock:
        new = [track if track.get("source") == SPEECH else {"shots": shots(clock), **track} for track in new]
    kept = [track for track in _listed(request) if new and tag(track["language"]) not in named]
    rest = {k: v for k, v in request.items() if k != "subtitle_tracks"}
    return {**rest, "subtitle_tracks": kept + new} if kept + new else rest


def brought(request, cancel=None):
    """A new timeline with the tracks its videos came with, where their shots play. The videos share one track for each language."""
    from . import timeline
    found, n = {}, None
    for path in dict.fromkeys(clip["source"] for clip in request["video"] if clip.get("source")):
        if not media.probe(path, cancel=cancel).get("subtitle_tracks"):
            continue
        n = n or timeline.normalize(request)
        clock = shots(timeline.normalize({"video": [{"source": str(path)}]}))
        for track in placed([{**track, "shots": clock} for track in inside(path, cancel)], n):
            lines = found.setdefault(tag(track["language"]), {**track, "lines": []})["lines"]
            lines += track["lines"]
            lines.sort()
    tracks = [track for track in found.values() if track["lines"]]
    return {**request, "subtitle_tracks": tracks} if tracks else request


def carried(request, saved):
    """Fill in the tracks that a rewritten timeline names as prepare_edit showed them, by the number of their lines."""
    if not request.get("subtitle_tracks"):
        return request
    lines = {tag(track["language"]): track for track in _listed(saved)}
    return {**request, "subtitle_tracks": [
        {**lines[tag(track.get("language"))], **{k: v for k, v in track.items() if k != "lines"}}
        if type(track.get("lines")) is int and tag(track.get("language")) in lines else track for track in _listed(request)]}


def anchored(request, n):
    """Note which shots play at the times of new lines, for later cuts."""
    if not request.get("subtitle_tracks"):
        return request
    return {**request, "subtitle_tracks": [
        track if track.get("source") == SPEECH else {"shots": shots(n), **track, "lines": _rows(track, f"subtitle_tracks[{i}]")}
        for i, track in enumerate(_listed(request))]}


def words(request):
    """Each line's text with its place in the request."""
    for i, track in enumerate(_listed(request)):
        for k, line in enumerate(track.get("lines") or []):
            yield f"/subtitle_tracks/{i}/lines/{k}/2", line[2]


def files(tracks, folder, name) -> list[Path]:
    """Write each track as an .srt named by its language, which editors and players import."""
    paths = []
    for track in tracks:
        path = Path(folder) / f"{name}.{track['language']}.srt"
        if path in paths:  # a second track in this language
            path = path.with_name(f"{name}.{track['language']}.{len(paths) + 1}.srt")
        path.write_text(edit.srt(track["lines"]), encoding="utf-8")
        paths.append(path)
    return paths


def brief(request):
    """The request as an agent reads it, with the number of lines in each track. There can be thousands. What framx notes in it for
    itself stays with framx."""
    from .timeline import KEPT
    request = {k: v for k, v in request.items() if k not in KEPT}
    if not request.get("subtitle_tracks"):
        return request
    return {**request, "subtitle_tracks": [
        {**{k: v for k, v in track.items() if k != "shots"}, **({"lines": len(track["lines"])} if "lines" in track else {})}
        for track in _listed(request)]}


def inside(movie, cancel=None) -> list[dict]:
    """The subtitle tracks a movie came with, so that an edit of it keeps them. Pictures of text, as on a DVD, stay behind."""
    said = media.capture([media.ffmpeg(), "-hide_banner", "-i", str(movie)], cancel=cancel).stderr.decode("utf-8", "replace")
    found = [(k, *stream) for k, stream in enumerate(re.findall(
        r"^ *Stream #\d+:\d+[^:(\n]*(?:\((\w+)\))?: Subtitle: (\w+)([^\n]*)((?:\n(?! *Stream #)[^\n]*)*)", said, re.M))
        if stream[1] in media.TEXT]
    tracks = []
    with tempfile.TemporaryDirectory() as folder:
        for k, language, codec, flags, about in found:
            script, file = codec in ("ass", "ssa"), Path(folder, str(k))
            media.capture([media.ffmpeg(), "-nostdin", "-v", "error", "-i", str(movie), "-map", f"0:s:{k}",
                           *(("-c", "copy", "-f", "ass") if script else ("-f", "srt")), str(file)], cancel=cancel)
            name = re.search(r"^ *(?:title|handler_name) *: *(.*\S)", about, re.M)
            name = name[1] if name and name[1] != "SubtitleHandler" else None
            lines = _timed(_script(file) if script else _parsed(file.read_text(encoding="utf-8").replace(JOINER, "")))
            if lines:
                first = name and name.split("-")[0]
                whole = name and CODES.get(first, first) == language  # framx names a track by its full language tag
                tracks.append({"language": name if whole else language or "und", **({"title": name} if name and not whole else {}),
                               **({"default": True} if "(default)" in flags else {}), "lines": lines})
    return tracks


def shots(n) -> dict:
    """What plays when, by file or card: [start, end, the file's seconds at each, voice]. Voice is 2 for narration or a talk
    on screen, 1 for a shot with its own sound and 0 for a silent picture."""
    from . import timeline
    found = {}

    def add(name, start, end, first, last, voice):
        found.setdefault(name, []).append([round(t, 6) for t in (start, end, first, last)] + [voice])

    for c, (start, end) in zip(n["video"], timeline.times(n)):
        if c["kind"] in ("clip", "sequence"):
            first, step = (c["out"], -c["speed"]) if c["reverse"] else (c["in"], c["speed"])
            speaks = c["kind"] == "clip" and not c["mute"] and not c["reverse"]
            add(c["source"], start, end, first, first + (end - start) * step, int(speaks))
        else:
            what = next((c[key] for key in ("source", "image", "title", "color") if c.get(key)), None)
            add(f"{c['kind']} {json.dumps(what, ensure_ascii=False)}", start, end, 0, end - start, 0)
    voices = [a for a in n["audio"] if a["role"] == "voice" and not a.get("lost") and not a["loop"]]
    for item in voices + timeline.talk_on_screen(n):
        first, span = item["in"], item["end"] - item["start"]
        add(item.get("path") or item["source"], item["start"], item["end"], first, first + span * (item.get("speed") or 1), 2)
    return found


def placed(tracks, n, *, written_on=None) -> list[dict]:
    """The tracks as this cut shows them. Only a file being burned in follows the words of `written_on`."""
    from . import timeline
    now, frame, result = shots(n), float(1 / timeline.rate(n)), []
    for i, track in enumerate(_listed({"subtitle_tracks": tracks})):
        code(track.get("language"))
        lines = _rows(track, f"subtitle_tracks[{i}]")
        if track.get("shots") not in (None, now):
            lines = _moved(lines, track["shots"], now, frame, written_on)
        lines = [[start, min(end, round(n["duration"], 3)), text] for start, end, text in lines if start < n["duration"] - frame / 2]
        result.append({**{k: track[k] for k in ("language", "title", "default", "source") if track.get(k)}, "lines": lines})
    return result


def _moved(lines, old, new, frame, written_on=None):
    """Lines timed to one cut, where the same moments play in another."""
    from . import spoken_words
    was = [(start, end, voice) for rows in old.values() for start, end, *_, voice in rows]
    ways = _ways(old, new)
    timed = spoken_words.timed_lines(written_on, lines) if written_on else ((line, []) for line in lines)
    found = []
    for (start, end, text), times in timed:
        over = {level: [(max(a, start), min(b, end)) for a, b, voice in was if voice == level and a < end and b > start]
                for level in (2, 1, 0)}
        length = {level: sum(b - a for a, b in spans) for level, spans in over.items()}
        # The words belong to the narration, else to the shot that speaks, else to the picture.
        level = max(length, key=lambda v: (length[v] >= (end - start) / 3 and v, length[v]))
        if not (heard := over[level]):
            continue
        if level != 1:  # a picture without speech, or an independent voice
            times = []
        # A line can begin before the voice or stay after it, over a card for example.
        first, last = min(a for a, _ in heard), max(b for _, b in heard)
        parts = []
        for a, b, x, y, voice in ways:
            lo, hi = max(a, start), min(b, end)
            if voice == level and hi - lo > 1e-6:
                p, q = sorted(x + (t - a) * (y - x) / (b - a) for t in (lo, hi))
                parts.append((p, q, start - first if lo - first < 1e-6 else 0, end - last if last - hi < 1e-6 else 0, (a, b)))
        runs = []
        for p, q, lead, tail, source in sorted(parts):
            if runs:
                run, ranges = runs[-1]
                if p - run[1] < frame * 1.5 and (not times or source[0] >= ranges[-1][1]):  # a cut inside the line
                    run[1:] = max(run[1], q), min(run[2], lead), max(run[3], tail)
                    ranges.append(source)
                    continue
            runs.append(([p, q, lead, tail], [source]))
        # What is left of a line has to be readable. A sliver would only flash.
        for run, ranges in runs:
            if run[1] - run[0] > min(.5, length[level] / 2) - frame and (left := spoken_words.after_cut(text, times, ranges)):
                found.append([*run, left])
    found.sort(key=lambda run: run[:2])
    for k, run in enumerate(found):  # these ends give way to the next line
        run[0] = min(run[0], max(run[0] + run[2], found[k-1][1] if k else 0))
        after = found[k+1][0] if k + 1 < len(found) else run[1] + run[3]
        run[1] = after if 0 < run[1] - after < frame else max(run[1], min(run[1] + run[3], after))
    return [[round(start, 3), round(end, 3), text] for start, end, _, _, text in found]


def _ways(old, new):
    """Where each stretch of one cut plays in another, as old start and end, new start and end, and its voice in the old
    one. A moment that the old cut played twice belongs to the shot with more of it, then to the one in the same place."""
    ways = []
    for name, rows in new.items():
        for j, (start, end, first, last, voice) in enumerate(rows):
            low, high = sorted((first, last))
            shared = lambda row: min(high, max(row[2:4])) - max(low, min(row[2:4]))
            left = [(low, high)]
            # A picture says nothing while its sound plays on a track of its own.
            loud = any(row[4] and shared(row) > .01 for row in rows)
            were = [(i, row) for i, row in enumerate(old.get(name, [])) if voice or not loud or not row[4]]
            for _, row in sorted(were, key=lambda x: (not x[1][4], -round(shared(x[1]), 3), abs(x[0] - j))):
                a, b = sorted(row[2:4])
                rest = []
                for lo, hi in left:
                    p, q = max(lo, a), min(hi, b)
                    if q <= p:
                        rest.append((lo, hi))
                        continue
                    rest += [(lo, p)] * (p > lo) + [(q, hi)] * (hi > q)
                    then = [row[0] + (t - row[2]) * (row[1] - row[0]) / (row[3] - row[2]) for t in (p, q)]
                    now = [start + (t - first) * (end - start) / (last - first) for t in (p, q)]
                    (a0, x), (b0, y) = sorted(zip(then, now))
                    ways.append((a0, b0, x, y, row[4]))
                left = rest
    return ways


def write(bare, movie, tracks, cancel=None):
    """Put the tracks beside the picture and sound of `bare`, read them back and make that file `movie`, where an earlier version
    stays until then."""
    part = movie.with_name(f".{movie.stem}.tracks{movie.suffix}")
    with tempfile.TemporaryDirectory() as folder:
        inputs, streams = ["-i", str(bare)], ["-map", "0:v:0", "-map", "0:a?"]
        for k, track in enumerate(tracks):
            shown = _one_at_a_time([[start, end, _flat(text)] for start, end, text in track["lines"]])
            file = Path(folder) / f"{k}.srt"
            file.write_text(edit.srt([(a, b, re.sub(r"\\|<(?!/?[biu]>)", rf"\g<0>{JOINER}", text)) for a, b, text in shown]),
                            encoding="utf-8")
            inputs += ["-i", str(file)]
            streams += ["-map", f"{k+1}:0", f"-metadata:s:s:{k}", f"language={code(track['language'])}",
                        f"-metadata:s:s:{k}", f"handler_name={track.get('title') or track['language']}"]
        try:
            media.capture([media.ffmpeg(), "-nostdin", "-v", "error", "-y", *inputs, *streams, "-c", "copy", "-c:s", "mov_text",
                           "-movflags", "+faststart", str(part)], cancel=cancel, text=True, check=True)
            _switch(part, [bool(track.get("default")) for track in tracks])
            if tracks:
                copies = [arg for k in range(len(tracks)) for arg in ("-map", f"0:s:{k}", "-f", "srt", f"{folder}/{k}.out")]
                media.capture([media.ffmpeg(), "-nostdin", "-v", "error", "-i", str(part), *copies], cancel=cancel, check=True)
            for k, track in enumerate(tracks):
                found, lines = (_parsed(Path(folder, f"{k}.{kind}").read_text(encoding="utf-8").replace(JOINER, ""))
                                for kind in ("out", "srt"))
                if [_flat(text) for *_, text in found] != [_flat(text) for *_, text in lines] or any(
                        abs(x - y) > .002 for a, b in zip(found, lines) for x, y in zip(a[:2], b[:2])):
                    raise RuntimeError(f"The {track['language']} subtitles read back from the movie differ. No movie was published.")
            part.replace(movie)
        finally:
            part.unlink(missing_ok=True)
            if bare != movie:
                bare.unlink(missing_ok=True)


def _one_at_a_time(lines):
    """MP4 shows one text at a time. Lines that overlap share a text while both are on."""
    shown, group = [], []

    def close():
        times = sorted({t for a, b, _ in group for t in (a, b)})
        for a, b in zip(times, times[1:]):
            shown.append([a, b, "\n".join(text for start, end, text in group if start <= a and end >= b)])

    for line in lines:
        if group and line[0] >= max(end for _, end, _ in group):
            close()
            group = []
        group.append(line)
    close()
    return shown


def _switch(movie, defaults):
    """ffmpeg turns the first subtitle track on. Leave every track off unless the edit asks for it."""
    def boxes(start, end):
        while start + 8 <= end:
            file.seek(start)
            head = file.read(16)
            size, skip = int.from_bytes(head[:4], "big"), 8
            if size == 1:
                size, skip = int.from_bytes(head[8:16], "big"), 16
            if size < skip:
                return
            yield head[4:8], start + skip, start + size
            start += size

    with open(movie, "r+b") as file:
        inside = {kind: span for kind, *span in boxes(0, movie.stat().st_size)}
        tracks = [span for kind, *span in boxes(*inside[b"moov"]) if kind == b"trak"]
        for span, on in zip(tracks[len(tracks) - len(defaults):], defaults):
            header = next(start for kind, start, _ in boxes(*span) if kind == b"tkhd")
            file.seek(header + 3)
            flags = file.read(1)[0]
            file.seek(header + 3)
            file.write(bytes([flags | 1 if on else flags & ~1]))


def room(tracks) -> int:
    """More bytes than these tracks take in a movie, to keep free under a size limit."""
    return sum(1500 + sum(100 + 2 * len(text.encode()) for *_, text in track["lines"]) for track in tracks)


def summary(tracks) -> list[dict]:
    """The tracks without their lines."""
    return [{**{k: v for k, v in track.items() if k != "lines"}, "lines": len(track["lines"]),
             **({"start": track["lines"][0][0], "end": max(end for _, end, _ in track["lines"])} if track["lines"] else {})}
            for track in tracks]


def as_text(tracks) -> str:
    """What a reply says of the tracks in a movie."""
    rows = [f"{track['language']} {track['lines']} line{'s' if track['lines'] != 1 else ''}"
            + (f" {track['start']:g}–{track['end']:g} s" if track["lines"] else "") + (", on by default" if track.get("default") else "")
            for track in tracks]
    return "Subtitle tracks viewers can switch on. " + "; ".join(rows) + "."
