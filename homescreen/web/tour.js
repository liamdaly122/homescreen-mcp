// First-run tour. Asks what the person wants from the app, then walks the real editor with a
// spotlight: a few steps ask them to try the thing (drag an icon, undo it, open Organize) and
// move on when they have. It never applies anything; every action in it is a draft change.
"use strict";

window.Tour = (() => {
  const GOALS = [
    { id: "swipes", label: "Fewer swipes", hint: "Put the apps I use most within easy reach" },
    { id: "tidy", label: "Tidy folders", hint: "File my loose apps into folders for me" },
    { id: "hand", label: "Arrange by hand", hint: "Drag everything exactly where I want it" },
    { id: "layouts", label: "Several layouts", hint: "Save arrangements and switch between them" },
  ];
  const HUES = [8, 265, 140, 205, 38, 320, 95, 232, 172, 350, 52, 288];   // one per mini tile
  const USE = [3, 9, 1, 12, 5, 2, 8, 0, 11, 4, 7, 6];                     // pretend usage rank
  const JUMBLE = [5, 0, 9, 3, 11, 7, 1, 8, 2, 10, 4, 6];

  let root = null, spot, card, blocks, hole, steps = [], at = 0, goals = new Set();
  let base = 0, tick = null, advance = null, cycle = null, active = false;

  const dev = () => (V && V.loaded ? D() : "iPhone or iPad");
  const reduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---- the little phone with tiles that rearrange themselves ---------------------------

  function phone() {
    const p = el("div", "tp");
    const grid = el("div", "tp-grid");
    const tiles = HUES.map((h, k) => {
      const t = el("i", "tp-tile");
      t.style.setProperty("--h", h);
      t.style.setProperty("--d", `${k * 45}ms`);
      grid.appendChild(t);
      return t;
    });
    const dock = el("div", "tp-dock");
    for (const h of [150, 212, 28]) { const d = el("i"); d.style.setProperty("--h", h); dock.appendChild(d); }
    p.append(grid, dock);
    const place = (order, marks = {}) => order.forEach((tile, slot) => {
      const t = tiles[tile];
      t.style.transform = `translate(${(slot % 4) * 100}%, ${Math.floor(slot / 4) * 100}%)`;
      t.className = "tp-tile" + (marks[tile] ? " " + marks[tile] : "");
    });
    const byUse = [...HUES.keys()].sort((a, b) => USE[b] - USE[a]);
    const byHue = [...HUES.keys()].sort((a, b) => HUES[a] - HUES[b]);
    const show = (mode) => {
      clearInterval(cycle);
      if (mode === "swipes") place(byUse, Object.fromEntries(byUse.slice(0, 4).map((t) => [t, "hot"])));
      else if (mode === "tidy") place(byHue, Object.fromEntries(byHue.map((t, k) => [t, "g" + Math.floor(k / 4)])));
      else if (mode === "hand") {
        const o = [...JUMBLE];
        place(o, { [o[6]]: "lift" });
        setTimeout(() => { [o[0], o[6]] = [o[6], o[0]]; if (p.isConnected) place(o, { [o[0]]: "lift" }); }, 450);
      } else if (mode === "layouts") {
        let flip = false;
        place(byHue);
        cycle = setInterval(() => { if (!p.isConnected) return clearInterval(cycle); flip = !flip; place(flip ? byUse : byHue); }, 1300);
      } else place(JUMBLE);
    };
    show("jumble");
    return { node: p, show };
  }

  // ---- welcome and finish cards --------------------------------------------------------

  function hero(build) {
    close();
    root = el("div", "tour tour-center");
    const c = el("div", "tour-hero");
    c.setAttribute("role", "dialog");
    c.setAttribute("aria-modal", "true");
    build(c);
    root.appendChild(c);
    document.body.appendChild(root);
    active = true;
    const first = c.querySelector("button.primary");
    if (first) first.focus();
  }

  function welcome() {
    const saved = (V && V.settings && V.settings.tour_goals) || [];
    goals = new Set(saved.filter((g) => GOALS.some((x) => x.id === g)));
    hero((c) => {
      const art = phone();
      const name = V && V.loaded && V.device && V.device.DeviceName;
      const copy = el("div", "tour-copy");
      copy.append(el("div", "tour-eyebrow", "Welcome"), el("h2", null, "Let's get your Home Screen in order"),
        el("p", null, name ? `A one-minute tour of the editor, using ${name}. Tell me what you're after and I'll only show the parts you need.`
          : "A one-minute tour of the editor. Tell me what you're after and I'll only show the parts you need."));
      const chips = el("div", "tour-goals");
      const count = el("span", "tour-count");
      const upd = (last) => {
        const n = plan().length;
        const mins = n <= 9 ? "a minute" : n <= 15 ? "two minutes" : "three minutes";
        count.textContent = goals.size ? `${n} steps, about ${mins}` : `Full tour: ${n} steps, about ${mins}`;
        art.show(last && goals.has(last) ? last : [...goals].pop() || "jumble");
      };
      for (const g of GOALS) {
        const b = el("button", "tour-goal");
        b.type = "button";
        b.setAttribute("aria-pressed", goals.has(g.id));
        b.append(el("b", null, g.label), el("span", null, g.hint));
        b.onclick = () => {
          goals.has(g.id) ? goals.delete(g.id) : goals.add(g.id);
          b.setAttribute("aria-pressed", goals.has(g.id));
          upd(g.id);
        };
        b.onmouseenter = () => art.show(g.id);
        b.onmouseleave = () => upd();
        chips.appendChild(b);
      }
      copy.append(el("div", "tour-pick", "What do you want to do? Pick any, or none for everything."), chips);
      const foot = el("div", "tour-foot");
      const later = el("button", null, "Not now");
      later.onclick = () => close();
      const never = el("button", "link", "Don't show this again");
      never.onclick = () => finish(false);
      const go = el("button", "primary", "Start the tour");
      go.onclick = () => begin();
      foot.append(count, el("span", "spacer"), later, go);
      copy.append(foot, never);
      c.append(art.node, copy);
      upd();
    });
  }

  function finale() {
    hero((c) => {
      c.classList.add("done");
      const art = phone();
      setTimeout(() => art.show("tidy"), 500);
      const copy = el("div", "tour-copy");
      copy.append(el("div", "tour-eyebrow", "That's the tour"), el("h2", null, "You're ready"),
        el("p", null, `Everything you do is a draft until you choose Review & Apply, and your ${dev()}'s layout is backed up first. Open the tour again any time from the ⋯ menu.`));
      const acts = el("div", "tour-next");
      const all = !goals.size;
      const offer = (label, hint, fn) => {
        const b = el("button", "tour-goal");
        b.append(el("b", null, label), el("span", null, hint));
        b.onclick = () => { finish(true); fn(); };
        acts.appendChild(b);
      };
      if (V && V.loaded) {
        if (all || goals.has("swipes")) offer("Optimize now", "See the before and after first", () => organize("optimize_usage"));
        if (all || goals.has("tidy")) offer("Group into folders", "Check the folders before they're made", () => organize("group_types"));
        if (goals.has("layouts")) offer("Save this layout", "Keep today's arrangement under a name", () => $("#layouts-btn").click());
      }
      if (acts.children.length) copy.append(el("div", "tour-pick", "Start with one of these, or just explore."), acts);
      const foot = el("div", "tour-foot");
      const again = el("button", null, "Change what I'm shown");
      again.onclick = () => welcome();
      const ok = el("button", "primary", "Done");
      ok.onclick = () => finish(true);
      foot.append(el("span", "spacer"), again, ok);
      copy.appendChild(foot);
      c.append(art.node, copy);
    });
    save();
  }

  // ---- the steps -----------------------------------------------------------------------

  function plan() {
    const all = !goals.size, has = (g) => all || goals.has(g);
    const loaded = V && V.loaded;
    const name = loaded && V.device && V.device.DeviceName;
    const s = [];
    if (!loaded) s.push({ target: () => [$("#read-empty")], side: "bottom", open: true,
      title: "First, read your device",
      body: "Plug in your iPhone or iPad with a cable, unlock it and tap Trust if it asks. Homescreen takes a copy of the layout to work on. The device itself isn't touched.",
      task: { text: "Click Read device", done: () => V && V.loaded } });
    s.push({ target: () => [$("#pages .page")], side: "right", open: true,
      title: name ? `This is ${name}` : "This is your Home Screen",
      body: "Each panel is one page, in the same order as on the device. Anything you change here is a draft, so have a go.",
      task: { text: "Drag any icon to a new spot", done: () => V.history.undo > base } });
    s.push({ target: () => [$("#undo"), $("#redo")], side: "bottom", open: true,
      title: "Nothing is ever lost",
      body: "Undo goes back as far as you like, and ⌘Z works too. Reset, in the ⋯ menu, returns to the layout as it was read.",
      task: { text: "Click Undo to put that icon back", when: () => V.history.undo > 0, done: () => V.history.undo < base } });
    if (has("hand")) {
      s.push({ target: () => [$("#pages .item.folder") || $("#pages .item")], side: "right",
        title: "Folders work like on the phone",
        body: "Drop one app on the middle of another to make a folder, or onto a folder to put it inside. Click a folder to rename it, add pages or delete it." });
      s.push({ target: () => [document.querySelectorAll("#pages .page")[1] || $("#pages .page")], side: "right",
        title: "Move lots of apps at once",
        body: "Drag a box around the icons you want, starting on a blank spot, or ⌘-click them. Then click the page they should go to. If the page fills up, the rest go onto a new page after it." });
      s.push({ target: () => [$("#library-panel .lib-head"), $("#library")], side: "left",
        title: "The App Library",
        body: "Apps here are still installed but off your Home Screen. Drag an app in to hide it, or out to bring it back." });
      s.push({ target: () => [$(".bank-row")], side: "top",
        title: "A place to put things down",
        body: "Park apps, folders or widgets in the App Bank while you rearrange, then drag them back where you want them." });
    }
    if (has("swipes")) s.push({ target: () => [$("#usage")], side: "left",
      title: "See what you really use",
      body: `Read your app usage from the ${dev()} or from Screen Time. You'll get a number on every icon and a count of the swipes your layout costs you.` },
      { target: () => [$(".usage-actions.more") || $("#usage")], side: "left",
        title: "It keeps track over time",
        body: "Each reading is kept on this Mac. Trends shows which apps you use more or less. Clean-up ideas lists the apps you never open, with the storage each takes. When running Optimize again would save a good number of swipes, a banner tells you." });
    if (has("swipes") || has("tidy")) {
      s.push({ target: () => [$("#pages .item.locked") || $("#pages .item:not(.folder)") || $("#pages .item")], side: "right",
        title: "Keep your favourites where they are",
        body: "Before you let Homescreen rearrange things, click any app or folder you want left alone and choose Pin in place. It keeps its page and its exact spot through every Organize action, and is never sent to the App Library. You can still drag it yourself." });
      s.push({ target: () => [$("#organize-btn")], side: "bottom", open: true,
        title: "Let Homescreen do the work",
        body: "Organize holds the one-click arrangements. The less common ones are under More ways to arrange.",
        task: { text: "Click Organize to open it", done: () => !$("#organize-menu").hidden },
        leave: (to) => { if (!to || !to.menu) $("#organize-menu").hidden = true; } });
      const picks = [];
      if (has("swipes")) picks.push("optimize_usage", "total_efficiency");
      if (has("tidy")) picks.push("group_types");
      s.push({ menu: true, target: () => [$("#organize-menu")], side: "left",
        title: all ? "Three worth knowing" : has("swipes") && has("tidy") ? "The ones for you" : has("swipes") ? "Two ways to cut swipes" : "Folders made for you",
        body: [has("swipes") && "Optimize moves your most-used apps to the earliest pages and keeps your pages the same shape. Total Efficiency goes further and merges or removes pages. Under Preferences, set Favour my thumb to the hand you hold the phone in, and both also put your top apps on the bottom rows, on that side. Layout check-up tells you what it would change first.",
          has("tidy") && "Group into folders by type builds folders such as Social, Games and Finance, and lets you edit them first.",
          "Each one shows your pages before and after, and Cancel leaves everything as it was."].filter(Boolean).join(" "),
        enter: () => { if (window.organizeView) window.organizeView("org-main"); $("#organize-menu").hidden = false; for (const p of picks) { const b = $(`#organize-menu [data-op=${p}]`); if (b) b.classList.add("tour-glow"); } },
        leave: () => { $("#organize-menu").hidden = true; document.querySelectorAll(".tour-glow").forEach((b) => b.classList.remove("tour-glow")); } });
    }
    if (has("layouts")) s.push({ target: () => [$("#layouts-btn")], side: "bottom",
      title: "Keep more than one arrangement",
      body: "Save the draft under a name, such as Work or Weekend, and load it back whenever you like. Export one as a file to use it on another Mac." });
    if (all || goals.has("layouts")) s.push({ target: () => [$("#device-btn")], side: "bottom",
      title: "More than one device, and no cable",
      body: "Each iPhone or iPad keeps its own draft, backups and saved layouts. Open this menu to switch between them. Turn on Wi-Fi here once while the cable is plugged in, and after that you can read and apply without it." });
    s.push({ target: () => [$("#more-btn"), $("#more-menu")], side: "left",
      title: "Everything else is in here",
      body: "Backups of every layout you have applied, Reset, Help and Settings. The update check and this tour are in Settings.",
      enter: () => { $("#more-menu").hidden = false; },
      leave: () => { $("#more-menu").hidden = true; } });
    s.push({ target: () => [$("#compare"), $("#review")], side: "top",
      title: "You decide when it's real",
      body: `Preview shows every page before and after, side by side. Review & Apply backs up the ${dev()}'s current layout, writes yours, then reads it back to check.` });
    return s;
  }

  function begin() {
    steps = plan();
    close();
    root = el("div", "tour");
    spot = el("div", "tour-spot");
    blocks = [0, 1, 2, 3].map(() => el("div", "tour-block"));
    hole = el("div", "tour-block");
    card = el("div", "tour-card");
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-live", "polite");
    card.addEventListener("click", (e) => e.stopPropagation());   // keep the Organize menu open
    root.append(...blocks, hole, spot, card);
    document.body.appendChild(root);
    active = true;
    tick = setInterval(frame, 140);
    window.addEventListener("resize", frame);
    go(0);
  }

  function go(n) {
    clearTimeout(advance);
    const prev = steps[at], next = steps[n];
    if (prev && prev.leave && prev !== next) prev.leave(next);
    if (!next) return finale();
    at = n;
    if (next.enter) next.enter();
    base = V && V.loaded ? V.history.undo : 0;
    next.asked = !!next.task && (!next.task.when || next.task.when());
    next.ok = false;
    const t = next.target().find(Boolean);
    if (t && t.scrollIntoView) t.scrollIntoView({ block: "nearest", inline: "nearest" });
    draw(next);
    frame();
  }

  function draw(s) {
    card.classList.remove("in");
    card.replaceChildren();
    const bar = el("div", "tour-bar");
    bar.appendChild(el("i"));
    bar.firstChild.style.width = `${((at + 1) / steps.length) * 100}%`;
    const head = el("div", "tour-step", `Step ${at + 1} of ${steps.length}`);
    card.append(bar, head, el("h3", null, s.title), el("p", null, s.body));
    if (s.asked) {
      const task = el("div", "tour-task");
      task.append(el("i", "tour-check"), el("span", null, s.task.text));
      card.appendChild(task);
    }
    const foot = el("div", "tour-foot");
    const skip = el("button", "link", "Skip the tour");
    skip.onclick = () => finish(true);
    const back = el("button", null, "Back");
    back.disabled = at === 0;
    back.onclick = () => go(at - 1);
    const next = el("button", s.asked ? "" : "primary", at === steps.length - 1 ? "Finish" : s.asked ? "Skip this" : "Next");
    next.onclick = () => go(at + 1);
    foot.append(skip, el("span", "spacer"), back, next);
    card.appendChild(foot);
    card.appendChild(el("i", "tour-arrow"));
    void card.offsetWidth;            // restart the entrance animation
    card.classList.add("in");
    next.focus({ preventScroll: true });
  }

  // Runs a few times a second: follows the target as the page changes, and notices when the
  // person has done what the step asked.
  function frame() {
    if (!active || !card) return;
    const s = steps[at];
    if (!s) return;
    if (s.asked && !s.ok && s.task.done()) {
      s.ok = true;
      const task = card.querySelector(".tour-task");
      if (task) task.classList.add("ok");
      advance = setTimeout(() => go(at + 1), reduced() ? 500 : 1000);
    }
    const els = s.target().filter((e) => e && e.getClientRects().length);
    const W = innerWidth, H = innerHeight, pad = 8;
    let r = null;
    if (els.length) {
      const b = els.map((e) => e.getBoundingClientRect());
      const x0 = Math.max(4, Math.min(...b.map((q) => q.left)) - pad), y0 = Math.max(4, Math.min(...b.map((q) => q.top)) - pad);
      const x1 = Math.min(W - 4, Math.max(...b.map((q) => q.right)) + pad), y1 = Math.min(H - 4, Math.max(...b.map((q) => q.bottom)) + pad);
      r = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
    }
    root.classList.toggle("lost", !r);
    if (!r) r = { x: W / 2, y: H / 2, w: 0, h: 0 };
    Object.assign(spot.style, { left: r.x + "px", top: r.y + "px", width: r.w + "px", height: r.h + "px" });
    const box = (n, x, y, w, h) => Object.assign(n.style, { left: x + "px", top: y + "px", width: Math.max(0, w) + "px", height: Math.max(0, h) + "px" });
    box(blocks[0], 0, 0, W, r.y);
    box(blocks[1], 0, r.y + r.h, W, H - r.y - r.h);
    box(blocks[2], 0, r.y, r.x, r.h);
    box(blocks[3], r.x + r.w, r.y, W - r.x - r.w, r.h);
    box(hole, r.x, r.y, s.open ? 0 : r.w, s.open ? 0 : r.h);     // closed steps are look, don't touch

    const cw = card.offsetWidth, ch = card.offsetHeight, gap = 18, m = 12;
    const room = { right: W - (r.x + r.w), left: r.x, bottom: H - (r.y + r.h), top: r.y };
    const fits = (side) => (side === "left" || side === "right" ? room[side] >= cw + gap + m : room[side] >= ch + gap + m);
    const side = !r.w ? "none" : [s.side, "right", "bottom", "left", "top"].find(fits) || "inside";
    let x = r.x + r.w / 2 - cw / 2, y = r.y + r.h / 2 - ch / 2;
    if (side === "right") x = r.x + r.w + gap;
    else if (side === "left") x = r.x - cw - gap;
    else if (side === "bottom") y = r.y + r.h + gap;
    else if (side === "top") y = r.y - ch - gap;
    else if (side === "inside") y = r.y + r.h - ch - gap;
    x = Math.max(m, Math.min(W - cw - m, x));
    y = Math.max(m, Math.min(H - ch - m, y));
    card.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    card.dataset.side = side;
    const arrow = card.querySelector(".tour-arrow");
    if (arrow) {
      const cx = r.x + r.w / 2 - x, cy = r.y + r.h / 2 - y;
      arrow.style.left = side === "top" || side === "bottom" ? Math.max(22, Math.min(cw - 22, cx)) + "px" : "";
      arrow.style.top = side === "left" || side === "right" ? Math.max(22, Math.min(ch - 22, cy)) + "px" : "";
    }
  }

  // ---- ending --------------------------------------------------------------------------

  function close() {
    clearInterval(tick);
    clearInterval(cycle);
    clearTimeout(advance);
    window.removeEventListener("resize", frame);
    const s = steps[at];
    if (active && card && s && s.leave) s.leave(null);
    if (root) root.remove();
    root = card = spot = null;
    active = false;
  }

  function save() {
    const seen = V && V.settings && V.settings.tour_done;
    const want = [...goals], had = (V && V.settings && V.settings.tour_goals) || [];
    const jobs = [];
    if (!seen) jobs.push(["tour_done", true]);
    if (want.join() !== had.join()) jobs.push(["tour_goals", want]);
    return jobs.reduce((p, [key, value]) => p.then(() => op("set_setting", { key, value }, true)), Promise.resolve());
  }

  function finish(keepGoals) {
    if (!keepGoals) goals = new Set((V && V.settings && V.settings.tour_goals) || []);
    close();
    return save();
  }

  document.addEventListener("keydown", (e) => {
    if (!active) return;
    if (e.key === "Escape") { e.stopPropagation(); card ? finish(true) : close(); }
    else if (card && !e.metaKey && !e.ctrlKey && e.key === "ArrowRight") { e.stopPropagation(); go(at + 1); }
    else if (card && !e.metaKey && !e.ctrlKey && e.key === "ArrowLeft" && at > 0) { e.stopPropagation(); go(at - 1); }
  }, true);

  return { welcome, begin, close, get active() { return active; } };
})();
