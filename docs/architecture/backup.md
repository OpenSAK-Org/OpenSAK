# Backup Support — Design (Epic #942)

*Agreed 1 October 2026. Update this file in the same commit when a sub-issue changes the design.*

*1 October 2026 (#953): OpenSAK has no Database menu — database actions live in the File menu, so backup and restore are File → Back up now… and File → Restore from backup….*

*5 October 2026 (#959): change detection ignores an empty `-wal` and records the state again after the database is closed — see "When nothing changed, nobody is asked". A manual backup of only some databases records only those.*

*5 October 2026 (#959): the on-exit setting and the number of automatic backups to keep are in Settings → Advanced → Backups. The prompt's button is "Back Up and Close"; with the setting Always and a backup folder that can't be used (e.g. a drive that isn't connected), the prompt is shown instead.*

*11 November 2026 (#1240): a fourth on-exit choice, `every_days` ("Back up automatically every few days"): like Always, but only when the last full backup is at least `backup.every_days` days old (default 5, 1–365). The time of the last full backup is stored in `backup.last_full_backup` (ISO 8601, UTC). Only a full backup restarts the count — on exit, or from the Backup dialog with every database ticked (a listed database whose file is missing doesn't count against it); a backup of some databases, or before maintenance, doesn't. A failed or cancelled backup doesn't either. With an unusable folder the prompt is shown, as for Always.*

*6 October 2026 (#986): the Welcome Wizard has a backup folder page after the database folder page, and Settings → Advanced → Folders has a backup folder row. Both check the folder against the install and database folders as entered on screen, before they are saved. Skip leaves `backup.dir` unset; a folder is only stored when the user finishes the wizard or changes the row.*

*6 October 2026 (#988): "once a backup folder is set" means `backup.dir` is set explicitly and the folder passes `folder_available()` and `validate_backup_dir()` at migration time; otherwise the copy goes next to the database. File names carry the first 8 characters of `db_uuid`, or of a hash of the database path for a database from before #659, so two `Default.db` from different folders don't collide. `folder_available()` moved from the exit dialog into `backupset.py`.*

*6 October 2026 (#989): optional compressed sets, setting `backup.compress`, default off (Settings → Advanced → Backups). A compressed set is `<set name>.zip` with the same layout inside (`manifest.json`, `databases/`, `settings/`). It is written as `<name>.zip.partial` and renamed when complete, manifest last; databases are snapshotted one at a time into `<name>.partial/`, added to the zip and removed, so the extra space needed while writing is the largest database plus the zip (~0.6 × total assumed) — less than a folder set for several databases, more for a single big one. Deflate level 1: on a 234 MB test database 3.1 s against 0.8 s for a folder set and 13.7 s at zlib's default level 6, giving 53 MB. Listing reads the manifest from the zip; rotation and partial cleanup handle zips and folders alike. Restore unpacks one database next to its target in the database folder (room for twice its size is checked first), copies it with the usual integrity check and removes the unpacked file, also on cancel. Pre-migration copies are never compressed.*

*7 October 2026 (#1002): a compressed set stages its databases in `<install>/backup-staging/<set name>.partial/`, not in the backup folder, so only the finished zip (`<name>.zip.partial`, then `<name>.zip`) is ever written there. A cloud-synced backup folder (OneDrive in the report) had started uploading every staged database and held on to the staging folder so it couldn't be removed. The install folder is never the backup folder (`validate_backup_dir()`) and is closed to macros. If it can't be used, staging falls back to the backup folder. Free space: on one volume the largest database plus the zip as before; on two volumes the staging volume needs the largest database and the backup folder the zip. Staging and failed folder sets are removed with a few short retries and a logged warning; leftovers in both folders are removed at the next backup. Folder sets are unchanged — they are still built in the backup folder, where the final rename is atomic.*

*6 October 2026 (#987): a settings restore is staged, not applied in the running app. `stage_settings_restore()` writes a settings-only set of kind `safety` (never rotated) and copies the backup's allow-listed settings into `<install>/settings-restore-pending/`; `apply_pending_settings_restore()` runs in `app.main()` right after the macOS path migration, before anything reads the settings, because the running app keeps opensak.json in memory and would overwrite a restore on its next write. There is no automatic restart (as for updates): the dialog offers to close OpenSAK, and the main window reports the result after the next start. Kept from the current opensak.json: `databases.*`, `backup.*`, `window.*`, `paths.*`, `updates.*` and internal `_*` keys. `filters/`, `column_views/` and `icons/` are replaced only where the backup has them. A pending restore that fails to apply is moved to `settings-restore-failed/` and the previous settings stay in use. Settings from a newer OpenSAK version are refused.*

*20 October 2026 (#1032): a backup folder inside the install or database folder is allowed after a warning, instead of refused. A backup set only copies the registered database files, opensak.json and `filters/`, `column_views/`, `icons/`, so it never copies itself, and a normal uninstall keeps user data — such a folder is only lost if the user chooses to remove all data. `validate_backup_dir()` still refuses the install or database folder itself, the three settings folders and OpenSAK's working folders (`backup-staging/`, `settings-restore-pending/`, `settings-restore-failed/`), or anything inside them; `backup_dir_inside_opensak()` reports the other cases. The Welcome Wizard, Settings, Back up now… and the on-exit prompt all go through `confirm_backup_folder()`: Use this folder / Choose another, asked once per folder (`backup.inside_confirmed`). The remove-all-data confirmation names the backup folder when it would be deleted (`backup_dir_removed_on_purge()`). Browse opens at the folder in the box or its nearest existing parent, and the home folder only if none exists (`nearest_existing_dir()`).*

*27 October 2026 (#1137): backups include the user's macros folder as `macros/`, and Restore can bring it back ("Also restore macros", on by default for a set with macros). Unchanged example macros and SQLite files are left out of `macros/`; every SQLite file in the macros folder is snapshotted into `macro_databases/` instead. A changed macro file counts for the on-exit check. Restore asks keep/replace per file for files that differ, keeps a replaced one as `<name>.<stamp>.bak`, restores macro databases that were inside the macros folder, and takes over the backup's approvals for the macros that now hold its code. See "Macros".*

## Summary

OpenSAK gets GSAK-style full backups: a user-chosen backup folder, a prompt on exit, manual backups any time, and a restore that brings a database back exactly as it was when the backup was taken. Automatic backups are rotated (keep the last 5 by default); manual backups are never deleted by OpenSAK.

The foundation shipped in the 1.21.0 cycle, so this epic builds on it rather than starting from scratch:

| Issue | What it gives the backup feature |
| --- | --- |
| #943 | `snapshot_database()`: a consistent, self-contained copy, safe while the database is open, atomic, with progress and cancel |
| #549 | A one-time backup before a schema migration (stays as is; can use the backup folder once one is set) |
| #659 | Per-database settings (home, columns, sort, last filter profile) live inside the database file, plus a stable `db_uuid` |

**Goals**

- Protect every user's data today, before macros and scheduled imports can change many caches unattended.
- Restoring never destroys anything: a restored database is always a new database.
- Backups stay small enough to live with: rotation, and no prompt when nothing changed.

## Decisions

Agreed on 1 October 2026; the sections below work these out.

| Topic | Decision |
| --- | --- |
| Location | A user-chosen backup folder, set in the Welcome Wizard and changeable in Settings |
| Rotation | Automatic (on-exit) backups keep the last N, default 5; manual backups are never deleted automatically |
| Content | A full backup: all databases plus the settings folder, so a restore shows a database exactly as it was |
| Restore | Always creates a new database with the same `db_uuid`; never overwrites a database in place |
| Automation | As in GSAK: on exit, OpenSAK asks whether to back up; the user can choose Ask / Always / Never |
| Scope | Container/type display stays global (#659); scheduled backups and cloud targets are later work |

## Backup folder

One setting, `backup.dir`, in opensak.json. It is app-level, not per database: one folder holds the backups of all databases.

**Where it is set**

- **Welcome Wizard:** a new page after the database folder page (the wizard today has: language, install folder, database folder, Geocaching.com profile, done). It suggests a default and explains why another disk is better.
- **Settings → Advanced:** the same folder row as the install and database folders, so existing users can set or change it.
- **First on-exit prompt:** existing users never see the wizard again. If no folder is set when the first backup is about to run, the prompt asks for one (with the default pre-filled) instead of failing.

**Default**

`<Documents>/OpenSAK Backups` on all platforms. It is easy to find, survives an uninstall, and is outside the install folder, which in-app uninstall may remove. The folder is created on first use.

**Advice shown to the user**

A backup on the same disk protects against mistakes, but not against a failing disk. The wizard page and the Settings row say so in one line, and suggest an external drive or a synced folder.

**Changing the folder**

Existing backups stay where they are and are not moved. The Restore dialog lists backups from the current folder and has a Browse button for any other folder, so older backups remain reachable.

**#549 pre-migration backups** go into `<backup folder>/pre-migration/` once a backup folder is set, and next to the database as today when it isn't.

## Backup set format

Each backup is one plain folder by default, so a user can restore by hand without OpenSAK and large databases aren't slowed down by compression. Compression is an opt-in setting (#989, see below).

```
OpenSAK Backups/
  OpenSAK-backup-2026-10-01_1830-auto/
    manifest.json
    databases/
      Default.db
      Denmark.db
    companions/         (the companion database of a database that has one, #1034)
      Denmark.companion.db3
    macro_databases/    (the Lua macros' own opensak.macro_db() files)
      MyMacro.db3
    macros/             (the user's macros folder, #1137)
      MyMacro.lua
      settings/MyMacro.json
    settings/
      opensak.json
      filters/          (filter profiles)
      column_views/     (Column View templates)
      icons/            (the user's own icons)
```

**Folder name:** `OpenSAK-backup-<YYYY-MM-DD_HHMM>-<auto|manual>`, local time. The kind in the name makes rotation visible to the user too. Two backups in the same minute get a `-2` suffix.

**Contents**

| Included | Not included |
| --- | --- |
| Every database in the database list whose file exists, also those outside the database folder | Log files |
| opensak.json, filters/, column_views/, icons/ from the install folder | The Geocaching.com token file and keyring passwords (credentials never go into a backup) |
| The companion database (`<name>.companion.db3`, #1034) of every database included that has one, with its custom fields, trips (#1525) and macro tables | |
| Every macro database (`opensak.macro_db()`, #1034) OpenSAK has opened whose file still exists, and every SQLite file in the macros folder — not in safety sets | |
| The macros folder (#1137): the user's macros, their data files and `settings/`, without unchanged examples and SQLite files — not in safety sets | Example macros as shipped with OpenSAK |
| | bootstrap.json (it only points to the install folder on this machine) |

Databases are written with `snapshot_database()` (#943), so a backup is consistent even for the open database.

**Macro databases:** a macro's own database is `<macro>.db3` next to the macro file, which can be in any folder, so `opensak.macro_db()` records every file it opens in opensak.json under `macros.databases` (resolved paths). Each backup snapshots the recorded files that still exist into `macro_databases/`; a missing file is left out silently (it may be on a drive that isn't connected), and one that can't be copied is left out with a warning in the log — a macro's data never makes the whole backup fail. Restore brings back the ones that were inside the macros folder (see "Macros"); one from elsewhere is copied back by hand, from the set (or the zip) to the path in the manifest.

**Companion databases:** a database's companion (`db/companion.py`) is snapshotted with it into `companions/`, named after the database's file in the set (`databases/Denmark.db` → `companions/Denmark.companion.db3`), and its size counts with its database for progress and free space. One that can't be copied is left out with a warning in the log and named in `BackupResult.skipped_companions`; the database itself is still backed up. Restore puts it next to the restored database, with the same integrity check; if that fails, nothing is restored. The companion keeps the db_uuid of its database, which a restore keeps too.

### Macros

*#1137.* `macros_backup.py` and `macros_restore.py`.

**Backup.** The macros folder (`<install>/macros`) is copied into `macros/` with its own layout, in folder and compressed sets alike (files are added to the zip straight from the macros folder; they are small, so nothing is staged). Left out:

- **Unchanged examples.** A `.lua` file directly in `examples/` whose code (the `source_hash()` that approvals use) is one of the shipped examples, and a data file there identical to the shipped file of the same name. Each release brings its own examples, so a restore can never put an old copy over a newer one. An edited example, and a user's own file in `examples/`, are kept. `settings/examples/` (the user's settings for the examples) is kept too.
- **SQLite files** and their `-wal`/`-shm`/`-journal`: they may be open, so they are snapshotted into `macro_databases/` instead — every one in the macros folder, also one no macro opened through `macro_db()` on this machine.
- **Symbolic links** are neither followed nor copied.

A file that can't be read is left out with a warning in the log and named in `BackupResult.skipped_macro_files`. Safety sets have no macros.

**On exit** the state has a `macros` entry — files, total size, newest mtime and a digest of the file names, over the files a backup would include — only when there are any, so a user without macros sees no change. The folders' own mtimes don't count: SQLite creates and removes its `-wal`/`-journal` next to a macro database every time it is used.

**Restore** ("Also restore macros", on by default for a set that has macros) works on today's macros folder and runs right away, after the databases, on the GUI thread:

1. **Plan.** Each file of `macros/` is *new* (nothing there), *same* (same bytes) or a *conflict*. Each macro database whose path was inside the macros folder the set was made from (`macros.path` in the manifest) maps to the same place in today's folder; it is new or, if a file exists, a conflict (databases aren't compared). One from elsewhere is not restored and is named in the report: a backup set must never be able to write anywhere on the disk. Paths that would end up outside the macros folder (`..`, absolute, `\`) and SQLite files in `macros/` are ignored.
2. **Conflicts** are listed (MacroConflictDialog), nothing ticked; ticked ones are replaced, the rest kept. Cancel cancels the whole restore. A replaced file is kept first as `<name>.<YYYYMMDD-HHMMSS>.bak` next to it, as "Restore example" does; a replaced database is snapshotted to the `.bak` and checkpointed, so no stale `-wal` is applied to the restored file.
3. **Approvals** (#1091, `macros.approvals`): for every macro file that now holds the backup's code — restored, replaced or already the same — the backup's record is taken over with its path moved to today's folder, via `db_access.restore_approvals()`, which writes the store once. It is stored only if the file's code hashes to the record's, and not when the macro already has a record for that code (it may allow more). This happens without "Also restore settings"; the shared folder list, shortcuts and the rest of `macros.*` come back only with the settings.

Restoring macros is refused while a macro runs.

**manifest.json** describes the set and is written last:

```json
{
  "format": 1,
  "kind": "auto",
  "created": "2026-10-01T16:30:12Z",
  "opensak_version": "1.21.0",
  "databases": [
    {"name": "Default", "file": "databases/Default.db",
     "db_uuid": "9f2c…", "schema_version": 24, "size_bytes": 52428800},
    {"name": "Denmark", "file": "databases/Denmark.db",
     "db_uuid": "41aa…", "schema_version": 28, "size_bytes": 10485760,
     "companion": {"file": "companions/Denmark.companion.db3", "size_bytes": 65536}}
  ],
  "macro_databases": [
    {"file": "macro_databases/FindStat.db3",
     "path": "C:\\Users\\me\\Documents\\OpenSAK\\macros\\FindStat.db3", "size_bytes": 81920}
  ],
  "macros": {"dir": "macros", "path": "C:\\Users\\me\\Documents\\OpenSAK\\macros",
             "files": 12, "size_bytes": 40960},
  "settings": true
}
```

`companion` is only present for a database that has one, `macros` only for a set with macro files (only `"dir": "macros"` is accepted). Like `macro_databases`, they were added without changing `format`: older versions ignore keys they don't know, so they still read the set (and restore the database without its companion).

**Never half a backup:** the set is built in a folder ending in `.partial` and renamed only when everything, manifest last, is written. A folder without a manifest is ignored by Restore and cleaned up at the next backup.

**Rotation:** after a successful automatic backup, OpenSAK deletes the oldest `auto` sets beyond the newest N (setting `backup.keep_auto`, default 5, minimum 1). `manual` sets, `pre-migration/` and folders OpenSAK didn't create are never touched.

## Backup flows

There are two ways to start a backup; both write the same kind of set and differ only in `kind` and rotation.

**Manual: File → Back up now…**

A small dialog: the backup folder (with Browse), all databases checked by default with the option to untick some, and a Back up button. Settings are always included. The result is a `manual` set, never rotated away.

**On exit**

Setting `backup.on_exit` = Ask (default) / Always / Never / every X days (#1240), in Settings and remembered from the prompt's "Don't ask again" box (Always or Never).

```mermaid
flowchart TD
    A[Window is closed] --> B{On exit setting?}
    B -- Never --> Z[Window closes]
    B -- "Ask, Always or every X days" --> C{Anything changed?}
    C -- nothing changed --> Z
    C -- yes --> X{"Every X days:<br/>last full backup<br/>X days old?"}
    X -- "not yet" --> Z
    X -- "yes, or another setting" --> D["Ask: back up now?<br/><small>skipped when the setting is Always or every X days</small>"]
    D -- Not now --> Z
    D -- Back up --> E["Back up databases + settings<br/><small>progress per database, Cancel</small>"]
    E -- Cancel --> Z
    E -- done --> F[Rotate: keep the last 5 auto sets]
    F --> Z
```

Never, nothing changed, Not now and Cancel all close the window without a backup; rotation runs only after a completed backup.

**When nothing changed, nobody is asked.** After every successful backup OpenSAK records, per database, the size and modification time of the `.db` and `-wal` files, plus the newest change in filters/ and column_views/ (`backup.last_state` in opensak.json). On exit, if all of these still match, there is nothing new to protect and the window just closes. opensak.json itself is left out of the check: OpenSAK writes the window geometry to it on every exit.

Two details keep this check honest (#959):

- **SQLite rewrites the files on close.** When the last connection closes, SQLite checkpoints the WAL into the `.db` file, so its size and modification time change although the content doesn't, and the next start creates an empty `-wal` with a new modification time. So an empty or missing `-wal` counts as no WAL, and when the window closes with nothing left to back up (nothing changed, or the on-exit backup just finished), OpenSAK closes the database after the event loop ends and records the state once more (`exit_state.finalize_after_close()`, called from app.py). Without this, every exit after a session with changes would ask again at the next exit.
- **A manual backup of some databases** records only those. A database that was left out keeps its earlier recorded state, so a change to it still counts. A database whose file is missing is recorded as it is, since no backup can include it.

OpenSAK also closes itself without a normal close: after an in-app update has replaced the app, after an in-app uninstall, and when the OS session ends. None of these offer a backup (`exit_state.suppress_exit_backup()`). On macOS a logout can't be told apart from Quit, so the prompt may appear then and hold up the logout until it is answered.

Sorting a column or changing the home location now writes to the database (#659), so it counts as a change. That is intended: it is something a restore would bring back.

**Progress and cancel.** A full backup of large databases takes time, so it runs in a worker thread behind a modal progress dialog (per database and in total). Cancel stops at once, removes the `.partial` folder, and closes the app. The window stays open until the backup has finished or been cancelled.

**Before starting** OpenSAK checks free space on the backup folder's disk (total size + 10 %). If it is short, the prompt says so and offers Close anyway or Cancel.

## Restore flow

Restore adds; it never replaces. A restored database is always a new entry in the database list, and settings are only restored when the user asks for it.

**File → Restore from backup…**

1. The dialog lists the sets in the backup folder, newest first: date, auto or manual, OpenSAK version, databases. Browse opens a set anywhere else.
2. The user picks a set, ticks the databases to restore, and optionally ticks "Also restore settings".
3. Each database is checked before anything is added: it must pass `PRAGMA integrity_check`, and its schema must not be newer than this OpenSAK (a backup from a newer version is refused with a clear message).
4. It is copied with `snapshot_database()` into the database folder as `<name> (restored YYYY-MM-DD).db`, with the same display name, and added to the list. It keeps its `db_uuid`: it is the same database at an earlier point in time (#659).
5. OpenSAK offers to switch to the restored database. Because home, columns, sort and last filter profile live inside the file (#659), it opens exactly as it was.

**Filter profiles a restored database needs.** Profiles in the backup that no longer exist are added back; a profile with the same name is left as it is today. This also happens without "Also restore settings", so a restored database finds its last filter profile.

**Also restore settings** (opt-in, with a confirmation):

- First, the current settings are saved as a settings-only `safety` set, so this step can be undone.
- filters/, column_views/ and icons/ are replaced by the backup's copies.
- opensak.json is restored except for the keys that describe this machine or the present: the database list and active database, install, database and backup folders, and the `backup.*` state. Otherwise the restored database entries would vanish again.
- The restored settings are applied at the next start (no automatic restart; see the #987 note at the top).

## Edge cases and risks

| Case | Handling |
| --- | --- |
| Very large databases (29 GB seen in GSAK) | Progress per database and Cancel; free-space check first; "Don't ask again" lets heavy users switch to manual backups |
| OS shutdown or logout while OpenSAK is open | No prompt and no backup: there is no time to finish one. Only a normal window close asks |
| Backup folder on a drive that isn't connected | The prompt says the folder is unavailable and offers Choose another folder or Close without backup |
| Backup folder is the database or install folder itself, or inside `filters/`, `column_views/`, `icons/` or OpenSAK's working folders | Refused: the set would sit among (or copy) the files it backs up |
| Backup folder elsewhere inside the database or install folder | Allowed after a warning (Use this folder / Choose another, once per folder): kept by a normal uninstall, deleted only by "remove all data", whose confirmation then names it (#1032) |
| Restoring the same set twice | The second copy gets a `-2` suffix in its file and display name |
| Restoring a backup from an older OpenSAK | Allowed; the database is migrated when opened, and #549 keeps a pre-migration copy of the restored file |
| Restoring a backup from a newer OpenSAK | Refused for databases whose schema is newer; the message names the version needed |
| A database file in the list is missing | Skipped and named in the result; the backup still completes |
| Windows file locks and antivirus (#540) | Snapshots read through SQLite, never by copying the open file; recommend excluding the backup folder from real-time scanning as for the database folder |
| Microsoft Store (MSIX) install | Documents is outside the package, so backups are never virtualized or removed with the app (#820) |

## Sub-issues and order of work

Seven sub-issues under #942, each its own commit and test run, in this order. 1–4 are the 1.21.0 target; 5–7 can follow in 1.21 if time allows, or in 1.22.

1. **Backup core** — `opensak/backup/backupset.py`: write a set (folder layout, `.partial`, settings copy, manifest last), list and read sets, rotation; `backup.dir` setting with the Documents default. No UI. Builds on #943 and #659.
2. **Manual backup** — File → Back up now…: folder, database selection, worker thread with progress and Cancel. Depends on 1.
3. **Restore databases** — File → Restore from backup…: list sets, validate, restore as new with the same `db_uuid`, add missing filter profiles, offer to switch. Depends on 1.
4. **On-exit prompt** — `backup.on_exit` (Ask / Always / Never), "Don't ask again", change detection, folder choice on first use, closeEvent integration. Depends on 1 and the worker from 2.
5. **Backup folder in setup** — Welcome Wizard page and Settings → Advanced row, with the other-disk advice. Depends on 1; touches Roadmap #4 (Welcome Wizard).
6. **Restore settings** — the opt-in part of restore: safety set, replace folders, merge opensak.json, applied at the next start (#987). Depends on 3.
7. **Pre-migration backups in the backup folder** — move #549's copies to `<backup folder>/pre-migration/` when a folder is set. Depends on 1.

Each sub-issue updates `docs/` and the User Guide as it lands; `docs/Uninstalling-OpenSAK.md` should say that backups in Documents are kept after an uninstall.

## Out of scope for now

- Scheduled backups while OpenSAK is running (daily, weekly). They fit naturally with the headless CLI import (#937) once that lands.
- Cloud or network targets beyond pointing the backup folder at a synced folder.
- A restore that replaces a database in place. Ruled out in #659: restore always adds.
- Cleaning up the legacy per-database keys in opensak.json (#659), once 1.20 no longer matters.
