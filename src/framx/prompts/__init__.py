"""Local Video Prompts search. Suggestions are separate from the user's words."""
import re

from ..reference_filter import normalize, opted_out, supplied
from . import chinese
from .formatting import settings
from .library import Shot, concepts, expand_restrictions, rank, shots

_LOCKED = re.compile(r"\b(?:locked off|locked (?:camera|shot)|camera locked|fixed camera|static (?:camera|shot)|stationary camera|tripod|(?:no|without) (?:any )?camera (?:move|motion|movement))\b"
                     r"|固定(?:机位|镜头|相机)|静止镜头|(?:镜头|相机|机位)(?:固定|别动|不动)|不要(?:运镜|镜头移动|移动镜头)")
_CONTINUOUS = re.compile(r"\b(?:(?:one|single) (?:continuous |unbroken )?(?:shot|take)|uncut|(?:no|without) (?:any )?cuts?|continuous shot)\b"
                         r"|一镜到底|单镜头|长镜头|不(?:要)?(?:切镜|剪辑|转场)|别切|不切")
_SILENT = re.compile(r"\b(?:silent|mute|no (?:sound|audio)|without (?:sound|audio))\b|静音|无声|没有声音|不要声音|不带声音")
_NO_MUSIC = re.compile(r"\b(?:no|without|avoid|skip|don't add|do not add) (?:[a-z ]{1,30} (?:and|or) )?(?:background )?(?:music|score|soundtrack)\b"
                       r"|(?:不要(?:加)?|不需要|没有|无|不加|不用|别加)(?:背景)?(?:音乐|配乐|bgm)")
_NO_TEXT = re.compile(r"\b(?:no|without|avoid) (?:[a-z ]{1,30} (?:and|or) )?(?:on screen )?(?:text|titles?|captions?|subtitles?|type|words)\b"
                      r"|(?:不要(?:加)?|不需要|没有|无|别加|不加|不用|不放)(?:任何)?(?:文字|字幕|字卡|标题|字)")
_NEUTRAL = ("Establish the subject and one stable visual anchor.",
            "Let one visible change carry the action.",
            "Leave time to read the consequence.")


_NEGATED = re.compile(r"\b(?:no|avoid|without|not|never|don't|skip)(?: (?:use|make it|keep it|keep))? (?:a |an |the )?$"
                      r"|(?:别|不要|不想|不用|避免|禁止|不能|不是)(?:使用|用|做成|全片)?$")
_MOTION = re.compile(r"\b(?:handheld|dolly|pan|tracking shot|moving camera|drone|fpv)\b|运镜|移动镜头|手持|摇镜|跟拍|航拍")
_SOUND = re.compile(r"\b(?:music|audio|soundtrack|dialogue|voiceover|narration|sound|song)\b|声音|音乐|配乐|旁白|对白|音效")
_TEXT = re.compile(r"\b(?:text|titles?|captions?|subtitles?|typography)\b|文字|字幕|标题|字卡")
_MONTAGE = re.compile(r"\b(?:montage|jump cuts?|hard cut|cut to|multiple shots)\b|蒙太奇|跳切|切到|多镜头")


def _constraints(query, rules, timed):
    # Repeated negatives in short lists are often implicit ("no logos, music or titles").
    def expand(text):
        text = re.sub(r"\b(no|without|avoid) ((?:(?:logos?|text|titles?|captions?|cuts?|music|sound|voiceover|"
                      r"subtitles?|narration)(?:, *| (?:and|or) ))+)(?=[a-z])", lambda m:
                      re.sub(r", *| (?:or|and) ", ", no ", m[0]), text)
        return expand_restrictions(text)
    query = expand(query)
    defaults = expand(". ".join(map(normalize, rules)))

    def applies(rule, override):
        # A timed instruction may apply to one beat only. Keep it verbatim in the brief.
        text, match = query, rule.search(query)
        if match:
            if timed:
                return False
        elif override.search(query):
            return False
        else:
            text, match = defaults, rule.search(defaults)
        if not match or _NEGATED.search(text[:match.start()]):
            return False
        # "No captions, keep the title" must not become "No added text".
        return rule is not _NO_TEXT or not _TEXT.search(_NO_TEXT.sub("", text))

    return (applies(_LOCKED, _MOTION),
            applies(_CONTINUOUS, _MONTAGE), applies(_SILENT, _SOUND),
            applies(_NO_MUSIC, _SOUND), applies(_NO_TEXT, _TEXT))


def treatment(brief: str, length=None, shape=None, *, shot: Shot | None = None, rules=()):
    """Compose beats, not cuts. An explicit beat sheet keeps its own timings."""
    query = normalize(brief)
    length, shape, _, timed = settings(brief, length, shape)
    return _plan(shot, concepts(query)[0], length, shape, timed, _constraints(query, rules, timed))


def _plan(shot, terms, length, shape, timed, constraints):
    locked, continuous, silent, no_music, no_text = constraints
    directions = []
    if locked:
        directions.append("Lock the camera. Stage the change within the frame.")
    if continuous:
        directions.append("Keep one continuous take.")
    if silent:
        directions.append("Keep it silent.")
    elif no_music:
        directions.append("No music.")
    if no_text:
        directions.append("No added text.")
    if shape in ("9:16", "4:5"):
        directions.append("Stage the action in depth so it reads in the narrow frame.")
    elif shape == "1:1":
        directions.append("Keep the action clear of all four edges.")
    if timed:
        return dict(beats=[], directions=directions)
    marks = (.28, .76)
    if {"speed", "sports", "rhythm"} & terms.keys():
        marks = (.18, .72)
    elif {"calm", "slow", "gentle"} & terms.keys():
        marks = (.32, .70)
    steps = shot.beats if shot else _NEUTRAL
    beats = [dict(label=label, action=action) for label, action in zip(("Open", "Turn", "Resolve"), steps)]
    if length:
        edges = [0, *(round(length * ratio, 1) for ratio in marks), length]
        for beat, start, end in zip(beats, edges, edges[1:]):
            beat.update(start=start, end=end)
    return dict(beats=beats, directions=directions)


