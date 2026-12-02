"""L'addon: menu, visione (motore dal servizio, attesa dei primi dati, video come MPEG-TS, cronologia col titolo del
motore), annullamento ed errori, preferiti e cronologia col menu tenendo premuto OK, importazione dei link, indirizzi
nella forma di Horus."""
import pytest

import fake_kodi
from conftest import ID1, ID2, ID3, listed, resolved
from resources.lib import ace

STREAM = {"playback_url": "http://127.0.0.1:6888/ace/r/abc", "stat_url": "http://127.0.0.1:6888/ace/stat/abc",
          "command_url": "http://127.0.0.1:6888/ace/cmd/abc", "title": "Canale dal motore", "is_live": True}


@pytest.fixture
def engine_on(addon, monkeypatch):
    """Il servizio risponde subito "pronto" sulla 6888; lo stato dello stream da una lista di risposte."""
    monkeypatch.setattr(addon, "request_engine", lambda dialog: 6888)
    stats = []
    monkeypatch.setattr(ace, "start_stream", lambda port, cid: dict(STREAM))
    monkeypatch.setattr(ace, "stat", lambda url: stats.pop(0) if len(stats) > 1 else stats[0])
    stopped, closed = [], []
    monkeypatch.setattr(ace, "stop", stopped.append)
    monkeypatch.setattr(ace, "close", lambda port, cid: closed.append((port, cid)))
    return {"stats": stats, "stopped": stopped, "closed": closed}


def st(status, peers=0, downloaded=0, speed=0):
    return {"status": status, "peers": peers, "speed_down": speed, "downloaded": downloaded}


def test_menu(addon):
    addon.router("")
    labels = [item.label for _, item, _ in listed()]
    assert labels == ["Live soccer", "Preferiti", "Preferiti da Telegram", "Cronologia", "Importa link (pagina, lista M3U, testo)",
                      "Motore Outpace: si scarica alla prima visione", "Apri un ID o un link (prova)", "Impostazioni"]


def test_guarda(addon, engine_on):
    engine_on["stats"].extend([st("prebuf"), st("dl", 3, 512 * 1024, 300), st("dl", 5, 3 * 1024 * 1024, 700)])
    addon.router(f"?azione=guarda&id={ID1}")
    ok, item = resolved()
    assert ok and item.path == STREAM["playback_url"] and item.mime == "video/mp2t"
    assert item.props["contentlookup"] is False and item.tag.info["title"] == "Canale dal motore"
    updates = [c[2] for c in fake_kodi.calls if c[0] == "update"]
    assert any("Cerco i peer" in u for u in updates) and any("Peer: 3" in u for u in updates)
    assert fake_kodi.window["zawardoace.cmd:" + STREAM["playback_url"]] == STREAM["command_url"]  # per il servizio
    assert fake_kodi.window["zawardoace.cid:" + STREAM["playback_url"]] == ID1
    import json
    opened = json.loads(fake_kodi.window["zawardoace.aperto"])  # il servizio controlla che Kodi lo faccia partire
    assert opened["url"] == STREAM["playback_url"] and opened["nome"] == "Canale dal motore"
    assert [(e["id"], e["nome"]) for e in addon.store().history()] == [(ID1, "Canale dal motore")]
    # niente passthrough, con quello di Kodi salvato per il servizio
    assert fake_kodi.kodi_settings == {"audiooutput.passthrough": False, "audiooutput.channels": 8}  # solo quello
    assert json.load(open(addon.profile_path("audio.json"))) == {"audiooutput.passthrough": True}


def test_guarda_anche_se_kodi_non_cambia_l_audio(addon, engine_on):
    fake_kodi.jsonrpc["down"] = True
    engine_on["stats"].append(st("dl", 5, 3 * 1024 * 1024))
    addon.router(f"?azione=guarda&id={ID1}")
    assert resolved()[0]  # il canale parte lo stesso, col suo audio di sempre


def test_guarda_col_nome_dei_preferiti(addon, engine_on):
    addon.store().add_favorites([("Il mio canale", ID1)])
    engine_on["stats"].append(st("dl", 5, 3 * 1024 * 1024))
    addon.router(f"?azione=guarda&id={ID1}")
    assert resolved()[1].tag.info["title"] == "Il mio canale"
    assert addon.store().history()[0]["nome"] == "Il mio canale"


