"""Il servizio: accende il motore quando l'addon lo chiede (scaricandolo la prima volta), risponde con la porta o
l'errore, lo spegne quando nessuno guarda più, ferma lo stream a fine visione, controlla gli aggiornamenti."""
import json
import sys

import pytest

import fake_kodi
import service
from resources.lib import audio, engine, osd


class FakeEngine:
    def __init__(self, installed=True, fail=None):
        self.peers = 8
        self.version = "1.4.0" if installed else None
        self.fail, self.port, self.on, self.calls = fail, None, False, []

    def current(self):
        return self.version

    def running(self):
        return self.on

    def healthy(self, port):
        return self.on

    def update(self, port, force=False, progress=None):
        self.calls.append(("update", force))
        if progress:
            progress(50, 100)
        if self.fail == "update":
            raise engine.EngineError("niente rete")
        if not self.version:
            self.version = "1.4.0"
            return "1.4.0"
        return None

    def start(self, port):
        self.calls.append(("start", port))
        if self.fail == "start":
            raise engine.EngineError("il motore 1.4.0 non parte")
        self.on, self.port = True, port

    def stop(self):
        self.calls.append(("stop",))
        self.on, self.port = False, None

    def install_file(self, version, path, port):
        self.calls.append(("install_file", version, path, port))
        if self.fail == "file":
            raise engine.EngineError("il file non è un motore per questo sistema")
        return version


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def svc():
    fake_kodi.reset()
    clock = Clock()
    s = service.Service(FakeEngine(), home=fake_kodi.Window(10000), now=clock)
    s.overlay = osd.Overlay(sys.modules["xbmcgui"], "sfondo.png")  # come in Kodi (main): con il riquadro
    s.clock = clock
    return s


def step(s):
    s.poll()
    if s.worker:
        s.worker.join(5)


def ask(s, request="r1"):
    fake_kodi.window["zawardoace.richiesta"] = request
    step(s)
    return {k.split(".", 1)[1]: v for k, v in fake_kodi.window.items()}


def test_richiesta_accende_il_motore(svc):
    w = ask(svc)
    assert w["stato"] == "pronto" and w["porta"] == "6888" and w["risposta"] == "r1"
    assert svc.engine.calls == [("start", 6888)]
    ask(svc)  # la stessa richiesta non si rifà
    assert svc.engine.calls == [("start", 6888)]


def test_porta_dalle_impostazioni(svc):
    fake_kodi.settings["porta"] = "7000"
    assert ask(svc)["porta"] == "7000"


def test_porta_occupata(svc):
    """La porta delle impostazioni è occupata (un altro programma, un motore rimasto acceso): la prima libera dopo,
    e l'addon la riceve dal servizio."""
    import socket
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        taken = busy.getsockname()[1]
        fake_kodi.settings["porta"] = str(taken)
        w = ask(svc)
    assert w["stato"] == "pronto" and int(w["porta"]) > taken and svc.engine.calls == [("start", int(w["porta"]))]


def test_peer_dalle_impostazioni(svc):
    ask(svc)
    assert svc.engine.peers == 16  # di serie
    svc.engine.stop()
    fake_kodi.settings["peer"] = "32"
    ask(svc, "r2")
    assert svc.engine.peers == 32


