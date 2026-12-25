# luiimu: plan for five features (for audit)

Written 2026-12-25 against luiimu 2.8.2 (GitHub `krowsingre/luiimu`, branch `main`, commit `8b65ff5`).
Status: plan only. No feature code has been written. The owner has approved all five features and wants this plan audited before any work starts.

The five features:

1. Weekday schedules (different light/dark times on chosen days)
2. Sunrise and sunset times (Auto follows real daylight for a chosen city)
3. Wait while typing (a scheduled switch holds until typing pauses)
4. Per-monitor wallpapers (a different light/dark picture on each screen)
5. Background music, in the spirit of Opera GX (the owner will compose the music; this plan covers where it lives and how it plays)

The owner's original request was for features "without bloating it". Every design choice below leans toward the fewest new controls, sensible defaults, and options that stay invisible until used.

---

## 0. What luiimu is today (context for the auditor)

luiimu is a Windows 11 tray app that switches Windows between light and dark mode on a schedule. Python 3.13 + PySide6, built with PyInstaller (`build.bat`, `--onedir --windowed`). It uses documented Windows APIs only; the owner has asked for no undocumented APIs, no .theme files and no Explorer restarts. That rule applies to everything in this plan.

Modules (line counts at 2.8.2):

| Module | Role |
| --- | --- |
| `core.py` (302) | Pure logic, no Qt, no registry: paths, logging, the `Settings` dataclass, `load_settings`/`save_settings` (JSON in `%LOCALAPPDATA%\luiimu\settings.json`, every field validated on load), the schedule (`scheduled_theme`, `next_transition`, `decide`, `make_override`), `wallpaper_for`, `RoomLight` (lux hysteresis). Fully unit-tested. |
| `app.py` (609) | The controller `Luiimu`: one 2-second `QTimer` heartbeat calls `decide()`, works out the effective theme (manual override > room light sensor > battery saver), and switches only when the wanted theme changes (`acted_on`). Holds a switch while a full-screen app runs (`windows.fullscreen_busy()`, the `held` field). Tray menu, theme packs, wallpaper sync. |
| `windows.py` (517) | All Windows calls via ctypes: theme registry write + broadcast, startup Run key, `SPI_SETDESKWALLPAPER`/`SPI_GETDESKWALLPAPER` on one background worker thread (`run_in_background`), wallpaper capture/restore, power status, `SHQueryUserNotificationState`, ambient light sensor (winrt). Has in-memory fakes on non-Windows so tests run on Linux. |
| `ui.py` (2036) | Custom-painted frameless glass widget (`FlowWidget`): header, Light/Auto/Dark buttons, status line, mini mode, and two slide-down panels: **Settings** (light time, dark time, optional "follow room light", start with Windows, save/cancel) and the **theme/colour panel** (glass colour swatches, theme list, Background/Wallpaper section, save/cancel). Fixed spacing scale: INSET 16, GAP 8, ROW 32, ROW2 36; every section sits between dividers. `WallpaperPicker` popup. |
| `wallpapers.py`, `themes.py`, `imaging.py` | Picture catalogue from a `Wallpapers` folder beside the exe; theme packs from `Themes/<Pack>/theme.json` (palette + light/dark wallpaper pair); dimmed copy of your wallpaper for dark mode. |
| `bench.py` | Screen-filming benchmark of switch speed. |
| `tests/` | pytest; Qt widgets tested offscreen. |

Conventions to keep:

- Folders beside the exe (`Wallpapers`, `Themes`) are rescanned when their picker/list opens, so the owner can add content without rebuilding. `build.bat` preserves user-added files across rebuilds.
- Settings fields that are tuning knobs (e.g. lux thresholds) live in `settings.json` only, with no UI.
- Turning a feature off restores what the user had before (wallpaper capture/restore is the model).
- Keyboard shortcuts are widget-focused only (Ctrl+1/2/3, Ctrl+C, Ctrl+M).
- The owner dislikes grey secondary text; captions and notes use the row text colour.
- A manual Light/Dark choice is an override that lasts until the next scheduled transition.

---

## 1. Shared foundation: a schedule made of boundaries

