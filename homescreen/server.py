"""Local stdio MCP server. Every edit tool changes the draft only; apply/restore write the device."""

from __future__ import annotations

import os
from typing import Any, Callable

from mcp.server.mcpserver import Image, MCPServer

from . import organize, preview, usage
from .config import DATA, session
from .model import Layout, LayoutError

ALLOW_APPLY = os.environ.get("HOMESCREEN_ALLOW_APPLY") == "1"

INSTRUCTIONS = """Arrange an iPhone or iPad Home Screen. Workflow: read_phone -> show_layout -> edit the
draft (arrange / move / create_folder / sort_* / group_by_type / optimize_by_usage /
total_efficiency ...) -> diff -> render_preview -> apply only when the user explicitly asks.
Every edit is one undo step (undo / redo).
Item ids: apps use their bundle id; folders and widgets use folder:N / widget:N.
Targets: 'dock', 'library', 'bank' (a holding tray; empty it before applying), 'page:N'
(1-based; N = last+1 makes a new page), 'folder:<id>[:N]'.
To take an app off the Home Screen, move it to 'library' (App Library only). Leaving it out
does NOT work: iOS puts it back. The grid comes from the device: read_phone and device_info
return it (cols, rows, dock size, apps per folder page). An iPhone has 6 rows x 4 columns (24
slots), a dock of 4 and 9 apps per folder page; iPads are larger. iPhone widgets take small=2x2,
medium=4x2, large=4x4. place_at puts an item in an exact spot, leaving gaps; any move drops
that. iOS doesn't report gaps made on the device over USB, so those close on apply. Leave page 1
and the dock alone unless asked: they are muscle memory. Usage: optimize_by_usage keeps the
pages and reorders apps for fewer swipes; total_efficiency rebuilds the pages (merges, removes,
adds; threshold, free_folders, protect_apps). Layouts: save_layout, load_layout, list_layouts, export_layout, import_layout, delete_layout;
other_devices and copy_layout_from_device arrange this device like another of the user's devices.
layout_advice is a check-up against published advice, with the action for each finding; start
there when asked how to arrange a phone. Whole-layout styles: one_page (most-used on one page, the
rest in the App Library), folder_page (loose daily apps, then a page of folders), themed_rows (a row
per type, no folders). tools_first moves pull apps (pull_apps) off page 1. The optimizers take
top_free (empty spots at the top) and tools_first. Tell the user what moves: people find their
most-used apps by position, so a big reshuffle costs them a few days of reaching for the old spot.
widget_ideas says which widgets waste space and which would be worth adding (advice only:
widgets can't be added from a Mac). used_but_not_on_home_screen lists well-used apps that are only in the App Library;
bring_back_from_library puts them on a page. time_of_day shows how use splits into work hours, mornings and evenings, and weekends (Screen Time
only); the optimizers take when='work'|'home'|'weekend' to rank by one part, and focus_pages builds
pages per part of the week for the user to attach to Focus modes in Settings.
usage_trends, optimize_check and cleanup_suggestions only report.
move_many moves several items in one step. "Most-used apps on page one" = optimize_by_usage (or
total_efficiency to rebuild the pages). "Daily apps on page one, the rest in folders" =
optimize_by_usage, then group_by_type with keep_first_page=True. A-Z = sort_alphabetically.
Both take thumb='left'|'right'|'either' to put each page's most-used icons on the bottom rows, on
the side of the hand that holds the phone. pin_in_place keeps chosen apps or folders exactly where they are through every arranger; use it when
the user says an app must stay put. set_app_type corrects an app's type for good. Folders: create_folder, rename_folder, delete_folder, group_by_type. To sort by color,
call icon_colors first; get_icons only for the few you can't judge."""

mcp = MCPServer("homescreen", instructions=INSTRUCTIONS)


def _edit(fn: Callable[[Layout], Any]) -> dict[str, Any]:
    """Run an edit as one undoable step; on error nothing changes."""
    s = session()
    try:
        out = s.edit(fn)
    except LayoutError as e:
        return {"ok": False, "error": str(e)}
    res: dict[str, Any] = {"ok": True, "problems": s.require().validate()}
    if isinstance(out, dict):
        res.update(out)
    elif out is not None:
        res["result"] = out
    return res


@mcp.tool()
async def read_phone() -> dict[str, Any]:
    """Read the Home Screen from the connected iPhone or iPad and start a fresh draft from it.
    Discards any unapplied draft. Returns the device, its grid and how well its iOS version is
    known to work."""
    return await session().read()


@mcp.tool()
def device_info() -> dict[str, Any]:
    """The device the draft was read from: name, model, iOS version, how well that version is
    known to work, and its grid (cols, rows, dock size, apps per folder page)."""
    s = session()
    s.require()
    return {"device": s.info, "grid": s.grid.to_dict(), "support": s.support()}


