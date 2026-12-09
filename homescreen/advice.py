"""A check-up of the layout against published advice. It reads the draft and says what it
would change, each point with the reason behind it and the action that would do it. Nothing
here changes anything.

The reasons are of different strengths, and each finding says which kind it is:
  "observed"  from a study of what people do (Hoober's phone-grip observations; Nielsen Norman
              Group on remembering where things are)
  "advice"    a recommendation from people who think about this (the Center for Humane
              Technology), without a study showing how much it helps
  "rule"      a rule of thumb repeated across how-to guides
  "measured"  worked out from your own usage
"""

from __future__ import annotations

from typing import Any

from . import strategies, usage as use
from .model import Layout

TIPS = [
    {"key": "new_apps", "title": "Keep new apps from adding pages",
     "detail": "On the device, open Settings, Home Screen & App Library, and set Newly Downloaded Apps to App Library "
               "Only. New installs then stay out of your layout until you place them.",
     "basis": "rule", "source": "A step most layout guides start with."},
    {"key": "settle", "title": "Then leave it alone for a while",
     "detail": "You find your most-used apps by where they are, without looking. Every rearrangement costs a few days "
               "of reaching for the old spot, so rearrange when your habits have changed, not every week.",
     "basis": "observed", "source": "Nielsen Norman Group on spatial memory in interfaces."},
]


