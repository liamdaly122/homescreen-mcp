// Homescreen app. Every change goes through /api/op on the server, which edits the draft as
// one undoable step and returns the new view; nothing reaches the phone until Apply.
"use strict";

const $ = (s) => document.querySelector(s);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};

let V = null;               // current view from the server
const sel = new Set();      // selected item ids
let openFolder = null;      // id of the folder shown in the drawer
let drag = null;            // { ids }
let query = "";
let badges = true;          // usage count on each icon, once usage has been read
try { badges = localStorage.getItem("hs.badges") !== "0"; } catch (_) { /* private mode */ }

// ---- server ----------------------------------------------------------------------------

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Token": window.HS_TOKEN },
    body: JSON.stringify(body),
  };
  const r = await fetch(path, opts);
  let data = {};
  try { data = await r.json(); } catch (_) { /* empty body */ }
  if (!r.ok) {
    if (data.view) setView(data.view);
    throw new Error(data.error || `request failed (${r.status})`);
  }
  return data;
}

// Edits run one after another, in the order they were made, so a quick second action can
// never be answered before the first and leave an older picture on screen.
let opChain = Promise.resolve();
function op(name, args = {}, quiet = false) {
  const run = async () => {
    try {
      setView(await api("/api/op", { op: name, args }));
      return true;
    } catch (e) {
      if (!quiet) toast(e.message, "error");
      return false;
    }
  };
  const next = opChain.then(run, run);
  opChain = next.catch(() => {});
  return next;
}

// The "working" veil only appears when something takes long enough to notice, so quick actions
// don't flash the whole window.
let busyDepth = 0, busyTimer = null;
async function withBusy(text, fn) {
  $("#busy-text").textContent = text;
  if (!busyDepth++) busyTimer = setTimeout(() => { $("#busy").hidden = false; }, 220);
  try { return await fn(); } finally {
    if (!--busyDepth) { clearTimeout(busyTimer); $("#busy").hidden = true; }
  }
}

// ---- helpers ---------------------------------------------------------------------------

// Icon pictures are kept between redraws. A redraw rebuilds the board, and a fresh <img> is
// blank for a frame even when the file is cached, which made every icon blink on every click.
// While the board is being drawn (drawing > 0) the picture already on screen is moved into the
// new tile. Anything drawn elsewhere (dialogs, previews) gets its own picture.
const ICONS = new Map();        // "class|icon id" -> { img, turn } | "missing"
let drawing = 0, turn = 0;
function iconImg(item, cls) {
  const wrap = el("div", cls || "tile");
  if (!item.icon) { fallback(wrap, item.name); return wrap; }
  const key = (cls || "tile") + "|" + item.icon;
  const had = ICONS.get(key);
  if (had === "missing") { fallback(wrap, item.name); return wrap; }
  if (drawing && had && had.turn !== turn) {
    had.turn = turn;
    had.img.onerror = () => { had.img.remove(); ICONS.set(key, "missing"); fallback(wrap, item.name); };
    wrap.appendChild(had.img);
    return wrap;
  }
  const img = new Image();
  img.decoding = "sync";
  img.alt = "";
  img.draggable = false;
  img.src = "/icon?id=" + encodeURIComponent(item.icon);
  img.onerror = () => { img.remove(); ICONS.set(key, "missing"); fallback(wrap, item.name); };
  wrap.appendChild(img);
  if (drawing && !had) ICONS.set(key, { img, turn });
  return wrap;
}

function fallback(wrap, name) {
  let h = 0;
  for (const c of name || "?") h = (h * 31 + c.charCodeAt(0)) % 360;
  wrap.style.background = `hsl(${h} 45% 52%)`;
  wrap.textContent = (name || "?").trim().charAt(0).toUpperCase();
}

// the device being edited: "iPad" or "iPhone", and its grid (iPads report their own)
const D = () => ((V && V.device && V.device.ProductType) || "").startsWith("iPad") ? "iPad" : "iPhone";
const G = () => (V && V.grid) || { cols: 4, rows: 6, dock: 4, folder: 9 };

const matches = (item) => !query || item.name.toLowerCase().includes(query) || item.id.toLowerCase().includes(query);

function findItem(id) {
  if (!V || !V.loaded) return null;
  const pools = [V.dock, ...V.pages, V.library || [], V.bank || []];
  for (const pool of pools) {
    for (const it of pool) {
      if (it.id === id) return it;
      for (const fp of it.pages || []) for (const c of fp) if (c.id === id) return c;
    }
  }
  return null;
}

function toast(msg, kind = "") {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast " + kind;
  t.hidden = false;
  clearTimeout(toast.timer);
  clearTimeout(toast.out);
  toast.timer = setTimeout(() => {
    if (calm.matches) { t.hidden = true; return; }
    t.classList.add("leaving");                       // fades out, then goes
    toast.out = setTimeout(() => { t.hidden = true; t.classList.remove("leaving"); }, 180);
  }, kind === "error" ? 6000 : 3000);
}

function modal({ title, body, actions, wide, noEnter }) {
  return new Promise((resolve) => {
    $("#modal .modal-card").classList.toggle("wide", !!wide);
    $("#modal .modal-card").classList.remove("help-card");
    $("#modal-title").textContent = title;
    const b = $("#modal-body");
    b.replaceChildren();
    if (typeof body === "string") b.appendChild(el("p", null, body));
    else if (body) b.appendChild(body);
    const a = $("#modal-actions");
    a.replaceChildren();
    const close = (v) => {
      document.removeEventListener("keydown", onKey);
      const m = $("#modal");
      if (calm.matches) m.hidden = true;
      else {
        m.classList.add("leaving");
        modal.out = setTimeout(() => { m.hidden = true; m.classList.remove("leaving"); }, 140);
      }
      resolve(v);
    };
    const onKey = (e) => {
      if (e.key === "Escape") close(null);
      if (e.key === "Enter" && !noEnter && !e.target.matches("textarea, select")) {
        const def = actions.find((x) => x.primary);
        if (def) close(def.value());
      }
    };
    for (const act of actions) {
      const btn = el("button", act.primary ? "primary" : act.danger ? "danger" : "", act.label);
      btn.onclick = () => close(act.value ? act.value() : null);
      a.appendChild(btn);
    }
    document.addEventListener("keydown", onKey);
    clearTimeout(modal.out);
    if ($("#modal").classList.contains("leaving")) {      // one dialog straight after another: let this one arrive too
      $("#modal").classList.remove("leaving");
      $("#modal").hidden = true;
      void $("#modal").offsetWidth;
    }
    $("#modal").hidden = false;
    const inp = wide || noEnter ? null : b.querySelector("input");
    (inp || a.querySelector(".primary") || a.lastChild).focus();
    if (inp && inp.select) inp.select();
    b.scrollTop = 0;
  });
}

async function promptText(title, label, value) {
  const wrap = el("div");
  if (label) wrap.appendChild(el("p", null, label));
  const inp = el("input");
  inp.value = value || "";
  wrap.appendChild(inp);
  return modal({ title, body: wrap, actions: [
    { label: "Cancel", value: () => null },
    { label: "OK", primary: true, value: () => inp.value.trim() || null },
  ] });
}

const confirmBox = (title, text, label = "Continue", danger = false) => modal({ title, body: text, actions: [
  { label: "Cancel", value: () => false },
  { label, primary: !danger, danger, value: () => true },
] });

// ---- rendering --------------------------------------------------------------------------

function setView(v) {
  V = v;
  for (const id of [...sel]) if (!findItem(id)) sel.delete(id);
  if (openFolder && !findItem(openFolder)) openFolder = null;
  render();
}

// ---- motion ------------------------------------------------------------------------------
// A redraw replaces the board's nodes, so on its own everything jumps. Around each redraw the
// place of every item is measured before and after, and each one glides from where it was to
// where it is now. It measures what is on screen, so a redraw in the middle of a glide carries
// on from there. Skipped when the system asks for less motion.
const calm = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
const MOVERS = "#dock [data-id], #pages [data-id], #bank [data-id], #folder-pages [data-id], #library [data-id]";
const EASE = "cubic-bezier(.22,.9,.3,1)";
let pagesShown = -1;          // page cards on screen after the last redraw (-1: nothing drawn yet)

function measure() {
  const at = new Map();
  if (calm.matches || document.hidden || $("#board").hidden) return at;
  for (const n of document.querySelectorAll(MOVERS)) {
    const r = n.getBoundingClientRect();
    if (r.width) at.set(n.dataset.id, r);
  }
  return at;
}

// Page cards: the ones that are new rise into place, and on the first draw of a layout the dock
// and the pages arrive one after another.
function arrive(first) {
  const cards = [...document.querySelectorAll("#pages .page")];
  const had = pagesShown;
  pagesShown = cards.length;
  if (calm.matches || document.hidden) return;
  if (first) {
    const parts = [$(".dock-row") || $("#dock"), ...cards, $(".bank-row")].filter(Boolean);
    parts.forEach((n, i) => n.animate([{ opacity: 0, transform: "translateY(10px)" }, { opacity: 1, transform: "none" }],
      { duration: 320, delay: Math.min(i, 6) * 45, easing: EASE, fill: "backwards" }));
    return;
  }
  if (had >= 0 && cards.length > had) {
    for (const n of cards.slice(had)) n.animate([{ opacity: 0, transform: "scale(.96)" }, { opacity: 1, transform: "none" }], { duration: 240, easing: EASE });
  }
}

function glide(was) {
  if (!was.size) return;
  const vh = window.innerHeight, vw = window.innerWidth;
  for (const n of document.querySelectorAll(MOVERS)) {
    const r = n.getBoundingClientRect(), b = was.get(n.dataset.id);
    if (!r.width) continue;
    const seen = r.bottom > 0 && r.top < vh && r.right > 0 && r.left < vw;
    if (!b) {
      if (seen) n.animate([{ opacity: 0, transform: "scale(.82)" }, { opacity: 1, transform: "none" }], { duration: 200, easing: "cubic-bezier(.2,.9,.3,1.2)" });
      continue;
    }
    const dx = b.left - r.left, dy = b.top - r.top;
    if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue;
    if (!seen && !(b.bottom > 0 && b.top < vh && b.right > 0 && b.left < vw)) continue;   // never in view
    const far = Math.min(1, Math.hypot(dx, dy) / 900);
    n.animate([{ transform: `translate(${dx}px, ${dy}px)`, zIndex: 2 }, { transform: "none", zIndex: 2 }],
      { duration: 240 + 140 * far, easing: EASE });
  }
}

function render() {
  const was = measure();
  const shown = !$("#board").hidden;
  drawing++;
  turn++;
  try { draw(); } finally { drawing--; }
  if ($("#board").hidden) { pagesShown = -1; return; }
  arrive(!shown);                 // the board has just appeared: a layout was read or a device chosen
  if (shown) glide(was);
}

// Selecting something changes no positions, so only the highlight and the selection bar are
// updated: the board is left alone.
function paintSelection() {
  for (const n of document.querySelectorAll("#dock [data-id], #pages [data-id], #bank [data-id], #folder-pages [data-id], #library [data-id]"))
    n.classList.toggle("selected", sel.has(n.dataset.id));
  renderSelection();
}

function draw() {
  const loaded = V && V.loaded;
  $("#empty").hidden = loaded;
  $("#board").hidden = !loaded;
  $("#library-panel").hidden = !loaded;
  for (const id of ["undo", "redo", "reset", "organize-btn", "search", "layouts-btn"]) $("#" + id).disabled = !loaded;
  $("#search").hidden = !loaded;
  if (!loaded) {
    $("#device").textContent = V && V.source && V.source !== "phone" ? V.source : (deviceLabel() || "No device");
    $("#read").textContent = "Read device";
    $("#read").hidden = true;      // the big button in the middle is the one to press
    renderFooter();
    return;
  }
  const d = V.device || {};
  $("#device").textContent = [d.DeviceName, d.ProductVersion && (D() === "iPad" ? "iPadOS " : "iOS ") + d.ProductVersion].filter(Boolean).join(" · ") || V.source;
  $("#device-btn").title = (V.support && V.support.note) || "Choose a device";
  $("#read").textContent = "Read " + D();
  $("#read").hidden = false;
  $("#undo").disabled = !V.history.undo;
  $("#redo").disabled = !V.history.redo;
  renderDock();
  renderPages();
  renderLibrary();
  renderBank();
  renderUsage();
  renderNudge();
  renderDrawer();
  renderSelection();
  renderFooter();
}

// How much an app or folder is used, as a small badge: opens (Screen Time) or days seen (device).
function usageBadge(item) {
  const u = V.usage;
  if (!badges || !u || !u.ok || !u.counts) return null;
  const kids = item.kind === "folder" ? (item.pages || []).flat() : [item];
  const n = kids.reduce((t, k) => t + (u.counts[k.id] || 0), 0);
  const best = Math.min(...kids.map((k) => u.rank[k.id] || 1e9));
  if (!n) return null;      // nothing on unused icons: a zero on every one is only noise
  const b = el("span", "ubadge" + (n ? (best <= 10 ? " hot" : "") : " none"),
    n ? (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n)) + (u.unit === "days" && item.kind !== "folder" ? "d" : "") : "0");
  b.title = !n ? `No recorded use in the last ${u.days} days`
    : u.unit === "days" && item.kind !== "folder" ? `Seen in use on ${n} of the last ${u.days} days`
    : u.unit === "days" ? `Its apps add up to ${n} days of use` : `Opened ${n.toLocaleString()} times in the last ${u.days} days`;
  return b;
}

const PIN_SVG = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10.2 1.6 14.4 5.8l-1.3.5-2 2 .3 3.2-1 1-2.9-2.9-3.9 4-.6-.6 4-3.9L4.1 6.2l1-1 3.2.3 2-2z" fill="currentColor"/></svg>';

// The items in the selection that can be pinned in place: apps and folders directly on a page.
function lockable() {
  const top = new Map(V.pages.flat().map((it) => [it.id, it]));
  return [...sel].map((i) => top.get(i)).filter((it) => it && it.kind !== "widget");
}

function renderItem(item, container) {
  const moved = V.moved.includes(item.id);
  if (item.kind === "widget") {
    const w = el("div", `widget w-${item.size}`);
    w.dataset.id = item.id;
    const ic = iconImg(item, "wicon");
    w.append(ic, el("div", "wname", item.name), el("div", "wkind", `${item.stack ? "Smart Stack" : "Widget"} · ${item.size}`));
    w.title = `${item.name} (${item.stack ? "Smart Stack" : "widget"}, ${item.size})`;
    wireDrag(w, item, container);
    return w;
  }
  const node = el("div", "item" + (item.kind === "folder" ? " folder" : ""));
  node.dataset.id = item.id;
  if (item.kind === "folder") {
    const tile = el("div", "tile");
    const kids = (item.pages || []).flat().slice(0, 9);
    for (const k of kids) tile.appendChild(iconImg(k, "mini"));
    node.appendChild(tile);
  } else {
    node.appendChild(iconImg(item));
  }
  node.appendChild(el("div", "name", item.name));
  const badge = usageBadge(item);
  if (badge) node.appendChild(badge);
  node.title = item.kind === "folder"
    ? `${item.name}: ${(item.pages || []).flat().length} apps (click to open)` : `${item.name}\n${item.id}`;
  if (sel.has(item.id)) node.classList.add("selected");
  if (item.locked) {
    node.classList.add("locked");
    const pin = el("i", "pin-mark");
    pin.title = "Pinned in place: Organize leaves it here";
    pin.innerHTML = PIN_SVG;
    node.appendChild(pin);
  }
  if (moved) node.classList.add("moved");
  if (query) node.classList.add(matches(item) || (item.pages || []).flat().some(matches) ? "hit" : "dim");
  node.addEventListener("click", (e) => onItemClick(e, item));
  wireDrag(node, item, container);
  return node;
}

function renderDock() {
  const dock = $("#dock");
  dock.style.setProperty("--dock-cols", Math.max(4, V.dock.length + (V.dock.length < G().dock ? 1 : 0)));
  dock.replaceChildren(...V.dock.map((it) => renderItem(it, { target: "dock" })));
}

