"""Respect opt-outs for the built-in examples and the separate Video Prompts catalogue."""
import re
import unicodedata

_OPTOUT = re.compile(
    r"\b(?:no|skip|without|avoid|ignore|disable|(?:don't|do not|never) (?:use|add|search for|look up|fetch|find|suggest|include)) "
    r"(?:(?:any|all|outside|external|shot|video|prompt|more|extra|additional|other|the|our|your|local|saved|ai) )*(?:references?|refs?|examples?|suggestions?|templates?|prompts?)\b"
    r"|\b(?:don't|do not|never) (?:rewrite|improve|enhance|change|expand|modify) (?:(?:the|my|this|original) )*(?:brief|prompt|description)\b"
    r"|\b(?:keep|leave) (?:my |the )?(?:original )?(?:prompt|brief|description) (?:as is|alone|unchanged|verbatim|intact)\b"
    r"|\b(?:use only my|stick to my) (?:brief|prompt|references?)\b"
    r"|(?:不用|不加|不要|无需|别|禁止|不使用|不需要|跳过|不看)(?:再|任何|额外|外部|视频|其他|新的|加|找|给我|使用|用|引入|推荐|加上|借鉴|检索)*(?:参考|示例|样例|范例|模板|提示词|建议)"
    r"|(?:不要|别|不用|无需|禁止)(?:帮我|再|用|使用)?(?:润色|改写|增强|扩写|修改提示词| *video prompts?)"
    r"|只用(?:我的|我给的|我自己的|原始)(?:描述|提示词|要求|参考)|(?:保持|保留)(?:我的|原始)?(?:描述|提示词)(?:不变|原样)"
)
_EDIT = re.compile(
    r"\b(?:fix|correct|replace|rename|translate|remove|delete|update|retime|sync|change|adjust|edit|trim|shorten|crop|mute|export|transcribe)\b"
    r".{0,48}\b(?:a name|name|typo|title|word|spelling|captions?|subtitles?|transcript|timecode|voiceover|audio|volume|logo|file|footage|clip|recording)\b"
    r"|\b(?:only|just) (?:trim|cut|crop|export|replace|rename|fix|mute|correct|edit)\b"
    r"|\b(?:cut|trim|remove|transcribe|export|mute|crop)\b.{0,25}\b(?:from|out of|my|existing|recorded|section|segment)\b"
    r"|(?:剪掉|剪去|删除|导出|转码|截掉|裁掉|截取|压缩|静音处理).{0,48}(?:段|画面|片段|视频|文件|录音|录像|镜头)"
    r"|\b(?:cut out|cut off|trim out|copy my|re export|use my existing)\b"
    r"|\b(?:colou?r grade|stabili[sz]e|transcode|denoise|upscale|reframe)\b.{0,48}\b(?:file|footage|clip|video|recording)\b"
    r"|(?:只做|只需|只要|仅做)(?:调色|降噪|防抖|转码)|(?:录像|视频|素材|录屏).{0,18}(?:转成|转码|降噪|防抖|调色)"
    r"|\b(?:install|installing|update|configure)\b.{0,32}\b(?:app|driver|software)\b"
    r"|只(?:需|要)?(?:改|修|剪|裁|删|换|调|导出|转码|去掉|翻译)|(?:字幕|错字|片名|名字|音量|音轨|错别字).{0,20}(?:改|修|删|调|替换)"
    r"|(?:改|修正|纠正|换|删除|删掉|调节|翻译|校对|同步|去掉).{0,20}(?:字幕|错字|片名|名字|音量|音轨|错别字)"
)


def normalize(text):
    return re.sub(r"[\s_\-‐‑–—]+", " ", unicodedata.normalize("NFKC", text).casefold().replace("’", "'")).strip()


def opted_out(query, rules=()):
    return bool(_OPTOUT.search(query)) or any(_OPTOUT.search(normalize(rule)) for rule in rules)


def supplied(query):
    """The user is editing existing material or has already supplied a reference."""
    return bool(_EDIT.search(query)) or "https://" in query or "http://" in query
