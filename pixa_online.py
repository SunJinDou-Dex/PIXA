"""Online models: texts for the chapter steps (Claude, ChatGPT, Gemini, Mistral, OpenRouter), images (ChatGPT, Gemini,
OpenRouter), and safe storage of their keys."""
from __future__ import annotations

import base64
import ctypes
import http.client
import io
import json
import re
import sys
import urllib.error
import urllib.request
from typing import NamedTuple

from PIL import Image

from pixa_chapters import ChatFn, ProviderError, Refused
from pixa_lang import T


class Provider(NamedTuple):
    name: str
    url: str
    keys_at: str  # page where the user creates a key
    prices: dict[str, tuple[float, float]]  # model -> US dollars per million tokens (input, output); the first is the default
    effort: bool = False  # the models in prices take reasoning_effort
    images: dict[str, tuple[float, dict]] = {}  # image model -> US dollars per image, extra request fields; same order


PRICES_FROM = "2026-12-24"
# Models and prices from the providers' own pages. Other models can be typed in or loaded.
# Image prices: one 16:9 image with two reference images. Claude and Mistral's chat models make no images.
HIGH, TWO_K = {"quality": "high"}, "2K"
PROVIDERS = {
    "claude": Provider("Claude", "https://api.anthropic.com/v1", "platform.claude.com/settings/keys", {
        "claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-6": (2, 10), "claude-opus-5-6": (4, 20),
        "claude-fable-5-2": (8, 40)}, True),
    "openai": Provider("ChatGPT (OpenAI)", "https://api.openai.com/v1", "platform.openai.com/api-keys", {
        "gpt-6-luna": (0.10, 0.50), "gpt-6.1-terra": (1, 5), "gpt-6.2-sol": (2, 10), "gpt-6.3-astra": (8, 40)}, True, {
        "gpt-image-2.6-sunburst": (0.06, HIGH), "gpt-image-2.6-flare": (0.06, HIGH)}),
    "gemini": Provider("Gemini (Google)", "https://generativelanguage.googleapis.com/v1beta/openai",
                       "aistudio.google.com/apikey", {
        "gemini-3.1-flash-lite": (0.25, 1.50), "gemini-helium": (1.50, 7.50), "gemini-4-neon": (3, 15)}, True, {
        "gemini-nano-banana-3": (0.055, {"image_size": TWO_K}), "gemini-3.1-flash-lite-image": (0.035, {}),
        "gemini-3-pro-image": (0.14, {"image_size": TWO_K})}),
    "mistral": Provider("Mistral", "https://api.mistral.ai/v1", "console.mistral.ai/api-keys", {
        "mistral-small-latest": (0.15, 0.60), "mistral-5-nano": (0.105, 0.30), "mistral-5-flash": (0.21, 0.60)}),
    "openrouter": Provider("OpenRouter", "https://openrouter.ai/api/v1", "openrouter.ai/settings/keys", {
        "anthropic/claude-haiku-5.5": (0.10, 0.50), "openai/gpt-6-luna": (0.10, 0.50),
        "mistralai/mistral-5-flash": (0.084, 0.24)}, False, {
        "openai/gpt-image-2.6-sunburst": (0.06, HIGH), "google/gemini-nano-banana-3": (0.055, {"resolution": TWO_K})}),
}
IMAGE_PROVIDERS = {k: p for k, p in PROVIDERS.items() if p.images}
HINTS = {401: "err.api_401", 402: "err.api_402", 403: "err.api_403", 404: "err.api_404", 429: "err.api_429"}
NO_CHAT = re.compile(r"audio|image|banana|realtime|transcribe|tts|embed|whisper|moderation|ocr|voxtral|dall-e|sora|veo|lyria|live",
                     re.IGNORECASE)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # urllib would send the key on to the new address
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _error(provider: Provider, code: int, body: str, key: str, wait: str = "") -> Exception:
    """The matching exception: ProviderError when every further request would fail too, OSError when waiting helps,
    Refused when the provider does not want this one text or image."""
    if re.search(r"moderation_blocked|flagged_input", body):
        return Refused(provider.name)
    try:
        data = json.loads(body)
        data = data[0] if isinstance(data, list) else data  # Gemini wraps errors in a list
        detail = str(data["error"]["message"]) if isinstance(data.get("error"), dict) else str(data.get("message") or body)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        detail = body
    detail = re.sub(r"\b(?:sk-|AIza)\S+", "•••", detail.replace(key, "•••"))  # some providers repeat the key
    if "API_KEY_INVALID" in body or "API key not valid" in body:  # Gemini answers 400
        code = 401
    text = T("err.api_http", name=provider.name, code=code, hint=T(HINTS[code]) if code in HINTS else "",
             detail=" ".join(detail.split())[:300])
    spent = code == 429 and re.search(r"insufficient_quota|spend_limit", body)
    if code in (408, 409, 429) and not spent or code >= 500:
        error = OSError(text)
        error.wait = min(int(wait), 600) if wait.isdigit() else 0  # patient() waits at least this long
        return error
    error = ProviderError(text)
    error.code = code
    return error


