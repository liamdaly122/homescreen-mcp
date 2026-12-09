import asyncio
import importlib
import plistlib

import pytest

from homescreen import organize
from homescreen.device import FileSource
from homescreen.model import Layout, LayoutError
from homescreen.session import Session

from fake_phone import build


@pytest.fixture
def dict_phone(tmp_path):
    path = tmp_path / "phone.plist"
    colors = build(path, as_dict=True)
    return path, colors


def session_for(path, tmp_path):
    s = Session(FileSource(path), tmp_path / "data")
    asyncio.run(s.read())
    return s


def test_edit_is_atomic_and_undoable(dict_phone, tmp_path):
    s = session_for(dict_phone[0], tmp_path)
    before = s.require().token()
    first = s.require().pages[2][1].id
    with pytest.raises(LayoutError):
        # first move succeeds, second fails: the whole step must roll back
        w = next(n.id for n in s.require().nodes.values() if n.kind == "widget")
        s.edit(lambda lay: (lay.move(first, "library"), lay.move(w, "library")))
    assert s.require().token() == before and s.history() == {"undo": 0, "redo": 0}
    s.edit(lambda lay: lay.move(first, "library"))
    assert s.require().diff()["to_app_library"] == 1
    assert s.undo() and s.require().token() == before
    assert s.redo() and s.require().diff()["to_app_library"] == 1


def test_page_ops_and_dissolve(dict_phone, tmp_path):
    s = session_for(dict_phone[0], tmp_path)
    lay = s.require()
    n = len(lay.pages)
    lay.insert_page(2)
    assert lay.pages[1] == [] and len(lay.pages) == n + 1
    lay.move_page(2, n + 1)
    assert lay.pages[-1] == []
    lay.delete_page(n + 1)
    folder = next(x for x in lay.pages[1] if x.kind == "folder")
    kids = [c.id for p in folder.children for c in p]
    lay.dissolve_folder(folder.id)
    assert [x.id for x in lay.pages[1]][1:1 + len(kids)] == kids
    in_lib = len(lay.library)
    page = next(i for i, p in enumerate(lay.pages, 1) if p and all(x.kind != "widget" for x in p))
    apps_on_page = sum(len([c for q in x.children for c in q]) if x.kind == "folder" else 1 for x in lay.pages[page - 1])
    lay.delete_page(page)
    assert len(lay.library) == in_lib + apps_on_page
    with pytest.raises(LayoutError, match="widgets"):
        lay.delete_page(1)


def test_sorts_keep_items_and_page_one(dict_phone, tmp_path):
    path, color_of = dict_phone
    s = session_for(path, tmp_path)
    page1 = [x.id for x in s.require().pages[0]]
    colors = asyncio.run(s.icon_colors())
    s.edit(lambda lay: organize.by_color(lay, colors))
    lay = s.require()
    assert lay.validate() == [] and [x.id for x in lay.pages[0]] == page1
    loose = [x.id for p in lay.pages[1:] for x in p if x.kind == "app"]
    fams = [color_of[i] for i in loose]
    order = [f for f in organize.COLOR_ORDER if f in fams]
    assert fams == sorted(fams, key=order.index)
    s.edit(lambda lay: organize.alphabetical(lay))
    assert s.require().validate() == []
    s.edit(lambda lay: organize.sort_folder_contents(lay))
    assert s.require().validate() == []


def test_into_folders(dict_phone, tmp_path):
    s = session_for(dict_phone[0], tmp_path)
    lay = s.require()
    social = next(x for p in lay.pages for x in p if x.kind == "folder" and x.name == "Social")
    loose = [x.id for p in lay.pages[2:] for x in p if x.kind == "app"]
    res = s.edit(lambda lay: organize.into_folders(lay, {"social": loose[:2], "Brand New": loose[2:5],
                                                         "Lonely": loose[5:6]}))
    lay = s.require()
    assert res["count"] == 5 and set(res["filed"]) == {"Social", "Brand New"}
    assert set(loose[:2]) <= {c.id for p in social.children for c in p}
    assert all(len(p) <= 9 for p in social.children)
    new = next(x for p in lay.pages for x in p if x.kind == "folder" and x.name == "Brand New")
    assert [c.id for c in new.children[0]] == loose[2:5]
    assert lay.validate() == []


def test_app_api_guards_and_ops(dict_phone, tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(dict_phone[0]))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "appdata"))
    import homescreen.config as config
    import homescreen.ui as ui
    importlib.reload(config)
    importlib.reload(ui)
    c = TestClient(ui.app, base_url="http://127.0.0.1:8765")
    assert c.get("/").status_code == 200 and ui.TOKEN in c.get("/").text
    assert c.post("/api/read", json={}).status_code == 403
    assert TestClient(ui.app, base_url="http://evil.example").get("/api/state").status_code == 403
    h = {"X-Token": ui.TOKEN}
    v = c.post("/api/read", json={}, headers=h).json()
    assert v["loaded"] and v["library"] is not None
    app_id = next(x["id"] for x in v["pages"][2] if x["kind"] == "app")
    v = c.post("/api/op", json={"op": "move", "args": {"id": app_id, "target": "library"}}, headers=h).json()
    assert v["diff"]["to_app_library"] == 1 and v["history"]["undo"] == 1
    wid = next(x["id"] for p in v["pages"] for x in p if x["kind"] == "widget")
    bad = c.post("/api/op", json={"op": "move", "args": {"id": wid, "target": "dock"}}, headers=h)
    assert bad.status_code == 400 and "dock" in bad.json()["error"]
    r = c.post("/api/apply", json={"token": v["diff"]["apply_token"]}, headers=h).json()
    assert r["result"]["ok"]
    assert c.get("/api/backups").json()["backups"]
    assert c.get("/icon", params={"id": app_id}).status_code == 200


def test_screen_time_reader_and_optimizer(tmp_path):
    import time
    from homescreen import usage
    from fake_phone import app as mkapp
    # two synced "devices": the phone (opens of its own apps) and an unrelated Mac
    now_us = int((time.time() - usage.MAC_EPOCH) * 1e6)
    old_us = int((time.time() - 60 * 86400 - usage.MAC_EPOCH) * 1e6)
    phone, mac, other = (tmp_path / "remote" / n for n in ("PHONE", "MAC", "OLD"))
    for d in (phone, mac, other):
        d.mkdir(parents=True)
    rec = lambda b, n: (b"SEGB" + (b"\x00\x0a" + b.encode() + b"J") * (2 * n))
    (phone / str(now_us)).write_bytes(rec("com.a.hot", 50) + rec("com.a.warm", 10) + rec("com.a.cold", 1))
    (mac / str(now_us)).write_bytes(rec("com.apple.dt.Xcode", 99))
    (other / str(old_us)).write_bytes(rec("com.a.cold", 500))  # older than 30 days: ignored
    known = {"com.a.hot", "com.a.warm", "com.a.cold", "com.a.never"}
    u = usage.load(known, 30, tmp_path / "remote")
    assert u["ok"] and u["opens"] == {"com.a.hot": 50, "com.a.warm": 10, "com.a.cold": 1}
    assert [d["id"] for d in u["devices"]] == ["PHONE"]
    # hot app buried on page 3, cold app on page 1
    state = [[], [mkapp("com.a.cold", "Cold")], [mkapp("com.a.never", "Never")], [mkapp("com.a.hot", "Hot"), mkapp("com.a.warm", "Warm")]]
    lay = Layout(state, library=[])
    assert usage.swipes(lay, u["opens"]) == 50 * 2 + 10 * 2
    # Optimize keeps the pages as they are (3 pages, same number of icons each)
    res = usage.optimize(lay, u["opens"])
    assert res["swipes_before"] == 120 and res["swipes_after"] == 10 + 1 * 2
    assert [[n.id for n in p] for p in lay.pages] == [["com.a.hot"], ["com.a.warm"], ["com.a.cold", "com.a.never"]]
    # Total Efficiency rebuilds them: everything fits on one page
    res = usage.total_efficiency(lay, u["opens"])
    assert res["swipes_after"] == 0 and (res["pages_before"], res["pages_after"]) == (3, 1)
    assert [n.id for n in lay.pages[0]][:3] == ["com.a.hot", "com.a.warm", "com.a.cold"]
    assert lay.validate() == []
    assert usage.load(known, 30, tmp_path / "missing")["ok"] is False


