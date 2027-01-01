"""
src/opensak/gui/map_widget.py — Interaktivt kort via Leaflet.js + QtWebEngine.

Viser cache pins med farvekodet ikoner efter type.
Kommunikerer med Python via QWebChannel.
"""

from __future__ import annotations
import json
from typing import Optional

from PySide6.QtCore import QObject, Signal, Slot, QUrl, Qt
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWidgets import QWidget, QVBoxLayout, QMenu
from PySide6.QtGui import QClipboard
from PySide6.QtWidgets import QApplication

from opensak.db.models import Cache
from opensak.filters.line_polygon import LP_MIN_POINTS, LP_MODES, Point, format_points_text
from opensak.lang import current_language, tr
from opensak.gui.theme import hint_text_color
from opensak.utils.constants import PHYSICAL_CACHE_TYPES
from opensak.utils.types import GcCode


from opensak.gui import map_profile

# ── Cache type → Leaflet marker HTML ─────────────────────────────────────────

from opensak.gui.icon_provider import cache_icon_status as _cache_icon_status
from opensak.gui.icon_provider import get_corrected_coords_map_badge as _get_corrected_badge
from opensak.gui.icon_provider import get_map_pin_html as _get_pin_html


def _cache_pin_html(cache_type: str, found: bool, dnf: bool = False,
                    status: str | None = None) -> str:
    """Return Leaflet divIcon HTML for a cache — type icon and gold/blue smiley
    (see get_map_pin_html; #1443: *status* greys the official type icon)."""
    return _get_pin_html(cache_type, found=found, dnf=dnf, status=status)


def _pin_html_for(cache: Cache) -> str:
    """_cache_pin_html() for a Cache, with its disabled/archived status."""
    return _cache_pin_html(
        cache.cache_type or "", bool(cache.found), bool(cache.dnf),
        _cache_icon_status(bool(getattr(cache, "archived", False)),
                           getattr(cache, "available", True) is not False),
    )


def _js_arg(value) -> str:
    """Serialise *value* as a JavaScript literal for a runJavaScript() call.

    JSON is valid JS, so the payload is passed straight as a function
    argument — no template-literal/quote splicing that imported data (cache
    names, GC codes from a crafted GPX) could break out of with ``${...}``,
    backslashes or quotes.
    """
    return json.dumps(value, ensure_ascii=False)


def _js_inline_arg(value) -> str:
    """Serialise *value* as a JS literal for splicing into an inline <script>.

    Same as :func:`_js_arg`, plus ``</`` is written as ``<\\/`` so a value
    containing ``</script>`` cannot close the surrounding script block
    (``\\/`` is just ``/`` inside a JS string). Used for MAP_HTML template
    tokens, which are substituted into the page source rather than passed
    to runJavaScript() (issue #1094).
    """
    return _js_arg(value).replace("</", "<\\/")


# Leaflet-Geoman's own tooltips ("Click to place first vertex") — OpenSAK
# language code → Geoman language code. Languages Geoman doesn't ship fall
# back to English.
_GEOMAN_LANGS = {"cs": "cz", "da": "da", "de": "de", "de_CH": "de", "en": "en",
                 "es": "es", "fr": "fr", "nl": "nl", "pl": "pl", "pt": "pt",
                 "se": "sv"}


def _geoman_lang() -> str:
    return _GEOMAN_LANGS.get(current_language(), "en")


def waypoint_marker_data(waypoints) -> list[dict]:
    """Waypoint marker payload for showWaypointMarkers(): the waypoints
    with coordinates, as the Waypoints tab sends them (#1328)."""
    return [
        {"lat": wp.latitude, "lon": wp.longitude,
         "prefix": wp.prefix or "", "wp_type": wp.wp_type or "",
         "name": wp.name or ""}
        for wp in waypoints
        if wp.latitude is not None and wp.longitude is not None
    ]


def _parse_shape_json(shape_json: str) -> Optional[tuple[str, list[Point]]]:
    """(mode, points) from the JS draw layer's on_shape_changed() payload, or
    None for anything malformed."""
    try:
        data = json.loads(shape_json)
        mode = data["mode"]
        points = [(float(lat), float(lon)) for lat, lon in data["points"]]
    except (ValueError, TypeError, KeyError):
        return None
    if mode not in LP_MODES:
        return None
    return mode, points


# ── Python ↔ JavaScript bro ───────────────────────────────────────────────────

class MapBridge(QObject):
    """
    Eksponeres til JavaScript via QWebChannel.
    JavaScript kalder Python metoder via window.bridge.
    """
    # Signal afsendt når brugeren klikker en pin på kortet
    cache_clicked = Signal(str)   # gc_code
    # Signal afsendt når brugeren højreklikker på kortet (ikke på en pin)
    map_right_clicked = Signal(float, float)   # lat, lon
    # Signals for map control buttons (maximize / pop-out)
    maximize_clicked = Signal()
    popout_clicked = Signal()
    draw_clicked = Signal()
    # Drawn shape changed: '{"mode": …, "points": [[lat, lon], …]}'
    shape_changed = Signal(str)
    # Clustering switched on/off with the map button (#1087)
    clustering_toggled = Signal(bool)
    # Another base map chosen in the layer switcher (#747): layer id
    base_layer_changed = Signal(str)
    # Separation circles switched on/off with the map button (#1087)
    separation_toggled = Signal(bool)
    # Selected cache only (no caches around it) switched on/off (#1328)
    single_cache_toggled = Signal(bool)
    # Trip mode (#1525): switched on/off, and a cache clicked while it is on
    trip_mode_toggled = Signal(bool)
    trip_cache_clicked = Signal(str)   # gc_code

    @Slot(str)
    def on_cache_clicked(self, gc_code: GcCode) -> None:
        """Kaldes fra JavaScript når en pin klikkes."""
        self.cache_clicked.emit(gc_code)

    @Slot(float, float)
    def on_map_right_click(self, lat: float, lon: float) -> None:
        """Kaldes fra JavaScript når brugeren højreklikker på kortet."""
        self.map_right_clicked.emit(lat, lon)

    @Slot()
    def on_maximize_clicked(self) -> None:
        """Kaldes fra JavaScript når maximize-knappen klikkes."""
        self.maximize_clicked.emit()

    @Slot()
    def on_popout_clicked(self) -> None:
        """Kaldes fra JavaScript når pop-out-knappen klikkes."""
        self.popout_clicked.emit()

    @Slot()
    def on_draw_clicked(self) -> None:
        """Called from JavaScript when the draw button is clicked."""
        self.draw_clicked.emit()

    @Slot(str)
    def on_shape_changed(self, shape_json: str) -> None:
        """Called from JavaScript when the user draws, edits or removes the shape."""
        self.shape_changed.emit(shape_json)

    @Slot(bool)
    def on_clustering_toggled(self, on: bool) -> None:
        """Called from JavaScript when the clustering button is clicked."""
        self.clustering_toggled.emit(on)

    @Slot(bool)
    def on_separation_toggled(self, on: bool) -> None:
        """Called from JavaScript when the separation circles button is clicked."""
        self.separation_toggled.emit(on)

    @Slot(bool)
    def on_single_cache_toggled(self, on: bool) -> None:
        """Called from JavaScript when the single cache button is clicked (#1328)."""
        self.single_cache_toggled.emit(on)

    @Slot(bool)
    def on_trip_mode_toggled(self, on: bool) -> None:
        """Called from JavaScript when the trip button is clicked (#1525)."""
        self.trip_mode_toggled.emit(on)

    @Slot(str)
    def on_trip_cache_clicked(self, gc_code: GcCode) -> None:
        """Called from JavaScript when a cache is clicked in trip mode (#1525)."""
        self.trip_cache_clicked.emit(gc_code)

    @Slot(str)
    def on_base_layer_changed(self, layer_id: str) -> None:
        """Called from JavaScript when another base map is chosen (#747)."""
        self.base_layer_changed.emit(layer_id)


# ── HTML template med Leaflet.js ──────────────────────────────────────────────

MAP_HTML = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>OpenSAK Map</title>

