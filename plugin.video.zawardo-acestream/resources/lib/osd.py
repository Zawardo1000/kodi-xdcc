"""
Il riquadro con lo stato del canale nella schermata del lettore (quella con lo stop: la VideoOSD di Kodi).

Un addon non può aggiungere niente alle schermate del tema, ma può aggiungere controlli a una finestra che c'è già: qui
a quella del video a schermo intero (12005), che resta per tutta la visione. Il riquadro si vede solo mentre la
schermata del lettore è aperta (setVisibleCondition: lo decide Kodi), in alto a destra, dove Estuary non ha niente;
il servizio ne aggiorna il testo ogni secondo, solo mentre si vede, e lo toglie a fine visione (se no comparirebbe su
un film di un altro addon). Le coordinate sono quelle del tema (1920x1080).

Le righe dicono quello che vede chi guarda, in tempo reale: quanto video ha pronto Kodi e da quanto il motore non gli
manda niente (non solo rispetto alla punta dei peer: «in punta» può esserci con lo stream piantato, se i peer restano
indietro tutti insieme, visto sulla Xiaomi).

Sotto il testo il grafico degli ultimi 30 secondi (Flow), una colonna al secondo: l'altezza è quanto arriva rispetto
a quanto produce la diretta (0-200%: sopra la riga del 100% si accumula, sotto si perde), il colore è quanto video
aveva pronto Kodi in quel secondo, e una fascia rossa dietro la colonna dice che il video era fermo. Kodi non disegna
grafici per gli addon: le colonne sono rettangoli (ControlImage dello sfondo bianco, colorati con colorDiffuse).
"""

FULLSCREEN_VIDEO = 12005
VISIBLE = "Window.IsActive(videoosd)"
X, Y, WIDTH, HEIGHT, MARGIN = 1300, 130, 580, 290, 22  # HEIGHT: per il testo (fino a 7-8 righe)
LINE = 34  # altezza di una riga di font12 in Estuary: lo sfondo segue le righe (visto sulla Xiaomi)

STEP = 1  # secondi per colonna del grafico
COLUMNS = 30  # 30 secondi
SMOOTH = 10  # secondi: l'altezza è l'arrivo medio degli ultimi tanti (i pezzi arrivano a raffiche: 1 in 5 s, poi 21)
BASE = 120  # secondi: il ritmo della diretta (pezzi al secondo della punta) dalla media di tanti
TOP = 200  # % in cima al grafico (sopra si taglia)
FROZEN = -1  # Kodi in quel secondo: fermo ad aspettare i dati
CHART_H, LABEL_H = 110, 30  # altezza del grafico e della riga sotto («30 s fa ... ora»)
LABEL_W, GAP = 60, 8  # la colonna a destra con «200%» e «100%»; lo spazio fra il testo e il grafico
TEXT_ROWS = 7  # il testo ha sempre l'altezza di tante righe: il grafico non si sposta
# la riga in fondo, sotto tutto, con il suo spazio (lo sfondo si allunga di una riga)
KODI_WAITING = "Video fermo: Kodi aspetta i dati"  # Player.Caching: subito
STALLED = "Motore fermo: niente dati da più di 10 s"  # stato «stalled» del motore
ORANGE = "FFFF8040"
GREEN, YELLOW, RED, NONE = "FF4CAF50", "FFFFC107", "FFF44336", "00000000"
GREY, BAND = "A0FFFFFF", "70F44336"  # colonna senza notizie da Kodi; fascia del video fermo
RIGHT = 1  # XBFONT_RIGHT
_BOTTOM = Y + MARGIN + TEXT_ROWS * LINE + GAP + CHART_H  # il fondo delle colonne


def _number(value, decimals=1):
    return f"{value:.{decimals}f}".replace(".", ",")


class Flow:
    """Il grafico, una colonna al secondo (il servizio chiama add() ogni STEP secondi mentre si guarda un nostro canale,
    anche a riquadro chiuso: aprendolo ci sono già gli ultimi 30 s).
    Altezza: i pezzi ricevuti in fila (livepos.pos + buffer_pieces) negli ultimi SMOOTH secondi contro il ritmo della
    punta della diretta (lag.head) degli ultimi BASE secondi: 100% = al passo, sopra si accumula (alla partenza, 30 s
    indietro), sotto si perde. Il motore non dice quanto video c'è in un pezzo; la punta avanza al ritmo della diretta.
    Colore: quanto video aveva pronto Kodi (Player.CacheLevel) o FROZEN (Player.Caching): un blocco si vede anche se
    l'arrivo sembra buono."""

    def __init__(self):
        self.samples = []  # (quando, pezzi ricevuti in fila, punta)
        self.columns = []  # (arrivo % o None, Kodi: % pronto, FROZEN o None)

    def add(self, now, state, kodi=None, caching=False):
        livepos, lag = state.get("livepos") or {}, state.get("lag") or {}
        pos, head = livepos.get("pos"), lag.get("head")
        arrival = None
        if pos is not None and head is not None:
            self.samples.append((now, pos + (livepos.get("buffer_pieces") or 0), head))
            self.samples = [sample for sample in self.samples if now - sample[0] <= BASE]
            arrival = self._arrival()
        self.columns.append((arrival, FROZEN if caching else kodi))
        del self.columns[:-COLUMNS]
        return arrival

    def _arrival(self):
        now, front, head = self.samples[-1]
        older = [sample for sample in self.samples if now - sample[0] >= SMOOTH - 0.5]
        if not older:
            return None  # i primi SMOOTH secondi
        first = self.samples[0]
        live = (head - first[2]) / (now - first[0])  # pezzi al secondo della diretta
        if live <= 0:
            return None
        then = older[-1]
        return max(0, round((front - then[1]) / (now - then[0]) / live * 100))


