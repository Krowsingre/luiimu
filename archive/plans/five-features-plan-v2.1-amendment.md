# luiimu five-feature plan: amendment v2.1, and the 2.8.3 checklist

Written 2026-12-25. This document amends plan v2 (`five-features-plan-v2.md`). Anything not changed here still stands as written in v2. Base code: luiimu 2.8.2, `krowsingre/luiimu` at `8b65ff5`. Nothing has been implemented, and no feature scope has been added.

The amendment covers the second audit's 26 items and its three owner decisions. Part B is the detailed checklist for 2.8.3, the stabilization release. Later releases are not part of 2.8.3, and each one waits for the owner's approval.

## How I checked the audit

- **Item 11 (spring-forward gap): confirmed.** Microsoft's docs for `TzSpecificLocalTimeToSystemTimeEx` say a skipped local time "is treated as standard time and applies the standard time bias". In New York, 02:30 therefore becomes 07:30 UTC, which is 03:30 EDT, not 03:00. The same page says an ambiguous (repeated) time gets the daylight bias, which is its first occurrence, so v2's ambiguous-time rule already matched. The amendment detects both cases explicitly instead of relying on that.
- **Item 4 (mixed theme): confirmed.** 2.8.2 writes `AppsUseLightTheme` and `SystemUsesLightTheme` separately, and `windows.current_theme()` already returns `"mixed"` and `"unknown"`. v2's `SwitchResult` couldn't represent those.
- **Item 7 (self-test): confirmed.** In 2.8.2, `main()` calls `setup_logging()` (which writes `Logs` beside the exe) before anything else, and `_already_running()` hands off to a running copy. A self-test placed after either would touch production state. The amendment handles it before both.
- **Item 19 (ownership): confirmed.** `_is_ours()` (app.py 183–191) counts any file in luiimu's installed-copy folder, and the selected presets, as luiimu's. A picture the user set by hand from that folder would be mistaken for luiimu's.
- **Items 1, 2, 3, 6, 8, 9, 10, 12–18, 20–26 are design gaps in v2, not claims about 2.8.2.** I agree with each one: v2 has the gap the audit describes.
- **D2 (the owner decided differently):** the audit recommended keeping music outside the build folders. The owner chose to keep it **inside**, like `Wallpapers` and `Themes`. This amendment follows the owner, and the safe-build work in item 6 is what protects those files.

---

# Part A. Amendments

## Owner decisions (taken as given)

The owner answered all three on 2026-12-25.

- **D1. Wait while typing:** off until the user turns it on, with a Settings toggle labelled *wait until I stop typing*. This matches the audit.
- **D2. Music lives inside the build folders** (the owner's decision, which differs from the audit). It works like `Wallpapers` and `Themes`:
  - The repository has a `Music/` folder, which holds a `README.txt` until the owner adds packs.
  - The build copies it into `dist\luiimu\Music`.
  - Packs added straight into `dist\luiimu\Music` are carried over to each new build.
  - Safety therefore rests on item 6:
    - Content is checked against SHA-256 manifests before and after it is copied.
    - The build never deletes a music file.
    - `dist\luiimu.previous` keeps the last good copy.
    - The build also refuses to deploy if any file in the previous build's `Music` folder would be missing from the new one. The owner can only remove a pack by deleting it by hand.
  - Note for the owner: audio adds to the repository's size, as the 4K wallpapers already do. Several hundred MB of packs would call for Git LFS later. This is not needed for 2.8.3.
- **D3. A wallpaper changed outside luiimu pauses switching for that screen.** The owner approved this.
  This includes when there is only one screen. The panel shows: *Wallpaper switching paused. Your wallpaper was changed outside luiimu.* followed by **Resume switching**. This ships in 2.8.3 for one screen, and in 2.12.0 for each screen separately.

## Before 2.8.3

**1. Wallpaper states: add `applying` and `suspended`, and write the intent down before changing Windows.**

`desktop.json` holds one record: `state`, `revision`, `original` (see item 5), `intended` (the picture about to be applied), `last_applied`, and backup file names with their SHA-256. Every write is atomic (temp file, `fsync`, `os.replace`) and is read back to check it.

| State | Meaning | Startup recovery |
|---|---|---|
| `inactive` | luiimu owns nothing | Delete any orphan `wallpaper-before-*` files not named in the record. |
| `capturing` | Taking the backup. Windows is untouched by luiimu. | Discard the partial backup and go to `inactive`. The next reconcile captures again. |
| `applying` | Original and backup are saved, and `intended` is written. Windows may or may not have changed. | Read the desktop. If it shows `intended`, go to `active`. If it shows `original`, go to `active` with `last_applied = none` (the original is still kept), and reconcile re-applies or restores. If it shows anything else, the user changed it (D3): go to `suspended`. |
| `active` | luiimu's picture is up | If the desktop still shows `last_applied`, reconcile normally. Otherwise go to `suspended` (D3). |
| `suspended` | The user changed the desktop. luiimu owns nothing and won't switch until **Resume switching**. | Stay `suspended`. The old backup is deleted only after it has been confirmed for 7 days (one more chance if the user's change was accidental). |
| `restoring` | Putting the original back | Restore again (it is idempotent), then go to `inactive`. |
| `partial` | (2.12.0) Some screens are still waiting to be restored | Restore the screens that are connected now. The others stay pending. |
| `failed` | A restore failed | Keep the record, retry at launch and every 5, 15 and then 60 minutes, warn once, and offer **Try again** in the panel. |

