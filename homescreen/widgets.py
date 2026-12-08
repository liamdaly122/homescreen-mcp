"""Widget ideas: which widgets earn their space, and which would be worth adding.

Homescreen can move the widgets a device already has, but iOS gives a Mac no way to add, remove
or resize one. So this only advises: it looks at the widgets on the Home Screen and at how much
each app is used, and says what it would change. The person then makes the change on the device.

Two things it can't see, and says so rather than guess:
  - which apps offer widgets. That comes from the CATALOG below, a hand-kept list of apps known
    to have Home Screen widgets. An app missing from it may still have one.
  - which of an app's widgets is on screen (Calendar's "Date" or "Up Next", say), or what is
    inside a Smart Stack beyond the apps in it.
"""

from __future__ import annotations

from typing import Any

from .model import Layout, Node, widget_apps

SLOTS = {"small": 4, "medium": 8, "large": 16}

# bundle id -> (name, widget to use, what it shows, sizes it comes in, the size that suits it,
#               glance: True when the widget answers the question you'd open the app for)
CATALOG: dict[str, tuple[str, str, str, tuple[str, ...], str, bool]] = {
    "com.apple.weather": ("Weather", "Forecast", "the temperature now and the hours ahead", ("small", "medium", "large"), "medium", True),
    "com.apple.mobilecal": ("Calendar", "Up Next", "your next events, not only the date", ("small", "medium", "large"), "medium", True),
    "com.apple.reminders": ("Reminders", "List", "what is due, and you can tick things off in it", ("small", "medium", "large"), "medium", True),
    "com.apple.mobilenotes": ("Notes", "Note or Folder", "a pinned note or your latest notes", ("small", "medium", "large"), "small", True),
    "com.apple.Fitness": ("Fitness", "Activity", "your rings for today", ("small", "medium"), "small", True),
    "com.apple.stocks": ("Stocks", "Watchlist", "prices for the symbols you follow", ("small", "medium", "large"), "medium", True),
    "com.apple.Maps": ("Maps", "Maps", "travel time to your next place and nearby search", ("small", "medium"), "small", True),
    "com.apple.news": ("News", "Today", "the top headlines", ("small", "medium", "large"), "medium", True),
    "com.apple.mobileslideshow": ("Photos", "Featured", "a photo from your library", ("small", "medium", "large"), "small", False),
    "com.apple.Music": ("Music", "Recently Played", "what you played last, one tap to resume", ("small", "medium", "large"), "small", False),
    "com.apple.podcasts": ("Podcasts", "Up Next", "the next episode, one tap to play", ("small", "medium", "large"), "small", False),
    "com.apple.findmy": ("Find My", "People or Items", "where the people or things you follow are", ("small", "medium"), "small", True),
    "com.apple.Home": ("Home", "Home", "the state of your lights and locks, with controls", ("small", "medium", "large"), "medium", True),
    "com.apple.mobilemail": ("Mail", "Mailbox", "your newest messages", ("small", "medium", "large"), "medium", True),
    "com.apple.shortcuts": ("Shortcuts", "Shortcut", "your shortcuts, one tap to run", ("small", "medium", "large"), "small", False),
    "com.apple.iBooks": ("Books", "Reading Now", "your current book and today's reading goal", ("small", "medium", "large"), "small", False),
    "com.apple.journal": ("Journal", "Streak", "your writing streak and a prompt", ("small", "medium", "large"), "small", False),
    "com.apple.Health": ("Health", "Medications", "what is due today", ("small", "medium"), "small", True),
    "com.spotify.client": ("Spotify", "Recently Played", "what you played last, one tap to resume", ("small", "medium"), "small", False),
    "com.google.Maps": ("Google Maps", "Traffic or Search", "traffic nearby and one-tap trips to saved places", ("small", "medium"), "small", True),
    "com.google.calendar": ("Google Calendar", "Schedule", "your next events", ("small", "medium", "large"), "medium", True),
    "com.google.Gmail": ("Gmail", "Inbox", "your newest mail, with compose", ("small", "medium"), "medium", True),
    "com.google.GoogleMobile": ("Google", "Search", "a search box with voice and Lens", ("small", "medium"), "medium", False),
    "com.google.photos": ("Google Photos", "Memories", "a photo from your library", ("small", "medium", "large"), "small", False),
    "com.google.ios.youtube": ("YouTube", "Search", "search and shortcuts into the app", ("small", "medium"), "small", False),
    "com.google.chrome.ios": ("Chrome", "Search", "search and shortcuts into the browser", ("small", "medium"), "small", False),
    "com.microsoft.Office.Outlook": ("Outlook", "Calendar or Mail", "your next meetings or newest mail", ("small", "medium", "large"), "medium", True),
    "ph.telegra.Telegraph": ("Telegram", "Chats", "one-tap shortcuts to chosen chats", ("small", "medium"), "small", False),
    "com.reddit.Reddit": ("Reddit", "Feed", "top posts from a community you choose", ("small", "medium", "large"), "medium", True),
    "uk.co.bbc.news": ("BBC News", "Top Stories", "the latest headlines", ("small", "medium", "large"), "medium", True),
    "com.strava.stravaride": ("Strava", "Activity", "your recent activity and weekly totals", ("small", "medium"), "small", True),
    "com.duolingo.DuolingoMobile": ("Duolingo", "Streak", "your streak, as a nudge to keep it", ("small", "medium"), "small", True),
    "com.todoist.ios": ("Todoist", "Tasks", "what is due today", ("small", "medium", "large"), "medium", True),
    "com.culturedcode.ThingsiPhone": ("Things", "List", "today's to-dos", ("small", "medium", "large"), "medium", True),
    "com.flexibits.fantastical2.iphone": ("Fantastical", "Up Next", "your next events", ("small", "medium", "large"), "medium", True),
    "com.revolut.revolut": ("Revolut", "Balance", "your balance and recent spending", ("small", "medium"), "small", True),
    "com.audible.iphone": ("Audible", "Continue Listening", "your current book, one tap to resume", ("small", "medium"), "small", False),
    "com.amazon.Lassen": ("Kindle", "Reading", "your current book", ("small", "medium"), "small", False),
    "fm.overcast.overcast": ("Overcast", "Up Next", "your next episodes", ("small", "medium", "large"), "small", False),
    "com.shazam.Shazam": ("Shazam", "Recent", "one tap to identify a song", ("small", "medium", "large"), "small", False),
    "com.openai.chat": ("ChatGPT", "Ask", "a prompt box straight into a new chat", ("small", "medium"), "medium", False),
    "com.anthropic.claude": ("Claude", "Ask", "a prompt box straight into a new chat", ("small", "medium"), "medium", False),
}

