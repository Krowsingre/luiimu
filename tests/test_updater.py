"""luiimu.updater: reading a GitHub release, verified downloads, installer arguments."""
import hashlib
import io
import json

import pytest

from luiimu import updater
from luiimu.core import load_settings, save_settings

pytestmark = pytest.mark.unit

SHA = "a" * 64


def release(version="9.0.0", digest=None, sidecar=True, **extra):
    name = f"luiimu-setup-{version}.exe"
    exe = {"name": name, "size": 1234,
           "browser_download_url": f"https://github.com/x/releases/download/v{version}/{name}"}
    if digest:
        exe["digest"] = digest
    assets = [exe]
    if sidecar:
        assets.append({"name": name + ".sha256",
                       "browser_download_url": f"https://github.com/x/{name}.sha256"})
    return {"tag_name": f"v{version}", "assets": assets, **extra}


def test_versions_compare_as_numbers():
    assert updater.parse_version("v2.10.0") == (2, 10, 0)
    assert updater.is_newer("2.10.0", "2.9.9") and not updater.is_newer("2.8.3", "2.8.3")
    assert updater.parse_version("2.9") is None and not updater.is_newer("junk", "1.0.0")


def test_release_with_a_checksum_file_gives_an_update():
    u = updater.release_update(release(), lambda url: f"{SHA}  luiimu-setup-9.0.0.exe\n")
    assert (u.version, u.sha256, u.size) == ("9.0.0", SHA, 1234)
    assert u.url.endswith("luiimu-setup-9.0.0.exe")


def test_github_digest_alone_is_enough_and_must_agree_with_the_file():
    u = updater.release_update(release(digest="sha256:" + SHA, sidecar=False), None)
    assert u.sha256 == SHA
    with pytest.raises(updater.UpdateError):
        updater.release_update(release(digest="sha256:" + SHA), lambda url: "b" * 64)


@pytest.mark.parametrize("bad", [
    {"draft": True}, {"prerelease": True}, {"tag_name": "nightly"}, {"assets": []}])
def test_unusable_releases_offer_nothing(bad):
    assert updater.release_update(dict(release(), **bad), lambda url: SHA) is None


def test_release_without_any_checksum_offers_nothing():
    assert updater.release_update(release(sidecar=False), None) is None


def test_check_reports_only_newer_releases_and_wraps_network_errors():
    newer = updater.check("2.8.3", lambda url: release("2.9.0"), lambda url: SHA)
    assert newer.version == "2.9.0"
    assert updater.check("2.9.0", lambda url: release("2.9.0"), lambda url: SHA) is None

    def offline(url):
        raise OSError("no network")
    with pytest.raises(updater.UpdateError):
        updater.check("2.8.3", offline)


class Body(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def test_download_is_verified_and_reused(tmp_path):
    data = b"installer bytes" * 1000
    u = updater.Update("9.0.0", "https://x/setup.exe", hashlib.sha256(data).hexdigest(), len(data))
    calls, seen = [], []
    opener = lambda url, accept: calls.append(url) or Body(data)   # noqa: E731
    path = updater.download(u, seen.append, tmp_path, opener)
    assert path.read_bytes() == data and seen[-1] == 1.0
    assert updater.download(u, None, tmp_path, opener) == path and len(calls) == 1


def test_a_download_that_does_not_match_is_thrown_away(tmp_path):
    u = updater.Update("9.0.0", "https://x/setup.exe", SHA, 10)
    with pytest.raises(updater.UpdateError):
        updater.download(u, None, tmp_path, lambda url, accept: Body(b"tampered"))
    assert list(tmp_path.iterdir()) == []


def test_installed_copies_update_silently_and_start_again():
    args = updater.installer_args(True)
    assert "/VERYSILENT" in args and "/RELAUNCH=1" in args
    assert updater.installer_args(False) == []


def test_install_starts_the_installer_detached(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    started = []
    updater.install(tmp_path / "setup.exe", installed=True,
                    popen=lambda args, **kw: started.append(args))
    assert started[0][0].endswith("setup.exe") and "/VERYSILENT" in started[0]


def test_saved_update_round_trips_and_bad_ones_are_dropped(tmp_path):
    path = tmp_path / "settings.json"
    s = load_settings(path)
    assert s.update_on_launch is True and s.update_available is None
    good = updater.Update("9.0.0", "https://x/setup.exe", SHA, 5).as_dict()
    s.update_available, s.update_on_launch = good, False
    save_settings(s, path)
    again = load_settings(path)
    assert again.update_available == good and again.update_on_launch is False
    raw = json.loads(path.read_text())
    raw["update_available"] = dict(good, url="http://insecure/setup.exe")
    path.write_text(json.dumps(raw))
    assert load_settings(path).update_available is None