def review(lay: Layout, usage: dict[str, Any] | None = None, pull: set[str] | None = None,
           settings: dict[str, Any] | None = None, potential: dict[str, Any] | None = None,
           gaps_ok: bool = True, keep: list[str] | None = None) -> dict[str, Any]:
    """Findings, most useful first. Each: key, title, detail, basis, source, and `action`: the
    name of what would do it (optimize, total_efficiency, one_page, clear_first_page,
    fill_from_bottom, bring_back, widgets, reach) or None for advice to act on by hand.
    pull: ids of pull apps (see strategies.pull_ids). potential: what Optimize would save
    (Session.potential). gaps_ok: whether this device can be sent gaps."""
    settings = settings or {}
    ok = bool(usage and usage.get("ok"))
    opens: dict[str, int] = usage["opens"] if ok else {}
    days = usage.get("days") if ok else None
    out: list[dict[str, Any]] = []

    def add(key: str, title: str, detail: str, basis: str, source: str, action: str | None) -> None:
        out.append({"key": key, "title": title, "detail": detail, "basis": basis, "source": source, "action": action})

    if potential and potential.get("pct", 0) >= 10 and potential.get("saved", 0) >= 20:
        add("swipes", "Your most-used apps aren't on your earliest pages",
            f"Optimize would save about {potential['saved']:,} swipes over {potential.get('days') or days} days "
            f"({potential['pct']}% fewer), without changing how many pages you have or how full they are.",
            "measured", "From your own usage.", "optimize")

    n_pages = len([p for p in lay.pages if p])
    if n_pages > strategies.MAX_PAGES:
        add("pages", f"You have {n_pages} pages",
            f"Guides suggest {strategies.MAX_PAGES} or fewer: every page past the first is another swipe, and the "
            "App Library already holds everything. Total Efficiency merges half-empty pages and can move apps you "
            "don't use to the App Library. One page goes further and keeps only what you use.",
            "rule", "Repeated across iPhone layout guides.", "total_efficiency")

    if pull:
        front = [n for n in [*lay.dock, *(lay.pages[0] if lay.pages else [])]
                 if n.kind != "widget" and strategies.is_pull(n, pull)]
        if front:
            names = ", ".join(n.name for n in front[:5]) + (f" and {len(front) - 5} more" if len(front) > 5 else "")
            add("pull", f"{len(front)} app{'s' if len(front) != 1 else ''} built to hold your attention "
                        f"{'are' if len(front) != 1 else 'is'} on your first screen",
                f"{names}. The advice is to keep the first page for tools you open on purpose, and put feeds, video, "
                "games and shopping a swipe away or behind search, so opening them is a choice. They stay installed.",
                "advice", "Center for Humane Technology. The evidence that it cuts use is anecdotal.", "clear_first_page")

    first = lay.pages[0] if lay.pages else []
    cells, problems = lay.place(first) if first else ({}, [])
    icons = [n for n in first if n.kind != "widget" and n.id in cells]
    free = lay.grid.slots - sum(n.slots for n in first)
    top_rows = [n for n in icons if cells[n.id][0] < 2]
    hand = settings.get("reach", "off")
    if icons and not problems and free >= lay.grid.cols and top_rows and gaps_ok and not settings.get("top_free"):
        add("top", "Page 1 has room, but its icons sit at the top",
            f"{len(top_rows)} icon{'s' if len(top_rows) != 1 else ''} in the top two rows, the hardest part of the "
            "screen to reach with a thumb, while the bottom rows are empty. Moving the icons down leaves the gap at the top.",
            "observed", "Steven Hoober watched about 1,300 people: 49% used the phone with one hand, and thumbs did "
                        "most of the touching.", "fill_from_bottom")
    if ok and hand == "off" and len(icons) >= lay.grid.cols * 2:
        ranked = sorted(icons, key=lambda n: -strategies._score(n, opens))
        best = [n for n in ranked[:lay.grid.cols] if strategies._score(n, opens) > 0]
        high = [n for n in best if cells[n.id][0] < lay.grid.rows // 2]
        if best and len(high) * 2 >= len(best):
            add("reach", "Your most-used apps are in the top half of page 1",
                f"{', '.join(n.name for n in high[:4])}. Set Favour my thumb to the hand you hold the phone in, and "
                "Optimize puts each page's most-used apps on the bottom rows, on that side.",
                "observed", "Hoober's grip study: of people using one hand, 67% used the right thumb.", "reach")

    if ok and lay.library is not None:
        try:
            idle = use.unused_items(lay, opens, True, 0, use.measure(usage)[0], keep)
        except Exception:
            idle = []
        if len(idle) >= 5:
            add("unused", f"{len(idle)} apps and folders past page 1 have no recorded use",
                f"Nothing recorded in the last {days} days. Total Efficiency can send them to the App Library, where "
                "search still finds them. Nothing is deleted, and you choose which go.",
                "measured", "From your own usage.", "total_efficiency")
        found = use.library_usage(lay, opens)
        lots = [n for n, _, a in found["apps"] if a]
        if lots:
            add("library", f"{len(lots)} app{'s' if len(lots) != 1 else ''} you use a lot "
                           f"{'are' if len(lots) != 1 else 'is'} only in the App Library",
                f"{', '.join(n.name for n in lots[:5])}. You open {'them' if len(lots) != 1 else 'it'} at least as "
                "often as a typical app on your Home Screen.", "measured", "From your own usage.", "bring_back")

    from . import widgets
    w = widgets.suggest(lay, usage if ok else None)
    waste = [x for x in w["current"] if x["verdict"] == "drop"]
    if waste or (w["ideas"] and ok):
        bits = []
        if waste:
            bits.append(f"{', '.join(x['name'] for x in waste)} repeat{'s' if len(waste) == 1 else ''} what the screen already shows")
        if w["ideas"] and ok:
            bits.append(f"{w['ideas'][0]['name']} is the app most worth a widget" if waste
                        else f"{w['ideas'][0]['name']} is the app most worth a widget, going by what you open")
        add("widgets", "Your widgets could work harder", ". ".join(bits) + ". Widgets suit the top of a page: "
            "you read them, you don't reach for them.", "measured", "From your widgets and your usage.", "widgets")

    return {"findings": out, "tips": TIPS, "has_usage": ok,
            "summary": ("Nothing stands out. This layout already follows the advice." if not out
                        else f"{len(out)} thing{'s' if len(out) != 1 else ''} worth a look.")}
