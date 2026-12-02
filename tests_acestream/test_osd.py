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
    state = dict(STATE, idle_ms=800)
    assert osd.lines(state, 40000, "1.5.0", 100) == [
        "Zawardo AceStream · motore 1.5.0", f"Pronto in Kodi: [COLOR {osd.GREEN}]100%[/COLOR] (0% = video fermo)",
        "Ultimo dato a Kodi: 0,8 s fa", "Scarico: 6,4 Mbit/s", "Diretta: in punta dei peer",
        "Peer: 8 attivi · cambiati 3 · gruppo rifatto 0", "Mando ai peer: 0,3 Mbit/s, 12,0 MB in tutto"]
    assert len(osd.lines(state, 40000, "1.5.0", 100)) == osd.TEXT_ROWS


def test_tempo_reale():
    assert osd.ready_row(None) == "Pronto in Kodi: -"
    assert osd.RED in osd.ready_row(0) and osd.YELLOW in osd.ready_row(45) and osd.GREEN in osd.ready_row(70)
    assert osd.idle_row(None) == "Ultimo dato a Kodi: -" and "[COLOR" not in osd.idle_row(3900)
    assert osd.YELLOW in osd.idle_row(5000) and osd.RED in osd.idle_row(12300) and "12,3 s fa" in osd.idle_row(12300)


def test_indietro_e_fermo():
    state = dict(STATE, stalled=True, lag={"head_pieces": 5, "head_ms": 6400})
    rows = osd.lines(state, None)
    assert rows[1] == "Pronto in Kodi: -" and rows[2] == "Ultimo dato a Kodi: -"
    assert rows[4] == "Diretta: 5 pezzi dietro i peer (circa 6 s)"
    assert rows[6] == "Mando ai peer: 12,0 MB in tutto"  # la velocità dalla seconda lettura
    assert not any("Fermo" in row for row in rows)  # non nel testo: sotto tutto (Overlay.show)


def test_invio_spento_e_motore_muto():
    assert osd.lines(STATE, False)[6] == "Mando ai peer: spento"
    assert osd.lines({}, None, "1.5.0") == ["Zawardo AceStream · motore 1.5.0", "Pronto in Kodi: -",
                                            "Il motore non risponde"]
    assert osd.lines({"peers": 2}, None)[3:6] == ["Scarico: -", "Diretta: -",
                                                  "Peer: 2 attivi · cambiati 0 · gruppo rifatto 0"]  # motore 1.4.0


def _state(pos, head, buffer_pieces=0):
    return {"livepos": {"pos": pos, "buffer_pieces": buffer_pieces}, "lag": {"head": head}}


def test_grafico_arrivo_al_passo_in_recupero_e_fermo():
    f = osd.Flow()
    t, pos, head = 0, 1000, 1030  # parte 30 pezzi dietro la punta; la diretta fa 2 pezzi al secondo
    assert f.add(t, _state(pos, head), 100) is None
    for _ in range(osd.SMOOTH):  # recupera: 4 pezzi al secondo
        t, pos, head = t + 1, pos + 4, head + 2
        f.add(t, _state(pos, head), 100)
    assert f.columns[-1] == (200, 100)  # sopra 100%: accumula
    for _ in range(osd.SMOOTH):  # in punta: al passo
        t, pos, head = t + 1, pos + 2, head + 2
        f.add(t, _state(pos, head), 90)
    assert f.columns[-1] == (100, 90)
    for _ in range(osd.SMOOTH + 1):  # niente (la punta avanza): perde, e Kodi a un certo punto si ferma
        t, head = t + 1, head + 2
        f.add(t, _state(pos, head), 20, caching=t % 2 == 0)
    assert f.columns[-2:] in ([(0, 20), (0, osd.FROZEN)], [(0, osd.FROZEN), (0, 20)])
    t, pos, head = t + 1, pos + 5, head + 2  # i pezzi pronti ma non ancora presi contano
    assert f.add(t, _state(pos, head, buffer_pieces=5), 50) == round(10 / osd.SMOOTH / 2 * 100)


