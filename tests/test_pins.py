"""Items pinned in place: every arranger leaves them on their page, in their cell.

Most of this file is one randomised check. It builds many different Home Screens (widgets of
every size, folders, gaps, full and half-empty pages), pins a random handful of items, runs each
arranger, and checks the promises that must hold whatever the layout looks like."""

from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fake_phone import app as mkapp, folder as mkfolder, widget as mkwidget  # noqa: E402
from homescreen import organize, usage  # noqa: E402
from homescreen.model import Grid, Layout  # noqa: E402

TYPES = ["Social", "Games", "Finance", "Travel", "Work"]


def random_layout(seed: int) -> tuple[Layout, dict[str, int], random.Random]:
    rnd = random.Random(seed)
    n = [0]

    def apps(k: int) -> list[dict]:
        out = []
        for _ in range(k):
            n[0] += 1
            out.append(mkapp(f"com.t.a{n[0]}", f"{rnd.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ')}app {n[0]}"))
        return out

    pages = []
    for p in range(rnd.randint(2, 6)):
        page: list[dict] = []
        room = 24
        if rnd.random() < 0.45:
            size = rnd.choice(["small", "small", "medium", "large"])
            page.append(mkwidget(f"W{p}", size))
            room -= {"small": 4, "medium": 8, "large": 16}[size]
        for _ in range(rnd.randint(0, 3)):
            if room > 0:
                page.append(mkfolder(f"{rnd.choice(TYPES)} {p}{len(page)}", apps(rnd.randint(2, 14))))
                room -= 1
        page += apps(rnd.randint(0, room) if rnd.random() < 0.7 else room)
        if rnd.random() < 0.5:                     # a widget is not always first in the page's order
            rnd.shuffle(page)
        pages.append(page)
    pages = [p for p in pages if p] or [apps(3)]
    lay = Layout([apps(rnd.randint(0, 4)), *pages], library=apps(rnd.randint(0, 6)))
    # shuffling can leave a widget where the flow can't seat it; such a layout isn't a fair start
    if lay.validate():
        return random_layout(seed + 100_000)
    leaves = [c for node in lay.nodes.values() if node.kind == "app" for c in [node]]
    opens = {c.id: rnd.randint(1, 400) for c in leaves if rnd.random() < 0.6}
    return lay, opens, rnd


def spots(lay: Layout, ids: set[str]) -> dict[str, tuple[int, int]]:
    """{id: (page index, cell)} for the given top-level items."""
    out = {}
    for k, page in enumerate(lay.pages):
        cells = lay.place(page)[0]
        for node in page:
            if node.id in ids:
                r, c = cells[node.id][:2]
                out[node.id] = (k, r * lay.grid.cols + c)
    return out


def leaf_ids(lay: Layout) -> list[str]:
    return sorted(lay.leaf_ids())


ARRANGERS = {
    "optimize": lambda lay, opens, rnd, keep: usage.optimize(lay, opens, keep),
    "total_efficiency": lambda lay, opens, rnd, keep: usage.total_efficiency(lay, opens, keep_first_page=keep),
    "total_efficiency_library": lambda lay, opens, rnd, keep: usage.total_efficiency(
        lay, opens, unused="library", keep_first_page=keep, threshold=rnd.choice([0, 0, 5, 50])),
    "total_efficiency_everything": lambda lay, opens, rnd, keep: usage.total_efficiency(
        lay, opens, unused="library", fill_dock=True, keep_first_page=keep, free_folders=True),
    "alphabetical": lambda lay, opens, rnd, keep: organize.alphabetical(lay, keep, rnd.random() < 0.5),
    "by_color": lambda lay, opens, rnd, keep: organize.by_color(
        lay, {i: {"family": rnd.choice(organize.COLOR_ORDER), "hue": rnd.randint(0, 360)} for i in lay.nodes}, keep),
    "group_compact": lambda lay, opens, rnd, keep: organize.into_folders(
        lay, organize.type_groups(lay, {i: rnd.choice(TYPES) for i in lay.nodes if rnd.random() < 0.8}, keep), keep, compact=True),
    "group_plain": lambda lay, opens, rnd, keep: organize.into_folders(
        lay, organize.type_groups(lay, {i: rnd.choice(TYPES) for i in lay.nodes if rnd.random() < 0.8}, keep), keep),
}