def test_annullato_mentre_aspetta(addon, engine_on):
    engine_on["stats"].append(st("prebuf"))
    fake_kodi.answers["canceled"] = [False, True]
    addon.router(f"?azione=guarda&id={ID1}")
    assert resolved()[0] is False and engine_on["stopped"] == [STREAM["command_url"]]
    assert engine_on["closed"] == [(6888, ID1)]  # la diretta si chiude: riaprendola si riparte con la riserva
    assert addon.store().history() == []


def test_annullato_lo_stesso_canale_che_va(addon, engine_on, monkeypatch):
    playing = "http://127.0.0.1:6888/ace/r/vecchio"
    fake_kodi.window["zawardoace.cid:" + playing] = ID1
    monkeypatch.setattr(fake_kodi.Player, "isPlaying", lambda self: True)
    monkeypatch.setattr(fake_kodi.Player, "getPlayingFile", lambda self: playing)
    engine_on["stats"].append(st("prebuf"))
    fake_kodi.answers["canceled"] = [False, True]
    addon.router(f"?azione=guarda&id={ID1}")  # lo stesso canale riaperto mentre lo si guarda, poi annullato
    assert engine_on["stopped"] == [STREAM["command_url"]] and engine_on["closed"] == []  # quello che va resta


def test_nessun_dato(addon, engine_on, monkeypatch):
    engine_on["stats"].append(st("prebuf"))
    clock = [0.0]
    monkeypatch.setattr(addon.time, "time", lambda: clock[0])
    monkeypatch.setattr(fake_kodi.Monitor, "waitForAbort", lambda self, s: clock.__setitem__(0, clock[0] + s))
    addon.router(f"?azione=guarda&id={ID1}")
    assert resolved()[0] is False and any("nessun dato" in c[1] for c in fake_kodi.calls if c[0] == "ok")


def test_scarica_piano_ma_scarica(addon, engine_on, monkeypatch):
    """Pochi dati ma che arrivano: dopo _READY_AFTER secondi si apre lo stesso (il player bufferizza)."""
    engine_on["stats"].append(st("dl", 2, 100 * 1024, 50))
    clock = [0.0]
    monkeypatch.setattr(addon.time, "time", lambda: clock[0])
    monkeypatch.setattr(fake_kodi.Monitor, "waitForAbort", lambda self, s: clock.__setitem__(0, clock[0] + s))
    addon.router(f"?azione=guarda&id={ID1}")
    assert resolved()[0] is True


def test_motore_che_non_parte(addon, monkeypatch):
    def fail(dialog):
        raise addon.engine.EngineError("il motore 1.4.0 non parte")

    monkeypatch.setattr(addon, "request_engine", fail)
    addon.router(f"?azione=guarda&id={ID1}")
    assert resolved()[0] is False and ("ok", "il motore 1.4.0 non parte") in fake_kodi.calls


def test_richiesta_al_servizio(addon, monkeypatch):
    """L'addon scrive la richiesta, il servizio (finto) risponde con la porta; con un errore, il suo messaggio."""
    def service_turn(self, seconds):
        w = fake_kodi.window
        if w.get("zawardoace.richiesta") and w.get("zawardoace.risposta") != w["zawardoace.richiesta"]:
            w.update({"zawardoace.stato": answer["stato"], "zawardoace.porta": "6888",
                      "zawardoace.messaggio": answer["messaggio"], "zawardoace.risposta": w["zawardoace.richiesta"]})
        return False

    monkeypatch.setattr(fake_kodi.Monitor, "waitForAbort", service_turn)
    answer = {"stato": "pronto", "messaggio": ""}
    assert addon.request_engine(fake_kodi.DialogProgress()) == 6888 and fake_kodi.window["zawardoace.vivo"]
    answer.update(stato="errore", messaggio="motore non ancora scaricato")
    with pytest.raises(addon.engine.EngineError, match="non ancora scaricato"):
        addon.request_engine(fake_kodi.DialogProgress())


