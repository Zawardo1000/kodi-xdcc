"""
Live soccer: le partite di oggi di sette competizioni da LiveTV (livetv.sx) e, di una partita, i soli link Ace Stream
della sua pagina.

- Competizioni: COMPETITIONS, (numero di LiveTV, nome da mostrare), nell'ordine voluto; la pagina di ognuna è
  /enx/competitions/<numero>/ («Video Broadcasts»).
- Lista: ogni casella ha il nome della partita (link alla sua pagina, o solo testo se la pagina non c'è ancora),
  «29 November at 18:00» e la competizione. Le dirette di altri sport che la pagina mostra a lato hanno solo l'ora
  («15:30 (Davis Cup)») e restano fuori. Le partite in corso hanno l'icona «live» tra nome e data. Gli orari sono
  quelli italiani (così il sito li dà all'Italia); «oggi» è la data della TV.
- Partita: i link acestream:// con lingua (titolo della bandierina), bitrate e voto del sito (la casella
  class="lnktbj" di ognuno). Compaiono poco prima dell'inizio: ore prima una partita non ne ha.

Il sito cambia dominio ogni tanto: l'indirizzo è nelle impostazioni (DEFAULT_BASE di serie).
"""

import html
import re

DEFAULT_BASE = "https://livetv.sx"
COMPETITIONS = [(11, "Serie A"), (15, "Liga"), (1, "Premier League"), (36, "Bundesliga"), (37, "Ligue 1"),
                (7, "Champions League"), (265, "Europa League")]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]

_DESC = re.compile(r'<span class="evdesc">\s*(\d{1,2})\s+(' + "|".join(MONTHS) + r')\s+at\s+(\d{1,2}):(\d{2})')
_EVENT_LINK = re.compile(r'<a\b[^>]*\bhref="(/[a-z]+/eventinfo/(\d+)[^"]*)"[^>]*>([^<]+)</a>')
_EVENT_TEXT = re.compile(r'<span class="date">([^<]+)</span>')
_ACE = re.compile(r'acestream://([0-9a-fA-F]{40})')
_LANG = re.compile(r'<img\s+title="([^"]+)"[^>]*linkflag')
_KBPS = re.compile(r'class="bitrate"[^>]*>\s*(\d+)\s*kbps', re.I)
_RATE = re.compile(r'&nbsp;(\d+)<span class="pc">%')


def _text(value):
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def base_url(setting):
    base = (setting or "").strip().rstrip("/")
    if not base:
        return DEFAULT_BASE
    return base if "://" in base else "https://" + base


def competition_url(base, number):
    return f"{base}/enx/competitions/{number}/"


def parse_matches(page, day, month):
    """Le partite del giorno (giorno, mese 1-12) della pagina di una competizione, nell'ordine della pagina:
    [{"ora": "18:00", "nome": "Roma – Monza", "pagina": "/enx/eventinfo/677027029__/" o "" se non c'è ancora}]."""
    matches, seen = [], set()
    for m in _DESC.finditer(page):
        if int(m.group(1)) != day or m.group(2) != MONTHS[month - 1]:
            continue
        cell = page[page.rfind("<td", 0, m.start()):m.start()]  # la casella: nome (link o testo), poi la data
        link = _EVENT_LINK.search(cell)
        if link:
            path, key, name = link.group(1), link.group(2), _text(link.group(3))
            final = re.search(r'"(/[a-z]+/eventinfo/' + key + r'_[^"/_][^"/]*/)"', page)
            if final:  # l'indirizzo definitivo (con il nome): quello con «__» passa da un redirect 301, una
                path = final.group(1)  # connessione in più
        else:
            plain = _EVENT_TEXT.search(cell)
            if not plain:
                continue
            path, name = "", _text(plain.group(1))
            key = name
        when = f"{int(m.group(3)):02d}:{m.group(4)}"
        if not name or (key, when) in seen:
            continue
        seen.add((key, when))
        matches.append({"ora": when, "nome": name, "pagina": path})
    return matches


def parse_links(page):
    """I link Ace Stream della pagina di una partita, nell'ordine della pagina e senza doppioni:
    [{"id", "lingua", "kbps", "voto"}] (lingua "", kbps e voto 0 se la pagina non li dice)."""
    found, seen = [], set()
    for m in _ACE.finditer(page):
        content_id = m.group(1).lower()
        if content_id in seen:
            continue
        seen.add(content_id)
        start = page.rfind('class="lnktbj"', 0, m.start())
        box = page[start:m.start()] if start >= 0 else ""
        if "</table>" in box:  # la casella di un altro link, già chiusa: questo non ne ha una
            box = ""
        lang, kbps, rate = _LANG.search(box), _KBPS.search(box), _RATE.search(box)
        found.append({"id": content_id, "lingua": _text(lang.group(1)) if lang else "",
                      "kbps": int(kbps.group(1)) if kbps else 0, "voto": int(rate.group(1)) if rate else 0})
    return found


def today_matches(base, fetch, day, month, log=None):
    """Le partite di oggi di tutte le competizioni, per ora (a pari ora nell'ordine di COMPETITIONS):
    ([{"ora", "nome", "pagina" (indirizzo intero o ""), "competizione"}], [competizioni che non si sono lette]).
    fetch(url) -> testo della pagina (eccezione se non si legge). Le pagine si leggono insieme. log: dove scrivere
    perché una competizione non si è letta (nella 0.6.4 l'errore si perdeva: «Oggi nessuna partita» e basta)."""

    def read(entry):
        number, label = entry
        try:
            return label, parse_matches(fetch(competition_url(base, number)), day, month)
        except Exception as e:  # rete, sito, pagina cambiata: le altre competizioni si mostrano lo stesso
            if log:
                log(f"{label}: {e!r}")
            return label, None

    from concurrent.futures import ThreadPoolExecutor  # qui: la pagina di una partita non ne ha bisogno
    with ThreadPoolExecutor(max_workers=len(COMPETITIONS)) as pool:
        results = list(pool.map(read, COMPETITIONS))
    matches, failed = [], []
    for order, (label, found) in enumerate(results):
        if found is None:
            failed.append(label)
            continue
        for match in found:
            matches.append((match["ora"], order, dict(match, competizione=label,
                                                     pagina=base + match["pagina"] if match["pagina"] else "")))
    matches.sort(key=lambda m: m[:2])
    return [m[2] for m in matches], failed


def link_label(link):
    """«Polish · 8000 kbps · 95%» (solo quello che la pagina dice)."""
    parts = [link["lingua"] or "Ace Stream"]
    if link["kbps"]:
        parts.append(f"{link['kbps']} kbps")
    if link["voto"]:
        parts.append(f"{link['voto']}%")
    return " · ".join(parts)