@pytest.mark.parametrize("name", sorted(ARRANGERS))
def test_pinned_items_keep_their_page_and_cell(name):
    ran = moved_something = 0
    for seed in range(400):
        lay, opens, rnd = random_layout(seed)
        keep = rnd.random() < 0.4
        top = [node for page in lay.pages for node in page if node.kind in ("app", "folder")]
        # a few gaps, so pinned items don't only ever sit in a packed page
        for node in rnd.sample(top, min(len(top), rnd.choice([0, 0, 1, 2]))):
            k = next(i for i, p in enumerate(lay.pages) if any(x is node for x in p))
            try:
                lay.pin(node.id, k + 1, rnd.randrange(24))
            except Exception:
                pass
        if lay.validate():
            continue
        pinned = {node.id for node in rnd.sample(top, min(len(top), rnd.randint(1, 6)))}
        lay.locked = set(pinned)
        start = 1 if keep and lay.pages else 0
        watched = {i for i in pinned if any(node.id == i for p in lay.pages[start:] for node in p)}
        before, leaves = spots(lay, pinned), leaf_ids(lay)
        inside = {i: sorted(c.id for p in lay.nodes[i].children for c in p) for i in pinned if lay.nodes[i].kind == "folder"}
        sizes = [sum(1 for node in p if node.kind != "widget") for p in lay.pages]
        order = [[node.id for node in p] for p in lay.pages]
        try:
            ARRANGERS[name](lay, opens, rnd, keep)
        except Exception as e:
            if "not enough usage" in str(e):
                continue
            raise AssertionError(f"seed {seed}: {name} raised {e!r}") from e
        ran += 1
        where = f"seed {seed}, {name}, keep_first_page={keep}"
        assert lay.validate() == [], where
        assert leaf_ids(lay) == leaves, where                                   # nothing lost or doubled
        after = spots(lay, pinned)
        assert set(after) == set(pinned), f"{where}: a pinned item left the pages"
        for i in pinned:
            assert after[i] == before[i], f"{where}: {i} moved from {before[i]} to {after[i]}"
        for i, kids in inside.items():
            got = sorted(c.id for p in lay.nodes[i].children for c in p)
            if name.startswith("group"):
                assert set(kids) <= set(got), f"{where}: pinned folder {i} lost apps"   # others may join it
            else:
                assert got == kids, f"{where}: pinned folder {i} changed its apps"
        if name == "optimize":                                                  # the shape promise still holds
            assert [sum(1 for node in p if node.kind != "widget") for p in lay.pages] == sizes, where
        if keep:
            assert [node.id for node in lay.pages[0]] == order[0], f"{where}: page 1 was touched"
        moved_something += [[node.id for node in p] for p in lay.pages] != order
        assert watched <= set(after)
    assert ran > 250 and moved_something > 100        # the check really ran, on layouts that really changed


def test_without_pins_the_arrangers_behave_as_before():
    """lay.locked empty: hold, release, anchors and settle must be no-ops."""
    for seed in range(120):
        for name, fn in ARRANGERS.items():
            a, opens, rnd_a = random_layout(seed)
            b, _, rnd_b = random_layout(seed)
            assert a.hold(0)["items"] == [] and a.anchors(0)["items"] == []
            a.release(a.hold(0))
            assert [[n.id for n in p] for p in a.pages] == [[n.id for n in p] for p in b.pages]
            try:
                fn(a, opens, rnd_a, False)
            except Exception as e:
                assert "not enough usage" in str(e)
                continue
            assert a.validate() == [], (seed, name)


def test_optimize_moves_everything_but_the_pinned_app():
    hot = {f"com.t.c{i}": 100 - i for i in range(4)}
    lay = Layout([[], _apps("a", 4), _apps("b", 4), _apps("c", 4)], library=[])
    lay.locked = {"com.t.a1"}
    usage.optimize(lay, hot)
    assert [n.id for n in lay.pages[0]] == ["com.t.c0", "com.t.a1", "com.t.c1", "com.t.c2"]   # a1 kept its spot
    assert lay.validate() == [] and lay.pins == {}                              # and needed no fixed spot to do it


def test_total_efficiency_keeps_a_pinned_app_on_its_page_and_never_sends_it_away():
    pages = [_apps("a", 6), _apps("b", 6), _apps("c", 6)]
    opens = {f"com.t.a{i}": 50 for i in range(6)}                               # everything else is unused
    lay = Layout([[], *pages], library=[])
    lay.locked = {"com.t.c5"}
    res = usage.total_efficiency(lay, opens, unused="library")
    assert "com.t.c5" not in [n.id for n in lay.library] and "C5" not in res["to_app_library"]
    assert spots(lay, {"com.t.c5"})["com.t.c5"] == (2, 5)                       # page 3, sixth spot, as before
    assert all(lay.pages) and lay.validate() == []
    # without the pin, the same run empties the Home Screen down to one page
    free = Layout([[], *pages], library=[])
    assert usage.total_efficiency(free, opens, unused="library")["pages_after"] == 1


