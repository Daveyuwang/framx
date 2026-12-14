"""Find a small, reversible visual choice in the original brief. This pass stays local."""
import re
import unicodedata
from dataclasses import dataclass

from . import edit, render, timeline


@dataclass(frozen=True)
class Intent:
    locked: frozenset[str]
    opening: bool
    close: bool
    wide: bool
    payoff: bool
    brief: str


@dataclass(frozen=True)
class Option:
    move: str
    target: str
    values: tuple

    def answer(self, frame, reason):
        return dict(move=self.move, target=self.target, values=list(self.values), frame=frame, reason=reason)


def read(brief, *, targeted=True):
    """Recognise common constraints first. A cue can rank a choice but cannot unlock one."""
    text = unicodedata.normalize("NFKC", brief).casefold().replace("’", "'")
    has = lambda pattern: bool(re.search(pattern, text))
    locked = set()
    if has(r"\b(as is|unchanged|exactly|no (changes|edits)|do not change|don't change|keep everything)\b"
           r"|原样|不[许要做]?改|不动|别动|保持不变|照原|原封|只[需能]?(调整|改|做|修)"):
        locked.update(("time", "place", "frame", "pace"))
    if has(r"\b(logo|watermark|credit[s]?|subtitle[s]?|caption[s]?|disclaimer|lower.third|"
           r"throughout|always visible|entire time|whole time|all the way|full (length|duration))\b"
           r"|全程|全片显示|始终|一直|常驻|从头到尾|水印|角标|标志|字幕|署名|声明"):
        locked.update(("time", "place"))
    if has(r"\b(cent(?:er|re)(?:ed|d)?|middle|top|bottom|left|right|corner|aligned?|position|placement)\b"
           r"|正中|居中|中央|中间|左[上中下侧]|右[上中下侧]|顶部|底部|位置|对齐|上方|下方"):
        locked.add("place")
    if has(r"\d:\d|(?:at |for |from |after |直到|第|停留|显示|保留|出现|持续).{0,3}\d\s*(s\b|sec|秒|帧)|"
           r"(?:title|text|cut|片名|标题|切点|文字).{0,12}(?:\d|[一二三四五六七八九十半])\s*(s\b|sec|秒|帧)|"
           r"(?:title|text|words).{0,16}\b(?:start|opening|beginning|end|last|final|first)\b|"
           r"(?:片尾|最后|开头|结尾).{0,6}(片名|标题|字)|"
           r"(片名|标题|字).{0,6}(开头|片尾|最后|结尾|出现)|\b(first|last|final) (second|frame)|"
           r"\b(timing|timecode|beats?|sync|unbroken|real.time|speed|slow motion|no retim\w*|opening title|end title)\b"
           r"|速度|卡点|节拍|时长|原速|慢动作|同步|时间码"):
        locked.update(("time", "pace"))
    if has(r"\b(no|avoid|without|don't|do not|keep|preserve|fixed|locked|static|steady|still|never)\b"
           r".{0,24}\b(zoom\w*|cropp?\w*|fram\w*|camera|shot|motion|movement|pan\w*|push\w*|composition)\b"
           r"|\b(locked.off|uncropped|no reframing|full frame|tripod|locked|static)\b|固定|静止|不推|不拉|不裁|无运镜|"
           r"(别|不要|禁止|保留|保持|避免|不能).{0,6}(运镜|剪裁|缩放|裁|镜头|构图|拉近|推|变焦|画幅|完整)"):
        locked.add("frame")
    if has(r"\b(no|avoid|without|don't|do not|keep|preserve|fixed|locked)\b.{0,16}"
           r"\b(cut\w*|pace|rhythm|retim\w*|timing|duration|speed)\b|原节奏|保留.{0,4}(剪辑|切点|节奏)"):
        locked.add("pace")
    if has(r"\b(no|avoid|without|don't|do not|keep|preserve|fixed|locked)\b.{0,16}"
           r"\b(text|title|type|words|lettering)\b|[无没]字|别加字|不要.{0,4}(字|标题)|固定.{0,4}(字|标题)"):
        locked.update(("time", "place"))
    if has(r"\b(font|typeface|size|typography|font weight|bold|thin|kerning|background|backing|outline|"
           r"box|fade|lettering|subtle title|small title|tiny title|branding)\b"
           r"|字体|字号|字重|字距|文字大小|标题大小|小字|加粗|加黑|描边|底色|底框|背景框|淡[入出]|品牌"):
        locked.add("style")
    wide = has(r"\b(wide|negative space|distant|immense|vast|habitat|landscape|whole|space|horizon)\b"
               r"|留白|开阔|空旷|辽阔|远景|全景|全貌|环境|空间|广角|别拉近")
    close = has(r"\b(close|closer|intimate|portrait|spot|focus|detail\w*|emphasize|tactile|isolate)\b"
                r"|靠近|近景|特写|细节|看清|突出|发现|聚焦|记住|拉近")
    payoff = has(r"\b(end(ing)?|reveal|build|climax|payoff|finish|discover|teaser|punch|impact)\b"
                 r"|最终|最后|结尾|落点|收尾|高潮|揭晓|冲击|预告|爆发|发现|悬念")
    opening = has(r"\b(open(er|ing)?|introduc\w*|start|intro|begin\w*)\b|开场|开头|片头|开篇")
    return Intent(frozenset(locked), targeted and opening, targeted and close and not wide,
                  wide, targeted and payoff, text if targeted else "")


