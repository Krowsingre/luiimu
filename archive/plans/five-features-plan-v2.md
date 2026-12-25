# luiimu: revised plan for five features (v2, after audit)

Written 2026-12-25. Base: luiimu 2.8.2, GitHub `krowsingre/luiimu`, branch `main`, commit `8b65ff5`.
Status: plan only. Nothing has been implemented, merged, published or released.

This revision answers the independent audit of the first plan (v1). The audit approved all five features in principle and asked for a revised plan that addresses all 47 items in its Part VI, and that separates defects already in 2.8.2 from requirements that only apply to the new features. Section 1 lists every audit item and where it is handled.

The five approved features: weekday schedules, sunrise/sunset, wait while typing, per-monitor wallpapers, background music like Opera GX (the owner composes the music). Not approved and not planned: a "stay like this until tomorrow" tray item.

---

## 0. luiimu today (context, so this plan stands alone)

luiimu is a Windows 11 tray app that switches Windows between light and dark mode on a schedule. It is written in Python 3.13 and PySide6, and built with PyInstaller by `build.bat` (`--onedir --windowed`). The owner's rules are: documented Windows APIs only, no .theme files, no Explorer restarts, a minimal look, and turning something off puts back what the user had.

- `core.py` (302 lines): pure logic. It holds the `Settings` dataclass, which is saved as JSON in `%LOCALAPPDATA%\luiimu\settings.json` and validated on load, mostly by inferring each field's type from its default. It also holds the schedule (`scheduled_theme`, `next_transition`, `decide`, `make_override`, all using naive local `datetime`), `wallpaper_for` and `RoomLight`.
- `app.py` (609 lines): the controller. A 2 s `QTimer` heartbeat calls `decide()`, then works out the effective theme in this order: manual override, room-light sensor, battery saver. It switches only when the wanted theme differs from `acted_on`, and holds the switch while a full-screen app runs. It also owns the tray menu, theme packs and wallpaper sync.
- `windows.py` (517 lines): every Windows call, through ctypes. Theme registry writes and the broadcast, the startup Run key, wallpaper get/set through `SystemParametersInfoW` on one background worker thread, wallpaper capture/restore, power status, `SHQueryUserNotificationState` and the light sensor. On other operating systems it uses in-memory fakes.
- `ui.py` (2,036 lines): the custom-painted glass widget, with a Settings panel (times, room light, startup) and a theme/colour panel (glass colour, theme, wallpaper). Rows follow a fixed spacing scale.
- `wallpapers.py`, `themes.py`, `imaging.py`: the `Wallpapers` and `Themes` folders beside the exe (rescanned whenever they are opened), and a dimmed copy of the user's wallpaper for dark mode.
- `bench.py`: a benchmark that films the screen to measure switch speed. `tests/`: pytest, with Qt tests run offscreen.

---

## 1. Audit traceability

Column "2.8.2?" says whether the problem exists in today's code (**Defect**) or applies only to a new feature (**New**). "Verified" says whether I confirmed the auditor's claim against the code, the docs or by running it.

