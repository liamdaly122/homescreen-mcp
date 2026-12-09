"""Screen Time usage from this Mac, and page-swipe estimates.

With Screen Time's "Share Across Devices" on, macOS keeps the iPhone's app-focus history in
Biome: ~/Library/Biome/streams/restricted/App.InFocus/remote/<device>/<file>. Files are SEGB
logs named by their start time (microseconds since 2001-01-01); each record holds the bundle id
of the app in focus. Reading them needs Full Disk Access for the app running this code.

We don't decode the records fully. Each app session shows up as a pair of records (start, end)
carrying its bundle id, so counting bundle-id occurrences per file and halving gives "opens".
That's an estimate, good for ranking apps, which is all the optimizer needs.
"""

from __future__ import annotations

import re
import struct
import time
from collections import Counter
from pathlib import Path
from typing import Any

from .model import Layout, LayoutError, Node

BIOME = Path.home() / "Library/Biome/streams/restricted/App.InFocus/remote"
MAC_EPOCH = 978307200  # 2001-01-01 in Unix time
BUNDLE_RE = re.compile(rb"[A-Za-z0-9][A-Za-z0-9_\-]*(?:\.[A-Za-z0-9_\-]+){1,}")


def _file_time(p: Path) -> float | None:
    try:
        return int(p.name) / 1e6 + MAC_EPOCH
    except ValueError:
        return None


def _stamp_before(data: bytes, lo: int, hi: int, t0: float, t1: float) -> float | None:
    """The nearest time before position hi in data[lo:hi]: an 8-byte little-endian double of
    seconds since 2001 that falls between t0 and t1. Both the SEGB record header and the
    record body carry one. Any double from 2018 to 2035 ends in the byte 0x41 after a byte
    0xC0-0xCF, so only those places are decoded."""
    k = hi
    while True:
        k = data.rfind(b"\x41", lo + 7, k)
        if k < 0:
            return None
        if data[k - 1] & 0xF0 == 0xC0:
            v = struct.unpack_from("<d", data, k - 7)[0]
            if t0 <= v <= t1:
                return v


def _counts(files: list[Path], known: set[str], hours: dict[str, list[int]] | None = None) -> Counter:
    """Times each known bundle id appears. hours, when given, is filled with the same events
    by time of day, {bundle id: 48 counts}: hours 0-23 on weekdays, then 0-23 at weekends, in
    this Mac's time zone. An event whose time can't be found is counted but has no hour."""
    c: Counter = Counter()
    for f in files:
        data = f.read_bytes()
        start = _file_time(f)
        t0 = (start - MAC_EPOCH - 86400) if start else 0.0      # records in a file follow its name's time
        t1 = t0 + 120 * 86400
        prev = 0
        before: bool | None = None       # does a record's time come before its bundle id? set by the first one
        for m in BUNDLE_RE.finditer(data):
            s = m.group().decode("ascii", "ignore")
            # a protobuf field tag can follow the string with no separator; trim one char if needed
            b = s if s in known else s[:-1] if s[:-1] in known else None
            if b is None:
                continue
            c[b] += 1
            if hours is not None and start:
                at = m.start()
                v = _stamp_before(data, max(prev, at - 128), at, t0, t1) if before is not False else None
                if before is None:
                    before = v is not None
                if not before:                                    # the time follows the bundle id
                    end = min(len(data), m.end() + 64)
                    for k in range(m.end(), end - 7):
                        if data[k + 7] == 0x41 and data[k + 6] & 0xF0 == 0xC0:
                            x = struct.unpack_from("<d", data, k)[0]
                            if t0 <= x <= t1:
                                v = x
                                break
                if v is not None:
                    lt = time.localtime(v + MAC_EPOCH)
                    hours.setdefault(b, [0] * 48)[(24 if lt.tm_wday >= 5 else 0) + lt.tm_hour] += 1
            prev = m.end()
    return c


