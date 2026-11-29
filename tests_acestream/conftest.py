import importlib
import sys
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "plugin.video.zawardo-acestream"))
sys.path.insert(0, str(ROOT / "tests"))  # il finto Kodi è quello degli altri addon
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fake_kodi  # noqa: E402

fake_kodi.install()

ID1, ID2, ID3, ID4 = ("a" * 39 + "1", "b" * 39 + "2", "c" * 39 + "3", "d" * 39 + "4")


@pytest.fixture
def addon(monkeypatch, tmp_path):
    """main.py come lo avvia Kodi (handle 5), col finto Kodi azzerato e la cartella dati in tmp_path."""
    fake_kodi.reset()
    fake_kodi.info.update({"id": "plugin.video.zawardo-acestream", "version": "0.1.0",
                           "profile": str(tmp_path / "addon_data") + "/"})
    monkeypatch.setattr(sys, "argv", ["plugin://plugin.video.zawardo-acestream/", "5", ""])

    def no_network(*args, **kwargs):
        raise OSError("niente rete nei test")

    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    import main
    return importlib.reload(main)


def resolved():
    """(riuscito, ListItem) dell'ultima setResolvedUrl."""
    calls = [c for c in fake_kodi.calls if c[0] == "setResolvedUrl"]
    return (calls[-1][1][1], calls[-1][1][2]) if calls else None


def listed():
    """Le voci mostrate dall'ultima addDirectoryItems: (url, ListItem, cartella)."""
    calls = [c for c in fake_kodi.calls if c[0] == "addDirectoryItems"]
    return calls[-1][1][1] if calls else []
