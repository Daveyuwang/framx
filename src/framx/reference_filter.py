"""Respect opt-outs for the built-in examples and the separate Video Prompts catalogue."""
import re
import unicodedata

_LATIN = re.compile("[a-z]")


def _chinese(*rules):
    # Look only where a phrase can begin. Match at every possible start so cues can overlap.
    initials = {word[0] for words, _ in rules for word in words.split()}
    starts = re.compile("[" + "".join(sorted(initials)) + "]")
    pattern = re.compile("|".join(f"(?:{words.replace(' ', '|')}){tail}" for words, tail in rules))

    def matches(text):
        return any(pattern.match(text, m.start()) for m in starts.finditer(text))

    return matches


def _matches(text, english, chinese):
    if text.isascii():
        return bool(english.search(text))
    return bool(chinese(text) or (_LATIN.search(text) and english.search(text)))


_OPTOUT_EN = re.compile(
    r"\b(?:(?:no|skip|without|avoid|ignore|disable|(?:don't|do not|never) (?:use|add|search for|look up|look for|fetch|find|suggest|include|offer|give me|show me)) "
    r"(?:(?:any|all|outside|external|shot|video|prompt|more|extra|additional|other|the|our|your|local|saved|ai) )*(?:references?|refs?|examples?|suggestions?|templates?|prompts?|inspiration|shot ideas?)\b"
    r"|(?:don't|do not|never) (?:rewrite|improve|enhance|change|expand|modify) (?:(?:the|my|this|original) )*(?:brief|prompt|description)\b"
    r"|(?:keep|leave) (?:my |the )?(?:original )?(?:prompt|brief|description) (?:as is|alone|unchanged|verbatim|intact)\b"
    r"|(?:use only my|stick to my|follow only my) (?:brief|prompt|references?)\b)"
)
_OPTOUT_ZH = _chinese(
    ("不用 不加 不要 无需 别 禁止 不使用 不需要 跳过 不看 不必", r"(?:再|任何|额外|外部|视频|其他|新的|加|找|给我|使用|用|引入|推荐|加上|借鉴|检索|套|举|提供|搜索)*(?:参考|示例|样例|例子|范例|模板|提示词|建议|灵感)"),
    ("不要 别 不用 无需 禁止", r"(?:帮我|再|用|使用)?(?:润色|改写|增强|扩写|修改提示词| *video prompts?)"),
    ("只", r"(?:用|按)(?:我的|我给的|我自己的|原始)(?:描述|说明|提示词|要求|参考)"),
    ("保持 保留", r"(?:我的|原始)?(?:描述|提示词)(?:不变|原样)"),
)
_EDIT_EN = re.compile(
    r"\b(?:(?:fix|correct|replace|rename|translate|remove|delete|update|retime|sync|change|adjust|edit|trim|shorten|crop|mute|export|transcribe)\b"
    r".{0,48}\b(?:a name|name|typo|title|word|spelling|captions?|subtitles?|transcript|timecode|voiceover|audio|volume|logo|file|footage|clips?|recordings?|existing shots?|recorded shots?)\b"
    r"|(?:only|just) (?:trim|cut|crop|export|replace|rename|fix|mute|correct|edit)\b"
    r"|(?:cut|trim|remove|transcribe|export|mute|crop)\b.{0,25}\b(?:from|out of|my|existing|recorded|section|segment)\b"
    r"|(?:shorten|trim|crop|slow down|speed up|lengthen)\b.{0,32}\b(?:shots?|scenes?|videos?|intro|outro)\b"
    r"|(?:cut out|cut off|trim out|copy my|re export|use my existing)\b"
    r"|(?:colou?r grade|stabili[sz]e|transcode|denoise|upscale|reframe|brighten|darken|sharpen|retouch)\b.{0,48}\b(?:file|footage|clip|video|recording)\b"
    r"|(?:take|strip|pull|cut|filter)\b.{0,35}\b(?:audio|music|sound|noise|vocals?|voiceover|captions?)\b.{0,12}\b(?:from|out|off)\b"
    r"|(?:install|installing|update|configure)\b.{0,32}\b(?:app|driver|software)\b)"
)
_EDIT_ZH = _chinese(
    ("剪掉 剪去 删除 导出 转码 截掉 裁掉 截取 压缩 静音处理", r".{0,48}(?:段|画面|片段|视频|文件|录音|录像|镜头)"),
    ("只 仅", r"(?:需|需要|要)?(?:把|将|对).{0,32}(?:片段|片子|原片|素材|视频|录屏|音频|音轨|录音|字幕).{0,25}(?:去|降|修|调|删|改|剪|裁|处理|转|提取|放大|缩小)"),
    ("原片 原素材 原视频 原镜头 其余部分 剩下的", r"(?:都)?(?:不动|不变|保留)"),
    ("保留原", r"(?:片|素材|视频|镜头)"),
    ("开头 结尾 最后 前 后", r".{0,8}(?:秒|分钟|帧|段)(?:钟)?(?:给我|全部|都)?(?:去掉|删掉|剪掉|拿掉|切掉|删除)"),
    ("字幕 旁白 文案 台词 对白 标题", r".{0,12}(?:翻译|校对|替换|换成)"),
    ("导出 转码 压缩", r".{0,32}(?:广告|短片|成片|影片)"),
    ("只做 只需 只要 仅做", r"(?:调色|降噪|防抖|转码)"),
    ("录像 视频 素材 录屏", r".{0,18}(?:转成|转码|降噪|防抖|调色)"),
    ("只", r"(?:需|要)?(?:改|修|剪|裁|删|换|调|导出|转码|去掉|翻译)"),
    ("字幕 错字 片名 名字 音量 音轨 错别字", r".{0,20}(?:改|修|删|调|替换)"),
    ("改 修正 纠正 换 删除 删掉 调节 翻译 校对 同步 去掉", r".{0,20}(?:字幕|错字|片名|名字|音量|音轨|错别字)"),
)


def normalize(text):
    return re.sub(r"[\s_\-‐‑–—]+", " ", unicodedata.normalize("NFKC", text).casefold().replace("’", "'")).strip()


def opted_out(query, rules=()):
    return _matches(query, _OPTOUT_EN, _OPTOUT_ZH) or any(
        _matches(normalize(rule), _OPTOUT_EN, _OPTOUT_ZH) for rule in rules)


def supplied(query):
    """The user is editing existing material or has already supplied a reference."""
    return "https://" in query or "http://" in query or _matches(query, _EDIT_EN, _EDIT_ZH)