@mcp.tool()
def show_layout() -> dict[str, Any]:
    """The current draft: dock, every page and the App Library-only apps, as {id, name} items
    (folders carry their contents, widgets their size)."""
    return session().require().summary()


@mcp.tool()
def find_apps(query: str) -> list[dict[str, Any]]:
    """Find items by name or bundle id substring."""
    lay = session().require()
    pos = lay.positions()
    return [{**n.describe(), "position": pos.get(n.id, "not placed")} for n in lay.find(query)]


@mcp.tool()
async def icon_colors(ids: list[str] | None = None) -> dict[str, Any]:
    """Dominant icon color per app (family, background, hex, hue 0-360). Omit ids for every app."""
    return await session().icon_colors(ids)


@mcp.tool()
async def get_icons(ids: list[str]) -> list[str | Image]:
    """Icon images for up to 24 apps, in the order given."""
    s = session()
    lay = s.require()
    out: list[str | Image] = []
    for i in ids[:24]:
        node = lay.get(i)
        png = await s.icon(node.bundle_id) if node.bundle_id else None
        out.append(f"{node.name} [{i}]")
        if png:
            out.append(Image(data=png, format="png"))
    return out


@mcp.tool()
def arrange(pages: list[list[str]], dock: list[str] | None = None,
            library: list[str] | None = None) -> dict[str, Any]:
    """Set the whole top-level layout at once. pages = list of pages, each a list of ids in
    order (row by row). library = apps kept only in the App Library. Every top-level item and
    library app must appear exactly once. dock / library omitted = unchanged."""
    return _edit(lambda lay: lay.arrange(pages, dock, library))


@mcp.tool()
def move(item_id: str, target: str, index: int | None = None, before: str | None = None) -> dict[str, Any]:
    """Move one item to target ('dock', 'library', 'page:N', 'folder:<id>[:N]'), at index
    (0-based, default end) or just before the item with id `before`.
    'library' = App Library only, off the Home Screen."""
    return _edit(lambda lay: lay.move(item_id, target, index, before))


@mcp.tool()
def create_folder(name: str, item_ids: list[str], target: str, index: int | None = None) -> dict[str, Any]:
    """Make a folder at target/index holding item_ids (in order)."""
    return _edit(lambda lay: {"folder_id": lay.create_folder(name, item_ids, target, index)})


@mcp.tool()
def rename_folder(folder_id: str, name: str) -> dict[str, Any]:
    """Rename a folder."""
    return _edit(lambda lay: lay.rename_folder(folder_id, name))


@mcp.tool()
def dissolve_folder(folder_id: str) -> dict[str, Any]:
    """Remove a folder, putting its apps where it was."""
    return _edit(lambda lay: lay.dissolve_folder(folder_id))


@mcp.tool()
def delete_folder(folder_id: str, apps_to: str = "page") -> dict[str, Any]:
    """Delete a folder. apps_to='page': its apps take the folder's place on the page.
    apps_to='library': its apps leave the Home Screen for the App Library."""
    return _edit(lambda lay: lay.delete_folder(folder_id, apps_to))


@mcp.tool()
async def app_types(ids: list[str] | None = None) -> dict[str, str]:
    """The type of each app (Social, Games, Finance, Travel, ...), worked out on this Mac with no
    network call: the category the app declares, a table of well-known apps, cached App Store
    genres, then its name. Apps that fit no type are left out."""
    types = await session().app_types()
    return types if ids is None else {i: types[i] for i in ids if i in types}


@mcp.tool()
def set_app_type(app_id: str, type: str) -> dict[str, Any]:
    """Correct an app's type for good, e.g. set_app_type('com.acme.app', 'Finance'). Any folder
    name works as a type. type='' means "never file this app into a folder". Remembered on this
    Mac and used by app_types and group_by_type from then on."""
    s = session()
    if app_id not in s.require().nodes:
        return {"ok": False, "error": f"unknown id {app_id!r}"}
    s.remember_types({app_id: type.strip()})
    return {"ok": True, "app": app_id, "type": type.strip() or None}


@mcp.tool()
async def wifi_connection(turn: str = "") -> dict[str, Any]:
    """Whether this device can be reached over Wi-Fi instead of the cable, and how it is connected
    now. turn='on' or 'off' changes it, which is a setting on the device, so only do that when the
    user asks. It has to be turned on while the cable is plugged in; after that reading and
    applying work without the cable while the device is awake and on the same network."""
    src = session().source
    if not hasattr(src, "wifi"):
        return {"ok": False, "error": "this source has no Wi-Fi switch"}
    try:
        return {"ok": True, **(await (src.set_wifi(turn == "on") if turn in ("on", "off") else src.wifi()))}
    except Exception as e:
        return {"ok": False, "error": f"couldn't reach the device: {e}"}


@mcp.tool()
async def check_for_update() -> dict[str, Any]:
    """Ask GitHub whether a newer release of Homescreen exists. Sends nothing about the user or
    the device. Returns the current and latest versions and the download page."""
    import asyncio
    from . import updates
    return await asyncio.to_thread(updates.check)


