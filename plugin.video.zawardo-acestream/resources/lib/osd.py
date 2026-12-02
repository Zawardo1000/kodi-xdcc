"""
Il riquadro con lo stato del canale nella schermata del lettore (quella con lo stop: la VideoOSD di Kodi).

Un addon non può aggiungere niente alle schermate del tema, ma può aggiungere controlli a una finestra che c'è già: qui
a quella del video a schermo intero (12005), che resta per tutta la visione. Il riquadro si vede solo mentre la
schermata del lettore è aperta (setVisibleCondition: lo decide Kodi), in alto a destra, dove Estuary non ha niente;
il servizio ne aggiorna il testo ogni secondo, solo mentre si vede, e lo toglie a fine visione (se no comparirebbe su
un film di un altro addon). Le coordinate sono quelle del tema (1920x1080).

Sotto il testo il grafico degli ultimi 5 minuti (Arrivals): una colonna ogni STEP secondi con quanto arriva rispetto a
quanto produce la diretta. Kodi non disegna grafici per gli addon: le colonne sono rettangoli (ControlImage dello sfondo
bianco, colorati con colorDiffuse) spostati e allungati a ogni colonna nuova.
"""

FULLSCREEN_VIDEO = 12005
VISIBLE = "Window.IsActive(videoosd)"
X, Y, WIDTH, HEIGHT, MARGIN = 1300, 130, 580, 290, 22  # HEIGHT: per il testo (fino a 7-8 righe)
LINE = 34  # altezza di una riga di font12 in Estuary: lo sfondo segue le righe (visto sulla Xiaomi)

STEP = 5  # secondi per colonna del grafico
COLUMNS = 60  # 5 minuti
SMOOTH = 30  # secondi: ogni colonna è la media degli ultimi tanti (i pezzi arrivano a raffiche: 1 in 5 s, poi 21;
# con 15 s le colonne andavano da 70 a 135% con il canale che andava benissimo, con 30 s da 87 a 112%)
BASE = 120  # secondi: il ritmo della diretta (pezzi al secondo della punta) dalla media di tanti
TOP = 200  # % in cima al grafico (sopra si taglia)
CHART_H, LABEL_H = 110, 30  # altezza del grafico e della riga sotto («5 min fa ... ora»)
LABEL_W, GAP = 60, 8  # la colonna a destra con «200%» e «100%»; lo spazio fra il testo e il grafico
TEXT_ROWS = 7  # il testo ha sempre l'altezza di tante righe: il grafico non si sposta
STALLED = "Fermo: niente dati da più di 10 s"  # sotto tutto, con il suo spazio (lo sfondo si allunga di una riga)
ORANGE = "FFFF8040"
GREEN, YELLOW, RED, NONE = "FF4CAF50", "FFFFC107", "FFF44336", "00000000"
RIGHT = 1  # XBFONT_RIGHT
_BOTTOM = Y + MARGIN + TEXT_ROWS * LINE + GAP + CHART_H  # il fondo delle colonne


def _number(value, decimals=1):
    return f"{value:.{decimals}f}".replace(".", ",")


class Arrivals:
    """Grafico B: quanto arriva rispetto a quanto produce la diretta, in %. Il motore non dice quanto video c'è in un
    pezzo, ma la punta della diretta (lag.head) avanza al suo ritmo: si confrontano i pezzi ricevuti in fila
    (livepos.pos + buffer_pieces) con quelli della punta nello stesso tempo. 100% = al passo; sopra = si recupera (alla
    partenza, 30 s indietro); sotto = la riserva cala; 0 = non arriva niente. Il servizio chiama add() ogni STEP
    secondi mentre si guarda un nostro canale."""

    def __init__(self):
        self.samples = []  # (quando, pezzi ricevuti in fila, punta)
        self.columns = []  # una ogni STEP secondi: % intera, o None se non si sa

    def add(self, now, state):
        livepos, lag = state.get("livepos") or {}, state.get("lag") or {}
        pos, head = livepos.get("pos"), lag.get("head")
        percent = None
        if pos is not None and head is not None:
            self.samples.append((now, pos + (livepos.get("buffer_pieces") or 0), head))
            self.samples = [sample for sample in self.samples if now - sample[0] <= BASE]
            percent = self._percent()
        self.columns.append(percent)
        del self.columns[:-COLUMNS]
        return percent

    def _percent(self):
        now, front, head = self.samples[-1]
        older = [sample for sample in self.samples if now - sample[0] >= SMOOTH - 1]
        if not older:
            return None  # i primi SMOOTH secondi
        first = self.samples[0]
        live = (head - first[2]) / (now - first[0])  # pezzi al secondo della diretta
        if live <= 0:
            return None
        then = older[-1]
        return max(0, round((front - then[1]) / (now - then[0]) / live * 100))

    def current(self):
        return self.columns[-1] if self.columns else None


def color(percent):
    if percent is None:
        return NONE
    return GREEN if percent >= 85 else YELLOW if percent >= 50 else RED