function renderPages() {
  const box = $("#pages");
  box.replaceChildren();
  V.pages.forEach((page, i) => {
    const n = i + 1;
    const card = el("div", "page");
    const head = el("div", "page-head");
    head.appendChild(el("span", "num", `Page ${n}`));
    const used = page.reduce((a, it) => a + (it.slots || 1), 0);
    const over = V.diff.problems.some((p) => p.startsWith(`page ${n} needs`));
    const trusted = used > V.slots.page && !over;  // an iPad widget page as iPadOS laid it out
    const slots = el("span", "slots" + (over ? " over" : ""), trusted ? "as on device" : `${used}/${V.slots.page}`);
    if (trusted) slots.title = "iPad widgets don't map exactly onto the icon grid; this page keeps the shape iPadOS gave it";
    head.appendChild(slots);
    const tools = el("div", "tools");
    const tb = (label, title, fn, disabled) => {
      const b = el("button", null, label);
      b.title = title;
      b.disabled = !!disabled;
      b.onclick = fn;
      tools.appendChild(b);
    };
    tb("◀", "Move page left", () => op("move_page", { page: n, to: n - 1 }), n === 1);
    tb("▶", "Move page right", () => op("move_page", { page: n, to: n + 1 }), n === V.pages.length);
    tb("＋", "Insert a page after this one", () => op("insert_page", { page: n + 1 }));
    tb("✕", "Delete page (apps go to the App Library)", async () => {
      if (page.length && !(await confirmBox(`Delete page ${n}?`,
        "Its apps, including those in folders, move to the App Library. They stay installed.", "Delete page", true))) return;
      op("delete_page", { page: n });
    });
    head.appendChild(tools);
    card.appendChild(head);
    const grid = el("div", "grid");
    const { cols, rows } = G();
    grid.style.setProperty("--cols", cols);
    grid.style.setProperty("--rows", rows);
    const ctx = { target: `page:${n}` };
    const taken = new Set();
    for (const it of page) {
      const node = renderItem(it, ctx);
      if (it.pos) {
        const [r, c, w, h] = it.pos;
        node.style.gridRow = `${r + 1} / span ${h}`;
        node.style.gridColumn = `${c + 1} / span ${w}`;
        for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) taken.add((r + y) * cols + c + x);
      }
      if (it.pinned) node.classList.add("pinned");
      grid.appendChild(node);
    }
    for (let cell = 0; cell < cols * rows && !trusted; cell++) {
      if (taken.has(cell)) continue;
      const slot = el("div", "slot");
      slot.style.gridRow = `${Math.floor(cell / cols) + 1}`;
      slot.style.gridColumn = `${(cell % cols) + 1}`;
      slot.title = "Drop here to place an app exactly in this spot";
      wireSlot(slot, n, cell);
      grid.appendChild(slot);
    }
    card.appendChild(grid);
    wireZone(card, ctx);
    box.appendChild(card);
  });
  const add = el("div", "add-page", "＋ New page");
  add.title = "Drop apps here to put them on a new page";
  add.onclick = () => { if (sel.size < 2 && !boxed) op("insert_page", { page: V.pages.length + 1 }); };
  wireZone(add, { target: `page:${V.pages.length + 1}`, newPage: true });
  box.appendChild(add);
}

function renderLibrary() {
  const list = $("#library");
  list.replaceChildren();
  if (V.library === null) {
    $("#lib-count").textContent = "";
    list.appendChild(el("div", "lib-empty", "This device doesn't expose the App Library."));
    return;
  }
  const items = V.library.filter(matches).sort((a, b) => a.name.localeCompare(b.name));
  $("#lib-count").textContent = query ? `${items.length} of ${V.library.length}` : String(V.library.length);
  if (!items.length) list.appendChild(el("div", "lib-empty", query ? "No matches" : "Drag apps here to keep them only in the App Library."));
  for (const it of items) {
    const row = el("div", "lib-row");
    row.dataset.id = it.id;
    row.append(iconImg(it), el("span", "n", it.name));
    row.title = it.id;
    if (sel.has(it.id)) row.classList.add("selected");
    if (V.moved.includes(it.id)) row.classList.add("moved");
    row.addEventListener("click", (e) => onItemClick(e, it));
    wireDrag(row, it, { target: "library" });
    list.appendChild(row);
  }
}

function renderBank() {
  const bank = $("#bank");
  bank.replaceChildren(...V.bank.map((it) => renderItem(it, { target: "bank" })));
  if (!V.bank.length) bank.appendChild(el("div", "empty-note", "Drag items here to set them aside."));
  $("#bank-count").textContent = V.bank.length ? String(V.bank.length) : "";
}

// A number that changed counts from the old value to the new one, so the eye catches it.
function countTo(node, from, to) {
  if (calm.matches || from === undefined || from === to || document.hidden) return;
  cancelAnimationFrame(countTo.raf);
  const t0 = performance.now(), ms = 420;
  const step = (t) => {
    const k = Math.min(1, (t - t0) / ms), e = 1 - Math.pow(1 - k, 3);
    if (!node.isConnected) return;
    node.textContent = Math.round(from + (to - from) * e).toLocaleString();
    if (k < 1) countTo.raf = requestAnimationFrame(step);
  };
  countTo.raf = requestAnimationFrame(step);
}

function renderUsage() {
  const box = $("#usage");
  box.replaceChildren(el("h2", null, "App usage"));
  const u = V.usage;
  if (!u || !u.ok) {
    box.appendChild(el("p", "note", u && u.error ? u.error
      : `See which apps get used and how many page swipes your layout costs. Read it from the ${D()}'s own memory reports, or from Screen Time synced to this Mac.`));
    const row = el("div", "usage-actions");
    const a = el("button", "primary", `From the ${D()}`);
    a.onclick = () => withBusy(`Reading usage from the ${D()}…`, () => op("load_usage", { source: "device" }));
    const b = el("button", null, "From Screen Time");
    b.title = "Needs Screen Time › Share Across Devices, and Full Disk Access for this app";
    b.onclick = () => withBusy("Reading Screen Time…", () => op("load_usage", { source: "mac" }));
    row.append(a, b);
    box.appendChild(row);
    return;
  }
  box.replaceChildren();
  const head = el("div", "usage-head");
  head.append(el("h2", null, "App usage"), el("span", "count", `${u.source === "device" ? "Device reports" : "Screen Time"} · ${u.days} days`));
  if (u.source === "device") head.title = `From ${u.reports} memory reports on the ${D()}`;
  box.appendChild(head);
  const pct = u.original ? Math.round((1 - u.now / u.original) * 100) : 0;
  const hero = el("div", "usage-hero");
  const big = el("b", null, u.now.toLocaleString());
  hero.append(big, el("span", null, "estimated swipes with this draft"));
  countTo(big, renderUsage.last, u.now);
  renderUsage.last = u.now;
  box.appendChild(hero);
  box.appendChild(el("div", "gain" + (pct < 0 ? " worse" : pct === 0 ? " same" : ""),
    pct > 0 ? `${pct}% fewer than on the ${D()}` : pct < 0 ? `${-pct}% more than on the ${D()}` : `Same as on the ${D()}`));
  // the comparison only appears once the draft differs from the device: until then it says nothing
  if (u.now !== u.original) {
    const max = Math.max(u.original, u.now, 1);
    const bars = el("div", "hbars");
    for (const [label, val, cls] of [["On " + D(), u.original, ""], ["This draft", u.now, "now"]]) {
      const row = el("div", "hbar " + cls);
      const track = el("i");
      track.appendChild(el("u")).style.width = `${Math.max(2, (val / max) * 100)}%`;
      row.append(el("span", null, label), track, el("b", null, val.toLocaleString()));
      bars.appendChild(row);
    }
    box.appendChild(bars);
  }
  if (u.taps_original !== u.taps_now) {
    const t = el("p", "note taps", `Folder taps: ${u.taps_original.toLocaleString()} → ${u.taps_now.toLocaleString()}`);
    t.title = "The extra tap each time you open a folder to reach an app. Total Efficiency can take your most-used apps out of their folders.";
    box.appendChild(t);
  }
  const more = el("div", "usage-actions more");
  const tr = el("button", null, "Trends");
  tr.title = "Apps rising and falling, and how your swipes have changed";
  tr.onclick = () => showTrends().catch((e) => toast(e.message, "error"));
  const cl = el("button", null, "Clean-up ideas");
  cl.title = "Apps with no recorded use and the storage they take. Nothing is removed.";
  cl.onclick = () => showCleanup().catch((e) => toast(e.message, "error"));
  more.append(tr, cl);
  box.appendChild(more);
  const sub = el("div", "usage-sub");
  const tog = el("label", "check badges-toggle");
  const tc = el("input");
  tc.type = "checkbox";
  tc.checked = badges;
  tc.onchange = () => { badges = tc.checked; try { localStorage.setItem("hs.badges", badges ? "1" : "0"); } catch (_) {} render(); };
  tog.append(tc, document.createTextNode(" Show on icons"));
  tog.title = u.unit === "days" ? "Days each app was seen in use, on its icon" : "Opens of each app, on its icon";
  sub.append(el("span", "label", "Most used"), tog);
  box.appendChild(sub);
  const ul = el("ul", "top");
  for (const a of u.top) {
    const li = el("li");
    li.append(iconImg({ icon: a.id, name: a.name }), el("span", "n", a.name),
      el("span", "w", u.source === "device" ? "" : a.opens.toLocaleString()));
    li.title = a.where;
    ul.appendChild(li);
  }
  box.appendChild(ul);
  if (u.background && u.background.length) {
    const n = el("p", "note bg", `Counted less, since iOS also runs them in the background: ${u.background.slice(0, 8).join(", ")}${u.background.length > 8 ? "…" : ""}`);
    box.appendChild(n);
  }
}

// A suggestion to optimise again, shown only when it would save a meaningful number of swipes
// on an untouched draft. "Not now" hides it for a week.
function renderNudge() {
  const box = $("#nudge"), n = V.nudge;
  box.hidden = !n;
  if (!n) return;
  box.replaceChildren();
  const when = n.last_apply ? ` since you applied on ${niceDate(n.last_apply)}` : "";
  const text = el("div", "nudge-text");
  text.append(el("b", null, `Your usage has shifted${when}.`),
    document.createTextNode(` Optimize would save about ${n.saved.toLocaleString()} swipes over ${n.days} days (${n.pct}% fewer).`));
  const show = el("button", "primary", "Show me");
  show.onclick = () => organize("optimize_usage");
  const later = el("button", null, "Not now");
  later.title = "Hide this for a week";
  later.onclick = () => op("snooze_nudge", { days: 7 });
  const never = el("button", "link", "Stop suggesting");
  never.onclick = () => op("set_setting", { key: "nudge", value: false }).then((ok) => ok && toast("Turned off. Turn it back on in Settings.", "ok"));
  box.append(el("i", "nudge-dot"), text, show, later, never);
}

const niceDate = (iso) => new Date(iso + (iso.length === 10 ? "T12:00" : "")).toLocaleDateString(undefined, { day: "numeric", month: "short" });

// When this device's usage has been read before, read it again quietly after the layout
// loads, so trends get a new reading and the suggestion above can appear without being asked.
const autoRead = new Set();
function autoUsage() {
  if (!V || !V.loaded || (V.usage && V.usage.ok) || !V.usage_auto || !V.settings.nudge) return;
  const key = V.device_id || "one";
  if (autoRead.has(key)) return;
  autoRead.add(key);
  op("load_usage", { source: V.usage_auto }, true);
}

function renderDrawer() {
  const folder = openFolder && findItem(openFolder);
  $("#drawer").hidden = !folder;
  if (!folder) return;
  const name = $("#folder-name");
  if (document.activeElement !== name) name.value = folder.name;
  const box = $("#folder-pages");
  box.replaceChildren();
  folder.pages.forEach((page, i) => {
    const fp = el("div", "fpage");
    fp.appendChild(el("div", "num", `Folder page ${i + 1} · ${page.length}/${G().folder}`));
    const g = el("div", "fgrid");
    g.style.setProperty("--fcols", Math.round(Math.sqrt(G().folder)));
    const ctx = { target: `${folder.id}:${i + 1}` };
    for (const it of page) g.appendChild(renderItem(it, ctx));
    fp.appendChild(g);
    wireZone(fp, ctx);
    box.appendChild(fp);
  });
}

function renderSelection() {
  const bar = $("#selection-bar");
  bar.hidden = sel.size === 0;
  $("#sel-count").textContent = `${sel.size} selected`;
  $("#sel-hint").hidden = sel.size < 2;
  document.body.classList.toggle("placing", sel.size > 1);
  $("#sel-library").disabled = V.library === null;
  $("#sel-unpin").hidden = ![...sel].some((i) => (findItem(i) || {}).pinned);
  if (document.activeElement !== $("#reach")) $("#reach").value = (V.settings && V.settings.reach) || "off";
  $("#top-free").checked = !!(V.settings && V.settings.top_free) && V.gaps_ok !== false;
  $("#top-free").disabled = V.gaps_ok === false;
  $("#top-free-note").textContent = V.gaps_ok === false ? `Not available: this ${D()}'s software has no gaps.`
    : "On a page with room, the gap goes at the top.";
  $("#tools-first").checked = !!(V.settings && V.settings.tools_first);
  // times of day come with Screen Time only
  const untimed = V.usage && V.usage.ok && !V.usage.hours;
  $("#when").disabled = !!untimed;
  if (document.activeElement !== $("#when")) $("#when").value = untimed ? "all" : (V.settings && V.settings.when) || "all";
  $("#when-note").textContent = untimed ? "Needs Screen Time from this Mac."
    : "One part of your week, in place of all of it.";
  prefsSummary();
  const can = lockable();
  $("#sel-lock").hidden = !can.length;
  $("#sel-lock").textContent = can.length && can.every((it) => it.locked) ? "Unpin" : "Pin in place";
  const note = $("#locked-note");
  note.hidden = !V.locked;
  note.firstChild.textContent = `${V.locked} pinned in place: ${V.locked === 1 ? "it stays" : "they stay"} where ${V.locked === 1 ? "it is" : "they are"}`;
}

function renderFooter() {
  const s = $("#summary");
  const btn = $("#review");
  if (!V || !V.loaded) { s.textContent = "Read your device to start"; btn.disabled = true; $("#compare").disabled = true; return; }
  const d = V.diff;
  s.replaceChildren();
  const add = (t, b) => { if (b) { s.appendChild(el("b", null, t)); } else s.appendChild(document.createTextNode(t)); };
  if (!d.items_moved && d.pages_before === d.pages_after && !d.gaps_changed) add("No changes");
  else {
    add(`${d.items_moved}`, true); add(` apps moved`);
    if (d.to_app_library) { add(" · "); add(`${d.to_app_library}`, true); add(" to App Library"); }
    if (d.pages_before !== d.pages_after) { add(" · pages "); add(`${d.pages_before} → ${d.pages_after}`, true); }
    if (d.gaps_changed) { add(" · "); add(`${d.gaps_changed}`, true); add(" gap change" + (d.gaps_changed > 1 ? "s" : "")); }
  }
  if (d.problems.length) s.appendChild(el("span", "problem", ` · ${d.problems.length} problem${d.problems.length > 1 ? "s" : ""}`));
  btn.disabled = !d.items_moved && d.pages_before === d.pages_after && !d.gaps_changed;
  $("#compare").disabled = btn.disabled;
}

// ---- interaction -----------------------------------------------------------------------

function onItemClick(e, item) {
  e.stopPropagation();
  if (e.metaKey || e.ctrlKey || e.shiftKey) {
    if (item.kind === "widget") return;
    sel.has(item.id) ? sel.delete(item.id) : sel.add(item.id);
    paintSelection();
    return;
  }
  if (item.kind === "folder") { openFolder = item.id; sel.clear(); render(); return; }
  if (sel.size && !sel.has(item.id)) sel.clear();
  sel.has(item.id) ? sel.delete(item.id) : sel.add(item.id);
  paintSelection();
}

// The drop highlight. dragover fires many times a second, so the page is only touched when the
// highlighted place actually changes.
let marked = null, markedAs = "";
function setMark(node, cls) {
  if (marked === node && markedAs === cls) return;
  clearMarks();
  node.classList.add(cls);
  marked = node;
  markedAs = cls;
}
function clearMarks() {
  if (marked) marked.classList.remove(markedAs);
  marked = null;
  markedAs = "";
}
// A drop redraws the board, which removes the node being dragged, and then the browser may never
// send its dragend. So every drop and dragend, wherever it lands, tidies up afterwards.
for (const ev of ["drop", "dragend"]) document.addEventListener(ev, () => setTimeout(() => { drag = null; dragDone(); }, 0), true);
function dragDone() {
  clearMarks();
  document.body.classList.remove("is-dragging");
  document.querySelectorAll(".dragging").forEach((n) => n.classList.remove("dragging"));
}

function zoneOf(e, node, item) {
  const r = node.getBoundingClientRect();
  const x = (e.clientX - r.left) / r.width;
  if (item.kind !== "widget" && x > 0.28 && x < 0.72 && !drag.ids.includes(item.id)) return "onto";
  return x < 0.5 ? "before" : "after";
}

function wireDrag(node, item, ctx) {
  node.draggable = true;
  node.addEventListener("dragstart", (e) => {
    const ids = sel.has(item.id) ? [...sel] : [item.id];
    drag = { ids };
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", ids.join(","));
    if (ids.length > 1) {        // several at once: say how many under the pointer
      const chip = el("div", "drag-chip", `${ids.length} items`);
      document.body.appendChild(chip);
      e.dataTransfer.setDragImage(chip, 14, 14);
      setTimeout(() => chip.remove(), 0);
    }
    requestAnimationFrame(() => {
      if (!drag) return;
      document.body.classList.add("is-dragging");
      for (const n of document.querySelectorAll("[data-id]")) if (ids.includes(n.dataset.id)) n.classList.add("dragging");
    });
  });
  node.addEventListener("dragend", () => { drag = null; dragDone(); });
  if (ctx.target === "library") return; // library rows aren't insertion points
  node.addEventListener("dragover", (e) => {
    if (!drag) return;
    e.preventDefault();
    e.stopPropagation();
    setMark(node, "ins-" + zoneOf(e, node, item));
  });
  node.addEventListener("drop", (e) => {
    if (!drag) return;
    e.preventDefault();
    e.stopPropagation();
    const zone = zoneOf(e, node, item);
    const ids = drag.ids.filter((i) => i !== item.id);
    clearMarks();
    if (!ids.length) return;
    if (zone === "onto" && e.altKey && ids.length === 1) return op("swap", { a: ids[0], b: item.id });
    if (zone === "onto") return dropOnto(item, ids, ctx);
    const siblings = [...node.parentElement.children].map((c) => c.dataset.id).filter(Boolean);
    let before = item.id;
    if (zone === "after") {
      const rest = siblings.slice(siblings.indexOf(item.id) + 1).filter((i) => !ids.includes(i));
      before = rest[0] || null;
    }
    moveIds(ids, ctx.target, before);
  });
}

