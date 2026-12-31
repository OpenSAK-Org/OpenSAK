"""
src/opensak/gui/settings.py — Application settings.

Fra 1.14.0 (issue #209): al state gemmes i opensak.json via settings_store
i stedet for QSettings. API'et er identisk med det gamle for at undgå
ændringer i alle de steder der kalder get_settings().
"""

from __future__ import annotations
import json
import base64
from pathlib import Path
from typing import Any
from opensak.utils.types import CoordFormat, DateFormat, TextSize
from opensak.settings_store import get_store

# Issue #1087: map clustering radius choices (pixels) and cache label
# modes, offered on Settings → Map. Clustering itself is switched on/off
# with the button on the map (map_clustering).
MAP_CLUSTER_RADII: tuple[int, ...] = (10, 20, 40, 50, 80, 100)
MAP_CLUSTER_RADIUS_DEFAULT = 40
MAP_LABEL_MODES: tuple[str, ...] = ("off", "name", "gc_code")

# Issue #674: what the split screen under the cache list shows. "tabs" is the
# detail panel next to the map; the others follow GSAK's split-screen formats.
SPLIT_TABS = "tabs"
SPLIT_FULL = "full"
SPLIT_MAP = "map"
SPLIT_DESCRIPTION = "description"
SPLIT_LOGS = "logs"
SPLIT_LOGS_SHORT = "logs_short"
SPLIT_WAYPOINTS = "waypoints"
SPLIT_LIST = "list"  # nothing: the cache list has the whole window
SPLIT_FORMATS: tuple[str, ...] = (
    SPLIT_TABS, SPLIT_FULL, SPLIT_MAP, SPLIT_DESCRIPTION,
    SPLIT_LOGS, SPLIT_LOGS_SHORT, SPLIT_WAYPOINTS, SPLIT_LIST,
)

# Issue #1443: icon sets for cache type icons, chosen on Settings → General.
# "official" uses Geocaching.com's own icons (used with permission, see
# opensak.legal); "classic" uses OpenSAK's own icons, which the user can
# replace with files in the custom icons folder (#519).
ICON_SET_OFFICIAL = "official"
ICON_SET_CLASSIC = "classic"
ICON_SETS: tuple[str, ...] = (ICON_SET_OFFICIAL, ICON_SET_CLASSIC)


def default_icon_set(icons_dir: Path | None) -> str:
    """
    Issue #1443: the icon set used until the user picks one.

    "official" — unless the user already has their own cache type SVGs in
    the custom icons folder *icons_dir* (#519). Those replace OpenSAK
    classic icons only, so such a user keeps classic and their icons don't
    silently disappear after an update. *icons_dir* None (folder unknown)
    means official.
    """
    if icons_dir is not None:
        try:
            if any((icons_dir / "cache_types").glob("*.svg")):
                return ICON_SET_CLASSIC
        except OSError:
            pass
    return ICON_SET_OFFICIAL


# ── Hjemmepunkt dataklasse ────────────────────────────────────────────────────

class HomePoint:
    """Et navngivet hjemmepunkt."""

    def __init__(self, name: str, lat: float, lon: float):
        self.name = name
        self.lat  = lat
        self.lon  = lon

    def to_dict(self) -> dict:
        return {"name": self.name, "lat": self.lat, "lon": self.lon}

    @staticmethod
    def from_dict(d: dict) -> "HomePoint":
        return HomePoint(d["name"], float(d["lat"]), float(d["lon"]))

    def __repr__(self) -> str:
        return f"HomePoint({self.name!r}, {self.lat}, {self.lon})"


def sort_home_points(points: list[HomePoint]) -> list[HomePoint]:
    """Order for the centre-point drop-downs: ★ Home first, then A–Z,
    ignoring case and accents ("Zürich" sorts as "Zurich")."""
    import unicodedata

    def key(p: HomePoint) -> tuple[str, str]:
        plain = "".join(c for c in unicodedata.normalize("NFKD", p.name)
                        if not unicodedata.combining(c))
        return plain.casefold(), p.name

    home = [p for p in points if p.name == "★ Home"]
    return home + sorted((p for p in points if p.name != "★ Home"), key=key)


