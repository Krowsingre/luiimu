"""The widget built and painted off-screen. Needs PySide6; no Windows calls."""
import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent, QRectF, Qt, QTime  # noqa: E402
from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QKeyEvent, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from luiimu import ui  # noqa: E402
from luiimu.core import DARK, LIGHT  # noqa: E402

pytestmark = pytest.mark.qt

VALUES = {"light_at": "07:00", "dark_at": "19:00", "startup": False, "wallpaper_switch": False,
          "light_wallpaper": "", "dark_wallpaper": "", "dim": 0, "follow_light": False,
          "update_on_launch": True, "alt_enabled": False, "alt_days": [5, 6],
          "alt_light_at": "09:00", "alt_dark_at": "20:00", "sun_enabled": False,
          "sun_light_offset_min": 0, "sun_dark_offset_min": 0, "wait_typing": False}


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    ui.load_fonts()
    return a


@pytest.fixture
def widget(app):
    w = ui.FlowWidget(False, False)
    w.show()
    w.begin_settings(dict(VALUES))
    w._settings_animation.stop()      # drive the animation by hand
    yield w
    w.close()


def at_progress(w, value):
    w._animate_settings(value)
    w.grab()                          # paints; raises if a paint path breaks


def test_every_step_of_the_settings_animation_paints(widget):
    for step in range(0, 101, 5):
        at_progress(widget, step / 100)
    widget.close_settings(immediate=True)
    widget.grab()


def test_time_fields_never_show_outside_the_glass(widget):
    for step in range(0, 101, 2):
        at_progress(widget, step / 100)
        for field in (widget.light_field, widget.dark_field):
            if field.isVisible():
                assert field.geometry().bottom() <= widget.card().bottom()


def test_fields_are_all_shown_once_open(widget):
    at_progress(widget, 1.0)
    assert widget.light_field.isVisible() and widget.dark_field.isVisible()


def test_error_fits_its_box(widget):
    at_progress(widget, 1.0)
    widget.dark_field.edit.setTime(QTime(7, 0))
    widget._save_integrated_settings()
    assert widget.settings_error
    box = widget.error_box()
    needed = QFontMetricsF(ui.font(11)).boundingRect(
        QRectF(box), int(Qt.TextFlag.TextWordWrap), widget.settings_error)
    assert needed.width() <= box.width() and needed.height() <= box.height()
    assert box.right() < widget.areas()["save"].left()


def test_error_clears_when_a_time_changes(widget):
    at_progress(widget, 1.0)
    widget.dark_field.edit.setTime(QTime(7, 0))
    widget._save_integrated_settings()
    widget.dark_field.edit.setTime(QTime(20, 0))
    assert widget.settings_error == ""


def test_enter_in_a_time_field_saves(widget):
    at_progress(widget, 1.0)
    saved = []
    widget.settings_saved.connect(lambda *a: saved.append(a))
    QApplication.sendEvent(widget.light_field.edit,
                           QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return,
                                     Qt.KeyboardModifier.NoModifier))
    assert saved == [(VALUES,)]


def test_menu_open_keeps_settings_open_but_gear_toggles(widget):
    widget.begin_settings(dict(VALUES))     # e.g. tray Settings... again
    assert widget.settings_open
    widget.clicked("settings")
    assert not widget.settings_open


def test_time_text_follows_a_theme_switch(widget):
    widget.show_state(True, widget.info)
    assert widget.light_field.edit.palette().color(ui.QPalette.ColorRole.Text) == ui.Mono(True).text


def test_glass_repaints_fast_only_during_effects(app):
    w = ui.FlowWidget(False, False)
    w.show()
    w._react_at = w._edge_at = None
    w._schedule_motion()
    assert w._motion_timer.interval() == w.AMBIENT_MS
    w._react()
    assert w._motion_timer.interval() == w.EFFECT_MS
    w._react_at = time.monotonic() - 5
    w._schedule_motion()
    assert w._motion_timer.interval() == w.AMBIENT_MS
    w.set_motion(False)
    assert not w._motion_timer.isActive() and w._glass_frame() is None
    w.set_motion(True)
    w.hide()
    assert not w._motion_timer.isActive()
    w.close()


