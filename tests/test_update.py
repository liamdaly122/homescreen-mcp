"""In-app updating: every check before the running app is touched, with the Mac tools faked."""

from __future__ import annotations

import hashlib
import plistlib
import shutil
from pathlib import Path

import pytest

from homescreen import selfupdate, updates
from homescreen.selfupdate import UpdateError

BUNDLE_ID = "io.github.kats1123.homescreen"
URL = f"https://github.com/{updates.REPO}/releases/download/v9.9.0/Homescreen-9.9.0.dmg"
PAYLOAD = b"pretend disk image"


def make_app(path: Path, version: str, bundle_id: str = BUNDLE_ID) -> Path:
    (path / "Contents" / "Resources" / "engine").mkdir(parents=True)
    (path / "Contents" / "Info.plist").write_bytes(plistlib.dumps(
        {"CFBundleIdentifier": bundle_id, "CFBundleShortVersionString": version}))
    (path / "Contents" / "Resources" / "engine" / "engine").write_text("engine " + version)
    return path


class Mac:
    """Stands in for hdiutil, ditto and codesign. The "disk image" holds whatever self.inside builds."""

    def __init__(self, tmp: Path, version="9.9.0", bundle_id=BUNDLE_ID, teams=("TEAM1", "TEAM1"), sig_ok=True,
                 has_app=True, attach_ok=True):
        self.tmp, self.version, self.bundle_id = tmp, version, bundle_id
        self.teams, self.sig_ok, self.has_app, self.attach_ok = teams, sig_ok, has_app, attach_ok
        self.calls: list[list[str]] = []
        self.detached = False

    def run(self, cmd, timeout=300):
        self.calls.append(cmd)
        tool = Path(cmd[0]).name
        if tool == "hdiutil" and cmd[1] == "attach":
            if not self.attach_ok:
                return 1, "hdiutil: attach failed - image not recognized"
            if self.has_app:
                make_app(Path(cmd[cmd.index("-mountpoint") + 1]) / "Homescreen.app", self.version, self.bundle_id)
            return 0, ""
        if tool == "hdiutil":
            self.detached = True
            return 0, ""
        if tool == "ditto":
            shutil.copytree(cmd[1], cmd[2])
            return 0, ""
        if tool == "codesign" and "--verify" in cmd:
            return (0, "") if self.sig_ok else (1, "code object is not signed at all")
        if tool == "codesign":
            team = self.teams[0] if "Applications" in cmd[-1] else self.teams[1]
            return 0, f"Identifier={self.bundle_id}\nTeamIdentifier={team or 'not set'}\n"
        raise AssertionError(cmd)

    def download(self, url, dest, progress=None):
        Path(dest).write_bytes(PAYLOAD)
        return hashlib.sha256(PAYLOAD).hexdigest()


def release(**over):
    return {"latest": "9.9.0", "newer": True, "dmg": URL, "digest": "sha256:" + hashlib.sha256(PAYLOAD).hexdigest(), **over}


def setup(tmp_path, **mac):
    bundle = make_app(tmp_path / "Applications" / "Homescreen.app", "1.0.0")
    return bundle, Mac(tmp_path, **mac), tmp_path / "data" / "update"