def load(known: set[str], days: int = 30, root: Path = BIOME) -> dict[str, Any]:
    """App opens per bundle id over the last `days`, from the synced device(s) whose apps best
    match `known` (the apps on the phone being arranged)."""
    if not root.exists():
        return {"ok": False, "error": "No synced Screen Time data on this Mac. Turn on Screen Time > "
                "Share Across Devices on both the iPhone and the Mac (same Apple Account)."}
    since = time.time() - days * 86400
    devices = []
    try:
        dirs = [d for d in root.iterdir() if d.is_dir()]
    except PermissionError:
        return {"ok": False, "error": "macOS blocked access to Screen Time data. Give your terminal (or the "
                "app running Homescreen) Full Disk Access in System Settings > Privacy & Security."}
    for d in dirs:
        files = [f for f in d.iterdir() if f.is_file() and (_file_time(f) or 0) >= since]
        if not files:
            continue
        hours: dict[str, list[int]] = {}
        c = _counts(files, known, hours)
        if c:
            devices.append({"id": d.name, "apps": len(c), "events": sum(c.values()), "counts": c, "hours": hours,
                            "last": max(_file_time(f) or 0 for f in files)})
    if not devices:
        return {"ok": False, "error": f"No Screen Time data from this iPhone in the last {days} days."}
    # one phone can appear under several device ids (e.g. after an iOS update); merge every
    # device that looks like the same phone: at least half the apps of the best match
    devices.sort(key=lambda d: d["apps"], reverse=True)
    best = devices[0]["apps"]
    used = [d for d in devices if d["apps"] >= best / 2]
    total: Counter = Counter()
    for d in used:
        total.update(d["counts"])
    opens = {b: max(1, round(n / 2)) for b, n in total.items()}
    out = {"ok": True, "days": days, "opens": opens,
           "devices": [{k: d[k] for k in ("id", "apps", "events", "last")} for d in used]}
    hours: dict[str, list[int]] = {}
    for d in used:
        for b, h in d["hours"].items():
            hours[b] = [x + y for x, y in zip(hours.get(b, [0] * 48), h)]
    timed = sum(sum(h) for h in hours.values())
    if timed >= TIMED_SHARE * sum(total.values()):      # enough events carry a time to trust the split
        out["hours"] = hours
    return out


# ---- time of day ------------------------------------------------------------------------
# Screen Time events carry a time, so usage can be split into the parts of the week a Focus
# usually covers. The device's own memory reports can't be split this way.

TIMED_SHARE = 0.6
SLOTS = ("work", "home", "weekend")
SLOT_NAMES = {"work": "Work hours", "home": "Mornings and evenings", "weekend": "Weekends"}
WORK_HOURS = (9, 17)


def _work(work: tuple[int, int] | list[int] | None) -> tuple[int, int]:
    a, b = (int(x) for x in (work or WORK_HOURS))
    if not 0 <= a < b <= 24:
        raise LayoutError("work hours must be two hours of the day, start before end, such as 9 and 17")
    return a, b


def _slot_of(i: int, work: tuple[int, int]) -> str:
    return "weekend" if i >= 24 else "work" if work[0] <= i < work[1] else "home"


def has_hours(u: dict[str, Any] | None) -> bool:
    return bool(u and u.get("ok") and u.get("hours"))


def _need_hours(u: dict[str, Any] | None) -> dict[str, list[int]]:
    if not has_hours(u):
        raise LayoutError("Time of day needs Screen Time shared to this Mac (Screen Time > Share Across "
                          "Devices on the device and the Mac). Usage read from the device itself has no times.")
    return u["hours"]


def slot_opens(u: dict[str, Any], work: tuple[int, int] | list[int] | None = None) -> dict[str, dict[str, int]]:
    """Opens per part of the week: {"work": {bundle id: opens}, "home": {...}, "weekend": {...}}.
    work: (start hour, end hour) on weekdays; the rest of a weekday is "home"."""
    w = _work(work)
    out: dict[str, dict[str, int]] = {k: {} for k in SLOTS}
    for b, h in _need_hours(u).items():
        events = {k: 0 for k in SLOTS}
        for i, n in enumerate(h):
            events[_slot_of(i, w)] += n
        for k, n in events.items():
            if n:
                out[k][b] = max(1, round(n / 2))           # an app session is two events
    return out


def opens_when(u: dict[str, Any], when: str | None, work: tuple[int, int] | list[int] | None = None) -> dict[str, int]:
    """Opens to rank apps by. when: None or 'all' for the whole week, else one of SLOTS: apps
    are then ranked by their use in that part of the week, and use at other times only breaks
    ties, so an app that is used at all never looks unused."""
    opens = u["opens"]
    if when in (None, "", "all"):
        return opens
    if when not in SLOTS:
        raise LayoutError("when must be 'all', 'work', 'home' or 'weekend'")
    part = slot_opens(u, work)[when]
    k = max(opens.values(), default=0) + 1
    return {b: part.get(b, 0) * k + n for b, n in opens.items()}


def time_profile(lay: Layout, u: dict[str, Any], work: tuple[int, int] | list[int] | None = None,
                 top: int = 8) -> dict[str, Any]:
    """How use splits across the week: per slot its share of all opens and its most-used apps."""
    w = _work(work)
    parts = slot_opens(u, w)
    names = {x.bundle_id: x.name for x in lay.nodes.values() if x.bundle_id}
    totals = {k: sum(n for b, n in parts[k].items() if b in names) for k in SLOTS}
    everything = sum(totals.values()) or 1
    return {"work_hours": list(w), "slots": [
        {"slot": k, "name": SLOT_NAMES[k], "opens": totals[k], "share": round(totals[k] / everything, 3),
         "top": [{"id": b, "name": names[b], "opens": n}
                 for b, n in sorted(parts[k].items(), key=lambda kv: -kv[1]) if b in names][:top]}
        for k in SLOTS]}


