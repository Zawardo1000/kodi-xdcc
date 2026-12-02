"""
La pagina all'avvio: all'accensione di Kodi apre la pagina dell'addon scelta nelle impostazioni (avvio, avvio_pagina).

Il servizio la apre come prima cosa, prima di caricare i suoi moduli (urllib, ssl, tarfile... per il motore): sulla
Xiaomi Kodi avvia tutti i servizi Python insieme subito prima di «initialize done» (l'attributo start del servizio in
Kodi 21 non conta), e caricarli costava quasi 4 s. Per questo qui solo moduli leggeri.

Solo se Kodi è appena partito (kodi.log nuovo da meno di FRESH_KODI secondi: non quando il servizio riparte per un
aggiornamento dell'addon, né quando Android riprende Kodi dallo sfondo; non l'età del processo, che Android avvia anche
minuti prima per aggiornare i canali della Home), una volta per sessione di Kodi (zawardoace.avviato), appena è aperta
la finestra con cui parte Kodi (lookandfeel.startupwindow: la schermata principale, la pagina degli addon...) senza
dialoghi né video, entro START_WAIT secondi. Indietro torna a quella finestra.
"""

import datetime
import re
import time

ADDON_ID = "plugin.video.zawardo-acestream"
TITLE = "Zawardo AceStream"
DONE = "zawardoace.avviato"  # proprietà della finestra principale: già fatto in questa sessione di Kodi
FRESH_KODI = 180  # secondi: Kodi «appena partito» (dall'inizio di kodi.log)
START_WAIT = 60  # secondi per trovare Kodi libero sulla sua finestra di partenza; poi niente pagina
PAGES = ("menu", "preferiti", "cronologia", "livetv", "telegram")  # impostazione avvio_pagina
HOME = 10000


def startup_window(guisettings):
    """La finestra con cui parte Kodi (lookandfeel.startupwindow) dal suo file delle impostazioni: all'avvio del
    servizio il JSON-RPC di Kodi può non esserci ancora. HOME, la schermata principale, se non c'è."""
    try:
        with open(guisettings, encoding="utf-8") as f:
            found = re.search(r'<setting id="lookandfeel.startupwindow"[^>]*>\s*(\d+)\s*</setting>', f.read())
    except OSError:
        return HOME
    return int(found.group(1)) if found else HOME


def kodi_age(log_path, now=None):
    """Da quanti secondi è partito Kodi: dalla prima riga di kodi.log, che Kodi riscrive a ogni avvio. None se non si
    sa."""
    try:
        with open(log_path, encoding="utf-8-sig", errors="replace") as f:
            first = f.read(200)
        started = datetime.datetime.strptime(first[:23], "%Y-%m-%d %H:%M:%S.%f")
    except (OSError, ValueError):
        return None
    return ((now or datetime.datetime.now()) - started).total_seconds()


def wanted(addon):
    """La pagina scelta nelle impostazioni (PAGES), None se l'impostazione è spenta."""
    if addon.getSetting("avvio") != "true":
        return None
    page = addon.getSetting("avvio_pagina")
    return page if page in PAGES else "cronologia"


def url(page):
    return f"plugin://{ADDON_ID}/" + ("" if page == "menu" else f"?azione={page}")


def free(xbmc, window):
    """Kodi sulla sua finestra di partenza, senza dialoghi né video."""
    return (xbmc.getCondVisibility(f"Window.IsActive({window})") and not xbmc.getCondVisibility("Player.HasMedia")
            and not xbmc.getCondVisibility("System.HasActiveModalDialog"))


def run(xbmc, xbmcaddon, xbmcgui, xbmcvfs, clock=time.time):
    """Apre la pagina se serve; torna quando l'ha aperta, quando non serve o dopo START_WAIT secondi. -> True se ha
    visto Kodi pronto (libero sulla sua finestra di partenza: il servizio può cominciare subito, anche se ora la
    finestra è quella della pagina). I moduli di Kodi come argomenti: già caricati dal servizio, e finti nei test."""
    def log(text):
        xbmc.log(f"[{TITLE}] pagina all'avvio: {text}", xbmc.LOGINFO)

    home = xbmcgui.Window(HOME)
    if home.getProperty(DONE):  # il servizio è ripartito (aggiornamento dell'addon): già deciso
        return False
    home.setProperty(DONE, "1")
    page = wanted(xbmcaddon.Addon(ADDON_ID))
    if page is None:
        return False
    age = kodi_age(xbmcvfs.translatePath("special://logpath/kodi.log"))
    if age is None or age > FRESH_KODI:
        log(f"no, Kodi non è appena partito ({age} s)")
        return False
    window = startup_window(xbmcvfs.translatePath("special://profile/guisettings.xml"))
    monitor, deadline = xbmc.Monitor(), clock() + START_WAIT
    while clock() < deadline:
        if free(xbmc, window):
            xbmc.executebuiltin(f"ActivateWindow(Videos,{url(page)},return)")
            log(page)
            return True
        if monitor.waitForAbort(0.1):
            return False
    log(f"Kodi non è arrivato libero sulla sua finestra di partenza ({window}), niente")
    return False