def test_grafico_30_secondi_e_colori():
    f = osd.Flow()
    assert f.add(0, {}) is None and f.add(1, {"livepos": None, "lag": None}, 100) is None  # motore muto, o 1.4.0
    assert f.columns == [(None, None), (None, 100)]
    for n in range(80):
        f.add(2 + n, _state(1000 + 2 * n, 1030 + 2 * n), 100)
    assert len(f.columns) == osd.COLUMNS == 30 and f.columns[-1] == (100, 100)
    f.add(200, _state(5000, 5000))  # la punta ferma da 2 minuti (peer bloccati): non si divide per 0
    assert [osd.bar_color(k) for k in (None, osd.FROZEN, 75, 40, 10)] == [osd.GREY, osd.RED, osd.GREEN, osd.YELLOW,
                                                                         osd.RED]
    assert [osd.bar_height(a) for a in (None, 0, 100, 250)] == [2, 2, osd.CHART_H // 2, osd.CHART_H]  # 250% tagliato
    assert osd.band_color(osd.FROZEN) == osd.BAND and osd.band_color(100) == osd.NONE


def test_riquadro():
    fake_kodi.reset()
    overlay = osd.Overlay(sys.modules["xbmcgui"], "/addon/resources/media/sfondo.png")
    overlay.show(["uno", "due"])
    columns = [(None, 100), (100, 100), (150, 40), (0, osd.FROZEN)]
    overlay.show(["tre"], columns)
    image, box, *rest = fake_kodi.added[osd.FULLSCREEN_VIDEO]  # aggiunti una volta sola
    bands, bars = rest[:osd.COLUMNS], rest[osd.COLUMNS:2 * osd.COLUMNS]  # le fasce dietro le colonne
    line, labels, warning = rest[2 * osd.COLUMNS], rest[2 * osd.COLUMNS + 1:-1], rest[-1]  # la riga sopra
    assert image.args[4] == "/addon/resources/media/sfondo.png" and box.text == "tre"
    assert [label.args[4] for label in labels] == ["30 s fa", "ora", "100%", "200%"]
    height = osd.TEXT_ROWS * osd.LINE + osd.GAP + osd.CHART_H + osd.LABEL_H + 2 * osd.MARGIN
    assert image.kwargs["height"] == height and warning.text == ""  # sempre la stessa, con 1 riga o con 7
    bottom = osd.Y + osd.MARGIN + osd.TEXT_ROWS * osd.LINE + osd.GAP + osd.CHART_H
    assert max(bar.kwargs["x"] + bar.kwargs["width"] for bar in bars) <= osd.X + osd.WIDTH - osd.MARGIN - osd.LABEL_W
    assert line.kwargs["y"] == bottom - osd.CHART_H // 2  # la riga del 100%
    last = bars[-4:]  # le colonne più nuove a destra
    assert [bar.kwargs["height"] for bar in last] == [2, osd.CHART_H // 2, round(osd.CHART_H * 0.75), 2]
    assert [bar.kwargs["colorDiffuse"] for bar in last] == [osd.GREEN, osd.GREEN, osd.YELLOW, osd.RED]
    assert [band.kwargs["colorDiffuse"] for band in bands[-4:]] == [osd.NONE, osd.NONE, osd.NONE, osd.BAND]
    assert bands[-1].kwargs["height"] == osd.CHART_H and bands[-1].kwargs["y"] == bottom - osd.CHART_H
    assert all(bar.kwargs["y"] + bar.kwargs["height"] == bottom for bar in bars)
    assert bars[0].kwargs["colorDiffuse"] == osd.NONE and bars[-1].kwargs["x"] > bars[0].kwargs["x"]
    assert all(c.visible == "Window.IsActive(videoosd)" for c in fake_kodi.added[osd.FULLSCREEN_VIDEO])
    overlay.show(["tre"], columns, osd.KODI_WAITING)  # la riga sotto tutto, lo sfondo si allunga
    assert warning.text == osd.KODI_WAITING and image.kwargs["height"] == height + osd.LINE
    assert warning.args[1] == bottom + osd.LABEL_H and warning.args[1] + osd.LINE <= osd.Y + height + osd.LINE
    assert [bar.kwargs["y"] for bar in bars] == [bottom - bar.kwargs["height"] for bar in bars]  # non si sposta
    overlay.clear()
    overlay.clear()
    assert fake_kodi.added[osd.FULLSCREEN_VIDEO] == []