function wireSlot(slot, page, cell) {
  slot.addEventListener("dragover", (e) => {
    if (!drag || drag.ids.length !== 1) return;
    e.preventDefault();
    e.stopPropagation();
    setMark(slot, "drop-cell");
  });
  slot.addEventListener("dragleave", () => { if (marked === slot) clearMarks(); });
  slot.addEventListener("drop", (e) => {
    if (!drag || drag.ids.length !== 1) return;
    e.preventDefault();
    e.stopPropagation();
    const id = drag.ids[0];
    clearMarks();
    op("pin", { id, page, cell }).then((ok) => ok && sel.clear());
  });
}

function wireZone(node, ctx) {
  node.addEventListener("dragover", (e) => {
    if (!drag) return;
    e.preventDefault();
    setMark(node, "drop-zone");
  });
  node.addEventListener("dragleave", (e) => { if (!node.contains(e.relatedTarget) && marked === node) clearMarks(); });
  node.addEventListener("drop", (e) => {
    if (!drag) return;
    e.preventDefault();
    const ids = drag.ids;
    clearMarks();
    moveIds(ids, ctx.target, null);
  });
  // with several selected, a click on a page, the dock, the App Bank or the App Library sends them there
  node.addEventListener("click", (e) => {
    if (sel.size < 2 || e.target.closest(".item, .widget, button, input")) return;
    e.stopPropagation();
    placeSelection(ctx.target);
  });
}

// Selected ids in the order they sit in the layout, so they land in that order.
function selectedInOrder() {
  const out = [];
  const walk = (list) => { for (const it of list || []) { if (sel.has(it.id)) out.push(it.id); for (const p of it.pages || []) walk(p); } };
  walk(V.dock); V.pages.forEach(walk); walk(V.bank); walk(V.library);
  for (const i of sel) if (!out.includes(i)) out.push(i);
  return out;
}

async function placeSelection(target) {
  const ids = selectedInOrder();
  const where = target === "dock" ? "the dock" : target === "bank" ? "the App Bank" : target === "library" ? "the App Library"
    : target.startsWith("page:") ? `page ${target.slice(5)}` : "the folder";
  if (target === "library") {
    const bad = ids.map(findItem).filter((it) => it && it.kind !== "app" && it.kind !== "webclip");
    if (bad.length) return toast("Only apps can go to the App Library", "error");
  }
  const n = target.startsWith("page:") ? +target.slice(5) : 0, isNew = n === V.pages.length + 1;
  const page = n && !isNew ? V.pages[n - 1] : null;
  const free = page ? V.slots.page - page.filter((it) => !sel.has(it.id)).reduce((a, it) => a + (it.slots || 1), 0) : Infinity;
  if (!(await op("place_many", { ids, target }))) return;
  sel.clear();
  render();
  toast(isNew ? `Moved ${ids.length} to a new page`
    : free <= 0 ? `Page ${n} is full, so the ${ids.length} went onto a new page after it`
    : free < ids.length ? `Moved ${free} to page ${n}. The other ${ids.length - free} didn't fit and are on a new page after it.`
    : `Moved ${ids.length} to ${where}`);
}

// ---- drag a box around icons to select them ---------------------------------------------

let boxed = false;      // a box was just drawn: the click that ends it must not do anything else
(() => {
  const board = $("#board");
  let start = null, box = null, keep = null, last = null, timer = null;
  const hits = (r) => {
    const now = new Set(keep);
    for (const n of board.querySelectorAll(".item[data-id]")) {
      const b = n.getBoundingClientRect();
      if (b.right > r.x0 && b.left < r.x1 && b.bottom > r.y0 && b.top < r.y1) now.add(n.dataset.id);
    }
    for (const n of board.querySelectorAll(".item[data-id]")) n.classList.toggle("selected", now.has(n.dataset.id));
    sel.clear();
    for (const i of now) sel.add(i);
    renderSelection();
  };
  const draw = () => {
    if (!start || !last) return;
    const br = board.getBoundingClientRect();
    const sx = start.x - board.scrollLeft + br.left, sy = start.y - board.scrollTop + br.top;   // where the drag began, now
    const r = { x0: Math.min(sx, last.x), x1: Math.max(sx, last.x), y0: Math.min(sy, last.y), y1: Math.max(sy, last.y) };
    if (!box) {
      if (r.x1 - r.x0 < 6 && r.y1 - r.y0 < 6) return;
      box = el("div", "marquee");
      document.body.appendChild(box);
      document.body.classList.add("boxing");
    }
    const cx0 = Math.max(r.x0, br.left), cy0 = Math.max(r.y0, br.top), cx1 = Math.min(r.x1, br.right), cy1 = Math.min(r.y1, br.bottom);
    Object.assign(box.style, { left: cx0 + "px", top: cy0 + "px", width: Math.max(0, cx1 - cx0) + "px", height: Math.max(0, cy1 - cy0) + "px" });
    hits(r);
  };
  const edge = () => {       // keep going when the pointer is near the top or bottom of the board
    if (!box || !last) return;
    const br = board.getBoundingClientRect();
    const d = last.y < br.top + 36 ? -14 : last.y > br.bottom - 36 ? 14 : 0;
    if (d) { board.scrollTop += d; draw(); }
  };
  const end = () => {
    if (!start) return;
    clearInterval(timer);
    window.removeEventListener("mousemove", move);
    window.removeEventListener("mouseup", end);
    const drew = !!box;
    if (box) box.remove();
    document.body.classList.remove("boxing");
    start = box = keep = last = null;
    if (drew) { boxed = true; setTimeout(() => { boxed = false; }, 0); paintSelection(); }
  };
  const move = (e) => { last = { x: e.clientX, y: e.clientY }; draw(); };
  board.addEventListener("mousedown", (e) => {
    if (e.button !== 0 || !V || !V.loaded || (window.Tour && window.Tour.active)) return;
    if (e.target.closest(".item, .widget, button, input, a, label, .nudge, .add-page")) return;
    const br = board.getBoundingClientRect();
    if (e.clientX > br.left + board.clientWidth || e.clientY > br.top + board.clientHeight) return;   // the scrollbar
    start = { x: e.clientX - br.left + board.scrollLeft, y: e.clientY - br.top + board.scrollTop };
    keep = new Set(e.shiftKey || e.metaKey || e.ctrlKey ? sel : []);
    last = { x: e.clientX, y: e.clientY };
    timer = setInterval(edge, 30);
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", end);
  });
  // the click a finished box produces lands on whatever is under it; swallow it
  document.addEventListener("click", (e) => { if (boxed) { boxed = false; e.stopPropagation(); e.preventDefault(); } }, true);
})();

async function moveIds(ids, target, before) {
  if (target === "library") {
    const bad = ids.map(findItem).filter((it) => it && it.kind !== "app" && it.kind !== "webclip");
    if (bad.length) return toast("Only apps can go to the App Library", "error");
  }
  const ok = ids.length === 1
    ? await op("move", { id: ids[0], target, before })
    : await op("move_many", { ids, target, before });
  if (ok) sel.clear(), render();
}

async function dropOnto(item, ids, ctx) {
  if (item.kind === "folder") {
    const pages = item.pages || [[]];
    const last = pages.length;
    const room = G().folder - (pages[last - 1] || []).length;
    const target = `${item.id}:${room >= ids.length ? last : last + 1}`;
    if (await op("move_many", { ids, target })) { sel.clear(); toast(`Moved into ${item.name}`); }
    return;
  }
  const name = await promptText("New folder", `A folder with ${item.name} and ${ids.length} more.`, "Folder");
  if (!name) return;
  const page = ctx.target;
  const siblings = locateIndex(item.id, page);
  if (await op("create_folder", { name, ids: [item.id, ...ids], target: page, index: siblings })) sel.clear(), render();
}

function locateIndex(id, target) {
  const list = target === "dock" ? V.dock : target.startsWith("page:") ? V.pages[+target.slice(5) - 1] : [];
  const i = (list || []).findIndex((x) => x.id === id);
  return i < 0 ? null : i;
}

async function newFolderFromSelection() {
  const ids = [...sel].filter((i) => { const it = findItem(i); return it && it.kind !== "folder" && it.kind !== "widget"; });
  if (!ids.length) return;
  const name = await promptText("New folder", `Make a folder from ${ids.length} app${ids.length > 1 ? "s" : ""}.`, "Folder");
  if (!name) return;
  // put it where the first selected app on a page is, else at the end of the last page
  let target = `page:${V.pages.length || 1}`, index = null;
  for (let p = 0; p < V.pages.length; p++) {
    const i = V.pages[p].findIndex((x) => ids.includes(x.id));
    if (i >= 0) { target = `page:${p + 1}`; index = i; break; }
  }
  if (await op("create_folder", { name, ids, target, index })) { sel.clear(); render(); }
}

async function selectionToLibrary() {
  const ids = [...sel].filter((i) => { const it = findItem(i); return it && (it.kind === "app" || it.kind === "webclip"); });
  if (ids.length) await moveIds(ids, "library", null);
}

// ---- devices ------------------------------------------------------------------------------

let DEV = { switching: false, current: null, devices: [] };

const deviceLabel = () => {
  const d = DEV.devices.find((x) => x.udid === DEV.current);
  return d ? d.name || d.udid : "";
};

async function loadDevices() {
  try { DEV = await api("/api/devices"); } catch (_) { return; }
  $("#device-btn").classList.toggle("static", !DEV.switching);
  // nothing chosen yet: take the first connected device
  if (DEV.switching && !DEV.devices.some((d) => d.udid === DEV.current)) {
    const first = DEV.devices.find((d) => d.connected);
    if (first) return selectDevice(first.udid, true);
  }
  renderDeviceMenu();
  if (!V || !V.loaded) render();
}

function renderDeviceMenu() {
  const m = $("#device-menu");
  m.replaceChildren();
  if (!DEV.devices.length) {
    m.appendChild(el("div", "menu-note", "No devices. Connect an iPhone or iPad with a cable and unlock it."));
  }
  for (const d of DEV.devices) {
    const b = el("button", "device-row" + (d.udid === DEV.current ? " current" : ""));
    const dot = el("i", d.connected ? "on" : "off");
    const text = el("span", "t");
    text.append(el("b", null, d.name || d.udid),
      el("small", null, [d.version && ((d.model || "").startsWith("iPad") ? "iPadOS " : "iOS ") + d.version,
        d.connected ? d.connection : "not connected", d.draft && "draft saved"].filter(Boolean).join(" · ")));
    b.append(dot, text);
    b.onclick = () => { m.hidden = true; if (d.udid !== DEV.current) selectDevice(d.udid); };
    m.appendChild(b);
  }
  const cur = DEV.devices.find((d) => d.udid === DEV.current && d.connected);
  if (cur) {
    const w = el("label", "check wifi-row");
    const c = el("input");
    c.type = "checkbox";
    c.disabled = true;
    const note = el("small", null, "Checking…");
    const span = el("span", "t");
    span.append(el("b", null, "Connect over Wi-Fi"), note);
    w.append(c, span);
    w.onclick = (e) => e.stopPropagation();
    m.appendChild(w);
    const show = (s) => {
      if (!s.supported) { w.remove(); return; }
      c.disabled = false;
      c.checked = s.enabled;
      note.textContent = s.enabled
        ? (s.connection === "Wi-Fi" ? "On, and connected over Wi-Fi now." : "On. You can unplug the cable.") + " Keep the device awake and on this Mac's network."
        : "Read and apply without the cable. Turn it on while the cable is plugged in.";
    };
    api("/api/wifi").then(show).catch(() => { note.textContent = "Couldn't reach the device."; });
    c.onchange = async () => {
      c.disabled = true;
      try {
        show(await api("/api/wifi", { on: c.checked }));
        toast(c.checked ? `Wi-Fi is on for ${cur.name || "this device"}. You can unplug the cable.` : "Wi-Fi connection turned off", "ok");
      } catch (e) { c.checked = !c.checked; c.disabled = false; toast(e.message, "error"); }
    };
  }
  const r = el("button", "menu-foot", "Refresh list");
  r.onclick = (e) => { e.stopPropagation(); loadDevices(); };
  m.appendChild(r);
}

async function selectDevice(udid, quiet) {
  if (!quiet && V && V.loaded && V.diff.items_moved) {
    toast("Your changes are kept as this device's draft", "ok");
  }
  try {
    setView(await api("/api/device", { udid }));
    DEV.current = udid;
    sel.clear();
    openFolder = null;
    renderDeviceMenu();
    render();
  } catch (e) { toast(e.message, "error"); }
}

// ---- top-level actions ----------------------------------------------------------------

async function readDevice() {
  for (const [k, v] of ICONS) if (v === "missing") ICONS.delete(k);    // try those icons again
  if (V && V.loaded && (V.diff.items_moved || V.history.undo)) {
    if (!(await confirmBox("Read again?", `This replaces your unapplied changes with what's on the ${D()} now.`, "Read", true))) return;
  }
  try {
    const v = await withBusy(`Reading your ${V && V.loaded ? D() : "device"}…`, () => api("/api/read", {}));
    setView(v);
    sel.clear();
    toast("Read your Home Screen", "ok");
    autoUsage();
  } catch (e) {
    toast(e.message, "error");
  }
}

// ---- side-by-side preview ------------------------------------------------------------------

const snapshot = (v) => ({ dock: v.dock, pages: v.pages, library: v.library === null ? null : v.library.length });

// where each item is: dock, page N, inside a folder on page N, the App Library
function places(view) {
  const at = new Map();
  // an icon's place is its page and its spot on it: thumb reach and top-rows-empty move icons
  // within a page, and the preview has to show that
  const walk = (items, where) => {
    items.forEach((it, i) => {
      at.set(it.id, where + (it.pos ? `@${it.pos[0]},${it.pos[1]}` : where === "dock" ? `@${i}` : ""));
      for (const fp of it.pages || []) for (const k of fp) at.set(k.id, `${where}/${it.name}`);
    });
  };
  walk(view.dock, "dock");
  view.pages.forEach((p, i) => walk(p, `page ${i + 1}`));
  return at;
}

// ids that sit somewhere else in `after` than in `before`
function changedIds(before, after) {
  const a = places(before), b = places(after);
  const out = new Set();
  for (const [id, where] of b) if (a.get(id) !== where) out.add(id);
  return out;
}

// icon size for the preview: as large as fits two pages side by side in this window
function previewCell() {
  const { cols } = G();
  const room = Math.min(1100, window.innerWidth - 32) - 40 - (window.innerWidth < 620 ? 0 : 98) - 14 - 44;
  return Math.max(20, Math.min(46, Math.floor(room / (2 * cols)) - 3));
}

// One page, drawn small and not editable. items carry pos = [row, col, width, height].
function miniPage(items, marks) {
  const { cols, rows } = G();
  const grid = el("div", "pv-grid");
  grid.style.setProperty("--cols", cols);
  grid.style.setProperty("--rows", rows);
  for (const it of items) {
    let node;
    if (it.kind === "widget") {
      node = el("div", "pv-widget", it.name);
    } else {
      node = el("div", "pv-item" + (it.kind === "folder" ? " folder" : ""));
      if (it.kind === "folder") {
        const tile = el("div", "tile");
        for (const k of (it.pages || []).flat().slice(0, 9)) tile.appendChild(iconImg(k, "mini"));
        node.appendChild(tile);
        if ((it.pages || []).flat().some((k) => marks.has(k.id))) node.classList.add("moved");
      } else {
        node.appendChild(iconImg(it));
      }
      node.appendChild(el("div", "name", it.name));
      if (marks.has(it.id)) node.classList.add("moved");
    }
    node.title = it.kind === "folder" ? `${it.name}: ${(it.pages || []).flat().map((k) => k.name).join(", ")}` : it.name;
    if (it.pos) {
      const [r, c, w, h] = it.pos;
      node.style.gridRow = `${r + 1} / span ${h}`;
      node.style.gridColumn = `${c + 1} / span ${w}`;
    }
    grid.appendChild(node);
  }
  return grid;
}

function miniDock(items, marks) {
  const row = el("div", "pv-dock");
  row.style.setProperty("--pv-w", Math.max(4, G().cols));
  for (const it of items) {
    const node = el("div", "pv-item" + (marks.has(it.id) ? " moved" : ""));
    node.append(iconImg(it), el("div", "name", it.name));
    node.title = it.name;
    row.appendChild(node);
  }
  return row;
}

