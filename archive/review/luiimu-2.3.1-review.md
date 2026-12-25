# luiimu 2.3.1 review

Checked on Linux with PySide6 6.12 (offscreen): 18 tests pass, 1 skipped (needs `mss`).
Two of the bugs below were confirmed by rendering the widget; the screenshots are beside this file.
Nothing here was run on Windows.

## Errors

1. **The Settings error message is cut off.** "Choose two different times" is drawn in a box 100 px wide,
   but the text is about 134 px wide. On screen it reads "Choose two differen" and stops at the Save button
   (`err.png`). Location: `ui.py:838`. Fix: put the message on its own line above the buttons,
   or use the full 288 px width.
2. **The dark time field shows up before its panel has opened.** The fields appear at 45% of the animation,
   but the dark field sits lower than the panel has opened by then. For a few frames it hangs 7 px below
   the glass, outside the card (`p46.png`). Location: `ui.py:711`. Fix: show each field only once the panel
   has opened past that field's bottom edge.
3. **"Settings..." in the tray closes Settings if they are already open.** `begin_settings` works as a
   toggle (`ui.py:648`), which suits the gear button but not the menu item.
   Fix: let the gear toggle, and have the tray item only open Settings.
4. **The time fields keep the old text colour after a theme switch.** `restyle()` only runs when Settings
   opens. If 7 PM arrives while Settings is open, the field turns dark but its text stays dark too.
   Fix: call `restyle()` on both fields from `show_state`.
5. **The error message stays after you fix the times.** It only clears when Settings is reopened.
   Fix: clear it on `timeChanged`.
6. **Enter does nothing in the built-in Settings.** The old dialog saved on Enter; the new panel has no
   key handling. Fix: handle Return/Enter while `settings_open`.

## Lacking

7. **Native crashes leave no trace.** 2.3.0 mentions occasional crashes with no known cause. `setup_logging`
   only catches Python exceptions, and a Qt or driver crash kills the process without writing anything.
   Add `faulthandler.enable(open(log_dir / "crash.log", "a"))`. Also add `qInstallMessageHandler`
   so Qt's own warnings reach `luiimu.log`. That is the only way the next crash will say where it happened.
8. **The animation repaints all the time.** While the widget is visible it repaints the whole glass ten times
   a second, forever. Each frame took 4.6 ms here (9.6 ms with Settings open). On Windows a translucent
   window costs more again, because the whole layered window is re-uploaded every frame. That is constant
   CPU and GPU use for an app that otherwise idles. The 0.7 s edge shimmer gets only about 7 frames at
   that rate, so it looks choppy. Suggested fix: run at about 30 fps only while a reactive or shimmer effect
   is playing, drop to 1 to 2 fps for the slow ambient drift, and stop while the widget is fully covered.
   A setting to turn motion off would also help.
9. **The tests check spelling, not behaviour.** `test_ui_regression_source.py` checks that strings such as
   `'self.box(16, 52, 90, 34)'` appear in the source. Any harmless refactor will break it, and a real
   layout bug can pass it. Its last line, `(25 + 113) / 2 == 52 + 34 / 2`, compares two constants and is
   always true. A better test would build `FlowWidget` offscreen, call `begin_settings` and
   `_animate_settings(0.5)`, paint it, and check the hit areas and field geometry. That would have caught
   both the old `KeyError: save` and errors 1 and 2 above.
10. **`pytest` on its own cannot import `luiimu`.** Only `py -m pytest` works. `build.bat` uses
    `py -m pytest`, so the build is fine, but a `pyproject.toml` or `conftest.py` with
    `pythonpath = ["."]` would fix running it directly.

## Redundant

11. **The old `SettingsDialog` is no longer used.** It is about 130 lines (`ui.py:943-1072`). App still
    imports it and keeps `self.dialog` (`app.py:16, 59`). The icons `minus`, `close`, `check` and `right`
    are only used by it or by the removed glass menu. `QCursor` is imported but no longer used (`app.py:9`).
12. **The widget's right-click menu has two items that do the same thing.** "Minimize to tray" and
    "Hide to tray" both emit `hide_requested` (`ui.py:773-775`). The same menu says "Collapse" where the
    tray says "Mini mode".
13. **`FlowWidget.mousePressEvent` repeats the base class.** Its collapsed branch (`ui.py:757-763`)
    does exactly what `GlassWindow.mousePressEvent` already does. It can be deleted.
14. **The docs have piled up.** There are seven `CHANGELOG_v2.x.txt` files, and the README stacks notes from
    2.2.1, 2.2.6 and 2.3.0 that contradict each other and the code:
    - mini mode is listed as 160×48, 210×64 and 232×64;
    - "minus collapses" is no longer true;
    - the old Settings window is still described at 320×240;
    - the tray keyboard navigation it describes belonged to the removed glass menu;
    - the heading says 2.3.0;
    - it refers to preview images that are not in the zip.

    Fix: one `CHANGELOG.md`, and a README that only describes the current build.
15. **Two small leftovers in `app.py`.** The comment on `self.shown = None` in `_remember_layout` still
    refers to "the title text", which no longer exists. `info["current"]` is still built, but only the
    tooltip uses it.

## Fine as is

- The backend is unchanged from 2.2: scheduling, override persistence and the theme switch (`core.py`,
  `windows.py`, `bench.py`).
- Moving the tray menu to the native `QMenu` is reasonable, and it removed a real focus risk.
  The trade-off is that the menu no longer matches the glass look.
- Collapse and Settings close each other cleanly, and the widget returns to its original position when
  Settings closes.