def test_bank_and_swap(dict_phone, tmp_path):
    s = session_for(dict_phone[0], tmp_path)
    lay = s.require()
    wpage, w = next((i, x.id) for i, p in enumerate(lay.pages, 1) for x in p if x.kind == "widget")
    a, b = [x.id for x in lay.pages[3] if x.kind == "app"][:2]
    s.edit(lambda lay: (lay.move(w, "bank"), lay.move(a, "bank")))
    assert any("App Bank" in p for p in s.require().validate())
    # the bank survives undo/redo and a restart of the session
    s.undo(); s.redo()
    s2 = Session(FileSource(dict_phone[0]), tmp_path / "data")
    assert [n.id for n in s2.require().bank] == [w, a]
    with pytest.raises(LayoutError):
        s2.edit(lambda lay: lay.move(w, next(n.id for n in lay.nodes.values() if n.kind == "folder")))
    s2.edit(lambda lay: (lay.move(w, f"page:{wpage}", 0), lay.move(a, "page:4", 0)))
    assert s2.require().validate() == []
    s2.edit(lambda lay: lay.swap(a, b))
    ids = [x.id for x in s2.require().pages[3]]
    assert ids.index(b) < ids.index(a)
    with pytest.raises(LayoutError, match="widgets"):
        s2.edit(lambda lay: lay.swap(w, next(x.id for x in lay.dock)))


def test_widget_configuration_ids_survive_writes(tmp_path):
    """A configured widget's element id must go out as uniqueIdentifier, and an id iOS dropped
    must be restored from an earlier read."""
    from homescreen.device import to_root_archive
    from fake_phone import app as mkapp
    w = {"bundleIdentifier": "dk.simonbs.Scriptable.ScriptableWidget", "containerBundleIdentifier": "dk.simonbs.Scriptable",
         "displayIdentifier": "W-DISPLAY", "elementType": "widget", "gridSize": "small", "iconLists": [],
         "iconType": "custom", "userSelectedElementIdentifier": "ELEMENT-1"}
    out = to_root_archive([[], [w, mkapp("com.a.b", "B")]], [])
    sent = out["iconLists"][0][0]
    assert sent["uniqueIdentifier"] == "ELEMENT-1" and "iconLists" not in sent
    stack = {**w, "elements": [{"uniqueIdentifier": "E1"}, {"uniqueIdentifier": "E2"}]}
    assert "uniqueIdentifier" not in to_root_archive([[], [stack]], [])["iconLists"][0][0]

    path = tmp_path / "phone.plist"
    path.write_bytes(plistlib.dumps([[], [w, mkapp("com.a.b", "B")]]))
    s = Session(FileSource(path), tmp_path / "data")
    asyncio.run(s.read())                       # remembers ELEMENT-1
    dropped = {k: v for k, v in w.items() if k != "userSelectedElementIdentifier"}
    path.write_bytes(plistlib.dumps([[], [dropped, mkapp("com.a.b", "B")]]))   # iOS dropped it
    asyncio.run(s.read())
    res = asyncio.run(s.apply(s.require().token()))
    assert res["ok"]
    written = plistlib.loads(path.read_bytes())
    assert written[1][0]["userSelectedElementIdentifier"] == "ELEMENT-1"


# ---- gaps ---------------------------------------------------------------------------------

from pathlib import Path
IOS27 = Path(__file__).parent / "fixtures" / "ios27.2-sim-IconState.plist"

def _gap_layout():
    from fake_phone import app as mkapp, widget
    page = [widget("Weather", "small")] + [mkapp(f"com.g.a{i}", f"A{i}") for i in range(6)]
    return [[mkapp("com.g.dock", "Dock")], page]


def test_grid_placement_and_pins():
    lay = Layout(_gap_layout(), library=[])
    pos, problems = lay.place(lay.pages[0])
    w = next(n.id for n in lay.pages[0] if n.kind == "widget")
    assert problems == [] and pos[w] == (0, 0, 2, 2)
    assert pos["com.g.a0"] == (0, 2, 1, 1) and pos["com.g.a2"] == (1, 2, 1, 1) and pos["com.g.a4"] == (2, 0, 1, 1)
    lay.pin("com.g.a5", 1, 23)                       # bottom-right corner
    pos, problems = lay.place(lay.pages[0])
    assert problems == [] and pos["com.g.a5"] == (5, 3, 1, 1)
    lay.pin("com.g.a4", 1, 0)                        # a pinned app wins; the widget flows on
    pos = lay.place(lay.pages[0])[0]
    assert pos["com.g.a4"] == (0, 0, 1, 1) and pos[w][1] == 2
    with pytest.raises(LayoutError):
        lay.pin("com.g.a3", 1, 0)                    # two pins in one cell
    lay.unpin("com.g.a4")
    lay.pin(w, 1, 2)                                 # widget to the right half
    assert lay.place(lay.pages[0])[0][w] == (0, 2, 2, 2)
    lay.move("com.g.a5", "page:2")                   # moving drops the pin
    assert "com.g.a5" not in lay.pins
    lay.swap("com.g.a0", "com.g.a1")
    assert lay.validate() == []
    assert lay.diff()["gaps_changed"] == 1           # the widget pin


def test_gaps_round_trip_dict_format(tmp_path):
    from homescreen.device import to_root_archive, disk_pins
    raw = plistlib.loads(IOS27.read_bytes())
    path = tmp_path / "IconState.plist"
    path.write_bytes(plistlib.dumps(raw))
    s = Session(FileSource(path), tmp_path / "data")
    asyncio.run(s.read())
    s.edit(lambda lay: lay.pin("com.apple.MobileAddressBook", 2, 13))
    tok = s.require().token()
    s2 = Session(FileSource(path), tmp_path / "data")          # draft keeps the gap
    assert s2.require().pins == {"com.apple.MobileAddressBook": 13} and s2.require().token() == tok
    s.undo()
    assert s.require().pins == {}
    s.redo()
    assert asyncio.run(s.apply(s.require().token()))["ok"]
    written = plistlib.loads(path.read_bytes())
    assert disk_pins(written) == {"com.apple.MobileAddressBook": 13}
    asyncio.run(s.read())
    assert s.require().pins == {"com.apple.MobileAddressBook": 13}   # read back from the file
    # the phone payload carries page ids and listMetadata only when there are gaps
    lay = s.require()
    from homescreen.session import pins_by_page
    out = to_root_archive(lay.to_state(), lay.to_library() or [], pins_by_page(lay))
    pid = out["listUniqueIdentifiers"][1]
    assert out["listMetadata"][pid]["fixedLocations"] == {"com.apple.MobileAddressBook": 13}
    assert "listMetadata" not in to_root_archive(lay.to_state(), [], [{}, {}])