def test_stream_che_kodi_non_fa_partire(svc, monkeypatch):
    """Passato a Kodi ma mai partito (nessun onAVStarted): avviso e log con lo stato del motore; partito: niente."""
    import json
    notes, stats = [], []
    monkeypatch.setattr(fake_kodi.Dialog, "notification", lambda self, h, text, *a: notes.append(text))
    monkeypatch.setattr(service.ace, "stat", lambda url: stats.append(url) or {"peers": 3})
    opened = json.dumps({"t": svc.clock.t, "url": "http://127.0.0.1:6888/ace/r/x", "nome": "Canale", "stat": "s"})
    fake_kodi.window["zawardoace.aperto"] = opened
    svc.started()  # partito: niente avviso
    svc.playback_ended()
    assert notes == [] and "zawardoace.aperto" not in fake_kodi.window
    fake_kodi.window["zawardoace.aperto"] = opened
    svc.playback_ended()  # finito prima di partire (Kodi torna alla lista)
    svc.reporter.join(5)
    assert notes == ["Canale: Kodi non l'ha fatto partire, riprova"]
    fake_kodi.window["zawardoace.aperto"] = opened
    svc.clock.t += service._OPEN_TIMEOUT + 1
    step(svc)  # nessun avviso di fine da Kodi, ma non è partito entro il tempo
    svc.reporter.join(5)
    assert len(notes) == 2 and "zawardoace.aperto" not in fake_kodi.window


def test_prima_volta_si_scarica(svc):
    svc.engine = FakeEngine(installed=False)
    w = ask(svc)
    assert svc.engine.calls == [("update", True), ("start", 6888)] and w["stato"] == "pronto"


def test_errore_all_addon(svc):
    svc.engine = FakeEngine(fail="start")
    w = ask(svc)
    assert w["stato"] == "errore" and "non parte" in w["messaggio"] and w["risposta"] == "r1"


def test_acceso_mentre_kodi_apre_lo_stream(svc):
    ask(svc)
    fake_kodi.window["zawardoace.aperto"] = json.dumps({"t": svc.clock.t, "url": "http://127.0.0.1:6888/ace/r/x",
                                                       "nome": "BT Sport 1"})
    for _ in range(4):  # 40 s senza «vivo»: Kodi lo sta ancora aprendo
        svc.clock.t += 10
        step(svc)
    assert svc.engine.on
    svc.clock.t += 10  # 50 s: non è partito, lo si dice...
    step(svc)
    assert "zawardoace.aperto" not in fake_kodi.window and svc.engine.on
    svc.clock.t += 31  # ...e il motore si spegne dopo l'attesa
    step(svc)
    assert not svc.engine.on


def test_si_spegne_quando_nessuno_guarda(svc):
    ask(svc)
    svc.clock.t += 20
    fake_kodi.window["zawardoace.vivo"] = str(svc.clock.t)  # l'addon aspetta ancora i peer
    svc.clock.t += 25
    step(svc)
    assert svc.engine.on  # 25 s dall'ultimo segnale dell'addon: non ancora
    svc.clock.t += 10
    step(svc)
    assert not svc.engine.on and fake_kodi.window["zawardoace.stato"] == ""


class Player:
    def __init__(self):
        self.file = ""

    def isPlaying(self):
        return bool(self.file)

    def getPlayingFile(self):
        return self.file


A, B = "http://127.0.0.1:6888/ace/r/aaa", "http://127.0.0.1:6888/ace/r/bbb"


@pytest.fixture
def watching(svc, monkeypatch):
    """Il motore acceso, un lettore finto e gli stream fermati nel motore (stopped)."""
    ask(svc)
    svc.player = Player()
    stopped = []
    monkeypatch.setattr(service.ace, "stop", stopped.append)
    monkeypatch.setattr(service.ace, "close", lambda port, cid: stopped.append(("close", port, cid)))
    monkeypatch.setattr(service.ace, "status", lambda port, cid, timeout=3: {})
    fake_kodi.window.update({"zawardoace.cmd:" + A: "cmd-a", "zawardoace.cmd:" + B: "cmd-b"})
    return stopped


def play(svc, path, seconds=0.5):
    svc.player.file = path
    svc.clock.t += seconds
    step(svc)
    if svc.stopper:
        svc.stopper.join(5)


def test_acceso_mentre_si_guarda(svc, watching):
    for _ in range(5):
        play(svc, A, 60)
    assert svc.engine.on and watching == []  # si guarda da 5 minuti
    play(svc, "")  # stop: Kodi non lo riproduce più (il suo avviso di fine arriva una ventina di secondi dopo)
    assert watching == ["cmd-a"] and "zawardoace.cmd:" + A not in fake_kodi.window  # fermato subito nel motore
    svc.playback_ended()  # l'avviso in ritardo: niente due volte
    assert watching == ["cmd-a"] and svc.engine.on
    play(svc, "", 31)
    assert not svc.engine.on  # spento dopo l'attesa


