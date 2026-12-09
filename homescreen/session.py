"""Draft, backups and the guarded apply.

Rules:
- Edits only ever touch the draft. The phone is written by apply() and restore() alone.
- apply() needs the token from the latest diff, refuses if the draft has problems or the
  phone changed since it was read, backs up first, verifies after, and never retries.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import re
import uuid
import plistlib
from pathlib import Path
from typing import Any, Callable

from . import apptypes, colors, compat
from .device import Source
from .model import Grid, Layout, LayoutError, Node, structure

KEEP_READS = 10
MAX_UNDO = 200


def _stamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def _pack(state: list[Any], library: list[Any] | None, pins: list[dict[str, int]] | None = None) -> bytes:
    blob: dict[str, Any] = {"state": state}
    if library is not None:
        blob["library"] = library
    if pins:
        blob["pins"] = pins
    return plistlib.dumps(blob, fmt=plistlib.FMT_BINARY)


def _unpack(data: bytes) -> tuple[list[Any], list[Any] | None]:
    blob = plistlib.loads(data)
    if isinstance(blob, list):  # backups from before the App Library was tracked
        return blob, None
    return blob["state"], blob.get("library")


def _unpack_pins(data: bytes) -> list[dict[str, int]] | None:
    blob = plistlib.loads(data)
    return blob.get("pins") if isinstance(blob, dict) else None


# ---- gaps (pinned cells) --------------------------------------------------------------
# In the dict format a pinned item is named by its identifier: bundle id for apps, the icon's
# uniqueIdentifier for widgets and folders.

def pin_key(node: Node) -> str | None:
    if node.kind in ("app", "webclip"):
        return node.bundle_id or node.id
    if node.kind == "widget":
        return node.raw.get("uniqueIdentifier") or node.raw.get("userSelectedElementIdentifier")
    if node.kind == "folder":
        return node.raw.get("uniqueIdentifier")
    return None


def memory_key(node: Node) -> str | None:
    """How a gap is remembered across phone reads. Phone folders come back without ids, so
    folders are remembered by name."""
    return f"folder:{node.name}" if node.kind == "folder" else pin_key(node)


def pins_by_page(lay: Layout) -> list[dict[str, int]]:
    """Per page, {identifier: cell} for the dict format. Pinned folders without an id get one."""
    out = []
    for page in lay.pages:
        d = {}
        for n in page:
            if n.id not in lay.pins:
                continue
            if n.kind == "folder" and not n.raw.get("uniqueIdentifier"):
                n.raw["uniqueIdentifier"] = str(uuid.uuid4()).upper()
            key = pin_key(n)
            if key:
                d[key] = lay.pins[n.id]
        out.append(d)
    return out


def node_pins(lay: Layout, keyed: dict[str, int], by_memory: bool = False) -> dict[str, int]:
    """{identifier or memory key: cell} -> {node id: cell}, keeping only pins that fit their page."""
    wanted: dict[str, int] = {}
    for page in lay.pages:
        for n in page:
            key = memory_key(n) if by_memory else pin_key(n)
            if key and key in keyed:
                wanted[n.id] = int(keyed[key])
    lay.pins = wanted
    for page in lay.pages:  # a page whose remembered gaps no longer fit loses them
        if any(n.id in wanted for n in page) and lay.place(page)[1]:
            for n in page:
                wanted.pop(n.id, None)
    return wanted


def placed_structure(state: list[Any], library: list[Any] | None, keyed_pins: dict[str, int] | None,
                     grid: Grid | None = None) -> str:
    """Like model.structure, but each page lists its items in grid order (row by row) after
    gaps are applied. iOS reorders a page's list by position when it has gaps, so list order
    alone would report a correct write as a mismatch."""
    lay = Layout(state, library=library, grid=grid)
    if keyed_pins:
        node_pins(lay, keyed_pins)
    pages = []
    for page in lay.pages:
        pos, _ = lay.place(page)
        order = sorted(page, key=lambda n: (pos[n.id][0], pos[n.id][1]) if n.id in pos else (99, 0))
        pages.append([[n.id, pos.get(n.id, (0, 0))[:2]] if n.kind != "folder" else
                      [n.name, [[c.id for c in fp] for fp in n.children]] for n in order])
    return json.dumps({"dock": [n.id for n in lay.dock], "pages": pages,
                       "library": None if library is None else sorted(n.id for n in lay.library or [])},
                      default=list)


def _widgets(state: list[Any]) -> list[dict[str, Any]]:
    """Every top-level widget dict in a list-format state (widgets can't be in folders)."""
    return [x for page in state for x in page
            if isinstance(x, dict) and (x.get("gridSize") or x.get("elementType") == "widget")]


def _safe(s: str) -> str:
    return "".join(c if c.isalnum() or c in "-._" else "_" for c in s)


def reflow(lay: Layout) -> int:
    """Make an arrangement made for a larger screen fit this one. Dock items past the dock's
    size go to the front of page 1, and icons that don't fit on a page move to the front of
    the next, in order, with a new last page if needed. Widgets stay on their page. Returns how
    many items moved."""
    def front(page: list[Node]) -> int:
        return next((i for i, n in enumerate(page) if n.kind != "widget"), len(page))

    moved = 0
    extra = lay.dock[lay.dock_slots:]
    if extra:
        del lay.dock[lay.dock_slots:]
        if not lay.pages:
            lay.pages.append([])
        i = front(lay.pages[0])
        lay.pages[0][i:i] = extra
        moved += len(extra)
    carry: list[Node] = []
    k = 0
    while k < len(lay.pages):
        page = lay.pages[k]
        if carry:
            i = front(page)
            page[i:i] = carry
            carry = []
        while sum(n.slots for n in page) > lay.page_slots and lay.place(page)[1]:
            j = next((i for i in range(len(page) - 1, -1, -1) if page[i].kind != "widget"), None)
            if j is None:
                break
            n = page.pop(j)
            lay.pins.pop(n.id, None)
            carry.insert(0, n)
            moved += 1
        k += 1
        if carry and k == len(lay.pages):
            lay.pages.append([])
    return moved


class Session:
    def __init__(self, source: Source, data_dir: str | Path, device: str | None = None):
        """device: keep this session's draft per device (the app switches between devices);
        None keeps the single shared draft the CLI and MCP server use."""
        self.source = source
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._draft_key = device
        self.layout: Layout | None = None
        self.device_id: str | None = device
        self.info: dict[str, Any] = {}
        self.grid = Grid()
        self._installed: dict[str, dict[str, Any]] | None = None  # installed apps, asked once per read
        self.usage: dict[str, Any] | None = None  # Screen Time opens, loaded on request
        self._undo: list[tuple[Any, ...]] = []
        self._redo: list[tuple[Any, ...]] = []
        self._load_draft()

    @property
    def grid(self) -> Grid:
        return self._grid

    @grid.setter
    def grid(self, g: Grid) -> None:
        self._grid = g
        self.source.grid = g  # gaps are written on the device's own grid

    def support(self) -> dict[str, Any]:
        """How well this device's iOS version is known to work (see compat)."""
        return compat.support(self.info.get("ProductVersion"), self.info.get("ProductType"))

    def _pins_to_write(self, lay: Layout) -> list[dict[str, int]] | None:
        """Gaps exist from iOS 18; older versions get none."""
        return pins_by_page(lay) if compat.supports_gaps(self.info.get("ProductVersion")) else None

    # ---- settings kept between launches ----------------------------------------------

    def _json_file(self, path: Path, default: Any) -> Any:
        try:
            return json.loads(path.read_text()) if path.exists() else default
        except ValueError:
            return default

    @property
    def settings_path(self) -> Path:
        return self.dir / "settings.json"

    def settings(self) -> dict[str, Any]:
        return {"auto_update_check": False, "auto_update": False, "tour_done": False, "nudge": True, "reach": "off", "when": "all",
                "top_free": False, "tools_first": False, "verb_folders": False, **self._json_file(self.settings_path, {})}

    def set_setting(self, key: str, value: Any) -> dict[str, Any]:
        s = self.settings()
        s[key] = value
        self.settings_path.write_text(json.dumps(s, indent=1, sort_keys=True))
        return s

    # Items the person pinned in place: the arrangers leave them on their page, in their cell.
    # Per device. Apps are remembered by bundle id and folders by iOS's own id; a folder made in
    # the editor has no lasting id until it has been applied, so it is remembered by its name.

    @property
    def _locked_path(self) -> Path:
        return self._dev_dir("prefs") / "in-place.json"

    @staticmethod
    def _lock_key(node: Any) -> str:
        return f"name:{node.name}" if re.fullmatch(r"folder:\d+", node.id) else node.id

    def _locked_keys(self) -> set[str]:
        return {str(k) for k in self._json_file(self._locked_path, [])}

    def locked_ids(self, lay: Layout | None = None) -> set[str]:
        """Ids of the top-level page items that are pinned in place in this layout."""
        lay = self.layout if lay is None else lay
        keys = self._locked_keys() if lay is not None else set()
        if not keys:
            return set()
        return {n.id for p in lay.pages for n in p
                if n.kind in ("app", "webclip", "folder") and self._lock_key(n) in keys}

    def pinned(self) -> list[dict[str, Any]]:
        """What is pinned in place right now: id, name and where it sits."""
        lay = self.require()
        ids, pos = self.locked_ids(lay), lay.positions()
        return [{"id": n.id, "name": n.name, "kind": n.kind, "where": pos.get(n.id, "")}
                for p in lay.pages for n in p if n.id in ids]

    def lock(self, ids: list[str], on: bool = True) -> list[dict[str, Any]]:
        """Pin items in place, or let them move again. Only apps, web clips and folders that sit
        directly on a page can be pinned."""
        lay = self.require()
        top = {n.id: n for p in lay.pages for n in p}
        keys = self._locked_keys()
        for i in ids:
            node = top.get(i)
            if node is None or node.kind not in ("app", "webclip", "folder"):
                if not on:                      # letting go of something that has since moved is fine
                    keys.discard(i)
                    continue
                lay.get(i)                      # unknown id: says so
                raise LayoutError(f"{lay.nodes[i].name} can't be pinned in place: only apps and folders "
                                  "that sit directly on a page can (not the dock, a folder's contents or widgets)")
            keys.add(self._lock_key(node)) if on else keys.discard(self._lock_key(node))
        self._locked_path.write_text(json.dumps(sorted(keys), indent=1))
        lay.locked = self.locked_ids(lay)
        return self.pinned()

    def unlock_all(self) -> None:
        self._locked_path.write_text("[]")
        if self.layout is not None:
            self.layout.locked = set()

    # Apps the person said to always keep on the Home Screen, whatever their usage. Per device.

    @property
    def _protected_path(self) -> Path:
        return self._dev_dir("prefs") / "always-keep.json"

    def protected(self) -> list[str]:
        return sorted(set(self._json_file(self._protected_path, [])))

    def protect(self, ids: list[str], on: bool = True) -> list[str]:
        now = set(self.protected())
        now = now | set(ids) if on else now - set(ids)
        self._protected_path.write_text(json.dumps(sorted(now), indent=1))
        return sorted(now)

    # ---- pull apps -------------------------------------------------------------------
    # Apps built to hold attention (feeds, video, games, shopping). "Tools first" keeps them off
    # page 1. The starting guess is by app type; the person's own marks, per device, win.

    @property
    def _pull_path(self) -> Path:
        return self._dev_dir("prefs") / "pull.json"

    def pull_marks(self) -> dict[str, bool]:
        m = self._json_file(self._pull_path, {})
        return {str(k): bool(v) for k, v in m.items()} if isinstance(m, dict) else {}

    def mark_pull(self, ids: list[str], on: bool | None) -> dict[str, bool]:
        """Mark apps as pull apps (True), as tools (False), or forget the mark (None)."""
        m = self.pull_marks()
        for i in ids:
            if on is None:
                m.pop(i, None)
            else:
                m[i] = bool(on)
        self._pull_path.write_text(json.dumps(m, indent=1, sort_keys=True))
        return m

    async def pull(self) -> set[str]:
        """Ids of the apps in the draft that count as pull apps."""
        from . import strategies
        return strategies.pull_ids(self.require(), await self.app_types(), self.pull_marks())

    def gaps_ok(self) -> bool:
        """Can this device be sent gaps (which the top-rows-empty and row layouts rely on)?"""
        from . import compat
        return compat.supports_gaps((self.info or {}).get("ProductVersion"))

    # ---- saved layouts ---------------------------------------------------------------
    # A named copy of the draft, kept per device. Loading one arranges the current draft like
    # it: apps removed since are skipped, apps installed since go to the App Library (or the
    # last page when the device has none), and nothing is written until apply.

    def _layout_file(self, name: str) -> Path:
        name = name.strip()
        if not name:
            raise LayoutError("give the layout a name")
        return self._dev_dir("layouts") / f"{_safe(name)}.plist"

    def saved_layouts(self) -> list[dict[str, Any]]:
        return self._layouts_in(self._dev_dir("layouts"))

    @staticmethod
    def _layouts_in(folder: Path) -> list[dict[str, Any]]:
        out = []
        for f in sorted(folder.glob("*.plist")):
            try:
                blob = plistlib.loads(f.read_bytes())
            except Exception:
                continue
            out.append({"name": blob.get("name", f.stem), "saved": blob.get("saved", ""),
                        "pages": len(blob["state"]) - 1,
                        "apps": sum(1 for n in Layout(blob["state"], library=blob.get("library")).nodes.values()
                                    if n.kind in ("app", "webclip")) - len(blob.get("library") or [])})
        return out

    def save_layout(self, name: str) -> dict[str, Any]:
        lay = self.require()
        if lay.bank:
            raise LayoutError("empty the App Bank first: a saved layout has to place every item")
        mem = {memory_key(n): lay.pins[n.id] for p in lay.pages for n in p if n.id in lay.pins and memory_key(n)}
        blob: dict[str, Any] = {"name": name.strip(), "saved": dt.datetime.now().isoformat(timespec="minutes"),
                                "state": lay.to_state(), "pins": mem, "grid": self.grid.to_dict(),
                                "model": (self.info or {}).get("ProductType") or ""}
        if lay.library is not None:
            blob["library"] = lay.to_library()
        self._layout_file(name).write_bytes(plistlib.dumps(blob, fmt=plistlib.FMT_BINARY))
        return {"name": blob["name"], "pages": len(lay.pages)}

    # A saved layout as a file, to move to another Mac or hand to someone. It is the saved
    # layout itself plus a marker and where it came from; importing reads nothing else from it.

    FILE_KIND, FILE_EXT, FILE_MAX = "homescreen-layout", ".homescreenlayout", 8 * 1024 * 1024

    def export_layout(self, name: str, to: str | Path | None = None) -> dict[str, Any]:
        f = self._layout_file(name)
        if not f.exists():
            raise LayoutError(f"no saved layout named {name!r}")
        blob = plistlib.loads(f.read_bytes())
        blob.update({"kind": self.FILE_KIND, "version": 1, "model": (self.info or {}).get("ProductType") or "",
                     "grid": self.grid.to_dict()})
        to = Path(to).expanduser() if to else Path.home() / "Downloads"
        if to.is_dir() or not to.suffix:
            to.mkdir(parents=True, exist_ok=True)
            base, n = _safe(blob.get("name") or name), 1
            out = to / f"{base}{self.FILE_EXT}"
            while out.exists():
                n += 1
                out = to / f"{base} {n}{self.FILE_EXT}"
        else:
            out = to
        out.write_bytes(plistlib.dumps(blob, fmt=plistlib.FMT_XML))
        return {"name": blob.get("name") or name, "path": str(out)}

    def import_layout(self, data: bytes, name: str | None = None) -> dict[str, Any]:
        """Add a layout file to this device's saved layouts. The file is only parsed and
        checked; nothing in the draft changes until the layout is loaded."""
        if len(data) > self.FILE_MAX:
            raise LayoutError("that file is too large to be a layout")
        try:
            blob = plistlib.loads(data)
            if not isinstance(blob, dict) or blob.get("kind") != self.FILE_KIND or not isinstance(blob.get("state"), list):
                raise ValueError
            probe = Layout(blob["state"], library=blob.get("library"))
        except Exception:
            raise LayoutError("that isn't a Homescreen layout file") from None
        if int(blob.get("version") or 1) > 1:
            raise LayoutError("that layout was made by a newer version of Homescreen")
        base = (name or str(blob.get("name") or "")).strip()[:60] or "Imported layout"
        taken = {x["name"].lower() for x in self.saved_layouts()}
        final, n = base, 1
        while final.lower() in taken or self._layout_file(final).exists():
            n += 1
            final = f"{base} {n}"
        keep = {"name": final, "saved": str(blob.get("saved") or ""), "state": blob["state"],
                "pins": {str(k): int(v) for k, v in (blob.get("pins") or {}).items()}}
        if isinstance(blob.get("library"), list):
            keep["library"] = blob["library"]
        if isinstance(blob.get("grid"), dict):
            keep["grid"] = {str(k): int(v) for k, v in blob["grid"].items() if isinstance(v, int)}
        keep["model"] = str(blob.get("model") or "")
        self._layout_file(final).write_bytes(plistlib.dumps(keep, fmt=plistlib.FMT_BINARY))
        theirs, mine = blob.get("grid") or {}, self.grid.to_dict()
        return {"name": final, "pages": len(blob["state"]) - 1,
                "apps": sum(1 for x in probe.nodes.values() if x.kind in ("app", "webclip")),
                "from_model": str(blob.get("model") or ""),
                "other_grid": bool(theirs) and any(theirs.get(k) != mine.get(k) for k in ("cols", "rows"))}

    def delete_layout(self, name: str) -> None:
        f = self._layout_file(name)
        if not f.exists():
            raise LayoutError(f"no saved layout named {name!r}")
        f.unlink()

    def load_layout(self, name: str) -> dict[str, Any]:
        """Arrange the draft like a saved layout, as one undoable step."""
        lay = self.require()
        f = self._layout_file(name)
        if not f.exists():
            raise LayoutError(f"no saved layout named {name!r}")
        return self._arrange_like(plistlib.loads(f.read_bytes()), name)

    # ---- layouts from your other devices ---------------------------------------------
    # Every device keeps its own saved layouts and draft on this Mac. One device can be
    # arranged like another: apps are matched by bundle id, apps this device doesn't have are
    # skipped, apps only this device has go to the App Library, this device's widgets stay on
    # their pages, and pages are re-flowed when the other screen holds more icons.

    def _other_key(self, device: str) -> str:
        key = _safe(str(device or ""))
        if not key.strip(".") or key == _safe(self.device_id or "unknown"):
            raise LayoutError("choose one of your other devices")
        return key

    def _other_draft(self, key: str) -> dict[str, Any] | None:
        for f in (self.dir / "drafts" / f"{key}.plist", self.dir / "draft.plist"):
            try:
                blob = plistlib.loads(f.read_bytes()) if f.exists() else None
            except Exception:
                blob = None
            if blob and _safe(str(blob.get("device") or "")) == key and isinstance(blob.get("state"), list):
                return blob
        return None

    def other_devices(self) -> list[dict[str, Any]]:
        """Other devices with something to copy: their saved layouts, and their current draft."""
        mine = _safe(self.device_id or "unknown")
        keys = {d.name for d in (self.dir / "layouts").glob("*") if d.is_dir()}
        keys |= {f.stem for f in (self.dir / "drafts").glob("*.plist")}
        try:
            shared = plistlib.loads((self.dir / "draft.plist").read_bytes()).get("device")
            keys.add(_safe(str(shared or "")))
        except Exception:
            pass
        out = []
        for key in sorted(keys - {mine, "", "unknown", "unselected"}):
            draft = self._other_draft(key)
            info = (draft or {}).get("info") or {}
            layouts = self._layouts_in(self.dir / "layouts" / key)
            if draft or layouts:
                out.append({"device": key, "name": info.get("DeviceName") or key, "model": info.get("ProductType") or "",
                            "current": bool(draft), "layouts": layouts})
        return out

    def copy_layout(self, device: str, name: str | None = None) -> dict[str, Any]:
        """Arrange the draft like another device: one of its saved layouts, or (no name) the
        arrangement in its draft. One undoable step; nothing is written until apply."""
        key = self._other_key(device)
        if name:
            f = self.dir / "layouts" / key / f"{_safe(name.strip())}.plist"
            if not f.exists():
                raise LayoutError(f"that device has no saved layout named {name!r}")
            blob = plistlib.loads(f.read_bytes())
            label = str(blob.get("name") or name)
        else:
            draft = self._other_draft(key)
            if draft is None:
                raise LayoutError("that device has no arrangement on this Mac yet; read it first")
            blob = {"state": draft["state"], "library": draft.get("library"), "grid": draft.get("grid"), "pins": {}}
            label = str((draft.get("info") or {}).get("DeviceName") or "the other device")
        return {**self._arrange_like(blob, label, foreign=True), "from_device": key}

    def _arrange_like(self, blob: dict[str, Any], name: str, foreign: bool = False) -> dict[str, Any]:
        lay = self.require()
        if lay.bank:
            raise LayoutError("empty the App Bank first")
        theirs = blob.get("grid") if isinstance(blob.get("grid"), dict) else None
        other_grid = bool(theirs) and any(theirs.get(k) != self.grid.to_dict().get(k) for k in ("cols", "rows"))
        saved = Layout(blob["state"], library=blob.get("library"), grid=self.grid)
        # where this device's widgets sit now: a layout from another device can't place them
        widget_at = {n.id: (k, i) for k, p in enumerate(lay.pages) for i, n in enumerate(p) if n.kind == "widget"}
        # what exists now: every app, web clip and widget in the draft, with its current data
        here = {n.id: n for n in lay.nodes.values() if n.kind in ("app", "webclip", "widget", "other")}
        used: set[str] = set()
        gone: list[str] = []

        def keep(nodes: list[Node], in_folder: bool = False) -> list[Any]:
            out = []
            for n in nodes:
                if n.kind == "folder":
                    pages = [keep(p, True) for p in n.children]
                    items = [x for p in pages for x in p]
                    if items:
                        k = self.grid.folder
                        out.append({**{a: b for a, b in n.raw.items() if a != "iconLists"}, "displayName": n.name,
                                    "iconLists": [items[i:i + k] for i in range(0, len(items), k)]})
                elif n.id in here and n.id not in used:
                    used.add(n.id)
                    out.append(Layout._unwrap(here[n.id]))
                elif n.kind in ("app", "webclip"):
                    gone.append(n.name)
            return out

        state = [keep(saved.dock)] + [keep(p) for p in saved.pages]
        state = [state[0]] + [p for p in state[1:] if p]
        library = None if lay.library is None else keep(saved.library or [])
        new = [n for i, n in here.items() if i not in used]
        extra_apps = [n for n in new if n.kind in ("app", "webclip")]
        extra_other = [n for n in new if n.kind not in ("app", "webclip")]
        if library is not None:
            library += [Layout._unwrap(n) for n in extra_apps]
            extra_apps = []
        before = self._snap()
        try:
            self.layout = Layout(state if len(state) > 1 else state + [[]], source=lay.source, library=library,
                                 source_library=lay.source_library, source_pins=lay.source_pins, grid=lay.grid)
            now = self.layout
            if foreign:                              # this device's widgets keep their page and place
                for n in sorted((x for x in extra_other if x.id in widget_at), key=lambda x: widget_at[x.id]):
                    k, i = widget_at[n.id]
                    while len(now.pages) <= k:
                        now.pages.append([])
                    now.pages[k].insert(min(i, len(now.pages[k])), now._wrap(Layout._unwrap(n), "new"))
                extra_other = [x for x in extra_other if x.id not in widget_at]
            tail: list[Node] | None = None          # not in the saved layout: new pages at the end
            for n in extra_other + extra_apps:
                node = now._wrap(Layout._unwrap(n), "new")
                if tail is None or sum(x.slots for x in tail) + node.slots > now.page_slots:
                    tail = []
                    now.pages.append(tail)
                tail.append(node)
            now.pages = [p for p in now.pages if p] or [[]]
            if not other_grid:                       # gaps only mean something on the same grid
                node_pins(now, {k: int(v) for k, v in (blob.get("pins") or {}).items()}, by_memory=True)
            moved = reflow(now)
            now.pages = [p for p in now.pages if p] or [[]]
            now.tidy_pins()
            problems = now.validate()
        except Exception:
            self._load_snap(before)
            raise
        self._undo.append(before)
        del self._undo[:-MAX_UNDO]
        self._redo.clear()
        self._save_draft()
        return {"name": blob.get("name", name), "pages": len(now.pages), "no_longer_installed": sorted(set(gone)),
                "new_since_saved": sorted(n.name for n in new if not (foreign and n.kind == "widget")),
                "other_grid": other_grid, "reflowed": moved, "problems": problems}

    # ---- app types ----------------------------------------------------------------

    @property
    def _type_memory_path(self) -> Path:
        return self.dir / "type-corrections.json"

    def type_memory(self) -> dict[str, dict[str, str]]:
        """Corrections made in the folder editor: {"apps": {bundle id: folder name, "" = leave
        loose}, "names": {type: the name this person gave that folder}}."""
        m = self._json_file(self._type_memory_path, {})
        return {"apps": dict(m.get("apps") or {}), "names": dict(m.get("names") or {})}

    def remember_types(self, apps: dict[str, str] | None = None, names: dict[str, str] | None = None,
                       forget: bool = False) -> dict[str, dict[str, str]]:
        m = {"apps": {}, "names": {}} if forget else self.type_memory()
        m["apps"].update({str(k): str(v) for k, v in (apps or {}).items()})
        for k, v in (names or {}).items():
            if str(v).strip() and str(v).strip() != k:
                m["names"][str(k)] = str(v).strip()
            else:
                m["names"].pop(str(k), None)
        self._type_memory_path.write_text(json.dumps(m, indent=1, sort_keys=True))
        return m

    async def app_types(self, genres: dict[str, str] | None = None) -> dict[str, str]:
        """A type (Social, Games, Finance, ...) for every app in the draft, worked out on this
        Mac: the category each app declares (read from the device), a built-in table of
        well-known apps, any App Store genres already cached, then its name. Apps that fit no
        type are left out. genres: App Store genres to use as well (see organize.fetch_categories).
        Corrections the person made in the folder editor come first."""
        lay = self.require()
        if self._installed is None and hasattr(self.source, "installed_apps"):
            try:
                self._installed = await self.source.installed_apps()
            except Exception:
                self._installed = None  # not connected: the other signals still work
        cache = self.dir / "categories.json"
        cached = json.loads(cache.read_text()) if cache.exists() else {}
        cached.update(genres or {})
        memory = self.type_memory()
        out: dict[str, str] = {}
        for n in lay.nodes.values():
            if n.kind != "app" or not n.bundle_id:
                continue
            if n.bundle_id in memory["apps"]:
                if memory["apps"][n.bundle_id]:
                    out[n.id] = memory["apps"][n.bundle_id]
                continue
            declared = ((self._installed or {}).get(n.bundle_id) or {}).get("LSApplicationCategoryType")
            t = apptypes.classify(n.bundle_id, n.name, declared, cached.get(n.bundle_id))
            if t:
                out[n.id] = memory["names"].get(t, t)
        return out

    # ---- persistence ------------------------------------------------------------

    @property
    def draft_path(self) -> Path:
        if self._draft_key:
            (self.dir / "drafts").mkdir(exist_ok=True)
            return self.dir / "drafts" / f"{_safe(self._draft_key)}.plist"
        return self.dir / "draft.plist"

    def _dev_dir(self, kind: str) -> Path:
        p = self.dir / kind / _safe(self.device_id or "unknown")
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _save_draft(self) -> None:
        assert self.layout is not None
        blob = {"device": self.device_id, "info": self.info, "source": self.layout.source, "state": self.layout.to_state(),
                "source_library": self.layout.source_library, "library": self.layout.to_library(),
                "bank": self.layout.to_bank(), "pins": self.layout.pins, "source_pins": self.layout.source_pins,
                "grid": self.grid.to_dict()}
        blob = {k: v for k, v in blob.items() if v is not None}  # plists have no null
        self.draft_path.write_bytes(plistlib.dumps(blob, fmt=plistlib.FMT_BINARY))

    def _load_draft(self) -> None:
        if self.draft_path.exists():
            blob = plistlib.loads(self.draft_path.read_bytes())
            self.device_id = blob["device"]
            self.info = blob.get("info", {})
            self.grid = Grid(**blob["grid"]) if "grid" in blob else Grid()
            self.layout = Layout(blob["state"], source=blob["source"], library=blob.get("library"),
                                 source_library=blob.get("source_library"), bank=blob.get("bank"),
                                 pins=blob.get("pins"), source_pins=blob.get("source_pins"), grid=self.grid)

    def require(self) -> Layout:
        if self.layout is None:
            raise LayoutError("no layout loaded yet; call read first")
        self.layout.locked = self.locked_ids(self.layout)   # what is pinned in place, for the arrangers
        return self.layout

    def edited(self) -> None:
        self._save_draft()

    # ---- edits with undo ----------------------------------------------------------

    def _snap(self) -> tuple[Any, ...]:
        lay = self.require()
        return (copy.deepcopy(lay.to_state()), copy.deepcopy(lay.to_library()), copy.deepcopy(lay.to_bank()),
                dict(lay.pins))

    def _load_snap(self, snap: tuple[Any, ...]) -> None:
        lay = self.require()
        self.layout = Layout(snap[0], lay.page_slots, lay.dock_slots, source=lay.source,
                             library=snap[1], source_library=lay.source_library, bank=snap[2],
                             pins=snap[3], source_pins=lay.source_pins, grid=lay.grid)

    def _named_pins(self) -> dict[frozenset[str], str]:
        """Pinned folders that are remembered by name, as {the apps inside: name}."""
        lay = self.layout
        if lay is None:
            return {}
        ids = self.locked_ids(lay)
        return {frozenset(c.id for p in n.children for c in p): n.name for page in lay.pages for n in page
                if n.id in ids and n.kind == "folder" and self._lock_key(n).startswith("name:")}

    def _follow_renames(self, named: dict[frozenset[str], str]) -> None:
        """A pinned folder that was renamed (or had a rename undone) stays pinned."""
        lay = self.layout
        if not named or lay is None:
            return
        now = {frozenset(c.id for p in n.children for c in p): n.name
               for page in lay.pages for n in page if n.kind == "folder"}
        moved = {old: now[kids] for kids, old in named.items() if kids in now and now[kids] != old}
        if moved:
            keys = (self._locked_keys() - {f"name:{o}" for o in moved}) | {f"name:{n}" for n in moved.values()}
            self._locked_path.write_text(json.dumps(sorted(keys), indent=1))

    def edit(self, fn: Callable[[Layout], Any]) -> Any:
        """Run fn on the draft as one undoable step. If it raises, the draft is left untouched."""
        before = self._snap()
        lay = self.require()
        named = self._named_pins()
        try:
            out = fn(lay)
        except Exception:
            self._load_snap(before)
            raise
        self._follow_renames(named)
        self._undo.append(before)
        del self._undo[:-MAX_UNDO]
        self._redo.clear()
        self._save_draft()
        return out

    def undo(self) -> bool:
        if not self._undo:
            return False
        named = self._named_pins()
        self._redo.append(self._snap())
        self._load_snap(self._undo.pop())
        self._follow_renames(named)
        self._save_draft()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        named = self._named_pins()
        self._undo.append(self._snap())
        self._load_snap(self._redo.pop())
        self._follow_renames(named)
        self._save_draft()
        return True

    def load_usage(self, days: int = 30) -> dict[str, Any]:
        from . import usage
        lay = self.require()
        known = {n.bundle_id for n in lay.nodes.values() if n.bundle_id}
        self.usage = usage.load(known, days)
        self._record_usage()
        return self.usage

    async def load_device_usage(self) -> dict[str, Any]:
        """Usage from the device's own memory reports (no Screen Time sync needed)."""
        from . import usage
        lay = self.require()
        if not hasattr(self.source, "memory_reports"):
            self.usage = {"ok": False, "error": "This source can't report usage."}
            return self.usage
        files = await self.source.memory_reports(self._dev_dir("usage"))
        apps = await self.source.installed_apps()
        known = {n.bundle_id for n in lay.nodes.values() if n.bundle_id}
        self.usage = usage.from_memory_reports(files, apps, known)
        self._record_usage()
        return self.usage

    # ---- usage history -----------------------------------------------------------
    # One record per day and source each time usage is read, and one per apply, kept per
    # device on this Mac. Trends compare the newest record with an older one.

    def _now(self) -> dt.datetime:
        return dt.datetime.now()

    def _history(self, kind: str) -> list[dict[str, Any]]:
        rows = self._json_file(self._dev_dir("history") / f"{kind}.json", [])
        return rows if isinstance(rows, list) else []

    def _write_history(self, kind: str, rows: list[dict[str, Any]]) -> None:
        (self._dev_dir("history") / f"{kind}.json").write_text(json.dumps(rows[-400:]))

    def _record_usage(self) -> None:
        from . import usage
        u = self.usage
        if not u or not u.get("ok") or self.layout is None:
            return
        counts, unit = usage.measure(u)
        src = self.layout.original()
        now = self._now()
        row = {"date": now.date().isoformat(), "t": int(now.timestamp()), "source": u.get("source", "mac"),
               "unit": unit, "days": u.get("days"), "counts": {b: c for b, c in counts.items() if c > 0},
               "swipes": usage.swipes(src, u["opens"]), "taps": usage.folder_taps(src, u["opens"]),
               "pages": len(src.pages)}
        rows = [r for r in self._history("usage") if (r.get("date"), r.get("source")) != (row["date"], row["source"])]
        self._write_history("usage", rows + [row])
        self._json_write(self._dev_dir("prefs") / "usage-source.json", {"source": row["source"]})

    def _json_write(self, path: Path, value: Any) -> None:
        path.write_text(json.dumps(value))

    def usage_source(self) -> str | None:
        """The usage source this device was last read with ('device' or 'mac'), if any."""
        return self._json_file(self._dev_dir("prefs") / "usage-source.json", {}).get("source")

    def _record_apply(self, before: int, after: int, pages: int) -> None:
        now = self._now()
        self._write_history("applies", self._history("applies") + [
            {"date": now.date().isoformat(), "t": int(now.timestamp()), "swipes_before": before,
             "swipes_after": after, "pages": pages}])

    def trends(self, top: int = 6) -> dict[str, Any]:
        """How usage and swipes have moved between the times usage was read."""
        rows = self._history("usage")
        applies = self._history("applies")
        out: dict[str, Any] = {"ok": False, "readings": len(rows), "applies": applies[-20:],
                               "series": [{k: r.get(k) for k in ("date", "swipes", "taps", "source", "pages")} for r in rows]}
        if not rows:
            return {**out, "error": "No usage has been read for this device yet."}
        last = rows[-1]
        same = [r for r in rows[:-1] if r.get("source") == last.get("source")]
        out["series"] = [s for s in out["series"] if s["source"] == last.get("source")]
        out.update(unit=last.get("unit"), source=last.get("source"), latest=last.get("date"))
        if not same:
            return {**out, "error": "Trends appear once usage has been read on two different days."}
        week = (dt.date.fromisoformat(last["date"]) - dt.timedelta(days=7)).isoformat()
        older = [r for r in same if r["date"] <= week]
        prev = older[-1] if older else same[0]
        names = {n.bundle_id or n.id: n.name for n in self.layout.nodes.values()} if self.layout else {}
        now_c, then_c = last.get("counts") or {}, prev.get("counts") or {}
        moves = [{"id": b, "name": names.get(b, b), "now": now_c.get(b, 0), "then": then_c.get(b, 0),
                  "change": now_c.get(b, 0) - then_c.get(b, 0)}
                 for b in set(now_c) | set(then_c) if not names or b in names]
        up = sorted((m for m in moves if m["change"] > 0), key=lambda m: -m["change"])
        down = sorted((m for m in moves if m["change"] < 0), key=lambda m: m["change"])
        return {**out, "ok": True, "since": prev["date"], "rising": up[:top], "falling": down[:top],
                "new": [m["name"] for m in up if m["then"] == 0][:top],
                "quiet": [m["name"] for m in down if m["now"] == 0][:top],
                "swipes_then": prev.get("swipes"), "swipes_now": last.get("swipes")}

    # ---- a nudge to optimise again -----------------------------------------------

    NUDGE_PCT, NUDGE_SWIPES = 10, 25

    def potential(self) -> dict[str, Any] | None:
        """What Optimize would save on the draft as it stands, from the usage loaded now."""
        from . import usage
        lay, u = self.layout, self.usage
        if lay is None or not u or not u.get("ok") or lay.bank:
            return None
        key = (lay.token(), id(u))
        if getattr(self, "_potential", (None, None))[0] != key:
            try:
                trial = Layout(lay.to_state(), lay.page_slots, lay.dock_slots, library=lay.to_library(), grid=self.grid)
                trial.locked = self.locked_ids(trial)       # what Optimize would really do: pins stay put
                res = usage.optimize(trial, u["opens"])
                before, after = usage.swipes(lay, u["opens"]), usage.swipes(trial, u["opens"])
                val = {"saved": max(0, before - after), "pct": round((before - after) * 100 / before) if before else 0,
                       "swipes": before, "days": u.get("days")}
                del res
            except Exception:
                val = None
            self._potential = (key, val)
        return self._potential[1]

    def nudge(self) -> dict[str, Any] | None:
        """Worth telling the person about? Only for an untouched draft, a saving that matters,
        and not while they have asked not to be reminded."""
        p = self.potential()
        if not p or not self.settings().get("nudge", True) or self.layout.diff()["items_moved"]:
            return None
        if p["pct"] < self.NUDGE_PCT or p["saved"] < self.NUDGE_SWIPES:
            return None
        if self._json_file(self._dev_dir("prefs") / "nudge.json", {}).get("until", 0) > self._now().timestamp():
            return None
        applies = self._history("applies")
        return {**p, "last_apply": applies[-1]["date"] if applies else None}

    def snooze_nudge(self, days: int = 7) -> None:
        self._json_write(self._dev_dir("prefs") / "nudge.json",
                         {"until": int((self._now() + dt.timedelta(days=days)).timestamp())})

    # ---- clean-up suggestions ----------------------------------------------------

    async def cleanup(self) -> dict[str, Any]:
        """Apps with no recorded use in the usage window, largest first, with the storage each
        takes when the device reports it. A list to read: nothing is removed or changed."""
        from . import usage
        lay, u = self.require(), self.usage
        if not u or not u.get("ok"):
            raise LayoutError("read app usage first")
        counts, unit = usage.measure(u)
        sizes: dict[str, dict[str, Any]] | None = None
        if hasattr(self.source, "app_sizes"):
            try:
                sizes = await self.source.app_sizes()
            except Exception:
                sizes = None
        where, keep = lay.positions(), set(self.protected())
        items = []
        for n in lay.nodes.values():
            b = n.bundle_id
            if n.kind != "app" or not b or counts.get(b, 0) > 0 or b in keep or n.id in keep:
                continue
            if sizes is not None and b not in sizes:
                continue        # built in, or not a user-installed app: nothing to reclaim
            if sizes is None and b.startswith("com.apple."):
                continue
            s = (sizes or {}).get(b) or {}
            app, data = int(s.get("StaticDiskUsage") or 0), int(s.get("DynamicDiskUsage") or 0)
            items.append({"id": n.id, "name": n.name, "where": where.get(n.id, ""), "app_bytes": app,
                          "data_bytes": data, "bytes": app + data})
        items.sort(key=lambda x: (-x["bytes"], x["name"].lower()))
        return {"ok": True, "items": items, "total_bytes": sum(x["bytes"] for x in items), "sizes": sizes is not None,
                "unit": unit, "days": u.get("days"), "source": u.get("source", "mac")}

    def history(self) -> dict[str, int]:
        return {"undo": len(self._undo), "redo": len(self._redo)}

    # ---- read -------------------------------------------------------------------

    # ---- widget element ids -------------------------------------------------------------
    # A widget's link to its configuration is its element id (userSelectedElementIdentifier over
    # USB). iOS can drop it, so every id ever seen is remembered per widget (by displayIdentifier)
    # and put back on write.

    @property
    def _widget_ids_path(self) -> Path:
        return self._dev_dir("widgets") / "element-ids.json"

    def _remember_widget_ids(self, state: list[Any]) -> None:
        import json
        known = json.loads(self._widget_ids_path.read_text()) if self._widget_ids_path.exists() else {}
        for w in _widgets(state):
            if w.get("displayIdentifier") and w.get("userSelectedElementIdentifier"):
                known[w["displayIdentifier"]] = w["userSelectedElementIdentifier"]
        self._widget_ids_path.write_text(json.dumps(known, indent=1, sort_keys=True))

    def _restore_widget_ids(self, state: list[Any]) -> list[Any]:
        import json
        if not self._widget_ids_path.exists():
            return state
        known = json.loads(self._widget_ids_path.read_text())
        state = copy.deepcopy(state)
        for w in _widgets(state):
            if not w.get("userSelectedElementIdentifier") and known.get(w.get("displayIdentifier")):
                w["userSelectedElementIdentifier"] = known[w["displayIdentifier"]]
        return state

    # ---- web clip memory -----------------------------------------------------------------
    # Web clips kept off the Home Screen aren't installed apps, so the installed-app list can't
    # put them in the App Library, and USB never reports them. A write that leaves one out makes
    # iOS put it in the first free cell on a page. So every web clip ever seen is remembered per
    # phone, and one that isn't on the Home Screen is sent in the App Library.

    @property
    def _webclips_path(self) -> Path:
        return self._dev_dir("webclips") / "seen.json"

    def _known_webclips(self) -> dict[str, dict[str, str]]:
        return json.loads(self._webclips_path.read_text()) if self._webclips_path.exists() else {}

    def _remember_webclips(self, state: list[Any], library: list[Any] | None) -> None:
        known = self._known_webclips()
        before = len(known)
        for n in Layout(state, library=library).nodes.values():
            if n.kind == "webclip":
                known[n.id] = {k: n.raw[k] for k in ("displayIdentifier", "displayName", "webClipURL")
                               if isinstance(n.raw.get(k), str)}
        if len(known) != before:
            self._webclips_path.write_text(json.dumps(known, indent=1, sort_keys=True))

    def _with_webclips(self, state: list[Any], library: list[Any] | None) -> list[Any] | None:
        """library plus every remembered web clip that isn't on the Home Screen."""
        if library is None:
            return None
        here = {n.id for n in Layout(state, library=library).nodes.values()}
        return library + [dict(w) for i, w in sorted(self._known_webclips().items()) if i not in here]

    async def _read_source(self) -> tuple[list[Any], list[Any] | None]:
        state, library = await self.source.read()
        self._remember_widget_ids(state)
        self._remember_webclips(state, library)
        return state, self._with_webclips(state, library)

    # ---- gap memory ----------------------------------------------------------------------
    # The phone never reports gaps over USB, and a write without them closes every gap. So the
    # gaps set in Homescreen are remembered per phone and sent again on every write.

    @property
    def _gaps_path(self) -> Path:
        return self._dev_dir("gaps") / "pins.json"

    def _remember_gaps(self, lay: Layout) -> None:
        mem = {}
        for page in lay.pages:
            for n in page:
                key = memory_key(n)
                if key and n.id in lay.pins:
                    mem[key] = lay.pins[n.id]
        self._gaps_path.write_text(json.dumps(mem, indent=1, sort_keys=True))

    def _layout_from(self, state: list[Any], library: list[Any] | None) -> Layout:
        """A Layout with gaps: from the source when it can report them, else from memory."""
        lay = Layout(state, library=library, grid=self.grid)
        reported = getattr(self.source, "pins", None)
        if reported is not None:
            node_pins(lay, reported)
        elif self._gaps_path.exists():
            node_pins(lay, json.loads(self._gaps_path.read_text()), by_memory=True)
        return Layout(state, library=library, pins=lay.pins, grid=self.grid)

    @property
    def gaps_readable(self) -> bool:
        return getattr(self.source, "pins", None) is not None

    async def read(self) -> dict[str, Any]:
        info = await self.source.info()
        self.device_id = info.get("UniqueDeviceID") or self.source.name
        self.info = {k: v for k, v in info.items() if k in ("DeviceName", "ProductType", "ProductVersion")}
        self.grid = Grid.from_metrics(info.get("icon_metrics"))
        self._installed = None
        state, library = await self._read_source()
        reads = self._dev_dir("reads")
        (reads / f"{_stamp()}.plist").write_bytes(_pack(state, library))
        for old in sorted(reads.glob("*.plist"))[:-KEEP_READS]:
            old.unlink()
        self.layout = self._layout_from(state, library)
        self._undo.clear()
        self._redo.clear()
        self._save_draft()
        return {"device": {k: v for k, v in info.items() if k != "UniqueDeviceID"},
                "grid": self.grid.to_dict(), "support": self.support(),
                **self.layout.summary()["counts"]}

    def reset(self) -> None:
        self.edit(lambda lay: None)  # records an undo step for the reset
        self.layout = self.require().original()
        self._save_draft()

    # ---- icons ------------------------------------------------------------------

    async def icon(self, bundle_id: str) -> bytes | None:
        cache = self._dev_dir("icons") / f"{_safe(bundle_id)}.png"
        if cache.exists():
            return cache.read_bytes()
        png = await self.source.icon_png(bundle_id)
        if png:
            cache.write_bytes(png)
        return png

    async def icon_colors(self, ids: list[str] | None = None) -> dict[str, Any]:
        lay = self.require()
        ids = ids or [i for i in lay.leaf_ids() if lay.nodes[i].bundle_id]
        out: dict[str, Any] = {}
        for i in ids:
            node = lay.get(i)
            png = await self.icon(node.bundle_id) if node.bundle_id else None
            out[i] = {"name": node.name, **(colors.dominant(png) if png else {"family": "unknown"})}
        return out

    # ---- write ------------------------------------------------------------------

    def _backup(self, state: list[Any], library: list[Any] | None, label: str,
                pins: list[dict[str, int]] | None = None) -> Path:
        p = self._dev_dir("backups") / f"{_stamp()}-{label}.plist"
        p.write_bytes(_pack(state, library, pins))
        return p

    async def _write_verified(self, target: list[Any], target_lib: list[Any] | None,
                              label: str, pins: list[dict[str, int]] | None = None) -> dict[str, Any]:
        current, current_lib = await self._read_source()
        backup = self._backup(current, current_lib, label,
                              pins_by_page(self._layout_from(current, current_lib)))
        target = self._restore_widget_ids(target)
        if target_lib is not None:
            target_lib = self._with_webclips(target, target_lib)
        # A backup made before the App Library was tracked has no library list; judge the
        # result on dock and pages only (the source keeps unlisted apps in the library).
        lib_known = target_lib is not None
        try:
            await self.source.write(target, target_lib, pins)
        except Exception as e:
            # A lost response doesn't tell us whether the write landed. Look, don't retry.
            after, after_lib = await self._read_source()
            want_pins = {k: v for page in pins or [] for k, v in page.items()}
            got_pins = getattr(self.source, "pins", None)
            landed = (placed_structure(after, after_lib if lib_known else None,
                                       want_pins if got_pins is None else got_pins, self.grid)
                      == placed_structure(target, target_lib, want_pins, self.grid))
            return {"ok": landed, "backup": backup.name,
                    "error": f"write call failed ({e}); re-read shows the new layout "
                             f"{'DID' if landed else 'did NOT'} land. Not retrying."}
        after, after_lib = await self._read_source()
        want_pins = {k: v for page in pins or [] for k, v in page.items()}
        # the phone can't report gaps; there the written gaps are taken as given and the order checked
        got_pins = getattr(self.source, "pins", None)
        got_pins = want_pins if got_pins is None else got_pins
        ok = (placed_structure(after, after_lib if lib_known else None, got_pins, self.grid)
              == placed_structure(target, target_lib, want_pins, self.grid))
        res: dict[str, Any] = {"ok": ok, "backup": backup.name}
        if after_lib is not None:
            res["app_library_only"] = len(after_lib)
        if not ok:
            want = Layout(target, library=target_lib, grid=self.grid)
            got = Layout(after, library=after_lib if lib_known else None, grid=self.grid)
            wp, gp = want.positions(), got.positions()
            res["mismatches"] = {
                "added_by_ios": sorted(set(gp) - set(wp)),
                "missing": sorted(set(wp) - set(gp)),
                "moved": {k: f"wanted {wp[k]}, got {gp[k]}" for k in wp
                          if k in gp and wp[k] != gp[k] and not k.startswith(("folder:", "widget:"))},
                "pages": f"wanted {len(target) - 1}, got {len(after) - 1}",
            }
            surfaced = [got.nodes[i].name for i in res["mismatches"]["added_by_ios"]
                        if got.nodes[i].kind == "webclip"]
            if surfaced:
                # remembered now, so the next write keeps them in the App Library
                res["hidden_webclips"] = surfaced
                res["hint"] = ("iOS put web clips it had never reported into free spots. They're "
                               "remembered now: move them to the App Library and apply again.")
        if ok:
            # remember the gaps that were just written (the phone won't report them back)
            written = Layout(after, library=after_lib, grid=self.grid)
            node_pins(written, {k: v for page in pins or [] for k, v in page.items()})
            self._remember_gaps(written)
        self.layout = self._layout_from(after, after_lib)
        self._undo.clear()
        self._redo.clear()
        self._save_draft()
        return res

    # ---- the device changed between read and apply -----------------------------------
    # Apps install, update and get removed in the background, which changes the App Library
    # while a draft is open. That is harmless, so the draft takes those changes on and the apply
    # goes ahead. Anything else (an icon moved on the device itself) can't be merged safely: the
    # apply stops and says exactly what changed.

    def _phone_change(self, lay: Layout, now: list[Any], now_lib: list[Any] | None) -> dict[str, Any]:
        was = Layout(lay.source, library=lay.source_library, grid=self.grid)
        cur = Layout(now, library=now_lib, grid=self.grid)
        apps = lambda l: {i: n for i, n in l.nodes.items() if n.kind in ("app", "webclip")}   # noqa: E731
        a, b = apps(was), apps(cur)
        wp, cp = was.positions(), cur.positions()
        return {"installed": sorted(set(b) - set(a)), "removed": sorted(set(a) - set(b)),
                "moved": {i: (wp[i], cp[i]) for i in sorted(set(a) & set(b)) if wp.get(i) != cp.get(i)},
                "library_lost": lay.source_library is not None and now_lib is None,
                "library_found": lay.source_library is None and now_lib is not None,
                "pages_same": structure(now, None) == structure(lay.source, None),
                "names": {i: n.name for i, n in {**a, **b}.items()}, "now": cur}

    def _adopt_phone_change(self, lay: Layout, now: list[Any], now_lib: list[Any] | None) -> dict[str, Any]:
        ch = self._phone_change(lay, now, now_lib)
        name = lambda i: ch["names"].get(i, i)                       # noqa: E731
        dev = "iPad" if str((self.info or {}).get("ProductType") or "").startswith("iPad") else "iPhone"
        placed = [i for i in ch["removed"] if i in lay.nodes and lay.nodes[i] not in (lay.library or [])]
        if ch["pages_same"] and not ch["library_lost"] and not ch["library_found"] and not placed:
            # only the App Library changed: take it on
            for i in ch["removed"]:
                if i in lay.nodes:
                    lay.library.remove(lay.nodes[i])
                    lay.pins.pop(i, None)
                    del lay.nodes[i]
            for i in ch["installed"]:
                if i not in lay.nodes:
                    lay.library.append(lay._wrap(Layout._unwrap(ch["now"].nodes[i]), "library"))
            lay.source, lay.source_library = now, now_lib
            self._save_draft()
            return {"installed": [name(i) for i in ch["installed"]], "removed": [name(i) for i in ch["removed"]]}
        bits = []
        few = lambda xs: ", ".join(xs[:6]) + (f" and {len(xs) - 6} more" if len(xs) > 6 else "")   # noqa: E731
        if ch["library_lost"]:
            bits.append("it did not report its App Library this time")
        if ch["library_found"]:
            bits.append("it now reports its App Library, which it didn't before")
        if placed:
            bits.append(f"removed from the {dev} but placed in your draft: {few([name(i) for i in placed])}")
        moved = [f"{name(i)} ({a} to {b})" for i, (a, b) in ch["moved"].items() if "App Library" not in (a, b) or a != b]
        if moved and not ch["pages_same"]:
            bits.append(f"moved on the {dev}: {few(moved)}")
        if ch["installed"] and not ch["pages_same"]:
            bits.append(f"installed: {few([name(i) for i in ch['installed']])}")
        if ch["removed"] and not placed and not ch["pages_same"]:
            bits.append(f"removed: {few([name(i) for i in ch['removed']])}")
        if not bits:
            bits.append("a folder or widget changed")
        raise LayoutError(f"The {dev}'s layout changed since it was read, so nothing was written. What changed: "
                          f"{'; '.join(bits)}. Click Read {dev} and make your edits again.")

    async def apply(self, token: str) -> dict[str, Any]:
        lay = self.require()
        if token != lay.token():
            raise LayoutError("token doesn't match the current draft; run diff and use its apply_token")
        problems = lay.validate()
        if problems:
            raise LayoutError(f"draft has problems, not applying: {problems}")
        now, now_lib = await self._read_source()
        adopted = None
        if structure(now, now_lib) != structure(lay.source, lay.source_library):
            adopted = self._adopt_phone_change(lay, now, now_lib)     # raises when the edits can't carry over
        from . import usage
        opens = self.usage["opens"] if self.usage and self.usage.get("ok") else None
        was = (usage.swipes(lay.original(), opens), usage.swipes(lay, opens), len(lay.pages)) if opens else None
        res = await self._write_verified(lay.to_state(), lay.to_library(), "before-apply", self._pins_to_write(lay))
        if adopted and (adopted["installed"] or adopted["removed"]):
            res["changed_on_device"] = adopted         # apps installed or removed while the draft was open
        if was and res.get("ok"):
            self._record_apply(*was)
        return res

    def backups(self) -> list[str]:
        return sorted(p.name for p in self._dev_dir("backups").glob("*.plist"))

    async def restore(self, name: str) -> dict[str, Any]:
        p = self._dev_dir("backups") / name
        if not p.exists() or p.parent != self._dev_dir("backups"):
            raise LayoutError(f"no backup named {name!r}")
        data = p.read_bytes()
        pins = _unpack_pins(data) if compat.supports_gaps(self.info.get("ProductVersion")) else None
        return await self._write_verified(*_unpack(data), "before-restore", pins)
