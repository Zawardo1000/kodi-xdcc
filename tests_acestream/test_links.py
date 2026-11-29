"""Link Ace Stream da pagine HTML, liste M3U e testo: ID e nome, ognuno una volta, nell'ordine."""
from conftest import ID1, ID2, ID3, ID4
from resources.lib import links

ROW = """<tr title="{name}">
    <td class="stream-name px-3 py-4">{name}</td>
    <td class="content-id-cell"><div class="content-actions">
        <a title="Play channel" href="acestream://{cid}" target="_blank" class="action_icon"><i class="fa-lg"></i></a>
        <span title="{cid}" data-clipboard-text="{cid}" class="action_icon copy_icon"><i></i></span>
        <span title="Copy network url" data-clipboard-text="http://127.0.0.1:6878/ace/getstream?id={cid}&amp;pid=30714"></span>
        <span class="vote-cell"><button class="vote-btn vote-up" data-content-id="{cid}" data-name="{name}" title="Thumbs up">
            <i></i><span class="vote-count">11</span></button>
        <button class="vote-btn vote-down" data-content-id="{cid}" data-name="{name}"><span class="vote-count">0</span></button></span>
    </div></td>
</tr>"""


def test_pagina_di_ricerca():
    """Come le pagine di ricerca dei link (nome nella riga, link, copia, voti): nome e ID di ogni riga."""
    rows = "".join(ROW.format(name=n, cid=c) for n, c in [("Canale Uno HD [IT]", ID1), ("Canale Due &amp; Più", ID2),
                                                            ("Canale Uno HD [IT]", ID1)])
    page = f"""<table id="results-table"><thead><tr><th>Name/Keywords</th><th>Content ID</th></tr></thead>
    <tbody id="results-body">{rows}</tbody></table>"""
    assert links.parse(page) == [("Canale Uno HD [IT]", ID1), ("Canale Due & Più", ID2)]


def test_link_con_il_loro_testo():
    page = f'<p>Stasera: <a href="acestream://{ID1}">Partita A</a> - <a href="acestream://{ID2}"><b>Partita B</b></a></p>'
    assert links.parse(page) == [("Partita A", ID1), ("Partita B", ID2)]


def test_lista_m3u():
    m3u = f"""#EXTM3U
#EXTINF:-1 tvg-id="uno" group-title="Sport",Canale Uno
acestream://{ID1}
#EXTINF:-1,Canale Due
http://127.0.0.1:6878/ace/getstream?id={ID2.upper()}&pid=1
#EXTINF:-1,Senza Ace Stream
http://esempio.test/video.ts
plugin://script.module.horus/?action=play&id={ID3}
"""
    assert links.parse(m3u) == [("Canale Uno", ID1), ("Canale Due", ID2), ("", ID3)]


def test_testo_semplice():
    text = f"""Canale Tre: acestream://{ID3}
Canale Quattro
{ID4}
acestream://{ID3}  (di nuovo)
"""
    assert links.parse(text) == [("Canale Tre", ID3), ("Canale Quattro", ID4)]


def test_forme_dell_id():
    for text in (f"acestream://{ID1}", ID1.upper(), f"http://x/ace/getstream?id={ID1}", f"/streams/ace/cid:{ID1}",
                 f"http://127.0.0.1:6878/ace/manifest.m3u8?infohash={ID1}", f"  {ID1}\n"):
        assert links.normalize(text) == ID1, text
    assert links.normalize("acestream://123") == "" and links.normalize("") == ""
    assert links.default_name(ID1) == "Canale aaaaaaaa"


def test_json():
    """Una lista JSON (come preferiti.json, o con altri nomi dei campi), anche dentro un oggetto."""
    import json
    assert links.parse(json.dumps([{"id": ID1, "nome": "Uno", "aggiunto": 1}, {"url": f"acestream://{ID2}",
                                                                                "name": "Due"}, {"nome": "senza id"}])) == [
        ("Uno", ID1), ("Due", ID2)]
    assert links.parse(json.dumps({"canali": [{"link": ID3.upper(), "title": "Tre"}, ID4]})) == [("Tre", ID3), ("", ID4)]
    assert links.parse("[non è json acestream://" + ID1 + "]") == [("[non è json ]", ID1)]  # testo con le quadre