let pvPrefs = { changedOnly: false, step: false };
try { pvPrefs = { ...pvPrefs, ...JSON.parse(localStorage.getItem("hs.preview") || "{}") }; } catch (_) { /* defaults */ }

// Every page before (left) and after (right). before/after: {dock, pages, library}; marks: ids
// outlined on the right. Two view options: only the pages that change, and one page at a time.
function compareView(before, after, marks, labels) {
  const sameIds = (a, b) => a.length === b.length && a.every((x, i) => x.id === b[i].id);
  const inside = (it) => marks.has(it.id) || (it.pages || []).flat().some((k) => marks.has(k.id));
  const rows = [{ label: "Dock", a: () => miniDock(before.dock, new Set()), b: () => miniDock(after.dock, marks),
    changed: !sameIds(before.dock, after.dock), note: null }];
  const n = Math.max(before.pages.length, after.pages.length);
  for (let i = 0; i < n; i++) {
    const a = before.pages[i], b = after.pages[i];
    const count = b ? b.filter(inside).length : 0;
    const changed = !a || !b || count > 0 || !sameIds(a, b);
    const note = !a ? { text: "new page", cls: "add" } : !b ? { text: "removed", cls: "gone" }
      : count ? { text: `${count} changed` } : changed ? { text: "reordered" } : { text: "no change", cls: "same" };
    rows.push({ label: `Page ${i + 1}`, a: a && (() => miniPage(a, new Set())), b: b && (() => miniPage(b, marks)), changed, note });
  }
  rows[0].note = rows[0].changed ? { text: "changed" } : { text: "no change", cls: "same" };

  const box = el("div", "pv-wrap");
  const bar = el("div", "pv-bar");
  const toggle = (text, key) => {
    const l = el("label", "pv-toggle");
    const c = el("input");
    c.type = "checkbox";
    c.checked = pvPrefs[key];
    c.onchange = () => {
      pvPrefs[key] = c.checked;
      try { localStorage.setItem("hs.preview", JSON.stringify(pvPrefs)); } catch (_) { /* private mode */ }
      idx = 0;
      draw();
    };
    l.append(c, el("span", null, text));
    bar.appendChild(l);
  };
  const nChanged = rows.filter((r) => r.changed).length;
  toggle(`Only what changes (${nChanged} of ${rows.length})`, "changedOnly");
  toggle("One page at a time", "step");
  const nav = el("div", "pv-nav");
  const prev = el("button", null, "◀"), next = el("button", null, "▶"), pos = el("span");
  prev.title = "Previous (←)";
  next.title = "Next (→)";
  nav.append(prev, pos, next);
  bar.appendChild(nav);
  const list = el("div", "pv");
  list.style.setProperty("--pvc", previewCell() + "px");
  list.classList.toggle("tiny", previewCell() < 32);
  box.append(bar, list);

  let idx = 0;
  const visible = () => (pvPrefs.changedOnly ? rows.filter((r) => r.changed) : rows);
  const draw = () => {
    const rs = visible();
    idx = Math.max(0, Math.min(idx, rs.length - 1));
    nav.hidden = !pvPrefs.step || rs.length < 2;
    pos.textContent = `${idx + 1} of ${rs.length}`;
    prev.disabled = idx === 0;
    next.disabled = idx >= rs.length - 1;
    list.replaceChildren();
    const head = el("div", "pv-row pv-head");
    head.append(el("div", "pv-label"), el("div", "pv-col", labels[0]), el("div", "pv-col", labels[1]));
    list.appendChild(head);
    if (!rs.length) list.appendChild(el("p", "pv-lib", "Nothing changes on any page."));
    for (const r of pvPrefs.step ? rs.slice(idx, idx + 1) : rs) {
      const row = el("div", "pv-row");
      const l = el("div", "pv-label");
      l.appendChild(el("b", null, r.label));
      if (r.note) l.appendChild(el("span", r.note.cls || "", r.note.text));
      const side = (make, emptyText) => {
        const c = el("div", "pv-col");
        c.appendChild(make ? make() : el("div", "pv-none", emptyText));
        return c;
      };
      row.append(l, side(r.a, "No such page yet"), side(r.b, "Page removed"));
      list.appendChild(row);
    }
    if (before.library !== null && after.library !== null && before.library !== after.library) {
      const d = after.library - before.library;
      list.appendChild(el("p", "pv-lib", `App Library: ${before.library} → ${after.library} apps (${d > 0 ? "+" : ""}${d})`));
    }
  };
  prev.onclick = () => { idx--; draw(); };
  next.onclick = () => { idx++; draw(); };
  box.tabIndex = -1;
  box.addEventListener("keydown", (e) => {
    if (!pvPrefs.step || e.target.matches("input")) return;
    if (e.key === "ArrowLeft") { idx--; draw(); } else if (e.key === "ArrowRight") { idx++; draw(); }
  });
  draw();
  return box;
}

function statRow(pairs) {
  const stats = el("div", "stats");
  for (const [n, t] of pairs) {
    const x = el("div");
    x.appendChild(el("b", null, String(n)));
    x.appendChild(document.createTextNode(t));
    stats.appendChild(x);
  }
  return stats;
}

async function review(applyStep = true) {
  const d = V.diff;
  let before;
  try { before = await api("/api/before"); } catch (e) { return toast(e.message, "error"); }
  const body = el("div");
  const stats = [[d.items_moved, "apps moved"], [d.to_app_library, "to App Library"], [`${d.pages_before}→${d.pages_after}`, "pages"]];
  if (V.usage && V.usage.ok && V.usage.original) stats.push([`${V.usage.original.toLocaleString()}→${V.usage.now.toLocaleString()}`, "est. swipes"]);
  body.appendChild(statRow(stats));
  if (d.problems.length) {
    const ul = el("ul", "problems");
    for (const p of d.problems) ul.appendChild(el("li", null, p));
    body.appendChild(ul);
  }
  body.appendChild(compareView(before, snapshot(V), new Set(V.moved), [`On your ${D()} now`, "After you apply"]));
  const det = el("details", "pv-moves");
  det.appendChild(el("summary", null, `List of moves (${Object.keys(V.moves).length})`));
  const ul = el("ul", "moves");
  for (const [k, v] of Object.entries(V.moves)) {
    const li = el("li");
    li.append(el("span", null, k.replace(/ \[.*\]$/, "")), el("span", "to", v));
    ul.appendChild(li);
  }
  det.appendChild(ul);
  body.appendChild(det);
  if (!applyStep) {
    return modal({ title: "Before and after", body, wide: true, actions: [{ label: "Close", primary: true, value: () => null }] });
  }
  if (V.support && V.support.note) body.appendChild(el("p", "pv-warn", V.support.note));
  if (V.gaps && !V.gaps.readable) {
    body.appendChild(el("p", null, `Gaps: iOS doesn't report empty spaces or hidden pages over USB, so any gaps made on the ${D()} itself will close. `
      + (V.gaps.count ? `The ${V.gaps.count} placed item${V.gaps.count > 1 ? "s" : ""} you set here keep their spots.` : "To keep a gap, place the app in that spot here.")));
  }
  body.appendChild(el("p", null, `Your current layout is backed up first. After writing, the app reads the ${D()} again to check the result.`));
  const actions = [{ label: d.problems.length ? "Close" : "Cancel", value: () => false }];
  if (!d.problems.length) actions.push({ label: "Apply", primary: true, value: () => true });
  if (!(await modal({ title: d.problems.length ? "Fix these first" : `Apply to ${D()}`, body, actions, wide: true }))) return;
  try {
    const res = await withBusy(`Writing to your ${D()}…`, () => api("/api/apply", { token: d.apply_token }));
    setView(res.view);
    const r = res.result;
    const c = r.changed_on_device, n = c ? c.installed.length + c.removed.length : 0;
    if (r.ok) toast(`Applied and verified on the ${D()}` + (n ? `. ${n} app${n === 1 ? " was" : "s were"} installed or removed on the ${D()} while you were editing, which is fine.` : ""), "ok");
    else showResult(r);
  } catch (e) {
    toast(e.message, "error");
  }
}

function showResult(r) {
  const clips = (r.mismatches && r.mismatches.added_by_ios || []).filter((id) => (findItem(id) || {}).kind === "webclip");
  if (r.hidden_webclips && clips.length) return showHiddenClips(r, clips);
  const body = el("div");
  body.appendChild(el("p", null, r.error || `The ${D()} doesn't match the plan exactly. Details:`));
  const pre = el("pre");
  pre.style.cssText = "white-space:pre-wrap;font-size:12px;max-height:40vh;overflow:auto";
  pre.textContent = JSON.stringify(r.mismatches || {}, null, 1);
  body.appendChild(pre);
  body.appendChild(el("p", null, `Backup saved as ${r.backup}. You can restore it from Backups.`));
  modal({ title: "Check the result", body, actions: [{ label: "OK", primary: true, value: () => null }] });
}

// iOS keeps web clips that are off the Home Screen but never reports them over USB; when a
// write frees a spot, it puts one there. Homescreen remembers them from now on.
async function showHiddenClips(r, ids) {
  const body = el("div");
  body.appendChild(el("p", null, `Everything else landed as planned. The ${D()} also had ${ids.length === 1 ? "a web clip" : `${ids.length} web clips`} `
    + "that iOS never reports, and it put them in free spots:"));
  const ul = el("ul", "moves");
  for (const n of r.hidden_webclips) ul.appendChild(el("li", null, n));
  body.appendChild(ul);
  body.appendChild(el("p", null, "Homescreen knows about them now. Send them back to the App Library, or leave them on the Home Screen and arrange them like any app."));
  const act = await modal({ title: "Hidden web clips showed up", body, actions: [
    { label: "Keep them here", value: () => "keep" },
    { label: "Send to App Library", primary: true, value: () => "library" },
  ] });
  if (act !== "library") return;
  if (!(await op("move_many", { ids, target: "library" }))) return;
  try {
    const res = await withBusy(`Writing to your ${D()}…`, () => api("/api/apply", { token: V.diff.apply_token }));
    setView(res.view);
    res.result.ok ? toast("Web clips are in the App Library", "ok") : showResult(res.result);
  } catch (e) { toast(e.message, "error"); }
}

async function showBackups() {
  const { backups } = await api("/api/backups");
  const body = el("div");
  if (!backups.length) body.appendChild(el("p", null, "No backups yet. One is saved before every apply and restore."));
  for (const b of backups) {
    const row = el("div", "backup-row");
    const m = b.match(/^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})-(.*)\.plist$/);
    row.appendChild(el("span", null, m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]} · ${m[7].replace(/-/g, " ")}` : b));
    const btn = el("button", null, "Restore");
    btn.onclick = async () => {
      $("#modal").hidden = true;
      if (!(await confirmBox("Restore this backup?", `This writes that layout to your ${D()}. Your current layout is backed up first.`, "Restore"))) return;
      try {
        const res = await withBusy("Restoring…", () => api("/api/restore", { name: b }));
        setView(res.view);
        res.result.ok ? toast("Restored and verified", "ok") : showResult(res.result);
      } catch (e) { toast(e.message, "error"); }
    };
    row.appendChild(btn);
    body.appendChild(row);
  }
  modal({ title: "Backups", body, actions: [{ label: "Close", primary: true, value: () => null }] });
}

// ---- organize: every action shows its result first, and Cancel puts the draft back ------------

// Run one Organize action, then show the pages before and after it. Nothing is kept unless the
// person says so: Cancel undoes the step.
async function organizeStep(title, busy, run) {
  const was = snapshot(V), token = V.diff.apply_token, pagesWas = V.pages.length;
  const stabWas = V.stability ? V.stability.page_1_moved + V.stability.dock_moved : 0;
  const swipesWas = V.usage && V.usage.ok ? V.usage.now : null;
  const tapsWas = V.usage && V.usage.ok ? V.usage.taps_now : null;
  const ok = await withBusy(busy, run);
  if (!ok) return false;
  if (V.diff.apply_token === token) { toast("Nothing to change: it's already arranged that way", "ok"); return false; }
  const now = snapshot(V);
  const marks = changedIds(was, now);
  const body = el("div");
  const toLib = was.library !== null ? Math.max(0, now.library - was.library) : 0;
  const stats = [[marks.size + toLib, "icons move"], [`${pagesWas}→${V.pages.length}`, "pages"]];
  if (toLib) stats.push([toLib, "to App Library"]);
  if (V.usage && V.usage.ok) {
    const from = swipesWas === null ? V.usage.original : swipesWas;
    stats.push([`${from.toLocaleString()}→${V.usage.now.toLocaleString()}`, "est. swipes"]);
    const tf = tapsWas === null ? V.usage.taps_original : tapsWas;
    if (tf !== V.usage.taps_now) stats.push([`${tf.toLocaleString()}→${V.usage.taps_now.toLocaleString()}`, "folder taps"]);
  }
  body.appendChild(statRow(stats));
  if (V.diff.problems.length) {
    const ul = el("ul", "problems");
    for (const p of V.diff.problems) ul.appendChild(el("li", null, p));
    body.appendChild(ul);
  }
  const st = V.stability;
  if (st && st.page_1_moved + st.dock_moved > stabWas && st.page_1_moved + st.dock_moved >= 3) {
    const bits = [st.page_1_moved && `${st.page_1_moved} of the ${st.page_1_icons} icons on your page 1`,
      st.dock_moved && `${st.dock_moved} of the ${st.dock_icons} in your dock`].filter(Boolean);
    body.appendChild(el("p", "stab", `Compared with your ${D()} now, ${bits.join(" and ")} would be somewhere new. You find those by where they are, without looking, so expect a few days of reaching for the old spot. Tick Leave page 1 alone, or pin the ones that matter, if that is too much.`));
  }
  body.appendChild(compareView(was, now, marks, ["Your draft now", `After ${title}`]));
  body.appendChild(el("p", null, "This only changes the draft. Nothing reaches the device until you apply."));
  const keep = await modal({ title: `${title}: check the result`, body, wide: true, actions: [
    { label: "Cancel", value: () => false },
    { label: "Keep this", primary: true, value: () => true },
  ] });
  if (!keep) { await op("undo"); toast("Left your draft as it was"); return false; }
  toast(`${title} kept. Undo with ⌘Z`, "ok");
  return true;
}

async function organize(name) {
  $("#organize-menu").hidden = true;
  const keep = $("#keep-first").checked;
  if (name === "total_efficiency") return totalEfficiency();
  if (name === "checkup") return showCheckup();
  if (name === "widgets") return showWidgetIdeas();
  if (name === "one_page") return onePage();
  if (name === "folder_page") return folderPage();
  if (name === "themed_rows") return themedRows(keep);
  if (name === "clear_first_page") return clearFirstPage();
  if (name === "focus_pages") return focusPages(keep);
  if (name === "bring_back") return bringBack(keep);
  if (name === "group_types") return groupIntoFolders("types", keep);
  if (name === "group_categories") {
    const ok = await confirmBox("Group by App Store category",
      "This looks up your apps' categories on Apple's public App Store API (only bundle IDs are sent; results are cached on this Mac). You can check and edit the folders before anything changes.",
      "Look up categories");
    return ok && groupIntoFolders("categories", keep);
  }
  const step = {
    optimize_usage: ["Optimize", "Optimizing by usage…", { keep_first_page: false }],
    sort_color: ["Sort by color", "Sorting by color…", { keep_first_page: keep }],
    sort_alpha: ["Sort A–Z", "Sorting…", { keep_first_page: keep }],
  }[name];
  if (step) return organizeStep(step[0], step[1], () => op(name, step[2]));
  return op(name, {});
}

// ---- layout styles and the check-up --------------------------------------------------------

// Run an arranger that answers with a report, show before and after, and hand the report back
// if the result was kept.
async function styleStep(title, busy, name, args) {
  let report = null;
  const kept = await organizeStep(title, busy, async () => {
    try {
      const v = await api("/api/op", { op: name, args });
      report = v.report;
      setView(v);
      return true;
    } catch (e) { toast(e.message, "error"); return false; }
  });
  return kept ? report || {} : null;
}

const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + "s"}`;

async function onePage() {
  if (V.library === null) return toast(`This ${D()} doesn't share its App Library, so apps can't be sent there`);
  const body = el("div");
  body.appendChild(el("p", null, "Keeps the apps and folders you use most on a single page and sends everything else to the App Library. Swipe down on the Home Screen and type a name to open anything there. Nothing is deleted."));
  const row = el("label", "opt");
  const pick = el("select");
  for (const [v, t] of [["", "As many as fit on the page"], ["8", "8"], ["12", "12"], ["16", "16"], ["20", "20"]]) { const o = el("option", null, t); o.value = v; pick.appendChild(o); }
  row.append(el("span", null, "How many to keep"), pick);
  body.appendChild(row);
  const notes = ["Only apps with recorded use are chosen, so the page may be short.", "Your dock isn't touched.",
    V.locked ? `${plural(V.locked, "item")} pinned in place stay where they are.` : "",
    V.protected ? `${plural(V.protected, "app")} you always keep stay on the page.` : "",
    V.settings.tools_first ? "Tools first is on, so distracting apps are not chosen." : "",
    "Widgets can't leave the Home Screen. Any that don't fit on page 1 keep a page of their own."].filter(Boolean);
  const ul = el("ul", "cu-tips");
  for (const n of notes) ul.appendChild(el("li", null, n));
  body.appendChild(ul);
  body.appendChild(el("p", null, "You'll see every page before and after, and can cancel."));
  const go = await modal({ title: "One page", body, actions: [{ label: "Cancel", value: () => false }, { label: "Continue", primary: true, value: () => true }] });
  if (!go) return false;
  const r = await styleStep("One page", "Choosing what you use…", "one_page", { count: pick.value ? Number(pick.value) : null });
  if (r) toast(`${plural(r.on_page_1.length, "item")} on page 1, ${plural(r.to_app_library.length, "app")} in the App Library` + (r.widgets_on_other_pages.length ? `. ${plural(r.widgets_on_other_pages.length, "widget")} kept a page.` : ""), "ok");
  return !!r;
}

