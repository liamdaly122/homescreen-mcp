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


async def _usage(s, source: str | None = None, timed: bool = False) -> dict:
    """Load usage for an arranging command. source: 'mac' (Screen Time), 'device' (its own
    reports), or None for the device first and Screen Time if that gives nothing. timed: the
    command needs times of day, which only Screen Time has."""
    s.require()
    if timed or source == "mac":
        s.load_usage()
    elif source == "device":
        await s.load_device_usage()
    else:
        try:
            await s.load_device_usage()
        except Exception:
            s.usage = None
        if not (s.usage or {}).get("ok"):
            s.load_usage()
    if not (s.usage or {}).get("ok"):
        raise LayoutError((s.usage or {}).get("error") or "no usage data")
    return s.usage


def _work(text: str | None) -> tuple[int, int] | None:
    if not text:
        return None
    try:
        a, b = (int(x) for x in text.split("-"))
    except ValueError:
        raise LayoutError("--work takes two hours, such as 9-17") from None
    return a, b


def _changed(s) -> None:
    d = s.require().diff()
    for p in d.get("problems") or []:
        print(f"problem: {p}")
    print(f"Draft changed: {d['items_moved']} items moved, pages {d['pages_before']} -> {d['pages_after']}. "
          "Run `homescreen preview` or `homescreen diff` to check it, `homescreen reset` to drop it.")


