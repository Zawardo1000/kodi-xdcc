"""Il riquadro nella schermata del lettore: le righe dallo stato del motore (peer, velocità, quanto si è dietro la
diretta, quanto si manda, cambi di peer, fermo) e i controlli aggiunti alla finestra del video, visibili solo con la
schermata del lettore aperta, tolti a fine visione."""
import sys

import fake_kodi
from resources.lib import osd

STATE = {"bitrate": 6419208, "uploaded": 12 * 1048576, "stalled": False,
         "lag": {"head_pieces": 0, "head_ms": None},
         "recovery": {"active_upstreams": 8, "upstream_reconnects": 3, "stale_teardowns": 0}}


def test_righe():
    assert osd.lines(STATE, 40000, "1.5.0", 104) == [
        "Zawardo AceStream · motore 1.5.0", "Peer attivi: 8", "Scarico: 6,4 Mbit/s",
        "Arrivo dati: 104% (100% = al passo)", "Diretta: in punta",
        "Mando ai peer: 0,3 Mbit/s, 12,0 MB in tutto", "Peer cambiati: 3 · gruppo rifatto: 0"]


def test_indietro_e_fermo():
    state = dict(STATE, stalled=True, lag={"head_pieces": 5, "head_ms": 6400})
    rows = osd.lines(state, None)
    assert rows[3] == "Arrivo dati: -"  # i primi 15 secondi
    assert rows[4] == "Diretta: 5 pezzi indietro (circa 6 s)"
    assert rows[5] == "Mando ai peer: 12,0 MB in tutto"  # la velocità dalla seconda lettura
    assert not any("Fermo" in row for row in rows)  # non nel testo: sotto tutto (Overlay.show)


def test_invio_spento_e_motore_muto():
    assert osd.lines(STATE, False)[5] == "Mando ai peer: spento"
    assert osd.lines({}, None, "1.5.0") == ["Zawardo AceStream · motore 1.5.0", "Il motore non risponde"]
    assert osd.lines({"peers": 2}, None)[1:5] == ["Peer attivi: 2", "Scarico: -", "Arrivo dati: -",
                                                  "Diretta: -"]  # motore 1.4.0


def _state(pos, head, buffer_pieces=0):
    return {"livepos": {"pos": pos, "buffer_pieces": buffer_pieces}, "lag": {"head": head}}


def test_arrivo_al_passo_in_recupero_e_fermo():
    a = osd.Arrivals()
    n = osd.SMOOTH // osd.STEP  # le colonne di una media
    t, pos, head = 0, 1000, 1030  # parte 30 pezzi dietro la punta; la diretta fa 2 pezzi al secondo
    assert a.add(t, _state(pos, head)) is None
    for _ in range(n):  # recupera: 4 pezzi al secondo
        t, pos, head = t + 5, pos + 20, head + 10
        a.add(t, _state(pos, head))
    assert a.columns[:n] == [None] * n and a.current() == 200  # la prima dopo SMOOTH secondi
    for _ in range(n):  # in punta: al passo
        t, pos, head = t + 5, pos + 10, head + 10
        a.add(t, _state(pos, head))
    assert a.current() == 100
    for _ in range(n):  # niente (la punta avanza)
        t, head = t + 5, head + 10
        a.add(t, _state(pos, head))
    assert a.current() == 0
    t, pos, head = t + 5, pos + 5, head + 10  # i pezzi pronti ma non ancora presi contano
    assert a.add(t, _state(pos, head, buffer_pieces=10)) == round(15 / osd.SMOOTH / 2 * 100)


def test_arrivo_senza_dati_e_al_massimo_5_minuti():
    a = osd.Arrivals()
    assert a.add(0, {}) is None and a.add(5, {"livepos": None, "lag": None}) is None  # motore muto, o 1.4.0
    for n in range(80):
        a.add(10 + 5 * n, _state(1000 + 10 * n, 1030 + 10 * n))
    assert len(a.columns) == osd.COLUMNS == 60 and a.columns[-1] == 100
    a.add(500, _state(5000, 5000))  # la punta ferma da 2 minuti (peer bloccati): non si divide per 0
    assert osd.color(None) == osd.NONE and osd.color(87) == osd.GREEN and osd.color(60) == osd.YELLOW
    assert osd.color(10) == osd.RED


def test_riquadro():
    fake_kodi.reset()
    overlay = osd.Overlay(sys.modules["xbmcgui"], "/addon/resources/media/sfondo.png")
    overlay.show(["uno", "due"])
    overlay.show(["tre"], [None, 100, 250, 0])
    image, box, *rest = fake_kodi.added[osd.FULLSCREEN_VIDEO]  # aggiunti una volta sola
    bars, line = rest[:osd.COLUMNS], rest[osd.COLUMNS]  # la riga sopra le colonne
    labels, warning = rest[osd.COLUMNS + 1:-1], rest[-1]
    assert image.args[4] == "/addon/resources/media/sfondo.png" and box.text == "tre"
    assert [label.args[4] for label in labels] == ["5 min fa", "ora", "100%", "200%"]
    height = osd.TEXT_ROWS * osd.LINE + osd.GAP + osd.CHART_H + osd.LABEL_H + 2 * osd.MARGIN
    assert image.kwargs["height"] == height and warning.text == ""  # sempre la stessa, con 1 riga o con 7
    bottom = osd.Y + osd.MARGIN + osd.TEXT_ROWS * osd.LINE + osd.GAP + osd.CHART_H
    assert max(bar.kwargs["x"] + bar.kwargs["width"] for bar in bars) <= osd.X + osd.WIDTH - osd.MARGIN - osd.LABEL_W
    assert line.kwargs["y"] == bottom - osd.CHART_H // 2  # la riga del 100%
    last = bars[-4:]  # le colonne più nuove a destra
    assert [bar.kwargs["height"] for bar in last] == [2, osd.CHART_H // 2, osd.CHART_H, 2]  # 250% tagliato
    assert [bar.kwargs["colorDiffuse"] for bar in last] == [osd.NONE, osd.GREEN, osd.GREEN, osd.RED]
    assert all(bar.kwargs["y"] + bar.kwargs["height"] == bottom for bar in bars)
    assert bars[0].kwargs["colorDiffuse"] == osd.NONE and bars[-1].kwargs["x"] > bars[0].kwargs["x"]
    assert all(c.visible == "Window.IsActive(videoosd)" for c in fake_kodi.added[osd.FULLSCREEN_VIDEO])
    overlay.show(["tre"], [None, 100, 250, 0], stalled=True)  # fermo: la riga sotto tutto, lo sfondo si allunga
    assert warning.text == osd.STALLED and image.kwargs["height"] == height + osd.LINE
    assert warning.args[1] == bottom + osd.LABEL_H and warning.args[1] + osd.LINE <= osd.Y + height + osd.LINE
    assert [bar.kwargs["y"] for bar in bars] == [bottom - bar.kwargs["height"] for bar in bars]  # non si sposta
    overlay.clear()
    overlay.clear()
    assert fake_kodi.added[osd.FULLSCREEN_VIDEO] == []
