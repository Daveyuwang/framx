"""Respect opt-outs for the built-in examples and the separate Video Prompts catalogue."""
import re
import unicodedata

_OPTOUT = re.compile(
    r"\b(?:no|skip|without|avoid|ignore|disable|(?:don't|do not|never) (?:use|add|search for|look up|look for|fetch|find|suggest|include|offer|give me|show me)) "
    r"(?:(?:any|all|outside|external|shot|video|prompt|more|extra|additional|other|the|our|your|local|saved|ai) )*(?:references?|refs?|examples?|suggestions?|templates?|prompts?|inspiration|shot ideas?)\b"
    r"|\b(?:don't|do not|never) (?:rewrite|improve|enhance|change|expand|modify) (?:(?:the|my|this|original) )*(?:brief|prompt|description)\b"
    r"|\b(?:keep|leave) (?:my |the )?(?:original )?(?:prompt|brief|description) (?:as is|alone|unchanged|verbatim|intact)\b"
    r"|\b(?:use only my|stick to my|follow only my) (?:brief|prompt|references?)\b"
    r"|(?:不用|不加|不要|无需|别|禁止|不使用|不需要|跳过|不看|不必)(?:再|任何|额外|外部|视频|其他|新的|加|找|给我|使用|用|引入|推荐|加上|借鉴|检索|套|举|提供|搜索)*(?:参考|示例|样例|例子|范例|模板|提示词|建议|灵感)"
    r"|(?:不要|别|不用|无需|禁止)(?:帮我|再|用|使用)?(?:润色|改写|增强|扩写|修改提示词| *video prompts?)"
    r"|只(?:用|按)(?:我的|我给的|我自己的|原始)(?:描述|说明|提示词|要求|参考)|(?:保持|保留)(?:我的|原始)?(?:描述|提示词)(?:不变|原样)"
)
_EDIT = re.compile(
    r"\b(?:fix|correct|replace|rename|translate|remove|delete|update|retime|sync|change|adjust|edit|trim|shorten|crop|mute|export|transcribe)\b"
    r".{0,48}\b(?:a name|name|typo|title|word|spelling|captions?|subtitles?|transcript|timecode|voiceover|audio|volume|logo|file|footage|clips?|recordings?|existing shots?|recorded shots?)\b"
    r"|\b(?:only|just) (?:trim|cut|crop|export|replace|rename|fix|mute|correct|edit)\b"
    r"|\b(?:cut|trim|remove|transcribe|export|mute|crop)\b.{0,25}\b(?:from|out of|my|existing|recorded|section|segment)\b"
    r"|(?:剪掉|剪去|删除|导出|转码|截掉|裁掉|截取|压缩|静音处理).{0,48}(?:段|画面|片段|视频|文件|录音|录像|镜头)"
    r"|\b(?:shorten|trim|crop|slow down|speed up|lengthen)\b.{0,32}\b(?:shots?|scenes?|videos?|intro|outro)\b"
    r"|\b(?:cut out|cut off|trim out|copy my|re export|use my existing)\b"
    r"|\b(?:colou?r grade|stabili[sz]e|transcode|denoise|upscale|reframe|brighten|darken|sharpen|retouch)\b.{0,48}\b(?:file|footage|clip|video|recording)\b"
    r"|\b(?:take|strip|pull|cut|filter)\b.{0,35}\b(?:audio|music|sound|noise|vocals?|voiceover|captions?)\b.{0,12}\b(?:from|out|off)\b"
    r"|(?:只|仅)(?:需|需要|要)?(?:把|将|对).{0,32}(?:片段|片子|原片|素材|视频|录屏|音频|音轨|录音|字幕).{0,25}(?:去|降|修|调|删|改|剪|裁|处理|转|提取|放大|缩小)"
    r"|(?:原片|原素材|原视频|原镜头|其余部分|剩下的)(?:都)?(?:不动|不变|保留)|保留原(?:片|素材|视频|镜头)"
    r"|(?:开头|结尾|最后|前|后).{0,8}(?:秒|分钟|帧|段)(?:钟)?(?:给我|全部|都)?(?:去掉|删掉|剪掉|拿掉|切掉|删除)"
    r"|(?:字幕|旁白|文案|台词|对白|标题).{0,12}(?:翻译|校对|替换|换成)|(?:导出|转码|压缩).{0,32}(?:广告|短片|成片|影片)"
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