@mcp.tool()
def usage_trends() -> dict[str, Any]:
    """How app usage and the swipe estimate have moved between the times usage was read for this
    device: apps rising and falling, apps new or gone quiet, the swipe count at each reading and
    the before/after of each apply. Needs usage read on two different days."""
    return session().trends()


@mcp.tool()
async def optimize_check() -> dict[str, Any]:
    """Would optimize_by_usage be worth running now? Returns the swipes it would save on the
    current draft and the percentage, without changing anything."""
    opens = await _opens()
    if isinstance(opens, str):
        return {"ok": False, "error": opens}
    p = session().potential()
    return {"ok": True, **(p or {}), "worth_it": bool(p and p["pct"] >= 10 and p["saved"] >= 25)}


@mcp.tool()
async def cleanup_suggestions() -> dict[str, Any]:
    """Apps with no recorded use in the usage window, largest first, with the storage each takes
    (app and its data, in bytes) when the device reports it. A list for the user to review:
    this removes nothing, and no tool here can delete an app. Usage from device reports is weak
    evidence, so present these as candidates, not as apps that are certainly unused."""
    opens = await _opens()
    if isinstance(opens, str):
        return {"ok": False, "error": opens}
    try:
        return await session().cleanup()
    except LayoutError as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
def export_layout(name: str, path: str = "") -> dict[str, Any]:
    """Write a saved layout to a .homescreenlayout file (in Downloads unless a path is given), to
    move to another Mac or share."""
    try:
        return {"ok": True, **session().export_layout(name, path or None)}
    except (LayoutError, OSError) as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
def import_layout(path: str) -> dict[str, Any]:
    """Add a .homescreenlayout file to this device's saved layouts. Use load_layout to arrange
    the draft like it."""
    from pathlib import Path
    try:
        return {"ok": True, **session().import_layout(Path(path).expanduser().read_bytes())}
    except (LayoutError, OSError) as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
def delete_layout(name: str) -> dict[str, Any]:
    """Delete a saved layout by name. This removes the saved copy for good (the draft and the
    device are untouched), so only do it when the user asks."""
    try:
        session().delete_layout(name)
    except LayoutError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "deleted": name, "remaining": [x["name"] for x in session().saved_layouts()]}


@mcp.tool()
def snooze_optimize_suggestion(days: int = 7) -> dict[str, Any]:
    """Hide the editor's "your usage has shifted" suggestion for this device for a number of
    days (1 to 90). days=0 brings it back now. It does not change the layout."""
    if not 0 <= days <= 90:
        return {"ok": False, "error": "days must be between 0 and 90"}
    s = session()
    s.snooze_nudge(days)
    return {"ok": True, "hidden_for_days": days, "showing_now": s.nudge() is not None}


@mcp.tool()
def list_layouts() -> list[dict[str, Any]]:
    """Layouts saved by name for this device (see save_layout)."""
    return session().saved_layouts()


@mcp.tool()
def other_devices() -> dict[str, Any]:
    """The user's other devices that Homescreen has read on this Mac, each with its saved
    layouts and whether its current arrangement is on hand. Use with copy_layout_from_device."""
    return {"ok": True, "devices": session().other_devices()}


@mcp.tool()
def copy_layout_from_device(device: str, name: str | None = None) -> dict[str, Any]:
    """Arrange this device like another one of the user's devices (ids from other_devices):
    one of its saved layouts, or with no name its current arrangement. Apps are matched by
    bundle id. Apps this device doesn't have are skipped (no_longer_installed), apps only this
    device has go to the App Library, this device's widgets stay on their pages, and pages are
    re-flowed when the other screen holds more icons. One undo step; needs diff and apply."""
    try:
        return {"ok": True, **session().copy_layout(device, name)}
    except LayoutError as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
def save_layout(name: str) -> dict[str, Any]:
    """Save the current draft under a name (e.g. 'Work', 'Weekend') so it can be loaded again
    later. Saving under an existing name replaces it. Nothing is written to the device."""
    try:
        return {"ok": True, **session().save_layout(name)}
    except LayoutError as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
def load_layout(name: str) -> dict[str, Any]:
    """Arrange the draft like a saved layout (one undo step). Apps removed since it was saved are
    skipped; apps installed since go to the App Library. Still needs diff and apply to reach the
    device."""
    try:
        return {"ok": True, **session().load_layout(name)}
    except LayoutError as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
def move_many(item_ids: list[str], target: str) -> dict[str, Any]:
    """Move several items at once to the end of target ('dock', 'library', 'bank', 'page:N',
    'folder:<id>[:N]'), in the order given, as one undo step. On a page, the ones that don't
    fit go onto a new page added right after it, and a page the move empties is removed."""
    return _edit(lambda lay: lay.place_many(item_ids, target))