def test_gaps_remembered_when_device_cannot_report_them(tmp_path):
    """A real phone never reports gaps; gaps set in Homescreen must survive a re-read."""
    path = tmp_path / "phone.plist"
    path.write_bytes(plistlib.dumps(_gap_layout()))           # list format: no gap info
    s = Session(FileSource(path), tmp_path / "data")
    asyncio.run(s.read())
    assert s.gaps_readable is False
    s.edit(lambda lay: lay.pin("com.g.a5", 1, 23))
    assert asyncio.run(s.apply(s.require().token()))["ok"]
    asyncio.run(s.read())                                     # phone reports no gaps...
    assert s.require().pins == {"com.g.a5": 23}               # ...but Homescreen remembers it
    # a gap that no longer fits (page changed on the phone) is dropped, not forced
    page = _gap_layout()
    page[1] = page[1] + [{"bundleIdentifier": f"com.g.x{i}", "displayIdentifier": f"com.g.x{i}", "displayName": "X"} for i in range(13)]
    path.write_bytes(plistlib.dumps(page))
    asyncio.run(s.read())
    assert s.require().validate() == []


class HiddenWebClipPhone:
    """Like a real phone: the App Library is worked out from installed apps (so web clips in it
    are never reported), and a write puts any web clip it wasn't told about into a free cell."""
    name = "hidden-webclip-phone"
    pins = None

    def __init__(self, state, hidden):
        self.state, self.hidden, self.writes, self.apps = state, hidden, 0, []

    async def info(self):
        return {"DeviceName": "fake", "UniqueDeviceID": self.name}

    async def read(self):
        return [list(p) for p in self.state], list(self.apps)  # installed apps only

    async def write(self, state, library, pins=None):
        self.writes += 1
        listed = {x.get("displayIdentifier") for x in library}
        state = [list(p) for p in state]
        for w in [w for w in self.hidden if w["displayIdentifier"] not in listed]:
            self.hidden.remove(w)
            state[-1].append(w)  # first free cell
        for x in library:
            if x.get("webClipURL") and x not in self.hidden:
                self.hidden.append({k: x[k] for k in ("displayIdentifier", "displayName", "webClipURL")})
        self.apps = [x for x in library if not x.get("webClipURL")]
        self.state = [[x for x in p if x.get("displayIdentifier") not in listed] for p in state]


def test_hidden_webclips_are_learned_and_kept_in_app_library(tmp_path):
    a = lambda i: {"bundleIdentifier": f"com.w.a{i}", "displayIdentifier": f"com.w.a{i}", "displayName": f"A{i}"}
    clip = {"displayIdentifier": "C5066B8C", "displayName": "Odds", "webClipURL": "/"}
    phone = HiddenWebClipPhone([[a(0)], [a(i) for i in range(1, 6)]], [dict(clip)])
    s = Session(phone, tmp_path / "data")
    asyncio.run(s.read())
    s.edit(lambda lay: lay.move("com.w.a5", "library"))
    res = asyncio.run(s.apply(s.require().token()))
    assert not res["ok"] and res["hidden_webclips"] == ["Odds"]  # iOS surfaced it; reported, not retried
    assert phone.writes == 1
    # it's remembered: send it to the App Library, and later writes keep it there
    s.edit(lambda lay: lay.move("C5066B8C", "library"))
    res = asyncio.run(s.apply(s.require().token()))
    assert res["ok"], res
    asyncio.run(s.read())
    assert "C5066B8C" in [n.id for n in s.require().library]
    s.edit(lambda lay: lay.move("com.w.a4", "library"))  # frees another cell
    assert asyncio.run(s.apply(s.require().token()))["ok"]
    assert all(x["displayIdentifier"] != "C5066B8C" for p in phone.state for x in p)


def test_ipad_grid_from_icon_metrics():
    from homescreen.model import Grid
    g = Grid.from_metrics({"homeScreenIconColumns": 5, "homeScreenIconRows": 6, "homeScreenIconDockMaxCount": 26,
                           "homeScreenIconFolderColumns": 4, "homeScreenIconFolderRows": 4})
    assert (g.cols, g.rows, g.slots, g.dock, g.folder) == (5, 6, 30, 26, 16)
    assert Grid.from_metrics(None) == Grid()  # no metrics: iPhone
    a = lambda i: {"bundleIdentifier": f"com.p.a{i}", "displayIdentifier": f"com.p.a{i}", "displayName": f"A{i}"}
    big = {"iconType": "custom", "gridSize": "large", "displayName": "Big", "uniqueIdentifier": "W1"}
    state = [[a(i) for i in range(7)], [big] + [a(i) for i in range(7, 21)]]  # 16 + 14 = 30 slots
    assert Layout(state).validate()  # too full for an iPhone page
    lay = Layout(state, grid=g)
    assert lay.validate() == [] and lay.page_slots == 30
    pos, problems = lay.place(lay.pages[0])
    assert not problems and pos["widget:W1"] == (0, 0, 4, 4) and pos["com.p.a7"] == (0, 4, 1, 1)  # 5th column
    lay.create_folder("F", [f"com.p.a{i}" for i in range(7, 21)], "page:1")
    lay.refold(lay.pages[0][-1])
    assert [len(p) for p in lay.pages[0][-1].children] == [14]  # 16 per folder page


def test_usage_from_memory_reports(tmp_path):
    """Days in memory rank apps; apps iOS runs in the background, or keeps resident, count less."""
    import json
    from homescreen.usage import from_memory_reports
    apps = {"com.g.game": {"CFBundleExecutable": "Game"},
            "com.g.chat": {"CFBundleExecutable": "Chat", "UIBackgroundModes": ["voip"]},
            "com.g.resident": {"CFBundleExecutable": "Resident"},
            "com.g.rare": {"CFBundleExecutable": "Rare"}}
    for day in range(1, 8):
        procs = [{"name": "Game", "states": ["suspended"]}, {"name": "Chat", "states": ["suspended"]},
                 {"name": "Resident", "states": ["suspended"]}, {"name": "launchd", "states": ["daemon"]}]
        if day == 1:
            procs.append({"name": "Rare", "states": ["frontmost"]})
        if day in (5, 6, 7):
            procs = procs[1:]  # the game wasn't open those days
        if day in (3, 4, 5):
            procs = [x for x in procs if x["name"] != "Chat"]
        (tmp_path / f"JetsamEvent-{day}.ips").write_text(
            '{"bug_type":"298"}\n' + json.dumps({"date": f"2026-10-0{day} 10:00:00", "processes": procs}))
    r = from_memory_reports(sorted(tmp_path.glob("*.ips")), apps, set(apps))
    o = r["opens"]
    assert r["ok"] and r["days"] == 7
    assert o["com.g.game"] > o["com.g.chat"] > o["com.g.rare"]   # 4 days > 4 days halved > 1 day
    assert o["com.g.resident"] < o["com.g.game"]                  # in memory every day: discounted
    assert set(r["background"]) == {"com.g.chat", "com.g.resident"}
    assert not from_memory_reports([], apps, set(apps))["ok"]