FOCUS_MIN_OPENS = 4      # fewer opens than this is too little to say when an app is used
FOCUS_SHARE = 0.5        # an app belongs to a slot when at least half its use is there...
FOCUS_LIFT = 1.4         # ...and that is clearly more than the slot's share of all use
FOCUS_FOR = {"always": "every Focus", "work": "a Work Focus", "home": "a Personal Focus",
             "weekend": "a weekend Focus", "rest": "no Focus needs it"}


def focus_groups(lay: Layout, u: dict[str, Any], start: int = 0,
                 work: tuple[int, int] | list[int] | None = None) -> dict[str, list[Node]]:
    """Sort the top-level apps and folders on pages start+1 on by when they are used:
    'always' (used across the week), one group per slot, and 'rest' (hardly used). Most-used
    first in each. A folder counts as the sum of its apps. Changes nothing."""
    parts = slot_opens(u, work)
    opens = u["opens"]
    items = [n for p in lay.pages[start:] for n in p if n.kind != "widget"]
    per = {n.id: {k: _score(n, parts[k]) for k in SLOTS} for n in items}
    grand = {k: sum(per[n.id][k] for n in items) for k in SLOTS}
    everything = sum(grand.values()) or 1
    out: dict[str, list[Node]] = {k: [] for k in ("always", *SLOTS, "rest")}
    for n in sorted(items, key=lambda n: -_score(n, opens)):
        mine = per[n.id]
        t = sum(mine.values())
        if _score(n, opens) < FOCUS_MIN_OPENS or not t:
            out["rest"].append(n)
            continue
        best, lift = "always", 0.0
        for k in SLOTS:
            share, base = mine[k] / t, grand[k] / everything
            if share >= FOCUS_SHARE and base and share / base >= max(FOCUS_LIFT, lift):
                best, lift = k, share / base
        out[best].append(n)
    return out


def focus_pages(lay: Layout, u: dict[str, Any], keep_first_page: bool = False,
                work: tuple[int, int] | list[int] | None = None, reach: str | None = None) -> dict[str, Any]:
    """Arrange the pages so a Focus can show only the ones that matter then. Apps used across
    the week come first, then the apps used mostly in work hours, then mornings and evenings,
    then weekends, then the hardly used. Each group starts a new page. Widgets go first, items
    pinned in place stay where they are, and the dock and App Library aren't touched. iOS
    decides which pages a Focus shows (Settings > Focus), so the result lists which pages suit
    which Focus. Needs Screen Time usage, which has times."""
    reach = _reach(reach)
    opens = u["opens"]
    before = swipes(lay, opens)
    start = 1 if keep_first_page and lay.pages else 0
    held = lay.hold(start)
    groups = focus_groups(lay, u, start, work)
    group_of = {n.id: k for k, items in groups.items() for n in items}
    widgets = [n for p in lay.pages[start:] for n in p if n.kind == "widget"]
    lay.unpin_pages(start)
    pages: list[list[Node]] = []
    lead = widgets
    for k in ("always", *SLOTS, "rest"):
        cur: list[Node] = []
        for n in lead + groups[k]:
            if cur and sum(x.slots for x in cur) + n.slots > lay.page_slots:
                pages.append(cur)
                cur = []
            cur.append(n)
        if cur:
            pages.append(cur)
            lead = []
    if lead:                                  # only widgets on those pages
        pages.append(lead)
    lay.pages = lay.pages[:start] + pages or [[]]
    lay.release(held)
    lay.tidy_pins()
    if reach:
        by_reach(lay, opens, reach, start)
    labels = []
    for i, page in enumerate(lay.pages):
        if i < start:
            labels.append("always")
            continue
        votes = Counter(group_of[n.id] for n in page if n.id in group_of)
        labels.append(votes.most_common(1)[0][0] if votes else "always")
    w = _work(work)
    show = {k: [i + 1 for i, g in enumerate(labels) if g in ("always", k)] for k in SLOTS}
    return {"swipes_before": before, "swipes_after": swipes(lay, opens), "pages": len(lay.pages),
            "work_hours": list(w),
            "page_for": [{"page": i + 1, "group": g, "suits": FOCUS_FOR[g]} for i, g in enumerate(labels)],
            "groups": {k: [n.name for n in v] for k, v in groups.items()},
            "focus": [{"slot": k, "name": SLOT_NAMES[k], "show_pages": show[k]} for k in SLOTS],
            "how": "On the device, open Settings > Focus, choose a Focus, and under Customise Screens "
                   "pick the Home Screen pages listed for it. Homescreen can't set that for you."}


# ---- usage from the device itself ----------------------------------------------------------
# Without Screen Time synced to this Mac, the device's JetsamEvent reports still show which apps
# were held in memory, several times a day. An app in memory on many days is one the person
# opens, with two catches: iOS also wakes apps in the background (notifications, calls, widgets,
# location), and keeps some resident all the time. Those are discounted, not trusted.

BACKGROUND_MODES = {"voip"}  # calls wake an app and keep it in memory without it being opened


