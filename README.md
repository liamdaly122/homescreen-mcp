# Homescreen

**Arrange your iPhone or iPad Home Screen from your Mac.** Drag and drop with your real icons, let it rebuild your pages around the apps you actually use, group apps into folders by type, check every page before and after, then apply the layout over USB. You can also let an AI assistant do the arranging through MCP.

Free and open source. Runs entirely on your Mac. No account, no server, no jailbreak.

This is a fork of [kats1123/homescreen-mcp](https://github.com/kats1123/homescreen-mcp) by Jonathan Kats. It adds Total Efficiency, folders by type, saved layouts you can export, usage numbers and trends, a side-by-side preview, Wi-Fi, a guided tour, iOS version checks and an automated Mac app build. See [What this fork adds](#what-this-fork-adds).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/app-dark.png">
  <img alt="Homescreen: pages with real icons, widgets, the App Library and Screen Time panel" src="docs/app-light.png">
</picture>

## Features

### Arrange by hand

- **Drag-and-drop editor** on the device's real grid (4×6 on iPhone; iPads report their own, such as 5×6), with real icons, widgets at their real sizes, folders with several pages, the dock, and pages you can add, move or delete.
- **Gaps.** Drop an app on any empty spot to place it exactly there. Homescreen writes the gap to the phone and remembers it, so it survives later edits.
- **Widgets keep their settings** (which script, which person, which city) through every apply.
- **App Library that stays put.** Apps you keep only in the App Library stay there when you apply, and you can drag apps into or out of it. Most tools get this wrong ([why](#why-other-tools-dump-app-library-apps-onto-your-home-screen)).
- **App Bank** to park apps, folders or widgets while you rearrange.
- **Folders:** create, rename, ungroup or delete. Deleting can put the apps back on the page or send them to the App Library.
- **Move lots of apps at once.** Drag a box around them (or ⌘-click each one), then click the page, dock, App Bank or App Library they should go to. If a page fills up, the rest go onto a new page after it.
- **Undo and redo** for every change (⌘Z), search, and swap (⌥-drop).

### Let it arrange for you

Everything here is in the **Organize** menu. Each action shows your pages before and after, and Cancel leaves the draft as it was.

<img alt="The Organize menu: check-up, Optimize, Total Efficiency, One page and folders, with more arrangers and the preferences one step in" src="docs/organize.png" width="340">

The menu keeps the five things most people want up front. Sorts, rows, Focus pages and tidy-up are under *More ways to arrange*, and the settings every arrangement follows are under *Preferences*.

- **Optimize: fewer swipes.** Moves your most-used apps and folders onto the earliest pages, and your most-used apps onto each folder's first page. Your pages keep their shape: the same number of pages, with the same number of icons on each.
- **Total Efficiency.** Rebuilds the pages around your usage. Your most-used apps fill page 1, then page 2, and so on, so half-empty pages merge and empty pages are removed. Optionally it sends apps you barely use to the App Library (you choose what counts as barely used, and tick the ones to keep), takes your most-used apps out of their folders so they open with one tap, and fills free dock spots with your top apps.
- **Folders by type.** Files loose apps into folders such as Social, Games, Finance and Travel. It works on your Mac with no network call. You can rename a proposed folder, leave one out or move an app to another folder before anything changes, and your corrections are remembered for next time. Grouping by App Store category (a lookup on Apple's public API) is there too.
- **Sorts:** by color, A to Z, and A to Z inside folders.
- **Favour my thumb.** Choose *Right hand*, *Left hand* or *Either hand* under *Organize › Preferences*. Optimize and Total Efficiency then put the most-used apps on each page in the bottom rows, on the side you hold the phone. Apps stay on the same pages, so the swipe count is the same. Widgets and pinned items do not move.
- **Layout check-up.** Looks at your layout against published advice and says what it would change: too many pages, your most-used apps out of thumb's reach, distracting apps on your first screen, apps you use that are only in the App Library, widgets that waste space. Each point says where it comes from (your own usage, a study, expert opinion or a rule of thumb) and has a button that does it.
- **Keep the top rows empty.** On a page with room, the icons sit in the bottom rows and the gap is at the top, where a thumb does not reach. With *Favour my thumb* on as well, the most-used app lands in the bottom corner. Based on Steven Hoober's observation of about 1,300 people: half used the phone with one hand.
- **Tools first.** Keeps apps built to hold your attention (feeds, video, games, shopping, news) off page 1 and out of the dock, however much you use them, so opening one is a choice. You choose which apps count. This is the Center for Humane Technology's advice; the evidence that it cuts use is anecdotal.
- **One page.** The apps and folders you use most on a single page, everything else in the App Library, a search away. Nothing is deleted.
- **Daily apps, then folders.** Page 1 your most-used apps, loose. Page 2 everything else in folders, named by type or by what you do (*Listen*, *Watch*, *Read*, *Shop*, *Pay*).
- **Rows by type.** No folders: each row holds one kind of app, and a new kind starts a new row.
- **It tells you what will move.** You find your most-used apps by where they are, without looking. Before you keep a rearrangement, the preview says how many of your page 1 and dock icons would be somewhere new, and it highlights icons that move within a page as well as between pages.
- **Widget ideas.** Looks at the widgets on your Home Screen and at what you use most, then says which widgets waste space (a clock repeats the status bar, a date-only Calendar widget repeats the Calendar icon) and which would be worth adding, with the widget to pick, a size, and where it could go. It draws the page with those changes. This is advice only: widgets are added, removed and resized on the device, and the list of apps that offer widgets is built in, so it will not know every app.
- **Bring back apps you use a lot.** Lists the apps you open often that are only in the App Library, ticks the ones used at least as much as a typical app on your Home Screen, and puts the ones you choose on a page. Total Efficiency has the same option and ranks them into place.
- **Rank by part of the week.** Screen Time records when each app is opened, so Optimize and Total Efficiency can rank by *Work hours*, *Mornings and evenings* or *Weekends* in place of the whole week. Arrange for one, save it as a layout, and switch when it suits you.
- **Pages for Focus modes.** Groups your apps onto pages by when you use them: all week first, then work hours, then mornings and evenings, then weekends. It then lists which pages to pick for each Focus. You choose those pages yourself on the device, in Settings > Focus > Customise Screens. Homescreen cannot set that.
- **Pin in place.** Click an app or folder and choose *Pin in place*. Every action in this menu then leaves it on its page, in its exact spot, and Total Efficiency never sends it to the App Library. Pins are remembered for each device, and you can still drag a pinned item yourself.

<img alt="Total Efficiency: every page before and after, side by side" src="docs/preview.png">

<img alt="Group into folders by type: the proposed folders, editable before anything changes" src="docs/folders.png">

### Usage

- **Two sources, up to 30 days.** The device itself (no setup) or Screen Time synced to your Mac. See [App usage](#use-it).
- **A number on every icon** showing how much each app and folder is used, and a panel with the estimated swipes and folder taps for the phone and for your draft.
- **Trends.** A reading is kept on your Mac each time usage is read. Trends shows which apps you use more or less, and the swipes your layout cost at each reading, with each apply marked.
- **A nudge to optimise again.** If Optimize would save at least 10% and 25 swipes on a layout you haven't touched, a banner says so. *Not now* hides it for a week, and you can turn it off in Settings.
- **Clean-up ideas.** A list of the apps with no recorded use, largest first, with the storage each takes. It is only a list: Homescreen never removes an app.

<img alt="Trends: swipes at each reading, and the apps used more and less" src="docs/trends.png">

### Layouts and devices

- **Saved layouts.** Keep the draft under a name, such as Work or Weekend, and load it back later. Apps removed since are skipped and apps installed since go to the App Library.
- **Copy from another device.** If you have read your iPad and your iPhone on this Mac, the Layouts window offers each one's saved layouts and current arrangement to the other. The same apps go in the same places. Apps the device does not have are skipped, apps only it has go to the App Library, its own widgets stay on their pages, and icons that do not fit a smaller screen move on to the next page.
- **Layout files.** Export a saved layout as a `.homescreenlayout` file (it lands in Downloads) and import it on another Mac.
- **Several devices.** It finds connected iPhones and iPads and keeps a separate draft, backups and history for each.
- **Connect over Wi-Fi.** Turn it on once in the device menu while the cable is plugged in. After that you can read and apply without the cable, as long as the device is awake and on the same network as the Mac. It is the same switch as Finder's *Show this iPhone when on Wi-Fi*.

### Applying safely

1. Nothing reaches the phone until you review and apply.
2. **Preview** shows every page as it is next to how it will look, with the icons that move outlined.
3. Your current layout is backed up first.
4. The result is read back and verified.
5. A failed write is never blindly retried.
6. Any backup can be restored in one click.

### And the rest

- **A guided tour on first run.** It asks what you want to do and walks only those parts of the editor, with a few steps you try yourself. Open it again from *⋯* › *Settings*.
- **Help and Settings** live in the *⋯* menu, along with Backups, Reset and the update check.
- **Updates in the app.** It tells you when a newer release is on GitHub (only when you click, unless you turn on checking at launch), and the Mac app can install it for you: it downloads the release, checks it, and restarts into it. Before anything is replaced it checks that the download comes from this project's releases, matches the checksum GitHub lists, is the Homescreen app at the version offered, has an intact signature, and is signed by the same developer as the copy you are running. If any check fails, nothing changes. Your drafts, backups and settings are kept. Turn on *Install updates automatically* in Settings and it does this by itself: it downloads a new version in the background at launch and installs it the next time you quit, so it never interrupts you.
- **AI assistant (MCP):** 65 tools so Claude, Codex or any other MCP client can do what the editor does. See [Let an AI assistant arrange it](#let-an-ai-assistant-arrange-it).
- **CLI** for scripting: `homescreen read | show | diff | preview | apply | reset | optimize | efficiency | bring | widgets | advice | onepage | style | tools | sort | group | tidy | times | focus | backups | restore | folder | pin | layouts | wifi | trends | cleanup | doctor | version | probe | ui`. The Organize menu is all there, so a full run is three commands:

  ```bash
  homescreen read
  ```

  ```bash
  homescreen optimize --thumb right
  ```

  ```bash
  homescreen diff
  ```

  `homescreen diff` prints the token that `homescreen apply <token>` needs. `homescreen efficiency --unused-to-library`, `homescreen sort alpha`, `homescreen group types`, `homescreen focus` and `homescreen layouts copy <device>` work the same way, and `homescreen reset` drops the draft's changes.

<img alt="The guided tour's first screen: pick what you want to do" src="docs/tour.png">

The pictures on this page use a made-up layout with placeholder icons.

## Requirements

- A Mac with Apple silicon and macOS 14 or later (the app). The Python package also runs on Intel Macs with Python 3.11+.
- An iPhone or iPad connected by USB and trusted ("Trust This Computer").
- **iOS 18 or iPadOS 18, or later.**
  - *Tested* (a write was verified on a real device): iOS 27.0.1 (iPhone 17 Pro Max), iOS 26.6.2 (iPhone 17 Pro), iPadOS 26.6.2 (iPad Air 13") and the iOS 27.2 simulator.
  - *Expected to work, not yet confirmed*: every other version from 18 up. They use the same USB services and layout format, but nobody has verified a write on them. The app says so before you apply, and the usual safety net applies: backup first, read back after.
  - Before iOS 18: reading should work, applying is at your own risk, and gaps are never sent (they don't exist there).
  - Run `homescreen doctor` for a read-only check of your device and version. It writes nothing.

## Install

**The app:** download `Homescreen-<version>.dmg` from [Releases](https://github.com/liamdaly122/homescreen-mcp/releases), open it and drag Homescreen to Applications. No Python and no command line needed.

Releases built with a signing certificate are signed and notarized by Apple and open like any other app. If a release was built without one, macOS says it "could not verify" the app the first time: click **Done** (not Move to Bin), then go to System Settings › Privacy & Security, scroll to Security and click **Open Anyway**. You only do this once. From Terminal, `xcrun stapler validate` on the DMG tells you whether it is notarized.

**Or the Python package** (CLI, MCP server and the same editor in your browser):
```bash
pipx install git+https://github.com/liamdaly122/homescreen-mcp
homescreen ui
```

## Use it

1. Open Homescreen and plug in your iPhone or iPad. Unlock it and tap **Trust** if asked.
2. Pick the device at the top if several are connected, then click **Read**. On first run a short tour offers to show you around.
3. Rearrange by hand, or use the **Organize** menu (Optimize, Total Efficiency, Group into folders by type, sorts). **Layouts** saves the draft under a name.
4. Click **Preview** to see every page before and after, side by side.
5. Click **Review & Apply**. It shows the same comparison, then writes the layout.

Backups, Reset, Help, Settings, the tour and the update check are in the **⋯** menu at the top right.

Before a big rearrangement, **unhide any hidden Home Screen pages** on the phone (long-press the Home Screen, tap the page dots). iOS doesn't report which pages are hidden, so apps could otherwise end up on a page you can't see.

**App usage** has two sources:
- **From the device** (no setup): iOS writes a memory report now and then that lists the apps it's holding in memory. Over days and weeks that shows which apps you actually use. Apps that iOS keeps running for calls, or keeps in memory every day, are counted less, since being in memory doesn't mean you opened them. Nothing on the device is changed.
- **From Screen Time:** turn on *Settings › Screen Time › Share Across Devices* on the device and the Mac. Homescreen reads the synced history locally, which needs **Full Disk Access** for Homescreen (or the Terminal you run `homescreen` from) in System Settings › Privacy & Security.

## Let an AI assistant arrange it

**Claude Desktop, the quick way:** download `Homescreen-<version>.mcpb` from [Releases](https://github.com/liamdaly122/homescreen-mcp/releases). In Claude Desktop on the Mac, open Settings › Extensions and drag the file in, or use Advanced settings › Install extension. It needs the Homescreen app installed, because it starts the engine inside the app. If the app is not in Applications, set its location in the extension's settings.

**Claude Code:** add the MCP server. With the app, use **Device › Copy MCP Setup Command** and paste it in Terminal. It points at the engine inside the app:
```bash
claude mcp add homescreen -- /Applications/Homescreen.app/Contents/Resources/engine/engine mcp
```
With the Python package:
```bash
claude mcp add homescreen -- homescreen-mcp
```
or to Claude Desktop (`claude_desktop_config.json`):
```json
{ "mcpServers": { "homescreen": { "command": "homescreen-mcp" } } }
```
or to Codex (`~/.codex/config.toml`):
```toml
[mcp_servers.homescreen]
command = "homescreen-mcp"
```
With the app instead of the Python package, use `/Applications/Homescreen.app/Contents/Resources/engine/engine` as the command and `mcp` as its one argument (`args = ["mcp"]` in the Codex file).

Then ask things like *"put my apps in alphabetical order"*, *"organize my apps by color"*, *"daily apps on page one, the rest in folders"*, *"cut down my swipes but keep my pages"*, *"run Total Efficiency and send unused apps to the App Library"* or *"group my loose apps into folders by type"*.

The 65 tools cover what the editor does: a layout check-up and the layout styles, reading and moving things (one at a time or several at once), pinning items in place, both optimizers, usage by time of day and pages for Focus modes, folders by type, saved layouts (save, load, delete, export, import, copy from another device), usage trends, clean-up ideas, the Wi-Fi switch, the update check, and checking or snoozing the suggestion to optimise again.

The assistant edits a draft. You apply it in the app (`homescreen ui`, then Review & Apply) or with `homescreen apply <token>`. To let the assistant apply by itself, start the server with `HOMESCREEN_ALLOW_APPLY=1`.

## What this fork adds

| | Upstream 1.1.0 | This fork |
|---|---|---|
| Usage-based arranging | One mode that refills the pages | **Optimize** (pages keep their shape) and **Total Efficiency** (merges, removes and adds pages; optional unused apps to the App Library; optional dock fill) |
| Usage window | All memory reports on the device | The last 30 days, from either source |
| Folders by type | App Store category lookup (network) in the editor | **Offline grouping by type** in the editor and as one MCP tool (`group_by_type`); large groups split across folder pages; the holes left behind are closed |
| Moving several apps | ⌘-click, then drag | Also **drag a box to select** and **click where they go**, with overflow onto a new page; `move_many` over MCP |
| Folder management | Create, rename, remove | Also **delete with apps to the App Library**, a `homescreen folder` command, and a `delete_folder` MCP tool |
| Preview | List of moves in the apply dialog | **Every page before and after, side by side**, in the editor and in `homescreen preview`, with a changed-pages filter and a page-by-page view |
| Organize actions | Change the draft at once | **Show the result first**, with Cancel; an unused-apps checklist; an editable list of proposed folders |
| Unused apps | Not in upstream | A **threshold** you choose, a list to untick from, and apps you can mark to **always keep** |
| Thumb reach | Not available | **Favour my thumb**: the most-used apps on each page go to the bottom rows on your holding side (`thumb` on `optimize_by_usage` and `total_efficiency` over MCP) |
| Layout advice | None | **Layout check-up** against published advice, with the source for each point (`layout_advice`, `homescreen advice`) |
| Layout styles | Usage ranking only | **One page**, **daily apps then folders**, **rows by type**, **top rows empty**, **tools first**, verb folder names (`one_page`, `folder_page`, `themed_rows`, `tools_first`, `pull_apps`; `top_free` and `tools_first` on both optimizers; `homescreen onepage`, `style`, `tools`) |
| Widgets | Moved only | **Widget ideas**: which widgets waste space and which to add for your most-used apps, as advice (`widget_ideas`, `homescreen widgets`) |
| App Library | Apps can only be sent there | **Finds well-used apps that are only in the App Library and brings them back** (`used_but_not_on_home_screen`, `bring_back_from_library`, `homescreen bring`) |
| Time of day | Not available | **Rank by work hours, evenings or weekends** (`when` on both optimizers), and **Pages for Focus modes** (`time_of_day`, `focus_pages`, `homescreen times`, `homescreen focus`) |
| Keeping things put | "Leave page 1 alone" only | **Pin any app or folder in place** on any page; both optimizers, the sorts and grouping work around it (`pin_in_place` over MCP, `homescreen pin`) |
| Folder taps | Not counted | Counted beside swipes; Total Efficiency can **take heavily used apps out of folders** |
| App types | Not in upstream | About 250 known apps, plus **your corrections remembered** (`set_app_type` over MCP) |
| Saved layouts | Not in upstream | **Save, load and delete named layouts** in the editor, over MCP (`save_layout`, `load_layout`, `delete_layout`) and with `homescreen layouts` |
| Between devices | Not available | **Arrange one device like another** (`other_devices`, `copy_layout_from_device`, `homescreen layouts copy`), re-flowed when the screens differ |
| Command line | Read, apply, restore | **The whole Organize menu**: `optimize`, `efficiency`, `sort`, `group`, `tidy`, `focus`, `reset` |
| Usage in the editor | A side panel | Also a **number on each icon** |
| Updates | Not in upstream | An **update check** against this fork's GitHub releases, off unless you ask |
| Connection | Cable (Wi-Fi only if already set up in Finder) | A **Wi-Fi switch** in the editor, CLI and MCP |
| Usage over time | Not in upstream | **Readings kept**, trends, and a **nudge** when re-optimising is worth it (an assistant can check it with `optimize_check` and hide it with `snooze_optimize_suggestion`) |
| Sharing layouts | Not in upstream | **Export and import** layout files |
| Storage | Not in upstream | **Clean-up ideas**: unused apps by size, list only |
| First run | Help list only | A **guided tour** shaped by what you say you want to do |
| iPad and other grids | Grid read from the device | Gaps are now written on the device's own grid (they were always written as 4×6), exact placement through MCP uses the device's rows and columns, and both optimizers keep iPad widget pages in the shape iPadOS gave them |
| iOS versions | Tested versions listed | A stated floor of **iOS 18**, a per-version support level shown before applying, no gap data sent to versions without gaps, and `homescreen doctor` |
| Mac app | Built by hand | **Built and attached to a GitHub Release automatically** when a version tag is pushed |

Not verified in this fork: the new code was tested with the automated tests and in the editor against saved layouts, not on a physical device. The Mac app build workflow has run and produced a working DMG.

## Why other tools dump App Library apps onto your Home Screen

Found by reading SpringBoard's code in the iOS 27.2 simulator, then confirmed on a real iPhone:

1. Over USB, SpringBoard's `getIconState` only returns a **list**: `[dock, page 1, page 2, …]`. There's no App Library in it, in any `formatVersion`.
2. Writing that list back with `setIconState` reaches `-[SBIconController importIconState:]`. `+[SBIconStateArchiver rootArchiveFromITunesRepresentation:]` turns the list into `{buttonBar, iconLists}` and nothing else.
3. Every installed app the layout doesn't mention is then **put on a page**. Writing back an *unchanged* layout moved 33 App Library apps onto a phone's Home Screen.

**What Homescreen does instead:** SpringBoard's import also accepts its own on-disk dictionary form, which has the App Library as `ignored`. Homescreen sends:
- `buttonBar` and `iconLists`, with apps as bundle-id strings, folders with their contents, and widgets unchanged.
- `ignored`: the App Library. USB can't read it, so it's computed as installed apps (including offloaded ones), minus apps on the Home Screen, minus hidden and system-only apps.

**Widgets keep their settings.** A configured widget (which script, which person, which city) is linked to its settings by an element ID. Over USB that ID only appears as `userSelectedElementIdentifier`. Writing a widget without it as `uniqueIdentifier` makes SpringBoard save the widget with no ID, and its settings are orphaned. Homescreen sends it back, and remembers each widget's ID across reads in case iOS drops one. Verified on iOS 27.0.1: a configured Scriptable widget kept its script through a write.

**Web clips in the App Library.** Web clips aren't installed apps, so the installed-app list can't put them in `ignored`, and USB never reports them. A write that leaves one out makes iOS put it in the first free spot on a page. Homescreen remembers every web clip it has seen on each phone and sends it in `ignored`. If iOS surfaces one it has never reported, the apply result names it (`hidden_webclips`); move it to the App Library and apply again. Found on iOS 26.6.2.

Keys it leaves out (Today View, page IDs) keep their values on the phone. Any installed app that isn't listed anywhere goes to the App Library, never onto a page.

`tools/sbhelper/` contains the simulator harness used to work this out. It feeds layouts to the simulator's SpringBoard through the same import path a USB write takes.

## How it works

- **[pymobiledevice3](https://github.com/doronz88/pymobiledevice3)** talks to the phone over USB:
  - `com.apple.springboardservices` for the layout and icons
  - `installation_proxy` for the installed apps
- **Nothing is rebuilt.** Each app, folder and widget keeps its original data, and edits only move it around. Unknown fields go back untouched.
- **Validation** runs before every apply:
  - page capacity: 24 slots; small/medium/large widgets take 4/8/16
  - dock of 4, and folders of 9 per page
  - no folders or widgets inside folders
  - no item lost or duplicated, and an empty App Bank
- **Screen Time** comes from the Biome `App.InFocus` streams macOS keeps for synced devices. Page swipes are estimated as page *N* costing *N−1* swipes, plus folder pages, with the dock free.
- **App types** come from `LSApplicationCategoryType` in each app's own Info.plist (the device reports it with the installed-app list), then a built-in table of well-known apps, then any App Store genre already cached, then words in the app's name. See `homescreen/apptypes.py`.
- **Local only.** The app listens on 127.0.0.1, and every change request needs a per-launch token. The one optional network call is *Group by App Store category*: it sends bundle IDs to Apple's public lookup API, asks first, and caches the results. The other is the update check, which asks GitHub for this project's latest release number and sends nothing about you or your device; it runs only when you click *Check for updates*, or at launch if you turn that on.

Data (drafts, backups, icon cache) lives in `~/Library/Application Support/homescreen-mcp`.

## Gaps and hidden pages: what iOS allows over USB

- **iOS stores gaps as pinned cells for each page** (`listMetadata` → `fixedLocations`), keyed by page ID.
- **Writing gaps works.** Homescreen sends page IDs plus the pins and verifies the result. Tested on iOS 27.0.1 and the iOS 27.2 simulator.
- **Reading them doesn't.** None of SpringBoard's USB exports (`getIconState` in any `formatVersion`) includes gaps or hidden pages. They only return the order of icons. And a write without them clears every gap, even on pages nobody touched.
- **What that means in practice:**
  - **Gaps set in Homescreen** are remembered for each phone and sent with every write, so they last.
  - **Gaps made on the iPhone itself** can't be seen, so they close on the first apply. Recreate them in Homescreen (drop the app on that spot); the Apply screen warns about this.
  - **Hidden pages** are likewise invisible over USB. Unhide them before applying.

## Limitations

- Hidden pages and gaps made on the phone itself can't be read (see above).
- **iPad support is new.** The grid, dock size and folder size come from the device (an iPad Air 13" reports 5×6, a 26-app dock and 16 per folder page), and arranging through MCP or the CLI works (tested on iPadOS 26.6.2). The editor draws the iPad's grid. iPad widget sizes don't map onto the icon grid like iPhone ones, so a widget page is only accepted when it keeps the shape iPadOS gave it. Optimize and Total Efficiency respect that: on such a page they only swap which apps sit in the icon spots.
- **Other iPhone grids, including iPhone Duo.** Nothing in Homescreen assumes 4×6 any more: the grid, dock and folder sizes all come from what the device reports, so an iPhone with a different grid is laid out on its own grid. This has not been tested on an iPhone Duo. If it keeps a separate layout for each of its screens, Homescreen only sees the one SpringBoard reports over USB. Run `homescreen doctor` on one and please open an issue with the output.
- **Usage data decides what counts as "unused".** Total Efficiency only offers to send unused apps to the App Library when at least five apps have recorded use, and it never deletes anything: the apps stay installed and the step can be undone.
- **Time of day needs Screen Time on the Mac.** Only Screen Time shared to this Mac records when an app was opened; usage read from the device itself does not. The times are read from Apple's undocumented Screen Time files, and hours follow this Mac's time zone. If the times can't be found, the time-of-day choices say so and everything else carries on with the whole week's usage.
- **A Focus is set up on the device.** Homescreen arranges the pages and tells you which to pick; iOS has no way for a Mac to choose a Focus's pages.
- A few system apps that iOS never shows on the Home Screen are listed in `NEVER_ON_HOME_SCREEN` (`homescreen/device.py`). If a write reports one under `added_by_ios`, add it there.

## Development

Build the Mac app (Apple silicon, Xcode command-line tools) into `build/`:
```bash
macapp/build.sh
```
It bundles the engine with PyInstaller, compiles the Swift shell in `macapp/Shell`, ad-hoc signs the app and makes a DMG.

**Releasing.** `.github/workflows/release.yml` does the same build on a GitHub Mac runner. Set the version in `pyproject.toml`, then push a matching tag:
```bash
git tag v1.8.5
```
```bash
git push origin v1.8.5
```
The workflow runs the tests, builds `Homescreen-1.8.5.dmg` and attaches it to the GitHub Release for that tag, creating the release if there isn't one. Publishing a release with a new `v1.8.5` tag on the GitHub website triggers the same build. Running the workflow by hand from the Actions tab builds the DMG as a downloadable artifact without publishing a release.

```bash
git clone https://github.com/liamdaly122/homescreen-mcp && cd homescreen-mcp
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest -q tests
```
- Without a phone: `HOMESCREEN_FIXTURE=<layout.plist> homescreen ui`. Build a test layout with `python tests/fake_phone.py fake.plist --dict`.
- On a booted simulator: `HOMESCREEN_SIM=booted homescreen ui`.

### Signing and notarizing a release

The release workflow signs and notarizes the app when these five repository secrets exist (GitHub › Settings › Secrets and variables › Actions). Without them it builds an unsigned app, as before.

| Secret | What it is |
|---|---|
| `MACOS_CERTIFICATE` | Your **Developer ID Application** certificate, exported from Keychain Access as a `.p12` file and base64-encoded |
| `MACOS_CERTIFICATE_PASSWORD` | The password you set when exporting the `.p12` |
| `APPLE_ID` | The Apple Account email of your developer account |
| `APPLE_TEAM_ID` | Your 10-character Team ID (developer.apple.com › Account › Membership details) |
| `APPLE_APP_PASSWORD` | An app-specific password made at account.apple.com › Sign-In and Security |

To build a signed app on your own Mac, set `CODESIGN_IDENTITY` to the certificate's name (`security find-identity -v -p codesigning` lists it) and, to notarize as well, the three `APPLE_` values, then run `macapp/build.sh`.

## Disclaimer

Not affiliated with, endorsed by or sponsored by Apple Inc. iPhone, iOS and Screen Time are trademarks of Apple Inc. This tool uses private device interfaces that can change with any iOS update. It backs up before every write and verifies after, but you use it at your own risk; keep your own iPhone backups too.

## License

MIT. See [LICENSE](LICENSE).
