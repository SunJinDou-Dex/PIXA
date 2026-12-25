"""Remember the last folders, format, theme and language in settings.json (tolerant: bad file = defaults)."""
from __future__ import annotations

import json
from pathlib import Path

PROVIDER_IDS = ("claude", "openai", "gemini", "mistral", "openrouter")
DEFAULTS = {"library": "", "project": "", "format": "16:9", "theme": "dark", "lang": "",
            "chapters": "", "model": "gemma4:12b", "words_per_image": "400", "style": "", "image_model": "FLUX 3 Klein (quality)",
            "provider": "ollama",  # who writes the texts of the Chapters tab; image_model may also be an online provider
            **{f"{what}_{p}": "" for p in PROVIDER_IDS for what in ("model", "image_model", "key")}}  # keys are encrypted


def load_settings(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(DEFAULTS)
    if not isinstance(data, dict):
        return dict(DEFAULTS)
    return {k: data[k] if isinstance(data.get(k), str) else v for k, v in DEFAULTS.items()}


def save_settings(path: Path, settings: dict) -> None:
    data = {k: settings.get(k, v) for k, v in DEFAULTS.items()}
    try:
        Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass  # settings are a convenience; never block closing the window