def search(brief: str, length=None, shape=None, *, pick=None, rules=(), timing=True):
    """Return at most two relevant choices and a treatment for the selected one."""
    if not isinstance(brief, str) or not brief.strip():
        raise ValueError("describe what you want to see")
    if len(brief) > 16000:
        raise ValueError("use a shorter description for Video Prompts")
    if not isinstance(shape, (str, type(None))) or not isinstance(pick, (str, type(None))):
        raise ValueError("choose a valid shape and Video Prompt")
    query = normalize(brief)
    length, shape, conflict, timed = settings(brief, length, shape)
    result = dict(brief=brief, length=length, shape=shape, matches=[], selected=None)
    if pick == "off" or opted_out(query, rules):
        return dict(result, status="off", message="Keep the original brief without examples.")
    if supplied(query):
        return dict(result, status="original", message="Use the requested edit or supplied reference directly.")
    if conflict:
        return dict(result, status="conflict",
                    message="The description and output settings disagree. Check the length and shape before adding an idea.")
    terms, omit = concepts(query)
    for rule in rules:
        _, avoid = concepts(rule)
        omit.update(avoid - terms.keys())
    constraints = _constraints(query, rules, timed)
    locked, _, silent, no_music, _ = constraints
    if locked:
        omit.update({"handheld", "drone", "whip"})
    if silent or no_music:
        omit.add("music")
    for shot, why in rank(terms, omit, length, shape):
        result["matches"].append(dict(shot.reference(), why=why))
    if pick and not any(m["id"] == pick for m in result["matches"]):
        raise ValueError("That Video Prompt no longer matches. Choose again or keep the original brief.")
    if not result["matches"]:
        return dict(result, status="unmatched", message="No close match. Keep the brief or describe the subject and what changes.",
                    question="What should viewers see change?" if not re.search("[\u3400-\u9fff]", query) else "你希望观众看到什么变化？")
    key = pick or result["matches"][0]["id"]
    plan = _plan(shots()[key], terms, length, shape, timed or not timing, constraints)
    if pick:
        result["matches"] = [item for item in result["matches"] if item["id"] == pick]
    return dict(result, status="matched", selected=key, **plan)


def lookup(brief, length=None, shape=None, *, pick=None, purpose=None, timing=False):
    """Read confirmed preferences only for a requested search."""
    from .. import feedback
    rules = () if pick == "off" else feedback.brief_rules(purpose)
    return search(brief, length, shape, pick=pick, rules=rules, timing=timing)


def selected(result):
    return next((m for m in result["matches"] if m["id"] == result["selected"]), None)


def _span(beat, zh):
    if "start" not in beat:
        return beat["label"]
    return f"{beat['start']:g}–{beat['end']:g}" + (" 秒" if zh else "s")


def format_beats(plan):
    zh = plan.get("lang") == "zh"
    steps = [f"{_span(b, zh)} {b['action']}" for b in plan["beats"]]
    return ("\n" if zh else " ").join([*steps, *plan["directions"]])


def _spec(result):
    zh = result.get("lang") == "zh"
    unit = " 秒" if zh else "s"
    specs = [f"{result['length']:g}{unit}"] if result.get("length") else []
    if result.get("shape"):
        specs.append(result["shape"])
    return (("，" if zh else ", ").join(specs) + ("。" if zh else ". ")) if specs else ""


def _extra_directions(result):
    text = result["brief"].casefold()
    return [d for d in result["directions"] if d.rstrip(".。").casefold() not in text]


def preview(brief, length, shape, rules):
    """Send each part once. The UI already has the original text."""
    plan = chinese.display(search(brief, length, shape, rules=rules))
    if not plan["matches"]:
        return dict(choices=[], message=plan["message"])
    zh = plan.get("lang") == "zh"
    options = []
    for match in plan["matches"]:
        key = match["id"]
        steps = chinese.copybook()[key]["steps"] if zh else shots()[key].beats
        beats = [dict(span=_span(b, zh), action=step) for b, step in zip(plan["beats"], steps)]
        options.append({k: v for k, v in match.items() if k != "source"} | dict(beats=beats))
    return dict(choices=options, lang="zh" if zh else "en", spec=_spec(plan), directions=_extra_directions(plan))


def enhanced(result):
    """Return a standalone draft only when someone asks for one."""
    result = chinese.display(result)
    if not (shot := selected(result)):
        return result["brief"]
    text = format_beats(dict(result, directions=_extra_directions(result)))
    return f"{result['brief']}\n\n{_spec(result)}{shot['idea']}" + (f"\n{text}" if text else "")


def report(result, *, compact=False):
    result = chinese.display(result)
    shot = selected(result)
    if not shot:
        return result["message"] + (" " + result["question"] if "question" in result else "")
    if compact:
        lines = [f"{m['id']}  {m['idea']}" for m in result["matches"]]
        lines.insert(1, format_beats(dict(result, directions=_extra_directions(result))))
        return "\n".join(filter(None, lines))
    if result.get("lang") == "zh":
        return chinese.report(result, format_beats(result))
    lines = []
    for item in result["matches"]:
        lines.extend([f"{item['title']} ({', '.join(item['why'])})", item["idea"]])
        if item == shot:
            lines.append(format_beats(result))
        lines.extend(["Check the export. " + item["check"], f"{item['id']} ({item['license']}) {item['url']}"])
    return "\n".join(filter(None, lines))