def from_memory_reports(files: list[Path], apps: dict[str, dict[str, Any]], known: set[str],
                        window: int = 30) -> dict[str, Any]:
    """apps: installed apps as installation_proxy returns them (executable name, background modes).
    Only reports from the last `window` days (counted back from the newest report) are used."""
    import datetime as _dt
    import json as _json
    exe = {a.get("CFBundleExecutable"): b for b, a in apps.items() if a.get("CFBundleExecutable")}
    days: dict[str, set[str]] = {}
    seen: Counter = Counter()  # reports an app is in
    front: Counter = Counter()
    report_days: set[str] = set()
    bodies = []
    for f in files:
        try:
            body = _json.loads(f.read_text(errors="ignore").split("\n", 1)[1])
        except (ValueError, IndexError):
            continue
        bodies.append((str(body.get("date", ""))[:10] or f.name, body))
    dated = []
    for day, _ in bodies:
        try:
            dated.append(_dt.date.fromisoformat(day))
        except ValueError:
            pass
    since = (max(dated) - _dt.timedelta(days=max(1, window) - 1)).isoformat() if dated else ""
    used_files = 0
    for day, body in bodies:
        if since and len(day) == 10 and day[4] == "-" and day < since:
            continue
        used_files += 1
        report_days.add(day)
        for p in body.get("processes", []):
            b = exe.get(p.get("name"))
            states = p.get("states") or []
            if not b or b not in known or "daemon" in states:
                continue
            days.setdefault(b, set()).add(day)
            seen[b] += 1
            if "frontmost" in states:
                front[b] += 1
    if not report_days:
        return {"ok": False, "error": "This device has no memory reports yet (iOS writes them now and then). "
                "Try again after a few days of use, or use Screen Time."}
    n = len(report_days)
    opens: dict[str, int] = {}
    background: list[str] = []
    for b, d in days.items():
        score = len(d) * 10 + seen[b] + front[b] * 5
        modes = set(apps.get(b, {}).get("UIBackgroundModes") or [])
        if n >= 7 and len(d) >= 0.9 * n:          # in memory on (nearly) every day of a week+: resident
            score //= 4
            background.append(b)
        elif modes & BACKGROUND_MODES:            # may have been woken, not opened
            score //= 2
            background.append(b)
        opens[b] = max(1, score)
    return {"ok": True, "source": "device", "days": n, "reports": used_files, "opens": opens,
            "days_seen": {b: len(d) for b, d in days.items()}, "background": sorted(background)}


# ---- swipes -----------------------------------------------------------------------------

def _app_positions(lay: Layout) -> dict[str, int]:
    """Swipes to reach each app from page 1: page N costs N-1, a folder's page K adds K-1,
    the dock is free, an App Library-only app costs one swipe past the last page."""
    cost: dict[str, int] = {}
    for n in lay.dock:
        for leaf in _leaves(n):
            cost[leaf.bundle_id or leaf.id] = 0
    for i, page in enumerate(lay.pages):
        for n in page:
            if n.kind == "folder":
                for k, fp in enumerate(n.children):
                    for c in fp:
                        cost[c.bundle_id or c.id] = i + k
            elif n.kind in ("app", "webclip"):
                cost[n.bundle_id or n.id] = i
    for n in lay.library or []:
        cost[n.bundle_id or n.id] = len(lay.pages)
    return cost


def _leaves(n: Node) -> list[Node]:
    return [c for p in n.children for c in p] if n.kind == "folder" else [n]


def swipes(lay: Layout, opens: dict[str, int]) -> int:
    cost = _app_positions(lay)
    return sum(opens.get(b, 0) * c for b, c in cost.items())


def folder_taps(lay: Layout, opens: dict[str, int]) -> int:
    """Extra taps spent opening folders: one for every open of an app that sits in a folder."""
    return sum(opens.get(c.bundle_id or c.id, 0)
               for n in [*lay.dock, *(x for p in lay.pages for x in p)] if n.kind == "folder" for c in _leaves(n))


def measure(u: dict[str, Any]) -> tuple[dict[str, int], str]:
    """What "how much is this app used" can honestly be counted in, per usage source: opens
    (Screen Time), or days the app was seen in memory (the device's own reports, whose scores
    are only good for ranking). Returns ({bundle id: count}, unit)."""
    if u.get("source") == "device" and u.get("days_seen") is not None:
        return u["days_seen"], "days"
    return u.get("opens", {}), "opens"


def top_apps(lay: Layout, opens: dict[str, int], n: int = 25) -> list[dict[str, Any]]:
    names = {x.bundle_id: x.name for x in lay.nodes.values() if x.bundle_id}
    pos = lay.positions()
    ranked = sorted(((b, c) for b, c in opens.items() if b in names), key=lambda kv: -kv[1])[:n]
    return [{"id": b, "name": names[b], "opens": c, "where": pos.get(b, "")} for b, c in ranked]