| # | Audit item (short) | 2.8.2? | Verified | Where |
|---|---|---|---|---|
| 1 | Failed theme change marked done | Defect | Yes: `_switch` catches `OSError`, wallpaper still syncs, `acted_on` set | §2.1 |
| 2 | Wallpaper states | Defect | Yes: `wallpaper_active=False` saved before the queued restore runs | §2.2 |
| 3 | Persist recovery before replacing | Defect | Yes, and worse: see §2.2 note | §2.2 |
| 4 | No UI-thread wallpaper waits | Defect | Yes: `wait_for_wallpaper(10)` in `_borrow_desktop`, result ignored | §2.2 |
| 5 | Pending restore survives restart | Defect | Yes | §2.2 |
| 6 | Aware vs naive override | Defect | Yes: reproduced `TypeError` (hand-edited settings only) | §2.3 |
| 7 | Controller tests skipped on Windows | Defect | Yes: `tests/test_app.py` line 10 `skipif(windows.IS_WINDOWS)` | §2.4 |
| 8 | Build protects user content | Defect | Yes: `build\kept-*` never cleared, copy errors unchecked | §2.5 |
| 9 | Two schedules | New | — | §4 |
| 10 | Absolute instants, DST rollback | Defect | Yes: reproduced (1:00 repeated → dark, 1:30 → light again) | §3 |
| 11 | No manufactured transitions | New (v1 plan) | Yes, v1 was wrong | §3.3 |
| 12 | Event dates across time zones | New (v1 plan) | Yes, v1 was wrong | §5.2 |
| 13 | Polar, midnight, coincident, clock/tz changes | Partly defect | tz change: Python on Windows can't refresh its cached zone (no `time.tzset`); to confirm in the Windows stage | §3.4, §5.3 |
| 14 | `default_factory` | New (v1 plan) | Yes, v1 would not import | §2.3 |
| 15 | Explicit validation | Partly defect | Yes: generic loader can't validate new fields | §2.3 |
| 16 | Offsets in collapsed UI | New | — | §5.5 |
| 17 | Stable city ids, admin names | New | Yes, v1 kept only codes | §5.4 |
| 18 | Typing deferral opt-in, explained | New | — | §6 (owner decision D1) |
| 19 | No key contents | New | — | §6.2 |
| 20 | Register only while needed | New | Yes: Microsoft documents one raw-input window per device class per process | §6.2 |
| 21 | Independent hold states | Defect (extended) | Yes | §3.5 |
| 22 | Explicit sleep/resume | Defect | Yes: clock gap is only logged; v1 was wrong | §3.4 |
| 23 | `IDesktopWallpaper` via isolated comtypes adapters | New | — | §7.1 |
| 24 | Detached monitors counted | New | Yes: Microsoft documents that `GetMonitorDevicePathCount` includes detached monitors with an image | §7.2 |
| 25 | Capture each monitor before first change | New | — | §7.3 |
| 26 | Keep recovery for disconnected monitors | New | — | §7.3 |
| 27 | Keep user's own per-monitor changes | New | — | §7.4 (owner decision D3) |
| 28 | Span → Fill needs consent | New | — | §7.5 |
| 29 | Disclose slideshow/Spotlight limits | Partly defect | 2.8.2 restores these as stills without saying so | §7.6 |
| 30 | Per-monitor settings survive theme packs | New | — | §7.7 |
| 31 | Prototype audio first | New | — | §8.1 |
| 32 | Zero cost when off | New | — | §8.2 |
| 33 | Separate music settings | New | — | §8.3 |
| 34 | Separate decode/buffer/mix/output/session | New | — | §8.4 |
| 35 | Reject mismatched layers | New | — | §8.5 |
| 36 | Clipping, aligned loops, crossfades | New | — | §8.6 |
| 37 | Multiple pause reasons | New | — | §8.7 |
| 38 | No 5-minute idle pause | New | — | §8.8 |
| 39 | Pause when headphones disconnect | New | — | §8.7 |
| 40 | Separate battery controls | New | — | §8.3 |
| 41 | Tray + one panel row | New | — | §8.9 |
| 42 | No synthetic music shipped | New | — | §8.10 |
| 43 | Minimal design | Both | — | §9 |
| 44 | Documented APIs only | Both | — | §9 (one caveat in §7.6) |
| 45 | Measured baselines and limits | Both | — | §10 |
| 46 | Scaling, multi-monitor, offline, packaged, migration, interrupted | Both | — | §11 |
| 47 | Each feature testable and reversible | Both | — | §12 |

I found one more defect that the audit didn't list (§2.2 note): `capture_wallpaper()` deletes the previous backup (`wallpaper-before.*`) before writing the new one, and goes ahead even if the new copy fails. A failed write can therefore lose the only backup.

Where I disagree with or narrow the audit:

- **Item 5 (DST).** The defect is real, but it only happens when a boundary falls inside the repeated hour (in the EU and US, between 01:00 and 03:00 local on one night a year). Severity: real but narrow. It is fixed with the schedule engine in 2.9.0 rather than patched separately in 2.8.3, because 2.9.0 replaces that code anyway.
- **Item 6 (override).** This can only happen through a hand-edited `settings.json`. But when it does, every heartbeat raises, so scheduling stops entirely. That makes it worth fixing in 2.8.3.
- **Item 18 (typing default off).** I follow the audit, but this goes against what was earlier suggested to the owner (that it would have no controls). It is listed as owner decision **D1**.

---

## 2. Release 2.8.3: stabilization (all items here are 2.8.2 defects)

No new features. Done first, released on its own.

### 2.1 Theme switch results (item 1)

- `windows.set_theme()` returns a `SwitchResult(ok: bool, confirmed: str, error: str | None)`. After writing and broadcasting, it reads the registry values back. `ok` is true only when both values match the request. A failed broadcast is logged but doesn't count as failure, because the registry is the source of truth and apps re-read it.
- The controller keeps separate fields: `requested` (what the schedule or user wants), `confirmed` (the last theme luiimu has seen Windows actually report), `applied` (replaces `acted_on`: the request luiimu has completed), `wallpaper_synced_for` and later `music_synced_for`.
- `applied` is set only on `ok`. Wallpaper, and later music, follow the **confirmed** theme, never the requested one.
- Retry on failure: 5 s, 15 s, 60 s, then every 5 min, until the request succeeds or changes. One tray warning per request, not per retry. The status line reads "couldn't switch to dark · retrying".
- Unchanged: if the user flips the theme in Windows Settings after luiimu has applied a request, luiimu leaves it alone until the next transition.

### 2.2 Wallpaper ownership as a persisted state machine (items 2, 3, 4, 5)

A new module, `desktop.py`, owns every wallpaper change. All work runs on the existing serialized wallpaper worker. The worker reports back to the Qt thread with a queued signal, and the UI thread never waits.

