"""Layout strategies: top rows empty, tools first, one page, folder page, themed rows, stability."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fake_phone import app as mkapp, folder as mkfolder, widget as mkwidget  # noqa: E402
from homescreen import apptypes, organize, strategies, usage  # noqa: E402
from homescreen.model import Layout, LayoutError  # noqa: E402
from test_pins import leaf_ids, random_layout, spots  # noqa: E402


def _apps(prefix, n):
    return [mkapp(f"com.t.{prefix}{i}", f"{prefix.upper()}{i}") for i in range(n)]


def _cells(lay, k=0):
    c = lay.place(lay.pages[k])[0]
    return {n.name: c[n.id][:2] for n in lay.pages[k]}


def test_fill_from_bottom_leaves_the_top_rows_empty():
    lay = Layout([[], _apps("a", 9), _apps("b", 24), _apps("c", 4)], library=[])
    assert strategies.fill_from_bottom(lay) == 2 and lay.validate() == []        # the full page is left alone
    c = _cells(lay, 0)
    # 9 icons on a 4x6 page: two full bottom rows, one icon above them on the left, order kept
    assert c["A0"] == (3, 0) and [c[f"A{i}"] for i in range(1, 5)] == [(4, 0), (4, 1), (4, 2), (4, 3)]
    assert [c[f"A{i}"] for i in range(5, 9)] == [(5, 0), (5, 1), (5, 2), (5, 3)]
    assert not any(n.id in lay.pins for n in lay.pages[1])
    assert _cells(lay, 2) == {f"C{i}": (5, i) for i in range(4)}
    assert strategies.fill_from_bottom(lay) == 0                                  # nothing more to do
    # the part row goes to the right for a right hand
    lay = Layout([[], _apps("a", 6)], library=[])
    strategies.fill_from_bottom(lay, hand="right")
    assert _cells(lay) == {"A0": (4, 2), "A1": (4, 3), "A2": (5, 0), "A3": (5, 1), "A4": (5, 2), "A5": (5, 3)}
    # widgets and items pinned in place keep their cells; icons take the lowest free ones
    lay = Layout([[], [mkwidget("W", "medium"), *_apps("a", 5)]], library=[])
    lay.locked = {"com.t.a0"}
    before = lay.place(lay.pages[0])[0]
    strategies.fill_from_bottom(lay)
    after = lay.place(lay.pages[0])[0]
    wid = lay.pages[0][0].id
    assert lay.validate() == [] and after[wid] == before[wid] and after["com.t.a0"] == before["com.t.a0"]
    assert sorted(after[f"com.t.a{i}"][:2] for i in range(1, 5)) == [(5, 0), (5, 1), (5, 2), (5, 3)]
    # the second page is untouched when start=1
    lay = Layout([[], _apps("a", 3), _apps("b", 3)], library=[])
    strategies.fill_from_bottom(lay, start=1)
    assert _cells(lay, 0)["A0"] == (0, 0) and _cells(lay, 1)["B0"] == (5, 0)


def test_top_free_with_thumb_reach_puts_the_most_used_in_the_bottom_corner():
    apps = _apps("a", 10)
    lay = Layout([[], apps[::-1]], library=[])
    opens = {f"com.t.a{i}": 100 - i for i in range(10)}
    usage.optimize(lay, opens, reach="right", top_free=True)
    c = _cells(lay)
    assert lay.validate() == [] and c["A0"] == (5, 3)                             # the most used, under the thumb
    assert {c["A1"], c["A2"]} == {(5, 2), (4, 3)}
    assert min(r for r, _ in c.values()) == 3                                     # rows 1-3 are empty
    assert sorted(c.values()) == [(3, 2), (3, 3)] + [(r, k) for r in (4, 5) for k in range(4)]
    # running it again changes nothing
    again = dict(lay.pins)
    usage.optimize(lay, opens, reach="right", top_free=True)
    assert lay.pins == again and _cells(lay) == c
    # and without top_free the gaps go again
    usage.optimize(lay, opens)
    assert lay.pins == {} and _cells(lay)["A0"] == (0, 0)
    # Total Efficiency takes the same options
    lay = Layout([[], apps[:5], apps[5:]], library=[])
    r = usage.total_efficiency(lay, opens, reach="left", top_free=True)
    assert lay.validate() == [] and r["pages_after"] == 1 and _cells(lay)["A0"] == (5, 0)


def test_tools_first_keeps_pull_apps_off_page_one():
    apps = _apps("a", 12)
    types = {f"com.t.a{i}": ("Social" if i in (0, 2) else "Games" if i == 5 else "Utilities") for i in range(12)}
    lay = Layout([[], apps[6:], apps[:6]], library=[])
    pull = strategies.pull_ids(lay, types)
    assert pull == {"com.t.a0", "com.t.a2", "com.t.a5"}
    assert strategies.pull_ids(lay, types, {"com.t.a0": False, "com.t.a9": True}) == {"com.t.a2", "com.t.a5", "com.t.a9"}
    opens = {f"com.t.a{i}": 100 - i for i in range(12)}
    r = usage.optimize(lay, opens, avoid=pull)
    first, second = [n.name for n in lay.pages[0]], [n.name for n in lay.pages[1]]
    assert first == ["A1", "A3", "A4", "A6", "A7", "A8"]                          # the best six that aren't pull apps
    assert second[:3] == ["A0", "A2", "A5"]                                       # the pull apps lead page 2
    assert r["swipes_after"] == usage.swipes(lay, opens) and lay.validate() == []
    # Total Efficiency: also out of the dock, and not pulled out of a folder onto page 1
    box = mkfolder("Feeds", [apps[0], apps[2]])
    lay = Layout([[apps[11]], [box, *apps[3:11]], [apps[1]]], library=[])
    r = usage.total_efficiency(lay, opens, fill_dock=True, free_folders=True, avoid=pull)
    assert "com.t.a0" not in {n.id for n in lay.dock} and r["taken_out_of_folders"] == []
    assert [n.name for n in lay.dock] == ["A11", "A1", "A3", "A4"]
    # a folder is a pull folder when most of its apps are
    assert strategies.is_pull(lay.nodes[next(i for i, n in lay.nodes.items() if n.kind == "folder")], pull)
    assert not strategies.is_pull(lay.nodes["com.t.a1"], pull) and not strategies.is_pull(lay.nodes["com.t.a0"], None)
    # the standalone action trades each one with the best app from a later page, keeping page shapes
    lay = Layout([[], [apps[0], apps[1], apps[2]], [apps[3], apps[4]], [apps[5]]], library=[])
    r = strategies.clear_first_page(lay, opens, pull)
    assert r["moved_off_page_1"] == ["A0", "A2"] and [len(p) for p in lay.pages] == [3, 2, 1]
    assert [n.name for n in lay.pages[0]] == ["A3", "A1", "A4"] and lay.validate() == []
    # nothing to trade with: they go to the front of page 2
    lay = Layout([[], [apps[0], apps[1]]], library=[])
    strategies.clear_first_page(lay, opens, pull)
    assert [[n.name for n in p] for p in lay.pages] == [["A1"], ["A0"]]
    # pinned in place stays
    lay = Layout([[], [apps[0], apps[1]], [apps[3]]], library=[])
    lay.locked = {"com.t.a0"}
    assert strategies.clear_first_page(lay, opens, pull)["moved_off_page_1"] == []


def test_one_page_keeps_what_you_use_and_sends_the_rest_to_the_app_library():
    apps = _apps("a", 40)
    opens = {f"com.t.a{i}": 100 - i for i in range(30)}
    box = mkfolder("Box", [apps[30], apps[31]])                                   # never used
    hot = mkfolder("Hot", [apps[0], apps[32]])
    lay = Layout([[apps[39]], [mkwidget("W", "small"), *apps[1:15]], [hot, box, *apps[15:30]], apps[33:39]], library=[])
    ids = leaf_ids(lay)
    r = strategies.one_page(lay, opens)
    assert lay.validate() == [] and leaf_ids(lay) == ids and len(lay.pages) == 1 and r["pages_after"] == 1
    page = lay.pages[0]
    assert page[0].kind == "widget" and sum(n.slots for n in page) == 24          # full: 20 icons and the widget
    assert [n.name for n in page[1:4]] == ["Hot", "A1", "A2"]                     # most used first; the folder counts its apps
    assert "Box" not in [n.name for n in page] and {"A30", "A31"} <= {n.name for n in lay.library}
    assert [n.id for n in lay.dock] == ["com.t.a39"] and r["swipes_after"] <= r["swipes_before"]
    assert len(r["on_page_1"]) == 20 and len(r["to_app_library"]) == len(lay.library)
    # a count, always-kept apps, pull apps and a pinned item
    lay = Layout([[], apps[:12], [mkwidget("X", "medium"), *apps[12:20]]], library=[])
    lay.locked = {"com.t.a19"}
    where = spots(lay, {"com.t.a19"})
    r = strategies.one_page(lay, opens, count=5, keep=["com.t.a11"], pull={"com.t.a0", "com.t.a1"})
    assert [n.name for n in lay.pages[0]] == ["X", "A2", "A3", "A4", "A5", "A11"] and lay.validate() == []
    assert spots(lay, {"com.t.a19"}) == where and r["widgets_on_other_pages"] == []    # the widget had room on page 1
    big = Layout([[], apps[:20], [mkwidget("Y", "large"), *apps[20:24]]], library=[])
    r2 = strategies.one_page(big, opens)
    assert r2["widgets_on_other_pages"] == ["Y"] and len(big.pages) == 2 and big.validate() == []
    assert {"A0", "A1", "A6"} <= set(r["to_app_library"])
    # little usage: the page is short, not padded with apps you never open
    lay = Layout([[], apps[:20]], library=[])
    strategies.one_page(lay, {"com.t.a3": 5, "com.t.a7": 9})
    assert [n.name for n in lay.pages[0]] == ["A7", "A3"]
    with pytest.raises(LayoutError):
        strategies.one_page(Layout([[], apps[:4]]), opens)                        # no App Library on this interface
    with pytest.raises(LayoutError):
        strategies.one_page(lay, opens, count=0)


def test_folder_page_puts_loose_apps_first_and_folders_second():
    apps = _apps("a", 40)
    opens = {f"com.t.a{i}": 100 - i for i in range(40)}
    types = {f"com.t.a{i}": ["Finance", "Travel", "Music", "News", "Reading"][i % 5] for i in range(40)}
    old = mkfolder("Travel", [apps[38], apps[39]])
    lay = Layout([[], [mkwidget("W", "small"), *apps[:10][::-1]], [old, *apps[10:38]]], library=[])
    ids = leaf_ids(lay)
    r = strategies.folder_page(lay, opens, lambda l: organize.type_groups(l, types, True))
    assert lay.validate() == [] and leaf_ids(lay) == ids
    assert lay.pages[0][0].kind == "widget" and [n.name for n in lay.pages[0][1:]] == [f"A{i}" for i in range(20)]
    assert all(n.kind == "folder" for n in lay.pages[1]) and len(lay.pages) == 2
    assert sorted(r["folders"]) == ["Finance", "Music", "News", "Reading", "Travel"] and "Travel" not in r["new_folders"]
    assert r["left_loose"] == [] and r["on_page_1"][0] == "A0"
    # verb names merge types that share a verb
    lay = Layout([[], apps[:4], apps[4:40]], library=[])
    r = strategies.folder_page(lay, opens, lambda l: apptypes.by_verb(organize.type_groups(l, types, True)))
    assert sorted(r["folders"]) == ["Listen", "Pay", "Read", "Travel"]
    assert apptypes.by_verb({"News": ["a"], "Reading": ["b"], "Mystery": ["c"]}) == {"Read": ["a", "b"], "Mystery": ["c"]}
    assert set(apptypes.VERBS) == set(apptypes.TYPES)
    # no usage: page 1's apps stay on page 1
    lay = Layout([[], apps[:6], apps[6:20]], library=[])
    strategies.folder_page(lay, {}, lambda l: organize.type_groups(l, types, True))
    assert {n.name for n in lay.pages[0]} == {f"A{i}" for i in range(6)} and lay.validate() == []


def test_themed_rows_give_each_type_its_own_rows():
    apps = _apps("a", 20)
    kinds = ["Finance"] * 5 + ["Travel"] * 3 + ["Music"] * 2 + ["News"] + ["Weather"]
    types = {f"com.t.a{i}": kinds[i] for i in range(12)}                           # a12-a19 have no type
    opens = {f"com.t.a{i}": 50 - i for i in range(20)}
    lay = Layout([[], apps[:2], apps[2:]], library=[])
    ids = leaf_ids(lay)
    r = strategies.themed_rows(lay, types, opens, keep_first_page=False)
    assert lay.validate() == [] and leaf_ids(lay) == ids
    rows = [(x["type"], x["page"], x["row"], len(x["apps"])) for x in r["rows"]]
    # a type that doesn't fit in what is left of a page starts the next page, so it stays together
    assert rows == [("Finance", 1, 1, 5), ("Travel", 1, 3, 3), ("Music", 1, 4, 2), ("Other", 2, 1, 10)]
    c = _cells(lay)
    assert [c[f"A{i}"] for i in range(5)] == [(0, 0), (0, 1), (0, 2), (0, 3), (1, 0)]     # Finance: a full row and one more
    assert c["A5"] == (2, 0) and c["A8"] == (3, 0)                                 # each type starts a new row
    # page 1 left alone, widgets and folders first, a pinned app stays
    box = mkfolder("Box", [apps[18], apps[19]])
    lay = Layout([[], apps[:4], [mkwidget("W", "medium"), box, *apps[4:18]]], library=[])
    lay.locked = {"com.t.a17"}
    where, first = spots(lay, {"com.t.a17"}), [n.id for n in lay.pages[0]]
    strategies.themed_rows(lay, types, opens)
    assert lay.validate() == [] and [n.id for n in lay.pages[0]] == first and spots(lay, {"com.t.a17"}) == where
    assert [n.kind for n in lay.pages[1][:2]] == ["widget", "folder"]


def test_stability_counts_what_moves_on_page_one_and_the_dock():
    apps = _apps("a", 12)
    lay = Layout([apps[:2], apps[2:8], apps[8:]], library=[])
    assert strategies.stability(lay) == {"page_1_icons": 6, "page_1_moved": 0, "dock_icons": 2, "dock_moved": 0}
    lay.move("com.t.a9", "page:1", 0)                                              # everything on page 1 shifts along
    assert strategies.stability(lay)["page_1_moved"] == 6
    lay = Layout([apps[:2], apps[2:8], apps[8:]], library=[])
    lay.swap("com.t.a0", "com.t.a1")
    lay.swap("com.t.a7", "com.t.a8")
    assert strategies.stability(lay) == {"page_1_icons": 6, "page_1_moved": 1, "dock_icons": 2, "dock_moved": 2}


def test_the_strategies_hold_up_on_random_layouts():
    ran = 0
    for seed in range(350):
        for name in ("top", "optimize", "efficiency", "one_page", "folders", "rows", "clear"):
            lay, opens, rnd = random_layout(seed)
            apps_ = [n for n in lay.nodes.values() if n.kind == "app"]
            types = {n.id: rnd.choice(apptypes.TYPES) for n in apps_ if rnd.random() < 0.8}
            pull = strategies.pull_ids(lay, types, {rnd.choice(apps_).id: rnd.random() < 0.5})
            top = [n for p in lay.pages for n in p if n.kind in ("app", "folder")]
            pinned = {n.id for n in rnd.sample(top, min(len(top), rnd.randint(0, 3)))}
            lay.locked = set(pinned)
            was, leaves, dock = spots(lay, pinned), leaf_ids(lay), [n.id for n in lay.dock]
            widgets = sorted(n.id for p in lay.pages for n in p if n.kind == "widget")
            keep = rnd.random() < 0.5
            first = [n.id for n in lay.pages[0]]
            hand = rnd.choice([None, "left", "right", "either"])
            where = f"seed {seed}, {name}"
            try:
                if name == "top":
                    strategies.fill_from_bottom(lay, 1 if keep else 0, hand)
                elif name == "optimize":
                    usage.optimize(lay, opens, keep, hand, avoid=pull, top_free=True)
                elif name == "efficiency":
                    usage.total_efficiency(lay, opens, "keep", rnd.random() < 0.5, keep, free_folders=rnd.random() < 0.5,
                                           reach=hand, avoid=pull, top_free=True)
                elif name == "one_page":
                    keep = False
                    strategies.one_page(lay, opens, rnd.choice([None, 6, 12]), pull=pull if rnd.random() < 0.5 else None)
                elif name == "folders":
                    keep = False
                    strategies.folder_page(lay, opens, lambda l: apptypes.by_verb(organize.type_groups(l, types, True)), pull)
                elif name == "rows":
                    strategies.themed_rows(lay, types, opens, keep)
                else:
                    keep = False
                    strategies.clear_first_page(lay, opens, pull)
            except LayoutError as e:
                assert "not enough usage" in str(e), (where, e)
                continue
            ran += 1
            assert lay.validate() == [], (where, lay.validate())
            assert leaf_ids(lay) == leaves, where                                  # nothing lost or invented
            assert spots(lay, pinned) == was, where                                # pinned items never move
            assert sorted(n.id for p in lay.pages for n in p if n.kind == "widget") == widgets, where
            assert name == "efficiency" or [n.id for n in lay.dock] == dock, where
            assert not keep or [n.id for n in lay.pages[0]] == first, where
            assert all(lay.pages) or lay.pages == [[]], where
            assert set(lay.pins) <= {n.id for p in lay.pages for n in p}, where
            if name == "one_page":
                assert all(not strategies.is_pull(n, None) for n in lay.pages[0])
            strategies.stability(lay)
    assert ran > 2000


# ---- the check-up ----------------------------------------------------------------------------

def test_the_check_up_finds_what_published_advice_would_change():
    from homescreen import advice
    named = {"com.burbn.instagram": "Instagram", "com.apple.Maps": "Maps", "com.apple.camera": "Camera"}
    apps = {b: mkapp(b, n) for b, n in named.items()}
    filler = _apps("f", 60)
    widget = {"iconType": "custom", "gridSize": "small", "displayName": "Clock", "uniqueIdentifier": "W1",
              "elements": [{"containerBundleIdentifier": "com.apple.mobiletimer"}]}
    lay = Layout([[apps["com.burbn.instagram"]], [widget, apps["com.apple.Maps"], apps["com.apple.camera"], *filler[:8]],
                  filler[8:28], filler[28:40], filler[40:50], filler[50:58]], library=[filler[58], filler[59]])
    before = lay.to_state()
    opens = {f"com.t.f{i}": 3 for i in range(8)} | {"com.t.f30": 400, "com.t.f31": 300, "com.t.f58": 500,
                                                    "com.burbn.instagram": 250, "com.apple.Maps": 90, "com.apple.camera": 80}
    use = {"ok": True, "source": "mac", "days": 30, "opens": opens}
    r = advice.review(lay, use, {"com.burbn.instagram"}, {"reach": "off"}, {"saved": 900, "pct": 60, "days": 30})
    assert lay.to_state() == before                                               # reads only
    got = {f["key"]: f for f in r["findings"]}
    assert set(got) == {"swipes", "pages", "pull", "top", "reach", "unused", "library", "widgets"}
    assert got["swipes"]["action"] == "optimize" and "900" in got["swipes"]["detail"] and got["swipes"]["basis"] == "measured"
    assert got["pages"]["title"] == "You have 5 pages" and got["pages"]["basis"] == "rule"
    assert "Instagram" in got["pull"]["detail"] and got["pull"]["action"] == "clear_first_page" and got["pull"]["basis"] == "advice"
    assert got["top"]["action"] == "fill_from_bottom" and "Hoober" in got["top"]["source"]
    assert got["reach"]["action"] == "reach" and "Maps" in got["reach"]["detail"]
    assert got["library"]["action"] == "bring_back" and "F58" in got["library"]["detail"]
    assert got["widgets"]["action"] == "widgets" and got["widgets"]["detail"].startswith("Clock repeats what the screen already shows.")
    assert all(f["title"] and f["detail"] and f["source"] and f["basis"] in ("measured", "observed", "advice", "rule") for f in r["findings"])
    assert [t["key"] for t in r["tips"]] == ["new_apps", "settle"] and r["has_usage"]
    # with the preferences already on, those points go
    r = advice.review(lay, use, set(), {"reach": "right", "top_free": True}, None, gaps_ok=True)
    assert not {"pull", "top", "reach", "swipes"} & {f["key"] for f in r["findings"]}
    # a device without gaps is never told to leave gaps
    r = advice.review(lay, use, set(), {}, None, gaps_ok=False)
    assert "top" not in {f["key"] for f in r["findings"]}
    # a tidy phone, and no usage at all
    tidy = Layout([[], _apps("a", 24)], library=[])
    r = advice.review(tidy, None)
    assert r["findings"] == [] and "Nothing stands out" in r["summary"] and not r["has_usage"]


def test_strategies_through_the_editor_the_assistant_and_the_terminal(tmp_path, monkeypatch, capsys):
    import asyncio
    import importlib
    import plistlib
    from starlette.testclient import TestClient
    run = asyncio.run
    named = {"com.burbn.instagram": "Instagram", "com.zhiliaoapp.musically": "TikTok", "com.apple.Maps": "Maps",
             "com.apple.camera": "Camera", "com.apple.mobilenotes": "Notes", "com.spotify.client": "Spotify",
             "com.apple.Music": "Music", "com.revolut.revolut": "Revolut"}
    apps = [mkapp(b, n) for b, n in named.items()] + _apps("z", 30)
    src = tmp_path / "phone.plist"
    src.write_bytes(plistlib.dumps({"buttonBar": [], "iconLists": [apps[:6], apps[6:30], apps[30:]], "ignored": []}))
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
    op = lambda op_, **args: c.post("/api/op", json={"op": op_, "args": args}, headers=h)    # noqa: E731
    names = lambda v, k=0: [it["name"] for it in v["pages"][k]]                               # noqa: E731
    v = c.post("/api/read", json={}, headers=h).json()
    assert v["settings"]["top_free"] is False and v["settings"]["tools_first"] is False and v["gaps_ok"] is True
    assert v["stability"] == {"page_1_icons": 6, "page_1_moved": 0, "dock_icons": 0, "dock_moved": 0}
    s = config.session()
    ids = list(named)
    opens = {b: 500 - 40 * i for i, b in enumerate(ids)} | {f"com.t.z{i}": 20 - i for i in range(10)}
    s.usage = {"ok": True, "source": "mac", "days": 30, "opens": opens}
    # which apps count as pull apps, and marking one
    plan = c.post("/api/plan", json={"kind": "pull"}, headers=h).json()
    pulls = {it["name"] for it in plan["items"] if it["pull"]}
    assert {"Instagram", "TikTok"} <= pulls and "Maps" not in pulls and plan["items"][0]["pull"]
    assert op("mark_pull", ids=["com.apple.Maps"], on=True).status_code == 200
    assert "com.apple.Maps" in run(s.pull())
    op("mark_pull", ids=["com.apple.Maps"], on=None)
    assert "com.apple.Maps" not in run(s.pull())
    # the check-up
    r = c.post("/api/plan", json={"kind": "advice"}, headers=h).json()
    keys = {f["key"] for f in r["findings"]}
    assert {"pull", "top"} <= keys and r["view"]["diff"]["items_moved"] == 0
    # tools first as a setting, picked up by Optimize
    assert op("set_setting", key="tools_first", value=True).json()["settings"]["tools_first"] is True
    v = op("optimize_usage").json()
    assert not {"Instagram", "TikTok"} & set(names(v)) and names(v, 1)[:2] == ["Instagram", "TikTok"]
    assert v["stability"]["page_1_moved"] >= 2 and v["diff"]["problems"] == []
    op("undo")
    v = op("optimize_usage", tools_first=False).json()
    assert names(v)[:2] == ["Instagram", "TikTok"]
    op("undo")
    op("set_setting", key="tools_first", value=False)
    # top rows empty
    op("set_setting", key="top_free", value=True)
    v = op("optimize_usage", reach="right").json()
    cells = {it["name"]: it["pos"][:2] for it in v["pages"][0]}
    assert cells["Instagram"] == [5, 3] and min(r_ for r_, _ in cells.values()) == 4 and v["gaps"]["count"] >= 6
    op("undo")
    op("set_setting", key="top_free", value=False)
    v = op("fill_from_bottom").json()
    assert v["report"]["pages_changed"] == 2 and min(it["pos"][0] for it in v["pages"][0]) == 4
    op("undo")
    # the layout styles
    v = op("clear_first_page").json()
    assert v["report"]["moved_off_page_1"] == ["Instagram", "TikTok"] and [len(p) for p in v["pages"]] == [6, 24, 8]
    op("undo")
    v = op("one_page", count=8).json()
    assert len(v["pages"]) == 1 and len(v["pages"][0]) == 8 and len(v["library"]) == 30 and v["diff"]["problems"] == []
    assert v["report"]["on_page_1"][0] == "Instagram"
    op("undo")
    few = {"com.apple.Maps": 90, "com.apple.camera": 80, "com.apple.mobilenotes": 70}
    s.usage = {"ok": True, "source": "mac", "days": 30, "opens": few}             # only three apps in daily use
    v = op("folder_page", verbs=True).json()
    assert v["diff"]["problems"] == [] and names(v) == ["Maps", "Camera", "Notes"]
    assert {"Listen", "Share"} <= set(v["report"]["folders"]) and v["pages"][1][0]["kind"] == "folder"
    op("undo")
    v = op("folder_page", verbs=False).json()
    assert {"Music", "Social"} <= set(v["report"]["folders"])
    op("undo")
    s.usage = {"ok": True, "source": "mac", "days": 30, "opens": opens}
    v = op("themed_rows", keep_first_page=False).json()
    assert v["diff"]["problems"] == [] and v["report"]["rows"][0]["row"] == 1 and v["gaps"]["count"] > 0
    op("undo")
    assert op("set_setting", key="top_free", value="yes").json()["settings"]["top_free"] is True
    op("set_setting", key="top_free", value=False)
    # the folder editor offers verb names
    plan = c.post("/api/plan", json={"kind": "types", "keep_first_page": False}, headers=h).json()
    assert plan["verbs"]["Music"] == "Listen" and plan["verbs"]["Finance"] == "Pay"
    # the assistant
    a = run(server.layout_advice())
    assert a["ok"] and "pull" in {f["key"] for f in a["findings"]}
    assert "Instagram" in {x["name"] for x in run(server.pull_apps())["pull_apps"]}
    assert "Maps" in {x["name"] for x in run(server.pull_apps(mark=["com.apple.Maps"]))["pull_apps"]}
    assert "Maps" not in {x["name"] for x in run(server.pull_apps(unmark=["com.apple.Maps"]))["pull_apps"]}
    r = run(server.tools_first())
    assert r["ok"] and r["moved_off_page_1"] == ["Instagram", "TikTok"] and r["problems"] == []
    server.undo()
    r = run(server.optimize_by_usage(thumb="left", top_free=True, tools_first=True))
    lay = s.require()
    assert r["ok"] and r["problems"] == [] and lay.pins and "com.burbn.instagram" not in {n.id for n in lay.pages[0]}
    server.undo()
    r = run(server.one_page(count=4, top_free=True, thumb="right"))
    assert r["ok"] and r["problems"] == [] and len(r["on_page_1"]) == 4 and r["pages_after"] == 1
    server.undo()
    s.usage = {"ok": True, "source": "mac", "days": 30, "opens": few}
    r = run(server.folder_page(verb_names=True))
    assert r["ok"] and r["problems"] == [] and "Listen" in r["folders"]
    server.undo()
    s.usage = {"ok": True, "source": "mac", "days": 30, "opens": opens}
    assert s.require().diff()["items_moved"] == 0                     # everything tried so far was undone
    r = run(server.themed_rows(keep_first_page=False))
    assert r["ok"] and r["problems"] == [] and r["rows"]
    server.undo()
    r = run(server.total_efficiency(top_free=True, tools_first=True))
    assert r["ok"] and r["problems"] == []
    server.undo()
    # the terminal
    from homescreen import cli
    from test_week import _cli, _ready
    monkeypatch.setattr(cli, "_usage", lambda s_, *a_, **k_: _ready(s_, opens))
    go = lambda *argv: _cli(monkeypatch, capsys, tmp_path, *argv)   # noqa: E731
    code, out = go("advice")
    assert code == 0 and "Do it with: homescreen tools" in out.out and "Draft changed" not in out.out
    code, out = go("tools", "--list")
    assert code == 0 and "Instagram" in out.out and "Draft changed" not in out.out
    code, out = go("tools")
    assert code == 0 and "moved off page 1: Instagram, TikTok" in out.out and "Draft changed" in out.out
    go("reset")
    code, out = go("optimize", "--top-free", "--tools-first", "--thumb", "right")
    assert code == 0 and "Draft changed" in out.out
    go("reset")
    code, out = go("onepage", "--count", "6")
    assert code == 0 and "on page 1: Instagram" in out.out and "to the App Library: 32 apps" in out.out
    go("reset")
    monkeypatch.setattr(cli, "_usage", lambda s_, *a_, **k_: _ready(s_, few))
    code, out = go("style", "folders", "--verbs")
    assert code == 0 and "Listen" in out.out and "on page 1: Maps, Camera, Notes" in out.out
    go("reset")
    code, out = go("style", "rows", "--all-pages")
    assert code == 0 and "page 1 row 1:" in out.out
