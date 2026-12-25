"""tools/installer.py: what goes into the installer, and the script's safety rules."""
import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

TOOLS = Path(__file__).resolve().parent.parent / "tools"
_spec = importlib.util.spec_from_file_location("luiimu_installer", TOOLS / "installer.py")
installer = importlib.util.module_from_spec(_spec)
sys.modules["luiimu_installer"] = installer
_spec.loader.exec_module(installer)


def tree(root: Path, files: dict[str, bytes]) -> Path:
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


def test_installer_holds_the_program_and_only_the_repository_content(tmp_path):
    repo = tree(tmp_path / "repo", {"Wallpapers/a-light.jpg": b"a", "Themes/T/theme.json": b"{}",
                                    "Music/README.txt": b"readme"})
    app = tree(tmp_path / "dist" / "luiimu", {
        "luiimu.exe": b"exe", "_internal/base.dll": b"dll",
        "Wallpapers/a-light.jpg": b"a", "Wallpapers/my-cat.jpg": b"private",
        "Music/Night/night-1.ogg": b"my song", "Logs/luiimu.log": b"log", "crash.log": b"x"})
    programs, contents = installer.stage(app, repo, tmp_path / "out")
    out = tmp_path / "out"
    assert (programs, contents) == (2, 3)
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()) == [
        "app/_internal/base.dll", "app/luiimu.exe", "content/Music/README.txt",
        "content/Themes/T/theme.json", "content/Wallpapers/a-light.jpg"]


def test_staging_needs_a_built_exe(tmp_path):
    with pytest.raises(installer.InstallerError):
        installer.stage(tmp_path, tmp_path, tmp_path / "out")


def test_version_comes_from_core():
    from luiimu.core import APP_VERSION
    assert installer.app_version() == APP_VERSION


def test_script_never_overwrites_or_uninstalls_content():
    iss = (TOOLS / "installer.iss").read_text(encoding="utf-8")
    content = next(line for line in iss.splitlines() if line.startswith('Source: "{#SourceDir}\\content'))
    assert "onlyifdoesntexist" in content and "uninsneveruninstall" in content
    deletes = [line for line in iss.splitlines() if line.startswith("Type: filesandordirs")]
    assert deletes == ['Type: filesandordirs; Name: "{app}\\_internal"']
    assert "PrivilegesRequired=lowest" in iss and "{param:RELAUNCH|0}" in iss