def test_mini_mode_paints(app):
    w = ui.FlowWidget(True, False)
    w.show()
    w.grab()
    w.toggle_collapsed()
    assert not w.collapsed
    w.grab()
    w.close()


def picture(tmp_path, name, color):
    from PySide6.QtGui import QImage
    img = QImage(400, 250, QImage.Format.Format_RGB32)
    img.fill(color)
    path = tmp_path / name
    assert img.save(str(path))
    return str(path)


def test_wallpaper_rows_paint_with_thumbnails(widget, tmp_path):
    widget.settings_wallpapers = {LIGHT: picture(tmp_path, "mountains.png", 0xFFDDE3EA),
                                  DARK: str(tmp_path / "gone.jpg")}
    for step in range(0, 101, 10):
        at_progress(widget, step / 100)
    size = ui.QSize(52, 36)
    assert widget.thumbnail(widget.settings_wallpapers[LIGHT], size).size() == size
    assert widget.thumbnail(widget.settings_wallpapers[DARK], size) is None


def open_picker(widget, theme, folders=()):
    widget.picture_folders = [str(f) for f in folders]
    QApplication.processEvents()      # earlier tests' windows finish closing first
    widget.clicked("choose_" + theme)
    picker = widget.picker
    assert picker is not None and picker.isVisible()
    return picker


def wait_for(picker, app):
    deadline = time.monotonic() + 5
    while picker.searching and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def test_choose_opens_the_picker_and_browse_sets_that_mode(widget, tmp_path, monkeypatch, app):
    at_progress(widget, 1.0)
    night = picture(tmp_path, "night.png", 0xFF101820)
    monkeypatch.setattr(ui.QFileDialog, "getOpenFileName", lambda *a, **k: (night, ""))
    picker = open_picker(widget, DARK)
    picker.grab()
    picker.clicked("browse")
    app.processEvents()
    assert widget.settings_wallpapers == {LIGHT: "", DARK: night}


