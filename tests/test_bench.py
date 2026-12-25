"""The benchmark's timing maths, on a synthetic screen recording (needs numpy)."""
import pytest

np = pytest.importorskip("numpy")
from luiimu.bench import COLS, ROWS, analyse, detect_start  # noqa: E402

pytestmark = pytest.mark.unit


def recording(switch_at: dict, fps=30, t0=10.0, length=5.0):
    """Cells start bright and fade dark over 100 ms beginning at their own time."""
    times = np.arange(t0 - 1.0, t0 + length, 1 / fps)
    grids = np.full((len(times), ROWS, COLS), 200.0)
    for (r, c), at in switch_at.items():
        p = np.clip((times - (t0 + at)) / 0.1, 0, 1)
        grids[:, r, c] = 200 - 160 * p
    return times, grids


def test_staggered_switch_is_timed_per_surface():
    cells = {(ROWS - 1, c): 0.050 for c in range(COLS)}            # taskbar at 50 ms
    cells.update({(5, c): 0.900 for c in range(10, 30)})          # a window at 900 ms
    times, grids = recording(cells)
    t = analyse(times, grids, 10.0, np.zeros((ROWS, COLS), bool))
    assert t.cells == COLS + 20
    assert 80 <= t.first_ms <= 140          # taskbar halfway ~100 ms
    assert 980 <= t.last_ms <= 1060         # window settled ~1000 ms
    assert t.last_region.startswith("top")


def test_excluded_cells_and_tiny_changes_are_ignored():
    cells = {(ROWS - 1, c): 0.05 for c in range(COLS)}
    cells.update({(5, c): 2.0 for c in range(10, 30)})
    times, grids = recording(cells)
    exclude = np.zeros((ROWS, COLS), bool)
    exclude[5, :] = True
    t = analyse(times, grids, 10.0, exclude)
    assert t.last_ms < 300
    assert analyse(*recording({(0, 0): 0.1}), 10.0, exclude) is None   # too few cells


def test_detect_start_ignores_small_changes():
    cells = {(0, c): 0.2 for c in range(4)}                         # a focus change
    cells.update({(ROWS - 1, c): 1.5 for c in range(COLS)})          # the real switch
    times, grids = recording(cells)
    start = detect_start(times, grids, np.zeros((ROWS, COLS), bool), after=9.5)
    assert 11.45 <= start <= 11.6


def test_settings_style_baseline_counts_from_first_change():
    # Taskbar changes early and quietly; the big jump comes later. With a baseline from
    # before the user acted, the early change still counts.
    cells = {(ROWS - 1, c): 0.2 for c in range(8)}
    cells.update({(5, c): 1.2 for c in range(COLS)})
    times, grids = recording(cells)
    t = analyse(times, grids, 10.0 + 1.2 - 1.0, np.zeros((ROWS, COLS), bool),
                base_window=(9.0, 9.5))
    assert t.cells == 8 + COLS
    assert 980 <= t.last_ms - t.first_ms <= 1100


def test_heatmap_picture(tmp_path):
    pytest.importorskip("mss")
    from luiimu.bench import Trial, save_heatmaps
    grid = np.full((ROWS, COLS), np.nan)
    grid[-1, :] = 100.0
    grid[5, 10:30] = 2900.0
    trial = Trial("classic", "dark", 1, cell_ms=grid)
    shot = np.full((108, 192, 3), 128, np.uint8)
    assert save_heatmaps([trial], shot, tmp_path, "x") == 1
    assert (tmp_path / "bench-x-classic-dark.png").stat().st_size > 100


def test_partial_switch_is_flagged_and_never_best():
    from luiimu.bench import Trial, summarise
    trials = [Trial("classic", to, 1, 100, 700, 1300, 1300, 1200, 805, "middle left")
              for to in ("dark", "light")]
    trials += [Trial("quiet", to, 1, 100, 600, 650, 650, 550, 455, "middle centre")
               for to in ("dark", "light")]
    table, best = summarise(trials)
    assert best == "classic"
    assert "only 455 of 805" in table
