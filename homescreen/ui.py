"""The Homescreen app: a local web UI over the same draft, apply and backup engine.

Listens on 127.0.0.1 only. Every POST needs the per-launch token embedded in the page, and the
Host header must be local, so other sites open in the browser can't drive it.
"""

from __future__ import annotations

import asyncio
import os
import sys
import subprocess
import base64
import secrets
import threading
import webbrowser
from pathlib import Path
from typing import Any, Callable

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import __version__, organize, strategies, updates, usage
from . import config
from .config import DATA, session
from .model import Layout, LayoutError, Node, widget_apps

WEB = Path(__file__).parent / "web"
TOKEN = secrets.token_urlsafe(24)
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
_device_lock = asyncio.Lock()  # one read/apply/restore at a time
_icon_gate = asyncio.Semaphore(4)


# ---- view -----------------------------------------------------------------------------

def _item(n: Node, lay: Layout) -> dict[str, Any]:
    d: dict[str, Any] = {"id": n.id, "name": n.name, "kind": n.kind}
    if n.bundle_id:
        d["icon"] = n.bundle_id
    if n.kind == "widget":
        apps = [b for b in widget_apps(n.raw) if b]
        d["name"] = lay.widget_label(n)
        d["stack"] = len(apps) > 1
        if apps:
            d["icon"] = apps[0]
        d["size"] = str(n.raw.get("gridSize", "small")).lower()
        d["slots"] = n.slots
    if n.kind == "folder":
        d["pages"] = [[_item(c, lay) for c in p] for p in n.children]
    return d


def _page(page: list[Node], lay: Layout) -> list[dict[str, Any]]:
    pos, _ = lay.place(page)
    out = []
    for n in page:
        d = _item(n, lay)
        if n.id in pos:
            d["pos"] = list(pos[n.id])
        if n.id in lay.pins:
            d["pinned"] = True
        if n.id in lay.locked:
            d["locked"] = True
        out.append(d)
    return out


def _usage_view(lay: Layout) -> dict[str, Any] | None:
    u = session().usage
    if u is None:
        return None
    if not u.get("ok"):
        return {"ok": False, "error": u.get("error")}
    opens = u["opens"]
    counts, unit = usage.measure(u)
    src = lay.original()
    return {"ok": True, "days": u["days"], "source": u.get("source", "mac"), "reports": u.get("reports"),
            "background": [lay.nodes[b].name for b in u.get("background", []) if b in lay.nodes],
            "original": usage.swipes(src, opens),
            "now": usage.swipes(lay, opens), "top": usage.top_apps(lay, opens, 12),
            # folder taps: one per open of an app kept in a folder
            "taps_original": usage.folder_taps(src, opens), "taps_now": usage.folder_taps(lay, opens),
            # per app, in a unit that means something: opens (Screen Time) or days seen (device)
            "potential": session().potential(),
            "hours": usage.has_hours(u),      # times of day known (Screen Time only)
            "unit": unit, "counts": {b: c for b, c in counts.items() if c > 0 and b in lay.nodes},
            "rank": {b: i for i, (b, _) in enumerate(sorted(opens.items(), key=lambda kv: -kv[1]), 1) if b in lay.nodes}}


def before_view() -> dict[str, Any]:
    """The layout as it is on the device, for the side-by-side preview."""
    lay = session().require().original()
    return {"dock": [_item(n, lay) for n in lay.dock], "pages": [_page(p, lay) for p in lay.pages],
            "library": None if lay.library is None else len(lay.library)}


