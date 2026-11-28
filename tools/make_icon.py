"""Regenerate assets/icon.ico (and the icon_*.png files) from the tray icon's drawing.

The exe, its shortcuts and the tray then show the same half disc.
Run from the project folder:  py tools/make_icon.py
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402

from luiimu.ui import draw_half_disc  # noqa: E402

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    # The light-taskbar version: a white half and a black half with a dark rim,
    # which reads on both light and dark backgrounds.
    draw_half_disc(p, QPointF(size / 2, size / 2), size * 0.44, night=False)
    p.end()
    return img


def png_bytes(img: QImage) -> bytes:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def write_ico(path: Path, images: dict[int, bytes]) -> None:
    """An .ico whose entries are PNGs (supported since Windows Vista)."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, blob in images.items():
        dim = 0 if size >= 256 else size            # 0 means 256 in the ICO format
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
        blobs += blob
        offset += len(blob)
    path.write_bytes(header + entries + blobs)


_app = None


def main():
    global _app
    _app = QGuiApplication.instance() or QGuiApplication([])   # needed for the PNG writer
    assets = ROOT / "assets"
    images = {size: png_bytes(render(size)) for size in SIZES}
    write_ico(assets / "icon.ico", images)
    for size in (16, 24, 32, 48, 64, 256):
        (assets / f"icon_{size}.png").write_bytes(images[size])
    (assets / "icon.png").write_bytes(images[256])
    print("Wrote", assets / "icon.ico")


if __name__ == "__main__":
    main()
