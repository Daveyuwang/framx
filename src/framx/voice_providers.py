"""One sentence of stereo PCM per call, with an explicit boundary for paid speech."""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from .sound import decode


class Say:
    name, model = "say", "macOS say"
    cloud = False

    def __init__(self, voice, lang):
        from .voice import voices

        have = voices(lang)
        if voice and voice not in have and voice not in voices(None):
            raise ValueError(f"voice {voice!r} is not installed. Available choices include {', '.join(have[:12])}.")
        if not voice and not have:
            raise RuntimeError(f"No {lang} voice installed. Choose a voice in System Settings, Accessibility.")
        self.voice = voice or have[0]

    def speak(self, line, directory, speed):
        path = directory / "line.aiff"
        args = ["say", "-v", self.voice, "-r", str(round(175 * speed)), "-o", str(path), "-f", "-"]
        for tries_left in (1, 0):  # macOS can lose the message that a line is done, and `say` then waits forever
            try:
                result = subprocess.run(args, input=line, capture_output=True, text=True, timeout=30 + len(line) / 4)
                break
            except subprocess.TimeoutExpired:
                if not tries_left:
                    raise RuntimeError(f"macOS did not finish a line with the voice {self.voice}. Try again.") from None
        if result.returncode or not path.exists():
            raise RuntimeError(f"Voice {self.voice} failed. {result.stderr.strip()[-200:]}")
        return decode(path)


class Piper:
    name, cloud = "piper", False

    def __init__(self, voice, lang):
        self.binary = shutil.which(os.getenv("FRAMX_PIPER_BIN") or "piper")
        self.path = Path(os.getenv("FRAMX_VOICE_MODEL") or "").expanduser().resolve()
        if (
            not self.binary
            or self.path.suffix != ".onnx"
            or not self.path.is_file()
            or not Path(str(self.path) + ".json").is_file()
        ):
            raise ValueError(
                "Piper needs an installed piper command and a local FRAMX_VOICE_MODEL=.onnx with its .onnx.json."
            )
        self.model = self.path.name
        self.voice = voice or os.getenv("FRAMX_VOICE_ID") or "0"
        if not re.fullmatch(r"\d{1,5}", self.voice):
            raise ValueError("Give a numeric Piper speaker ID, for example 0.")

    def speak(self, line, directory, speed):
        path = directory / "line.wav"
        args = [self.binary, "-m", str(self.path), "-f", str(path)]
        if self.voice != "0":
            args += ["-s", self.voice]
        try:
            result = subprocess.run(args, input=line + "\n", capture_output=True, text=True, timeout=180)
        except (subprocess.TimeoutExpired, OSError):
            raise RuntimeError("The local Piper command did not finish.") from None
        if result.returncode or not path.is_file():
            raise RuntimeError("Piper could not synthesize this line. Check the local model and speaker ID.")
        return decode(path, speed=speed)


class ElevenLabs:
    name, cloud = "elevenlabs", True

    def __init__(self, voice, lang):
        self.key = os.getenv("FRAMX_VOICE_API_KEY", "").strip()
        self.voice = voice or os.getenv("FRAMX_VOICE_ID", "").strip()
        self.model = os.getenv("FRAMX_VOICE_MODEL") or "eleven_multilingual_v2"
        if (
            not self.key
            or not re.fullmatch(r"[\w-]{1,100}", self.voice, re.ASCII)
            or not re.fullmatch(r"[\w.-]{1,100}", self.model, re.ASCII)
        ):
            raise ValueError("ElevenLabs needs FRAMX_VOICE_API_KEY, a voice ID and a model name.")
        if "generate" in os.getenv("FRAMX_DISABLED_TOOLS", "").split(","):
            raise ValueError("Cloud speech is disabled for this run.")

    def speak(self, line, directory, speed):
        import httpx

        path = directory / "line.mp3"
        try:
            reply = httpx.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice}",
                headers={"xi-api-key": self.key, "Accept": "audio/mpeg"},
                json={"model_id": self.model, "text": line},
                timeout=120,
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise Unsent("Could not connect to ElevenLabs. No characters charged locally for this line.") from None
        except httpx.HTTPError:
            raise RuntimeError(
                "ElevenLabs may have received the line. It stays counted. Check usage before retrying."
            ) from None
        if 400 <= reply.status_code < 500:
            raise Unsent(f"ElevenLabs declined the line (HTTP {reply.status_code}).")
        if reply.status_code != 200 or not reply.content:
            raise RuntimeError(
                "ElevenLabs sent no usable audio. The line stays counted. Check usage before retrying."
            )
        path.write_bytes(reply.content)
        return decode(path, speed=speed)


class Unsent(RuntimeError):
    """A line known to have failed before synthesis."""


PROVIDERS = {cls.name: cls for cls in (Say, Piper, ElevenLabs)}


def select(provider, voice, lang):
    configured = (os.getenv("FRAMX_VOICE_PROVIDER") or "say").strip().lower()
    if configured not in PROVIDERS:
        raise ValueError(f"FRAMX_VOICE_PROVIDER must be one of {', '.join(PROVIDERS)}.")
    # Configuring a cloud voice must never turn existing local calls into uploads.
    name = provider or ("say" if PROVIDERS[configured].cloud else configured)
    if name not in PROVIDERS:
        raise ValueError(f"Unknown voice provider. Choose {', '.join(PROVIDERS)}.")
    if PROVIDERS[name].cloud and configured != name:
        raise ValueError(f"Set FRAMX_VOICE_PROVIDER={name} before requesting paid cloud speech.")
    return PROVIDERS[name](voice, lang)


@contextmanager
def session(engine, folder, lines):
    """Reserve the full script once. Return only unsent lines on failure."""
    if not engine.cloud:
        yield engine.speak
        return
    from .generate import book_voice

    at = time.time()
    remaining = sum(len(line) for line, _ in lines)
    book_voice(folder, remaining, at)

    def speak(line, directory, speed):
        nonlocal remaining
        remaining -= len(line)
        try:
            return engine.speak(line, directory, speed)
        except Unsent:
            remaining += len(line)
            raise

    try:
        yield speak
    finally:
        if remaining:
            book_voice(folder, -remaining, at)
