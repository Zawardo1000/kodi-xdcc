"""
Servizio di Zawardo AceStream: possiede il motore Outpace (resources/lib/engine.py). Parte con Kodi ma il motore lo
accende solo quando l'addon lo chiede, e lo spegne quando non serve più: ATTESA secondi (impostazione) dopo la fine
della visione, o dopo una richiesta a cui non è seguita nessuna visione. All'uscita da Kodi lo spegne comunque.

Parla con l'addon (main.py) con le proprietà della finestra principale:
- l'addon scrive zawardoace.richiesta (un numero nuovo a ogni richiesta) e aspetta;
- il servizio risponde in zawardoace.stato ("lavoro" con zawardoace.messaggio, "pronto" con zawardoace.porta, o
  "errore" con zawardoace.messaggio), con la richiesta a cui risponde in zawardoace.risposta;
- zawardoace.cmd:<indirizzo del video>: l'indirizzo dei comandi di quello stream. Appena Kodi smette di
  riprodurlo lo si ferma nel motore: finché il collegamento resta aperto Kodi impiega una ventina di secondi a
  chiudere il lettore (misurato sulla Xiaomi: 23 s, 0,2 s con lo stream già fermo nel motore), e il suo avviso di
  fine visione arriva solo dopo. Uno per stream: cambiando canale si ferma il vecchio, non il nuovo;
- zawardoace.vivo: l'addon ci scrive l'ora mentre aspetta che lo stream parta (il motore non si spegne intanto);
- zawardoace.aggiorna: l'addon chiede di controllare subito se c'è un motore più nuovo.

Aggiornamenti del motore: un controllo al giorno (engine.CHECK_EVERY), solo a motore spento; quello nuovo si prova
prima di usarlo. Alla prima partenza toglie anche i resti del test fatto a mano (outpace-probe).
"""

import os
import shutil
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from resources.lib import ace, engine

ADDON_ID = "plugin.video.zawardo-acestream"
TITLE = "Zawardo AceStream"
P = "zawardoace."
DEFAULT_PORT = 6888  # non la 6878 dell'app ufficiale Ace Stream, che può essere installata
DEFAULT_WAIT = 30
_UPDATE_RETRY = 3600  # dopo un controllo degli aggiornamenti non riuscito (niente rete): fra un'ora
_FIRST_UPDATE = 120  # il primo controllo: un po' dopo l'avvio di Kodi (la rete può non essere pronta)


def log(text, level=xbmc.LOGINFO):
    xbmc.log(f"[{TITLE}] {text}", level)


def _setting_int(key, default):
    try:
        return int(xbmcaddon.Addon(ADDON_ID).getSetting(key))
    except ValueError:
        return default


class Player(xbmc.Player):
    def __init__(self, service):
        super().__init__()
        self.service = service

    def onPlayBackStopped(self):
        self.service.playback_ended()

    def onPlayBackEnded(self):
        self.service.playback_ended()

    def onPlayBackError(self):
        self.service.playback_ended()