async function folderPage() {
  const body = el("div");
  body.appendChild(el("p", null, "Page 1 gets your most-used apps, loose, so each is one tap away. Every other loose app is filed into a folder by type, and the folders go on page 2 with the ones you already have. Widgets stay on their pages."));
  const l = el("label", "opt");
  const c = el("input");
  c.type = "checkbox";
  c.checked = !!V.settings.verb_folders;
  l.append(c, el("span", null, "Name folders by what you do: Listen, Watch, Read, Shop, Pay"));
  body.appendChild(l);
  body.appendChild(el("p", null, "You'll see every page before and after, and can cancel."));
  const go = await modal({ title: "Daily apps, then folders", body, actions: [{ label: "Cancel", value: () => false }, { label: "Continue", primary: true, value: () => true }] });
  if (!go) return false;
  if (c.checked !== !!V.settings.verb_folders) await op("set_setting", { key: "verb_folders", value: c.checked }, true);
  const r = await styleStep("Daily apps, then folders", "Working out app types…", "folder_page", { verbs: c.checked });
  const made = V.pages.slice(1).flat().filter((it) => it.kind === "folder").length;
  if (r) toast(`${plural(r.on_page_1.length, "app")} on page 1, ${plural(made, "folder")} after it` + (r.left_loose.length ? `. ${plural(r.left_loose.length, "app")} fit no folder and stayed loose.` : ""), "ok");
  return !!r;
}

async function themedRows(keep) {
  if (V.gaps_ok === false) return toast(`This ${D()}'s software has no gaps on the Home Screen, so rows can't be kept apart`);
  const ok = await confirmBox("Rows by type",
    `Lays your loose apps out in rows, one kind of app per row, with no folders. A new kind starts a new row, so some rows end early. The kinds you use most come first.${keep ? " Page 1 is left alone." : ""} Widgets and the folders you have go first.`, "Arrange in rows");
  if (!ok) return false;
  const r = await styleStep("Rows by type", "Working out app types…", "themed_rows", { keep_first_page: keep });
  if (!r) return false;
  const body = el("div");
  body.appendChild(el("p", null, "These are the rows, top to bottom. iOS shows no labels for them, so this list is the key."));
  const list = el("div", "rows-list");
  for (const x of r.rows) {
    const d = el("div");
    d.append(el("b", null, `Page ${x.page}, row ${x.row}: ${x.type}`), el("span", null, x.apps.join(", ")));
    list.appendChild(d);
  }
  body.appendChild(list);
  await modal({ title: "Your rows", body, actions: [{ label: "Done", primary: true, value: () => true }] });
  return true;
}

async function clearFirstPage() {
  const r = await styleStep("Tools first", "Finding the distracting apps…", "clear_first_page", {});
  if (r) toast(`${plural(r.moved_off_page_1.length, "app")} moved off page 1`, "ok");
  return !!r;
}

// Which apps count as distracting. The starting guess is by app type; this is where to correct it.
async function editPullApps() {
  let plan;
  try {
    plan = await withBusy("Working out app types…", () => api("/api/plan", { kind: "pull" }));
  } catch (e) { return toast(e.message, "error"); }
  for (const it of plan.items) { it.unticked = !it.pull; it.count = 0; }
  const picked = await pickApps({ title: "Apps to keep off page 1",
    intro: `Tick the apps that pull you in more than you mean to open them. The ticked ones to start with are your ${plan.types.join(", ").toLowerCase()} apps. With Tools first on, Optimize and Total Efficiency keep ticked apps off page 1 and out of the dock. They stay installed and on your Home Screen.`,
    items: plan.items, action: "Save" });
  if (picked === null) return;
  const want = new Set(picked);
  const add = plan.items.filter((it) => want.has(it.id) && !it.pull).map((it) => it.id);
  const drop = plan.items.filter((it) => !want.has(it.id) && it.pull).map((it) => it.id);
  if (add.length) await op("mark_pull", { ids: add, on: true }, true);
  if (drop.length) await op("mark_pull", { ids: drop, on: false }, true);
  toast(add.length + drop.length ? `Saved. ${plural(want.size, "app")} kept off page 1 when Tools first is on.` : "No changes", "ok");
}

// The check-up: what published advice would change about this layout, with the reason for
// each point and a button that does it.
async function showCheckup() {
  let r;
  try {
    r = await withBusy("Checking your layout…", () => api("/api/plan", { kind: "advice" }));
  } catch (e) { return toast(e.message, "error"); }
  if (r.view) setView(r.view);
  const keep = $("#keep-first").checked;
  const acts = {
    optimize: ["Optimize", () => organize("optimize_usage")],
    total_efficiency: ["Total Efficiency…", () => totalEfficiency()],
    one_page: ["One page…", () => onePage()],
    clear_first_page: ["Move them", () => clearFirstPage()],
    fill_from_bottom: ["Move icons down", () => styleStep("Top rows empty", "Moving icons down…", "fill_from_bottom", { keep_first_page: false })],
    bring_back: ["Bring them back…", () => bringBack(keep)],
    widgets: ["Widget ideas…", () => showWidgetIdeas()],
    reach: ["Choose a hand", () => { organizeView("org-prefs"); $("#organize-menu").hidden = false; $("#reach").focus(); toast("Choose the hand you hold the phone in"); }],
  };
  const basis = { measured: "Your usage", observed: "Observed", advice: "Expert advice", rule: "Rule of thumb" };
  const body = el("div");
  body.appendChild(el("p", null, r.summary + (r.has_usage ? "" : " There is no usage data yet, so points that depend on what you use are missing. Read your usage in the App usage panel for the full picture.")));
  let run = null;
  const list = el("div", "cu-list");
  for (const f of r.findings) {
    const card = el("div", "cu");
    card.appendChild(el("b", null, f.title));
    card.appendChild(el("p", null, f.detail));
    const why = el("p", "why");
    why.append(el("span", "cu-basis " + f.basis, basis[f.basis] || f.basis), f.source);
    card.appendChild(why);
    const a = acts[f.action];
    if (a) {
      const btn = el("button", null, a[0]);
      btn.onclick = () => { run = a[1]; $("#modal-actions button").click(); };
      card.appendChild(btn);
    }
    list.appendChild(card);
  }
  if (r.findings.length) body.appendChild(list);
  const tips = el("ul", "cu-tips");
  for (const t of r.tips) { const li = el("li"); li.append(el("b", null, t.title + ". "), t.detail); tips.appendChild(li); }
  body.appendChild(tips);
  await modal({ title: "Layout check-up", body, wide: true, noEnter: true, actions: [{ label: "Close", value: () => null }] });
  if (run) return run();
}

// Apps that are used but only live in the App Library. Lists them (the ones used a lot ticked)
// and returns the ids to bring back, [] when there are none, or null if cancelled.
async function pickFromLibrary(action) {
  if (V.library === null) { toast(`This ${D()} doesn't share its App Library, so there is nothing to bring back`); return []; }
  let plan;
  try {
    plan = await withBusy("Checking the App Library…", () => api("/api/plan", { kind: "library" }));
  } catch (e) { toast(e.message, "error"); return null; }
  if (plan.view) setView(plan.view);
  if (!plan.items.length) { toast("No app that is only in your App Library has recorded use", "ok"); return []; }
  const lots = plan.items.filter((it) => it.a_lot).length;
  for (const it of plan.items) it.unticked = !it.a_lot;
  return pickApps({
    title: lots ? `${lots} app${lots === 1 ? "" : "s"} you use a lot ${lots === 1 ? "is" : "are"} not on your Home Screen` : "Used, but not on your Home Screen",
    intro: `These apps are only in your App Library, yet you use them. The ones you use at least as much as a typical app on your Home Screen are ticked. Ticked apps go onto a page.`,
    items: plan.items, action, unit: plan.unit });
}

async function bringBack(keep) {
  const ids = await pickFromLibrary("Put them on a page");
  if (!ids || !ids.length) return false;
  let report = null;
  const kept = await organizeStep("Bring back", "Bringing them back…", async () => {
    try {
      const v = await api("/api/op", { op: "bring_back", args: { ids, keep_first_page: keep } });
      report = v.report;
      setView(v);
      return true;
    } catch (e) { toast(e.message, "error"); return false; }
  });
  if (kept && report) {
    const pages = [...new Set(report.brought_back.map((x) => x.page))].sort((a, b) => a - b);
    toast(`${report.brought_back.length} app${report.brought_back.length === 1 ? "" : "s"} now on page${pages.length === 1 ? "" : "s"} ${pages.join(", ")}. Run Optimize to rank ${report.brought_back.length === 1 ? "it" : "them"} into place.`, "ok");
  }
  return kept;
}

// Pages for Focus modes: show how use splits across the week, arrange the pages by it, then say
// which pages to choose for each Focus on the device (only iOS can set that).
async function focusPages(keep) {
  let plan;
  try {
    plan = await withBusy("Reading when you use each app…", () => api("/api/plan", { kind: "focus", keep_first_page: keep }));
  } catch (e) { toast(e.message, "error"); return false; }
  if (!plan) return false;
  const [a, b] = plan.work_hours, hh = (h) => `${String(h).padStart(2, "0")}:00`;
  const body = el("div");
  body.appendChild(el("p", null, `This groups your apps by when you use them. Apps you use all week come first. Then come the apps you mostly use in work hours (weekdays ${hh(a)} to ${hh(b)}), on weekday mornings and evenings, and at weekends, each starting on a new page. Apps you hardly use go last. Grouping by time can mean a few more swipes over the whole week than Optimize gives you. The saving comes from each Focus showing fewer pages.`));
  const slots = el("div", "wk-slots");
  for (const sl of plan.slots) {
    const box = el("div", "wk-slot");
    box.append(el("b", null, sl.name), el("span", "share", `${Math.round(sl.share * 100)}% of your opens`));
    const bar = el("div", "wk-bar"), fill = el("i");
    fill.style.width = `${Math.round(sl.share * 100)}%`;
    bar.appendChild(fill);
    box.appendChild(bar);
    const mostly = plan.groups[sl.slot] || [];
    box.appendChild(el("span", "share", mostly.length ? `${mostly.length} mostly used then` : ""));
    const apps = el("div", "apps");
    for (const it of mostly.slice(0, 12)) {
      const t = iconImg(((it.pages || []).flat()[0]) || it);
      t.title = it.name;
      apps.appendChild(t);
    }
    box.appendChild(mostly.length ? apps : el("span", "none", "No apps stand out here"));
    slots.appendChild(box);
  }
  body.appendChild(slots);
  const n = (k) => (plan.groups[k] || []).length;
  body.appendChild(el("p", "note", `${n("always")} used all week, ${n("rest")} hardly used.` + (keep ? " Page 1 is left alone." : "") + " Pinned items stay where they are."));
  body.appendChild(el("p", null, `Homescreen arranges the pages. You then choose which pages each Focus shows on the ${D()}, in Settings. You will get the list after this step.`));
  const go = await modal({ title: "Pages for Focus modes", body, actions: [
    { label: "Cancel", value: () => false },
    { label: "Arrange the pages", primary: true, value: () => true },
  ] });
  if (!go) return false;
  let report = null;
  const kept = await organizeStep("Focus pages", "Arranging by time of use…", async () => {
    try {
      const v = await api("/api/op", { op: "focus_pages", args: { keep_first_page: keep } });
      report = v.report;
      setView(v);
      return true;
    } catch (e) { toast(e.message, "error"); return false; }
  });
  if (!kept || !report) return kept;
  const out = el("div");
  out.appendChild(el("p", null, `After you apply this draft, set up each Focus on the ${D()}: open Settings, then Focus, choose a Focus, and under Customise Screens pick these Home Screen pages.`));
  const list = el("div", "focus-list");
  const focusName = { work: "Work", home: "Personal", weekend: "A weekend Focus" };
  for (const f of report.focus) {
    const row = el("div");
    row.append(el("b", null, focusName[f.slot] || f.name), el("span", null, f.show_pages.length ? `Pages ${f.show_pages.join(", ")}` : "No pages"));
    list.appendChild(row);
  }
  out.appendChild(list);
  out.appendChild(el("p", "note", "The page numbers are for this draft. If you move pages afterwards, they change. Homescreen can't switch a Focus on or choose its pages for you."));
  await modal({ title: "Now set up your Focus modes", body: out, actions: [{ label: "Done", primary: true, value: () => true }] });
  return true;
}

// A list of apps with a tick each. Returns the ids left ticked, or null if cancelled.
async function pickApps({ title, intro, items, action, unit, footer }) {
  const body = el("div");
  body.appendChild(el("p", null, intro));
  const bar = el("div", "pick-bar");
  const count = el("span");
  const all = el("button", null, "Tick all"), none = el("button", null, "Untick all");
  bar.append(count, all, none);
  body.appendChild(bar);
  const list = el("div", "pick-list");
  const boxes = [];
  for (const it of items) {
    const row = el("label", "pick-row");
    const c = el("input");
    c.type = "checkbox";
    c.checked = !it.unticked;
    c.onchange = () => upd();
    const kids = (it.pages || []).flat();
    row.append(c, iconImg(kids[0] || it), el("span", "n", it.name),
      el("span", "w", [it.kind === "folder" ? `folder · ${kids.length} apps` : "",
        it.count ? (unit === "days" ? `${it.count} day${it.count === 1 ? "" : "s"}` : `${it.count} open${it.count === 1 ? "" : "s"}`) : ""].filter(Boolean).join(" · ")));
    row.title = it.kind === "folder" ? kids.map((k) => k.name).join(", ") : it.id;
    boxes.push([c, it.id]);
    list.appendChild(row);
  }
  const upd = () => { count.textContent = `${boxes.filter(([c]) => c.checked).length} of ${boxes.length} ticked`; };
  all.onclick = () => { boxes.forEach(([c]) => { c.checked = true; }); upd(); };
  none.onclick = () => { boxes.forEach(([c]) => { c.checked = false; }); upd(); };
  upd();
  body.appendChild(list);
  if (footer) body.appendChild(footer);
  const go = await modal({ title, body, noEnter: true, actions: [
    { label: "Cancel", value: () => false },
    { label: action, primary: true, value: () => true },
  ] });
  return go ? boxes.filter(([c]) => c.checked).map(([, id]) => id) : null;
}