def test_cancelled_browse_keeps_the_picture(widget, monkeypatch):
    at_progress(widget, 1.0)
    widget.settings_wallpapers[LIGHT] = "C:/keep.jpg"
    monkeypatch.setattr(ui.QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    widget.browse_wallpaper(LIGHT)
    assert widget.settings_wallpapers[LIGHT] == "C:/keep.jpg"


def test_a_builtin_picture_can_set_both_modes(widget):
    at_progress(widget, 1.0)
    picker = open_picker(widget, LIGHT)
    picker.clicked("builtin_3")                       # frost lake, dark half
    assert widget.settings_wallpapers == {LIGHT: "luiimu:frost-lake-light",
                                          DARK: "luiimu:frost-lake-dark"}
    picker = open_picker(widget, DARK)
    picker.clicked("pair")
    picker.clicked("builtin_0")                       # definition light, this mode only
    assert widget.settings_wallpapers == {LIGHT: "luiimu:frost-lake-light",
                                          DARK: "luiimu:definition-light"}
    at_progress(widget, 1.0)                          # built-in thumbnails paint


def test_picker_finds_and_filters_your_pictures(widget, tmp_path, app):
    at_progress(widget, 1.0)
    for i in range(22):
        picture(tmp_path, f"holiday-{i:02}.png", 0xFF3070A0)
    picture(tmp_path, "cat.png", 0xFFA07030)
    picker = open_picker(widget, LIGHT, [tmp_path])
    wait_for(picker, app)
    assert len(picker.shown) == 23 and picker._max_scroll() == 2
    picker.grab()
    card = picker.card()
    for name, rect in picker.areas().items():
        assert card.contains(rect), name
    picker.search.edit.setText("cat")
    assert [ui.Path(p).name for p in picker.shown] == ["cat.png"]
    picker.clicked("pic_0")
    assert widget.settings_wallpapers[LIGHT].endswith("cat.png") and widget.picker is None or \
        not widget.picker.isVisible()


def test_picker_says_when_nothing_is_found(widget, tmp_path, app):
    at_progress(widget, 1.0)
    picker = open_picker(widget, LIGHT, [tmp_path])
    wait_for(picker, app)
    assert picker.shown == [] and not picker.searching
    picker.grab()
    picker.close()


def open_wallpaper_panel(w):
    w.toggle_colors()
    w._settings_animation.stop()
    at_progress(w, 1.0)


def test_switcher_needs_a_picture_and_saves_both(widget, tmp_path):
    open_wallpaper_panel(widget)
    assert widget.panel == "colors"
    saved = []
    widget.settings_saved.connect(saved.append)
    widget.clicked("wallpaper_switch")
    widget._save_integrated_settings()
    assert widget.settings_error == "choose a background" and not saved
    box = widget.error_box()
    needed = QFontMetricsF(ui.font(11)).boundingRect(
        QRectF(box), int(Qt.TextFlag.TextWordWrap), widget.settings_error)
    assert needed.width() <= box.width() and needed.height() <= box.height()
    widget.settings_wallpapers[LIGHT] = picture(tmp_path, "day.png", 0xFFFFFFFF)
    widget._save_integrated_settings()
    assert saved[-1]["wallpaper_switch"] is True
    assert saved[-1]["light_wallpaper"].endswith("day.png") and saved[-1]["dark_wallpaper"] == ""
    assert saved[-1]["light_at"] == VALUES["light_at"]      # Settings' part goes back as it was


def test_settings_panel_hit_areas_stay_inside_the_card(widget):
    at_progress(widget, 1.0)
    card = widget.card()
    for name, rect in widget.areas().items():
        assert card.contains(rect), name


@pytest.mark.parametrize("sensor", [False, True])
def test_panel_layout_with_and_without_the_light_sensor(app, sensor):
    w = ui.FlowWidget(False, False)
    w.show()
    w.begin_settings(dict(VALUES, light_sensor=sensor, dim=40))
    w._settings_animation.stop()
    for step in range(0, 101, 5):
        at_progress(w, step / 100)
        for field in w._field_list():
            if field.isVisible():
                assert field.geometry().bottom() <= w.card().bottom()
    assert ("follow_light" in w.areas()) == sensor
    assert w.light_field.isVisible() and w.dark_field.isVisible()
    assert not w.dim_field.isVisible()                 # the dim field is in the theme panel
    card = w.card()
    for name, rect in w.areas().items():
        assert card.contains(rect), name
    saved = []
    w.settings_saved.connect(saved.append)
    if sensor:
        w.clicked("follow_light")
    w._save_integrated_settings()
    assert saved[-1]["dim"] == 40 and saved[-1]["follow_light"] == sensor
    w.close()


def test_wallpaper_section_lives_in_the_theme_panel(app):
    w = ui.FlowWidget(False, False)
    w.show()
    w.set_values(dict(VALUES, dim=30, wallpaper_switch=True, light_wallpaper="luiimu:dusk-light"))
    w.clicked("theme_button")
    w._settings_animation.stop()
    for step in range(0, 101, 5):
        at_progress(w, step / 100)
        if w.dim_field.isVisible():
            assert w.dim_field.geometry().bottom() <= w.card().bottom()
    assert w.dim_field.isVisible() and not w.light_field.isVisible()
    assert w.dim_field.edit.value() == 30 and w.settings_wallpaper_switch
    areas = w.areas()
    for name in ("wallpaper_switch", "choose_light", "choose_dark", "save", "cancel", "theme"):
        assert name in areas, name
    card = w.card()
    for name, rect in areas.items():
        assert card.contains(rect), name
    saved = []
    w.settings_saved.connect(saved.append)
    w.dim_field.edit.stepBy(2)
    w.clicked("save")
    assert saved[-1]["dim"] == 50 and saved[-1]["light_wallpaper"] == "luiimu:dusk-light"
    assert not w.settings_open
    w.begin_settings(dict(w.values))
    w._settings_animation.stop()
    at_progress(w, 1.0)
    assert not any(n.startswith("choose_") or n == "wallpaper_switch" for n in w.areas())
    w.close()


def test_dim_field_reads_off_at_zero(widget):
    at_progress(widget, 1.0)
    assert widget.dim_field.edit.text() == "off"
    widget.dim_field.edit.stepBy(3)
    assert widget.dim_field.edit.value() == 30


@pytest.mark.parametrize("color", ui.HUES.keys())
def test_every_glass_colour_paints_in_both_modes(widget, color):
    widget.set_glass_color(color)
    for night in (False, True):
        widget.show_state(night, widget.info)
        at_progress(widget, 1.0)
        assert widget.pal.color == color
        assert widget.light_field.edit.palette().color(ui.QPalette.ColorRole.Text) == widget.pal.text


def test_settings_rows_follow_one_spacing_scale(app):
    w = ui.FlowWidget(False, False)

    def section(divider, rows, next_divider):
        """Rows start INSET below a divider, sit GAP apart and end INSET above the next."""
        assert rows[0][0] - divider == w.INSET
        for (top, h), (nxt, _h) in zip(rows, rows[1:]):
            assert nxt - (top + h) == w.GAP
        assert next_divider - (rows[-1][0] + rows[-1][1]) == w.INSET

    import itertools
    for sensor, alt, sun, adjust in itertools.product((False, True), repeat=4):
        w.settings_sensor, w.settings_alt = sensor, alt
        w.settings_sun, w.settings_sun_adjust = sun, adjust
        w._layout()
        schedule = [(w.SUN_TOP, w.ROW)]
        if sun:
            schedule += [(w.PLACE_TOP, w.ROW), (w.TODAY_TOP, w.ROW), (w.ADJUST_TOP, w.ROW)]
            if adjust:
                schedule += [(w.OFFSET_TOPS[0], w.ROW), (w.OFFSET_TOPS[1], w.ROW)]
        else:
            schedule += [(w.FIELD_TOPS[0], w.ROW), (w.FIELD_TOPS[1], w.ROW)]
        schedule.append((w.ALT_TOP, w.ROW))
        if alt:
            schedule += [(w.DAYS_TOP, w.ROW), (w.ALT_FIELD_TOPS[0], w.ROW),
                         (w.ALT_FIELD_TOPS[1], w.ROW)]
        if sensor:
            schedule.append((w.FOLLOW_TOP, w.ROW))
        schedule.append((w.TYPING_TOP, w.ROW2))
        section(0, schedule, w.STARTUP_DIVIDER)
        section(w.STARTUP_DIVIDER, [(w.STARTUP_TOP, w.ROW)], w.UPDATE_DIVIDER)
        section(w.UPDATE_DIVIDER, [(w.UPDATE_CAPTION_TOP, 12), (w.UPDATE_LAUNCH_TOP, w.ROW),
                                   (w.UPDATE_TOP, w.ROW)], w.DIVIDER_TOP)
        section(w.DIVIDER_TOP, [(w.BUTTON_TOP, 32)], w.SETTINGS_HEIGHT)
    section(0, [(w.COLOR_CAPTION_TOP, 12), (w.SWATCH_TOP, w.ROW)], w.THEME_DIVIDER)
    section(w.THEME_DIVIDER, [(w.THEME_TOP, w.ROW)], w.WALL_DIVIDER)
    section(w.WALL_DIVIDER, [(w.WALL_CAPTION_TOP, 12), (w.DIM_TOP, w.ROW2),
                             (w.WALL_SWITCH_TOP, w.ROW2),
                             (w.WALL_ROW_TOPS[LIGHT], w.WALL_ROW_HEIGHT),
                             (w.WALL_ROW_TOPS[DARK], w.WALL_ROW_HEIGHT)], w.COLOR_DIVIDER_TOP)
    section(w.COLOR_DIVIDER_TOP, [(w.COLOR_BUTTON_TOP, 32)], w.COLORS_HEIGHT)
    w.close()


def test_colour_panel_opens_picks_and_closes(app):
    w = ui.FlowWidget(True, False)                   # from mini mode: expands first
    w.show()
    chosen = []
    w.color_chosen.connect(chosen.append)
    w.toggle_colors()
    w._settings_animation.stop()
    for step in range(0, 101, 10):
        at_progress(w, step / 100)
    assert not w.collapsed and w.panel == "colors"
    assert w.card().height() == ui.u(w.EXPANDED[1] + w.COLORS_HEIGHT)
    assert w.dim_field.isVisible()
    assert not w.light_field.isVisible() and not w.dark_field.isVisible()
    card = w.card()
    for name, rect in w.areas().items():
        assert card.contains(rect), name
    w.clicked("color_indigo")
    assert chosen == ["indigo"] and w.pal.color == "indigo"
    w.begin_settings(dict(VALUES))                    # Settings replaces the colours
    w._settings_animation.stop()
    at_progress(w, 1.0)
    assert w.panel == "settings" and w.light_field.isVisible()
    w.toggle_colors()
    w._settings_animation.stop()
    at_progress(w, 1.0)
    assert w.panel == "colors" and not w.light_field.isVisible()
    w.toggle_colors()                                 # Ctrl+C again closes
    assert not w.settings_open
    w.close()


def press(target, key, modifiers=Qt.KeyboardModifier.ControlModifier):
    QApplication.sendEvent(target, QKeyEvent(QEvent.Type.KeyPress, key, modifiers))


def test_keyboard_shortcuts(app):
    w = ui.FlowWidget(False, False)
    w.show()
    modes = []
    w.mode_chosen.connect(modes.append)
    for key in (Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_3):
        press(w, key)
    press(w, Qt.Key.Key_1, Qt.KeyboardModifier.NoModifier)          # plain 1 does nothing
    assert modes == [LIGHT, "auto", DARK]
    press(w, Qt.Key.Key_M)
    assert w.collapsed
    press(w, Qt.Key.Key_C)
    assert not w.collapsed and w.settings_open and w.panel == "colors"
    w.close()


def test_ctrl_c_keeps_working_from_any_field(app):
    """Ctrl+C reached the colour panel only until a field had focus."""
    w = ui.FlowWidget(False, False)
    w.show()
    w.begin_settings(dict(VALUES))
    w._settings_animation.stop()
    at_progress(w, 1.0)
    field = w.light_field.edit
    field.setFocus()
    for _ in range(3):
        press(field.lineEdit(), Qt.Key.Key_C)                         # nothing selected
        w._settings_animation.stop()
        at_progress(w, 1.0)
        assert w.panel == "colors"
        press(field.lineEdit(), Qt.Key.Key_C)
        assert not w.settings_open
        w.close_settings(immediate=True)
        w.begin_settings(dict(VALUES))
        w._settings_animation.stop()
        at_progress(w, 1.0)
    field.lineEdit().selectAll()                                      # selected text: copy
    field.setFocus()
    press(field.lineEdit(), Qt.Key.Key_C)
    assert w.panel == "settings"
    w.close()


def test_double_click_toggles_mini_mode_both_ways(app):
    from PySide6.QtGui import QMouseEvent
    w = ui.FlowWidget(False, False)
    w.show()

    def double_click(pos):
        QApplication.sendEvent(w, QMouseEvent(QEvent.Type.MouseButtonDblClick, pos, pos,
                                              Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                              Qt.KeyboardModifier.NoModifier))
    double_click(w.at(150, 20))                        # empty glass beside the wordmark
    assert w.collapsed
    double_click(w.at(150, 52))                        # the mini widget's body
    assert not w.collapsed
    double_click(w.areas()[LIGHT].center())            # a button is not empty glass
    assert not w.collapsed
    w.close()


def test_picker_pages_through_any_number_of_pictures(widget, tmp_path, monkeypatch, app):
    from luiimu import wallpapers
    folder = tmp_path / "Wallpapers"
    folder.mkdir()
    for name in ("definition-light", "definition-dark", "frost-lake-light", "frost-lake-dark",
                 "dusk-light", "dusk-dark", "aurora", "eclipse-light", "eclipse-dark"):
        picture(folder, name + ".png", 0xFF808080)
    monkeypatch.setattr(wallpapers, "folder", lambda: folder)
    monkeypatch.setattr(wallpapers, "_index_cache", None)
    at_progress(widget, 1.0)
    picker = open_picker(widget, LIGHT)
    # definition + frost lake | aurora + dusk (+ one empty slot) | eclipse
    assert [len(page) for page in picker.pages] == [4, 3, 2]
    card = picker.card()
    for page in range(len(picker.pages)):
        picker.page = page
        picker.grab()
        for name, rect in picker.areas().items():
            assert card.contains(rect), name
    picker.page = 0
    picker.clicked("page_next")
    picker.clicked("page_next")
    picker.clicked("page_next")                         # stops at the last page
    assert picker.page == 2
    picker.clicked("builtin_1")                         # eclipse, dark half, as a pair
    assert widget.settings_wallpapers == {LIGHT: "luiimu:eclipse-light",
                                          DARK: "luiimu:eclipse-dark"}
    picker = open_picker(widget, DARK)
    assert picker.page == 2                             # opens on the current choice
    picker.clicked("page_prev")
    picker.clicked("builtin_0")                         # aurora: a single picture
    assert widget.settings_wallpapers[DARK] == "luiimu:aurora"


@pytest.mark.parametrize("slug", ["summer", "winter"])
def test_a_theme_pack_paints_every_panel(app, slug):
    from luiimu import themes
    theme = themes.find(slug)
    w = ui.FlowWidget(False, False)
    w.show()
    w.theme_names = [(t.slug, t.name) for t in themes.catalog()]
    w.set_theme(theme.slug, theme.palette)
    for night in (False, True):
        w.show_state(night, w.info)
        assert isinstance(w.pal, ui.ThemeGlass) and w.pal.text == ui.QColor(theme.palette["text_primary"])
        w.grab()
        w.begin_settings(dict(VALUES, wallpaper_switch=True, light_wallpaper=theme.ref(LIGHT),
                              dark_wallpaper=theme.ref(DARK)))
        w._settings_animation.stop()
        at_progress(w, 1.0)
        assert w.light_field.edit.palette().color(ui.QPalette.ColorRole.Text) == w.pal.text
        w.toggle_colors()
        w._settings_animation.stop()
        at_progress(w, 1.0)
        assert w.theme_name() == theme.name
        w.clicked("color_red")                       # the theme's colours win
        assert w.glass_color == "mono"
        w.close_settings(immediate=True)
    w.toggle_collapsed()
    w.grab()
    w.set_theme("", None)
    assert type(w.pal) is ui.Mono
    w.close()


def test_header_buttons_are_equal_in_order_and_clear_of_the_wordmark(app):
    w = ui.FlowWidget(False, False)
    areas = w.areas()
    boxes = [areas[n] for n in ui.FlowWidget.HEADER_BUTTONS]
    assert list(ui.FlowWidget.HEADER_BUTTONS) == ["settings", "theme_button", "collapse", "minimize"]
    assert len({(round(b.width(), 3), round(b.height(), 3)) for b in boxes}) == 1
    for left, right in zip(boxes, boxes[1:]):
        assert left.right() <= right.left()
    assert boxes[-1].right() <= w.box(0, 0, 320, 1).right() - ui.u(8)
    img = QImage(10, 10, QImage.Format.Format_ARGB32)
    p = QPainter(img)
    width = ui.draw_wordmark(p, ui.MARGIN + ui.u(16), ui.MARGIN + ui.u(39), ui.u(15), QColor("black"))
    p.end()
    assert ui.MARGIN + ui.u(16) + width < boxes[0].left()
    w.close()


def glyph_extent(name, size=60):
    img = QImage(size * 2, size * 2, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    ui.draw_icon(p, name, QPointF(size, size), size, QColor("black"))
    p.end()
    ys = [y for y in range(img.height()) for x in range(img.width()) if img.pixelColor(x, y).alpha() > 128]
    xs = [x for y in range(img.height()) for x in range(img.width()) if img.pixelColor(x, y).alpha() > 128]
    return max(xs) - min(xs), max(ys) - min(ys)


def test_header_icons_fill_the_same_height(app):
    heights = {n: glyph_extent(n)[1] for n in ("gear", "theme", "tray-down")}
    assert max(heights.values()) - min(heights.values()) <= 2, heights


def test_theme_button_opens_and_closes_the_colour_panel(widget):
    widget.close_settings()
    widget._settings_animation.stop()
    widget._animate_settings(0)
    widget.clicked("theme_button")
    widget._settings_animation.stop()
    assert widget.settings_open and widget.panel == "colors"
    widget._animate_settings(1)
    widget.grab()
    widget.clicked("theme_button")
    assert not widget.settings_open


def test_paused_wallpaper_shows_resume_and_clicking_it_asks(widget):
    widget.toggle_colors()
    at_progress(widget, 1.0)
    assert "wallpaper_resume" not in widget.areas()
    asked = []
    widget.wallpaper_resume_requested.connect(lambda: asked.append(True))
    widget.set_wallpaper_paused(True)
    assert "wallpaper_resume" in widget.areas()
    img = QImage(widget.size(), QImage.Format.Format_ARGB32)
    widget.render(img)
    widget.clicked("wallpaper_resume")
    assert asked == [True]


@pytest.mark.parametrize("state", ["idle", "checking", "available", "downloading",
                                   "installing", "current", "failed"])
def test_update_button_paints_in_every_state_and_fits_the_panel(widget, state):
    widget.set_update_state(state, "9.0.0", 0.42)
    for night in (False, True):
        widget.show_state(night, widget.info)
        at_progress(widget, 1.0)
    areas = widget.areas()
    card = widget.card()
    assert card.contains(areas["update"]) and card.contains(areas["update_on_launch"])
    width = QFontMetricsF(ui.font(12.5)).horizontalAdvance(widget.update_button_text())
    assert width < areas["update"].width() - ui.u(16)


def test_check_for_updates_turns_into_update_now(widget):
    asked = []
    widget.update_requested.connect(lambda: asked.append(1))
    at_progress(widget, 1.0)
    assert widget.update_button_text() == "check for updates"
    widget.clicked("update")
    widget.set_update_state("checking")
    widget.clicked("update")                     # busy: ignored
    widget.set_update_state("available", "9.0.0")
    assert widget.update_button_text() == "update now"
    assert widget.update_note() == "9.0.0 is ready"
    widget.clicked("update")
    assert len(asked) == 2


def test_update_on_launch_toggle_saves_with_settings(widget):
    saved = []
    widget.settings_saved.connect(saved.append)
    at_progress(widget, 1.0)
    assert widget.settings_update_on_launch is True
    widget.clicked("update_on_launch")
    widget._save_integrated_settings()
    assert saved[-1]["update_on_launch"] is False


def test_different_times_on_some_days(app):
    w = ui.FlowWidget(False, False)
    w.show()
    w.begin_settings(dict(VALUES))
    w._settings_animation.stop()
    at_progress(w, 1.0)
    closed_height = w.card().height()
    assert "day_0" not in w.areas() and not w.alt_light_field.isVisible()
    w.clicked("alt_enabled")
    assert w.card().height() == closed_height + ui.u(w.ALT_ROWS)
    assert w.alt_light_field.isVisible() and w.alt_dark_field.isVisible()
    card = w.card()
    for name, rect in w.areas().items():
        assert card.contains(rect), name
    boxes = [w.day_box(i) for i in range(7)]
    assert all(a.right() < b.left() for a, b in zip(boxes, boxes[1:]))
    w.clicked("day_0")                                  # Monday on; Saturday, Sunday already
    w.clicked("day_6")                                  # Sunday off
    saved = []
    w.settings_saved.connect(saved.append)
    w.alt_light_field.edit.setTime(ui.QTime(10, 0))
    w.alt_dark_field.edit.setTime(ui.QTime(22, 30))
    w._save_integrated_settings()
    v = saved[-1]
    assert (v["alt_enabled"], v["alt_days"], v["alt_light_at"], v["alt_dark_at"]) == \
        (True, [0, 5], "10:00", "22:30")
    w.close()


def test_weekday_times_must_differ_and_need_a_day(app):
    w = ui.FlowWidget(False, False)
    w.show()
    w.begin_settings(dict(VALUES, alt_enabled=True, alt_days=[5]))
    w._settings_animation.stop()
    at_progress(w, 1.0)
    saved = []
    w.settings_saved.connect(saved.append)
    w.alt_dark_field.edit.setTime(w.alt_light_field.time())
    w._save_integrated_settings()
    assert not saved and w.settings_error == "times must differ"
    w.alt_dark_field.edit.setTime(ui.QTime(21, 0))
    w.clicked("day_5")                                  # no day left
    w._save_integrated_settings()
    assert saved[-1]["alt_enabled"] is False
    w.close()


def test_follow_sunrise_and_sunset(app):
    w = ui.FlowWidget(False, False)
    w.sun_preview = lambda lat, lon, lo, do: f"light {lo} · dark {do}"
    w.show()
    w.begin_settings(dict(VALUES))
    w._settings_animation.stop()
    at_progress(w, 1.0)
    w.clicked("sun_enabled")
    assert w.place_field.isVisible() and not w.light_field.isVisible()
    assert not w.light_offset_field.isVisible()
    saved = []
    w.settings_saved.connect(saved.append)
    w._save_integrated_settings()
    assert not saved and w.settings_error == "choose a place"
    w._place_typed("newark")
    assert w.place_results[0].label == "Newark, New Jersey, United States"
    w._place_chosen("Newark, New Jersey, United States")
    w.clicked("sun_adjust")
    assert w.light_offset_field.isVisible() and w.dark_offset_field.isVisible()
    card = w.card()
    for name, rect in w.areas().items():
        assert card.contains(rect), name
    w.light_offset_field.edit.setValue(15)
    w.dark_offset_field.edit.setValue(-30)
    assert w.light_offset_field.edit.text() == "+15 min"
    assert w.sun_today_text() == "light 15 · dark -30"
    w._save_integrated_settings()
    v = saved[-1]
    assert v["sun_enabled"] and v["sun_place_label"] == "Newark, New Jersey, United States"
    assert (round(v["sun_lat"], 2), round(v["sun_lon"], 2)) == (40.74, -74.17)
    assert (v["sun_light_offset_min"], v["sun_dark_offset_min"]) == (15, -30)
    w.close()


def test_screen_chips_edit_each_screens_pictures(app):
    w = ui.FlowWidget(False, False)
    w.show()
    w.set_values(dict(VALUES, light_wallpaper="luiimu:day", dark_wallpaper="luiimu:night",
                      monitor_wallpapers={"B": {"dark": "luiimu:b-night", "label": "x"}}))
    w.set_screens([("A", "screen 1")])
    assert w.screens == []                               # one screen: no chips
    w.set_screens([("A", "screen 1"), ("B", "screen 2")])
    w.toggle_colors()
    w._settings_animation.stop()
    at_progress(w, 1.0)
    assert {"screen_0", "screen_1", "screen_2"} <= set(w.areas())
    card = w.card()
    for name, rect in w.areas().items():
        assert card.contains(rect), name
    w.clicked("screen_2")
    assert w.settings_wallpapers == {LIGHT: "", DARK: "luiimu:b-night"}
    w.set_wallpaper(LIGHT, "luiimu:b-day")
    w.clicked("screen_1")
    w.set_wallpaper(DARK, "luiimu:a-night")
    w.clicked("screen_0")
    assert w.settings_wallpapers == {LIGHT: "luiimu:day", DARK: "luiimu:night"}
    saved = []
    w.settings_saved.connect(saved.append)
    w._save_integrated_settings()
    mw = saved[-1]["monitor_wallpapers"]
    assert mw == {"A": {LIGHT: "", DARK: "luiimu:a-night", "label": "screen 1"},
                  "B": {LIGHT: "luiimu:b-day", DARK: "luiimu:b-night", "label": "screen 2"}}
    w.close()


def test_typed_offsets_snap_to_five_minute_steps(app):
    assert [ui.snap_offset(m) for m in (7, 8, -7, -8, 2, 0, 125, -130)] == \
        [5, 10, -5, -10, 0, 0, 120, -120]
    box = ui.SignedSpinBox()
    box.setRange(-120, 120)
    assert box.valueFromText("+7 min") == 5 and box.valueFromText("-13 min") == -15


def test_places_with_the_same_name_can_each_be_chosen(app):
    from luiimu import places
    w = ui.FlowWidget(False, False)
    w._place_typed("suzhou")
    same = [p for p in w.place_results if p.label == "Suzhou, China"]
    assert len(same) >= 2
    labels = ui.place_labels(w.place_results)
    assert len(set(labels)) == len(labels)
    second = labels[w.place_results.index(same[1])]
    w._place_chosen(second)
    assert (w.settings_place["lat"], w.settings_place["lon"]) == (same[1].lat, same[1].lon)
    assert places  # imported for the bundled data
    # Editing the text drops the choice, so saving asks for a new one.
    w._place_typed("suz")
    assert w.settings_place is None
    w.close()


def test_one_screen_paints_no_screen_chips(app):
    w = ui.FlowWidget(False, False)
    w.show()
    w.set_values(dict(VALUES))
    w.set_screens([("A", "screen 1")])
    w.toggle_colors()
    w._settings_animation.stop()
    at_progress(w, 1.0)
    painted = []
    real = ui.paint_pill
    ui.paint_pill = lambda p, r, *a, **k: (painted.append(r), real(p, r, *a, **k))[1]
    try:
        w.grab()
    finally:
        ui.paint_pill = real
    assert w.screen_box(0) not in painted
    w.close()