def test_preferiti_e_cronologia(addon):
    s = addon.store()
    s.add_favorites([("Uno", ID1)])
    s.add_history(ID2, "Due")
    s.add_history(ID1, "Uno")
    addon.router("?azione=preferiti")
    url, item, is_folder = listed()[0]
    assert item.label == "Uno" and item.props["IsPlayable"] == "true" and not is_folder and f"id={ID1}" in url
    assert [label for label, _ in item.props["menu"]] == ["Rinomina", "Togli dai preferiti"]  # da solo: niente spostare
    addon.router("?azione=cronologia")
    menus = {item.label: [label for label, _ in item.props["menu"]] for _, item, _ in listed()}
    assert menus["Due"][0] == "Aggiungi ai preferiti" and "Aggiungi ai preferiti" not in menus["Uno"]
    addon.router(f"?azione=pref_aggiungi&id={ID2}&nome=Due")
    assert [e["id"] for e in s.favorites()] == [ID1, ID2]
    addon.router("?azione=preferiti")
    menus = [[label for label, _ in item.props["menu"]] for _, item, _ in listed()]
    assert menus == [["Rinomina", "Sposta giù", "Togli dai preferiti"], ["Rinomina", "Sposta su", "Togli dai preferiti"]]
    addon.router(f"?azione=pref_sposta&id={ID2}&dove=su")
    assert [e["id"] for e in s.favorites()] == [ID2, ID1] and ("builtin", "Container.Refresh") in fake_kodi.calls
    fake_kodi.answers["input"] = "Nuovo nome"
    addon.router(f"?azione=pref_rinomina&id={ID1}")
    addon.router(f"?azione=pref_togli&id={ID2}")
    assert [(e["nome"], e["id"]) for e in s.favorites()] == [("Nuovo nome", ID1)]
    fake_kodi.answers["yesno"] = True
    addon.router("?azione=cron_svuota")
    assert s.history() == []


def test_importa(addon, tmp_path):
    page = tmp_path / "pagina.html"
    page.write_text(f"""<table><tr title="Canale Uno"><td>Canale Uno</td><td><a href="acestream://{ID1}">play</a></td></tr>
<tr title="Canale Due"><td>Canale Due</td><td><a href="acestream://{ID2}">play</a></td></tr>
<tr><td><a href="acestream://{ID3}">play</a></td></tr></table>""", encoding="utf-8")
    addon.store().add_favorites([("Già mio", ID2)])
    fake_kodi.answers.update({"browse": str(page), "multiselect": [0, 2]})
    addon.router("?azione=importa")
    shown = next(c for c in fake_kodi.calls if c[0] == "multiselect")
    assert shown[2] == ["Canale Uno", "Canale Due  (già nei preferiti)", "Canale cccccccc"]
    assert shown[3] == [0, 2]  # già spuntati quelli nuovi
    assert [(e["nome"], e["id"]) for e in addon.store().favorites()] == [
        ("Già mio", ID2), ("Canale Uno", ID1), ("Canale cccccccc", ID3)]
    assert ("notification", "2 aggiunti ai preferiti") in fake_kodi.calls


def test_importa_file_senza_link(addon, tmp_path):
    (tmp_path / "vuoto.txt").write_text("niente qui", encoding="utf-8")
    fake_kodi.answers["browse"] = str(tmp_path / "vuoto.txt")
    addon.router("?azione=importa")
    assert ("ok", "Nel file non ci sono link Ace Stream.") in fake_kodi.calls


def test_apri_un_id(addon):
    fake_kodi.answers["input"] = f"guarda qui acestream://{ID3}"
    addon.router("?azione=apri")
    assert ("play", f"plugin://plugin.video.zawardo-acestream/?azione=guarda&id={ID3}") in fake_kodi.calls


def test_indirizzi_come_horus(addon, monkeypatch):
    seen = []
    monkeypatch.setattr(addon, "watch", lambda cid, name="": seen.append((cid, name)))
    addon.router(f"?action=play&url=acestream://{ID1}&title=Partita")
    addon.router(f"?action=play&id={ID2.upper()}")
    assert seen == [(ID1, "Partita"), (ID2, "")]


class FakeRemote:
    """Il server finto: la lista condivisa (o un errore) e il collegamento (risposte in fila)."""

    def __init__(self, data=None, error=None, pair_answers=()):
        self.data, self.error, self.pair_answers, self.calls = data, error, list(pair_answers), []

    def ace_list(self):
        self.calls.append("lista")
        if self.error:
            raise self.error
        return self.data

    def pair_start(self, device):
        self.calls.append(("inizio", device))
        return {"codice": "ABC123", "token": "t", "scade_tra": 600}

    def pair_status(self, code, token):
        return self.pair_answers.pop(0)


