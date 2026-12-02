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
- zawardoace.cid:<indirizzo del video>: il suo canale. Fermato lo stream, la diretta si chiude anche nel motore
  (ace.close), che se no la terrebbe aperta 30 s: riaprendola si ripartirebbe senza la riserva iniziale. Non se lo
  stesso canale è quello che Kodi riproduce o sta aprendo (rilanciato mentre lo si guardava);
- zawardoace.vivo: l'addon ci scrive l'ora mentre aspetta che lo stream parta (il motore non si spegne intanto);
- zawardoace.aperto: lo stream appena passato a Kodi (JSON: quando, indirizzo, nome, stato). Se Kodi non lo fa
  partire (nessun onAVStarted: a volte torna alla lista senza dire niente) lo si dice e si scrive nel log com'era il
  motore in quel momento;
- zawardoace.aggiorna: l'addon chiede di controllare subito se c'è un motore più nuovo.
- zawardoace.motore_file: l'addon chiede di installare una versione di prova da un file (JSON: file, versione;
  engine.install_file); a motore spento, o appena nessuno guarda.

Pagina all'avvio (resources/lib/startpage.py): la prima cosa che fa il servizio, prima di caricare i suoi moduli.

Canale chiuso da solo: se Kodi resta 20 s senza dati prova a riattaccarsi riprendendo dal punto in cui era, il
motore non può (una diretta non si riavvolge) e Kodi chiude lo stream come finito (onPlayBackEnded/onPlayBackError,
non onPlayBackStopped, che è lo stop dell'utente o un altro video). Un nostro canale partito che si chiude così si
riapre con la sua riserva nuova (la diretta vecchia si chiude prima nel motore), al massimo _RESTART_MAX volte in
_RESTART_WINDOW secondi; non se il motore dice che la trasmissione è finita (phase «ended», reason «source_ended»,
dalla 1.5.0).

Audio: per i canali l'addon spegne il passthrough di Kodi (resources/lib/audio.py), salvando prima com'era; il
servizio lo rimette appena non si guarda più un nostro canale (e nessuno sta per partire), all'uscita da Kodi e a ogni
suo avvio finché Kodi non l'ha salvato nel suo file (lo cambia solo in memoria: chiuso da Android, al riavvio
riprenderebbe quello dei canali). Intanto lo ricontrolla ogni _AUDIO_RECHECK secondi.

Riquadro con lo stato del canale (peer, velocità, quanto si è dietro la diretta, quanto si manda) nella schermata del
lettore, mentre è aperta: resources/lib/osd.py, aggiornato ogni secondo dallo stato del motore.