# ---- optimizers ------------------------------------------------------------------------
# Two modes, both driven by how often each app is opened:
#   optimize          keeps the pages you have (same count, same number of icons on each) and
#                     only changes which app sits where.
#   total_efficiency  rebuilds the pages: fills each one, merges half-empty ones, drops the ones
#                     that empty out, adds one when needed, and can send unused apps to the
#                     App Library.

MIN_USED_APPS = 5  # below this the usage data is too thin to call an app "unused"


def _score(n: Node, opens: dict[str, int]) -> int:
    return sum(opens.get(c.bundle_id or c.id, 0) for c in _leaves(n))


def _sort_folders(lay: Layout, opens: dict[str, int]) -> None:
    """Most-opened apps onto each folder's first page."""
    for n in list(lay.nodes.values()):
        if n.kind == "folder":
            lay.refold(n, sorted(_leaves(n), key=lambda c: -opens.get(c.bundle_id or c.id, 0)))


def _as_laid_out(lay: Layout, page: list[Node]) -> bool:
    """A page that holds more than the grid math allows (iPad widget pages). It is only valid in
    the shape the device gave it, so it keeps its widgets in place and its number of icons."""
    return any(n.kind == "widget" for n in page) and sum(n.slots for n in page) > lay.page_slots


def _shapes(lay: Layout, pages: list[list[Node]], over: dict[int, bool] | None = None) -> dict[int, list[Node | None]]:
    """The pages that must keep their shape, as {index: [widget, or None for an icon, ...]}.
    Taken before anything moves, so apps that come out of folders or pinned items that step
    aside can't change which pages count. over: {index: was over capacity} where already known."""
    out: dict[int, list[Node | None]] = {}
    for k, page in enumerate(pages):
        laid = any(n.kind == "widget" for n in page) and over[k] if over and k in over else _as_laid_out(lay, page)
        if laid:
            out[k] = [n if n.kind == "widget" else None for n in page]
    return out


def _refill(lay: Layout, pages: list[list[Node]], ranked: list[Node], keep_sizes: bool,
            fixed: frozenset[str] | set[str] = frozenset(),
            shaped: dict[int, list[Node | None]] | None = None) -> list[list[Node]]:
    """Deal ranked items (best first) onto pages in order. Widgets stay on their page.
    keep_sizes: each page keeps the number of icons it has now; otherwise each page is filled
    to capacity, and items left over get new pages. fixed: ids that keep their place in a page
    that keeps its shape (items pinned in place)."""
    out: list[list[Node]] = []
    i = 0
    for k, page in enumerate(pages):
        shape: list[Any] | None = (page if keep_sizes else shaped.get(k) if shaped is not None
                                   else page if _as_laid_out(lay, page) else None)
        if shape is not None:
            new = []
            for x in shape:  # same shape: widgets where they were, an icon where an icon was
                if x is not None and (x.kind == "widget" or x.id in fixed):
                    new.append(x)
                elif i < len(ranked):
                    new.append(ranked[i])
                    i += 1
            out.append(new)
            continue
        new = [x for x in page if x.kind == "widget"]
        used = sum(x.slots for x in new)
        while i < len(ranked) and used + ranked[i].slots <= lay.page_slots:
            new.append(ranked[i])
            used += ranked[i].slots
            i += 1
        out.append(new)
    while i < len(ranked):
        new, used = [], 0
        while i < len(ranked) and used + ranked[i].slots <= lay.page_slots:
            new.append(ranked[i])
            used += ranked[i].slots
            i += 1
        out.append(new)
    return [p for p in out if p]


REACH = ("left", "right", "either")   # which hand holds the phone


def _reach(hand: str | None) -> str | None:
    hand = None if hand in (None, "", "off") else str(hand).lower()
    if hand is not None and hand not in REACH:
        raise LayoutError("thumb reach must be 'left', 'right', 'either' or 'off'")
    return hand


def by_reach(lay: Layout, opens: dict[str, int], hand: str, start: int = 0, gaps: bool = False) -> int:
    """Within each page from start+1 on, put the most-used icons where a thumb lands: the bottom
    rows, towards the corner of the hand that holds the phone ('left' or 'right'), or the bottom
    middle for 'either'. Only which icon sits in which occupied spot changes: no page gains or
    loses an icon, nothing changes page, and widgets, gaps and items pinned in place stay where
    they are. gaps: icons placed in exact cells (see strategies.fill_from_bottom) take part too,
    trading cells with each other. Returns how many icons changed spot."""
    hand = _reach(hand)
    if hand is None:
        return 0
    rows, cols = lay.grid.rows, lay.grid.cols
    aim = {"left": 0.0, "right": cols - 1.0, "either": (cols - 1) / 2}[hand]
    moved = 0
    for page in lay.pages[start:]:
        cells, problems = lay.place(page)
        if problems or len(cells) != len(page):
            continue                      # a page whose spots can't be worked out is left alone
        at = [i for i, n in enumerate(page) if n.kind != "widget" and n.id not in lay.locked
              and (gaps or n.id not in lay.pins)]
        if len(at) < 2:
            continue
        cell_of = {i: lay.pins.get(page[i].id) for i in at}     # the exact cell that goes with each place

        def far(i: int) -> tuple[float, int, float]:
            r, c = cells[page[i].id][:2]
            return ((rows - 1 - r) ** 2 + (c - aim) ** 2, rows - 1 - r, abs(c - aim))   # nearest first; lower rows win ties

        best = sorted((page[i] for i in at), key=lambda n: -_score(n, opens))
        new = list(page)
        for i in at:
            lay.pins.pop(page[i].id, None)
        for i, n in zip(sorted(at, key=far), best):
            moved += new[i] is not n
            new[i] = n
            if cell_of[i] is not None:
                lay.pins[n.id] = cell_of[i]
        page[:] = new
    return moved


