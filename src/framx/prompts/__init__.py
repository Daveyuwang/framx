"""Local Video Prompts search. Suggestions are separate from the user's words."""
import math
import re

from . import chinese
from .library import Shot, concepts, normalize, rank, shots

_OPTOUT = re.compile(
    r"\b(?:no|skip|without|avoid|ignore|disable|(?:don't|do not|never) (?:use|add|search for|look up|fetch|find|suggest|include)) "
    r"(?:(?:any|all|outside|external|shot|video|prompt|more|extra|additional|other|the|local) )*(?:references?|refs?|examples?|suggestions?|templates?|prompts?)\b"
    r"|\b(?:use only my|stick to my) (?:brief|prompt|references?)\b"
    r"|(?:不用|不加|不要|无需|别|禁止|不使用|不需要|跳过|不看)(?:再|任何|额外|外部|视频|其他|新的|加|找|给我|使用|用|引入|推荐|加上|借鉴|检索)*(?:参考|示例|样例|范例|模板|提示词|建议)"
    r"|只用(?:我的|原始)(?:描述|提示词|要求|参考)"
)
_EDIT = re.compile(
    r"\b(?:fix|correct|replace|rename|translate|remove|delete|update|retime|sync|change|adjust|edit|trim|shorten|crop|mute|export|transcribe)\b"
    r".{0,48}\b(?:a name|name|typo|title|word|spelling|captions?|subtitles?|transcript|timecode|voiceover|audio|volume|logo|file|footage|clip|recording)\b"
    r"|\b(?:only|just) (?:trim|cut|crop|export|replace|rename|fix|mute|correct|edit)\b"
    r"|\b(?:cut|trim|remove|transcribe|export|mute|crop)\b.{0,25}\b(?:from|out of|my|existing|recorded|section|segment)\b"
    r"|(?:剪掉|剪去|删除|导出|转码|截掉|裁掉|截取|压缩|静音处理).{0,48}(?:段|画面|片段|视频|文件|录音|录像|镜头)"
    r"|\b(?:cut out|cut off|trim out|copy my|re export|use my existing)\b"
    r"|\b(?:install|installing|update|configure)\b.{0,32}\b(?:app|driver|software)\b"
    r"|只(?:需|要)?(?:改|修|剪|裁|删|换|调|导出|转码|去掉|翻译)|(?:字幕|错字|片名|名字|音量|音轨|错别字).{0,20}(?:改|修|删|调|替换)"
    r"|(?:改|修正|纠正|换|删除|删掉|调节|翻译|校对|同步|去掉).{0,20}(?:字幕|错字|片名|名字|音量|音轨|错别字)"
)
_LOCKED = re.compile(r"\b(?:locked off|locked (?:camera|shot)|camera locked|fixed camera|static (?:camera|shot)|stationary camera|tripod|no camera (?:move|motion|movement))\b"
                     r"|固定(?:机位|镜头|相机)|静止镜头|(?:镜头|相机|机位)(?:固定|别动|不动)|不要运镜")
_CONTINUOUS = re.compile(r"\b(?:(?:one|single) (?:continuous |unbroken )?(?:shot|take)|uncut|no cuts?|without cuts?|continuous shot)\b"
                         r"|一镜到底|单镜头|长镜头|不(?:要)?(?:切镜|剪辑|转场)|别切|不切")
_SILENT = re.compile(r"\b(?:silent|mute|no (?:sound|audio)|without (?:sound|audio))\b|静音|无声|不要声音|不带声音")
_NO_MUSIC = re.compile(r"\b(?:no|without|avoid|skip|don't add|do not add) (?:[a-z ]{1,30} (?:and|or) )?(?:background )?(?:music|score|soundtrack)\b"
                       r"|(?:不要|无|不加|不用|别加)(?:背景)?(?:音乐|配乐|bgm)")
_NO_TEXT = re.compile(r"\b(?:no|without|avoid) (?:[a-z ]{1,30} (?:and|or) )?(?:on screen )?(?:text|titles?|captions?|subtitles?|type|words)\b"
                      r"|(?:不要|无|别加|不加|不用)(?:任何)?(?:文字|字幕|字卡|标题|字)")
_EXPLICIT_TIMES = re.compile(r"\b(?:at|after|from|until|first|last) \d+(?:\.\d+)?\s*(?:s|seconds?)\b"
                             r"|\b(?:first|last) second\b|\d+:\d\d|\d+\s*(?:s|秒)?\s*(?:-|–|—|到|至|to)\s*\d+\s*(?:s|秒)"
                             r"|(?:前|后|第|最后)\s*(?:\d+|[一二两三四五六七八九十]+)\s*秒")