@mcp.tool()
async def group_by_type(keep_first_page: bool = True, min_size: int = 2,
                        use_app_store: bool = False) -> dict[str, Any]:
    """Build folders automatically: loose apps go into a folder named after their type (Social,
    Games, Finance, ...). They join an existing folder with that name, or a new one when at
    least min_size apps share the type. Works offline. use_app_store=True also asks Apple's
    public lookup API for genres (sends bundle ids), which classifies more apps; only set it
    when the user is fine with that. Page 1 is left alone by default."""
    s = session()
    lay = s.require()
    genres = None
    if use_app_store:
        ids = [n.id for n in lay.nodes.values() if n.kind == "app"]
        genres = organize.fetch_categories(ids, DATA / "categories.json")
    types = await s.app_types(genres)
    return _edit(lambda lay: organize.into_folders(
        lay, organize.type_groups(lay, types, keep_first_page), keep_first_page, max(1, min_size), compact=True))


@mcp.tool()
def file_into_folders(groups: dict[str, list[str]], keep_first_page: bool = True) -> dict[str, Any]:
    """File loose apps into folders: {folder name: [app ids]}. Apps join an existing folder
    with that name, or a new folder (2+ apps). Apps on page 1 are left alone by default."""
    return _edit(lambda lay: organize.into_folders(lay, groups, keep_first_page))


@mcp.tool()
async def sort_by_color(keep_first_page: bool = True) -> dict[str, Any]:
    """Rainbow-sort loose apps (red -> purple, then white/gray/black). Folders and widgets
    go first. Page 1 is left alone by default."""
    colors = await session().icon_colors()
    return _edit(lambda lay: organize.by_color(lay, colors, keep_first_page))


@mcp.tool()
def sort_alphabetically(keep_first_page: bool = True, folders_first: bool = True) -> dict[str, Any]:
    """A-Z sort of folders and loose apps. Page 1 is left alone by default."""
    return _edit(lambda lay: organize.alphabetical(lay, keep_first_page, folders_first))


@mcp.tool()
def sort_folder_contents() -> dict[str, Any]:
    """A-Z inside every folder."""
    return _edit(lambda lay: organize.sort_folder_contents(lay))


@mcp.tool()
def app_store_categories(ids: list[str] | None = None) -> dict[str, str]:
    """App Store genre per app (Apple apps are 'Apple'). This sends the bundle ids to Apple's
    public lookup API, so only call it when the user is fine with that. Cached locally."""
    lay = session().require()
    ids = ids or [n.id for n in lay.nodes.values() if n.kind == "app"]
    return organize.fetch_categories(ids, DATA / "categories.json")


@mcp.tool()
def place_at(item_id: str, page: int, row: int, column: int) -> dict[str, Any]:
    """Put an item in an exact spot (row 1-6, column 1-4) on a page, leaving empty spaces
    around it, like dragging it to an empty spot on the iPhone. Other items flow around it."""
    def run(lay: Layout) -> None:
        if not (1 <= row <= lay.grid.rows and 1 <= column <= lay.grid.cols):
            raise LayoutError(f"this device's pages have {lay.grid.rows} rows and {lay.grid.cols} columns")
        lay.pin(item_id, page, (row - 1) * lay.grid.cols + (column - 1))
    return _edit(run)


@mcp.tool()
def close_gaps(item_ids: list[str]) -> dict[str, Any]:
    """Let placed items flow with the rest again (removes their gaps)."""
    return _edit(lambda lay: [lay.unpin(i) for i in item_ids])


@mcp.tool()
def swap(a: str, b: str) -> dict[str, Any]:
    """Trade the places of two items."""
    return _edit(lambda lay: lay.swap(a, b))


@mcp.tool()
async def screen_time(days: int = 30, source: str = "device") -> dict[str, Any]:
    """Which apps get used, the top apps with where they are now, and estimated page swipes for
    the device vs the draft. source='device': the device's own memory reports (no setup; apps iOS
    keeps running for calls or in memory every day count less, listed under 'background');
    source='mac': Screen Time synced to this Mac (Share Across Devices), last `days` days."""
    s = session()
    u = await s.load_device_usage() if source == "device" else s.load_usage(days)
    if not u.get("ok"):
        return u
    lay = s.require()
    return {"source": source, "days": u["days"], "background": u.get("background", []),
            "top": usage.top_apps(lay, u["opens"], 40),
            "swipes_on_phone": usage.swipes(lay.original(), u["opens"]),
            "swipes_in_draft": usage.swipes(lay, u["opens"]),
            "folder_taps_on_phone": usage.folder_taps(lay.original(), u["opens"]),
            "folder_taps_in_draft": usage.folder_taps(lay, u["opens"])}