CLOCK = "com.apple.mobiletimer"
CALENDAR = "com.apple.mobilecal"
MAX_IDEAS = 6
HOW = ("To add a widget on the device: touch and hold an empty part of the Home Screen, tap Edit, then Add "
       "Widget. To change which one an existing widget shows, touch and hold it and choose Edit Widget. "
       "Homescreen can then read the device again and arrange around it.")


def _where(lay: Layout) -> dict[str, tuple[int, list[Node]]]:
    """Each top-level widget -> (page number, its page)."""
    return {n.id: (k + 1, page) for k, page in enumerate(lay.pages) for n in page if n.kind == "widget"}


def _review(lay: Layout, n: Node, page: int, opens: dict[str, int] | None, unit: str, days: Any) -> dict[str, Any]:
    apps = [b for b in widget_apps(n.raw) if b]
    size = str(n.raw.get("gridSize", "small")).lower()
    out: dict[str, Any] = {"id": n.id, "name": lay.widget_label(n), "size": size, "slots": n.slots, "page": page,
                           "apps": apps, "stack": len(apps) > 1, "verdict": "keep", "why": ""}
    if out["stack"]:
        out["why"] = "A Smart Stack: several widgets in one spot, which is a good use of space."
        return out
    app = apps[0] if apps else ""
    if app == CLOCK:
        out["verdict"] = "drop"
        out["why"] = ("The time is always in the status bar at the top of the screen. A clock widget only earns its "
                      "space if it shows another city's time.")
    elif app == CALENDAR and size == "small":
        out["verdict"] = "check"
        out["why"] = ("If this shows only the date, it repeats what the Calendar icon already shows. Switch it to "
                      "Up Next (same size) to see your next event, or remove it.")
        out["switch_to"] = "Up Next"
    elif opens is not None and app and app not in CATALOG and not opens.get(app):
        out["verdict"] = "check"
        out["why"] = (f"No recorded use of its app in the last {days} days. A widget can be read without opening the "
                      f"app, so only you know whether you look at it. It takes {n.slots} icon spots.")
    else:
        out["why"] = "Shows something you would otherwise open the app for."
    return out