def test_cambio_canale(svc, watching):
    play(svc, A)
    play(svc, B)  # da A a B: si ferma A, non B
    assert watching == ["cmd-a"] and fake_kodi.window["zawardoace.cmd:" + B] == "cmd-b"
    play(svc, B, 60)
    assert svc.engine.on and watching == ["cmd-a"]


A2 = "http://127.0.0.1:6888/ace/r/aaa2"  # lo stesso canale di A, riaperto


def test_diretta_chiusa_nel_motore(svc, watching):
    fake_kodi.window.update({"zawardoace.cid:" + A: "cid-a", "zawardoace.cid:" + B: "cid-b"})
    play(svc, A)
    play(svc, B)  # cambio canale: A si ferma e la sua diretta si chiude
    assert watching == ["cmd-a", ("close", 6888, "cid-a")] and "zawardoace.cid:" + A not in fake_kodi.window
    play(svc, "")
    assert watching[-2:] == ["cmd-b", ("close", 6888, "cid-b")]


def test_stesso_canale_rilanciato(svc, watching):
    fake_kodi.window.update({"zawardoace.cid:" + A: "cid-a", "zawardoace.cmd:" + A2: "cmd-a2",
                             "zawardoace.cid:" + A2: "cid-a"})
    play(svc, A)
    play(svc, A2)  # lo stesso canale riaperto mentre lo si guardava: il vecchio indirizzo si ferma...
    assert watching == ["cmd-a"]  # ...ma la diretta resta, la usa quello nuovo
    play(svc, "")
    assert watching == ["cmd-a", "cmd-a2", ("close", 6888, "cid-a")]


def test_video_non_nostri(svc, watching):
    play(svc, "/storage/emulated/0/film.mkv", 60)  # un altro video: il motore non serve
    assert not svc.engine.on and watching == []


STEREO = {"audiooutput.passthrough": False, "audiooutput.channels": 8}  # durante i canali: solo il passthrough
KODI = {"audiooutput.passthrough": True, "audiooutput.channels": 8}  # quelle di Kodi (fake_kodi.reset)


def pass_to_kodi(svc, path):
    """Quello che fa l'addon passando un canale a Kodi: «aperto», poi lo stereo."""
    fake_kodi.window["zawardoace.aperto"] = json.dumps({"t": svc.clock.t, "url": path, "nome": "Canale"})
    svc.sound.stereo()


DISK = {}  # guisettings.xml: quello che Kodi riprende all'avvio


def kodi_saves():
    DISK.clear()
    DISK.update(fake_kodi.kodi_settings)


@pytest.fixture
def sound(svc, tmp_path):
    kodi_saves()
    svc.sound = audio.Audio(str(tmp_path / "audio.json"), persisted=lambda: dict(DISK))
    return svc.sound


def test_audio_rimesso_a_fine_canale(svc, watching, sound):
    pass_to_kodi(svc, A)
    play(svc, "")  # Kodi lo sta aprendo: niente da rimettere
    assert fake_kodi.kodi_settings == STEREO
    svc.started()  # onAVStarted
    play(svc, A, 60)
    assert fake_kodi.kodi_settings == STEREO
    play(svc, "")  # stop: subito com'era, prima che parta altro
    assert fake_kodi.kodi_settings == KODI and sound.saved() is None


def test_audio_cambiando_canale(svc, watching, sound):
    pass_to_kodi(svc, A)
    svc.started()
    play(svc, A)
    pass_to_kodi(svc, B)  # un altro canale dalla lista mentre A va
    play(svc, "")  # Kodi apre B nello stesso lettore (senza avviso di fine per A: VideoPlayer::OpenFile)
    assert fake_kodi.kodi_settings == STEREO
    svc.started()
    play(svc, B)
    assert fake_kodi.kodi_settings == STEREO and sound.saved() == {"audiooutput.passthrough": True}  # di prima
    play(svc, "/storage/emulated/0/film.mkv")  # poi un film: col suo audio di sempre
    assert fake_kodi.kodi_settings == KODI