async def _opens() -> dict[str, int] | str:
    """Usage already loaded by screen_time, else the device's memory reports, else Screen Time
    on this Mac (both cover up to the last 30 days). An error string when there is none."""
    s = session()
    if s.usage is None or not s.usage.get("ok"):
        try:
            await s.load_device_usage()
        except Exception:
            s.usage = None
        if not (s.usage or {}).get("ok"):
            s.load_usage()
    if not s.usage.get("ok"):
        return str(s.usage.get("error") or "no usage data")
    return s.usage["opens"]


@mcp.tool()
async def optimize_by_usage(keep_first_page: bool = False, thumb: str = "off", when: str = "all",
                            top_free: bool = False, tools_first: bool = False) -> dict[str, Any]:
    """Optimize: fewer swipes without changing the shape of the Home Screen. The most-used apps
    and folders move to the earliest pages and the most-used apps to each folder's first page,
    using up to 30 days of usage. The number of pages and the number of icons on each page stay
    the same; widgets, the dock and the App Library aren't touched. thumb='right', 'left' or
    'either' also puts each page's most-used icons where that thumb lands: the bottom rows, on
    the side of the hand that holds the phone (ask which hand if you don't know). when='work',
    'home' or 'weekend' ranks apps by their use in that part of the week instead of all of it
    (see time_of_day; needs Screen Time on this Mac). top_free=True moves the icons on pages
    with room down, so the empty spots are at the top, out of the thumb's way (uses gaps).
    tools_first=True keeps "pull" apps (feeds, video, games, shopping; see pull_apps) off page 1
    however much they are used. Returns the estimated page swipes before and after, always
    counted over the whole week."""
    opens = await _opens()
    if isinstance(opens, str):
        return {"ok": False, "error": opens}
    try:
        rank = usage.opens_when(session().usage, when)
    except LayoutError as e:
        return {"ok": False, "error": str(e)}
    avoid, top = await _style(tools_first, top_free)
    return _edit(lambda lay: usage.optimize(lay, rank, keep_first_page, thumb, None if rank is opens else opens,
                                            avoid=avoid, top_free=top))


@mcp.tool()
async def unused_apps(keep_first_page: bool = False, threshold: int = 0) -> dict[str, Any]:
    """The apps and folders used so little that total_efficiency(unused='library') would send
    them to the App Library. threshold=0 lists apps never used; threshold=3 lists apps used at
    most 3 times. The result's `unit` says what is counted: 'opens' (Screen Time) or 'days' the
    app was seen (device reports). Apps the user protected are left out. Changes nothing. Show
    this list to the user first, and pass the ids to keep as total_efficiency's `keep`."""
    opens = await _opens()
    if isinstance(opens, str):
        return {"ok": False, "error": opens}
    s = session()
    counts, unit = usage.measure(s.usage)
    try:
        items = usage.unused_items(s.require(), opens, keep_first_page, threshold, counts, s.protected())
    except LayoutError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "count": len(items), "unit": unit, "always_kept": s.protected(),
            "unused": [n.describe() for n in items]}


@mcp.tool()
def pin_in_place(item_ids: list[str] | None = None, pin: bool = True) -> dict[str, Any]:
    """Pin apps or folders in place: optimize_by_usage, total_efficiency, the sorts and the
    grouping tools then leave them on their page, in their exact spot (and total_efficiency never
    sends them to the App Library). Only items that sit directly on a page can be pinned. It does
    not stop move, move_many, arrange or the person dragging them. pin=False lets them move
    again. Call it with no ids to list what is pinned. Remembered for this device."""
    try:
        s = session()
        pinned = s.lock(item_ids, pin) if item_ids else s.pinned()
    except LayoutError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "pinned_in_place": pinned}


@mcp.tool()
def protect_apps(ids: list[str], protect: bool = True) -> dict[str, Any]:
    """Always keep these apps on the Home Screen: total_efficiency never sends them to the App
    Library, however little they are used. protect=False removes them from that list. Remembered
    for this device."""
    return {"ok": True, "always_kept": session().protect(ids, protect)}


