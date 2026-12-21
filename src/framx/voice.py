"""Narration with measured sentence times. A local macOS voice is the default."""
import json
import re
import subprocess
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

from .sound import RATE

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


def narrate(text: str, output, voice: str | None = None, speed: float = 1.0, *, provider=None) -> dict:
    """Speak `text` into a WAV file at `output`. Returns its length, the voice, and each sentence's span."""
    lines = sentences(text)
    if not lines:
        raise ValueError("give the narration as text, in sentences")
    from . import feedback, records, voice_providers
    if not 0.6 <= speed <= 1.6:
        raise ValueError("speed: give 0.6 to 1.6")
    out = Path(output).expanduser()
    if out.suffix.lower() != ".wav":
        raise ValueError(f"{out.name}: write the narration to a .wav file")
    out.parent.mkdir(parents=True, exist_ok=True)
    engine = voice_providers.select(provider, voice, lang_of(text))
    note = records.made_path(out)
    if engine.cloud and (out.exists() or note.exists()):
        raise ValueError("Choose a new WAV path before requesting paid speech.")
    chunks, spans, at = [], [], 0.0
    with tempfile.TemporaryDirectory() as tmp, voice_providers.session(engine, out.parent.resolve(), lines) as speak:
        for k, (line, last) in enumerate(lines):
            directory = Path(tmp) / str(k)
            directory.mkdir()
            x = speak(line, directory, speed)
            if not len(x) or not np.isfinite(x).all():
                raise RuntimeError(f"{engine.name} returned no usable audio for sentence {k + 1}.")
            loud = np.flatnonzero(np.abs(x).max(axis=1) > 0.003)  # trim the quiet the voice leaves at both ends
            x = x[max(0, loud[0] - 480):loud[-1] + 2400] if len(loud) else x
            spans.append({"s": round(at, 3), "e": round(at + len(x) / RATE, 3), "text": line})
            gap = np.zeros((round((PARAGRAPH if last else BREATH) * RATE), 2), np.float32)
            chunks += [x, gap] if k < len(lines) - 1 else [x]
            at += (len(x) + len(gap)) / RATE
    full = np.concatenate(chunks)
    full *= 0.5 / max(1e-6, float(np.abs(full).max()))  # an even level; the mix sets the final loudness
    result = {"output": str(out), "duration": round(len(full) / RATE, 3), "provider":engine.name, "model":engine.model,
              "voice": engine.voice, "speed": speed, "lines": spans}
    record = {**result, "how":"narrate", "tool":"framx narrate", "ai_generated":engine.name != "say",
              "synthetic":True, "made_at":time.strftime("%Y-%m-%dT%H:%M:%S%z"),
              "usage":{"voice_chars":sum(len(line) for line,_ in lines) if engine.cloud else 0}}
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        wav, meta = Path(tmp) / "speech.wav", Path(tmp) / "speech.json"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes((np.clip(full, -1, 1) * 32767).astype(np.int16).tobytes())
        meta.write_text(json.dumps(record, indent=1, ensure_ascii=False))
        with feedback.locked():
            if engine.cloud and (out.exists() or note.exists()):
                raise ValueError("The target changed during synthesis. Existing files were left untouched.")
            wav.replace(out)
            meta.replace(note)
    return result


def report(r: dict) -> str:
    return "\n".join([f"wrote {r['output']}: {r['duration']:.2f} s, voice {r['voice']}"
                      + (f" at {r['speed']:g}x" if r["speed"] != 1 else ""),
                      f"Synthetic speech via {r['provider']}. Sentence times and voice details are in {Path(r['output']).name}.made.json.",
                      "sentences (start-end in the file):"]
                     + [f"  {x['s']:.2f}-{x['e']:.2f} {x['text']}" for x in r["lines"]]
                     + ["Put it in a timeline's audio with \"role\": \"voice\" and a \"start\"; music given \"under\" sits "
                        "below it. To caption it, index the file with index_video first."])