_SHAPES = {"1920x1080": "16:9", "1080x1920": "9:16", "1080x1080": "1:1", "1080x1350": "4:5"}
_NEUTRAL = ("Establish the subject and one stable visual anchor.",
            "Let one visible change carry the action.",
            "Leave time to read the consequence.")


def _timed(brief):
    return _EXPLICIT_TIMES.search(re.sub(r"(?<!\d)(?:9:16|16:9|4:5|1:1)(?!\d)", "", brief.casefold()))


def _format(text, length, shape):
    brief = normalize(text)
    if length is None:
        # Avoid inventing the running time from a timestamp, range or an end hold.
        times = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:秒|s(?:ec(?:ond)?s?)?(?![a-z]))", brief)
        if len(times) == 1 and not _timed(text) and 1 <= float(times[0]) <= 600:
            length = float(times[0])
    elif isinstance(length, bool) or not isinstance(length, (float, int)) or not math.isfinite(length) or not 1 <= length <= 600:
        raise ValueError("give a duration of 1 to 600 seconds")
    if shape in (None, ""):
        if match := re.search(r"(?<!\d)(9:16|16:9|4:5|1:1)(?!\d)", brief):
            shape = match.group(0)
        elif re.search(r"square (?:format|frame|video|clip)|正方形画幅|方屏|方形视频", brief):
            shape = "1:1"
        elif re.search(r"portrait (?:format|orientation|video|clip)|vertical (?:format|video|clip|reel)|竖屏|竖版", brief):
            shape = "9:16"
    if shape and shape not in _SHAPES and shape not in _SHAPES.values():
        raise ValueError("choose 16:9, 9:16, 4:5 or 1:1")
    return length, _SHAPES.get(shape, shape)


_NO_LOCK = re.compile(r"\b(?:no|avoid|without) (?:a )?(?:locked|static|fixed)|(?:不要|避免|别)(?:用)?固定")
_MOTION = re.compile(r"\b(?:handheld|dolly|pan|tracking shot|moving camera|drone|fpv)\b|运镜|移动镜头|手持|摇镜|跟拍|航拍")
_SOUND = re.compile(r"\b(?:music|audio|soundtrack|dialogue|voiceover|narration|sound|song)\b|声音|音乐|配乐|旁白|对白|音效")
_TEXT = re.compile(r"\b(?:text|titles?|captions?|subtitles?|typography)\b|文字|字幕|标题|字卡")
_MONTAGE = re.compile(r"\b(?:montage|jump cuts?|hard cut|cut to|multiple shots)\b|蒙太奇|跳切|切到|多镜头")


def _constraints(query, rules):
    # Repeated negatives in short lists are often implicit ("no logos, music or titles").
    def expand(text):
        text = re.sub(r"\b(no|without|avoid) ((?:(?:logos?|text|titles?|captions?|cuts?|music|sound|voiceover|"
                      r"subtitles?|narration)(?:, *| (?:and|or) ))+)(?=[a-z])", lambda m:
                      re.sub(r", *| (?:or|and) ", ", no ", m[0]), text)
        return re.sub(r"(?:不要|不加|别加|不用|无)(?:文字|字幕|标题|音乐|配乐|旁白|音效|水印|商标|转场)"
                      r"(?:和|、|或|以及)", lambda m: m[0] + "不要", text)
    query = expand(query)
    defaults = expand(". ".join(map(normalize, rules)))

    def applies(rule, override):
        return rule.search(query) or (not override.search(query) and rule.search(defaults))

    return (applies(_LOCKED, _MOTION) and not _NO_LOCK.search(query),
            applies(_CONTINUOUS, _MONTAGE), applies(_SILENT, _SOUND),
            applies(_NO_MUSIC, _SOUND), applies(_NO_TEXT, _TEXT))


def treatment(brief: str, length=None, shape=None, *, shot: Shot | None = None, rules=()):
    """Compose beats, not cuts. An explicit beat sheet keeps its own timings."""
    query = normalize(brief)
    length, shape = _format(brief, length, shape)
    locked, continuous, silent, no_music, no_text = _constraints(query, rules)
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
    terms, _ = concepts(query)
    marks = (.28, .76)
    if {"speed", "sports", "rhythm"} & terms.keys():
        marks = (.18, .72)
    elif {"calm", "slow", "gentle"} & terms.keys():
        marks = (.32, .70)
    steps = shot.beats if shot else _NEUTRAL
    beats = [dict(label=label, action=action) for label, action in zip(("Open", "Turn", "Resolve"), steps)]
    if length and not _timed(brief):
        edges = [0, *(round(length * ratio, 1) for ratio in marks), length]
        for beat, start, end in zip(beats, edges, edges[1:]):
            beat.update(start=start, end=end)
    return dict(beats=beats, directions=directions)


