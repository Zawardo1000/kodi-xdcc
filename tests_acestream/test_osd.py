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


def test_grafico_minimo_ogni_5_secondi_e_fermo():
    r = osd.Readiness()
    for t, level in [(0, 100), (0.5, 90), (1, 100), (4.5, 100)]:
        r.add(t, level, False)
    r.add(5, 100, False)  # la prima colonna si chiude: il minimo
    assert r.columns == [90]
    r.add(6, 0, True)  # Kodi fermo ad aspettare
    r.add(10, 100, False)
    assert r.columns == [90, osd.FROZEN]
    r.add(30, 80, False)  # 20 s senza letture: la colonna 10-15 e tre vuote
    assert r.columns == [90, osd.FROZEN, 100, None, None, None]
    for n in range(100):
        r.add(35 + 5 * n, 100, False)
    assert len(r.columns) == osd.COLUMNS == 60
    assert [osd.color(p) for p in (None, osd.FROZEN, 75, 40, 10)] == [osd.NONE, osd.RED, osd.GREEN, osd.YELLOW,
                                                                       osd.RED]
    assert [osd.height(p) for p in (None, osd.FROZEN, 100, 50)] == [2, osd.CHART_H, osd.CHART_H, osd.CHART_H // 2]


def test_riquadro():
    fake_kodi.reset()
    overlay = osd.Overlay(sys.modules["xbmcgui"], "/addon/resources/media/sfondo.png")
    overlay.show(["uno", "due"])
    overlay.show(["tre"], [None, 100, osd.FROZEN, 20])
    image, box, *rest = fake_kodi.added[osd.FULLSCREEN_VIDEO]  # aggiunti una volta sola
    bars, line = rest[:osd.COLUMNS], rest[osd.COLUMNS]  # la riga sopra le colonne
    labels, warning = rest[osd.COLUMNS + 1:-1], rest[-1]
    assert image.args[4] == "/addon/resources/media/sfondo.png" and box.text == "tre"
    assert [label.args[4] for label in labels] == ["5 min fa", "ora", "50%", "100%"]
    height = osd.TEXT_ROWS * osd.LINE + osd.GAP + osd.CHART_H + osd.LABEL_H + 2 * osd.MARGIN
    assert image.kwargs["height"] == height and warning.text == ""  # sempre la stessa, con 1 riga o con 7
    bottom = osd.Y + osd.MARGIN + osd.TEXT_ROWS * osd.LINE + osd.GAP + osd.CHART_H
    assert max(bar.kwargs["x"] + bar.kwargs["width"] for bar in bars) <= osd.X + osd.WIDTH - osd.MARGIN - osd.LABEL_W
    assert line.kwargs["y"] == bottom - osd.CHART_H // 2  # la riga del 50%
    last = bars[-4:]  # le colonne più nuove a destra
    assert [bar.kwargs["height"] for bar in last] == [2, osd.CHART_H, osd.CHART_H, round(osd.CHART_H * 0.2)]
    assert [bar.kwargs["colorDiffuse"] for bar in last] == [osd.NONE, osd.GREEN, osd.RED, osd.RED]  # fermo: rosso
    assert all(bar.kwargs["y"] + bar.kwargs["height"] == bottom for bar in bars)
    assert bars[0].kwargs["colorDiffuse"] == osd.NONE and bars[-1].kwargs["x"] > bars[0].kwargs["x"]
    assert all(c.visible == "Window.IsActive(videoosd)" for c in fake_kodi.added[osd.FULLSCREEN_VIDEO])
    overlay.show(["tre"], [None, 100, osd.FROZEN, 20], osd.KODI_WAITING)  # la riga sotto tutto, lo sfondo si allunga
    assert warning.text == osd.KODI_WAITING and image.kwargs["height"] == height + osd.LINE
    assert warning.args[1] == bottom + osd.LABEL_H and warning.args[1] + osd.LINE <= osd.Y + height + osd.LINE
    assert [bar.kwargs["y"] for bar in bars] == [bottom - bar.kwargs["height"] for bar in bars]  # non si sposta
    overlay.clear()
    overlay.clear()
    assert fake_kodi.added[osd.FULLSCREEN_VIDEO] == []
