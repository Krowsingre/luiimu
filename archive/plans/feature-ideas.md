# luiimu: future features and feasibility

Status: ideas only, nothing scheduled. Written 2026-10-14.

Effort scale:
- **Small:** a day or less of work, one release.
- **Medium:** needs its own settings or interface, plus testing on real hardware.
- **Large:** a new subsystem.

Every item here uses documented Windows APIs unless it is marked otherwise.

## Your six

| # | Feature | Feasible? | Effort |
| --- | --- | --- | --- |
| 1 | Ambient light sensor switching | Yes, on PCs that have a sensor | Medium |
| 2 | Power saver / low battery behaviour | Yes | Small |
| 3 | Respect themes you chose in Windows | Mostly | Small to medium |
| 4 | Chime when the mode switches | Yes | Small |
| 5 | Background music | Yes, for your own files | Medium to large |
| 6 | Coloured glass and special themes | Yes | Small (tints) to medium (real blur) |

### 1. Ambient light sensor

- **How:** Windows' `LightSensor` API reports lux. It is reached from Python through the
  `winrt` packages, which adds a dependency.
- **Catch: hardware.** Many laptops and tablets have a light sensor, but most desktops
  don't. luiimu would detect the sensor and only offer this mode when one exists.
- **Catch: flicker.** Light changes constantly, for example when a hand or cloud passes,
  so the switch needs hysteresis. Example: go dark below about 50 lux for 2 minutes, and
  go light above about 200 lux for 2 minutes. You would be able to adjust both
  thresholds.
- **Fallback:** without a sensor, sunrise and sunset times for your location do a similar
  job (see "More ideas").

### 2. Power saver and low battery

`GetSystemPowerStatus` reports the battery level, whether the PC is plugged in, and
whether battery saver is on, and Windows announces changes as they happen. Suggested
options:

- Pause the glass animation on battery. I'd make this the default; it is the biggest saving.
- Pause the wallpaper queue in battery saver, or slow it down.
- Optionally switch to dark mode in battery saver. This saves real power on OLED
  screens and almost none on LCD screens, so it should be opt-in.
- Below a battery level you choose, stop the chime and the music.

### 3. Exceptions for themes you chose in Windows

- **Already works:** if you change light or dark yourself in Windows Settings, luiimu
  leaves it alone until the next scheduled switch.
- **High contrast:** luiimu can detect it with `SPI_GETHIGHCONTRAST` (documented) and
  would never switch while it is on.
- **Mixed mode:** when apps and Windows use different themes, luiimu can treat that as
  your deliberate choice and skip switching.
- **Named theme packs:** "Don't switch while theme X is applied" needs the current
  theme's name. Windows stores it in a registry value that is stable but not formally
  documented, so this part is a judgement call. I'd do the first three and ask you
  before relying on that registry value.

### 4. Chime on switch

- **How:** Qt's sound support plays a short WAV, with a separate tone for light and dark
  and a volume setting. You could pick your own sound files.
- **Quiet times:** stay silent during Focus / Do Not Disturb, presentations and
  full-screen games. Windows reports these through `SHQueryUserNotificationState`.

### 5. Background music

- **Works:** your own files (MP3, FLAC, WAV and so on) from a folder or an M3U playlist,
  played through Qt's media player.
- **Ideas:**
  - a playlist per mode;
  - a crossfade when the mode switches;
  - shuffle;
  - pausing for full screen or meetings.
- **Medium effort:** the playback itself.
- **More work:**
  - the keyboard media keys and the Windows media overlay;
  - a small player view in the widget.
- **Not feasible:** Spotify or Apple Music playlists. Those need their own accounts and
  APIs, so this would be local files only.
- **A bundled "custom album":** possible only with music you own the rights to.
- **Size:** the build grows a few MB for Qt's media libraries.

### 6. Coloured glass and special themes

- **Tints:** the glass is already drawn from one palette per mode, so tinted palettes
  are easy, for example frost blue, rose, amber or graphite. So are a few full themes,
  such as seasonal ones or a high-contrast glass.
- **Accent colour:** following your Windows accent colour is easy to read, through a
  documented API.
- **Real blur:** making the glass blur what is behind it uses Windows 11's built-in
  Acrylic/Mica backdrop (`DwmSetWindowAttribute`, documented). It doesn't always play
  well with a custom-painted frameless window, so it would need testing on your PC.

## More ideas

| Feature | Feasible? | Effort | Notes |
| --- | --- | --- | --- |
| Sunrise / sunset schedule | Yes | Small | Calculated offline from a city or coordinates, with an offset (for example 30 minutes after sunset). This was deferred earlier. |
| Different times on weekends or per weekday | Yes | Small | Extends the existing schedule. |
| Don't switch during full-screen apps, games or presentations | Yes | Small | Delays the switch until you leave, so nothing flashes mid-game. Same check as the chime. |
| Shortcut key for Light / Auto / Dark | Yes | Small | Uses the same hotkey system as the wallpaper queues. |
| Toast notification on switch | Yes | Small | "Dark mode until 7:00am", optional. |
| Darker copy of your wallpaper for dark mode | Yes | Small | Automatically dims or desaturates the light picture, so one picture covers both modes. |
| A different wallpaper on each monitor | Yes | Medium | Through `IDesktopWallpaper`, a documented COM interface. |
| Mouse cursor scheme per mode | Yes | Medium | A light cursor in dark mode, using documented calls. |
| Automation hook | Yes | Small | Extends `--switch` to Stream Deck, AutoHotkey and Task Scheduler, adding `--mode auto` and a status query. |
| Delay the switch while you are typing | Yes | Small | Waits until about 30 seconds of keyboard inactivity, so the screen doesn't change mid-sentence. |
| Accent colour per mode | Risky | Medium | Writing the accent colour has no documented API. Skip unless you accept that. |
| Control Night light | No | None | Windows has no public API for it. |

## Suggested order

1. Power saver.
2. Full-screen exceptions.
3. Chime.
4. Sunrise / sunset.
5. Coloured glass.

These are small, and each one improves daily use. Then:

6. Wallpaper queues and hotkeys.
7. Ambient light.
8. Music.