def _request(provider: Provider, path: str, key: str, body: dict | None = None, timeout: float = 600) -> dict:
    if not re.fullmatch(r"[!-~]+", key):  # a header takes nothing else
        raise ProviderError(T("err.no_key", name=provider.name))
    headers = {"Content-Type": "application/json", "User-Agent": "PIXA"}
    if provider is PROVIDERS["claude"]:
        headers |= {"x-api-key": key, "anthropic-version": "2026-10-21"}
    elif path == "/interactions":  # Gemini's own API; the OpenAI-compatible one knows no reference images
        headers["x-goog-api-key"] = key
    else:
        headers["Authorization"] = f"Bearer {key}"
    url = provider.url.removesuffix("/openai") if path == "/interactions" else provider.url
    req = urllib.request.Request(url + path, json.dumps(body).encode("utf-8", "replace") if body else None, headers)
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise _error(provider, e.code, e.read().decode(errors="replace"), key,
                     e.headers.get("Retry-After") or "") from e
    except http.client.HTTPException as e:  # e.g. IncompleteRead when the connection breaks
        raise OSError(f"{provider.name}: {e!r}") from e
    except urllib.error.URLError as e:
        raise OSError(f"{provider.name}: {e.reason}") from e
    if not isinstance(data, dict):
        raise ValueError("unexpected answer")
    if data.get("error"):  # OpenRouter reports some errors with status 200
        code = data["error"].get("code") if isinstance(data["error"], dict) else None
        raise _error(provider, code if isinstance(code, int) else 500, json.dumps(data), key)
    return data


def strict_schema(schema):
    """The schema as online providers take it: closed objects, and the number of items as a description,
    because Claude refuses minItems/maxItems."""
    if isinstance(schema, list):
        return [strict_schema(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    out = {k: strict_schema(v) for k, v in schema.items() if k not in ("minItems", "maxItems")}
    if schema.get("type") == "object":
        out["additionalProperties"] = False
    if "minItems" in schema:
        least, most = schema["minItems"], schema["maxItems"]
        out["description"] = f"Exactly {least} items." if least == most else f"{least} to {most} items."
    return out


def make_online_chat(provider_id: str, model: str, key: str) -> ChatFn:
    p = PROVIDERS[provider_id]
    known = model in p.prices  # low effort is enough here and saves thinking tokens; an unknown model may not take it

    def claude(system: str, user: str, schema: dict) -> str:
        config = {"format": {"type": "json_schema", "schema": strict_schema(schema)}}
        if known:
            config["effort"] = "low"
        data = _request(p, "/messages", key, {
            "model": model, "max_tokens": 32000, "system": system, "output_config": config,
            "messages": [{"role": "user", "content": user}]})
        if data.get("stop_reason") == "refusal":
            raise Refused(p.name)
        return "".join(b["text"] for b in data["content"] if b.get("type") == "text")

    def openai(system: str, user: str, schema: dict) -> str:
        body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "response_format": {"type": "json_schema", "json_schema": {
                    "name": "answer", "strict": True, "schema": strict_schema(schema)}}}
        if known and p.effort:
            body["reasoning_effort"] = "low"
        if provider_id == "openrouter":
            body["provider"] = {"require_parameters": True}  # only hosts that keep to the schema
        choice = _request(p, "/chat/completions", key, body)["choices"][0]
        if choice.get("finish_reason") == "content_filter" or choice["message"].get("refusal"):
            raise Refused(p.name)
        return choice["message"]["content"]

    def chat(system: str, user: str, schema: dict) -> dict:
        try:
            answer = json.loads((claude if provider_id == "claude" else openai)(system, user, schema))
        except (KeyError, IndexError, TypeError, AttributeError) as e:
            raise ValueError(f"unexpected chat response: {e!r}") from e
        if not isinstance(answer, dict):
            raise ValueError("answer is not a JSON object")
        return answer
    return chat


def make_online_image(provider_id: str, model: str, key: str):
    """gen_fn for pixa_engine: (prompt, reference images, size, seed) -> image. The providers take no seed."""
    p = IMAGE_PROVIDERS[provider_id]
    extra = p.images.get(model, (0, {}))[1]  # an unknown model may not take the fields

    def data_url(img: Image.Image) -> str:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=95)
        return base64.b64encode(buf.getvalue()).decode("ascii")

    def gen(prompt: str, refs: list[Image.Image], size: tuple[int, int], seed: int) -> Image.Image:
        width, height = size
        ratio = "1:1" if width == height else "16:9" if width > height else "9:16"
        pictures = [data_url(r) for r in refs]
        urls = ["data:image/jpeg;base64," + b for b in pictures]
        try:
            if provider_id == "gemini":
                data = _request(p, "/interactions", key, {
                    "model": model, "store": False,
                    "input": [{"type": "text", "text": prompt},
                              *({"type": "image", "data": b, "mime_type": "image/jpeg"} for b in pictures)],
                    "response_format": {"type": "image", "aspect_ratio": ratio} | extra})
                found = [c["data"] for s in data["steps"] if s.get("type") == "model_output"
                         for c in s.get("content", []) if c.get("type") == "image"]
            elif provider_id == "openrouter":
                body = {"model": model, "prompt": prompt, "aspect_ratio": ratio} | extra
                if urls:
                    body["input_references"] = [{"type": "image_url", "image_url": {"url": u}} for u in urls]
                found = [d["b64_json"] for d in _request(p, "/images", key, body)["data"]]
            else:
                body = {"model": model, "prompt": prompt, "size": f"{width}x{height}"} | extra
                if urls:
                    body["images"] = [{"image_url": u} for u in urls]
                found = [d["b64_json"] for d in _request(p, "/images/edits" if urls else "/images/generations", key, body)["data"]]
            return Image.open(io.BytesIO(base64.b64decode(found[-1]))).convert("RGB")
        except Refused as e:
            raise Refused(T("err.image_refused", name=p.name)) from e
        except ProviderError as e:
            if getattr(e, "code", 0) in (400, 413, 422):  # perhaps only this prompt; the batch stops after five in a row
                raise ValueError(str(e)) from e
            raise
        except (KeyError, IndexError, TypeError, AttributeError, Image.UnidentifiedImageError) as e:
            raise ValueError(f"{p.name}: no image in the answer") from e  # no OSError: a repeat would cost again
    return gen