@mcp.tool()
async def total_efficiency(unused: str = "keep", fill_dock: bool = False,
                           keep_first_page: bool = False, keep: list[str] | None = None,
                           threshold: int = 0, free_folders: bool = False, thumb: str = "off",
                           when: str = "all", bring_back: list[str] | None = None,
                           top_free: bool = False, tools_first: bool = False) -> dict[str, Any]:
    """Total Efficiency: rebuild the pages for the fewest swipes. The most-used apps and folders
    fill page 1, then page 2, and so on, so half-empty pages merge and pages that empty out are
    removed; a page is added only when the icons don't fit. Widgets stay on their pages.
    unused='keep' puts apps with no recorded use on the last pages; unused='library' sends them
    to the App Library, which removes whole pages (call unused_apps and ask the user first; `keep`
    lists ids that stay on the Home Screen anyway). fill_dock=True puts the most-used apps into
    free dock spots. threshold: an app is unused when used at most this many times (0 = never;
    see unused_apps for the unit). free_folders=True takes the most-used apps out of their
    folders, which saves the tap to open the folder. Protected apps (protect_apps) always stay.
    thumb='right', 'left' or 'either' puts each page's most-used icons where that thumb lands.
    when='work', 'home' or 'weekend' ranks by use in that part of the week (see time_of_day).
    bring_back: ids of App Library apps to put on the Home Screen and rank in with the rest (see
    used_but_not_on_home_screen). top_free and tools_first: as for optimize_by_usage (pull apps
    also stay out of the dock). Returns swipes, folder taps and page counts before and after."""
    opens = await _opens()
    if isinstance(opens, str):
        return {"ok": False, "error": opens}
    s = session()
    counts, _ = usage.measure(s.usage)
    keep_ids = list(keep or []) + s.protected()
    try:
        rank = usage.opens_when(s.usage, when)
    except LayoutError as e:
        return {"ok": False, "error": str(e)}
    avoid, top = await _style(tools_first, top_free)
    return _edit(lambda lay: usage.total_efficiency(lay, rank, unused, fill_dock, keep_first_page, keep_ids,
                                                    threshold, counts, free_folders, thumb,
                                                    None if rank is opens else opens, bring_back,
                                                    avoid=avoid, top_free=top))


async def _style(tools_first: bool, top_free: bool) -> tuple[set[str] | None, bool]:
    s = session()
    return (await s.pull() if tools_first else None), bool(top_free) and s.gaps_ok()


def _hand(thumb: str) -> str | None:
    return None if thumb in (None, "", "off") else thumb


@mcp.tool()
async def layout_advice() -> dict[str, Any]:
    """A check-up of the layout against published advice. Each finding has a title, the detail,
    its `basis` ('measured' from the user's own usage, 'observed' in a study, 'advice' from
    experts without a study, or a 'rule' of thumb), the source, and the `action` that would do it:
    optimize (optimize_by_usage), total_efficiency, one_page, clear_first_page (tools_first),
    fill_from_bottom (optimize_by_usage with top_free), bring_back (bring_back_from_library),
    widgets (widget_ideas), reach (ask which hand, then pass thumb). Also `tips` to pass on.
    Changes nothing. A good first call when the user asks "how should I arrange this?"."""
    from . import advice
    s = session()
    try:
        lay = s.require()
    except LayoutError as e:
        return {"ok": False, "error": str(e)}
    await _opens()
    lay.locked = s.locked_ids(lay)
    return {"ok": True, **advice.review(lay, s.usage, await s.pull(), s.settings(), s.potential(), s.gaps_ok(), s.protected())}


@mcp.tool()
async def pull_apps(mark: list[str] | None = None, unmark: list[str] | None = None) -> dict[str, Any]:
    """The apps treated as "pull" apps: built to hold attention (feeds, video, games, shopping,
    news, sport). The starting guess is by app type. mark: ids to count as pull apps; unmark: ids
    that are tools after all. Remembered for this device. tools_first on the arrangers and
    clear_first_page use this list. Returns the pull apps on the Home Screen."""
    s = session()
    try:
        lay = s.require()
    except LayoutError as e:
        return {"ok": False, "error": str(e)}
    if mark:
        s.mark_pull(mark, True)
    if unmark:
        s.mark_pull(unmark, False)
    pull = await s.pull()
    pos = lay.positions()
    return {"ok": True, "pull_apps": [{"id": i, "name": lay.nodes[i].name, "where": pos.get(i, "")}
                                      for i in sorted(pull, key=lambda i: lay.nodes[i].name.lower())]}


@mcp.tool()
async def tools_first() -> dict[str, Any]:
    """Take pull apps (see pull_apps) off page 1 without changing the shape of any page: each
    trades places with the most-used app on a later page that isn't one. Advice from the Center
    for Humane Technology: keep the first page for tools you open on purpose. The apps stay
    installed and on the Home Screen. Items pinned in place and the dock are left alone."""
    from . import strategies
    s = session()
    opens = await _opens()
    pull = await s.pull()
    return _edit(lambda lay: strategies.clear_first_page(lay, opens if isinstance(opens, dict) else {}, pull))


@mcp.tool()
async def one_page(count: int | None = None, thumb: str = "off", top_free: bool = False,
                   tools_first: bool = False) -> dict[str, Any]:
    """The one-page layout: the most-used apps and folders stay on page 1 (as many as fit, or
    `count`) and everything else goes to the App Library, where search finds it. Only apps with
    recorded use are chosen. Always-kept apps (protect_apps) stay; items pinned in place stay
    where they are; widgets can't leave the Home Screen. Nothing is deleted. This moves a lot:
    show the user the result's to_app_library list and the preview before applying."""
    from . import strategies
    opens = await _opens()
    if isinstance(opens, str):
        return {"ok": False, "error": opens}
    s = session()
    avoid, top = await _style(tools_first, top_free)

    def run(lay: Layout) -> dict[str, Any]:
        r = strategies.one_page(lay, opens, count, s.protected(), avoid)
        usage._finish(lay, opens, _hand(thumb), 0, top)
        return r
    return _edit(run)