def _finish(lay: Layout, opens: dict[str, int], reach: str | None, start: int, top_free: bool) -> None:
    """The last touches every arranger shares: thumb reach, and empty spots at the top."""
    if top_free:
        from .strategies import fill_from_bottom
        fill_from_bottom(lay, start, reach)
    if reach:
        by_reach(lay, opens, reach, start, gaps=top_free)


def optimize(lay: Layout, opens: dict[str, int], keep_first_page: bool = False,
             reach: str | None = None, count_with: dict[str, int] | None = None, *,
             avoid: set[str] | None = None, top_free: bool = False) -> dict[str, Any]:
    """Fewest swipes without changing the shape of the Home Screen: the most-opened apps and
    folders go to the earliest pages and the most-opened apps to each folder's first page. Every
    page keeps the number of icons it has, no page is added or removed, widgets stay where they
    are, and the dock and the App Library aren't touched. Items pinned in place (lay.locked)
    keep their page and their spot. reach ('left', 'right' or 'either'): on each page the
    most-used icons also go where a thumb lands, see by_reach. count_with: opens to
    estimate swipes with when `opens` is only a ranking (see opens_when). avoid: ids
    of "pull" apps, which are kept off page 1 however much they are used (see
    strategies.tools_first). top_free: on pages with room, the empty spots go to the top.
    Returns the swipe estimate before and after."""
    reach = _reach(reach)
    est = opens if count_with is None else count_with
    before = swipes(lay, est)
    _sort_folders(lay, opens)
    start = 1 if keep_first_page and lay.pages else 0
    held = lay.anchors(start)
    fixed = {h["node"].id for h in held["items"]}
    lay.unpin_pages(start)
    pages = lay.pages[start:]
    ranked = sorted((x for p in pages for x in p if x.kind != "widget" and x.id not in fixed),
                    key=lambda n: -_score(n, opens))
    if avoid and start == 0 and pages:
        from .strategies import tools_first
        ranked = tools_first(ranked, sum(1 for x in pages[0] if x.kind != "widget" and x.id not in fixed), avoid)
    lay.pages = lay.pages[:start] + _refill(lay, pages, ranked, keep_sizes=True, fixed=fixed)
    lay.settle(held)
    _finish(lay, opens, reach, start, top_free)
    return {"swipes_before": before, "swipes_after": swipes(lay, est), "pages": len(lay.pages)}


def _idle(lay: Layout, pages: list[list[Node]], ranked: list[Node], opens: dict[str, int],
          keep: set[str] | None = None, threshold: int = 0, counts: dict[str, int] | None = None,
          shaped: dict[int, list[Node | None]] | None = None) -> list[Node]:
    """The items in ranked (best first) that are used so little they may leave the Home Screen:
    their count (opens, or `counts` when given) is at most `threshold`; 0 means never used.
    keep: ids that stay whatever their usage (for a folder, its own id or any app in it)."""
    counts = opens if counts is None else counts
    known = {x.bundle_id for x in lay.nodes.values() if x.bundle_id}
    if sum(1 for b, c in opens.items() if c > 0 and b in known) < MIN_USED_APPS:
        raise LayoutError("not enough usage data to tell which apps are unused; "
                          "use unused='keep', or load more usage first")
    keep = keep or set()
    # pages the device laid out itself must stay full, so enough icons stay to fill them
    need = last = 0
    shaped = _shapes(lay, pages) if shaped is None else shaped
    for k, page in enumerate(pages):
        cap = (sum(1 for x in shaped[k] if x is None) if k in shaped
               else lay.page_slots - sum(x.slots for x in page if x.kind == "widget"))
        need += max(cap, 0)
        if k in shaped:
            last = need
    return [x for x in ranked[last:] if x.kind in ("app", "webclip", "folder")
            and all(counts.get(c.bundle_id or c.id, 0) <= threshold for c in _leaves(x))
            and x.id not in keep and not any(c.id in keep or c.bundle_id in keep for c in _leaves(x))]


