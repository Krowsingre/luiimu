"""Theme packs: reading theme.json safely. No Qt, no Windows calls."""
import json

import pytest

from luiimu import themes, wallpapers

pytestmark = pytest.mark.unit


@pytest.fixture
def folder(tmp_path, monkeypatch):
    where = tmp_path / "Themes"
    where.mkdir()
    monkeypatch.setattr(themes, "folder", lambda: where)
    return where


def pack(folder, name, manifest, files=("x-light.png", "x-dark.png")):
    d = folder / name
    d.mkdir()
    (d / "theme.json").write_text(json.dumps(manifest) if isinstance(manifest, dict) else manifest,
                                  encoding="utf-8")
    for f in files:
        (d / f).write_bytes(b"\x89PNG" + f.encode())
    return d


def test_the_shipped_pack_has_summer_and_winter():
    found = {t.slug: t for t in themes.catalog()}
    assert {"summer", "winter"} <= set(found)
    for t in found.values():
        assert t.wallpaper("light").is_file() and t.wallpaper("dark").is_file()
        assert len(t.palette) == len(themes.PALETTE_KEYS)


def test_a_manifest_is_read_defensively(folder):
    pack(folder, "Ok", {"theme_name": "Spring Rain", "wallpapers": {"light": "x-light.png",
                                                                 "dark": "../../evil.png"},
                        "ui_style": {"palette": {"text_primary": "#FFFFFF", "panel_glow": "red",
                                                 "unknown": "#000000"}}})
    pack(folder, "Broken", "{not json")
    pack(folder, "Empty", "[]")
    (folder / "NoManifest").mkdir()
    found = themes.catalog()
    assert [t.slug for t in found] == ["spring-rain"]
    t = found[0]
    assert t.wallpapers == {"light": "x-light.png"}          # nothing outside its folder
    assert t.palette == {"text_primary": "#FFFFFF"}           # only real colours it knows


def test_theme_wallpapers_resolve_and_copy(folder, tmp_path):
    pack(folder, "Winter", {"theme_name": "Winter",
                            "wallpapers": {"light": "x-light.png", "dark": "x-dark.png"}})
    ref = themes.find("winter").ref("dark")
    assert ref == "theme:winter:dark" and wallpapers.label(ref) == "winter"
    assert wallpapers.source(ref).name == "x-dark.png"
    copy = wallpapers.resolve(ref, tmp_path / "data")
    assert copy.endswith("theme-winter-dark.png") and wallpapers.is_installed_copy(copy, tmp_path / "data")
    assert wallpapers.resolve("theme:gone:dark", tmp_path / "data") == ""
