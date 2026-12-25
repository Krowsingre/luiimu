# luiimu 2.13.0

Automatic light/dark transitions for Windows 11, with a frosted-glass widget, a tray icon
settings built into the widget, and optional light and dark wallpapers.

## Install

Download `luiimu-setup-<version>.exe` from the
[latest release](https://github.com/krowsingre/luiimu/releases/latest) and run it. It
installs for your account only (no admin prompt) into
`%LOCALAPPDATA%\Programs\luiimu`, with a Start menu entry. Your settings stay where they
always were (`%LOCALAPPDATA%\luiimu`).

Windows may show a SmartScreen warning the first time, because the installer isn't
code-signed: choose *More info* > *Run anyway*.

Moving from a `build.bat` build: install, then copy anything you added to the old
`dist\luiimu\Wallpapers`, `Themes` or `Music` into the same folders in
`%LOCALAPPDATA%\Programs\luiimu`. Start with Windows moves to the installed copy by itself.

## Updates

Settings > updates:

- **update on launch** (on by default): each time luiimu starts it asks GitHub for the
  latest release, and if it is newer, downloads it, installs it silently and starts
  again. If an update fails to install, luiimu won't retry that version at every launch;
  it waits for you to press *update now*.
- **check for updates** checks now. If there is an update the button turns into
  **update now**. luiimu remembers a found update, so if you close it without updating
  (and update on launch is off), the button still says *update now* next time, without
  checking again.
- With update on launch off, luiimu makes no network connection until you press the
  button. Updating is the only thing luiimu uses the network for.
- Every download is checked against the SHA-256 published with the release before it
  runs. Updating never touches your own files in Wallpapers, Themes or Music: the
  installer adds its bundled pictures, themes and music only where a file doesn't exist
  yet, and never removes them (uninstalling leaves those folders too).
- Running from source, *update now* opens the releases page instead.

Making a release: set `APP_VERSION` in `luiimu/core.py`, add the CHANGELOG section,
merge, then publish a release on GitHub (Releases > Draft a new release, new tag
`v<version>` on main, Publish), or push that tag. The `installer` GitHub workflow builds
and tests everything, makes the installer and attaches it, with its `.sha256`, to the
release. Until it finishes (about 10 minutes), the release has no installer and luiimu
ignores it. Every pull request also builds the installer, as a workflow artifact.

## How it's made

Python + PySide6 + PyInstaller. The code is split by job:

| File | Job |
| --- | --- |
| `luiimu/core.py` | Settings, the decision (what the theme should be now) and logging. Pure Python, unit tested. |
| `luiimu/monitors.py` | Per-screen wallpaper through IDesktopWallpaper (ctypes, no extra packages). |
| `luiimu/activity.py` | Key-press times for *wait until I stop typing* (Raw Input, only while it's on). |
| `luiimu/sun.py` | Sunrise and sunset (NOAA equations) as one light/dark timeline, with offsets. |
| `luiimu/places.py` | Search the bundled places list (`assets/places.csv.gz`, built by `tools/make_places.py`). |
| `luiimu/schedule.py` | The schedule as transitions at UTC instants: weekday schedules, clock changes, the status text. |
| `luiimu/windows.py` | The only code that touches Windows: the theme switch, wallpaper, start with Windows, the animation setting. |
| `luiimu/ui.py` | The widget, its built-in Settings panel and the painted glass. |
| `luiimu/themes.py` | Theme packs from the Themes folder (theme.json). No Qt. |
| `luiimu/wallpapers.py` | The built-in wallpapers and finding your pictures. No Qt. |
| `luiimu/desktop.py` | Owns the desktop picture: the backup of yours, what luiimu applied, and putting yours back. Every step runs on one worker thread and is recorded in `desktop.json`, so an interrupted run is finished at the next start. |
| `luiimu/fakes.py` | A pretend Windows, for the controller tests (on every OS) and `--self-test`. |
| `luiimu/selftest.py` | `luiimu.exe --self-test --report <file>`: checks a build without touching anything real. |
| `luiimu/faults.py` | Named crash points, so the tests can interrupt every save and wallpaper call. |
| `luiimu/updater.py` | Checks GitHub for a newer release, downloads and verifies its installer, and starts it. No Qt. |
| `luiimu/imaging.py` | The dimmed copy of your wallpaper (runs in the background). |
| `luiimu/glass_motion.py` | The maths behind the glass animation. No Qt. |
| `luiimu/app.py` | Wires it together: one heartbeat, the tray, Escape keys, single instance. |
| `luiimu/bench.py` | Measures how fast the screen finishes switching. See SWITCHING.md. |
| `tests/` | In stages: `unit`, `controller`, `qt`, `win` (real Windows, opt-in) and `packaged` (the built exe). Every test must have exactly one stage. |
| `tools/build.py` | The build that `build.bat` runs: tests, PyInstaller into `build\stage`, content checks, deploy with rollback. |
| `tools/installer.py`, `tools/installer.iss` | The Inno Setup installer, made from a verified `dist\luiimu` (without your own files) and the repository's Wallpapers, Themes and Music. |
| `.github/workflows/release.yml` | Builds the installer on every pull request, and publishes a release for a `v*` tag. |
| `tools/perf.py` | Startup, idle CPU, memory and size of a build, compared with earlier releases. |

## Build and run

1. Exit any running luiimu from its tray.
2. Run `build.bat`. It installs dependencies, runs each test stage (it stops if any test
   fails or is skipped), builds into `build\stage`, copies Wallpapers, Themes and Music
   (yours from the current `dist\luiimu` win, and every file is checked by SHA-256),
   runs the packaged self-test, and only then swaps the new build in. If anything fails,
   `dist\luiimu` is left as it was. The build before is kept in `dist\luiimu.previous`.
3. Launch `dist\luiimu\luiimu.exe`. Keep the `dist\luiimu` folder together.
4. With [Inno Setup 6](https://jrsoftware.org/isinfo.php) installed, the build also makes
   `dist\installer\luiimu-setup-<version>.exe` (or run `py tools\installer.py` later).

To run from source: `py run.py`. To run the tests: `py -m pytest` (or one stage:
`py -m pytest -m controller`). The real-Windows tests change the theme and wallpaper for a
moment and put them back; run them with `set LUIIMU_INTEGRATION=1` first, ideally in
Windows Sandbox.

Command line:

- `luiimu.exe --background` starts with the widget hidden. Start with Windows uses this.
- `luiimu.exe --switch dark` (or `light`) switches once and exits, with no window. Add
  `--method classic`, `atomic` or `system-first` to choose how.
- `luiimu.exe --self-test --report report.json` checks a build and changes nothing.
- `py -m luiimu.bench` runs the switch benchmark.
- `py tools\perf.py measure dist\luiimu\luiimu.exe --out perf\baseline-2.8.3.json`
  measures a build; `py tools\perf.py compare` checks it against earlier ones.

## How it behaves

- **Schedule.** Light at 7:00 AM and dark at 7:00 PM by default. Either time can come
  first in the day. *Different times on some days* gives the days you tick (Saturday and
  Sunday to start with) their own times.
- **Sunrise and sunset.** *Follow sunrise and sunset* replaces the two times with a place
  (search ~34,000 towns, or type "lat, lon") and today's light and dark times. *Adjust
  timing* moves each switch up to two hours either way. Days with different times keep
  their fixed times. Near the poles, a day the sun never rises stays dark; offsets that
  leave no daylight keep the day dark too. Nothing goes online: the places list and the
  maths (NOAA's solar equations) are built in.
- **A picture per screen.** With two or more screens connected, the wallpaper section of
  the theme panel shows chips: *all*, *1*, *2*… Pick a screen and choose its light and dark
  pictures; a mode you leave empty uses *all*'s picture. Each screen gets its own record
  (the same backup, crash recovery and pause-after-your-change as one screen), made just
  before luiimu first changes that screen. A screen you unplug keeps its record until it
  comes back. If the position is Span, luiimu asks once to use Fill and puts Span back
  afterwards. A theme pack shows its pair on every screen and your per-screen choices
  come back when it's removed. Per-virtual-desktop wallpapers aren't supported (Windows
  has no documented way).
- **Wait until I stop typing** (Settings, off until you turn it on). An automatic switch
  waits until you haven't pressed a key for 3 seconds, for at most 2 minutes of typing.
  A click, a Settings save and waking from sleep never wait. luiimu notes only *when* a
  key was pressed: it never asks Windows which key, and logs nothing about keys. Key
  presses in an app running as administrator may not reach luiimu; then it doesn't wait.
- **Clock changes.** Each time is turned into a moment in UTC once, so the hour that
  repeats when the clocks go back can't undo a switch, and a time inside the skipped hour
  happens when that hour ends.
- **Light / Auto / Dark.** Light or Dark holds until the next scheduled transition, then
  Auto resumes by itself. The hold is saved, so it survives a restart.
- **One decision, checked every 2 seconds.** luiimu works out what the theme should be
  right now, and switches only when that answer changes. Sleep, a clock change and a
  restart are handled the same way. If you change the theme yourself in Windows Settings,
  luiimu leaves it alone until the next transition.
- **A switch Windows refuses is retried.** luiimu reads both theme values back after
  every switch. If Windows didn't take the change (or took only half of it), the switch
  isn't counted as done: the status line says *couldn't switch to dark · retrying*, the
  wallpaper waits, and luiimu tries again after 5 s, 15 s, 1 min, then every 5 min. You
  get one notification per request, not one per try.
- **Widget (320 × 130).**
  - The header has four buttons. The gear, theme and minimize icons are drawn at one
    size and line weight; the chevrons keep their own:
    - the gear opens or closes Settings;
    - the theme button (a circle split by an S-curve) opens or closes the theme panel
      (glass colour, theme and wallpaper), like Ctrl+C;
    - the paired chevrons switch to mini mode;
    - the arrow into a line hides to the tray.
  - Double-clicking an empty part of the widget switches to mini mode, and
    double-clicking mini mode switches back.
  - Drag the widget anywhere. Its position, size and pin are saved, and it is pulled back
    on-screen if a monitor has gone.
- **Mini mode (232 × 64).** The top chevron or a double-click expands; the lower arrow
  hides to the tray.
  Drag it by its body.
- **Settings.** They open inside the widget, below it, with the light and dark times,
  Follow room light (only on PCs with a light sensor) and Start with Windows. Enter or Save
  keeps the changes; Escape or Cancel closes without saving. If there is no room below the widget, the whole window shifts up while Settings
  are open.
- **Wallpaper.** In the theme panel (the theme button or Ctrl+C), under Background /
  Wallpaper, choose a picture for light mode and one for dark mode, then turn on
  *switch backgrounds with mode* and save. Glass colour and theme apply as soon as you
  pick them; the wallpaper section waits for Save.
  - **Choosing:** *choose* opens a picker beside the widget. The top row has luiimu's own
    pictures, four to a page: use the arrows by the caption or the mouse wheel. With *set
    light and dark together* on, either half of a pair sets both modes. Below is *your
    pictures*: up to 400 pictures from your Pictures folder, Windows' wallpaper folder and
    your Desktop, with a search box. *browse…* opens a file dialog for anything else.
  - **luiimu's own pictures** are the files in the `Wallpapers` folder beside
    `luiimu.exe`: definition, frost lake, eclipse and dusk to start with. Add your own and
    they appear the next time the picker opens. `<name>-light.jpg` plus
    `<name>-dark.jpg` make a pair; any other picture is a single choice. They are saved
    by name, not path, and copied to `%LOCALAPPDATA%\luiimu\wallpapers\` when first
    shown, so Windows always has a file that stays put.
  - **Turning it on:** the first time, luiimu explains what it will do and asks
    (Continue / Cancel). It then remembers the desktop exactly as it is: the picture, its
    fit or fill setting, and a private copy of the picture, checked byte for byte, in
    case the original is later deleted. That record is saved in
    `%LOCALAPPDATA%\luiimu\desktop.json` *before* anything changes; if it can't be
    saved, luiimu leaves your desktop alone and says so. It then shows the picture for
    the current mode, and changes it with every theme switch, scheduled or manual.
  - **Turning it off:** luiimu puts that remembered desktop back, and only forgets it
    once Windows shows it again. If that fails (for example, both the picture and its
    copy are gone), luiimu says so once, keeps the record, and tries again later. Your
    two pictures stay chosen for next time.
  - **If you change the wallpaper yourself** while luiimu's picture is up (in Windows
    Settings, or by picking one of luiimu's pictures yourself), luiimu stops switching
    it: *paused: changed outside luiimu* shows under *switch backgrounds with mode*.
    Click *resume* by the Background / Wallpaper caption, or Tray > Resume wallpaper
    switching, and your new picture becomes the one luiimu puts back. Turning the
    feature off also ends the pause and keeps your picture.
  - **Interrupted?** If luiimu is closed or crashes in the middle of a change, it
    finishes or undoes it at the next start.
  - **Behaviour details:**
    - If only one mode has a picture, the other mode leaves the desktop as it is.
    - The wallpaper changes just after the theme, in the background, so it never slows
      the switch.
    - The same picture is used on every monitor.
  - **Limit:** if the desktop was a slideshow or Windows Spotlight, luiimu puts back the
    picture that was showing, as a still image. Re-enable the slideshow or Spotlight in
    Windows Settings.
- **Dimmed wallpaper in dark mode.** Set *dim wallpaper in dark mode* to 10–90% (off by
  default). In dark mode, luiimu shows a darkened copy of your own wallpaper; in light mode
  it puts the original back. This applies while *switch backgrounds with mode* is off.
  The copy is made once per picture and percentage, in the background.
- **Follow room light.** On a PC with an ambient light sensor, Auto follows the room
  instead of the clock.
  - It goes dark when the room stays below about 40 lux for 2 minutes, and light when it
    stays above about 150 lux for 2 minutes, so a passing shadow does nothing.
  - A hand-picked Light or Dark still wins. If the sensor stops answering, the clock takes
    over.
  - The thresholds are `light_dark_below_lux`, `light_light_above_lux` and
    `light_wait_seconds` in `settings.json`.
  - Without a sensor the option does not appear.
- **Tray.** Click the icon to show or hide the widget. Right-click for:
  - Light / Auto / Dark mode;
  - Widget (show or hide, mini mode, keep on top);
  - Options:
    - *Wait for full-screen apps* (on by default). A scheduled switch waits while a
      full-screen app, game or presentation is in front, and happens when you leave it.
      Clicking Light / Auto / Dark yourself always switches at once.
    - *Glass animation* (on by default). Turns the moving glass on or off. It also stays
      still when Windows' *Animation effects* is off.
    - *Pause glass on battery* (on by default). The glass animation stops while unplugged.
    - *Dark mode in battery saver* (off by default). In Auto, battery saver switches to
      dark. This helps most on OLED screens.
  - Glass colour: mono, red, orange, yellow, green, blue, indigo or violet. Each is pale,
    bright glass in light mode and deep glass in dark mode.
  - Open logs folder;
  - Settings...;
  - Exit.

  Right-clicking the widget gives mini mode, keep on top, glass colour, Settings and hide
  to tray.
- **Theme packs.** Pick one from the colour panel (the theme button or Ctrl+C, then theme) or Tray > Theme.
  - **Applying a theme:** it recolours the whole widget from its `theme.json` and
    equips its light and dark wallpapers.
  - **Removing it:** choosing *None* brings back your glass colour and your earlier
    wallpaper setup.
  - **Included:** Summer and Winter, in `Themes\` beside the exe.
  - **Making your own:** add a folder with a `theme.json` (copy one of the included
    ones) and its two pictures. It appears the next time the theme list opens.
  - **Swapping a wallpaper:** to swap a theme's wallpaper, replace its picture and
    keep the file name, or change the name in `theme.json`.
- **Keyboard shortcuts** (only while the widget has focus, so other apps keep their own):
  - Ctrl+1, Ctrl+2, Ctrl+3: Light, Auto, Dark.
  - Ctrl+C: opens or closes the glass colour panel below the widget: the eight colours
    and a theme list, which is empty for now.
  - Ctrl+M: mini mode on or off.
- **Escape.** Once closes Settings or the colour panel, or hides the widget if Settings are closed. Twice
  within about half a second exits luiimu. luiimu must have focus.
- **Glass motion.** A soft light sweeps across the glass at about 15 fps, and a click
  plays a brief wash and edge glint at about 60 fps. Motion stops while the widget is hidden. It is also
  off when Windows' *Animation effects* is off (Settings > Accessibility > Visual effects),
  or when Tray > Options > *Glass animation* is off.

## Files it writes

- `Logs\luiimu.log` beside the exe, or `%LOCALAPPDATA%\luiimu\Logs` if that folder is
  read-only. It records each switch with timings, along with Qt warnings and Python errors.
- `%LOCALAPPDATA%\luiimu\wallpaper-before.*` is the private copy of your desktop
  picture. `wallpaper-dim-*.jpg` is the dimmed copy. `wallpapers\` holds copies of the
  built-in pictures you have used.
- `Logs\crash.log` gets one line per launch. If luiimu ever disappears, the stack trace of
  the native crash is below the last of those lines. Please send that file.
- `%LOCALAPPDATA%\luiimu\settings.json` holds the times, layout, held mode, `switch_method`,
  `glass_motion`, the two wallpapers, and the remembered desktop. A damaged file falls back to defaults instead of crashing.

## Credits

Places: [GeoNames](https://www.geonames.org/) (cities with 15,000 people or more),
licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Icon

The exe and its shortcuts use the same half disc as the tray. `assets/icon.ico` is generated
by `py tools/make_icon.py`. If Explorer still shows the old icon on an existing shortcut,
delete and re-create the shortcut, or run `ie4uinit.exe -show` to refresh Windows' icon
cache.

## Still to check on Windows

These cannot be tested from outside Windows:

- [ ] A full day: the 7 PM and 7 AM transitions happen on their own.
- [ ] Different times on some days: tick today, set times a minute or two ahead, save:
      the switch happens at the new time, and the status names tomorrow when it should.
- [ ] Two screens: give screen 2 its own dark picture, switch to dark, then turn
      switching off: both screens get their own pictures back. Unplug screen 2 while
      switching, plug it back: it catches up. Try with the position on Span.
- [ ] Wait until I stop typing: turn it on, set a switch a minute ahead and keep typing in
      Notepad: the status says *dark after typing*, and it switches 3 s after you stop.
- [ ] Follow sunrise and sunset: search your town, check *today* against a weather site,
      and watch one sunset switch happen.
- [ ] Change the Windows time zone while luiimu runs: the status line follows within a
      few seconds.
- [ ] Sleep across a transition, then wake: the theme corrects within a few seconds.
- [ ] Choose Dark during the day and restart luiimu: it is still held until 7 PM.
- [ ] Change the times in Settings, save, and restart: the new times are kept.
- [ ] Start with Windows on, sign out and back in: luiimu starts with the widget hidden.
- [ ] The widget looks right at 125% and 150% display scaling.
- [ ] Wallpaper switcher on: the desktop shows the current mode's picture. At the next switch it
      changes. Turn it off and save: your original desktop comes back, with the same fit.
- [ ] The same with a solid-colour desktop: turning the switcher off gives the solid colour back.
- [ ] Dim 40%, dark mode: the desktop shows a darker copy of your wallpaper. Light mode: the
      original is back.
- [ ] Full screen: start a full-screen video or game just before a scheduled switch. The
      theme waits, and switches when you leave full screen.
- [ ] Unplug a laptop: the glass stops moving. Battery saver with *Dark mode in battery
      saver* on: Auto goes dark.
- [ ] Light sensor (if your PC has one): *follow room light* appears in Settings. Cover the
      sensor for 2 minutes and Auto goes dark.
- [ ] Glass colours: each colour from the tray, in both modes.
- [ ] The new exe icon shows on the exe, the Start menu and the taskbar.
- [ ] Task Manager shows luiimu near 0% CPU while the widget sits idle.
- [ ] *choose* opens the picker beside the widget; clicking outside it closes it. Your
      Pictures show up, the search filters them, and a built-in pair sets both modes.
- [ ] A built-in picture fills a 4K and a 1080p screen sharply.
- [ ] Tray > Theme > Winter: the widget turns icy blue and the desktop shows the
      winter picture for the current mode. Theme > None: your colour and wallpaper return.
- [ ] With the widget focused: Ctrl+1/2/3 switch modes, Ctrl+C opens the colour panel,
      Ctrl+M toggles mini mode. In another app, Ctrl+C still copies.