def unused_items(lay: Layout, opens: dict[str, int], keep_first_page: bool = False, threshold: int = 0,
                 counts: dict[str, int] | None = None, keep: list[str] | None = None) -> list[Node]:
    """What Total Efficiency would send to the App Library with unused='library': top-level apps
    and folders used at most `threshold` times (0 = never). Changes nothing."""
    start = 1 if keep_first_page and lay.pages else 0
    pages = lay.pages[start:]
    ranked = sorted((x for p in pages for x in p if x.kind != "widget" and x.id not in lay.locked),
                    key=lambda n: -_score(n, opens))
    return _idle(lay, pages, ranked, opens, set(keep or []), threshold, counts)


def free_top_apps(lay: Layout, opens: dict[str, int], start: int = 0, avoid: set[str] | None = None) -> list[str]:
    """Take the most-opened apps out of their folders, so reaching them doesn't cost a tap.
    An app comes out when it ranks among the apps that fit on the first page being arranged.
    A folder left with one app is removed. Returns the names of the apps taken out."""
    pages = lay.pages[start:]
    if not pages:
        return []
    room = max(lay.page_slots - sum(x.slots for x in pages[0] if x.kind == "widget"), 0)
    apps = [(opens.get(c.bundle_id or c.id, 0), c, n) for p in pages for n in p for c in _leaves(n)
            if c.kind in ("app", "webclip") and not (avoid and (c.id in avoid or (c.bundle_id or "") in avoid))]
    top = sorted((a for a in apps if a[0] > 0), key=lambda a: -a[0])[:room]
    out: list[str] = []
    for _, app, holder in top:
        if holder.kind != "folder":
            continue
        where, i = lay.locate(holder.id)
        lay.move(app.id, f"page:{start + next(k for k, p in enumerate(pages) if p is where) + 1}", i)
        out.append(app.name)
    for n in [x for p in pages for x in p if x.kind == "folder"]:
        left = _leaves(n)
        if len(left) <= 1:
            lay.dissolve_folder(n.id)
        else:
            lay.refold(n, left)
    return out


# ---- used a lot, but not on the Home Screen ------------------------------------------------

