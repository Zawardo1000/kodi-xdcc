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
    stopped = []
    monkeypatch.setattr(ace, "stop", stopped.append)
    return {"stats": stats, "stopped": stopped}


def st(status, peers=0, downloaded=0, speed=0):
    return {"status": status, "peers": peers, "speed_down": speed, "downloaded": downloaded}


def test_menu(addon):
    addon.router("")
    labels = [item.label for _, item, _ in listed()]
    assert labels == ["Preferiti", "Cronologia", "Importa link (pagina, lista M3U, testo)",
                      "Motore Outpace: solo su Android", "Apri un ID o un link (prova)", "Impostazioni"]


def test_guarda(addon, engine_on):
    engine_on["stats"].extend([st("prebuf"), st("dl", 3, 512 * 1024, 300), st("dl", 5, 3 * 1024 * 1024, 700)])
    addon.router(f"?azione=guarda&id={ID1}")
    ok, item = resolved()
    assert ok and item.path == STREAM["playback_url"] and item.mime == "video/mp2t"
    assert item.props["contentlookup"] is False and item.tag.info["title"] == "Canale dal motore"
    updates = [c[2] for c in fake_kodi.calls if c[0] == "update"]
    assert any("Cerco i peer" in u for u in updates) and any("Peer: 3" in u for u in updates)
    assert fake_kodi.window["zawardoace.cmd:" + STREAM["playback_url"]] == STREAM["command_url"]  # per il servizio
    assert [(e["id"], e["nome"]) for e in addon.store().history()] == [(ID1, "Canale dal motore")]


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
    assert addon.store().history() == []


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
