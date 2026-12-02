"""
Il riquadro con lo stato del canale nella schermata del lettore (quella con lo stop: la VideoOSD di Kodi).

Un addon non può aggiungere niente alle schermate del tema, ma può aggiungere controlli a una finestra che c'è già: qui
a quella del video a schermo intero (12005), che resta per tutta la visione. Il riquadro si vede solo mentre la
schermata del lettore è aperta (setVisibleCondition: lo decide Kodi), in alto a destra, dove Estuary non ha niente;
il servizio ne aggiorna il testo ogni secondo, solo mentre si vede, e lo toglie a fine visione (se no comparirebbe su
un film di un altro addon). Le coordinate sono quelle del tema (1920x1080).

Tutto in tempo reale, rispetto a quello che vede chi guarda: quanto video ha pronto Kodi e da quanto il motore non gli
manda niente. Non rispetto alla punta dei peer: «in punta» e «arrivo oltre il 100%» possono esserci con lo stream
piantato, se i peer restano indietro tutti insieme (visto sulla Xiaomi).

Sotto il testo il grafico degli ultimi 5 minuti (Readiness): una colonna ogni STEP secondi con il minimo di quanto video
aveva pronto Kodi, rossa a tutta altezza se in quei secondi il video si è fermato. Kodi non disegna grafici per gli
addon: le colonne sono rettangoli (ControlImage dello sfondo bianco, colorati con colorDiffuse) spostati e allungati.
"""

FULLSCREEN_VIDEO = 12005
VISIBLE = "Window.IsActive(videoosd)"
X, Y, WIDTH, HEIGHT, MARGIN = 1300, 130, 580, 290, 22  # HEIGHT: per il testo (fino a 7-8 righe)
LINE = 34  # altezza di una riga di font12 in Estuary: lo sfondo segue le righe (visto sulla Xiaomi)

STEP = 5  # secondi per colonna del grafico
COLUMNS = 60  # 5 minuti
FROZEN = -1  # colonna: in quei secondi Kodi si è fermato ad aspettare i dati
CHART_H, LABEL_H = 110, 30  # altezza del grafico e della riga sotto («5 min fa ... ora»)
LABEL_W, GAP = 60, 8  # la colonna a destra con «100%» e «50%»; lo spazio fra il testo e il grafico
TEXT_ROWS = 7  # il testo ha sempre l'altezza di tante righe: il grafico non si sposta
# la riga in fondo, sotto tutto, con il suo spazio (lo sfondo si allunga di una riga)
KODI_WAITING = "Video fermo: Kodi aspetta i dati"  # Player.Caching: subito
STALLED = "Motore fermo: niente dati da più di 10 s"  # stato «stalled» del motore
ORANGE = "FFFF8040"
GREEN, YELLOW, RED, NONE = "FF4CAF50", "FFFFC107", "FFF44336", "00000000"
RIGHT = 1  # XBFONT_RIGHT
_BOTTOM = Y + MARGIN + TEXT_ROWS * LINE + GAP + CHART_H  # il fondo delle colonne


def _number(value, decimals=1):
    return f"{value:.{decimals}f}".replace(".", ",")


