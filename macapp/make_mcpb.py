"""Build Homescreen-<version>.mcpb, the Claude Desktop extension.

An .mcpb file is a zip with a manifest. Dragging it into Claude Desktop (Settings > Extensions)
adds Homescreen's tools without editing a config file. The bundle is small: it holds a launcher
that starts the engine inside the installed Homescreen app, so the app must be installed too.

    python macapp/make_mcpb.py [output folder]      (default: build/)
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/liamdaly122/homescreen-mcp"
NAME = "homescreen"


def version() -> str:
    return re.search(r'^version = "(.*)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)


def tools() -> list[dict[str, str]]:
    """Every MCP tool with the first sentence of its description, from the server itself."""
    sys.path.insert(0, str(ROOT))
    from homescreen import server
    out = []
    for t in sorted(asyncio.run(server.mcp.list_tools()), key=lambda t: t.name):
        text = " ".join((t.description or t.name).split())
        first = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
        out.append({"name": t.name, "description": first[:200]})
    return out


def manifest() -> dict:
    return {
        "manifest_version": "0.3",
        "name": NAME,
        "display_name": "Homescreen",
        "version": version(),
        "description": "Arrange your iPhone or iPad Home Screen from your Mac. Needs the Homescreen app installed.",
        "long_description": (
            "Lets Claude read your iPhone or iPad Home Screen over USB or Wi-Fi, rearrange a draft "
            "(by hand, by how much you use each app, into folders, for your thumb, or for Focus modes) "
            "and write it back after you approve. A backup is saved before every write.\n\n"
            "This extension is a small launcher. It starts the engine inside the Homescreen app, so "
            f"install Homescreen first from {REPO}/releases and open it once. Mac only.\n\n"
            "Homescreen is a fork of kats1123/homescreen-mcp by Jonathan Kats."),
        "author": {"name": "liamdaly122", "url": "https://github.com/liamdaly122"},
        "repository": {"type": "git", "url": REPO},
        "homepage": REPO,
        "documentation": f"{REPO}#let-an-ai-assistant-arrange-it",
        "support": f"{REPO}/issues",
        "icon": "icon.png",
        "server": {
            "type": "binary",
            "entry_point": "server/homescreen-mcp.sh",
            "mcp_config": {
                "command": "/bin/sh",
                "args": ["${__dirname}/server/homescreen-mcp.sh", "${user_config.app_path}"],
                "env": {},
            },
        },
        "tools": tools(),
        "keywords": ["iphone", "ipad", "home screen", "ios", "springboard"],
        "license": "MIT",
        "compatibility": {"platforms": ["darwin"]},
        "user_config": {
            "app_path": {
                "type": "string",
                "title": "Homescreen app",
                "description": "Where Homescreen.app is. Change it only if the app is not in Applications.",
                "default": "/Applications/Homescreen.app",
                "required": False,
            },
        },
    }


def icon() -> bytes:
    sys.path.insert(0, str(Path(__file__).parent))
    from make_icon import draw
    buf = io.BytesIO()
    draw(512).save(buf, "PNG")
    return buf.getvalue()


def build(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"Homescreen-{version()}.mcpb"
    files = {
        "manifest.json": (json.dumps(manifest(), indent=2) + "\n").encode(),
        "icon.png": icon(),
        "server/homescreen-mcp.sh": (ROOT / "macapp/mcpb/homescreen-mcp.sh").read_bytes(),
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
    }
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if name.endswith(".sh") else 0o644) << 16
            z.writestr(info, data)
    return out


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build"))
