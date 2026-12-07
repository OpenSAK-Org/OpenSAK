# Changelog — OpenSAK
All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

---

## [1.23.0-beta.14] — 2026-12-06

### Fixed
  GPX export no longer gives several child waypoints of one cache the same code — e.g. GSAK stages STAGE1, STAGE2 … sharing   prefix ST (#1470)

---

## [1.23.0-beta.13] — 2026-12-05

> Headline: **Installing macros works with security software.**
> Macros with images, such as RoadSheet and OptimizePQs, could not be
> installed from OpenSAK-Macros when security software blocked the
> image. No new features. This is planned as the last beta before
> v1.23.0.
>
> New texts in the user interface are machine-translated for all
> languages except English and Danish. Corrections are welcome.

### Fixed

- **Installing macros from OpenSAK-Macros works when security software
  blocks a file (#1457)** — Norton's Ransomware Protection stopped
  macros with images (RoadSheet, OptimizePQs) from installing: the
  macro and README were written, but the macro did not show as
  installed. OpenSAK now writes a blocked file another way, and if an
  image or README still can't be written, the macro is installed anyway
  and you are told which files are missing. An install that fails
  because of a blocked file now says that security software may be the
  cause. Reported by ianwok.

---

## [1.23.0-beta.12] — 2026-12-05

> Headline: **Editing a lab cache keeps it a lab cache.**
> Adventure Lab caches and other caches without a GC code no longer
> turn into custom waypoints when you edit them. No new features. This
> is planned as the last beta before v1.23.0.

### Fixed

- **Editing an Adventure Lab cache no longer turns it into a custom
  waypoint (#1452)** — lab caches and other non-GC caches now open as
  geocaches in the Edit cache dialog, so Save keeps their type,
  container, D/T, found status and code. Before, they opened as custom
  waypoints with the type "Parking Area", and Save wrote that back.
  Reported by FriedrGo. Contributed by nagisml.

---

## [1.23.0-beta.11] — 2026-12-03

> Headline: **One more found-date fix.**
> A find logged on an exact hour in the evening in the Americas is no
> longer shown a day late. No new features. This is planned as the last
> beta before v1.23.0.

### Fixed

- **Find dates on an exact hour (#1416)** — OpenSAK read any log time on
  an exact hour as one of geocaching.com's fixed website times and kept
  its UTC date. Pocket Queries store log times to the minute, so about one
  real log in sixty is on an exact hour, and an evening find in the
  Americas could show the next day. Only the times geocaching.com
  actually uses (7 AM, noon and 7 PM Pacific, and noon UTC) are now read
  that way. Re-import your My Finds Pocket Query to update existing found
  dates. Reported by C3GPS.

---

## [1.23.0-beta.10] — 2026-12-02

> Headline: **Found dates and Last 4 Logs.**
> A find stamped exactly midnight UTC in a Pocket Query is no longer
> shown a day late in the Americas, and Mark as Found updates Last 4
> Logs at once. No new features. This is planned as the last beta
> before v1.23.0.

### Fixed

- **Find dates at midnight UTC (#1416)** — a find stamped exactly
  midnight UTC in a Pocket Query is no longer shown a day late in the
  Americas. GSAK exports and finds marked in OpenSAK, which store a bare
  date this way, are read as before. Re-import your My Finds Pocket
  Query to update existing found dates. Reported by C3GPS.
- **Mark as Found updates Last 4 Logs (#1421)** — marking a cache as
  found, or changing its found date, now updates Last 4 Logs, the log
  count, the last log date and the last found date at once. Reported by
  ianwok.

---

## [1.23.0-beta.9] — 2026-12-02

> Headline: **Macros keep OpenSAK responsive.**
> Long macros no longer freeze the windows: pauses, long Lua loops, slow
> SQL statements and exports keep OpenSAK painting, and Cancel works
> while they run. Moving or copying caches no longer makes the next
> import add every log twice. No new features. This is planned as the
> last beta before v1.23.0.

### Fixed

- **Macros no longer freeze OpenSAK (#1398)** — while a macro waits in
  `opensak.sleep()`, runs a long Lua loop or a slow SQL statement, the
  windows keep painting and the desktop no longer reports OpenSAK as
  "not responding". Cancel stops the macro at once. `opensak.export_gpx()`
  and `opensak.export_file()` now show a progress window with Cancel;
  a cancelled export leaves no file behind. Contributed by nagisml.
- **Moving or copying caches doubled the logs at the next import
  (#1418)** — the copied logs lost their log IDs, so the next GPX or
  Pocket Query import into the target database added every log again.
  Logs now keep their IDs.
- **Browse OpenSAK-Macros: column widths can be changed, and macro names
  are no longer cut off (#1407)** — long permission lists no longer push
  the name out of view; the full list is in the tooltip. Contributed by
  nagisml.
- **Right-click menu entries are aligned again (#1410)** — the
  corrected-coordinates entry indented all the other entries.
  Contributed by nagisml.

### For developers

- **Compact macro API reference (#1426)** — `docs/macros/api-compact.md`
  is generated from the same registry as `docs/macros/api.md`, without
  examples, e.g. to give an AI chat that writes a macro. Contributed by
  nagisml.

---

## [1.23.0-beta.8] — 2026-11-28

> Headline: **Fixes before v1.23.0.**
> The Export dialog's Export button is reachable again, imports keep the
> waypoints you added yourself, and GPX exports match GSAK in three more
> details. Macros no longer freeze OpenSAK while waiting for a web site.
> No new features. This is planned as the last beta before v1.23.0.

### Fixed

- **File → Export: the Export button was cut off (#1397)** — the export
  options added in this release made the dialog taller than most
  screens, so the bottom of it, including the Export button, could not
  be reached, and the dialog could not be resized. The options now
  scroll, the Saved settings row and the Export and Close buttons stay
  visible at the bottom, and the dialog remembers the size you give it.
  Reported by René Klitgaard.
- **Imports keep your own waypoints (#1388)** — importing a GPX or
  Pocket Query no longer deletes the waypoints you added yourself, in the
  waypoint dialog or with a macro. A file that brings one of your
  waypoints back, such as an OpenSAK or GSAK export, updates it instead
  of adding a copy. Contributed by nagisml.
- **Macros no longer freeze OpenSAK while waiting for a web site
  (#1391)** — while `opensak.get_url()` waits for a slow server, OpenSAK
  keeps responding and its progress window keeps updating; Cancel stops
  the wait at once. Contributed by nagisml.
- **GPX export: same-day logs in GSAK's order (#1385)** — when a cache
  has several logs on the same day, the export now orders them as GSAK
  does, and a log limit keeps the same logs. c:geo no longer shows an
  older "Needs Maintenance" log ahead of a later "Found it" from that
  day. `%last4` in export names uses the same order. Contributed by
  nagisml.
- **GPX export: owner shown for caches without one (#1386)** — caches
  that have only a "placed by", such as Adventure Labs, now export it as
  the owner, so c:geo and GCDroid no longer show an empty owner.
  Contributed by nagisml.
- **GPX/LOC export: no made-up size for caches without a container
  (#1390)** — caches with no container size are now exported as "Not
  chosen" instead of "Regular" (GPX) or "Unknown" (LOC). Contributed by
  nagisml.

---

## [1.23.0-beta.7] — 2026-11-26

> Headline: **Repair a database, more base maps and shared macros.**
> Repair… checks a database like GSAK's Repair/Defrag and fixes only what
> you tick, after a backup. The map gets aerial imagery and national
> topographic maps, the Macro manager can install and update macros from
> OpenSAK-Macros, and the ◎ button shows only the selected cache. Plus
> fixes for GSAK dates, the Virtual container, log IDs in GPX exports,
> MTP exports on Windows and the macro sandbox.
>
> New texts in the user interface are machine-translated for all
> languages except English and Danish. Corrections are welcome.

### Added

- **Repair the database's data (#1051)** — File → Manage databases… →
  Maintenance… → Repair… checks the data in a database without changing
  it, like GSAK's Repair/Defrag. It lists what it found, with examples,
  and fixes only the problems you tick, after a backup that is ticked by
  default. For example, it deletes rows whose cache no longer exists and
  fixes broken waypoint links. It then optimizes the database and
  compacts it when it is worth it. Contributed by nagisml.

- **Repair dates (#1051)** — Repair… also finds dates in a format OpenSAK
  doesn't use and converts them, and clears GSAK's 1970-01-01 "no date"
  placeholder. It can also clear dates that can't be read (which stopped
  a cache from loading); that fix is not ticked by default. Contributed
  by nagisml.

- **Repair log totals and the found mark (#1051)** — Repair…
  recalculates each cache's log, waypoint and trackable counts and last
  log dates from what is in the database, showing old → new. It also
  marks caches as found when they have one of your own found logs. A
  found mark is never removed. Contributed by nagisml.

- **More base maps, including aerial imagery (#747)** — a layer switcher
  on the map, and Settings → Map → Base maps to switch each map on or
  off. No key is needed for OpenTopoMap, CyclOSM, OSM Humanitarian and
  the national maps of Switzerland, Austria, France, the Netherlands,
  Germany and the USA. Esri, MapTiler and Thunderforest maps work with
  your own API key, which is kept in the system keyring, not in the
  settings file or a backup. Google and Bing are not included because
  their terms don't allow it. Contributed by nagisml.

- **Install and update macros from OpenSAK-Macros (#1342)** — the Macro
  manager's OpenSAK-Macros button can browse and install the shared
  macros, check for updates and update them all. A new column shows
  each macro's state (up to date, update available, changed locally,
  withdrawn). Settings → Advanced can check for updates at startup, at
  most once a day. Nothing is installed, updated or removed without
  asking. Contributed by nagisml.

- **`opensak.macro_info()` (API 5)** — a macro can read its own header
  (Name, Author, Version, Requires-API, Description, Headless,
  Permissions, Network) instead of repeating the values in its code.
  Contributed by nagisml.

- **Show only the selected cache on the map (#1328)** — the ◎ button on
  the main map switches between the caches around the selected cache and
  only that cache with its waypoints, fitted to the map. Until now this
  needed a split-screen cache limit of 1 in Settings. The choice is
  remembered and is off by default. Contributed by nagisml.

### Changed

- **Macros can contact web sites in stable releases too (#1195)** —
  `opensak.get_url()` is no longer beta-only. Each web site still needs
  your approval per macro. Macro API 5 is the API of OpenSAK 1.23.0:
  a macro written for API 5 keeps working in later releases.

- **Macro sandbox: Windows device paths and case-insensitive protected
  paths (#1359)** — on Windows, macros can no longer use device names
  such as `CON`, `NUL` or `COM3.gpx`, alternate data streams or `\\.\`
  paths. An export file name that is a device name becomes `_COM3`. The
  protected OpenSAK files are matched in any letter case and through
  hard links, so on macOS, for example, `…/OPENSAK/bootstrap.json` is
  refused too. Contributed by nagisml.

### Fixed

- **Location lookup: no state or county from the neighbouring country
  (#1379)** — near a border, a cache could get the country it lies in
  but a state or county from the country next door, e.g. Switzerland /
  Vorarlberg / Bludenz in Graubünden, or Baden-Württemberg for caches in
  the Rhine. The boundary layers come from different sources and don't
  follow exactly the same borders. The lookup now skips a state or county
  that belongs to another country than the one it found, and leaves the
  field empty if nothing else fits. Run Tools → Update location → Update
  all waypoints to correct caches that already have such values.

- **GSAK import: 1970-01-01 is read as "no date" (#1349)** — GSAK writes
  that date into empty date fields. The import stored it as a real date,
  which brought back the dates a database repair had cleared.
  Contributed by nagisml.

- **GPX/GGZ export to a phone or GPS over MTP failed on Windows
  (#1346)** — it stopped with "'MTPPath' object has no attribute
  'with_name'". The export is now written to a local folder first and
  copied to the device once it is complete. Contributed by nagisml.

- **Removing a macro left its saved settings behind (#1342)** — with
  "Also delete its data" ticked, its saved settings and remembered form
  values are now deleted too, so a macro installed later at the same
  place no longer picks them up. Contributed by nagisml.

- **GSAK's LastGpxDate one day early in the GPX export (#1362)** — east
  of UTC, every cache and child waypoint got the day before the date
  GSAK shows. The user-note log now has the note's local date at 08:00,
  as GSAK writes it. Contributed by nagisml.

- **GSAK filters with LastGPXDate, Created or LastUserDate compared
  dates one day early (#1363)** — an imported filter now compares these
  columns as GSAK's local dates. Before, for example, a FavPoints-per-day
  filter also let in caches that GSAK leaves out. Contributed by nagisml.

- **GSAK import turned the container "Virtual" into "Not chosen"
  (#1372)** — a cache now gets the same container whether it comes from
  a GSAK database or a GPX file. "Virtual" is a new choice in the
  container filter, and an imported GSAK filter with Virtual ticked
  keeps it. Existing Virtual, Webcam and Lab Caches stored as "Not
  chosen" get "Virtual" when the database is opened (schema 30).
  Contributed by nagisml.

- **GPX/GGZ export wrote OpenSAK's internal log IDs (#1373)** — tools
  that read the log ID, such as c:geo, got values like
  `GC19FJ0_1394478404`. The export now writes the plain geocaching.com
  log ID (`1394478404`), as GSAK does. Re-importing such a file no
  longer adds a second copy of logs without a real ID. Contributed by
  nagisml.

- **German texts address you consistently as "Sie" (#1380)** — the
  German and Swiss German translations mixed "Sie" and "du", used two
  kinds of dashes and wrote the state label two ways. Contributed by
  nagisml.

## [1.23.0-beta.6] — 2026-11-19

> Headline: **GSAK habits in the cache list and filters.** An optional
> Row number column, F8 to show only flagged caches (plus GSAK's keys
> for the other flag actions), the attribute filter with its Yes/No
> boxes next to the names, and found dates that match the day you
> logged. Plus fixes for the map, macros, imports, GPX exports and
> keyboard shortcuts.
>
> New texts in the user interface are machine-translated for all
> languages except English and Danish. Corrections are welcome.

### Added

- **Row number column (#545)** — an optional column, as in GSAK, that
  numbers the caches 1, 2, 3 … in the order the list is filtered and
  sorted right now. Choose it in View → Choose columns…; it is added as
  the first column. It can't be sorted and nothing is stored.

- **Show flagged caches only, and GSAK's keys for user flags (#1314)** —
  Waypoint → User flags → Show flagged caches only (F8); Esc shows all
  caches again. Set flag on caches in filter is Shift+F6, Clear flag on
  caches in filter Shift+F7 and Clear all flags F7. All four can be
  changed in Help → Keyboard Shortcuts…; a macro that already uses one
  of these keys keeps it.

### Changed

- **Selecting a cache inside a cluster shows only that cache (#1324)** —
  the selected cache is taken out of its cluster and shown at its real
  position; the rest stays clustered and the zoom is kept. The whole
  cluster used to fan out, with every pin away from its real position.

- **Attribute filter: Yes/No/Any before the names (#796)** — the boxes
  now come first, with the attribute name right after them, so they stay
  next to the names however wide the dialog is. Rows have alternating
  colours.

- **Column list in the View window is alphabetical (#1321)** — sorted by
  the rules of your language, so a column is easy to find among 50+.

- **Owner name, Source and GPX symbol are centered (#733)** — like the
  other short values. Only names, codes and long free text such as Hints
  and Notes are left-aligned.

- **"Add corrected coordinates" is toned down for most cache types
  (#1335)** — the prompt in the detail panel stays orange for Multi,
  Mystery, Wherigo and Letterbox Hybrid caches and is grey for all other
  types. It can still be used for every cache.

### Fixed

- **Found dates one day late for evening finds (#875)** — log dates come
  as UTC timestamps, so a find logged in the evening in the Americas
  showed the next day. Found and DNF dates are now the date the log was
  written for: geocaching.com's fixed website times keep their date, and
  real app times of your own logs are read in your local time zone, like
  GSAK's log date correction. Existing databases are corrected the next
  time the caches are imported.

- **A macro filter could be replaced by the full cache list (#1325)** —
  `opensak.clear_filter()` followed by `opensak.filter{}` sometimes
  showed every cache while the filter stayed active. Contributed by
  nagisml.

- **GPX/GGZ exports that c:geo couldn't read (#1329)** — invalid control
  characters (for example in Adventure Lab descriptions from GSAK) are
  left out, and line breaks are no longer doubled on Windows.
  Contributed by nagisml.

- **Trackable names starting with `<BR>` after a GSAK import (#1331)** —
  the tag is removed on import, and from names already imported when the
  database is opened (database version 29). Contributed by nagisml.

- **Waypoints without a cache were dropped silently (#648)** — importing
  a Pocket Query's -wpts.gpx without its caches ended as a success with
  every count at 0. The import now warns how many waypoints were
  skipped. The import window also shows the importer's other warnings,
  which it never did.

- **Reset all in Keyboard Shortcuts removed three keys (#1327)** — Clear
  filter (Esc), Maximize map (F11) and Pop-out map (Ctrl+Shift+M) kept no
  key until OpenSAK was restarted.

- **A key removed in Keyboard Shortcuts came back after a restart
  (#1336)** — the default key returned the next time OpenSAK started.
  A removed key now stays removed until you set one again or click
  Reset all.

---

## [1.23.0-beta.5] — 2026-11-16

> Headline: **GPX/GGZ export like GSAK's.** Exported files now follow
> GSAK's file structure and can carry GSAK's own fields — user flag, lock,
> user data and custom fields — so they survive a round trip through GSAK
> and back. New options choose child waypoints, logs, the user note, GSAK's
> special tags and a Final Location waypoint for solved caches, also for
> Send to GPS. Distance, sorting and distance filters now use corrected
> coordinates, so a solved mystery next to you is no longer "far away".
> Also fixes for the filter dropdown, the detail panel and an empty list
> after clearing flags.
>
> The new texts are machine-translated in all languages except Danish and
> English — corrections from native speakers are very welcome.

### Added

- **GPX/GGZ export options for children, logs, user note and GPX version
  (#775)** — the file export dialog, saved export settings and
  `opensak.export_gpx{}` can export all, only flagged, only unflagged or
  no child waypoints (or only the child waypoints), limit the logs per
  cache (optionally always keeping your own), write the user note as a
  first log as GSAK does, write GPX 1.1 instead of 1.0, and count the
  record limit in waypoints instead of caches. **Send to GPS** takes
  these options from "Default", the last file export or a saved export
  setting, with an **Edit** button for them (#1093). The defaults keep
  today's files. Contributed by nagisml.

- **GPX/GGZ export with GSAK's own fields (#1169)** — the new option
  **Include GSAK fields** (on by default for file exports, off for Send
  to GPS) writes GSAK's full `gsak:wptExtension`: user flag, lock, DNF,
  watch, user data 1–4, the coordinates before correction, FTF,
  favourite points, GC note, custom fields and the child waypoint
  fields. The GPX import reads them back, matching custom fields by
  name, so a round trip through GSAK or OpenSAK keeps them. Which file
  came from which program is now decided by `<gpx creator>`, so found
  status (#766) stays right for OpenSAK's own files. Contributed by
  nagisml.

- **Special tags in the GPX/GGZ export (#454)** — templates for the
  waypoint name (with a maximum length), the description (optionally
  also the cache name) and an extra first log, filled per cache with
  GSAK's special tags such as `%Name`, `%Dif`, `%Hint`, `%LastFound`
  or `%FavPoints`. A GPS that shows logs but no hint can show it this
  way. Also characters to remove from names and texts. In the file
  export dialog, saved export settings and `opensak.export_gpx{}`; the
  User Guide lists the tags. The extra log is skipped on re-import.
  Contributed by nagisml.

- **Final Location waypoint at the corrected coordinates (#1303)** — a
  new GPX/GGZ export option adds a "Final Location" child waypoint at a
  solved cache's corrected coordinates, so a phone app that replaces the
  coordinates on an online refresh still keeps the solution. Only the
  file changes, not the database; a Final Location already at those
  coordinates isn't duplicated, and the GPX import skips the added
  waypoint. In the file export dialog, saved export settings and
  `opensak.export_gpx{ corrected_final_wp = true }`. Contributed by
  nagisml.

- **`opensak.set_center()` in `opensak run` (#1304)** — a macro run
  without a window can now change the centre point, so one that writes a
  file per location (set the centre, sort by distance, export the nearest
  caches) also runs from Task Scheduler, launchd, cron or systemd. As in
  OpenSAK, distance and bearing are recalculated, so sorting by distance
  and distance filters work right after it; it needs a write approval or
  `--allow-write`. The new centre lasts for the run only: when the run
  ends, also after an error, every database it changed gets its own
  centre and distances back, and the centre OpenSAK shows stays as it
  was. Follow-up to #1203. Contributed by nagisml.

### Changed

- **GPX/GGZ export follows GSAK's file structure (#700)** — the header
  is GPX 1.0's own (`desc`, `author`, `time`, `keywords`, `bounds`)
  instead of a 1.1 `<metadata>` element that made the file invalid GPX
  1.0. Caches get `<ele>`, `<desc>` "Name by Owner (D/T)" and
  `<urlname>`, in GSAK's element order; hints, descriptions, attributes,
  logs and travel bugs (now exported) are always written, empty where
  there is nothing. Child waypoints keep their original code as
  `<name>`. The GPX import now keeps a travel bug's `id`, so travel bugs
  survive an export and re-import. Contributed by nagisml.

### Fixed

- **The detail panel no longer shows a cache the filter hides (#1313)** —
  after setting a filter that leaves out the cache shown in the detail
  panel, the panel kept showing it, as if it still matched. The panel is
  now emptied, as when a database is opened. A cache that is still in the
  list stays shown.

- **An empty list after Clear all flags is explained (#1315)** — with a
  filter such as "User flag = set" active, **Clear all flags in database**
  left an empty cache list with no explanation, as if the data were gone.
  When clearing or setting flags, deleting caches or moving them to another
  database leaves the active filter with no caches, OpenSAK now asks
  whether to clear the filter. Reported by Peter Floyd.

- **The filter dropdown shows the filter that is applied (#1308)** — after
  loading a saved filter profile, changing its criteria in **Set filter**
  (or clicking **Reset all tabs**) and clicking Apply, the toolbar dropdown
  still showed the old profile, and that profile was stored for the
  database, so it came back instead of the new filter when the database was
  opened again. A status-bar count click (Found, Owned, Inactive) and a
  macro's `opensak.filter{}` label were also stored as if they were
  profiles. Now only a saved profile applied unchanged is shown and stored
  as the active profile; any other filter shows "Active (unsaved)", with
  its name in the 🔍 label, the info bar, `opensak.filter_name()` and
  `{filter}` in export file names. **Reset all tabs** also sets the
  dialog's profile back to "None". Reported by nagisml.

- **Distance and bearing use corrected coordinates (#1307)** — for a cache
  with corrected coordinates, distance and bearing were measured to its
  listed position, so a solved mystery next to the centre looked as far away
  as its listing. They are now measured to the corrected coordinates, as
  GSAK does: the Distance and Bearing columns, sorting by distance (also
  `opensak.sort("distance")`), the distance and direction filters (also
  `opensak.filter{ distance = ... }`), and an export or Send to GPS of the
  nearest caches. Setting or clearing corrected coordinates updates the
  cache's distance at once, also from a macro. Existing databases are
  recalculated once on the first start. The distance between the listed and
  the corrected coordinates in the corrected-coordinates dialog is
  unchanged. Reported by nagisml.

---

## [1.23.0-beta.4] — 2026-11-13

> Headline: **Cancel for long jobs.** Imports, exports, Send to GPS and
> Move/Copy caches can now be stopped with Cancel or Escape, without
> leaving a half-written file or a cache in two databases. KML export of
> very large databases no longer runs out of memory, and deleting many
> caches shows that OpenSAK is working. For macro writers: the clipboard,
> JSON, `opensak.inspect()` and `opensak.log_vars()` for debugging, and
> macros can change a cache's description.
>
> The new texts are machine-translated in all languages except Danish and
> English — corrections from native speakers are very welcome.

### Added

- **Macros can use the clipboard (#1227)** — `opensak.set_clipboard(text)` and
  `opensak.get_clipboard()` are GSAK's `Clip` and `GetClipText`, e.g. to paste
  a downloaded page into a regex tester, or to try a macro on different texts.
  The clipboard may hold private text, so reading it asks the user first, once
  per run; a macro declares this with `read-clipboard` in its `Permissions`
  header. Contributed by nagisml.
- **Macros can read and write JSON** — `opensak.json.decode(text)` and
  `opensak.json.encode(value)`, so a macro no longer needs a JSON parser of its
  own, e.g. for what `opensak.get_url()` downloads. A null is absent (`nil`) by
  default; the `null` option puts a value of your choice in its place and
  writes it back as null. Contributed by nagisml.
- **Macros can log their variables (#1276)** — for debugging,
  `opensak.log_vars()` writes the variables in scope at that line to the log,
  one `name = value` line each: locals, arguments and upvalues, tables on one
  line. With `{ globals = true }` the globals the macro added or changed are
  listed too. The new example macro `debugging_a_macro.lua` shows it next to
  `opensak.log()` and `opensak.inspect()`. Contributed by nagisml.
- **Macros can show what a table holds (#1275)** — `opensak.inspect(value)`
  writes any value out as readable text: nested tables indented, keys sorted,
  strings quoted, a table inside itself as `<cycle>`. `opensak.log()` now does
  the same for a table, where it showed only the table's address. Contributed
  by nagisml.
- **Macros can change a cache's description and changed date** —
  `opensak.update()` and `opensak.insert{}` take `description` (a table like
  the one `opensak.description()` returns) and `changed_date`, which until now
  needed `opensak.sql_write()`. Caches read by macros have the new field
  `changed_date`. Contributed by nagisml.

- **Cancel for imports, exports, Send to GPS and Move/Copy (#1265)** —
  while a GPX/PQ import, a GPX/LOC/GGZ, KML or POI export, Send to GPS or
  Move/Copy caches runs, the dialog's Close button reads **Cancel** and
  stops it; Escape does the same. An import stops after the caches being
  saved (those imported so far are kept); an export writes no file and
  leaves a previous one as it was; Move/Copy stops between groups of
  caches, so a cache is never left in both databases. Cancel in **Download
  boundary data** now also stops the download between packs instead of
  only before it starts. Contributed by nagisml.

### Fixed

- **Deleting many caches shows that OpenSAK is working (#645)** —
  **Delete all caches in filter** and **Delete flagged caches** now show a
  wait cursor and "Deleting N caches…" in the status bar while they run.
  A large delete could look like nothing happened: measured on the current
  version it takes about 2 seconds for 60,000 caches (longer on a slow disk
  or with a virus scanner), and the list and map no longer freeze
  afterwards, since they are reloaded in the background.

- **KML export of large databases no longer runs out of memory (#1078)** —
  the KML export (File export, the KML export dialog and macros using
  `opensak.export_file(..., "kml")`) now writes the file one cache at a
  time instead of building the whole document in memory, as the
  GPX/LOC/GGZ export has done since #1075. A database with 100,000+
  caches made OpenSAK crash. The content of the file is unchanged; a
  failed or cancelled export keeps the previous file. Contributed by
  nagisml.

---

## [1.23.0-beta.3] — 2026-11-12

> Headline: **macros without a window, and a Macros toolbar.**
> `opensak run` runs a macro from Task Scheduler, launchd, cron or
> systemd, and `opensak export gpx` and `opensak db list|backup|check`
> export, back up and check databases the same way. Put your favourite
> macros on the new Macros toolbar with one tick in the Macro manager,
> and hold Shift when starting a macro to change its saved options.
> Macro API 5 brings these to macros, together with GSAK's distance,
> bearing, projection, regex and date functions in SQL — so more GSAK
> filters now import as working SQL.
>
> The new texts are machine-translated in all languages except Danish and
> English — corrections from native speakers are very welcome.

### Added

- **Run macros without a window: `opensak run` (#1203)** — runs a Lua
  macro from the command line, so Task Scheduler, launchd, cron or
  systemd can run it unattended. The macro can be a path, or a file name
  or Name from the macros folder. Options: `--db`, `--arg name=value`,
  `--yes`, `--allow-write`, `--allow-folder`, `--wait`, `--json`,
  `--quiet` and `--log-file`. A question never blocks the run: it is
  answered from `--arg`, a remembered form value or `--yes`; otherwise
  the run stops with the new exit code 7 (needs a window). A write or
  folder without approval also stops the run. `--db` picks the database
  for this run only — OpenSAK still opens the one you had active. A
  macro can declare `Headless: no` in its header to refuse running
  without a window. The User Guide has a new section, *Running macros
  unattended*. Contributed by nagisml.

- **`opensak export gpx` and `opensak db` (#1203)** — `export gpx`
  writes the caches of a saved filter with the same code as the export
  in OpenSAK. `db list` shows your databases, `db backup` makes a manual
  backup of one database, and `db check` runs the integrity and foreign
  key checks and exits with code 1 on any problem. The `db` commands also
  work while OpenSAK has the database open. Contributed by nagisml.

- **Macro API 5 (#1203)** — `opensak.is_headless()` tells a macro whether
  it runs under `opensak run`, and `opensak.args` holds the `--arg`
  values. The Macro manager has a new *Headless* column. New example
  macro: `delete_archived.lua` deletes archived caches you haven't found
  (found, owned and locked caches are kept); `--arg dry_run=yes` only
  lists them. Contributed by nagisml.

- **Show a macro's options only with Shift (#1038)** — the new
  `opensak.shift_key()` tells a macro whether Shift was held when the user
  started it (GSAK's `$_ShiftKey`). A macro can then run with its saved
  options (`opensak.settings`) and open its options form only when the
  user holds Shift — from Run in the Macro manager (Shift is read before
  the "Run this macro?" question), from the macro's shortcut, or with the
  new **Shift+F5** (and **Ctrl+Shift+F5**, Save and run) in the macro
  editor. A macro started by another macro with `opensak.run_macro()`,
  with `opensak --run-macro` or with `opensak run`, always gets `false`,
  and so does a macro whose shortcut itself includes Shift. New example
  macro: *Quick filter* (`quick_filter.lua`). Contributed by nagisml.

- **GSAK's distance, bearing and projection functions in SQL (#917)** —
  Where clauses, macro SQL and imported GSAK filters can use
  `g_Distance(lat1, lon1, lat2, lon2, 'K')`, `g_Bearing1()` (N, NE, …),
  `g_Bearing2()` (degrees) and `g_Project(lat, lon, degrees, distance,
  units, 'G')` (returns `'lat;lon'`) with GSAK's arguments, to measure
  between any two points without changing the centre point. Each has a
  great-circle and a high-accuracy Vincenty mode (`'KH'`/`'MH'`,
  `'V'`, and an optional `'H'` for the bearings). Unlike GSAK, NULL gives
  NULL, an unknown unit or a non-numeric coordinate is an error instead of
  a silent 0, identical or antipodal points don't fail, and Vincenty is
  computed to the millimetre (GSAK stops ~20 cm short). GSAK filters using
  these functions are now imported as working SQL instead of comments.
  `opensak.coords.distance()`, `bearing()` and `project()` take an
  optional `"vincenty"` method too (macro API 5). The new example macro
  *distance_bearing* lists the caches around any point with distance,
  compass direction and the great-circle/Vincenty difference.
  Contributed by nagisml.

- **GSAK's `g_RegEx()` and `g_GcDate()` in SQL (#1261)** — Where
  clauses, macro SQL and imported GSAK filters can use
  `g_RegEx(pattern, text)` (1 if the regular expression matches anywhere
  in the text, ignoring case, otherwise 0) and `g_GcDate(date [, time])` /
  `g_GcDate2(date, time, code)` (a log's date as `YYYY-MM-DD`).
  Contributed by nagisml.

- **Macros toolbar (#1271)** — tick **On toolbar** for a macro in
  **Macros → Macro manager** to get a button for it on the new Macros
  toolbar, at the left of the search fields. Right-click a button to move
  it left or right, edit the macro or remove it. The toolbar shows only
  when it has buttons; drag it elsewhere or hide it, and OpenSAK
  remembers. Hold Shift when clicking for macros that show their options
  only then (`opensak.shift_key()`). A macro that can't be read or needs a
  newer macro API gets a greyed-out button with the reason in its
  tooltip. Only you put macros on the toolbar — a macro can't add itself.
  Suggested in the Facebook group.

## [1.23.0-beta.2] — 2026-11-11

> Headline: **the map works offline.** Leaflet is bundled and the tiles
> you have viewed are kept on disk, so the map works without a
> connection, and OpenSAK no longer waits for each network request to
> time out. New on the map: clustering on/off, cache labels and
> separation circles; selecting a cache now centres the map and keeps
> your zoom. Also automatic backups every few days, type icons for
> disabled and archived caches, and a clearer Welcome Wizard.

### Added

- **Back up automatically every few days (#1240)** — a fourth choice for
  *When OpenSAK closes* in **Settings → Advanced → Backups**. OpenSAK then
  backs up on close without asking, but only when something has changed
  and the last backup of all databases is at least the chosen number of
  days old (5 by default); otherwise it just closes. A backup of all
  databases with **File → Back up now…** also restarts the count; a
  backup of only some of them doesn't. A failed or cancelled backup is
  tried again at the next close. Suggested by nagisml.

- **Map clustering and cache labels (#1087)** — the new ⁂ button on the
  map switches clustering on and off: off shows every pin on its own. The
  map regroups at once and remembers your choice. **Settings → Map** has
  two new choices. **Cluster radius** sets how close pins must be, in
  screen pixels, to be grouped into a numbered cluster: 10, 20, 40 (as
  before), 50, 80 or 100. **Cache labels** writes each cache's name or GC
  code under its pin; the labels appear once you zoom in (zoom 13 and
  closer). Both apply to the open map, also the split-screen and
  popped-out map, as soon as you click OK. Contributed by nagisml.

- **Separation circles on the map (#1087)** — the new ◯ button on the map
  switches on a circle around every physical cache and its physical
  stages and final. This helps when you plan a new hide. The circles
  follow corrected coordinates. Virtuals, Earthcaches, Webcams, events
  and Labs get none, as they don't count for saturation. They are drawn
  once you zoom in (zoom 13 and closer). The radius is set under
  **Settings → Map → Separation circle radius**. It defaults to 0.161 km
  (0.1 mile), the geocaching.com minimum distance between caches; Off
  hides the button. The circles are off until you switch them on, and the
  map remembers your choice. The same button is on the split-screen map
  and the popped-out map. Contributed by nagisml.

### Changed

- **Disabled and archived caches keep their type icon (#594)** — in the
  cache list every disabled or archived cache showed the same grey box,
  so you couldn't tell a Multi from a Mystery. They now show their own
  type icon, in grey for a disabled cache and grey and faded for an
  archived one. Requested in the OpenSAK Facebook group.

- **Welcome Wizard: a real Cancel, and clearer names (#1288)** — on
  first start, *Skip setup* was the only way out of the wizard, but it
  saved the default folders and the wizard never came back. It is now
  called **Use default folders**. A new **Cancel** button (and closing the
  window) asks, then quits OpenSAK without saving anything; the wizard
  shows again the next time. The *Installation folder* is now called the
  **Settings folder**, in the wizard and in Settings → Advanced: it holds
  the settings and the log file, not the program.

### Fixed

- **No long waits without a network connection (#1111)** — once a
  request finds the network unreachable (no connection, DNS failure,
  timeout), OpenSAK stops making automatic requests for five minutes
  instead of waiting for each one to time out: the update check at
  startup, the boundary data download on first run, and the county packs
  fetched while importing or updating locations. Caches whose county
  could not be looked up keep an empty county; *Update waypoint
  locations* fills it in later. *Help → Check for updates* and the
  boundary pack dialogs still try every time, and any request that gets
  through ends the pause. Contributed by nagisml.

- **The map no longer needs unpkg.com (#1111)** — Leaflet 1.9.4,
  Leaflet.markercluster 1.5.3 and Leaflet-Geoman 2.19.3 are now bundled
  with OpenSAK instead of being downloaded from the unpkg.com content
  delivery network each time the map opens. With no internet connection
  the map used to stay completely blank; now the pins, clustering and
  map actions work offline (the map background still needs a
  connection). The licences are listed in `THIRD_PARTY_NOTICES.md`.
  Contributed by nagisml.

- **Map tiles work offline for areas you have viewed (#1111)** — the map
  now keeps the tiles you view in a cache on disk (previously it forgot
  them when OpenSAK closed), so an area you looked at while online still
  shows its map background without a connection for about a week. Set
  the size under **Settings → Map → Map tile cache** (default 200 MB,
  *Off* to keep none); **Clear cache** next to it empties it. Where no
  tiles are available, the map shows *Offline – map tiles unavailable*
  instead of unexplained grey squares. Only tiles you actually view are
  stored, as the OpenStreetMap tile policy asks. Contributed by nagisml.

- **Selecting a cache centres the map on it and keeps your zoom (#744)**
  — when zoomed in, selecting a cache moved the map only a few pixels,
  because opening the cache's popup stopped the move. A cache inside a
  cluster made the map zoom in until the cluster broke up. The map now
  centres on the cache at the zoom you chose; a cluster of up to 25
  caches fans out to show it. Only a larger cluster still zooms in.
  Requested by GeePa67.

---

## [1.23.0-beta.1] — 2026-11-10

> Headline: **first beta after v1.22.0.** GSAK database import is 6–8×
> faster, and overwriting a database no longer touches it until the
> import has succeeded. Text filters are faster, yes/no custom fields can
> be switched with one click, the import summary says which cache failed,
> and **Help → Community** shows where other OpenSAK users are.

### Added

- **Help → Community (#1230)** — a new submenu with the places where other
  OpenSAK users are: the OpenSAK group on Facebook, GitHub Discussions,
  the OpenSAK section of the GSAK forum, and reporting a bug or requesting
  a feature on GitHub. Each opens in your browser. Users who found OpenSAK
  through GitHub or the GSAK forum often never heard of the Facebook group,
  and not everyone is on Facebook.

### Changed

- **Faster text search in filters (#1225)** — a filter with a Text Search
  over descriptions, logs or notes no longer loads every matching cache's
  logs and descriptions when the database can answer it alone. Where they
  are still needed (regular expressions, OR filters), each cache's
  descriptions are no longer repeated once per log. Contributed by
  nagisml.

- **Macro editor follows the text size setting (#1246)** — the code in
  the Lua macro editor used the system's fixed-width font at its default
  size, which could be hard to read. It now follows **Settings → Text and
  icon size**: Small, Medium or Large. An editor that is already open
  changes size as soon as the setting is saved. Contributed by nagisml.

- **Yes/no custom fields can be switched where the cache is shown
  (#1241)** — until now a boolean custom field could only be changed in
  **Edit cache**. In the detail panel's *Custom* tab it is now a check box
  that is saved when you click it, and in the cache list a single click on
  the column switches it, as for the user flag, FTF and locked columns.
  Fields calculated from an expression stay read-only. Contributed by
  nagisml.

- **GSAK database import 6–8× faster (#1231)** — importing a large GSAK
  database took 8–10 minutes; a 150,000-cache database now imports in
  just over a minute, with exactly the same data. *Overwrite* now builds
  the new database next to the old one and swaps it in only when the
  import has succeeded, so a failed import leaves your database as it
  was. It needs room for a second copy of the database while it runs.
  On overwrite, macro data stored for the old caches is removed; custom
  fields from GSAK are imported again. Contributed by nagisml.

- **Import summary names what failed (#465)** — a cache or waypoint that
  could not be read now shows its code and its line in the file, instead
  of only the file name. When there are more errors than the summary
  lists, it says how many more. A database error no longer fills the
  summary with the SQL statement and the cache's data. Every failing
  cache, with the full details, is written to the log file. Requested by
  C3GPS, contributed by nagisml.

### Fixed

- **Last four logs column sorted by date, not by its squares (#1154)** —
  sorting on the column followed the date of the newest log, so caches
  showing the same squares didn't end up together. It now sorts by the
  pattern the squares show, most recent log first: DNF, then found, then
  other logs, then empty slots. Ascending puts caches with consecutive
  recent DNFs at the top; within a pattern the most recently logged cache
  comes first. A filter's saved sort on this field, which was ignored,
  now gives the same order. The squares themselves are unchanged.
  Contributed by nagisml.

- **GPS devices mounted at a path with a space (#1094)** — on Linux, a
  device mounted outside `/media`, `/run/media` and `/mnt` was not found
  when its mount point had a space or a letter outside ASCII in it, because
  the mount lists write those characters as escape codes. They are now
  decoded first. A database moved on startup from an old OpenSAK version
  is now written to the log file instead of only to the console.

---

## [1.22.0] — 2026-11-09

> First stable release of the 1.22.0 cycle. Replaces the `1.22.0-beta.1`
> … `1.22.0-beta.17` builds — see git history for the detailed
> beta-by-beta log. Headlines of this cycle: **Lua macros** — OpenSAK's
> successor to GSAK macros, with a macro manager, editor, forms and a
> stable macro API; **custom fields as in GSAK**, brought along by the GSAK
> import; **import from the command line**, so a scheduled task can refresh
> a database overnight; **database maintenance** and much faster filters
> and map on large databases; **backups that include your macros**; and a
> **GSAK import** that now also brings your saved views, user locations,
> custom fields and GSAK's own dates.
>
> **Upgrading from 1.21.0:** the first time you open each database, OpenSAK
> updates it to a new format and first saves an untouched copy of it (see
> *Before you upgrade* below). Texts new in this release are
> machine-translated in all languages except Danish and English —
> corrections from native speakers are very welcome.

### Added

- **Lua macros (#938)** — the **Macros** menu, until now only in beta
  builds, is part of every build. Macros automate what you would otherwise
  do by hand: filter, read and change caches, logs, waypoints and
  attributes, export, import GPX and GSAK files, move caches between
  databases, run SQL queries and build HTML reports with charts and maps of
  your statistics. Highlights:
  - **Macro manager** — lists your macros with name, version, author and
    what each one declares it does (`Permissions:`), runs and edits them,
    and gives a macro a keyboard shortcut.
  - **Macro editor** with a **form designer** (GSAK forms can be imported
    from a `.gsk` file), or write macros in VS Code, Notepad++ or UltraEdit
    with auto-completion, and run them from there with
    `opensak --run-macro`.
  - **Dialogs, forms and progress bars** for your own macros, settings a
    macro remembers between runs, and macros that run other macros.
  - **You decide what a macro may do.** OpenSAK asks before a macro first
    changes your databases, uses a folder outside the macros folder, or
    opens a file; an "Always" approval belongs to that macro's exact code,
    so a changed macro is asked again. Changes can be grouped in a
    transaction and undone on error.
  - **Example macros** to start from, among them *find_statistics*,
    *database_statistics*, *region_coverage*, *owned_statistics*,
    *sql_report*, *puzzle_helper*, *refile_by_country* and macros with
    forms.
  - **A stable macro API (API 4).** Functions, cache fields, header keys
    and the database tables a macro reads keep their names and formats;
    renaming or removing anything needs a new API version and a deprecation
    period of at least one stable release. Full reference in
    **Help → Lua API reference** and `docs/macros/api.md`, including a
    comparison with GSAK's macro commands.

  Contributed by nagisml.
- **Shared macros (#1173)** — **Macros → Find more macros…** opens
  [OpenSAK-Macros](https://github.com/OpenSAK-Org/OpenSAK-Macros), the
  repository of macros shared by users. The User Guide explains how to
  install a macro from it and how to share your own.
- **Custom fields (#1028, #126)** — your own Yes/No, text, number and date
  fields per cache, as in GSAK, local to one database or global for all:
  **Tools → Custom fields…** manages them, each can be a column in the cache
  list, shows on the detail panel's *Custom* tab, is edited in *Edit cache*,
  and the Filter dialog has a *Custom* tab. Macros read and change them too.
  They are stored in a small companion file next to the database
  (`<name>.companion.db3`), which is copied, moved, backed up and restored
  together with it. Contributed by nagisml.
- **GSAK import brings more along** — your **custom fields** with their
  values and display expressions (#1028), your **saved GSAK views** as
  column views (#1209), your **user locations** with a preview (#1001), and
  GSAK's own **Created, Last GPX and user note dates** and small fields
  such as MacroFlag and GPX symbol (#1139, #1140, #1141). Tested with a
  2.5 GB GSAK backup of 21 databases. Contributed by nagisml.
- **Import from the command line (#937)** — `opensak import gpx` and
  `opensak import gsak` import without opening the window, so Windows Task
  Scheduler, cron, systemd or launchd can refresh a database overnight. On
  Windows, `opensak-cli.exe` is the console version; the Microsoft Store
  install has the `opensak` command. The User Guide has scheduling
  examples for every platform. Contributed by nagisml.
- **Database maintenance (#1048)** — **Manage databases → Maintenance…**
  shows a database's size, free space and contents, and can check it for
  damage, optimize it, and compact it (with a backup first).
  Contributed by nagisml.
- **Backups include your macros (#1137)** — your own macros, their settings
  and their databases go into every backup, and **Restore from backup…**
  can bring them back, letting you choose which changed files to replace.
- **Export Garmin POI files (#455)** — **File → Export Garmin POI (GPI)…**
  writes a `.gpi` file for the `Garmin/POI` folder of your GPS, modelled on
  GSAK's dialog, with templates, categories, proximity alerts and your own
  icon. Contributed by nagisml.
- **Coordinate Converter: eleven more formats** — UTM, MGRS, the Swiss,
  Dutch, British, Swedish and German grids, Plus Codes, Geohash and
  Maidenhead, both as input and output. Contributed by nagisml.
- **Draw a shape on the map to filter by it (#1089)** — draw a polygon,
  line or points on the map and filter the caches inside or near it.
  Contributed by nagisml.
- **GPX import remembers its settings and imports folders (#1110)** — save
  the target database and file list under a name, and import every GPX and
  ZIP file in a folder. Contributed by nagisml.
- **Auto-fit column widths (#1212)** — **View → Auto-fit column widths**
  (Ctrl+Alt+W) sizes the cache list's columns to their contents.
  Contributed by nagisml.
- **Crash reports (#1077)** — an unexpected error now shows an "OpenSAK ran
  into a problem" dialog with a report you can copy or send as a GitHub
  issue or e-mail, with personal details removed. **Nothing is sent
  automatically.** Contributed by nagisml.
- **How long have you used OpenSAK? (#1050, #1130)** — *Help → About* and
  the splash screen show "Using OpenSAK since … — day N", like GSAK.
  Suggested by CheminerWill.

### Changed

- **Faster filters and map on large databases (#1048)** — OpenSAK now keeps
  SQLite's query statistics up to date by itself; on a 1.4 GB database the
  map query went from 0.5 s to 0.04 s. Contributed by nagisml.
- **GSAK import: one menu entry (#1067, #1090)** — *File → Import GSAK
  Filters…* is gone; *File → Import from GSAK Database* offers filters,
  user locations and views, and when a backup also holds cache databases
  these start unticked, so refreshing your databases doesn't re-import them
  every time. Suggested by Allyn56.
- **Your language everywhere (#1127)** — the splash screen, compass
  directions, import errors, the login page and more no longer show Danish
  or English whatever language you chose. The log file is in English, so a
  log attached to a bug report can be read by everyone.
- **Settings window remembers its size (#1030)**, more of your user
  locations are visible before the list scrolls (#1146), and centre-location
  lists are sorted with ★ Home first.
- **Backup folder inside OpenSAK's folders (#1032)** is now allowed after a
  warning instead of refused. Thanks to C3GPS and CheminerWill.
- **"Map app" is now "External map viewer" (#1143)**, with a note that the
  built-in map always uses OpenStreetMap.
- **Update Found from reference database is lighter (#1095)** — it no
  longer loads every cache into memory.
- **The Microsoft Store lists all 11 languages.**

### Fixed

- **Large exports no longer run out of memory (#1075)** — GPX, LOC and GGZ
  exports of 100,000+ caches work, and a failed export keeps the old file.
- **Found dates survive a round trip to GSAK (#1145)** — GPX export now
  writes your found date the way GSAK reads it. Reported by McMellow.
- **Logs doubled after a GPX import into a GSAK-imported database (#1255)**
  — and logs already doubled are merged back on the next import. Reported
  by lignumaqua.
- **OpenSAK closed when Escape was pressed during an import or export
  (#1265)** — such dialogs now stay open until the work is done.
- **Settings OK froze on large databases (#1148)** — distances are only
  recalculated when the centre point or distance method changed.
- **Dialogs no longer run off small, high-DPI screens (#816).**
- **Column views (#1144, #1222)** — a view picked in *Choose Columns* now
  comes back with its own order and widths, and the view you picked stays
  selected when several views are identical. Reported by dstein766.
- **Toolbar quick filters (#1242)** — *Not found* no longer lists your own
  caches, ✕ and *None* reset every filter, and saved profiles combine with
  the GC code, Name and Where boxes.
- **Deleted database still in the database list (#1232).** Reported by
  ianwok.
- **Boundary data updates bring new and changed state packs (#1226)**, so
  states no longer come out blank or wrongly named after an update.
- **Long GC code lists failed with "too many SQL variables" (#1254).**
- **Sorting on the Lat/Lon columns (#1201)** showed an error, and the sort
  was not remembered. Reported by ianwok.
- **Crash when switching to a database showing the Hints or Notes column
  (#1264).**
- **Locations after a GPX import into another database (#937)** were filled
  in for the open database instead.
- **"Enable online lookup" removed from Settings (#1208)** — the option no
  longer did anything.
- **Small fixes:** "Copy Caches" said "move" (#1107); Browse opened an
  unrelated folder (#1032); *Help → About* linked to the old repository;
  *Delete permanently…* looked clickable for the active database (#1082);
  the database update summary could be taller than the screen (#1071);
  renaming a database showed `{error}` (#1147); "Download & Install" lost
  its "&" (#1218); the map's tooltips and migration messages were hardened
  (#1094); Swedish translations by hansblom (#1171).

### Before you upgrade

- **Your databases are backed up first.** The first time 1.22.0 opens each
  database, it saves an untouched copy (`<name>.pre-migration-schema25.db`,
  in the *pre-migration* folder of your backup folder, or next to the
  database if you haven't chosen one) and then updates
  the database. The update rebuilds the main tables in one transaction and
  compacts the database: on a large database this takes up to a minute,
  and it temporarily needs about 2½ times the database's size in free disk
  space. **Apply to all databases** updates the rest of your list in one go.
- **The first open can take a few seconds more** on a very large database
  (tens of GB) while OpenSAK builds its query statistics. It is a one-off.
- **Going back to 1.21.0.** To go back to exactly how a database was before
  the upgrade, use its pre-migration copy.

### In beta builds only

- **Macros contacting web sites (#1079)** — `opensak.get_url()` stays in
  beta builds for one more cycle. The macro API reference and the User
  Guide mark it as beta.

### For developers

- **Macro API baseline (#1185, #1202)** — `tests/fixtures/macro_api_baseline.json`
  and the database-table registry keep API 4 from changing by accident;
  every example macro runs in CI, with the stable and the beta feature
  flags. `newest_stable_api()` and `beta_only_names()` support the
  OpenSAK-Macros checks.
- **Upgrade-path tests for 1.21.0 → 1.22.0 (#1193)**, including a backup
  set made by 1.21.0.
- **Release builds check the tag (#1168)** with
  `scripts/bump_version.py --check-tag`.
- **i18n guard tests (#1134)** and a complete dialog-height policy (#816).
- **Demo database generator (#1088)** — `tools/demo_db/make_demo_db.py`.
- **Danish code comments translated to English** (#1249, by Jahnavi-HJ).

Thanks to **nagisml** for the macro system, custom fields, the command-line
import, database maintenance and most of this release; to **GeePa67**,
**ianwok**, **lignumaqua**, **CheminerWill**, **Allyn56**, **C3GPS**,
**dstein766**, **McMellow** and **hansblom** for reports, suggestions and
translations; to **Jahnavi-HJ** for a first contribution; and to everyone
who tested the betas.

---

## [1.21.0] — 2026-10-14

> First stable release of the 1.21.0 cycle. Replaces the `1.21.0-beta.1`
> … `1.21.0-beta.9` builds — see git history for the detailed
> beta-by-beta log. Headlines of this cycle: **Backup Support** (back up
> and restore your databases and settings, an automatic backup before a
> new version changes a database, and an offer to back up when you close
> OpenSAK); **database settings now travel with the database**; **choose
> where exports go**, with saved export settings; **import every database
> and your saved filters from a GSAK backup**; **Move and Copy databases to
> any folder**; and OpenSAK now starts even when your last database is on
> a drive that isn't connected.
>
> **Upgrading from 1.20.0:** the first time you open each database, OpenSAK
> updates it to a new format and first saves an untouched copy of it (see
> *Before you upgrade* below). Texts new in this release are
> machine-translated in all languages except Danish and English —
> corrections from native speakers are very welcome.

### Added

- **Back up your databases and settings (#953, #942)** — **File → Back up
  now…** backs up your databases together with your settings, filter
  profiles, column views and custom icons. Each backup is its own dated
  folder in your backup folder (by default *Documents/OpenSAK Backups*);
  ideally choose a folder on another disk, an external drive or a synced
  folder. Backups you make this way are never deleted by OpenSAK.
- **Restore from a backup (#954, #987)** — **File → Restore from backup…**
  brings a database back exactly as it was when the backup was taken. A
  restored database is always added as a new database, so nothing you
  have now is overwritten. **Also restore settings** (off by default)
  brings back your preferences, filter profiles, column views and icons;
  your current settings are saved first, so you can go back.
- **Back up when you close OpenSAK (#959)** — When something has changed
  since your last backup, OpenSAK offers to back up before it closes:
  **Back Up and Close**, **Not Now** or **Cancel**. If nothing has
  changed, it closes without asking. Tick **Don't ask again** to always
  back up or never ask. OpenSAK keeps the last five automatic backups (you
  can change the number) and never deletes backups you made yourself.
- **Backup folder in setup and Settings (#986)** — The Welcome Wizard has
  a step for the backup folder, and **Settings → Advanced** has the same
  row, together with the new **Backups** section.
- **Compressed backups (#989)** — Turn on **Compress backups** under
  **Settings → Advanced → Backups** (off by default) and each new backup
  is one zip file, typically a third of the size or less, at the cost of
  taking longer to write. Both kinds can be restored. Suggested by
  GeePa67.
- **Automatic backup before a database is updated (#549, #988)** — When a
  new version of OpenSAK needs to update one of your databases, it first
  saves an untouched copy — in the *pre-migration* folder of your backup
  folder, or next to the database if you haven't chosen one. A short
  message tells you where. This happens once per upgrade, never on a
  normal start.
- **Update all older databases at once (#1027)** — After that first
  backup message, **Apply to all databases** backs up and updates the
  other databases in your list too, instead of one message each time you
  switch to one. Contributed by nagisml.
- **Manage Databases: Move… and Copy to any folder (#1047)** — **Move…**
  moves a database to a folder you choose, for example from a USB stick to
  your internal disk; the original is only deleted once the copy has been
  checked. **Copy…** now also asks where to put the copy. Both remember
  the folder until you close OpenSAK and never overwrite an existing file.
- **Add databases you already have (#985)** — When the database folder you
  choose in the Welcome Wizard already holds OpenSAK databases (after a
  reinstall or on a new computer), OpenSAK offers to add them. **Manage
  databases → Scan database folder…** does the same at any time.
- **Export: folder, file name and saved settings (#948, #965, #773, #977)**
  — The export dialog has its own folder and file name and exports
  straight there, without a save dialog. The file name can use variables
  such as `{database}`, `{filter}`, `{center}`, `{date}` and `{count}`,
  with a preview of the exact file. Export settings can be saved under a
  name, and you choose what happens when the file already exists.
- **Export: corrected or original coordinates, and a cache limit (#948,
  #596, #774)** — Choose which coordinates caches with corrected
  coordinates are exported with, and export only the first N caches of
  the list.
- **GSAK import: every database in a GSAK backup (#947, #946)** — **File →
  Import from GSAK Database** lists every database in a GSAK backup `.zip`
  and imports the ones you pick, each as its own OpenSAK database.
  Contributed by nagisml.
- **Import GSAK filters (#935)** — **File → Import GSAK Filters…** turns the
  saved filters in your GSAK database or backup into OpenSAK filter
  profiles. Anything OpenSAK can't express yet is kept as a comment on the
  Where tab, so you can see what GSAK filtered on.
- **Set or clear the flag on all caches in the filter (#293)** —
  **Waypoint → 🚩 User flags** has **Set flag on all caches in filter…**
  and **Clear flag on all caches in filter…**. Suggested by Mike Wood.
- **Delete cache from the right-click menu (#693)** — The cache list's
  right-click menu has **Delete cache…**, which asks first.
- **Corrected coordinates dialog: distance, bearing and Clear (#940)** —
  While you type, the dialog shows how far and in which direction the new
  coordinates are from the posted ones, which catches typos such as a
  wrong minute digit. Existing corrected coordinates can be removed from
  the dialog.
- **Compact "L4" column (#1000)** — A narrow **Last four logs** column
  shows the four logs as a GSAK-style 2×2 square with the heading **L4**,
  and a narrow **Last GPX update** column shows **Last GPX** (#1004).
  Suggested by ChemeinerWill.
- **More ways to write coordinates (#767, #765)** — N/S/E/W can now come
  after the value as well as before it (e.g. `32.371267S 115.827467E`),
  and minute and second marks copied from Word are understood. Ambiguous
  input is rejected instead of guessed. Suggested by pjacklam.
- **Help → What's New (#944)** — Opens the changelog for the version you're
  running.

### Changed

- **Database settings travel with the database (#659)** — Each database's
  home location, column layout, sort order, last-used filter profile and
  nearby-map settings are now stored inside the database file instead of
  OpenSAK's settings file, so copying, moving, renaming or restoring a
  database keeps them. Your existing settings are moved over automatically
  the first time you open each database.
- **Faster start and database switch on large databases (#964)** —
  Checking whether distances need recalculating takes a fraction of a
  millisecond instead of about a second on a database with 180,000 caches.
- **Corrected coordinates are used everywhere (#951, #1003)** — **Open in
  Google Maps / OpenStreetMap**, **Copy coordinates** and the **Coordinate
  converter** in the right-click menu now use the corrected coordinates
  when a cache has them, with extra entries for the original ones.
- **Dates look the same everywhere (#1043)** — The date format chosen in
  **Settings** is now also used by the date fields in the filter dialog,
  **Mark as Found** and the waypoint dialog. Reported by GarenKreiz.
- **Imports into another database never touch the open one (#963, #957)**
  — GSAK, GPX/ZIP and Pocket Query e-mail imports into another database,
  and moving or copying caches between databases, now work on that
  database directly instead of switching OpenSAK's active database in the
  background. Large moves and copies work 200 caches at a time (#808).
- **GSAK backup import recalculates distances in the background (#956,
  #964)** — so OpenSAK no longer freezes after importing a large backup.

### Fixed

- **OpenSAK didn't start when the last database was unavailable (#1045)**
  — If the database you used last was on a USB stick or network drive
  that isn't connected, OpenSAK now opens another database from your list
  and tells you which one was missing, instead of refusing to start. The
  missing database stays in the list.
- **Exporting a very large database failed (#1041)** — Exporting more than
  about 32,000 caches at once failed with "too many SQL variables".
  Reported by GarenKreiz, contributed by nagisml.
- **Copying the open database could miss recent changes (#943)** —
  **Copy** now takes a consistent snapshot and never leaves a half-written
  file behind.
- **Moving databases to a new folder lost their settings (#961)** —
  Changing the database folder in Settings and moving your databases along
  now keeps their home location, sort order and filter profile.
- **New installs put the first database in the wrong folder (#973)** —
  The Default database is now created in the database folder you chose in
  the Welcome Wizard.
- **Distances calculated from the wrong place with no active home point
  (#962)** — The point the home drop-down shows is now the one used.
- **Choose Columns always showed "(None)" (#996)**, and **saving a column
  view overwrote an existing one without asking (#995)**. Reported by
  ChemeinerWill.
- **GSAK filter import found no filters in some backups (#967, #966)**.
- **Open Existing started in the wrong folder (#984)** — it now opens in
  your database folder.
- **The log file contained your personal settings (#1046)** — `opensak.log`,
  which we ask you to attach when reporting a problem, no longer records
  your PQ e-mail account, home location or Geocaching.com username.

### Security

- **Cache data could run as code on the map (#972, #971)** — Cache names,
  GC codes and waypoint names from an imported GPX or GSAK database are
  now always shown as plain text on the map, so a crafted file can't run
  script code inside OpenSAK.
- **Log and trackable panels showed raw HTML and opened any link (#970,
  #969)** — Log texts and trackable names are shown as plain text, and
  only ordinary web links (http/https) in them can be opened.

### Before you upgrade

- **Your databases are backed up first.** The first time 1.21.0 opens each
  database, it saves an untouched copy before updating it (see *Automatic
  backup before a database is updated* above). The update is one-way.
- **Going back to 1.20.0.** 1.20.0 can still open databases that 1.21.0
  has updated, and your caches, logs and notes are all there. Settings that
  now live inside each database — home location, column layout, sort order
  and filter profile — show their values from before the upgrade, and
  changes made to them in 1.21.0 only reappear when you return to 1.21.0.
  To go back to exactly how a database was before the upgrade, use its
  pre-migration copy (`<name>.pre-migration-schema24.db`).

### In beta builds only

- **Macros (#938)** — Beta builds have a **Macros** menu with a Lua macro
  editor and a growing macro API: filtering, reading caches, read-only SQL,
  exporting files, working across databases, and coordinate, regex, text
  and date helpers, with folder permissions that keep macros away from
  OpenSAK's own data. The menu is hidden in stable releases until the API
  has settled. Contributed by nagisml.

### For developers

- **New dependencies:** [Lupa](https://github.com/scoder/lupa) (MIT, embeds
  Lua for macros) and `regex`. Run `pip install -e ".[dev]"` after pulling.
- **Upgrade-path test (#997)** — `tests/unit-tests/test_upgrade_path.py`
  opens data written by v1.20.0's own code (`tests/fixtures/upgrade/`) on
  every CI run; `scripts/make_upgrade_fixture.py` adds a fixture for each
  new stable release.
- **Test suite runs about twice as fast (#958).**

Thanks to **nagisml** for the macro system, the GSAK backup and filter
imports, the export work and many fixes; to **GeePa67**, **ChemeinerWill**,
**pjacklam**, **GarenKreiz** and **Mike Wood** for reports and
suggestions; and to everyone who tested the betas.

---

## [1.20.0] — 2026-09-29

> First stable release of the 1.20.0 cycle. Replaces the `1.20.0-beta.1`
> … `1.20.0-beta.15` builds — see git history for the detailed
> beta-by-beta log. Headlines of this cycle: the Filter dialog comes close
> to GSAK parity (Logs, Child Waypoints and Trackables tabs, Invert filter,
> and many new fields and conditions); OpenSAK now updates itself on
> Windows and macOS, and can be uninstalled from inside the app on macOS
> and Linux; the Microsoft Store is the recommended way to install on
> Windows; a much more capable Edit Cache dialog; and Swiss German as the
> 11th UI language.

### Added

- **Filter dialog: many new tabs and filters, continuing the GSAK
  filter-parity work (#821, #557, #866, #889, #911, #921)** —
  - **Logs tab** — filter by the logs on a cache: which logs are searched
    (all, or only the latest *N*), log type and date, who logged it, and
    how many such logs are required. Makes negative conditions possible,
    e.g. "no find in the last year" or "latest log is a DNF".
  - **Child Waypoints tab** — filter by waypoint code, type, name,
    comment, date, created-by-user and count, e.g. caches *without* a
    parking waypoint.
  - **Trackables tab** — filter by trackable name, tracking code and
    count.
  - **Invert filter** — a global checkbox that shows exactly the caches
    the current filter would hide. Saved with the filter profile.
  - **Direction from centre point** — by compass direction or by bearing
    in degrees; *Between* runs clockwise, so 315°–45° is the sector
    through north.
  - **Distance between corrected and posted coordinates** — e.g. to find
    solved finals outside the 2-mile rule.
  - **Date operators** (before / after / between / empty …), including
    time of day on the created, changed and last GPX update dates.
  - **Line/Point/Polygon filtering**, **OR matching for attributes**, and
    an attribute **search box** with a "Show only selected" toggle.
  - **New fields:** User Data 1–4, the GC.com note and Elevation.
  - **Highlighting of what a filter restricts** — every element that
    differs from its default, and every tab that holds one, is
    highlighted, as in GSAK (#610).
  - **Warning before overwriting a saved filter** (#671).
- **Quick Where filter in the top bar (#887, implements #558)** — type a
  raw SQL WHERE condition (e.g. `distance < 5`) and apply it without
  opening the Filter dialog. Recent entries are remembered.
- **Edit Cache dialog: many more editable fields (#890, addresses #873)**
  — owner name, hidden/found/DNF dates, county, elevation, "Contains
  HTML", and a new **Personal** tab with user flag, user data 1–4, GC
  note, watch, personal note and corrected coordinates. Child waypoints
  can now be added, edited and deleted.
- **Windows and macOS: updates download and install from inside the app
  (#572, #893)** — **Download & Install** fetches the right file for your
  system and verifies its checksum against the new `SHA256SUMS.txt`
  published with every release. On macOS, OpenSAK then replaces the
  installed app safely (the old version is only removed once the new one
  is in place), cleans up after itself and closes — open it again to
  start the new version. On Windows, the verified download is shown in
  Explorer.
- **macOS: uninstall OpenSAK from inside the app (#859)** — **Settings →
  Advanced → Uninstall OpenSAK**, as on Linux: choose *Remove program
  only* or *Remove program and all data*. OpenSAK moves itself to the
  Trash and closes.
- **Help → OpenSAK File Locations… (#907)** — shows every place OpenSAK
  keeps files, with size and an **Open folder** button for each. Handy for
  backups and for moving to a new computer. It never deletes anything.
- **Swiss German (de_CH) UI language (#886)** — 11 UI languages in total.

### Changed

- **Microsoft Store is the recommended way to install on Windows (#904)**
  — it is signed by Microsoft, never blocked by Windows' Smart App
  Control, and updates itself automatically. opensak.com and the User
  Guide list it first; the direct download from GitHub is still
  available.
- **Microsoft Store installs no longer show an update popup (#874)** — the
  Store already updates OpenSAK in the background, so the "download this
  yourself" notification was misleading. A manual **Check for updates**
  still works.
- **Filter dialog: distance, favourite points and elevation use the same
  conditions** — Equal, Less than, At most, More than, At least, Between
  and Not between, instead of a from/to range. The centre-point filters
  (distance, direction, corrected ↔ posted) are grouped on the Other tab
  with one shared centre-point picker, which can be your home point, a
  saved point, the selected cache or a custom coordinate.
- **Filter dialog: Text Search supports all text operators, including
  RegEx**, and the personal note is now a text filter instead of yes/no.
- **Filter dialog: General and Other tabs redesigned** to fit without
  scrolling.
- **Saved filter profiles are converted automatically** to the new
  filters and keep selecting the same caches.
- **Edit Cache: found/DNF dates follow their checkboxes**, and the detail
  panel and map refresh immediately after editing.
- **User Guide and opensak.com brought up to date** for everything added
  in the 1.19 and 1.20 cycles.
- **Dependency versions are now bounded (#897)**, so an upstream release
  can't silently change what ships inside OpenSAK.

### Fixed

- **Windows: the direct download could fail to start with Smart App
  Control switched on (#904)** — it stopped after the Welcome Wizard with
  a misleading database error. If Smart App Control ever blocks a part of
  OpenSAK again, you now get a clear explanation instead.
- **PQ email: the mail server's certificate was never checked (#902)** —
  on an untrusted network, your mail password could have been
  intercepted. OpenSAK now verifies the server before logging in. **Note:**
  mail servers with a self-signed certificate, or a server name that
  doesn't match its certificate, are now refused.
- **macOS: Boundary Data Updates always failed with "no network
  connection" (#901)** — HTTPS certificate verification now works on
  macOS, fresh Windows installs, more Linux distributions and company
  networks that inspect encrypted traffic.
- **Uninstalling with "Remove program and all data" left data behind
  (#906, #859)** — the Linux AppImage uninstall now also removes the
  startup configuration, older settings files and the saved PQ Email
  password, and closing OpenSAK afterwards no longer recreates the
  settings folder.
- **Welcome Wizard: databases could disappear after changing only the
  installation folder (#908)** — databases now stay where your database
  folder setting says. No data was ever deleted.
- **macOS: a fresh install could skip the Welcome Wizard (#882)**.
- **Column sort was lost after reopening a database with a saved filter
  (#912)** — the sort column is now remembered per database.
- **Deleting a database could fail with "file in use" on Windows** — also
  affected database paths with non-ASCII characters (e.g. æ/ø/å) on all
  platforms.
- **Button labels were cut off in several dialogs in some languages
  (#927)**.
- **Update dialog showed instructions that didn't match its button**, and
  **"Home" appeared twice in the centre-point list**.

Thanks to **nagisml** for the large majority of the filter and Edit Cache
work, to **Mike Wood** for testing and reporting the macOS update flow, and
to everyone in the Facebook group who tested the 1.20 betas and reported
bugs.

---

## [1.19.6] — 2026-09-20

> Bugfix-only release on the 1.19.0 stable line. This is believed to be the
> actual root-cause fix for #878, found using the diagnostic logging added
> in v1.19.5 while testing on real Mac hardware — a deeper, earlier bug
> than the guard added in v1.19.4, which remains in place but was not
> sufficient on its own.

### Fixed

- **Settings could be permanently, silently emptied in memory before the
  macOS #825 migration ever ran, because startup read them one step too
  early (fixes #878)** — `main()` called `apply_theme(app)` — pure UI
  palette setup — before running the macOS path migration. `apply_theme()`
  turned out to indirectly read the `display.theme` setting, which
  creates and loads the settings store on first use. `SettingsStore`
  caches both the file path it resolves and the data it reads from that
  path exactly once, by design, and never re-reads either afterward. At
  the point `apply_theme()` ran, the correct (post-migration) settings
  file didn't exist yet, so the store cached an empty result — and kept
  serving that same empty result for the rest of the session, even though
  the migration, moments later, moved the user's real `opensak.json`
  (databases, username, home location, everything) to exactly the path
  the store had already given up on. Every setting read for the rest of
  that session — including `DatabaseManager`'s database list — saw this
  permanently empty store, regardless of what the migration had actually
  done or what was genuinely sitting on disk. `main()` now runs logging
  setup and the macOS path migration first, before anything (including
  theme setup) can read a setting for the first time. No effect on
  Windows/Linux, where the migration step is already a no-op.

### Known follow-up (not fixed here)

- **`migrate_from_qsettings()`'s "no legacy data" check is unreliable on
  macOS.** It treats `QSettings.allKeys()` being non-empty as "found an
  old installation to migrate", but on macOS `QSettings` transparently
  falls back to the OS's own global preference domain (keyboard, trackpad,
  language settings, etc.) when the app's own domain has no keys of its
  own — so the check sees a non-empty list on a genuinely fresh install
  too. With this release's fix, that no longer loses any data (real
  settings are already loaded by the time this check runs, so the
  incorrect "already migrated" flag it sets is merged in rather than
  overwriting anything) — but it still incorrectly marks the welcome
  wizard as already completed on a first-ever run, so a new macOS user
  can be shown the "set your username and home location" reminder instead
  of the wizard itself. Tracked separately, to be filed as its own issue.

---

## [1.19.5] — 2026-09-20

> Diagnostics-only release on the 1.19.0 stable line — no behavior changes.
> Added while continuing to verify v1.19.4/#878 on real Mac hardware: that
> testing turned up evidence of a second, deeper issue than #878 itself
> (`DatabaseManager` seeing an unexpectedly empty settings store right
> after a successful, verified macOS migration), which needs direct
> runtime evidence rather than further code reading to pin down.

### Added

- **More detail in the existing `settings_migration` debug-log channel
  (#878)** — `migrate_from_qsettings()` now logs the settings store's
  in-memory state both immediately before and immediately after its first
  read of `opensak.json` (including the resolved settings path, whether
  that path exists on disk, and the legacy `QSettings` key list and file
  name it checks), and `is_first_run()` now logs the same in-memory state
  at the point it decides whether to show the welcome wizard. No behavior
  changes — this is purely additional visibility into a discrepancy where
  the settings file on disk has been confirmed (by size and by explicit
  move-verification logging) to hold real data moments before
  `DatabaseManager` reads an unexpectedly near-empty in-memory copy of it.

---

## [1.19.4] — 2026-09-20

> Bugfix-only release on the 1.19.0 stable line. Found while verifying the
> v1.19.3/#870 fix on real Mac hardware: a second, distinct bug that could
> still make it look like a user's databases and settings had vanished,
> even though the #870 migration itself now completes correctly.

### Fixed

- **`DatabaseManager` could overwrite known databases and user settings
  with an empty fallback state right after a correct migration (fixes
  #878)** — `_load_from_settings()` called `_save_to_settings()`
  unconditionally immediately after parsing `databases.list`/
  `databases.active`, before checking whether any databases had actually
  been found. In the real, packaged/signed macOS app (not reproduced yet
  in an isolated test), `self._databases` was observed to sometimes be
  empty at that exact point even though the just-migrated `opensak.json`
  on disk provably held the correct data a moment earlier. That premature
  save wrote the empty state back to disk, and the fallback logic that
  runs immediately afterward then created and saved a fresh, empty
  "Default" database over it — the user-visible result being a "please
  set your username and home location" prompt and a lost custom database,
  despite #870's migration itself having worked. The save now happens
  exactly once, after all fallback logic has run, so an empty intermediate
  state can never reach disk. The underlying reason `self._databases` was
  briefly empty in the packaged app is still unconfirmed; this closes the
  persistence hole regardless of that trigger.

### Added

- **More detail in the existing `db_manager` debug-log channel (#878)** —
  now also logs `id()` of the settings store and its full in-memory
  contents at the top of `_load_from_settings()`, to help determine
  whether a future reproduction involves the same `SettingsStore`
  singleton seeing empty data (a real read failure) or a second, separate
  instance (a singleton/caching bug).

---

## [1.19.3] — 2026-09-17

> Bugfix-only release on the 1.19.0 stable line. Closes the root cause
> behind #870, reproduced and confirmed on real Mac hardware.

### Fixed

- **macOS: `opensak.json` could be silently lost during the #825
  migration instead of being moved (fixes #870)** — Reproducing the
  original report on real Mac hardware showed that `shutil.move()` can
  apparently fail for a specific file during the one-time macOS path
  migration without ever raising an exception — evidenced by the
  "migrated" `opensak.json` carrying the migration's own timestamp
  rather than its original one, meaning it had been freshly created by
  the app finding nothing at the destination, not actually moved.
  Meanwhile other files in the very same migration run (e.g.
  `Default.db`) moved correctly, ruling out a simple permissions
  problem. The exact underlying trigger is still unconfirmed, but the
  migration no longer depends on `shutil.move()` behaving correctly to
  avoid data loss: each file is now copied, verified to match the
  original by size, and only then is the source removed. If
  verification ever fails, the original file is left completely
  untouched (and the incomplete copy is cleaned up) instead of quietly
  vanishing.

---

## [1.19.2] — 2026-09-16

> Bugfix-only release on the 1.19.0 stable line, following directly on
> from v1.19.1. Adds a safety net for the macOS #825/#867 migration, plus
> diagnostic logging to help track down a still-open, related report.

### Fixed

- **macOS: permanent in-place backup of `opensak.json` before the #825
  migration touches anything (fixes #870)** — A real user (Mike Wood)
  reported that his settings file (`opensak.json`) — username, home
  coordinates, everything — disappeared entirely after upgrading on
  macOS, despite the file-move logic itself behaving correctly when
  traced step by step. The exact cause of the disappearance is still
  under investigation, but regardless of that cause, there was no reason
  a user should ever need a system backup to recover: the migration
  already has the original file in hand for a moment before doing
  anything to it. It now leaves a permanent copy
  (`opensak.json.pre-825-migration-backup`) behind, in place, in the old
  directory — explicitly excluded from the move/cleanup logic so it can
  never be swept away by the same process, or by anything that happens
  afterward. Previously, recovering from this required a Time Machine
  (or similar) backup of a hidden path most backup tools don't cover by
  default; this user was only able to recover in full because he
  happened to have one.

### Added

- **Diagnostic logging for the macOS migration and database-manager
  fallback (#870)** — Two new debug-log channels (`settings_migration`,
  `db_manager`), enabled by default for now, trace exactly what the
  #825/#867 migration finds and does at each step, and log a clear
  warning at the precise moment `DatabaseManager` falls back to creating
  a fresh, empty "Default" database because it couldn't find any
  database it recognised. If this happens to you, `opensak.log` will now
  show what your settings actually contained right before that point —
  please attach it if you report a similar issue.

---

## [1.19.1] — 2026-09-15

> Bugfix-only release on the 1.19.0 stable line. Fixes a data-loss-looking
> bug affecting macOS users upgrading from a build that predates the #825
> path fix, surfaced by a real user report.

### Fixed

- **macOS: #825 migration left database paths pointing at the old,
  now-gone location (fixes #867)** — The one-time migration that moves
  existing macOS users' data from the old, buggy path (`~/.config`/
  `~/.local/share`) to the correct `~/Library/Application Support/opensak/`
  (#825) moved the files themselves correctly, but never updated the
  absolute `databases.list`/`databases.active`/`databases.dir` path
  strings stored inside the migrated `opensak.json`. On next launch,
  `DatabaseManager` looked for the active database at the old (no longer
  existing) path, found nothing, and silently created a fresh, empty
  database there instead — while the user's real data sat fully intact,
  just orphaned, one folder over. Affected users should have their real
  databases automatically found again on first launch of a build
  containing this fix; no manual recovery should be needed. Thanks to
  Mike Wood for the report.

---

## [1.19.0] — 2026-09-15

> First stable release of the 1.19.0 cycle. Replaces the `1.19.0-beta.1`
> … `1.19.0-beta.8` builds — see git history / the entries below for the
> detailed beta-by-beta log if needed. Headline of this cycle: MTP support
> for newer Garmin devices (Linux + Windows), Linux AppImage
> self-administration, Pocket Query e-mail retrieval, Polish and Spanish
> UI languages, and the first wave of GSAK filter-parity work (12 text
> filter operators).

### Added

- **MTP support for newer Garmin devices, Linux and Windows (#453, #822,
  #826)** — Newer Garmin models (2020+) dropped USB mass-storage in
  favour of MTP (Media Transfer Protocol), which the mount-point-based
  device detection couldn't see, so "Send to GPS" silently found no
  device for these units. On Linux, device detection now also scans
  GVFS/MTP mounts (`/run/user/*/gvfs/mtp:...`); on Windows, a new
  `opensak.gps.mtp` module talks to the device through the same Shell
  "Folder" automation API File Explorer itself uses (via `pywin32`, a
  new Windows-only dependency), wrapped in an `MTPDevice`/`MTPPath`
  adapter that mirrors `pathlib.Path`'s interface — so the existing
  GPX/GGZ export code needed no changes at all. With this, #453 is
  resolved on both Linux and Windows; macOS remains unconfirmed. Thanks
  to Brian Anderson (@blazerat) for the investigation and fix.
- **Linux AppImage: self-administration, no terminal required (#824,
  #835, #836, #837)** — Replaces the originally planned external
  `uninstall.sh` + AppImageUpdate approach with self-integration,
  self-update, and in-app uninstall implemented directly in OpenSAK.
  Linux-only; a no-op everywhere else. On first launch, OpenSAK offers
  to install itself into the application menu; an "Upgrade now" button
  downloads and atomically replaces the running AppImage; and a new
  "Uninstall OpenSAK" button removes the desktop integration with a
  choice between removing the program only or the program and all data.
- **Pocket Query e-mail retrieval (#443)** — OpenSAK can now check a
  configured IMAP mailbox for Pocket Query zip attachments and import
  them automatically. Settings → PQ Email configures the mailbox
  (host/port/SSL/credentials), with the password stored in the OS
  keyring, never in plaintext. File → "Check for PQ Email…" runs a
  manual, on-demand check; an opt-in checkbox deletes the e-mail after a
  successful import. An "only check new (unread) messages" option uses
  IMAP's native `\Seen` flag to avoid re-importing already-read PQ
  e-mails. Gmail and Outlook.com/Live.com aren't supported yet (both
  need OAuth2, tracked as #697/#698); scheduled/background checking is
  tracked separately as #445. Thanks to Jimbo-DK for real-world PQ-club
  mailbox testing and feedback.
- **Polish and Spanish UI languages** — OpenSAK now ships with `pl` and
  `es` translations, bringing the total to 10 supported languages. Both
  are a machine-translated first pass; community review and corrections
  are welcome before promotion to stable status.
- **Text filter operators (#557, #850)** — Name, GC code, Placed by,
  Owner, Country, State and County filters now offer 12 operators
  instead of a single substring match: `contains`/`not contains`,
  `equals`/`not equals`, `starts with`/`ends with`, `in list`/`not in
  list`, `empty`/`not empty`, and `regex`/`not regex`. Matching is
  pushed down to SQL where possible; anything SQLite can't express
  falls back to an in-Python check, so accented/non-Latin text still
  matches correctly. Existing saved filter profiles keep working
  unchanged. First part of the GSAK filter-parity work tracked in #821.
  Thanks to @nagisml for the contribution.
- **Cache type icons in filter dialog (#855, #856)** — The General tab's
  cache type checkboxes now show the same type icon used in the cache
  table instead of plain text labels. Thanks to @nagisml.

### Fixed

- **GPX import failing on invalid XML character references (#845,
  #846)** — A cache description containing a character reference to a
  code point XML 1.0 forbids (e.g. from text pasted out of Word) made
  lxml reject the entire file and import zero caches. Illegal character
  references and raw control characters are now stripped while
  streaming the file, before parsing, for GPX, PQ ZIP, and .loc imports
  alike. Thanks to @nagisml for the report and fix.
- **Filter dialog: Reset didn't clear the Owner name field (fixes
  #848)** — Resetting the General tab (or "Reset all") cleared Name, GC
  code and Placed by but left a typed Owner name in place. Thanks to
  @nagisml for the report and fix (#849).
- **Filter dialog: single-day date range failed to match caches (fixes
  #844)** — The start-of-range time was hardcoded to 23:59 regardless of
  whether it was the "from" or "to" bound, so filtering on a single day
  produced a 59-second window instead of the full day.
- **Filter dialog: Hidden date range not restored on reopen (fixes
  #857)** — Reopening the Filter dialog after setting a Hidden date
  range showed the Hidden date checkboxes unchecked and the date fields
  empty, even though the cache list was still correctly filtered.
  `HiddenDateFilter` is now a proper filter class alongside its
  siblings, with working save/reload and dialog restore. Thanks to
  ianwork for the report.

### Changed

- **Filter dialog: "Save filter" pre-fills the current profile name
  (#852)** — When a saved profile is selected, the save dialog now
  suggests its name instead of an empty field. Thanks to @nagisml.

---

## [1.19.0-beta.8] — 2026-09-14

### Added

- **Cache type icons in filter dialog (fixes #855)** — The General tab's
  cache type checkboxes now show the same type icon used in the cache
  table, at the same size as the table's icon column, instead of plain
  text labels. Thanks to @nagisml for the contribution (#856).

### Fixed

- **Filter dialog: Hidden date range not restored on reopen (fixes #857)** —
  Reopening the Filter dialog after setting a Hidden date range showed the
  Hidden date checkboxes unchecked and the date fields empty, even though
  the cache list was still correctly filtered — found/DNF/last-log date
  ranges were unaffected. `HiddenDateFilter` was previously defined inline
  with no restore handling and a `to_dict()` that dropped the dates
  entirely; it is now a proper filter class alongside its siblings, with
  working save/reload and dialog restore. Thanks to ianwork for the report.

---

## [1.19.0-beta.7] — 2026-09-13

### Added

- **Text filter operators (#557)** — Name, GC code, Placed by, Owner, Country,
  State and County filters now offer 12 operators instead of a single
  substring match: `contains`/`not contains`, `equals`/`not equals`,
  `starts with`/`ends with`, `in list`/`not in list`, `empty`/`not empty`,
  and `regex`/`not regex`. Matching is pushed down to SQL where possible for
  performance; anything SQLite can't express (regex, and Unicode
  case-folding beyond ASCII) falls back to an in-Python check on the
  SQL-narrowed result set, so accented/non-Latin text still matches
  correctly. Existing saved filter profiles keep working unchanged — a
  profile without an operator loads as `contains`, and old-format country/
  state/county lists are still recognised. Thanks to @nagisml for the
  contribution, first part of the GSAK filter-parity work tracked in #821.
- **PQ Email: "only check new (unread) messages" option (#443)** — Uses
  IMAP's native `\Seen` flag instead of separate bookkeeping to avoid
  re-importing already-read PQ e-mails; a message is only marked seen once
  something from it is actually imported, so a failed import is still
  retried on the next check. Thanks to Jimbo-DK for the feedback — checking
  a real PQ-club mailbox had re-imported around 50 already-read e-mails.

### Fixed

- **Filter dialog: Reset didn't clear the Owner name field (fixes #848)** —
  Resetting the General tab (or "Reset all") cleared Name, GC code and
  Placed by but left a typed Owner name in place. Thanks to @nagisml for
  the report and fix (#849).
- **Filter dialog: single-day date range failed to match caches (fixes
  #844)** — The start-of-range time was hardcoded to 23:59 regardless of
  whether it was the "from" or "to" bound, so filtering on a single day
  (same from/to date) produced a 59-second window instead of the full day
  and matched nothing. A multi-day range only "worked" because the from
  bound effectively slipped a day earlier.

### Changed

- **Filter dialog: "Save filter" pre-fills the current profile name (#852)**
  — When a saved profile is selected, the save dialog now suggests its name
  instead of an empty field, making it quicker to overwrite. Thanks to
  @nagisml.

---

## [1.19.0-beta.6] — 2026-09-13

### Fixed

- **GPX import failing on invalid XML character references** (fixes #845) — A cache
  description containing a character reference to a code point XML 1.0 forbids (e.g.
  `&#xFFFF;`), such as inline `font-family:&#xFFFF;` styling from text pasted out of
  Word, made lxml reject the entire file and import zero caches. Illegal character
  references and raw control characters are now stripped while streaming the file,
  before parsing, for GPX, PQ ZIP, and .loc imports alike. Thanks to @nagismal for the
  report and the fix (#846).

---

## [1.19.0-beta.5] — 2026-09-12

### Added

- **Polish and Spanish UI languages** — OpenSAK now ships with `pl` and `es`
  translations, bringing the total to 10 supported languages. Aimed at
  reaching Poland and Spain, two of geocaching.com's largest user bases.
  Both translations are a machine-translated first pass; community
  review and corrections are welcome via the Facebook group or GitHub
  Discussions before promotion to stable.

---

## [1.19.0-beta.4] — 2026-09-11

### Added

- **Pocket Query e-mail retrieval (#443)** — OpenSAK can now check a
  configured mailbox for Pocket Query zip attachments and import them
  automatically, instead of requiring a manual download-and-import
  every time. Aimed in particular at Danish (and likely other
  countries') PQ-club/PQ-service setups, where a shared robot mails
  out a rotating set of PQs that together cover a whole country.
  - **Settings → PQ Email** — configure a plain IMAP mailbox (host,
    port, SSL, username, password). The password is stored securely
    in the OS keyring (Secret Service/KWallet on Linux, Credential
    Manager on Windows, Keychain on macOS) — never in plaintext
    config. A "Test connection" button verifies login separately from
    saving, with distinct messages for a login failure versus a
    network/server problem. Gmail and Outlook.com/Live.com are not
    supported yet — both require OAuth2, tracked separately as #697
    and #698.
  - **File → "Check for PQ Email…"** — a manual, on-demand check of
    the configured mailbox. Any e-mail with a `.zip` attachment is
    treated as a candidate (no assumption about sender or subject —
    Geocaching.com's own PQ-ready notification hasn't attached the
    zip directly since around 2014, so this looks for the attachment
    itself instead). Each zip is matched to a same-named database
    where one exists, falling back to the currently active database
    otherwise, and handed to the existing GPX/PQ-zip importer
    unchanged. An opt-in checkbox deletes the e-mail after a
    successful import; a failed import always leaves the e-mail in
    place so it can be retried.
  - Scheduled/background checking (repeating this automatically
    without opening the dialog) is tracked separately as #445 and
    intentionally not part of this first release — real-world
    feedback on the manual flow first.

---

## [1.19.0-beta.3] — 2026-09-10

### Added

- **Linux AppImage: self-administration, no terminal required (#824, #835,
  #836, #837)** — Replaces the originally planned external `uninstall.sh`
  + AppImageUpdate approach with self-integration/-update/-uninstall
  implemented directly in OpenSAK. Linux-only; a no-op everywhere else
  (Windows/macOS/source installs are unaffected, and the AppImage's own
  `scripts/install-opensak.sh` fallback path is unchanged).
  - **Self-integration on first run (#835)** — On first launch as an
    AppImage, OpenSAK offers to install itself into the application menu
    (Yes / No thanks / Don't ask again). On "Yes", the running
    `$APPIMAGE` file is copied to `~/.local/bin/OpenSAK.AppImage`, a
    `.desktop` entry and icon are installed into the standard XDG
    locations, and the chosen path is recorded so later self-update/
    -uninstall never has to guess it. If AppImageLauncher has already
    integrated the app (detected via an existing `X-AppImage-Identifier`
    `.desktop` entry), the prompt is skipped silently instead of
    double-integrating. A manual "Install in application menu" button was
    also added under Settings → Advanced → AppImage, so choosing "Don't
    ask again" is never an irreversible dead end.
  - **Self-update (#836)** — AppImage-integrated users now see an
    "Upgrade now" button (instead of "Open releases page") in the
    existing update-available dialog. Clicking it downloads the matching
    `OpenSAK-<tag>-Linux-x86_64.AppImage` release asset to a temp file
    next to the installed copy, validates its ELF magic bytes before
    accepting it, then atomically replaces the running installation
    (`os.replace`) — safe even while the old version is still running.
    No zsync/AppImageUpdate dependency; a full download every time, kept
    deliberately simple. Shows an indeterminate "Downloading…" indicator
    (no progress bar for v1) and, on success, asks the user to close and
    relaunch rather than attempting a fragile in-process restart.
  - **In-app uninstall (#837)** — A new "Uninstall OpenSAK" button
    (Settings → Advanced → AppImage) removes the `.desktop` file, icons,
    and the integrated AppImage copy, with a choice between "Remove
    program only" (keeps databases/settings) and "Remove program and all
    data" (the latter requires a second, explicit confirmation). Data
    removal uses the exact `settings_store.get_install_dir()`/
    `get_db_dir()` paths OpenSAK itself tracks — no guessing — with an
    explicit safety guard against ever deleting the user's home
    directory outright. Integration flags are always reset regardless of
    which option is chosen, so a later reinstalled AppImage is correctly
    re-offered integration instead of silently staying stuck.

---

## [1.18.1] — 2026-09-09

> Stable bugfix release on the 1.18.0 line. Replaces the `1.18.1-beta.1`
> build — see git history for the detailed commit-by-commit log if
> needed. Verified via a Partner Center package flight (real Microsoft
> Store install, not just sideload) before promotion to this general
> release. Deliberately skips the in-progress Garmin MTP GPS export
> feature (#453/#822), which remains on the `1.19.0` line — this release
> is bugfixes only.

### Fixed

- **macOS: default data path used Linux-style paths instead of
  `~/Library/Application Support` (#825)**.
- **MSIX/Microsoft Store builds could report the wrong database path,
  traced to confusion around Windows AppData file-system virtualization
  (#820)** — the Welcome wizard now defaults new MSIX installs to
  `Documents\opensak` instead of `AppData\Roaming\opensak` (confirmed on
  a real, certified Store install, both for the install folder and the
  database folder wizard steps), and the Database Manager's "physical
  path" note no longer shows a guessed path when it doesn't actually
  exist on disk. Real hardware testing found no evidence of AppData
  virtualization under either a self-signed sideload or a genuine
  Microsoft Store signing identity — the original virtualization
  root-cause theory remains unconfirmed, and the issue stays open pending
  more detail from the original reporter.
- **Changing the database folder could silently copy a corrupt or empty
  source database file, surfacing later as an unexplained
  `sqlite3.DatabaseError` on next launch instead of a clear message
  (#828)** — `move_databases_to()` now checks a source file's SQLite
  header before copying it; an invalid source is reported as a specific
  error and left untouched rather than copied forward. Confirmed on both
  a local dev build and a real, certified Microsoft Store install.
- **CI: a set of macOS/Linux-only path tests failed when run on the
  Windows CI runner** — a `pathlib` platform-dispatch limitation; these
  are now explicitly skipped on Windows.

### Notes

- **Test-suite isolation gap (#829)**: `pytest` runs could leak into the
  real `%APPDATA%`/`~/.config`/`~/Library/Application Support`
  installation on the machine running them. This was the root cause of
  the corrupted database file behind #828 above, reproduced live during
  #820 testing. `tests/conftest.py` now isolates `settings_store`,
  `logger`, and `db.manager`'s process-global singletons behind a
  `tmp_path`-backed fixture for every test.

---

## [1.18.1-beta.1] — 2026-09-09

> Targeted bugfix backport onto the 1.18.0 stable line, cherry-picked from
> the active 1.19.0 beta cycle onto `v1.18.0` — deliberately skips the
> in-progress Garmin MTP GPS export feature (#453/#822) so these fixes can
> reach Store/stable users faster as a pure bugfix set, without waiting on
> an unrelated feature to finish testing. Being verified via a Partner
> Center package flight before promotion to stable 1.18.1.

### Fixed

- **macOS: default data path used Linux-style paths instead of
  `~/Library/Application Support` (#825)**.
- **MSIX/Microsoft Store builds could report the wrong database path,
  traced to confusion around Windows AppData file-system virtualization
  (#820)** — the Welcome wizard now defaults new MSIX installs to
  `Documents\opensak` instead of `AppData\Roaming\opensak`, and the
  Database Manager's "physical path" note no longer shows a guessed path
  when it doesn't actually exist on disk. Real hardware testing (both a
  self-signed sideload and a genuine Microsoft Store install) found no
  evidence of AppData virtualization under either signing identity — the
  original virtualization root-cause theory remains unconfirmed, and the
  issue stays open pending more detail from the original reporter.
- **Changing the database folder could silently copy a corrupt or empty
  source database file, surfacing later as an unexplained
  `sqlite3.DatabaseError` on next launch instead of a clear message
  (#828)** — `move_databases_to()` now checks a source file's SQLite
  header before copying it; an invalid source is reported as a specific
  error and left untouched rather than copied forward. The exact failure
  mode was reproduced in the wild while testing #820: a corrupted
  database created by a test-suite isolation gap (see below) triggered
  precisely this crash the first time a real user hit it.
- **CI: a set of macOS/Linux-only path tests failed when run on the
  Windows CI runner** — a `pathlib` platform-dispatch limitation; these
  are now explicitly skipped on Windows.

### Notes

- **Test-suite isolation gap (#829)**: `pytest` runs could leak into the
  real `%APPDATA%`/`~/.config`/`~/Library/Application Support`
  installation on the machine running them, because `settings_store`,
  `logger`, and `db.manager`'s process-global singletons were only
  isolated per test-file rather than globally. This was the root cause of
  the corrupted database file behind #828 above. `tests/conftest.py` now
  isolates all three singletons behind a `tmp_path`-backed fixture for
  every test, layered underneath the existing per-file fixtures.

---

## [1.19.0-beta.2] — 2026-09-07

### Added

- **MTP support for newer Garmin devices, Windows (#453, #826)** —
  Extends the MTP fix from #822 to Windows. Windows doesn't assign
  MTP-connected devices a drive letter, so the existing mount-point
  scan couldn't see them either. A new `opensak.gps.mtp` module talks
  to the device through the same Shell "Folder" automation API File
  Explorer itself uses (via `pywin32`, a new Windows-only dependency),
  wrapped in a small `MTPDevice`/`MTPPath` adapter that mirrors
  `pathlib.Path`'s interface (`/`, `write_text`, `mkdir`, `unlink`,
  etc.). Because of that, the existing GPX/GGZ export code needed no
  changes at all — it already worked in terms of `Path`-like objects,
  so the new adapter just slots into the same code path a normal mount
  point uses. File copies go through `Folder.CopyHere`, deletions
  through `InvokeVerb("delete")`, both polled to confirm completion
  since neither is a synchronous, confirmable operation on Windows.
  Detection deliberately skips anything already exposed as a regular
  drive letter, to avoid double-listing the same device. With this,
  **#453 is now resolved on both Linux and Windows** — macOS is the
  one remaining unconfirmed platform (see below). Thanks again to
  Brian Anderson (@blazerat)!

### Fixed

- **Garmin folder lookup could resolve to a different casing on every
  run, on case-insensitive filesystems (macOS, Windows)** — a
  follow-up commit to #826 introduced `_get_garmin_folder()`, which
  probed `garmin`/`GARMIN`/`Garmin` as constructed candidate paths and
  tested each with `.is_dir()`. On a case-sensitive filesystem (Linux)
  only the real one matches, but on macOS' APFS and Windows' NTFS all
  three resolve to the same physical folder once it exists — so which
  one "matched" depended on the iteration order of the Python `set`
  they were stored in, itself randomised per-process by string hash
  seeding. `TestExportGgzToDevice::test_file_path_recorded` caught
  this via a genuinely flaky assertion on the macOS CI runner. Fixed
  by scanning the real directory listing once and matching
  case-insensitively against the actual on-disk name, instead of
  guessing candidate paths. Caught and fixed before this reached a
  tagged release — no user-facing impact.

---

## [1.19.0-beta.1] — 2026-09-07

### Added

- **MTP support for newer Garmin devices, Linux (#453, #822)** — Newer
  Garmin models (2020+) dropped USB mass-storage in favour of MTP
  (Media Transfer Protocol), which the mount-point-based device
  detection couldn't see, so "Send to GPS" silently found no device on
  Linux for these units. Device detection now also scans GVFS/MTP
  mounts (`/run/user/*/gvfs/mtp:...`) for a Garmin folder (handling the
  uppercase `GARMIN` naming and extra storage-root nesting MTP devices
  use), and both GPX and GGZ export/delete now go through `gio copy`/
  `gio remove` when the target is an MTP device instead of a direct
  filesystem write. An in-progress MTP transfer is cancelled cleanly if
  the export dialog is closed mid-copy. Requires `gio` (part of GLib/
  GVFS), present by default on most GNOME-based Linux desktops; falls
  back to a clear error message if it's missing. This fix is Linux-only
  — Windows and macOS were not affected by the original mount-point
  detection gap in the same way and are unchanged here. Thanks to Brian
  Anderson (@blazerat) for both the investigation and the fix!

---

## [1.18.0] — 2026-09-02

> First stable release of the 1.18.0 cycle, and the **first stable release
> distributed via the Microsoft Store** (product `9P4NBMM84H2D`) alongside
> the existing Windows `.exe`/ZIP, Linux AppImage, and macOS DMG builds.
> Replaces the `1.18.0-beta.1` … `1.18.0-beta.3` builds — see git history
> for the detailed beta-by-beta log if needed. Headline of this cycle: MSIX
> packaging for the Microsoft Store, plus a round of dialog high-DPI
> scaling fixes surfaced by Store certification.

### Added

- **MSIX / Microsoft Store packaging (#786)** — OpenSAK can now be
  packaged as an MSIX for Microsoft Store distribution (product
  `9P4NBMM84H2D`). Nothing about the existing Windows `.exe`/ZIP build
  changed — this is a side channel wrapping the same PyInstaller output.
- **MSIX CI build job** — a manual-trigger-only GitHub Actions workflow
  (`build-msix.yml`) builds and packages the `.msix` on `workflow_dispatch`.
- `scripts/derive_msix_version.py` — converts OpenSAK's version string
  (including any `-beta.N` suffix) into the strict 4-part numeric version
  MSIX/the Store requires.

### Fixed

- **Settings and 7 other dialogs could exceed screen height at high DPI
  scaling (#811, #815)** — caught by Microsoft Store certification
  (10.1.2.10 Functionality) on a 2560x1600 display at 200% scaling. Added
  a shared `clamp_dialog_height_to_screen()` helper (`widgets.py`) and
  applied it, with `QScrollArea` wrapping where needed, to: Settings, Trip
  planner, Column chooser, Welcome wizard, Import, GPS export (#811), and
  Waypoint/Custom WP, Update Location, and Database Manager (#815). A new
  `test_dialog_height_policy.py` tracks the remaining 14 lower-risk
  dialogs as explicit follow-up work (#816) rather than a silent gap.
- **"Close" button in the Download Boundary Packs dialog showed the raw
  translation key `btn_close` instead of "Close" (#804)**.
- **Advanced settings tab controls squashed on small/high-DPI screens
  (#805)** — the Advanced tab now scrolls like the General tab instead of
  squashing its controls together.
- **Hint/note text too low-contrast to read, especially in dark mode
  (#806)** — replaced a hardcoded low-contrast grey (duplicated across 42
  call sites) with a new theme-aware `hint_text_color()`/`hint_style()`
  helper.
- **GSAK `.db3` import: a genuine 0.0m/sea-level elevation displayed as
  blank (#794)** — the importer now reads GSAK's `Resolution` column to
  distinguish "no elevation assigned" from a real sea-level reading.
- **GSAK `.db3` import: plain-text descriptions containing a literal `<`
  were misdetected as HTML and lost all line breaks (#803)** — the
  importer now reads GSAK's own `ShortHtm`/`LongHtm` columns instead of
  guessing from a raw `<` check; plain-text descriptions are also now
  HTML-escaped before display.
- **Import dialog's Close button froze the UI mid-import or mid-geocode,
  and could crash after either finished (#802)**.

---

## [1.18.0-beta.3] — 2026-08-31

### Fixed

- **Settings and 5 other dialogs could exceed screen height at high DPI
  scaling (#811)** — caught by Microsoft Store certification
  (10.1.2.10 Functionality) on a 2560x1600 display at 200% scaling: the
  Settings dialog's "Geocaching profile" group was rendered off-screen
  with no way to reach it. Root cause: dialogs had no maximum-height
  constraint, so Qt grew them to fit all content unscrolled — DPI
  scaling shrinks the effective usable screen area, so on a small
  enough one that can exceed the available height. Added a shared
  `clamp_dialog_height_to_screen()` helper (`widgets.py`) and applied
  it, with `QScrollArea` wrapping where needed, to the 5 highest-content
  dialogs: Settings, Trip planner, Column chooser, Welcome wizard,
  Import, and GPS export. A new `test_dialog_height_policy.py` tracks
  the remaining 17 dialogs as explicit follow-up work rather than a
  silent gap — a new dialog (or a stripped protection call) without it
  now fails CI.

---

## [1.18.0-beta.2] — 2026-08-30

### Fixed

- **"Close" button in the Download Boundary Packs dialog showed the raw
  translation key `btn_close` instead of "Close" (#804)** — reported by
  Giles Percival on Facebook after a boundary-pack download completed.
  `BoundaryDownloadDialog._on_done()` called `tr("btn_close")`, a key that
  didn't exist in any of the 8 language files — `tr()` falls back to the
  raw key when a translation is missing. Fixed to reuse the existing
  `"close"` key (already used elsewhere, e.g. `file_export_dialog.py`); no
  language file changes needed.

- **Advanced settings tab controls squashed on small/high-DPI screens
  (#805)** — reported by Sean Flook on Facebook (v1.18.0-beta.1). The
  General tab wraps its content in a `QScrollArea` to stay usable on small
  screens/high DPI, but the Advanced tab — which has the most stacked
  group boxes of any tab (Folders, Search, Location refinement, Updates,
  Distance) — didn't, so Qt squashed the controls together instead of
  letting the user scroll when the dialog couldn't grow to fit everything.
  `_build_advanced_tab()` now wraps its content in a `QScrollArea` the
  same way `_build_general_tab()` does.

- **Hint/note text too low-contrast to read, especially in dark mode
  (#806)** — reported by Sean Flook (dark mode) and Robert Long (also hard
  to read in light mode for older eyes) on Facebook. A hardcoded
  `"color: gray; font-size: 10px;"` was duplicated across 42 call sites in
  16 files for secondary/hint text — a fixed, theme-independent colour
  with insufficient contrast in both themes. Replaced with a new
  theme-aware `hint_text_color()`/`hint_style()` helper in
  `src/opensak/gui/theme.py`: dark green (`#2e7d32`, ~4.7:1 contrast) in
  light mode, light green (`#66bb6a`, ~6:1 contrast) in dark mode.
  Centralised in one place so a future user-configurable hint colour only
  needs to change this one function. (One follow-up fix included: the map
  popup's cache-type/D/T line is built as a raw JavaScript template
  embedded in Python and resolved via string-token substitution, not an
  f-string — the initial colour-substitution accidentally called the
  Python helper *inside* the JS source itself, throwing `hint_text_color
  is not defined` in the browser console at runtime. Fixed by resolving a
  `HINT_TEXT_COLOR` template token in Python before the HTML reaches
  QtWebEngine, matching the existing `INIT_LAT`/`MAP_TIP_MAXIMIZE`-style
  tokens.)

- **GSAK `.db3` import: a genuine 0.0m/sea-level elevation displayed as
  blank (#794)** — reported by ianwok, root-caused with GSAK maintainer
  Mike Wood (lignumaqua). GSAK's `Elevation` column is always numeric
  (0.0 both before an elevation macro has run *and* for a real sea-level
  cache), so the two cases were indistinguishable from the value alone —
  every 0.0 elevation was nulled on import, including real ones. GSAK
  actually signals "no elevation assigned" via a blank (not `NULL`)
  `Resolution` column instead — metres of source resolution, or the
  literal text `"USER"` for a manually entered value, left blank only
  when unset. The importer now reads `Resolution` to make that
  distinction; when the column is absent entirely (older/partial GSAK
  exports), it trusts the raw `Elevation` value rather than guessing.

- **GSAK `.db3` import: plain-text descriptions containing a literal `<`
  were misdetected as HTML and lost all line breaks (#803)** — reported
  by nagisml, e.g. GC5K1DY. The importer guessed `short_desc_html`/
  `long_desc_html` by testing for any `<` character in the description
  text, instead of reading GSAK's own authoritative `ShortHtm`/`LongHtm`
  columns (which mirror geocaching.com's real `html=true/false` flag, the
  same source the GPX importer already reads). Now reads those columns
  directly; falls back to a real-tag-matching regex (not the old naive
  `<` check) only when they're entirely absent. Also fixed a related
  issue nagisml flagged in the same report: plain-text descriptions were
  written into the description view's `<pre>` block unescaped, so a
  stray `<`, `>` or `&` in genuinely plain text (e.g. "N < 5 caches",
  "R&D") could still be misinterpreted as markup — `cache_detail.py` now
  HTML-escapes plain-text descriptions before wrapping them.

- **Import dialog's Close button froze the UI mid-import or mid-geocode,
  and could crash after either finished (#802)** — found by Allan while
  reviewing the #800/#801 fix. `closeEvent()` blocked the GUI thread with
  a synchronous `worker.wait()`, so clicking Close while an import or the
  follow-up "Looking up missing location data" step was running froze the
  window until the background thread stopped — indistinguishable from a
  hang or crash on a large import. The import step has no cancellation
  support, so Close is now simply disabled while it runs; the geocode
  step *can* cancel responsively (`ReverseGeocodeWorker` checks a flag
  between rows), so Close relabels to "Cancel" there and routes to the
  non-blocking `request_cancel()` instead of closing. Also added
  `parent=self` to the `ReverseGeocodeWorker` construction, matching
  #801's fix in `update_location_dialog.py`. A related crash surfaced
  during manual testing: `self._worker`/`self._geo_worker` were only ever
  cleared in `closeEvent()`, never on normal completion, so a finished
  worker's already-`deleteLater()`'d C++ object could still be referenced
  by a later Close click ("RuntimeError: libshiboken: Internal C++ object
  already deleted"). Fixed by clearing both references on `QThread.finished`
  (mirroring `update_location_dialog.py`'s existing pattern), with a
  defensive `try`/`except RuntimeError` as a second safety net.

---

## [1.18.0-beta.1] — 2026-08-27

### Added

- **MSIX / Microsoft Store packaging prototype (#786)** — OpenSAK can now
  be packaged as an MSIX for a private, unlisted Microsoft Store listing
  (product `9P4NBMM84H2D`). A submission passed Store certification and
  was confirmed installable end-to-end via the Store app itself, clearing
  the risk that the bundled QtWebEngine/Chromium runtime would be
  rejected. Nothing about the existing Windows `.exe`/ZIP build changed —
  this is a side channel wrapping the same PyInstaller output.
- **MSIX CI build job** — a new manual-trigger-only GitHub Actions
  workflow (`build-msix.yml`) builds and packages the `.msix` on
  `workflow_dispatch`, so producing a new build for Partner Center no
  longer requires the Windows machine for that step. Not tag-triggered
  and not attached to public GitHub Releases yet, since the Store listing
  is still private/unlisted.
- `scripts/derive_msix_version.py` — converts OpenSAK's version string
  (including the `-beta.N` suffix) into the strict 4-part numeric version
  MSIX requires.

---

## [1.17.2] — 2026-08-26

### Fixed

- **Detail panel header showed large empty grey padding when the bottom
  panel was resized taller (#779)** — regression from the #755 fix shipped
  in v1.17.1. Reported by Mike via email with side-by-side screenshots.
  #755 gave the cache-detail `QTabWidget` a vertical `QSizePolicy` of
  `Ignored` so Qt would disregard the tab pages' minimum-size contribution
  when computing the panel's minimum height. `Ignored`, unlike the tab
  widget's default `Expanding`, doesn't carry `QSizePolicy.ExpandFlag` —
  so the tabs stopped being the preferred recipient of any leftover
  vertical space in the panel's `QVBoxLayout`, and Qt spread that space
  across every row instead, including the compact header/meta rows.
  Fixed by replacing the policy change with a small `QTabWidget` subclass
  in `src/opensak/gui/cache_detail.py` that overrides `minimumSizeHint()`
  to return `QSize(0, 0)` — keeping the #755 fix intact while the tabs
  keep their normal `Expanding` policy and vertical stretch priority, as
  in v1.17.0.

- **GSAK Mark As Found status not detected on GPX/GGZ import when GSAK
  encodes it via `<type>...|Found</type>` instead of `<sym>` or a personal
  log entry (#766)**

- **Found status from genuine GSAK GPX/GGZ exports not detected on import
  when GSAK's `<sym>` doesn't reflect found state (#766)**

### Known Issues

- **Boundary updates don't always recognize when they're already current
  (#781)** — the reverse-geocoding boundary refresh can reprocess polygon
  data that's already up to date. Under investigation.

- **A small number of caches reverse-geocode to the wrong region (#782)**
  — e.g. GCAJWVJ is assigned country/county values that don't match its
  position on the map. Not yet clear whether the cause is in the polygon
  data, the boundary-matching logic, or the map visualization. Under
  investigation.

---

## [1.17.1] — 2026-08-19

### Fixed

- **GPX export/import did not preserve "found" status (#766)** — reported by
  Allyn56 via a detailed multi-scenario comparison in #649. Two related bugs
  in the GPX bridge, both now fixed:
  1. **Export:** `_cache_symbol()` in `src/opensak/gps/garmin.py` always wrote
     `<sym>Geocache</sym>`, regardless of `cache.found`. The Groundspeak/GC.com
     Pocket Query convention — which GSAK and Garmin devices actually read
     found status from in a GPX — is `<sym>Geocache Found</sym>`. OpenSAK
     never wrote this, so found status was invisible to any tool reading an
     OpenSAK-exported GPX or GGZ, including OpenSAK itself on re-import (the
     log entries were present and correct, but nothing checks the log list
     for found status — only `<sym>`). Found caches now export with
     `<sym>Geocache Found</sym>` in both the file-export and send-to-device
     paths (GGZ reuses the same GPX generator). Lab Caches are unaffected —
     they have no found-symbol in the Garmin convention, so their distinct
     icon (`Flag, Blue`) is unchanged either way.
  2. **Import:** `found_by_me` in `src/opensak/importer/__init__.py` was
     derived exclusively from `sym == "Geocache Found"`, with no fallback —
     unlike the GSAK database importer, which reads GSAK's own `Found` column
     directly and was unaffected. Import now also checks the log list for a
     found-type log (`FOUND_LOG_TYPES`) matching the configured
     `gc_finder_id`/`gc_username`, same matching rules already used for
     `found_date`/FTF derivation, but **only when `<sym>` is entirely absent**
     from the source wpt — if `<sym>` is present at all (even a plain
     "Geocache", not just "Geocache Found"), it's trusted as authoritative.
     This matters because "Mark as Not Found" deliberately leaves old
     found-type Log rows in place rather than risk deleting real imported
     log history — without this guard, re-exporting such a cache (which
     correctly writes `sym="Geocache"` after the fix above) and re-importing
     it would have incorrectly resurrected found status from the stale log.

- **Vertical splitter couldn't be resized past roughly the middle of the
  window (#755)** — the cache detail panel's `QTabWidget` (Description,
  Hint, Logs, Waypoints, Attributes, Trackables, Notes) reported its own
  minimum size as the largest of all its tab pages' minimums, since any
  tab could be switched to at any time. That propagated up into the whole
  bottom panel's minimum height, blocking the main splitter from being
  dragged much further down — the panel could shrink, but never much past
  its content's natural minimum. A `QSizePolicy.Ignored` on the tab
  widget's vertical component stops that minimum-size propagation without
  affecting normal sizing or tab switching — each tab's own content
  already scrolls internally when squeezed, so nothing becomes
  unreachable. Verified the splitter can now shrink the bottom panel well
  under its old floor, even with a heavily populated cache (many
  attributes/logs/waypoints, long description).

- **Coordinate Converter gave wrong results (#751)** — two independent bugs
  in `src/opensak/coords.py`, both reported/diagnosed by pjacklam:
  1. `parse_coords()` had no dedicated branch for a plain decimal-degree
     value written with a hemisphere letter instead of a +/- sign (e.g.
     "N 59.99999 E 12.99999", no separate minutes component). It fell
     through to the DMM° regex branch instead, where backtracking let the
     degrees group give back digits to the minutes group whenever keeping
     them would leave an unparseable "." right after — silently
     reinterpreting "59.99999" as degrees=5, minutes=9.99999 (5.16667°
     instead of 59.99999°), with no error shown. A dedicated branch for
     this input shape, checked before the DMM° branch, fixes it.
  2. `_dd_to_dmm()`/`_dd_to_dms()` (and the cache list's `format_lat()`/
     `format_lon()`, which had the same bug independently) rounded minutes/
     seconds directly in an f-string without checking whether the rounded
     value hit 60 — e.g. 59.999999° displayed as "59° 60.000'" or "59° 59'
     60.00\"" instead of carrying into the next unit ("60° 00.000'"/"60°
     00' 00.00\""). Both formatters now share carry-aware helpers that
     roll 60 minutes into a degree and 60 seconds into a minute (which can
     itself cascade into a degree). Verified against both of the reporter's
     exact examples end-to-end.

### Added

- **"Mark as Found" now opens a dialog and creates a real log entry (#649)**
  — right-clicking a cache and choosing "Mark as Found" used to silently
  set `cache.found = True` with no found date and no Log row. Since GPX
  export only ever serializes existing `cache.logs`, a manually-found
  cache exported with no `groundspeak:finder`/"Found it" entry at all —
  GSAK (or any re-import) then didn't recognize it as found either, even
  though OpenSAK's own list showed it as found. This is a real workflow
  gap for Adventure Lab Caches specifically, where geocaching.com
  auto-logs the parent AD Lab as found with no real per-stage log to
  import, so manual marking is the only way in. "Mark as Found" now opens
  a dialog to pick the found date (default: today), and creates a matching
  Log row (type "Found it", or "Attended" for event-type caches, finder =
  your configured Geocaching.com username, date = the chosen date) —
  verified end-to-end that a manually-found cache now round-trips
  correctly through GPX export. Requires a Geocaching.com username
  configured under Settings first (used as the log's finder name); you'll
  be prompted if it isn't set yet. A new "Edit found date…" entry lets you
  change the date afterwards without unmarking first — it updates your
  existing found-type log in place rather than adding a duplicate.
  "Mark as Not Found" now also clears the found date (mirroring GSAK's own
  found/found-date linkage), so a cache marked not found no longer shows a
  stale date; it still doesn't touch existing log history.

### Fixed

- **Child waypoints missing from GPX/GGZ export and Send-to-GPS (#753)** —
  `generate_gpx()` only ever emitted the one `<wpt>` for a cache's own
  listing; `cache.waypoints` (parking areas, trailheads, stages, final
  locations, etc.) were silently dropped from every export path that uses
  it — File Export (GPX and GGZ) and Send-to-GPS alike. Each child waypoint
  now gets its own sibling `<wpt>` element, as a plain GPX waypoint (no
  `groundspeak:cache` block — same convention as custom-waypoint-type
  caches, #660) with its coordinates, comment, description, sym/type from
  its waypoint type, and a reconstructed GC-style `<name>` (prefix + this
  cache's own code suffix — the exact original geocaching.com-assigned
  code isn't retained on import, but a short unique code is all a
  re-import or device needs). Verified end-to-end against pjacklam's
  original GC1YB0C.gpx / opensak_GC1YB0C.gpx pair — the reconstructed
  child waypoint now matches the original byte-for-byte on every field
  except `<url>` (not retained by GPX import, so intentionally omitted
  rather than exported empty). Thanks to pjacklam for the report and the
  side-by-side GPX files, which made the diff straightforward.

- **Split-screen map: caches with corrected coordinates rendered outside
  the drawn circle, and stayed unfiltered when a cache was selected
  (#748, #743)** — the split-screen "nearby" map computed radius
  membership, sort order, and its own circle centre from each cache's
  *raw* latitude/longitude, but plots markers at *corrected* coordinates
  when set. A cache whose corrected coordinates diverged from its raw
  ones could therefore pass the radius check yet render outside the
  visible circle (or the reverse — genuinely nearby via its correction,
  but excluded). Separately, `get_nearby_caches()` only ever filtered by
  distance, ignoring whatever filter was currently active on the main
  list — selecting a cache while filtered silently reverted the
  split-screen map to showing every nearby cache. Both are fixed: radius
  membership/sorting/circle-centre now use each cache's effective
  (corrected-aware) coordinates, and the currently active filter (advanced
  + quick/search-box) is passed through and applied alongside the distance
  check. Thanks to GeePa67 for both reports.

- **Info Bar counts wrong when text-searching User Notes (#752)** —
  `apply_filters_lightweight()`'s fallback check for when it must defer to
  the full ORM query path never accounted for `TextSearchFilter.search_notes`
  (only description/logs/hint were checked). A text search scoped to *only*
  User Notes therefore took the fast lightweight path, where the notes
  `exists()` subquery — written for, and only ever exercised against, the
  full ORM query — raised a SQLAlchemy auto-correlation error instead of
  returning a result. Notes-only text search filters now correctly fall
  back to the full ORM path, matching how description/logs/hint scoping
  already behaved. Thanks to pjacklam for the report.

- **Community Celebration Event caches imported with wrong type (#756)** —
  geocaching.com's GPX export uses the raw type string
  `"Lost and Found Event Caches"` for CCE caches, not `"Event Cache"` as
  previously assumed (#591). Unrecognized, this string fell through to the
  generic gray "unknown type" icon on GPX import, and to the Mystery icon
  on GSAK import (GSAK code `F`, previously left deliberately unmapped).
  Both import paths now correctly classify these as Community Celebration
  Event. Verified end-to-end against a real-world 88-cache CCE export.
  Thanks to Veé X Péé for the detailed report and test file.

---

## [1.17.0] — 2026-08-17

> First stable release of the 1.17.0 cycle. Replaces the run of
> `1.17.0-beta.1` … `1.17.0-beta.14` builds — see git history for the
> detailed beta-by-beta log if needed. Headline of this cycle: full-screen
> and pop-out map support, offline reverse-geocoding enabled by default,
> and a fix for the long-standing GUI freeze on large-database switch/load.
>
> Summarises net changes since v1.16.3 (the beta.1/4/5 releases that folded
> the v1.16.1–v1.16.3 hotfixes back into `beta` are not repeated here, since
> those fixes already shipped as stable patch releases).

### Added

- **Full-screen / pop-out map (#696, #598)** — maximize the map within the
  main window (`F11`), or pop it out to its own floating window that can be
  moved to a second monitor (`Ctrl+Shift+M`). Thanks @blazerat!
- **14 new GSAK-compatible columns (#658)** — Cache Id, Changed date,
  Creation date, Elevation, Found count, GC.com note, Guid, Hints, Notes,
  Owner ID, Owner name, Source, Url, Watch.
- **Last found / Last GPX update / Last four logs columns (#716)** —
  closing out long-standing GSAK-parity requests #518, #542, #534. Thanks
  Allyn56 and ianwok.
- **Wait cursor during cache-list refresh (#647)** — including at startup
  with a large database, so a multi-second refresh is no longer
  indistinguishable from the app doing nothing.
- **Previous session's log preserved across restarts (#737)** — a new Help
  menu action, "Open log from last restart", makes it possible to inspect a
  crash or hang from the previous session.

### Changed

- **Offline reverse-geocoding (Country/State/County) enabled by default
  (#60)** — no longer requires manual opt-in.

### Fixed

- **GUI freeze / force-close on large-database switch, filter, or load
  (#740)** — the cache list and map now refresh on a background thread
  instead of blocking the GUI thread for up to 85+ seconds on very large
  databases.
- **App could hang or silently crash on startup for large or existing
  databases (#723)** — root cause was a missing index on `logs.cache_id`
  causing full table scans during startup migrations, plus a separate
  migration bug that could crash startup entirely on databases that had
  already run a later schema migration.
- **PQ import appeared to hang on Windows when county boundary packs
  weren't cached locally (#722)** — missing packs are now pre-fetched in
  parallel with progress feedback, instead of retried on demand for every
  affected cache.
- **Migration and database-switch failures could fail silently (#738)** —
  these now log the full error and show a clear dialog instead of leaving
  the app in a half-switched or broken state.
- **Reverse-geocode bulk write could crash on large databases (#710)** —
  fixed a "too many SQL variables" error by chunking the write.
- **Archived caches hidden by default in the Set Filter dialog, and the
  setting wasn't remembered (#576)** — now defaults to shown, matching
  GSAK, and the choice persists correctly.
- **Map didn't reliably pan to the selected cache, and the split-screen map
  didn't update for caches outside the overview map's display range
  (#718)**.
- **Toolbar title was hardcoded in Danish regardless of UI language
  (#683)** — thanks @urs-beeli.

---

## [1.17.0-beta.14] — 2026-08-16

### Fixed

- **GUI thread blocked 20-90s on large-database switch/filter/load, appearing
  as a freeze or force-close (#740)** — reported by Ron Radix (Facebook
  community) on a 232,149-cache database: switching to another database
  could make OpenSAK close itself, with the previous database reopening
  afterward. A submitted `opensak.log` ruled out both an uncaught exception
  and a migration (schema was already current throughout) — the log simply
  stopped, mid-flow, right after a successful database switch, with no
  traceback. Root cause: `apply_filters_auto()` → `cache_table.load_caches()`
  → `map_widget.load_caches()` ran synchronously on the GUI thread and
  consistently took 16-28s on 39k-232k cache databases, reaching 85+ seconds
  of continuous blocking when combined with a distance recalculation — long
  enough that Windows' "Not Responding" detection (or the user via Task
  Manager) would terminate the process. Confirmed via measured timings
  across three real databases (98k/198k/348k caches). The DB query now runs
  on a new background `RefreshWorker` (`QThread`); the GUI thread applies
  the result once ready. A generation counter discards results from a
  superseded refresh (e.g. two quick database switches) without needing to
  cancel the older worker. Verified against the same three databases:
  switching between them no longer freezes or force-closes, at the cost of
  a measured increase in total completion time on first (cold) access —
  tracked separately as a performance follow-up in #746, since the query's
  cost is largely GIL-bound ORM row hydration rather than I/O wait, so
  backgrounding it doesn't make it faster on its own.

### Added

- **Wait cursor during cache-list refresh (#647)** — a multi-second refresh
  on a large database (see #740 above) previously gave no visual feedback
  at all, indistinguishable from the app doing nothing. A wait cursor is now
  shown for the duration of any refresh, including at startup with a large
  database.

---

## [1.17.0-beta.13] — 2026-08-15

### Added

- **Previous session's log is preserved across restarts (#737)** — `setup_logging()`
  now renames `opensak.log` to `opensak.log.previous` at startup instead of deleting
  it, so a crash or hang from the last session can still be inspected after
  restarting. A new Help menu action, "Open log from last restart", opens it
  directly. Falls back to the old delete-and-recreate behaviour if rotation fails
  (e.g. a locked file) rather than blocking startup.

### Fixed

- **Migration and database-switch failures could still fail silently (#738)** —
  `switch_to()` now logs the full exception once at the source and re-raises,
  instead of the error being swallowed somewhere along the way. All three GUI call
  sites (toolbar database dropdown, Switch button, new-database auto-switch) catch
  it, show a clear error dialog, and avoid leaving the UI in a half-switched state.
  Startup (`ensure_active_initialised`, the original #723 code path) now shows a
  clear error and exits cleanly instead of continuing into a MainWindow with no
  valid database engine. This doesn't fix any specific unknown migration bug, but
  turns any future occurrence — known or unknown — into a visible error with a full
  traceback in the log, which is now preserved across restart thanks to #737.

---

## [1.17.0-beta.12] — 2026-08-14

### Fixed

- **App could still silently crash (appearing to hang) on startup for
  some existing databases (#723 follow-up)** — migration 2 checked for
  an outdated index name (`uq_waypoint_cache_prefix_name`) that
  migration 22 had long since replaced with `uq_waypoint_cache_wp_code`
  when it relaxed the constraint from (cache_id, prefix, name) to
  (cache_id, wp_code) (issue #536). Any database that had already run
  migration 22 didn't have the old index name, so migration 2 wrongly
  believed it had never run and tried to recreate its own old, stricter
  constraint — which real-world data can legitimately violate (that's
  exactly why migration 22 replaced it in the first place). The
  resulting error was never caught anywhere in the startup path, so the
  app crashed with no visible error message — indistinguishable from a
  hang. Root-caused with a local repro against a real 405MB/12,600-cache
  database; fixed by having migration 2 recognise either index name as
  evidence it can skip.

---

## [1.17.0-beta.11] — 2026-08-13

### Fixed

- **Split-screen map didn't update for caches outside the overview map's
  display limit (#718)** — reported by Mike Wood (lignumaqua): selecting a
  cache in the table sometimes left the map unchanged, or centred on the
  wrong area, depending on the table's current sort order. Root cause: the
  split-screen map reused the overview map's own capped/sorted marker set
  (the "Map Display" max-caches limit), so a selected cache outside that
  set simply had no marker to pan to — `panToCache()` silently did
  nothing. Selecting a cache now loads that cache's own neighbourhood
  (within a configurable radius, independent of the overview limit) and
  draws a circle on the map at that radius so it's always clear where the
  view ends; a small label appears only when a new safety cap actually
  limited the result in a dense area. Two new per-database settings
  (Settings → Map: split-screen map radius and cache limit) control this,
  defaulting to 2 km / 500 caches.

---

## [1.17.0-beta.10] — 2026-08-12

### Added

- **Startup and migration timing diagnostics (#723 follow-up)** — a report
  surfaced that the app could still appear to hang on startup for some
  large existing databases even after the beta.9 fix. To pin down exactly
  where, the full startup path now logs timestamped checkpoints to
  `opensak.log`: each phase in `app.py` (language load, database check,
  database load, main window build), every one of the 24 schema
  migrations individually, and — for the migrations most likely to be
  slow on a large database — each underlying query separately rather than
  the migration as a whole (the three backfills in migration 24, each of
  the index creations in migrations 6 and 12, and the waypoints table
  rebuild in migration 2). The one-off distance/bearing recalculation
  that can run on first launch after an upgrade is also broken down by
  phase (fetch / compute / write). No behaviour changes — this release is
  diagnostics only, so the next report comes with an exact trace instead
  of a stopwatch guess.

---

## [1.17.0-beta.9] — 2026-08-12

### Fixed

- **PQ import appeared to hang on Windows when county boundary packs
  aren't cached locally (#722)** — a missing county pack needed by the
  offline reverse-geocoding step was fetched on demand inside the resolve
  loop, but a *failed* fetch was never remembered: the same missing pack
  needed by a later cache in the same import batch retried the full
  network fetch (up to 60s) every single time. A PQ spanning many counties
  combined with slow/blocked outbound requests could stall for a very long
  time with no visible progress. Fixed with three changes: (1) failed
  fetches are now cached negatively for the rest of the run, so a missing
  pack is only attempted once; (2) a new pre-fetch phase collects every
  distinct county pack a batch will need and downloads them all in
  parallel with real progress *before* resolving starts, so the on-demand
  fetch is now a fallback rather than the common path; (3) a short
  reachability probe runs before the pre-fetch batch, so a fully blocked
  network fails fast instead of costing up to 60s per pack.
- **App appeared to hang on startup for large existing databases (#723)** —
  the startup migrations backfill several cached columns on `caches`
  (`log_count`, `last_log_date`, `last_found_date`, `last_gpx_update`,
  `last_four_logs`) using correlated subqueries against the `logs` table.
  On older databases without an index on `logs.cache_id`, each of these ran
  as a full table scan per row in `caches`, confirmed by benchmark on the
  issue. Added a migration that creates `ix_logs_cache_id` and
  `ix_logs_log_date`, placed before the three migrations that need it, so
  the index is guaranteed to exist before any of the heavy queries run.

---

## [1.17.0-beta.8] — 2026-08-12

### Fixed

- **Archived caches hidden by default in the Set Filter dialog (#576)** —
  the Availability tab's Archived checkbox defaulted to unchecked, silently
  hiding archived caches even with no other filter criteria set at all
  (GSAK, by contrast, always shows archived caches unless you explicitly
  filter them out). Also fixed a related persistence bug: explicitly
  checking Archived was silently forgotten the next time the filter dialog
  was reopened, because the "all three availability checkboxes checked"
  state was treated internally as "no filter needed" and nothing was saved
  to restore it from. Archived now defaults to checked, matching GSAK, and
  hiding archived caches is a deliberate, persisted choice like any other
  filter — it now also counts correctly toward the "N active" badge.
- **Map didn't pan to the selected cache ~60% of the time (#718)** —
  quickly selecting a different cache in the list updated the detail panel
  text but left the map pin unmoved. Leaflet.markercluster's
  `zoomToShowLayer()` reveal animation can silently drop its completion
  callback if a new cache is selected before the previous call's callback
  has fired — worse on macOS, where WebEngine's animation timing makes
  back-to-back selections more likely to overlap. Fixed with a sequence
  guard (a stale callback can no longer move the map to the wrong cache)
  and a timeout fallback for when the callback never fires at all.

Thanks to Mike for both reports.

---

## [1.17.0-beta.7] — 2026-08-11

### Added

- **14 new GSAK-compatible columns (#658)** — Cache Id, Changed date,
  Creation date, Elevation, Found count, GC.com note, Guid, Hints,
  Notes, Owner ID, Owner name, Source, Url, Watch. All backed by
  existing data — available immediately via the Column Chooser.
- **Last found / Last GPX update / Last four logs columns (#716)** —
  follow-up to #658 for the 3 remaining GSAK fields that needed new
  derived data rather than just exposing existing columns:
  - **Last found** — most recent "Found it"-type log by any finder
    (unlike the existing "Date found by me" column, which is
    specifically your own found date).
  - **Last GPX update** — local timestamp of the most recent import
    that touched a given cache.
  - **Last four logs** — shown as 4 GSAK-style colored squares (green
    = found, red = DNF, yellow = other, blank = no log), matching
    GSAK's own compact display.

  Existing databases backfill automatically on first launch after
  updating.

Thanks to Allyn56 and ianwok for the underlying GSAK-parity requests
this closes out (#518, #542, #534).

---

## [1.17.0-beta.6] — 2026-08-11

### Changed

- **Offline reverse-geocoding (Country/State/County) enabled by default (#60)** —
  the feature is now on out of the box instead of requiring manual opt-in.

### Fixed

- **Reverse-geocode bulk write could crash on large databases (#710)** — the
  bulk write hit SQLite's parameter limit on very large databases,
  producing a "too many SQL variables" error. The write is now chunked,
  so it works regardless of database size.

---

## [1.17.0-beta.5] — 2026-08-10

> Folds the v1.16.3 stable hotfix (#695 re-fix) back into `beta`. No
> other beta-only changes in this release.

---

## [1.17.0-beta.4] — 2026-08-10

> Folds the v1.16.2 stable hotfix (7 bugs) back into `beta`. No other
> beta-only changes in this release — see v1.16.2 below for details.

---

## [1.16.3] — 2026-08-10

> Corrects a mistake in v1.16.2: the #695 fix (GPX/GGZ export IDs) was
> investigated and tested during that cycle but never actually committed,
> despite the v1.16.2 release notes below stating it was fixed. Apologies
> for the confusion — it's properly fixed now, verified end-to-end
> against the original bug report's GPX file.

### Fixed

- **GPX/GGZ export: wrong/missing cache and finder IDs (#695)** — the
  exported `groundspeak:cache id` was the internal database row ID
  instead of the real Geocaching.com numeric cache ID (the GPX importer
  parsed this value but never stored it). The `groundspeak:owner` element
  and each log's `groundspeak:finder` id attribute were also missing
  entirely. All three now export correctly. Caches imported before this
  fix will need a re-import (GPX or Pocket Query) to pick up the correct
  ID — until then, export falls back to a visible `id="0"` placeholder.

Thanks to urs-beeli, pjacklam, and Allyn56 for the reports and for
re-testing after the first fix didn't actually land.

---

## [1.16.2] — 2026-08-10


> Bugfix release — no new features. Seven issues reported by urs-beeli and
> pjacklam, all fixed and verified.

### Fixed

- **GPX/GGZ export: wrong/missing cache and finder IDs (#695)** — the
  exported `groundspeak:cache id` was the internal database row ID
  instead of the real Geocaching.com numeric cache ID (the GPX importer
  parsed this value but never stored it). The `groundspeak:owner` element
  and each log's `groundspeak:finder` id attribute were also missing
  entirely, despite the underlying data already being present in the
  database. All three now export correctly. Caches imported before this
  fix will need a re-import (GPX or Pocket Query) to pick up the correct
  ID — until then, export falls back to a visible `id="0"` placeholder
  rather than the old misleading value.
- **Cache selection could take several seconds on large databases (#685)**
  — caches with many logs/attributes/waypoints/trackables (e.g. a
  well-logged cache with several trackables) triggered a SQLAlchemy query
  that joined multiple collections at once, multiplying out to tens of
  thousands of rows internally before deduplication. Fixed in four
  places: cache selection, corrected-coordinates reload, and bulk
  database moves. Up to ~500x faster in testing on worst-case data.
- **Ctrl+F did nothing (#678)** — the View-menu and toolbar filter
  actions both held the same keyboard shortcut, which Qt silently
  refuses to resolve when two actions on the same window collide. Also
  fixed a related sync issue in the customizable-shortcuts feature that
  could re-introduce the conflict after saving a custom shortcut.
- **Quick Filter dropdown not visible on Windows (#681)** — a combo box
  added directly to the menu bar rendered unreliably on Windows' native
  menu styling. Moved to the toolbar, next to the saved-filter dropdown,
  which doesn't have this problem.
- **Newly saved filter profile didn't appear in the toolbar dropdown
  until a filter was applied (#682)**.
- **Trip Planner could sometimes not be reopened after closing it (#676)**
  — an intermittent timing issue in Qt's deferred window cleanup.
- **GPS export status log showed Danish text regardless of UI language
  (#675)**.

Thanks to urs-beeli and pjacklam for the detailed bug reports that made
this release possible.

---

## [v1.17.0-beta.3] - 2026-08-09

### Fixed
- Fixed layout issue where docking the map back after using fullscreen/popout
  would leave the map view split incorrectly (#696)

### Added
- Full screen and popout map support — pop the map out to its own window or
  monitor, or maximize it within the app (#696, thanks @blazerat!)

---

## [1.17.0-beta.2] — 2026-08-02

### Fixed

- Toolbar title was hardcoded in Danish ("Værktøjslinje") regardless of the
  selected UI language, showing incorrectly in the toolbar's right-click
  context menu for all non-Danish users (#683, thanks @urs-beeli)

---

## [1.17.0-beta.1] — 2026-07-31

> Brings the `beta` line back in sync with `main`. Beta had drifted 12
> commits behind after the v1.15.1, v1.16.0, and v1.16.1 stable releases
> went out without being merged back — this release folds all of that in,
> including the #577 splitter fix below. No other beta-only changes.

### Fixed

- **Status bar / bottom panel could disappear with no way back (#577)** —
  ported from the v1.16.1 stable patch. Dragging the main vertical
  splitter all the way down let the bottom panel (info bar + detail/map)
  collapse fully to 0px, with the collapsed position then persisted and
  restored on every subsequent launch. Both the main and the detail/map
  splitter now refuse to collapse their panels completely
  (`setChildrenCollapsible(False)`), and restoring a previously-saved
  splitter ratio that would still leave either side below a small
  minimum size now falls back to the default layout instead of
  reproducing the stuck state.

---


---

## [1.16.1] — 2026-07-30

> Small patch release for a splitter/layout regression reported on Facebook
> right after 1.16.0.

### Fixed

- **Status bar could disappear with no way to bring it back (#577)** —
  dragging the main vertical splitter all the way down let the bottom
  panel (info bar + detail/map) collapse fully to 0px, with the collapsed
  position then persisted and restored on every subsequent launch. Both
  the main and the detail/map splitter now refuse to collapse their
  panels completely (`setChildrenCollapsible(False)`), and restoring a
  previously-saved splitter ratio that would still leave either side
  below a small minimum size now falls back to the default layout
  instead of reproducing the stuck state.

---

## [1.16.0] — 2026-07-29

> First stable release of the 1.16.0 cycle. Replaces the run of
> `1.16.0-beta.2` … `1.16.0-beta.16` builds — see git history for the
> detailed beta-by-beta log if needed. Headline of this cycle: a deep
> investigation into why exported caches weren't showing up correctly on
> Garmin handhelds ("Send to GPS"), plus a large-database performance
> pass and several data-integrity fixes for GSAK/GPX imports.

### Added

- **Garmin "Send to GPS" — full content and correct recognition (#656,
  #453, #454, #455, #502)** — a multi-stage investigation, working
  directly from GGZ/GPX byte comparisons against GSAK's own export of
  the same caches, found and fixed the actual root cause: OpenSAK
  exported GPX 1.1 with `groundspeak:cache` wrapped in an `<extensions>`
  element, while Garmin's on-device geocache parser is built around
  GSAK's GPX 1.0 format, where `groundspeak:cache` is a direct child of
  `<wpt>`. Export format now matches GSAK's exactly. Along the way,
  several content gaps were found and fixed: missing
  `groundspeak:attributes`, `short_description`/`long_description`, and
  `state`; logs hardcoded to the last 5 with text truncated at 500
  characters (now full history, no cap); and element order inside
  `groundspeak:cache` corrected to match the official `cache.xsd`
  sequence. Confirmed fixed by multiple testers across a GPSMAP 64s,
  66s, 66sr, and Montana 700 — description, hint, and previous logs all
  display correctly now, and exported files are correctly recognized as
  geocache files (not plain waypoints) on-device.
- **Custom Waypoints (Hotel/POI, Parking Area, Trailhead, etc.) get
  proper icons, in both the app and on Garmin devices (#593, #660)** —
  in-app, these now show their own distinct icon in the table, map, and
  detail panel instead of a generic "unknown" icon. For Garmin export,
  they're now written as plain GPX waypoints with a matching native
  Garmin icon (e.g. "Parking Area", "Lodging", "Trail Head") instead of
  showing up as an empty "fake geocache" with blank D/T stars.
- **"Use database name as filename" for GPS export** — new checkbox in
  the Send to GPS dialog (community suggestion — GSAK has an
  equivalent), on by default, pre-fills the export filename from the
  active database's name for both file-mode and device-mode exports.
  Its on/off state is remembered between exports.
- **Send to GPS collision handling** — device-mode exports ("Send to
  GPS") now prompt before silently overwriting a same-named file on the
  device, matching the protection file-mode export already had. The
  "delete old files before upload" option now also covers GGZ exports
  (previously GPX-only).
- **Large-database performance** (#627 and its follow-ups) — a new
  lightweight query path (`apply_filters_lightweight()`/
  `apply_filters_auto()`) avoids ORM row-hydration cost with an
  automatic, always-correct fallback to the full path whenever a filter
  needs it; SQL pushdown extended to every remaining filter type; map
  loading is dramatically faster via icon caching and bulk marker
  loading; a "Max caches shown on map" setting and a "disable map
  entirely" setting both target the same large-database load cost.
  Measured on a 250,000-cache benchmark database: total time to show
  all caches dropped by ~19% end-to-end, with individual steps (map
  load, filtered queries) 2–48x faster depending on the scenario. A new
  `scripts/benchmark_large_db.py` harness backs all of these numbers and
  is available for future performance work too.
- **Default Column View** (#607) — named, saveable column configurations
  (visible columns, widths, container/type display), with a toolbar
  quick-switch dropdown and a designated global default for new/
  unconfigured databases, replacing the previous implicit "last used"
  fallback.
- **Vertical gridlines in the cache table** (#463), and a **center point
  picker for the distance filter** (#511) — choose Home, a saved home
  point, the selected cache, or a manual coordinate as the filter's
  center, plus a matching right-click "Set as center point" action.

### Fixed

- **Cache distance not calculated after adding/editing a waypoint**
  (#662) — a newly added cache (including Custom Waypoints) or one with
  edited coordinates showed no distance and sorted to the bottom of the
  list until the center/home point was switched away and back. Distance
  and bearing are now recalculated immediately in both cases.
- **Wrong attribute mappings from GSAK import** (#615) — 42 of 70
  Groundspeak attribute IDs were mapped to the wrong attribute, also
  silently affecting the attribute filter regardless of import source.
- **Corrected-coordinate caches lost their original coordinates on GSAK
  database import** (#614) — the original (pre-solve) position is now
  read from GSAK's `Corrected` table instead of the already-corrected
  `Latitude`/`Longitude` columns.
- **Hidden date (and log dates) lost when importing Project-GC-style
  GPX** (#617) — an explicit UTC-offset timestamp format
  (`+00:00`) wasn't recognized by the old parser and silently came back
  as `None`.
- **Logs wiped on every re-import instead of accumulating** (#618) — a
  partial GPX/PQ re-import now merges logs (update-in-place for a
  matching ID, add new ones, keep existing ones not present in the
  current file) instead of deleting and rebuilding from that file alone.
- **Community Celebration Event caches imported as generic "Event
  Cache"** (#591) — narrow name-based fallback for this un-typed,
  time-limited Groundspeak program.
- **New database didn't inherit column settings** (#606) — falls back to
  the last-used configuration instead of hard-coded factory defaults.
- **Redundant distance recalculation on every startup** (#579) — skipped
  when nothing about the database or home point has changed since the
  last run.
- **Boolean filters bypassed their SQL indexes** (#628) — `IS true`/
  `IS false` changed to the index-usable `= true`/`= false` form.
- **Hint markup incorrectly ROT13-scrambled** (#595) — bracketed markup
  like `[br]` is now left untouched by the hint cipher.
- Several dark-theme/UI fixes: unreadable placeholder text (#624), an
  unreadable Where-filter SQL error box (#613), and Country/Region/
  County columns left-aligned instead of centered (#603).
- Database dropdown/lists not sorted alphabetically (#531, #601), and a
  misleading "database created" confirmation message (#464).

---

## [1.16.0-beta.16] — 2026-07-28

> **Beta release** — further "Send to GPS" polish following tester
> feedback on beta.15, plus proper Garmin icons for Custom Waypoints
> and Adventure Lab caches.

### Fixed

- **"Send to GPS" silently overwrote a same-named file on the device
  with no warning (#656)** — reported by CheminerWill after testing
  beta.15. The existing #501 fix only covered file-mode exports;
  device-mode ("Send to GPS") now runs the same collision check: if a
  file with the same name already exists in the device's Garmin/GPX or
  Garmin/GGZ folder, you're prompted for a new name (with an
  auto-suggested next-available name), unless "delete old files before
  upload" is checked, in which case the old files are cleared first.
  That checkbox now also works for GGZ exports (previously GPX-only).
- **Custom Waypoints (Hotel/POI, Parking Area, Trailhead, etc.) showed
  up on Garmin devices as empty "fake geocaches"** — with blank D/T
  stars and `Size: (Not Chosen)` — instead of looking like the simple
  waypoints they are. They're now exported as plain GPX waypoints with
  a proper native Garmin icon (e.g. "Parking Area", "Lodging",
  "Trail Head"). Confirmed fixed on a GPSMAP 64s via GPX import.

### Added

- **"Use database name as filename"** checkbox in the GPS export
  dialog (community suggestion — GSAK has an equivalent), checked by
  default, covering both file-mode and device-mode exports. Pre-fills
  the export filename with the currently active database's name
  instead of a fixed "opensak" default, reducing how often the
  collision prompt above gets triggered in normal day-to-day use.

### Notes

- Adventure Lab stages were also given a distinct icon attempt
  ("Flag, Blue" instead of the standard geocache icon) — this had no
  visible effect on the tested GPSMAP 64s (device firmware appears to
  always use its own icon for anything containing a full
  `groundspeak:cache` block, regardless of the `sym` field). Left in
  place since it's harmless and may help on other device/firmware
  combinations; Lab stages keep their full description/D-T/hint
  content either way, which was the more important fix.

---

## [1.16.0-beta.15] — 2026-07-28

> **Beta release** — a cluster of fixes to GPX/GGZ export for Garmin
> devices ("Send to GPS"), including the root cause of Garmin firmware
> not recognizing exported files as geocaches at all.

### Fixed

- **GPX/GGZ export missing attributes, descriptions, state, and full log
  history (#656)** — `generate_gpx()` (used by both GPX and GGZ export,
  since GGZ embeds a generated GPX internally) never wrote
  `groundspeak:attributes`, `groundspeak:short_description` /
  `long_description`, or `groundspeak:state` at all, and hardcoded log
  export to only the last 5 logs with text truncated to 500 characters.
  Confirmed via a controlled side-by-side comparison against GSAK's
  export of the same cache (GC.com direct download and GSAK both
  included full attributes, description, and complete log history for
  the same cache; OpenSAK's export was missing all of it). All of the
  above is now exported in full, with no artificial limits.

- **Garmin devices not recognizing OpenSAK's GPX/GGZ exports as geocaches
  (#656)** — the underlying root cause of the above and of related
  reports (#453, #454, #455, #502): OpenSAK exported GPX 1.1
  (`xmlns=".../GPX/1/1"`) with `groundspeak:cache` wrapped inside a
  GPX-1.1-style `<extensions>` element. GSAK exports GPX 1.0
  (`xmlns=".../GPX/1/0"`) with `groundspeak:cache` as a *direct child* of
  `<wpt>` — no `<extensions>` wrapper — which is what Garmin's on-device
  geocache parser is built around. Export format now matches GSAK's
  exactly, including declaring the `groundspeak` XML namespace locally
  on the `<groundspeak:cache>` element itself rather than at the GPX
  root. Confirmed fixed on a Garmin GPSMAP 64s: description, logs and
  hint all now display correctly for an exported cache, where previously
  only the hint displayed and description/logs did not.

---

## [1.16.0-beta.14] — 2026-07-26

> **Beta release** — vertical gridlines in the database grid (#463).

### Added

- **Vertical gridlines in the cache table** (#463) — columns in the main
  cache grid now have a thin vertical separator line at each column
  boundary, in addition to the existing alternating row colours. The
  line colour follows the active theme's palette (light/dark), so no
  additional theme handling is needed. User-configurable colours,
  independent show/hide toggles for horizontal vs. vertical lines, and
  the proposed new Appearance settings tab remain out of scope for now —
  basic functionality comes first, per the discussion on the issue.

---

## [1.16.0-beta.13] — 2026-07-26

> **Beta release** — a new Default Column View system (named, saveable
> column configurations with a toolbar quick-switch, replacing #606's
> implicit "last used" fallback), plus three small UI fixes: centered
> text columns, dark-theme placeholder text, and a readable Where-filter
> error box in dark mode.

### Fixed

- **Country/Region/County columns left-aligned instead of centered (#603)**
  — #431 centered "similar short-value columns" (Placed By, dates, etc.)
  but missed Country, Region (state) and County. Centered here for the
  same consistency #431 was going for.
- **Placeholder/hint text invisible in Dark theme (#624)** — `QPalette`'s
  `PlaceholderText` role wasn't set explicitly for either theme, so Qt
  fell back to a derived default that was unreadable in dark mode. Both
  palettes now set it explicitly to a legible, dimmed gray.
- **Where-filter SQL error box unreadable in Windows dark mode (#613)** —
  the error box used a hardcoded light-theme style (dark-red text on a
  transparent background); in dark mode that rendered as dark-red-on-dark
  gray. It now picks an explicit, theme-appropriate style via the
  existing `effective_theme()` helper.

### Added

- **Default Column View (#607)** — the "Choose columns" dialog now supports
  named, saveable "Column Views" (visible columns, widths, container/type
  display), parallel to saved filter profiles. A saved view can be picked
  from a dropdown, and one view can be marked as the global default via a
  new "Set as Default" button (shown with a ★ in the dropdown). Any
  database without its own explicit column configuration — including
  brand-new databases — now falls back to the designated default view
  instead of the hard-coded factory defaults. This replaces #606's
  implicit "last used" fallback, which silently changed on every save
  regardless of user intent; setting the default is now an explicit,
  deliberate action and does not retroactively affect databases that
  already have their own saved configuration. A quick-switch Column View
  dropdown has also been added to the main toolbar, next to the existing
  filter-profile dropdown, so a saved view can be applied to the active
  database with one click, without opening the dialog.

---

## [1.16.0-beta.12] — 2026-07-26

> **Beta release** — a cluster of GPX-import fixes reported by the
> community: a lost hidden date from Project-GC exports, logs being wiped
> on every re-import instead of accumulating, Community Celebration Event
> caches showing the wrong type, and column settings not carrying over to
> a new database.

### Fixed

- **Hidden date lost when importing a GPX file from Project-GC** (#617) —
  `_parse_datetime()` only handled a bare or `Z`-suffixed ISO 8601
  timestamp (geocaching.com's own format). Project-GC instead exports an
  explicit UTC offset (`2026-03-16T00:00:00+00:00`), which matched none
  of the old `strptime` patterns and silently came back as `None`,
  dropping the hidden date entirely. Now tries `datetime.fromisoformat()`
  first and converts properly to UTC (a `+02:00` offset is converted to
  the correct UTC instant, not just relabelled), falling back to the
  previous patterns for anything else. The same function also parses log
  dates, so this fixes any log-date loss from Project-GC-style exports
  too, not just hidden dates.

- **Logs removed from one GPX import to another** (#618) — every
  re-import (e.g. loading a new Pocket Query) deleted *all* of a cache's
  existing logs and rebuilt them from that file alone. Since a single
  GPX/PQ typically only carries a cache's most recent handful of logs,
  this meant older logs not present in that particular file were
  permanently lost on the next import — unlike GSAK, which lets logs
  accumulate over time. Logs are now merged instead: a matching log ID is
  updated in place (e.g. an edited log text), a new one is added, and any
  existing log absent from the current file is left untouched.
  `log_count`, `last_log_date`, and `dnf_date` are now derived from the
  full merged set rather than just the current file's logs, so a partial
  re-import can no longer move them backwards or silently clear them.

- **Community Celebration Event caches imported as generic "Event
  Cache"** (#591) — geocaching.com's own machine-readable
  `<groundspeak:type>` field has no distinct value for Community
  Celebration Events (a limited-run program, May 2020 – Dec 2021) — it's
  always exported as plain "Event Cache". The actual event type only
  survives in the free-text cache name (e.g. "Karlínská kasárna -
  Community Celebration Event"). Added a narrow fallback: when
  `groundspeak:type` is exactly "Event Cache" and the cache name contains
  the literal phrase "Community Celebration Event", the cache is now
  classified as such — using the dedicated type/icon that already existed
  but was never being reached. Verified against a real-world GPX export
  for the reported cache (GC8T83E); a plain Event Cache, or another type
  merely mentioning the phrase in its name, is correctly left unchanged.

- **Displayed field when importing .gpx not consistent with previous
  settings** (#606) — column visibility and widths are saved per database
  name, so a brand-new database had no saved key yet and fell straight
  back to the hard-coded defaults, silently reverting any customisation
  (e.g. an added Country/State/County column) already made in another
  database. Added a global "last used" fallback key, updated on every
  save, that a database with no settings of its own now falls back to
  before the hard-coded defaults — so a new database inherits whatever
  was last configured, anywhere.

---

## [1.16.0-beta.11] — 2026-07-22

> **Beta release** — a setting to disable the map panel entirely (and a
> visible "disabled" placeholder instead of an empty-looking map), plus a
> setting to cap the map to the nearest N caches from your home
> coordinate. Both target the same thing #627 already identified: map
> load is the largest remaining cost in "show me my caches" on a large
> database.

### Added

- **Limit map to nearest N caches from home coordinate** (#639) —
  combines @nagisml's "max caches shown on the map" suggestion (on #638)
  with sorting by distance from the active home coordinate, since a map
  with hundreds of thousands of pins isn't very readable at normal zoom
  anyway. New "Max caches shown on map" spinbox in the Map settings tab
  (0 = unlimited), default 2000. The map now gets its **own** fetch,
  independent of the table's — same active filterset, but sorted by
  distance and limited — so the table's own result set and sort order
  are completely unaffected either way.

  Added `push_limit` to `apply_filters_lightweight()`/`apply_filters_auto()`
  (default `False`, no behavior change for existing callers): when the
  whole filterset is SQL-pushed *and* the sort field is SQL-sortable, the
  limit is pushed into the SQL query itself (`LIMIT` after `ORDER BY`)
  instead of fetching every filtered row and slicing in Python. Measured
  directly (100,000-cache database, distance-sorted, no filter): the
  existing Python-slice `limit` took ~3.0s regardless of requested size
  (500 through 5000 all fetch and construct every row before slicing);
  pushing a real SQL `LIMIT` took 0.31-0.56s, correctly scaling with the
  requested size. Falls back to the existing (always-correct) Python-slice
  behavior whenever those two conditions aren't both met — a SQL `LIMIT`
  applied before a Python-only sort or Python-only filter pass would
  silently return the wrong N rows, so this is deliberately conservative;
  13 dedicated tests cover both the cases where it activates and the ones
  where it correctly must not.

  End-to-end confirmed (100,000-cache database, fetch + JSON payload
  build): 4.65s (unlimited) → 0.46s (default limit of 2000) — ~10x
  faster, with the JSON payload itself shrinking from ~195MB to ~3.9MB.

- **Setting to disable the map panel** (#638) — new "Map" tab in the
  Settings dialog (split out from General, so future map-specific
  settings have a natural shared home) with a "Show map" checkbox,
  defaulting to on (opt-out, zero behavior change for anyone who doesn't
  touch it). When off, all three `mainwindow.py` refresh paths skip
  building and loading the map's marker data entirely — since #627,
  map load has been the single largest remaining cost in "show me my
  caches" on a large database, bigger than the database query itself.
  Measured directly: the map-load step (Python-side payload build) drops
  from ~1.8s to effectively 0s on a 100,000-cache database when disabled.
  Toggling the setting back on mid-session needs no special handling —
  the existing Settings-dialog-close flow already calls
  `_refresh_cache_list()` unconditionally, which now correctly re-populates
  the map on the next call since the guard re-checks the setting fresh
  every time. Table contents and sort order are completely unaffected
  either way.

  **Follow-up:** the map's own base tiles/zoom controls rendered
  regardless of the setting — only the cache markers were actually
  skipped — which looked like a stuck or empty map rather than an
  intentional off state (reported after testing the initial version).
  A `QStackedWidget` now swaps in a plain "Map disabled" placeholder page
  instead, so the off state is visually unambiguous. Also skips the
  map's own page reload (`reload_map()`) while disabled, since there's
  no point refreshing tiles nobody's looking at — it reloads normally
  the next time the setting is re-enabled. Translated to all 8 languages.

---

## [1.16.0-beta.10] — 2026-07-22

> **Beta release** — SQL pushdown for the last group of filters that had
> none at all, following up on #627's lightweight query path.

### Added

- **SQL pushdown for remaining scalar-column filters** (#633) —
  `UserFlagFilter`, `LockedFilter`, `DnfFilter`, `FtfFilter`,
  `FavoritePointsFilter`, `HasCorrectedFilter`/`NoCorrectedFilter`,
  `FoundByMeDateFilter`, `DnfDateFilter`, and `LastLogDateFilter`
  previously had no `apply_to_query()` at all, always falling back to a
  full Python `matches()` scan. Under the ORM path this barely mattered
  (#631 found the Python pass was only ~2% of `apply_filters()`'s time —
  ORM hydration dominated regardless of whether a filter narrowed the SQL
  query or not). Under the lightweight query path (beta.9) the picture is
  different: without SQL pushdown, `apply_filters_lightweight()` must
  still construct a `LightweightCache` for every single row before
  Python-filtering it down, so a highly selective filter with no pushdown
  costs almost as much as fetching the whole table. Measured directly on
  a 100,000-cache database: `FtfFilter` (0.6% selectivity) went from
  2.42s to 0.05s (~48x faster); `UserFlagFilter` (~5%) from 2.49s to
  0.16s (~15x); `DnfFilter` (~7%) from 2.39s to 0.20s (~12x).

  Each `apply_to_query()` mirrors its `matches()` counterpart exactly,
  including NULL handling — `FoundByMeDateFilter`/`DnfDateFilter` treat a
  NULL date as "include" (found/DNF but undated), while
  `LastLogDateFilter` treats NULL as "exclude", and both are preserved
  precisely in SQL. `HasCorrectedFilter`/`NoCorrectedFilter` use a
  correlated `EXISTS`/`NOT EXISTS` against `user_notes`, which needed an
  explicit `.correlate(Cache)` — without it, `apply_filters_lightweight()`
  raised `InvalidRequestError` because its `select()` already outerjoins
  `user_notes` for corrected-coordinate display, confusing SQLAlchemy's
  auto-correlation. Only broke on the lightweight path, not the full ORM
  path — caught by testing both, not just one.

  25 new parity tests (including NULL edge cases for every field
  involved) confirm every filter's SQL and Python forms agree exactly;
  full unit-test suite (2136 tests) green, mypy clean.

---

## [1.16.0-beta.9] — 2026-07-22

> **Beta release** — the lightweight query path (#627): large databases
> load dramatically faster in both the cache table and the map, on top of
> #628-#631's smaller fixes from the last two betas. This is a
> default-behavior change for every install, not opt-in — see below for
> why that's safe.

### Added

- **Lightweight query path** (#627) — `apply_filters_lightweight()`, a new
  function in `filters/engine.py` alongside `apply_filters()`, fetches
  cache rows via a SQLAlchemy Core `select()` instead of
  `session.query(Cache)`, avoiding the ORM row-hydration cost already
  identified as `apply_filters()`'s dominant expense (#631). Results come
  back as `LightweightCache` objects — duck-typed to expose the same
  attribute names as a real `Cache` for every column the table and map
  actually use — with an automatic, transparent fallback to the existing
  `apply_filters()` ORM path whenever a filter needs a relationship or one
  of the three heavy/deferred text fields (`short_description`,
  `long_description`, `encoded_hints`). That fallback means this is always
  correct, never returning wrong or incomplete results — only sometimes
  slower than it could be.

  `mainwindow.py`'s table and map refresh now go through a single
  `apply_filters_auto()` entry point that always attempts the lightweight
  path. A thorough compatibility audit (`CacheTableModel`'s every column,
  sort key, and tooltip; `map_widget.py`'s `_do_load_caches()`,
  `_effective_coords()`, and pin-icon generation) found **zero** source
  changes were needed in either consumer — both already only touch scalar
  fields, cached count columns, or `.user_note`'s three attributes, never
  a relationship collection directly. Row selection already reloads a
  full `Cache` via the established `_load_full_cache(gc_code)` pattern
  regardless of what's currently in the table.

  Confirmed final numbers (250,000-cache database, via the real
  `apply_filters_auto()` wiring):

  | Scenario | `apply_filters` | `apply_filters_auto` | Speedup |
  |---|---|---|---|
  | No filter | 8.05s | 3.10s | ~2.6x faster |
  | Exclude archived | 11.02s | 3.81s | ~2.9x faster |
  | Within 50km | 1.52s | 0.97s | ~1.6x faster |
  | `CacheTableModel.load()` | 0.198s | 0.027s | ~7.3x faster |

  **Two real bugs were found and fixed during testing, before release:**
  a `LightweightCache` design that eagerly copied every one of its ~52
  fields at construction time fixed a table-load regression (delegating
  every attribute through `__getattr__` was costing more than the
  fetch-side win it was meant to complement) but overcorrected, nearly
  erasing the fetch-side win in the process — the final design only
  eagerly copies the three fields `CacheTableModel` touches
  unconditionally on every row (`id`, `distance`, `bearing`), leaving
  everything else lazy. Separately, `reload_caches_full()` — the helper
  GPX/LOC/GGZ export, KML export, GPS-device export, and the trip planner
  all use to reload full cache data before generating output — checked
  `isinstance(c, Cache)`, which silently excluded every `LightweightCache`
  row from its reload and would have crashed all four export paths the
  moment they touched a deferred field; fixed by recognizing both types as
  reloadable. Both were caught by the project's own test suite (the
  second one by the e2e suite specifically) before ever reaching a tagged
  release.

  Confidence for shipping this as default (not opt-in) behavior comes
  from: the lightweight path's own automatic per-filterset fallback to the
  exact same full-ORM code path used today; full parity test coverage
  (`test_filter_sql_parity.py`, `test_filter_lightweight.py`) proving
  `apply_filters_lightweight()` never diverges from `apply_filters()`'s
  result set across every filter type, NULL edge case, and composition;
  dedicated compatibility audits and test suites for both the table and
  the map with zero source changes needed in either; and a full pass of
  the unit suite (2111 tests), the e2e suite (244 tests), and a
  250,000-cache benchmark, all green.

- **Benchmark harness measures the lightweight query path** (#628) —
  `scripts/benchmark_large_db.py` now also runs its three `apply_filters`
  scenarios through `apply_filters_auto()`, and runs the map/table-load
  steps against both result sets, so a single report shows the full
  before/after picture instead of requiring a separate isolated A/B
  script. Fixed a measurement-fairness bug found while adding this: the
  icon HTML `@lru_cache` (#629) meant whichever "Map load" measurement ran
  first in the script paid the one-time cache-warming cost and the second
  one benefited "for free" — fixed with an explicit warmup pass before
  either timed measurement.

---

## [1.16.0-beta.8] — 2026-07-22

> **Beta release** — a small, safe correctness fix in the filter engine's
> SQL pushdown, spun off from the #627 large-database investigation.

### Fixed

- **Boolean filters silently bypassed their indexes** (#628, part of #627)
  — `FoundFilter`, `ArchivedFilter`, `AvailableFilter`, `AvailabilityFilter`,
  `PremiumFilter`, and `NonPremiumFilter` used `Cache.<col>.is_(True)` /
  `.is_(False)` in their SQL pushdown, which compiles to `<col> IS true` /
  `IS false`. SQLite's query planner cannot use an index for that form —
  verified directly against SQLite 3.45 with `EXPLAIN QUERY PLAN` — even
  though the functionally identical `<col> = true` / `= false` (what
  `== True`/`== False` compiles to) is index-usable and the relevant
  indexes have existed since #214. `.is_(None)` (NULL checks, e.g.
  `DifficultyFilter`'s unknown-difficulty handling) was never affected and
  is unchanged. Real-world impact is small at current database sizes —
  isolated A/B testing showed ~0.11s either way for a selective filter on
  100,000 caches, since raw SQL execution is dwarfed by ORM row hydration
  (same finding as #631) — but this restores the indexing intent from
  #214 at zero cost and zero risk.

---

## [1.16.0-beta.7] — 2026-07-22

> **Beta release** — large-database performance work (see #627): map load
> is dramatically faster on big databases thanks to icon caching and bulk
> marker loading, plus a small, safe win in the filter engine. Includes a
> new benchmark harness so every step here — and future ones — can be
> measured instead of guessed at.
>
> Measured on a 250,000-cache synthetic benchmark database
> (`scripts/benchmark_large_db.py`): map load dropped from 11.34s to 4.45s
> (-61%), total time to show all caches dropped from 37.58s to 30.42s
> (-19%). Full before/after table in #628.

### Added

- **Large-database benchmark harness** (#628, part of #627) —
  `scripts/benchmark_large_db.py` generates a synthetic database at a
  configurable scale (default 250,000 caches) and measures distance
  recalculation, `apply_filters()`, map load, table load, and info-bar
  update, printing a table (optionally markdown) for pasting into GitHub
  issues. Every performance change in #627 is now measured against this
  harness rather than eyeballed.

### Improved

- **Cache map pin HTML generation** (#629, part of #627) — `get_map_pin_html()`
  now caches its output with `@lru_cache(maxsize=256)`. The HTML (including
  base64-encoded SVG) only depends on `(cache_type, found, dnf)`, a small
  bounded set of combinations, but was previously rebuilt from scratch for
  every visible cache on every map load. On a 100,000-cache benchmark
  database (see #628's `scripts/benchmark_large_db.py`), map load time
  dropped from ~10.1s to ~3.2s (~68%).

- **Bulk-load map markers with chunked clustering** (#630, part of #627) —
  the map's `loadCaches()` called Leaflet.markercluster's `addLayer()` once
  per cache, which rebuilds the library's spatial index on every single
  call. It now builds all markers first and adds them in one
  `addLayers()` bulk call, with `chunkedLoading: true` so the browser's UI
  thread stays responsive while a large marker set loads. The post-load
  pan/fit-bounds step is deferred until every chunk has actually been
  added (via `chunkProgress`), so it still reflects the complete marker
  set instead of a partially-loaded one.

- **Skip redundant Python filter pass when fully SQL-pushed** (#631, part
  of #627) — `apply_filters()` now skips its Python-level
  `filterset.matches()` re-scan when every filter in the filterset was
  already pushed into the SQL `WHERE` clause, since every row `query.all()`
  returns already satisfies it. Measured impact is modest — the Python pass
  itself is only ~2% of `apply_filters()`'s time even on a 100,000-cache
  database with a large result set (~6.8s total, ~0.13s of which was the
  redundant pass); ORM hydration dominates and is unaffected by this
  change. Still a safe, zero-cost win, and it required introducing a new
  `BaseFilter.sql_exact` flag: while implementing this, testing surfaced
  that `DistanceFilter`'s SQL pushdown is a bounding-box *pre-narrowing*
  only (not an exact translation — it ignores `min_km` entirely and
  doesn't have the true circle shape), so the naive "non-None
  `apply_to_query()` == fully handled" assumption would have silently
  dropped the `min_km` check for distance-filtered results. `sql_exact`
  lets a filter opt out of counting toward the skip decision while still
  contributing its SQL pre-narrowing; `DistanceFilter` is the only filter
  that needs it.

---

## [1.16.0-beta.6] — 2026-07-21

> **Beta release** — two data-integrity fixes for GSAK-database imports:
> attribute names and the attribute filter were often wrong, and corrected
> (solved-puzzle) caches lost their original coordinates on import.

### Fixed

- **Wrong attribute settings from GSAK database import** (#615) — 42 of the
  70 Groundspeak attribute IDs in OpenSAK's internal attribute table were
  mapped to the wrong attribute (e.g. id 31 resolved to "Food nearby"
  instead of "Camping available"). Beyond GSAK-database imports, this also
  affected the attribute filter, which built its checkbox labels and
  underlying filter values from the same table — so filtering by attribute
  could silently return the wrong caches regardless of import source.
  Rebuilt and verified against real GPX exports from geocaching.com.

- **Caches with corrected coordinates lose the original coordinates when
  importing GSAK database** (#614) — GSAK's own `Latitude`/`Longitude`
  columns reflect the *corrected* position once a cache has been solved,
  not the original/posted coordinates. OpenSAK imported these directly as
  the cache's primary position, silently discarding the true original
  location on every GSAK-database import of a solved cache. The original
  position is now read from GSAK's `Corrected` table instead.

---

## [1.16.0-beta.5] — 2026-07-16

> **Beta release** — startup no longer recalculates every cache's distance
> unnecessarily, which should noticeably speed up launch on large databases.

### Fixed

- **Redundant distance recalculation on every startup** (#579) — the app
  recalculated distance/bearing for every cache on every launch, even
  though nothing about the database or home point had changed since the
  last session. On large databases (100k+ caches) this made startup
  noticeably slow with no visual indication of what was happening.
  `recalculate_distances()` now persists the centre point and distance
  method it was run with, and on startup the app checks this — plus a
  cheap single-row spot-check against the database — before deciding
  whether a full recalculation is actually needed. Normal startup now
  skips it entirely; a database synced from another machine with a
  different home point (or otherwise modified outside this OpenSAK
  install) still triggers a full recalculation as before.

---

## [1.16.0-beta.4] — 2026-07-15

> **Beta release** — the database list/dropdown is now alphabetically
> sorted, plus a small message cleanup.

### Fixed

- **Database list/dropdown was not sorted alphabetically** (#531, #601) —
  the toolbar database dropdown, the Manage Databases dialog, and the
  database picker in Move Caches, GSAK import, and GPX/PQ import all
  listed databases in the order they were added/imported instead of
  alphabetically. All of these now show databases sorted alphabetically
  (case-insensitive) by name, matching GSAK's behaviour.
- **"Database created" message told the user to manually activate it**
  (#464) — creating a new database already switches to it automatically,
  but the confirmation dialog still said to click "Switch to this" to
  activate it. The message now simply confirms the database was created
  and is active.

---

## [1.16.0-beta.3] — 2026-07-15

> **Beta release** — pick any cache, saved home point, or coordinate as the
> distance filter's center (#511), plus two small bugfixes.

### Added

- **Center point picker for the distance filter** (#511) — the "Afstand"
  filter no longer always centers on Home. Choose Home, any saved home
  point, the currently selected cache, or a manually entered coordinate as
  the center, and set an optional minimum distance alongside the existing
  maximum (both were already supported by the filter engine; only the
  maximum was previously exposed in the dialog). Built as a standalone,
  reusable widget for future reuse (planned for #558).
- **"Set as center point" (right-click)** (#511) — right-click any cache or
  custom waypoint (e.g. a hotel added via Waypoint → Custom Waypoint) and
  choose "Sæt som centerpunkt" to recompute the Distance column for every
  cache from that point, exactly like switching Home. The chosen point's
  GC code/name is shown in the info bar's "Centerpunkt" field and in the
  Home dropdown until you pick a saved home point or another cache.

### Fixed

- **Hint markup was being ROT13-scrambled** (#595) — geocaching.com's own
  hint markup (`[br]` for a line break, place-name tags like `[Étape]` in
  French hints) was incorrectly rotated along with the rest of the hint
  text, so `[br]` showed up as its ROT13'd form `[oe]` instead of a line
  break. Bracketed markup is now left untouched by the ROT13
  encode/decode, and `[br]` renders as an actual line break in both the
  cache detail hint tab and KML export.
- **Website: corrected GSAK's freeware date** (#589) — the landing page's
  comparison table said GSAK became freeware in 2021; per research from a
  long-time GSAK user (French GSAK user since 2011), the free v9.0.0
  shipped in 2019, with the last forum-provided patch dating from 2022.

---

## [1.16.0-beta.2] — 2026-07-15

> **Beta release** — custom waypoint types get their own icons, and the
> found-smiley icon set is simplified (#593).

### Added

- **Custom waypoint types now have their own icons** — Parking Area,
  Trailhead, Stage, Final Location, Reference Point, Waypoint, Hotel/POI
  and Custom each get a distinct icon in the table, map and detail panel,
  instead of all sharing the generic "unknown" (?) icon. Overridable via
  the same `icons/cache_types/` user-icon mechanism as #519.

### Changed

- **Simplified the found-smiley icon set** (#593) — removed the 12 unused
  colour variants and the per-type colour-selection code behind them.
  Only `gold` (Found overlay + "Found" column) and `dark_blue` (DNF
  overlay) were ever actually shown in the app; the rest was dead
  code/assets. Reported by a community member in the OpenSAK Facebook
  group.

---

## [1.15.0] — 2026-07-14

> First stable release of the 1.15.0 cycle. Replaces the run of
> `1.15.0-beta.1` … `1.15.0-beta.16` builds — see git history for the
> detailed beta-by-beta log if needed.

### Added

- **Direct GSAK database import** (#469) — import an entire GSAK
  `sqlite.db3` file straight into an OpenSAK database, without going via
  GPX first. Reads caches, waypoints, attributes, logs (full history, not
  capped like GPX/PQ exports), corrected coordinates, personal notes and
  trackables directly from the GSAK schema. Confirmed against several
  independent real-world GSAK databases during development, including a
  1.1M-log-row one. GSAK custom fields, the Ignore list are out of scope
  for this first pass (tracked separately in #473).
- **Export to Garmin GGZ format** (#348) — the GPS export dialog now
  offers a GPX/GGZ format choice. GGZ packs the exported caches (unlimited
  count, unlike GPX-based transfers) directly into a ZIP structure Garmin
  devices read natively, matching GSAK's GGZ layout byte-for-byte.
- **User-replaceable icon packs** (#519) — custom cache-type and found-
  smiley icons can now be dropped into a new `icons/` folder (Settings →
  Advanced → "Open icons folder") without touching any code or rebuilding
  the app. The folder lives alongside `opensak.json`, so it survives app
  updates/reinstalls. Also covers the fixed, single-instance UI icons
  (Corrected coordinates, Premium, Fav. points, Trackables) via an
  `icons/ui/` subfolder. A bundled, offline "View icon naming guide"
  button lists every file name and recommended canvas size.
- **Trackables (travel bugs / geocoins) column and tab** (#489, #538) — an
  opt-in column showing how many trackables are logged in each cache, and
  a new Trackables tab on the cache detail panel listing each one with a
  clickable `coord.info` link.
- **GSAK-style icons for Found, Premium and Fav. points** (#489) — icons
  instead of plain text/numbers in the cache list, matching GSAK's own
  look.
- **Double-click a cache row to open it on geocaching.com** (#471) —
  matches GSAK's behaviour.
- **Option to show hints decoded by default** (#499) — new checkbox under
  Settings → Display. Off by default.
- **"Support OpenSAK"** — now that the project is fiscally hosted by Open
  Source Collective, a Help menu entry, README/website badges, and a
  button right on the update-available dialog all link to
  `opencollective.com/opensak`.

### Fixed

- **Changing the install/database folder via the setup wizard didn't
  move anything** (#562) — re-running the setup wizard with a different
  install and/or database folder only updated the stored *pointers*,
  never the actual files, which could silently reset all settings or
  leave existing databases behind. Settings, custom icon packs, and the
  Geocaching.com OAuth token now move with the install folder (with a
  clear warning on collision instead of failing silently); changing the
  database folder now offers to move existing databases along; moving/
  deleting the active database no longer crashes with "Database not
  initialised"; the "New Database" dialog now defaults to the right
  folder; and old, now-empty folders (including nested ones) are cleaned
  up automatically.
- **"Access is denied" crash saving settings on Windows** (#574) —
  happened right after a reboot or update, when antivirus/indexing/
  roaming-profile sync briefly held `opensak.json` open during the
  atomic save. The write now retries a few times before giving up.
- **Filter window always opened on the primary monitor** (#580) on
  multi-monitor setups, regardless of which screen OpenSAK itself was
  running on. Now opens on the same monitor as the main window.
- **A cleared filter silently came back when returning to a database** —
  clicking the red ✕, choosing "None" from the filter dropdown, pressing
  Escape, or clicking "All" in the status bar reset the filter in the
  current view but never persisted that per-database, so switching away
  and back reapplied the filter you'd just cleared.
- **Beta users never discovered a newer stable release** — the update
  checker only ever compared a running beta against other betas, so
  beta.16 users wouldn't have been notified that this stable release
  existed.
- **Critical: severe UI freeze switching to or filtering a large
  database** (#540) — the icon-override folder was being resolved from
  scratch (file check + JSON read + several `mkdir()` calls) for every
  single icon lookup, per row — commonly intercepted synchronously by
  antivirus on Windows, compounding into 45-60 second freezes on large
  databases. Now resolved once per session.
- **Dynamic map zoomed out to show the whole world** for caches with
  hidden-coordinate (0/0) waypoints (#546), e.g. a finale left hidden
  after a GSAK import.
- **Clear-filter button (✕) had no hover highlight** (#559), looking
  non-interactive compared to the rest of the toolbar.
- A batch of GSAK Database Import fixes found during real-world testing:
  waypoints sharing a name but not a code were silently dropped (#536);
  renaming a database didn't move the underlying file, so a new database
  under the freed name silently reopened the old one (#539); a leftover
  `favorite_point` column crashed inserts on some databases (#530);
  non-UTF-8 text fields aborted the entire import instead of falling
  back gracefully; Adventure Lab and five other cache types imported as
  "Unknown Cache" (#532); county wasn't imported from GSAK-exported GPX
  (#521); trackables and premium status weren't imported (#538, #541);
  and the "New Database" default folder pointed at the install folder
  instead of the configured database folder.
- **Distance column could show stale values after editing a home point**
  (#522) — only switching center points via the toolbar recalculated
  distances; editing a home point's coordinates in Settings didn't.
- **"Has trackables" filter crashed** on any database created before
  v1.14.0 (#491) — a missing table-creation migration.
- **Map didn't update when correcting coordinates via the cache list's
  right-click menu** (#474), unlike the same action from the detail panel.
- **SMALL row-height setting silently ignored** on some systems (#490).
- **Potential crash on databases with a "Favourite" (★) column enabled**
  (#488) — removed; GSAK only tracks community Fav. points.
- **Found date missing for webcam caches and events on import** (#457) —
  `found_date` was derived only from "Found it" logs.
- **FTF detection flagged logs that only mentioned "first to find" in
  passing** (#458) — now matched exclusively against ProjectGC's official
  tags.
- Several GGZ export bugs (#348): a crash on databases with mixed dated/
  undated logs; files written to the wrong device folder; wrong dates
  inside the exported ZIP; and a severe slowdown on large exports (#466),
  200-1000× faster after fixing an accidentally-quadratic offset
  calculation.
- **Corrected Coordinates icon inconsistency** (follow-up to #354) — a
  consistent SVG warning-triangle icon everywhere, replacing a hard-to-see
  emoji.
- **Found count under the grid counted found caches, not found logs**
  (#552) — a relocatable/multi-visit cache found several times only ever
  contributed 1 to the total.
- **Filter couldn't be cleared via the toolbar "None" dropdown**, plus a
  new configurable Escape shortcut to clear the active filter (#553).
- **Large Text setting not applied consistently** — the GC Code column
  stood out at the wrong size (#547).
- **Deleting the active saved filter left it applied** until the next
  unrelated action (#491).
- **Flag and locked column icons distorted on found-cache rows** (#509) —
  emoji glyphs don't have a real italic form on some platforms.
- **File-mode GPS export silently overwrote existing files** (#501) — now
  prompts for a new filename if the target already exists.
- **Filters with zero matches emptied the cache list** (#444) — now
  rejected with a warning instead, matching GSAK's behaviour.

---

## [1.14.0] — 2026-06-29

> First stable release of the 1.14.0 cycle. Replaces the run of
> `1.14.0-beta.1` … `1.14.0-beta.20` builds — see git history for the
> detailed beta-by-beta log if needed.

### Added

- **Lock a cache against import overwrites** (closes #202) — a long-requested
  GSAK feature. Locking a cache freezes its scalar fields (name, type,
  container, coordinates, D/T, owner, status, descriptions, hint,
  country/state/county) so a later PQ/GPX re-import can't silently change
  data your stats depend on. Logs, attributes and waypoints still refresh
  normally. Filterable and sortable like any other column.

- **Personal notes, round-trippable with GSAK** (closes #389, #390, #391, #392)
  — a new "Notes" tab on the cache detail panel for free-text notes per
  cache, separate from the geocaching.com description and logs. Imported
  from and exported back to GSAK's `gsak:UserNote` extension, so a note
  survives an export → GSAK → re-import round trip.

- **Child waypoints are now visible in the UI** (closes #376, #377, #378,
  #393) — cache names with waypoints show in bold in the list, a new
  "Waypoints" tab lists each one's prefix, type, name, coordinates and
  description, and selecting it shows the markers on the map.

- **Attributes tab in the cache detail panel** (closes #417) — lists every
  cache attribute with a green ✓ or red ✗ marker.

- **Keyboard Shortcuts dialog** (closes #205) — Help → "Keyboard
  Shortcuts…" opens a searchable reference of every shortcut. Shortcuts are
  managed through a central registry; user overrides persist across
  restarts.

- **Full-text search filter** (closes #294) — a new "Text Search" tab in the
  filter dialog searches cache descriptions, logs, and personal notes
  (hint text off by default), pushed down to SQL so it stays fast on large
  databases.

- **Cache type icon in the detail panel** (closes #286) — shown next to the
  cache title, scaling with the text-size setting. Found/DNF map-pin
  smileys now correctly use gold/dark-blue regardless of cache type,
  matching GSAK.

- **Type column display options** (closes #413, #414, #415, #416) — show
  icon only (default), name as text, or both, via a new column-dialog
  setting.

- **Distance calculation reworked** (closes #60) — now computed once per
  centre-point change instead of on every refresh, which kept large
  databases noticeably faster. A new Vincenty (WGS84) method is available
  alongside the existing Haversine default in Settings → Advanced.

- **Active filter count in the info bar** (closes #373) — shows e.g. "3
  filters active" instead of a generic label.

- **Welcome wizard for first-run setup** (closes #210) — walks new
  installations through language, installation folder, database folder,
  optional Geocaching.com profile, and a confirmation screen. A new "Run
  setup wizard again" button in Settings → Advanced (fixes #358) lets you
  re-run it later, e.g. to change folders.

- **JSON-based settings store** (closes #209) — replaces QSettings and the
  old `preferences.json` with a single `opensak.json` file. Existing
  installations migrate automatically and transparently on first launch of
  this version.

- **Database and installation folders manageable from Settings → Advanced**
  — view both folders, and move existing databases to a new folder (with
  the option to keep or delete the originals) without going through the
  setup wizard again.

- **Per-database column views with drag-to-reorder** (closes #199) — visible
  columns and widths are remembered separately per database; drag column
  headers to reorder them.

- **UI text and icon size is now adjustable** (closes #286, #287, #290) — a
  new Settings → Display option offers Small, Medium (default), and Large,
  affecting the cache list, detail panel, and tab labels.

- **GC Code colors and clickable status counts now match GSAK** (issue
  #270) — found caches show yellow, your own caches show green, and
  clicking a colored count in the info bar (Found / My caches / Inactive /
  All) filters the list to that status.

- **GSAK personal/user fields are now imported** (closes #269) — `UserFlag`,
  `IsPremium`, `UserSort`, `UserData`/`User2`/`User3`/`User4` and
  `FavPoints` from GSAK-exported GPX are imported without overwriting data
  on a later plain Pocket Query re-import.

- **Full log text shown without truncation** (fixes #218), and **links in
  logs are now clickable** (fixes #219), matching the existing behaviour of
  the cache description tab.

- **User Guide link in the Help menu** — opens the online User Guide
  directly in your default browser.

- **Debug logging system** — writes to `opensak.log` in the install
  directory (resets on startup, rotates at 1 MB). "Open log file" was added
  to the Help menu, making it easy to attach when reporting issues.

- **New "no corrected coordinates" filter** (fixes #274) — mirrors the
  existing Premium/Non-Premium filter pair; previously unchecking "has
  corrected coordinates" alone produced no filter at all.

### Changed

- **Owned-cache counting and coloring now use the `owner` field instead of
  `placed_by`** (issue #270) — an adopted cache is now attributed to its
  current owner, matching GSAK.

### Fixed

- **Hint encoding detection was reversed** (fixes #329) — geocaching.com PQ
  exports deliver hints as plaintext, not ROT13 ciphertext as previously
  assumed; OpenSAK was showing plaintext hints as gibberish and vice versa.
  Display defaults to obscured either way; "Decode hint" reveals it.
- **Google Maps link in the cache detail pane didn't open** (fixes #321).
- **GSAK GPX logs were capped at 20 entries** (fixes #266) — all logs are
  now shown.
- **A companion `-wpts.gpx` file could import as a duplicate set of caches**
  (fixes #410) — detection now inspects file content instead of filename.
- **Container/size column sorted alphabetically instead of by actual size**
  (fixes #412).
- **Favorites column showed on new databases despite always being empty**
  (fixes #418) — off by default now, since populating it requires the
  Geocaching.com Live API, which OpenSAK doesn't have yet.
- **Adventure Lab stages with non-`GC`/`LC` prefixes were silently dropped
  on import** (fixes #359).
- **Newly imported caches showed no distance or bearing until restart**
  (fixes #359).
- **GC Code text could be unreadable in dark mode** (fixes #366).
- **Unset flag column had no visual indicator** (fixes #290).
- **Locale-aware dates weren't zero-padded consistently** (fixes #369).
- **Enter key in the filter dialog triggered "Save profile" instead of
  Apply** (fixes #370).
- **Text/icon size setting didn't take effect until reselecting a cache**
  (fixes #371).
- **Import progress bar was indeterminate** (fixes #372) — now shows real
  progress based on a waypoint pre-scan.
- **Small/Large text size options looked almost identical to Medium**
  (fixes #374, #375) — range widened, and the setting now also applies to
  the cache grid's font and row height.
- **Cache detail panel could crash when sorting logs with some entries
  missing a date** (fixes #429).
- **Several cache-table columns weren't center-aligned like their
  neighbours** (fixes #431).
- **Update checker failed with SSL certificate errors on Windows** — the
  bundled `.exe` now explicitly uses `certifi`'s certificate bundle.
- **Setup wizard's database-folder step defaulted to the install folder
  instead of the actual database folder** on re-run.
- **Boolean settings could silently corrupt to base64 strings** in the new
  JSON settings store — existing corrupted values repair automatically on
  startup.

For planned features and known issues see the [GitHub Issues list](https://github.com/OpenSAK-Org/opensak/issues).

---

## [1.13.12] — 2026-06-15

### Added

- **Export progress shows how far it has reached** (closes #207) — the GPS, file (GPX/LOC/GGZ)
  and KML export dialogs now display a determinate progress bar with the number of caches
  processed and the percentage (e.g. `320 / 500 (64%)`) instead of an indeterminate "running"
  bar, giving a sense of how long the export will take. Suggested in issue #207.

### Fixed

- **Export no longer crashes with DetachedInstanceError** — the cache table loads rows with the
  description/hint text and logs/waypoints left out for speed, so exporting them straight from the
  table raised `DetachedInstanceError` (and would otherwise have dropped hints and logs from the
  output). Exports now reload the full cache data first, so GPX/LOC/GGZ/KML files always include
  hints, logs and waypoints.

- **Re-importing an exported GPX no longer imports 0 caches** — OpenSAK exports GPX 1.1 (with the
  Groundspeak data wrapped in `<extensions>`), but the importer only recognised GPX 1.0 with the
  Groundspeak block as a direct child, so importing an OpenSAK-exported file (or any GPX 1.1 file)
  found nothing. The importer now reads both GPX 1.0 and 1.1.

- **Reverse geocoding no longer crashes in released builds** (#215) — `reverse_geocoder` and
  `pycountry` were declared in `pyproject.toml` but missing from `requirements.txt`, which CI and the
  PyInstaller builds installed from; because they are imported lazily the app started fine but the
  Country/State/County lookup crashed in every shipped binary, undetected by CI. `pyproject.toml` is
  now the single source of truth — CI and builds install the project (`pip install -e ".[dev]"`),
  `requirements.txt` is removed, the bundles ship the libraries' data files (GeoNames CSV, ISO
  tables), and a smoke test exercises the real lookup so a missing dependency fails CI.

For planned features and known issues see the [GitHub Issues list](https://github.com/OpenSAK-Org/opensak/issues).

## [1.13.11] — 2026-05-29

### Fixed

- **Adventure Lab caches from lab2gpx can now be imported** — GPX files generated by
  [lab2gpx](https://gcutils.de/lab2gpx/) use `LC`-prefixed codes (e.g. `LC378B-2`) instead
  of the standard `GC` prefix. These were previously silently skipped during import. OpenSAK
  now accepts both `GC` and `LC` codes, so lab2gpx files import correctly. Cache type, name,
  coordinates and description are all parsed as expected, and Lab Cache entries are shown with
  the `L` label in the container column.

## [1.13.10] — 2026-05-09

### Added

- **Drag & drop to import GPX / ZIP files** (closes #181) — GPX, ZIP and LOC files can now be
  dragged from a file manager and dropped anywhere on the OpenSAK window. The import dialog opens
  immediately with the dropped files pre-loaded and ready to import. Multiple files can be dropped
  at once. Suggested by Fabio-A-Sa.

- **Target database selector in import dialog** — The import dialog now shows a database dropdown
  pre-filled with the currently active database. Any known database can be selected as the import
  target, making it possible to import a PQ directly into a specific database without switching
  the active database first. Works with both drag & drop and the normal Browse button.

## [1.13.9] — 2026-05-09

### Added

- **File → Export menu with GPX, LOC and GGZ support** (closes #203) — A new *Export* submenu
  has been added under the *File* menu with three file format options:
  - **GPX** — full Groundspeak GPX 1.1 with cache details, logs and attributes
  - **LOC** — lightweight waypoint format supported by most GPS apps and devices
  - **GGZ** — Garmin's ZIP-based container format that lifts the 10,000-cache limit on
    supported devices (e.g. GPSMAP 64/66, Oregon 700+). The GGZ file contains a full GPX
    file plus a Garmin index, identical in structure to GSAK's GGZ export.

  All three formats use corrected coordinates automatically when available. Export runs in
  a background thread so the UI stays responsive for large databases.

- **Export to Google Maps (KML) moved to File → Export** — The *Export to Google Maps (KML)…*
  item has been moved from the *GPS* menu to the new *File → Export* submenu, where it fits
  better alongside the other file export formats.

## [1.13.8] — 2026-05-08

### Added

- **Edit cache in right-click menu** (fixes #124) — A new *✏️ Edit cache…* item has been added
  to the right-click context menu in the cache list. It opens the same edit dialog as
  *Waypoint → Edit cache* in the menu bar, making it faster to edit a cache without leaving
  the list.

- **FTF checkbox in Edit Cache dialog** (fixes #123) — The *Status* tab in the Edit Cache dialog
  now includes a *FTF (First to Find)* checkbox, making it possible to set or clear the FTF flag
  manually directly from the dialog.

- **FTF toggle by clicking the FTF column** — Clicking directly on a cell in the FTF column
  toggles the First to Find flag on or off, the same way the User Flag column works.

- **FTF filter in filter dialog** — A new *FTF (First to Find) 🥇* filter group has been added
  to the *Other* tab in the filter dialog, allowing you to filter caches by their FTF status.

- **Double-click corrected coordinates cell** (fixes #200) — Double-clicking a cell in the
  *Corrected* column now opens the corrected coordinates dialog directly, without needing to
  use the right-click menu.

- **Enhanced corrected coordinates dialog** — The corrected coordinates dialog now shows the
  cache's original coordinates and the entered corrected coordinates in all three formats
  (DMM, DMS, DD), each with a copy-to-clipboard button for easy use in other applications.

### Fixed

- **Clear filter button is now red when active** (fixes #201) — The *✕* clear filter button
  in the toolbar is now displayed in red when a filter is active, making it immediately obvious
  that the cache list is filtered. The button turns gray and is disabled when no filter is applied.

- **Crash on exit during update check** — OpenSAK could crash with a core dump when closing
  the window while a background update check was still running. The update worker is now
  stopped cleanly when the main window closes.

## [1.13.7] — 2026-05-08

### Added

- **Filter profile dropdown in toolbar** — A new dropdown next to the 🔍 filter button lets you
  switch between saved filter profiles instantly without opening the filter dialog. Selecting a
  profile applies it immediately; selecting *None* clears the active filter. The active profile
  is remembered per database and restored automatically on startup and when switching databases.

- **New filter tab: Other** — A fifth tab has been added to the filter dialog with additional
  filter options:
  - **Country / State / County** — text contains search (case-insensitive)
  - **User Flag** — filter on whether the user flag is set or not
  - **DNF** — filter on Did Not Find status
  - **Favorite points** — filter by a minimum/maximum favorite point count

- **Extended Dates tab** — Two new date range filters have been added alongside the existing
  *Hidden date* and *Last log date* filters:
  - **Found by me date** — filter on when you personally found the cache
  - **DNF date** — filter on when a DNF was recorded

### Fixed

- **Filter profile not persisted across restarts** — Selecting a filter profile from the toolbar
  dropdown was not remembered when OpenSAK restarted. The active profile is now saved to
  QSettings per database alongside the sort order and restored on next launch.

- **Selecting "None" in filter dropdown did not update cache list** — Switching back to no filter
  via the toolbar dropdown now immediately refreshes the cache list.

- **Country / State / County filters returned no results** — These filters previously required
  an exact match against a list. They now use case-insensitive *contains* search, consistent
  with the Name and GC code filters.

---

## [1.13.6] — 2026-05-07

### Added

- **Export to Google Maps (KML)** — New menu item under *GPS → Export to Google Maps (KML)…*
  exports the currently filtered caches to a `.kml` file that can be imported directly into
  [Google My Maps](https://www.google.com/maps/d/). The file contains two layers: one for
  geocaches (colour-coded by cache type with paddle icons) and one for custom waypoints.
  Corrected coordinates are used automatically when available.
  Options: include/exclude custom waypoints and already-found caches.

### Fixed

- **Corrected coordinates crash** — Setting corrected coordinates via right-click now saves
  correctly without crashing. The cache list updates immediately to show the 📍 indicator
  without requiring a manual refresh.

---

### [1.13.5] - 2026-05-07

---

**Update notification improvements**

- Update popup now includes a **"See changelog"** link opening the full changelog on GitHub
- Added **"Skip this version"** button — suppresses the popup for that release until a newer version is available
- Manual update check (Help → Check for updates) always shows the popup, regardless of skipped version
- Added automatic update check toggle in Settings → Advanced

---

## [1.13.4] — 2026-05-07

### Added

- **Light / Dark / Automatic theme** — A new *Appearance* section in Settings lets you choose
  between a light theme, a dark theme, or *Automatic* which follows the operating system setting.
  The change takes effect immediately without restarting. Dark mode is detected natively on
  macOS (System Preferences), Windows 10/11 (registry) and modern Linux desktops (freedesktop
  portal / GTK theme).

### Fixed

- **Consistent look across Linux, Windows and macOS** — OpenSAK now forces Qt's *Fusion* style
  on all platforms, giving a uniform baseline appearance regardless of the desktop environment
  or OS theme. A platform-appropriate default font is applied automatically (Segoe UI on Windows,
  SF Pro on macOS, Ubuntu on Linux).

- **Cache list text invisible in dark mode** — The GC code column delegate used hardcoded black
  text in all cases. Rows without a status colour (archived / found / placed) now use
  `palette.text()` so the text is readable in both light and dark themes. Status-coloured rows
  (red / yellow / green pastels) keep black text since the pastel backgrounds are always light.

- **Strikethrough and colour confined to GC code column** (fixes #196) — Strikethrough for
  archived caches and the orange disabled colour were previously applied to the cache name and
  type icon columns as well. They are now shown exclusively in the GC code column, making the
  status easier to read at a glance without affecting the other columns.

- **Theme change did not update all open windows** — Switching theme in Settings left already-
  visible widgets (including the cache list) unchanged until restart. The theme engine now
  explicitly propagates the new palette to every open window and its child widgets, so the
  entire UI updates in one go when you click OK.

---

## [1.13.3] — 2026-05-06

### Added

- **Colour-coded GC codes** (fixes #117) — Cache type colours are now applied to the GC code
  column in the cache list, making it easy to spot cache types at a glance. The colours in the
  *Count:* summary bar have been updated to match.

### Fixed

- **Strikethrough for archived and disabled caches** (fixes #118) — Cache entries that are
  archived or temporarily disabled are now shown with strikethrough text in the cache list,
  giving a clear visual indication that the cache is not currently active.

- **Delete database — empty folder cleanup** (fixes #146) — After deleting a database, OpenSAK
  now checks whether the containing folder is empty. If it is, a prompt is shown offering to
  delete the folder as well, so no orphaned folders are left behind.

---

## [1.13.2] — 2026-05-05

### Added

- **Found status and date set automatically on PQ import** — When importing a standard Pocket
  Query, caches you have found are now automatically marked as found and given the correct found
  date. OpenSAK reads the `<sym>Geocache Found</sym>` flag that Geocaching.com sets in PQ files
  for the requesting user's own finds, then locates your log entry to extract the exact date.
  Your Geocaching username (configured in Settings) is used to match the log; the numeric finder
  ID is learned automatically on first import and stored for faster matching in future imports.

### Fixed

- **FTF false positives on PQ import** — The First To Find flag was incorrectly set on all
  found caches when importing a Pocket Query. The previous detection logic checked whether the
  user's log was the earliest of the five logs shown in the PQ — but Geocaching.com only includes
  the five *most recent* logs, so an old find would often appear first among those five even if
  hundreds of people had found the cache earlier. FTF is now detected exclusively from keywords
  in the user's own log text (`FTF`, `First to find`, `First finder`, `Første til at finde`),
  which is the only reliable signal available from a standard PQ.

---

## [1.13.1] — 2026-05-05

### Added

- **Home location in Geocaching profile** (fixes #183) — A dedicated *Home location* field
  has been added to the *Geocaching profile* section in Settings. This sets a permanent
  home coordinate that is used as the default center point for all new databases and as the
  ★ Home entry in the location dropdown.

- **User locations renamed** (fixes #183) — The *Home coordinates* group in Settings has
  been renamed to *User locations* to better reflect its purpose. The ★ Home entry (from
  Geocaching profile) always appears at the top and cannot be edited or deleted from this
  list — it is managed exclusively via the Geocaching profile section.

- **Welcome dialog on first launch** (fixes #183) — If username or home location is not
  configured, a welcome dialog is shown a few seconds after startup prompting the user to
  open Settings and complete the setup.

### Fixed

- **Map centers on correct location at startup** (fixes #183) — The map now starts at the
  active location for the current database instead of a hardcoded position in Denmark. The
  starting coordinates are injected directly into the Leaflet HTML before the page loads,
  so the correct location is visible from the very first render.

- **Location saved per database** (fixes #183) — Switching the active location via the
  toolbar dropdown now correctly saves the chosen location for that specific database.
  Switching to a different database and back restores each database's own last-used location.

- **Toolbar dropdown reflects active location after DB switch** (fixes #183) — The location
  dropdown in the toolbar now correctly updates to show the active location for the newly
  selected database when switching databases.

- **New database uses Home location as default center** (fixes #183) — When creating a new
  database, the center point is automatically set to the Home location from the Geocaching
  profile. If no Home location is configured, the last active location is used as a fallback.

- **First cache no longer auto-selected on load** — After loading or refreshing caches, the
  first entry in the list was automatically selected and shown on the map without any user
  action. The list now loads with no selection, so the map is not unintentionally panned.

- **test_db_manager match patterns** — Four unit tests used raw translation keys as match
  patterns in `pytest.raises()`. Since `tr()` returns translated text, the patterns never
  matched and the tests always failed. Updated to match on stable substrings present in
  the translated messages.

---

## [1.13.0] — 2026-05-05

### Added

- **Dutch translation** — OpenSAK is now available in Nederlands (Dutch). The translation
  was generated by Claude AI and has not yet been reviewed by a native speaker — feedback
  and corrections are welcome via GitHub issues or the Facebook group.
- **Last log date column** (fixes #186) — A new `Last log` column shows the date of the most
  recent log entry for each cache. The column can be sorted and is populated automatically for
  existing databases via a migration.
- **Enable / disable all cache types** (fixes #159) — The cache type filter now has an
  *Enable all / Disable all* toggle so you can quickly select or deselect every type at once.

### Improved

- **Search performance** (fixes #127) — Name and GC code searches are now pushed to SQL `LIKE`
  queries that exploit the existing B-tree index, making live search significantly faster on large
  databases. An adaptive debounce and minimum-character threshold reduce unnecessary queries while
  typing. Search settings (debounce delay and minimum characters) are available in the new
  *Advanced* tab in the Settings dialog.
