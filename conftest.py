"""Lets plain `pytest` find the luiimu package, and keeps Qt tests off-screen."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