def test_audio_dopo_un_crash_di_kodi(tmp_path):
    """Il 29/11 sulla Xiaomi: Kodi salva lo stereo, viene chiuso da Android più volte; non deve restare in stereo."""
    fake_kodi.reset()
    kodi_saves()
    path = str(tmp_path / "audio.json")

    def kodi_starts():
        fake_kodi.kodi_settings.clear()
        fake_kodi.kodi_settings.update(DISK)  # in memoria quello del suo file
        clock = Clock()
        s = service.Service(FakeEngine(), home=fake_kodi.Window(10000), now=clock,
                            sound=audio.Audio(path, persisted=lambda: dict(DISK)))
        s.clock = clock
        step(s)  # il primo giro del servizio
        return s

    audio.Audio(path).stereo()  # si guardava un canale...
    kodi_saves()  # ...Kodi ha salvato lo stereo (uscita pulita durante il canale)
    kodi_starts()
    assert fake_kodi.kodi_settings == KODI  # rimesse, ma solo in memoria
    s = kodi_starts()  # chiuso da Android prima di salvarle: al riavvio di nuovo stereo...
    assert fake_kodi.kodi_settings == KODI  # ...e si rimettono ancora
    kodi_saves()  # finalmente salvate
    s.clock.t += service._AUDIO_RECHECK
    step(s)
    assert audio.Audio(path).saved() is None


def test_audio_all_uscita_da_kodi(svc, watching, sound):
    pass_to_kodi(svc, A)
    svc.started()
    play(svc, A)
    svc.shutdown()  # Kodi si chiude mentre si guarda
    assert fake_kodi.kodi_settings == KODI


def test_audio_kodi_non_risponde(svc, watching, sound):
    pass_to_kodi(svc, A)
    svc.started()
    play(svc, A)
    fake_kodi.jsonrpc["down"] = True
    play(svc, "")
    assert sound.saved() == {"audiooutput.passthrough": True}  # non rimesso: il file resta
    fake_kodi.jsonrpc["down"] = False
    play(svc, "", 30)
    assert fake_kodi.kodi_settings == STEREO  # non si riprova a ogni giro...
    play(svc, "", 31)
    assert fake_kodi.kodi_settings == KODI  # ...ma dopo un minuto


def start_channel(svc, path, cid, name="DAZN1"):
    """Un nostro canale passato a Kodi e partito (onAVStarted), poi riprodotto."""
    fake_kodi.window.update({"zawardoace.cid:" + path: cid,
                             "zawardoace.aperto": json.dumps({"t": svc.clock.t, "url": path, "nome": name})})
    svc.started()
    play(svc, path, 60)


def reopened():
    return [c[1] for c in fake_kodi.calls if c[0] == "builtin" and c[1].startswith("PlayMedia(")]


def test_riapre_un_canale_chiuso_da_solo(svc, watching):
    start_channel(svc, A, "cid-a")
    play(svc, "")  # Kodi senza dati per 20 s chiude lo stream...
    svc.playback_ended(by_itself=True)  # ...come finito, non come stop
    step(svc)
    assert reopened() == ['PlayMedia("plugin://plugin.video.zawardo-acestream/?azione=guarda&id=cid-a&nome=DAZN1")']
    assert ("close", 6888, "cid-a") in watching  # la diretta vecchia chiusa prima: si riparte con la riserva
    assert any("lo riapro" in c[1] for c in fake_kodi.calls if c[0] == "notification")
    step(svc)
    assert len(reopened()) == 1  # una volta sola