class Readiness:
    """Il grafico: quanto video ha pronto Kodi (Player.CacheLevel), il minimo di ogni STEP secondi, FROZEN se in quei
    secondi Kodi si è fermato (Player.Caching). Il servizio chiama add() a ogni giro (due volte al secondo) mentre si
    guarda un nostro canale, anche a riquadro chiuso: aprendolo c'è già la storia."""

    def __init__(self):
        self.columns = []  # % (0-100), FROZEN, o None se non si sa
        self.start = None  # inizio della colonna in corso
        self.low = None  # il minimo nella colonna in corso
        self.frozen = False

    def add(self, now, level, caching):
        if self.start is None:
            self.start = now
        elif now - self.start >= STEP:
            missing = min(int((now - self.start) // STEP), COLUMNS + 1)
            self._close()
            self.columns.extend([None] * (missing - 1))  # secondi senza letture (non dovrebbe succedere)
            del self.columns[:-COLUMNS]
            self.start = now
        if caching:
            self.frozen = True
        elif level is not None:
            self.low = level if self.low is None else min(self.low, level)

    def _close(self):
        self.columns.append(FROZEN if self.frozen else self.low)
        del self.columns[:-COLUMNS]
        self.low, self.frozen = None, False


def color(percent):
    if percent is None:
        return NONE
    if percent == FROZEN:
        return RED
    return GREEN if percent >= 70 else YELLOW if percent >= 30 else RED


def height(percent):
    if percent is None:
        return 2
    if percent == FROZEN:
        return CHART_H  # fermo: a tutta altezza, che si veda
    return max(2, round(CHART_H * min(percent, 100) / 100))


def ready_row(level):
    """Quanto video Kodi ha già pronto da mostrare (Player.CacheLevel: la sua coda dopo la cache, 100% = circa 8 s):
    scende appena i dati non arrivano, prima che l'immagine si fermi; a 0 il video è fermo. In tempo reale, a
    differenza dei dati del motore."""
    if level is None:
        return "Pronto in Kodi: -"
    tint = GREEN if level >= 70 else YELLOW if level >= 30 else RED
    return f"Pronto in Kodi: [COLOR {tint}]{level}%[/COLOR] (0% = video fermo)"


def idle_row(idle_ms):
    """Da quanto il motore non manda niente a Kodi (stato «idle_ms»): cresce appena i dati smettono di arrivare, prima
    che Kodi finisca la sua cache. Fino a qualche secondo è normale (i pezzi arrivano a raffiche)."""
    if idle_ms is None:
        return "Ultimo dato a Kodi: -"
    seconds = idle_ms / 1000
    text = f"{_number(seconds)} s fa"
    if seconds >= 4:
        text = f"[COLOR {RED if seconds >= 8 else YELLOW}]{text}[/COLOR]"
    return f"Ultimo dato a Kodi: {text}"


def lines(state, upload_rate=None, version="", kodi=None):
    """Le righe del riquadro dallo stato del motore (ace.status). upload_rate: byte/s mandati ai peer, None se non si
    sa ancora (serve una lettura prima), False se l'invio è spento. kodi: quanto video ha pronto Kodi, in %."""
    title = "Zawardo AceStream" + (f" · motore {version}" if version else "")
    if not state:
        return [title, ready_row(kodi), "Il motore non risponde"]
    recovery = state.get("recovery") or {}
    active = recovery.get("active_upstreams", state.get("peers"))
    rows = [title, ready_row(kodi), idle_row(state.get("idle_ms"))]
    bitrate = state.get("bitrate")
    rows.append(f"Scarico: {_number(bitrate / 1e6)} Mbit/s" if bitrate else "Scarico: -")
    lag = state.get("lag") or {}
    behind = lag.get("head_pieces")
    if behind is None:
        rows.append("Diretta: -")
    elif behind <= 1:
        rows.append("Diretta: in punta dei peer")
    else:
        seconds = f" (circa {round(lag['head_ms'] / 1000)} s)" if lag.get("head_ms") else ""
        rows.append(f"Diretta: {behind} pezzi dietro i peer{seconds}")
    rows.append(f"Peer: {active if active is not None else '?'} attivi · cambiati "
                f"{recovery.get('upstream_reconnects', 0)} · gruppo rifatto {recovery.get('stale_teardowns', 0)}")
    if upload_rate is False:
        rows.append("Mando ai peer: spento")
    else:
        total = f"{_number(state.get('uploaded', 0) / 1048576)} MB in tutto"
        rate = f"{_number(upload_rate * 8 / 1e6)} Mbit/s, " if upload_rate is not None else ""
        rows.append(f"Mando ai peer: {rate}{total}")
    return rows


class Overlay:
    """Il riquadro: creato la prima volta che serve, tolto con clear()."""

    def __init__(self, gui, background):
        self.gui, self.background = gui, background
        self.window = self.image = self.box = self.controls = None
        self.line = self.labels = self.bars = self.warning = None
        self.drawn = None  # le colonne dell'ultimo grafico disegnato

    def show(self, rows, columns=(), warning=""):
        """rows: le righe di lines(); columns: il grafico (Readiness.columns); warning: la riga arancione sotto tutto
        (KODI_WAITING, STALLED), "" se niente."""
        if self.controls is None:
            self._create()
        self.image.setHeight(TEXT_ROWS * LINE + GAP + CHART_H + LABEL_H + 2 * MARGIN + (LINE if warning else 0))
        self.box.setText("\n".join(rows[:TEXT_ROWS]))
        self.warning.setLabel(warning)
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
                       for text in ("5 min fa", "ora", "50%", "100%")]
        self.warning = gui.ControlLabel(X + MARGIN, _BOTTOM + LABEL_H, WIDTH - 2 * MARGIN, LINE, "", font="font12",
                                        textColor=ORANGE)
        self.controls = [self.image, self.box, *self.bars, self.line, *self.labels, self.warning]
        self.window.addControls(self.controls)
        for control in self.controls:
            control.setVisibleCondition(VISIBLE)

    def _chart(self, bottom, columns):
        """Le colonne, le più nuove a destra; la riga del 50%; sotto «5 min fa ... ora»."""
        left, width = X + MARGIN, WIDTH - 2 * MARGIN - LABEL_W
        half = bottom - CHART_H // 2
        right = X + WIDTH - MARGIN - 200  # le etichette «50%» e «100%» finiscono al bordo destro
        self.line.setPosition(left, half)
        self.labels[0].setPosition(left, bottom + 2)
        self.labels[1].setPosition(left + width - 200, bottom + 2)
        self.labels[2].setPosition(right, half - LABEL_H // 2)
        self.labels[3].setPosition(right, bottom - CHART_H - LABEL_H // 2)
        empty = COLUMNS - len(columns)
        for i, bar in enumerate(self.bars):
            x, next_x = left + i * width // COLUMNS, left + (i + 1) * width // COLUMNS
            percent = columns[i - empty] if i >= empty else None
            bar.setPosition(x, bottom - height(percent))
            bar.setWidth(next_x - x - 1)
            bar.setHeight(height(percent))
            bar.setColorDiffuse(color(percent))

    def clear(self):
        if self.controls is not None:
            try:
                self.window.removeControls(self.controls)
            except RuntimeError:  # la finestra non c'è più
                pass
            self.window = self.image = self.box = self.controls = None
            self.line = self.labels = self.bars = self.warning = self.drawn = None
