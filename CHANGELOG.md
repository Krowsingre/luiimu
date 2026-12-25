# Changelog

## 2.13.2

- Settings rows renamed: *different times on some days* is now **weekday schedules**,
  and *wait until I stop typing* is now **wait while typing**, with no note under it.

## 2.13.1

- Turning on different pictures per screen while luiimu is still backing up your
  wallpaper now waits for that to finish, so the two never write the desktop at once.
- Two places with the same name (such as the two Suzhous in China) show their
  coordinates in the suggestions, and choosing the second one really picks it.
- Editing the place after choosing one clears the choice, so saving asks you to pick
  again instead of keeping the old place.
- A typed sunrise or sunset adjustment such as *+7 min* becomes the nearest 5-minute
  step, so it survives a restart.
- With one screen, no stray *all* chip is drawn behind the light wallpaper row.
- A damaged day list in settings.json no longer stops luiimu from starting.

## 2.13.0

- **A different picture on each screen.** With two or more screens connected, the
  wallpaper section has screen chips (*all*, *1*, *2*…). Choose light and dark pictures for
  a screen; anything you leave empty uses the *all* picture.
- Each screen is looked after like one desktop was in 2.8.3: its own backup of your
  picture, finished or undone after a crash, and paused (with *resume*) if you change that
  screen yourself.
- An unplugged screen keeps its record and catches up when it's plugged back in. Screens
  are told apart by Windows' device path, so two identical monitors stay separate.