@pytest.fixture
def server(addon, monkeypatch):
    fake = FakeRemote({"lista": f"Uno acestream://{ID1}\nDue acestream://{ID2}", "file": "canali.txt",
                       "aggiornata": "29/11/2026 09:10"})
    monkeypatch.setattr(addon, "remote", lambda with_key=True: fake)
    fake_kodi.settings["chiave"] = "k"
    return fake


def test_telegram_non_collegato(addon):
    addon.router("?azione=telegram")
    assert [item.label for _, item, _ in listed()] == ["Collega a Telegram (codice da mandare al bot)"]


def test_telegram_lista(addon, server):
    addon.store().add_favorites([("Già mio", ID2)])
    addon.router("?azione=telegram")
    items = listed()
    assert [item.label for _, item, _ in items] == ["Uno", "Due", "Aggiorna da Telegram · aggiornata il 29/11/2026 09:10"]
    assert items[0][1].props["IsPlayable"] == "true" and f"id={ID1}" in items[0][0]
    assert [label for label, _ in items[0][1].props["menu"]] == ["Aggiungi ai preferiti"]
    assert items[1][1].props["menu"] == []  # già nei preferiti
    addon.router("?azione=telegram")  # entro un'ora: dalla memoria, senza chiedere al server
    assert server.calls == ["lista"]
    addon.router("?azione=telegram_aggiorna")
    assert server.calls == ["lista", "lista"]


def test_telegram_server_che_non_risponde(addon, server):
    addon.router("?azione=telegram")
    server.error = addon.remote_lib.RemoteError(0, "Server non raggiungibile (timeout)")
    addon.router("?azione=telegram_aggiorna")
    assert [item.label for _, item, _ in listed()][:2] == ["Uno", "Due"]  # l'ultima lista letta
    assert ("notification", "Server non raggiungibile (timeout)") in fake_kodi.calls
    server.error = addon.remote_lib.RemoteError(401, "Kodi non collegato")
    addon.router("?azione=telegram_aggiorna")
    assert [item.label for _, item, _ in listed()][-1] == "Collega a Telegram"


def test_telegram_lista_vuota(addon, server):
    server.data = {"lista": "", "file": "", "aggiornata": ""}
    addon.router("?azione=telegram")
    assert [item.label for _, item, _ in listed()] == [
        "Nessuna lista: la caricano gli amministratori del bot (/xdcc ace)", "Aggiorna da Telegram"]


def test_collega_a_telegram(addon, server):
    fake_kodi.settings["chiave"] = ""
    fake_kodi.labels["System.FriendlyName"] = "Xiaomi (192.168.0.99)"
    server.pair_answers = [{"stato": "attesa"}, {"stato": "ok", "chiave": "nuova", "utente": 42}]
    addon.router("?azione=collega")
    assert fake_kodi.settings["chiave"] == "nuova" and fake_kodi.settings["utente_telegram"] == "42"
    assert server.calls[0] == ("inizio", "Zawardo AceStream · Xiaomi")  # senza l'IP di casa
    assert ("notification", "Collegato a Telegram") in fake_kodi.calls
    assert any("/xdcc kodi ABC123" in c[1] for c in fake_kodi.calls if c[0] == "progress")


def test_collega_codice_scaduto(addon, server):
    server.pair_answers = [{"stato": "scaduto"}]
    addon.router("?azione=collega")
    assert ("ok", "Codice scaduto: riprova da «Collega a Telegram».") in fake_kodi.calls


def test_menu_con_telegram(addon):
    addon.router("")
    assert [item.label for _, item, _ in listed()][:4] == ["Live soccer", "Preferiti", "Preferiti da Telegram", "Cronologia"]


# ---- Live soccer ----

LIVE_PAGE = (
    '<td colspan=2><table><tr><td><a class="live" href="/enx/eventinfo/677027029__/">Roma &ndash; Monza</a><br>'
    '<span class="evdesc">29 November at 18:00<br>(Italy. Serie A)</span></td></tr></table></td>'
    '<td colspan=2><table><tr><td><span class="date">Como &ndash; Juventus</span><br>'
    '<span class="evdesc">29 November at 20:45<br>(Italy. Serie A)</span></td></tr></table></td>')