def view() -> dict[str, Any]:
    s = session()
    if s.layout is None:
        return {"loaded": False, "source": s.source.name, "device_id": config.current_device(),
                "version": __version__, "settings": s.settings()}
    lay = s.layout
    lay.locked = s.locked_ids(lay)
    d = lay.diff()
    moved = {k.rsplit("[", 1)[-1].rstrip("]") for k in d["moves"]}
    return {
        "loaded": True,
        "source": s.source.name,
        "device_id": s.device_id,
        "device": s.info,
        "support": s.support(),
        "dock": [_item(n, lay) for n in lay.dock],
        "pages": [_page(p, lay) for p in lay.pages],
        "library": None if lay.library is None else [_item(n, lay) for n in lay.library],
        "bank": [_item(n, lay) for n in lay.bank],
        "usage": _usage_view(lay),
        "moved": sorted(moved),
        "diff": {k: d[k] for k in ("items_moved", "to_app_library", "pages_before", "pages_after",
                                   "problems", "apply_token", "gaps_changed")},
        "moves": d["moves"],
        "history": s.history(),
        "gaps": {"readable": s.gaps_readable, "count": len(lay.pins), "changed": d["gaps_changed"]},
        "slots": {"page": lay.page_slots, "dock": lay.dock_slots},
        "grid": lay.grid.to_dict(),
        "version": __version__,
        "settings": s.settings(),
        "protected": len(s.protected()),
        "locked": len(lay.locked),
        "saved_layouts": len(s.saved_layouts()),
        "nudge": s.nudge(),
        "usage_auto": s.usage_source(),
        "stability": strategies.stability(lay),     # how much of page 1 and the dock the draft moves
        "gaps_ok": s.gaps_ok(),
    }


# ---- operations -------------------------------------------------------------------------

def _ops() -> dict[str, Callable[..., Callable[[Layout], Any]]]:
    return {
        "place_many": lambda ids, target: lambda lay: lay.place_many(ids, target),
        "move": lambda id, target, index=None, before=None: lambda lay: lay.move(id, target, index, before),
        "move_many": lambda ids, target, before=None: lambda lay: [lay.move(i, target, None, before) for i in ids],
        "swap": lambda a, b: lambda lay: lay.swap(a, b),
        "pin": lambda id, page, cell: lambda lay: lay.pin(id, page, cell),
        "unpin": lambda ids: lambda lay: [lay.unpin(i) for i in ids],
        "create_folder": lambda name, ids, target, index=None: lambda lay: lay.create_folder(name, ids, target, index),
        "rename_folder": lambda id, name: lambda lay: lay.rename_folder(id, name),
        "dissolve_folder": lambda id: lambda lay: lay.dissolve_folder(id),
        "delete_folder": lambda id, to="page": lambda lay: lay.delete_folder(id, to),
        "insert_page": lambda page: lambda lay: lay.insert_page(page),
        "move_page": lambda page, to: lambda lay: lay.move_page(page, to),
        "delete_page": lambda page: lambda lay: lay.delete_page(page),
        "remove_empty": lambda: lambda lay: lay.drop_empty(),
        "sort_alpha": lambda keep_first_page=True: lambda lay: organize.alphabetical(lay, keep_first_page),
        "sort_folders": lambda: lambda lay: organize.sort_folder_contents(lay),
        "file_into_folders": lambda groups, keep_first_page=True, compact=False:
            lambda lay: organize.into_folders(lay, groups, keep_first_page, compact=compact),
    }