# ---- 1.2: Total Efficiency, folders by type, folder deletion, device grid, iOS versions ----

run = asyncio.run


def _apps(prefix, n):
    from fake_phone import app as mkapp
    return [mkapp(f"com.t.{prefix}{i}", f"{prefix}{i}") for i in range(n)]


def test_optimize_keeps_page_shape_and_widgets():
    from homescreen import usage
    from fake_phone import widget
    a, b, c = _apps("a", 5), _apps("b", 3), _apps("c", 7)
    lay = Layout([[], [widget("Weather", "medium"), *a], b, c], library=[])
    opens = {f"com.t.c{i}": 100 - i for i in range(7)} | {"com.t.b0": 5}
    before = [len(p) for p in lay.pages]
    res = usage.optimize(lay, opens)
    assert [len(p) for p in lay.pages] == before and res["pages"] == 3
    assert lay.pages[0][0].kind == "widget"                       # the widget didn't move
    assert [n.id for n in lay.pages[0][1:]] == [f"com.t.c{i}" for i in range(5)]
    assert res["swipes_after"] < res["swipes_before"] and lay.validate() == []


def test_total_efficiency_merges_removes_and_adds_pages():
    from homescreen import usage
    from fake_phone import widget
    pages = [[widget("Weather", "large"), *_apps("a", 4)], _apps("b", 6), _apps("c", 5), _apps("d", 3), _apps("e", 2)]
    lib = _apps("lib", 2)
    opens = {f"com.t.{p}{i}": 50 - i for p in "bc" for i in range(4)}   # 8 apps used, 12 never
    lay = Layout([_apps("dock", 2), *pages], library=lib)
    res = usage.total_efficiency(lay, opens)
    # merge: 20 apps on 5 half-empty pages become 8 + 12 on two (page 1 keeps its large widget)
    assert (res["pages_before"], res["pages_after"]) == (5, 2) and lay.validate() == []
    assert lay.pages[0][0].kind == "widget" and len(lay.pages[0]) == 9
    assert {n.id for n in lay.pages[0][1:]} == set(opens)
    assert res["swipes_after"] == 0 and res["to_app_library"] == []

    # remove: unused apps go to the App Library, which takes a whole page with them
    lay = Layout([_apps("dock", 2), *pages], library=lib)
    with pytest.raises(LayoutError, match="not enough usage"):
        usage.total_efficiency(lay, {"com.t.b0": 3}, unused="library")
    res = usage.total_efficiency(lay, opens, unused="library", fill_dock=True)
    assert res["pages_after"] == 1 and len(res["to_app_library"]) == 12 and len(lay.library) == 14
    assert res["added_to_dock"] == 2 and len(lay.dock) == 4 and lay.validate() == []
    assert [n.id for n in lay.dock[2:]] == ["com.t.b0", "com.t.c0"]

    # add: a page that was over-full gets the extra page it needs
    lay = Layout([[], _apps("x", 30)], library=[])
    res = usage.total_efficiency(lay, {"com.t.x29": 9})
    assert res["pages_after"] == 2 and lay.pages[0][0].id == "com.t.x29" and lay.validate() == []


def test_total_efficiency_keeps_ipad_widget_pages_in_shape():
    """An iPad widget page can hold more than the grid math says. It keeps its widgets in place
    and its number of icons, even when unused apps are sent to the App Library."""
    from homescreen import usage
    from homescreen.model import Grid
    from fake_phone import widget
    grid = Grid(5, 6, 26, 16)
    full = [widget("A", "large"), widget("B", "large"), *_apps("p", 6)]   # 16 + 16 + 6 > 30
    state = [[], full, _apps("q", 10)]
    opens = {f"com.t.q{i}": 20 - i for i in range(5)}
    lay = Layout(state, library=[], grid=grid)
    assert lay.validate() == []
    usage.total_efficiency(lay, opens, unused="library")
    assert [n.kind for n in lay.pages[0]] == ["widget", "widget"] + ["app"] * 6
    assert [n.id for n in lay.pages[0][2:7]] == [f"com.t.q{i}" for i in range(5)]
    assert lay.validate() == []


def test_app_types_and_group_by_type(tmp_path):
    from fake_phone import app as mkapp
    from homescreen import apptypes, organize
    c = apptypes.classify
    assert c("com.x.y", "Whatever", "public.app-category.social-networking") == "Social"
    assert c("com.x.y", "Whatever", "public.app-category.puzzle-games") == "Games"
    assert c("com.apple.mobilesafari", "Safari") == "Utilities"            # well-known app
    assert c("com.x.y", "Whatever", None, "Finance") == "Finance"          # cached App Store genre
    assert c("com.acme.citybank", "CityBank") == "Finance"                 # words in the name
    assert c("com.acme.zzz", "Paystub") is None and c("io.q.w", "Qwfp") is None

    named = [("com.burbn.instagram", "Instagram"), ("com.reddit.Reddit", "Reddit"), ("com.acme.bank", "My Bank"),
             ("com.acme.wallet", "Wallet Pro"), ("io.q.w", "Qwfp"), ("com.acme.chess", "Chess Club")]
    many = [(f"com.g.game{i}", f"Game {i}") for i in range(11)]
    state = [[], [mkapp("com.x.first", "Budget Bank")], [mkapp(b, n) for b, n in named], [mkapp(b, n) for b, n in many]]
    path = tmp_path / "p.plist"
    path.write_bytes(plistlib.dumps({"buttonBar": [], "iconLists": [[x["bundleIdentifier"] for x in p] for p in state[1:]],
                                     "ignored": []}))
    s = Session(FileSource(path), tmp_path / "data")
    run(s.read())
    for n in s.require().nodes.values():   # the dict format carries no names; give the fixture some
        n.name = dict(named + many + [("com.x.first", "Budget Bank")])[n.id]
    types = run(s.app_types())
    assert types["com.burbn.instagram"] == "Social" and "io.q.w" not in types
    res = s.edit(lambda lay: organize.into_folders(lay, organize.type_groups(lay, types), compact=True))
    lay = s.require()
    assert res["new_folders"] == ["Finance", "Games", "Social"]
    folders = {n.name: n for p in lay.pages for n in p if n.kind == "folder"}
    assert [len(p) for p in folders["Games"].children] == [9, 3]           # split over folder pages
    assert [n.id for n in lay.pages[0]] == ["com.x.first"]                 # page 1 left alone
    assert len(lay.pages) == 2 and lay.validate() == []                    # holes closed


def test_delete_folder(dict_phone, tmp_path):
    s = Session(FileSource(dict_phone[0]), tmp_path / "data")
    run(s.read())
    lay = s.require()
    f = next(n for p in lay.pages for n in p if n.kind == "folder")
    kids = [c.id for p in f.children for c in p]
    lib = len(lay.library)
    s.edit(lambda l: l.delete_folder(f.id, "library"))
    lay = s.require()
    assert f.id not in lay.nodes and len(lay.library) == lib + len(kids)
    assert all(lay.positions()[k] == "App Library" for k in kids) and lay.validate() == []
    s.undo()
    f2 = next(n for p in s.require().pages for n in p if n.kind == "folder")
    s.edit(lambda l: l.delete_folder(f2.id))                               # apps stay on the page
    assert all(s.require().positions()[k].startswith("page") for k in kids)
    with pytest.raises(LayoutError):
        s.edit(lambda l: l.delete_folder(kids[0]))


