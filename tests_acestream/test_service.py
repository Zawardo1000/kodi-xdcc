"""Il servizio: accende il motore quando l'addon lo chiede (scaricandolo la prima volta), risponde con la porta o
l'errore, lo spegne quando nessuno guarda più, ferma lo stream a fine visione, controlla gli aggiornamenti."""
import pytest

import fake_kodi
import service
from resources.lib import engine


class FakeEngine:
    def __init__(self, installed=True, fail=None):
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


def test_prima_volta_si_scarica(svc):
    svc.engine = FakeEngine(installed=False)
    w = ask(svc)
    assert svc.engine.calls == [("update", True), ("start", 6888)] and w["stato"] == "pronto"


def test_errore_all_addon(svc):
    svc.engine = FakeEngine(fail="start")
    w = ask(svc)
    assert w["stato"] == "errore" and "non parte" in w["messaggio"] and w["risposta"] == "r1"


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


def test_video_non_nostri(svc, watching):
    play(svc, "/storage/emulated/0/film.mkv", 60)  # un altro video: il motore non serve
    assert not svc.engine.on and watching == []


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