def test_a_pinned_folder_is_not_emptied_and_a_pinned_app_is_not_filed():
    from fake_phone import folder
    kids = _apps("k", 4)
    lay = Layout([[], _apps("a", 20), [folder("Games", kids), *_apps("b", 6)]], library=[])
    games = next(n.id for n in lay.pages[1] if n.kind == "folder")
    lay.locked = {games, "com.t.b0"}
    opens = {"com.t.k0": 900, "com.t.k1": 800, **{f"com.t.a{i}": 5 for i in range(6)}}
    res = usage.total_efficiency(lay, opens, free_folders=True)
    assert res["taken_out_of_folders"] == [] and len(usage._leaves(lay.nodes[games])) == 4
    organize.into_folders(lay, {"Stuff": ["com.t.b0", "com.t.b1", "com.t.b2"]}, keep_first_page=False)
    stuff = next(n for p in lay.pages for n in p if n.kind == "folder" and n.name == "Stuff")
    assert [c.id for c in usage._leaves(stuff)] == ["com.t.b1", "com.t.b2"]      # b0 stayed out
    assert any(n.id == "com.t.b0" for p in lay.pages for n in p) and lay.validate() == []


def test_dragging_a_pinned_item_still_works():
    lay = Layout([[], _apps("a", 4), _apps("b", 4)], library=[])
    lay.locked = {"com.t.a0"}
    lay.move("com.t.a0", "page:2")
    assert [n.id for n in lay.pages[1]][-1] == "com.t.a0"


def test_ipad_widget_page_with_a_pin_keeps_its_shape():
    grid = Grid(5, 6, 26, 16)
    from fake_phone import widget
    full = [widget("A", "large"), widget("B", "large"), *_apps("p", 6)]         # more than the grid math allows
    opens = {f"com.t.q{i}": 20 - i for i in range(8)}
    for fn in (lambda lay: usage.optimize(lay, opens), lambda lay: usage.total_efficiency(lay, opens),
               lambda lay: usage.total_efficiency(lay, opens, unused="library"), lambda lay: organize.alphabetical(lay, False)):
        lay = Layout([[], full, _apps("q", 10)], library=[], grid=grid)
        lay.locked = {"com.t.p2", "com.t.q9"}
        was = spots(lay, lay.locked)
        fn(lay)
        assert lay.validate() == [] and spots(lay, lay.locked) == was


def _apps(prefix: str, k: int) -> list[dict]:
    return [mkapp(f"com.t.{prefix}{i}", f"{prefix.upper()}{i}") for i in range(k)]


# ---- through the editor's server, the assistant tools and what is remembered ---------------

import asyncio      # noqa: E402
import importlib    # noqa: E402

from fake_phone import build  # noqa: E402


@pytest.fixture
def phone(tmp_path, monkeypatch):
    path = tmp_path / "phone.plist"
    build(path, n_apps=120, as_dict=True)
    monkeypatch.setenv("HOMESCREEN_FIXTURE", str(path))
    monkeypatch.setenv("HOMESCREEN_DATA", str(tmp_path / "data"))
    import homescreen.config as config
    importlib.reload(config)
    return config


def test_pinning_through_the_editor(phone):
    from starlette.testclient import TestClient
    import homescreen.ui as ui
    importlib.reload(ui)
    c = TestClient(ui.app, base_url="http://127.0.0.1")
    h = {"X-Token": ui.TOKEN}
    op = lambda op_, **args: c.post("/api/op", json={"op": op_, "args": args}, headers=h)
    v = c.post("/api/read", json={}, headers=h).json()
    assert v["locked"] == 0 and not any(it.get("locked") for p in v["pages"] for it in p)
    last = len(v["pages"]) - 1
    app_ = next(it for it in v["pages"][last] if it["kind"] == "app")
    fold = next(it for p in v["pages"][1:] for it in p if it["kind"] == "folder")
    widget_ = next(it for p in v["pages"] for it in p if it["kind"] == "widget")
    inside = fold["pages"][0][0]["id"]
    v = op("lock", ids=[app_["id"], fold["id"]]).json()
    assert v["locked"] == 2
    marked = {it["id"] for p in v["pages"] for it in p if it.get("locked")}
    assert marked == {app_["id"], fold["id"]}
    assert v["history"]["undo"] == 0 and v["diff"]["items_moved"] == 0          # a pin is not a change to the layout
    for bad in (widget_["id"], inside, v["dock"][0]["id"], "com.nope"):         # only apps and folders on a page
        r = op("lock", ids=[bad])
        assert r.status_code == 400, bad
    where = lambda view, i: next((k, it["pos"]) for k, p in enumerate(view["pages"]) for it in p if it["id"] == i)
    spot_a, spot_f = where(v, app_["id"]), where(v, fold["id"])
    for name, args in (("sort_alpha", {"keep_first_page": False}), ("sort_color", {"keep_first_page": False}),
                       ("file_into_folders", {"groups": {"Stuff": [app_["id"], *[it["id"] for it in v["pages"][last] if it["kind"] == "app"][1:4]]},
                                              "keep_first_page": False, "compact": True})):
        r = op(name, **args)
        assert r.status_code == 200, (name, r.text)
        w = r.json()
        assert where(w, app_["id"]) == spot_a and where(w, fold["id"]) == spot_f, name
        assert w["diff"]["problems"] == [] and w["diff"]["items_moved"] > 0, name
        assert op("undo").json()["locked"] == 2                                 # undo takes the sort back, not the pin
    # the grouping preview doesn't offer to file a pinned app
    plan = c.post("/api/plan", json={"kind": "types", "keep_first_page": False}, headers=h).json()
    offered = {it["id"] for g in plan["groups"] for it in g["items"]} | {it["id"] for it in plan["loose"]}
    assert app_["id"] not in offered
    # unpin one, then all
    assert op("lock", ids=[app_["id"]], on=False).json()["locked"] == 1
    assert op("unlock_all").json()["locked"] == 0


