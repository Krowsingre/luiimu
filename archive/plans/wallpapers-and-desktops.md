# Built-in wallpapers and multiple desktops: concept

Planned for the next update; nothing is built yet. The four pictures are saved in
`/mnt/project-files/luiimu-assets/wallpapers/` as two pairs:

- `definition-light.png` and `definition-dark.png`;
- `frost-lake-light.png` and `frost-lake-dark.png`.

## 1. Built-in wallpapers

**What ships.** The four pictures go in `assets/wallpapers/`, together with a small list
file that gives each pair a name, *definition* or *frost lake*, and says which picture is
light and which is dark. Nothing changes until you choose one: the switcher stays off and
no pictures are preselected.

**How you pick.** The *choose* button on each wallpaper row opens a small glass picker
instead of going straight to a file browser. The picker has three parts:

```
 luiimu wallpapers                          ← built-in, thumbnails
  [definition ☀][definition ☾]  [frost lake ☀][frost lake ☾]
  ☐ use as a pair (sets light and dark together)

 your pictures                              ← search
  [ search… ]   Pictures · Windows wallpapers · Desktop
  [thumb][thumb][thumb][thumb] …            (scrolls)

 browse…                                    ← any file, as today
```

- **Built-in:** one click sets that mode's picture. With *use as a pair* ticked, picking
  either half of a pair sets both modes.
- **Your pictures:** luiimu looks in three places: your Pictures folder, Windows' own
  wallpaper folders (`C:\Windows\Web\Wallpaper`, plus pictures you used recently), and
  your Desktop. The search box filters by file name. Thumbnails load in the background,
  so a large folder never freezes the widget.
- **Browse:** any file anywhere, as it works today.

**Under the hood.**
- **Stored names, not paths:** a built-in choice is saved as a name, such as
  `luiimu:frost-lake-dark`, not as a file path. Moving luiimu to another folder therefore
  can't break it.
- **Stable copy:** when a built-in picture is applied, luiimu first copies it to
  `%LOCALAPPDATA%\luiimu\wallpapers\`. Windows needs a picture file that stays where it
  is.
- **Restore:** the remembered-wallpaper logic is unchanged, and built-in pictures count
  as luiimu's own pictures.

**One thing to fix first: resolution.** These pictures are 1672 × 941. On a 1080p screen
they get stretched about 15%, which is acceptable. On a 1440p or 4K screen they will look
soft. For the shipped versions you would want them at 3840 × 2160 (4K), which also covers
everything smaller. If you can export the pictures at 4K, that is the simplest fix. If you
can't, I can upscale them, but the result won't be as sharp as real 4K exports. Size: four
4K pictures saved as high-quality JPEG come to roughly 6 to 10 MB in the download.

## 2. One desktop or several

"Desktop" can mean two different things in Windows, and the answers differ.

### Several monitors: fully possible

Windows has a documented interface for this, `IDesktopWallpaper`. It can set a different
picture on each monitor, and it can read what each monitor currently shows, so restoring
works per monitor too. A new row in the Background section:

```
 displays          [ all ▾ ]      all · main display only · each display
```

- **All:** today's behaviour, the same picture everywhere.
- **Main display only:** the other monitors are never touched.
- **Each display:** the light and dark rows get a small display switch (`1 2 3`). Each
  monitor then has its own light and dark picture. A monitor with no picture is left
  alone.

luiimu remembers each monitor's own wallpaper before replacing it. If a monitor is
unplugged, its choices are kept for when it comes back.

### Virtual desktops (Win + Tab): limited

- **Light and dark theme:** this is one setting for the whole PC, so it can never differ
  between virtual desktops.
- **Wallpaper per virtual desktop:** Windows 11 allows this in its own Settings, but the
  only programmatic way to control it is an undocumented interface. Microsoft changes it
  between Windows builds, and it breaks other apps that rely on it. That conflicts with
  your no-undocumented-APIs rule, so I would not build on it.
- **Open question:** with per-desktop wallpapers set, it isn't clear whether the
  documented call changes the current desktop or all of them. That needs testing on your
  PC first.
- **What luiimu can offer:** a clear choice of either following Windows' default
  behaviour or leaving the wallpaper alone when per-desktop wallpapers are in use.

## Where the settings live

To keep the Settings panel short:

- **Settings panel:** the *displays* row is the only new row. The wallpaper picker opens
  from the existing *choose* buttons.
- **Tray:** nothing new.

## Effort

| Part | Effort |
| --- | --- |
| Built-in wallpapers with the picker (built-in and browse) | Medium |
| Searching your pictures | Medium: the background thumbnails are the main work |
| Per-monitor wallpapers | Medium: the COM interface through ctypes, plus a restore per monitor |
| Virtual desktops | Small, limited to the choice described above |