def test_non_riapre_una_trasmissione_finita(svc, watching, monkeypatch):
    monkeypatch.setattr(service.ace, "status", lambda port, cid, timeout=3: {"phase": "ended",
                                                                             "reason": "source_ended"})
    start_channel(svc, A, "cid-a")
    play(svc, "")
    svc.playback_ended(by_itself=True)
    step(svc)
    assert reopened() == []
    assert ("notification", "DAZN1: la trasmissione è finita") in fake_kodi.calls


def test_non_riapre_dopo_lo_stop(svc, watching):
    start_channel(svc, A, "cid-a")
    play(svc, "")
    svc.playback_ended()  # onPlayBackStopped: l'ha fermato l'utente
    step(svc)
    assert reopened() == []


def test_non_riapre_se_finisce_un_altro_video(svc, watching):
    start_channel(svc, A, "cid-a")
    play(svc, "/storage/emulated/0/film.mkv")  # poi un film
    svc.playback_ended(by_itself=True)  # finito il film
    step(svc)
    assert reopened() == []


def test_non_riapre_un_canale_mai_partito(svc, watching):
    fake_kodi.window.update({"zawardoace.cid:" + A: "cid-a",
                             "zawardoace.aperto": json.dumps({"t": svc.clock.t, "url": A, "nome": "DAZN1"})})
    svc.playback_ended(by_itself=True)  # onPlayBackError prima di onAVStarted
    step(svc)
    assert reopened() == [] and any("non l'ha fatto partire" in c[1] for c in fake_kodi.calls
                                    if c[0] == "notification")


def test_riapre_al_massimo_tre_volte(svc, watching):
    for _ in range(4):
        start_channel(svc, A, "cid-a")
        play(svc, "")
        svc.playback_ended(by_itself=True)
        step(svc)
    assert len(reopened()) == 3
    assert any("si chiude di continuo" in c[1] for c in fake_kodi.calls if c[0] == "notification")
    svc.clock.t += service._RESTART_WINDOW  # dopo un po' si riprova
    start_channel(svc, A, "cid-a")
    play(svc, "")
    svc.playback_ended(by_itself=True)
    step(svc)
    assert len(reopened()) == 4


def test_riapre_dopo_aver_chiuso_la_diretta_vecchia(svc, watching):
    start_channel(svc, A, "cid-a")

    class Busy:
        alive = True

        def is_alive(self):
            return self.alive

    play(svc, "")
    svc.playback_ended(by_itself=True)
    svc.stopper = busy = Busy()  # la chiusura nel motore non ha ancora finito
    step(svc)
    assert reopened() == []  # se no il canale nuovo prenderebbe la diretta vecchia, senza riserva
    busy.alive = False
    step(svc)
    assert len(reopened()) == 1


def test_motore_di_prova(svc):
    ask(svc)  # acceso, nessuno guarda: si spegne e si installa
    fake_kodi.window["zawardoace.motore_file"] = json.dumps({"file": "/sdcard/outpace", "versione": "1.4.0-main"})
    step(svc)
    assert svc.engine.calls[-2:] == [("stop",), ("install_file", "1.4.0-main", "/sdcard/outpace", 6888)]
    assert ("notification", "Motore 1.4.0-main in uso") in fake_kodi.calls
    svc.engine.fail = "file"
    fake_kodi.window["zawardoace.motore_file"] = json.dumps({"file": "/sdcard/x", "versione": "1.4.0-main"})
    step(svc)
    assert ("notification", "il file non è un motore per questo sistema") in fake_kodi.calls


def test_motore_di_prova_non_mentre_si_guarda(svc, watching):
    play(svc, A)
    fake_kodi.window["zawardoace.motore_file"] = json.dumps({"file": "/sdcard/outpace", "versione": "1.4.0-main"})
    play(svc, A, 10)
    assert "zawardoace.motore_file" in fake_kodi.window and svc.engine.on  # aspetta la fine della visione
    play(svc, "")
    assert svc.engine.calls[-1][0] == "install_file"


