"""Terminal commands. The human-side path for applying and restoring."""

from __future__ import annotations

import argparse
import asyncio
import json
import plistlib
import sys

from .model import LayoutError
from .config import DATA, session


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _confirm(msg: str) -> bool:
    return input(f"{msg} Type yes to continue: ").strip().lower() == "yes"


async def run(args: argparse.Namespace) -> int:
    s = session()
    if args.cmd == "read":
        _print(await s.read())
    elif args.cmd == "show":
        _print(s.require().summary())
    elif args.cmd == "diff":
        _print(s.require().diff())
    elif args.cmd == "preview":
        from . import preview
        print(await preview.render(s, DATA / "preview.html"))
    elif args.cmd == "apply":
        d = s.require().diff()
        print(f"{d['items_moved']} items moved, pages {d['pages_before']} -> {d['pages_after']}.")
        if not _confirm("This writes the draft to the phone (a backup is saved first)."):
            return 1
        _print(await s.apply(args.token))
    elif args.cmd == "backups":
        print("\n".join(s.backups()) or "no backups yet")
    elif args.cmd == "restore":
        if not _confirm(f"This writes backup {args.name} to the phone."):
            return 1
        _print(await s.restore(args.name))
    elif args.cmd == "folder":
        lay = s.require()
        if args.action == "list":
            pos = lay.positions()
            _print([{"id": n.id, "name": n.name, "apps": sum(len(p) for p in n.children), "where": pos.get(n.id)}
                    for n in lay.nodes.values() if n.kind == "folder" and n.id in pos])
        elif args.action == "create":
            fid = s.edit(lambda l: l.create_folder(args.name, args.apps, f"page:{args.page or max(len(l.pages), 1)}"))
            print(f"created {fid}")
        elif args.action == "rename":
            s.edit(lambda l: l.rename_folder(args.id, args.name))
            print(f"renamed {args.id} to {args.name}")
        elif args.action == "delete":
            s.edit(lambda l: l.delete_folder(args.id, "library" if args.to_library else "page"))
            print(f"deleted {args.id}")
        if args.action != "list":
            print("Draft changed. Run `homescreen diff` to review it.")
    elif args.cmd == "pin":
        if args.action == "add":
            s.lock(args.ids, True)
        elif args.action == "remove":
            s.lock(args.ids, False)
        elif args.action == "clear":
            s.unlock_all()
        _print(s.pinned())
    elif args.cmd == "layouts":
        if args.action == "list":
            _print(s.saved_layouts())
        elif args.action == "save":
            _print(s.save_layout(args.name))
        elif args.action == "load":
            _print(s.load_layout(args.name))
            print("Draft changed. Run `homescreen diff` to review it.")
        elif args.action == "delete":
            s.delete_layout(args.name)
            print(f"deleted {args.name}")
        elif args.action == "export":
            print(s.export_layout(args.name, args.path)["path"])
        elif args.action == "import":
            from pathlib import Path
            _print(s.import_layout(Path(args.name).expanduser().read_bytes()))
    elif args.cmd == "wifi":
        if not hasattr(s.source, "wifi"):
            print("this source has no Wi-Fi switch")
            return 1
        w = await (s.source.set_wifi(args.state == "on") if args.state in ("on", "off") else s.source.wifi())
        print(f"Wi-Fi connection is {'on' if w['enabled'] else 'off'}; connected now over {w['connection']}")
        if args.state == "on":
            print("You can unplug the cable. Keep the device awake and on the same network as this Mac.")
    elif args.cmd == "trends":
        _print(s.trends())
    elif args.cmd == "cleanup":
        s.require()
        if not (s.usage or {}).get("ok"):
            try:
                await s.load_device_usage()
            except Exception:
                pass
            if not (s.usage or {}).get("ok"):
                s.load_usage()
        r = await s.cleanup()
        mb = lambda b: f"{b / 1e6:8.0f} MB" if r["sizes"] else ""
        for x in r["items"]:
            print(f"{mb(x['bytes'])}  {x['name']}  ({x['where']})")
        print(f"{len(r['items'])} apps with no recorded use in {r['days']} days"
              + (f", {r['total_bytes'] / 1e9:.1f} GB in all" if r["sizes"] else "") + ". Nothing was removed.")
    elif args.cmd == "version":
        from . import __version__, updates
        print(f"homescreen {__version__}")
        if args.check:
            u = updates.check()
            print(u.get("error") or (f"version {u['latest']} is available: {u['url']}" if u["newer"]
                                     else "you have the latest version"))
    elif args.cmd == "doctor":
        return await doctor(s)
    elif args.cmd == "probe":
        # Dump the raw icon state in every format version, to learn what this iOS exposes
        # (e.g. whether App Library-only apps are marked somewhere).
        out = DATA / "probe"
        out.mkdir(parents=True, exist_ok=True)
        info = await s.source.info()
        (out / "info.json").write_text(json.dumps(info, indent=2, default=str))
        if not hasattr(s.source, "read_raw"):
            print("probe only applies to a USB phone")
            return 1
        for fv in (None, "1", "2", "3", "4", "5"):
            try:
                raw = await s.source.read_raw(fv)
                (out / f"state-fv{fv}.plist").write_bytes(plistlib.dumps(raw, fmt=plistlib.FMT_XML))
                kind = (f"DICT with keys {sorted(raw)}" if isinstance(raw, dict)
                        else f"list of {len(raw)}")
                lib = "  <-- has App Library ('ignored')" if isinstance(raw, dict) and "ignored" in raw else ""
                print(f"formatVersion {fv}: {kind}{lib}")
            except Exception as e:
                print(f"formatVersion {fv}: failed ({e})")
        print("If a version shows the App Library, use it: HOMESCREEN_FORMAT=<version>")
        print(f"saved to {out}")
    return 0


