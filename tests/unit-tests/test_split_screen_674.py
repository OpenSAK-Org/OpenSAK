# tests/unit-tests/test_split_screen_674.py — split-screen formats (#674).

from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QUrl

from opensak.db.models import Attribute, Cache, Log, UserNote, Waypoint
from opensak.gui import split_page
from opensak.gui.mainwindow import MainWindow
from opensak.gui.settings import SPLIT_FORMATS, get_settings
from opensak.gui.split_page import MAP_SLOT_ID, build_page, local_image_path
from opensak.gui.split_view import _PageHandler


def _cache(**kw) -> Cache:
    values = dict(
        gc_code="GC674", name="A <b>bold</b> name", cache_type="Unknown Cache",
        latitude=47.18, longitude=8.53, difficulty=2.5, terrain=1.5,
        available=True, archived=False, found=False, dnf=False,
        long_description="<p>The description</p>", long_desc_html=True,
        encoded_hints="Under the big stone",
    )
    values.update(kw)
    return Cache(**values)


@pytest.fixture(autouse=True)
def _english(qapp):
    from opensak.lang import load_language
    load_language("en")


# ── Pages ─────────────────────────────────────────────────────────────────────

def test_full_page_has_every_section_in_two_columns():
    cache = _cache()
    cache.attributes = [Attribute(attribute_id=13, name="24/7", is_on=True)]
    cache.waypoints = [Waypoint(prefix="P1", wp_type="Parking Area", name="Car park",
                                latitude=47.181, longitude=8.53)]
    cache.logs = [Log(log_type="Found it", log_date=datetime(2024, 5, 1),
                      finder="Someone", text="Thanks")]
    cache.user_note = UserNote(note="My note")
    page = build_page(cache, "full", map_slot=True).html

    order = ["A &lt;b&gt;bold&lt;/b&gt; name", "Attributes", "The description",
             "Under the big stone", "Car park", f'id="{MAP_SLOT_ID}"', "My note", "Thanks"]
    body = page[page.index("<body>"):]
    positions = [body.index(text) for text in order]
    assert positions == sorted(positions)


def test_no_map_slot_without_a_map():
    page = build_page(_cache(), "full").html
    assert f'id="{MAP_SLOT_ID}"' not in page


@pytest.mark.parametrize("fmt", [f for f in SPLIT_FORMATS if f not in ("tabs", "map", "list")])
def test_every_page_format_copes_with_a_bare_cache(fmt):
    bare = Cache(gc_code="GC1", name="Bare", cache_type="Traditional Cache")
    assert "</html>" in build_page(bare, fmt).html


def test_short_logs_leave_out_the_text():
    cache = _cache()
    cache.logs = [Log(log_type="Found it", finder="Someone", text="Log text here")]
    assert "Log text here" in build_page(cache, "logs").html
    short = build_page(cache, "logs_short").html
    assert "Someone" in short and "Log text here" not in short


def test_logs_newest_first_and_undated_last():
    cache = _cache()
    cache.logs = [Log(log_type="Write note", finder="undated"),
                  Log(log_type="Found it", finder="older", log_date=datetime(2020, 1, 1)),
                  Log(log_type="Found it", finder="newer", log_date=datetime(2024, 1, 1))]
    page = build_page(cache, "logs").html
    assert page.index("newer") < page.index("older") < page.index("undated")


def test_log_text_is_escaped_but_markdown_links_work():
    cache = _cache()
    cache.logs = [Log(log_type="Found it", text="<img src=x> [site](https://example.com)")]
    page = build_page(cache, "logs").html
    assert "<img src=x>" not in page
    assert '<a href="https://example.com">site</a>' in page


def test_description_cannot_leave_its_box():
    evil = ("</div></div></template><script>alert(1)</script><iframe src='x'></iframe>"
            "<a target='_blank' href='https://example.com'>x</a><table><tr><td>open")
    page = build_page(_cache(long_description=evil), "description").html
    assert page.count("</template>") == page.count("<template") == 1
    inner = page[page.index("<template"):page.index("</template>")]
    assert "<script" not in inner and "<iframe" not in inner and "target=" not in inner
    assert inner.count("<div") == inner.count("</div>")
    assert "</table>" in inner


def test_description_with_encoding_declaration():
    text = '<?xml version="1.0" encoding="utf-8"?><p>Grüezi</p>'
    assert "Grüezi" in build_page(_cache(long_description=text), "description").html


def test_plain_text_description_is_escaped():
    page = build_page(_cache(long_description="N < 5 & more", long_desc_html=False),
                      "description").html
    assert "N &lt; 5 &amp; more" in page