MATCH_PAGE = (
    '<table class="lnktbj"><tr><td><img title="Polish" width=16 src="/img/linkflag/8.png"></td>'
    '<td class="bitrate">8000kbps</td><td><div>&nbsp;95<span class="pc">%</span></div></td>'
    f'<td><a href="acestream://{ID1}"></a></td></tr></table>'
    '<table class="lnktbj"><tr><td><img title="Russian" width=16 src="/img/linkflag/1.png"></td>'
    '<td class="bitrate">2500kbps</td><td><div>&nbsp;60<span class="pc">%</span></div></td>'
    f'<td><a href="acestream://{ID2}"></a></td></tr></table>')


@pytest.fixture
def livetv_site(addon, monkeypatch):
    """LiveTV finto: la Serie A ha la pagina LIVE_PAGE, le altre competizioni niente; è il 29 novembre."""
    import time
    fetched = []

    def fetch(url, accept=None, progress=None, timeout=30):
        fetched.append(url)
        if url == "https://livetv.sx/enx/competitions/11/":
            return LIVE_PAGE.encode()
        if url.startswith("https://livetv.sx/enx/eventinfo/677027029"):
            return MATCH_PAGE.encode()
        if url.startswith("https://livetv.sx/enx/competitions/"):
            return b"<html></html>"
        raise OSError("niente")

    monkeypatch.setattr(addon.engine, "open_url", fetch)
    monkeypatch.setattr(addon.time, "localtime", lambda *a: time.struct_time((2026, 11, 29, 17, 30, 0, 6, 333, 0)))
    return fetched


def test_live_soccer_partite_di_oggi(addon, livetv_site):
    addon.router("?azione=livetv")
    items = listed()
    assert [item.label for _, item, _ in items] == ["18:00  Roma – Monza  ·  Serie A",
                                                   "20:45  Como – Juventus  ·  Serie A  (ancora senza pagina)",
                                                   "Aggiorna"]
    url, _, is_folder = items[0]
    assert is_folder and "azione=livetv_partita" in url and "eventinfo%2F677027029" in url
    assert len(livetv_site) == 7  # una pagina per competizione
    addon.router("?azione=livetv")  # tornando indietro da una partita: dalla copia, senza rileggere il sito
    assert len(livetv_site) == 7 and len(listed()) == 3


def test_live_soccer_aggiorna(addon, livetv_site):
    addon.router("?azione=livetv")
    addon.router("?azione=livetv_aggiorna")
    assert ("builtin", "Container.Refresh") in fake_kodi.calls
    addon.router("?azione=livetv")
    assert len(livetv_site) == 14  # riletto


def test_live_soccer_link_di_una_partita(addon, livetv_site):
    addon.store().add_history(ID2, "Canale russo")  # già guardato con un suo nome
    addon.router("?azione=livetv_partita&pagina=https%3A%2F%2Flivetv.sx%2Fenx%2Feventinfo%2F677027029__%2F"
                 "&nome=Roma+%E2%80%93+Monza")
    items = listed()
    assert [item.label for _, item, _ in items] == ["Polish · 8000 kbps · 95%",
                                                   "Canale russo · Russian · 2500 kbps · 60%", "Aggiorna i link"]
    url, item, is_folder = items[0]
    assert not is_folder and item.props["IsPlayable"] == "true"
    assert f"id={ID1}" in url and "nome=" not in url  # nella cronologia il nome del canale, non della partita
    menu = dict(item.props["menu"])
    assert "nome=Polish+%C2%B7+Roma+%E2%80%93+Monza" in menu["Aggiungi ai preferiti"]
    assert "nome=Canale+russo" in dict(items[1][1].props["menu"])["Aggiungi ai preferiti"]  # il nome che ha già


def test_live_soccer_link_tenuti_e_riletti(addon, livetv_site):
    """Tornando da un canale Kodi rifà la lista: i link non si rileggono da LiveTV per LIVETV_LINKS_EVERY secondi."""
    page = "?azione=livetv_partita&pagina=https%3A%2F%2Flivetv.sx%2Fenx%2Feventinfo%2F677027029__%2F"
    addon.router(page)
    first = [item.label for _, item, _ in listed()]
    fake_kodi.calls.clear()
    addon.router(page)
    assert [item.label for _, item, _ in listed()] == first and len(livetv_site) == 1  # dalla copia
    refresh_url = listed()[-1][0]
    assert "azione=livetv_partita_aggiorna" in refresh_url and "pagina=" in refresh_url
    addon.router("?" + refresh_url.split("?", 1)[1])  # «Aggiorna i link»
    assert ("builtin", "Container.Refresh") in fake_kodi.calls
    addon.router(page)
    assert len(livetv_site) == 2  # riletta