def test_riquadro_nella_schermata_del_lettore(svc, watching, monkeypatch):
    asked = []
    monkeypatch.setattr(service.ace, "status", lambda port, cid, timeout=3: asked.append(cid) or {
        "bitrate": 6e6, "uploaded": 1048576, "recovery": {"active_upstreams": 8}, "lag": {"head_pieces": 0}})
    fake_kodi.window["zawardoace.cid:" + A] = "cid-a"
    fake_kodi.labels["Player.CacheLevel"] = "100"
    play(svc, A)
    assert asked == ["cid-a"] and fake_kodi.added == {}  # schermata chiusa: il grafico raccoglie, il riquadro no
    fake_kodi.conditions.add("Window.IsActive(videoosd)")
    play(svc, A, 0.5)
    assert asked == ["cid-a"]  # al massimo una volta al secondo
    play(svc, A, 0.5)
    box = fake_kodi.added[osd.FULLSCREEN_VIDEO][1]
    assert len(asked) == 2 and "Peer: 8 attivi" in box.text and "100%" in box.text
    fake_kodi.labels["Player.CacheLevel"] = "40"
    play(svc, A, 1)
    assert len(asked) == 3 and "Mando ai peer: 0,0 Mbit/s" in box.text and "40%" in box.text
    fake_kodi.conditions.add("Player.Caching")  # Kodi fermo: la riga in fondo subito
    play(svc, A, 1)
    assert fake_kodi.added[osd.FULLSCREEN_VIDEO][-1].text == osd.KODI_WAITING
    assert [kodi for _, kodi in svc.flow.columns] == [100, 100, 40, osd.FROZEN]  # una colonna al secondo
    play(svc, "")  # fine visione: via
    assert fake_kodi.added[osd.FULLSCREEN_VIDEO] == []
    play(svc, B)
    assert svc.flow.columns == [(None, osd.FROZEN)]  # un altro canale: grafico nuovo


def test_attesa_dalle_impostazioni(svc):
    fake_kodi.settings["attesa"] = "120"
    ask(svc)
    svc.clock.t += 100
    step(svc)
    assert svc.engine.on


def test_controllo_aggiornamenti(svc, monkeypatch):
    notes = []
    monkeypatch.setattr(fake_kodi.Dialog, "notification", lambda self, h, text, *a: notes.append(text))
    step(svc)
    assert svc.engine.calls == []  # appena partito Kodi: aspetta
    svc.clock.t += service._FIRST_UPDATE
    step(svc)
    assert svc.engine.calls == [("update", False)]
    step(svc)
    assert len(svc.engine.calls) == 1  # il prossimo tra un giorno
    svc.engine.fail = "update"
    fake_kodi.window["zawardoace.aggiorna"] = "1"  # dalle impostazioni: subito, con l'esito
    step(svc)
    assert svc.engine.calls[-1] == ("update", True) and notes == ["niente rete"]
    assert svc.next_update == svc.clock.t + service._UPDATE_RETRY


def test_uscita_da_kodi(svc):
    ask(svc)
    svc.shutdown()
    assert not svc.engine.on and "zawardoace.porta" not in fake_kodi.window


def test_resti_della_prova(tmp_path):
    root = tmp_path / "files" / "zawardo-acestream"
    (tmp_path / "files" / "outpace-probe" / "1.4.0").mkdir(parents=True)
    service.remove_probe(str(root))
    assert not (tmp_path / "files" / "outpace-probe").exists()


def test_porta_sul_router_dalle_impostazioni(svc):
    ask(svc)
    assert svc.engine.port_mapping is False  # di serie spenta
    svc.engine.on = False
    fake_kodi.settings["upnp"] = "true"
    ask(svc, "r2")
    assert svc.engine.port_mapping is True


def test_canale_che_non_trasmette():
    assert "non sta trasmettendo" in service.not_started_message("pimpletv.ru", {"recovery": {"stale_teardowns": 2}})
    assert "non sta trasmettendo" in service.not_started_message("X", {"phase": "ended"})
    assert service.not_started_message("DAZN1", {"recovery": {"stale_teardowns": 0}}) == \
        "DAZN1: Kodi non l'ha fatto partire, riprova"
    assert service.not_started_message("DAZN1", {}).endswith("riprova")