def suggest(lay: Layout, usage: dict[str, Any] | None = None) -> dict[str, Any]:
    """Advice on widgets. Changes nothing. usage: the loaded usage (or None): with it, ideas are
    ranked by how often each app is opened; without it, by where the app sits (dock, then pages).

    Returns {"current": every widget with a verdict ('keep', 'check' or 'drop') and why,
             "ideas": widgets worth adding, best first, each with the app, the widget to choose,
                      a size, why, and where it could go (in place of a dropped widget when one
                      of the same size is free),
             "stack": ideas that could share one spot as a Smart Stack,
             "freed_slots": icon spots that dropping the 'drop' widgets would free,
             "ranked_by": 'usage' or 'position', "how": how to do it on the device}."""
    from . import usage as use
    ok = bool(usage and usage.get("ok"))
    opens: dict[str, int] | None = usage["opens"] if ok else None
    counts, unit = use.measure(usage) if ok else ({}, "opens")
    days = usage.get("days") if ok else None
    where = _where(lay)
    current = [_review(lay, n, where[n.id][0], opens, unit, days)
               for page in lay.pages for n in page if n.kind == "widget"]
    have = {b for w in current for b in w["apps"]}

    # apps that could have a widget, best first
    seen: dict[str, tuple[int, Node]] = {}
    order = [*lay.dock, *(x for p in lay.pages for x in p), *(lay.library or [])]
    for pos, top in enumerate(order):
        for leaf in ([c for p in top.children for c in p] if top.kind == "folder" else [top]):
            if leaf.kind == "app" and leaf.bundle_id in CATALOG and leaf.bundle_id not in have:
                seen.setdefault(leaf.bundle_id, (pos, leaf))
    if opens is not None:
        # a glance widget replaces opens; a launcher widget only saves the trip to the icon
        ranked = sorted((b for b in seen if opens.get(b, 0) > 0),
                        key=lambda b: -opens[b] * (1.0 if CATALOG[b][5] else 0.5))
    else:
        on_screen = len(lay.dock) + sum(len(p) for p in lay.pages[:1])
        ranked = sorted((b for b in seen if seen[b][0] < on_screen), key=lambda b: seen[b][0])
    ranked = ranked[:MAX_IDEAS]

    ideas: list[dict[str, Any]] = []
    for k, b in enumerate(ranked):
        name, kind, shows, sizes, best, glance = CATALOG[b]
        size = best if k < 2 else "small" if "small" in sizes else best
        n = counts.get(b, 0)
        if opens is None:
            used = f"{name} is on your first screen."
        elif unit == "days":
            used = f"You used {name} on {n} of the last {days} days."
        else:
            used = f"You opened {name} {n} times in the last {days} days."
        gain = ("so many of those opens become a glance." if glance and opens is not None
                else "so you can see it without opening the app." if glance
                else "which saves finding the icon first.")
        ideas.append({"app": b, "name": seen[b][1].name or name, "widget": kind, "shows": shows, "size": size,
                      "sizes": list(sizes), "slots": SLOTS[size], "glance": glance, "count": n if opens is not None else None,
                      "why": f"{used} Its {kind} widget shows {shows}, {gain}", "replaces": None, "page": None, "where": ""})

    # put the best ideas where the widgets to drop are
    free = [w for w in current if w["verdict"] == "drop"]
    for w in free:
        pick = next((i for i in ideas if i["replaces"] is None and w["size"] in i["sizes"]), None)
        if pick:
            pick.update(replaces=w["id"], size=w["size"], slots=SLOTS[w["size"]], page=w["page"],
                        where=f"On page {w['page']}, in place of the {w['name']} widget.")
            w["replace_with"] = pick["name"]
    room = [lay.page_slots - sum(n.slots for n in p) for p in lay.pages]
    for i in ideas:
        if i["replaces"]:
            continue
        k = next((k for k, r in enumerate(room) if r >= i["slots"]), None)
        if k is None:
            i["where"] = f"Needs {i['slots']} free icon spots. No page has that many, so some icons would have to move first."
        else:
            room[k] -= i["slots"]
            i["page"] = k + 1
            i["where"] = f"Page {k + 1} has room for it ({i['slots']} icon spots)."
    loose = [i for i in ideas if not i["replaces"]]
    stack = None
    if len(loose) >= 2:
        by_size: dict[str, list[str]] = {}
        for i in loose:
            by_size.setdefault(i["size"], []).append(i["name"])
        size, names = max(by_size.items(), key=lambda kv: len(kv[1]))
        if len(names) >= 2:
            host = next((i["name"] for i in ideas if i["replaces"] and i["size"] == size), None)
            stack = {"size": size, "names": names, "slots": SLOTS[size], "on": host,
                     "why": f"These are all {size}. Drag one onto another on the device to make a Smart Stack: "
                            f"{len(names)} widgets in the space of one, and you swipe between them."
                            + (f" They could also stack on the {host} widget, which needs no extra room." if host else "")}
            for i in loose:
                if i["size"] == size and i["page"] is None:
                    i["where"] = "No page has room for it on its own. It could share a spot in the Smart Stack below."
    return {"current": current, "ideas": ideas, "stack": stack,
            "freed_slots": sum(w["slots"] for w in free), "ranked_by": "usage" if opens is not None else "position",
            "unit": unit, "days": days, "how": HOW,
            "note": "Which apps offer widgets comes from a built-in list, so an app missing here may still have one. "
                    "Check the widget gallery on the device."}
