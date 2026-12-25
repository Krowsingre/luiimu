"""tools/build.py: content manifests and deploy with rollback, on a temporary folder."""
import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_spec = importlib.util.spec_from_file_location(
    "luiimu_build", Path(__file__).resolve().parent.parent / "tools" / "build.py")
build = importlib.util.module_from_spec(_spec)
sys.modules["luiimu_build"] = build
_spec.loader.exec_module(build)


def tree(root: Path, files: dict[str, bytes]) -> Path:
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


def ok(folder):
    return None


@pytest.fixture
def layout(tmp_path):
    repo = tree(tmp_path / "repo", {"Wallpapers/a-light.jpg": b"a", "Themes/T/theme.json": b"{}",
                                    "Music/README.txt": b"readme"})
    dist = tree(tmp_path / "dist" / "luiimu", {
        "luiimu.exe": b"old exe", "Wallpapers/mine.jpg": b"mine",
        "Music/Night/night-1.ogg": b"my song", "Music/README.txt": b"edited readme",
        "Logs/luiimu.log": b"log"})
    stage = tree(tmp_path / "stage" / "luiimu", {"luiimu.exe": b"new exe"})
    return repo, dist, stage


def test_content_from_the_repo_and_your_files_both_arrive(layout):
    repo, dist, stage = layout
    expected = build.assemble(stage, repo, dist)
    assert (stage / "Music/Night/night-1.ogg").read_bytes() == b"my song"
    assert (stage / "Music/README.txt").read_bytes() == b"edited readme"   # yours win
    assert (stage / "Wallpapers/a-light.jpg").is_file()
    assert (stage / "Logs/luiimu.log").is_file()
    assert "Music/Night/night-1.ogg" in expected


def test_a_file_that_would_go_missing_stops_the_build(layout, monkeypatch):
    repo, dist, stage = layout
    real_copy = build.shutil.copy2

    def lose_song(src, dest):
        if Path(src).name == "night-1.ogg":
            return                                     # the copy silently didn't happen
        real_copy(src, dest)
    monkeypatch.setattr(build.shutil, "copy2", lose_song)
    with pytest.raises(build.BuildError, match="missing"):
        build.assemble(stage, repo, dist)


def test_same_count_and_size_but_different_content_is_caught(tmp_path):
    folder = tree(tmp_path / "f", {"a": b"12", "b": b"34"})
    expected = build.manifest(folder)
    (folder / "a").write_bytes(b"99")                  # same size, other bytes
    with pytest.raises(build.BuildError, match="different"):
        build.check_manifest(folder, expected, "x")


def test_deploy_swaps_and_keeps_the_previous(layout):
    repo, dist, stage = layout
    expected = build.assemble(stage, repo, dist)
    build.deploy(stage, dist, expected, ok)
    assert (dist / "luiimu.exe").read_bytes() == b"new exe"
    previous = dist.parent / "luiimu.previous"
    assert (previous / "Music/Night/night-1.ogg").read_bytes() == b"my song"
    assert not (dist.parent / "luiimu.rollback").exists()


def test_a_failed_check_after_the_swap_rolls_back(layout):
    repo, dist, stage = layout
    expected = build.assemble(stage, repo, dist)

    def bad(folder):
        raise build.BuildError("self-test failed")
    with pytest.raises(build.BuildError, match="rolled back"):
        build.deploy(stage, dist, expected, bad)
    assert (dist / "luiimu.exe").read_bytes() == b"old exe"
    assert (dist / "Music/Night/night-1.ogg").read_bytes() == b"my song"
    assert not (dist.parent / "luiimu.rollback").exists()


def test_a_failed_move_rolls_back(layout, monkeypatch):
    repo, dist, stage = layout
    expected = build.assemble(stage, repo, dist)

    def half_move(src, dst):
        Path(dst).mkdir()
        (Path(dst) / "partial").write_bytes(b"x")
        raise OSError("disk full")
    monkeypatch.setattr(build.shutil, "move", half_move)
    with pytest.raises(build.BuildError):
        build.deploy(stage, dist, expected, ok)
    assert (dist / "luiimu.exe").read_bytes() == b"old exe"
    assert not (dist / "partial").exists()


def test_a_locked_build_is_left_alone(layout, monkeypatch):
    repo, dist, stage = layout
    expected = build.assemble(stage, repo, dist)
    real_rename = Path.rename

    def locked(self, target):
        if self == dist:
            raise PermissionError("in use")
        return real_rename(self, target)
    monkeypatch.setattr(Path, "rename", locked)
    with pytest.raises(build.BuildError, match="Exit luiimu"):
        build.deploy(stage, dist, expected, ok)
    assert (dist / "luiimu.exe").read_bytes() == b"old exe"


def test_a_leftover_rollback_folder_stops_the_deploy(layout):
    repo, dist, stage = layout
    (dist.parent / "luiimu.rollback").mkdir()
    with pytest.raises(build.BuildError, match="earlier failed build"):
        build.deploy(stage, dist, {}, ok)


def test_stage_results_need_every_test_run_and_none_skipped():
    assert build.StageResult("unit", 10, 10, 0, 0, 0).problems() == []
    assert build.StageResult("unit", 0, 0, 0, 0, 0).problems() == ["collected no tests",]
    assert "ran 9 of 10 collected" in build.StageResult("unit", 10, 9, 0, 0, 0).problems()
    assert "1 skipped" in build.StageResult("qt", 5, 5, 0, 0, 1).problems()


def test_junit_counts(tmp_path):
    xml = tmp_path / "r.xml"
    xml.write_text('<testsuites><testsuite tests="4" failures="1" errors="0" skipped="1">'
                   '</testsuite></testsuites>')
    assert build.parse_junit(xml) == (4, 1, 0, 1)


def test_unmarked_tests_fail_collection():
    import conftest

    class Item:
        def __init__(self, nodeid, marks):
            self.nodeid, self.marks = nodeid, marks

        def get_closest_marker(self, name):
            return name if name in self.marks else None
    conftest.pytest_collection_modifyitems(None, [Item("a", ["unit"])])        # fine
    for marks in ([], ["unit", "qt"]):
        with pytest.raises(pytest.UsageError, match="exactly one stage marker"):
            conftest.pytest_collection_modifyitems(None, [Item("b", marks)])


def test_perf_limits_are_total_and_per_release():
    spec = importlib.util.spec_from_file_location(
        "luiimu_perf", Path(__file__).resolve().parent.parent / "tools" / "perf.py")
    perf = importlib.util.module_from_spec(spec)
    sys.modules["luiimu_perf"] = perf
    spec.loader.exec_module(perf)
    base = {"idle_cpu_pp": 0.02, "memory_mb": 60, "startup_ms": 400, "build_mb": 90}
    fine = dict(base, memory_mb=64)
    assert perf.compare(base, fine) == []
    assert any("over 2.8.2" in p for p in perf.compare(base, dict(base, memory_mb=75)))
    # 8 MB used before; 2 MB left, so a release may add 1 MB
    prev = dict(base, memory_mb=68)
    assert any("in this release" in p for p in perf.compare(base, dict(base, memory_mb=69.5),
                                                            prev))
    assert perf.compare(base, dict(base, memory_mb=68.5), prev) == []