def eligible(n):
    """Sampling a sparse board is unsafe for dense edits, dialogue or overlapping graphics."""
    return (1 <= n["duration"] <= 20 and 1 <= len(n["video"]) <= 6 and timeline.rate(n) >= 8
            and not any(n[k] for k in ("caption_file", "captions", "subtitles", "filters", "snap"))
            and len(n["overlays"]) <= 1 and all(o["kind"] == "text" for o in n["overlays"])
            and not any(a["role"] == "voice" for a in n["audio"])
            and all(c["kind"] in ("clip", "image", "freeze") and not c["transition"]
                    and not c["filters"] and not timeline.split(c)
                    and (c["mute"] or c["kind"] != "clip") for c in n["video"]))


def named_title(n, intent, x, y):
    """Offer one treatment only for a short, explicitly named film title with room to grow."""
    o = n["overlays"][0]
    name = unicodedata.normalize("NFKC", o["text"]).casefold().strip()
    if ("style" in intent.locked or "time" in intent.locked or "place" in intent.locked
            or not 2 <= len(name) <= 16 or name not in intent.brief
            or not re.search(r"(?:《|[“\"‘]|\b(?:titled|called|named|for|title)\s+)" + re.escape(name) +
                             r"(?:[》”\"’]|\b)", intent.brief)
            or not o.get("bold", True) or o.get("color", "#FFFFFF").upper() != "#FFFFFF"
            or o["opacity"] != 1 or o.get("background") not in (None, "#101010BF", "#000000BF")):
        return None
    # A small, persistent label can read as a subtitle even when no glyph is clipped.
    start, end = o["start"], o["end"]
    w, h = n["size"]
    units = edit.width(name)
    size = round(min(.125 if units <= 6 else .11, .62 * w / (min(w, h) * .58 * units)), 3)
    fade = o["fade"] or (.16 if end - start >= 2.4 else 0)
    if size < o["size"] * 1.22 or end - start < max(1.4, units / 7 + 2 * fade):
        return []
    hold = max(2.6, units / 7 + 1.2, 2 * fade + 2)
    # Preserve deliberate entrances and exits. Only release the frame on a full-length label.
    if start < .1 and end >= n["duration"] - .1 and end - start >= hold + 1.2:
        length = round(min(end - start, max(hold, min(3.4, .47 * n["duration"]))), 3)
        if intent.payoff and not intent.opening:
            start = round(end - length, 3)
        else:
            end = round(start + length, 3)
    # A larger font alone is a style preference. Preserve a deliberately timed, unboxed title.
    if not o.get("background") and (start, end) == (o["start"], o["end"]):
        return []
    return [Option("title", "t1", (start, end, size, fade, x, y))]


def apply(option, frame, controls, frames, tl, n):
    """Resolve a local choice. The model can cite a visible frame but never supplies these values."""
    if option.move != "title":
        from . import self_review
        return self_review.edit(option.answer(frame, "Preview"), controls, frames, tl, n)
    start, end, size, fade, x, y = option.values
    old = n["overlays"][0]
    rate = timeline.rate(n)
    a, b = timeline.overlay_frames(old, rate)
    if (option.target != "t1" or "t1" not in controls or len(n["overlays"]) != 1
            or frame not in frames or not a <= frame < b or not old["start"] <= start < end <= old["end"]
            or not old["size"] < size <= .125 or not .15 <= x <= .85 or not .095 <= y <= .905
            or end - start < max(1.4, edit.width(old["text"]) / 7 + 2 * fade)):
        raise ValueError("The suggested edit is outside the review controls. Your edit is unchanged.")
    title = dict(tl["overlays"][0], start=start, end=end, size=size, fade=fade, position=[x, y], background=None)
    return {"overlays": [title]}, (a, min(b, n["frames"]))


