"""Picture work done off the GUI thread: the dimmed copy of your wallpaper.

QImage is safe to use from a worker thread (unlike widgets).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtGui import QColor, QImage, QImageReader, QPainter

from .core import log

DIM_PREFIX = "wallpaper-dim-"


def is_dimmed_copy(path: str, folder) -> bool:
    p = Path(path)
    return p.name.startswith(DIM_PREFIX) and p.parent.resolve() == Path(folder).resolve() \
        if path else False


def dimmed_copy(source: str, percent: int, folder) -> str:
    """A copy of `source` darkened by `percent`, saved in `folder`. '' on failure.

    The file name carries the source's identity and the percentage, so an unchanged
    picture is not re-encoded on every switch. Older copies are removed.
    """
    src = Path(source)
    try:
        st = src.stat()
    except OSError:
        log.warning("Cannot dim %s: not found", source)
        return ""
    key = hashlib.sha1(f"{src.resolve()}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:10]
    folder = Path(folder)
    out = folder / f"{DIM_PREFIX}{percent}-{key}.jpg"
    if out.is_file():
        return str(out)
    reader = QImageReader(str(src))
    reader.setAutoTransform(True)
    img = reader.read()
    if img.isNull():
        log.warning("Cannot dim %s: %s", source, reader.errorString())
        return ""
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.fillRect(img.rect(), QColor(0, 0, 0, round(255 * percent / 100)))
    p.end()
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(DIM_PREFIX + "*"):
        try:
            old.unlink()
        except OSError:
            pass                                 # still the wallpaper; replaced next time
    if not img.save(str(out), "JPG", 95):
        log.warning("Could not save the dimmed wallpaper to %s", out)
        return ""
    log.info("Dimmed %s by %d%% into %s", source, percent, out.name)
    return str(out)
