"""Provider wire formats. Credentials, reservation, retries and local assets stay in generate."""

import os
import re
from urllib.parse import urlparse


def _name(value, setting):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}", value):
        raise ValueError(f"{setting} needs a name, without a URL or path.")
    return value


class Ark:
    name = "ark"
    seconds = 5
    lists_jobs = True

    def settings(self, base, defaults):
        return (os.getenv("FRAMX_GEN_BASE_URL") or base).strip().rstrip("/"), defaults

    def image_request(self, body):
        return "/images/generations", body

    def image_reply(self, reply):
        return reply

    def video_request(self, body):
        return "/contents/generations/tasks", body

    def task_id(self, reply, model):
        return reply.get("id")

    def poll(self, call, cfg, model, task_id):
        return call(cfg, "GET", f"/contents/generations/tasks/{task_id}")


class OpenAI(Ark):
    name = "openai"
    lists_jobs = False

    def settings(self, base, defaults):
        return "https://api.openai.com/v1", {"image": "gpt-image-2.5-flare", "video": None}

    def image_request(self, body):
        if body.get("image"):
            raise ValueError("The OpenAI adapter takes text prompts only. Remove references.")
        size = body.get("size", "auto")
        if size not in {"auto", "1024x1024", "1536x1024", "1024x1536"}:
            raise ValueError("OpenAI image size: use auto, 1024x1024, 1536x1024 or 1024x1536.")
        return "/images/generations", {k: v for k, v in body.items() if k != "watermark"}

    def video_request(self, body):
        raise ValueError("The OpenAI adapter makes pictures. Select ark or vertex for video.")


class Vertex(Ark):
    """Google's regional publisher endpoints. Operations return embedded media."""

    name = "vertex"
    seconds = 4
    lists_jobs = False

    def settings(self, base, defaults):
        project = _name(os.getenv("FRAMX_GEN_PROJECT", "").strip(), "FRAMX_GEN_PROJECT")
        region = os.getenv("FRAMX_GEN_REGION", "us-central1").strip()
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,48}", region):
            raise ValueError("FRAMX_GEN_REGION needs a region such as us-central1.")
        self.parent = f"projects/{project}/locations/{region}/publishers/google/models"
        return (
            f"https://{region}-aiplatform.googleapis.com/v1/{self.parent}",
            {"image": "imagen-4.0-generate-001", "video": "veo-3.1-generate-001"},
        )

    def image_request(self, body):
        if body.get("image") or body.get("background"):
            raise ValueError("Use a text prompt for Imagen. Remove references and transparent.")
        ratio = body.get("size", "1:1")
        if ratio not in ("1:1", "3:4", "4:3", "9:16", "16:9"):
            raise ValueError("Set Imagen size to 1:1, 3:4, 4:3, 9:16 or 16:9.")
        return f"/{body['model']}:predict", {
            "instances": [{"prompt": body["prompt"]}],
            "parameters": {"sampleCount": 1, "aspectRatio": ratio},
        }

    def image_reply(self, reply):
        rows = reply.get("predictions")
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            return {}
        return {"data": [{"b64_json": rows[0].get("bytesBase64Encoded")}], "usage": reply.get("usageMetadata")}

    def video_request(self, body):
        if body.get("draft") or any(item.get("role") not in (None, "first_frame") for item in body["content"]):
            raise ValueError(
                "Veo takes a prompt and an optional first image. Remove draft, references and last_image."
            )
        seconds, res = body["duration"], body["resolution"]
        if seconds not in (4, 6, 8) or res not in ("720p", "1080p") or (res == "1080p" and seconds != 8):
            raise ValueError("For Veo use 4, 6 or 8 seconds at 720p, or 8 seconds at 1080p.")
        ratio = body.get("ratio", "16:9")
        if ratio not in ("16:9", "9:16"):
            raise ValueError("Veo accepts ratio 16:9 or 9:16.")
        instance = {"prompt": body["content"][0]["text"]}
        if len(body["content"]) > 1:
            uri = body["content"][1]["image_url"]["url"]
            fmt, _, data = uri.removeprefix("data:").partition(";base64,")
            if fmt not in ("image/jpeg", "image/png") or not data:
                raise ValueError("Use PNG or JPEG for the first frame.")
            instance["image"] = {"mimeType": fmt, "bytesBase64Encoded": data}
        params = {
            "sampleCount": 1,
            "durationSeconds": seconds,
            "resolution": res,
            "aspectRatio": ratio,
            "generateAudio": body["generate_audio"],
        }
        return f"/{body['model']}:predictLongRunning", {"instances": [instance], "parameters": params}

    def task_id(self, reply, model):
        value = reply.get("name")
        prefix = f"{self.parent}/{model}/operations/"
        if (
            isinstance(value, str)
            and value.startswith(prefix)
            and re.fullmatch(r"[a-zA-Z0-9_-]+", value[len(prefix) :])
        ):
            return value
        return None

    def poll(self, call, cfg, model, task_id):
        if self.task_id({"name": task_id}, model) is None:
            raise ValueError("Use the full operation name for this Vertex project and model.")
        reply = call(cfg, "POST", f"/{model}:fetchPredictOperation", {"operationName": task_id})
        if not reply.get("done"):
            return {"status": "running"}
        if reply.get("error"):
            return {"status": "failed", "error": reply["error"]}
        result = reply.get("response") or {}
        videos = result.get("videos") or []
        if result.get("raiMediaFilteredCount") and not videos:
            return {"status": "failed", "error": {"message": "The media was filtered by the provider."}}
        data = videos[0].get("bytesBase64Encoded") if len(videos) == 1 and isinstance(videos[0], dict) else None
        return {
            "status": "succeeded",
            "content": {"b64": data},
            "model": model,
            "usage": result.get("usageMetadata"),
        }


PROVIDERS = {adapter.name: adapter for adapter in (Ark, OpenAI, Vertex)}


def configure(base, defaults, extra):
    name = (os.environ.get("FRAMX_GEN_PROVIDER") or "ark").strip().lower()
    if name not in PROVIDERS:
        raise ValueError(f"FRAMX_GEN_PROVIDER must be one of {', '.join(PROVIDERS)}.")
    if name != "ark" and (os.getenv("FRAMX_GEN_BASE_URL") or any(extra.values())):
        raise ValueError("Clear FRAMX_GEN_BASE_URL and FRAMX_GEN_EXTRA when switching from Ark.")
    adapter = PROVIDERS[name]()
    endpoint, models = adapter.settings(base, defaults)
    result = {"base": endpoint, "host": urlparse(endpoint).hostname, "provider": name}
    for kind, default in models.items():
        setting = f"FRAMX_GEN_{kind.upper()}_MODEL"
        model = (os.getenv(setting) or default) if default else None
        if name == "vertex":
            _name(model, setting)
        result[kind + "_model"] = model
    return result


def adapter(cfg):
    backend = PROVIDERS[cfg.get("provider", "ark")]()
    if isinstance(backend, Vertex):
        backend.parent = urlparse(cfg["base"]).path.removeprefix("/v1/")
    return backend
