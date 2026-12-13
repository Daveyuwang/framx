"""Chinese presentation of the same reviewed shots. Ranking never depends on display copy."""
from functools import cache
import re

from .library import _rows

_INSTRUCTIONS = {
    "Lock the camera. Stage the change within the frame.": "固定机位，让变化发生在画面里。",
    "Keep one continuous take.": "一镜到底。",
    "Keep it silent.": "全片静音。",
    "No music.": "不要配乐。",
    "No added text.": "不加文字。",
    "Stage the action in depth so it reads in the narrow frame.": "画幅较窄，把动作往纵深安排。",
    "Keep the action clear of all four edges.": "主体动作与画面四边都留出间距。",
}
_MESSAGES = {
    "off": "保留原描述，不加参考。",
    "original": "按你指定的修改要求或参考链接处理。",
    "unmatched": "没找到合适的参考。可以直接使用原描述，或补充主体和动作。",
    "conflict": "描述里的时长或画幅与输出设置不一致。请先核对，再选拍法。",
}


def requested(brief):
    han = len(re.findall(r"[\u3400-\u9fff]", brief))
    return han > 0 and han * 2 >= len(re.findall(r"[a-zA-Z]+", brief))


@cache
def copybook():
    return {key: dict(title=title, idea=idea, steps=(first, middle, last), check=check)
            for key, title, idea, first, middle, last, check in _rows("shots.zh.txt")}


def display(result):
    if not requested(result["brief"]) or result.get("lang") == "zh":
        return result
    if not result["selected"]:
        return dict(result, lang="zh", message=_MESSAGES[result["status"]])
    book = copybook()
    steps = book[result["selected"]]["steps"]
    beats = [dict(beat, label=label, action=action) for beat, label, action in
             zip(result["beats"], ("开场", "变化", "收尾"), steps, strict=True)] if result["beats"] else []
    matches = []
    for item in result["matches"]:
        shot = book[item["id"]]
        matches.append(dict(item, title=shot["title"], idea=shot["idea"], check=shot["check"]))
    return dict(result, lang="zh", matches=matches, beats=beats, directions=[_INSTRUCTIONS[d] for d in result["directions"]])


def report(plan, text):
    item = next(m for m in plan["matches"] if m["id"] == plan["selected"])
    lines = [f"{item['title']}（{'、'.join(item['why'])}）", "以下拍法可选，原描述和已确认的偏好优先。",
             item["idea"], text, f"看片时，{item['check']}", f"{item['id']} ({item['license']}) {item['url']}"]
    for other in plan["matches"]:
        if other != item:
            lines.extend([f"另一种拍法 {other['id']}（{'、'.join(other['why'])}）。{other['idea']}",
                          f"{other['license']} {other['url']}"])
    return "\n".join(filter(None, lines))
