"""Separate delivery settings from directions that apply to one part of the shot."""
import re
import unicodedata

_SHAPES = {"1920x1080": "16:9", "1080x1920": "9:16", "1080x1080": "1:1", "1080x1350": "4:5"}
_RATIO = re.compile(r"(?<!\d)(?:9:16|16:9|4:5|1:1)(?!\d)")
_NUM = r"(?:\d+(?:\.\d+)?|[一二两三四五六七八九十]{1,3})"
_DURATION = re.compile(rf"(?<![\d.一二两三四五六七八九十百])({_NUM})\s*(?:秒|s(?:ec(?:ond)?s?)?(?![a-z]))")
_TIMING = re.compile(
    r"\b(?:at|after|from|until|first|last|final|opening|closing) (?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)\s*(?:s|seconds?)\b"
    r"|\b(?:hold|linger|pause|wait|freeze|fade)(?: (?:still|it|there|out|in))? (?:for )?\d+(?:\.\d+)?\s*(?:s|seconds?)\b"
    r"|\b(?:first|last|final|opening|closing)[ -](?:second|frame|beat)\b|(?<!\d)\d+:\d\d"
    rf"|(?<!\d){_NUM}\s*(?:s|秒)?\s*(?:-|–|—|到|至|to)\s*{_NUM}\s*(?:s|秒)"
    rf"|(?:前|后|第|最后|结尾|开头|末尾|每隔|停留|定格|停顿|保持)\s*{_NUM}\s*秒|(?<!\d){_NUM}\s*秒(?:后|时(?!长)|开始)"
    r"|(?:最后|结尾|开头|末尾)(?:一|1)(?:帧|拍)"
)
_DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"两": 2}


def _number(s):
    if s[0].isdecimal():
        return float(s)
    if "十" in s:
        tens, _, units = s.partition("十")
        if (not tens or tens in _DIGITS) and (not units or units in _DIGITS):
            return _DIGITS.get(tens, 1) * 10 + _DIGITS.get(units, 0)
    return _DIGITS.get(s)


def _seconds(text, length):
    if length is not None and (type(length) not in (float, int) or not 1 <= length <= 600):
        raise ValueError("give a duration of 1 to 600 seconds")
    durations = list(_DURATION.finditer(text))
    if len(durations) != 1:
        return length, False
    m = durations[0]
    value = _number(m[1])
    if not value or not 1 <= value <= 600:
        return length, False
    before, after = text[:m.start()].rstrip(), text[m.end():].lstrip()
    if re.search(r"(?:\bat most|\bup to|\bno (?:more|longer) than|\bmax(?:imum)?(?: of)?|不超过|最多|至多|≤)$", before) or re.match(r"(?:以内|之内|内|max\b|or less\b)", after):
        return length or value, bool(length and length > value)
    if re.search(r"(?:\bunder|\bless than|\bshorter than|少于|不到|短于|<)$", before):
        return length, bool(length and length >= value)
    if re.search(r"(?:\bat least|\bno (?:less|shorter) than|至少|最少|不低于|不少于|≥)$", before) or re.match(r"(?:以上|or more\b)", after):
        return length, bool(length and length < value)
    if re.search(r"(?:\bover|\bmore than|\blonger than|超过|长于|>)$", before):
        return length, bool(length and length <= value)
    return length or value, bool(length and length != value)


def settings(brief, length, shape):
    """Return duration, aspect, whether settings conflict, and whether the author owns timing."""
    text = unicodedata.normalize("NFKC", brief).casefold()
    # A local cue such as "hold for 2s" must not hide a separate limit on the whole film.
    delivery, cues = _TIMING.subn(" ", _RATIO.sub(" ", text))
    length, conflict = _seconds(re.sub(r"[\s_‐‑-]+", " ", delivery), length)
    specified = None
    if match := _RATIO.search(text):
        specified = match[0]
    elif re.search(r"square (?:format|frame|video|clip)|正方形画幅|方屏|方形视频", text):
        specified = "1:1"
    elif re.search(r"portrait (?:format|orientation|video|clip)|vertical (?:format|video|clip|reel)|竖屏|竖版", text):
        specified = "9:16"
    if shape and shape not in _SHAPES and shape not in _SHAPES.values():
        raise ValueError("choose 16:9, 9:16, 4:5 or 1:1")
    shape = _SHAPES.get(shape, shape) or specified
    return length, shape, conflict or bool(specified and shape != specified), bool(cues)
