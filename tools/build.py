"""Build dist\\luiimu safely. `build.bat` installs the dependencies and runs this.

Order:
 1. Test, stage by stage. Each mandatory stage must collect tests, run every one of
    them, and skip none.
 2. PyInstaller into a clean build\\stage (never straight into dist).
 3. Copy Wallpapers, Themes and Music from the repository, then the files already in
    dist\\luiimu's folders (pictures, themes and music you added there win). Every
    copied file is checked against a manifest of path, size and SHA-256. If a file
    from the current dist\\luiimu would be missing, the build stops.
 4. Run the packaged tests and the self-test in the stage.
 5. Deploy: dist\\luiimu -> dist\\luiimu.rollback, stage -> dist\\luiimu, then check
    the final folder again. Any failure puts the old dist\\luiimu back.
 6. On success, dist\\luiimu.rollback becomes dist\\luiimu.previous.
 7. The installer, dist\\installer\\luiimu-setup-<version>.exe, from the verified
    dist\\luiimu (tools\\installer.py). Skipped if Inno Setup 6 isn't installed, unless
    --installer is given (the release workflow does).

Nothing here deletes your content: an old build is only ever renamed, and the one
before it is kept as dist\\luiimu.previous.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ("Wallpapers", "Themes", "Music")
MANDATORY = ("unit", "controller", "qt")
APP = "luiimu"


class BuildError(Exception):
    pass


def say(text: str) -> None:
    print(text, flush=True)


# ---------------------------------------------------------------- manifests

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest(folder: Path) -> dict[str, dict]:
    """{relative/path: {"size", "sha256"}} for every file under folder."""
    out = {}
    if not folder.is_dir():
        return out
    for f in sorted(folder.rglob("*")):
        if f.is_file():
            out[f.relative_to(folder).as_posix()] = {"size": f.stat().st_size,
                                                     "sha256": sha256(f)}
    return out


def check_manifest(folder: Path, expected: dict[str, dict], what: str) -> None:
    """Every expected file is in folder with the same size and hash."""
    actual = manifest(folder)
    missing = [p for p in expected if p not in actual]
    changed = [p for p in expected if p in actual and actual[p] != expected[p]]
    if missing or changed:
        raise BuildError(f"{what}: {len(missing)} missing, {len(changed)} different "
                         f"({', '.join((missing + changed)[:5])})")


# ---------------------------------------------------------------- content

def assemble(app_dir: Path, repo: Path, previous: Path | None) -> dict[str, dict]:
    """Copy the content folders into app_dir: the repository's first, then the current
    build's (yours win). Returns the manifest every later step must match."""
    expected: dict[str, dict] = {}
    for name in CONTENT:
        target = app_dir / name
        target.mkdir(parents=True, exist_ok=True)
        sources = [repo / name] + ([previous / name] if previous else [])
        for src in sources:
            if not src.is_dir():
                continue
            for f in sorted(src.rglob("*")):
                if not f.is_file():
                    continue
                rel = f.relative_to(src)
                dest = target / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
                expected[f"{name}/{rel.as_posix()}"] = {"size": f.stat().st_size,
                                                        "sha256": sha256(f)}
    check_manifest(app_dir, expected, "copied content")
    if previous is not None and (previous / "Logs").is_dir():
        shutil.copytree(previous / "Logs", app_dir / "Logs", dirs_exist_ok=True)   # best effort
    if previous is not None:
        for name in CONTENT:
            # Nothing that is in the current build may go missing from the new one.
            before = {f"{name}/{k}": v for k, v in manifest(previous / name).items()}
            check_manifest(app_dir, before, f"your files in {previous / name}")
    return expected


# ---------------------------------------------------------------- deploy

def deploy(stage_app: Path, dist_app: Path, expected: dict[str, dict], verify) -> None:
    """Swap the verified stage in for dist_app, or put the old one back.

    verify(folder) -> None raises BuildError if the deployed build is not right.
    """
    dist = dist_app.parent
    rollback = dist / f"{dist_app.name}.rollback"
    previous = dist / f"{dist_app.name}.previous"
    if rollback.exists():
        raise BuildError(f"{rollback} exists from an earlier failed build; check it, then "
                         "remove or rename it")
    had_old = dist_app.exists()
    if had_old:
        try:
            dist_app.rename(rollback)
        except OSError as exc:
            raise BuildError(f"Couldn't move {dist_app} aside ({exc}). Exit luiimu from its "
                             "tray and build again.") from exc
    try:
        shutil.move(str(stage_app), str(dist_app))
        check_manifest(dist_app, expected, "deployed content")
        verify(dist_app)
    except Exception as exc:
        say(f"Deploy failed ({exc}); putting the previous build back")
        _roll_back(dist_app, rollback, had_old)
        raise BuildError(f"deploy failed and was rolled back: {exc}") from exc
    if had_old:
        if previous.exists():
            shutil.rmtree(previous)
        rollback.rename(previous)


def _roll_back(dist_app: Path, rollback: Path, had_old: bool) -> None:
    if dist_app.exists():
        shutil.rmtree(dist_app)
    if had_old:
        rollback.rename(dist_app)
        if not dist_app.is_dir():
            raise BuildError(f"ROLLBACK FAILED: the previous build is still at {rollback}")
        say(f"Rolled back: {dist_app} is the previous build again")


# ---------------------------------------------------------------- tests