def test_non_partito_perche_il_canale_non_trasmette(svc, watching, monkeypatch):
    """Lo stato del motore si legge prima di chiudere la diretta (dopo, il motore non la conosce più)."""
    import json
    notes, closed = [], []
    monkeypatch.setattr(fake_kodi.Dialog, "notification", lambda self, h, text, *a: notes.append(text))
    monkeypatch.setattr(service.ace, "stat", lambda url: {})
    monkeypatch.setattr(service.ace, "status", lambda port, cid, timeout=3: {} if closed else {
        "recovery": {"stale_teardowns": 1}})
    monkeypatch.setattr(service.ace, "close", lambda port, cid: closed.append(cid))
    fake_kodi.window.update({"zawardoace.cid:" + A: "cid-p", "zawardoace.aperto": json.dumps(
        {"t": svc.clock.t, "url": A, "nome": "pimpletv.ru", "stat": "s"})})
    play(svc, A)  # Kodi lo sta aprendo
    svc.player.file = ""
    svc.playback_ended(by_itself=True)  # Kodi torna alla lista senza averlo fatto partire
    svc.reporter.join(5)
    assert notes and "non sta trasmettendo" in notes[0]


def test_non_riapre_un_canale_che_non_trasmette(svc, watching, monkeypatch):
    """Kodi suona gli ultimi pezzi e si ferma: la punta non è mai avanzata, nemmeno con il gruppo dei peer rifatto."""
    head = {"v": 32962727}
    monkeypatch.setattr(service.ace, "status", lambda port, cid, timeout=3: {
        "livepos": {"pos": 32962717, "buffer_pieces": 0}, "lag": {"head": head["v"]},
        "recovery": {"stale_teardowns": 1}})
    notes = []
    monkeypatch.setattr(fake_kodi.Dialog, "notification", lambda self, h, text, *a: notes.append(text))
    start_channel(svc, A, "cid-a", "pimpletv.ru")
    for _ in range(30):
        play(svc, A, 1)
    play(svc, "")
    svc.playback_ended(by_itself=True)
    assert svc.to_restart is None and "non sta trasmettendo" in notes[-1]
    head["v"] += 80  # un canale vero con i peer indietro: il gruppo nuovo trova la punta più avanti
    start_channel(svc, B, "cid-b", "SkySP PL")
    for _ in range(30):
        play(svc, B, 1)
        head["v"] += 1
    play(svc, "")
    svc.playback_ended(by_itself=True)
    assert svc.to_restart and svc.to_restart["nome"] == "SkySP PL"  # si riapre


def test_non_partito_con_la_sessione_gia_chiusa(svc, watching, monkeypatch):
    """Quando Kodi rinuncia il motore può aver già chiuso la sessione: vale lo stato letto mentre Kodi apriva."""
    import json
    notes, session = [], {"open": True}
    monkeypatch.setattr(fake_kodi.Dialog, "notification", lambda self, h, text, *a: notes.append(text))
    monkeypatch.setattr(service.ace, "stat", lambda url: {})
    monkeypatch.setattr(service.ace, "status", lambda port, cid, timeout=3: {
        "recovery": {"stale_teardowns": 2}} if session["open"] else {})
    fake_kodi.window.update({"zawardoace.cid:" + A: "cid-e", "zawardoace.aperto": json.dumps(
        {"t": svc.clock.t, "url": A, "nome": "Eleven Sports 1 [BE]", "stat": "s"})})
    for _ in range(5):
        play(svc, "", 1)  # Kodi lo sta aprendo
    session["open"] = False  # il motore ha chiuso la sessione
    svc.playback_ended(by_itself=True)
    svc.reporter.join(5)
    assert "non sta trasmettendo" in notes[-1]