def test_gaps_are_written_on_the_device_grid():
    from homescreen.device import to_root_archive
    from homescreen.model import Grid
    from fake_phone import app as mkapp
    state = [[], [mkapp("com.a.one", "One")]]
    meta = lambda grid: next(iter(to_root_archive(state, [], [{"com.a.one": 7}], grid)["listMetadata"].values()))
    assert (meta(None)["fixedLocationsGridColumns"], meta(None)["fixedLocationsGridRows"]) == (4, 6)
    ipad = meta(Grid(5, 6, 26, 16))
    assert (ipad["fixedLocationsGridColumns"], ipad["fixedLocationsGridRows"]) == (5, 6)


def test_ios_version_support(tmp_path):
    from homescreen import compat
    assert compat.support("27.0.1", "iPhone18,2")["level"] == "tested"
    assert compat.support("18.5", "iPhone15,2")["level"] == "expected"
    assert compat.support("26.6.2", "iPad14,8")["level"] == "tested"
    assert compat.support("18.1", "iPad14,8")["note"].startswith("Homescreen is written for iPadOS 18")
    assert compat.support("17.6", "iPhone14,2")["level"] == "unsupported"
    assert compat.support(None)["level"] == "unknown"
    assert compat.supports_gaps("18.0") and compat.supports_gaps(None) and not compat.supports_gaps("17.7")

    # a device older than iOS 18 never gets gap data
    class Old(FileSource):
        async def info(self):
            return {**await super().info(), "ProductVersion": "17.6", "ProductType": "iPhone14,2"}
    path = tmp_path / "p.plist"
    path.write_bytes(plistlib.dumps({"buttonBar": [], "iconLists": [["com.a.one", "com.a.two"]], "ignored": []}))
    s = Session(Old(path), tmp_path / "data")
    assert run(s.read())["support"]["level"] == "unsupported"
    s.edit(lambda l: l.pin("com.a.one", 1, 9))
    assert s._pins_to_write(s.require()) is None
    s.info["ProductVersion"] = "18.2"
    assert s._pins_to_write(s.require()) == [{"com.a.one": 9}]


def test_side_by_side_preview(dict_phone, tmp_path, monkeypatch):
    from homescreen import preview
    s = Session(FileSource(dict_phone[0]), tmp_path / "data")
    run(s.read())
    pages = len(s.require().pages)
    s.edit(lambda l: l.delete_page(pages))
    html = run(preview.render(s, tmp_path / "p.html")).read_text()
    assert "On your iPhone now" in html and "After you apply" in html
    assert html.count('<td class="label">') == pages + 1 and "removed" in html   # dock + every page


def test_unused_list_and_keep():
    from homescreen import usage
    pages = [_apps("b", 6), _apps("c", 6)]
    opens = {f"com.t.b{i}": 9 - i for i in range(5)}
    lay = Layout([[], *pages], library=[])
    idle = [n.id for n in usage.unused_items(lay, opens)]
    assert sorted(idle) == ["com.t.b5"] + [f"com.t.c{i}" for i in range(6)]
    res = usage.total_efficiency(lay, opens, unused="library", keep=["com.t.c0", "com.t.c3"])
    assert len(res["to_app_library"]) == 5 and lay.validate() == []
    assert {"com.t.c0", "com.t.c3"} <= {n.id for n in lay.pages[0]}


def test_plan_endpoints_change_nothing(dict_phone, tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(dict_phone[0]))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    import homescreen.config as config
    import homescreen.ui as ui
    importlib.reload(config)
    importlib.reload(ui)
    c = TestClient(ui.app, base_url="http://127.0.0.1")
    h = {"X-Token": ui.TOKEN}
    assert c.post("/api/read", json={}, headers=h).status_code == 200
    r = c.post("/api/plan", json={"kind": "types"}, headers=h)
    assert r.status_code == 200 and {"groups", "loose", "existing", "types"} <= set(r.json())
    assert c.post("/api/plan", json={"kind": "nope"}, headers=h).status_code == 400
    assert c.post("/api/plan", json={"kind": "types"}).status_code == 403          # needs the token
    assert c.get("/api/state").json()["diff"]["items_moved"] == 0                    # nothing changed
    assert c.get("/api/before").json()["pages"]


# ---- 1.3: type memory, saved layouts, thresholds and protected apps, folder taps, updates ----

def test_version_matches_pyproject():
    import tomllib
    from pathlib import Path
    import homescreen
    meta = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())
    assert homescreen.__version__ == meta["project"]["version"]


def test_type_corrections_are_remembered(tmp_path):
    path = tmp_path / "p.plist"
    ids = ["com.burbn.instagram", "com.reddit.Reddit", "io.q.w", "com.spotify.client"]
    path.write_bytes(plistlib.dumps({"buttonBar": [], "iconLists": [ids], "ignored": []}))
    s = Session(FileSource(path), tmp_path / "data")
    run(s.read())
    assert run(s.app_types()) == {"com.burbn.instagram": "Social", "com.reddit.Reddit": "Social",
                                  "com.spotify.client": "Music"}
    s.remember_types(apps={"io.q.w": "Games", "com.spotify.client": ""}, names={"Social": "Friends"})
    # a second session on the same data folder sees them: they survive a restart
    s2 = Session(FileSource(path), tmp_path / "data")
    assert run(s2.app_types()) == {"com.burbn.instagram": "Friends", "com.reddit.Reddit": "Friends", "io.q.w": "Games"}
    s2.remember_types(forget=True)
    assert "io.q.w" not in run(s2.app_types())


def test_saved_layouts_round_trip_and_reconcile(tmp_path):
    path = tmp_path / "p.plist"
    apps = [f"com.s.a{i}" for i in range(8)]
    raw = {"buttonBar": [apps[0]], "iconLists": [apps[1:5], apps[5:]], "ignored": []}
    path.write_bytes(plistlib.dumps(raw))
    s = Session(FileSource(path), tmp_path / "data")
    run(s.read())
    s.edit(lambda l: l.create_folder("Box", [apps[1], apps[2]], "page:1", 0))
    s.edit(lambda l: l.move(apps[7], "library"))
    s.edit(lambda l: l.pin(apps[3], 1, 10))
    want = (s.require().to_state(), s.require().to_library(), dict(s.require().pins))
    assert s.save_layout("Work")["pages"] == 2
    assert [(x["name"], x["pages"]) for x in s.saved_layouts()] == [("Work", 2)]
    s.reset()
    assert s.require().diff()["items_moved"] == 0
    rep = s.load_layout("Work")
    lay = s.require()
    assert rep["problems"] == [] and rep["no_longer_installed"] == [] and rep["new_since_saved"] == []
    names = lambda st: [[x.get("displayName") if "iconLists" in x else x["bundleIdentifier"] for x in p] for p in st]
    assert names(lay.to_state()) == names(want[0]) and lay.pins == {apps[3]: 10}
    assert [x["bundleIdentifier"] for x in lay.to_library()] == [apps[7]]
    assert s.undo() and s.require().diff()["items_moved"] == 0          # one undo step

    # the device changed since: one app removed, one installed
    raw["iconLists"] = [apps[2:5], apps[5:] + ["com.s.new"]]
    path.write_bytes(plistlib.dumps(raw))
    run(s.read())
    rep = s.load_layout("Work")
    lay = s.require()
    assert rep["no_longer_installed"] == [apps[1]] and rep["new_since_saved"] == ["com.s.new"]
    assert lay.positions()["com.s.new"] == "App Library" and lay.validate() == []
    s.delete_layout("Work")
    assert s.saved_layouts() == []
    with pytest.raises(LayoutError):
        s.load_layout("Work")