Aggiornamenti del motore: a ogni avvio di Kodi (se l'ultimo controllo ha più di engine.RECHECK_AFTER) e poi ogni
engine.CHECK_EVERY, solo a motore spento; quello nuovo si prova
prima di usarlo. Alla prima partenza toglie anche i resti del test fatto a mano (outpace-probe).
"""

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

if __name__ == "__main__":  # in Kodi: la pagina all'avvio prima di caricare il resto (quasi 4 s sulla Xiaomi)
    from resources.lib import startpage as _startpage
    _startpage.run(xbmc, xbmcaddon, xbmcgui, xbmcvfs)

import json  # noqa: E402 (dopo la pagina all'avvio)
import os  # noqa: E402
import shutil  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from urllib.parse import urlencode  # noqa: E402

from resources.lib import ace, audio, engine, osd  # noqa: E402

ADDON_ID = "plugin.video.zawardo-acestream"
TITLE = "Zawardo AceStream"
P = "zawardoace."
DEFAULT_PORT = 6888  # non la 6878 dell'app ufficiale Ace Stream, che può essere installata
DEFAULT_WAIT = 30
_UPDATE_RETRY = 3600  # dopo un controllo degli aggiornamenti non riuscito (niente rete): fra un'ora
_FIRST_UPDATE = 120  # il primo controllo: un po' dopo l'avvio di Kodi (la rete può non essere pronta)
_OPEN_TIMEOUT = 45  # secondi: uno stream passato a Kodi che non è partito entro tanto non partirà
_AUDIO_RETRY = 60  # secondi: impostazioni audio non rimesse (Kodi non risponde), si riprova fra tanto
_AUDIO_RECHECK = 60  # secondi: rimesse, ma Kodi non le ha ancora salvate nel suo file; si ricontrolla fra tanto
_RESTART_MAX = 3  # riaperture di un canale che si chiude da solo...
_RESTART_WINDOW = 600  # ...in tanti secondi; poi lo si dice e basta
_STUCK_HEAD = 25  # secondi di punta ferma (con il gruppo dei peer già rifatto): il canale non trasmette


NOT_BROADCASTING = "{name}: non sta trasmettendo (nessun pezzo nuovo), riprova più tardi"  # corto: la notifica


def not_started_message(name, state):
    """Il messaggio per un canale passato a Kodi che non è partito. Se il motore ha dovuto rifare il gruppo dei peer
    perché non arrivavano pezzi nuovi (stale_teardowns), quasi sempre il canale non sta trasmettendo: i peer hanno solo
    gli ultimi pezzi (pimpletv sulla Xiaomi, 02/12: tutti fermi allo stesso pezzo per 80 s)."""
    if ((state.get("recovery") or {}).get("stale_teardowns") or 0) > 0 or state.get("phase") == "ended":
        return NOT_BROADCASTING.format(name=name)
    return f"{name}: Kodi non l'ha fatto partire, riprova"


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

    def onAVStarted(self):
        self.service.started()

    def onPlayBackStopped(self):
        self.service.playback_ended()

    def onPlayBackEnded(self):  # anche Kodi che chiude da solo una diretta rimasta senza dati
        self.service.playback_ended(by_itself=True)

    def onPlayBackError(self):
        self.service.playback_ended(by_itself=True)


class Service:
    def __init__(self, eng, home=None, now=time.time, sound=None):
        self.engine = eng
        self.sound = sound  # audio.Audio: le impostazioni audio di Kodi da rimettere dopo i canali
        self.sound_retry = 0.0
        self.home = home or xbmcgui.Window(10000)
        self.now = now
        self.last_use = 0.0  # ultima richiesta o visione
        self.handled = ""
        self.worker = None
        self.next_update = now() + _FIRST_UPDATE
        self.player = None
        self.stopper = None  # la richiesta di fermare lo stream nel motore (in un thread: non blocca Kodi)
        self.reporter = None  # l'avviso di un canale non partito, con lo stato del motore (in un thread)
        self.opening = ("", {})  # (stream, ultimo stato del motore) mentre Kodi lo apre: se non parte, il perché
        self.opening_next = 0.0
        self.watched = ""  # il nostro video che Kodi stava riproducendo al giro prima
        self.channel = None  # il nostro canale partito: {"url", "id", "nome"}
        self.last_file = ""  # l'ultimo video (nostro o no) visto riprodurre
        self.restarts = []  # quando si è riaperto un canale chiuso da solo
        self.to_restart = None  # il canale da riaprire, appena possibile
        self.overlay = None  # osd.Overlay: il riquadro nella schermata del lettore
        self.osd_next = 0.0
        self.osd_upload = None  # (canale, byte mandati, quando): per la velocità d'invio
        self.flow = osd.Flow()  # il grafico del riquadro, per il video flow_key
        self.flow_key = ""
        self.flow_state = {}  # l'ultimo stato del motore letto per il grafico

    # ---- stato per l'addon ----

    def _set(self, state, message="", port=""):
        self.home.setProperty(P + "messaggio", message)
        self.home.setProperty(P + "porta", str(port))
        self.home.setProperty(P + "stato", state)

    def port(self):
        return _setting_int("porta", DEFAULT_PORT)

    def wait(self):
        return max(5, _setting_int("attesa", DEFAULT_WAIT))

    def peers(self):
        return min(32, max(1, _setting_int("peer", engine.DEFAULT_PEERS)))

    def seeding(self):
        return xbmcaddon.Addon(ADDON_ID).getSetting("manda") != "false"

    def port_mapping(self):
        return xbmcaddon.Addon(ADDON_ID).getSetting("upnp") == "true"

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
        test = self.home.getProperty(P + "motore_file")
        if test and not self._busy() and not self._playing():
            self.home.clearProperty(P + "motore_file")
            if self.engine.running():
                self.engine.stop()
                self._set("")
            self._run(self._install_file, test)
        try:
            self.last_use = max(self.last_use, float(self.home.getProperty(P + "vivo") or 0))
        except ValueError:
            pass
        opened = self._opened()
        if opened and self.now() - opened.get("t", 0) > _OPEN_TIMEOUT and not self._playing():
            self._not_started(opened)
        elif opened:  # Kodi lo sta aprendo (il motore può trattenere i dati fino a 30 s per la riserva): il motore
            self.last_use = self.now()  # resta acceso; prima lo spegneva dopo l'attesa (30/11, BT Sport sulla Xiaomi)
            if self.now() >= self.opening_next:  # lo stato del motore intanto, ogni secondo: quando Kodi rinuncia la
                self.opening_next = self.now() + 1  # sessione nel motore può essere già chiusa (Eleven 1 BE, 02/12)
                state = self._native_status(opened)
                if state:
                    self.opening = (opened.get("url", ""), state)
        current = self._current_file()
        if current:
            self.last_file = current
            if self.channel and current != self.channel["url"]:  # un altro video: il canale non c'entra più
                self.channel = None
        playing = self._playing() if self.engine.running() else ""
        if self.watched and playing != self.watched:  # Kodi ha smesso di riprodurlo (stop, o un altro canale)
            self._stop_stream(self.watched)
        self.watched = playing
        if playing:
            self.sound_retry = 0.0  # a fine canale si rimettono subito
            self._tick(playing)
        else:
            self.flow_key = ""  # il prossimo canale riparte con il grafico vuoto
            if self.overlay is not None:
                self.overlay.clear()
            if not self._opened():  # (con il riquadro in un elif l'audio non si rimetteva più: 02/12, mai pubblicato)
                self._restore_audio()
        if self.to_restart and not current and not self._opened() and not self._stopping():
            self._restart(self.to_restart)
        if self.engine.running() and not self._busy():
            if playing:
                self.last_use = self.now()
            elif self.now() - self.last_use > self.wait():
                log("nessuno guarda: spengo il motore")
                self.engine.stop()
                self._set("")
        elif not self.engine.running() and not self._busy() and self.now() >= self.next_update:
            self._run(self._update, False)

    def _kodi_ready(self):
        """Quanto video ha pronto Kodi (Player.CacheLevel, %) e se è fermo ad aspettare i dati (Player.Caching)."""
        level = xbmc.getInfoLabel("Player.CacheLevel")
        return (int(level) if level.isdigit() else None), xbmc.getCondVisibility("Player.Caching")

    def _tick(self, playing):
        """Ogni osd.STEP secondi mentre si guarda un nostro canale: lo stato del motore, una colonna del grafico
        (anche a riquadro chiuso: aprendolo ci sono già gli ultimi 30 s) e, se la schermata del lettore è aperta, il
        riquadro (resources/lib/osd.py)."""
        if self.overlay is None or self.now() < self.osd_next:
            return
        now = self.now()
        self.osd_next = now + osd.STEP
        if playing != self.flow_key:
            self.flow, self.flow_key = osd.Flow(), playing
        content_id = self.home.getProperty(P + "cid:" + playing)
        state = ace.status(self.engine.port, content_id, timeout=1) if content_id else {}
        kodi, caching = self._kodi_ready()
        self.flow_state = state
        try:
            self.flow.add(now, state, kodi, caching)
        except (TypeError, ValueError, AttributeError, ZeroDivisionError) as e:  # il grafico non ferma il servizio
            log(f"grafico: stato del motore non capito: {e!r}", xbmc.LOGWARNING)
        uploaded, last, rate = state.get("uploaded"), self.osd_upload, None
        if not getattr(self.engine, "seeding", True):
            rate = False
        elif last and last[0] == content_id and uploaded is not None and 0 < now - last[2] <= 5:
            rate = max(0, uploaded - last[1]) / (now - last[2])
        if uploaded is not None:
            self.osd_upload = (content_id, uploaded, now)
        if not xbmc.getCondVisibility(osd.VISIBLE):
            return
        try:
            warning = osd.KODI_WAITING if caching else osd.STALLED if state.get("stalled") else ""
            self.overlay.show(osd.lines(state, rate, self.engine.current() or "", kodi), self.flow.columns, warning)
        except (RuntimeError, TypeError, ValueError, AttributeError, KeyError) as e:  # Kodi senza la finestra del
            log(f"riquadro non mostrato: {e!r}", xbmc.LOGWARNING)  # video, o uno stato del motore strano

    def _restore_audio(self):
        """Le impostazioni audio di Kodi com'erano prima dei canali: subito se un nostro canale non si guarda più, e
        a ogni avvio di Kodi (e ogni tanto) finché Kodi non le ha salvate nel suo file."""
        if self.sound is None or self.now() < self.sound_retry:
            return
        try:
            self.sound.restore()
            if self.sound.saved() is not None:  # Kodi non le ha ancora salvate nel suo file
                self.sound_retry = self.now() + _AUDIO_RECHECK
        except (audio.AudioError, OSError, KeyError, TypeError, ValueError) as e:
            log(f"impostazioni audio di Kodi non rimesse, riprovo fra un minuto: {e}", xbmc.LOGWARNING)
            self.sound_retry = self.now() + _AUDIO_RETRY

    def _busy(self):
        return self.worker is not None and self.worker.is_alive()

    def _run(self, target, *args):
        self.worker = threading.Thread(target=target, args=args, daemon=True)
        self.worker.start()

    def _current_file(self):
        """Il video che Kodi sta riproducendo (nostro o no), o ""."""
        try:
            if self.player is None or not self.player.isPlaying():
                return ""
            return self.player.getPlayingFile()
        except RuntimeError:
            return ""

    def _playing(self):
        """Il video del nostro motore che Kodi sta riproducendo, o ""."""
        path = self._current_file()
        return path if path.startswith(f"http://127.0.0.1:{self.engine.port}/") else ""

    def _stopping(self):
        return self.stopper is not None and self.stopper.is_alive()

    def _stop_stream(self, playback_url):
        command = self.home.getProperty(P + "cmd:" + playback_url)
        content_id = self.home.getProperty(P + "cid:" + playback_url)
        self.home.clearProperty(P + "cmd:" + playback_url)
        self.home.clearProperty(P + "cid:" + playback_url)
        close = bool(content_id) and content_id not in self._channels_in_use() and self.engine.port
        if command or close:
            self.stopper = threading.Thread(target=self._end_stream, daemon=True,
                                            args=(command, self.engine.port if close else None, content_id))
            self.stopper.start()

    def _channels_in_use(self):
        """I canali che Kodi riproduce o sta aprendo: la loro diretta nel motore non va chiusa."""
        opened = self._opened() or {}
        urls = [url for url in (self._playing(), opened.get("url", "")) if url]
        return {self.home.getProperty(P + "cid:" + url) for url in urls} - {""}

    @staticmethod
    def _end_stream(command, port, content_id):
        if command:
            ace.stop(command)
        if port:
            ace.close(port, content_id)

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
                self.engine.peers = self.peers()
                self.engine.seeding = self.seeding()
                self.engine.port_mapping = self.port_mapping()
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

    def _install_file(self, request):
        try:
            data = json.loads(request)
            version = self.engine.install_file(str(data.get("versione") or ""), str(data.get("file") or ""),
                                               self.port())
        except (ValueError, AttributeError) as e:
            version, problem = None, f"richiesta non valida: {e}"
        except engine.EngineError as e:
            version, problem = None, str(e)
        if version:
            log(f"motore di prova {version} in uso")
            xbmcgui.Dialog().notification(TITLE, f"Motore {version} in uso")
        else:
            log(f"motore di prova non installato: {problem}", xbmc.LOGWARNING)
            xbmcgui.Dialog().notification(TITLE, problem, xbmcgui.NOTIFICATION_ERROR, 8000)

    def _opened(self):
        try:
            return json.loads(self.home.getProperty(P + "aperto") or "null")
        except ValueError:
            return None

    def started(self):
        """Kodi ha fatto partire il video: lo stream passato non va più controllato, e se si chiude da solo si
        riapre."""
        opened = self._opened()
        self.home.clearProperty(P + "aperto")
        content_id = self.home.getProperty(P + "cid:" + opened["url"]) if opened and opened.get("url") else ""
        if content_id:
            self.channel = {"url": opened["url"], "id": content_id, "nome": opened.get("nome") or ""}

    def _native_status(self, opened):
        """Lo stato del motore per lo stream passato a Kodi (ace.status), {} se non si sa."""
        url = opened.get("url", "")
        content_id = self.home.getProperty(P + "cid:" + url) if url else ""
        return ace.status(self.engine.port, content_id, timeout=1) if content_id and self.engine.port else {}

    def _not_started(self, opened, native=None):
        """Lo stream passato a Kodi non è partito: lo si dice, e si scrive nel log com'era il motore."""
        self.home.clearProperty(P + "aperto")
        name = opened.get("nome") or "Lo stream"
        url = opened.get("url", "")
        seen = self.opening[1] if self.opening[0] == url else {}  # letto mentre Kodi lo apriva
        self.opening = ("", {})

        def report(stat_url=opened.get("stat", ""), native=native):
            if not native:  # (dal giro del servizio la diretta nel motore c'è ancora; se no l'ultimo stato visto)
                native = self._native_status(opened) or seen
            xbmcgui.Dialog().notification(TITLE, not_started_message(name, native), xbmcgui.NOTIFICATION_ERROR, 8000)
            try:
                state = ace.stat(stat_url) if stat_url else {}
            except ace.AceError as e:
                state = {"errore": str(e)}
            log(f"{name}: passato a Kodi ma non partito ({url}); motore: {state} {native.get('recovery')}",
                xbmc.LOGWARNING)

        self.reporter = threading.Thread(target=report, daemon=True)  # (lo stato del motore senza bloccare Kodi)
        self.reporter.start()

    def playback_ended(self, by_itself=False):
        """Avviso di fine visione (anche non nostra; arriva quando Kodi ha già chiuso il lettore): se il giro del
        servizio non l'ha già fatto, lo stream si ferma nel motore; il motore dopo l'attesa. by_itself: non è stato
        uno stop (dell'utente o di un altro video), Kodi l'ha chiuso da solo: un nostro canale partito si riapre."""
        opened = self._opened()
        native = self._native_status(opened) if opened else {}  # prima di chiudere la diretta nel motore
        if self.watched:
            self._stop_stream(self.watched)
            self.watched = ""
        channel, self.channel = self.channel, None
        if opened:  # finita prima di partire
            self._not_started(opened, native)
        elif by_itself and channel and self.last_file == channel["url"]:
            self._schedule_restart(channel)
        self.last_use = self.now()

    def _not_broadcasting(self):
        """Da quando si guarda (il grafico ha i campioni) la punta della diretta non è mai avanzata, per almeno
        _STUCK_HEAD secondi, e il motore ha già rifatto il gruppo dei peer (stale_teardowns) senza trovare pezzi nuovi:
        il canale non sta trasmettendo, i peer hanno solo gli ultimi pezzi (pimpletv sulla Xiaomi, 02/12). Non basta
        la punta ferma: con i peer tutti indietro resta ferma anche 30 s, e il gruppo nuovo la trova molto più avanti
        (SkySP PL): lì riaprire serve."""
        samples = self.flow.samples
        rebuilt = ((self.flow_state.get("recovery") or {}).get("stale_teardowns") or 0) > 0
        return (rebuilt and len(samples) >= 2 and samples[-1][0] - samples[0][0] >= _STUCK_HEAD
                and samples[-1][2] == samples[0][2])

    def _schedule_restart(self, channel):
        name = channel["nome"] or "Il canale"
        state = ace.status(self.engine.port, channel["id"]) if self.engine.port else {}
        if state.get("phase") == "ended" and state.get("reason") == "source_ended":  # dalla 1.5.0
            log(f"{name}: la trasmissione è finita, non lo riapro")
            xbmcgui.Dialog().notification(TITLE, f"{name}: la trasmissione è finita", xbmcgui.NOTIFICATION_INFO, 8000)
            return
        if self._not_broadcasting():
            log(f"{name}: la punta della diretta non è mai avanzata, nemmeno con peer nuovi: non lo riapro")
            xbmcgui.Dialog().notification(TITLE, NOT_BROADCASTING.format(name=name), xbmcgui.NOTIFICATION_ERROR,
                                          8000)
            return
        self.restarts = [t for t in self.restarts if self.now() - t < _RESTART_WINDOW]
        if len(self.restarts) >= _RESTART_MAX:
            log(f"{name} si è chiuso da solo ancora: non lo riapro ({_RESTART_MAX} volte in {_RESTART_WINDOW} s)")
            xbmcgui.Dialog().notification(TITLE, f"{name} si chiude di continuo: riprova più tardi o un altro link",
                                          xbmcgui.NOTIFICATION_ERROR, 8000)
            return
        self.restarts.append(self.now())
        self.to_restart = channel
        log(f"{name} si è chiuso da solo (Kodi senza dati): lo riapro")
        xbmcgui.Dialog().notification(TITLE, f"{name} si era chiuso: lo riapro", xbmcgui.NOTIFICATION_INFO, 5000)

    def _restart(self, channel):
        """Riapre il canale come dalla lista (attesa del motore, audio, cronologia): la diretta vecchia è già chiusa
        nel motore, quindi riparte con la sua riserva."""
        self.to_restart = None
        params = {"azione": "guarda", "id": channel["id"]}
        if channel["nome"]:
            params["nome"] = channel["nome"]
        xbmc.executebuiltin(f'PlayMedia("plugin://{ADDON_ID}/?{urlencode(params)}")')

    def shutdown(self):
        if self.overlay is not None:
            self.overlay.clear()
        # l'audio per primo: Kodi su Android chiude il processo un paio di secondi dopo l'uscita (visto sulla Xiaomi:
        # col motore da spegnere prima non ci si arrivava). Se non riesce resta audio.json: al prossimo avvio
        self.sound_retry = 0.0
        self._restore_audio()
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
    guisettings = xbmcvfs.translatePath("special://profile/guisettings.xml")
    sound = audio.Audio(os.path.join(profile, "audio.json"), log=log,
                        persisted=lambda: audio.read_guisettings(guisettings))
    service = Service(eng, sound=sound)
    log("servizio avviato")
    addon_path = xbmcvfs.translatePath(xbmcaddon.Addon(ADDON_ID).getAddonInfo("path"))
    service.overlay = osd.Overlay(xbmcgui, os.path.join(addon_path, "resources", "media", "sfondo.png"))
    service.player = Player(service)
    service._set("")
    monitor = xbmc.Monitor()
    while not monitor.waitForAbort(0.5):
        service.poll()
    service.shutdown()


if __name__ == "__main__":
    main()