class AppSettings:
    """
    Typed getters/setters over settings_store.

    Drop-in erstatning for den gamle QSettings-baserede version.
    Bruger prik-separerede nøgler: "user.gc_username", "display.theme" osv.
    """

    # ── Per-database nøgle-prefix ─────────────────────────────────────────────

    def _db_key(self, key: str) -> str:
        """
        The pre-#659 opensak.json key for a per-database setting. Still used
        as the fallback when no database is bound (see db_settings), and to
        import the old value into the database the first time it's opened.
        """
        try:
            from opensak.db.manager import get_db_manager
            manager = get_db_manager()
            if manager.active:
                from opensak.db.db_settings import legacy_db_key
                return legacy_db_key(manager.active.path, key)
        except Exception:
            pass
        return f"db.default.{key}"

    def _db_get(self, key: str) -> Any:
        """Per-database setting — stored inside the database file (#659)."""
        from opensak.db import db_settings
        return db_settings.get_value(key, self._db_key(key))

    def _db_set(self, key: str, value: Any) -> None:
        from opensak.db import db_settings
        db_settings.set_value(key, self._db_key(key), value)

    # ── Home location (per database) ──────────────────────────────────────────

    @staticmethod
    def _home_coord(per_db: Any, global_key: str, default: float) -> float:
        """Per-database home coordinate, else the global one, else *default*."""
        if per_db is not None and per_db != "":
            try:
                return float(per_db)
            except (TypeError, ValueError):
                pass
        try:
            return float(get_store().get(global_key, default))
        except (TypeError, ValueError):
            return default

    @property
    def home_lat(self) -> float:
        return self._home_coord(self._db_get("home_lat"), "location.home_lat", 55.6761)

    @home_lat.setter
    def home_lat(self, value: float) -> None:
        self._db_set("home_lat", value)
        get_store().set("location.home_lat", value)  # default for new databases

    @property
    def home_lon(self) -> float:
        return self._home_coord(self._db_get("home_lon"), "location.home_lon", 12.5683)

    @home_lon.setter
    def home_lon(self, value: float) -> None:
        self._db_set("home_lon", value)
        get_store().set("location.home_lon", value)  # default for new databases

    def home_for_db_file(self, path) -> tuple[float, float]:
        """
        (home_lat, home_lon) of the database file at *path* — what the two
        properties above return once that database is the active one. For
        work on a database that isn't active (yet), e.g. GsakImportWorker.
        """
        from opensak.db import db_settings
        return (
            self._home_coord(db_settings.peek_value(path, "home_lat"),
                             "location.home_lat", 55.6761),
            self._home_coord(db_settings.peek_value(path, "home_lon"),
                             "location.home_lon", 12.5683),
        )

    # ── Globale hjemmepunkter (liste) ─────────────────────────────────────────

    @property
    def home_points(self) -> list[HomePoint]:
        """Global liste — ★ Home øverst, derefter User Locations."""
        raw = get_store().get("homepoints.list")
        user_points: list[HomePoint] = []
        if raw:
            try:
                data = json.loads(raw) if isinstance(raw, str) else raw
                user_points = [HomePoint.from_dict(d) for d in data
                               if d.get("name") != "★ Home"]
            except Exception:
                pass
        home = self.get_gc_home_point()
        return ([home] + user_points) if home else user_points

    @home_points.setter
    def home_points(self, points: list[HomePoint]) -> None:
        filtered = [p for p in points if p.name != "★ Home"]
        get_store().set("homepoints.list", [p.to_dict() for p in filtered])

    @property
    def active_home_name(self) -> str:
        """Navn på det aktive hjemmepunkt (per database, med global fallback)."""
        s = get_store()
        per_db = self._db_get("active_home_name")
        if per_db is not None:
            return str(per_db)
        return str(s.get("homepoints.active_name", ""))

    @active_home_name.setter
    def active_home_name(self, value: str) -> None:
        self._db_set("active_home_name", value)
        get_store().set("homepoints.active_name", value)

    def set_active_home(self, point: HomePoint) -> None:
        """Sæt aktivt hjemmepunkt."""
        self.active_home_name = point.name
        self.home_lat = point.lat
        self.home_lon = point.lon

    def get_active_home(self) -> HomePoint | None:
        """Returner det aktive hjemmepunkt fra listen, eller None."""
        name = self.active_home_name
        for p in self.home_points:
            if p.name == name:
                return p
        return None

    def add_or_update_home_point(self, point: HomePoint) -> None:
        """Tilføj nyt hjemmepunkt eller opdatér eksisterende med samme navn."""
        points = self.home_points
        for i, p in enumerate(points):
            if p.name == point.name:
                points[i] = point
                self.home_points = points
                return
        points.append(point)
        self.home_points = points

    def remove_home_point(self, name: str) -> None:
        """Fjern hjemmepunkt med det givne navn."""
        self.home_points = [p for p in self.home_points if p.name != name]
        if self.active_home_name == name:
            self.active_home_name = ""

    # ── Geocaching brugernavn ─────────────────────────────────────────────────

    @property
    def gc_username(self) -> str:
        return str(get_store().get("user.gc_username", ""))

    @gc_username.setter
    def gc_username(self, value: str) -> None:
        get_store().set("user.gc_username", value.strip())

    @property
    def gc_finder_id(self) -> str:
        return str(get_store().get("user.gc_finder_id", ""))

    @gc_finder_id.setter
    def gc_finder_id(self, value: str) -> None:
        get_store().set("user.gc_finder_id", str(value).strip())

    @property
    def gc_home_location(self) -> str:
        return str(get_store().get("user.gc_home_location", ""))

    @gc_home_location.setter
    def gc_home_location(self, value: str) -> None:
        get_store().set("user.gc_home_location", value.strip())

    def get_gc_home_point(self) -> "HomePoint | None":
        """Parse gc_home_location til HomePoint, eller None."""
        raw = self.gc_home_location
        if not raw:
            return None
        try:
            from opensak.coords import parse_coords
            coord = parse_coords(raw)
            if coord is None:
                return None
            lat, lon = coord
            return HomePoint("★ Home", lat, lon)
        except Exception:
            return None

    # ── PQ Email (issue #443) — v1: plain IMAP only, no OAuth ────────────────
    # Kodeordet gemmes IKKE her — kun host/port/SSL/brugernavn. Selve
    # kodeordet ligger i OS keyring, se opensak.email.credentials,
    # opslået via pq_email_username.

    @property
    def pq_email_host(self) -> str:
        return str(get_store().get("pq_email.host", ""))

    @pq_email_host.setter
    def pq_email_host(self, value: str) -> None:
        get_store().set("pq_email.host", value.strip())

    @property
    def pq_email_port(self) -> int:
        return int(get_store().get("pq_email.port", 993))

    @pq_email_port.setter
    def pq_email_port(self, value: int) -> None:
        get_store().set("pq_email.port", int(value))

    @property
    def pq_email_use_ssl(self) -> bool:
        return bool(get_store().get("pq_email.use_ssl", True))

    @pq_email_use_ssl.setter
    def pq_email_use_ssl(self, value: bool) -> None:
        get_store().set("pq_email.use_ssl", bool(value))

    @property
    def pq_email_username(self) -> str:
        return str(get_store().get("pq_email.username", ""))

    @pq_email_username.setter
    def pq_email_username(self, value: str) -> None:
        get_store().set("pq_email.username", value.strip())

    @property
    def pq_email_delete_after_import(self) -> bool:
        return bool(get_store().get("pq_email.delete_after_import", False))

    @pq_email_delete_after_import.setter
    def pq_email_delete_after_import(self, value: bool) -> None:
        get_store().set("pq_email.delete_after_import", bool(value))

    @property
    def pq_email_only_unseen(self) -> bool:
        return bool(get_store().get("pq_email.only_unseen", True))

    @pq_email_only_unseen.setter
    def pq_email_only_unseen(self, value: bool) -> None:
        get_store().set("pq_email.only_unseen", bool(value))

    # ── Theme / appearance ────────────────────────────────────────────────────

    @property
    def theme(self) -> str:
        return str(get_store().get("display.theme", "auto"))

    @theme.setter
    def theme(self, value: str) -> None:
        get_store().set("display.theme", value)

    @property
    def icon_set(self) -> str:
        """Issue #1443: one of ICON_SETS. Unset → default_icon_set()."""
        val = get_store().get("display.icon_set")
        if val in ICON_SETS:
            return val
        try:
            from opensak.config import get_icons_dir
            icons_dir: Path | None = get_icons_dir()
        except Exception:
            icons_dir = None
        return default_icon_set(icons_dir)

    @icon_set.setter
    def icon_set(self, value: str) -> None:
        get_store().set("display.icon_set",
                        value if value in ICON_SETS else ICON_SET_OFFICIAL)

    # ── Units ─────────────────────────────────────────────────────────────────

    @property
    def distance_method(self) -> str:
        """Distance calculation method — 'haversine' (default) or 'vincenty'.

        Haversine matches Groundspeak's behaviour; Vincenty WGS84 is more
        accurate (~0.3 % improvement for long distances).
        """
        val = get_store().get("computation.distance_method", "haversine")
        return val if val in ("haversine", "vincenty") else "haversine"

    @distance_method.setter
    def distance_method(self, value: str) -> None:
        get_store().set("computation.distance_method", value)

    # ── Sidst beregnede center for distance/bearing (per database) ────────────
    # Bruges af recalculate_distances()/distances_up_to_date() (issue #579) til
    # at afgøre om en fuld genberegning kan springes over ved opstart. Gemmes
    # per database (samme mønster som home_lat/home_lon), da forskellige
    # databaser kan være sidst genberegnet mod forskellige centre.

    @property
    def dist_calc_lat(self) -> float | None:
        val = self._db_get("dist_calc_lat")
        if val is None or val == "":
            return None
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    @dist_calc_lat.setter
    def dist_calc_lat(self, value: float) -> None:
        self._db_set("dist_calc_lat", value)

    @property
    def dist_calc_lon(self) -> float | None:
        val = self._db_get("dist_calc_lon")
        if val is None or val == "":
            return None
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    @dist_calc_lon.setter
    def dist_calc_lon(self, value: float) -> None:
        self._db_set("dist_calc_lon", value)

    @property
    def dist_calc_method(self) -> str | None:
        val = self._db_get("dist_calc_method")
        return val if val in ("haversine", "vincenty") else None

    @dist_calc_method.setter
    def dist_calc_method(self, value: str) -> None:
        self._db_set("dist_calc_method", value)

    @property
    def use_miles(self) -> bool:
        val = get_store().get("display.use_miles", False)
        if isinstance(val, bool):
            return val
        return str(val).lower() in ("true", "1", "yes")

    @use_miles.setter
    def use_miles(self, value: bool) -> None:
        get_store().set("display.use_miles", bool(value))

    # ── Kort ──────────────────────────────────────────────────────────────────

    @property
    def map_enabled(self) -> bool:
        """Issue #638: skip building/loading the map's marker data on every
        refresh when disabled — map load is the single largest remaining
        cost in "show me my caches" on a large database (see #627's
        benchmarks). Defaults to True (opt-out, not opt-in) so this is a
        zero-behavior-change default for anyone who never touches it.
        Global (not per-database), matching use_miles above.
        """
        val = get_store().get("display.map_enabled", True)
        if isinstance(val, bool):
            return val
        return str(val).lower() in ("true", "1", "yes")

    @map_enabled.setter
    def map_enabled(self, value: bool) -> None:
        get_store().set("display.map_enabled", bool(value))

    @property
    def map_max_caches(self) -> int:
        """Issue #639: cap the map to the nearest N caches from the active
        home coordinate, rather than every filtered result. 0 means
        unlimited (map behaves exactly as before #639). Default 2000 —
        benchmarked (#639): with the SQL LIMIT push-down active, this costs
        ~0.3-0.4s even on a 100,000+ cache database, generous enough to
        feel comprehensive for typical local-area use, and Leaflet
        clustering handles crowding at that count without trouble. Global
        (not per-database), matching map_enabled above.
        """
        val = get_store().get("display.map_max_caches", 2000)
        try:
            return max(0, int(val))
        except (TypeError, ValueError):
            return 2000

    @map_max_caches.setter
    def map_max_caches(self, value: int) -> None:
        get_store().set("display.map_max_caches", max(0, int(value)))

    @property
    def map_tile_cache_mb(self) -> int:
        """#1111: size cap (MB) of the map's on-disk tile cache, so viewed
        map areas still show offline (see gui/map_profile.py). 0 turns the
        disk cache off (memory only, as before #1111). Read when the map
        profile is created, so a change takes effect after a restart.
        Global (not per-database), matching map_enabled above.
        """
        val = get_store().get("display.map_tile_cache_mb", 200)
        try:
            return max(0, int(val))
        except (TypeError, ValueError):
            return 200

    @map_tile_cache_mb.setter
    def map_tile_cache_mb(self, value: int) -> None:
        get_store().set("display.map_tile_cache_mb", max(0, int(value)))

    @property
    def map_base_layers(self) -> list[str]:
        """#747: ids of the base maps switched on in Settings → Map (see
        gui/map_layers.py). Unknown ids (a layer removed in a later
        version) are dropped. Global, like map_enabled."""
        from opensak.gui.map_layers import DEFAULT_ENABLED, get_layer
        val = get_store().get("display.map_base_layers", None)
        if not isinstance(val, list):
            return list(DEFAULT_ENABLED)
        return [v for v in val if isinstance(v, str) and get_layer(v) is not None]

    @map_base_layers.setter
    def map_base_layers(self, value: list[str]) -> None:
        get_store().set("display.map_base_layers", [str(v) for v in value])

    @property
    def map_base_layer(self) -> str:
        """#747: id of the base map last chosen in the map's layer switcher."""
        from opensak.gui.map_layers import DEFAULT_LAYER
        val = get_store().get("display.map_base_layer", DEFAULT_LAYER)
        return val if isinstance(val, str) else DEFAULT_LAYER

    @map_base_layer.setter
    def map_base_layer(self, value: str) -> None:
        get_store().set("display.map_base_layer", str(value))

    @property
    def map_api_keys(self) -> dict[str, str]:
        """#747: the user's own API keys for keyed tile providers, by
        provider id (map_layers.KEY_PROVIDERS). Empty keys are left out.

        Not in opensak.json: kept in the OS keyring, or a private file where
        there is none (see opensak/map_keys.py)."""
        from opensak import map_keys
        return map_keys.load_keys()

    @map_api_keys.setter
    def map_api_keys(self, value: dict[str, str]) -> None:
        from opensak import map_keys
        map_keys.save_keys(value)

    @property
    def map_cluster_radius(self) -> int:
        """Issue #1087: Leaflet.markercluster's maxClusterRadius in pixels,
        one of MAP_CLUSTER_RADII, used while map_clustering is on. Default
        40, the value hardcoded before #1087. Global, like map_max_caches."""
        val = get_store().get("display.map_cluster_radius", MAP_CLUSTER_RADIUS_DEFAULT)
        try:
            val = int(val)
        except (TypeError, ValueError):
            return MAP_CLUSTER_RADIUS_DEFAULT
        return val if val in MAP_CLUSTER_RADII else MAP_CLUSTER_RADIUS_DEFAULT

    @map_cluster_radius.setter
    def map_cluster_radius(self, value: int) -> None:
        get_store().set("display.map_cluster_radius", int(value))

    @property
    def map_clustering(self) -> bool:
        """Issue #1087: whether pins are grouped into clusters — the on/off
        button on the map. On by default, so the map looks as before."""
        val = get_store().get("display.map_clustering", True)
        if isinstance(val, bool):
            return val
        return str(val).lower() in ("true", "1", "yes")

    @map_clustering.setter
    def map_clustering(self, value: bool) -> None:
        get_store().set("display.map_clustering", bool(value))

    @property
    def map_single_cache(self) -> bool:
        """Issue #1328: whether the main map shows only the selected cache
        and its own waypoints instead of the caches around it
        (map_nearby_radius_km / map_nearby_max_caches). Switched with the
        button on the map; off by default, so the map behaves as before."""
        val = get_store().get("display.map_single_cache", False)
        if isinstance(val, bool):
            return val
        return str(val).lower() in ("true", "1", "yes")

    @map_single_cache.setter
    def map_single_cache(self, value: bool) -> None:
        get_store().set("display.map_single_cache", bool(value))

    @property
    def split_screen_format(self) -> str:
        """Issue #674: one of SPLIT_FORMATS. Default "tabs", so the main
        window looks as before."""
        val = get_store().get("display.split_screen_format", SPLIT_TABS)
        return val if val in SPLIT_FORMATS else SPLIT_TABS

    @split_screen_format.setter
    def split_screen_format(self, value: str) -> None:
        get_store().set("display.split_screen_format",
                        value if value in SPLIT_FORMATS else SPLIT_TABS)

    @property
    def map_labels(self) -> str:
        """Issue #1087: permanent label under each cache pin on the map —
        one of MAP_LABEL_MODES ("off", "name", "gc_code"). Default "off",
        so the map looks as before. Global, like map_max_caches."""
        val = get_store().get("display.map_labels", "off")
        return val if val in MAP_LABEL_MODES else "off"

    @map_labels.setter
    def map_labels(self, value: str) -> None:
        get_store().set("display.map_labels", value if value in MAP_LABEL_MODES else "off")

    @property
    def map_separation_radius_km(self) -> float:
        """Issue #1087: radius (km) of the separation circles drawn around
        physical caches and their physical stages/finals. 0 hides the
        circles and their on-map toggle. Default 0.161 km (0.1 mile), the
        geocaching.com saturation distance. Global, like map_max_caches."""
        from opensak.utils.constants import SATURATION_DISTANCE_KM
        val = get_store().get("display.map_separation_radius_km", SATURATION_DISTANCE_KM)
        try:
            return max(0.0, float(val))
        except (TypeError, ValueError):
            return SATURATION_DISTANCE_KM

    @map_separation_radius_km.setter
    def map_separation_radius_km(self, value: float) -> None:
        get_store().set("display.map_separation_radius_km", max(0.0, float(value)))

    @property
    def map_separation_circles(self) -> bool:
        """Issue #1087: whether the separation circles are switched on — the
        on/off button on the map. Off by default, so the map looks as before."""
        val = get_store().get("display.map_separation_circles", False)
        if isinstance(val, bool):
            return val
        return str(val).lower() in ("true", "1", "yes")

    @map_separation_circles.setter
    def map_separation_circles(self, value: bool) -> None:
        get_store().set("display.map_separation_circles", bool(value))

    # ── Split-screen kort: nærliggende caches (issue #718) ──────────────────────
    #
    # Per database (samme mønster som home_lat/home_lon ovenfor) — en tæt
    # database (fx ét land) og en spredt database (fx verdensomspændende)
    # har ofte brug for forskellig radius/loft, se diskussion med Mike Wood
    # (lignumaqua) på #718.

    @property
    def map_nearby_radius_km(self) -> float:
        """Radius (km) omkring den valgte cache på split-screen-kortet.
        Uafhængig af map_max_caches ovenfor, som styrer oversigtskortet.
        Default 2.0 km — Mikes forslag på #718."""
        s = get_store()
        val = self._db_get("map_nearby_radius_km")
        if val is not None and val != "":
            try:
                return max(0.0, float(val))
            except (TypeError, ValueError):
                pass
        try:
            return max(0.0, float(s.get("display.map_nearby_radius_km", 2.0)))
        except (TypeError, ValueError):
            return 2.0

    @map_nearby_radius_km.setter
    def map_nearby_radius_km(self, value: float) -> None:
        v = max(0.0, float(value))
        self._db_set("map_nearby_radius_km", v)
        get_store().set("display.map_nearby_radius_km", v)

    @property
    def map_nearby_max_caches(self) -> int:
        """Sikkerheds-loft (performance) på antal caches vist på
        split-screen-kortet inden for map_nearby_radius_km — rammes
        normalt ikke (radius er den primære, brugervendte kontrol), men
        beskytter mod meget tætte områder. Default 500."""
        s = get_store()
        val = self._db_get("map_nearby_max_caches")
        if val is not None and val != "":
            try:
                return max(1, int(val))
            except (TypeError, ValueError):
                pass
        try:
            return max(1, int(s.get("display.map_nearby_max_caches", 500)))
        except (TypeError, ValueError):
            return 500

    @map_nearby_max_caches.setter
    def map_nearby_max_caches(self, value: int) -> None:
        v = max(1, int(value))
        self._db_set("map_nearby_max_caches", v)
        get_store().set("display.map_nearby_max_caches", v)

    # ── Koordinatformat ───────────────────────────────────────────────────────

    @property
    def coord_format(self) -> CoordFormat:
        raw = get_store().get("display.coord_format", CoordFormat.DMM.value)
        try:
            return CoordFormat(raw)
        except ValueError:
            return CoordFormat.DMM

    @coord_format.setter
    def coord_format(self, value: CoordFormat) -> None:
        get_store().set("display.coord_format", CoordFormat(value).value)

    # ── Datoformat ────────────────────────────────────────────────────────────

    @property
    def date_format(self) -> DateFormat:
        raw = get_store().get("display.date_format", DateFormat.LOCALE.value)
        try:
            return DateFormat(raw)
        except ValueError:
            return DateFormat.LOCALE

    @date_format.setter
    def date_format(self, value: DateFormat) -> None:
        get_store().set("display.date_format", DateFormat(value).value)

    @property
    def text_size(self) -> TextSize:
        raw = get_store().get("display.text_size", TextSize.MEDIUM.value)
        try:
            return TextSize(raw)
        except ValueError:
            return TextSize.MEDIUM

    @text_size.setter
    def text_size(self, value: TextSize) -> None:
        get_store().set("display.text_size", TextSize(value).value)

    # ── Kort udbyder ──────────────────────────────────────────────────────────


    @property
    def map_provider(self) -> str:
        return str(get_store().get("display.map_provider", "google"))

    @map_provider.setter
    def map_provider(self, value: str) -> None:
        get_store().set("display.map_provider", value)

    def get_maps_url(self, lat: float, lon: float) -> str:
        if self.map_provider == "osm":
            return f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}&zoom=16"
        else:
            return f"https://www.google.com/maps?q={lat},{lon}"

    # ── Display ───────────────────────────────────────────────────────────────

    @property
    def default_decode_hints(self) -> bool:
        val = get_store().get("display.default_decode_hints", False)
        if isinstance(val, bool):
            return val
        return str(val).lower() in ("true", "1", "yes")

    @default_decode_hints.setter
    def default_decode_hints(self, value: bool) -> None:
        get_store().set("display.default_decode_hints", bool(value))

    # ── Window state ──────────────────────────────────────────────────────────

    @property
    def window_geometry(self):
        raw = get_store().get("window.geometry")
        if raw is None:
            return None
        if isinstance(raw, str):
            try:
                return base64.b64decode(raw)
            except Exception:
                return None
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw)
        return None

    @window_geometry.setter
    def window_geometry(self, value) -> None:
        if value is None:
            get_store().delete("window.geometry")
        else:
            try:
                b = bytes(value)  # works for bytes, bytearray, QByteArray
                get_store().set("window.geometry", base64.b64encode(b).decode())
            except Exception:
                pass

    @property
    def window_state(self):
        raw = get_store().get("window.state")
        if raw is None:
            return None
        if isinstance(raw, str):
            try:
                return base64.b64decode(raw)
            except Exception:
                return None
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw)
        return None

    @window_state.setter
    def window_state(self, value) -> None:
        if value is None:
            get_store().delete("window.state")
        else:
            try:
                b = bytes(value)
                get_store().set("window.state", base64.b64encode(b).decode())
            except Exception:
                pass

    @property
    def splitter_state(self):
        raw = get_store().get("window.splitter_state")
        if raw is None:
            return None
        if isinstance(raw, str):
            try:
                return base64.b64decode(raw)
            except Exception:
                return None
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw)
        return None

    @splitter_state.setter
    def splitter_state(self, value) -> None:
        if value is None:
            get_store().delete("window.splitter_state")
        else:
            try:
                b = bytes(value)
                get_store().set("window.splitter_state", base64.b64encode(b).decode())
            except Exception:
                pass

    @property
    def bottom_splitter_state(self):
        raw = get_store().get("window.bottom_splitter_state")
        if raw is None:
            return None
        if isinstance(raw, str):
            try:
                return base64.b64decode(raw)
            except Exception:
                return None
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw)
        return None

    @bottom_splitter_state.setter
    def bottom_splitter_state(self, value) -> None:
        if value is None:
            get_store().delete("window.bottom_splitter_state")
        else:
            try:
                b = bytes(value)
                get_store().set("window.bottom_splitter_state", base64.b64encode(b).decode())
            except Exception:
                pass

    @property
    def splitter_ratio_top(self) -> float:
        val = get_store().get("window.splitter_ratio_top", 0.49)
        try:
            return float(val)
        except (TypeError, ValueError):
            return 0.49

    @splitter_ratio_top.setter
    def splitter_ratio_top(self, value: float) -> None:
        get_store().set("window.splitter_ratio_top", float(value))

    @property
    def bottom_splitter_ratio_left(self) -> float:
        val = get_store().get("window.bottom_splitter_ratio_left", 0.51)
        try:
            return float(val)
        except (TypeError, ValueError):
            return 0.51

    @bottom_splitter_ratio_left.setter
    def bottom_splitter_ratio_left(self, value: float) -> None:
        get_store().set("window.bottom_splitter_ratio_left", float(value))

    @property
    def map_popout_geometry(self):
        return get_store().get("window.map_popout_geometry", None)

    @map_popout_geometry.setter
    def map_popout_geometry(self, value) -> None:
        get_store().set("window.map_popout_geometry", value)

    @property
    def map_draw_dialog_geometry(self):
        return get_store().get("window.map_draw_dialog_geometry", None)

    @map_draw_dialog_geometry.setter
    def map_draw_dialog_geometry(self, value) -> None:
        get_store().set("window.map_draw_dialog_geometry", value)

    # ── Search thresholds ─────────────────────────────────────────────────────

    @property
    def search_min_chars(self) -> int:
        val = get_store().get("search.min_chars", 0)
        try:
            return int(val)
        except (TypeError, ValueError):
            return 0

    @search_min_chars.setter
    def search_min_chars(self, value: int) -> None:
        get_store().set("search.min_chars", int(value))

    @property
    def search_debounce_ms(self) -> int:
        val = get_store().get("search.debounce_ms", 0)
        try:
            return int(val)
        except (TypeError, ValueError):
            return 0

    @search_debounce_ms.setter
    def search_debounce_ms(self, value: int) -> None:
        get_store().set("search.debounce_ms", int(value))

    @property
    def quick_where_history(self) -> list[str]:
        """Recently applied toolbar Where expressions, newest first (#558)."""
        raw = get_store().get("search.where_history", [])
        if not isinstance(raw, list):
            return []
        return [str(x) for x in raw if str(x).strip()]

    @quick_where_history.setter
    def quick_where_history(self, value: list[str]) -> None:
        get_store().set("search.where_history", list(value))

    # ── Last used paths ───────────────────────────────────────────────────────

    @property
    def last_import_dir(self) -> str:
        from pathlib import Path
        return str(get_store().get("paths.last_import_dir", str(Path.home())))

    @last_import_dir.setter
    def last_import_dir(self, value: str) -> None:
        get_store().set("paths.last_import_dir", value)

    # ── Updates ───────────────────────────────────────────────────────────────

    @property
    def updates_check_enabled(self) -> bool:
        val = get_store().get("updates.check_enabled", True)
        if isinstance(val, bool):
            return val
        return str(val).lower() in ("true", "1", "yes")

    @updates_check_enabled.setter
    def updates_check_enabled(self, value: bool) -> None:
        get_store().set("updates.check_enabled", bool(value))

    @property
    def updates_skipped_version(self) -> str:
        return str(get_store().get("updates.skipped_version", ""))

    @updates_skipped_version.setter
    def updates_skipped_version(self, value: str) -> None:
        get_store().set("updates.skipped_version", value)

    @property
    def notify_about_betas(self) -> bool:
        val = get_store().get("updates.notify_about_betas", False)
        if isinstance(val, bool):
            return val
        return str(val).lower() in ("true", "1", "yes")

    @notify_about_betas.setter
    def notify_about_betas(self, value: bool) -> None:
        get_store().set("updates.notify_about_betas", bool(value))

    # ── Helpers ───────────────────────────────────────────────────────────────

    def apply_default_center_for_new_db(self) -> None:
        """Sæt ★ Home som centerpoint for ny DB hvis tilgængeligt."""
        home = self.get_gc_home_point()
        if home:
            self.set_active_home(home)

    def is_setup_complete(self) -> bool:
        has_username = bool(self.gc_username.strip())
        has_home = bool(self.gc_home_location.strip()) or bool(self.home_points)
        return has_username and has_home

    def sync(self) -> None:
        """Flush til disk — drop-in for QSettings.sync()."""
        get_store().sync()


# Module-level singleton
_settings: AppSettings | None = None


def get_settings() -> AppSettings:
    global _settings
    if _settings is None:
        _settings = AppSettings()
    return _settings
