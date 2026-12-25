"""Lets plain `pytest` find the luiimu package, keeps Qt tests off-screen, and makes
sure every test belongs to exactly one stage.

Stages (pytest -m <stage>):
    unit        pure logic, any OS
    controller  the app controller with luiimu.fakes, any OS (Windows included)
    qt          widgets, off-screen, any OS
    win         real Windows calls; only with LUIIMU_INTEGRATION=1 on Windows
    packaged    the built exe; only with LUIIMU_PACKAGED_EXE=<path to luiimu.exe>
"""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

STAGES = ("unit", "controller", "qt", "win", "packaged")


def pytest_configure(config):
    for stage in STAGES:
        config.addinivalue_line("markers", f"{stage}: luiimu test stage")


def pytest_collection_modifyitems(config, items):
    wrong = []
    for item in items:
        marks = [m for m in STAGES if item.get_closest_marker(m)]
        if len(marks) != 1:
            wrong.append(f"{item.nodeid} has stages {marks or 'none'}")
    if wrong:
        raise pytest.UsageError("Every test needs exactly one stage marker "
                                f"({', '.join(STAGES)}):\n  " + "\n  ".join(wrong))