class Service:
    def __init__(self, eng, home=None, now=time.time):
        self.engine = eng
        self.home = home or xbmcgui.Window(10000)
        self.now = now
        self.last_use = 0.0  # ultima richiesta o visione
        self.handled = ""
        self.worker = None
        self.next_update = now() + _FIRST_UPDATE
        self.player = None
        self.stopper = None  # la richiesta di fermare lo stream nel motore (in un thread: non blocca Kodi)
        self.watched = ""  # il nostro video che Kodi stava riproducendo al giro prima

    # ---- stato per l'addon ----

    def _set(self, state, message="", port=""):
        self.home.setProperty(P + "messaggio", message)
        self.home.setProperty(P + "porta", str(port))
        self.home.setProperty(P + "stato", state)

    def port(self):
        return _setting_int("porta", DEFAULT_PORT)

    def wait(self):
        return max(5, _setting_int("attesa", DEFAULT_WAIT))

    # ---- richieste ----

    def poll(self):
        """Un giro del ciclo del servizio (ogni mezzo secondo)."""
        request = self.home.getProperty(P + "richiesta")
        if request and request != self.handled and not self._busy():
            self.handled = request
            self.last_use = self.now()
            self._run(self._start, request)
        if self.home.getProperty(P + "aggiorna") and not self._busy():
            self.home.clearProperty(P + "aggiorna")
            self._run(self._update, True)
        try:
            self.last_use = max(self.last_use, float(self.home.getProperty(P + "vivo") or 0))
        except ValueError:
            pass
        playing = self._playing() if self.engine.running() else ""
        if self.watched and playing != self.watched:  # Kodi ha smesso di riprodurlo (stop, o un altro canale)
            self._stop_stream(self.watched)
        self.watched = playing
        if self.engine.running() and not self._busy():
            if playing:
                self.last_use = self.now()
            elif self.now() - self.last_use > self.wait():
                log("nessuno guarda: spengo il motore")
                self.engine.stop()
                self._set("")
        elif not self.engine.running() and not self._busy() and self.now() >= self.next_update:
            self._run(self._update, False)

    def _busy(self):
        return self.worker is not None and self.worker.is_alive()

    def _run(self, target, *args):
        self.worker = threading.Thread(target=target, args=args, daemon=True)
        self.worker.start()

    def _playing(self):
        """Il video del nostro motore che Kodi sta riproducendo, o ""."""
        try:
            if self.player is None or not self.player.isPlaying():
                return ""
            path = self.player.getPlayingFile()
        except RuntimeError:
            return ""
        return path if path.startswith(f"http://127.0.0.1:{self.engine.port}/") else ""

    def _stop_stream(self, playback_url):
        command = self.home.getProperty(P + "cmd:" + playback_url)
        if command:
            self.home.clearProperty(P + "cmd:" + playback_url)
            self.stopper = threading.Thread(target=ace.stop, args=(command,), daemon=True)
            self.stopper.start()

    def _start(self, request):
        try:
            if self.engine.running() and self.engine.healthy(self.engine.port):
                port = self.engine.port  # già acceso (anche su una porta diversa da quella delle impostazioni)
            else:
                port = engine.free_port(self.port())  # occupata (es. un motore rimasto acceso): la prima libera
                if not self.engine.current():
                    self._set("lavoro", "Scarico il motore Outpace…")
                    self.engine.update(port, force=True, progress=self._download_progress)
                self._set("lavoro", "Avvio il motore…")
                self.engine.start(port)
        except engine.EngineError as e:
            log(f"motore non avviato: {e}", xbmc.LOGWARNING)
            self._set("errore", str(e))
        except Exception as e:  # l'addon aspetta una risposta: anche con un errore che non ci si aspetta
            log(f"errore imprevisto avviando il motore: {e!r}", xbmc.LOGWARNING)
            self._set("errore", f"errore imprevisto: {e}")
        else:
            self._set("pronto", port=port)
        finally:
            self.home.setProperty(P + "risposta", request)
            self.last_use = self.now()

    def _download_progress(self, done, total):
        part = f" {done * 100 // total}%" if total else f" {done // 1048576} MB"
        self._set("lavoro", "Scarico il motore Outpace…" + part)

    def _update(self, force):
        try:
            version = self.engine.update(self.port(), force=force)
        except engine.EngineError as e:
            log(f"aggiornamento del motore non riuscito: {e}", xbmc.LOGWARNING)
            self.next_update = self.now() + _UPDATE_RETRY
            if force:
                xbmcgui.Dialog().notification(TITLE, str(e), xbmcgui.NOTIFICATION_ERROR, 8000)
            return
        self.next_update = self.now() + engine.CHECK_EVERY
        if force:
            current = self.engine.current() or "?"
            text = f"Motore aggiornato alla versione {version}" if version else f"Motore già aggiornato ({current})"
            xbmcgui.Dialog().notification(TITLE, text)

    def playback_ended(self):
        """Avviso di fine visione (anche non nostra; arriva quando Kodi ha già chiuso il lettore): se il giro del
        servizio non l'ha già fatto, lo stream si ferma nel motore; il motore dopo l'attesa."""
        if self.watched:
            self._stop_stream(self.watched)
            self.watched = ""
        self.last_use = self.now()

    def shutdown(self):
        if self.worker is not None:
            self.worker.join(20)
        self.engine.stop()
        for key in ("stato", "porta", "messaggio", "risposta"):
            self.home.clearProperty(P + key)


def remove_probe(root):
    """Resti del motore di prova messo a mano il 29/11/2026 (script.outpace.probe), nella stessa cartella interna."""
    probe = os.path.join(os.path.dirname(root), "outpace-probe")
    if os.path.isdir(probe):
        shutil.rmtree(probe, ignore_errors=True)
        log("tolti i resti del motore di prova")


def main():
    profile = xbmcvfs.translatePath(xbmcaddon.Addon(ADDON_ID).getAddonInfo("profile"))
    os.makedirs(profile, exist_ok=True)
    try:
        root = engine.internal_root(fallback=profile)
    except engine.EngineError as e:
        log(str(e), xbmc.LOGWARNING)
        return
    remove_probe(root)
    eng = engine.Engine(root, os.path.join(profile, "motore.log"), log=log)
    service = Service(eng)
    service.player = Player(service)
    service._set("")
    monitor = xbmc.Monitor()
    while not monitor.waitForAbort(0.5):
        service.poll()
    service.shutdown()


if __name__ == "__main__":
    main()
