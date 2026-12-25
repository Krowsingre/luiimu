"""The built exe. tools/build.py runs these with LUIIMU_PACKAGED_EXE set; elsewhere they
are skipped (and the build fails if they are skipped while it runs them)."""
import json
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.packaged

EXE = os.environ.get("LUIIMU_PACKAGED_EXE")
needs_exe = pytest.mark.skipif(not EXE, reason="set LUIIMU_PACKAGED_EXE to the built exe")


@needs_exe
def test_packaged_self_test_runs_every_check(tmp_path):
    report = tmp_path / "report.json"
    result = subprocess.run([EXE, "--self-test", "--report", str(report)], timeout=120)
    out = json.loads(report.read_text(encoding="utf-8"))
    assert result.returncode == 0, out
    assert out["ok"] and len(out["checks"]) == out["expected_count"] > 0
    assert all(c["ok"] for c in out["checks"]), out


@needs_exe
def test_packaged_build_has_its_folders():
    root = Path(EXE).parent
    for name in ("Wallpapers", "Themes", "Music"):
        assert (root / name).is_dir(), name
