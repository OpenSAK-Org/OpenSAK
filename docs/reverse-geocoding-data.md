# Reverse-geocoding boundary data (`data/`)

The offline boundary engine (`src/opensak/geo/`, issue #60) reads its real
dataset from **`config.get_app_data_dir()/boundaries`** — seeded on first run
from either the PyInstaller-bundled baseline or a download from the published
**`OpenSAK-Org/OpenSAK-Data`** repository (`reverse-geocoding-v1` release), see
`geo/store.ensure_baseline_seeded()`.

A **local `data/` folder at the repo root** is still used as a dev/regeneration
workspace: it's where `tools/boundaries/gsak_to_opensak.py` reads its GSAK
source files (`bb.db3` + zips, gitignored) and writes its output, and it's
handy for hand-testing the engine against a throwaway dataset. It is **not**
an implicit runtime fallback any more — the app only reads it when
`OPENSAK_BOUNDARIES_DIR` explicitly points at it.

## Where the engine looks

`geo.store.default_data_dir()` resolves, in order:

1. `$OPENSAK_BOUNDARIES_DIR` if set (used by the tests, and by pointing it at
   the repo-root `data/` folder for local dev/hand-testing);
2. otherwise `config.get_app_data_dir() / "boundaries"` — the real per-user
   app-data directory.

So `OPENSAK_BOUNDARIES_DIR=/some/path python …` overrides it without touching
the tree.

## Expected layout

`data/` mirrors the real `<app-data>/boundaries/` layout from the
[architecture doc](../architecture/reverse-geocoding.md#53-on-disk-layout-and-caching):

```
data/
├── boundaries.db        # SQLite: per-layer R-Trees + region metadata
├── manifest.json        # dataset version; "baseline" (world.geojson + state packs)
│                         # and "packs" (county, on-demand) sections; every entry
│                         # also carries a sha256 + size for integrity checks;
│                         # "old_packs": see "Building a dataset"
├── countries/
│   └── world.geojson    # baseline — one country FeatureCollection
├── states/
│   └── *.geojson        # baseline, one per country code (e.g. prt.geojson)
└── counties/
    └── <cc>_<pack>.geojson   # flat — one or more per country (e.g. prt_all_prt.geojson,
                                # usa_california.geojson); flat because GitHub Release
                                # assets can't hold subdirectories
```

## `boundaries.db` schema

One R-Tree plus one metadata table **per layer** (`country`, `state`, `county`),
joined by `id`, exactly as in [§5.2 of the architecture](../architecture/reverse-geocoding.md#52-the-bounding-box-database):

```sql
CREATE VIRTUAL TABLE rtree_<layer> USING rtree(id, min_lat, max_lat, min_lon, max_lon);

CREATE TABLE region_<layer> (
    id            INTEGER PRIMARY KEY,  -- == matching R-Tree id
    name          TEXT NOT NULL,        -- display value ('Lisboa')
    parent        TEXT,                 -- 'PT', 'US/TX' — links county→state→country
    pack          TEXT NOT NULL,        -- GeoJSON file under <layer-dir>/
    feature_index INTEGER NOT NULL,     -- which feature inside that pack
    poly_version  INTEGER NOT NULL,
    is_bundled    INTEGER NOT NULL      -- 1 baseline, 0 on-demand
);

CREATE TABLE file_version (layer TEXT, country TEXT, state TEXT, version INTEGER);
```

The engine resolves a point by: R-Tree query (`candidates`) → `region_<layer>`
row (`region`) → lazily load `<data-dir>/<layer-dir>/<pack>` and take
`features[feature_index].geometry` (`geometry`). The `<layer-dir>` is the plural
form: `country→countries`, `state→states`, `county→counties`.

### Parent check (#1379)

The country is resolved first. A state or county whose `parent` code belongs
only to other countries is skipped, so a neighbour's polygon reaching across
the border can't give a cache a foreign state or county. Country rows have no
code, so the link from code to country name comes from
[`src/opensak/geo/country_parents.py`](../src/opensak/geo/country_parents.py),
generated from the data by
[`tools/boundaries/country_parents.py`](../tools/boundaries/country_parents.py).
**Re-run that script and commit the result whenever a release adds or changes
countries, states or counties** (e.g. a new country from `osm_extract.py`).
A code missing from the table is never rejected, so a stale table only means
the check doesn't cover the new code yet.

## GeoJSON packs

One `FeatureCollection` per country, each feature carrying a standard `bbox`
member and `name` / `parent` / `version` / `source` / `licence` properties
([§5.1](../architecture/reverse-geocoding.md#51-polygon-files)):

```jsonc
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "properties": { "layer": "county", "name": "Lisboa", "parent": "PT",
                      "version": 1, "source": "osm", "licence": "ODbL" },
      "bbox": [-9.5, 38.6, -9.0, 38.9],
      "geometry": { "type": "MultiPolygon", "coordinates": [ /* … */ ] }
    }
  ]
}
```

The `feature_index` in `region_<layer>` must match the feature's position in
this array. GeoJSON coordinates are `[lon, lat]`; the first ring is the outer
boundary, any further rings are holes.

## A minimal, runnable reference

[`tests/unit-tests/test_geo.py`](../tests/unit-tests/test_geo.py) builds a tiny
but complete `data/` directory (three counties, one state, one country) in a
temp dir via `_build_boundaries()`. It is the authoritative, executable example
of this contract — copy its output into `data/` for a working hand-made dataset.

## Checking packs and contributions

[`tools/boundaries/pack_format.py`](../tools/boundaries/pack_format.py) checks
packs against the format above:

```
python tools/boundaries/pack_format.py PATH              # a contribution: file or folder
python tools/boundaries/pack_format.py --generated data  # packs built by the pipeline
```

A contribution (#776) is one `FeatureCollection` per country and layer, named
`states/<iso3>.geojson` or `counties/<iso3>_<pack>.geojson`. Every feature needs
`layer`, `name`, `parent` (the `<iso3>` code, lower case), `source` and
`licence`; `version` and `bbox` are filled in when the dataset is built. In
OpenSAK-Data the files live in `reverse-geocoding/sources/<iso3>/`, next to a
`SOURCE.md` with the origin, date and licence. The check also covers the
geometry (closed rings, no self-intersections, WGS 84 degrees, regions split at
180° longitude) and the file size.

GSAK `.txt` polygons are accepted instead of a GeoJSON pack. They are converted
by the check and by the build:

| Files in `sources/<iso3>/` | Pack |
|---|---|
| `states/*.txt` | `states/<iso3>.geojson` |
| `counties/*.txt` | `counties/<iso3>_all_<iso3>.geojson` |
| `counties/<pack>/*.txt` | `counties/<iso3>_<pack>.geojson` |

Each file needs a `# GsakName=<name>` line, followed by one `latitude,longitude`
position per line. Files with the same name, such as a mainland and its
islands, become one region. `SOURCE.md` needs a `Source:` and a `Licence:` line,
which are used for the `source` and `licence` of every region. A country's
layer must be either `.txt` or GeoJSON, not both.

## Building a dataset

[`tools/boundaries/build_dataset.py`](../tools/boundaries/build_dataset.py)
builds a complete dataset from all sources:

| Source | Given by | Used for |
|---|---|---|
| GSAK's data | `--gsak-dir` | the base |
| The previous release | `--previous` | the base without `--gsak-dir`; always for the pack versions |
| OpenStreetMap | `osm_extract.py`, `osm_countries.toml` | replaces the base |
| Files committed to OpenSAK-Data | `--sources` | replaces the base |

```
python tools/boundaries/osm_extract.py CH        # for each country in osm_countries.toml
python tools/boundaries/build_dataset.py --previous data/previous --download-previous \
    --sources ../OpenSAK-Data/reverse-geocoding/sources --out-dir data/release
python tools/boundaries/verify_release.py --data-dir data/release
```

GSAK's polygon files aren't public. Without them, the build takes the previous
release as its base, so anyone can rebuild the dataset with new sources.

- A source replaces the base for its country and layer as a whole. A country
  and layer with both an OSM recipe and a committed source is an error.
- A pack whose content didn't change is copied from the previous release
  unchanged, so users don't download it again. A changed one gets the next
  version.
- The app downloads county packs from the latest release even when its
  `boundaries.db` is older, and `boundaries.db` finds a region by its position
  in the pack. So a county pack whose list of regions changed gets a new file
  name ending in the dataset version, e.g. `gbr_all_gbr_v48.geojson`. The old
  file stays in this and all later releases, listed under `old_packs` in
  `manifest.json`. **Publish every file in `counties/`, the old ones too.**
- `boundaries.db` and `manifest.json` get the same dataset version, by default
  the previous one plus one.
- `build_report.md` lists the source and licence of every pack, the changes
  since the previous release, and the regions missing from GSAK's data.

## Verifying a release

[`tools/boundaries/verify_release.py`](../tools/boundaries/verify_release.py)
checks a boundary dataset end to end: every asset's `sha256`/`size` against
the manifest, `boundaries.db`'s row counts against its GeoJSON packs, every
pack's JSON/geometry validity, and a resolver smoke test against known
real-world coordinates. Run it against the published release
(`python tools/boundaries/verify_release.py`) or against a local pre-publish
directory before cutting a new release (`--data-dir <out-dir>`). A scheduled
run (`.github/workflows/data-integrity.yml`) verifies the published release
every 2 days and files a GitHub issue if it fails.
