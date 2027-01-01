# tests/e2e-tests/test_e2e_trip_planner.py — trip planner dialog scenarios.

import pytest

pytest.importorskip("pytestqt")


# ── Dialog open / structure ────────────────────────────────────────────────────


def test_trip_planner_opens_from_main_window(seeded_window, qtbot):
    # Triggering _open_trip_planner shows a non-modal TripPlannerDialog.
    window = seeded_window

    window._open_trip_planner()
    qtbot.wait(100)

    dlg = window._trip_planner_win
    assert dlg is not None
    assert dlg.isVisible()

    dlg.close()
    qtbot.wait(50)


def test_trip_planner_has_radius_route_and_trip_tabs(seeded_window, qtbot):
    # The dialog exposes three tabs: Radius, Route and My trip (#1525).
    window = seeded_window
    window._open_trip_planner()
    qtbot.wait(100)

    dlg = window._trip_planner_win
    assert dlg._tabs.count() == 3

    dlg.close()


def test_trip_planner_receives_all_caches(seeded_window, qtbot):
    # The trip planner is initialised with the full cache list from the table (4 seeded caches).
    window = seeded_window
    window._open_trip_planner()
    qtbot.wait(100)

    dlg = window._trip_planner_win
    assert len(dlg._all_caches) == 4

    dlg.close()


def test_trip_planner_route_tab_switches(seeded_window, qtbot):
    # Switching to the Route tab does not crash.
    window = seeded_window
    window._open_trip_planner()
    qtbot.wait(100)

    dlg = window._trip_planner_win
    dlg._tabs.setCurrentIndex(1)
    qtbot.wait(50)

    assert dlg._tabs.currentIndex() == 1
    dlg.close()


# ── Adding from the main window (#1525) ───────────────────────────────────────


def test_add_to_trip_from_menu_list_and_details(seeded_window, qtbot):
    # Every way of adding reaches the same trip, and an open planner shows it.
    from opensak.db import trips
    from opensak.db.trips import KIND_WAYPOINT, TripStop

    window = seeded_window
    codes = [c.gc_code for c in window._cache_table.get_all_caches()]

    window._act_trip_add_selected.trigger()     # nothing selected
    assert trips.load().trips == []

    window._cache_table.trip_add_requested.emit(codes[0])
    window._cache_table.select_by_gc_code(codes[1])
    window._act_trip_add_selected.trigger()
    assert trips.load().current.cache_codes() == codes[:2]

    window._open_trip_planner()
    qtbot.wait(100)
    dlg = window._trip_planner_win
    assert dlg._tabs.currentIndex() == dlg.TAB_TRIP

    window._act_trip_add_filtered.trigger()
    assert trips.load().current.cache_codes() == codes
    assert [c.gc_code for c in dlg._selected_caches] == codes

    window._detail_panel.waypoint_trip_requested.emit(
        TripStop(KIND_WAYPOINT, codes[0], "Lot", "PK", "Parking Area", 55.0, 12.0))
    assert "Lot" in [w.name for w in dlg._selected_waypoints]

    window._cache_table.trip_remove_requested.emit(codes[0])
    assert trips.load().current.cache_codes() == codes[1:]
    assert "Lot" not in [w.name for w in dlg._selected_waypoints]

    dlg.close()


def test_trip_mode_on_the_map(seeded_window, qtbot):
    # Clicks add to and remove from the trip, and the numbers follow every
    # change, wherever it is made.
    from opensak.db import trips

    window = seeded_window
    bridge = window._map_widget._bridge
    codes = [c.gc_code for c in window._cache_table.get_all_caches()]

    def numbered():
        return [p["gc_code"] for p in window._map_widget._trip_route if p["is_cache"]]

    window._add_to_trip([codes[0]])
    assert numbered() == []                     # trip mode is off
    bridge.on_trip_mode_toggled(True)
    assert numbered() == [codes[0]]

    bridge.on_trip_cache_clicked(codes[1])
    assert numbered() == codes[:2]
    assert window._cache_table.selected_cache() is None     # added, not selected
    bridge.on_trip_cache_clicked(codes[0])
    assert numbered() == [codes[1]]

    window._open_trip_planner()
    qtbot.wait(100)
    dlg = window._trip_planner_win
    bridge.on_trip_cache_clicked(codes[2])      # works while the planner is open
    assert [c.gc_code for c in dlg._selected_caches] == codes[1:3]
    dlg._trip_tab._table.selectAll()
    dlg._trip_tab._remove_selected()
    assert trips.load().current.stops == []
    assert numbered() == []
    dlg.close()

    window._add_to_trip([codes[0]])
    bridge.on_trip_mode_toggled(False)
    assert numbered() == []


def test_write_order_to_user_sort_refreshes_the_list(seeded_window, qtbot):
    window = seeded_window
    codes = [c.gc_code for c in window._cache_table.get_all_caches()][:2]
    window._add_to_trip(codes)
    window._open_trip_planner()
    qtbot.wait(100)
    dlg = window._trip_planner_win

    dlg._trip_tab._btn_user_sort.click()    # no values yet: no question

    def shown():
        return {c.gc_code: c.user_sort for c in window._cache_table.get_all_caches()}
    qtbot.waitUntil(lambda: [shown().get(code) for code in codes] == [1, 2], timeout=5000)
    assert [v for code, v in shown().items() if code not in codes] == [None] * (len(shown()) - 2)
    dlg.close()