// Total Efficiency rebuilds the pages, so it asks first, lets you choose which unused apps
// leave the Home Screen, and shows the result before keeping it.
async function totalEfficiency() {
  // Two choices up front, the rest under "More options". What you chose last time is kept.
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem("hs.te") || "{}"); } catch (_) {}
  const body = el("div", "te");
  body.appendChild(el("p", null, "Rebuilds your pages around what you use: most-used first, half-empty pages merged, empty ones removed. You'll see before and after, and can cancel."));
  const sw = (box, title, hint, key, disabled) => {
    const l = el("label", "te-row");
    const c = el("input");
    c.type = "checkbox";
    c.className = "switch";
    c.disabled = !!disabled;
    c.checked = !disabled && !!saved[key];
    const text = el("span");
    text.append(el("b", null, title));
    if (hint) text.append(el("small", null, hint));
    l.append(text, c);
    box.appendChild(l);
    return c;
  };
  const main = el("div", "te-list");
  body.appendChild(main);
  const noLib = V.library === null;
  const lib = sw(main, "Send apps I barely use to the App Library", noLib ? `This ${D()} doesn't share its App Library.` : "You choose which, on the next step.", "lib", noLib);
  const first = sw(main, "Leave page 1 alone", "", "first");
  const more = el("details", "te-more");
  more.appendChild(el("summary", null, "More options"));
  const extra = el("div", "te-list");
  more.appendChild(extra);
  const unit = V.usage && V.usage.ok ? V.usage.unit : null;
  const row = el("label", "te-row");
  const thr = el("select");
  const word = (n) => n === 0 ? "never used"
    : unit === "days" ? `used on ${n} day${n === 1 ? "" : "s"} or fewer`
    : unit === "opens" ? `opened ${n} time${n === 1 ? "" : "s"} or fewer` : `used ${n} time${n === 1 ? "" : "s"} or fewer`;
  for (const n of [0, 1, 2, 3, 5, 10]) { const o = el("option", null, word(n)); o.value = n; thr.appendChild(o); }
  thr.value = String(saved.threshold || 0);
  const rt = el("span");
  rt.append(el("b", null, "Barely used means"));
  row.append(rt, thr);
  extra.appendChild(row);
  const sync = () => { thr.disabled = !lib.checked; row.classList.toggle("off", !lib.checked); };
  lib.onchange = sync;
  sync();
  const back = sw(extra, "Bring back apps I use a lot", "From the App Library. You choose which.", "back", noLib || !V.library.length);
  const free = sw(extra, "Take my most-used apps out of folders", "So they open with one tap.", "free");
  const dock = sw(extra, "Fill free dock spots", "With your most-used apps.", "dock", V.dock.length >= G().dock);
  if (V.protected) {
    const p = el("p", "note");
    const clr = el("button", "link", "Forget them");
    clr.onclick = async () => { if (await op("clear_protected")) p.remove(); };
    p.append(`${V.protected} app${V.protected === 1 ? " is" : "s are"} always kept on your Home Screen. `, clr);
    extra.appendChild(p);
  }
  more.open = back.checked || free.checked || dock.checked || thr.value !== "0";   // show what is switched on
  body.appendChild(more);
  const go = await modal({ title: "Total Efficiency", body, actions: [
    { label: "Cancel", value: () => false },
    { label: "Continue", primary: true, value: () => true },
  ] });
  if (go) {
    try {
      localStorage.setItem("hs.te", JSON.stringify({ lib: lib.checked, first: first.checked, back: back.checked, free: free.checked,
        dock: dock.checked, threshold: Number(thr.value) }));
    } catch (_) {}
  }
  if (!go) return;
  const threshold = Number(thr.value);
  const args = { unused: "keep", fill_dock: dock.checked, keep_first_page: first.checked, free_folders: free.checked, threshold };
  if (lib.checked) {
    let plan;
    try {
      plan = await withBusy("Checking which apps you use…", () => api("/api/plan", { kind: "unused", keep_first_page: first.checked, threshold }));
    } catch (e) { return toast(e.message, "error"); }
    if (plan.view) setView(plan.view);
    if (plan.items.length) {
      const always = el("label", "opt always");
      const ac = el("input");
      ac.type = "checkbox";
      always.append(ac, el("span", null, "Always keep the apps I untick, and don't ask about them again"));
      const send = await pickApps({
        title: threshold ? `${plan.items.length} barely used` : `${plan.items.length} with no recorded use`,
        intro: "Ticked apps go to the App Library. They stay installed and you can drag them back any time. Untick anything you want to keep on your Home Screen.",
        items: plan.items, action: "Continue", unit: plan.unit, footer: always });
      if (send === null) return;
      const kept = plan.items.filter((it) => !send.includes(it.id));
      if (ac.checked && kept.length) {
        // a folder is kept by protecting the apps inside it
        await op("protect", { ids: kept.flatMap((it) => it.kind === "folder" ? (it.pages || []).flat().map((k) => k.id) : [it.id]) }, true);
      }
      if (send.length) {
        args.unused = "library";
        args.keep = kept.map((it) => it.id);
      }
    } else {
      toast(threshold ? "No app on your pages is used that little" : "Every app on your pages has some recorded use", "ok");
    }
  }
  if (back.checked) {
    const ids = await pickFromLibrary("Continue");
    if (ids === null) return;
    if (ids.length) args.bring = ids;
  }
  return organizeStep("Total Efficiency", "Rebuilding your pages…", () => op("total_efficiency", args));
}

// Proposed folders, editable before anything changes: rename a folder, leave one out, move an
// app to another folder or leave it loose.
async function groupIntoFolders(kind, keepFirst) {
  let plan;
  try {
    plan = await withBusy(kind === "types" ? "Working out app types…" : "Looking up categories…",
      () => api("/api/plan", { kind, keep_first_page: keepFirst }));
  } catch (e) { return toast(e.message, "error"); }
  if (!plan.groups.length) return toast(keepFirst ? "No loose apps to group beyond page 1" : "No loose apps to group", "ok");
  const LOOSE = "__loose__";
  const verbs = plan.verbs || {};
  let byVerb = kind === "types" && !!(V.settings && V.settings.verb_folders);
  const groups = plan.groups.map((g) => ({ key: g.name, name: byVerb && verbs[g.name] ? verbs[g.name] : g.name, on: true, items: [...g.items] }));
  let loose = [...plan.loose];
  const start = new Map();   // where each app was proposed, to tell what the person corrected
  for (const g of plan.groups) for (const it of g.items) start.set(it.id, g.name);
  const existing = new Set(plan.existing.map((n) => n.toLowerCase()));
  const body = el("div");
  body.appendChild(el("p", null, "These folders will be made from your loose apps" + (keepFirst ? " (page 1 is left alone)" : "")
    + ". Rename a folder, untick one to leave its apps loose, or use the menu beside an app to move it."));
  if (kind === "types" && Object.keys(verbs).length) {
    const vl = el("label", "opt");
    const vc = el("input");
    vc.type = "checkbox";
    vc.checked = byVerb;
    vc.onchange = () => {            // rename the folders that still carry their standard name
      for (const g of groups) {
        const from = byVerb ? verbs[g.key] : g.key, to = vc.checked ? verbs[g.key] : g.key;
        if (to && g.name === (from || g.key)) g.name = to;
      }
      byVerb = vc.checked;
      draw();
    };
    vl.append(vc, el("span", null, "Name folders by what you do: Listen, Watch, Read, Shop, Pay. Types that share a name share a folder."));
    body.appendChild(vl);
  }
  const box = el("div", "ge");
  body.appendChild(box);
  const options = () => [...new Set([...groups.map((g) => g.key), ...plan.types])];
  const moveTo = (item, from, key) => {
    if (from) from.items = from.items.filter((x) => x.id !== item.id); else loose = loose.filter((x) => x.id !== item.id);
    if (key === LOOSE) loose.push(item);
    else {
      let g = groups.find((x) => x.key === key);
      if (!g) { g = { key, name: key, on: true, items: [] }; groups.push(g); }
      g.items.push(item);
    }
    draw();
  };
  const chip = (item, from) => {
    const c = el("div", "ge-app");
    const s = el("select");
    s.title = "Move to another folder";
    for (const o of options()) {
      const opt = el("option", null, (groups.find((g) => g.key === o) || {}).name || o);
      opt.value = o;
      opt.selected = !!from && from.key === o;
      s.appendChild(opt);
    }
    const l = el("option", null, "Leave loose");
    l.value = LOOSE;
    l.selected = !from;
    s.appendChild(l);
    s.onchange = () => moveTo(item, from, s.value);
    c.append(iconImg(item), el("span", "n", item.name), s);
    return c;
  };
  const draw = () => {
    box.replaceChildren();
    for (const g of groups.filter((x) => x.items.length)) {
      const card = el("div", "ge-card" + (g.on ? "" : " off"));
      const head = el("div", "ge-head");
      const on = el("input");
      on.type = "checkbox";
      on.checked = g.on;
      on.title = "Make this folder";
      on.onchange = () => { g.on = on.checked; draw(); };
      const name = el("input");
      name.value = g.name;
      name.setAttribute("aria-label", "Folder name");
      name.oninput = () => { g.name = name.value; };
      const joins = existing.has(g.name.trim().toLowerCase());
      const same = groups.filter((x) => x.on && x.name.trim().toLowerCase() === g.name.trim().toLowerCase()).reduce((t, x) => t + x.items.length, 0);
      const small = Math.max(same, g.items.length) < 2 && !joins;
      head.append(on, name, el("span", "ge-count" + (small ? " warn" : ""),
        small ? "1 app: needs 2 to make a folder" : `${g.items.length} apps${joins ? " · joins your existing folder" : ""}`));
      card.appendChild(head);
      const apps = el("div", "ge-apps");
      for (const it of g.items) apps.appendChild(chip(it, g));
      card.appendChild(apps);
      box.appendChild(card);
    }
    if (loose.length) {
      const card = el("div", "ge-card loose");
      card.appendChild(el("div", "ge-head", `Staying loose (${loose.length})`));
      const apps = el("div", "ge-apps");
      for (const it of loose) apps.appendChild(chip(it, null));
      card.appendChild(apps);
      box.appendChild(card);
    }
  };
  draw();
  const mem = el("label", "opt ge-remember");
  const mc = el("input");
  mc.type = "checkbox";
  mc.checked = true;
  mem.append(mc, el("span", null, "Remember my changes here (renamed folders, moved apps) for next time"));
  if (kind === "types") {
    body.appendChild(mem);
    const n = plan.remembered ? plan.remembered.apps + plan.remembered.names : 0;
    if (n) {
      const p = el("p", "note");
      const f = el("button", "link", "Forget them");
      f.onclick = async () => { if (await op("remember_types", { forget: true })) { p.textContent = "Forgotten. Open this again to see the standard grouping."; } };
      p.append(`Using ${n} change${n === 1 ? "" : "s"} you made before. `, f);
      body.appendChild(p);
    }
  }
  const go = await modal({ title: kind === "types" ? "Group into folders by type" : "Group by App Store category", body, wide: true, noEnter: true, actions: [
    { label: "Cancel", value: () => false },
    { label: "Continue", primary: true, value: () => true },
  ] });
  if (!go) return;
  if (kind === "types" && mc.checked) {
    const apps = {}, names = {};
    for (const g of groups) {
      const name = g.name.trim();
      if (!name) continue;
      if (plan.types.includes(g.key) && name !== g.key && name !== verbs[g.key]) names[g.key] = name;
      for (const it of g.items) if (start.get(it.id) !== g.key) apps[it.id] = name;
    }
    for (const it of loose) if (start.has(it.id)) apps[it.id] = "";
    if (Object.keys(apps).length || Object.keys(names).length) await op("remember_types", { apps, names }, true);
  }
  if (kind === "types" && byVerb !== !!(V.settings && V.settings.verb_folders)) await op("set_setting", { key: "verb_folders", value: byVerb }, true);
  const out = {};
  for (const g of groups) {
    const name = g.name.trim();
    if (!g.on || !name || !g.items.length) continue;
    out[name] = (out[name] || []).concat(g.items.map((x) => x.id));
  }
  if (!Object.keys(out).length) return toast("No folders chosen");
  return organizeStep("Group into folders", "Filing apps into folders…",
    () => op("file_into_folders", { groups: out, keep_first_page: keepFirst, compact: true }));
}

// Saved layouts: keep the draft under a name, and load one back later (shown before and after
// first, like every other change).
async function showLayouts() {
  const { layouts, others = [] } = await api("/api/layouts");
  const body = el("div");
  body.appendChild(el("p", null, `Keep an arrangement under a name, such as Work or Weekend, and switch back to it later. Layouts are saved on this Mac for this ${D()}. Loading one only changes the draft.`));
  const row = el("div", "lay-new");
  const name = el("input");
  name.placeholder = "Name for the current draft";
  name.maxLength = 60;
  const save = el("button", "primary", "Save current draft");
  row.append(name, save);
  body.appendChild(row);
  const list = el("div", "lay-list");
  body.appendChild(list);
  const imp = el("div", "lay-import");
  const file = el("input");
  file.type = "file";
  file.accept = ".homescreenlayout";
  file.hidden = true;
  const choose = el("button", null, "Import a layout file…");
  choose.onclick = () => file.click();
  imp.append(choose, el("span", "note", "or drop a .homescreenlayout file here"), file);
  body.appendChild(imp);
  const take = async (f) => {
    if (!f) return;
    try {
      if (f.size > 8 * 1024 * 1024) throw new Error("that file is too large to be a layout");
      const bytes = new Uint8Array(await f.arrayBuffer());
      let bin = "";
      for (let k = 0; k < bytes.length; k += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(k, k + 0x8000));
      const v = await api("/api/op", { op: "import_layout", args: { data: btoa(bin) } });
      setView(v);
      done({ again: true });
      toast(`Imported “${v.imported.name}”` + (v.imported.other_grid ? ". It was made for a different screen size, so check it after loading." : ""), "ok");
    } catch (e) { toast(e.message, "error"); }
  };
  file.onchange = () => take(file.files[0]);
  body.ondragover = (e) => { if (e.dataTransfer && [...e.dataTransfer.types].includes("Files")) { e.preventDefault(); imp.classList.add("over"); } };
  body.ondragleave = () => imp.classList.remove("over");
  body.ondrop = (e) => { e.preventDefault(); imp.classList.remove("over"); take(e.dataTransfer.files[0]); };
  let pick = null;
  const done = (v) => { pick = v; $("#modal-actions button").click(); };
  save.onclick = async () => {
    const n = name.value.trim();
    if (!n) return name.focus();
    if (layouts.some((l) => l.name.toLowerCase() === n.toLowerCase())
      && !window.confirm(`Replace the saved layout “${n}” with the current draft?`)) return;
    if (await op("save_layout", { name: n })) { toast(`Saved “${n}”`, "ok"); done(null); }
  };
  name.onkeydown = (e) => { if (e.key === "Enter") save.click(); };
  if (!layouts.length) list.appendChild(el("p", "note", "No saved layouts yet."));
  for (const l of layouts) {
    const r = el("div", "lay-row");
    const when = l.saved ? new Date(l.saved).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
    const info = el("div", "lay-info");
    info.append(el("b", null, l.name), el("span", null, [`${l.pages} page${l.pages === 1 ? "" : "s"}`, `${l.apps} apps`, when].filter(Boolean).join(" · ")));
    const load = el("button", null, "Load");
    load.onclick = () => done({ load: l.name });
    const del = el("button", "danger", "Delete");
    del.onclick = async () => { if (window.confirm(`Delete the saved layout “${l.name}”?`) && await op("delete_layout", { name: l.name })) r.remove(); };
    const exp = el("button", null, "Export");
    exp.title = "Save this layout as a file in Downloads, to move to another Mac or share";
    exp.onclick = async () => {
      try {
        const v = await api("/api/op", { op: "export_layout", args: { name: l.name } });
        toast(`Saved to ${v.exported.path.replace(/^\/(Users|home)\/[^/]+/, "~")}`, "ok");
      } catch (e) { toast(e.message, "error"); }
    };
    r.append(info, load, exp, del);
    list.appendChild(r);
  }
  for (const dev of others) {
    const sec = el("div", "lay-other");
    sec.appendChild(el("h4", null, `From ${dev.name}`));
    const box = el("div", "lay-list");
    const add = (title, sub, name) => {
      const r = el("div", "lay-row"), info = el("div", "lay-info");
      info.append(el("b", null, title), el("span", null, sub));
      const copy = el("button", null, "Copy here");
      copy.title = `Arrange this ${D()} like it. The same apps go in the same places, and apps this ${D()} doesn't have are skipped.`;
      copy.onclick = () => done({ copy: { device: dev.device, name, title: name ? `“${name}” from ${dev.name}` : `${dev.name} as it is now` } });
      r.append(info, copy);
      box.appendChild(r);
    };
    if (dev.current) add("As it is now", "Its current arrangement on this Mac", null);
    for (const l of dev.layouts) add(l.name, [`${l.pages} page${l.pages === 1 ? "" : "s"}`, `${l.apps} apps`].join(" · "), l.name);
    sec.appendChild(box);
    body.appendChild(sec);
  }
  await modal({ title: "Saved layouts", body, noEnter: true, actions: [{ label: "Close", value: () => null }] });
  if (pick && pick.again) return showLayouts();
  if (pick && pick.copy) {
    let rep = null;
    const ok = await organizeStep(`Copy of ${pick.copy.title}`, "Copying the layout…", async () => {
      try {
        const v = await api("/api/op", { op: "copy_layout", args: { device: pick.copy.device, name: pick.copy.name } });
        rep = v.report;
        setView(v);
        return true;
      } catch (e) { toast(e.message, "error"); return false; }
    });
    if (ok && rep) {
      const gone = rep.no_longer_installed.length, fresh = rep.new_since_saved.length;
      const bits = [gone && `${gone} app${gone === 1 ? "" : "s"} not on this ${D()} skipped`,
        fresh && `${fresh} only on this ${D()} went to the App Library`,
        rep.reflowed && `${rep.reflowed} moved to the next page to fit this screen`].filter(Boolean);
      if (bits.length) toast(bits.join("; "), "ok");
    }
    return;
  }
  if (!pick || !pick.load) return;
  let report = null;
  const kept = await organizeStep(`Layout “${pick.load}”`, "Loading the layout…", async () => {
    try {
      const v = await api("/api/op", { op: "load_layout", args: { name: pick.load } });
      report = v.report;
      setView(v);
      return true;
    } catch (e) { toast(e.message, "error"); return false; }
  });
  if (kept && report) {
    const gone = report.no_longer_installed.length, fresh = report.new_since_saved.length;
    if (gone || fresh) toast([gone && `${gone} app${gone === 1 ? "" : "s"} in it no longer installed`,
      fresh && `${fresh} installed since went to the App Library`].filter(Boolean).join("; "), "ok");
  }
}

// ---- trends and clean-up -------------------------------------------------------------------