async def _json(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        body = {}
    return body if isinstance(body, dict) else {}


def _guard(request: Request) -> Response | None:
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
    if host not in LOCAL_HOSTS:
        return JSONResponse({"error": "bad host"}, status_code=403)
    if request.method == "POST" and request.headers.get("x-token") != TOKEN:
        return JSONResponse({"error": "bad token"}, status_code=403)
    return None


def _err(e: Exception, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": str(e), "view": view()}, status_code=status)


async def index(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    stamp = str(int(max(f.stat().st_mtime for f in WEB.iterdir())))  # fresh assets after an update
    html = ((WEB / "index.html").read_text().replace("__TOKEN__", TOKEN)
            .replace("/static/app.css", f"/static/app.css?v={stamp}").replace("/static/app.js", f"/static/app.js?v={stamp}")
            .replace("/static/tour.js", f"/static/tour.js?v={stamp}"))
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


async def get_state(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    return JSONResponse(view())


async def _ensure_usage(s: Any) -> dict[str, int]:
    """Usage already loaded, else the device's own reports, else Screen Time on this Mac."""
    if s.usage is None or not s.usage.get("ok"):
        try:
            async with _device_lock:
                await s.load_device_usage()
        except Exception:
            s.usage = None
        if not (s.usage or {}).get("ok"):
            await asyncio.to_thread(s.load_usage)
    if not s.usage.get("ok"):
        raise LayoutError(s.usage.get("error", "no usage data"))
    return s.usage["opens"]


async def _ensure_hours(s: Any) -> dict[str, Any]:
    """Usage with times of day. Only Screen Time on this Mac has them, so it is read when the
    usage in hand came from the device; if it can't be, the usage in hand is kept."""
    if not usage.has_hours(s.usage):
        had = s.usage
        await asyncio.to_thread(s.load_usage)
        if not usage.has_hours(s.usage):
            why = (s.usage or {}).get("error") if not (s.usage or {}).get("ok") else None
            s.usage = had if (had or {}).get("ok") else s.usage
            raise LayoutError(why or "Screen Time on this Mac has no times of day that could be read, "
                              "so usage can't be split by time.")
    return s.usage


def apptypes_verbs() -> dict[str, str]:
    from .apptypes import VERBS
    return dict(VERBS)


async def _style(s: Any, args: dict[str, Any]) -> tuple[set[str] | None, bool, str]:
    """The layout preferences an arranger follows: pull apps to keep off page 1 (when "tools
    first" is on), whether empty spots go to the top, and thumb reach. Each comes from the
    request when it says, else from the saved setting."""
    st = s.settings()
    tools = args.get("tools_first", st.get("tools_first", False))
    top = bool(args.get("top_free", st.get("top_free", False))) and s.gaps_ok()
    return (await s.pull() if tools else None), top, args.get("reach", st.get("reach", "off"))


async def post_plan(request: Request) -> Response:
    """What an Organize action would do, for the person to check and edit first. Changes nothing.
    kind 'unused': the apps Total Efficiency would send to the App Library.
    kind 'types' / 'categories': the folders grouping would make, {name: [items]}."""
    if (bad := _guard(request)):
        return bad
    body = await _json(request)
    kind, keep = body.get("kind"), bool(body.get("keep_first_page", True))
    s = session()
    try:
        lay = s.require()
        if kind == "unused":
            opens = await _ensure_usage(s)
            counts, unit = usage.measure(s.usage)
            items = usage.unused_items(lay, opens, keep, int(body.get("threshold", 0)), counts, s.protected())
            out = []
            for n in items:
                d = _item(n, lay)
                d["count"] = sum(counts.get(c.bundle_id or c.id, 0) for c in usage._leaves(n))
                out.append(d)
            return JSONResponse({"items": out, "unit": unit, "days": s.usage.get("days"),
                                 "protected": len(s.protected()), "view": view()})
        if kind == "advice":         # a check-up against published advice; changes nothing
            from . import advice
            try:
                await _ensure_usage(s)
            except LayoutError:
                pass
            lay.locked = s.locked_ids(lay)
            return JSONResponse({**advice.review(lay, s.usage, await s.pull(), s.settings(), s.potential(),
                                                 s.gaps_ok(), s.protected()), "view": view()})
        if kind == "pull":           # every app on the Home Screen, and whether it counts as a pull app
            types = await s.app_types()
            marks, pull = s.pull_marks(), await s.pull()
            seen: set[str] = set()
            out = []
            for top in [*lay.dock, *(x for p in lay.pages for x in p)]:
                for n in ([c for p in top.children for c in p] if top.kind == "folder" else [top]):
                    if n.kind == "app" and n.id not in seen:
                        seen.add(n.id)
                        out.append({**_item(n, lay), "type": types.get(n.id, ""), "pull": n.id in pull,
                                    "marked": n.id in marks})
            out.sort(key=lambda d: (not d["pull"], d["name"].lower()))
            return JSONResponse({"items": out, "types": sorted(strategies.PULL_TYPES)})
        if kind == "widgets":        # advice only: which widgets earn their space, and which to add
            from . import widgets
            try:
                await _ensure_usage(s)
            except LayoutError:
                pass                     # no usage: ideas are ranked by where apps sit instead
            return JSONResponse({**widgets.suggest(lay, s.usage), "view": view()})
        if kind == "library":        # apps only in the App Library that get used
            opens = await _ensure_usage(s)
            counts, unit = usage.measure(s.usage)
            found = usage.library_usage(lay, opens)
            out = []
            for n, _, a_lot in found["apps"]:
                d = _item(n, lay)
                d["count"], d["a_lot"] = counts.get(n.bundle_id or n.id, 0), a_lot
                out.append(d)
            return JSONResponse({"items": out, "unit": unit, "days": s.usage.get("days"),
                                 "has_library": lay.library is not None, "view": view()})
        if kind == "focus":          # how use splits across the week, and which apps go where
            await _ensure_hours(s)
            start = 1 if keep and lay.pages else 0
            groups = usage.focus_groups(lay, s.usage, start, body.get("work"))
            return JSONResponse({**usage.time_profile(lay, s.usage, body.get("work")),
                                 "groups": {k: [_item(n, lay) for n in v] for k, v in groups.items()}})
        if kind == "types":
            async with _device_lock:
                types = await s.app_types()
            groups = organize.type_groups(lay, types, keep)
        elif kind == "categories":
            ids = [n.id for p in lay.pages for n in p if n.kind == "app"]
            cats = await asyncio.to_thread(organize.fetch_categories, ids, DATA / "categories.json")
            groups = organize.category_groups(lay, cats, keep)
        else:
            raise LayoutError(f"unknown plan {kind!r}")
        start = 1 if keep and lay.pages else 0
        filed = {i for ids in groups.values() for i in ids}
        loose = [n for p in lay.pages[start:] for n in p
                 if n.kind == "app" and n.id not in filed and n.id not in lay.locked]
        from .apptypes import TYPES
        return JSONResponse({
            "groups": [{"name": name, "items": [_item(lay.nodes[i], lay) for i in ids]} for name, ids in groups.items()],
            "loose": [_item(n, lay) for n in loose],
            "existing": sorted(n.name for p in lay.pages for n in p if n.kind == "folder"),
            "types": TYPES,
            "verbs": apptypes_verbs() if kind == "types" else None,
            "remembered": {k: len(v) for k, v in s.type_memory().items()} if kind == "types" else None})
    except (LayoutError, TypeError, ValueError, KeyError) as e:
        return _err(e)
    except OSError as e:
        return _err(e, 502)


async def get_trends(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    return JSONResponse(session().trends())


async def post_cleanup(request: Request) -> Response:
    """Apps with no recorded use and the storage they take. Reads only."""
    if (bad := _guard(request)):
        return bad
    s = session()
    try:
        s.require()
        await _ensure_usage(s)
        async with _device_lock:
            return JSONResponse({**await s.cleanup(), "view": view()})
    except LayoutError as e:
        return _err(e)
    except Exception as e:
        return _err(RuntimeError(f"couldn't read the apps: {e}"), 502)


async def wifi(request: Request) -> Response:
    """GET: is Wi-Fi connection on for this device, and how is it connected now. POST {on}:
    switch it. Needs the device connected (by cable the first time)."""
    if (bad := _guard(request)):
        return bad
    src = session().source
    if not hasattr(src, "wifi"):
        return JSONResponse({"supported": False})
    try:
        async with _device_lock:
            if request.method == "POST":
                _names.clear()
                return JSONResponse(await src.set_wifi(bool((await _json(request)).get("on"))))
            return JSONResponse(await src.wifi())
    except Exception as e:
        src._lockdown = None
        return _err(RuntimeError(f"couldn't reach the device: {e}"), 502)


async def get_layouts(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    s = session()
    return JSONResponse({"layouts": s.saved_layouts() if s.device_id else [],
                         "others": s.other_devices() if s.device_id else []})


_update: dict[str, Any] | None = None  # the last answer, so a launch asks GitHub at most once


async def get_update(request: Request) -> Response:
    """Ask GitHub for the latest release. Only called when the person clicks "Check for
    updates", or at launch if they turned automatic checks on."""
    global _update
    if (bad := _guard(request)):
        return bad
    if _update is None or request.query_params.get("fresh") or _update.get("error"):
        _update = await asyncio.to_thread(updates.check)
    from . import selfupdate
    return JSONResponse({**_update, "install": selfupdate.can_install(), "waiting": _waiting_update()})


_staged_here = False     # an update staged by this run of the app, with its swap script waiting


def _waiting_update() -> str | None:
    """The version waiting to install when the app quits. Only one staged by this run counts: a
    leftover from a run that never finished (a restart of the Mac, say) has no script behind it."""
    from . import selfupdate
    return selfupdate.waiting(DATA) if _staged_here else None


async def post_install_update(request: Request) -> Response:
    """Download the newer release, check it, and swap it in once the app has quit. Only for the
    Mac app, and only when the person clicks Install. The address comes from the update check
    this server made itself, never from the page."""
    if (bad := _guard(request)):
        return bad
    from . import selfupdate
    body = await _json(request)
    mode = "quit" if body.get("mode") == "quit" else "now"
    pid = int(os.environ.get("HOMESCREEN_PARENT_PID") or 0)

    def quit_app() -> None:          # the script that swaps the app in is waiting for this
        import signal
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

    global _staged_here
    ready = _waiting_update()
    if ready and mode == "now":      # already downloaded and checked: just restart into it
        try:
            selfupdate.restart_now(DATA)
        except selfupdate.UpdateError as e:
            return _err(LayoutError(str(e)))
        if pid > 1:
            asyncio.get_running_loop().call_later(1.0, quit_app)
        return JSONResponse({"ok": True, "version": ready, "mode": "now"})
    rel = _update or {}
    if not rel.get("newer") or not rel.get("dmg"):
        return _err(LayoutError("there is no newer version to install; check for updates first"))
    if ready:                        # one update at a time: this one installs first
        return JSONResponse({"ok": True, "version": ready, "mode": "quit"})
    try:
        res = await asyncio.to_thread(selfupdate.install, rel, DATA, mode=mode)
    except selfupdate.UpdateError as e:
        return _err(LayoutError(str(e)))
    except Exception as e:
        return _err(RuntimeError(f"the update couldn't be installed: {e}"), 502)
    pid = res["pid"]
    if mode == "quit":
        _staged_here = True
    else:
        asyncio.get_running_loop().call_later(1.0, quit_app)
    return JSONResponse({"ok": True, "version": res["version"], "mode": mode})


async def post_open_release(request: Request) -> Response:
    """Open the release page in the default browser (a fixed address, never one from the page)."""
    if (bad := _guard(request)):
        return bad
    url = (_update or {}).get("url") or updates.RELEASES
    if not str(url).startswith(f"https://github.com/{updates.REPO}/"):
        url = updates.RELEASES
    webbrowser.open(url)
    return JSONResponse({"ok": True})


async def get_before(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    try:
        return JSONResponse(before_view())
    except LayoutError as e:
        return _err(e)


async def post_op(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    body = await _json(request)
    name, args = body.get("op"), body.get("args") or {}
    s = session()
    try:
        if name == "undo":
            s.undo()
        elif name == "redo":
            s.redo()
        elif name == "reset":
            s.reset()
        elif name == "sort_color":
            colors = await s.icon_colors()
            s.edit(lambda lay: organize.by_color(lay, colors, args.get("keep_first_page", True)))
        elif name == "load_usage":
            if args.get("source") == "device":
                async with _device_lock:
                    await s.load_device_usage()
            else:
                await asyncio.to_thread(s.load_usage, int(args.get("days", 30)))
        elif name in ("optimize_usage", "total_efficiency"):
            opens = await _ensure_usage(s)
            avoid, top_free, reach = await _style(s, args)    # as set in the menu, unless the request says
            when = args.get("when")              # part of the week to rank by; the menu's choice by default
            if when is None:
                when = s.settings().get("when", "all") if usage.has_hours(s.usage) else "all"
            rank = usage.opens_when(s.usage, when, args.get("work"))
            real = None if rank is opens else opens
            if name == "optimize_usage":
                s.edit(lambda lay: usage.optimize(lay, rank, args.get("keep_first_page", False), reach, real,
                                                  avoid=avoid, top_free=top_free))
            else:
                counts, _ = usage.measure(s.usage)
                keep_ids = list(args.get("keep") or []) + s.protected()
                s.edit(lambda lay: usage.total_efficiency(
                    lay, rank, args.get("unused", "keep"), bool(args.get("fill_dock")),
                    args.get("keep_first_page", False), keep_ids, int(args.get("threshold", 0)), counts,
                    bool(args.get("free_folders")), reach, real, [str(i) for i in args.get("bring") or []],
                    avoid=avoid, top_free=top_free))
        elif name in ("one_page", "folder_page", "themed_rows", "clear_first_page", "fill_from_bottom"):
            avoid, top_free, reach = await _style(s, args)
            hand = None if reach in (None, "", "off") else reach
            if name == "fill_from_bottom":
                if not s.gaps_ok():
                    raise LayoutError("this iOS version has no gaps, so icons can't be kept off the top rows")
                start = 1 if args.get("keep_first_page") else 0

                def run(lay: Layout) -> dict[str, Any]:
                    n = strategies.fill_from_bottom(lay, start, hand)
                    if hand and s.usage and s.usage.get("ok"):
                        usage.by_reach(lay, s.usage["opens"], hand, start, gaps=True)
                    return {"pages_changed": n}
                report = s.edit(run)
            elif name == "themed_rows":
                if not s.gaps_ok():
                    raise LayoutError("this iOS version has no gaps, so rows can't be kept apart")
                async with _device_lock:
                    types = await s.app_types()
                opens = s.usage["opens"] if s.usage and s.usage.get("ok") else None
                report = s.edit(lambda lay: strategies.themed_rows(lay, types, opens, bool(args.get("keep_first_page", True))))
            elif name == "clear_first_page":
                pull = await s.pull()
                opens = s.usage["opens"] if s.usage and s.usage.get("ok") else {}
                report = s.edit(lambda lay: strategies.clear_first_page(lay, opens, pull))
            else:
                opens = await _ensure_usage(s)
                if name == "one_page":
                    count = args.get("count")

                    def run(lay: Layout) -> dict[str, Any]:
                        r = strategies.one_page(lay, opens, int(count) if count else None, s.protected(), avoid)
                        usage._finish(lay, opens, hand, 0, top_free)
                        return r
                else:
                    async with _device_lock:
                        types = await s.app_types()
                    verbs = bool(args.get("verbs", s.settings().get("verb_folders", False)))

                    def groups(lay: Layout) -> dict[str, list[str]]:
                        g = organize.type_groups(lay, types, True)
                        if verbs:
                            from .apptypes import by_verb
                            g = by_verb(g)
                        return g

                    def run(lay: Layout) -> dict[str, Any]:
                        r = strategies.folder_page(lay, opens, groups, avoid)
                        usage._finish(lay, opens, hand, 0, top_free)
                        return r
                report = s.edit(run)
            return JSONResponse({**view(), "report": report})
        elif name == "mark_pull":            # say which apps are (or aren't) built to pull you in
            on = args.get("on")
            s.mark_pull([str(i) for i in args.get("ids") or []], None if on is None else bool(on))
        elif name == "bring_back":
            opens = await _ensure_usage(s)
            ids = args.get("ids")
            report = s.edit(lambda lay: usage.bring_back(lay, opens, None if ids is None else [str(i) for i in ids],
                                                         bool(args.get("keep_first_page", True))))
            return JSONResponse({**view(), "report": report})
        elif name == "focus_pages":
            await _ensure_hours(s)
            reach = args.get("reach", s.settings().get("reach", "off"))
            report = s.edit(lambda lay: usage.focus_pages(lay, s.usage, bool(args.get("keep_first_page")),
                                                          args.get("work"), reach))
            return JSONResponse({**view(), "report": report})
        elif name == "copy_layout":
            report = s.copy_layout(str(args.get("device", "")), str(args.get("name") or "") or None)
            return JSONResponse({**view(), "report": report})
        elif name == "save_layout":
            s.save_layout(str(args.get("name", "")))
        elif name == "load_layout":
            report = s.load_layout(str(args.get("name", "")))
            return JSONResponse({**view(), "report": report})
        elif name == "export_layout":
            out = s.export_layout(str(args.get("name", "")))
            if sys.platform == "darwin":       # show the file in Finder
                subprocess.Popen(["open", "-R", out["path"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return JSONResponse({**view(), "exported": out})
        elif name == "import_layout":
            try:
                data = base64.b64decode(str(args.get("data", "")), validate=True)
            except Exception:
                raise LayoutError("that isn't a Homescreen layout file") from None
            return JSONResponse({**view(), "imported": s.import_layout(data)} | {"saved_layouts": len(s.saved_layouts())})
        elif name == "snooze_nudge":
            s.snooze_nudge(int(args.get("days", 7)))
        elif name == "delete_layout":
            s.delete_layout(str(args.get("name", "")))
        elif name == "remember_types":
            s.remember_types(args.get("apps"), args.get("names"), bool(args.get("forget")))
        elif name == "protect":
            s.protect([str(i) for i in args.get("ids") or []], bool(args.get("on", True)))
        elif name == "clear_protected":
            s.protect(s.protected(), False)
        elif name == "lock":                 # pin in place, or let it move again
            s.lock([str(i) for i in args.get("ids") or []], bool(args.get("on", True)))
        elif name == "unlock_all":
            s.unlock_all()
        elif name == "set_setting":
            key, value = args.get("key"), args.get("value")
            if key in ("auto_update_check", "auto_update", "tour_done", "nudge", "top_free", "tools_first", "verb_folders"):
                s.set_setting(key, bool(value))
            elif key == "reach":         # which hand holds the phone, for thumb reach
                if value not in ("off", "left", "right", "either"):
                    raise LayoutError("thumb reach must be off, left, right or either")
                s.set_setting(key, value)
            elif key == "when":          # part of the week Optimize and Total Efficiency rank by
                if value not in ("all", *usage.SLOTS):
                    raise LayoutError("when must be all, work, home or weekend")
                s.set_setting(key, value)
            elif key == "tour_goals":   # what the person said they want from the app, for the tour
                s.set_setting(key, [g for g in ("swipes", "tidy", "hand", "layouts") if g in (value or [])])
            else:
                raise LayoutError("unknown setting")
        elif name == "group_types":
            async with _device_lock:
                types = await s.app_types()
            keep = args.get("keep_first_page", True)
            s.edit(lambda lay: organize.into_folders(lay, organize.type_groups(lay, types, keep), keep, compact=True))
        elif name == "group_categories":
            lay = s.require()
            ids = [n.id for p in lay.pages for n in p if n.kind == "app"]
            cats = await asyncio.to_thread(organize.fetch_categories, ids, DATA / "categories.json")
            keep = args.get("keep_first_page", True)
            s.edit(lambda lay: organize.into_folders(lay, organize.category_groups(lay, cats, keep), keep, compact=True))
        else:
            factory = _ops().get(name)
            if factory is None:
                raise LayoutError(f"unknown operation {name!r}")
            s.edit(factory(**args))
    except (LayoutError, TypeError, ValueError, KeyError) as e:
        return _err(e)
    except OSError as e:
        return _err(e, 502)
    return JSONResponse(view())


async def post_read(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    async with _device_lock:
        try:
            await session().read()
        except Exception as e:
            return _err(RuntimeError(f"couldn't read the device: {e}"), 502)
    return JSONResponse(view())


async def post_apply(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    body = await _json(request)
    async with _device_lock:
        try:
            result = await session().apply(str(body.get("token", "")))
        except LayoutError as e:
            return _err(e)
        except Exception as e:
            return _err(RuntimeError(f"apply failed: {e}"), 502)
    return JSONResponse({"result": result, "view": view()})


_names: dict[str, dict[str, Any]] = {}  # udid -> name/model/version, looked up once per launch


async def _connected() -> dict[str, dict[str, Any]]:
    from pymobiledevice3 import usbmux
    from pymobiledevice3.lockdown import create_using_usbmux
    out: dict[str, dict[str, Any]] = {}
    try:
        devs = await usbmux.list_devices()
    except Exception:
        return out
    for d in sorted(devs, key=lambda d: d.connection_type != "USB"):  # USB first
        if d.serial in out:
            continue
        if d.serial not in _names:
            try:
                v = (await create_using_usbmux(serial=d.serial)).all_values
                _names[d.serial] = {"name": v.get("DeviceName"), "model": v.get("ProductType"),
                                    "version": v.get("ProductVersion"), "class": v.get("DeviceClass")}
            except Exception:
                continue  # locked and never trusted, or gone already
        out[d.serial] = {**_names[d.serial], "connection": "USB" if d.connection_type == "USB" else "Wi-Fi"}
    return out


async def get_devices(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    if not config.switching():
        return JSONResponse({"switching": False, "current": None, "devices": []})
    connected = await _connected()
    known = config.known_devices()
    devices = [{"udid": u, **known.get(u, {}), **c, "connected": True, "draft": u in known} for u, c in connected.items()]
    devices += [{"udid": u, **k, "connected": False, "draft": True} for u, k in known.items() if u not in connected]
    return JSONResponse({"switching": True, "current": config.current_device(), "devices": devices})


async def post_device(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    udid = str((await _json(request)).get("udid", ""))
    if not udid:
        return _err(LayoutError("no device given"))
    async with _device_lock:
        config.select_device(udid)
    return JSONResponse(view())


async def get_backups(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    s = session()
    return JSONResponse({"backups": list(reversed(s.backups())) if s.device_id else []})


async def post_restore(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    body = await _json(request)
    async with _device_lock:
        try:
            result = await session().restore(str(body.get("name", "")))
        except LayoutError as e:
            return _err(e)
        except Exception as e:
            return _err(RuntimeError(f"restore failed: {e}"), 502)
    return JSONResponse({"result": result, "view": view()})


async def get_icon(request: Request) -> Response:
    if (bad := _guard(request)):
        return bad
    bundle = request.query_params.get("id", "")
    async with _icon_gate:
        try:
            png = await session().icon(bundle)
        except Exception:
            png = None
    if not png:
        return Response(status_code=404)
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


app = Starlette(routes=[
    Route("/", index),
    Route("/api/state", get_state),
    Route("/api/before", get_before),
    Route("/api/layouts", get_layouts),
    Route("/api/trends", get_trends),
    Route("/api/cleanup", post_cleanup, methods=["POST"]),
    Route("/api/wifi", wifi, methods=["GET", "POST"]),
    Route("/api/update", get_update),
    Route("/api/open-release", post_open_release, methods=["POST"]),
    Route("/api/update/install", post_install_update, methods=["POST"]),
    Route("/api/op", post_op, methods=["POST"]),
    Route("/api/plan", post_plan, methods=["POST"]),
    Route("/api/read", post_read, methods=["POST"]),
    Route("/api/apply", post_apply, methods=["POST"]),
    Route("/api/devices", get_devices),
    Route("/api/device", post_device, methods=["POST"]),
    Route("/api/backups", get_backups),
    Route("/api/restore", post_restore, methods=["POST"]),
    Route("/icon", get_icon),
    Mount("/static", StaticFiles(directory=WEB), name="static"),
])


def _exit_with_parent(pid: int) -> None:
    """Inside Homescreen.app: stop when the app is gone, even if it crashed."""
    import os
    import time

    def watch() -> None:
        while True:
            time.sleep(1)
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                os._exit(0)
            except PermissionError:
                pass
    threading.Thread(target=watch, daemon=True).start()


def main(port: int = 8765, open_browser: bool = True) -> None:
    import os
    import uvicorn
    config.enable_device_switching()
    if os.environ.get("HOMESCREEN_PARENT_PID", "").isdigit():
        _exit_with_parent(int(os.environ["HOMESCREEN_PARENT_PID"]))
    url = f"http://127.0.0.1:{port}/"
    print(f"Homescreen is running at {url}  (Ctrl-C to stop)")
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
