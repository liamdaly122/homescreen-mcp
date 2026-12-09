"""Install a newer release in place, for the Mac app.

The steps a person does by hand (download the DMG, open it, drag the app to Applications,
replace, reopen) done for them, with checks at each one. Nothing here runs unless the person
clicks Install.

What is checked before the running app is touched:
  - the download comes from this project's own releases on github.com, over HTTPS
  - its size is sane, and its SHA-256 matches the one GitHub publishes for the file, when it does
  - the disk image holds an app with this app's bundle id, at the version that was offered,
    and that version is newer than the one running
  - the new app's code signature is intact
  - if the running app is signed by a developer team, the new one is signed by the same team.
    An app signed by someone else is refused.

Only then is a small script started that waits for the app to quit, moves the old app aside,
copies the new one in (putting the old one back if that fails), and opens it.

Two ways in. "Install and restart" does it at once. With "Install updates automatically" on,
the new version is downloaded and checked in the background at launch and installed when the
person next quits, so it never interrupts them.

Homescreen installed another way (pipx, a checkout) is not touched: can_install says why not.
"""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .updates import REPO, newer, parse

DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
MAX_BYTES = 600 * 1024 * 1024
APP_NAME = "Homescreen.app"

SWAP = """#!/bin/sh
# Written by Homescreen to finish an update. Waits for the app to quit, swaps the new one in
# (the old one goes back if the copy fails), then opens it when asked to.
#   MODE now   the app is quitting to update: give up waiting after half a minute, then reopen it
#   MODE quit  install whenever the person next quits; reopen only if they asked to restart
APP="$1"; NEW="$2"; PID="$3"; MODE="$4"
i=0
while kill -0 "$PID" 2>/dev/null; do
  sleep 0.2; i=$((i+1))
  if [ "$MODE" != quit ] && [ "$i" -ge 150 ]; then break; fi
done
[ -d "$NEW" ] || exit 0
REOPEN="$(dirname "$NEW")/reopen"
OPEN=no
if [ "$MODE" != quit ] || [ -e "$REOPEN" ]; then OPEN=yes; fi
OLD="$APP.previous"
/bin/rm -rf "$OLD"
if /bin/mv "$APP" "$OLD"; then
  if /usr/bin/ditto "$NEW" "$APP"; then
    /bin/rm -rf "$OLD" "$NEW"
  else
    /bin/rm -rf "$APP"
    /bin/mv "$OLD" "$APP"
  fi
fi
/bin/rm -f "$REOPEN" "$(dirname "$NEW")/ready.json"
if [ "$OPEN" = yes ]; then /usr/bin/open "$APP"; fi
"""


class UpdateError(Exception):
    pass


def app_bundle() -> Path | None:
    """The Homescreen.app this engine is running inside, or None when it isn't inside one."""
    if not getattr(sys, "frozen", False):
        return None
    for p in Path(sys.executable).resolve().parents:
        if p.suffix == ".app":
            return p
    return None


def can_install(bundle: Path | None = None, platform: str | None = None) -> dict[str, Any]:
    """{"ok": True} when an update can be installed in place, else {"ok": False, "why": ...}."""
    platform = platform or sys.platform
    bundle = bundle if bundle is not None else app_bundle()
    if platform != "darwin" or bundle is None:
        return {"ok": False, "why": "This copy of Homescreen wasn't installed as the Mac app, so update it the way "
                                    "you installed it (for pipx: pipx upgrade homescreen-mcp)."}
    if "/AppTranslocation/" in str(bundle) or str(bundle).startswith("/Volumes/"):
        return {"ok": False, "why": "Move Homescreen into your Applications folder and open it from there first. "
                                    "It is running from the disk image or from Downloads, where it can't be replaced."}
    if not os.access(bundle.parent, os.W_OK) or not os.access(bundle, os.W_OK):
        return {"ok": False, "why": f"Homescreen can't write to {bundle.parent}, so it can't replace itself there."}
    return {"ok": True, "app": str(bundle)}


def _run(cmd: list[str], timeout: float = 300) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _download(url: str, dest: Path, progress: Callable[[int, int], None] | None = None) -> str:
    """Fetch url into dest. Returns the SHA-256 of what was written."""
    req = urllib.request.Request(url, headers={"User-Agent": "homescreen-update"})
    h = hashlib.sha256()
    got = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        if total > MAX_BYTES:
            raise UpdateError("the download is far larger than a Homescreen release should be")
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            got += len(chunk)
            if got > MAX_BYTES:
                raise UpdateError("the download is far larger than a Homescreen release should be")
            h.update(chunk)
            f.write(chunk)
            if progress:
                progress(got, total)
    return h.hexdigest()


def team_of(app: Path, run: Callable[..., tuple[int, str]] = _run) -> str | None:
    """The developer team an app is signed by, or None for an ad hoc or unsigned app."""
    rc, out = run(["/usr/bin/codesign", "-dv", "--verbose=4", str(app)])
    m = re.search(r"^TeamIdentifier=(\S+)", out, re.M)
    return m.group(1) if rc == 0 and m and m.group(1) != "not" else None


def _info(app: Path) -> dict[str, Any]:
    try:
        return plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except Exception:
        return {}