def test_unused_threshold_protected_and_units():
    from homescreen import usage
    lay = Layout([[], _apps("b", 6), _apps("c", 6)], library=[])
    opens = {f"com.t.b{i}": 40 - i for i in range(6)} | {"com.t.c0": 3, "com.t.c1": 1}
    ids = lambda items: sorted(n.id for n in items)
    assert ids(usage.unused_items(lay, opens)) == [f"com.t.c{i}" for i in range(2, 6)]
    assert ids(usage.unused_items(lay, opens, threshold=1)) == [f"com.t.c{i}" for i in range(1, 6)]
    assert ids(usage.unused_items(lay, opens, threshold=3, keep=["com.t.c4"])) == \
        ["com.t.c0", "com.t.c1", "com.t.c2", "com.t.c3", "com.t.c5"]
    # device reports rank by score, but "unused" is judged in days seen
    u = {"source": "device", "opens": {"com.t.c0": 11}, "days_seen": {"com.t.c0": 1}}
    assert usage.measure(u) == ({"com.t.c0": 1}, "days") and usage.measure({"opens": {"a": 2}}) == ({"a": 2}, "opens")
    res = usage.total_efficiency(lay, opens, unused="library", threshold=3, keep=["com.t.c0"])
    assert len(res["to_app_library"]) == 5 and "com.t.c0" in {n.id for n in lay.pages[0]}


def test_folder_taps_and_taking_top_apps_out_of_folders():
    from homescreen import usage
    from fake_phone import folder
    hot, cold = _apps("hot", 2), _apps("cold", 4)
    state = [[], [folder("Stuff", hot + cold[:2]), *_apps("x", 3)], [folder("Pair", cold[2:] )]]
    opens = {"com.t.hot0": 100, "com.t.hot1": 60, "com.t.x0": 5}
    lay = Layout(state, library=[])
    assert usage.folder_taps(lay, opens) == 160
    res = usage.total_efficiency(lay, opens)                            # folders left alone
    assert res["folder_taps_after"] == 160 and res["taken_out_of_folders"] == []
    lay = Layout(state, library=[])
    res = usage.total_efficiency(lay, opens, free_folders=True)
    assert sorted(res["taken_out_of_folders"]) == ["hot0", "hot1"]
    assert (res["folder_taps_before"], res["folder_taps_after"]) == (160, 0)
    assert [n.id for n in lay.pages[0]][:2] == ["com.t.hot0", "com.t.hot1"] and lay.validate() == []
    stuff = next(n for n in lay.pages[0] if n.kind == "folder" and n.name == "Stuff")
    assert [c.name for p in stuff.children for c in p] == ["cold0", "cold1"]


def test_update_check():
    from homescreen import updates, __version__
    assert updates.newer("v9.0.0") and updates.newer("V99.1") and not updates.newer("v0.9.9")
    assert not updates.newer(__version__) and not updates.newer("nonsense")
    assert updates.parse("v1.2.10") > updates.parse("v1.2.9")
    rel = {"tag_name": "v99.0.0", "html_url": "https://github.com/liamdaly122/homescreen-mcp/releases/tag/v99.0.0",
           "assets": [{"name": "Homescreen-99.0.0.dmg", "browser_download_url": "https://example.invalid/x.dmg"}]}
    u = updates.check(fetch=lambda: rel)
    assert u["newer"] and u["latest"] == "99.0.0" and u["dmg"].endswith(".dmg") and u["current"] == __version__
    def boom():
        raise OSError("offline")
    u = updates.check(fetch=boom)
    assert not u["newer"] and "offline" in u["error"]


def test_app_endpoints_for_layouts_settings_and_protection(dict_phone, tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(dict_phone[0]))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    import homescreen.config as config
    import homescreen.ui as ui
    importlib.reload(config)
    importlib.reload(ui)
    c = TestClient(ui.app, base_url="http://127.0.0.1")
    h = {"X-Token": ui.TOKEN}
    op = lambda op_, **args: c.post("/api/op", json={"op": op_, "args": args}, headers=h)
    v = c.post("/api/read", json={}, headers=h).json()
    assert v["settings"] == {"auto_update_check": False, "auto_update": False, "tour_done": False, "nudge": True, "reach": "off", "when": "all",
                             "top_free": False, "tools_first": False, "verb_folders": False} and v["version"]   # update checks are off by default
    assert op("set_setting", key="tour_goals", value=["tidy", "nonsense", "swipes"]).json()["settings"]["tour_goals"] == ["swipes", "tidy"]
    assert op("set_setting", key="tour_done", value=1).json()["settings"]["tour_done"] is True
    assert op("save_layout", name="Mine").json()["saved_layouts"] == 1
    assert c.get("/api/layouts").json()["layouts"][0]["name"] == "Mine"
    first = v["pages"][0][-1]["id"]
    assert op("move", id=first, target="page:2").json()["diff"]["items_moved"] == 1
    r = op("load_layout", name="Mine").json()
    assert r["diff"]["items_moved"] == 0 and r["report"]["problems"] == []
    assert op("delete_layout", name="Mine").json()["saved_layouts"] == 0
    assert op("protect", ids=["com.example.app001"]).json()["protected"] == 1
    assert op("clear_protected").json()["protected"] == 0
    assert op("set_setting", key="auto_update_check", value=True).json()["settings"]["auto_update_check"] is True
    assert op("set_setting", key="evil", value=True).status_code == 400
    assert op("remember_types", apps={"com.example.app001": "Games"}).status_code == 200
    assert c.post("/api/open-release", json={}).status_code == 403


# ---- 1.4: Wi-Fi, usage history, the optimise nudge, layout files, clean-up -----------------

def _usage_session(tmp_path, opens_by_day):
    """A session on a three-page layout whose usage is set by hand, one reading per day."""
    import datetime as dt
    tmp_path.mkdir(exist_ok=True)
    path = tmp_path / "p.plist"
    ids = [f"com.t.u{i}" for i in range(12)]
    if not path.exists():
        path.write_bytes(plistlib.dumps({"buttonBar": [], "iconLists": [ids[:4], ids[4:8], ids[8:]], "ignored": []}))
    s = Session(FileSource(path), tmp_path / "data")
    run(s.read())
    for day, opens in opens_by_day:
        s._now = lambda day=day: dt.datetime.fromisoformat(day + "T09:00")
        s.usage = {"ok": True, "source": "mac", "days": 30, "opens": opens}
        s._record_usage()
    return s, ids