def test_pins_are_remembered_and_follow_a_renamed_folder(phone):
    s = phone.session()
    asyncio.run(s.read())
    lay = s.require()
    a, b = [n.id for n in lay.pages[-1] if n.kind == "app"][:2]
    made = s.edit(lambda l: l.create_folder("Trips", [a, b], f"page:{len(l.pages)}"))
    assert made.startswith("folder:")
    other = next(n.id for n in s.require().pages[-1] if n.kind == "app")
    assert [p["name"] for p in s.lock([made, other])] and len(s.pinned()) == 2
    s.edit(lambda l: l.rename_folder(made, "Holidays"))
    assert {p["name"] for p in s.pinned()} >= {"Holidays"} and len(s.pinned()) == 2
    s.undo()
    assert len(s.pinned()) == 2                                                 # back to "Trips", still pinned
    # a new session for the same device still knows
    importlib.reload(phone)
    s2 = phone.session()
    assert {p["id"] for p in s2.pinned()} == {p["id"] for p in s.pinned()}
    assert s2.require().locked == {p["id"] for p in s.pinned()}
    # dragging the app into a folder makes the pin idle rather than an error
    s2.edit(lambda l: l.move(other, made))
    assert [p["kind"] for p in s2.pinned()] == ["folder"]
    s2.unlock_all()
    assert s2.pinned() == [] and s2.require().locked == set()


def test_the_assistant_can_pin_and_the_optimizers_obey(phone):
    import homescreen.server as server
    importlib.reload(server)
    run = asyncio.run
    run(server.read_phone())
    s = phone.session()
    lay = s.require()
    names = {t.name for t in run(server.mcp.list_tools())}
    assert "pin_in_place" in names
    target = next(n for n in lay.pages[-1] if n.kind == "app")
    assert server.pin_in_place() == {"ok": True, "pinned_in_place": []}
    res = server.pin_in_place([target.id])
    assert res["ok"] and [p["id"] for p in res["pinned_in_place"]] == [target.id]
    assert server.pin_in_place([lay.dock[0].id])["ok"] is False
    before = spots(s.require(), {target.id})
    s.usage = {"ok": True, "source": "mac", "days": 30,
               "opens": {n.bundle_id: 5 + i for i, n in enumerate(lay.nodes.values()) if n.bundle_id and n.id != target.id}}
    for call in (lambda: run(server.optimize_by_usage()), lambda: run(server.total_efficiency()),
                 lambda: run(server.total_efficiency(unused="library", fill_dock=True, free_folders=True)),
                 lambda: server.sort_alphabetically(keep_first_page=False), lambda: run(server.group_by_type(keep_first_page=False))):
        out = call()
        assert out.get("ok") is not False, out
        assert spots(s.require(), {target.id}) == before and s.require().validate() == []
        assert target.id not in [n.id for n in s.require().library]
        server.reset_draft()
    # the unused-apps list never offers a pinned app, and the nudge estimate respects pins
    listed = run(server.unused_apps())
    assert target.id not in str(listed)
    assert server.pin_in_place([target.id], pin=False)["pinned_in_place"] == []
    # move and move_many are the person's own hand: they still move a pinned item
    server.pin_in_place([target.id])
    assert server.move(target.id, "page:1")["ok"] is not False
    assert any(n.id == target.id for n in s.require().pages[0])