def library_usage(lay: Layout, opens: dict[str, int]) -> dict[str, Any]:
    """Apps that are only in the App Library and have recorded use, most-used first. An app is
    used "a lot" when it is opened at least as often as the typical app on the Home Screen:
    the median of the dock's and pages' apps (folders' too) that have any use. Changes nothing.
    Returns {"bar": that median, "apps": [(node, opens, a_lot)]}."""
    if lay.library is None:
        return {"bar": 0, "apps": []}
    on = sorted(opens.get(c.bundle_id or c.id, 0) for n in [*lay.dock, *(x for p in lay.pages for x in p)]
                for c in _leaves(n) if c.kind in ("app", "webclip") and opens.get(c.bundle_id or c.id, 0) > 0)
    bar = max(on[len(on) // 2] if on else 1, 1)
    apps = sorted(((n, opens.get(n.bundle_id or n.id, 0)) for n in lay.library), key=lambda x: -x[1])
    return {"bar": bar, "apps": [(n, c, c >= bar) for n, c in apps if c > 0]}


def bring_back(lay: Layout, opens: dict[str, int], ids: list[str] | None = None,
               keep_first_page: bool = True) -> dict[str, Any]:
    """Put apps from the App Library onto the Home Screen: `ids`, or with none given the ones
    used a lot (see library_usage). Most-used first, each goes on the earliest page with a free
    spot (after page 1 when keep_first_page), and a new last page is added when there is none.
    Nothing already on the Home Screen moves. Run optimize afterwards to rank them into place."""
    if lay.library is None:
        raise LayoutError("this device interface doesn't expose the App Library")
    in_lib = {n.id: n for n in lay.library}
    if ids is None:
        ids = [n.id for n, _, a_lot in library_usage(lay, opens)["apps"] if a_lot]
    missing = [i for i in ids if i not in in_lib]
    if missing:
        raise LayoutError(f"not in the App Library: {', '.join(missing)}")
    start = 1 if keep_first_page and lay.pages else 0
    before = swipes(lay, opens)
    brought: list[dict[str, Any]] = []
    for i in sorted(dict.fromkeys(ids), key=lambda i: -opens.get(in_lib[i].bundle_id or i, 0)):
        k = next((k for k in range(start, len(lay.pages))
                  if sum(n.slots for n in lay.pages[k]) + in_lib[i].slots <= lay.page_slots
                  and not lay.place(lay.pages[k] + [in_lib[i]])[1]), None)
        if k is None:
            lay.pages.append([])
            k = len(lay.pages) - 1
        lay.move(i, f"page:{k + 1}")
        brought.append({"id": i, "name": in_lib[i].name, "page": k + 1, "opens": opens.get(in_lib[i].bundle_id or i, 0)})
    return {"brought_back": brought, "swipes_before": before, "swipes_after": swipes(lay, opens), "pages": len(lay.pages)}


def total_efficiency(lay: Layout, opens: dict[str, int], unused: str = "keep", fill_dock: bool = False,
                     keep_first_page: bool = False, keep: list[str] | None = None, threshold: int = 0,
                     counts: dict[str, int] | None = None, free_folders: bool = False,
                     reach: str | None = None, count_with: dict[str, int] | None = None,
                     bring: list[str] | None = None, *, avoid: set[str] | None = None,
                     top_free: bool = False) -> dict[str, Any]:
    """Rebuild the pages for the fewest swipes. The most-opened apps and folders fill page 1,
    then page 2, and so on, so half-empty pages merge and pages that empty out are removed; a
    page is added only when the icons don't fit. Widgets stay on their pages. Items pinned in
    place (lay.locked) keep their page and their spot, never go to the App Library or the dock,
    and a pinned folder keeps its apps.

    unused: what to do with apps that were never opened in the usage period.
      "keep"     they go last, on the final pages
      "library"  they leave the Home Screen for the App Library, which removes whole pages
    fill_dock: put the most-opened apps into free dock spots (nothing leaves the dock).
    keep: ids of unused apps or folders that stay on the Home Screen anyway.
    threshold: an app counts as unused when it was used at most this many times (0 = never).
    counts: what threshold is measured in, {bundle id: n}; defaults to opens (see measure()).
    free_folders: take the most-opened apps out of their folders, saving the tap to open one.
    reach: 'left', 'right' or 'either': on each page the most-used icons go where a thumb lands.
    bring: ids of apps in the App Library to put on the Home Screen, ranked in with the rest.
    avoid: ids of "pull" apps: kept off page 1 and out of the dock however much they are used.
    top_free: on pages with room, the empty spots go to the top, out of the thumb's way.
    """
    reach = _reach(reach)
    if unused not in ("keep", "library"):
        raise LayoutError("unused must be 'keep' or 'library'")
    if unused == "library" and lay.library is None:
        raise LayoutError("this device interface doesn't expose the App Library, so unused apps can't go there")
    est = opens if count_with is None else count_with    # opens may be a ranking, see opens_when
    before, pages_before, taps_before = swipes(lay, est), len(lay.pages), folder_taps(lay, est)
    start = 1 if keep_first_page and lay.pages else 0
    held = lay.hold(start)          # pinned items step aside, and come back exactly where they were
    shaped = _shapes(lay, lay.pages[start:], {k - start: v for k, v in held["over"].items()})
    brought: list[str] = []
    if bring:
        if lay.library is None:
            raise LayoutError("this device interface doesn't expose the App Library")
        in_lib = {n.id: n for n in lay.library}
        missing = [i for i in bring if i not in in_lib]
        if missing:
            raise LayoutError(f"not in the App Library: {', '.join(missing)}")
        lay.pages.append([])                 # a page of their own; the rebuild below ranks them in
        for i in dict.fromkeys(bring):
            brought.append(in_lib[i].name)
            lay.move(i, f"page:{len(lay.pages)}")
    freed = free_top_apps(lay, opens, start, avoid) if free_folders else []
    _sort_folders(lay, opens)
    for h in held["items"]:          # a pinned folder still gets its most-used apps on its first page
        if h["node"].kind == "folder":
            lay.refold(h["node"], sorted(_leaves(h["node"]), key=lambda c: -opens.get(c.bundle_id or c.id, 0)))
    lay.unpin_pages(start)
    pages = lay.pages[start:]
    ranked = sorted((x for p in pages for x in p if x.kind != "widget"), key=lambda n: -_score(n, opens))

    docked = 0
    if fill_dock:
        for n in [x for x in ranked if x.kind in ("app", "webclip") and _score(x, opens) > 0
                  and not (avoid and (x.id in avoid or (x.bundle_id or "") in avoid))]:
            if len(lay.dock) >= lay.dock_slots:
                break
            ranked.remove(n)
            lay.dock.append(n)
            docked += 1

    to_library: list[Node] = []
    if unused == "library":
        idle = _idle(lay, pages, ranked, opens, set(keep or []), threshold, counts, shaped)
        for n in idle:
            ranked.remove(n)
            to_library.extend(_leaves(n))
            if n.kind == "folder":
                del lay.nodes[n.id]
        lay.library.extend(to_library)

    if avoid and start == 0:
        from .strategies import tools_first
        room = (sum(1 for x in shaped[0] if x is None) if 0 in shaped
                else lay.page_slots - sum(x.slots for x in (pages[0] if pages else []) if x.kind == "widget"))
        ranked = tools_first(ranked, room, avoid)
    lay.pages = lay.pages[:start] + _refill(lay, pages, ranked, keep_sizes=False, shaped=shaped)
    if not lay.pages:
        lay.pages = [[]]
    lay.release(held)
    lay.tidy_pins()
    _finish(lay, opens, reach, start, top_free)
    return {"swipes_before": before, "swipes_after": swipes(lay, est),
            "pages_before": pages_before, "pages_after": len(lay.pages),
            "folder_taps_before": taps_before, "folder_taps_after": folder_taps(lay, est),
            "to_app_library": [n.name for n in to_library], "added_to_dock": docked,
            "taken_out_of_folders": freed, "brought_back": brought}
