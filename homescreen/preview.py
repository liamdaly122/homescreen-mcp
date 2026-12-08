"""Static HTML preview: every page as it is on the device next to the draft, with real icons."""

from __future__ import annotations

import base64
import html
from pathlib import Path

from . import compat
from .model import Layout, Node
from .session import Session

CSS = """
:root{--bg:#f4f4f6;--fg:#1c1c1e;--card:#fff;--muted:#8e8e93;--line:#d1d1d6;--warn:#ff9f0a;--ok:#30d158;--bad:#ff3b30}
@media (prefers-color-scheme:dark){:root{--bg:#000;--fg:#f2f2f7;--card:#1c1c1e;--muted:#8e8e93;--line:#38383a}}
body{margin:0;padding:20px;background:var(--bg);color:var(--fg);font:14px -apple-system,system-ui,sans-serif}
h1{font-size:20px;margin:0 0 4px} .sub{color:var(--muted);margin-bottom:18px}
table{border-collapse:separate;border-spacing:14px 12px;margin:0 auto}
th{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.04em;font-weight:600}
td{vertical-align:top} td.label{padding-top:14px;min-width:80px}
td.label b{display:block} td.label span{color:var(--muted);font-size:12px}
td.label .add{color:var(--ok)} td.label .gone{color:var(--bad)}
.phone{background:var(--card);border:1px solid var(--line);border-radius:22px;padding:12px}
.none{color:var(--muted);padding:30px;text-align:center}
.grid{display:grid;grid-template-columns:repeat(var(--cols),52px);grid-template-rows:repeat(var(--rows),62px);
 grid-auto-rows:62px;gap:4px}
.dock{display:flex;flex-wrap:wrap;gap:4px;max-width:calc(var(--cols) * 56px)}
.cell{display:flex;flex-direction:column;align-items:center;font-size:9px;text-align:center;overflow:hidden;width:52px}
.cell img,.ph{width:44px;height:44px;border-radius:10px;background:var(--line)}
.cell span{width:52px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:2px}
.folder .ph{display:grid;grid-template-columns:repeat(3,1fr);padding:4px;box-sizing:border-box;gap:2px}
.folder .ph img,.folder .ph .ph{width:11px;height:11px;border-radius:3px}
.widget{background:var(--line);border-radius:14px;display:flex;align-items:center;justify-content:center;
 font-size:10px;color:var(--muted);padding:4px;text-align:center;overflow:hidden}
.moved>img,.moved>.ph{outline:2px solid var(--warn);outline-offset:1px}
"""


async def render(session: Session, out: Path, show_original: bool = True) -> Path:
    lay = session.require()
    src = lay.original()
    cache: dict[str, str] = {}
    d = lay.diff()
    moved = {k.rsplit("[", 1)[-1].rstrip("]") for k in d["moves"]}
    device = compat.family(session.info.get("ProductType"))

    async def img(node: Node) -> str:
        if not node.bundle_id:
            return '<div class="ph"></div>'
        if node.bundle_id not in cache:
            png = await session.icon(node.bundle_id)
            cache[node.bundle_id] = (f'<img src="data:image/png;base64,{base64.b64encode(png).decode()}">'
                                     if png else '<div class="ph"></div>')
        return cache[node.bundle_id]

    async def cell(node: Node, mark: bool, pos: tuple[int, int, int, int] | None) -> str:
        name = html.escape(node.name)
        at = (f' style="grid-row:{pos[0] + 1} / span {pos[3]};grid-column:{pos[1] + 1} / span {pos[2]}"'
              if pos else "")
        if node.kind == "widget":
            return f'<div class="widget"{at}>{html.escape(lay.widget_label(node) or node.name)}</div>'
        if node.kind == "folder":
            kids = [c for p in node.children for c in p]
            inner = "".join([await img(c) for c in kids[:9]])
            cls = "cell folder moved" if mark and any(c.id in moved for c in kids) else "cell folder"
            return f'<div class="{cls}"{at}><div class="ph">{inner}</div><span>{name}</span></div>'
        cls = "cell moved" if mark and node.id in moved else "cell"
        return f'<div class="{cls}"{at}>{await img(node)}<span>{name}</span></div>'

    async def page(layout: Layout, nodes: list[Node] | None, mark: bool, dock: bool = False) -> str:
        if nodes is None:
            return f'<div class="phone none">{"Page removed" if mark else "No such page yet"}</div>'
        pos = {} if dock else layout.place(nodes)[0]
        cells = "".join([await cell(n, mark, pos.get(n.id)) for n in nodes])
        return f'<div class="phone"><div class="{"dock" if dock else "grid"}">{cells}</div></div>'

    def changed(nodes: list[Node]) -> int:
        return sum(1 for n in nodes if n.id in moved or any(c.id in moved for p in n.children for c in p))

    rows = []

    async def row(label: str, note: str, a: str, b: str) -> None:
        cols = f"<td>{a}</td><td>{b}</td>" if show_original else f"<td>{b}</td>"
        rows.append(f'<tr><td class="label"><b>{label}</b>{note}</td>{cols}</tr>')

    await row("Dock", "", await page(src, src.dock, False, True), await page(lay, lay.dock, True, True))
    for i in range(max(len(src.pages), len(lay.pages))):
        a = src.pages[i] if i < len(src.pages) else None
        b = lay.pages[i] if i < len(lay.pages) else None
        note = ('<span class="add">new page</span>' if a is None else '<span class="gone">removed</span>' if b is None
                else f"<span>{changed(b)} changed</span>" if changed(b) else "<span>no change</span>")
        await row(f"Page {i + 1}", note, await page(src, a, False), await page(lay, b, True))

    lib = ""
    if lay.library is not None and src.library is not None and len(lay.library) != len(src.library):
        lib = f" · App Library {len(src.library)} → {len(lay.library)}"
    head = (f"<tr><th></th><th>On your {device} now</th><th>After you apply</th></tr>" if show_original
            else "<tr><th></th><th>Draft</th></tr>")
    body = (f"<h1>Home Screen: before and after</h1><div class='sub'>{d['items_moved']} items moved · "
            f"{d['pages_before']} → {d['pages_after']} pages · {d['to_app_library']} to App Library{lib} · "
            f"{'no problems' if not d['problems'] else html.escape('; '.join(d['problems']))}</div>"
            f"<table style='--cols:{lay.grid.cols};--rows:{lay.grid.rows}'>{head}{''.join(rows)}</table>")
    out.write_text(f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' "
                   f"content='width=device-width,initial-scale=1'><title>Home Screen: before and after</title>"
                   f"<style>{CSS}</style></head><body>{body}</body></html>")
    return out