Order for taking control:

1. Persist `capturing`.
2. Read the desktop.
3. Back up the picture and verify the backup.
4. Persist `original` and the backup.
5. Persist `applying` with `intended`.
6. Apply the picture.
7. Read it back.
8. Persist `active` with `last_applied`.
9. Delete older backups.

Restoring works the same way: persist `restoring`, apply, read back, persist `inactive`, then delete the backup.

**2. Which file is authoritative, and how they are reconciled.**

- `settings.json` holds what the user **wants**.
- `desktop.json` holds what luiimu **owns** and must put back.
- Windows is what is **actually showing**.

Reconciliation runs at startup and after every completed job:

| User wants switching | Record state | Action |
|---|---|---|
| off | inactive or suspended | nothing |
| off | capturing | abandon the capture, go to `inactive` |
| off | applying | run the applying recovery first; if luiimu then owns the desktop, restore |
| off | active, partial or failed | restore (failed: retry on its schedule) |
| on | inactive | capture, then apply |
| on | capturing or applying | finish the recovery, then continue |
| on | active | if the desktop shows `last_applied`, apply the current mode's picture; otherwise go to `suspended` |
| on | restoring or failed | **cancel the restore and keep the original record**, go to `applying`. Never capture again while an original is held, because that would record luiimu's own picture as the user's. |
| on | suspended | nothing until **Resume switching**, which captures the user's current picture as the new original |

Settings that are missing or unreadable:

- luiimu keeps one last good copy, `settings.json.bak`, rotated after each successful save, and loads it instead.
- If that is missing too, it treats the user's intent as "off" and restores.
- The record is deleted only after the restore has been verified, so a valid recovery record is never thrown away because settings are missing.
- If `desktop.json` itself is unreadable, luiimu changes nothing, warns once, and keeps the file as `desktop.json.corrupt-<time>`.

**3. Revision numbers on desktop jobs.**

- Every change to what the user wants (switching on or off, a new picture, a mode change, a theme, a screen change) increments `desired_revision` under a lock.
- Each job carries the revision it was created for. Just before every Windows write, the worker checks that its revision is still the latest. If not, it skips the write, still persists any finished capture and backup, and reports `superseded`.
- The controller then reconciles against the latest revision.
- Results from older revisions may update ownership facts in `desktop.json`, but never user settings or the widget's state.
- Tests rapidly toggle on/off, change the theme, change the picture and disconnect a screen while a slow fake copy is in progress.

**4. Mixed and unknown theme results.**

```python
@dataclass(frozen=True)
class SwitchResult:
    requested: str                 # LIGHT or DARK
    apps_theme: str | None         # read back; None if unreadable
    system_theme: str | None
    registry_ok: bool              # both values now equal requested
    broadcast_ok: bool
    error: str | None
```

- The confirmed state is derived as light, dark, mixed or unknown.
- Wallpaper (and later music) sync only when the confirmed state equals the request.
- While the state is mixed or unknown, luiimu keeps the last synced wallpaper and music.
- If the registry write succeeded but the broadcast failed, only the broadcast is retried (1 s, 5 s, 30 s), without writing the registry again.
- If the registry write failed, v2 §2.1's retries apply.
- After a request has been applied, a mixed state the user creates in Windows Settings is still left alone, as in 2.8.2.

