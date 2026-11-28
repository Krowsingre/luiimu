"""luiimu's own wallpapers, and finding your pictures. No Qt, no Windows calls."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import themes
from .core import DARK, LIGHT, app_dir, log

# luiimu's own pictures live in the Wallpapers folder beside luiimu.exe. Anything you
# drop in there shows up the next time the picker opens; no rebuild. Name a pair
# "<name>-light.jpg" and "<name>-dark.jpg" to make them a pair; any other picture is
# offered on its own. A choice is saved as a name ("luiimu:frost-lake-dark"), never a
# path, so moving luiimu to another folder can't break it.
PREFIX = "luiimu:"
FIRST = ("definition", "frost-lake")       # shown first; everything else alphabetically
PICTURE_TYPES = {".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".dib", ".gif", ".tif", ".tiff"}
FIND_LIMIT = 400             # pictures listed by the picker; more is a wall, not a choice
FIND_DEPTH = 4               # folders below each starting folder


def folder() -> Path:
    return app_dir() / "Wallpapers"


@dataclass
class Entry:
    """One picker choice: a light/dark pair, or a single picture (light is None)."""
    key: str
    light: str | None           # refs: "luiimu:<file stem>"
    dark: str | None
    single: str | None = None

    @property
    def label(self) -> str:
        return _pretty(self.key)

    @property
    def refs(self) -> list[str]:
        return [r for r in (self.light, self.dark, self.single) if r]


_index_cache: tuple | None = None          # (folder, mtime, {stem.lower(): Path})


def _index() -> dict[str, Path]:
    """Pictures in the folder by lower-case file stem; re-read when the folder changes."""
    global _index_cache
    where = folder()
    try:
        stamp = where.stat().st_mtime_ns
    except OSError:
        return {}
    if _index_cache and _index_cache[0] == where and _index_cache[1] == stamp:
        return _index_cache[2]
    found: dict[str, Path] = {}
    try:
        for entry in sorted(os.scandir(where), key=lambda e: e.name.lower()):
            path = Path(entry.path)
            if entry.is_file() and path.suffix.lower() in PICTURE_TYPES and \
                    not entry.name.startswith("."):
                found.setdefault(path.stem.lower(), path)
    except OSError:
        log.exception("Could not read %s", where)
    _index_cache = (where, stamp, found)
    return found


def _pretty(stem: str) -> str:
    return stem.replace("-", " ").replace("_", " ").strip().lower()


def catalog() -> list[Entry]:
    """Everything in the folder: pairs first in FIRST order, then alphabetically."""
    index = _index()
    entries: dict[str, Entry] = {}
    used: set[str] = set()
    for stem in index:
        for theme in (LIGHT, DARK):
            if stem.endswith("-" + theme):
                key = stem[:-len(theme) - 1]
                other = key + "-" + (DARK if theme == LIGHT else LIGHT)
                if key and other in index:
                    entries[key] = Entry(key, ref(key + "-light"), ref(key + "-dark"))
                    used.update((stem, other))
    for stem in index:
        if stem not in used:
            entries.setdefault(stem, Entry(stem, None, None, ref(stem)))
    order = {k: i for i, k in enumerate(FIRST)}
    return sorted(entries.values(), key=lambda e: (order.get(e.key, len(order)), e.key))


def ref(stem: str) -> str:
    return PREFIX + stem.lower()


def builtin_ref(key: str, theme: str) -> str:
    return ref(f"{key}-{theme}")


def is_builtin(value: str) -> bool:
    return bool(value) and value.startswith(PREFIX)


def pair_of(value: str) -> Entry | None:
    """The pair a built-in picture belongs to, if it is half of one."""
    for entry in catalog():
        if entry.single is None and value in (entry.light, entry.dark):
            return entry
    return None


def label(value: str) -> str:
    """'frost lake' for a luiimu picture, the file name otherwise."""
    if themes.is_ref(value):
        return themes.label(value)
    if is_builtin(value):
        stem = value[len(PREFIX):]
        for theme in (LIGHT, DARK):
            if stem.endswith("-" + theme) and pair_of(value):
                return _pretty(stem[:-len(theme) - 1])
        return _pretty(stem)
    return Path(value).name if value else ""


def source(value: str) -> Path | None:
    """Where the picture can be read: the file in the Wallpapers folder, or the path itself."""
    if not value:
        return None
    if themes.is_ref(value):
        return themes.source(value)
    if not is_builtin(value):
        return Path(value)
    return _index().get(value[len(PREFIX):].lower())


def install_folder(data: Path) -> Path:
    return data / "wallpapers"


def resolve(value: str, data: Path) -> str:
    """The file to hand Windows. luiimu's and a theme's pictures are copied next to the
    settings first: Windows needs a file that stays put, and luiimu's folder may move."""
    if not is_builtin(value) and not themes.is_ref(value):
        return value
    src = source(value)
    if src is None or not src.is_file():
        log.warning("Wallpaper %s is missing (%s)", value, src)
        return ""
    folder = install_folder(data)
    parts = themes.split_ref(value)
    target = folder / (f"theme-{parts[0]}-{parts[1]}{src.suffix.lower()}" if parts else src.name)
    try:
        if not target.is_file() or target.stat().st_size != src.stat().st_size or \
                target.stat().st_mtime < src.stat().st_mtime:    # a picture swapped in place
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, target)
    except OSError:
        log.exception("Could not copy %s", src)
        return ""
    return str(target)


def is_installed_copy(path: str, data: Path) -> bool:
    try:
        return Path(path).resolve().parent == install_folder(data).resolve()
    except (OSError, ValueError):
        return False


def default_folders(pictures: str, desktop: str) -> list[Path]:
    """Your Pictures, Windows' own wallpapers, your Desktop: in that order."""
    folders = [Path(pictures)] if pictures else []
    windir = os.environ.get("WINDIR")
    if windir:
        folders.append(Path(windir) / "Web" / "Wallpaper")
    if desktop:
        folders.append(Path(desktop))
    return [f for f in folders if f.is_dir()]


def find_pictures(folders, limit: int = FIND_LIMIT, depth: int = FIND_DEPTH, stop=lambda: False):
    """Yield picture files, breadth first so nearby pictures come before deep ones.
    Hidden folders, unreadable folders and duplicates are skipped."""
    seen: set[str] = set()
    found = 0
    queue = [(Path(f), 0) for f in folders]
    while queue and found < limit and not stop():
        folder, level = queue.pop(0)
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
        except OSError:
            continue
        for entry in entries:
            if stop() or found >= limit:
                return
            name = entry.name
            if name.startswith((".", "$")):
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    if level < depth:
                        queue.append((Path(entry.path), level + 1))
                elif Path(name).suffix.lower() in PICTURE_TYPES:
                    key = os.path.normcase(entry.path)
                    if key not in seen:
                        seen.add(key)
                        found += 1
                        yield entry.path
            except OSError:
                continue


def matches(path: str, query: str) -> bool:
    """Every word of the search appears somewhere in the file name."""
    name = Path(path).name.lower()
    return all(word in name for word in query.lower().split())