def test_usage_history_and_trends(tmp_path):
    a, b, c = "com.t.u0", "com.t.u9", "com.t.u10"
    s, _ = _usage_session(tmp_path, [("2026-11-01", {a: 50, b: 5})])
    t = s.trends()
    assert not t["ok"] and t["readings"] == 1 and "two different days" in t["error"]
    s, _ = _usage_session(tmp_path, [("2026-11-01", {a: 40, b: 5}),            # same day: replaces
                                     ("2026-11-05", {a: 30, b: 20}),
                                     ("2026-11-20", {a: 10, b: 60, c: 8})])
    t = s.trends()
    assert t["ok"] and t["readings"] == 3 and t["since"] == "2026-11-05" and t["unit"] == "opens"
    assert [(m["name"], m["change"]) for m in t["rising"]] == [("com.t.u9", 40), ("com.t.u10", 8)]
    assert [(m["name"], m["change"]) for m in t["falling"]] == [("com.t.u0", -20)] and t["new"] == ["com.t.u10"]
    # b and c sit on page 3 (2 swipes each): 30*0 + 20*2 = 40, then 60*2 + 8*2 = 136
    assert [x["swipes"] for x in t["series"]] == [10, 40, 136] and (t["swipes_then"], t["swipes_now"]) == (40, 136)
    assert s.usage_source() == "mac"


def test_nudge_and_apply_history(tmp_path):
    hot = {"com.t.u9": 60, "com.t.u10": 30, "com.t.u0": 1}
    s, _ = _usage_session(tmp_path, [("2026-11-20", hot)])
    p = s.potential()
    assert p["swipes"] == 180 and p["saved"] == 180 and p["pct"] == 100       # both fit on page 1
    n = s.nudge()
    assert n and n["saved"] == 180 and n["last_apply"] is None
    assert s.require().diff()["items_moved"] == 0                             # the check changed nothing
    s.snooze_nudge(7)
    assert s.nudge() is None
    import datetime as dt
    s._now = lambda: dt.datetime(2026, 12, 1)
    assert s.nudge()
    s.set_setting("nudge", False)
    assert s.nudge() is None
    s.set_setting("nudge", True)
    from homescreen import usage
    s.edit(lambda lay: usage.optimize(lay, hot))
    assert s.nudge() is None                                                   # a draft in progress: no nagging
    assert run(s.apply(s.require().token()))["ok"]
    assert s._history("applies")[-1] | {"t": 0} == {"date": "2026-12-01", "t": 0, "swipes_before": 180,
                                                    "swipes_after": 0, "pages": 3}
    assert s.nudge() is None and s.trends()["applies"]                         # nothing left to save
    # a layout that is already about as good as it gets is not worth a nudge
    s2, _ = _usage_session(tmp_path / "b", [("2026-11-20", {"com.t.u0": 90, "com.t.u9": 1})])
    assert s2.potential()["saved"] == 2 and s2.nudge() is None


def test_layout_files_export_and_import(tmp_path):
    src = tmp_path / "a.plist"
    apps = [f"com.s.a{i}" for i in range(6)]
    src.write_bytes(plistlib.dumps({"buttonBar": [apps[0]], "iconLists": [apps[1:4], apps[4:]], "ignored": []}))
    s = Session(FileSource(src), tmp_path / "mac1")
    run(s.read())
    s.edit(lambda l: l.create_folder("Box", [apps[1], apps[2]], "page:1", 0))
    s.save_layout("Work")
    out = s.export_layout("Work", tmp_path / "out")
    assert out["path"].endswith("Work.homescreenlayout")
    assert s.export_layout("Work", tmp_path / "out")["path"].endswith("Work 2.homescreenlayout")   # never overwrites
    with pytest.raises(LayoutError):
        s.export_layout("Nope")
    data = open(out["path"], "rb").read()

    other = Session(FileSource(src), tmp_path / "mac2")                        # another Mac, same apps
    run(other.read())
    got = other.import_layout(data)
    assert got["name"] == "Work" and got["pages"] == 2 and got["apps"] == 6 and not got["other_grid"]
    assert other.import_layout(data)["name"] == "Work 2"                       # a second import keeps both
    assert other.load_layout("Work")["problems"] == []
    assert [n.name for n in other.require().pages[0] if n.kind == "folder"] == ["Box"]
    for bad in (b"", b"hello", plistlib.dumps({"state": []}), plistlib.dumps({"kind": "homescreen-layout", "state": "x"}),
                plistlib.dumps({"kind": "homescreen-layout", "version": 9, "state": [[]]}), b"x" * (9 * 1024 * 1024)):
        with pytest.raises(LayoutError):
            other.import_layout(bad)
    assert len(other.saved_layouts()) == 2


def test_cleanup_lists_unused_apps_by_size_and_changes_nothing(tmp_path):
    s, ids = _usage_session(tmp_path, [("2026-11-20", {"com.t.u0": 9, "com.t.u1": 2})])
    with pytest.raises(LayoutError):
        s.usage, keep = None, s.usage
        try:
            run(s.cleanup())
        finally:
            s.usage = keep
    r = run(s.cleanup())                                                       # a file source reports no sizes
    assert not r["sizes"] and len(r["items"]) == 10 and r["total_bytes"] == 0

    async def sizes():
        return {i: {"StaticDiskUsage": 1000 * n, "DynamicDiskUsage": 500} for n, i in enumerate(ids[:6])}
    s.source.app_sizes = sizes
    s.protect(["com.t.u5"])
    token = s.require().token()
    r = run(s.cleanup())
    # u0 and u1 are used, u5 is protected, u6 and later aren't user-installed apps
    assert [(x["name"], x["bytes"]) for x in r["items"]] == [("com.t.u4", 4500), ("com.t.u3", 3500), ("com.t.u2", 2500)]
    assert r["sizes"] and r["total_bytes"] == 10500 and r["items"][0]["where"].startswith("page 2")
    assert s.require().token() == token and s.require().diff()["items_moved"] == 0


def test_wifi_switch_uses_the_wireless_lockdown_setting():
    from homescreen.device import PhoneSource

    class Lockdown:
        def __init__(self):
            self.values, self.service = {}, type("S", (), {"mux_device": type("M", (), {"connection_type": "USB"})()})()
        async def get_value(self, domain=None, key=None):
            return self.values.get((domain, key))
        async def set_value(self, value, domain=None, key=None):
            self.values[(domain, key)] = value

    src = PhoneSource("x")
    src._lockdown = ld = Lockdown()
    assert run(src.wifi()) == {"supported": True, "enabled": False, "connection": "USB"}
    assert run(src.set_wifi(True))["enabled"] is True
    assert ld.values == {("com.apple.mobile.wireless_lockdown", "EnableWifiConnections"): True}
    ld.service.mux_device.connection_type = "Network"
    assert run(src.wifi())["connection"] == "Wi-Fi"
    assert run(src.set_wifi(False))["enabled"] is False