def test_a_good_update_is_staged_and_swapped_in_after_the_app_quits(tmp_path):
    bundle, mac, work = setup(tmp_path)
    spawned = []
    r = selfupdate.install(release(), tmp_path / "data", bundle=bundle, platform="darwin", pid=4321, current="1.0.0",
                           run=mac.run, download=mac.download, spawn=lambda cmd, **kw: spawned.append((cmd, kw)))
    assert r == {"ok": True, "version": "9.9.0", "pid": 4321, "mode": "now"}
    staged = work / "Homescreen.app"
    assert plistlib.loads((staged / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"] == "9.9.0"
    assert mac.detached and not (work / "Homescreen.dmg").exists()                 # the image is put away and removed
    assert (bundle / "Contents" / "Resources" / "engine" / "engine").read_text() == "engine 1.0.0"   # not touched yet
    (cmd, kw), = spawned
    assert cmd == ["/bin/sh", str(work / "swap.sh"), str(bundle), str(staged), "4321", "now"] and kw["start_new_session"]
    assert selfupdate.waiting(tmp_path / "data") is None                             # nothing "waiting": it happens at once
    script = (work / "swap.sh").read_text()
    assert 'kill -0 "$PID"' in script and '/usr/bin/ditto "$NEW" "$APP"' in script and '/usr/bin/open "$APP"' in script
    assert script.index('/bin/mv "$APP" "$OLD"') < script.index("ditto") < script.index('/bin/mv "$OLD" "$APP"')   # old one goes back on failure
    assert [Path(c[0]).name for c in mac.calls[:3]] == ["hdiutil", "ditto", "hdiutil"]


def test_the_swap_script_really_replaces_the_app_and_puts_it_back_if_the_copy_fails(tmp_path):
    import subprocess
    if not Path("/bin/sh").exists():
        pytest.skip("no shell")
    app = make_app(tmp_path / "Homescreen.app", "1.0.0")
    new = make_app(tmp_path / "stage" / "Homescreen.app", "9.9.0")
    tools = tmp_path / "bin"
    tools.mkdir()
    log = tmp_path / "opened.txt"
    script = selfupdate.SWAP.replace("/usr/bin/ditto", str(tools / "ditto")).replace("/usr/bin/open", str(tools / "open"))
    (tools / "open").write_text(f'#!/bin/sh\necho "$1" > "{log}"\n')
    (tools / "ditto").write_text('#!/bin/sh\ncp -R "$1" "$2"\n')
    for t in tools.iterdir():
        t.chmod(0o755)
    sh = tmp_path / "swap.sh"
    sh.write_text(script)
    subprocess.run(["/bin/sh", str(sh), str(app), str(new), "999999", "now"], check=True, timeout=60)   # that pid isn't running
    assert (app / "Contents" / "Resources" / "engine" / "engine").read_text() == "engine 9.9.0"
    assert not new.exists() and not (tmp_path / "Homescreen.app.previous").exists() and log.read_text().strip() == str(app)
    # installing on quit: swapped in, and NOT reopened, since the person chose to quit
    new = make_app(tmp_path / "stage" / "Homescreen.app", "9.9.1")
    (tmp_path / "stage" / "ready.json").write_text('{"version": "9.9.1"}')
    log.unlink()
    subprocess.run(["/bin/sh", str(sh), str(app), str(new), "999999", "quit"], check=True, timeout=60)
    assert (app / "Contents" / "Resources" / "engine" / "engine").read_text() == "engine 9.9.1"
    assert not log.exists() and not (tmp_path / "stage" / "ready.json").exists()
    # ... unless they asked to restart into it
    new = make_app(tmp_path / "stage" / "Homescreen.app", "9.9.2")
    (tmp_path / "stage" / "reopen").write_text("1")
    subprocess.run(["/bin/sh", str(sh), str(app), str(new), "999999", "quit"], check=True, timeout=60)
    assert (app / "Contents" / "Resources" / "engine" / "engine").read_text() == "engine 9.9.2"
    assert log.read_text().strip() == str(app) and not (tmp_path / "stage" / "reopen").exists()
    # it really waits for the app to quit before touching it
    import time
    new = make_app(tmp_path / "stage" / "Homescreen.app", "9.9.3")
    alive = subprocess.Popen(["sleep", "30"])
    waiter = subprocess.Popen(["/bin/sh", str(sh), str(app), str(new), str(alive.pid), "quit"])
    time.sleep(0.8)
    assert waiter.poll() is None and (app / "Contents" / "Resources" / "engine" / "engine").read_text() == "engine 9.9.2"
    alive.kill()
    alive.wait()
    waiter.wait(timeout=30)
    assert (app / "Contents" / "Resources" / "engine" / "engine").read_text() == "engine 9.9.3"
    # the copy fails: the old app is back, untouched, and still opened
    new = make_app(tmp_path / "stage" / "Homescreen.app", "10.0.0")
    (tools / "ditto").write_text("#!/bin/sh\nexit 1\n")
    log.unlink()
    subprocess.run(["/bin/sh", str(sh), str(app), str(new), "999999", "now"], check=True, timeout=60)
    assert (app / "Contents" / "Resources" / "engine" / "engine").read_text() == "engine 9.9.3"
    assert not (tmp_path / "Homescreen.app.previous").exists() and log.read_text().strip() == str(app)


@pytest.mark.parametrize("why, rel, mac, match", [
    ("from somewhere else", {"dmg": "https://example.com/Homescreen-9.9.0.dmg"}, {}, "project's own releases"),
    ("another repo", {"dmg": "https://github.com/someone/else/releases/download/v9/Homescreen.dmg"}, {}, "project's own releases"),
    ("not a disk image", {"dmg": URL[:-4] + ".zip"}, {}, "project's own releases"),
    ("no download", {"dmg": None}, {}, "project's own releases"),
    ("not newer", {"latest": "1.0.0"}, {}, "not newer"),
    ("checksum differs", {"digest": "sha256:" + "0" * 64}, {}, "checksum"),
    ("image won't open", {}, {"attach_ok": False}, "disk image"),
    ("no app inside", {}, {"has_app": False}, "doesn't contain Homescreen"),
    ("a different app", {}, {"bundle_id": "com.evil.app"}, "not the Homescreen app"),
    ("wrong version inside", {}, {"version": "9.8.0"}, "not the 9.9.0 that was offered"),
    ("older inside", {}, {"version": "0.5.0"}, "not the 9.9.0"),
    ("broken signature", {}, {"sig_ok": False}, "signature is broken"),
    ("signed by someone else", {}, {"teams": ("TEAM1", "TEAM2")}, "same developer"),
    ("new one unsigned, old one signed", {}, {"teams": ("TEAM1", None)}, "same developer"),
])
def test_anything_wrong_stops_the_update_before_the_app_is_touched(tmp_path, why, rel, mac, match):
    bundle, fake, work = setup(tmp_path, **mac)
    spawned = []
    with pytest.raises(UpdateError, match=match):
        selfupdate.install(release(**rel), tmp_path / "data", bundle=bundle, platform="darwin", pid=4321, current="1.0.0",
                           run=fake.run, download=fake.download, spawn=lambda *a, **k: spawned.append(a))
    assert spawned == [] and not work.exists(), why                               # nothing left behind, nothing started
    assert (bundle / "Contents" / "Resources" / "engine" / "engine").read_text() == "engine 1.0.0"


def test_an_unsigned_build_can_update_to_an_unsigned_or_a_signed_one(tmp_path):
    for teams in ((None, None), (None, "TEAM1")):
        bundle, fake, work = setup(tmp_path / str(teams[1]), teams=teams)
        r = selfupdate.install(release(), tmp_path / str(teams[1]) / "data", bundle=bundle, platform="darwin", pid=77,
                               current="1.0.0", run=fake.run, download=fake.download, spawn=lambda *a, **k: None)
        assert r["ok"]
    # GitHub lists no checksum for older releases: the other checks still apply
    bundle, fake, work = setup(tmp_path / "old")
    assert selfupdate.install(release(digest=None), tmp_path / "old" / "data", bundle=bundle, platform="darwin", pid=77,
                              current="1.0.0", run=fake.run, download=fake.download, spawn=lambda *a, **k: None)["ok"]


def test_when_an_update_cannot_be_installed_in_place_it_says_why(tmp_path):
    bundle = make_app(tmp_path / "Applications" / "Homescreen.app", "1.0.0")
    assert selfupdate.can_install(bundle, "darwin") == {"ok": True, "app": str(bundle)}
    assert "pipx upgrade" in selfupdate.can_install(None, "darwin")["why"]         # not the Mac app
    assert "pipx upgrade" in selfupdate.can_install(bundle, "linux")["why"]
    moved = Path("/private/var/folders/x/AppTranslocation/ABC/d/Homescreen.app")
    assert "Applications folder" in selfupdate.can_install(moved, "darwin")["why"]
    assert "Applications folder" in selfupdate.can_install(Path("/Volumes/Homescreen 1.8/Homescreen.app"), "darwin")["why"]
    locked = tmp_path / "nowhere" / "Homescreen.app"
    assert "can't write" in selfupdate.can_install(locked, "darwin")["why"]
    with pytest.raises(UpdateError, match="pipx"):
        selfupdate.install(release(), tmp_path, platform="linux", bundle=bundle, pid=5)
    with pytest.raises(UpdateError, match="can't be found"):
        selfupdate.install(release(), tmp_path, platform="darwin", bundle=bundle, pid=0)
    with pytest.raises(UpdateError, match="anything but"):
        selfupdate.swap_later(tmp_path / "x" / "Other.app", bundle, 55, spawn=lambda *a, **k: None)
    assert selfupdate.app_bundle() is None                                          # tests don't run inside the app
    # team ids: "not set" means ad hoc
    assert selfupdate.team_of(bundle, lambda cmd: (0, "TeamIdentifier=ABCDE12345\n")) == "ABCDE12345"
    assert selfupdate.team_of(bundle, lambda cmd: (0, "Signature=adhoc\nTeamIdentifier=not set\n")) is None
    assert selfupdate.team_of(bundle, lambda cmd: (1, "code object is not signed at all")) is None


def test_the_update_check_carries_the_checksum_and_the_app_only_installs_what_it_checked(tmp_path, monkeypatch):
    import importlib
    from starlette.testclient import TestClient
    rel = {"tag_name": "v99.0.0", "html_url": f"https://github.com/{updates.REPO}/releases/tag/v99.0.0",
           "assets": [{"name": "Homescreen-99.0.0.mcpb", "browser_download_url": "https://example.invalid/x.mcpb"},
                      {"name": "Homescreen-99.0.0.dmg", "browser_download_url": URL, "digest": "sha256:abc", "size": 123}]}
    u = updates.check(fetch=lambda: rel)
    assert u["newer"] and u["dmg"] == URL and u["digest"] == "sha256:abc" and u["size"] == 123
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    src = tmp_path / "p.plist"
    src.write_bytes(plistlib.dumps({"buttonBar": [], "iconLists": [[]], "ignored": []}))
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(src))
    import homescreen.config as config
    import homescreen.ui as ui
    importlib.reload(config)
    importlib.reload(ui)
    monkeypatch.setattr(ui.updates, "check", lambda: u)
    c = TestClient(ui.app, base_url="http://127.0.0.1")
    h = {"X-Token": ui.TOKEN}
    assert c.post("/api/update/install", json={}, headers=h).status_code == 400    # nothing checked yet
    got = c.get("/api/update", headers=h).json()
    assert got["newer"] and got["install"]["ok"] is False and "pipx" in got["install"]["why"]
    r = c.post("/api/update/install", json={"dmg": "https://evil.example/x.dmg"}, headers=h)   # the page can't choose the file
    assert r.status_code == 400 and "pipx" in r.json()["error"]
    assert c.post("/api/update/install", json={}).status_code == 403               # and needs the token
    seen = {}
    monkeypatch.setattr(ui.os, "kill", lambda pid, sig: seen.update(pid=pid))
    from homescreen import selfupdate as su
    def fake_install(release, data, mode="now"):
        seen.update(url=release["dmg"], mode=mode)
        if mode == "quit":                              # what staging leaves behind
            make_app(Path(data) / "update" / "Homescreen.app", "99.0.0")
            (Path(data) / "update" / "ready.json").write_text('{"version": "99.0.0"}')
        return {"ok": True, "version": "99.0.0", "pid": 31337, "mode": mode}
    monkeypatch.setattr(su, "install", fake_install)
    # automatic: staged quietly, the app is not quit, and the check now says it is waiting
    r = c.post("/api/update/install", json={"mode": "quit", "dmg": "https://evil.example/x.dmg"}, headers=h)
    assert r.status_code == 200 and r.json() == {"ok": True, "version": "99.0.0", "mode": "quit"} and seen["url"] == URL
    assert "pid" not in seen and c.get("/api/update", headers=h).json()["waiting"] == "99.0.0"
    seen.clear()
    assert c.post("/api/update/install", json={"mode": "quit"}, headers=h).json()["mode"] == "quit" and seen == {}   # not staged twice
    # "Restart now" uses what is waiting: no second download, the reopen flag is set, then the app is quit
    monkeypatch.setenv("HOMESCREEN_PARENT_PID", "31337")
    r = c.post("/api/update/install", json={"mode": "now"}, headers=h)
    assert r.json() == {"ok": True, "version": "99.0.0", "mode": "now"} and "url" not in seen
    assert (tmp_path / "data" / "update" / "reopen").exists()
    # a leftover from a run that never finished is not reported as waiting
    importlib.reload(ui)
    monkeypatch.setattr(ui.updates, "check", lambda: u)
    c2 = TestClient(ui.app, base_url="http://127.0.0.1")
    assert c2.get("/api/update", headers={"X-Token": ui.TOKEN}).json()["waiting"] is None
    assert c2.post("/api/op", json={"op": "set_setting", "args": {"key": "auto_update", "value": True}},
                   headers={"X-Token": ui.TOKEN}).json()["settings"]["auto_update"] is True


def test_waiting_and_restart_now(tmp_path):
    data = tmp_path / "data"
    assert selfupdate.waiting(data) is None
    with pytest.raises(UpdateError, match="no update is waiting"):
        selfupdate.restart_now(data)
    bundle, mac, work = setup(tmp_path)
    spawned = []
    r = selfupdate.install(release(), data, bundle=bundle, platform="darwin", pid=4321, current="1.0.0", mode="quit",
                           run=mac.run, download=mac.download, spawn=lambda cmd, **kw: spawned.append(cmd))
    assert r["mode"] == "quit" and spawned[0][-1] == "quit" and selfupdate.waiting(data) == "9.9.0"
    selfupdate.restart_now(data)
    assert (work / "reopen").read_text() == "1"
    with pytest.raises(UpdateError, match="mode"):
        selfupdate.swap_later(work / "Homescreen.app", bundle, 55, spawn=lambda *a, **k: None, mode="whenever")