def title_options(n, intent):
    """Protect reading time, wording and all explicit style constraints."""
    if not n["overlays"]:
        return []
    title, duration = n["overlays"][0], n["duration"]
    a, b = timeline.overlay_frames(title, timeline.rate(n))
    if b - a < 3:
        return []
    if ("\n" in title["text"] or edit.width(title["text"]) > 36 or title["opacity"] < .65
            or title["size"] < .035 or title["size"] > .16):
        return []
    start, end = title["start"], title["end"]
    position = title["position"]
    x = .5 if isinstance(position, str) else position[0]
    y = render.text_y(title, n, None)
    # Avoid treating a persistent logo in a corner as an editorial title.
    if not (.22 <= x <= .78 and .095 <= y <= .905):
        return []
    treatment = named_title(n, intent, x, y)
    if treatment is not None:
        return treatment
    options = []
    hold = max(1.8, edit.width(title["text"]) / 12 + 2 * title["fade"], 2 * title["fade"] + 1.2)
    if "time" not in intent.locked and end - start >= max(hold + 1, .68 * duration):
        length = round(max(hold, min(2.4, duration / 3)), 3)
        early, late = (start, round(start + length, 3)), (round(end - length, 3), end)
        if intent.opening and not intent.payoff:
            early, late = late, early
        spans = (late,) if intent.opening != intent.payoff else (late, early)
        for span in spans:
            if 0 <= span[0] < span[1] <= duration:
                options.append(Option("time", "t1", span))
    if not options and "place" not in intent.locked:
        if .31 < y < .69:
            options = [Option("place", "t1", (.5, dest)) for dest in (.18, .8)]
        elif .4 <= x <= .6 and .1 <= y <= .9:
            # For a title already above or below the subject, keep its height.
            options = [Option("place", "t1", (dest, y)) for dest in (.32, .68)]
    return options


def options(n, intent):
    if not eligible(n):
        return []
    choices = title_options(n, intent) or shot_options(n, intent)
    if (not choices and not n["overlays"] and len(n["video"]) == 1 and intent.payoff
            and not intent.wide and not intent.locked.intersection(("frame", "place")) and n["size"][0] <= n["size"][1]):
        shot = n["video"][0]
        if (shot.get("source") and shot["kind"] == "clip" and shot["fit"] == "crop"
                and shot["focus"] != "follow" and shot["zoom"] and max(shot["zoom"]) <= 1.35):
            return [Option("balance", "v1", ())]
    return choices


def shot_options(n, intent):
    """Offer a small push or release at the existing anchor. Never replace an active track."""
    options = []
    if "frame" not in intent.locked:
        for i, shot in enumerate(n["video"]):
            if (shot["fit"] != "crop" or shot["focus"] == "follow" or shot["frames"] < timeline.rate(n) * 1.5):
                continue
            z0, z1 = shot["zoom"] or [1., 1.]
            if max(z0, z1) > 1.35:
                continue
            if intent.wide:
                if max(z0, z1) < 1.12:
                    continue
                zoom = (1., 1.)
            elif intent.close or (intent.payoff and i == len(n["video"]) - 1 and z0 == z1 == 1):
                if z1 < z0 or z1 > 1.21:
                    continue
                zoom = (z0, round(min(1.33, z1 + (.19 if intent.close else .14)), 3))
            elif max(z0, z1) == 1:
                zoom = (1., 1.13)
            else:
                continue
            options.append(Option("frame", f"v{i+1}", (*shot["focus"], *zoom)))
    if intent.payoff:
        options.reverse()
    if (len(n["video"]) == 2 and not n["overlays"] and intent.payoff and "pace" not in intent.locked
            and not n["fade_in"] and not n["fade_out"]):
        first, last = n["video"]
        rate = timeline.rate(n)
        if first["frames"] > last["frames"] * 1.25 and last["frames"] >= rate:
            by = min(round(.5 * rate), int(.18 * last["frames"]))
            if by >= .2 * rate:
                options.insert(0, Option("pace", "v1", (float((last["start"] - by) / rate),)))
    return options[:1]