**5. Explicit desktop types; solid colour needs no picture backup.**

`original.type` is one of the following:

- `picture`: path, style and verified backup.
- `solid`: the colour from `GetSysColor(COLOR_BACKGROUND)`, restored with `SetSysColors`. Both are documented.
- `slideshow`: detected through `IDesktopWallpaper::GetStatus`, with its folder and options saved through `GetSlideshow` and `GetSlideshowOptions`.
- `unknown`: anything else, including Spotlight, which no documented API reveals.

A backup is required only for `picture`. For `unknown`, v2 §7.6's disclosure is shown before luiimu takes control, with Continue and Cancel.

**6. A build that can roll back, with manifests.**

The build logic moves into `tools/build.py`. `build.bat` just calls it, which makes the steps testable.

The order of the steps:

1. Stage and test the new build.
2. Write a manifest for each user-content folder (relative path, size, SHA-256, destination), copy the content into the stage, and check the staged copy against the manifest.
3. Check that luiimu isn't running. If its exe is locked, stop before touching `dist`.
4. Rename `dist\luiimu` to `dist\luiimu.rollback`.
5. Move the stage to `dist\luiimu`.
6. Verify the final location: the self-test runs from there and the manifest matches.
7. On any failure in steps 5 and 6, delete the partial `dist\luiimu`, rename `luiimu.rollback` back, and verify it. The build then reports failure, with a clear message if even the rollback failed.
8. On success, rename `luiimu.rollback` to `luiimu.previous`, replacing the older one.

The build never deletes user content. A file in the previous build's `Wallpapers`, `Themes` or `Music` folder that would be missing from the new build stops the deploy (D2).

**7. `--self-test` runs before normal startup.**

- It is handled first in `main()`, before `setup_logging()` and before the single-instance check.
- It uses a temporary data folder and log folder, and fake theme, desktop, power and startup services. It creates no tray icon, starts no heartbeat and plays no audio.
- It checks the bundled fonts, icons, Themes, Wallpapers, settings round-trip, and the desktop state machine against fakes.
- It writes a JSON report (`version`, `checks[]` each with name and ok, `expected_count`) to the path given by `--report`.
- The build passes only if the report exists, every check is ok, and the number of checks equals `expected_count`. An exit code of 0 alone is not enough.

**8. Every test must be counted.**

A `conftest.py` hook fails the run when any test lacks exactly one stage marker (`unit`, `controller`, `qt`, `win`, `packaged`). `tools/build.py` does three things:

- Saves the collected tests per stage as a manifest.
- Fails if a mandatory stage (`unit`, `controller`, `qt`, `packaged`) collects zero tests or skips any.
- Checks from the JUnit XML that the number of tests executed equals the number collected.

The `win` stage runs in Windows Sandbox where it is available, otherwise in a dedicated local test account. Its fixtures restore the theme and wallpaper in `finally` blocks, and a final test checks that the cleanup happened.

**9. Measure 2.8.2 first, and limit both the total and each step.**

`tools/perf.py` measures the packaged 2.8.2 before any 2.8.3 code changes, then 2.8.3. Every later release is compared against 2.8.2, 2.8.3 and the release before it. With all new features off, the **total** limits against 2.8.2 are:

- idle CPU: +0.1 percentage points
- memory: +10 MB
- startup: +100 ms
- build size: +3 MB

Each release may use at most half of what is left of each total. The music limits (with music on) come from the prototype (item 25). Item 26 adds the final measurement with all five features.

**10. Interruptions at every boundary.**

- Every persistent write and every Windows wallpaper call goes through a named fault point (`fault("before:desktop.json:applying")`, `fault("after:SetWallpaper")` and so on), registered in one table.
- A parametrized test crashes at **each** registered point, both before and after, then runs startup recovery against the fake desktop. A new fault point is therefore tested automatically.
- The invariant: the desktop ends up showing the original, or luiimu's picture with a valid record. It is never luiimu's picture without a record, and the original is never lost.

## Before 2.9.0

**11. Explicit DST gap and fold detection.**

To convert local wall time L on date D:

1. Read that year's rules with `GetTimeZoneInformationForYear`.
2. Compute the two candidate UTC instants, L − standard bias and L − daylight bias. This uses the zone's actual bias, so it doesn't assume a one-hour shift (Lord Howe is 30 minutes).
3. Convert each candidate back with `SystemTimeToTzSpecificLocalTimeEx`, and keep the ones that come back as L.
   - **One** matches: that is the instant.
   - **Two** match: the time is ambiguous. Use the earlier one.
   - **None** match: the time is in a gap. Use the instant the gap ends, which is the DST start instant from the same rules.

Tests use New York, London, Lord Howe and a zone that has no DST.

**12. Transitions that land on the same instant.**

- Transitions are sorted by (instant, intended local order). Intended order is the order on the wall clock before conversion, with the date breaking ties.
- Each group sharing an instant collapses to its **last** member, which is applied once.
- Consecutive transitions with the same theme are then removed.
- Example: light at 02:15 and dark at 02:45, both in the gap, become one transition to dark at 03:00.

**13. The typing allowance counts only time when typing alone is holding the switch.**

The 120 s allowance is counted only while `typing` is the only active hold reason. The counter pauses while `fullscreen` (or any other reason) also holds the switch. When every hold ends, the wanted theme is recalculated. A transition that has been overtaken is discarded, and its counter resets.

## Before 2.10.0

**14 to 16. A solar day starts from an explicit state, and every kind of solar day is supported.**

- `sun.py` returns, for each local solar day of the location: **sunrise and sunset**, **sunrise only**, **sunset only**, **continuous day** or **continuous night**, plus the sun's height at noon.
- Solar events from consecutive days are joined into one alternating timeline of light and dark intervals for the location. Days with no events take their state from the sun's height at noon.
- Offsets are applied to the interval edges. The v2 §5.3 collision rules then remove eliminated intervals **from the interval timeline itself** (merging the neighbouring intervals), so what is left is already correct.
- **Every PC-local solar day** (a main-schedule day while sun mode is on) emits an explicit state at its local midnight. That state is the theme of whichever solar interval covers that midnight. Its source is `solar-midnight`.
- Then come that day's own adjusted events. Duplicate same-theme transitions are removed afterwards.
- The result never depends on what the day before did. Coming back from an alternate day, entering or leaving a polar period, and a day emptied by offsets all start from the correct state.
- Fixed-time days (main fixed, or alternate) keep the calendar model and inherit the state from the day before, as in 2.8.2. Emitting a midnight state for them would change how 2.8.2 behaves with overnight schedules.

