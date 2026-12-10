"""
src/opensak/importer/gpx_import_settings.py — named, saveable settings for
the GPX / PQ zip import dialog.

Stored like the file export settings (see
opensak.export.file_export_settings), as JSON files in
<app data>/import_settings/, with the settings of the most recent import
kept as "… last used". from_dict() falls back to the default for every
missing or invalid key, so older settings keep loading when options are
added.

The options of an import (GpxImportOptions, #1415) are part of the
settings; they are the options of GSAK's Load GPX dialog that OpenSAK has.

Also the parts of an import the dialog, the command line and
opensak.import_gpx() in Lua macros share: which files a settings' folders
and files cover, the steps before the files are imported, and importing
one GPX / zip file.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from opensak.export.file_export_settings import FileExportProfile

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from opensak.importer import ImportResult

# File types a folder entry imports.
FOLDER_IMPORT_SUFFIXES = (".gpx", ".zip")

# #1415: the fields the lookup after an import can fill (same order as
# opensak.geo.reverse_geocode.LOCATION_FIELDS, which is not imported here to
# keep this module light).
LOCATION_FIELDS = ("country", "state", "county")

# #1415: GSAK's "Database update options" — "always": add new caches and
# update existing ones (what an import always did); "newer": update a cache
# only when the file is newer than its last import; "existing": update
# existing caches, add none; "add": add new caches, update none.
UPDATE_MODES = ("always", "newer", "existing", "add")

# #1415: GSAK's "Found status update" — "found_only": a cache the file marks
# as found by me is set to found, nothing is ever set to not found (what an
# import always did); "always": a cache already in the database that the
# file does not mark as found is set to not found as well; "never": caches
# already in the database keep their found status and date.
FOUND_STATUS_MODES = ("found_only", "always", "never")

# #1415: GSAK's "Additional waypoints" — "child": the waypoints in the file
# (inline or in the -wpts.gpx companion) replace the cache's waypoints from
# earlier files (what an import always did); "exclude": they are not
# imported, and a cache already in the database keeps the waypoints it has.
# GSAK's third choice, as normal waypoints (own cache rows), needs cache
# types OpenSAK doesn't have yet (#684).
WAYPOINT_MODES = ("child", "exclude")

# #1415: GSAK's "Found symbol" — the <sym> of a waypoint that marks the cache
# as found by me; Pocket Queries of geocaching.com use this one.
FOUND_SYMBOL = "Geocache Found"

# #1415: GSAK's "Lock fields" — the fields an import can be told never to
# change on a cache already in the database. A name can stand for several
# columns (opensak.importer.LOCKED_FIELD_COLUMNS); "attributes" and
# "trackables" are the cache's lists, which are then neither deleted nor
# rebuilt.
LOCKABLE_FIELDS = (
    "name", "cache_type", "container", "coordinates", "difficulty", "terrain",
    "placed_by", "owner", "hidden_date", "status",
    "country", "state", "county",
    "descriptions", "hint", "attributes", "trackables",
)


@dataclass
class GpxImportOptions:
    """What an import does besides importing the files (#1415), as in
    GSAK's Load GPX dialog. The defaults are what an import did before
    there were options."""

    # Set the user flag of every cache in the files, new and updated ones.
    # Flags already set stay set.
    set_user_flag: bool = False
    # With set_user_flag only: a cache already in the database only gets
    # the user flag; its data (and its waypoints) are not updated. New
    # caches are added as usual.
    user_flag_only_matched: bool = False
    # With set_user_flag only: clear the user flag of every cache in the
    # database before the files are imported.
    clear_user_flags: bool = False
    # #520: move the files imported without errors (and their waypoints
    # files) to the trash when the import is finished. Never a permanent
    # delete: a file that can't go to the trash is kept. Lua macros don't
    # take it from a saved setting, only from their own options.
    delete_files: bool = False
    # #1415: which of country / state / county are looked up from the
    # coordinates of the imported caches afterwards (none = no lookup), and
    # whether only empty fields are filled ("nil" / "none" count as empty)
    # or the chosen ones always replace the file's values. The defaults are
    # what an import did before: all three, only empty ones.
    location_fields: tuple[str, ...] = LOCATION_FIELDS
    location_only_empty: bool = True
    # #1415: which caches the import adds or updates, see UPDATE_MODES.
    update_mode: str = "always"
    # #1415, GSAK's "Lock fields": the LOCKABLE_FIELDS an import leaves as
    # they are on caches already in the database (new caches get them all
    # from the file). A locked country / state / county is not looked up
    # for them either.
    locked_fields: tuple[str, ...] = ()
    # #1415: how the found status is updated, see FOUND_STATUS_MODES.
    found_status: str = "found_only"
    # #1415: what happens to the additional waypoints, see WAYPOINT_MODES.
    additional_waypoints: str = "child"
    # #1415, GSAK's "Show summary": off = the import dialog closes by itself
    # after an import without errors or warnings, and a Lua macro running
    # the setting prints nothing (unless its options table sets `quiet`).
    show_summary: bool = True
    # #1415, GSAK's "Clear database before loading": delete every cache of
    # the target database before the first file. Destructive, so: the
    # dialog always asks first and never restores it from "last used"
    # (GpxImportProfile.save_last_used); Lua macros only take it from their
    # own options, never from a saved setting.
    clear_database: bool = False
    # #1415, GSAK's "Post load macro": the path of a Lua macro the import
    # dialog runs (as from the macro toolbar) when it closes after an
    # import into the open database ("" = none). Not run by Lua macros or
    # the command line (`opensak run` can follow `opensak import gpx`).
    post_macro: str = ""
    # #1415, GSAK's "Decode HTML entities": decode the HTML entities some
    # sources leave in the name, placed by and owner (&amp;, &#39;, …).
    # Off by default: an import never did it.
    decode_html: bool = False
    # #1415, GSAK's "Found symbol": the <sym> that marks a cache as found by
    # me (case ignored). Empty or missing = FOUND_SYMBOL.
    found_symbol: str = FOUND_SYMBOL
    # #1415, GSAK's "Update symbol": off = a cache already in the database
    # keeps its stored symbol (#1140); new caches get the file's.
    update_symbol: bool = True
    # #1415, GSAK's "Keep current cache focus": after the import, the main
    # window selects the cache that was selected before (if it is still in
    # the list). Only the import dialog uses it.
    keep_focus: bool = False

    @property
    def flag_only_matched(self) -> bool:
        """user_flag_only_matched, in effect only with set_user_flag."""
        return self.set_user_flag and self.user_flag_only_matched

    @property
    def clear_flags_first(self) -> bool:
        """clear_user_flags, in effect only with set_user_flag."""
        return self.set_user_flag and self.clear_user_flags

    @property
    def has_steps_before(self) -> bool:
        """before_import() has something to do."""
        return self.clear_flags_first or self.clear_database

    def to_dict(self) -> dict:
        return {
            "set_user_flag": self.set_user_flag,
            "user_flag_only_matched": self.user_flag_only_matched,
            "clear_user_flags": self.clear_user_flags,
            "delete_files": self.delete_files,
            "location_fields": list(self.location_fields),
            "location_only_empty": self.location_only_empty,
            "update_mode": self.update_mode,
            "locked_fields": list(self.locked_fields),
            "found_status": self.found_status,
            "additional_waypoints": self.additional_waypoints,
            "show_summary": self.show_summary,
            "clear_database": self.clear_database,
            "post_macro": self.post_macro,
            "decode_html": self.decode_html,
            "found_symbol": self.found_symbol,
            "update_symbol": self.update_symbol,
            "keep_focus": self.keep_focus,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "GpxImportOptions":
        """The options in *data* (a settings dict); the default for every
        missing or invalid one."""
        defaults = cls()

        def _flag(key: str) -> bool:
            value = data.get(key)
            return value if isinstance(value, bool) else getattr(defaults, key)

        return cls(
            set_user_flag=_flag("set_user_flag"),
            user_flag_only_matched=_flag("user_flag_only_matched"),
            clear_user_flags=_flag("clear_user_flags"),
            delete_files=_flag("delete_files"),
            location_fields=cls._location_fields(data.get("location_fields")),
            location_only_empty=_flag("location_only_empty"),
            update_mode=cls._update_mode(data.get("update_mode")),
            locked_fields=cls._locked_fields(data.get("locked_fields")),
            found_status=cls._found_status(data.get("found_status")),
            additional_waypoints=cls._waypoint_mode(data.get("additional_waypoints")),
            show_summary=_flag("show_summary"),
            clear_database=_flag("clear_database"),
            post_macro=data["post_macro"] if isinstance(data.get("post_macro"), str) else "",
            decode_html=_flag("decode_html"),
            found_symbol=cls._found_symbol(data.get("found_symbol")),
            update_symbol=_flag("update_symbol"),
            keep_focus=_flag("keep_focus"),
        )

    @staticmethod
    def _found_symbol(value) -> str:
        """The saved found symbol, stripped; FOUND_SYMBOL when missing,
        empty or not a string."""
        if isinstance(value, str) and value.strip():
            return value.strip()
        return FOUND_SYMBOL

    @property
    def exclude_waypoints(self) -> bool:
        """The additional waypoints are not imported."""
        return self.additional_waypoints == "exclude"

    @staticmethod
    def _waypoint_mode(value) -> str:
        """The saved waypoint mode; "child" when missing or unknown."""
        return value if isinstance(value, str) and value in WAYPOINT_MODES else "child"

    @staticmethod
    def _found_status(value) -> str:
        """The saved found status mode; "found_only" when missing or unknown."""
        return (value if isinstance(value, str) and value in FOUND_STATUS_MODES
                else "found_only")

    @staticmethod
    def _locked_fields(value) -> tuple[str, ...]:
        """The saved locked fields in their fixed order, unknown names left
        out; none when the key is missing or not a list."""
        if not isinstance(value, list):
            return ()
        return tuple(f for f in LOCKABLE_FIELDS if f in value)

    def locked_location_fields(self) -> frozenset[str]:
        """The locked fields the location lookup must leave alone on caches
        that were already in the database."""
        return frozenset(self.locked_fields) & frozenset(LOCATION_FIELDS)

    @staticmethod
    def _update_mode(value) -> str:
        """The saved update mode; "always" when missing or unknown."""
        return value if isinstance(value, str) and value in UPDATE_MODES else "always"

    @staticmethod
    def _location_fields(value) -> tuple[str, ...]:
        """The saved location fields in their fixed order; the default
        (all three) when the key is missing or not a list."""
        if not isinstance(value, list):
            return LOCATION_FIELDS
        return tuple(f for f in LOCATION_FIELDS if f in value)


@dataclass
class GpxImportSettings:
    """All options of the GPX import dialog."""

    database: str = ""        # path of the target database ("" = active one)
    files: list[str] = field(default_factory=list)   # files to import
    # Folders to import every GPX / zip file of (not subfolders); the files
    # are looked up at each import, so new ones are picked up.
    folders: list[str] = field(default_factory=list)
    # Saved next to the keys above, not nested, so they stay readable.
    options: GpxImportOptions = field(default_factory=GpxImportOptions)

    def to_dict(self) -> dict:
        return {
            "database": self.database,
            "files": list(self.files),
            "folders": list(self.folders),
            **self.options.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "GpxImportSettings":
        defaults = cls()
        database = data.get("database", defaults.database)
        if not isinstance(database, str):
            database = defaults.database
        return cls(
            database=database,
            files=cls._str_list(data.get("files")),
            folders=cls._str_list(data.get("folders")),
            options=GpxImportOptions.from_dict(data),
        )

    @staticmethod
    def _str_list(value) -> list[str]:
        """The non-empty strings of a saved list ([] for anything else)."""
        if not isinstance(value, list):
            return []
        return [v for v in value if isinstance(v, str) and v]


class GpxImportProfile(FileExportProfile):
    """A named GpxImportSettings, saved as JSON."""

    settings_class = GpxImportSettings
    dir_name = "import_settings"

    @classmethod
    def save_last_used(cls, settings, profiles_dir: Optional[Path] = None) -> None:
        """#1415: "Clear database before loading" is never remembered as
        last used, so the dialog doesn't open with it checked."""
        if settings.options.clear_database:
            settings = replace(settings, options=replace(settings.options,
                                                         clear_database=False))
        super().save_last_used(settings, profiles_dir)


def folder_import_files(folder: Path) -> list[Path]:
    """Return the files a folder entry imports: every GPX / zip file
    directly in *folder* (not in subfolders), sorted by name. Companion
    waypoint files are left out when a main cache GPX is there — the
    import picks them up next to that file.
    """
    from opensak.importer import _is_companion_gpx

    try:
        files = sorted(
            f for f in folder.iterdir()
            if f.is_file() and f.suffix.lower() in FOLDER_IMPORT_SUFFIXES
        )
    except OSError:
        return []
    gpx = [f for f in files if f.suffix.lower() == ".gpx"]
    companions = {f for f in gpx if _is_companion_gpx(f)}
    if companions and any(f not in companions for f in gpx):
        files = [f for f in files if f not in companions]
    return files


def companion_wpts(gpx_path: Path) -> Optional[Path]:
    """The waypoints file next to *gpx_path*, found by its content, not by
    a file name convention; None if there is none."""
    from opensak.importer import _is_companion_gpx

    try:
        return next(
            (
                f for f in sorted(gpx_path.parent.glob("*.gpx"))
                if f != gpx_path and _is_companion_gpx(f)
            ),
            None,
        )
    except Exception:
        return None


@dataclass
class BeforeImport:
    """What before_import() did."""

    caches_deleted: int = 0   # "Clear database before loading"
    flags_cleared: int = 0    # "Clear all user flags first"


def before_import(session: "Session", options: Optional[GpxImportOptions]) -> BeforeImport:
    """The steps of an import before its first file, on the database of
    *session*: once per import, not per file. Delete every cache ("Clear
    database before loading"), then clear the user flags ("Clear all user
    flags first")."""
    done = BeforeImport()
    if options is None:
        return done
    if options.clear_database:
        from opensak.importer import clear_all_caches
        done.caches_deleted = clear_all_caches(session)
    if options.clear_flags_first:
        from opensak.importer import clear_user_flags
        done.flags_cleared = clear_user_flags(session)
    return done


def files_to_trash(
    done: "list[tuple[Path, ImportResult | None]]",
) -> list[Path]:
    """#520: the files "Delete files when finished" moves to the trash,
    for the files of one import as (path, result; None = it failed).

    A file goes when it was imported completely and without errors, with
    the waypoints file imported with it. A file that imported nothing and
    only gave warnings (#648) stays, and so does every file a failed one
    used: a waypoints file shared by two GPX files goes only when both
    went well. Folders are never moved, only the files in them.
    """
    wanted: list[Path] = []
    keep: set[Path] = set()
    for path, result in done:
        files = [path]
        if path.suffix.lower() == ".gpx":
            wpts = companion_wpts(path)
            if wpts is not None:
                files.append(wpts)
        good = (
            result is not None and not result.errors and not result.cancelled
            and not (result.warnings and not (
                result.created or result.updated or result.flag_only or result.waypoints))
        )
        if good:
            wanted += [f for f in files if f not in wanted]
        else:
            keep.update(files)
    return [f for f in wanted if f not in keep]


def move_to_trash(paths: list[Path]) -> tuple[list[Path], list[str]]:
    """#520: move *paths* to the trash (recycle bin), each on its own.
    Returns (the files moved, an error message per file that was kept).
    A file that can't go to the trash is never deleted for good."""
    try:
        from send2trash import send2trash
    except Exception as exc:     # not installed / no trash on this system
        return [], [f"{p.name}: {exc}" for p in paths]
    moved: list[Path] = []
    errors: list[str] = []
    for path in paths:
        if not path.exists():
            continue
        try:
            send2trash(str(path))
        except Exception as exc:
            errors.append(f"{path.name}: {exc}")
        else:
            moved.append(path)
    return moved, errors


def import_file(
    path: Path,
    session: "Session | None" = None,
    progress_cb: Optional[Callable[[int], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
    options: Optional[GpxImportOptions] = None,
) -> "ImportResult":
    """Import one GPX file (with its companion waypoints file) or PQ zip
    into the database of *session* (default: the active one). Raises
    ValueError for another file type. *should_cancel* and *options*: see
    import_gpx(); run before_import() first, once per import."""
    from opensak.importer import import_gpx, import_zip
    from opensak.utils.utils import ImportType, get_import_type

    if get_import_type(path) == ImportType.GPX:
        return import_gpx(path, session, wpts_path=companion_wpts(path),
                          progress_cb=progress_cb, should_cancel=should_cancel,
                          options=options)
    return import_zip(path, session, progress_cb=progress_cb, should_cancel=should_cancel,
                      options=options)