@mcp.tool()
async def folder_page(verb_names: bool = False, thumb: str = "off", top_free: bool = False,
                      tools_first: bool = False) -> dict[str, Any]:
    """Page 1 holds the most-used apps, loose; every other loose app is filed into folders by
    type on page 2, with the folders the user already has. verb_names=True names the folders by
    what you do (Listen, Watch, Read, Shop, Pay...) instead of by type. Widgets stay on their
    pages and items pinned in place stay put."""
    from . import apptypes, strategies
    opens = await _opens()
    if isinstance(opens, str):
        return {"ok": False, "error": opens}
    s = session()
    types = await s.app_types()
    avoid, top = await _style(tools_first, top_free)

    def groups(lay: Layout) -> dict[str, list[str]]:
        g = organize.type_groups(lay, types, True)
        return apptypes.by_verb(g) if verb_names else g

    def run(lay: Layout) -> dict[str, Any]:
        r = strategies.folder_page(lay, opens, groups, avoid)
        usage._finish(lay, opens, _hand(thumb), 0, top)
        return r
    return _edit(run)


@mcp.tool()
async def themed_rows(keep_first_page: bool = True) -> dict[str, Any]:
    """No folders: each row holds one type of app and a new type starts a new row, leaving the
    end of a short row empty (uses gaps, so it needs iOS 18 or later). Types are ordered by how
    much they are used when usage is loaded. Widgets and folders go first; items pinned in place
    stay put. Returns the rows it made."""
    from . import strategies
    s = session()
    if not s.gaps_ok():
        return {"ok": False, "error": "this iOS version has no gaps, so rows can't be kept apart"}
    await _opens()
    opens = s.usage["opens"] if s.usage and s.usage.get("ok") else None
    types = await s.app_types()
    return _edit(lambda lay: strategies.themed_rows(lay, types, opens, keep_first_page))


@mcp.tool()
async def widget_ideas() -> dict[str, Any]:
    """Advice on widgets, from the widgets on the Home Screen and how much each app is used.
    `current`: every widget with a verdict: 'keep', 'check' or 'drop' (a clock repeats the status
    bar; a small Calendar date repeats the Calendar icon) and why. `ideas`: widgets worth adding
    for the most-used apps, each with the widget to choose, a size, why, and where it could go
    (in place of a dropped widget when one fits). `stack`: ideas that could share one spot as a
    Smart Stack. Changes nothing, and nothing can: iOS gives no way to add, remove or resize a
    widget from a Mac. Tell the user what to do on the device (`how`), then read_phone again and
    arrange around the new widgets. Which apps offer widgets comes from a built-in list."""
    from . import widgets
    s = session()
    try:
        lay = s.require()
    except LayoutError as e:
        return {"ok": False, "error": str(e)}
    await _opens()               # best effort: without usage the ideas are ranked by position
    return {"ok": True, **widgets.suggest(lay, s.usage)}


@mcp.tool()
async def used_but_not_on_home_screen() -> dict[str, Any]:
    """Apps that are only in the App Library but get used, most-used first. `a_lot` marks the ones
    opened at least as often as the typical app on the Home Screen (`bar` is that number). The
    `unit` is 'opens' (Screen Time) or 'days' seen (device reports). Changes nothing. Show the
    list to the user, then pass the ids they want to bring_back_from_library, or to
    total_efficiency's `bring_back` to have them ranked into place."""
    opens = await _opens()
    if isinstance(opens, str):
        return {"ok": False, "error": opens}
    s = session()
    lay = s.require()
    if lay.library is None:
        return {"ok": False, "error": "this device interface doesn't expose the App Library"}
    counts, unit = usage.measure(s.usage)
    found = usage.library_usage(lay, opens)
    return {"ok": True, "unit": unit, "bar": found["bar"],
            "apps": [{"id": n.id, "name": n.name, "count": counts.get(n.bundle_id or n.id, 0), "a_lot": a}
                     for n, _, a in found["apps"]]}


@mcp.tool()
async def bring_back_from_library(ids: list[str] | None = None, keep_first_page: bool = True) -> dict[str, Any]:
    """Put App Library apps onto the Home Screen: `ids`, or with none the ones used a lot (see
    used_but_not_on_home_screen). Each goes on the earliest page with a free spot (after page 1
    unless keep_first_page=False); a new last page is added if there is no room. Nothing already
    on the Home Screen moves. Follow with optimize_by_usage to rank them into place."""
    opens = await _opens()
    if isinstance(opens, str):
        return {"ok": False, "error": opens}
    return _edit(lambda lay: usage.bring_back(lay, opens, ids, keep_first_page))