def stage(release: dict[str, Any], work: Path, bundle: Path, *, run: Callable[..., tuple[int, str]] = _run,
          download: Callable[..., str] = _download, current: str = __version__) -> Path:
    """Download the release's DMG and return a checked copy of the new app, ready to swap in.
    Raises UpdateError, having touched nothing outside `work`, if any check fails."""
    url, latest = str(release.get("dmg") or ""), str(release.get("latest") or "")
    if not url.startswith(DOWNLOADS) or not url.endswith(".dmg") or ".." in url:
        raise UpdateError("this release has no download from the project's own releases")
    if not newer(latest, current):
        raise UpdateError(f"version {latest or '?'} is not newer than the one you have ({current})")
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    dmg, mount, staged = work / "Homescreen.dmg", work / "mnt", work / APP_NAME
    try:
        digest = download(url, dmg)
        want = str(release.get("digest") or "")
        if want.startswith("sha256:") and want[7:].lower() != digest.lower():
            raise UpdateError("the download doesn't match the checksum GitHub lists for it, so it was not installed")
        mount.mkdir()
        rc, out = run(["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", str(mount), str(dmg)])
        if rc != 0:
            raise UpdateError(f"couldn't open the disk image: {out.strip()[-200:]}")
        try:
            src = mount / APP_NAME
            if not (src / "Contents" / "Info.plist").exists():
                raise UpdateError("the disk image doesn't contain Homescreen")
            rc, out = run(["/usr/bin/ditto", str(src), str(staged)])
            if rc != 0:
                raise UpdateError(f"couldn't copy the new app: {out.strip()[-200:]}")
        finally:
            run(["/usr/bin/hdiutil", "detach", str(mount), "-force"])
        mine, theirs = _info(bundle), _info(staged)
        if not theirs.get("CFBundleIdentifier") or theirs.get("CFBundleIdentifier") != mine.get("CFBundleIdentifier"):
            raise UpdateError("the download is not the Homescreen app")
        got = str(theirs.get("CFBundleShortVersionString") or "")
        if parse(got) != parse(latest) or not newer(got, current):
            raise UpdateError(f"the download is version {got or '?'}, not the {latest} that was offered")
        rc, out = run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(staged)])
        if rc != 0:
            raise UpdateError("the new app's signature is broken, so it was not installed")
        team, new_team = team_of(bundle, run), team_of(staged, run)
        if team and new_team != team:
            raise UpdateError("the new app is not signed by the same developer as this one, so it was not installed")
        return staged
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise
    finally:
        if dmg.exists():
            dmg.unlink()


def swap_later(staged: Path, bundle: Path, pid: int, *, spawn: Callable[..., Any] = subprocess.Popen,
               mode: str = "now") -> None:
    """Start the script that replaces `bundle` with `staged` once process `pid` (the app) has
    quit. mode 'now': the app is about to quit for this, and is reopened. mode 'quit': it waits
    for the person to quit in their own time, and reopens only if restart_now() was called."""
    if bundle.name != APP_NAME or staged.name != APP_NAME or pid <= 1:
        raise UpdateError("won't replace anything but the Homescreen app")
    if mode not in ("now", "quit"):
        raise UpdateError("mode must be 'now' or 'quit'")
    script = staged.parent / "swap.sh"
    script.write_text(SWAP)
    script.chmod(0o700)
    spawn(["/bin/sh", str(script), str(bundle), str(staged), str(pid), mode], stdin=subprocess.DEVNULL,
          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)


def waiting(data_dir: Path) -> str | None:
    """The version that is downloaded and waiting to be installed when the app quits, if any."""
    work = Path(data_dir) / "update"
    try:
        v = json.loads((work / "ready.json").read_text()).get("version")
    except Exception:
        return None
    return str(v) if v and (work / APP_NAME).is_dir() else None


def restart_now(data_dir: Path) -> None:
    """Ask the waiting swap to reopen the app once it has been replaced. The caller then quits the app."""
    if not waiting(data_dir):
        raise UpdateError("no update is waiting to be installed")
    (Path(data_dir) / "update" / "reopen").write_text("1")


def install(release: dict[str, Any], data_dir: Path, **kw: Any) -> dict[str, Any]:
    """Download, check and stage the release, and arrange for it to replace this app when it
    quits. mode='now' (the default): the caller quits the app straight away and it reopens
    updated. mode='quit': nothing visible happens; the swap waits for the person to quit.
    kw: run, download and spawn stand-ins, and bundle / pid / current, for tests."""
    bundle = kw.pop("bundle", None) or app_bundle()
    ok = can_install(bundle, kw.pop("platform", None))
    if not ok["ok"]:
        raise UpdateError(ok["why"])
    pid = int(kw.pop("pid", None) or os.environ.get("HOMESCREEN_PARENT_PID") or 0)
    if pid <= 1:
        raise UpdateError("the app that started this engine can't be found, so it can't be restarted")
    spawn = kw.pop("spawn", subprocess.Popen)
    mode = kw.pop("mode", "now")
    staged = stage(release, Path(data_dir) / "update", bundle, **kw)
    swap_later(staged, bundle, pid, spawn=spawn, mode=mode)
    version = str(release.get("latest") or "")
    if mode == "quit":
        (staged.parent / "ready.json").write_text(json.dumps({"version": version}))
    return {"ok": True, "version": version, "pid": pid, "mode": mode}
