"""Time of day, Focus pages, copying a layout between devices, and arranging from the terminal."""

from __future__ import annotations

import asyncio
import calendar
import plistlib
import struct
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fake_phone import app as mkapp, folder as mkfolder, widget as mkwidget  # noqa: E402
from homescreen import usage  # noqa: E402
from homescreen.device import FileSource  # noqa: E402
from homescreen.model import Grid, Layout, LayoutError  # noqa: E402
from homescreen.session import Session, reflow  # noqa: E402

run = asyncio.run


def _apps(prefix: str, n: int) -> list[dict]:
    return [mkapp(f"com.t.{prefix}{i}", f"{prefix.upper()}{i}") for i in range(n)]


# ---- a made-up Screen Time store ----------------------------------------------------------

def _when(days_ago: int, hour: int, weekend: bool) -> float:
    """A Unix time at `hour` local time on a weekday or weekend day at least days_ago back."""
    t = time.localtime(time.time() - days_ago * 86400)
    while (t.tm_wday >= 5) != weekend:
        days_ago += 1
        t = time.localtime(time.time() - days_ago * 86400)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, hour, 30, 0, 0, 0, -1))


def _record(bundle: str, at: float, style: str) -> bytes:
    mac = at - usage.MAC_EPOCH
    name = bundle.encode()
    if style == "header":        # SEGB v1: a record header with two times, then the body
        body = b"\x08\x01\x32" + bytes([len(name)]) + name + b"\x40\x01"
        return struct.pack("<iiddIi", len(body), 1, mac, mac, 0xDEADBEEF, 0) + body + b"\x00" * (-len(body) % 8)
    if style == "body":          # the time only inside the body, before the bundle id
        return b"\x00\x00\x21" + struct.pack("<d", mac) + b"\x32" + bytes([len(name)]) + name + b"\x40\x01"
    if style == "after":         # ... or after it
        return b"\x32" + bytes([len(name)]) + name + b"\x21" + struct.pack("<d", mac) + b"\x40\x01\x00\x00"
    return b"\x32" + bytes([len(name)]) + name + b"\x40\x01\x00\x00"       # no time at all


