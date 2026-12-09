"""Layout strategies people recommend, beyond "most-used first".

Each one comes from published advice, and the evidence behind each is of a different strength:

  fill_from_bottom   Keep the top rows empty; a thumb doesn't reach them. Steven Hoober's 2013
                     observation of about 1,300 people: 49% used a phone with one hand, and
                     thumbs did most of the touching.
  tools first        Keep apps built to pull you in (feeds, video, games, shopping) off the
                     first page. Advice from the Center for Humane Technology. The evidence that
                     it cuts use is anecdotal.
  one_page           One page of the apps you use; everything else in the App Library, opened
                     by search. The common "minimalist" layout. Opinion, not a study.
  folder_page        Page 1 loose daily apps, page 2 nothing but folders.
  themed_rows        No folders: each row holds one kind of app.
  stability          People find their most-used icons by position, without looking (Nielsen
                     Norman Group on spatial memory). So a rearrangement has a cost, and it is
                     worth saying how many first-page icons would move.

Everything here works on the draft only.
"""

from __future__ import annotations

from typing import Any

from .model import Layout, LayoutError, Node

# App types that are built to hold attention rather than to get something done. A starting
# guess; the person can mark any app either way.
PULL_TYPES = {"Social", "Entertainment", "Games", "News", "Shopping", "Sports"}
MAX_PAGES = 3          # "no more than three pages": a rule of thumb from several guides


def _leaves(n: Node) -> list[Node]:
    return [c for p in n.children for c in p] if n.kind == "folder" else [n]


def _score(n: Node, opens: dict[str, int]) -> int:
    return sum(opens.get(c.bundle_id or c.id, 0) for c in _leaves(n))


# ---- tools first -------------------------------------------------------------------------

def pull_ids(lay: Layout, types: dict[str, str], marks: dict[str, bool] | None = None) -> set[str]:
    """Ids of the apps treated as "pull" apps: those whose type is in PULL_TYPES, changed by the
    person's own marks ({id: True} adds an app, {id: False} takes one out)."""
    marks = marks or {}
    out = {i for i, t in types.items() if t in PULL_TYPES and i in lay.nodes}
    out |= {i for i, on in marks.items() if on and i in lay.nodes}
    out -= {i for i, on in marks.items() if not on}
    return out


def is_pull(n: Node, pull: set[str] | frozenset[str] | None) -> bool:
    """An app is a pull app when it is in the set; a folder when more than half its apps are."""
    if not pull:
        return False
    kids = _leaves(n)
    hits = sum(1 for c in kids if c.id in pull or (c.bundle_id or "") in pull)
    return hits * 2 > len(kids) if n.kind == "folder" else hits > 0


def tools_first(ranked: list[Node], room: int, pull: set[str] | frozenset[str] | None) -> list[Node]:
    """Reorder ranked (best first) so the first `room` places go to items that aren't pull apps.
    Everything else keeps its order, so a pull app you use a lot leads the next page."""
    if not pull or room <= 0:
        return ranked
    head: list[Node] = []
    rest: list[Node] = []
    for n in ranked:
        (head if len(head) < room and not is_pull(n, pull) else rest).append(n)
    return head + rest


def clear_first_page(lay: Layout, opens: dict[str, int], pull: set[str]) -> dict[str, Any]:
    """Take pull apps off page 1 without changing the shape of any page: each trades places with
    the most-used item on a later page that isn't one. With nothing to trade with, it goes to
    the front of page 2 (a new page if there is none). Items pinned in place, widgets and the
    dock are left alone. Returns what moved."""
    if not lay.pages:
        return {"moved_off_page_1": [], "pages": 0}
    held = lay.hold(0)                    # items pinned in place step aside and come back where they were
    first = lay.pages[0] if lay.pages else []
    out = [n for n in first if n.kind != "widget" and n.id not in lay.locked and is_pull(n, pull)]
    later = sorted((n for p in lay.pages[1:] for n in p if n.kind != "widget" and n.id not in lay.locked
                    and not is_pull(n, pull)), key=lambda n: -_score(n, opens))
    moved = []
    for n in sorted(out, key=lambda n: -_score(n, opens)):
        if later:
            lay.swap(n.id, later.pop(0).id)
        else:
            if len(lay.pages) < 2:
                lay.pages.append([])
            lay.move(n.id, "page:2", 0)
        moved.append(n.name)
    lay.pages = [p for p in lay.pages if p] or [[]]
    lay.release(held)
    lay.tidy_pins()
    return {"moved_off_page_1": moved, "pages": len(lay.pages)}