- If your wallpaper position is Span, luiimu asks once to switch to Fill (different
  pictures can't span), and puts Span back when you stop using per-screen pictures.
- Theme packs still show their pair on every screen; your per-screen choices come back
  when you remove the theme.

## 2.12.0

- **Wait until I stop typing.** A new Settings row, off until you turn it on. An automatic
  switch waits until you stop typing for 3 seconds, so the screen doesn't flip mid-sentence.
  Typing can hold a switch for 2 minutes at most (time spent waiting for a full-screen app
  doesn't count). The status line says *dark after typing* meanwhile.
- A click on Light, Auto or Dark, a Settings save and waking from sleep never wait.
- Privacy: luiimu notes only the time of the last key press. It never asks Windows which
  key it was and logs nothing about keys. With the setting off, nothing is listened to.

## 2.11.0

- **Follow sunrise and sunset.** A new row at the top of Settings. When it's on, the two
  times are replaced by a place, *today* (for example *light 7:16am · dark 4:31pm*) and
  *adjust timing*, which moves the light and dark switches up to two hours earlier or
  later in 5-minute steps. Turning it off brings your fixed times back.
- Search ~34,000 places by name (accents don't matter), or type coordinates such as
  *40.7, -74.0*. With an empty search, the largest places in your Windows region come first.
- Days with different times keep their fixed times; the day after one follows the sun
  again from midnight.
- Polar days and nights work: luiimu stays light or dark and the status line names the
  day the sun comes back. A manual Light or Dark then lasts until that switch.
- Nothing goes online. Places come from GeoNames (CC BY 4.0) and are built into luiimu.

## 2.10.0

- **Different times on some days.** Settings has a new row, *different times on some
  days*. Turn it on, tick the days (Saturday and Sunday to start with) and give those days
  their own light and dark times. The status line names the day when the next switch
  isn't today: *light tomorrow at 9:00am*, *light monday at 7:00am*.
- **Clock changes can't undo a switch.** The schedule is now worked out as moments in UTC.
  In the hour that repeats when the clocks go back, a switch that already happened stays
  done (2.9.0 could switch back for that hour). A time inside the hour that's skipped when
  the clocks go forward happens when the skipped hour ends.
- luiimu asks Windows for the time zone directly, so changing it takes effect without a
  restart.
- A manual Light or Dark lasts until the next switch on that day's schedule.

## 2.9.0

- **luiimu has an installer.** `luiimu-setup-2.9.0.exe` installs it for your account
  (no admin prompt) with a Start menu entry. You no longer need `build.bat` to use it.
- **luiimu updates itself.** Settings has a new *updates* section:
  - *update on launch*, on by default, installs a newer release whenever luiimu starts,
    then starts it again.
  - *check for updates* turns into *update now* when there is one. A found update is
    remembered, so the button still says *update now* after you close and reopen
    luiimu. The tray menu has the same item.
  - Downloads come from the GitHub releases page and are checked against their
    published SHA-256. An update that fails to install isn't retried at every launch.
  - Updating never touches your files in Wallpapers, Themes or Music.
- Checking for updates is the only network use in luiimu, and with update on launch
  off nothing connects until you press the button.

## 2.8.3

A reliability release: no new features. Everything here fixes something that could go
wrong in 2.8.2.

- **A switch Windows refuses is no longer counted as done.** luiimu now reads both theme
  values back after switching. If Windows didn't take the change, or took only half of it,
  the status line says *couldn't switch to dark · retrying*, the wallpaper waits for the
  theme, and luiimu tries again (5 s, 15 s, 1 min, then every 5 min) with one notification
  instead of one per try. If only the announcement to other apps failed, only that is
  repeated.
- **Your wallpaper is safer.**
  - Before luiimu first replaces your desktop picture, it explains what it will do and
    asks.
  - The copy of your picture is checked byte for byte and saved, together with a record
    of what to put back, *before* anything changes. If that can't be saved, luiimu leaves
    the desktop alone and tells you. (2.8.2 could delete its only copy, or go ahead
    without one.)
  - Turning switching off forgets your original only once it is really back on screen.
    If putting it back fails, luiimu says so once, keeps everything, and tries again later.
  - Closing luiimu, or a crash, in the middle of a change no longer loses anything: the
    next start finishes or undoes it.
  - The widget never freezes waiting for Windows to set a picture, and exiting no longer
    waits for it.
- **If you change the wallpaper yourself, luiimu stops switching it** (for that screen)
  until you click *resume* in the theme panel or Tray > Resume wallpaper switching. This
  also applies if you pick one of luiimu's own pictures yourself.
- **A hand-edited manual hold can no longer stop the schedule.** A Light/Dark hold now
  ends at a stored UTC time. 2.8.2's holds are converted when 2.8.3 starts.
- **Settings are checked one by one.** A bad value falls back to its own default without
  resetting the others, and luiimu keeps a last good copy (`settings.json.bak`) to use if
  the file is damaged or missing.
- **Builds can't lose your files.** `build.bat` now builds into `build\stage`, copies
  Wallpapers, Themes and the new Music folder (keeping what you added), checks every file
  by SHA-256, runs a self-test of the built exe, and only then swaps it in. If anything
  fails, `dist\luiimu` stays as it was, and the build before is kept in
  `dist\luiimu.previous`. A file from the current build that would go missing stops the
  build.
- **Tests run in stages and on Windows too.** The controller tests no longer skip
  themselves on Windows. Every test must belong to a stage, and the build stops if a
  required stage skips or misses any test. A crash test interrupts every save and
  wallpaper call in turn and checks that the next start recovers.
- New: `luiimu.exe --self-test --report <file>`, and `tools\perf.py` to measure startup,
  idle CPU, memory and size against earlier releases.

## 2.8.2

- Removed desktop auto-scroll and its global shortcut. Firefox can now receive Ctrl+Space for Luiimu Smooth Scroll.

## 2.8.1

- Auto-scroll sends high-resolution wheel increments at a steady cadence for smoother
  reading. Delayed timer ticks are capped so they do not send a burst of scrolling.

## 2.8.0

- Added opt-in Windows auto-scroll with Ctrl+Space to start or stop, plus tray
  controls and saved shortcut, speed, direction and manual-scroll preferences.
- Scroll sessions stop when the pointer, focus, or target changes.

## 2.7.2

- **The collapse chevrons are back to their 2.7.0 drawing and size** (and so is mini
  mode's expand chevron). The gear, theme and minimize icons keep one matched size.
- **Wallpaper moved to the theme panel.** Background / Wallpaper (dim in dark mode,
  switch with mode, the light and dark pictures) now sits under the theme button and
  Ctrl+C, below glass colour and theme. The panel ends with Save and Cancel; Save keeps
  the wallpaper changes. Settings now holds only the times, room light and startup.
- **One text colour in the panels.** Captions (glass colour and its name, background /
  wallpaper), the small notes under rows (*while switching is off*, *presets remain
  saved when off*) and the picture names use the same colour as the row labels.
  *Dim wallpaper in dark mode* is no longer faded while switching is on.
- **Lighter theme glow.** Summer and Winter's halo around the card, their border and the
  glow under the selected button are about half as strong.

## 2.7.1

- **Theme button.** A new header button between the gear and the mini-mode chevrons
  opens or closes the theme and colour panel, the same as Ctrl+C. Its icon is a circle
  split by an S-curve, drawn in the same colour as the other icons.
- **Equal icons.** Every header icon (and both mini-mode icons) is drawn at one size and
  one line weight, and each fills the same height. The minimize-to-tray icon no longer
  looks smaller than the gear and the chevrons.
- The four header buttons are the same width at an equal spacing.

## 2.7.0

- **Theme packs.** luiimu reads theme packs from a `Themes` folder beside `luiimu.exe`.
  The Seasonal Theme Pack ships with it: **Summer** (warm dusk glass) and **Winter**
  (aurora ice glass).
- **Choosing a theme** (Ctrl+C > theme, or Tray > Theme):
  - the widget, Settings, the colour panel and mini mode take the theme's colours from
    its `theme.json`: tinted glass, a coloured edge glow, and its own colours for the
    light, auto and dark buttons, the toggles and the fields;
  - its light and dark wallpapers are equipped, with *switch backgrounds with mode*
    turned on.
- **After applying a theme,** you can still choose other wallpapers in Settings.
  Choosing the theme again re-equips its pair.
- **Removing a theme** (*None*) puts back your own glass colour and the wallpaper setup
  you had before the first theme.
- **Glass colour while a theme is on:** the swatches show *set by theme* and the tray's
  Glass colour menu is greyed out, because a theme sets its own colours.
- **Theme folders are read whenever the theme list opens.** You can drop in a new pack,
  or replace a wallpaper inside one, without restarting. A swapped picture is picked up
  the next time it is applied.
- **Tray > Theme > Open Themes folder.**
- **Safe reading:** a broken `theme.json` is skipped with a line in the log. Wallpaper
  names must be plain file names inside the theme's own folder, and colours must be
  `#RRGGBB`.
- `build.bat` copies `Themes` next to the exe, and keeps packs you added there when it
  rebuilds.

## 2.6.1

- **Your own luiimu wallpapers.** luiimu's pictures now live in a `Wallpapers` folder
  beside `luiimu.exe`. Drop pictures in and they appear the next time you open the
  picker, with no rebuild. Name two files `<name>-light.jpg` and `<name>-dark.jpg` to make
  a pair; any other picture is offered on its own. `build.bat` keeps pictures you added
  there when it rebuilds.
- **Four built-in pairs:** definition, frost lake, eclipse and dusk, all 3840 × 2160.
- **The built-in row pages.** Four thumbnails per page, with arrows and a page count by
  the caption (or scroll the mouse wheel over the row). A pair is never split across
  pages, and the picker opens on the page of the current choice.
- **Double-click mini mode** to go back to the full widget.
- **Ctrl+C no longer stops working.** The shortcuts were registered twice, once on the
  widget and again on its right-click menu, and Qt ignores a key that two shortcuts
  claim. The widget now reads its keys directly from any key press in its window. Ctrl+C
  in a field with selected text still copies.
- **Settings sections each have their own divider:** schedule, startup, background /
  wallpaper, then save / cancel. The colour panel likewise: glass colour, theme, done.
- **Glass animation** is clearly visible now. A soft light sweeps across the glass, the
  frost drifts, and clicks send a brighter wash and edge glint. It runs at about 15 fps
  at rest and 60 fps during a click effect.
- **Tray > Options > Glass animation** turns it on or off.

## 2.6.0

- **Built-in wallpapers.** Two pairs ship with luiimu, *definition* and *frost lake*, at
  3840 × 2160. None is active until you choose one.
- **Wallpaper picker.** *Choose* now opens a small glass picker beside the widget:
  - luiimu's own pictures, with *set light and dark together* (on by default);
  - your pictures from Pictures, Windows' wallpaper folder and the Desktop, with a
    search box (thumbnails load in the background, the ones on screen first);
  - *browse…* for any file, as before.
  A built-in choice is saved by name, so moving luiimu doesn't break it. When it is
  applied, luiimu copies it to `%LOCALAPPDATA%\luiimu\wallpapers\` first.
- **Settings spacing.** One spacing scale throughout: 16 px between a divider and its
  rows, 8 px between rows, and the same gap before each section caption. The rows and
  their order are unchanged. The status line is now centred under the mode buttons.
- **Keyboard shortcuts** while the widget has focus:
  - Ctrl+1 / Ctrl+2 / Ctrl+3: Light / Auto / Dark.
  - Ctrl+C: the glass colour panel. It opens below the widget like Settings, with the
    eight colours and a theme list (no themes yet). Ctrl+C again or *done* closes it.
  - Ctrl+M: mini mode on or off.
  They don't work while another app is in front, so copy and browser tab keys are
  untouched. The widget's right-click menu lists them.

## 2.5.0

- **Dimmed wallpaper in dark mode.** Your own wallpaper, darkened by an adjustable 10–90%.
  It is used while the per-mode pictures are off.
- **Follow room light.** On PCs with an ambient light sensor, Auto can follow the room
  instead of the clock. It waits 2 minutes, so a passing shadow is ignored. The option
  only appears when a sensor exists.
- **Tray > Options:**
  - *Wait for full-screen apps*: a scheduled switch is held while a game, a video or a
    presentation is full screen.
  - *Pause glass on battery*.
  - *Dark mode in battery saver*.
- **Glass colours:** red, orange, yellow, green, blue, indigo and violet alongside mono,
  in the tray under Glass colour.
- **Icon:** the exe and shortcut icon is now the tray's half disc, generated by
  `tools/make_icon.py`.
- **Wallpaper restore:** if you change your wallpaper in Windows while a luiimu picture
  is showing, luiimu now keeps your change instead of overwriting it later.
- New dependency for the light sensor: the `winrt` packages, Windows only. luiimu still
  runs without them; it just won't offer the room-light option.

## 2.4.1

- **Fixed:** turning the wallpaper switcher off could bring back one of luiimu's own
  pictures instead of yours.
  - **Cause:** Windows takes a moment to change the wallpaper, and luiimu does it in the
    background. When the switcher was turned back on before an earlier change had
    finished, luiimu read the desktop too early. It then remembered its own light or
    dark picture as yours.
  - **Fix:** luiimu now waits for pending wallpaper changes before reading the desktop.
    It also keeps the memory of your wallpaper after the switcher is turned off. If one
    of its own pictures is on screen when the switcher is turned on again, it reuses
    that memory instead of remembering its own picture.

## 2.4.0

- **Wallpaper per mode.** Settings has a new Background / Wallpaper section, following the
  concept: a switch, then a picture, file name and *choose* button for light and for dark
  mode. The wallpaper changes with every theme switch, after the theme and in the
  background.
- **Turning the switcher off puts back the earlier desktop.** That covers the picture,
  its fit or fill setting, and a solid colour. A private copy of the picture is kept, so
  this works even if the original file is deleted. The chosen pictures stay saved while the
  switcher is off.
- Saving with the switcher on and no picture chosen shows "choose a background".
- Escape is left to an open file dialog.
- Uses only documented `SystemParametersInfo` calls.
- New tests:
  - remember, apply and restore (including a deleted original and a solid colour);
  - the switcher end to end through the controller;
  - the new Settings rows, thumbnails and choose button.

## 2.3.2

Fixes from the 2.3.1 review.

- **Crash logging.** Native crashes (Qt, graphics drivers) now leave a stack trace in
  `Logs\crash.log`. Each launch adds one dated line, so you can match a dump to its time.
  Qt's own warnings now go to `luiimu.log`. Before this, the windowed exe threw them away.
- **Lighter animation.** The glass used to repaint 10 times a second, nonstop. It now runs
  at about 30 fps only while the shimmer or the reaction plays, and at 4 fps for the slow
  ambient drift. Motion stops if Windows' *Animation effects* is off, or if you set
  `"glass_motion": false` in `settings.json`.
- **Settings error message.** It was cut off at "Choose two differen". It now reads
  "times must differ" and sits beside Save. It clears as soon as you change a time.
- **Opening animation.** The dark time field used to appear below the glass for a few
  frames. Each field now appears only once the panel has opened past it.
- **Settings toggling.** Tray and right-click "Settings..." no longer close Settings when
  they are already open. The gear still opens and closes them.
- **Time field colours.** The text now follows a theme switch that happens while Settings
  is open.
- **Enter saves Settings again.**
- **Right-click menu.** The duplicate "Minimize to tray" item is gone. Mini mode and Keep
  on top now use the same names and check marks as the tray.
- **Tests.** The source-text UI tests are replaced by real widget tests. They build the
  widget off-screen, paint every step of the Settings animation, and check the field
  positions, the error text, Enter, the gear toggle and the animation rate. Plain `pytest`
  now works as well as `py -m pytest`.
- **Removed.**
  - The unused `SettingsDialog`, about 130 lines.
  - Unused icons and imports, and a duplicate mouse handler.
  - The seven separate changelog files, merged into this one.
  - Out-of-date README notes.

## 2.3.1

- Fixed `KeyError: save` while Settings expanded.
- The Light / Auto / Dark row is centred between the header and the status line.

## 2.3.0

- The tray and widget menus are native `QMenu`s, replacing the custom glass popup. This
  gives standard sizing, dismissal and keyboard use.
- Mini mode is 232 × 64. Its top chevron expands; the lower arrow hides to the tray.
- Fixed the alignment of the scheduling fields, the toggle and Save / Cancel.

## 2.2.3 – 2.2.7

- Settings open inside the widget, below it, as one glass surface. If there is no room
  below, the whole window shifts up.
- Header: settings, mini mode (paired chevrons) and hide to tray (arrow into a line).
- One status line, for example "auto mode: dark at 7:00pm".
- Start with Windows became a toggle.
- Five procedural glass effects: light drift, breathing, flowing frost, a reaction to
  changes, and an edge shimmer on interaction.

## 2.2.0

- Monochrome glass interface with the Echolume font.

## 2.0 – 2.1

- Rewrite: one tested decision function, saved overrides, and a screen benchmark of the
  theme switch. See SWITCHING.md.