States, persisted in `%LOCALAPPDATA%\luiimu\desktop.json` (separate from settings so that a settings save can't clobber it):

| State | Meaning |
|---|---|
| `inactive` | luiimu doesn't control the wallpaper |
| `capturing` | taking the backup; nothing changed yet |
| `active` | luiimu's picture is up; recovery data saved and verified |
| `restoring` | putting the original back |
| `partial` | (2.12+) some monitors restored, others pending |
| `failed` | restore failed; recovery data kept; user told once; retried at next launch and when the switcher is toggled |

Taking control (all on the worker; the desktop changes only at step 6):

1. Read the current wallpaper and style.
2. Copy the picture to a new file `wallpaper-before-<timestamp>.<ext>`. The old backup is **not** deleted yet.
3. Verify the copy: it exists, has the same size, and has the same SHA-256 as the source.
4. Write `desktop.json` atomically (write a temp file, flush, `os.fsync`, `os.replace`).
5. Read it back and check that it parses and points at an existing backup.
6. Apply luiimu's picture and set the state to `active`.
7. Only then delete any older backups.

If any of steps 1–5 fails, the desktop is left unchanged. The state goes back to `inactive`, and a tray message says "luiimu couldn't save a backup of your wallpaper, so it left it alone."

`save_settings`/`_save()` will return success or failure. Callers that depend on persistence check it, instead of the current log-and-continue.

Restoring: the state becomes `restoring` and is persisted. The worker restores the original (or the backup copy, keeping 2.8.2's rule that a picture the user set by hand meanwhile is kept). Only on success does the state become `inactive`, after which the backup is deleted. On failure the state becomes `failed`. At launch, a `restoring` or `failed` state resumes the restore.

Exit: `quit()` no longer blocks for 3 s. Pending work is either finished by the worker, or left as `restoring` in `desktop.json` and picked up at the next launch.

`wait_for_wallpaper()` is kept only for tests. It returns whether the work finished.

### 2.3 Settings and time representation (items 6, 14, 15)

- A manual override's end is stored as a **UTC instant**: `{"theme": "dark", "until_utc": "2026-12-25T07:00:00Z"}`. Migration: a 2.8.2 `until` without an offset is read as local time, converted once, and saved in the new form. One with an offset is converted using that offset. Anything unparseable is dropped and logged.
- Loading validates each field explicitly. A table maps each field to a validator. `bool` is rejected where an `int` is expected (Python treats `bool` as a subclass of `int`). Floats must be finite (`math.isfinite`) and within range. Lists and dicts are checked element by element. Any field that fails falls back to its default and is logged, without touching the other fields. The existing type-inference approach stays only for plain scalar fields.
- Mutable defaults use `field(default_factory=...)`.
- Tests cover every new field with a bad type, a bool in place of an int, NaN or infinity, out-of-range values, a wrong nested shape, and a 2.8.2 settings file.

### 2.4 Testable controller on Windows (item 7)

- A new `services.py` defines small interfaces: `ThemeService`, `DesktopService`, `PowerService`, `FullscreenService`, `LightSensorService`, `Clock`, and later `ActivityService` and `AudioService`. `Luiimu(app, services=...)` defaults to the real Windows implementations. Tests pass fakes on every OS, so the `skipif(IS_WINDOWS)` line goes away.
- Test stages (pytest markers), run in order by `build.bat`:

| Stage | Marker | Runs |
|---|---|---|
| Pure logic | `unit` | everywhere |
| Controller | `controller` | everywhere, with fakes |
| Qt | `qt` | everywhere, offscreen |
| Windows integration | `win` | Windows only, opt-in (`LUIIMU_INTEGRATION=1`), because it changes the real theme and wallpaper; it restores them afterwards |
| Packaged | `packaged` | after PyInstaller: runs `dist\...\luiimu.exe --self-test` (loads fonts, icons, Themes, Wallpapers and later places and music packs, then exits 0) |

- `build.bat` prints the passed, failed and skipped counts for each stage. It stops if any `unit`, `controller` or `qt` test is skipped or fails.

### 2.5 Build safety (item 8)

- At the start of the build, `build\stage` is deleted and recreated. Nothing stale can come back.
- PyInstaller builds into `build\stage\luiimu` (`--distpath build\stage`), not `dist`.
- User content is copied into the stage from the current `dist\luiimu` (Wallpapers, Themes, and later Music) using `robocopy /E`. Robocopy exit codes of 8 or more fail the build. The build then checks that the file count and total bytes match.
- The packaged self-test runs against the stage.
- Only after every check passes: `dist\luiimu` is renamed to `dist\luiimu.previous` (replacing any older one), then the stage is moved to `dist\luiimu`. If anything fails, the old `dist\luiimu` is untouched.
- The build never deletes user content. It only copies it, and `dist\luiimu.previous` is always kept.
- Content rule, written in the README and the Music folder's readme: `dist` is never the only copy. The owner's master music files live outside the build (for example `C:\Claude Work\Luiimu\Music` or a separate repository; audio is too large for this repository without Git LFS), and the build copies them in.

---

## 3. The schedule engine (2.9.0; fixes item 10, prepares 11–13, 21, 22)

### 3.1 Model

```python
@dataclass(frozen=True)
class Transition:
    instant_utc: datetime     # tz-aware UTC
    theme: str                # LIGHT or DARK
    source: str               # "main", "alternate", "sunrise", "sunset", "polar-day", "polar-night"
```

`schedule.py` (new; `core.py` keeps the models) builds the list of transitions for any UTC interval. **The theme at instant `t` is the theme of the latest transition at or before `t`.** Evaluation always uses the current UTC instant (`time.time()`), never wall-clock comparisons. This removes the DST reversal by construction: in the repeated hour, UTC keeps moving forward, so a transition that has passed stays passed.

### 3.2 Wall times to instants

Fixed times (`07:00`) are wall-clock times on a PC-local date. They are converted to UTC by a `LocalTime` service:

- On Windows: `GetDynamicTimeZoneInformation` + `TzSpecificLocalTimeToSystemTimeEx` (documented Win32). This is needed because Python on Windows reads the time zone through the C runtime, which caches it, and `time.tzset` (Unix only) can't refresh it, so a time-zone change would otherwise go unnoticed until restart.
- In tests: a `zoneinfo`-based fake with fixed zones (`America/New_York`, `Europe/London`, `Asia/Tokyo`, `Australia/Lord_Howe`, which has a 30-minute DST shift).

Rules:

- **Nonexistent time** (spring-forward gap, e.g. 02:30): the transition happens at the first instant after the gap (03:00 new time).
- **Ambiguous time** (fall-back, e.g. 01:30 twice): the transition happens at the **first** occurrence only.
- Each date's transitions are generated once, so each scheduled transition happens once.

### 3.3 Next transition (item 11)

`next_transition(now) -> Transition | None`: the first transition after `now` whose theme differs from the current one. Search horizon: 14 days for fixed schedules and 400 days with sun mode. The longest polar night or day is about six months, so 400 days always finds one unless the coordinates are exactly at a pole. If none is found, it returns `None`. No transition is ever made up.

- Overrides: a manual Light or Dark lasts until `next_transition`. If that is `None`, the override lasts until the user picks Auto, and the status line says "dark · until you choose auto".
- Status line: "auto mode: dark all day" when `None`.

### 3.4 Clock changes, time-zone changes, sleep/resume (items 13, 22)

The controller is **state-based**: at every evaluation it asks "what theme should it be now?" and doesn't depend on catching each edge. That makes jumps safe:

- **Sleep/resume:** handled explicitly. luiimu listens for `WM_POWERBROADCAST` / `PBT_APMRESUMEAUTOMATIC` (and keeps the clock-gap check as a backup). On resume it re-evaluates at once and switches without the typing hold, because the user is just returning. The full-screen hold still applies. Any pending typing-hold state is discarded.
- **Manual clock change or time sync** (`WM_TIMECHANGE`, or the clock gap): re-evaluate. Moving the clock back across a boundary returns to that boundary's theme. That is correct for a state-based schedule, and different from the DST case, because the UTC instant really did go back.
- **Time-zone change** (`WM_TIMECHANGE`, plus a check of the dynamic time-zone key on each heartbeat): drop all cached transitions and rebuild them.
- Overrides stored in UTC are unaffected by time-zone changes.

### 3.5 Holds (item 21)

Holds become a small set of independent reasons, each with its own state:

| Reason | Starts | Releases |
|---|---|---|
| `fullscreen` | an automatic switch is due while a full-screen app runs | full screen ends |
| `typing` | an automatic switch is due (or a full-screen hold just ended) and a key was pressed within 3 s | 3 s without typing |
| `typing-cap` | the typing hold has lasted 120 s **of its own** (its timer starts when that hold starts, not when the switch first became due) | immediate |

Manual choices, a Settings save and resume (for typing) skip all holds. When the last hold releases, the controller **recalculates the wanted theme** and applies that. If the pending switch was overtaken (for example, a full-screen game ran past both dark and the next light), it is dropped.

---

## 4. Feature: weekday schedules (2.9.0; items 9, 14, 15)

- Two schedules: **main** (today's light/dark times) and **alternate**, used on the days the user ticks.
- Settings:

```python
alt_enabled: bool = False
alt_days: list[int] = field(default_factory=lambda: [5, 6])   # 0=Mon..6=Sun; unique ints, no bools
alt_light_at: str = "09:00"
alt_dark_at: str = "20:00"
```

- **Day ownership:** a schedule's times are wall times on the PC-local date they belong to, the same as today. An overnight schedule (dark earlier than light) still places both times on that date. The status line always names the day when it isn't today: `dark at 7:00pm`, `light tomorrow at 9:00am`, `light Monday at 7:00am`. In mini mode it is shortened: `light mon 7:00am`.
- **UI (Settings panel):** under the main times, a toggle row **different times on some days**. When it's on, a row of seven day chips `M T W T F S S` appears, then a row with light and dark time fields for the alternate schedule. Validation: the alternate times must differ, and at least one day must be ticked (otherwise the toggle turns itself off on save).
- Tests: a week of transitions with weekend schedules, an overnight alternate schedule, the day-name status text, settings validation, and the widget rows.

---

## 5. Feature: sunrise and sunset (2.10.0; items 12, 13, 16, 17)

### 5.1 Calculation

`sun.py` uses NOAA's solar calculation with zenith 90.833°. It is pure Python and works offline, with no dependencies. For a location and a UTC day, it returns sunrise and sunset as **UTC instants**, or a polar result (`polar-day` / `polar-night`) decided by the sun's height at solar noon.

### 5.2 Assigning events to dates (item 12)

- Solar events are computed for every date in the location's own solar calendar covering the requested UTC interval, padded by 2 days on each side. They are kept as instants.
- Offsets are applied to the instants (sunrise + light offset, sunset + dark offset).
- Each adjusted instant is then assigned to a **PC-local date** by converting it to PC local time. Weekday rules use that date. An event that lands on an alternate-schedule day is discarded, because alternate days use fixed times (audit A2). This also applies when an offset pushes an event across midnight, and the rule is documented.
- Polar periods produce one `polar-day`/`polar-night` transition at the PC-local midnight that starts the period.
- Tests: a New York PC with Tokyo chosen; a Tokyo PC with London; Apia and Honolulu (either side of the date line); offsets that cross midnight; DST changes in the PC's zone; a PC time-zone change while running.

### 5.3 Offsets that collide (item 13)

Applied after offsets, in this order:

1. **Short days:** if a day's adjusted sunrise is at or after its adjusted sunset, both are dropped for that day, so it stays dark.
2. **Short nights:** if a night's adjusted sunset is at or after the next adjusted sunrise, both are dropped, so it stays light.
3. Transitions at the same instant: both are dropped.
4. Consecutive transitions with the same theme: only the first is kept.

The result strictly alternates, with no two transitions at the same instant, so it can't flip back and forth.

### 5.4 Places (item 17)

- A build-time script, `tools/make_places.py`, turns GeoNames `cities15000` (plus `admin1CodesASCII.txt` and `countryInfo.txt`) into `assets/places.csv.gz`. Columns: `geonameid` (stable id), name, ascii name, **admin1 name**, country name, country code, lat, lon, population. Labels look like "Newark, New Jersey, United States". Size is checked at build (expected under 1 MB). The CC BY 4.0 credit goes in the README and the About text.
- Settings: `sun_place_id: int | None`, `sun_place_label: str`, `sun_lat: float | None`, `sun_lon: float | None`. Only the coordinates are used for the maths, so a later data update can't move the user. Places with the same name are told apart by id and label.
- Search: one field with a dropdown of up to 8 matches, matching name prefixes while ignoring accents, ranked by population. Typing "lat, lon" is accepted. The first suggestions come from the user's Windows region (`GetUserGeoID` + `GetGeoInfoW`, which reads the Region setting, not location services). Nothing is picked automatically.
- **No network access** in this feature. A test checks that no socket is opened.

### 5.5 Interface (item 16)

In the Settings panel:

```
follow sunrise and sunset          [on]
location   Newark, New Jersey, United States
today      light 7:18am · dark 4:36pm
adjust timing                         ›
   sunrise   +15 min      (shown when expanded)
   sunset    +30 min
```

When sun mode is on, these rows replace the two main time fields. The fixed times are kept and come back when it's turned off. Offsets range from −120 to +120 minutes in 5-minute steps, default 0. The "adjust timing" section starts collapsed. Settings: `sun_enabled`, `sun_light_offset_min`, `sun_dark_offset_min`.

### 5.6 Cache (audit F)

Solar results are cached by (UTC date, lat, lon, light offset, dark offset, time-zone id and rules version). The cache is cleared whenever the place, the offsets or the time zone changes.

---

## 6. Feature: wait while typing (2.11.0; items 18–22)

### 6.1 Behaviour

- **Opt-in** setting in the Settings panel: **wait until I stop typing**, default **off** (owner decision D1). The note under it, in normal text colour: *Delays automatic theme changes while you type. luiimu doesn't read or record which keys you press.*
- It applies only to automatic switches, with the hold rules in §3.5: a 3 s pause releases it, and there is a 120 s cap per hold. While held, the status line says `dark after typing`.

### 6.2 Detection (items 19, 20)

- `activity.py` provides **one** `ActivityService` for the whole process. This matters because Windows allows only one raw-input window per device class per process. Features subscribe to it, and it counts its subscribers.
- Keyboard mode: Raw Input for keyboards (`RIDEV_INPUTSINK`) on one message-only window. It is registered only while at least one subscriber needs keyboard activity, and removed (`RIDEV_REMOVE`) when the last one leaves. With typing deferral off, nothing is registered.
- Only the time of the last keystroke is kept. `GetRawInputData` is never called, so luiimu never knows which key was pressed. Nothing about keys is logged.
- If registration fails, typing deferral is reported as unavailable ("not available on this PC") and switches happen on time. There is **no** silent fallback to general inactivity (audit D).
- Raw input from elevated apps may not arrive (UIPI). In that case luiimu simply doesn't wait. This is documented.
- The README makes no promises about antivirus behaviour. It states only what luiimu does.

---

## 7. Feature: per-monitor wallpapers (2.12.0; items 23–30)

This needs 2.8.3's `desktop.py` state machine. Each monitor gets its own record in that machine.

### 7.1 API (item 23)

`monitors.py` is a thin adapter over `IDesktopWallpaper` (documented, Windows 8+) using `comtypes`. It is created and used only on the wallpaper worker thread, which initializes COM in single-threaded apartment mode. It has a fake for the controller tests and a `win`-stage integration test. The packaged self-test checks that comtypes loads in the frozen build.

### 7.2 Which monitors exist (item 24)

- The enumeration lists every device path. Each is classed **connected** if `GetMonitorRECT` succeeds with a non-empty rectangle, otherwise **detached**. (Microsoft's docs say to use `GetMonitorRECT` to tell them apart, but not what it returns for a detached monitor. The integration test records the actual result.)
- The controller keeps four sets: connected, detached-with-luiimu-records, previously configured, newly discovered.
- The screen chips in the panel appear only when **two or more are connected**.
- Identity is the device path only. luiimu never matches an old record to a monitor by number or model, so two identical monitors stay separate. A monitor seen under a new path counts as new. Labels (number by position plus model name from `EnumDisplayDevicesW`) are for display only.

### 7.3 Capture and recovery per monitor (items 25, 26)

- A monitor's original picture and the shared position setting are captured, backed up, verified and persisted (the §2.2 sequence) **just before luiimu first changes that monitor**, including a monitor attached later.
- If luiimu never changed a monitor, it has no record, and restoring leaves it alone. (This replaces v1's rule, which gave new monitors the old "all screens" picture.)
- Records for disconnected monitors stay `pending` until that monitor comes back and is restored, or until the user picks "forget this screen" in the panel. When the switcher is turned off, connected monitors are restored and the state becomes `partial` until the others return.

### 7.4 The user's own changes (item 27)

At each sync, luiimu compares each managed monitor's current picture with the one it last applied. If they differ and the current one isn't luiimu's, the user changed that screen by hand:

- luiimu **stops switching that monitor** and updates its recovery record to the user's new picture, so turning off doesn't undo the user's choice.
- The panel shows "you changed this screen's picture · resume switching".

Owner decision **D3**: should the same rule apply with a single monitor? Today luiimu replaces a hand-set picture again at the next transition (and only keeps it when switching is turned off).

### 7.5 Span (item 28)

If the wallpaper position is Span and the user gives monitors different pictures, a one-time prompt appears: *Different pictures need Fill instead of Span. Your setting comes back when you turn wallpaper switching off.* [Continue] [Cancel]. The original position is saved in the recovery record and restored.

### 7.6 Slideshow and Spotlight (item 29; also a 2.8.2 gap)

- Slideshow is detected through `IDesktopWallpaper::GetStatus` (documented). luiimu tries to restore it exactly through `GetSlideshow`/`SetSlideshow`/`SetSlideshowOptions` (documented). Whether that works fully is checked in the integration stage.
- Spotlight can't be detected through any documented API.
- So the first time wallpaper switching is turned on (in 2.8.3 already, for the single-monitor case), luiimu shows: *If your desktop is a slideshow or Windows Spotlight, luiimu may put back a still picture when you turn this off.* [Continue] [Cancel]. If a slideshow is detected and the exact restore wasn't verified, the message names it specifically. luiimu doesn't promise a full restore it can't guarantee.

### 7.7 Writing safely and themes (items 30 and audit E)

- Every write goes through `apply_mapping({device_path: picture})`, one call per monitor. `SetWallpaper(NULL, ...)` (all monitors) is never called once two or more monitors are connected or any per-monitor record exists.
- The old `SystemParametersInfoW` path stays only for one connected monitor with no per-monitor records, which is the 2.8.2 case and is unchanged.
- Theme packs: applying one shows its pair on all connected monitors, as a layer on top of the user's setup. The per-monitor choices are saved in `theme_saved_wallpapers` and come back exactly when the theme is removed. Recovery records (the true originals) are never touched by themes.
- Plugging or unplugging a screen (`screenAdded`/`screenRemoved`, debounced by 2 s) triggers a re-sync.
- Settings: `monitor_wallpapers: dict = field(default_factory=dict)`, validated item by item (string keys; values with optional `light`/`dark` refs and a label).
- **Out of scope:** per-virtual-desktop wallpapers (undocumented). The integration test records whether `SetWallpaper` affects all virtual desktops on Windows 11 24H2/25H2.

---

## 8. Feature: background music (prototype first, then 2.13.0; items 31–42)

### 8.0 How Opera GX does it (checked 2026-12-25)

- GX plays an adaptive ambient soundtrack that intensifies as the user clicks, types and scrolls, and calms down while they read. ([opera.com/gx/features/background-music](https://www.opera.com/gx/features/background-music))
- It uses vertical remixing: up to four synced looping tracks, and one also works ([gxmods docs](https://github.com/opera-gaming/gxmods/blob/main/documentation/mods.md)). Tracks must loop perfectly ([guidelines](https://github.com/opera-gaming/gxmods/blob/main/documentation/guidelines.md)).
- It can mute itself while other audio plays.

luiimu's version adds one thing: a **day set and a night set** that crossfade when the mode switches.

### 8.1 Prototype first (item 31)

A separate `prototypes/music/` folder, not imported by the app and not bundled. It benchmarks on the owner's PC, using test stems:

- `miniaudio` + NumPy mixing
- `miniaudio` with pure-Python mixing
- Qt Multimedia (`QAudioSink` with luiimu's own mixing)

It measures CPU, memory, startup cost, build size increase, glitches over an 8-hour run (underrun count), and memory growth. The production design picks the winner, and is only built if it meets §10's limits.

### 8.2 Zero cost when off (item 32)

- `music.py` (the controller-side component) is imported lazily, and `audio.py` and `audio_sessions.py` (and NumPy) are imported only when music is turned on.
- While music is off: no audio device is open, no music threads run, nothing is decoded, no audio sessions are polled, and no activity monitoring runs for music.
- Turning music off stops every thread and closes the device. A `controller` test checks the thread count and that the modules aren't loaded, and §10 measures the memory.

### 8.3 Settings (items 33, 40)

```python
music_enabled: bool = False
music_pack: str = ""             # slug; may be set while disabled
music_volume: int = 50           # 0..100, validated
music_muted: bool = False
music_pause_on_battery: bool = True   # separate from pause_glass_on_battery
music_idle_pause_min: int = 0    # 0 = never (default); settings.json only
```

A theme pack's `"music": "<slug>"` may change `music_pack`. It never changes `music_enabled` or `music_muted`. Temporary pause reasons (§8.7) are runtime state only and never saved. The tray's Options get a compact **power** group containing "Pause glass on battery" and "Pause music on battery".

### 8.4 Engine structure (item 34)

| Part | Thread | Job |
|---|---|---|
| Decoder worker | its own | Reads and decodes each layer in lockstep blocks (same frame index for every layer) |
| Buffers | — | One bounded ring per set: about 1.5 s of mixed audio, allocated once |
| Mixer | decoder worker | Applies per-layer gain ramps, crossfade and limiter; writes into the ring |
| Output callback | audio device | Only copies from the ring. No file access, waits, COM calls, logging or allocations. On underrun it plays silence and counts it |
| Session monitor | its own, 1 Hz | Competing audio, device changes (COM lives here) |
| Controller | Qt thread | Preferences, pause reasons, intensity; sends commands through a queue |

Note: in Python the output callback still needs the GIL. Real-time behaviour is helped by a larger device buffer (about 100 ms) and the 1.5 s ring. The 8-hour prototype run checks it.

### 8.5 Pack validation (item 35)

- Layout: `Music/<Pack>/music.json`, with `light` and `dark` arrays of 1–4 layer file names (or `layers` for both). Plain file names only.
- When a pack loads, every layer in a set must have the same frame count, sample rate and channel count. If they don't, the set's adaptive layers are **rejected**, with the message *Night Drive can't play its layers because their lengths differ.* If layer 1 is valid by itself, only the base layer plays, and the tray says so. luiimu never trims, edits or rewrites the owner's files.
- MP3 gets a warning about loop gaps, because encoder padding breaks gapless loops. OGG, FLAC or WAV is recommended.

### 8.6 Gain, loops, crossfades (item 36)

- Gain: each layer runs from 0 to 1, with smooth ramps (3 s up, 6 s down). The pack's `volume_db` is limited to −24 to +6. Master gain is the user's volume (0–100, mapped on a dB curve and changed over 200 ms) with −6 dB of fixed headroom. A soft limiter on the master output keeps peaks under −1 dBFS.
- Looping is sample-aligned: all decoders of a set restart at the same frame, and a test with synthetic sine stems checks the phase across the loop point.
- Day/night crossfade: equal-power over 4 s, starting when the **confirmed** theme changes. A test plays every layer of both sets at full scale during a crossfade and checks the output never exceeds −1 dBFS.

### 8.7 Pause reasons (items 37, 39)

- Pause reasons form a set: `other-audio`, `locked` (via `WTSRegisterSessionNotification`), `fullscreen`, `battery` (if `music_pause_on_battery`), `no-device`, `device-changed`, and `idle` (only if `music_idle_pause_min > 0`).
- Music plays only when the set is empty, `music_enabled` is on and `music_muted` is off. Each reason clears independently. For example, if a video ends while the PC is locked, music stays paused.
- **Headphones:** if the output device in use is removed, or the default output changes away from it (`IMMNotificationClient`), the `device-changed` reason is added. It clears only when that same device comes back, or when the user picks **Resume** in the tray. Music never moves to the speakers by itself.
- **Other audio:** `IAudioSessionManager2` sessions are checked with peak meters (ignoring luiimu's own process and the system-sounds session). Audio above a threshold for 1.5 s pauses music, and it resumes 3 s after the other audio ends. New sessions are picked up with `IAudioSessionNotification`, together with enumeration, because Microsoft notes that enumeration alone can miss sessions. The real-world test list is in §11.

### 8.8 Activity and idle (item 38)

- Music doesn't register keyboard input. It polls `GetLastInputInfo` (any input, nothing registered) 4 times a second, so there is no keyboard hook just for music. Intensity comes from the share of the last 30 seconds that had input, with hysteresis, and sets how many layers above the base play.
- With no input, intensity falls gradually to the base layer, which keeps playing. Music doesn't pause after inactivity by default. It does pause on lock.

### 8.9 Controls (item 41)

- **Tray › Music**: On/Off, the list of packs, volume (25 · 50 · 75 · 100%), Resume (shown only while `device-changed` is active), and Open Music folder.
- **Theme panel**: one **music** row showing the pack name and a mute toggle.
- No header button, no hotkey, no global shortcut.

### 8.10 Shipping (item 42)

Production ships with an empty `Music` folder holding a `README.txt` (how to add a pack, plus the composer notes below), or the owner's approved packs. Synthetic stems exist only as test fixtures in `tests/`.

Composer notes for the owner: all layers in a set must have the same length, sample rate and channels, and must loop perfectly. Use 48 kHz stereo OGG, FLAC or WAV. Layer 1 must stand alone. Aim for about −14 LUFS with all layers playing. The day and night sets can be different lengths.

---

## 9. Design and API rules (items 43, 44)

- New rows appear only when their toggle is on. Captions and notes use the row text colour (the owner's rule). Every section sits between dividers. No new header buttons.
- New UI is written as focused components (`ui_schedule.py`, `ui_music.py`), so `ui.py` doesn't keep growing.
- Every Windows API in this plan is documented: Raw Input, `GetLastInputInfo`, `IDesktopWallpaper`, `EnumDisplayDevicesW`, `GetDynamicTimeZoneInformation`, `TzSpecificLocalTimeToSystemTimeEx`, `WM_POWERBROADCAST`, `WM_TIMECHANGE`, `WTSRegisterSessionNotification`, `IAudioSessionManager2`, `IAudioMeterInformation`, `IMMNotificationClient`, `GetUserGeoID`/`GetGeoInfoW`. No Explorer restarts, no .theme files.
- The one caveat: Spotlight can't be detected through a documented API, so luiimu discloses the limit instead (§7.6).

## 10. Performance baselines and limits (item 45)

2.8.3 adds `tools/perf.py`, a development-only script that uses psutil and isn't bundled. It measures the packaged exe: startup to the "Ready" log line, idle CPU over 10 minutes, working set, thread count, and build folder size. It reuses `bench.py` for switch latency. Results are saved in `perf/baseline-2.8.3.json`. Each release compares itself with the previous one. These limits are the audit's targets, to be confirmed once the 2.8.3 baseline is measured:

| Measure | Limit |
|---|---|
| Extra idle CPU, new features off | < 0.1 percentage points |
| Extra memory, music off | < 10 MB |
| Extra startup, features off | < 100 ms |
| Music threads / audio device while off | 0 / none |
| Keyboard registration while typing deferral off | none |
| Memory growth, 8 h of music | none sustained |
| Network use (sun, places) | none |
| UI-thread wallpaper waits | 0 |
| Theme-switch latency regression | < 10% |
| Build size | reported per release; music's increase decided by the prototype |

## 11. Test matrix (item 46)

- **Scaling and small screens:** 100%, 125%, 150% and 200% scaling. 1366×768 and 1920×1080. Every new panel row fits on screen when fully expanded.
- **Multi-monitor:** 2 and 3 screens. Mixed resolutions, one portrait screen, two identical models, a dock and undock, a screen detached while switching is off and reattached a week later (simulated by fakes, then real hardware), Span prompt, slideshow restore.
- **Offline:** sun and places with the network disabled.
- **Packaged:** the `--self-test` stage, plus a manual first-run check of the frozen build.
- **Migration:** 2.8.2 settings (naive overrides, no new fields), plus a 2.8.2 `wallpaper_before` moved into `desktop.json`.
- **Interrupted operations:** the process is killed during capture, apply and restore (fault points in the fake desktop service), then relaunched. The desktop must end up either untouched or restored.
- **Time:** DST in both directions in several zones, a time-zone change while running, a manual clock change, sleep across a boundary.
- **Audio, real hardware:** browser video, Spotify, a local player, Teams and Zoom calls, a game, notification sounds, Bluetooth and USB headphones, default device changes, a new audio session starting mid-playback, a device removed while paused, an 8-hour run.

## 12. Releases, each testable and reversible (item 47)

| Version | Contents | Turning it off |
|---|---|---|
| 2.8.3 | §2 stabilization, perf baseline, test stages, safe build | n/a (fixes) |
| 2.9.0 | Schedule engine (DST fix) and weekday schedules | toggle off: same as 2.8.3 |
| 2.10.0 | Sunrise/sunset and places | toggle off: fixed times return |
| 2.11.0 | Wait while typing (opt-in) | off by default; nothing registered |
| 2.12.0 | Per-monitor wallpapers | clear screens or switcher off: restore |
| 2.13.0 | Music (only if the prototype passes) | off by default; zero cost when off |

Wallpaper and audio changes never ship in the same release. Each release gets a CHANGELOG entry, a version bump, passing test stages with counts reported, a perf comparison, and is pushed to the repository. Nothing is released without the owner's go-ahead.

## 13. Decisions for the owner

- **D1:** Should wait while typing be off by default with a Settings toggle (as the audit asks), or always on with no control (as first suggested)? Recommended: follow the audit.
- **D2:** Where do the master music files live? Recommended: `C:\Claude Work\Luiimu\Music`, copied in by the build.
- **D3:** Should "you changed this screen's picture, so luiimu stops switching it" also apply with one monitor? Recommended: yes, for consistency.
