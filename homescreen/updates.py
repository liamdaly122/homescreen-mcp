"""Is there a newer release? One request to GitHub's public API, only when asked for.

Nothing about the device or the layout is sent: the request is a plain GET for the latest
release of this project. It runs when the person clicks "Check for updates", or at launch if
they turned that on.
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any

from . import __version__

REPO = "liamdaly122/homescreen-mcp"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases"


def parse(tag: str) -> tuple[int, ...]:
    """'v1.2.10' or 'V1.3' -> (1, 2, 10) / (1, 3)."""
    return tuple(int(x) for x in re.findall(r"\d+", str(tag).split("-")[0])[:3])


def newer(latest: str, current: str = __version__) -> bool:
    a, b = parse(latest), parse(current)
    n = max(len(a), len(b))
    return bool(a) and a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def check(timeout: float = 8, fetch: Any = None) -> dict[str, Any]:
    """{"current", "latest", "newer", "url", "dmg", "digest", "size"}; "error" instead of latest when
    GitHub can't be reached. digest is the file's checksum as GitHub lists it ("sha256:...")."""
    out: dict[str, Any] = {"current": __version__, "url": RELEASES}
    try:
        if fetch is None:
            req = urllib.request.Request(LATEST, headers={"Accept": "application/vnd.github+json",
                                                          "User-Agent": "homescreen-update-check"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.load(r)
        else:
            data = fetch()
    except Exception as e:
        return {**out, "newer": False, "error": f"couldn't reach GitHub: {e}"}
    tag = str(data.get("tag_name") or "")
    asset = next((a for a in data.get("assets") or [] if str(a.get("name", "")).endswith(".dmg")), None) or {}
    return {**out, "latest": tag.lstrip("vV"), "newer": newer(tag), "url": data.get("html_url") or RELEASES,
            "dmg": asset.get("browser_download_url"), "digest": asset.get("digest"), "size": asset.get("size")}
