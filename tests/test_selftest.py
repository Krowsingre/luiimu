"""--self-test: runs every check in isolation and reports each one."""
import json
import os

import pytest

pytest.importorskip("PySide6")
from luiimu import app as luiimu_app, selftest  # noqa: E402

pytestmark = pytest.mark.qt


def test_self_test_reports_every_check_and_touches_nothing(tmp_path, monkeypatch):
    real = tmp_path / "real-appdata"
    monkeypatch.setenv("LOCALAPPDATA", str(real))
    report = tmp_path / "report.json"
    assert luiimu_app.main(["luiimu", "--self-test", "--report", str(report)]) == 0
    out = json.loads(report.read_text())
    assert out["ok"] and out["expected_count"] == len(selftest.CHECKS) == len(out["checks"])
    assert all(c["ok"] for c in out["checks"]), out
    assert os.environ["LOCALAPPDATA"] == str(real)      # put back
    assert not real.exists()                            # nothing written to the real place


def test_a_failing_check_fails_the_report(tmp_path, monkeypatch):
    def broken(tmp):
        raise AssertionError("no icon")
    monkeypatch.setattr(selftest, "CHECKS", selftest.CHECKS[:1] + (("broken", broken),))
    report = tmp_path / "report.json"
    assert selftest.run(str(report)) == 1
    out = json.loads(report.read_text())
    assert not out["ok"] and out["checks"][-1]["detail"] == "AssertionError: no icon"
