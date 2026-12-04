"""Optional second listener in the cloud: any OpenAI-compatible chat endpoint whose model takes audio
input. Set FRAMX_CLOUD_BASE_URL (for example https://api.example.com/v1), FRAMX_CLOUD_API_KEY and
FRAMX_CLOUD_MODEL; FRAMX_CLOUD_EXTRA is JSON merged into every request body, for provider options.
Only short clips are ever sent, never a whole file."""
import base64
import json
import os
from urllib.parse import urlparse

import httpx

from .media import mp3


class CloudError(Exception):
    pass


def config() -> dict | None:
    base, key, model = (os.environ.get(f"FRAMX_CLOUD_{k}", "").strip() for k in ("BASE_URL", "API_KEY", "MODEL"))
    if not (base and key and model):
        return None
    try:
        extra = json.loads(os.environ.get("FRAMX_CLOUD_EXTRA") or "{}")
    except ValueError as e:
        raise ValueError(f"FRAMX_CLOUD_EXTRA is not JSON: {e}") from None
    if not isinstance(extra, dict):
        raise ValueError("FRAMX_CLOUD_EXTRA must be a JSON object")
    return {"base": base.rstrip("/"), "key": key, "model": model, "extra": extra, "host": urlparse(base).hostname}


def listen(cfg: dict, samples, names: str = "", lang: str = "en") -> str:
    """The cloud model's blind verbatim transcript of a clip (16 kHz samples)."""
    data = base64.b64encode(mp3(samples)).decode()
    if lang == "en":
        lang_label = "English"
    else:
        from . import edit
        lang_label = edit.language(lang)
    prompt = (f"Transcribe this {lang_label} speech clip verbatim. " + (f"Names that may occur: {names}. " if names else "")
              + "Output only the words spoken.")
    body = {"model": cfg["model"], "stream": False, "temperature": 0.0, "modalities": ["text"],
            "messages": [{"role": "user", "content": [
                {"type": "input_audio", "input_audio": {"data": "data:;base64," + data, "format": "mp3"}},
                {"type": "text", "text": prompt}]}],
            **cfg["extra"]}
    try:
        r = httpx.post(f"{cfg['base']}/chat/completions", json=body, timeout=120,
                       headers={"Authorization": f"Bearer {cfg['key']}"})
    except httpx.HTTPError as e:
        raise CloudError(f"{type(e).__name__}: {e}") from None
    if r.status_code != 200:
        raise CloudError(f"HTTP {r.status_code} from {cfg['host']}: {r.text[:300]}")
    try:
        content = r.json()["choices"][0]["message"].get("content")
        if isinstance(content, list):
            text = "".join(x.get("text") or "" for x in content if isinstance(x, dict))
        elif isinstance(content, str):
            text = content
        elif content is None:
            text = ""
        else:
            raise TypeError("unexpected content type")
        return text.strip()
    except (ValueError, KeyError, IndexError, TypeError):
        raise CloudError(f"unexpected reply from {cfg['host']}: {r.text[:300]}") from None