async def doctor(s) -> int:
    """Read-only check of how this device and iOS version work with Homescreen."""
    from . import compat
    from .model import Grid, Layout
    info = await s.source.info()
    version, model = info.get("ProductVersion"), info.get("ProductType")
    sup = compat.support(version, model)
    print(f"device   {info.get('DeviceName')} ({model or 'unknown model'}), {compat.os_name(model)} {version or 'unknown'}")
    print(f"support  {sup['level']}" + (f": {sup['note']}" if sup["note"] else ""))
    ok = True
    if info.get("icon_metrics"):
        g = Grid.from_metrics(info["icon_metrics"])
        print(f"grid     {g.cols} x {g.rows}, dock {g.dock}, {g.folder} per folder page (from the device)")
    else:
        g = Grid()
        print(f"grid     not reported ({info.get('icon_metrics_error', 'no icon metrics')}); assuming the iPhone "
              "grid, 4 x 6. On an iPad, check page capacity yourself.")
        ok = ok and compat.family(model) != "iPad"
    try:
        state, library = await s.source.read()
    except Exception as e:
        print(f"read     FAILED: {e}")
        return 1
    lay = Layout(state, library=library, grid=g)
    same = lay.to_state() == state
    c = lay.summary()["counts"]
    print(f"read     ok: {c['pages']} pages, {c['apps']} apps, {c['folders']} folders, {c['widgets']} widgets")
    print(f"library  {'not exposed by this interface' if library is None else str(len(library)) + ' apps only in the App Library'}")
    print(f"model    {'round-trips unchanged' if same else 'DOES NOT round-trip: do not apply, and please report this'}")
    problems = lay.validate()
    print(f"checks   {'the layout as read passes every check' if not problems else problems}")
    print(f"gaps     {'sent with each write' if compat.supports_gaps(version) else 'not sent (this version has none)'}")
    ok = ok and same and not problems and sup["level"] != "unsupported"
    print("\nNothing was written. " + ("This device looks fine to use." if ok else
          "Something above needs a look before you apply a layout."))
    return 0 if ok else 1


def main() -> None:
    p = argparse.ArgumentParser(prog="homescreen", description="iPhone and iPad Home Screen layouts over USB")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("read", help="read the phone and start a fresh draft")
    sub.add_parser("show", help="print the draft")
    sub.add_parser("diff", help="what applying would change, plus the apply token")
    sub.add_parser("preview", help="write an HTML preview: every page before and after, side by side")
    a = sub.add_parser("apply", help="write the draft to the phone")
    a.add_argument("token")
    sub.add_parser("backups", help="list backups")
    r = sub.add_parser("restore", help="write a backup to the phone")
    r.add_argument("name")
    sub.add_parser("probe", help="dump raw icon state in every format version (read-only)")
    sub.add_parser("doctor", help="check this device and iOS version against Homescreen (read-only)")
    v = sub.add_parser("version", help="print the version")
    v.add_argument("--check", action="store_true", help="also ask GitHub whether a newer release exists")
    ly = sub.add_parser("layouts", help="save the draft under a name, or load a saved layout into the draft")
    ls = ly.add_subparsers(dest="action", required=True)
    ls.add_parser("list")
    for act in ("save", "load", "delete"):
        ls.add_parser(act).add_argument("name")
    ex = ls.add_parser("export", help="write a saved layout to a file")
    ex.add_argument("name")
    ex.add_argument("path", nargs="?", help="file or folder (default: Downloads)")
    ls.add_parser("import", help="add a layout file to the saved layouts").add_argument("name", metavar="file")
    wf = sub.add_parser("wifi", help="let the device connect without the cable (pair by cable first)")
    wf.add_argument("state", nargs="?", choices=["on", "off", "status"], default="status")
    sub.add_parser("trends", help="how usage and swipes changed between readings")
    sub.add_parser("cleanup", help="list apps with no recorded use and the storage they take (removes nothing)")
    f = sub.add_parser("folder", help="list, create, rename or delete folders in the draft")
    fs = f.add_subparsers(dest="action", required=True)
    fs.add_parser("list", help="folders in the draft, with their ids")
    fc = fs.add_parser("create", help="make a folder from apps (bundle ids)")
    fc.add_argument("name")
    fc.add_argument("apps", nargs="+")
    fc.add_argument("--page", type=int, help="page to put it on (default: the last page)")
    fr = fs.add_parser("rename")
    fr.add_argument("id")
    fr.add_argument("name")
    fd = fs.add_parser("delete", help="remove a folder; its apps stay on the page")
    fd.add_argument("id")
    fd.add_argument("--to-library", action="store_true", help="send its apps to the App Library instead")
    pn = sub.add_parser("pin", help="pin apps or folders in place, so optimizing and sorting leave them where they are")
    ps = pn.add_subparsers(dest="action", required=True)
    ps.add_parser("list", help="what is pinned in place")
    ps.add_parser("add").add_argument("ids", nargs="+", help="bundle ids or folder ids of items on a page")
    ps.add_parser("remove").add_argument("ids", nargs="+")
    ps.add_parser("clear", help="unpin everything")
    u = sub.add_parser("ui", help="open the Homescreen app in your browser")
    u.add_argument("--port", type=int, default=8765)
    u.add_argument("--no-browser", action="store_true")
    args = p.parse_args()
    if args.cmd == "ui":
        from . import ui
        ui.main(args.port, not args.no_browser)
        return
    try:
        sys.exit(asyncio.run(run(args)))
    except LayoutError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