def search(brief: str, length=None, shape=None, *, pick=None, rules=()):
    """Return at most two relevant choices and a treatment for the selected one."""
    if not isinstance(brief, str) or not brief.strip():
        raise ValueError("describe what you want to see")
    if len(brief) > 16000:
        raise ValueError("use a shorter description for Video Prompts")
    if not isinstance(shape, (str, type(None))) or not isinstance(pick, (str, type(None))):
        raise ValueError("choose a valid shape and Video Prompt")
    query = normalize(brief)
    length, shape = _format(brief, length, shape)
    result = dict(brief=brief, length=length, shape=shape, matches=[], selected=None)
    if pick == "off" or _OPTOUT.search(query) or any(_OPTOUT.search(normalize(r)) for r in rules):
        return dict(result, status="off", message="Keep the original brief without examples.")
    if _EDIT.search(query) or re.search(r"https?://", query):
        return dict(result, status="original", message="Use the requested edit or supplied reference directly.")
    requested_length, requested_shape = _format(brief, None, None)
    if ((requested_length and length != requested_length) or (requested_shape and shape != requested_shape)):
        return dict(result, status="conflict",
                    message="The description and output settings disagree. Check the length and shape before adding an idea.")
    terms, omit = concepts(query)
    for rule in rules:
        _, avoid = concepts(rule)
        omit.update(avoid - terms.keys())
    locked, _, silent, no_music, _ = _constraints(query, rules)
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
    plan = treatment(brief, length, shape, shot=shots()[key], rules=rules)
    return dict(result, status="matched", selected=key, **plan)


def preview(brief, length, shape, rules):
    """Give the local form both alternatives in one round trip."""
    result = search(brief, length, shape, rules=rules)
    options = []
    for match in result["matches"]:
        beats = [dict(b, action=action) for b, action in zip(result["beats"], shots()[match["id"]].beats, strict=True)]
        plan = chinese.display(dict(result, selected=match["id"], beats=beats))
        options.append(dict(selected(plan), lang=plan.get("lang", "en"), beats=plan["beats"],
                            directions=plan["directions"], enhanced=enhanced(plan)))
    return dict(choices=options, message=None if options else chinese.display(result)["message"])


def selected(result):
    return next((m for m in result["matches"] if m["id"] == result["selected"]), None)


def format_beats(plan):
    steps = []
    unit = " 秒" if plan.get("lang") == "zh" else "s"
    for b in plan["beats"]:
        span = f"{b['start']:g}–{b['end']:g}{unit}" if "start" in b else b["label"]
        steps.append(f"{span} {b['action']}")
    joiner = "\n" if plan.get("lang") == "zh" else " "
    return joiner.join([*steps, *plan["directions"]])


def enhanced(result):
    """A portable version for a generator. Never send a URL, a second choice or an agent instruction."""
    result = chinese.display(result)
    if shot := selected(result):
        zh = result.get("lang") == "zh"
        unit = " 秒" if zh else "s"
        specs = [f"{result['length']:g}{unit}"] if result.get("length") else []
        if result.get("shape"):
            specs.append(result["shape"])
        prefix = (("，" if zh else ", ").join(specs) + ("。" if zh else ". ")) if specs else ""
        directions = [d for d in result["directions"]
                      if d.rstrip(".。").casefold() not in result["brief"].casefold()]
        text = format_beats(dict(result, directions=directions))
        return f"{result['brief']}\n\n{prefix}{shot['idea']}\n{text}"
    return result["brief"]


def report(result, *, compact=False):
    # Use canonical shot instructions for the agent run in either language.
    if not compact:
        result = chinese.display(result)
    shot = selected(result)
    if not shot:
        return result["message"] + (" " + result["question"] if "question" in result else "")
    if result.get("lang") == "zh":
        return chinese.report(result, format_beats(result))
    lines = ["Optional shot idea. Keep the brief and confirmed choices first. Borrow only the relevant action.",
             shot["idea"], format_beats(result), "Check the export. " + shot["check"],
             f"{shot['id']} ({shot['license']}) {shot['url']}"]
    if not compact:
        lines.insert(0, f"{shot['title']} ({', '.join(shot['why'])})")
        for match in result["matches"]:
            if match != shot:
                lines.extend([f"Alternative {match['id']} ({', '.join(match['why'])}). {match['idea']}",
                              f"{match['license']} {match['url']}"])
    return "\n".join(lines)