// Swipes at each usage reading, as a line: one series, so no legend. Hover for the values.
function trendChart(series, applies) {
  const W = 640, H = 200, L = 46, R = 14, T = 14, B = 26;
  const wrap = el("div", "chart");
  const ns = "http://www.w3.org/2000/svg";
  const mk = (tag, attrs) => { const n = document.createElementNS(ns, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); return n; };
  const svg = mk("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Estimated swipes at each usage reading" });
  const day = (d) => Date.parse(d + "T12:00") / 864e5;
  const t0 = day(series[0].date), t1 = Math.max(day(series[series.length - 1].date), t0 + 1);
  const top = Math.max(...series.map((s) => s.swipes), 1);
  const step = Math.pow(10, Math.floor(Math.log10(top))), nice = Math.ceil(top / step) * step;
  const x = (d) => L + ((day(d) - t0) / (t1 - t0)) * (W - L - R), y = (v) => T + (1 - v / nice) * (H - T - B);
  for (const f of [0, 0.5, 1]) {
    svg.appendChild(mk("line", { x1: L, x2: W - R, y1: y(nice * f), y2: y(nice * f), class: "c-grid" }));
    const t = mk("text", { x: L - 8, y: y(nice * f) + 4, class: "c-axis", "text-anchor": "end" });
    t.textContent = (nice * f).toLocaleString();
    svg.appendChild(t);
  }
  for (const [d, anchor] of [[series[0].date, "start"], [series[series.length - 1].date, "end"]]) {
    const t = mk("text", { x: x(d), y: H - 6, class: "c-axis", "text-anchor": anchor });
    t.textContent = niceDate(d);
    svg.appendChild(t);
  }
  for (const a of applies.filter((q) => day(q.date) >= t0 && day(q.date) <= t1)) {
    svg.appendChild(mk("line", { x1: x(a.date), x2: x(a.date), y1: T, y2: H - B, class: "c-apply" }));
    const t = mk("text", { x: x(a.date) + 4, y: T + 9, class: "c-axis" });
    t.textContent = "applied";
    svg.appendChild(t);
  }
  svg.appendChild(mk("polyline", { points: series.map((s) => `${x(s.date)},${y(s.swipes)}`).join(" "), class: "c-line" }));
  const dots = series.map((s) => svg.appendChild(mk("circle", { cx: x(s.date), cy: y(s.swipes), r: 4, class: "c-dot" })));
  const cross = svg.appendChild(mk("line", { y1: T, y2: H - B, class: "c-cross", visibility: "hidden" }));
  const tip = el("div", "chart-tip");
  tip.hidden = true;
  const hit = svg.appendChild(mk("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "transparent" }));
  hit.addEventListener("pointermove", (e) => {
    const box = svg.getBoundingClientRect(), px = ((e.clientX - box.left) / box.width) * W;
    let k = 0;
    series.forEach((s, j) => { if (Math.abs(x(s.date) - px) < Math.abs(x(series[k].date) - px)) k = j; });
    const s = series[k];
    cross.setAttribute("x1", x(s.date)); cross.setAttribute("x2", x(s.date)); cross.setAttribute("visibility", "visible");
    dots.forEach((d, j) => d.classList.toggle("on", j === k));
    tip.replaceChildren(el("b", null, `${s.swipes.toLocaleString()} swipes`), el("span", null, `${niceDate(s.date)} · ${s.pages} pages`));
    tip.hidden = false;
    tip.style.left = `${(x(s.date) / W) * 100}%`;
    tip.style.top = `${(y(s.swipes) / H) * 100}%`;
    tip.classList.toggle("flip", x(s.date) > W * 0.7);
  });
  hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dots.forEach((d) => d.classList.remove("on")); });
  wrap.append(svg, tip);
  return wrap;
}

async function showTrends() {
  const t = await api("/api/trends");
  const body = el("div", "trends");
  if (!t.ok) {
    body.appendChild(el("p", null, t.error));
    body.appendChild(el("p", "note", `Homescreen keeps a reading on this Mac each time app usage is read for this ${D()} (${t.readings} so far). Once a device's usage has been read, it is read again each time you open its layout.`));
    return modal({ title: "Trends", body, actions: [{ label: "Close", primary: true, value: () => null }] });
  }
  const unit = t.unit === "days" ? "days" : "opens";
  body.appendChild(statRow([[`${t.swipes_then.toLocaleString()}→${t.swipes_now.toLocaleString()}`, `est. swipes on the ${D()}`],
    [t.readings, "readings kept"], [t.applies.length, t.applies.length === 1 ? "apply recorded" : "applies recorded"]]));
  body.appendChild(el("h3", null, "Swipes your layout costs, at each reading"));
  body.appendChild(trendChart(t.series, t.applies));
  const table = el("details", "chart-table");
  table.appendChild(el("summary", null, "Show as a table"));
  const tb = el("table");
  tb.appendChild(el("tr")).append(el("th", null, "Date"), el("th", null, "Est. swipes"), el("th", null, "Folder taps"), el("th", null, "Pages"));
  for (const s of t.series) tb.appendChild(el("tr")).append(el("td", null, niceDate(s.date)), el("td", null, s.swipes.toLocaleString()), el("td", null, (s.taps || 0).toLocaleString()), el("td", null, s.pages));
  for (const a of t.applies) tb.appendChild(el("tr")).append(el("td", null, niceDate(a.date)), el("td", null, `applied: ${a.swipes_before.toLocaleString()} → ${a.swipes_after.toLocaleString()}`), el("td"), el("td", null, a.pages));
  table.appendChild(tb);
  body.appendChild(table);
  body.appendChild(el("h3", null, `Since ${niceDate(t.since)}`));
  const cols = el("div", "trend-cols");
  for (const [title, rows, sign] of [["Used more", t.rising, "▲"], ["Used less", t.falling, "▼"]]) {
    const col = el("div");
    col.appendChild(el("h4", null, title));
    if (!rows.length) col.appendChild(el("p", "note", "Nothing to show."));
    const ul = el("ul", "top");
    for (const m of rows) {
      const li = el("li");
      li.append(iconImg({ icon: m.id, name: m.name }), el("span", "n", m.name),
        el("span", "w", `${sign} ${Math.abs(m.change).toLocaleString()} ${unit} (${m.then.toLocaleString()} → ${m.now.toLocaleString()})`));
      ul.appendChild(li);
    }
    col.appendChild(ul);
    cols.appendChild(col);
  }
  body.appendChild(cols);
  if (t.new.length) body.appendChild(el("p", "note", `Newly in use: ${t.new.join(", ")}.`));
  if (t.quiet.length) body.appendChild(el("p", "note", `Gone quiet: ${t.quiet.join(", ")}.`));
  body.appendChild(el("p", "note", t.unit === "days" ? "Counts are the days each app was seen in the device's memory reports." : `Counts are opens over the ${D()}'s last 30 days of Screen Time at each reading.`));
  return modal({ title: "Trends", body, wide: true, actions: [{ label: "Close", primary: true, value: () => null }] });
}

const fmtBytes = (b) => b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e6 ? `${Math.round(b / 1e6)} MB` : b > 0 ? `${Math.max(1, Math.round(b / 1e3))} KB` : "";

// Widget ideas. Homescreen can't add, remove or resize a widget (iOS gives a Mac no way to), so
// this is advice: what each widget on screen is worth, what would be worth adding for the apps
// used most, and a picture of the page with those changes made.
async function showWidgetIdeas() {
  let r;
  try {
    r = await withBusy("Looking at your widgets…", () => api("/api/plan", { kind: "widgets" }));
  } catch (e) { return toast(e.message, "error"); }
  if (r.view) setView(r.view);
  const body = el("div", "wid");
  body.appendChild(el("p", null, `This is advice only. Homescreen can move the widgets you have, but only the ${D()} can add, remove or resize one. `
    + (r.ranked_by === "usage" ? "Ideas are ranked by how much you use each app." : "There is no usage data yet, so ideas follow what is on your first screen.")));
  const chip = (text, cls) => el("span", "wid-chip " + (cls || ""), text);
  const cap = (x) => x.charAt(0).toUpperCase() + x.slice(1);
  const appIcon = (id, name, cls) => iconImg({ icon: id, name }, cls || "tile");

  // the pages that would change, drawn with the changes made
  const byId = new Map(r.current.map((w) => [w.id, w]));
  const swaps = new Map(r.ideas.filter((i) => i.replaces).map((i) => [i.replaces, i]));
  const pages = [...new Set(r.current.filter((w) => w.verdict !== "keep").map((w) => w.page))].sort((a, b) => a - b);
  if (pages.length) {
    const row = el("div", "wid-pages");
    const { cols, rows } = G();
    for (const n of pages) {
      const card = el("div", "wid-page");
      card.appendChild(el("div", "wid-page-name", `Page ${n}, with these changes`));
      const grid = el("div", "wid-grid");
      grid.style.setProperty("--cols", cols);
      grid.style.setProperty("--rows", rows);
      for (const it of V.pages[n - 1] || []) {
        if (!it.pos) continue;
        const [rr, cc, w, h] = it.pos;
        let cell;
        const rev = byId.get(it.id), idea = swaps.get(it.id);
        if (it.kind !== "widget") {
          cell = it.kind === "folder" ? el("div", "wid-icon folder") : appIcon(it.icon, it.name, "wid-icon");
        } else if (idea) {
          cell = el("div", "wid-w new");
          cell.append(appIcon(idea.app, idea.name, "wid-wicon"), el("b", null, idea.name), el("small", null, `${idea.widget} · ${cap(idea.size)}`),
            el("em", null, `in place of ${rev.name}`));
        } else {
          cell = el("div", "wid-w " + (rev ? rev.verdict : "keep"));
          cell.append(appIcon(it.icon, it.name, "wid-wicon"), el("b", null, it.name));
          if (rev && rev.verdict === "drop") cell.appendChild(el("em", null, "remove: frees " + rev.slots + " spots"));
          if (rev && rev.verdict === "check") cell.appendChild(el("em", null, rev.switch_to ? `switch to ${rev.switch_to}` : "worth a look"));
        }
        cell.style.gridRow = `${rr + 1} / span ${h}`;
        cell.style.gridColumn = `${cc + 1} / span ${w}`;
        grid.appendChild(cell);
      }
      card.appendChild(grid);
      row.appendChild(card);
    }
    body.appendChild(row);
  }

  body.appendChild(el("h4", null, "The widgets you have"));
  const cur = el("div", "wid-list");
  if (!r.current.length) cur.appendChild(el("p", "note", "No widgets on your Home Screen."));
  const label = { keep: "Keep", check: "Worth a look", drop: "Wasted space" };
  for (const w of r.current) {
    const li = el("div", "wid-row");
    const text = el("div", "wid-text");
    const head = el("div", "wid-head");
    head.append(el("b", null, w.name), chip(`${cap(w.size)} · page ${w.page}`), chip(label[w.verdict], w.verdict));
    text.append(head, el("span", null, w.why + (w.replace_with ? ` ${w.replace_with} could go here instead.` : "")));
    li.append(appIcon(w.apps[0], w.name), text);
    cur.appendChild(li);
  }
  body.appendChild(cur);

  body.appendChild(el("h4", null, "Worth adding"));
  const add = el("div", "wid-list");
  if (!r.ideas.length) add.appendChild(el("p", "note", r.ranked_by === "usage"
    ? "None of your most-used apps is on the list of apps known to have a widget, apart from the ones you already have."
    : "Read your usage first (the App usage panel) for ideas based on what you open most."));
  for (const i of r.ideas) {
    const li = el("div", "wid-row");
    const text = el("div", "wid-text");
    const head = el("div", "wid-head");
    head.append(el("b", null, i.name), chip(`${i.widget} · ${cap(i.size)}`, "new"));
    text.append(head, el("span", null, i.why), el("span", "wid-where", i.where));
    li.append(appIcon(i.app, i.name), text);
    add.appendChild(li);
  }
  body.appendChild(add);
  if (r.stack) body.appendChild(el("p", "wid-stack", `Smart Stack: ${r.stack.names.join(", ")}. ${r.stack.why}`));
  body.appendChild(el("p", "note", r.how));
  body.appendChild(el("p", "note", r.note));
  return modal({ title: "Widget ideas", body, wide: true, noEnter: true, actions: [{ label: "Close", primary: true, value: () => null }] });
}

// Apps with no recorded use, largest first. Only a list: nothing is removed from here.
async function showCleanup() {
  const r = await withBusy("Adding up what each app takes…", () => api("/api/cleanup", {}));
  if (r.view) setView(r.view);
  const body = el("div");
  if (!r.items.length) {
    body.appendChild(el("p", null, `Every app you installed has some recorded use in the last ${r.days} days.`));
    return modal({ title: "Clean-up ideas", body, actions: [{ label: "Close", primary: true, value: () => null }] });
  }
  body.appendChild(statRow([[r.items.length, "apps not used"], ...(r.sizes ? [[fmtBytes(r.total_bytes), "they take in all"]] : []), [r.days, "days looked at"]]));
  body.appendChild(el("p", null, `These apps have no recorded use in the last ${r.days} days. This is only a list. Homescreen never removes an app. To remove one, touch and hold it on your ${D()} and choose Remove App, or use Offload in Settings to keep its data.`));
  if (r.source === "device") body.appendChild(el("p", "note", "Usage here comes from the device's memory reports, which can miss apps you open briefly. Treat these as candidates and check before removing anything."));
  if (!r.sizes) body.appendChild(el("p", "note", "Storage sizes aren't available from this source."));
  const list = el("div", "pick-list clean");
  for (const it of r.items) {
    const row = el("div", "pick-row");
    row.append(iconImg({ icon: it.id, name: it.name }), el("span", "n", it.name), el("span", "w", it.where), el("b", "sz", fmtBytes(it.bytes)));
    row.title = r.sizes ? `App ${fmtBytes(it.app_bytes) || "0"}, its data ${fmtBytes(it.data_bytes) || "0"}` : it.id;
    list.appendChild(row);
  }
  body.appendChild(list);
  const copy = await modal({ title: "Clean-up ideas", body, noEnter: true, actions: [
    { label: "Copy the list", value: () => true },
    { label: "Close", primary: true, value: () => false },
  ] });
  if (copy) {
    const text = r.items.map((it) => [it.name, fmtBytes(it.bytes)].filter(Boolean).join("\t")).join("\n");
    try { await navigator.clipboard.writeText(text); toast("Copied", "ok"); } catch (_) { toast("Couldn't copy from here", "error"); }
  }
}

// Updates: asks GitHub for the latest release, only when asked to (or at launch if switched on).
async function checkForUpdate(quiet) {
  let u;
  try { u = await api("/api/update" + (quiet ? "" : "?fresh=1")); } catch (e) { u = { error: e.message }; }
  const pill = $("#update-pill");
  pill.hidden = !u.newer && !u.waiting;
  if (u.waiting) pill.textContent = `${u.waiting} installs when you quit`;
  else if (u.newer) pill.textContent = `Update: ${u.latest}`;
  if (quiet) {
    // "Install updates automatically": fetch and check it now, install it when the app is quit
    const auto = V && V.settings && V.settings.auto_update;
    if (auto && u.newer && u.dmg && u.install && u.install.ok && !u.waiting) {
      try {
        const r = await api("/api/update/install", { mode: "quit" });
        u.waiting = r.version;
        pill.hidden = false;
        pill.textContent = `${r.version} installs when you quit`;
      } catch (_) { /* it stays a normal "Update" pill: the person can still install by hand */ }
    }
    return u;
  }
  if (u.error) { toast(`Couldn't check for updates: ${u.error}`, "error"); return u; }
  if (!u.newer) { toast(`You have the latest version (${u.current})`, "ok"); return u; }
  showUpdate(u);
  return u;
}

async function showUpdate(u) {
  if (!u) { try { u = await api("/api/update"); } catch (e) { return toast(e.message, "error"); } }
  const body = el("div");
  if (u.waiting) {      // downloaded and checked already, waiting for the app to be quit
    body.appendChild(el("p", null, `Version ${u.waiting} is downloaded and checked. It installs by itself the next time you quit Homescreen. Restart now to use it straight away.`));
    const now = await modal({ title: `Version ${u.waiting} is ready`, body,
      actions: [{ label: "Later", value: () => false }, { label: "Restart now", primary: true, value: () => true }] });
    if (!now) return;
    $("#busy-text").textContent = "Restarting Homescreen…";
    $("#busy").hidden = false;
    try { await api("/api/update/install", { mode: "now" }); } catch (e) { $("#busy").hidden = true; toast(e.message, "error"); }
    return;
  }
  const can = u.install && u.install.ok && u.dmg;
  let autoBox = null;
  if (can) {
    body.appendChild(el("p", null, `You have ${u.current}. Homescreen can download version ${u.latest}, check it, and restart into it. Your drafts, backups and settings are kept.`));
    if (V && V.loaded && V.diff.items_moved) body.appendChild(el("p", "note", "Your draft is saved and will be there after the restart."));
    if (!(V && V.settings && V.settings.auto_update)) {
      const l = el("label", "opt");
      autoBox = el("input");
      autoBox.type = "checkbox";
      l.append(autoBox, el("span", null, "Install future updates automatically, when I quit"));
      body.appendChild(l);
    }
  } else {
    body.appendChild(el("p", null, `You have ${u.current}. The download page opens in your browser: get the .dmg, open it and drag Homescreen to Applications, replacing the old one.`));
    if (u.install && u.install.why) body.appendChild(el("p", "note", u.install.why));
  }
  const go = await modal({ title: `Version ${u.latest} is available`, body, actions: can
    ? [{ label: "Later", value: () => false }, { label: "Download page", value: () => "page" }, { label: "Install and restart", primary: true, value: () => "install" }]
    : [{ label: "Later", value: () => false }, { label: "Open download page", primary: true, value: () => "page" }] });
  if (autoBox && autoBox.checked) await op("set_setting", { key: "auto_update", value: true }, true);
  if (go === "page") return api("/api/open-release", {}).catch((e) => toast(e.message, "error"));
  if (go !== "install") return;
  $("#busy-text").textContent = `Downloading version ${u.latest}…`;
  $("#busy").hidden = false;
  try {
    await api("/api/update/install", {});
    $("#busy-text").textContent = "Restarting Homescreen…";       // stays up: the app is about to quit
  } catch (e) {
    $("#busy").hidden = true;
    const again = await modal({ title: "The update wasn't installed", body: `${String(e.message).replace(/[.\s]+$/, "")}. Nothing was changed. You can still get it from the download page.`,
      actions: [{ label: "Close", value: () => false }, { label: "Open download page", primary: true, value: () => true }] });
    if (again) api("/api/open-release", {}).catch((x) => toast(x.message, "error"));
  }
}