def test_app_endpoints_for_trends_cleanup_wifi_and_layout_files(dict_phone, tmp_path, monkeypatch):
    import base64
    from starlette.testclient import TestClient
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(dict_phone[0]))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    import homescreen.config as config
    import homescreen.ui as ui
    importlib.reload(config)
    importlib.reload(ui)
    monkeypatch.setattr(ui.sys, "platform", "linux")                           # don't open Finder in tests
    c = TestClient(ui.app, base_url="http://127.0.0.1")
    h = {"X-Token": ui.TOKEN}
    op = lambda op_, **args: c.post("/api/op", json={"op": op_, "args": args}, headers=h)
    v = c.post("/api/read", json={}, headers=h).json()
    assert v["nudge"] is None and v["usage_auto"] is None
    assert c.get("/api/wifi").json() == {"supported": False}                   # a saved layout has no Wi-Fi
    assert c.get("/api/trends").json()["ok"] is False
    assert c.post("/api/cleanup", json={}).status_code == 403
    op("save_layout", name="Mine")
    path = op("export_layout", name="Mine").json()["exported"]["path"]
    assert path == str(tmp_path / "home" / "Downloads" / "Mine.homescreenlayout")
    data = base64.b64encode(open(path, "rb").read()).decode()
    r = op("import_layout", data=data).json()
    assert r["imported"]["name"] == "Mine 2" and r["saved_layouts"] == 2
    assert op("import_layout", data="!!!").status_code == 400 and op("import_layout", data="aGVsbG8=").status_code == 400
    assert op("snooze_nudge").status_code == 200
    assert op("set_setting", key="nudge", value=False).json()["settings"]["nudge"] is False


def test_mcp_tools_for_deleting_layouts_and_snoozing(dict_phone, tmp_path, monkeypatch):
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(dict_phone[0]))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    import homescreen.config as config
    import homescreen.server as server
    importlib.reload(config)
    importlib.reload(server)
    from homescreen import usage
    run(server.read_phone())
    names = {t.name for t in run(server.mcp.list_tools())}
    assert {"delete_layout", "snooze_optimize_suggestion", "save_layout", "usage_trends", "wifi_connection"} <= names
    assert server.save_layout("A")["ok"] and server.save_layout("B")["ok"]
    assert server.delete_layout("A") == {"ok": True, "deleted": "A", "remaining": ["B"]}
    assert server.delete_layout("A")["ok"] is False
    s = config.session()
    s.usage = {"ok": True, "source": "mac", "days": 30,
               "opens": {c.bundle_id: 50 for n in s.require().pages[-1] for c in usage._leaves(n) if c.bundle_id}}
    assert len(s.require().pages) > 1 and s.usage["opens"]
    assert s.nudge() is not None
    assert server.snooze_optimize_suggestion(7) == {"ok": True, "hidden_for_days": 7, "showing_now": False}
    assert server.snooze_optimize_suggestion(0)["showing_now"] is True
    assert server.snooze_optimize_suggestion(500)["ok"] is False


def test_place_many_fills_the_page_then_spills_onto_a_new_one(dict_phone, tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(dict_phone[0]))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    import homescreen.config as config
    import homescreen.ui as ui
    importlib.reload(config)
    importlib.reload(ui)
    c = TestClient(ui.app, base_url="http://127.0.0.1")
    h = {"X-Token": ui.TOKEN}
    op = lambda op_, **args: c.post("/api/op", json={"op": op_, "args": args}, headers=h)
    v = c.post("/api/read", json={}, headers=h).json()
    cap = v["slots"]["page"]
    used = lambda page: sum(it.get("slots", 1) for it in page)
    ids = lambda page: [it["id"] for it in page]
    assert len(v["pages"]) >= 2
    free = cap - used(v["pages"][0])
    movers = [it["id"] for it in v["pages"][-1] if it["kind"] == "app"]
    if len(v["pages"]) > 2:
        movers += [it["id"] for it in v["pages"][-2] if it["kind"] == "app"]
    movers = movers[:free + 3]
    assert len(movers) == free + 3, "fixture needs enough loose apps to overflow page 1"
    before = len(v["pages"])
    r = op("place_many", ids=movers, target="page:1")
    assert r.status_code == 200, r.text
    w = r.json()
    assert len(w["pages"]) == before + 1                                   # one page added, right after page 1
    assert ids(w["pages"][0])[-free:] == movers[:free] if free else True    # page 1 filled, in order
    assert ids(w["pages"][1]) == movers[free:]                              # the rest on the new page 2
    assert all(used(p) <= cap for p in w["pages"])                          # nothing overfull
    assert not [p for p in w["diff"]["problems"] if "needs" in p]
    everything = lambda view: sorted(i for p in view["pages"] for i in ids(p))
    assert everything(w) == everything(v)                                   # nothing lost or doubled
    # other targets: plain moves, and one undo step takes the whole thing back
    assert op("undo").json()["pages"] == v["pages"]
    two = movers[:2]
    assert ids(op("place_many", ids=two, target="bank").json()["bank"])[-2:] == two
    op("undo")
    n = len(v["pages"])
    x = op("place_many", ids=two, target=f"page:{n + 1}").json()            # the New page tile
    assert len(x["pages"]) == n + 1 and ids(x["pages"][-1]) == two
    assert op("place_many", ids=two, target=f"page:{n + 9}").status_code == 400
    op("undo")
    # emptying a page by moving all of it away removes that page instead of leaving it blank
    last = ids(v["pages"][-1])
    assert not any(it["kind"] == "widget" for it in v["pages"][-1])
    y = op("place_many", ids=last, target=f"page:{n + 1}").json()
    assert len(y["pages"]) == n and ids(y["pages"][-1]) == last
    assert not [p for p in y["diff"]["problems"] if "empty" in p]


def test_mcp_move_many_and_the_prompts_an_agent_is_likely_to_get(dict_phone, tmp_path, monkeypatch):
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(dict_phone[0]))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    import homescreen.config as config
    import homescreen.server as server
    importlib.reload(config)
    importlib.reload(server)
    from homescreen import usage
    run(server.read_phone())
    names = {t.name for t in run(server.mcp.list_tools())}
    # one tool for each thing the editor's feature list promises an assistant can do
    assert {"move_many", "sort_alphabetically", "group_by_type", "sort_by_color", "optimize_by_usage", "total_efficiency",
            "create_folder", "rename_folder", "delete_folder", "dissolve_folder", "list_backups", "restore",
            "undo", "redo", "render_preview", "diff"} <= names
    assert len(names) == 65
    s = config.session()
    lay = s.require()
    leaves = lambda: sorted(s.require().leaf_ids())
    start = leaves()
    loose = [n.id for p in lay.pages[1:] for n in p if n.kind != "widget"][:3]
    assert len(loose) >= 2
    before = [[n.id for n in p] for p in lay.pages]
    r = server.move_many(loose, "page:1")
    assert r.get("ok", True) is not False, r
    now = s.require()
    where = {n.id: k for k, page in enumerate(now.pages, 1) for n in page}
    assert all(where[i] in (1, 2) for i in loose)                          # on page 1, or the page added after it
    assert all(sum(n.slots for n in p) <= now.page_slots for p in now.pages) and all(now.pages)
    assert leaves() == start
    server.undo()
    assert [[n.id for n in p] for p in s.require().pages] == before                # one undo step
    # "put my apps in alphabetical order", "sort my apps into folders by type": nothing lost either way
    for call in (lambda: server.sort_alphabetically(), lambda: run(server.group_by_type())):
        call()
        assert leaves() == start and not [p for p in s.require().validate() if "item set" in p]
        server.reset_draft()
    # "daily apps on page one, the rest in folders" = optimize, then group and leave page 1 alone
    s.usage = {"ok": True, "source": "mac", "days": 30,
               "opens": {c.bundle_id: 40 for n in s.require().pages[-1] for c in usage._leaves(n) if c.bundle_id}}
    run(server.optimize_by_usage())
    page1 = [n.id for n in s.require().pages[0]]
    run(server.group_by_type(keep_first_page=True))
    assert [n.id for n in s.require().pages[0]] == page1 and leaves() == start