def test_moduli_pesanti_solo_quando_servono(addon, tmp_path, monkeypatch):
    """_Lazy: il modulo si carica solo al primo uso, una volta sola anche con più thread insieme (Live soccer legge le
    competizioni in parallelo: con LazyLoader di Python 3.11 alcune fallivano)."""
    import sys
    import threading
    (tmp_path / "zz_pesante.py").write_text("import builtins, time\ntime.sleep(0.2)\nbuiltins.zz_volte += 1\n"
                                            "VALORE = 7\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    import builtins
    builtins.zz_volte = 0
    module = addon._Lazy("zz_pesante")
    assert builtins.zz_volte == 0  # ancora niente
    seen, errors = [], []

    def use():
        try:
            seen.append(module.VALORE)
        except Exception as e:  # noqa: BLE001 (qui si vuole vedere qualsiasi errore)
            errors.append(e)

    threads = [threading.Thread(target=use) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert errors == [] and seen == [7] * 8 and builtins.zz_volte == 1
    del sys.modules["zz_pesante"], builtins.zz_volte


def test_live_soccer_gia_nei_preferiti(addon, livetv_site):
    addon.store().add_favorites([("Eleven 2", ID1)])
    addon.router("?azione=livetv_partita&pagina=https%3A%2F%2Flivetv.sx%2Fenx%2Feventinfo%2F677027029__%2F")
    first = listed()[0][1]
    assert first.label == "Eleven 2 · Polish · 8000 kbps · 95%" and "Aggiungi ai preferiti" not in dict(
        first.props.get("menu", []))


def test_live_soccer_partita_senza_link(addon, livetv_site, monkeypatch):
    monkeypatch.setattr(addon.engine, "open_url", lambda url, **kw: b"<html>niente</html>")
    addon.router("?azione=livetv_partita&pagina=https%3A%2F%2Flivetv.sx%2Fenx%2Feventinfo%2F677488134__%2F")
    labels = [item.label for _, item, _ in listed()]
    assert len(labels) == 1 and labels[0].startswith("Ancora nessun link Ace Stream")


def test_live_soccer_solo_pagine_del_sito(addon, livetv_site):
    addon.router("?azione=livetv_partita&pagina=file%3A%2F%2F%2Fdata%2Fsegreto")
    assert livetv_site == [] and [item.label for _, item, _ in listed()] == ["Pagina non di LiveTV"]


def test_guardato_da_live_soccer_tiene_il_nome_vecchio(addon, engine_on):
    addon.store().add_history(ID1, "Eleven Sports 2 HD [PL]")
    addon.store().add_history(ID2, "Altro")
    engine_on["stats"].append(st("dl", 5, 3 * 1024 * 1024))
    addon.router(f"?azione=guarda&id={ID1}")  # dalla pagina della partita: senza nome
    assert [(e["id"], e["nome"]) for e in addon.store().history()] == [(ID1, "Eleven Sports 2 HD [PL]"),
                                                                      (ID2, "Altro")]  # in cima, senza doppioni


def test_live_soccer_col_dns_di_quad9(addon, livetv_site, monkeypatch):
    import contextlib
    opened = []

    @contextlib.contextmanager
    def resolving(log=None):
        opened.append("quad9")
        yield

    monkeypatch.setattr(addon.dns, "resolving", resolving)
    addon.router("?azione=livetv")
    addon.router("?azione=livetv_partita&pagina=https%3A%2F%2Flivetv.sx%2Fenx%2Feventinfo%2F677027029__%2F")
    assert opened == ["quad9", "quad9"]  # la lista e la partita
    fake_kodi.settings["livetv_dns"] = "false"  # spento nelle impostazioni: il DNS di sistema
    addon.router("?azione=livetv_aggiorna")
    addon.router("?azione=livetv")
    assert opened == ["quad9", "quad9"]


def test_motore_di_prova_dal_comando_nascosto(addon):
    addon.router("?azione=motore_file&file=%2Fsdcard%2Foutpace&versione=1.4.0-main")
    import json
    assert json.loads(fake_kodi.window["zawardoace.motore_file"]) == {"file": "/sdcard/outpace",
                                                                     "versione": "1.4.0-main"}