# ---- top rows empty ------------------------------------------------------------------------

def fill_from_bottom(lay: Layout, start: int = 0, hand: str | None = None) -> int:
    """On each page from start+1 on that has free room, move the icons down so the empty spots
    are at the top, out of the thumb's way. Rows stay whole: the bottom rows fill first and a
    part-filled row sits above them, on the side of `hand` ('right') or on the left. Icons keep
    their order. Widgets and items pinned in place stay where they are. This places every icon
    in an exact cell, which is how iOS stores gaps. Returns how many pages changed."""
    rows, cols = lay.grid.rows, lay.grid.cols
    changed = 0
    for page in lay.pages[start:]:
        cells, problems = lay.place(page)
        if problems or len(cells) != len(page):
            continue                      # a page whose spots can't be worked out is left alone
        fixed = [n for n in page if n.kind == "widget" or n.id in lay.locked]
        icons = sorted((n for n in page if n.kind != "widget" and n.id not in lay.locked),
                       key=lambda n: cells[n.id][:2])
        taken = {(r + y) * cols + c + x for n in fixed for r, c, w, h in [cells[n.id]] for y in range(h) for x in range(w)}
        free = [k for k in range(rows * cols) if k not in taken]
        if not icons or len(free) <= len(icons):
            continue                      # full: nothing to move
        need = len(icons)
        target: list[int] = []
        for r in range(rows - 1, -1, -1):             # bottom row first
            row = [k for k in free if k // cols == r]
            if len(row) <= need - len(target):
                target += row
            else:
                part = need - len(target)
                target += row[-part:] if hand == "right" else row[:part]
            if len(target) == need:
                break
        target.sort()
        want = dict(zip((n.id for n in icons), target))
        now = {n.id: cells[n.id][0] * cols + cells[n.id][1] for n in icons}
        if want == now:
            continue
        had = {n.id: lay.pins.get(n.id) for n in page}
        for n in fixed:                               # hold the fixed items exactly where they are
            lay.pins[n.id] = cells[n.id][0] * cols + cells[n.id][1]
        lay.pins.update(want)
        if lay.place(page)[1]:                        # never leave a page that doesn't add up
            for i, v in had.items():
                if v is None:
                    lay.pins.pop(i, None)
                else:
                    lay.pins[i] = v
            continue
        changed += 1
    return changed


# ---- one page ------------------------------------------------------------------------------

def one_page(lay: Layout, opens: dict[str, int], count: int | None = None, keep: list[str] | None = None,
             pull: set[str] | None = None) -> dict[str, Any]:
    """One Home Screen page: the most-used apps and folders stay on page 1 (as many as fit, or
    `count`), and everything else goes to the App Library, where it is opened by search. Only
    items with recorded use are chosen, so with little usage the page is short rather than
    padded. keep: ids that stay whatever their use (always-kept apps). pull: pull apps are not
    chosen for the page. Page 1 keeps its widgets. Widgets on other pages can't leave the Home
    Screen: they join page 1 while there is room, else they keep a page of their own. Items
    pinned in place stay where they are.
    The dock isn't touched."""
    if lay.library is None:
        raise LayoutError("this device interface doesn't expose the App Library, so apps can't be sent there")
    if count is not None and count < 1:
        raise LayoutError("count must be at least 1")
    from .usage import _sort_folders, swipes
    before, pages_before = swipes(lay, opens), len(lay.pages)
    keep_ids = set(keep or [])
    held = lay.hold(0)
    _sort_folders(lay, opens)
    lay.unpin_pages(0)
    first = [n for n in (lay.pages[0] if lay.pages else []) if n.kind == "widget"]
    other_widgets = [n for p in lay.pages[1:] for n in p if n.kind == "widget"]
    items = [n for p in lay.pages for n in p if n.kind != "widget"]

    def must(n: Node) -> bool:           # can't or mustn't go to the App Library
        return (n.kind not in ("app", "webclip", "folder") or n.id in keep_ids
                or any(c.id in keep_ids or (c.bundle_id or "") in keep_ids for c in _leaves(n)))

    stay = sorted((n for n in items if must(n)), key=lambda n: -_score(n, opens))
    ranked = sorted((n for n in items if not must(n) and _score(n, opens) > 0 and not is_pull(n, pull)),
                    key=lambda n: -_score(n, opens))
    room = max(lay.page_slots - sum(n.slots for n in first), 0)
    limit = room if count is None else min(count, room)
    chosen = sorted(stay + ranked[:max(limit - len(stay), 0)], key=lambda n: -_score(n, opens))
    gone = [n for n in items if n not in chosen]
    to_library: list[Node] = []
    for n in gone:
        to_library.extend(_leaves(n))
        if n.kind == "folder":
            del lay.nodes[n.id]
    lay.library.extend(to_library)
    # widgets from the other pages join page 1 while there is room left after the icons
    spare = lay.page_slots - sum(n.slots for n in first) - sum(n.slots for n in chosen)
    joined: list[Node] = []
    for w in other_widgets:
        if w.slots <= spare:
            joined.append(w)
            spare -= w.slots
    other_widgets = [w for w in other_widgets if w not in joined]
    pages: list[list[Node]] = [first + joined]
    for n in chosen + other_widgets:          # what doesn't fit on page 1 gets the next page
        if sum(x.slots for x in pages[-1]) + n.slots > lay.page_slots and pages[-1]:
            pages.append([])
        pages[-1].append(n)
    lay.pages = [p for p in pages if p] or [[]]
    lay.release(held)
    lay.tidy_pins()
    return {"swipes_before": before, "swipes_after": swipes(lay, opens), "pages_before": pages_before,
            "pages_after": len(lay.pages), "on_page_1": [n.name for n in chosen],
            "to_app_library": [n.name for n in to_library],
            "widgets_on_other_pages": [lay.widget_label(n) for n in other_widgets]}


# ---- a page of loose apps, then a page of folders -------------------------------------------

def folder_page(lay: Layout, opens: dict[str, int], groups_for: Any, pull: set[str] | None = None) -> dict[str, Any]:
    """Page 1 holds the most-used apps, loose. Every other loose app is filed into a folder by
    type, and the folders (with the ones you already have) go on page 2. groups_for(lay) gives
    the folders to make as {name: [app ids]} for the loose apps beyond page 1. Widgets stay on
    their pages, items pinned in place stay put, and the dock isn't touched. With no recorded
    use, the apps already on page 1 stay there."""
    from . import organize
    from .usage import swipes
    before, pages_before = swipes(lay, opens), len(lay.pages)
    held = lay.hold(0)
    lay.unpin_pages(0)
    first_w = [n for n in (lay.pages[0] if lay.pages else []) if n.kind == "widget"]
    other_w = [n for p in lay.pages[1:] for n in p if n.kind == "widget"]
    folders = [n for p in lay.pages for n in p if n.kind == "folder"]
    loose = [n for p in lay.pages for n in p if n.kind not in ("widget", "folder")]
    room = max(lay.page_slots - sum(n.slots for n in first_w), 0)
    used = sorted((n for n in loose if _score(n, opens) > 0 and not is_pull(n, pull)), key=lambda n: -_score(n, opens))
    if used:
        top = used[:room]
    else:
        was = {n.id for n in (lay.pages[0] if lay.pages else [])}
        top = [n for n in loose if n.id in was][:room]
    rest = [n for n in loose if n not in top]
    folders.sort(key=lambda n: -_score(n, opens))
    lay.pages = [first_w + top]
    organize.pack(lay, other_w + folders + sorted(rest, key=lambda n: -_score(n, opens)), 1)
    lay.pages = [p for p in lay.pages if p] or [[]]
    filed = organize.into_folders(lay, groups_for(lay), keep_first_page=True, compact=True) if len(lay.pages) > 1 else {"filed": {}, "new_folders": []}
    lay.release(held)
    lay.tidy_pins()
    return {"swipes_before": before, "swipes_after": swipes(lay, opens), "pages_before": pages_before,
            "pages_after": len(lay.pages), "on_page_1": [n.name for n in top],
            "folders": sorted(filed["filed"]), "new_folders": filed["new_folders"],
            "left_loose": [n.name for p in lay.pages[1:] for n in p if n.kind in ("app", "webclip")]}


# ---- themed rows ----------------------------------------------------------------------------

def themed_rows(lay: Layout, types: dict[str, str], opens: dict[str, int] | None = None,
                keep_first_page: bool = True) -> dict[str, Any]:
    """No folders: each row holds one type of app, and a new type starts a new row, leaving the
    end of a short row empty. Types with one app share an "Other" row at the end. Types are
    ordered by how much they are used (or as listed, without usage), and apps within a row the
    same way. Widgets and folders go first, in order. Items pinned in place stay put. Every
    app is placed in an exact cell, which is how iOS stores gaps."""
    from . import organize
    from .apptypes import TYPES
    opens = opens or {}
    start = 1 if keep_first_page and lay.pages else 0
    held = lay.hold(start)
    lay.unpin_pages(start)
    nodes = [n for p in lay.pages[start:] for n in p]
    lead = [n for n in nodes if n.kind == "widget"] + [n for n in nodes if n.kind == "folder"]
    loose = [n for n in nodes if n.kind not in ("widget", "folder")]
    groups: dict[str, list[Node]] = {}
    for n in loose:
        groups.setdefault(types.get(n.id) or "Other", []).append(n)
    other = groups.pop("Other", [])
    for t in [t for t, g in groups.items() if len(g) < 2]:
        other += groups.pop(t)
    order = {t: i for i, t in enumerate(TYPES)}
    named = sorted(groups.items(), key=lambda kv: (-sum(_score(n, opens) for n in kv[1]), order.get(kv[0], 99)))
    if other:
        named.append(("Other", other))
    rows, cols = lay.grid.rows, lay.grid.cols
    organize.pack(lay, lead, start)                      # widgets and folders first, flowing
    lay.pages = lay.pages[:start] + [p for p in lay.pages[start:] if p]
    k = start
    while k < len(lay.pages):                            # the slot count can fit where the shapes don't
        while len(lay.pages[k]) > 1 and lay.place(lay.pages[k])[1]:
            if k + 1 == len(lay.pages):
                lay.pages.append([])
            lay.pages[k + 1].insert(0, lay.pages[k].pop())
        k += 1
    if len(lay.pages) > start:
        page = lay.pages[-1]
        cells = lay.place(page)[0]
        row = max((r + h for r, _, _, h in cells.values()), default=0)
    else:
        page, row = None, rows
    out = []
    for name, apps in named:
        apps = sorted(apps, key=lambda n: (-_score(n, opens), n.name.lower()))
        while apps:
            need = -(-len(apps) // cols)
            if page is None or row >= rows or (row + need > rows and need <= rows and row > 0):
                page, row = [], 0
                lay.pages.append(page)
            take = apps[:(rows - row) * cols]
            apps = apps[len(take):]
            for k, n in enumerate(take):
                page.append(n)
                lay.pins[n.id] = row * cols + k
            out.append({"type": name, "page": len(lay.pages), "row": row + 1, "apps": [n.name for n in take]})
            row += -(-len(take) // cols)
    lay.pages = [p for p in lay.pages if p] or [[]]
    lay.release(held)
    lay.tidy_pins()
    return {"rows": out, "pages": len(lay.pages)}


# ---- how much of what you know by heart would move ------------------------------------------

def stability(lay: Layout) -> dict[str, Any]:
    """How far the draft departs from where things are on the device now, for the places a
    person knows by position: the dock and page 1. An icon counts as moved when it is no longer
    in the same place there. Reads only."""
    src = lay.original()

    def spots(l: Layout) -> dict[str, tuple[str, int, int]]:
        out: dict[str, tuple[str, int, int]] = {}
        for i, n in enumerate(l.dock):
            out[n.bundle_id or n.name] = ("dock", i, 0)
        if l.pages:
            cells = l.place(l.pages[0])[0]
            for n in l.pages[0]:
                if n.kind != "widget" and n.id in cells:
                    out[n.bundle_id or n.name] = ("page 1", cells[n.id][0], cells[n.id][1])
        return out

    was, now = spots(src), spots(lay)
    dock = [k for k, v in was.items() if v[0] == "dock"]
    page = [k for k, v in was.items() if v[0] == "page 1"]
    return {"page_1_icons": len(page), "page_1_moved": sum(1 for k in page if now.get(k) != was[k]),
            "dock_icons": len(dock), "dock_moved": sum(1 for k in dock if now.get(k) != was[k])}
