"""Narration: a script spoken by a voice on this Mac, as a sound file with the time of every sentence.

Each sentence is spoken on its own, so its start and end in the file are exact, then the sentences are joined
with a short breath between them and a longer one between paragraphs. The speech comes from the system's own
voices (`say`), so nothing leaves the Mac and nothing needs installing."""
import re
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

from .sound import RATE, decode

BREATH, PARAGRAPH = 0.28, 0.65  # seconds of quiet between sentences and between paragraphs
VOICES = ("Samantha", "Daniel", "Alex", "Karen", "Moira")  # system voices that read English plainly


def voices(lang: str | None = "en") -> list[str]:
    """The voices installed on this Mac for a language (en, zh, fr, ...; None: every language), the plain
    reading voices first; for Chinese, mainland voices first."""
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    code = lang or "[a-z]{2,3}"
    found = [(m[1].strip(), m[2]) for line in out.splitlines() if (m := re.match(rf"(.+?)\s+({code}[_-][A-Z0-9]{{2,3}})\s+#", line))]
    first = [v for v in (*VOICES, "Tingting", "Kyoko") if v in dict(found)] + [v for v, region in found if region in ("zh_CN", "ja_JP")]
    return list(dict.fromkeys(first + sorted(v for v, _ in found)))


def lang_of(text: str) -> str:
    return "ja" if re.search(r"[\u3040-\u30ff]", text) else "zh" if re.search(r"[\u4e00-\u9fff]", text) else "en"


def sentences(text: str) -> list[tuple[str, bool]]:
    """(sentence, whether it ends a paragraph) for a script."""
    out = []
    for para in re.split(r"\n\s*\n", text.strip()):
        parts = re.findall(r".+?(?:[。！？]+[”」』]*|[.!?…]+[\"')\]]*(?=\s|$)|$)", " ".join(para.split()))
        parts, raw = [], [p.strip() for p in parts if p.strip()]
        for p in raw:  # "Dr." and "St." do not end a sentence
            if parts and re.search(r"\b(Mr|Mrs|Ms|Dr|St|Prof|vs|No|Jr|Sr)\.$", parts[-1]):
                parts[-1] += " " + p
            else:
                parts.append(p)
        out += [(p, k == len(parts) - 1) for k, p in enumerate(parts)]
    return out


def narrate(text: str, output, voice: str | None = None, speed: float = 1.0) -> dict:
    """Speak `text` into a WAV file at `output`. Returns its length, the voice, and each sentence's span."""
    lines = sentences(text)
    if not lines:
        raise ValueError("give the narration as text, in sentences")
    lang = lang_of(text)
    if voice and voice not in voices(None):  # any installed voice, in any language: the caller knows the text
        raise ValueError(f"voice {voice!r} is not installed; for this text this Mac has {', '.join(voices(lang)[:12])}")
    have = voices(lang)
    if not voice and not have:
        raise RuntimeError(f"this Mac has no {'English' if lang == 'en' else 'Chinese' if lang == 'zh' else 'Japanese'} voice "
                           "installed: add one in System Settings, Accessibility, Spoken Content, or pass a voice")
    voice = voice or have[0]
    if not 0.6 <= speed <= 1.6:
        raise ValueError("speed: give 0.6 to 1.6")
    out = Path(output).expanduser()
    if out.suffix.lower() != ".wav":
        raise ValueError(f"{out.name}: write the narration to a .wav file")
    out.parent.mkdir(parents=True, exist_ok=True)
    chunks, spans, at = [], [], 0.0
    with tempfile.TemporaryDirectory() as tmp:
        for k, (line, last) in enumerate(lines):
            aiff = Path(tmp) / f"{k}.aiff"
            r = subprocess.run(["say", "-v", voice, "-r", str(round(175 * speed)), "-o", str(aiff), "-f", "-"],
                               input=line, capture_output=True, text=True)
            if r.returncode or not aiff.exists():
                raise RuntimeError(f"the voice {voice} could not speak {line[:60]!r}: {r.stderr.strip()[-200:]}")
            x = decode(aiff)
            loud = np.flatnonzero(np.abs(x).max(axis=1) > 0.003)  # trim the quiet the voice leaves at both ends
            x = x[max(0, loud[0] - 480):loud[-1] + 2400] if len(loud) else x
            spans.append({"s": round(at, 3), "e": round(at + len(x) / RATE, 3), "text": line})
            gap = np.zeros((round((PARAGRAPH if last else BREATH) * RATE), 2), np.float32)
            chunks += [x, gap] if k < len(lines) - 1 else [x]
            at += (len(x) + len(gap)) / RATE
    full = np.concatenate(chunks)
    full *= 0.5 / max(1e-6, float(np.abs(full).max()))  # an even level; the mix sets the final loudness
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(full, -1, 1) * 32767).astype(np.int16).tobytes())
    return {"output": str(out), "duration": round(len(full) / RATE, 3), "voice": voice, "speed": speed, "lines": spans}


def report(r: dict) -> str:
    return "\n".join([f"wrote {r['output']}: {r['duration']:.2f} s, voice {r['voice']}"
                      + (f" at {r['speed']:g}x" if r["speed"] != 1 else ""),
                      "sentences (start-end in the file):"]
                     + [f"  {x['s']:.2f}-{x['e']:.2f} {x['text']}" for x in r["lines"]]
                     + ["Put it in a timeline's audio with \"role\": \"voice\" and a \"start\"; music given \"under\" sits "
                        "below it. To caption it, index the file with index_video first."])