<!-- Leaflet 1.9.4 CSS (bundled in assets/web/, served via opensak:// — #1111) -->
<link rel="stylesheet"
  href="opensak://assets/leaflet/leaflet.css"/>

<!-- Leaflet.markercluster 1.5.3 CSS -->
<link rel="stylesheet"
  href="opensak://assets/leaflet.markercluster/MarkerCluster.css"/>
<link rel="stylesheet"
  href="opensak://assets/leaflet.markercluster/MarkerCluster.Default.css"/>

<!-- Leaflet-Geoman 2.19.3 (draw tool for the Line/Polygon filter) -->
<link rel="stylesheet"
  href="opensak://assets/leaflet-geoman/leaflet-geoman.css"/>

<style>
  html, body, #map { height: 100%; margin: 0; padding: 0; }
  .cache-pin-corrected-ring {
    position: absolute;
    top: -3px; left: -3px;
    width: 30px; height: 30px;
    border: 3px solid #e65100;
    border-radius: 50% 50% 50% 0;
    pointer-events: none;
  }
  .cache-pin-found { opacity: 0.55; }
  .home-marker {
    width: 16px; height: 16px;
    background: #e53935;
    border-radius: 50%;
    border: 3px solid #fff;
    box-shadow: 0 1px 4px rgba(0,0,0,0.5);
  }
  .waypoint-marker {
    width: 22px; height: 22px;
    background: #7b1fa2;
    border-radius: 50%;
    border: 2px solid #fff;
    box-shadow: 0 1px 4px rgba(0,0,0,0.5);
    display: flex;
    align-items: center;
    justify-content: center;
    color: #fff;
    font-size: 9px;
    font-weight: bold;
    font-family: sans-serif;
    text-align: center;
    line-height: 22px;
  }
  .leaflet-control-mapactions a {
    width: 30px;
    height: 30px;
    line-height: 30px;
    text-align: center;
    font-size: 16px;
    display: block;
    text-decoration: none;
    color: #333;
    background: #fff;
    border-bottom: 1px solid #ccc;
    cursor: pointer;
  }
  .leaflet-control-mapactions a:hover {
    background: #f4f4f4;
  }
  .leaflet-control-mapactions a:last-child {
    border-bottom: none;
  }
  .leaflet-control-mapactions a.separation-on {
    background: #ffe0b2;
    color: #e65100;
  }
  .trip-number {
    display: inline-block;
    min-width: 12px; height: 16px;
    padding: 0 3px;
    background: #1565c0;
    border-radius: 9px;
    border: 1px solid #fff;
    box-shadow: 0 1px 3px rgba(0,0,0,0.5);
    color: #fff;
    font: bold 11px/16px sans-serif;
    text-align: center;
  }
  .trip-number-waypoint { background: #7b1fa2; }
  .draw-point-marker {
    width: 12px; height: 12px;
    background: #d81b60;
    border-radius: 50%;
    border: 2px solid #fff;
    box-shadow: 0 1px 4px rgba(0,0,0,0.5);
  }
  .leaflet-control-tilesoffline {
    background: #fff3e0;
    color: #6d4c41;
    padding: 4px 10px;
    border-radius: 4px;
    box-shadow: 0 1px 4px rgba(0,0,0,0.4);
    font-size: 11px;
    font-family: sans-serif;
    white-space: nowrap;
  }
  .leaflet-control-mapactions a.clustering-on,
  .leaflet-control-mapactions a.singlecache-on,
  .leaflet-control-mapactions a.tripmode-on {
    background: #ffe0b2;
    color: #e65100;
  }
  .leaflet-tooltip.cache-label {
    padding: 0 4px;
    font-size: 11px;
    font-family: sans-serif;
    max-width: 160px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    background: rgba(255, 255, 255, 0.85);
    border: none;
    box-shadow: 0 1px 2px rgba(0,0,0,0.3);
  }
  .leaflet-tooltip.cache-label::before { display: none; }
  .cache-labels-hidden .leaflet-tooltip.cache-label { display: none; }
  .leaflet-control-nearbylabel {
    background: #fff;
    padding: 4px 10px;
    border-radius: 4px;
    box-shadow: 0 1px 4px rgba(0,0,0,0.4);
    font-size: 11px;
    font-family: sans-serif;
    color: #333;
    white-space: nowrap;
  }
</style>
</head>
<body>
<div id="map"></div>

<!-- Leaflet JS -->
<script src="opensak://assets/leaflet/leaflet.js"></script>

<!-- Leaflet MarkerCluster -->
<script src="opensak://assets/leaflet.markercluster/leaflet.markercluster.js"></script>

<!-- Leaflet-Geoman -->
<script src="opensak://assets/leaflet-geoman/leaflet-geoman.js"></script>

<!-- Qt WebChannel -->
<script src="qrc:///qtwebchannel/qwebchannel.js"></script>

<script>
// ── Kort initialisering ───────────────────────────────────────────────────────
var map = L.map('map', {
    center: [INIT_LAT, INIT_LON],
    zoom: INIT_ZOOM,
    zoomControl: true
});

// #747: the base maps switched on in Settings → Map (gui/map_layers.py).
// With more than one, Leaflet's layer switcher offers them; the choice is
// reported to Python and becomes the base map next time.
var BASE_LAYERS = MAP_BASE_LAYERS;
var ACTIVE_BASE_LAYER = MAP_ACTIVE_BASE_LAYER;

// #1111: tiles that are neither online nor in the tile cache fail to load —
// say so instead of leaving grey squares unexplained. Pins, clustering and
// map actions keep working; the notice goes away once a tile loads again.
var TilesOffline = L.Control.extend({
    options: { position: 'bottomleft' },
    onAdd: function() {
        var div = L.DomUtil.create('div', 'leaflet-control-tilesoffline');
        div.textContent = MAP_TILES_OFFLINE;
        return div;
    }
});
var tilesOfflineNotice = null;
function hideTilesOffline() {
    if (tilesOfflineNotice) {
        map.removeControl(tilesOfflineNotice);
        tilesOfflineNotice = null;
    }
}

var tileLayer = null;
var baseLayerControl = {};
BASE_LAYERS.forEach(function(def) {
    var opts = Object.assign({}, def.options);
    var layer = L.tileLayer(def.url, opts);
    layer.opensakId = def.id;
    layer.on('tileerror', function() {
        if (layer === tileLayer && !tilesOfflineNotice) {
            tilesOfflineNotice = new TilesOffline().addTo(map);
        }
    });
    layer.on('tileload', function() {
        if (layer === tileLayer) hideTilesOffline();
    });
    baseLayerControl[def.name] = layer;
    if (def.id === ACTIVE_BASE_LAYER) tileLayer = layer;
});
// The last chosen map may have been switched off since: use the first one.
if (tileLayer === null) {
    tileLayer = baseLayerControl[BASE_LAYERS[0].name];
}
tileLayer.addTo(map);
if (BASE_LAYERS.length > 1) {
    L.control.layers(baseLayerControl, null, { position: 'topright' }).addTo(map);
}
map.on('baselayerchange', function(e) {
    tileLayer = e.layer;
    hideTilesOffline();
    if (bridge) bridge.on_base_layer_changed(e.layer.opensakId);
});

// ── Marker cluster gruppe ─────────────────────────────────────────────────────
// Issue #1087: every construction (here, in loadCaches and in
// setClustering) goes through makeClusterGroup(), so the settings can't
// drift between them. With clustering switched off (the map button),
// disableClusteringAtZoom 0 puts every marker straight on the top level,
// while the group's API (addLayers, zoomToShowLayer, getBounds,
// chunkProgress) stays the same.
var clusteringOn = MAP_CLUSTERING_ON;

function makeClusterGroup(extra) {
    var options = {
        showCoverageOnHover: false,
        chunkedLoading: true,
        chunkInterval: 200,
        chunkDelay: 10
    };
    if (clusteringOn) {
        options.maxClusterRadius = MAP_CLUSTER_RADIUS;
    } else {
        options.disableClusteringAtZoom = 0;
    }
    return L.markerClusterGroup(L.extend(options, extra));
}

var clusterGroup = makeClusterGroup();
map.addLayer(clusterGroup);

// Regroup the markers already on the map — no reload, the view stays.
function setClustering(on) {
    clusteringOn = !!on;
    restoreLiftedMarker();   // issue #1324
    var layers = Object.keys(markers).map(function(code) { return markers[code]; });
    clusterGroup.clearLayers();
    map.removeLayer(clusterGroup);
    clusterGroup = makeClusterGroup();
    map.addLayer(clusterGroup);
    if (layers.length > 0) clusterGroup.addLayers(layers);
}

L.Control.Clustering = L.Control.extend({
    options: { position: 'topleft' },
    onAdd: function(map) {
        var container = L.DomUtil.create('div', 'leaflet-control-mapactions leaflet-bar');
        var btn = L.DomUtil.create('a', clusteringOn ? 'clustering-on' : '', container);
        btn.innerHTML = '⁂';
        btn.title = MAP_TIP_CLUSTERING;
        btn.href = '#';
        btn.setAttribute('role', 'button');
        L.DomEvent.disableClickPropagation(btn);
        L.DomEvent.on(btn, 'click', function(e) {
            L.DomEvent.preventDefault(e);
            setClustering(!clusteringOn);
            if (clusteringOn) {
                L.DomUtil.addClass(btn, 'clustering-on');
            } else {
                L.DomUtil.removeClass(btn, 'clustering-on');
            }
            if (bridge) bridge.on_clustering_toggled(clusteringOn);
        });
        return container;
    }
});

// ── Issue #1087: cache labels ─────────────────────────────────────────────────
// A permanent tooltip under each pin with its name or GC code
// (MAP_LABEL_MODE 'name' / 'gc_code', 'off' = none). Hidden below
// LABEL_MIN_ZOOM, where they would only cover each other.
var LABEL_MIN_ZOOM = 13;

function bindCacheLabel(marker, c) {
    if (MAP_LABEL_MODE === 'off') return;
    var text = MAP_LABEL_MODE === 'gc_code' ? c.gc_code : c.name;
    if (!text) return;
    marker.bindTooltip(escapeHtml(text), {
        permanent: true,
        direction: 'bottom',
        offset: [0, 14],
        className: 'cache-label',
        interactive: false
    });
}

function updateLabelVisibility() {
    var container = map.getContainer();
    if (map.getZoom() < LABEL_MIN_ZOOM) {
        L.DomUtil.addClass(container, 'cache-labels-hidden');
    } else {
        L.DomUtil.removeClass(container, 'cache-labels-hidden');
    }
}
map.on('zoomend', updateLabelVisibility);
updateLabelVisibility();

// ── State ─────────────────────────────────────────────────────────────────────
var markers = {};          // gc_code → marker
var homeMarker = null;
var selectedGcCode = null;
var bridge = null;
var waypointMarkers = [];
var panRequestSeq = 0;     // issue #718 — see panToCache()
var nearbyCircle = null;   // issue #718 — split-screen map radius overlay
var nearbyLabelControl = null;   // issue #718 — "showing nearest X of Y" label
var focusAfterLoad = null;   // issue #1328 — see showSingleCache()

// ── WebChannel setup ──────────────────────────────────────────────────────────
new QWebChannel(qt.webChannelTransport, function(channel) {
    bridge = channel.objects.bridge;
});

// ── Højreklik på kortet ───────────────────────────────────────────────────────
map.on('contextmenu', function(e) {
    // While drawing, Geoman owns the clicks.
    if (map.pm && map.pm.globalDrawModeEnabled()) return;
    if (bridge) {
        bridge.on_map_right_click(e.latlng.lat, e.latlng.lng);
    }
});

// ── Map action buttons (maximize / pop-out) ──────────────────────────────────
L.Control.MapActions = L.Control.extend({
    options: { position: 'topleft' },
    onAdd: function(map) {
        var container = L.DomUtil.create('div', 'leaflet-control-mapactions leaflet-bar');

        var maxBtn = L.DomUtil.create('a', '', container);
        maxBtn.innerHTML = '⛶';
        maxBtn.title = MAP_TIP_MAXIMIZE;
        maxBtn.href = '#';
        maxBtn.setAttribute('role', 'button');
        L.DomEvent.disableClickPropagation(maxBtn);
        L.DomEvent.on(maxBtn, 'click', function(e) {
            L.DomEvent.preventDefault(e);
            if (bridge) bridge.on_maximize_clicked();
        });

        if (MAP_POPOUT_ENABLED) {
            var popBtn = L.DomUtil.create('a', '', container);
            popBtn.innerHTML = '⧉';
            popBtn.title = MAP_TIP_POPOUT;
            popBtn.href = '#';
            popBtn.setAttribute('role', 'button');
            L.DomEvent.disableClickPropagation(popBtn);
            L.DomEvent.on(popBtn, 'click', function(e) {
                L.DomEvent.preventDefault(e);
                if (bridge) bridge.on_popout_clicked();
            });
        }

        if (MAP_DRAW_BUTTON) {
            var drawBtn = L.DomUtil.create('a', '', container);
            drawBtn.innerHTML = '✎';
            drawBtn.title = MAP_TIP_DRAW;
            drawBtn.href = '#';
            drawBtn.setAttribute('role', 'button');
            L.DomEvent.disableClickPropagation(drawBtn);
            L.DomEvent.on(drawBtn, 'click', function(e) {
                L.DomEvent.preventDefault(e);
                if (bridge) bridge.on_draw_clicked();
            });
        }

        return container;
    }
});
if (MAP_ACTIONS_ENABLED) {
    new L.Control.MapActions().addTo(map);
}
new L.Control.Clustering().addTo(map);   // issue #1087, below the actions

// ── Issue #1328: selected cache only on/off ──────────────────────────────────
// On: selecting a cache shows only that cache and its own waypoints (Python
// sends them with showSingleCache). Off: the caches around it, as before
// (loadNearbyCaches). Only the button state lives here — Python reloads the
// markers.
var singleCacheOn = MAP_SINGLE_CACHE_ON;

L.Control.SingleCache = L.Control.extend({
    options: { position: 'topleft' },
    onAdd: function(map) {
        var container = L.DomUtil.create('div', 'leaflet-control-mapactions leaflet-bar');
        var btn = L.DomUtil.create('a', singleCacheOn ? 'singlecache-on' : '', container);
        btn.innerHTML = '◎';
        btn.title = MAP_TIP_SINGLE_CACHE;
        btn.href = '#';
        btn.setAttribute('role', 'button');
        L.DomEvent.disableClickPropagation(btn);
        L.DomEvent.on(btn, 'click', function(e) {
            L.DomEvent.preventDefault(e);
            singleCacheOn = !singleCacheOn;
            if (singleCacheOn) {
                L.DomUtil.addClass(btn, 'singlecache-on');
            } else {
                L.DomUtil.removeClass(btn, 'singlecache-on');
            }
            if (bridge) bridge.on_single_cache_toggled(singleCacheOn);
        });
        return container;
    }
});
if (MAP_SINGLE_CACHE_BUTTON) {
    new L.Control.SingleCache().addTo(map);
}

// ── Issue #1525: trip mode and the trip's route ──────────────────────────────
// Trip mode (the map button): clicking a cache adds it to the current trip or
// takes it off, instead of selecting it. Python owns the trip and sends its
// stops with setTripRoute().
//
// The numbers are a layer of their own, not part of the pins: a stop keeps its
// number at its real position when its pin is inside a cluster or not loaded
// at all (filtered out, or outside the area around the selected cache).
var tripMode = MAP_TRIP_MODE_ON;
var tripLayer = L.layerGroup().addTo(map);

L.Control.TripMode = L.Control.extend({
    options: { position: 'topleft' },
    onAdd: function(map) {
        var container = L.DomUtil.create('div', 'leaflet-control-mapactions leaflet-bar');
        var btn = L.DomUtil.create('a', tripMode ? 'tripmode-on' : '', container);
        btn.innerHTML = '①';
        btn.title = MAP_TIP_TRIP_MODE;
        btn.href = '#';
        btn.setAttribute('role', 'button');
        L.DomEvent.disableClickPropagation(btn);
        L.DomEvent.on(btn, 'click', function(e) {
            L.DomEvent.preventDefault(e);
            tripMode = !tripMode;
            if (tripMode) {
                L.DomUtil.addClass(btn, 'tripmode-on');
                map.closePopup();
            } else {
                L.DomUtil.removeClass(btn, 'tripmode-on');
            }
            if (bridge) bridge.on_trip_mode_toggled(tripMode);
        });
        return container;
    }
});
if (MAP_TRIP_BUTTON) {
    new L.Control.TripMode().addTo(map);
}

// No popups in trip mode: they would cover the next cache to click, and move
// the map to make room for themselves. Hovering still shows the name.
var openPopupOn = L.Popup.prototype.openOn;
L.Popup.include({
    openOn: function() {
        return tripMode ? this : openPopupOn.apply(this, arguments);
    }
});

function onCacheMarkerClick(gcCode) {
    if (tripMode) {
        if (bridge) bridge.on_trip_cache_clicked(gcCode);
        return;
    }
    if (bridge) bridge.on_cache_clicked(gcCode);
    selectMarker(gcCode);
}

// *points*: [{number, lat, lon, gc_code, name, is_cache}, …] in trip order;
// an empty list removes the route.
function setTripRoute(points) {
    tripLayer.clearLayers();
    if (points.length > 1) {
        tripLayer.addLayer(L.polyline(
            points.map(function(p) { return [p.lat, p.lon]; }),
            {color: '#1565c0', weight: 3, opacity: 0.7, interactive: false, pmIgnore: true}
        ));
    }
    points.forEach(function(p) {
        var badge = L.marker([p.lat, p.lon], {
            icon: L.divIcon({
                className: '',
                html: '<span class="trip-number' + (p.is_cache ? '' : ' trip-number-waypoint') +
                      '">' + escapeHtml(p.number) + '</span>',
                iconSize: null,
                iconAnchor: [-8, 22]    // beside the pin, at its top right
            }),
            title: p.number + '. ' + p.name,
            zIndexOffset: 2000,
            pmIgnore: true
        });
        // The pin itself may be hidden in a cluster.
        if (p.is_cache) badge.on('click', function() { onCacheMarkerClick(p.gc_code); });
        tripLayer.addLayer(badge);
    });
}

// ── Issue #1087: separation circles ──────────────────────────────────────────
//
// A circle of separationRadiusKm around every physical cache (marker._physical,
// at its displayed position) and around the physical stages/finals Python
// sends via setSeparationWaypoints(). Only drawn from SEPARATION_MIN_ZOOM and
// within the (padded) view — at 161 m they are specks when zoomed out. The
// map button switches them on/off; Python stores that choice.
var SEPARATION_MIN_ZOOM = 13;
var SEPARATION_STYLE = {color: '#e65100', weight: 1, fillColor: '#e65100',
                        fillOpacity: 0.08, interactive: false, pmIgnore: true};
var separationRadiusKm = 0;
var separationOn = false;
var separationWaypoints = [];   // [[lat, lon], …]
var separationLayer = L.layerGroup().addTo(map);
var separationControl = null;

L.Control.Separation = L.Control.extend({
    options: { position: 'topleft' },
    onAdd: function(map) {
        var container = L.DomUtil.create('div', 'leaflet-control-mapactions leaflet-bar');
        var btn = L.DomUtil.create('a', separationOn ? 'separation-on' : '', container);
        btn.innerHTML = '◯';
        btn.title = MAP_TIP_SEPARATION;
        btn.href = '#';
        btn.setAttribute('role', 'button');
        L.DomEvent.disableClickPropagation(btn);
        L.DomEvent.on(btn, 'click', function(e) {
            L.DomEvent.preventDefault(e);
            separationOn = !separationOn;
            if (separationOn) {
                L.DomUtil.addClass(btn, 'separation-on');
            } else {
                L.DomUtil.removeClass(btn, 'separation-on');
            }
            drawSeparationCircles();
            if (bridge) bridge.on_separation_toggled(separationOn);
        });
        return container;
    }
});

// Radius 0 hides the circles and the button.
function setSeparationConfig(radiusKm, on) {
    separationRadiusKm = radiusKm;
    separationOn = !!on;
    if (separationControl) {
        map.removeControl(separationControl);
        separationControl = null;
    }
    if (radiusKm > 0) {
        separationControl = new L.Control.Separation().addTo(map);
    }
    drawSeparationCircles();
}

function setSeparationWaypoints(points) {
    separationWaypoints = points || [];
    drawSeparationCircles();
}

function drawSeparationCircles() {
    separationLayer.clearLayers();
    if (!separationOn || !(separationRadiusKm > 0) || map.getZoom() < SEPARATION_MIN_ZOOM) {
        return;
    }
    var bounds = map.getBounds().pad(0.5);
    var options = L.extend({radius: separationRadiusKm * 1000}, SEPARATION_STYLE);
    var add = function(ll) {
        if (bounds.contains(ll)) separationLayer.addLayer(L.circle(ll, options));
    };
    Object.keys(markers).forEach(function(code) {
        if (markers[code]._physical) add(markers[code].getLatLng());
    });
    separationWaypoints.forEach(function(p) { add(L.latLng(p[0], p[1])); });
}

map.on('moveend', drawSeparationCircles);   // also fires after a zoom

// ── Draw tool (Line/Polygon filter) ──────────────────────────────────────────
//
// One user-drawn shape at a time, kept in drawLayer — separate from
// clusterGroup, so loadCaches() never touches it. drawMode is the LP filter
// mode: 'line' (one polyline), 'polygon' (one polygon) or 'points' (any
// number of markers). Every change the user makes is sent to Python as
// bridge.on_shape_changed('{"mode": …, "points": [[lat, lon], …]}');
// changes made from Python (loadShape/clearShape) are not echoed back.
//
// filterLayer holds the active Line/Polygon filter's shape: read-only,
// dashed, in another colour, below drawLayer so an edited copy shows on top.
var filterLayer = L.featureGroup().addTo(map);
var drawLayer = L.featureGroup().addTo(map);
var drawMode = null;
var drawEditable = true;
var GEOMAN_SHAPES = {line: 'Line', polygon: 'Polygon', points: 'Marker'};
var SHAPE_STYLE = {color: '#d81b60', weight: 3, fillColor: '#d81b60', fillOpacity: 0.12};
var FILTER_SHAPE_STYLE = {color: '#1e66f5', weight: 3, dashArray: '8, 6',
                          fillColor: '#1e66f5', fillOpacity: 0.06,
                          interactive: false, pmIgnore: true};

function makeDrawPointIcon() {
    return L.divIcon({
        className: '',
        html: '<div class="draw-point-marker"></div>',
        iconSize: [12, 12],
        iconAnchor: [6, 6]
    });
}

if (map.pm) {
    map.pm.setLang(GEOMAN_LANG);
    map.pm.setGlobalOptions({
        layerGroup: drawLayer,
        snappable: false,
        allowSelfIntersection: true,
        finishOn: 'dblclick',
        finishOnEnter: true,
        exitModeOnEscape: true,
        templineStyle: SHAPE_STYLE,
        hintlineStyle: {color: '#d81b60', dashArray: [5, 5]},
        pathOptions: SHAPE_STYLE,
        markerStyle: {icon: makeDrawPointIcon(), draggable: true}
    });

    map.on('pm:create', function(e) {
        var layer = e.layer;
        // A new line/polygon replaces the old shape; a new point joins the
        // other points.
        drawLayer.getLayers().forEach(function(old) {
            if (old !== layer && !(drawMode === 'points' && old instanceof L.Marker)) {
                drawLayer.removeLayer(old);
            }
        });
        watchShapeLayer(layer);
        if (drawMode !== 'points') map.pm.disableDraw();
        emitShape();
    });
}

function shapePoints() {
    var points = [];
    drawLayer.getLayers().forEach(function(layer) {
        if (layer instanceof L.Marker) {
            var ll = layer.getLatLng();
            points.push([ll.lat, ll.lng]);
        } else if (layer instanceof L.Polyline) {
            var lls = layer.getLatLngs();
            // L.Polygon nests its outer ring one level deeper.
            while (lls.length && Array.isArray(lls[0])) lls = lls[0];
            lls.forEach(function(ll) { points.push([ll.lat, ll.lng]); });
        }
    });
    return points;
}

function emitShape() {
    if (bridge) {
        bridge.on_shape_changed(JSON.stringify({mode: drawMode, points: shapePoints()}));
    }
}

function watchShapeLayer(layer) {
    layer.on('pm:edit pm:dragend', emitShape);
    if (layer instanceof L.Marker) {
        // Right-click removes a point. A marker's contextmenu doesn't
        // bubble up to the map's copy-coordinates menu.
        layer.on('contextmenu', function() {
            if (!drawEditable) return;
            drawLayer.removeLayer(layer);
            emitShape();
        });
    }
    setLayerEditable(layer, drawEditable);
}

function setLayerEditable(layer, editable) {
    if (!layer.pm) return;
    if (editable) {
        layer.pm.enable({draggable: true, allowSelfIntersection: true, snappable: false});
    } else {
        layer.pm.disable();
    }
}

// Start drawing a new shape. The current one stays until the new one is
// finished (in 'points' mode new points are added to it instead).
function startDraw(mode) {
    if (!map.pm || !GEOMAN_SHAPES[mode]) return;
    map.pm.disableDraw();
    drawMode = mode;
    map.pm.enableDraw(GEOMAN_SHAPES[mode], {continueDrawing: mode === 'points'});
}

function stopDraw() {
    if (map.pm) map.pm.disableDraw();
}

function loadShape(mode, points, fit) {
    stopDraw();
    drawLayer.clearLayers();
    drawMode = mode;
    if (!points || !points.length) return;
    var latlngs = points.map(function(p) { return L.latLng(p[0], p[1]); });
    var layers = [];
    if (mode === 'points') {
        latlngs.forEach(function(ll) {
            layers.push(L.marker(ll, {icon: makeDrawPointIcon()}));
        });
    } else if (mode === 'polygon') {
        layers.push(L.polygon(latlngs, SHAPE_STYLE));
    } else {
        layers.push(L.polyline(latlngs, SHAPE_STYLE));
    }
    layers.forEach(function(layer) {
        drawLayer.addLayer(layer);
        watchShapeLayer(layer);
    });
    if (fit) fitShape();
}

function fitShape() {
    try {
        var bounds = drawLayer.getBounds();
        if (bounds && bounds.isValid()) {
            map.fitBounds(bounds, {padding: [40, 40], maxZoom: 15});
        }
    } catch (e) {}
}

function clearShape() {
    stopDraw();
    drawLayer.clearLayers();
}

function setDrawEnabled(enabled) {
    drawEditable = !!enabled;
    if (!drawEditable) stopDraw();
    drawLayer.getLayers().forEach(function(layer) {
        setLayerEditable(layer, drawEditable);
    });
}

// Show the active filter's shape read-only (empty points: remove it).
function setFilterShape(mode, points) {
    filterLayer.clearLayers();
    if (!points || !points.length) return;
    var latlngs = points.map(function(p) { return L.latLng(p[0], p[1]); });
    if (mode === 'points') {
        latlngs.forEach(function(ll) {
            filterLayer.addLayer(L.circleMarker(ll, L.extend({}, FILTER_SHAPE_STYLE,
                {radius: 6, dashArray: null, fillOpacity: 0.5})));
        });
    } else if (mode === 'polygon') {
        filterLayer.addLayer(L.polygon(latlngs, FILTER_SHAPE_STYLE));
    } else {
        filterLayer.addLayer(L.polyline(latlngs, FILTER_SHAPE_STYLE));
    }
}

function setView(lat, lon, zoom) {
    map.setView([lat, lon], zoom);
}

// ── Hjælpefunktioner ──────────────────────────────────────────────────────────
// Issue #1444: *badge* is the corrected-coordinates badge HTML for the
// Official Geocaching icon set (a puzzle piece beside the icon) — empty for
// OpenSAK classic, which keeps the orange ring around the icon.
function makePinIcon(pinHtml, found, corrected, badge) {
    var wrapper = pinHtml;
    if (corrected) {
        var mark = badge ? badge : '<div class="cache-pin-corrected-ring"></div>';
        var end = wrapper.lastIndexOf('</div>');
        wrapper = wrapper.slice(0, end) + mark + wrapper.slice(end);
    }
    return L.divIcon({
        className: '',
        html: wrapper,
        iconSize: [32, 32],
        iconAnchor: [16, 16],
        popupAnchor: [0, -18]
    });
}

function makeHomeIcon() {
    return L.divIcon({
        className: '',
        html: '<div class="home-marker"></div>',
        iconSize: [16, 16],
        iconAnchor: [8, 8]
    });
}

// Cache/waypoint names, types and prefixes come from imported GPX/GSAK data
// written by cache owners — they must never reach the DOM as raw HTML.
function escapeHtml(value) {
    return String(value == null ? '' : value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function cachePopupHtml(c) {
    var coordNote = c.corrected
        ? '<br><span style="color:#e65100;font-size:11px">📍 ' + escapeHtml(c.corrected_label) + '</span>'
        : '';
    return '<b>' + escapeHtml(c.gc_code) + '</b><br>' +
        escapeHtml(c.name) + '<br>' +
        '<span style="color:HINT_TEXT_COLOR">' + escapeHtml(c.cache_type) +
        ' D' + escapeHtml(c.difficulty) + '/T' + escapeHtml(c.terrain) + '</span>' +
        coordNote;
}

// ── Public API kaldt fra Python ───────────────────────────────────────────────

// Data arguments arrive as plain JS literals (json.dumps() on the Python
// side), never as strings spliced into template literals — see _js_arg().
// *focusGcCode* (optional, #1328): show that cache (and the waypoint
// markers already drawn) once the markers are on the map, instead of
// fitting the map to all markers.
function loadCaches(caches, focusGcCode) {
    focusAfterLoad = focusGcCode || null;
    // Issue #718: any call to the general load path (filter change, table
    // refresh, etc.) means we're back in overview mode — clear any
    // leftover nearby-selection circle/label from loadNearbyCaches() below,
    // so it never lingers over an unrelated marker set.
    clearNearbyOverlay();
    restoreLiftedMarker();   // issue #1324: the old pin leaves the map too

    // Recreate the cluster group to avoid stale internal state from clearLayers()
    map.removeLayer(clusterGroup);
    clusterGroup = makeClusterGroup({
        chunkProgress: function(processed, total) {
            // Issue #630: chunkedLoading adds markers to the map in
            // background chunks (via requestAnimationFrame/setTimeout)
            // instead of all at once, so the post-load pan/fitBounds step
            // below can't run synchronously right after addLayers() — the
            // cluster bounds wouldn't include markers from chunks that
            // haven't been processed yet. chunkProgress fires repeatedly as
            // chunks complete; only act once every marker has been added.
            if (total > 0 && processed >= total) {
                afterCachesLoaded();
            }
        }
    });
    map.addLayer(clusterGroup);
    markers = {};
    separationWaypoints = [];   // Python sends the new set after this call

    var markerArray = [];
    caches.forEach(function(c) {
        if (!c.lat || !c.lon) return;

        var lat = c.corrected ? c.clat : c.lat;
        var lon = c.corrected ? c.clon : c.lon;
        var marker = L.marker([lat, lon], {
            icon: makePinIcon(c.pin_html, c.found, c.corrected, c.corrected_badge),
            title: c.name + (c.corrected ? ' 📍' : ''),
            pmIgnore: true
        });

        marker._physical = c.physical;
        marker.bindPopup(cachePopupHtml(c));
        bindCacheLabel(marker, c);

        marker.on('click', function() { onCacheMarkerClick(c.gc_code); });

        markers[c.gc_code] = marker;
        markerArray.push(marker);
    });

    // Issue #630: bulk-add via addLayers() instead of calling addLayer() once
    // per marker in the loop above. Leaflet.markercluster rebuilds its
    // spatial index on every single addLayer() call, which is dramatically
    // slower than the library's own bulk API at large marker counts — the
    // library's own recommendation for exactly this case.
    drawSeparationCircles();
    if (markerArray.length > 0) {
        clusterGroup.addLayers(markerArray);
    } else {
        // Nothing to chunk-load, so chunkProgress above will never fire —
        // run the pan/fitBounds step (or lack thereof) immediately instead.
        afterCachesLoaded();
    }
}

function afterCachesLoaded() {
    // Pan/zoom once every marker has actually been added to the map.
    var focus = focusAfterLoad;
    focusAfterLoad = null;
    if (window._panHomeAfterLoad) {
        window._panHomeAfterLoad = false;
        panToHome();
    } else if (focus && markers[focus]) {
        showFocusedCache(focus);
    } else if (AUTO_FIT_CACHES && Object.keys(markers).length > 0) {
        try {
            var bounds = clusterGroup.getBounds();
            if (bounds && bounds.isValid()) {
                map.fitBounds(bounds, {padding: [30, 30]});
            }
        } catch(e) {}
    }
}

function setHomeLocation(lat, lon, label) {
    if (homeMarker) map.removeLayer(homeMarker);
    homeMarker = L.marker([lat, lon], {
        icon: makeHomeIcon(),
        zIndexOffset: 1000,
        title: label,
        pmIgnore: true
    }).addTo(map);
    homeMarker.bindPopup('<b>' + escapeHtml(label) + '</b>');
}

// Issue #1324: a cache hidden in a cluster at the current zoom is lifted out
// of the cluster group and shown on its own, at its real position, while the
// rest of the cluster stays clustered. The map keeps the zoom the user chose
// (issue #744). Fanning the cluster out (spiderfy), as #744 first did, put
// every pin of a dense cluster on the map at a position that is not its own.
// Only one pin is lifted at a time; it goes back into the cluster group when
// another cache is selected, the clustering is toggled or the caches are
// reloaded.
var liftedMarker = null;

function liftOutOfCluster(marker) {
    if (liftedMarker === marker) return;
    restoreLiftedMarker();
    clusterGroup.removeLayer(marker);
    marker.setZIndexOffset(1000);
    marker.addTo(map);
    liftedMarker = marker;
}

// Put the lifted pin back into the cluster group. A pin that has been
// replaced in markers (updateCacheMarker) or dropped with the whole set
// (loadCaches) is only taken off the map.
function restoreLiftedMarker() {
    var marker = liftedMarker;
    if (!marker) return;
    liftedMarker = null;
    map.removeLayer(marker);
    marker.setZIndexOffset(0);
    var code = Object.keys(markers).find(function(k) { return markers[k] === marker; });
    if (code !== undefined) clusterGroup.addLayer(marker);
}

function panToCache(gcCode) {
    var marker = markers[gcCode];
    if (!marker) return;
    selectMarker(gcCode);

    // Issue #718 (Mike, Mac ARM, beta.7): selecting a new cache in the grid
    // updates the detail text but the map sometimes doesn't pan/pop up,
    // ~60% of the time. Root cause: Leaflet.markercluster's
    // zoomToShowLayer() registers a one-shot moveend/zoomend listener and
    // resolves it via that listener — but if this function is called again
    // (a new cache selected) before the previous call's listener has fired,
    // the plugin's internal bookkeeping can drop one of the two callbacks
    // silently (a known upstream race, worse here because WebEngine's
    // animation timing makes back-to-back selections more likely to
    // overlap — matches "fails about 60%+ of the time" on rapid grid
    // clicking). panRequestSeq ensures only the most recently requested
    // pan actually moves the map (a stale callback becomes a no-op instead
    // of yanking the view back to an old cache), and the setTimeout is a
    // safety net for when the plugin's callback never fires at all.
    var mySeq = ++panRequestSeq;
    var doPan = function() {
        if (mySeq !== panRequestSeq) return;  // superseded by a later selection
        try {
            // Issue #744: open the popup BEFORE panning. A popup's auto-pan
            // (which moves the map so the popup fits) starts by stopping
            // any pan that is running, so with panTo() first the map only
            // moved the few pixels the popup needed and the cache was not
            // centred. panTo() last wins and keeps the current zoom.
            if (marker._icon) {
                marker.openPopup();
            }
            // getLatLng() now, not when selected: a pin the user fanned out
            // by clicking a cluster sits at the end of its leg.
            map.panTo(marker.getLatLng());
        } catch (e) {
            // marker may have been invalidated during animation
        }
    };
    try {
        if (liftedMarker && liftedMarker !== marker) restoreLiftedMarker();
        if (liftedMarker === marker) {
            doPan();   // already shown on its own, outside the cluster group
        } else if (clusterAtCurrentZoom(marker)) {
            liftOutOfCluster(marker);
            doPan();
        } else {
            clusterGroup.zoomToShowLayer(marker, doPan);
        }
        setTimeout(doPan, 400);
    } catch (e) {
        doPan();
    }
}

// Issue #744: the cluster that hides *marker* at the current zoom, or null
// when the marker is not in a cluster at this zoom (it is shown on its own,
// or just outside the visible area).
function clusterAtCurrentZoom(marker) {
    if (marker._icon) return null;
    var zoom = Math.round(map.getZoom());
    var c = marker.__parent;
    if (!c || c._zoom < zoom) return null;
    while (c.__parent && c.__parent._zoom >= zoom) {
        c = c.__parent;
    }
    return c;
}

function selectMarker(gcCode) {
    // Reset previous
    if (selectedGcCode && markers[selectedGcCode]) {
        var prev = markers[selectedGcCode];
        var prevData = prev._cacheData;
        if (prevData) {
            prev.setIcon(makePinIcon(prevData.colour, prevData.found, prevData.corrected,
                                     prevData.corrected_badge));
        }
    }
    selectedGcCode = gcCode;
}

// ── Issue #1328: only the selected cache and its own waypoints ───────────────
// The waypoint markers go on the map first, so the view can be fitted to the
// cache and its waypoints together once the cache marker has been added.
function showSingleCache(caches, gcCode, wps) {
    showWaypointMarkers(wps, true);
    loadCaches(caches, gcCode);
}

function showFocusedCache(gcCode) {
    var marker = markers[gcCode];
    if (waypointMarkers.length === 0) {
        panToCache(gcCode);
        return;
    }
    selectMarker(gcCode);
    try {
        var group = L.featureGroup(waypointMarkers.concat([marker]));
        map.fitBounds(group.getBounds().pad(0.2), {maxZoom: 17});
    } catch (e) {
        panToCache(gcCode);
    }
}

// ── Issue #718: split-screen "nearby caches" view ────────────────────────────
//
// Called when a cache is selected in the table/detail panel — replaces
// whatever marker set is currently loaded with just that cache's
// neighbourhood (within radius_km, see get_nearby_caches() in
// filters/engine.py), draws a circle at radius_km so the user can see
// exactly where the view ends, and shows an optional "showing nearest X
// of Y" label when max_caches actually capped the result. Any subsequent
// call to loadCaches() (a normal overview refresh) clears this overlay —
// see the clearNearbyOverlay() call at the top of loadCaches() above.
function loadNearbyCaches(caches, centerLat, centerLon, radiusKm, gcCode, labelText) {
    loadCaches(caches);
    drawNearbyCircle(centerLat, centerLon, radiusKm);
    updateNearbyLabel(labelText);
    panToCache(gcCode);
}

function drawNearbyCircle(lat, lon, radiusKm) {
    clearNearbyCircle();
    if (!(radiusKm > 0)) return;
    nearbyCircle = L.circle([lat, lon], {
        radius: radiusKm * 1000,
        color: '#1976d2',
        weight: 2,
        fillColor: '#1976d2',
        fillOpacity: 0.05,
        interactive: false,
        pmIgnore: true
    }).addTo(map);
}

function clearNearbyCircle() {
    if (nearbyCircle) {
        map.removeLayer(nearbyCircle);
        nearbyCircle = null;
    }
}

function updateNearbyLabel(labelText) {
    clearNearbyLabel();
    if (!labelText) return;   // cap not reached — circle alone is the indicator
    var Label = L.Control.extend({
        options: { position: 'bottomleft' },
        onAdd: function() {
            var div = L.DomUtil.create('div', 'leaflet-control-nearbylabel');
            div.textContent = labelText;
            return div;
        }
    });
    nearbyLabelControl = new Label().addTo(map);
}

function clearNearbyLabel() {
    if (nearbyLabelControl) {
        map.removeControl(nearbyLabelControl);
        nearbyLabelControl = null;
    }
}

function clearNearbyOverlay() {
    clearNearbyCircle();
    clearNearbyLabel();
}

function fitAllMarkers() {
    if (Object.keys(markers).length > 0) {
        try {
            var bounds = clusterGroup.getBounds();
            if (bounds && bounds.isValid()) {
                map.fitBounds(bounds, {padding: [30, 30]});
            }
        } catch (e) {
            // cluster not yet ready — skip fit
        }
    }
}

function panToHome() {
    if (homeMarker) {
        map.panTo(homeMarker.getLatLng());
        map.setZoom(12);
    }
}

function clearWaypointMarkers() {
    waypointMarkers.forEach(function(m) { map.removeLayer(m); });
    waypointMarkers = [];
}

// *noFit* (#1328): leave the view alone — showSingleCache() fits it to the
// cache and its waypoints together.
function showWaypointMarkers(wps, noFit) {
    clearWaypointMarkers();
    wps.forEach(function(wp) {
        // Issue #546: hidden/unset coordinates come through as 0/0 (e.g.
        // finale waypoints with hidden coords after a GSAK import) — a
        // marker at null-island is never meaningful, and including it in
        // the bounds below made the map zoom out to show the whole world
        // instead of the cache's actual waypoints.
        if (!wp.lat || !wp.lon) return;
        var prefix = escapeHtml(wp.prefix);
        var icon = L.divIcon({
            className: '',
            html: '<div class="waypoint-marker">' + prefix + '</div>',
            iconSize: [22, 22],
            iconAnchor: [11, 11],
            popupAnchor: [0, -13]
        });
        var label = '[' + wp.prefix + '] ' + (wp.wp_type || '');
        var popup = '<b>[' + prefix + ']</b> ' + escapeHtml(wp.wp_type) + (wp.name ? '<br>' + escapeHtml(wp.name) : '');
        var m = L.marker([wp.lat, wp.lon], {icon: icon, title: label, pmIgnore: true});
        m.bindPopup(popup);
        m.addTo(map);
        waypointMarkers.push(m);
    });
    if (waypointMarkers.length > 0 && !noFit) {
        try {
            var group = L.featureGroup(waypointMarkers);
            map.fitBounds(group.getBounds().pad(0.5));
        } catch(e) {}
    }
}

function updateCacheMarker(c) {
    if (liftedMarker && liftedMarker === markers[c.gc_code]) restoreLiftedMarker();   // issue #1324
    if (markers[c.gc_code]) {
        clusterGroup.removeLayer(markers[c.gc_code]);
        delete markers[c.gc_code];
    }
    if (!c.lat && !c.lon) return;

    var lat = c.corrected ? c.clat : c.lat;
    var lon = c.corrected ? c.clon : c.lon;
    var marker = L.marker([lat, lon], {
        icon: makePinIcon(c.pin_html, c.found, c.corrected, c.corrected_badge),
        title: c.name + (c.corrected ? ' 📍' : ''),
        pmIgnore: true
    });

    marker._physical = c.physical;
    marker.bindPopup(cachePopupHtml(c));
    bindCacheLabel(marker, c);

    marker.on('click', function() { onCacheMarkerClick(c.gc_code); });

    markers[c.gc_code] = marker;
    clusterGroup.addLayer(marker);
    drawSeparationCircles();
    // Issue #474: a plain map.panTo() here only moves the view centre —
    // if the (possibly far-away) new location sits inside an unopened
    // cluster at the current zoom, the pin stays invisible. Reuse
    // panToCache()'s clusterGroup.zoomToShowLayer() reveal so the marker
    // is actually visible, exactly as when selecting a cache in the table.
    panToCache(c.gc_code);
}
</script>
</body>
</html>
"""  # i18n: ignore — Danish JS comments in the template, not shown to users


# ── Map widget ────────────────────────────────────────────────────────────────

class MapWidget(QWidget):
    """
    Interaktivt OSM kort.
    Sender cache_selected signal når en pin klikkes.
    """

    cache_selected = Signal(str)   # gc_code
    set_corrected_requested = Signal(str, float, float)  # gc_code, lat, lon
    maximize_requested = Signal()
    popout_requested = Signal()
    # The user drew, edited or removed the shape: mode, [(lat, lon), …]
    shape_changed = Signal(str, object)
    # "Filter by this shape" in the draw/right-click menu: mode, points
    filter_by_shape_requested = Signal(str, object)
    # The single cache button was clicked (#1328); already saved in settings
    single_cache_toggled = Signal(bool)
    # Trip mode (#1525): the button was clicked; a cache was clicked while on
    trip_mode_toggled = Signal(bool)
    trip_cache_clicked = Signal(str)   # gc_code

    def __init__(self, parent=None, *, map_actions: bool = True,
                 draw_button: bool = False, auto_fit_caches: bool = True,
                 center: Optional[Point] = None, single_cache_button: bool = False,
                 trip_button: bool = False):
        """*map_actions* shows the maximize/pop-out (and draw) buttons;
        *draw_button* adds the draw button with its menu (the main map);
        *auto_fit_caches* zooms to the caches after every load; *center*
        is where the map opens instead of Home; *single_cache_button* adds
        the "selected cache only" on/off button (the main map, #1328);
        *trip_button* adds the trip mode on/off button (the main map, #1525)."""
        super().__init__(parent)
        self._caches: list[Cache] = []
        # The caches last sent to the page — load_caches()' set, or the
        # nearby set from show_nearby_for_selection(). Their physical
        # stages/finals get separation circles (#1087).
        self._shown_caches: list[Cache] = []
        self._ready = False
        self._cleaned = False
        self._pending_caches: Optional[list[Cache]] = None
        self._pending_refresh = None
        self._pending_home = None
        self._last_selected_gc: str = ""   # senest valgte cache via pin-klik
        self._map_actions = map_actions
        self._draw_button = draw_button
        self._single_cache_button = single_cache_button
        self._trip_button = trip_button
        # Session only: a mode that changes what a click does should not be a
        # surprise after a restart. Kept here so it survives reload_map().
        self._trip_mode = False
        self._trip_route: list[dict] = []
        # #1328: waypoints of the cache shown by show_single_cache() — they
        # stay on the map when the Waypoints tab is left. None otherwise.
        self._single_cache_wps: Optional[list[dict]] = None
        self._waypoints_tab_open = False
        self._extra_waypoints: list[dict] = []
        self._extra_waypoints_fit = False
        self._auto_fit_caches = auto_fit_caches
        self._center = center
        # The drawn shape, kept here so it survives reload_map() (re-sent in
        # _on_leaflet_ready). Session only — never saved.
        self._shape_mode: Optional[str] = None
        self._shape_points: list[Point] = []
        self._fit_shape_pending = False
        # The active Line/Polygon filter's shape, shown read-only (and re-sent
        # after a reload like the drawn one).
        self._filter_shape: Optional[tuple[str, list[Point]]] = None
        self._pending_draw_mode: Optional[str] = None
        self._draw_enabled = True
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Under test (OPENSAK_DISABLE_WEBENGINE) oprettes INGEN QtWebEngine —
        # Chromium er ustabilt i headless CI og crasher (SIGTRAP). Kortet er ikke
        # genstand for e2e-testene, så vi viser en placeholder. Alle kort-metoder
        # no-op'er fordi _page er None og _ready forbliver False.
        from opensak.gui._headless import webengine_disabled
        if webengine_disabled():
            from PySide6.QtWidgets import QLabel
            self._profile = None
            self._page = None
            self._view = None
            self._channel = None
            self._bridge = MapBridge()
            self._bridge.cache_clicked.connect(self.cache_selected)
            self._bridge.maximize_clicked.connect(self.maximize_requested)
            self._bridge.popout_clicked.connect(self.popout_requested)
            self._bridge.draw_clicked.connect(self._show_draw_menu)
            self._bridge.shape_changed.connect(self._on_shape_changed)
            self._bridge.clustering_toggled.connect(self._on_clustering_toggled)
            self._bridge.separation_toggled.connect(self._on_separation_toggled)
            self._bridge.base_layer_changed.connect(self._on_base_layer_changed)
            self._bridge.single_cache_toggled.connect(self._on_single_cache_toggled)
            self._bridge.trip_mode_toggled.connect(self._on_trip_mode_toggled)
            self._bridge.trip_cache_clicked.connect(self.trip_cache_clicked)
            self._ready = False
            layout.addWidget(QLabel("Map disabled (headless test mode)"))  # i18n: ignore — tests only
            return

        # Kortet har sin egen profil så TileInterceptor ikke påvirker andre
        # QWebEngineView instanser (fx beskrivelsespanelet). Dette løser et
        # Windows 11-specifikt problem hvor den globale defaultProfile
        # interceptor blokerede setHtml() i cache_detail.py.
        # #1111: én persistent profil delt af alle kort (tile-cache på disk),
        # se map_profile.py. Frigives i _cleanup_webengine().
        self._profile = map_profile.acquire(QWebEngineProfile)

        self._page = QWebEnginePage(self._profile)
        self._view = QWebEngineView()
        self._view.setPage(self._page)

        # Sæt op WebChannel til Python ↔ JS kommunikation
        self._channel = QWebChannel()
        self._bridge = MapBridge()
        self._bridge.cache_clicked.connect(self.cache_selected)
        self._bridge.map_right_clicked.connect(self._on_map_right_click)
        self._bridge.maximize_clicked.connect(self.maximize_requested)
        self._bridge.popout_clicked.connect(self.popout_requested)
        self._bridge.draw_clicked.connect(self._show_draw_menu)
        self._bridge.shape_changed.connect(self._on_shape_changed)
        self._bridge.clustering_toggled.connect(self._on_clustering_toggled)
        self._bridge.separation_toggled.connect(self._on_separation_toggled)
        self._bridge.base_layer_changed.connect(self._on_base_layer_changed)
        self._bridge.single_cache_toggled.connect(self._on_single_cache_toggled)
        self._bridge.trip_mode_toggled.connect(self._on_trip_mode_toggled)
        self._bridge.trip_cache_clicked.connect(self.trip_cache_clicked)
        self._channel.registerObject("bridge", self._bridge)
        self._page.setWebChannel(self._channel)

        # Load kortet
        self._page.loadFinished.connect(self._on_load_finished)
        self._ready = False
        import time
        from opensak.gui.settings import get_settings
        s = get_settings()
        init_lat, init_lon = self._center or (s.home_lat, s.home_lon)
        html = self._render_map_html(init_lat, init_lon, **self._html_options())
        self._page.setHtml(html, QUrl(f"qrc:///{int(time.time())}"))

        layout.addWidget(self._view)

        # Tilmeld nedlukningsoprydning så page slettes FØR profil
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._cleanup_webengine)

    def _on_load_finished(self, ok: bool) -> None:
        if not ok or self._page is None:
            return
        # loadFinished fyres flere gange — tjek Leaflet er klar
        self._page.runJavaScript(
            "typeof L !== 'undefined' && typeof loadCaches === 'function'",
            self._on_leaflet_ready
        )

    def _on_leaflet_ready(self, ready: bool) -> None:
        if not ready or self._ready:
            return
        self._ready = True

        # Sæt home-markør (kortet er allerede centreret via INIT_LAT/LON)
        from opensak.gui.settings import get_settings
        s = get_settings()
        home_label = s.active_home_name or tr("map_home_label")
        self._run_js(f"setHomeLocation({s.home_lat}, {s.home_lon}, {_js_arg(home_label)})")
        self._run_js(
            f"setSeparationConfig({s.map_separation_radius_km}, "
            f"{_js_arg(s.map_separation_circles)})"
        )

        # Indlæs ventende caches
        if self._pending_caches is not None:
            self._do_load_caches(self._pending_caches)
            self._pending_caches = None
        if self._extra_waypoints:
            self._draw_extra_waypoints()
        if self._trip_route:
            self._draw_trip_route()

        # The shapes live in the page — put them back after a (re)load.
        if self._filter_shape is not None:
            self._run_js(
                f"setFilterShape({_js_arg(self._filter_shape[0])}, "
                f"{_js_arg(self._filter_shape[1])})"
            )
        if self._shape_mode is not None:
            self._run_js(
                f"loadShape({_js_arg(self._shape_mode)}, {_js_arg(self._shape_points)}, "
                f"{_js_arg(self._fit_shape_pending)})"
            )
        self._fit_shape_pending = False
        if not self._draw_enabled:
            self._run_js("setDrawEnabled(false)")
        elif self._pending_draw_mode is not None:
            self._run_js(f"startDraw({_js_arg(self._pending_draw_mode)})")
        self._pending_draw_mode = None

        # Kald pending refresh callback
        if self._pending_refresh is not None:
            cb = self._pending_refresh
            self._pending_refresh = None
            cb()

    def _html_options(self) -> dict:
        # Issue #1087: clustering and labels are read here, so the reload
        # after Settings → OK (reload_map) applies them to the open map.
        from opensak.gui.settings import get_settings
        s = get_settings()
        # #747: the base maps too — Settings → OK switches them on/off.
        from opensak.gui.map_layers import available_layers, layer_js_defs
        keys = s.map_api_keys
        layers = layer_js_defs(available_layers(s.map_base_layers, keys))
        return {"map_actions": self._map_actions, "draw_button": self._draw_button,
                "auto_fit_caches": self._auto_fit_caches,
                "clustering": s.map_clustering, "cluster_radius": s.map_cluster_radius,
                "label_mode": s.map_labels,
                "base_layers": layers, "active_base_layer": s.map_base_layer,
                "single_cache_button": self._single_cache_button,
                "single_cache": self._single_cache_button and s.map_single_cache,
                "trip_button": self._trip_button, "trip_mode": self._trip_mode}

    @staticmethod
    def _render_map_html(lat: float, lon: float, *, map_actions: bool = True,
                         draw_button: bool = False, auto_fit_caches: bool = True,
                         clustering: bool = True, cluster_radius: int = 40,
                         label_mode: str = "off",
                         base_layers: Optional[list[dict]] = None,
                         active_base_layer: str = "",
                         single_cache_button: bool = False,
                         single_cache: bool = False,
                         trip_button: bool = False, trip_mode: bool = False) -> str:
        """Render MAP_HTML template with dynamic values and localized tooltips.

        *base_layers* are map_layers.layer_js_defs() entries (default:
        OpenStreetMap only); *active_base_layer* is the id shown first."""
        import opensak.utils.flags as flags
        from opensak.gui import map_layers
        if not base_layers:
            base_layers = map_layers.layer_js_defs(
                map_layers.available_layers([map_layers.DEFAULT_LAYER], {})
            )
        html = MAP_HTML.replace("INIT_LAT", str(lat))
        html = html.replace("INIT_LON", str(lon))
        html = html.replace("INIT_ZOOM", "12")
        html = html.replace("MAP_POPOUT_ENABLED", "true" if flags.map_popout else "false")
        html = html.replace("MAP_ACTIONS_ENABLED", "true" if map_actions else "false")
        html = html.replace("MAP_DRAW_BUTTON", "true" if draw_button else "false")
        html = html.replace("AUTO_FIT_CACHES", "true" if auto_fit_caches else "false")
        html = html.replace("MAP_CLUSTERING_ON", "true" if clustering else "false")
        html = html.replace("MAP_CLUSTER_RADIUS", str(max(1, int(cluster_radius))))
        html = html.replace("MAP_LABEL_MODE", _js_inline_arg(label_mode))
        html = html.replace("MAP_SINGLE_CACHE_BUTTON", "true" if single_cache_button else "false")
        html = html.replace("MAP_SINGLE_CACHE_ON", "true" if single_cache else "false")
        html = html.replace("MAP_TRIP_BUTTON", "true" if trip_button else "false")
        html = html.replace("MAP_TRIP_MODE_ON", "true" if trip_mode else "false")
        html = html.replace("GEOMAN_LANG", _js_inline_arg(_geoman_lang()))
        # Issue #806: HINT_TEXT_COLOR is a template token, not a JS symbol —
        # it must be resolved to a literal hex value here in Python before
        # the HTML is handed to QtWebEngine, same as the other INIT_/MAP_
        # tokens above. Calling hint_text_color() directly inside the JS
        # source (as opposed to here) throws "hint_text_color is not
        # defined", since that function only exists on the Python side.
        html = html.replace("HINT_TEXT_COLOR", hint_text_color())
        # Issue #1094: translated tooltips are inserted as complete JS string
        # literals (the template has no quotes around these tokens), so a
        # translation containing ' " \ or </script> cannot break the map's
        # JavaScript. Substituted last, so token names that happen to occur
        # inside a translation are never rewritten by a later replace().
        html = html.replace(
            "MAP_TIP_MAXIMIZE", _js_inline_arg(tr("toolbar_maximize_map_tooltip"))
        )
        html = html.replace(
            "MAP_TIP_POPOUT", _js_inline_arg(tr("toolbar_popout_map_tooltip"))
        )
        html = html.replace("MAP_TIP_DRAW", _js_inline_arg(tr("map_draw_tooltip")))
        html = html.replace("MAP_TILES_OFFLINE", _js_inline_arg(tr("map_tiles_offline")))
        html = html.replace(
            "MAP_TIP_CLUSTERING", _js_inline_arg(tr("map_clustering_tooltip"))
        )
        html = html.replace(
            "MAP_TIP_SEPARATION", _js_inline_arg(tr("map_separation_tooltip"))
        )
        html = html.replace(
            "MAP_TIP_SINGLE_CACHE", _js_inline_arg(tr("map_single_cache_tooltip"))
        )
        html = html.replace("MAP_TIP_TRIP_MODE", _js_inline_arg(tr("map_trip_mode_tooltip")))
        # #747: layer names hold translated text too — substituted last.
        html = html.replace("MAP_ACTIVE_BASE_LAYER", _js_inline_arg(active_base_layer))
        html = html.replace("MAP_BASE_LAYERS", _js_inline_arg(base_layers))
        return html

    def _run_js(self, js: str) -> None:
        """Kør JavaScript i kortvisningen."""
        if self._page is None:
            return  # headless/test mode — no WebEngine
        self._page.runJavaScript(js)

    def loaded_caches(self) -> list[Cache]:
        """The caches last passed to load_caches()."""
        return self._caches

    def load_caches(self, caches: list[Cache]) -> None:
        """Indlæs caches på kortet."""
        self._caches = caches
        if self._ready:
            self._do_load_caches(caches)
        else:
            self._pending_caches = caches

    def _build_marker_data(self, caches: list[Cache]) -> list[dict]:
        """Shared marker-payload builder for load_caches()/show_nearby_for_selection()
        — see #718's docstring on show_nearby_for_selection() for why the
        latter needed this factored out rather than duplicated."""
        from opensak.gps.garmin import _effective_coords
        data = []
        for c in caches:
            if c.latitude is None or c.longitude is None:
                continue
            note = getattr(c, "user_note", None)
            has_corrected = bool(note and getattr(note, "is_corrected", False))
            eff_lat, eff_lon = _effective_coords(c)
            data.append({
                "gc_code":        c.gc_code,
                "name":           c.name or "",
                "cache_type":     c.cache_type or "",
                "difficulty":     c.difficulty or 0,
                "terrain":        c.terrain or 0,
                "lat":            c.latitude,
                "lon":            c.longitude,
                "clat":           eff_lat,
                "clon":           eff_lon,
                "corrected":      has_corrected,
                "corrected_label": tr("detail_corrected_coords"),
                "corrected_badge": _get_corrected_badge() if has_corrected else "",
                "pin_html":       _pin_html_for(c),
                "found":          c.found,
                "physical":       c.cache_type in PHYSICAL_CACHE_TYPES,
            })
        return data

    def _do_load_caches(self, caches: list[Cache]) -> None:
        self._leave_single_cache()
        data = self._build_marker_data(caches)
        self._run_js(f"loadCaches({_js_arg(data)})")
        self._shown_caches = caches
        self._send_separation_waypoints()

    def _send_separation_waypoints(self) -> None:
        """Send the physical stages/finals of the shown caches to the page
        for their separation circles (#1087) — only while the circles are
        on, so the query never runs for a map that doesn't show them."""
        from opensak.gui.settings import get_settings
        s = get_settings()
        if not (s.map_separation_circles and s.map_separation_radius_km > 0):
            return
        ids = [c.id for c in self._shown_caches
               if c.cache_type in PHYSICAL_CACHE_TYPES and getattr(c, "id", None) is not None]
        if not ids:
            return
        from opensak.db.database import get_session
        from opensak.filters.engine import physical_waypoint_coords
        with get_session() as session:
            points = physical_waypoint_coords(session, ids)
        self._run_js(f"setSeparationWaypoints({_js_arg(points)})")

    def _on_separation_toggled(self, on: bool) -> None:
        from opensak.gui.settings import get_settings
        get_settings().map_separation_circles = on
        if on:
            self._send_separation_waypoints()

    def show_nearby_for_selection(
        self,
        cache: Cache,
        nearby_caches: list[Cache],
        radius_km: float,
        label_text: str,
    ) -> None:
        """Issue #718: replace the currently-loaded marker set with just
        *cache*'s neighbourhood (already computed by
        filters.engine.get_nearby_caches() and passed in as
        *nearby_caches*) — independent of the overview map's own
        map_max_caches cap. Draws a radius circle at radius_km around
        *cache* so the user can see exactly where the view ends (Mike
        Wood's suggestion on #718), and shows *label_text* (pre-formatted
        by the caller, e.g. "Showing nearest 500 of 1,240 within 2 km")
        only when it's non-empty — the caller passes "" when max_caches
        didn't actually cap the result, so the circle alone is the
        indicator in the common case, matching the agreed UX.

        Issue #748: the circle is centred on *cache*'s effective_coords()
        (corrected coordinates when set) rather than its raw
        latitude/longitude, matching where markers are actually plotted
        (loadCaches() JS: `c.corrected ? c.clat : c.lat`) — a cache with
        corrected coordinates set previously got a circle centred on its
        posted location while its own marker (and any neighbours') could
        render at a corrected position outside that circle.

        Requires the map to already be ready/loaded — unlike load_caches(),
        this deliberately does not queue itself for the not-yet-ready case:
        selecting a cache before the map has finished loading is an edge
        case not worth the extra state, and the general load_caches()
        pending-queue path already covers the startup race for the
        overview map that matters in practice.
        """
        if not self._ready:
            return
        from opensak.filters.engine import effective_coords
        center_lat, center_lon = effective_coords(cache)
        if center_lat is None or center_lon is None:
            return
        self._leave_single_cache()
        data = self._build_marker_data(nearby_caches)
        self._run_js(
            f"loadNearbyCaches({_js_arg(data)}, {center_lat}, {center_lon}, "
            f"{radius_km}, {_js_arg(cache.gc_code)}, {_js_arg(label_text)})"
        )
        self._shown_caches = nearby_caches
        self._send_separation_waypoints()

    def show_single_cache(self, cache: Cache) -> None:
        """Issue #1328: show only *cache* and its own waypoints — no other
        caches, no radius circle — and fit the map to them. Like
        show_nearby_for_selection(), it does nothing before the map is ready.
        The waypoints stay on the map when the Waypoints tab is left."""
        if not self._ready:
            return
        wps = waypoint_marker_data(getattr(cache, "waypoints", None) or [])
        data = self._build_marker_data([cache])
        self._single_cache_wps = wps
        self._run_js(
            f"showSingleCache({_js_arg(data)}, {_js_arg(cache.gc_code)}, {_js_arg(wps)})"
        )
        self._shown_caches = [cache]
        self._send_separation_waypoints()

    def _leave_single_cache(self) -> None:
        """Other caches replace the single cache view: its waypoints go
        too, unless the Waypoints tab shows them anyway."""
        if self._single_cache_wps is None:
            return
        self._single_cache_wps = None
        if not self._waypoints_tab_open:
            self._run_js("clearWaypointMarkers()")

    def pan_to_cache(self, gc_code: GcCode) -> None:
        """Centrér kortet på en bestemt cache."""
        if self._ready:
            self._run_js(f"panToCache({_js_arg(gc_code)})")



    def show_waypoint_markers(self, waypoints_json: str) -> None:
        """Render child waypoint markers on the map (called when Waypoints tab is activated)."""
        self._waypoints_tab_open = True
        if not self._ready:
            return
        # Round-trip through json so only well-formed JSON reaches the page.
        self._run_js(f"showWaypointMarkers({_js_arg(json.loads(waypoints_json))})")

    def set_extra_waypoints(self, waypoints: list[dict], fit: bool = False) -> None:
        """Show *waypoints* next to the loaded caches, for a map without a
        details panel (the trip preview, #1525). Kept until the page is ready.
        *fit* zooms to them; otherwise the view stays on the caches."""
        self._extra_waypoints = waypoints
        self._extra_waypoints_fit = fit
        if self._ready:
            self._draw_extra_waypoints()

    def _draw_extra_waypoints(self) -> None:
        self._run_js(
            f"showWaypointMarkers({_js_arg(self._extra_waypoints)}, "
            f"{_js_arg(not self._extra_waypoints_fit)})"
        )

    @property
    def trip_mode(self) -> bool:
        """True while clicks add caches to the trip (#1525)."""
        return self._trip_mode

    def set_trip_route(self, points: list[dict]) -> None:
        """Number the stops of a trip and connect them (#1525): *points* from
        trips.route_points(), [] for none. Kept until the page is ready."""
        self._trip_route = points
        if self._ready:
            self._draw_trip_route()

    def _draw_trip_route(self) -> None:
        self._run_js(f"setTripRoute({_js_arg(self._trip_route)})")

    def _on_trip_mode_toggled(self, on: bool) -> None:
        self._trip_mode = on
        self.trip_mode_toggled.emit(on)

    def clear_waypoint_markers(self) -> None:
        """Remove all waypoint markers (called when Waypoints tab is left)."""
        self._waypoints_tab_open = False
        if self._single_cache_wps is not None:
            return   # #1328: the single cache view keeps its waypoints
        if self._ready:
            self._run_js("clearWaypointMarkers()")

    def fit_all(self) -> None:
        if self._ready:
            self._run_js("fitAllMarkers()")

    def update_cache(self, cache: Cache) -> None:
        """Refresh a single cache marker without reloading the whole map."""
        if not self._ready:
            return
        from opensak.gps.garmin import _effective_coords
        note = getattr(cache, "user_note", None)
        has_corrected = bool(note and getattr(note, "is_corrected", False))
        eff_lat, eff_lon = _effective_coords(cache)
        data = {
            "gc_code":         cache.gc_code,
            "name":            cache.name or "",
            "cache_type":      cache.cache_type or "",
            "difficulty":      cache.difficulty or 0,
            "terrain":         cache.terrain or 0,
            "lat":             cache.latitude,
            "lon":             cache.longitude,
            "clat":            eff_lat,
            "clon":            eff_lon,
            "corrected":       has_corrected,
            "corrected_label": tr("detail_corrected_coords"),
            "corrected_badge": _get_corrected_badge() if has_corrected else "",
            "pin_html":        _pin_html_for(cache),
            "found":           cache.found,
            "physical":        cache.cache_type in PHYSICAL_CACHE_TYPES,
        }
        self._run_js(f"updateCacheMarker({_js_arg(data)})")

    def is_ready(self) -> bool:
        return self._ready

    def set_pending_refresh(self, callback) -> None:
        self._pending_refresh = callback

    def update_home(self) -> None:
        """Opdatér home-markøren på kortet."""
        from opensak.gui.settings import get_settings
        s = get_settings()
        if self._ready:
            home_label = s.active_home_name or tr("map_home_label")
            self._run_js(f"setHomeLocation({s.home_lat}, {s.home_lon}, {_js_arg(home_label)})")

    def pan_to_location(self, lat: float, lon: float, label: str) -> None:
        """Pan kortet til en specifik koordinat."""
        if self._ready:
            self._run_js(f"setHomeLocation({lat}, {lon}, {_js_arg(label)})")
            self._run_js("panToHome()")

    def reload_map(self, refresh_callback=None) -> None:
        """Genindlæs kort HTML med aktuelle koordinater."""
        self._pending_refresh = refresh_callback
        if self._page is None:
            return  # headless/test mode — no WebEngine
        # Genindlæs setHtml (koordinater hentes fra settings)
        import time
        from opensak.gui.settings import get_settings
        s = get_settings()
        init_lat, init_lon = self._center or (s.home_lat, s.home_lon)
        html = self._render_map_html(init_lat, init_lon, **self._html_options())
        self._ready = False
        self._page.setHtml(html, QUrl(f"qrc:///{int(time.time())}"))

    def pan_to_home(self) -> None:
        if self._ready:
            self._run_js("panToHome()")

    # ── Drawn shape (Line/Polygon filter) ─────────────────────────────────────

    def shape(self) -> Optional[tuple[str, list[Point]]]:
        """The drawn shape as (mode, points), or None when there is none."""
        if self._shape_mode is None or not self._shape_points:
            return None
        return self._shape_mode, list(self._shape_points)

    def shape_is_valid(self) -> bool:
        """True when the shape has enough points for its mode (LP_MIN_POINTS)."""
        shape = self.shape()
        return shape is not None and len(shape[1]) >= LP_MIN_POINTS[shape[0]]

    def load_shape(self, mode: str, points: list[Point], fit: bool = True) -> None:
        """Show (mode, points) as the editable shape, replacing any other;
        *fit* zooms the map to it."""
        if mode not in LP_MODES:
            raise ValueError(f"mode must be one of {LP_MODES}, got {mode!r}")
        self._shape_mode = mode
        self._shape_points = [(float(lat), float(lon)) for lat, lon in points]
        if self._ready:
            self._run_js(
                f"loadShape({_js_arg(mode)}, {_js_arg(self._shape_points)}, {_js_arg(fit)})"
            )
        else:
            self._fit_shape_pending = fit

    def start_draw(self, mode: str) -> None:
        """Let the user draw a new shape of *mode* (in "points" mode: add
        points to the current ones)."""
        if mode not in LP_MODES:
            raise ValueError(f"mode must be one of {LP_MODES}, got {mode!r}")
        if self._shape_mode != mode:
            # Keep the points, so a mode switch never loses the shape.
            self.load_shape(mode, self._shape_points, fit=False)
        if self._ready:
            self._run_js(f"startDraw({_js_arg(mode)})")
        else:
            self._pending_draw_mode = mode

    def clear_shape(self) -> None:
        """Remove the drawn shape."""
        had_shape = self.shape() is not None
        self._shape_mode = None
        self._shape_points = []
        if self._ready:
            self._run_js("clearShape()")
        if had_shape:
            self.shape_changed.emit("", [])

    def set_draw_enabled(self, enabled: bool) -> None:
        """Allow (True) or block (False) editing the drawn shape."""
        self._draw_enabled = bool(enabled)
        if self._ready:
            self._run_js(f"setDrawEnabled({_js_arg(self._draw_enabled)})")

    def filter_shape(self) -> Optional[tuple[str, list[Point]]]:
        """The active filter's shape as (mode, points), or None."""
        if self._filter_shape is None:
            return None
        return self._filter_shape[0], list(self._filter_shape[1])

    def set_filter_shape(self, mode: Optional[str], points: Optional[list[Point]] = None) -> None:
        """Show the active Line/Polygon filter's shape read-only; *mode*
        None (or no points) removes it."""
        if mode is not None and mode not in LP_MODES:
            raise ValueError(f"mode must be one of {LP_MODES}, got {mode!r}")
        pts = [(float(lat), float(lon)) for lat, lon in (points or [])]
        shape = (mode, pts) if mode is not None and pts else None
        if shape == self._filter_shape:
            return  # called on every cache reload — skip the no-op JS call
        self._filter_shape = shape
        if self._ready:
            if shape is None:
                self._run_js("setFilterShape(null, [])")
            else:
                self._run_js(f"setFilterShape({_js_arg(shape[0])}, {_js_arg(shape[1])})")

    def edit_filter_shape(self) -> None:
        """Load the active filter's shape as the editable shape, so it can be
        changed and applied again with "Filter by this shape"."""
        if self._filter_shape is not None:
            mode, points = self._filter_shape
            self.load_shape(mode, points, fit=True)
            self.shape_changed.emit(mode, list(points))

    def set_view(self, lat: float, lon: float, zoom: int = 13) -> None:
        if self._ready:
            self._run_js(f"setView({lat}, {lon}, {int(zoom)})")

    def _on_base_layer_changed(self, layer_id: str) -> None:
        """#747: remember the base map chosen in the layer switcher; every
        map (main, split-screen, pop-out) opens with it next time."""
        from opensak.gui.map_layers import get_layer
        if get_layer(layer_id) is None:
            return
        from opensak.gui.settings import get_settings
        get_settings().map_base_layer = layer_id

    def _on_clustering_toggled(self, on: bool) -> None:
        """The map button already regrouped the pins; remember the choice
        for the next map load (#1087)."""
        from opensak.gui.settings import get_settings
        get_settings().map_clustering = on

    def _on_single_cache_toggled(self, on: bool) -> None:
        """The map button switched "selected cache only" (#1328): remember
        it and let the main window reload the map for the current selection."""
        from opensak.gui.settings import get_settings
        get_settings().map_single_cache = on
        self.single_cache_toggled.emit(on)

    def _on_shape_changed(self, shape_json: str) -> None:
        parsed = _parse_shape_json(shape_json)
        if parsed is None:
            return
        mode, points = parsed
        self._shape_mode = mode if points else None
        self._shape_points = points
        self.shape_changed.emit(mode if points else "", points)

    def _shape_text(self) -> str:
        shape = self.shape()
        return format_points_text(*shape) if shape else ""

    def _copy_shape_text(self) -> None:
        text = self._shape_text()
        if text:
            QApplication.clipboard().setText(text)

    def _add_shape_actions(self, menu: QMenu) -> dict:
        """Add "Edit filter shape / Copy as text / Filter by this shape /
        Clear" to *menu*; returns {action: callback}."""
        has_shape = self.shape() is not None
        act_edit = menu.addAction(tr("map_draw_edit_filter"))
        act_edit.setEnabled(self._filter_shape is not None)
        act_copy = menu.addAction(tr("map_draw_copy_text"))
        act_copy.setEnabled(has_shape)
        act_filter = menu.addAction(tr("map_draw_filter"))
        act_filter.setEnabled(self.shape_is_valid())
        act_clear = menu.addAction(tr("map_draw_clear"))
        act_clear.setEnabled(has_shape)
        return {
            act_edit: self.edit_filter_shape,
            act_copy: self._copy_shape_text,
            act_filter: self._request_filter_by_shape,
            act_clear: self.clear_shape,
        }

    def _request_filter_by_shape(self) -> None:
        shape = self.shape()
        if shape is not None and self.shape_is_valid():
            self.filter_by_shape_requested.emit(*shape)

    def _show_draw_menu(self) -> None:
        """Menu of the map's draw button: start a shape, or act on the
        current one."""
        menu = QMenu(self)
        starts = {
            menu.addAction(tr("map_draw_polygon")): "polygon",
            menu.addAction(tr("map_draw_line")): "line",
            menu.addAction(tr("map_draw_points")): "points",
        }
        menu.addSeparator()
        shape_actions = self._add_shape_actions(menu)
        from PySide6.QtGui import QCursor
        chosen = menu.exec(QCursor.pos())
        if chosen in starts:
            self.start_draw(starts[chosen])
        elif chosen in shape_actions:
            shape_actions[chosen]()

    def set_active_cache(self, gc_code: str) -> None:
        """Sæt den aktuelt valgte cache — bruges af højreklik-menuen til
        at vide hvilken cache korrigerede koordinater skal sættes på.
        Kaldes fra mainwindow når cache-valg ændres i liste eller på kortet."""
        self._last_selected_gc = gc_code

    def _on_map_right_click(self, lat: float, lon: float) -> None:
        """Vis kontekstmenu når brugeren højreklikker på kortet."""
        from opensak.coords import format_coords, FORMATS
        from opensak.utils.types import CoordFormat
        from opensak.gui.settings import get_settings
        from opensak.lang import tr

        s = get_settings()
        preferred_fmt = s.coord_format

        menu = QMenu(self)

        # ── Kopier koordinater (foretrukket format øverst) ────────────────────
        preferred_str = format_coords(lat, lon, preferred_fmt)
        act_preferred = menu.addAction(
            tr("map_ctx_copy_coords").format(coords=preferred_str)
        )

        # ── Undermenu: kopier i andre formater ────────────────────────────────
        other_formats = [f for f in CoordFormat if f != preferred_fmt]
        sub = menu.addMenu(tr("map_ctx_copy_as"))
        sub_actions = {}
        for fmt in other_formats:
            fmt_str = format_coords(lat, lon, fmt)
            act = sub.addAction(fmt_str)
            sub_actions[act] = fmt_str

        menu.addSeparator()

        # ── Sæt korrigerede koordinater ───────────────────────────────────────
        act_corrected = menu.addAction(tr("map_ctx_set_corrected"))
        # Kun aktiv hvis en cache er valgt
        has_selected = bool(self._bridge and
                            hasattr(self, '_last_selected_gc') and
                            self._last_selected_gc)
        act_corrected.setEnabled(has_selected)

        # ── Drawn shape ───────────────────────────────────────────────────────
        shape_actions = {}
        if self._draw_button and (self.shape() is not None
                                  or self._filter_shape is not None):
            menu.addSeparator()
            shape_actions = self._add_shape_actions(menu)

        # ── Vis menuen ved musemarkøren ───────────────────────────────────────
        from PySide6.QtGui import QCursor
        chosen = menu.exec(QCursor.pos())

        if chosen in shape_actions:
            shape_actions[chosen]()
        elif chosen == act_preferred:
            QApplication.clipboard().setText(preferred_str)
        elif chosen in sub_actions:
            QApplication.clipboard().setText(sub_actions[chosen])
        elif chosen == act_corrected and has_selected:
            self._set_corrected_from_map(lat, lon)

    def _set_corrected_from_map(self, lat: float, lon: float) -> None:
        """Sæt korrigerede koordinater på den valgte cache."""
        gc_code = getattr(self, '_last_selected_gc', None)
        if not gc_code:
            return
        # Emit signal så mainwindow kan håndtere DB-skrivning
        self.set_corrected_requested.emit(gc_code, lat, lon)

    def _cleanup_webengine(self) -> None:
        """Slet QWebEnginePage FØR QWebEngineProfile destrueres.

        The map uses a parent-less QWebEnginePage on the shared map profile
        (map_profile.py), which is deleted at quit after the last release().
        Without an explicit, ordered teardown they are released by Python GC in a
        nondeterministic order; when the profile is collected before its page Qt
        logs 'Release of profile requested but WebEnginePage still not deleted.
        Expect troubles!' and leaks Chromium state. Across a long e2e run that
        accumulation eventually crashes the render process (SIGTRAP).

        Must therefore run on every window close — not only QApplication.aboutToQuit
        — so each MapWidget tears its page down before its profile. Idempotent:
        connected to both closeEvent (via MainWindow) and aboutToQuit."""
        if self._cleaned or self._page is None:
            return  # already cleaned, or headless/test mode — nothing to release
        self._cleaned = True
        # _view/_page/_profile sættes altid samtidig i webengine-tilstand
        assert self._view is not None and self._profile is not None
        try:
            self._ready = False
            self._view.setPage(None)  # type: ignore[arg-type]
            self._page.deleteLater()
        except RuntimeError:
            # Widget er allerede slettet af Qt — intet at gøre
            pass
        map_profile.release()