**17. Tests** cover a week of polar night with alternate days on the weekend (the audit's Friday to Monday case), the days just before and after a polar period, a short day emptied by offsets right after an alternate day that ended light, a short night emptied before an alternate day, several emptied days in a row, offsets that cross midnight on the edge of an alternate day, and days with only a sunrise or only a sunset.

## Before 2.12.0

**18. Settings shared by the whole desktop are captured once.**

The record splits into two parts:

- `desktop` (captured once, before luiimu's first change to anything): position, tile, slideshow settings and solid colour.
- `monitors[path]`: original picture, backup, `last_applied`, ownership state and pending restore.

A screen attached later gets only its own monitor record. The shared values are never captured again, so Fill set by luiimu can't be recorded as a screen's original.

**19. Ownership is decided by an exact match with the last picture luiimu applied to that screen.**

- Being in luiimu's folders doesn't count. `_is_ours()` is no longer used for ownership decisions (from 2.8.3 for one screen).
- Because Windows may report its own transcoded copy instead of the path luiimu set, the stored `last_applied` includes both the path luiimu set and the path Windows reports right after applying. A Windows integration test confirms this.

**20. On restore, later user changes win.**

- The shared position is restored only if it still equals what luiimu set. If the user has changed it since, it is left alone.
- Each screen follows the same rule, through D3 and `suspended`.

## Before music goes into production

**21. Responsive controls, separate from decode buffering.**

- About 1.5 s of **decoded, unmixed** audio is buffered per layer (the decoding margin).
- The **mixed** output ring holds only about 100 ms.
- Every output block passes through a final gate and master gain inside the callback: one in-place multiply into a preallocated buffer, with a 10 ms ramp.
- Mute, stop, lock and device loss close the gate at once. Volume changes go to the master gain directly.
- Changing the pack, stopping, or a day/night change that resets the stream increments a generation number. The callback discards blocks from older generations.

Targets, to be measured in the prototype:

| Action | Target |
|---|---|
| Mute audible | ≤ 150 ms |
| Stop | ≤ 250 ms |
| Volume change starts | ≤ 200 ms |
| Lock | silent at the next device buffer |

**22. Headphone protection survives restarts.**

- The output is opened on an explicit device ID, never on "default", so the audio backend can't reroute it quietly.
- The ID of the last listening device and its form factor (`PKEY_AudioEndpoint_FormFactor`, which is documented) are saved.
- `music_output: "confirm-after-change"` is the default. The other value is `"follow-default"`, and it is set only in settings.json.
- If the saved device was headphones or a headset (Bluetooth or wired) and it isn't the current output at a cold start, after a restart, on wake or on reconnect, music stays paused. The tray shows *Music paused: your headphones aren't connected* with **Resume**.
- Losing the device closes the gate at once.
- Tests cover a cold start, an app restart, sleep and wake, a Bluetooth reconnect, a device change while paused and a device change while playing.

**23. Two kinds of "off".**

- **Never turned on since launch:** no audio modules are imported.
- **Turned on, then off:** playback stops, the device closes, every music thread ends, all polling stops and the decoders are closed. Modules may stay imported.
- A test runs 100 on/off cycles and requires no leftover threads, no open device and bounded memory.
- An out-of-process engine is prototyped only if in-process memory after turning off stays more than 10 MB above the cold baseline.

**24. A theme's music doesn't replace the user's own choice.**

- Settings: `music_pack` is the user's own choice. `music_pack_from_theme` is set when a theme that has music is applied.
- The pack that plays is `music_pack_from_theme`, or `music_pack` if there is none.
- If the user picks a pack while a theme is on, `music_pack` is set and `music_pack_from_theme` is cleared.
- Removing the theme clears `music_pack_from_theme`. The user's pack then comes back: Pack A in the audit's example, or Pack C if C was picked while the theme was on.
- Themes never change whether music is enabled, muted or how loud it is.

**25. Prototype acceptance targets.** These are the audit's figures, measured on the owner's PC:

- base layer under 1% CPU, four layers under 2%, a crossfade under 4%
- no memory growth over 8 hours
- zero audible glitches or underruns in 8 hours
- zero frames of loop drift
- no device left open and no orphaned threads after 100 cycles
- zero automatic playback through the speakers after a protected device is lost
- the latency targets from item 21
- the increase in build size

The winner is chosen on all of these together.

**26. Final cumulative measurement.** With all five features built, `tools/perf.py` compares against 2.8.2 twice:

- With everything off: the item 9 total limits must hold.
- With everything on (music playing): the prototype targets must hold.

The total build size increase is reported to the owner before 2.13.0 is released.

Unchanged from v2: documented Windows APIs only, no Explorer restarts, no .theme files, no new header buttons, no global shortcuts, no music without the user turning it on, and the owner's files are never modified.

---

# Part B. 2.8.3 implementation checklist

Scope: fixes to 2.8.2 only, plus the test and build groundwork. No feature from the five ships in 2.8.3. Work happens on a branch, and the owner approves the release.

**B0. Baseline (before any code changes)**

1. Add `tools/perf.py` (development only, uses psutil). It measures startup to the "Ready" log line, idle CPU over 10 minutes, working set, thread count, build folder size and switch latency (through `bench.py`).
2. Build 2.8.2 as it is and measure it. Commit `perf/baseline-2.8.2.json`.

**B1. Test stages and services** (audit v1 item 7; v2.1 item 8)

3. Add `services.py` with interfaces and real implementations: `ThemeService`, `DesktopService`, `PowerService`, `FullscreenService`, `LightSensorService`, `StartupService`, `Clock`.
4. `Luiimu(app, services=None)` uses the real services by default. Remove `skipif(windows.IS_WINDOWS)` from `tests/test_app.py` and give it fakes.
5. Add stage markers to every existing test. The `conftest.py` hook fails the run on a test with no marker or two markers.
6. Mandatory stages must not be empty or skip anything, and executed counts must equal collected counts (checked from JUnit XML).

**B2. Settings and time** (audit v1 item 6)

7. Overrides use `until_utc` (ISO 8601 with `Z`). Migrate 2.8.2's naive `until` (local) and offset forms on load. Drop and log anything else.
8. Validate each field with an explicit validator: no bools where an int is expected, finite floats, ranges.
9. `save_settings` returns success, and `_save()` passes it on. Rotate `settings.json.bak` after each successful save. Load the `.bak` when `settings.json` is missing or unreadable.
10. Tests: a 2.8.2 settings file, an aware override (the reproduced `TypeError` must not happen), bool and NaN values, a corrupt main file with a good `.bak`.

**B3. Theme switch results** (audit v1 item 1; v2.1 item 4)

11. `windows.set_theme` returns `SwitchResult` and reads both registry values back.
12. Controller fields: `requested`, the derived confirmed state, `applied`, `wallpaper_synced_for`. `applied` is set only when `registry_ok` is true. Wallpaper syncs only when the confirmed state equals the request.
13. Retries: a registry failure retries after 5 s, 15 s, 60 s and then every 5 min. A broadcast-only failure retries the broadcast after 1 s, 5 s and 30 s. One tray warning per request. Status line: "couldn't switch to dark · retrying".
14. Tests: an apps-only write failure (mixed), a system-only write failure, a broadcast failure, recovery after a failure, and a manual mixed state left alone after the switch was applied.

**B4. Desktop ownership** (audit v1 items 2–5; v2.1 items 1, 2, 3, 5, 10, D3; also the backup-deletion defect found earlier)

15. Add `desktop.py`: the state machine from item 1, `desktop.json` with atomic, read-back writes, and `original.type` from item 5 (picture, solid or unknown in 2.8.3; slideshow detection comes with `IDesktopWallpaper` in 2.12.0, so until then a slideshow counts as unknown and the disclosure is shown).
16. Every step runs on the wallpaper worker. Results come back to the Qt thread through queued signals. Remove `wait_for_wallpaper` from `_borrow_desktop` and `quit()`; it stays only as a test helper that returns whether the work finished.
17. Revision numbers (item 3) on every job, checked before each Windows write.
18. Ownership is an exact match with `last_applied` (item 19 for one screen). Remove `_is_ours()` from ownership decisions. It may still be used to clean up old files.
19. Old backups are deleted only after the new one is verified and persisted.
20. Reconciliation (item 2) runs at startup and after each job.
21. D3 for one screen: the `suspended` state. The theme panel's wallpaper section shows the paused note and **Resume switching**.
22. The disclosure shown before the first takeover (v2 §7.6, single-screen wording), with Continue and Cancel. If backup or persistence fails, the desktop is left unchanged and the tray says why.
23. Migration: a 2.8.2 `wallpaper_before` plus `wallpaper_active` becomes a `desktop.json` record (`active` with `last_applied` taken from the current preset). The old keys are kept for one release so a downgrade still works.
24. Fault points (item 10) around every `desktop.json` write, backup copy, `SPI_SETDESKWALLPAPER` call and settings write, with a parametrized crash-and-recover test over all of them.
25. Tests: every row of the reconciliation table; rapid on/off/theme changes during a slow copy; a solid-colour desktop; a missing original with a good backup; a missing backup (`failed`, record kept); a user change while active (`suspended`); a missing settings file while `active`; a corrupt `desktop.json`.

**B5. Self-test and build** (audit v1 item 8; v2.1 items 6, 7)

26. `--self-test --report <path>` runs first in `main()`, isolated as described in item 7.
27. Add `tools/build.py`: clean the stage, PyInstaller into the stage, run the self-test in the stage, copy user content with manifests, the locked-exe check, deploy with rollback (item 6), and verify the final location. `build.bat` only calls it.
28. Add a `Music/` folder to the repository containing a `README.txt`. The build copies and manifests `Music` the same way as `Wallpapers` and `Themes`, and refuses to deploy if any file would go missing (D2).
29. Tests for `build.py`, run against a temporary folder tree: a failed move triggers a rollback, the rollback itself is verified, a manifest mismatch fails the build, and stale stage files are gone.

**B6. Release**

30. Bump `APP_VERSION` to 2.8.3 and add a CHANGELOG entry in the existing style that explains what changed for the user (wallpaper safety, the retry message, the paused note).
31. Measure with `tools/perf.py` and commit `perf/baseline-2.8.3.json`. It must be within the item 9 limits against 2.8.2.
32. Report the counts for each stage. Run the `win` stage in Windows Sandbox or a test account. Do a manual check on the owner's PC: enable switching, switch, crash (kill the process during an apply), relaunch, disable, and confirm the original wallpaper is back.
33. Open a PR for the owner's review. Nothing is merged or released without their go-ahead.

**Done when:** every item above is checked off, all mandatory stages pass with no skips, the perf limits hold, and the owner has approved.