def bar_height(arrival):
    return 2 if arrival is None else max(2, round(CHART_H * min(arrival, TOP) / TOP))


def bar_color(kodi):
    if kodi is None:
        return GREY
    if kodi == FROZEN:
        return RED
    return GREEN if kodi >= 70 else YELLOW if kodi >= 30 else RED


def band_color(kodi):
    return BAND if kodi == FROZEN else NONE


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
        self.line = self.labels = self.bars = self.bands = self.warning = None
        self.drawn = None  # le colonne dell'ultimo grafico disegnato

    def show(self, rows, columns=(), warning=""):
        """rows: le righe di lines(); columns: il grafico (Flow.columns); warning: la riga arancione sotto tutto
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
        self.bands = [gui.ControlImage(X + MARGIN, Y, 1, 1, self.background, colorDiffuse=NONE)
                      for _ in range(COLUMNS)]  # dietro le colonne
        self.bars = [gui.ControlImage(X + MARGIN, Y, 1, 1, self.background, colorDiffuse=NONE)
                     for _ in range(COLUMNS)]
        self.line = gui.ControlImage(X + MARGIN, Y, WIDTH - 2 * MARGIN - LABEL_W, 2, self.background,
                                     colorDiffuse="90FFFFFF")  # sopra le colonne
        self.labels = [gui.ControlLabel(X + MARGIN, Y, 200, LABEL_H, text, font="font10", textColor="B0FFFFFF",
                                        alignment=0 if text == "30 s fa" else RIGHT)
                       for text in ("30 s fa", "ora", "100%", "200%")]
        self.warning = gui.ControlLabel(X + MARGIN, _BOTTOM + LABEL_H, WIDTH - 2 * MARGIN, LINE, "", font="font12",
                                        textColor=ORANGE)
        self.controls = [self.image, self.box, *self.bands, *self.bars, self.line, *self.labels, self.warning]
        self.window.addControls(self.controls)
        for control in self.controls:
            control.setVisibleCondition(VISIBLE)

    def _chart(self, bottom, columns):
        """Le colonne, le più nuove a destra; la riga del 100%; sotto «30 s fa ... ora»."""
        left, width = X + MARGIN, WIDTH - 2 * MARGIN - LABEL_W
        hundred = bottom - round(CHART_H * 100 / TOP)
        right = X + WIDTH - MARGIN - 200  # le etichette «100%» e «200%» finiscono al bordo destro
        self.line.setPosition(left, hundred)
        self.labels[0].setPosition(left, bottom + 2)
        self.labels[1].setPosition(left + width - 200, bottom + 2)
        self.labels[2].setPosition(right, hundred - LABEL_H // 2)
        self.labels[3].setPosition(right, bottom - CHART_H - LABEL_H // 2)
        empty = COLUMNS - len(columns)
        for i, (band, bar) in enumerate(zip(self.bands, self.bars)):
            x, next_x = left + i * width // COLUMNS, left + (i + 1) * width // COLUMNS
            arrival, kodi = columns[i - empty] if i >= empty else (None, None)
            band.setPosition(x, bottom - CHART_H)
            band.setWidth(next_x - x - 1)
            band.setHeight(CHART_H)
            band.setColorDiffuse(band_color(kodi))
            bar.setPosition(x, bottom - bar_height(arrival))
            bar.setWidth(next_x - x - 1)
            bar.setHeight(bar_height(arrival))
            bar.setColorDiffuse(bar_color(kodi) if i >= empty else NONE)

    def clear(self):
        if self.controls is not None:
            try:
                self.window.removeControls(self.controls)
            except RuntimeError:  # la finestra non c'è più
                pass
            self.window = self.image = self.box = self.controls = None
            self.line = self.labels = self.bars = self.bands = self.warning = self.drawn = None