def lines(state, upload_rate=None, version="", arrival=None):
    """Le righe del riquadro dallo stato del motore (ace.status). upload_rate: byte/s mandati ai peer, None se non si
    sa ancora (serve una lettura prima), False se l'invio è spento. arrival: l'ultima colonna del grafico."""
    title = "Zawardo AceStream" + (f" · motore {version}" if version else "")
    if not state:
        return [title, "Il motore non risponde"]
    recovery = state.get("recovery") or {}
    active = recovery.get("active_upstreams", state.get("peers"))
    rows = [title, f"Peer attivi: {active if active is not None else '?'}"]
    bitrate = state.get("bitrate")
    rows.append(f"Scarico: {_number(bitrate / 1e6)} Mbit/s" if bitrate else "Scarico: -")
    rows.append(f"Arrivo dati: {arrival}% (100% = al passo)" if arrival is not None else "Arrivo dati: -")
    lag = state.get("lag") or {}
    behind = lag.get("head_pieces")
    if behind is None:
        rows.append("Diretta: -")
    elif behind <= 1:
        rows.append("Diretta: in punta")
    else:
        seconds = f" (circa {round(lag['head_ms'] / 1000)} s)" if lag.get("head_ms") else ""
        rows.append(f"Diretta: {behind} pezzi indietro{seconds}")
    if upload_rate is False:
        rows.append("Mando ai peer: spento")
    else:
        total = f"{_number(state.get('uploaded', 0) / 1048576)} MB in tutto"
        rate = f"{_number(upload_rate * 8 / 1e6)} Mbit/s, " if upload_rate is not None else ""
        rows.append(f"Mando ai peer: {rate}{total}")
    rows.append(f"Peer cambiati: {recovery.get('upstream_reconnects', 0)} · gruppo rifatto: "
                f"{recovery.get('stale_teardowns', 0)}")
    return rows


class Overlay:
    """Il riquadro: creato la prima volta che serve, tolto con clear()."""

    def __init__(self, gui, background):
        self.gui, self.background = gui, background
        self.window = self.image = self.box = self.controls = None
        self.line = self.labels = self.bars = self.warning = None
        self.drawn = None  # le colonne dell'ultimo grafico disegnato

    def show(self, rows, columns=(), stalled=False):
        """rows: le righe di lines(); columns: il grafico (Arrivals.columns); stalled: il motore non manda niente da
        più di 10 s (stato «stalled»): la riga arancione sotto tutto."""
        if self.controls is None:
            self._create()
        self.image.setHeight(TEXT_ROWS * LINE + GAP + CHART_H + LABEL_H + 2 * MARGIN + (LINE if stalled else 0))
        self.box.setText("\n".join(rows[:TEXT_ROWS]))
        self.warning.setLabel(STALLED if stalled else "")
        columns = tuple(columns)[-COLUMNS:]
        if self.drawn != columns:
            self.drawn = columns
            self._chart(_BOTTOM, columns)

    def _create(self):
        gui = self.gui
        self.window = gui.Window(FULLSCREEN_VIDEO)
        self.image = gui.ControlImage(X, Y, WIDTH, HEIGHT, self.background, colorDiffuse="C8000000")
        self.box = gui.ControlTextBox(X + MARGIN, Y + MARGIN - 6, WIDTH - 2 * MARGIN, TEXT_ROWS * LINE + 12,
                                      font="font12", textColor="FFFFFFFF")
        self.bars = [gui.ControlImage(X + MARGIN, Y, 1, 1, self.background, colorDiffuse=NONE)
                     for _ in range(COLUMNS)]
        self.line = gui.ControlImage(X + MARGIN, Y, WIDTH - 2 * MARGIN - LABEL_W, 2, self.background,
                                     colorDiffuse="90FFFFFF")  # sopra le colonne
        self.labels = [gui.ControlLabel(X + MARGIN, Y, 200, LABEL_H, text, font="font10", textColor="B0FFFFFF",
                                        alignment=0 if text == "5 min fa" else RIGHT)
                       for text in ("5 min fa", "ora", "100%", "200%")]
        self.warning = gui.ControlLabel(X + MARGIN, _BOTTOM + LABEL_H, WIDTH - 2 * MARGIN, LINE, "", font="font12",
                                        textColor=ORANGE)
        self.controls = [self.image, self.box, *self.bars, self.line, *self.labels, self.warning]
        self.window.addControls(self.controls)
        for control in self.controls:
            control.setVisibleCondition(VISIBLE)

    def _chart(self, bottom, columns):
        """Le colonne, le più nuove a destra; la riga del 100%; sotto «5 min fa ... ora»."""
        left, width = X + MARGIN, WIDTH - 2 * MARGIN - LABEL_W
        hundred = bottom - round(CHART_H * 100 / TOP)
        right = X + WIDTH - MARGIN - 200  # le etichette «100%» e «200%» finiscono al bordo destro
        self.line.setPosition(left, hundred)
        self.labels[0].setPosition(left, bottom + 2)
        self.labels[1].setPosition(left + width - 200, bottom + 2)
        self.labels[2].setPosition(right, hundred - LABEL_H // 2)
        self.labels[3].setPosition(right, bottom - CHART_H - LABEL_H // 2)
        empty = COLUMNS - len(columns)
        for i, bar in enumerate(self.bars):
            x, next_x = left + i * width // COLUMNS, left + (i + 1) * width // COLUMNS
            percent = columns[i - empty] if i >= empty else None
            height = 2 if percent is None else max(2, round(CHART_H * min(percent, TOP) / TOP))
            bar.setPosition(x, bottom - height)
            bar.setWidth(next_x - x - 1)
            bar.setHeight(height)
            bar.setColorDiffuse(color(percent))

    def clear(self):
        if self.controls is not None:
            try:
                self.window.removeControls(self.controls)
            except RuntimeError:  # la finestra non c'è più
                pass
            self.window = self.image = self.box = self.controls = None
            self.line = self.labels = self.bars = self.warning = self.drawn = None