Features 1–3 all change how the schedule works, so they share one refactor of `core.py`, done first.

**Today:** two fixed times per day (`light_at`, `dark_at`). `scheduled_theme()` compares the clock with them; `next_transition()` checks today and tomorrow.

**New model:** the schedule is a function from a calendar date to that day's plan, and the theme at any moment is set by the most recent boundary.

```python
@dataclass(frozen=True)
class DayPlan:
    light: time | None      # None: no light boundary that day (polar night)
    dark: time | None       # None: no dark boundary that day (midnight sun)
    all_day: str | None = None   # LIGHT or DARK when the sun never crosses the horizon

def plan_for(day: date, s: Settings) -> DayPlan: ...

def boundaries(start: date, end: date, s: Settings) -> list[tuple[datetime, str]]:
    """Every (moment, theme) boundary for dates start..end, sorted.
    An all_day plan contributes one boundary at 00:00 of that date."""

def scheduled_theme(now, s) -> str:
    """Theme of the latest boundary <= now, searching back up to 7 days."""

def next_transition(now, s) -> tuple[datetime, str]:
    """First boundary > now whose theme differs from scheduled_theme(now),
    searching ahead up to 8 days (enough for a week of polar night)."""
```

- `decide()` and `make_override()` keep their signatures apart from taking `s` instead of two times, so `app.py` barely changes.
- With a constant plan (today's behaviour) the results are identical to 2.8.2, including the "dark before light" case (`light_at` 19:00, `dark_at` 07:00). Existing tests must pass unchanged in meaning.
- Skipping boundaries that don't change the theme handles plans that differ between days (e.g. Friday dark 19:00, Saturday light 10:00) and the `all_day` cases.
- If no boundary is found in the search window (e.g. 8+ days of polar night), `next_transition` returns the end of the window with the current theme, and the status line shows "dark all day" rather than a time.
- Daylight-saving changes: boundaries are built with naive local `datetime.combine`, as today. A boundary that falls in the skipped hour simply happens at the next heartbeat; a repeated hour may fire the same boundary twice, which is harmless because switching is idempotent (`acted_on`).

Tests: property-style test that, for random constant plans, the new functions match the 2.8.2 functions for every minute of a day; tests for mixed plans across a week; polar cases.

---

## 2. Feature: weekday schedules

### Goal

Different light/dark times on chosen days (typically a later light time at weekends), with no change for anyone who doesn't turn it on.

### Design

Two schedules, not seven. The **main** schedule is today's two time fields. An optional **alternate** schedule has its own light and dark times and applies on the days the user ticks. Seven independent rows would cover more cases but adds 14 fields to a small panel; two schedules cover weekends, a four-day week and most shift patterns. (Audit question A1.)

Settings additions (`core.Settings`, validated on load):

```python
alt_enabled: bool = False
alt_days: list[int] = [5, 6]     # 0 = Monday ... 6 = Sunday; validated: unique ints 0..6
alt_light_at: str = "09:00"
alt_dark_at: str = "19:00"
```

`plan_for(day)` returns the alternate plan when `alt_enabled and day.weekday() in alt_days`, else the main plan (fixed times, or sun times from feature 2).

**A plan belongs to its calendar date.** If an alternate day's dark time is earlier than its light time (night-owl schedule), both boundaries still fall on that date, exactly as the main schedule behaves today. Friday-night-into-Saturday is therefore governed by Friday's dark time and Saturday's light time, which is what people expect.

### Interface (Settings panel)

Below the main time fields, a toggle row: **different times on some days**. When on, two rows slide in:

1. A row of seven day chips, `M T W T F S S`, drawn with the existing pill painter; ticked days use the alternate times.
2. One row with two compact time fields: light ▢  dark ▢ (reusing `TimeField`).

Validation on save: alternate light ≠ alternate dark; at least one day ticked (otherwise save turns the toggle off). Errors use the existing `settings_error` line.

### Behaviour details

- Status line and tray tooltip already show the next transition; they automatically pick up the right day's time.
- A manual override still lasts until the next transition, which may now be on a different schedule.
- With sunrise/sunset on (feature 2), the main schedule follows the sun and the alternate schedule stays as fixed times. In words: "Follow the sun on normal days; on the days you tick, use these times." (Audit question A2.)

### Tests

Week-long boundary lists for weekend plans; night-owl alternate plan; settings validation (bad `alt_days`, equal times); widget test that the rows appear/disappear and save emits the new keys.

---

## 3. Feature: sunrise and sunset

### Goal

Pick a city once, and Auto follows real daylight all year. Calculated offline: no account, no location services, no internet.

### Design

- **Calculation:** NOAA's sunrise/sunset equations (the "General Solar Position Calculations" / spreadsheet algorithm), solar zenith 90.833° (standard refraction + solar disc). Accuracy is about a minute for latitudes below ±72°, which is far finer than anyone needs. Pure Python in a new `luiimu/sun.py`, about 80 lines, no dependency.
- **Time zones:** compute the event as a UTC instant, then convert with `datetime.fromtimestamp(ts)` (the C runtime's local time, which on Windows follows the system time zone and DST). No `zoneinfo`/`tzdata` dependency. The chosen city's own time zone does not matter: if the PC is set to a different zone, times are still correct for the PC's clock.
- **Polar day/night:** if the sun doesn't cross the horizon that day, the solar altitude at solar noon decides: above → `all_day=LIGHT`, below → `all_day=DARK`.
- **Offsets:** `sun_light_offset_min` and `sun_dark_offset_min` (default 0, range −120..120) in `settings.json` only, like the lux thresholds. E.g. +30 on dark = dark 30 minutes after sunset. (Audit question A3: should these get UI?)

### Choosing a place

- Bundled city list from GeoNames `cities15000` (all places with population ≥ 15,000, about 30,000 rows), trimmed to `name, ascii name, country code, admin1, lat, lon, population` and shipped as `assets/places.csv.gz` (roughly 0.6 MB). Licence: CC BY 4.0, so the README and an "about" line credit GeoNames.
- Settings: `sun_enabled: bool = False`, `sun_place: str = ""` (display label, e.g. "Leeds, England, GB"), `sun_lat: float | None`, `sun_lon: float | None`. Only the coordinates are used for maths; the label is for display.
- UI: a single search field with a `QCompleter` dropdown, matching on name prefix (accent-insensitive via the ascii column), ranked by population, max 8 suggestions. Typing `53.8, -1.55` (two numbers) is accepted as raw coordinates.
- First-run hint: before anything is typed, suggestions are filtered to the user's country, taken from `GetUserGeoID(GEOCLASS_NATION)` + `GetGeoInfoW(GEO_ISO2)` (documented, the Region setting, not location services). Nothing is chosen automatically.

### Interface (Settings panel)

A toggle row **follow sunrise and sunset**, placed above the two time fields. When on, the two time fields are replaced by:

1. The place search field.
2. A note row in the normal text colour: `today: light 8:21am · dark 3:53pm` (with offsets applied), updated live as the place changes.

Save is refused with "choose a place" if the switch is on and no place is set.

### Behaviour details

- `plan_for(day)` for main days returns the sun plan for that date, cached per date (cheap anyway).
- The status line keeps its form: `auto mode: dark at 3:53pm`.
- Room light (if the PC has a sensor and it's on) still replaces the clock in Auto, as today. Sun mode only replaces the fixed times.
- The light/dark times typed before turning sun mode on are kept, and come back when it is turned off.

### Tests

Known sunrise/sunset values for several cities and dates (e.g. NOAA calculator outputs for London, Sydney, Reykjavik, Tromsø in June/December) within ±2 minutes; polar day/night; place search ranking; coordinate parsing; settings validation (lat −90..90, lon −180..180).

---

## 4. Feature: wait while typing

### Goal

An automatic switch never lands mid-sentence: it waits until typing has paused for a few seconds. No controls.

### Design

- **Which switches wait:** only automatic ones (schedule, sun, alternate days, room light, battery saver). Never a click on Light/Auto/Dark, a Settings save, or the first decision after launch or wake (those use the existing `force_next` / `acted_on is None` paths).
- **Rule:** if a key was pressed in the last `typing_pause_seconds` (default 3), hold. Release as soon as there has been a 3-second pause, or after `typing_max_hold_seconds` (default 120) so it can never be held off for ever. Both in `settings.json` only.
- **Interaction with the full-screen hold:** both are "reasons to wait" checked in the same place in `heartbeat()`. Full-screen hold has no cap (as today); typing hold is capped.

### Detecting typing

Preferred: **Raw Input** (`RegisterRawInputDevices`, usage page 0x01 / usage 0x06 keyboard, flag `RIDEV_INPUTSINK`) targeted at a hidden message-only window owned by a new `luiimu/activity.py`. Windows then posts `WM_INPUT` for keystrokes in any app. luiimu records only `time.monotonic()` of the last keystroke and passes the message on to `DefWindowProc`; it never calls `GetRawInputData`, so it never learns which key was pressed, and nothing about keys is stored or logged. This is documented, needs no hook DLL, and doesn't trip antivirus heuristics the way `SetWindowsHookEx(WH_KEYBOARD_LL)` keyloggers do.

Caveats to state in the code:

- Raw input is subject to UIPI, so keystrokes into an elevated (admin) window may not be seen. Then the switch simply doesn't wait. Acceptable.
- Fallback if registration fails: `GetLastInputInfo` (any keyboard or mouse input), treated as typing. This over-holds when the mouse moves, but the 120-second cap bounds it.

Mouse movement is deliberately **not** registered for raw input: 1000 Hz mice would flood the Python event filter.

### Timing

The heartbeat is 2 s. While a typing hold is active, a 250 ms single-shot timer re-checks, so the switch lands within ~0.25 s of the pause rather than up to 2 s.

### Interface

None in Settings. While held, the status line reads `dark after typing` (mini: same), reusing the existing `held` display path. Log line: `Holding the switch to dark while typing`.

### Tests

Controller tests with a fake activity source: hold during typing; release after the pause; release at the cap; no hold for manual choices, Settings save, or first decision; combined with full-screen hold.

---

## 5. Feature: per-monitor wallpapers

### Goal

Each screen can have its own light and dark picture. People with one screen see no change.

### Windows API

`IDesktopWallpaper` (COM, documented, Windows 8+; CLSID `C2CF3110-460E-4fc1-B9D0-8A1C0C9CC4BD`): `GetMonitorDevicePathCount`, `GetMonitorDevicePathAt`, `GetMonitorRECT`, `GetWallpaper(monitorID)`, `SetWallpaper(monitorID, path)`, `GetPosition`/`SetPosition`. Called on the existing wallpaper worker thread, which must `CoInitializeEx(COINIT_APARTMENTTHREADED)` once. Access via the `comtypes` package (MIT, pure Python, ~1 MB) rather than hand-written vtables. (Audit question A4.)

Important: `SPI_SETDESKWALLPAPER` (used today) sets the same picture on every screen. Once any per-monitor picture is in use, **every** wallpaper change (presets, dimmed copy, themes, restore) must go through `IDesktopWallpaper` so one path doesn't undo the other. The plan: all wallpaper writes go through one function `windows.apply_wallpapers({monitor_or_None: path})`; `None` means all screens. With one screen and no per-monitor pictures, it keeps using `SPI_SETDESKWALLPAPER` exactly as today.

### Identifying screens

- Monitor ID = the device path string from `GetMonitorDevicePathAt` (stable across reboots for the same physical screen and port).
- Friendly label: number by position, left to right then top to bottom (Windows' own numbering is not exposed through a public API), plus the model name from `EnumDisplayDevicesW` (`DeviceString`), e.g. `2 · DELL U2723QE`. Matching a device path to a `QScreen` for highlighting is done by comparing `GetMonitorRECT` with `EnumDisplayMonitors` physical rects, not Qt's DPI-scaled geometry.

### Settings

```python
# Per-screen pictures, used only while the wallpaper switcher is on.
# {device_path: {"light": ref, "dark": ref, "label": "2 · DELL U2723QE"}}
monitor_wallpapers: dict = {}
```

The existing `light_wallpaper`/`dark_wallpaper` become "all screens" defaults: any screen without its own entry uses them. `wallpaper_for()` gains a per-screen result: `("pictures", {monitor: path, ...})`.

### Interface (theme/colour panel, Background/Wallpaper section)

Only when Windows reports more than one screen: a row of chips above the light/dark rows, `all  1  2  3`. Selecting a chip shows that screen's light/dark rows; `all` shows the defaults. A screen row that has no picture of its own shows "same as all" in the normal text colour. A small "clear" action on a screen's row removes its own pictures. The picker (`WallpaperPicker`) is unchanged; "set light and dark together" still works per screen.

### Capture and restore (the "put back what you had" rule)

- `capture_wallpaper()` additionally records `GetWallpaper(id)` for every screen and copies each file to `%LOCALAPPDATA%\luiimu\wallpaper-before-<n>.*` (the originals may be in temp folders or removed later).
- `restore_wallpaper()` restores each screen that is still connected; screens added later get the "all screens" value from before.
- The dimmed-copy feature (`dim_dark_wallpaper`) dims each screen's own original separately.
- Known limit (as today): a slideshow or Spotlight desktop is restored as a still picture.

### Themes and screen changes

- Applying a theme pack sets its pair on all screens: the current `monitor_wallpapers` is saved into `theme_saved_wallpapers` and cleared; removing the theme puts it back. (Same pattern as today's wallpaper save/restore around themes.)
- Plugging or unplugging a screen: `QGuiApplication.screenAdded/screenRemoved` trigger a re-sync after a 2-second debounce. Entries for disconnected screens are kept and re-applied when they return.
- `WallpaperStyle` (fill/fit/span) stays whatever the user had; per-monitor pictures use `SetPosition(DWPOS_FILL)` only if the current style is "span", which can't show different pictures. (Audit question A5.)

### Out of scope

Per-virtual-desktop wallpapers: Windows 11 only exposes them through undocumented interfaces, which the owner has ruled out. Test item: confirm on Windows 11 24H2/25H2 whether `IDesktopWallpaper::SetWallpaper` changes the picture on all virtual desktops or only the current one, and document the result.

### Tests

Fake `IDesktopWallpaper` backend (like the existing fake wallpaper dict) with 1–3 screens; `wallpaper_for` per-screen results; capture/restore with screens added/removed in between; theme apply/remove keeps per-screen entries; settings validation of `monitor_wallpapers`; widget test for chips only appearing with 2+ screens. Manual test on real hardware with 2 screens of different resolutions and one portrait.

---

## 6. Feature: background music (in the spirit of Opera GX)

### How Opera GX does it (checked 2026-12-25)

- Opera describes it as an adaptive ambient soundtrack that intensifies when you're active (clicking, typing, scrolling) and calms down when you're reading or idle. ([Opera GX feature page](https://www.opera.com/gx/features/background-music), [Opera press release, Sept 2020](https://press.opera.com/2020/09/16/opera-gx-background-music/))
- Technique: **vertical remixing**. Opera's mod documentation says GX layers several music files that play in sync, bringing more in as activity rises; a single file also works. The mod template lists up to four tracks (`music/track_1.mp3` … `track_4.mp3`), and the guidelines ask for at least one *perfectly looped* track. ([GX mods docs](https://github.com/opera-gaming/gxmods/blob/main/documentation/mods.md), [guidelines](https://github.com/opera-gaming/gxmods/blob/main/documentation/guidelines.md))
- It can auto-mute while a website or GX's music player plays audio, and resume afterwards; there is an on/off setting and a quick mute icon. Users can't add their own tracks except via mods.

### luiimu's version

The same vertical-remix idea, with one luiimu-specific twist: **a day set and a night set**, crossfaded when the mode switches. Off by default; nothing plays until the user picks a music pack.

### Where the music lives

A `Music` folder beside the exe, like `Themes` and `Wallpapers`, rescanned whenever the music list opens, and preserved by `build.bat` across rebuilds:

```
Music/
  Night Drive/
    music.json
    day-1.ogg  day-2.ogg  day-3.ogg  day-4.ogg
    night-1.ogg night-2.ogg night-3.ogg night-4.ogg
```

```json
{
  "name": "Night Drive",
  "slug": "night-drive",
  "light": ["day-1.ogg", "day-2.ogg", "day-3.ogg", "day-4.ogg"],
  "dark":  ["night-1.ogg", "night-2.ogg", "night-3.ogg", "night-4.ogg"],
  "volume_db": 0
}
```

- `light` and `dark` each list 1–4 **layers**, base first. A pack may give only `"layers": [...]`, used for both modes.
- Plain file names only (no paths), as `theme.json` already requires.
- A theme pack's `theme.json` may add `"music": "night-drive"` so applying the theme also picks its music. (Audit question A6: should a theme ever turn music on by itself, or only choose which pack plays once music is on? Recommended: only choose.)

### Composer notes (for the owner)

- All layers in one set must be the **same length, sample rate and channel count**, and loop seamlessly. luiimu checks this when the pack loads and logs a warning (trimming to the shortest) if not.
- Prefer **OGG Vorbis, FLAC or WAV**. MP3 works, but MP3 encoders add padding at the start and end, which causes a click or gap at the loop point.
- Layer 1 plays whenever music is on; it should stand alone. Layers 2–4 add energy and fade in as activity rises.
- The day and night sets don't need to be the same length; they crossfade over 4 seconds at the switch rather than being sample-locked.
- 48 kHz stereo recommended. Leave about −14 LUFS integrated loudness with all layers on, so the default volume isn't jarring.

### Playback engine

- **Library:** `miniaudio` (PyPI, MIT; bundles the single-file miniaudio C library) for decoding (WAV/FLAC/MP3/Vorbis) and output to the default device, plus `numpy` for mixing. Every layer is streamed and decoded in lockstep (same frame count from each decoder per block), so layers stay sample-aligned without loading whole files into memory. At loop end, all decoders of the set restart together. Memory stays a few MB; CPU is a few numpy multiply-adds per 20 ms block. (Audit question A7: alternative is Qt Multimedia's `QAudioSink` + `QAudioDecoder`, which avoids new packages but pulls Qt's FFmpeg libraries into the build; separate `QMediaPlayer`s per layer would drift out of sync and are not acceptable.)
- Build size: miniaudio ~1 MB; numpy adds roughly 20–30 MB to the PyInstaller folder. (numpy is already installed by `build.bat` for the benchmark, but not bundled today.)
- Runs on its own audio thread; the controller sends it small commands (set pack, set mode, set intensity, set volume, pause/resume) through a queue. Nothing in the audio callback touches Qt.
- Each layer has a gain that ramps smoothly toward its target (about 3 s up, 6 s down), so changes are never abrupt.

### Activity → intensity

Reuses feature 4's `activity.py`:

- Inputs: keystroke timestamps (raw input) and `GetLastInputInfo` (any input, including mouse), sampled every 500 ms.
- Score: keystrokes in the last 10 s, plus a fixed amount if there was any input in the last 2 s. Mapped to intensity 0–3 with hysteresis; intensity *n* turns on layers 1..*n*+1.
- No input for 5 minutes: fade out and pause (nobody's listening). Resume with a fade on the next input. (Not a GX feature; audit question A8.)

### When music pauses by itself

- Another app is playing sound (the GX behaviour). Detected through WASAPI: `IAudioSessionManager2` → session enumerator → for each session other than luiimu's own process and the system-sounds session, `IAudioMeterInformation::GetPeakValue` above a small threshold for 1.5 s. Resumes 3 s after the other audio stops. Polled every second on the audio thread, via comtypes (shared with feature 5).
- A full-screen app, game or presentation (existing `fullscreen_busy()`).
- The PC is locked or the session is disconnected (`WTSRegisterSessionNotification`).
- Battery saver is on, if the existing "pause glass on battery" style option is on (one shared option, renamed "Save power on battery" — audit question A9).

### Interface

Kept small:

- **Tray › Music** submenu: `Off` / each pack (radio) / volume `25% · 50% · 75% · 100%` (radio) / `Open Music folder`.
- **Theme/colour panel:** one row, **music**, with the pack name (click opens the same list) and a mute toggle. No new header button (the owner asked for four equal header buttons). (Audit question A10: is the tray alone enough?)
- Settings: `music_pack: str = ""` (empty = off), `music_volume: int = 50`, `music_muted: bool = False`.

### Tests

Pack loading/validation (missing files, mismatched lengths, bad JSON); intensity mapping and hysteresis with a fake clock; mixer test that layers stay sample-aligned across a loop boundary (synthetic sine stems; compare phase); crossfade on mode change; auto-pause rules with fake session/fullscreen/lock sources. Manual listening test on Windows with Bluetooth and wired output, and device change (headphones unplugged → follow the new default device).

---

## 7. Order of work and releases

| Release | Contents | Why this order |
| --- | --- | --- |
| 2.9.0 | Boundary refactor + weekday schedules | Foundation for 2 and 3; smallest user-visible change. |
| 2.10.0 | Sunrise and sunset | Builds on the boundary model; needs the place list asset. |
| 2.11.0 | Wait while typing (adds `activity.py`) | Small; its activity source is reused by music. |
| 2.12.0 | Per-monitor wallpapers (adds `comtypes`) | Independent of the schedule work; needs real multi-screen testing. |
| 2.13.0 | Background music (adds `miniaudio`, `numpy`) | Largest; reuses `activity.py` and comtypes; the owner's music may arrive by then. A synthetic test pack ships until then. |

Each release: version bump in `core.APP_VERSION`, CHANGELOG entry in the existing style, tests pass via `build.bat`, source pushed to the GitHub repo.

New settings must load cleanly from a 2.8.2 `settings.json` (missing keys take defaults; existing validation pattern).

---

## 8. Risks

| Risk | Mitigation |
| --- | --- |
| Schedule refactor changes existing behaviour | Equivalence tests against 2.8.2 functions before anything else changes. |
| Settings panel grows too tall | New rows appear only when their toggle is on; the panel already re-anchors to stay on screen. Check at 100% and 150% scaling on a 1080p screen. |
| Raw input seen as a keylogger by users or AV | No hook DLL, no key codes read or stored; state this in README. |
| `SPI_SETDESKWALLPAPER` and `IDesktopWallpaper` fighting | Single write path; SPI only when exactly one screen and no per-screen pictures. |
| COM threading bugs | All `IDesktopWallpaper` calls on the one STA wallpaper thread; WASAPI calls on the audio thread with its own `CoInitializeEx`. |
| Music build size (~+30 MB) | Acceptable for a desktop app, or switch to Qt Multimedia (A7). |
| Loop clicks in the owner's music | Composer notes above; loader warns on MP3 and length mismatch. |
| GeoNames data licence | CC BY 4.0 attribution in README and About. |

---

## 9. Questions for the auditor

- **A1** Two schedules (main + alternate on chosen days) instead of seven per-day rows: enough?
- **A2** With sun mode on, alternate days use fixed times. Is that the right combination, or should alternate days also be able to follow the sun?
- **A3** Sun offsets in `settings.json` only, or a small UI?
- **A4** `comtypes` vs hand-written ctypes vtables for `IDesktopWallpaper` and WASAPI.
- **A5** Behaviour when the user's wallpaper style is "span".
- **A6** Should a theme pack's `music` key turn music on, or only choose the pack?
- **A7** `miniaudio` + `numpy` vs Qt Multimedia for synced layer playback.
- **A8** Pause music after 5 minutes idle?
- **A9** One shared "save power on battery" option for glass animation and music, or separate?
- **A10** Music controls: tray + one panel row enough, or does it need a widget hotkey?
- Anything here that conflicts with "no undocumented APIs", "no bloat", or "turning off restores what you had".

## 10. Explicitly not included

- "Stay like this until tomorrow" tray item (suggested earlier, not approved).
- Per-virtual-desktop wallpapers (undocumented API).
- Video wallpapers (deferred by the owner earlier).
- Streaming-service music (Spotify etc.): local files only.