def list_models(provider_id: str, key: str, images: bool = False) -> list[str]:
    """Models this key can use; also the test whether the key works."""
    p = PROVIDERS[provider_id]
    if provider_id == "openrouter":
        _request(p, "/key", key, timeout=30)  # its model list is public and says nothing about the key
    if images and provider_id == "openrouter":
        return sorted(m["id"] for m in _request(p, "/images/models", key, timeout=30)["data"])
    data = _request(p, "/models" + ("?limit=1000" if provider_id == "claude" else ""), key, timeout=30)
    names = [m["id"].removeprefix("models/") for m in data["data"]
             if "structured_outputs" in m.get("supported_parameters", ["structured_outputs"])]
    wanted = re.compile(r"gpt-image|gemini.*(?:image|banana)").search if images else lambda n: not NO_CHAT.search(n)
    return sorted({n for n in names if wanted(n)}, key=str.casefold)


def estimate(provider_id: str, model: str, count: int, chars: float, step: str, images: int = 0) -> float | None:
    """Rough cost in US dollars of a run over count chapters with chars characters in all; None when the price of the model is not known."""
    price = PROVIDERS[provider_id].prices.get(model)
    if price is None:
        return None
    read = chars / 3.5 + 1500 * count  # rules, names and looks go along every time
    if step == "cast":
        write = 1200 * count
        read += 3 * write  # combining the looks reads the notes up to three times
        write *= 1.3
    else:
        write = 130 * images + 500 * count
    return (read * price[0] + write * price[1]) / 1e6


def estimate_images(provider_id: str, model: str, count: int) -> float | None:
    known = PROVIDERS[provider_id].images.get(model)
    return known and known[0] * count


# ---- keys: only encrypted in settings.json ----
def _dpapi(data: bytes, protect: bool) -> bytes | None:
    """Windows DPAPI: only the same Windows account can read it again (as in VOXA)."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    try:
        crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
        fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p,
                       ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        fn.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        buf = ctypes.create_string_buffer(data, len(data))
        src, dst = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
        if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(dst)):  # 0x1: never ask the user
            return None
        try:
            return ctypes.string_at(dst.pbData, dst.cbData)
        finally:
            kernel32.LocalFree(ctypes.cast(dst.pbData, ctypes.c_void_p))
    except (OSError, AttributeError):
        return None


def protect(key: str) -> str:
    """Encrypted key for settings.json; "" when there is none or it cannot be encrypted (never plain text)."""
    raw = _dpapi(key.encode("utf-8"), True) if key else None
    return base64.b64encode(raw).decode("ascii") if raw else ""


def unprotect(stored: str) -> str:
    try:
        raw = _dpapi(base64.b64decode(stored), False) if stored else None
        return raw.decode("utf-8") if raw else ""
    except ValueError:
        return ""