async def arrange(s, args: argparse.Namespace) -> int:
    """The Organize menu, from the terminal. Every command changes the draft only."""
    from . import organize, usage
    cmd = args.cmd
    if cmd in ("optimize", "efficiency"):
        u = await _usage(s, args.usage, timed=args.when != "all")
        opens = u["opens"]
        rank = usage.opens_when(u, args.when, _work(args.work))
        real = None if rank is opens else opens
        avoid = await s.pull() if args.tools_first else None
        top = args.top_free and s.gaps_ok()
        if args.top_free and not top:
            print("note: this iOS version has no gaps, so --top-free was skipped")
        if cmd == "optimize":
            r = s.edit(lambda lay: usage.optimize(lay, rank, args.keep_first_page, args.thumb, real,
                                                  avoid=avoid, top_free=top))
        else:
            counts, _ = usage.measure(u)
            r = s.edit(lambda lay: usage.total_efficiency(
                lay, rank, "library" if args.unused_to_library else "keep", args.fill_dock, args.keep_first_page,
                s.protected(), args.threshold, counts, args.free_folders, args.thumb, real,
                [n.id for n, _, a in usage.library_usage(lay, opens)["apps"] if a] if args.bring_back else None,
                avoid=avoid, top_free=top))
            if r["brought_back"]:
                print(f"brought back from the App Library: {', '.join(r['brought_back'])}")
            if r["to_app_library"]:
                print(f"to the App Library: {', '.join(r['to_app_library'])}")
            if r["taken_out_of_folders"]:
                print(f"taken out of folders: {', '.join(r['taken_out_of_folders'])}")
            if r["added_to_dock"]:
                print(f"added to the dock: {r['added_to_dock']}")
        print(f"estimated swipes over {u['days']} days: {r['swipes_before']} -> {r['swipes_after']}")
    elif cmd == "advice":
        from . import advice
        s.require()
        try:
            await _usage(s, args.usage)
        except LayoutError:
            pass
        lay = s.require()
        lay.locked = s.locked_ids(lay)
        r = advice.review(lay, s.usage, await s.pull(), s.settings(), s.potential(), s.gaps_ok(), s.protected())
        print(r["summary"])
        for f in r["findings"]:
            print(f"\n* {f['title']}\n  {f['detail']}\n  Why: {f['source']} ({f['basis']})"
                  + (f"\n  Do it with: {DO[f['action']]}" if f["action"] in DO else ""))
        print("\nAlso:")
        for t in r["tips"]:
            print(f"- {t['title']}. {t['detail']}")
        return 0
    elif cmd == "tools":
        from . import strategies
        lay = s.require()
        if args.mark:
            s.mark_pull(args.mark, True)
        if args.unmark:
            s.mark_pull(args.unmark, False)
        pull = await s.pull()
        if args.list or args.mark or args.unmark:
            pos = lay.positions()
            for i in sorted(pull, key=lambda i: lay.nodes[i].name.lower()):
                print(f"{lay.nodes[i].name}  ({i})  {pos.get(i, '')}")
            print(f"{len(pull)} apps count as pull apps (feeds, video, games, shopping, news, sport, and your own marks).")
            return 0
        try:
            await _usage(s, args.usage)
        except LayoutError:
            pass
        opens = s.usage["opens"] if (s.usage or {}).get("ok") else {}
        r = s.edit(lambda lay: strategies.clear_first_page(lay, opens, pull))
        if not r["moved_off_page_1"]:
            print("No pull apps on page 1.")
            return 0
        print(f"moved off page 1: {', '.join(r['moved_off_page_1'])}")
    elif cmd == "onepage":
        from . import strategies
        u = await _usage(s, args.usage)
        avoid = await s.pull() if args.tools_first else None
        top = args.top_free and s.gaps_ok()
        hand = None if args.thumb == "off" else args.thumb

        def run(lay):
            r = strategies.one_page(lay, u["opens"], args.count, s.protected(), avoid)
            usage._finish(lay, u["opens"], hand, 0, top)
            return r
        r = s.edit(run)
        print(f"on page 1: {', '.join(r['on_page_1']) or 'nothing with recorded use'}")
        print(f"to the App Library: {len(r['to_app_library'])} apps")
        if r["widgets_on_other_pages"]:
            print(f"widgets that had no room on page 1 keep a page: {', '.join(r['widgets_on_other_pages'])}")
    elif cmd == "style":
        from . import apptypes, strategies
        types = await s.app_types()
        if args.kind == "rows":
            if not s.gaps_ok():
                raise LayoutError("this iOS version has no gaps, so rows can't be kept apart")
            try:
                await _usage(s, args.usage)
            except LayoutError:
                pass
            opens = s.usage["opens"] if (s.usage or {}).get("ok") else None
            r = s.edit(lambda lay: strategies.themed_rows(lay, types, opens, not args.all_pages))
            for x in r["rows"]:
                print(f"page {x['page']} row {x['row']}: {x['type']}: {', '.join(x['apps'])}")
        else:
            u = await _usage(s, args.usage)
            avoid = await s.pull() if args.tools_first else None
            top = args.top_free and s.gaps_ok()
            hand = None if args.thumb == "off" else args.thumb

            def groups(lay):
                g = organize.type_groups(lay, types, True)
                return apptypes.by_verb(g) if args.verbs else g

            def run(lay):
                r = strategies.folder_page(lay, u["opens"], groups, avoid)
                usage._finish(lay, u["opens"], hand, 0, top)
                return r
            r = s.edit(run)
            print(f"on page 1: {', '.join(r['on_page_1'])}")
            print(f"folders: {', '.join(r['folders'])}")
    elif cmd == "widgets":
        from . import widgets
        s.require()
        try:
            await _usage(s, args.usage)
        except LayoutError:
            pass
        r = widgets.suggest(s.require(), s.usage)
        mark = {"keep": "keep ", "check": "check", "drop": "drop "}
        print("Widgets on the Home Screen now:")
        for w in r["current"]:
            print(f"  {mark[w['verdict']]}  {w['name']} ({w['size']}, page {w['page']}): {w['why']}")
        if not r["current"]:
            print("  none")
        print("\nWorth adding" + (" (by how much you use each app):" if r["ranked_by"] == "usage" else " (no usage data, so by position):"))
        for i in r["ideas"]:
            print(f"  {i['name']}: {i['widget']}, {i['size']}. {i['why']} {i['where']}")
        if not r["ideas"]:
            print("  nothing stands out")
        if r["stack"]:
            print(f"\nSmart Stack: {', '.join(r['stack']['names'])}. {r['stack']['why']}")
        print(f"\n{r['how']}\n{r['note']}")
        return 0
    elif cmd == "bring":
        u = await _usage(s, args.usage)
        found = usage.library_usage(s.require(), u["opens"])
        counts, unit = usage.measure(u)
        if not args.ids or args.list:
            for n, _, a in found["apps"]:
                print(f"{counts.get(n.bundle_id or n.id, 0):6d} {unit}  {'*' if a else ' '} {n.name}  ({n.id})")
            print(f"{len(found['apps'])} apps in the App Library have recorded use; * marks the ones used a lot.")
            if args.list:
                return 0
        r = s.edit(lambda lay: usage.bring_back(lay, u["opens"], args.ids or None, not args.all_pages))
        if not r["brought_back"]:
            print("Nothing in the App Library is used a lot.")
            return 0
        for x in r["brought_back"]:
            print(f"{x['name']} -> page {x['page']}")
    elif cmd == "sort":
        keep = not args.all_pages
        if args.by == "alpha":
            s.edit(lambda lay: organize.alphabetical(lay, keep))
        elif args.by == "color":
            colors = await s.icon_colors()
            s.edit(lambda lay: organize.by_color(lay, colors, keep))
        else:
            s.edit(lambda lay: organize.sort_folder_contents(lay))
    elif cmd == "group":
        keep = not args.all_pages
        if args.by == "types":
            types = await s.app_types()
            groups = lambda lay: organize.type_groups(lay, types, keep)  # noqa: E731
        else:
            lay = s.require()
            cats = organize.fetch_categories([n.id for p in lay.pages for n in p if n.kind == "app"],
                                             DATA / "categories.json")
            groups = lambda lay: organize.category_groups(lay, cats, keep)
        if args.dry_run:
            _print(groups(s.require()))
            return 0
        s.edit(lambda lay: organize.into_folders(lay, groups(lay), keep, compact=True))
    elif cmd == "tidy":
        s.edit(lambda lay: lay.drop_empty())
    elif cmd == "times":
        u = await _usage(s, timed=True)
        t = usage.time_profile(s.require(), u, _work(args.work))
        a, b = t["work_hours"]
        print(f"work hours: weekdays {a:02d}:00 to {b:02d}:00")
        for x in t["slots"]:
            print(f"{x['name']:<22} {x['share'] * 100:3.0f}% of opens   "
                  + ", ".join(f"{a['name']} ({a['opens']})" for a in x["top"][:6]))
        return 0
    elif cmd == "focus":
        u = await _usage(s, timed=True)
        r = s.edit(lambda lay: usage.focus_pages(lay, u, not args.all_pages, _work(args.work), args.thumb))
        for x in r["page_for"]:
            print(f"page {x['page']}: {x['suits']}")
        for f in r["focus"]:
            print(f"{f['name']}: show pages {', '.join(map(str, f['show_pages'])) or 'none'}")
        print(r["how"])
    _changed(s)
    return 0