async def _timed(days: int = 30) -> str | None:
    """Make sure the loaded usage has times of day, reading Screen Time on this Mac if the
    usage in hand (from the device's own reports) has none. An error string if it can't."""
    s = session()
    s.require()
    if not usage.has_hours(s.usage):
        had = s.usage
        s.load_usage(days)
        if not usage.has_hours(s.usage):
            why = None if (s.usage or {}).get("ok") else str((s.usage or {}).get("error") or "no usage data")
            s.usage = had if (had or {}).get("ok") else s.usage      # keep the usage that was in hand
            return why or "Screen Time on this Mac has no times of day that could be read, so usage can't be split by time."
    return None


@mcp.tool()
async def time_of_day(work_start: int = 9, work_end: int = 17) -> dict[str, Any]:
    """How app use splits across the week: work hours (weekdays work_start to work_end), mornings
    and evenings (the rest of a weekday) and weekends, with each part's share of all opens and
    its most-used apps. Needs Screen Time shared to this Mac; usage from the device itself has
    no times. Changes nothing. Use it before focus_pages, or to pick `when` for the optimizers."""
    err = await _timed()
    if err:
        return {"ok": False, "error": err}
    try:
        s = session()
        return {"ok": True, **usage.time_profile(s.require(), s.usage, (work_start, work_end))}
    except LayoutError as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
async def focus_pages(keep_first_page: bool = False, work_start: int = 9, work_end: int = 17,
                      thumb: str = "off") -> dict[str, Any]:
    """Arrange the pages for Focus modes. Apps used across the whole week come first, then a
    page (or more) of apps used mostly in work hours, then mornings and evenings, then weekends,
    then the hardly used. Each group starts a new page; items pinned in place stay put; the dock
    and App Library aren't touched. The result's `focus` lists which pages each Focus should
    show. iOS decides that, not this tool: tell the user to set it in Settings > Focus >
    (a Focus) > Customise Screens. Needs Screen Time shared to this Mac."""
    err = await _timed()
    if err:
        return {"ok": False, "error": err}
    s = session()
    return _edit(lambda lay: usage.focus_pages(lay, s.usage, keep_first_page, (work_start, work_end), thumb))


@mcp.tool()
def page_op(op: str, page: int, to: int | None = None) -> dict[str, Any]:
    """Page operations: op='insert' (new empty page at `page`), 'move' (page -> `to`),
    'delete' (its apps go to the App Library, like iOS)."""
    def run(lay: Layout) -> None:
        if op == "insert":
            lay.insert_page(page)
        elif op == "move":
            if to is None:
                raise LayoutError("move needs `to`")
            lay.move_page(page, to)
        elif op == "delete":
            lay.delete_page(page)
        else:
            raise LayoutError(f"unknown op {op!r}")
    return _edit(run)


@mcp.tool()
def remove_empty() -> dict[str, Any]:
    """Drop empty pages and empty folders from the draft."""
    return _edit(lambda lay: lay.drop_empty())


@mcp.tool()
def undo() -> dict[str, Any]:
    """Undo the last draft edit."""
    s = session()
    return {"ok": s.undo(), **s.history()}


@mcp.tool()
def redo() -> dict[str, Any]:
    """Redo the last undone draft edit."""
    s = session()
    return {"ok": s.redo(), **s.history()}


@mcp.tool()
def reset_draft() -> dict[str, Any]:
    """Throw away draft edits and go back to the layout as read from the phone (undoable)."""
    session().reset()
    return {"ok": True}


@mcp.tool()
def diff() -> dict[str, Any]:
    """What applying the draft would change, any problems, and the apply_token."""
    return session().require().diff()


@mcp.tool()
async def render_preview() -> dict[str, Any]:
    """Write an HTML preview and return its path: every page side by side, as it is on the
    device and as the draft would make it, with moved icons outlined."""
    path = await preview.render(session(), DATA / "preview.html")
    return {"path": str(path)}


@mcp.tool()
async def apply(apply_token: str) -> dict[str, Any]:
    """Write the draft to the iPhone. Only call when the user explicitly asked to apply this
    draft. Needs the apply_token from the latest diff. Backs up first and verifies after."""
    if not ALLOW_APPLY:
        return {"ok": False, "error": "apply from the assistant is off. The user can apply in the app "
                f"(`homescreen ui`), run `homescreen apply {apply_token}`, or set HOMESCREEN_ALLOW_APPLY=1."}
    try:
        return await session().apply(apply_token)
    except LayoutError as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
def list_backups() -> list[str]:
    """Layouts saved before each apply/restore, oldest first."""
    return session().backups()


@mcp.tool()
async def restore(backup: str) -> dict[str, Any]:
    """Write a backup to the iPhone. Only when the user explicitly asked. Same gate as apply."""
    if not ALLOW_APPLY:
        return {"ok": False, "error": f"restore from the assistant is off. The user can run `homescreen restore {backup}`."}
    try:
        return await session().restore(backup)
    except LayoutError as e:
        return {"ok": False, "error": str(e)}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