@dataclass
class StageResult:
    stage: str
    collected: int
    tests: int
    failures: int
    errors: int
    skipped: int

    @property
    def passed(self) -> int:
        return self.tests - self.failures - self.errors - self.skipped

    def problems(self) -> list[str]:
        out = []
        if self.collected == 0:
            out.append("collected no tests")
        if self.tests != self.collected:
            out.append(f"ran {self.tests} of {self.collected} collected")
        if self.failures or self.errors:
            out.append(f"{self.failures} failed, {self.errors} errors")
        if self.skipped:
            out.append(f"{self.skipped} skipped")
        return out


def parse_junit(path: Path) -> tuple[int, int, int, int]:
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    total = [0, 0, 0, 0]
    for s in suites:
        for i, key in enumerate(("tests", "failures", "errors", "skipped")):
            total[i] += int(s.get(key, 0))
    return tuple(total)


def run_stage(stage: str, reports: Path, env: dict | None = None) -> StageResult:
    reports.mkdir(parents=True, exist_ok=True)
    full_env = dict(os.environ, **(env or {}))
    listing = subprocess.run([sys.executable, "-m", "pytest", "-m", stage, "--collect-only",
                              "-q", "tests"], cwd=ROOT, env=full_env, capture_output=True,
                             text=True)
    if listing.returncode not in (0, 5):          # 5: nothing collected
        say(listing.stdout + listing.stderr)
        raise BuildError(f"collecting the {stage} tests failed")
    collected = sum(1 for line in listing.stdout.splitlines() if "::" in line)
    xml = reports / f"{stage}.xml"
    subprocess.run([sys.executable, "-m", "pytest", "-m", stage, "-q", "-p", "no:cacheprovider",
                    f"--junitxml={xml}", "tests"], cwd=ROOT, env=full_env)
    tests, failures, errors, skipped = parse_junit(xml) if xml.exists() else (0, 0, 0, 0)
    return StageResult(stage, collected, tests, failures, errors, skipped)


def check_stage(result: StageResult) -> None:
    say(f"  {result.stage:<10} collected {result.collected}, passed {result.passed}, "
        f"failed {result.failures + result.errors}, skipped {result.skipped}")
    problems = result.problems()
    if problems:
        raise BuildError(f"{result.stage} tests: " + "; ".join(problems))


# ---------------------------------------------------------------- self-test

def self_test(exe: Path, report: Path) -> None:
    if report.exists():
        report.unlink()
    result = subprocess.run([str(exe), "--self-test", "--report", str(report)], timeout=180)
    try:
        out = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BuildError(f"self-test wrote no readable report ({exc})") from exc
    bad = [c["name"] for c in out.get("checks", []) if not c.get("ok")]
    count = len(out.get("checks", []))
    if result.returncode != 0 or not out.get("ok") or bad or count != out.get("expected_count"):
        raise BuildError(f"self-test failed: exit {result.returncode}, failing {bad}, "
                         f"{count} of {out.get('expected_count')} checks ran")
    say(f"  self-test: {count} checks passed ({exe})")


# ---------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    need_installer = "--installer" in argv
    build = ROOT / "build"
    stage = build / "stage"
    dist_app = ROOT / "dist" / APP
    reports = build / "reports"
    try:
        say("Tests")
        for name in MANDATORY:
            check_stage(run_stage(name, reports))

        say("PyInstaller (into build\\stage)")
        if stage.exists():
            shutil.rmtree(stage)
        cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
               "--windowed", "--name", APP, "--icon", str(ROOT / "assets" / "icon.ico"),
               "--add-data", f"{ROOT / 'assets'}{os.pathsep}assets",
               "--collect-submodules", "winrt", "--distpath", str(stage),
               "--workpath", str(build / "work"), "--specpath", str(build), str(ROOT / "run.py")]
        if subprocess.run(cmd, cwd=ROOT).returncode != 0:
            raise BuildError("PyInstaller failed")
        stage_app = stage / APP
        exe = stage_app / f"{APP}.exe"

        say("Content (Wallpapers, Themes, Music)")
        expected = assemble(stage_app, ROOT, dist_app if dist_app.is_dir() else None)
        say(f"  {len(expected)} files copied and checked")

        say("Packaged tests")
        check_stage(run_stage("packaged", reports, {"LUIIMU_PACKAGED_EXE": str(exe)}))
        self_test(exe, reports / "self-test.json")

        say("Deploy")
        deploy(stage_app, dist_app, expected,
               lambda folder: self_test(folder / f"{APP}.exe", reports / "self-test-final.json"))
    except BuildError as exc:
        say(f"\nBUILD FAILED: {exc}")
        say(f"dist\\{APP} is unchanged." if "ROLLBACK FAILED" not in str(exc) else "")
        return 1
    say(f"\nBuilt: dist\\{APP}\\{APP}.exe (the build before it is in dist\\{APP}.previous)")

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import installer
    say("\nInstaller")
    if installer.find_iscc() is None and not need_installer:
        say("  skipped: Inno Setup 6 isn't installed (https://jrsoftware.org/isinfo.php)")
        return 0
    try:
        setup = installer.build(dist_app, ROOT)
    except installer.InstallerError as exc:
        say(f"\nINSTALLER FAILED: {exc}\ndist\\{APP} was built and is fine.")
        return 1
    say(f"Installer: {setup.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