DO = {"optimize": "homescreen optimize", "total_efficiency": "homescreen efficiency --unused-to-library",
      "one_page": "homescreen onepage", "clear_first_page": "homescreen tools",
      "fill_from_bottom": "homescreen optimize --top-free", "bring_back": "homescreen bring",
      "widgets": "homescreen widgets", "reach": "homescreen optimize --thumb right (or left)"}

ARRANGE = ("optimize", "efficiency", "advice", "tools", "onepage", "style", "widgets", "bring", "sort", "group", "tidy", "times", "focus")


async def run(args: argparse.Namespace) -> int:
    s = session()
    if args.cmd in ARRANGE:
        return await arrange(s, args)
    if args.cmd == "reset":
        s.require()
        s.reset()
        print("Draft reset to the layout as it was read.")
        return 0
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
        elif args.action == "devices":
            _print(s.other_devices())
        elif args.action == "copy":
            r = s.copy_layout(args.device, args.name)
            if r["no_longer_installed"]:
                print(f"not on this device, skipped: {', '.join(r['no_longer_installed'])}")
            if r["new_since_saved"]:
                print(f"only on this device, sent to the App Library or the last page: {', '.join(r['new_since_saved'])}")
            if r["reflowed"]:
                print(f"{r['reflowed']} items moved on a page to fit this screen")
            _changed(s)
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
    def usage_opts(x, timed=True, style=True):
        x.add_argument("--thumb", choices=["off", "left", "right", "either"], default="off",
                       help="also put each page's most-used apps on the bottom rows, on the side of this hand")
        if not style:
            if timed:
                x.add_argument("--work", metavar="9-17", help="work hours on weekdays (default 9-17)")
            return
        x.add_argument("--top-free", action="store_true", help="on pages with room, keep the empty spots at the top (uses gaps)")
        x.add_argument("--tools-first", action="store_true",
                       help="keep pull apps (feeds, video, games, shopping) off page 1; see `homescreen tools --list`")
        if timed:
            x.add_argument("--work", metavar="9-17", help="work hours on weekdays (default 9-17)")

    for name, text in (("optimize", "most-used apps onto the earliest pages; the pages keep their shape"),
                       ("efficiency", "Total Efficiency: rebuild the pages for the fewest swipes")):
        o = sub.add_parser(name, help=text)
        o.add_argument("--keep-first-page", action="store_true", help="leave page 1 alone")
        o.add_argument("--when", choices=["all", "work", "home", "weekend"], default="all",
                       help="rank by use in one part of the week (needs Screen Time on this Mac)")
        o.add_argument("--usage", choices=["mac", "device"], help="where usage comes from (default: device, then Mac)")
        usage_opts(o)
        if name == "efficiency":
            o.add_argument("--unused-to-library", action="store_true", help="send unused apps to the App Library")
            o.add_argument("--threshold", type=int, default=0, help="unused means used at most this many times")
            o.add_argument("--fill-dock", action="store_true", help="put the most-used apps into free dock spots")
            o.add_argument("--free-folders", action="store_true", help="take the most-used apps out of their folders")
            o.add_argument("--bring-back", action="store_true",
                           help="also bring apps you use a lot back from the App Library")
    ad = sub.add_parser("advice", help="a check-up of the layout against published advice (changes nothing)")
    ad.add_argument("--usage", choices=["mac", "device"], help="where usage comes from (default: device, then Mac)")
    tl = sub.add_parser("tools", help="tools first: move apps built to hold your attention off page 1")
    tl.add_argument("--list", action="store_true", help="only list the apps that count as pull apps")
    tl.add_argument("--mark", nargs="+", metavar="ID", help="count these apps as pull apps")
    tl.add_argument("--unmark", nargs="+", metavar="ID", help="these apps are tools after all")
    tl.add_argument("--usage", choices=["mac", "device"], help="where usage comes from (default: device, then Mac)")
    op = sub.add_parser("onepage", help="one page of the apps you use; everything else to the App Library")
    op.add_argument("--count", type=int, help="how many apps and folders to keep (default: as many as fit)")
    op.add_argument("--usage", choices=["mac", "device"], help="where usage comes from (default: device, then Mac)")
    usage_opts(op, timed=False)
    st = sub.add_parser("style", help="a whole-layout style: 'folders' (daily apps loose, then a page of folders) or 'rows' (a row per type)")
    st.add_argument("kind", choices=["folders", "rows"])
    st.add_argument("--verbs", action="store_true", help="name folders by what you do: Listen, Watch, Read, Shop, Pay")
    st.add_argument("--all-pages", action="store_true", help="rows: include page 1 (left alone by default)")
    st.add_argument("--usage", choices=["mac", "device"], help="where usage comes from (default: device, then Mac)")
    usage_opts(st, timed=False)
    wi = sub.add_parser("widgets", help="which widgets earn their space and which would be worth adding (advice only)")
    wi.add_argument("--usage", choices=["mac", "device"], help="where usage comes from (default: device, then Mac)")
    br = sub.add_parser("bring", help="put apps you use a lot, but keep only in the App Library, back on a page")
    br.add_argument("ids", nargs="*", help="bundle ids to bring back (default: the ones used a lot)")
    br.add_argument("--list", action="store_true", help="only list the App Library apps that get used")
    br.add_argument("--all-pages", action="store_true", help="page 1 may take them too (left alone by default)")
    br.add_argument("--usage", choices=["mac", "device"], help="where usage comes from (default: device, then Mac)")
    so = sub.add_parser("sort", help="sort the pages A-Z or by icon color, or the apps inside every folder")
    so.add_argument("by", choices=["alpha", "color", "folders"])
    so.add_argument("--all-pages", action="store_true", help="include page 1 (left alone by default)")
    gr = sub.add_parser("group", help="group loose apps into folders by type or App Store category")
    gr.add_argument("by", choices=["types", "categories"])
    gr.add_argument("--all-pages", action="store_true", help="include page 1 (left alone by default)")
    gr.add_argument("--dry-run", action="store_true", help="print the folders it would make and change nothing")
    sub.add_parser("tidy", help="remove empty pages and folders")
    sub.add_parser("reset", help="drop the draft's changes and go back to the layout as read")
    tm = sub.add_parser("times", help="how app use splits across work hours, evenings and weekends")
    tm.add_argument("--work", metavar="9-17", help="work hours on weekdays (default 9-17)")
    fo = sub.add_parser("focus", help="arrange pages by time of use, to attach to Focus modes on the device")
    fo.add_argument("--all-pages", action="store_true", help="include page 1 (left alone by default)")
    usage_opts(fo, style=False)
    ly = sub.add_parser("layouts", help="save the draft under a name, or load a saved layout into the draft")
    ls = ly.add_subparsers(dest="action", required=True)
    ls.add_parser("list")
    for act in ("save", "load", "delete"):
        ls.add_parser(act).add_argument("name")
    ex = ls.add_parser("export", help="write a saved layout to a file")
    ex.add_argument("name")
    ex.add_argument("path", nargs="?", help="file or folder (default: Downloads)")
    ls.add_parser("import", help="add a layout file to the saved layouts").add_argument("name", metavar="file")
    ls.add_parser("devices", help="your other devices on this Mac, with their saved layouts")
    cp = ls.add_parser("copy", help="arrange this device like another one: a saved layout of its, or its current arrangement")
    cp.add_argument("device", help="device id from `homescreen layouts devices`")
    cp.add_argument("name", nargs="?", help="one of its saved layouts (default: its current arrangement)")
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
