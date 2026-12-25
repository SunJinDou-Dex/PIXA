"""Reports to the developer, as in VOXA and TEXA: technical details without folder names, sent to sunjindou.de."""
from __future__ import annotations

import http.client
import json
import platform
import re
import urllib.request
from pathlib import Path

from pixa_lang import ui_lang

APP_VERSION = "1.0.0"
REPORT_URL = "https://sunjindou.de/voxa/report.php"  # one address for all three programs


def report_details(error: str, folders: dict[str, str]) -> str:
    """Technical details for a report. folders {path: short name}: the user's own folder names stay private."""
    text = (f"PIXA {APP_VERSION}\n{platform.platform()}, Python {platform.python_version()}\n"
            f"Interface: {ui_lang()}\n\n{error}").strip()
    for folder, short in {**folders, str(Path.home()): "~"}.items():
        folder = folder.strip().rstrip("\\/").replace("/", "\\")
        if len(folder) > 3:
            for f in (folder.replace("\\", "\\\\"), folder, folder.replace("\\", "/")):
                text = re.sub(re.escape(f), lambda m: short, text, flags=re.IGNORECASE)
    return text


def send_report(title: str, text: str, details: str, url: str = REPORT_URL) -> str | None:
    """None if the report was sent, otherwise the error."""
    if len(details) > 10000:  # keep the versions at the top and the error at the end
        details = details[:1000] + "\n…\n" + details[-8900:]
    body = json.dumps({"app": "PIXA", "title": title[:120], "text": text, "details": details},
                      ensure_ascii=False).encode("utf-8", "replace")
    req = urllib.request.Request(url, body, {
        "Content-Type": "application/json", "User-Agent": f"PIXA/{APP_VERSION}", "X-Voxa-Report": "1"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return None if json.loads(r.read()).get("ok") is True else "not accepted"
    except (OSError, ValueError, AttributeError, http.client.HTTPException) as e:
        return repr(e)
