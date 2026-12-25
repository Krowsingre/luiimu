"""Updates from the luiimu releases on GitHub. No Qt, so it can be tested anywhere.

The only network use in luiimu: `check()` asks GitHub for the latest release, and
`download()` fetches its installer. Every release carries `luiimu-setup-<version>.exe`
and `luiimu-setup-<version>.exe.sha256`; a download is used only if its SHA-256 matches.

`install()` starts the installer and returns at once: the caller quits so the
installer can replace the files. An installed copy (unins000.exe beside the exe)
updates silently and starts again by itself; any other copy runs the installer
normally, so you can see where it installs.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

from .core import APP_NAME, APP_VERSION, app_dir, data_dir

log = logging.getLogger(APP_NAME)

REPO = "krowsingre/luiimu"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
TIMEOUT_S = 20
USER_AGENT = f"{APP_NAME}-updater/{APP_VERSION}"
_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class UpdateError(Exception):
    pass


@dataclass(frozen=True)
class Update:
    version: str           # "2.9.0"
    url: str               # the installer (https)
    sha256: str            # lower-case hex
    size: int

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d) -> "Update | None":
        """An Update from settings.json, or None if anything in it is wrong."""
        try:
            u = cls(str(d["version"]), str(d["url"]), str(d["sha256"]).lower(), int(d["size"]))
        except (TypeError, KeyError, ValueError):
            return None
        ok = (parse_version(u.version) is not None and u.url.startswith("https://")
              and _SHA256.match(u.sha256) and u.size > 0)
        return u if ok else None


def parse_version(text: str) -> tuple[int, int, int] | None:
    m = _VERSION.match(str(text).strip())
    return tuple(int(g) for g in m.groups()) if m else None


def is_newer(version: str, than: str = APP_VERSION) -> bool:
    a, b = parse_version(version), parse_version(than)
    return a is not None and b is not None and a > b


def valid_saved(d) -> bool:
    """For core's settings rules: None or a well-formed saved update."""
    return d is None or Update.from_dict(d) is not None


# ---------------------------------------------------------------- network

def _get(url: str, accept: str = "application/json"):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    return urllib.request.urlopen(req, timeout=TIMEOUT_S)       # noqa: S310 (https only)


def _read_json(url: str):
    with _get(url, "application/vnd.github+json") as r:
        return json.loads(r.read(1 << 20).decode("utf-8"))


def _read_text(url: str) -> str:
    with _get(url, "application/octet-stream") as r:
        return r.read(4096).decode("utf-8", "replace")


def release_update(release: dict, read_text=_read_text) -> Update | None:
    """The Update a GitHub release offers, or None if it has no usable installer."""
    if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
        return None
    version = str(release.get("tag_name", "")).lstrip("v")
    if parse_version(version) is None:
        return None
    assets = {a.get("name"): a for a in release.get("assets") or [] if isinstance(a, dict)}
    name = f"luiimu-setup-{version}.exe"
    exe = assets.get(name)
    if not exe or not str(exe.get("browser_download_url", "")).startswith("https://"):
        return None
    sha = ""
    digest = str(exe.get("digest") or "")
    if digest.startswith("sha256:"):
        sha = digest[len("sha256:"):]
    side = assets.get(name + ".sha256")
    if side and str(side.get("browser_download_url", "")).startswith("https://"):
        text = read_text(side["browser_download_url"]).split()
        listed = text[0].lower() if text else ""
        if sha and listed != sha:
            raise UpdateError(f"{name}: the two published checksums differ")
        sha = listed
    sha = sha.lower()
    if not _SHA256.match(sha):
        return None
    return Update(version, exe["browser_download_url"], sha, int(exe.get("size") or 0) or 1)


def check(current: str = APP_VERSION, read_json=_read_json, read_text=_read_text) -> Update | None:
    """The latest release if it is newer than `current`, else None. Raises UpdateError
    when GitHub can't be reached or answers with something unexpected."""
    try:
        release = read_json(LATEST_URL)
        update = release_update(release, read_text)
    except UpdateError:
        raise
    except Exception as exc:          # network, TLS, JSON: all mean "couldn't check"
        raise UpdateError(f"couldn't reach GitHub ({exc})") from exc
    if update is None:
        log.info("Update check: the latest release has no installer")
        return None
    newer = is_newer(update.version, current)
    log.info("Update check: latest %s, running %s", update.version, current)
    return update if newer else None


def downloads_dir() -> Path:
    return data_dir() / "updates"


def download(update: Update, progress=None, folder: Path | None = None, opener=_get) -> Path:
    """The verified installer on disk. progress(fraction) is called as it arrives.
    A file already downloaded and verified is reused."""
    folder = folder or downloads_dir()
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / f"luiimu-setup-{update.version}.exe"
    if final.is_file() and _file_sha256(final) == update.sha256:
        return final
    for old in folder.glob("luiimu-setup-*"):                # earlier versions' leftovers
        try:
            old.unlink()
        except OSError:
            pass
    part = final.with_name(final.name + ".part")
    h = hashlib.sha256()
    got = 0
    try:
        with opener(update.url, "application/octet-stream") as r, open(part, "wb") as f:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress and update.size > 1:
                    progress(min(1.0, got / update.size))
    except Exception as exc:
        _remove(part)
        raise UpdateError(f"download failed ({exc})") from exc
    if h.hexdigest() != update.sha256:
        _remove(part)
        raise UpdateError("the download doesn't match its published SHA-256")
    part.replace(final)
    log.info("Update %s downloaded (%d bytes)", update.version, got)
    return final


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _remove(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- install

def is_installed() -> bool:
    """True for a copy the installer put there (it leaves its uninstaller beside the exe)."""
    return can_install() and (app_dir() / "unins000.exe").is_file()


def can_install() -> bool:
    """A packaged luiimu can run the installer. From source, "update now" opens the
    releases page instead."""
    return bool(getattr(sys, "frozen", False))


def installer_args(installed: bool) -> list[str]:
    if installed:
        # Inno Setup: no windows, close luiimu if it is still running, and start it again
        # afterwards (see tools/installer.iss, ShouldRelaunch).
        return ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                "/RELAUNCH=1", f"/LOG={data_dir() / 'Logs' / 'update-install.log'}"]
    return []


def install(setup: Path, installed: bool | None = None, popen=subprocess.Popen) -> None:
    """Start the installer, detached. The caller then quits."""
    installed = is_installed() if installed is None else installed
    (data_dir() / "Logs").mkdir(parents=True, exist_ok=True)
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    log.info("Starting the installer %s (%s)", setup, "silent" if installed else "interactive")
    popen([str(setup), *installer_args(installed)], creationflags=flags, close_fds=True)
