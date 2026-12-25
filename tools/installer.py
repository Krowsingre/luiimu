"""Build dist\\installer\\luiimu-setup-<version>.exe from a verified dist\\luiimu.

    py tools\\installer.py            (build.py runs this after a successful deploy)

Needs Inno Setup 6 (https://jrsoftware.org/isinfo.php). The installer holds:
 - app\\: the program from dist\\luiimu, without Wallpapers, Themes, Music and Logs, so
   nothing you added to your own build ever goes into an installer;
 - content\\: the repository's Wallpapers, Themes and Music, checked by SHA-256.
Next to it goes luiimu-setup-<version>.exe.sha256, which luiimu's updater checks.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ("Wallpapers", "Themes", "Music")
LEFT_OUT = CONTENT + ("Logs",)          # never copied from a build into an installer


class InstallerError(Exception):
    pass


def app_version(root: Path = ROOT) -> str:
    text = (root / "luiimu" / "core.py").read_text(encoding="utf-8")
    m = re.search(r'^APP_VERSION = "(\d+\.\d+\.\d+)"$', text, re.M)
    if not m:
        raise InstallerError("APP_VERSION not found in luiimu/core.py")
    return m.group(1)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _files(folder: Path) -> dict[str, str]:
    return {f.relative_to(folder).as_posix(): sha256(f)
            for f in sorted(folder.rglob("*")) if f.is_file()}


def stage(app: Path, repo: Path, out: Path) -> tuple[int, int]:
    """Fill out\\app and out\\content. Returns (program files, content files)."""
    if not (app / "luiimu.exe").is_file():
        raise InstallerError(f"{app} has no luiimu.exe; build it first")
    if out.exists():
        shutil.rmtree(out)
    (out / "app").mkdir(parents=True)
    (out / "content").mkdir(parents=True)
    for item in app.iterdir():
        if item.name in LEFT_OUT or item.suffix == ".log":
            continue
        dest = out / "app" / item.name
        if item.is_dir():
            shutil.copytree(item, dest)
        else:
            shutil.copy2(item, dest)
    for name in CONTENT:
        if (repo / name).is_dir():
            shutil.copytree(repo / name, out / "content" / name)
    program = {k: v for k, v in _files(app).items() if k.split("/")[0] not in LEFT_OUT
               and not k.endswith(".log")}
    content = {}
    for name in CONTENT:
        content.update({f"{name}/{k}": v for k, v in _files(repo / name).items()})
    for what, expected, folder in (("program", program, out / "app"),
                                   ("content", content, out / "content")):
        actual = _files(folder)
        if actual != expected:
            diff = sorted(set(actual.items()) ^ set(expected.items()))
            raise InstallerError(f"installer {what} files differ: {diff[:5]}")
    return len(program), len(content)


def find_iscc() -> Path | None:
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return Path(found)
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if not base:
            continue
        for sub in ("Inno Setup 6", r"Programs\Inno Setup 6"):
            p = Path(base) / sub / "ISCC.exe"
            if p.is_file():
                return p
    return None


def build(app: Path, repo: Path = ROOT, out_dir: Path | None = None,
          work: Path | None = None) -> Path:
    """The installer's path. Raises InstallerError."""
    iscc = find_iscc()
    if iscc is None:
        raise InstallerError("Inno Setup 6 isn't installed (https://jrsoftware.org/isinfo.php)")
    version = app_version(repo)
    out_dir = out_dir or repo / "dist" / "installer"
    work = work or repo / "build" / "installer"
    programs, contents = stage(app, repo, work)
    print(f"  installer: {programs} program files, {contents} content files", flush=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    setup = out_dir / f"luiimu-setup-{version}.exe"
    for old in (setup, setup.with_name(setup.name + ".sha256")):
        if old.exists():
            old.unlink()
    cmd = [str(iscc), "/Q", f"/DAppVersion={version}", f"/DSourceDir={work}",
           f"/DOutputDir={out_dir}", str(repo / "tools" / "installer.iss")]
    if subprocess.run(cmd, cwd=repo / "tools").returncode != 0 or not setup.is_file():
        raise InstallerError("Inno Setup failed")
    digest = sha256(setup)
    setup.with_name(setup.name + ".sha256").write_text(f"{digest}  {setup.name}\n",
                                                       encoding="ascii")
    print(f"  installer: {setup} ({setup.stat().st_size // 1024} KB, sha256 {digest})",
          flush=True)
    return setup


def main() -> int:
    try:
        build(ROOT / "dist" / "luiimu")
    except InstallerError as exc:
        print(f"INSTALLER FAILED: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
