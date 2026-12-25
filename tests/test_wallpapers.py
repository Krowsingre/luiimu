"""luiimu's own wallpapers folder and finding your pictures. No Qt, no Windows calls."""
from pathlib import Path

import pytest

from luiimu import wallpapers

pytestmark = pytest.mark.unit


@pytest.fixture
def folder(tmp_path, monkeypatch):
    where = tmp_path / "Wallpapers"
    where.mkdir()
    monkeypatch.setattr(wallpapers, "folder", lambda: where)
    monkeypatch.setattr(wallpapers, "_index_cache", None)
    return where


def add(folder, *names):
    for name in names:
        (folder / name).write_bytes(b"\xff\xd8" + name.encode())


def test_pairs_and_singles_are_found_in_the_folder(folder):
    add(folder, "Frost-Lake-Dark.jpg", "frost-lake-light.png", "definition-light.jpg",
        "definition-dark.jpg", "aurora.jpg", "lonely-light.jpg", "notes.txt")
    entries = wallpapers.catalog()
    assert [e.key for e in entries] == ["definition", "frost-lake", "aurora", "lonely-light"]
    frost = entries[1]
    assert frost.label == "frost lake" and frost.refs == ["luiimu:frost-lake-light",
                                                          "luiimu:frost-lake-dark"]
    assert entries[2].single == "luiimu:aurora" and entries[3].single == "luiimu:lonely-light"
    assert wallpapers.source("luiimu:frost-lake-dark").name == "Frost-Lake-Dark.jpg"
    assert wallpapers.label("luiimu:frost-lake-dark") == "frost lake"
    assert wallpapers.label("luiimu:lonely-light") == "lonely light"
    assert wallpapers.pair_of("luiimu:frost-lake-light") is frost or \
        wallpapers.pair_of("luiimu:frost-lake-light").key == "frost-lake"
    assert wallpapers.pair_of("luiimu:aurora") is None


def test_new_pictures_show_up_without_a_restart(folder):
    import os
    import time
    add(folder, "a.jpg")
    assert [e.key for e in wallpapers.catalog()] == ["a"]
    add(folder, "b-light.jpg", "b-dark.jpg")
    later = time.time() + 5                      # make sure the folder's time changes
    os.utime(folder, (later, later))
    assert [e.key for e in wallpapers.catalog()] == ["a", "b"]


def test_the_shipped_folder_holds_the_four_pairs():
    keys = [e.key for e in wallpapers.catalog() if e.single is None]
    assert keys[:2] == ["definition", "frost-lake"]
    assert {"dusk", "eclipse"} <= set(keys)


def test_resolve_copies_a_luiimu_picture_once(folder, tmp_path):
    add(folder, "definition-light.jpg")
    data = tmp_path / "data"
    path = wallpapers.resolve("luiimu:definition-light", data)
    assert Path(path).read_bytes() == b"\xff\xd8definition-light.jpg"
    assert wallpapers.is_installed_copy(path, data)
    assert wallpapers.resolve("C:/mine.jpg", data) == "C:/mine.jpg"
    assert wallpapers.resolve("luiimu:gone-dark", data) == ""


def test_find_pictures_is_breadth_first_and_bounded(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("x")
    deep = tmp_path / "one" / "two"
    deep.mkdir(parents=True)
    (deep / "deep.PNG").write_bytes(b"x")
    (tmp_path / "one" / "mid.jpeg").write_bytes(b"x")
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "h.jpg").write_bytes(b"x")
    names = [Path(p).name for p in wallpapers.find_pictures([tmp_path, tmp_path])]
    assert names == ["a.jpg", "mid.jpeg", "deep.PNG"]                # no duplicates either
    assert [Path(p).name for p in wallpapers.find_pictures([tmp_path], depth=1)] == \
        ["a.jpg", "mid.jpeg"]
    assert len(list(wallpapers.find_pictures([tmp_path], limit=2))) == 2


def test_search_matches_every_word():
    assert wallpapers.matches("C:/x/Frost Lake Dark.jpg", "lake dark")
    assert not wallpapers.matches("C:/x/Frost Lake Dark.jpg", "lake light")
    assert wallpapers.matches("C:/x/anything.png", "")
