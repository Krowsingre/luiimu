"""Start luiimu from source (`py run.py`) and the PyInstaller entry point."""
import sys

from luiimu.app import main

if __name__ == "__main__":
    sys.exit(main(sys.argv))
