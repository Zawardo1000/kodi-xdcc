"""La pagina all'avvio (resources/lib/startpage.py): aperta dal servizio come prima cosa, solo con Kodi appena partito,
sulla sua finestra di partenza, una volta per sessione di Kodi."""
import datetime
import sys
import types

import pytest

import fake_kodi
from resources.lib import startpage

ADDON = "plugin://plugin.video.zawardo-acestream/"


class Kodi:
    """xbmc e xbmcvfs finti per run(): un orologio che avanza a ogni attesa, e le condizioni che diventano vere a un
    certo momento (Kodi che arriva alla sua finestra di partenza)."""

    def __init__(self, tmp_path, started_ago=20.0, window=10000, later=None):
        self.t, self.later, self.builtins = 0.0, dict(later or {}), []
        log = tmp_path / "kodi.log"
        start = datetime.datetime.now() - datetime.timedelta(seconds=started_ago)
        log.write_text("\ufeff" + start.strftime("%Y-%m-%d %H:%M:%S.%f")[:23] + " T:1 info <general>: ---\n",
                       encoding="utf-8")
        gui = tmp_path / "guisettings.xml"
        gui.write_text(f'<settings><setting id="lookandfeel.startupwindow">{window}</setting></settings>',
                       encoding="utf-8")
        paths = {"special://logpath/kodi.log": str(log), "special://profile/guisettings.xml": str(gui)}
        self.xbmcvfs = types.SimpleNamespace(translatePath=paths.get)
        self.xbmc = types.SimpleNamespace(getCondVisibility=self.condition, executebuiltin=self.builtins.append,
                                          Monitor=lambda: self, log=lambda text, level=0: None, LOGINFO=1)
        self.conditions = set()

    def condition(self, name):
        return name in self.conditions

    def waitForAbort(self, seconds):
        self.t += seconds
        for at, (add, remove) in list(self.later.items()):
            if self.t >= at:
                self.conditions |= set(add)
                self.conditions -= set(remove)
                del self.later[at]
        return False

    def run(self):
        self.ready = startpage.run(self.xbmc, sys.modules["xbmcaddon"], sys.modules["xbmcgui"], self.xbmcvfs,
                                   clock=lambda: self.t)
        return self.builtins


@pytest.fixture(autouse=True)
def clean():
    fake_kodi.reset()
    fake_kodi.settings.update({"avvio": "true", "avvio_pagina": "preferiti"})


def test_apre_la_pagina_quando_kodi_e_sulla_sua_finestra(tmp_path):
    kodi = Kodi(tmp_path, window=10040, later={2.0: (["Window.IsActive(10000)"], []),  # non è la sua finestra
                                               3.0: (["Window.IsActive(10040)"], [])})  # la pagina degli addon
    assert kodi.run() == [f"ActivateWindow(Videos,{ADDON}?azione=preferiti,return)"]
    assert 3.0 <= kodi.t < 3.2 and fake_kodi.window[startpage.DONE] == "1" and kodi.ready is True
    again = Kodi(tmp_path, later={0.0: (["Window.IsActive(10000)"], [])})  # il servizio riparte (aggiornamento)
    again.conditions.add("Window.IsActive(10000)")
    assert again.run() == []


@pytest.mark.parametrize("setting, url", [("menu", ADDON), ("livetv", ADDON + "?azione=livetv"),
                                          ("boh", ADDON + "?azione=cronologia")])
def test_pagine(tmp_path, setting, url):
    fake_kodi.settings["avvio_pagina"] = setting
    kodi = Kodi(tmp_path)
    kodi.conditions.add("Window.IsActive(10000)")
    assert kodi.run() == [f"ActivateWindow(Videos,{url},return)"]


@pytest.mark.parametrize("case", ["spenta", "kodi_vecchio", "senza_log", "video", "dialogo"])
def test_no(tmp_path, case):
    if case == "spenta":
        fake_kodi.settings["avvio"] = "false"
    kodi = Kodi(tmp_path, started_ago=600 if case == "kodi_vecchio" else 20)
    if case == "senza_log":
        (tmp_path / "kodi.log").unlink()
    kodi.conditions.add("Window.IsActive(10000)")
    if case == "video":
        kodi.conditions.add("Player.HasMedia")  # Kodi aperto da un'altra app per un video
    if case == "dialogo":
        kodi.conditions.add("System.HasActiveModalDialog")
    assert kodi.run() == [] and kodi.ready is False
    assert kodi.t == pytest.approx(startpage.START_WAIT if case in ("video", "dialogo") else 0)  # poi si arrende


def test_finestra_di_partenza_e_eta_dai_file(tmp_path):
    gui = tmp_path / "guisettings.xml"
    gui.write_text('<settings>\n    <setting id="lookandfeel.startupwindow" default="true">10000</setting>\n'
                   '</settings>\n', encoding="utf-8")
    assert startpage.startup_window(str(gui)) == 10000
    gui.write_text('<settings><setting id="lookandfeel.startupwindow">10040</setting></settings>', encoding="utf-8")
    assert startpage.startup_window(str(gui)) == 10040
    assert startpage.startup_window(str(tmp_path / "manca.xml")) == startpage.HOME
    kodi_log = tmp_path / "kodi.log"
    kodi_log.write_text("\ufeff2026-12-02 11:47:28.307 T:11559    info <general>: -----\n", encoding="utf-8")
    now = datetime.datetime(2026, 12, 2, 11, 48, 0, 307000)
    assert startpage.kodi_age(str(kodi_log), now) == pytest.approx(32.0)
    assert startpage.kodi_age(str(tmp_path / "manca"), now) is None
    kodi_log.write_text("rotto\n", encoding="utf-8")
    assert startpage.kodi_age(str(kodi_log), now) is None
