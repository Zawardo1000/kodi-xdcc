"""Live soccer (LiveTV): le partite di oggi dalla pagina di una competizione (con link, in corso, senza pagina; non
quelle di altri giorni né le dirette di altri sport a lato) e i link Ace Stream della pagina di una partita."""
from resources.lib import livetv


def cell(name, when, comp, link=None, live=False):
    title = (f'<a class="live" href="{link}">{name}</a>' if link else f'<span class="date">{name}</span>')
    icon = '<br><img src="//cdn.livetv925.me/img/live.gif">' if live else ""
    return (f'<td colspan=2 height=38 valign=top width="33%"><table><tr><td width=34><img alt="{comp}"></td><td>'
            f'{title}{icon}<br><span class="evdesc">{when}\n<br>\n({comp})</span></td></tr></table></td>')


SIDEBAR = ('<td OnMouseOver="x" colspan=2 height=38 valign=top><table><tr><td>'
           '<a class="live" href="/enx/eventinfo/728972064_italy_spain/">Italy &ndash; Spain</a><br>'
           '<span class="evdesc">15:30 (Davis Cup)</span></td></tr></table></td>')

PAGE = "".join([
    SIDEBAR,
    '<tr><td colspan=6 height=48><br><b>29 November, Sunday</b><hr></td></tr><tr>',
    cell("Roma &ndash; Monza", "29 November at 18:00", "Italy. Serie A", "/enx/eventinfo/677027029__/"),
    cell("Lazio &ndash; Inter", "29 November at 15:00", "Italy. Serie A", "/enx/eventinfo/677000001__/", live=True),
    cell("Como &ndash;  Juventus", "29 November at 20:45", "Italy. Serie A"),  # pagina non ancora pronta
    '</tr><tr><td colspan=6 height=48><br><b>30 November, Monday</b><hr></td></tr><tr>',
    cell("Milan &ndash; Napoli", "30 November at 20:45", "Italy. Serie A", "/enx/eventinfo/677000002__/"),
])


def test_partite_di_oggi():
    assert livetv.parse_matches(PAGE, 29, 11) == [
        {"ora": "18:00", "nome": "Roma – Monza", "pagina": "/enx/eventinfo/677027029__/"},
        {"ora": "15:00", "nome": "Lazio – Inter", "pagina": "/enx/eventinfo/677000001__/"},
        {"ora": "20:45", "nome": "Como – Juventus", "pagina": ""},
    ]
    assert [m["nome"] for m in livetv.parse_matches(PAGE, 30, 11)] == ["Milan – Napoli"]
    assert livetv.parse_matches(PAGE, 1, 12) == []


def test_tutte_le_competizioni():
    liga = cell("Celta &ndash; Villarreal", "29 November at 18:00", "Spain. Primera Division", "/enx/eventinfo/9__/")
    pages = {livetv.competition_url("https://x.test", 11): PAGE, livetv.competition_url("https://x.test", 15): liga}

    def fetch(url):
        if url not in pages:
            raise OSError("niente")
        return pages[url]

    matches, failed = livetv.today_matches("https://x.test", fetch, 29, 11)
    assert [(m["ora"], m["nome"], m["competizione"]) for m in matches] == [
        ("15:00", "Lazio – Inter", "Serie A"), ("18:00", "Roma – Monza", "Serie A"),
        ("18:00", "Celta – Villarreal", "Liga"),  # a pari ora: nell'ordine delle competizioni
        ("20:45", "Como – Juventus", "Serie A")]
    assert matches[1]["pagina"] == "https://x.test/enx/eventinfo/677027029__/" and matches[3]["pagina"] == ""
    assert failed == ["Premier League", "Bundesliga", "Ligue 1", "Champions League", "Europa League"]


def box(lang, kbps, rate, content_id):
    return (f'<table width=166 class="lnktbj"><tr><td><img title="{lang}" width=16 src="//cdn/img/linkflag/8.png">'
            f'</td><td class="bitrate" title="Bit Rate (Kbps)">{kbps}kbps</td><td class="rate"><div>&nbsp;{rate}'
            f'<span class="pc">%</span></div></td><td><a href="acestream://{content_id}"><img></a></td></tr></table>')


def test_link_ace_stream():
    a, b = "54A4A28882D3CAE1CA19DE5D4B022EBEA40351F9", "b" * 40
    page = box("Polish", 8000, 95, a) + box("Russian", 2500, 60, b) + box("Polish", 8000, 95, a) + \
        f'<a href="acestream://{"c" * 40}">altrove</a> <a href="/webplayer2.php?t=youtube">web</a>'
    links = livetv.parse_links(page)
    assert links == [{"id": a.lower(), "lingua": "Polish", "kbps": 8000, "voto": 95},
                     {"id": b, "lingua": "Russian", "kbps": 2500, "voto": 60},
                     {"id": "c" * 40, "lingua": "", "kbps": 0, "voto": 0}]
    assert [livetv.link_label(link) for link in links] == ["Polish · 8000 kbps · 95%", "Russian · 2500 kbps · 60%",
                                                           "Ace Stream"]
    assert livetv.parse_links("<html>niente</html>") == []


def test_indirizzo_del_sito():
    assert livetv.base_url("") == "https://livetv.sx"
    assert livetv.base_url(" livetv.sx/ ") == "https://livetv.sx"
    assert livetv.base_url("https://livetv853.me/") == "https://livetv853.me"


def test_competizione_non_letta_nel_log():
    def fetch(url):
        if "/11/" in url:
            raise AttributeError("module 'resources.lib.engine' has no attribute 'open_url'")
        return "<html></html>"
    logs = []
    matches, failed = livetv.today_matches("https://livetv.sx", fetch, 2, 12, log=logs.append)
    assert failed == ["Serie A"] and logs == ["Serie A: AttributeError(\"module 'resources.lib.engine' has no "
                                              "attribute 'open_url'\")"]


def test_indirizzo_definitivo_della_partita():
    """Nella casella c'è /eventinfo/<id>__/, che passa da un redirect 301; altrove nella pagina c'è quello col nome:
    si usa quello, una connessione sola (02/12, Premier League)."""
    page = PAGE + '<a href="/enx/eventinfo/677027029_roma_monza/">x</a>'
    found = livetv.parse_matches(page, 29, 11)
    assert found[0]["pagina"] == "/enx/eventinfo/677027029_roma_monza/"
    assert found[1]["pagina"] == "/enx/eventinfo/677000001__/"  # senza l'altro, quello che c'è