// ---- wiring ------------------------------------------------------------------------------

// the dock and library containers live for the whole session: wire them once
wireZone($("#dock"), { target: "dock" });
wireZone($("#library"), { target: "library" });
wireZone($("#bank"), { target: "bank" });
$("#read").onclick = readDevice;
$("#device-btn").onclick = (e) => {
  if (!DEV.switching) return;
  e.stopPropagation();
  const m = $("#device-menu");
  m.hidden = !m.hidden;
  if (!m.hidden) loadDevices();
};
// Help and settings: a short list on the left, one section at a time on the right.
function openHelp(start) {
  const sections = [
    ["basics", "The basics", "Everything here is a draft. Nothing reaches your device until you apply.", [
      ["Move an icon", "Drag it. Drop on the edge of another icon to put it beside that one."],
      ["Make a folder", "Drop one app onto the middle of another, or onto a folder."],
      ["Select several", "Drag a box around icons, or ⌘-click them. Hold ⇧ to add to what's selected."],
      ["Keep something exactly here", "Click it, then Pin in place. Optimize, Total Efficiency, the sorts and grouping leave pinned apps and folders on their page, in their spot. You can still drag them yourself."],
      ["Move several at once", "With two or more selected, click a page, the dock, the App Bank or the App Library to send them there. Or drag any one of them."],
      ["Edit a folder", "Click it to rename it, add pages, ungroup it or delete it."],
      ["Set things aside", "Park icons in the App Bank at the bottom while you rearrange."],
    ]],
    ["organize", "Organize", "One-click arrangements. Each shows your pages before and after, and Cancel changes nothing.", [
      ["Optimize", "Moves your most-used apps to the earliest pages. Your pages keep their shape."],
      ["Total Efficiency", "Rebuilds the pages around your usage, merging or removing pages."],
      ["Favour my thumb", "Choose the hand you hold the phone in. Optimize and Total Efficiency then put each page's most-used apps on the bottom rows, on that side. No page gains or loses an icon."],
      ["Bring back apps I use a lot", "Lists apps you open often that are only in the App Library, and puts the ones you tick on a page. Total Efficiency can do the same and rank them into place."],
      ["Layout check-up", "Looks at your layout against published advice and says what it would change. Each point says whether it comes from your own usage, from a study, or from expert opinion, and has a button that does it."],
      ["Keep the top rows empty", "On a page with room, the icons sit in the bottom rows and the gap is at the top, where a thumb doesn't reach. Applies to Optimize, Total Efficiency and the layout styles."],
      ["Tools first", "Keeps apps built to hold your attention (feeds, video, games, shopping) off page 1 and out of the dock, however much you use them. Choose which apps count."],
      ["One page", "Your most-used apps on a single page, everything else in the App Library. Nothing is deleted."],
      ["Daily apps, then folders", "Page 1 your most-used apps, loose. Page 2 the rest, in folders by type or by what you do."],
      ["Rows by type", "No folders: each row holds one kind of app."],
      ["Rank by use during", "Optimize and Total Efficiency can rank apps by one part of your week: work hours, mornings and evenings, or weekends. Arrange for one, save it as a layout, and switch when you like. Needs Screen Time from this Mac."],
      ["Pages for Focus modes", "Groups apps onto pages by when you use them. You then choose which pages each Focus shows, in Settings on the device."],
      ["Group into folders", "Builds folders such as Social, Games and Finance. You can edit them first."],
      ["Sort", "By color, A–Z, or A–Z inside every folder."],
    ]],
    ["usage", "App usage", "Read how much you use each app, from the device or from Screen Time.", [
      ["Numbers on icons", "How much each app is used."],
      ["Swipes", "An estimate of the page swipes your layout costs you."],
      ["Trends", "Apps you use more or less, and your swipes over time."],
      ["Clean-up ideas", "Apps you don't use and the storage they take. Nothing is removed."],
      ["Widget ideas", "Says which widgets earn their space and which would be worth adding for the apps you use most, with a picture of the page. Advice only: widgets are added and removed on the device."],
    ]],
    ["apply", "Save and apply", "You decide when a draft becomes real.", [
      ["Preview", "Every page before and after, side by side."],
      ["Review & Apply", "Backs up the device's layout, writes yours, then checks it."],
      ["Backups", "Restore any earlier layout from the ⋯ menu."],
      ["Layouts", "Save a draft under a name, load it later, or share it as a file. If you have read another device on this Mac, you can copy its layout here."],
      ["Wi-Fi", "Turn it on in the device menu to work without the cable."],
    ]],
    ["keys", "Shortcuts", "", [
      ["⌘Z", "Undo"], ["⇧⌘Z", "Redo"], ["⌘F", "Search"], ["⌘-click", "Select several"], ["Drag on a blank spot", "Select with a box"],
      ["⌥-drop", "Swap two icons"], ["Delete", "Send the selection to the App Library"], ["Esc", "Clear the selection or close a folder"],
    ]],
    ["settings", "Settings", "", null],
  ];
  const body = el("div", "help");
  const nav = el("nav", "help-nav");
  const pane = el("div", "help-pane");
  body.append(nav, pane);
  const show = (id) => {
    const [, title, intro, rows] = sections.find((s) => s[0] === id);
    nav.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.id === id));
    pane.replaceChildren(el("h3", null, title));
    if (intro) pane.appendChild(el("p", "help-intro", intro));
    if (id === "settings") return settings(pane);
    const list = el("div", id === "keys" ? "help-keys" : "help-rows");
    for (const [k, v] of rows) {
      const row = el("div", "help-row");
      row.append(el(id === "keys" ? "kbd" : "b", null, k), el("span", null, v));
      list.appendChild(row);
    }
    pane.appendChild(list);
  };
  const settings = (box) => {
    const toggle = (text, hint, on, change) => {
      const l = el("label", "switch-row");
      const c = el("input");
      c.type = "checkbox";
      c.checked = on;
      c.onchange = () => change(c.checked);
      const t = el("span", "t");
      t.append(el("b", null, text), el("small", null, hint));
      l.append(t, c);
      box.appendChild(l);
    };
    toggle("Suggest optimising", "Show a banner when Optimize would save a meaningful number of swipes.",
      !(V && V.settings && V.settings.nudge === false), (v) => op("set_setting", { key: "nudge", value: v }, true));
    toggle("Check for updates at launch", "Only asks GitHub for the newest version number.",
      !!(V && V.settings && V.settings.auto_update_check), (v) => op("set_setting", { key: "auto_update_check", value: v }, true));
    toggle("Install updates automatically", "Checks at launch, downloads a new version in the background, and installs it when you quit. The Mac app only.",
      !!(V && V.settings && V.settings.auto_update), (v) => op("set_setting", { key: "auto_update", value: v }, true));
    const about = el("div", "about");
    const tour = el("button", null, "Take the tour");
    tour.onclick = () => { $("#modal-actions button").click(); window.Tour.welcome(); };
    const check = el("button", null, "Check for updates");
    check.onclick = () => { $("#modal-actions button").click(); checkForUpdate(false); };
    about.append(tour, check, el("span", "spacer"), el("span", null, `Version ${(V && V.version) || "?"}`));
    box.appendChild(about);
  };
  for (const [id, title] of sections) {
    const b = el("button", null, title);
    b.dataset.id = id;
    b.onclick = () => show(id);
    nav.appendChild(b);
  }
  show(start || "basics");
  modal({ title: "Help", body, noEnter: true, actions: [{ label: "Done", primary: true, value: () => null }] });
  $("#modal .modal-card").classList.add("help-card");
}
$("#help").onclick = () => openHelp("basics");
$("#settings-btn").onclick = () => openHelp("settings");
$("#more-btn").onclick = (e) => { e.stopPropagation(); $("#more-menu").hidden = !$("#more-menu").hidden; };
$("#more-menu").addEventListener("click", () => { $("#more-menu").hidden = true; });
$("#read-empty").onclick = readDevice;
$("#undo").onclick = () => op("undo");
$("#redo").onclick = () => op("redo");
$("#reset").onclick = async () => {
  if (await confirmBox("Reset all changes?", `Go back to the layout as read from the ${D()}. You can undo this.`, "Reset", true)) op("reset");
};
$("#review").onclick = () => review(true);
$("#compare").onclick = () => review(false);
$("#backups-btn").onclick = () => showBackups().catch((e) => toast(e.message, "error"));
$("#layouts-btn").onclick = () => showLayouts().catch((e) => toast(e.message, "error"));
$("#update-pill").onclick = () => showUpdate();
// The Organize menu has three views: the main list, "more ways to arrange" and "preferences".
function organizeView(id) {
  for (const v of document.querySelectorAll("#organize-menu .menu-view")) v.hidden = v.id !== id;
  $("#organize-menu").scrollTop = 0;
}
// What is switched on, in a few words, under "Preferences" in the main list.
function prefsSummary() {
  const st = (V && V.settings) || {};
  const bits = [$("#keep-first").checked && "Page 1 left alone",
    st.reach && st.reach !== "off" && (st.reach === "either" ? "Either thumb" : st.reach === "right" ? "Right thumb" : "Left thumb"),
    st.top_free && "Top rows empty", st.tools_first && "Tools first",
    st.when && st.when !== "all" && ({ work: "Work hours", home: "Mornings and evenings", weekend: "Weekends" })[st.when]].filter(Boolean);
  $("#prefs-summary").textContent = bits.length ? bits.join(" · ") : "Nothing switched on.";
}
window.organizeView = organizeView;      // the tour opens the menu too
document.querySelectorAll("#organize-menu [data-go]").forEach((b) => { b.onclick = (e) => { e.stopPropagation(); organizeView(b.dataset.go); }; });
$("#organize-btn").onclick = (e) => {
  e.stopPropagation();
  organizeView("org-main");
  $("#organize-menu").hidden = !$("#organize-menu").hidden;
};
document.querySelectorAll("#organize-menu [data-op]").forEach((b) => { b.onclick = () => organize(b.dataset.op); });
document.addEventListener("click", (e) => {
  if (!$("#organize-menu").contains(e.target) && !$("#organize-menu").hidden) { $("#organize-menu").hidden = true; organizeView("org-main"); }
  if (!$("#more-menu").contains(e.target)) $("#more-menu").hidden = true;
  if (!$("#device-menu").contains(e.target)) $("#device-menu").hidden = true;
});
$("#keep-first").checked = localStorage.getItem("hs.keepFirst") !== "0";
$("#keep-first").onchange = (e) => { try { localStorage.setItem("hs.keepFirst", e.target.checked ? "1" : "0"); } catch (_) {} prefsSummary(); };
$("#keep-first").closest(".menu-row").onclick = (e) => e.stopPropagation();
$("#search").oninput = (e) => { query = e.target.value.trim().toLowerCase(); render(); };
$("#sel-folder").onclick = newFolderFromSelection;
$("#sel-library").onclick = selectionToLibrary;
$("#sel-unpin").onclick = () => op("unpin", { ids: [...sel] }).then((ok) => ok && (sel.clear(), render()));
$("#sel-clear").onclick = () => { sel.clear(); paintSelection(); };
$("#sel-lock").onclick = async () => {
  const can = lockable();
  if (!can.length) return;
  const on = !can.every((it) => it.locked);
  if (!(await op("lock", { ids: can.map((it) => it.id), on }))) return;
  const what = can.length === 1 ? can[0].name : `${can.length} items`;
  sel.clear();
  render();
  toast(on ? `${what} pinned in place. Organize will leave ${can.length === 1 ? "it" : "them"} here.` : `${what} can move again`);
};
$("#reach").onclick = (e) => e.stopPropagation();
$("#reach").onchange = async (e) => {
  const value = e.target.value;
  if (await op("set_setting", { key: "reach", value }))
    toast(value === "off" ? "Thumb reach is off" : `Optimize and Total Efficiency will favour your ${value === "either" ? "thumbs" : value + " thumb"}`);
};
for (const [id, key, on, off] of [
  ["#top-free", "top_free", "Optimize and Total Efficiency will keep the top rows empty where a page has room", "Icons will fill pages from the top again"],
  ["#tools-first", "tools_first", "Optimize and Total Efficiency will keep distracting apps off page 1", "Tools first is off"]]) {
  $(id).onclick = (e) => e.stopPropagation();
  $(id).closest(".menu-row").onclick = (e) => e.stopPropagation();
  $(id).onchange = async (e) => { if (await op("set_setting", { key, value: e.target.checked })) toast(e.target.checked ? on : off); };
}
$("#pull-edit").onclick = (e) => { e.preventDefault(); e.stopPropagation(); $("#organize-menu").hidden = true; editPullApps(); };
$("#when").onclick = (e) => e.stopPropagation();
$("#when").onchange = async (e) => {
  const value = e.target.value, label = e.target.selectedOptions[0].textContent.toLowerCase();
  if (await op("set_setting", { key: "when", value }))
    toast(value === "all" ? "Optimize and Total Efficiency rank by the whole week" : `Optimize and Total Efficiency will rank by ${label}`);
};
$("#unlock-all").onclick = async (e) => {
  e.stopPropagation();
  if (await op("unlock_all")) toast("Nothing is pinned in place now");
};
$("#drawer-close").onclick = () => { openFolder = null; render(); };
$("#folder-name").onchange = (e) => {
  const name = e.target.value.trim();
  if (openFolder && name) op("rename_folder", { id: openFolder, name });
};
$("#folder-name").onkeydown = (e) => { if (e.key === "Enter") e.target.blur(); };
$("#folder-add-page").onclick = () => {
  const f = findItem(openFolder);
  if (!f) return;
  // an empty folder page appears once something is dropped on it; show a target now
  f.pages.push([]);
  renderDrawer();
};
$("#folder-dissolve").onclick = async () => {
  const f = findItem(openFolder);
  if (f && await confirmBox(`Remove “${f.name}”?`, "Its apps go back to where the folder was.", "Remove folder", true)) {
    openFolder = null;
    op("dissolve_folder", { id: f.id });
  }
};
$("#folder-delete").onclick = async () => {
  const f = findItem(openFolder);
  if (!f) return;
  if (V.library === null) return toast("This device doesn't expose the App Library", "error");
  const n = (f.pages || []).flat().length;
  if (await confirmBox(`Delete “${f.name}” and its apps?`, `The folder is removed and its ${n} app${n === 1 ? "" : "s"} go to the App Library. They stay installed.`, "Delete folder", true)) {
    openFolder = null;
    op("delete_folder", { id: f.id, to: "library" });
  }
};
$("#board").addEventListener("click", (e) => {
  if (!e.target.closest(".item, .widget, button") && sel.size) { sel.clear(); paintSelection(); }
});
document.addEventListener("keydown", (e) => {
  if (e.target.matches("input") || !$("#modal").hidden) return;
  const mod = e.metaKey || e.ctrlKey;
  if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); op(e.shiftKey ? "redo" : "undo"); }
  else if (e.key === "Escape") { sel.clear(); openFolder = null; render(); }
  else if ((e.key === "Backspace" || e.key === "Delete") && sel.size) { e.preventDefault(); selectionToLibrary(); }
  else if (mod && e.key.toLowerCase() === "f") { e.preventDefault(); $("#search").focus(); }
});
window.addEventListener("beforeunload", (e) => {
  if (V && V.loaded && V.diff.items_moved) { e.preventDefault(); e.returnValue = ""; }
});

api("/api/state").then(setView).catch((e) => { toast(e.message, "error"); setView({ loaded: false }); }).then(loadDevices)
  .then(() => {
    if (V && V.settings && (V.settings.auto_update_check || V.settings.auto_update)) checkForUpdate(true);
    autoUsage();
    if (V && V.settings && !V.settings.tour_done && window.Tour) window.Tour.welcome();   // first run
  });