def biome(root: Path, events: list[tuple[str, float]], style: str = "header", device: str = "DEV") -> Path:
    """Write events (bundle id, Unix time) as one file per day, each open as a start and an end."""
    by_day: dict[int, list[tuple[str, float]]] = {}
    for b, at in events:
        by_day.setdefault(int(at // 86400), []).append((b, at))
    d = root / device
    d.mkdir(parents=True, exist_ok=True)
    for day, evs in by_day.items():
        first = min(at for _, at in evs)
        data = b"\x00" * 52 + b"SEGB"
        for b, at in sorted(evs, key=lambda e: e[1]):
            data += _record(b, at, style) + _record(b, at + 20, style)
        (d / str(int((first - 60 - usage.MAC_EPOCH) * 1e6))).write_bytes(data)
    return root


def week(known: list[str]) -> list[tuple[str, float]]:
    """a0-a3 all week, a4-a7 in work hours, a8-a11 on weekday evenings, a12-a15 at weekends."""
    ev = []
    for d in range(1, 15):
        for i, b in enumerate(known[:16]):
            n = 4 - i % 4
            if i < 4:
                ev += [(b, _when(d, 10, False))] * n + [(b, _when(d, 20, False))] * n + [(b, _when(d, 11, True))] * n
            elif i < 8:
                ev += [(b, _when(d, 9 + i, False))] * (3 * n)
            elif i < 12:
                ev += [(b, _when(d, 19, False))] * (2 * n) + [(b, _when(d, 7, False))] * n
            else:
                ev += [(b, _when(d, 14, True))] * (3 * n)
    return ev


@pytest.mark.parametrize("style", ["header", "body", "after"])
def test_screen_time_events_are_split_by_time_of_day(tmp_path, style):
    known = [f"com.t.a{i}" for i in range(20)]
    u = usage.load(set(known), 30, biome(tmp_path / "remote", week(known), style))
    assert u["ok"] and usage.has_hours(u)
    parts = usage.slot_opens(u)
    assert set(parts["work"]) == set(known[:8])                 # all-week apps and work apps
    assert set(parts["home"]) == set(known[:4]) | set(known[8:12])
    assert set(parts["weekend"]) == set(known[:4]) | set(known[12:16])
    for b in known[:16]:                                         # every event found its hour
        assert sum(u["hours"][b]) == 2 * u["opens"][b]
    # work hours can be moved: a 10-11 day leaves the later work apps at "home"
    assert set(usage.slot_opens(u, (10, 11))["work"]) == set(known[:4])
    with pytest.raises(LayoutError):
        usage.slot_opens(u, (17, 9))
    # ranking by a part of the week: that part first, the rest of the week breaks ties, nothing used drops to zero
    rank = usage.opens_when(u, "weekend")
    order = sorted(known[:16], key=lambda b: -rank[b])
    assert set(order[:8]) == set(known[:4]) | set(known[12:16]) and all(rank[b] > 0 for b in known[:16])
    assert usage.opens_when(u, "all") is u["opens"]
    with pytest.raises(LayoutError):
        usage.opens_when(u, "night")


def test_usage_without_times_still_counts_but_cannot_be_split(tmp_path):
    known = [f"com.t.a{i}" for i in range(8)]
    u = usage.load(set(known), 30, biome(tmp_path / "remote", week(known), "none"))
    assert u["ok"] and u["opens"] and not usage.has_hours(u)
    for fn in (lambda: usage.slot_opens(u), lambda: usage.opens_when(u, "work"),
               lambda: usage.focus_pages(Layout([[], _apps("a", 8)]), u)):
        with pytest.raises(LayoutError, match="Screen Time"):
            fn()
    # random bytes never read as a time
    assert usage._stamp_before(bytes(range(256)) * 8, 0, 2048, 7.0e8, 8.9e8) is None


def _week_usage(tmp_path, n=24):
    known = [f"com.t.a{i}" for i in range(n)]
    return usage.load(set(known), 30, biome(tmp_path / "remote", week(known)))


def test_optimize_for_a_part_of_the_week(tmp_path):
    u = _week_usage(tmp_path)
    apps = _apps("a", 24)
    lay = Layout([[], apps[:8][::-1], apps[8:16], apps[16:]], library=[])
    rank = usage.opens_when(u, "weekend")
    r = usage.optimize(lay, rank, count_with=u["opens"])
    first = {n.id for n in lay.pages[0]}
    assert first == {f"com.t.a{i}" for i in (0, 1, 2, 3, 12, 13, 14, 15)}
    assert r["swipes_after"] == usage.swipes(lay, u["opens"])          # the estimate is in real opens
    # Total Efficiency ranked by a slot still only calls an app unused when it is never used
    lay2 = Layout([[], apps[:8], apps[8:16], apps[16:]], library=[])
    r2 = usage.total_efficiency(lay2, rank, unused="library", counts=u["opens"], count_with=u["opens"])
    assert set(r2["to_app_library"]) == {f"A{i}" for i in range(16, 24)}


def test_focus_pages_groups_apps_by_when_they_are_used(tmp_path):
    u = _week_usage(tmp_path)
    apps = _apps("a", 24)
    mixed = [apps[i] for i in (16, 4, 12, 0, 8, 17, 5, 13, 1, 9, 18, 6, 14, 2, 10, 19, 7, 15, 3, 11, 20, 21, 22, 23)]
    lay = Layout([[mkapp("com.t.dock", "Dock")], mixed[:12], mixed[12:]], library=[])
    ids = sorted(lay.nodes)
    r = usage.focus_pages(lay, u)
    assert lay.validate() == [] and sorted(lay.nodes) == ids and len(lay.dock) == 1
    names = [[n.name for n in p] for p in lay.pages]
    assert names == [[f"A{i}" for i in range(0, 4)], [f"A{i}" for i in range(4, 8)], [f"A{i}" for i in range(8, 12)],
                     [f"A{i}" for i in range(12, 16)], [f"A{i}" for i in range(16, 24)]]
    assert [x["group"] for x in r["page_for"]] == ["always", "work", "home", "weekend", "rest"]
    assert {f["slot"]: f["show_pages"] for f in r["focus"]} == {"work": [1, 2], "home": [1, 3], "weekend": [1, 4]}
    assert "Settings > Focus" in r["how"]
    # page 1 left alone, a pinned app and a widget keep their place
    lay = Layout([[], mixed[:6], [mkwidget("W", "small")] + mixed[6:16], mixed[16:]], library=[])
    lay.locked = {"com.t.a15"}
    where = lay.positions()["com.t.a15"]
    cell = lay.place(lay.pages[next(k for k, p in enumerate(lay.pages) if any(n.id == "com.t.a15" for n in p))])[0]["com.t.a15"]
    first = [n.id for n in lay.pages[0]]
    r = usage.focus_pages(lay, u, keep_first_page=True, reach="right")
    assert lay.validate() == [] and [n.id for n in lay.pages[0]] == first
    assert lay.positions()["com.t.a15"] == where
    page = next(p for p in lay.pages if any(n.id == "com.t.a15" for n in p))
    assert lay.place(page)[0]["com.t.a15"] == cell
    assert r["page_for"][0]["group"] == "always"
    # a folder goes where its apps are used
    box = mkfolder("Box", [apps[12], apps[13]])
    lay = Layout([[], apps[:4] + [box] + apps[4:12]], library=[])
    usage.focus_pages(lay, u)
    assert [n.name for n in lay.pages[-1]] == ["Box"]
    prof = usage.time_profile(lay, u)
    assert [x["slot"] for x in prof["slots"]] == list(usage.SLOTS) and abs(sum(x["share"] for x in prof["slots"]) - 1) < 0.01
    assert prof["slots"][2]["top"][0]["name"] in ("A0", "A12")


# ---- one device arranged like another -------------------------------------------------------

def _device(tmp_path, stem, dock, pages, library=None, grid=None):
    f = tmp_path / f"{stem}.plist"
    f.write_bytes(plistlib.dumps({"buttonBar": dock, "iconLists": pages, "ignored": library or []}))
    s = Session(FileSource(f), tmp_path / "data", device=f"fixture-{stem}")    # each device its own draft, as in the app
    run(s.read())
    if grid:
        s.grid = grid
        s.layout.grid = grid
        s._save_draft()
    return s


def _ids(lay):
    return [[n.id if n.kind != "folder" else n.name for n in p] for p in lay.pages]


def test_copy_a_layout_from_another_device(tmp_path):
    a = _apps("a", 40)
    # the phone: its own widget, a folder, and two pages
    phone = _device(tmp_path, "phone", [a[0]["bundleIdentifier"]],
                    [[mkwidget("P", "small"), mkfolder("Box", [a[1], a[2]]), *a[3:10]], a[10:20]])
    phone.save_layout("Work")
    # the tablet has most of the same apps in another order, two the phone lacks, and its own widget
    extra = _apps("only", 2)
    pad = _device(tmp_path, "pad", [], [[mkwidget("T", "medium"), *a[19:9:-1]], a[9:0:-1] + [a[0]] + extra + a[30:32]],
                  library=[])
    others = pad.other_devices()
    assert [(o["device"], o["current"], [x["name"] for x in o["layouts"]]) for o in others] == [("fixture-phone", True, ["Work"])]
    assert phone.other_devices()[0]["device"] == "fixture-pad" and phone.other_devices()[0]["layouts"] == []
    before = sorted(pad.require().nodes)
    r = pad.copy_layout("fixture-phone", "Work")
    lay = pad.require()
    assert r["problems"] == [] and lay.validate() == [] and r["from_device"] == "fixture-phone"
    assert [n.id for n in lay.dock] == ["com.t.a0"]
    assert _ids(lay)[0] == [lay.pages[0][0].id, "Box", *[f"com.t.a{i}" for i in range(3, 10)]]
    assert lay.pages[0][0].kind == "widget" and lay.pages[0][0].name == "T"      # the tablet's widget, not the phone's
    assert _ids(lay)[1] == [f"com.t.a{i}" for i in range(10, 20)]
    assert sorted(n.id for n in lay.library) == ["com.t.a30", "com.t.a31", "com.t.only0", "com.t.only1"]
    assert sorted(r["new_since_saved"]) == ["A30", "A31", "ONLY0", "ONLY1"] and r["no_longer_installed"] == []
    # nothing appeared or vanished, apart from the folder the copy made
    assert sorted(i for i in lay.nodes if not i.startswith("folder:")) == [i for i in before if not i.startswith("folder:")]
    assert pad.undo() and _ids(pad.require())[0][1] == "com.t.a19"                # one undo step
    # with no name: the other device's draft as it stands
    phone.edit(lambda l: l.move("com.t.a19", "page:1", 1))
    r = pad.copy_layout("fixture-phone")
    assert _ids(pad.require())[0][1] == "com.t.a19" and r["problems"] == []
    # apps the tablet doesn't have are reported and skipped
    small = _device(tmp_path, "mini", [], [[a[3], a[4], a[12]]], library=[])
    r = small.copy_layout("fixture-phone", "Work")
    assert _ids(small.require()) == [["com.t.a3", "com.t.a4"], ["com.t.a12"]]
    assert len(r["no_longer_installed"]) == 17 and small.require().validate() == []
    for bad in ("", "..", "fixture-mini", "nobody"):
        with pytest.raises(LayoutError):
            small.copy_layout(bad, "Work")
    with pytest.raises(LayoutError):
        small.copy_layout("fixture-phone", "Nope")


def test_a_layout_from_a_larger_screen_is_reflowed_to_fit(tmp_path):
    a = _apps("a", 70)
    ipad = Grid(6, 5, 15, 16)                                       # 30 icons a page, 15 in the dock
    pad = _device(tmp_path, "pad", a[60:68], [a[0:30], a[30:40], a[40:60]], grid=ipad)
    pad.save_layout("Mine")
    phone = _device(tmp_path, "phone", [], [a[59::-1], a[60:68]][0:1] + [a[60:68]], library=[])
    r = phone.copy_layout("fixture-pad", "Mine")
    lay = phone.require()
    assert lay.validate() == [] and r["problems"] == [] and r["other_grid"] and r["reflowed"] > 0
    assert [n.id for n in lay.dock] == [f"com.t.a{i}" for i in range(60, 64)]        # a dock of four
    flat = [n.id for p in lay.pages for n in p]
    assert flat == [f"com.t.a{i}" for i in (64, 65, 66, 67)] + [f"com.t.a{i}" for i in range(60)]   # order kept
    assert [len(p) for p in lay.pages] == [24, 20, 20]               # spill-over took up the room on page 2
    # the other way round nothing needs to move
    r = pad.copy_layout("fixture-phone")
    assert r["reflowed"] == 0 and pad.require().validate() == []
    # reflow leaves a page alone when it fits, and keeps widgets on their page
    lay = Layout([[], [mkwidget("W", "large"), *_apps("b", 12)], _apps("c", 3)], library=[])
    assert reflow(lay) == 4 and lay.validate() == []
    assert [n.kind for n in lay.pages[0]][:1] == ["widget"] and len(lay.pages[1]) == 7
    assert [n.name for n in lay.pages[1][:4]] == ["B8", "B9", "B10", "B11"]


# ---- the terminal ------------------------------------------------------------------------------

def _cli(monkeypatch, capsys, tmp_path, *argv):
    from homescreen import cli, config
    monkeypatch.setattr(sys, "argv", ["homescreen", *argv])
    monkeypatch.setattr(config, "_session", None)
    with pytest.raises(SystemExit) as e:
        cli.main()
    return e.value.code, capsys.readouterr()


def test_arranging_from_the_terminal(tmp_path, monkeypatch, capsys):
    from homescreen import cli, config
    a = _apps("a", 24)
    src = tmp_path / "phone.plist"
    src.write_bytes(plistlib.dumps({"buttonBar": [], "iconLists": [a[23:11:-1], a[11::-1][:12]], "ignored": []}))
    known = [x["bundleIdentifier"] for x in a]
    biome(tmp_path / "remote", week(known))
    monkeypatch.setattr(usage, "BIOME", tmp_path / "remote")
    monkeypatch.setattr(usage.load, "__defaults__", (30, tmp_path / "remote"))
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(cli, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "make_source", lambda: FileSource(src))
    go = lambda *argv: _cli(monkeypatch, capsys, tmp_path, *argv)   # noqa: E731
    pages = lambda: [[n.name for n in p] for p in Session(FileSource(src), tmp_path / "data").require().pages]   # noqa: E731

    assert go("read")[0] == 0
    code, out = go("optimize", "--usage", "mac", "--thumb", "right")
    assert code == 0 and "estimated swipes" in out.out and "Draft changed" in out.out
    assert set(pages()[0]) <= {f"A{i}" for i in range(16)}           # the 16 used apps fill page 1 first
    assert pages()[0][-1] in ("A0", "A4", "A8", "A12")               # a most-used app in the bottom right corner
    assert go("reset")[0] == 0 and pages()[0][0] == "A23"
    code, out = go("optimize", "--when", "weekend")
    assert code == 0 and {"A12", "A13", "A14", "A15"} <= set(pages()[0])
    code, out = go("efficiency", "--usage", "mac", "--unused-to-library")
    assert code == 0 and "to the App Library" in out.out and len(pages()) == 1
    go("reset")
    code, out = go("sort", "alpha", "--all-pages")
    assert code == 0 and pages()[0][:3] == ["A0", "A1", "A10"]
    go("reset")
    code, out = go("times")
    assert code == 0 and "Work hours" in out.out and "Weekends" in out.out and "Draft changed" not in out.out
    code, out = go("focus", "--all-pages", "--work", "9-17")
    assert code == 0 and "Work hours: show pages 1, 2" in out.out and "Settings > Focus" in out.out
    assert pages()[1] == ["A4", "A5", "A6", "A7"]
    assert go("focus", "--work", "nine")[0] == 2                     # a clear error, not a traceback
    assert go("tidy")[0] == 0
    code, out = go("group", "types", "--dry-run")
    assert code == 0 and out.out.strip().startswith("{")
    code, out = go("layouts", "devices")
    assert code == 0 and out.out.strip() == "[]"


def test_focus_pages_holds_up_on_random_layouts():
    from test_pins import leaf_ids, random_layout, spots
    ran = 0
    for seed in range(300):
        lay, opens, rnd = random_layout(seed)
        hours = {}
        for b, n in opens.items():
            h = [0] * 48
            lean = rnd.choice([range(9, 17), range(17, 24), range(24, 48), range(48)])
            for _ in range(2 * n):
                h[rnd.choice(lean)] += 1
            hours[b] = h
        u = {"ok": True, "days": 30, "opens": opens, "hours": hours}
        top = [n for p in lay.pages for n in p if n.kind in ("app", "folder")]
        pinned = {n.id for n in rnd.sample(top, min(len(top), rnd.randint(0, 4)))}
        lay.locked = set(pinned)
        was, leaves, dock = spots(lay, pinned), leaf_ids(lay), [n.id for n in lay.dock]
        keep = rnd.random() < 0.5
        first = [n.id for n in lay.pages[0]]
        r = usage.focus_pages(lay, u, keep_first_page=keep, reach=rnd.choice([None, "left", "right"]))
        where = f"seed {seed}"
        assert lay.validate() == [] and leaf_ids(lay) == leaves, where
        assert spots(lay, pinned) == was and [n.id for n in lay.dock] == dock, where
        assert not keep or [n.id for n in lay.pages[0]] == first, where
        assert len(r["page_for"]) == len(lay.pages) and all(p for p in lay.pages), where
        ran += 1
    assert ran == 300


def test_time_of_week_through_the_editor_and_the_assistant(tmp_path, monkeypatch):
    import importlib
    from starlette.testclient import TestClient
    a = _apps("a", 24)
    src = tmp_path / "phone.plist"
    src.write_bytes(plistlib.dumps({"buttonBar": [], "iconLists": [a[23:11:-1], a[11::-1][:12]], "ignored": []}))
    other = tmp_path / "pad.plist"
    other.write_bytes(plistlib.dumps({"buttonBar": [], "iconLists": [a[:20]], "ignored": []}))
    pad = Session(FileSource(other), tmp_path / "data", device="fixture-pad")
    run(pad.read())
    pad.save_layout("Tablet")
    biome(tmp_path / "remote", week([x["bundleIdentifier"] for x in a]))
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(src))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    import homescreen.config as config
    import homescreen.server as server
    import homescreen.ui as ui
    importlib.reload(config)
    importlib.reload(ui)
    importlib.reload(server)
    monkeypatch.setattr(usage.load, "__defaults__", (30, tmp_path / "remote"))
    c = TestClient(ui.app, base_url="http://127.0.0.1")
    h = {"X-Token": ui.TOKEN}
    op = lambda op_, **args: c.post("/api/op", json={"op": op_, "args": args}, headers=h)   # noqa: E731
    names = lambda v: [[it["name"] for it in p] for p in v["pages"]]                         # noqa: E731
    v = c.post("/api/read", json={}, headers=h).json()
    assert v["settings"]["when"] == "all"
    s = config.session()
    # usage from the device has no times: the menu's choice is ignored, an explicit one is refused
    s.usage = {"ok": True, "source": "device", "days": 30, "opens": {x["bundleIdentifier"]: 5 for x in a[:16]},
               "days_seen": {x["bundleIdentifier"]: 5 for x in a[:16]}}
    assert op("set_setting", key="when", value="night").status_code == 400
    v = op("set_setting", key="when", value="weekend").json()
    assert v["settings"]["when"] == "weekend" and v["usage"]["hours"] is False
    assert op("optimize_usage").status_code == 200
    op("undo")
    assert op("optimize_usage", when="weekend").status_code == 400
    # the Focus plan reads Screen Time itself
    plan = c.post("/api/plan", json={"kind": "focus", "keep_first_page": False}, headers=h).json()
    assert [x["slot"] for x in plan["slots"]] == ["work", "home", "weekend"]
    assert sorted(it["name"] for it in plan["groups"]["work"]) == ["A4", "A5", "A6", "A7"]
    assert c.get("/api/state", headers=h).json()["usage"]["hours"] is True
    v = op("optimize_usage").json()                                   # now the menu's "weekend" applies
    assert {"A12", "A13", "A14", "A15"} <= set(names(v)[0])
    op("undo")
    r = op("focus_pages").json()
    assert names(r)[1] == ["A4", "A5", "A6", "A7"] and r["report"]["focus"][0]["show_pages"] == [1, 2]
    assert r["diff"]["problems"] == []
    op("undo")
    # another device's layout
    got = c.get("/api/layouts", headers=h).json()
    assert [(o["device"], [x["name"] for x in o["layouts"]]) for o in got["others"]] == [("fixture-pad", ["Tablet"])]
    r = op("copy_layout", device="fixture-pad", name="Tablet").json()
    assert names(r)[0] == [f"A{i}" for i in range(20)] and r["report"]["new_since_saved"] == ["A20", "A21", "A22", "A23"]
    assert op("copy_layout", device="fixture-phone").status_code == 400
    op("undo")
    # the assistant's tools
    t = run(server.time_of_day())
    assert t["ok"] and [x["slot"] for x in t["slots"]] == ["work", "home", "weekend"]
    assert run(server.time_of_day(17, 9))["ok"] is False
    r = run(server.optimize_by_usage(when="work"))
    assert r["ok"] and {"A4", "A5", "A6", "A7"} <= {n.name for n in s.require().pages[0]}
    assert r["swipes_after"] == usage.swipes(s.require(), s.usage["opens"])
    server.undo()
    assert run(server.optimize_by_usage(when="lunch"))["ok"] is False
    assert run(server.total_efficiency(when="home"))["ok"]
    server.undo()
    r = run(server.focus_pages(thumb="right"))
    assert r["ok"] and r["problems"] == [] and [x["group"] for x in r["page_for"]][:2] == ["always", "work"]
    server.undo()
    d = server.other_devices()
    assert d["devices"][0]["device"] == "fixture-pad"
    r = server.copy_layout_from_device("fixture-pad")
    assert r["ok"] and r["problems"] == [] and len(s.require().pages[0]) == 20
    assert server.copy_layout_from_device("nobody")["ok"] is False


def test_the_claude_desktop_extension_builds(tmp_path):
    import importlib.util
    import json
    import zipfile
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("make_mcpb", root / "macapp" / "make_mcpb.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    from homescreen import __version__, server
    out = mod.build(tmp_path)
    assert out.name == f"Homescreen-{__version__}.mcpb"
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == ["LICENSE", "icon.png", "manifest.json", "server/homescreen-mcp.sh"]
        m = json.loads(z.read("manifest.json"))
        script = z.getinfo("server/homescreen-mcp.sh")
        assert (script.external_attr >> 16) & 0o111 and z.read(script).startswith(b"#!/bin/sh")
        assert z.read("icon.png")[:4] == b"\x89PNG"
    for key in ("manifest_version", "name", "version", "description", "author", "server"):
        assert m[key]
    assert m["version"] == __version__ and m["compatibility"]["platforms"] == ["darwin"]
    assert m["server"]["entry_point"] == "server/homescreen-mcp.sh"
    assert m["server"]["mcp_config"]["args"][0] == "${__dirname}/server/homescreen-mcp.sh"
    assert {t["name"] for t in m["tools"]} == {t.name for t in run(server.mcp.list_tools())}
    assert all(t["description"] and "\n" not in t["description"] for t in m["tools"])


# ---- used a lot, but only in the App Library ------------------------------------------------

def test_apps_used_a_lot_but_only_in_the_app_library_come_back():
    a, lib = _apps("a", 30), _apps("lib", 6)
    lay = Layout([[a[0]], a[1:25], [mkwidget("W", "small"), *a[25:30]]], library=lib)
    opens = {f"com.t.a{i}": 10 + i for i in range(20)}                       # the typical app: about 20 opens
    opens |= {"com.t.lib0": 500, "com.t.lib1": 20, "com.t.lib2": 3, "com.t.lib3": 1}
    found = usage.library_usage(lay, opens)
    assert found["bar"] == 20
    assert [(n.name, c, lot) for n, c, lot in found["apps"]] == [("LIB0", 500, True), ("LIB1", 20, True), ("LIB2", 3, False), ("LIB3", 1, False)]
    on_before = [[n.id for n in p] for p in lay.pages]
    r = usage.bring_back(lay, opens)
    assert [x["name"] for x in r["brought_back"]] == ["LIB0", "LIB1"] and lay.validate() == []
    assert [n.id for n in lay.pages[0]] == on_before[0]                       # page 1 left alone (and it is full)
    assert [n.id for n in lay.pages[1]] == on_before[1] + ["com.t.lib0", "com.t.lib1"]
    assert sorted(n.name for n in lay.library) == ["LIB2", "LIB3", "LIB4", "LIB5"]
    assert r["swipes_after"] < r["swipes_before"]
    # chosen ids, onto page 1 when it has room, and a new page when nothing has
    lay = Layout([[], a[:23], a[23:30]], library=lib)
    r = usage.bring_back(lay, opens, ["com.t.lib3", "com.t.lib0"], keep_first_page=False)
    assert [(x["name"], x["page"]) for x in r["brought_back"]] == [("LIB0", 1), ("LIB3", 2)]
    lay = Layout([[], a[:24]], library=lib)
    r = usage.bring_back(lay, opens, ["com.t.lib2"])
    assert len(lay.pages) == 2 and [n.name for n in lay.pages[1]] == ["LIB2"] and lay.validate() == []
    with pytest.raises(LayoutError):
        usage.bring_back(lay, opens, ["com.t.a1"])                            # not in the App Library
    with pytest.raises(LayoutError):
        usage.bring_back(Layout([[], a[:4]]), opens)                          # no App Library on this interface
    assert usage.library_usage(Layout([[], a[:4]]), opens) == {"bar": 0, "apps": []}
    assert usage.bring_back(Layout([[], a[:4]], library=lib[4:]), opens)["brought_back"] == []
    # Total Efficiency ranks them in: the most-used app of all ends up first on page 1
    lay = Layout([[], a[:24], a[24:30]], library=lib)
    r = usage.total_efficiency(lay, opens, bring=["com.t.lib0", "com.t.lib2"])
    assert r["brought_back"] == ["LIB0", "LIB2"] and lay.validate() == []
    assert lay.pages[0][0].id == "com.t.lib0" and "com.t.lib2" in {n.id for p in lay.pages for n in p}
    with pytest.raises(LayoutError):
        usage.total_efficiency(lay, opens, bring=["com.t.nope"])
    # pinned items and widgets stay put through it
    lay = Layout([[], [mkwidget("W", "medium"), *a[:10]], a[10:20]], library=lib)
    lay.locked = {"com.t.a12"}
    where = lay.positions()["com.t.a12"]
    usage.total_efficiency(lay, opens, bring=["com.t.lib0"])
    assert lay.positions()["com.t.a12"] == where and lay.pages[0][0].kind == "widget" and lay.validate() == []


def test_bringing_apps_back_through_the_editor_the_assistant_and_the_terminal(tmp_path, monkeypatch, capsys):
    import importlib
    from starlette.testclient import TestClient
    a, lib = _apps("a", 30), _apps("lib", 4)
    src = tmp_path / "phone.plist"
    src.write_bytes(plistlib.dumps({"buttonBar": [], "iconLists": [a[:24], a[24:]], "ignored": lib}))
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(src))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    import homescreen.config as config
    import homescreen.server as server
    import homescreen.ui as ui
    importlib.reload(config)
    importlib.reload(ui)
    importlib.reload(server)
    c = TestClient(ui.app, base_url="http://127.0.0.1")
    h = {"X-Token": ui.TOKEN}
    op = lambda op_, **args: c.post("/api/op", json={"op": op_, "args": args}, headers=h)   # noqa: E731
    c.post("/api/read", json={}, headers=h)
    s = config.session()
    opens = {f"com.t.a{i}": 10 + i for i in range(20)} | {"com.t.lib0": 400, "com.t.lib1": 2}
    s.usage = {"ok": True, "source": "mac", "days": 30, "opens": opens}
    plan = c.post("/api/plan", json={"kind": "library"}, headers=h).json()
    assert [(it["name"], it["count"], it["a_lot"]) for it in plan["items"]] == [("LIB0", 400, True), ("LIB1", 2, False)]
    r = op("bring_back", ids=["com.t.lib0"]).json()
    assert r["report"]["brought_back"][0]["page"] == 2 and r["pages"][1][-1]["name"] == "LIB0" and r["diff"]["problems"] == []
    assert len(r["library"]) == 3
    op("undo")
    assert op("bring_back", ids=["com.t.a1"]).status_code == 400
    r = op("total_efficiency", bring=["com.t.lib0"]).json()
    assert r["pages"][0][0]["name"] == "LIB0"
    op("undo")
    # the assistant
    found = run(server.used_but_not_on_home_screen())
    assert found["ok"] and found["bar"] == 20 and [x["name"] for x in found["apps"] if x["a_lot"]] == ["LIB0"]
    r = run(server.bring_back_from_library())
    assert r["ok"] and [x["name"] for x in r["brought_back"]] == ["LIB0"] and r["problems"] == []
    server.undo()
    r = run(server.total_efficiency(bring_back=["com.t.lib0", "com.t.lib1"]))
    assert r["ok"] and r["brought_back"] == ["LIB0", "LIB1"]
    server.undo()
    assert run(server.bring_back_from_library(["nope"]))["ok"] is False
    # the terminal
    from homescreen import cli
    monkeypatch.setattr(cli, "_usage", lambda s_, *a_, **k_: _ready(s_, opens))
    go = lambda *argv: _cli(monkeypatch, capsys, tmp_path, *argv)   # noqa: E731
    code, out = go("bring", "--list")
    assert code == 0 and "* LIB0" in out.out and "Draft changed" not in out.out
    code, out = go("bring")
    assert code == 0 and "LIB0 -> page 2" in out.out and "Draft changed" in out.out
    go("reset")
    code, out = go("efficiency", "--bring-back")
    assert code == 0 and "brought back from the App Library: LIB0" in out.out


async def _ready(s, opens):
    s.require()
    s.usage = {"ok": True, "source": "mac", "days": 30, "opens": opens}
    return s.usage


# ---- the device changed between read and apply -------------------------------------------------

def test_apply_takes_on_app_library_changes_and_explains_any_other(tmp_path):
    a, lib = _apps("a", 8), _apps("lib", 3)
    f = tmp_path / "phone.plist"
    write = lambda pages, library: f.write_bytes(plistlib.dumps(   # noqa: E731
        {"buttonBar": [a[0]], "iconLists": pages, "ignored": library}))
    write([a[1:5], a[5:8]], lib)
    s = Session(FileSource(f), tmp_path / "data")
    run(s.read())
    s.edit(lambda l: l.move("com.t.a7", "page:1", 0))
    # meanwhile an app installs and another is deleted, both only in the App Library
    write([a[1:5], a[5:8]], [lib[0], lib[2], mkapp("com.t.fresh", "Fresh")])
    r = run(s.apply(s.require().token()))
    assert r["ok"] and r["changed_on_device"] == {"installed": ["Fresh"], "removed": ["LIB1"]}
    now = plistlib.loads(f.read_bytes())
    assert now["iconLists"][0][0]["bundleIdentifier"] == "com.t.a7"                    # the edit was written
    assert sorted(x["bundleIdentifier"] for x in now["ignored"]) == ["com.t.fresh", "com.t.lib0", "com.t.lib2"]
    assert s.require().diff()["items_moved"] == 0
    # an icon moved on the device itself: nothing is written, and the message says which
    s.edit(lambda l: l.move("com.t.a6", "page:1", 0))
    pages = plistlib.loads(f.read_bytes())["iconLists"]
    pages[1].reverse()
    write(pages, now["ignored"])
    before = f.read_bytes()
    with pytest.raises(LayoutError) as e:
        run(s.apply(s.require().token()))
    msg = str(e.value)
    assert "nothing was written" in msg and "moved on the iPhone" in msg and ("A5" in msg or "A6" in msg)
    assert f.read_bytes() == before
    # an app the draft placed on a page was deleted from the device: not merged either
    s2 = Session(FileSource(f), tmp_path / "data2")
    run(s2.read())
    s2.edit(lambda l: l.move("com.t.fresh", "page:1", 0))
    write(pages, [x for x in now["ignored"] if x["bundleIdentifier"] != "com.t.fresh"])
    with pytest.raises(LayoutError, match="removed from the iPhone but placed in your draft: Fresh"):
        run(s2.apply(s2.require().token()))


# ---- widget ideas ----------------------------------------------------------------------------

def _w(bundle, size, name=None):
    return {"iconType": "custom", "gridSize": size, "displayName": name or bundle.split(".")[-1],
            "elements": [{"containerBundleIdentifier": bundle, "kind": "k"}], "uniqueIdentifier": f"W-{bundle}-{size}"}


def test_widget_ideas_flag_wasted_widgets_and_suggest_ones_for_the_most_used_apps():
    from homescreen import widgets
    named = {"net.whatsapp.WhatsApp": "WhatsApp", "com.microsoft.Office.Outlook": "Outlook", "com.anthropic.claude": "Claude",
             "com.google.Maps": "Google Maps", "uk.co.bbc.news": "BBC News", "com.reddit.Reddit": "Reddit",
             "com.apple.mobileslideshow": "Photos", "com.apple.weather": "Weather", "com.apple.reminders": "Reminders"}
    apps = {b: mkapp(b, n) for b, n in named.items()}
    filler = _apps("f", 12)
    page1 = [_w("com.apple.mobilecal", "small", "Calendar"), _w("com.apple.mobiletimer", "small", "Clock"),
             apps["com.google.Maps"], apps["com.microsoft.Office.Outlook"], apps["uk.co.bbc.news"], *filler]
    page2 = [mkfolder("News", [apps["com.reddit.Reddit"], apps["com.apple.mobileslideshow"]]),
             _w("com.apple.weather", "medium", "Weather"), {**_w("com.x.vpn", "small", "VPN")}]
    lay = Layout([[apps["net.whatsapp.WhatsApp"], apps["com.anthropic.claude"]], page1, page2],
                 library=[apps["com.apple.reminders"], apps["com.apple.weather"]])
    before = lay.to_state()
    opens = {"net.whatsapp.WhatsApp": 483, "com.microsoft.Office.Outlook": 232, "com.anthropic.claude": 246,
             "com.google.Maps": 72, "uk.co.bbc.news": 92, "com.reddit.Reddit": 66, "com.apple.mobileslideshow": 95,
             "com.apple.weather": 40, "com.apple.reminders": 30}
    r = widgets.suggest(lay, {"ok": True, "source": "mac", "days": 30, "opens": opens})
    assert lay.to_state() == before                                        # advice only
    cur = {w["name"]: w for w in r["current"]}
    assert cur["Clock"]["verdict"] == "drop" and "status bar" in cur["Clock"]["why"]
    assert cur["Calendar"]["verdict"] == "check" and cur["Calendar"]["switch_to"] == "Up Next"
    assert cur["Weather"]["verdict"] == "keep"
    assert cur["VPN"]["verdict"] == "check" and "No recorded use" in cur["VPN"]["why"]   # unknown app, never opened
    assert r["freed_slots"] == 4 and r["ranked_by"] == "usage"
    names = [i["name"] for i in r["ideas"]]
    # ranked by use; a glance widget counts double a launcher one; WhatsApp has no widget; Weather already has one
    assert names == ["Outlook", "Claude", "BBC News", "Google Maps", "Reddit", "Photos"]
    assert "WhatsApp" not in names and "Weather" not in names
    top = r["ideas"][0]
    assert top["replaces"] == cur["Clock"]["id"] and top["size"] == "small" and top["page"] == 1
    assert "232 times" in top["why"] and "in place of the Clock widget" in top["where"]
    assert cur["Clock"]["replace_with"] == "Outlook"
    assert r["ideas"][1]["size"] == "medium" and r["ideas"][1]["slots"] == 8             # second best gets its best size
    assert all(i["where"] for i in r["ideas"]) and all(i["size"] in i["sizes"] for i in r["ideas"])
    assert r["stack"] and len(r["stack"]["names"]) >= 2 and "Smart Stack" in r["stack"]["why"]
    # usage counted in days reads as days
    r = widgets.suggest(lay, {"ok": True, "source": "device", "days": 12, "opens": opens, "days_seen": {b: 9 for b in opens}})
    assert "on 9 of the last 12 days" in r["ideas"][0]["why"]
    # no usage: ideas follow the first screen, and no counts are claimed
    r = widgets.suggest(lay, None)
    assert r["ranked_by"] == "position" and [i["name"] for i in r["ideas"]] == ["Claude", "Google Maps", "Outlook", "BBC News"]
    assert all(i["count"] is None and "times" not in i["why"] for i in r["ideas"])
    # a Smart Stack is left alone; a page with no widgets and nothing known gives nothing
    stack = {"iconType": "custom", "gridSize": "small", "displayName": "Stack", "uniqueIdentifier": "S1",
             "elements": [{"containerBundleIdentifier": "com.apple.mobiletimer"}, {"containerBundleIdentifier": "com.apple.weather"}]}
    r = widgets.suggest(Layout([[], [stack, *_apps("z", 3)]], library=[]), None)
    assert r["current"][0]["verdict"] == "keep" and r["current"][0]["stack"] and r["ideas"] == [] and r["stack"] is None
    # every catalog entry is usable
    for b, (name, kind, shows, sizes, best, glance) in widgets.CATALOG.items():
        assert name and kind and shows and best in sizes and set(sizes) <= set(widgets.SLOTS) and isinstance(glance, bool), b


def test_widget_ideas_through_the_editor_the_assistant_and_the_terminal(tmp_path, monkeypatch, capsys):
    import importlib
    from starlette.testclient import TestClient
    out = mkapp("com.microsoft.Office.Outlook", "Outlook")
    src = tmp_path / "phone.plist"
    src.write_bytes(plistlib.dumps({"buttonBar": [], "ignored": [],
                                    "iconLists": [[_w("com.apple.mobiletimer", "small", "Clock"), out, *_apps("a", 6)]]}))
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(src))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    import homescreen.config as config
    import homescreen.server as server
    import homescreen.ui as ui
    importlib.reload(config)
    importlib.reload(ui)
    importlib.reload(server)
    c = TestClient(ui.app, base_url="http://127.0.0.1")
    h = {"X-Token": ui.TOKEN}
    c.post("/api/read", json={}, headers=h)
    s = config.session()
    opens = {"com.microsoft.Office.Outlook": 200} | {f"com.t.a{i}": 5 for i in range(6)}
    s.usage = {"ok": True, "source": "mac", "days": 30, "opens": opens}
    r = c.post("/api/plan", json={"kind": "widgets"}, headers=h).json()
    assert r["current"][0]["verdict"] == "drop" and r["ideas"][0]["name"] == "Outlook" and r["ideas"][0]["replaces"]
    assert r["view"]["diff"]["items_moved"] == 0
    a = run(server.widget_ideas())
    assert a["ok"] and a["ideas"][0]["widget"] == "Calendar or Mail" and "Add Widget" in a["how"]
    from homescreen import cli
    monkeypatch.setattr(cli, "_usage", lambda s_, *a_, **k_: _ready(s_, opens))
    code, text = _cli(monkeypatch, capsys, tmp_path, "widgets")
    assert code == 0 and "drop   Clock" in text.out and "Outlook: Calendar or Mail, small" in text.out
    assert "Draft changed" not in text.out