@pytest.mark.parametrize("decoded", [False, True])
def test_hint_follows_the_decode_setting(decoded):
    get_settings().default_decode_hints = decoded
    page = build_page(_cache(), "full").html
    assert ("<details open>" in page) is decoded
    assert "Haqre gur ovt fgbar" in page


# ── Images in notes ───────────────────────────────────────────────────────────

def test_local_image_in_a_note_is_served(tmp_path):
    image = tmp_path / "my photo.png"
    image.write_bytes(b"PNG data")
    cache = _cache()
    cache.user_note = UserNote(note=f'Solution:\n<img src="{image.as_uri()}">')
    page = build_page(cache, "full")
    assert page.images == [image]
    assert "opensak://split/image/0" in page.html and "file:" not in page.html

    handler = _PageHandler()
    handler.page = page
    assert handler.answer(QUrl("opensak://split/image/0")) == (b"image/png", b"PNG data")
    assert handler.answer(QUrl("opensak://split/image/1")) is None
    assert handler.answer(QUrl("opensak://assets/image/0")) is None
    image.unlink()
    assert handler.answer(QUrl("opensak://split/image/0")) is None


def test_local_image_in_a_description_is_not_served(tmp_path):
    text = f'<img src="{(tmp_path / "a.png").as_uri()}">'
    page = build_page(_cache(long_description=text), "full")
    assert page.images == [] and "file:" not in page.html


@pytest.mark.parametrize("url", [
    "file://server/share/a.png", "file:////server/share/a.png",
    "file://///server/share/a.png", "file:///%2Fserver/share/a.png",
    r"file:\\server\share\a.png", r"file:///\\server\share\a.png",
    "file:///C:/secret.txt", "file:a.png",
])
def test_network_paths_and_other_files_are_refused(url):
    assert local_image_path(url) is None


@pytest.mark.parametrize("url", [
    r"file:///C:\Users\Bob\GC1 x.jpg", "file:///C:/Users/Bob/GC1%20x.jpg",
    "file://localhost/C:/Users/Bob/GC1 x.jpg",
])
def test_windows_image_paths(url):
    assert local_image_path(url) == Path("C:/Users/Bob/GC1 x.jpg")


# ── Main window ───────────────────────────────────────────────────────────────

@pytest.fixture
def make_window(qtbot, tmp_path, monkeypatch):
    import opensak.db.manager as mgr_module
    from opensak.db.database import get_session, init_db
    from tests.data import make_fake_manager

    for name in ("_initial_load", "_check_update_background", "_check_setup_complete"):
        monkeypatch.setattr(MainWindow, name, lambda self: None)
    db_path = tmp_path / "split.db"
    init_db(db_path=db_path)
    monkeypatch.setattr(mgr_module, "_manager", make_fake_manager(db_path, name="Split"))
    with get_session() as session:
        session.add(_cache())
        session.commit()
    windows = []

    def make() -> MainWindow:
        win = MainWindow()
        qtbot.addWidget(win)
        # The offscreen platform's screen is 800 px wide: too narrow for the
        # splitter ratios used here, the panels stop at their minimum width.
        win.resize(1400, 900)
        win.show()
        qtbot.waitExposed(win)
        windows.append(win)
        return win

    yield make
    for win in windows:
        win.close()


def _select(win: MainWindow) -> None:
    full = win._load_full_cache("GC674")
    assert full is not None
    win._detail_panel.show_cache(full)


def test_tabs_are_the_default(make_window):
    win = make_window()
    assert win._split_format == "tabs"
    assert win._detail_panel.isVisible() and win._map_stack.isVisible()
    assert not win._split_view.isVisible()


def test_unknown_saved_format_falls_back_to_tabs():
    from opensak.settings_store import get_store
    get_store().set("display.split_screen_format", "nonsense")
    assert get_settings().split_screen_format == "tabs"


def test_format_is_remembered(make_window):
    make_window()._set_split_format("logs")
    win = make_window()
    assert win._split_format == "logs"
    assert win._split_format_combo.currentData() == "logs"
    assert win._split_format_actions["logs"].isChecked()
    assert win._split_view.isVisible() and not win._detail_panel.isVisible()


def test_page_follows_the_selection(make_window):
    win = make_window()
    win._set_split_format("description")
    _select(win)
    assert "The description" in win._split_view._handler.page.html
    win._detail_panel.clear()
    assert "The description" not in win._split_view._handler.page.html


def test_switching_shows_a_note_edited_in_the_tabs(make_window):
    win = make_window()
    _select(win)
    win._detail_panel._note_editor.setPlainText("Edited note")
    win._detail_panel._save_note()
    win._set_split_format("full")
    assert "Edited note" in win._split_view._handler.page.html


def test_map_moves_to_the_full_view_and_back(make_window):
    win = make_window()
    sizes = win._bottom_splitter.sizes()
    win._set_split_format("full")
    assert win._map_stack.parent() is win._split_view
    win._set_split_format("map")
    assert win._bottom_splitter.widget(1) is win._map_stack
    assert win._map_stack.isVisible() and not win._detail_panel.isVisible()
    win._set_split_format("tabs")
    assert win._bottom_splitter.widget(0) is win._detail_panel
    assert win._detail_panel.isVisible() and win._map_stack.isVisible()
    assert win._bottom_splitter.sizes() == pytest.approx(sizes, abs=3)


@pytest.mark.parametrize("fmt", SPLIT_FORMATS)
def test_maximize_works_in_every_format(make_window, fmt):
    win = make_window()
    win._set_split_format(fmt)
    win._toggle_maximize_map()
    assert win._map_stack.isVisible() and not win._detail_panel.isVisible()
    win._toggle_maximize_map()
    assert win._split_view.isVisible() is (fmt not in ("tabs", "map", "list"))
    assert win._detail_panel.isVisible() is (fmt == "tabs")


@pytest.mark.parametrize("fmt", SPLIT_FORMATS)
def test_popout_works_in_every_format(make_window, fmt):
    win = make_window()
    win._set_split_format(fmt)
    win._popout_map()
    assert win._map_widget.isVisible() and not win._map_stack.isVisible()
    # "Map only" shows the tabs meanwhile, rather than an empty area.
    assert win._detail_panel.isVisible() is (fmt in ("tabs", "map"))
    win._dock_map_back()
    assert win._map_stack.isVisible() is (fmt in ("tabs", "map"))
    assert win._split_view.has_map is (fmt == "full")


def _only_info_bar_below(win: MainWindow) -> bool:
    return win._splitter.sizes()[1] == win._info_bar.height() < 40


def test_list_only_gives_the_list_the_window(make_window, qtbot):
    win = make_window()
    before = win._splitter.sizes()
    win._set_split_format("list")
    assert not win._bottom_stack.isVisible() and win._info_bar.isVisible()
    qtbot.waitUntil(lambda: _only_info_bar_below(win), timeout=2000)
    win._toggle_maximize_map()
    assert win._map_stack.isVisible()
    win._toggle_maximize_map()
    qtbot.waitUntil(lambda: _only_info_bar_below(win), timeout=2000)
    win._set_split_format("tabs")
    assert win._splitter.sizes() == pytest.approx(before, abs=8)


def test_list_only_at_startup_keeps_the_saved_height(make_window, qtbot):
    get_settings().split_screen_format = "list"
    get_settings().splitter_ratio_top = 0.6
    win = make_window()
    qtbot.wait(50)  # past the delayed _restore_splitter_ratios()
    qtbot.waitUntil(lambda: _only_info_bar_below(win), timeout=2000)
    win._save_splitter_ratios()
    assert get_settings().splitter_ratio_top == 0.6
    win._set_split_format("logs")
    top, bottom = win._splitter.sizes()
    assert top / (top + bottom) == pytest.approx(0.6, abs=0.03)


def test_choosing_a_format_restores_a_maximized_map(make_window):
    win = make_window()
    win._toggle_maximize_map()
    win._set_split_format("logs")
    assert not win._map_maximized
    assert win._cache_table.isVisible() and win._split_view.isVisible()


def test_other_formats_leave_the_saved_ratio_alone(make_window):
    win = make_window()
    get_settings().bottom_splitter_ratio_left = 0.6
    win._restore_splitter_ratios()
    win._set_split_format("map")
    win._save_splitter_ratios()
    assert get_settings().bottom_splitter_ratio_left == pytest.approx(0.6, abs=0.01)


def test_full_view_has_no_map_while_the_map_is_disabled(make_window):
    win = make_window()
    win._set_split_format("full")
    get_settings().map_enabled = False
    win._update_map_visibility()
    assert not win._split_view.has_map
    get_settings().map_enabled = True
    win._update_map_visibility()
    assert win._split_view.has_map


def test_description_is_not_loaded_twice(make_window):
    win = make_window()
    win._set_split_format("logs")
    _select(win)
    assert "The description" not in win._detail_panel._desc_view.toPlainText()
    win._set_split_format("tabs")
    assert "The description" in win._detail_panel._desc_view.toPlainText()


def test_page_module_offers_no_page_for_tabs_or_map():
    with pytest.raises(ValueError):
        split_page.build_page(_cache(), "tabs")
