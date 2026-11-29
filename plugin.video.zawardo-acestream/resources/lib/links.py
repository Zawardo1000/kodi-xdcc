"""
Link Ace Stream in un testo: ID (40 cifre esadecimali) e nome, da una pagina HTML, da una lista M3U, da testo
semplice o da JSON (una lista di {"id", "nome"}, come preferiti.json; anche "name"/"title", "url"/"link"). Il nome viene dal testo intorno al link: la riga #EXTINF di una M3U, il testo o gli attributi (data-name,
title) della riga di tabella o della voce di elenco che contiene il link, o la riga di testo. Ogni ID una volta sola,
nell'ordine in cui compare.

Forme di link riconosciute: acestream://ID, ...getstream?id=ID (anche infohash=), ...manifest.m3u8?id=ID,
/streams/ace/ID, cid:ID e l'ID da solo.
"""

import html
import json
import re

ID_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])", re.I)
_LINK_RE = re.compile(
    r"(?:acestream://|[?&](?:id|infohash|content_id)=|/streams/ace/(?:cid:)?|\bcid:|data-content-id=[\"'])"
    r"([0-9a-f]{40})(?![0-9a-f])", re.I)
_TAG_RE = re.compile(r"<[^>]*>")
_BLOCK_RE = re.compile(r"<(?:tr|li)\b", re.I)
_ATTR_RE = r"""\b{}\s*=\s*(?:"([^"]*)"|'([^']*)')"""
_JUNK_TEXT = {"play", "play channel", "copy", "copia", "link", "guarda", "apri"}


def normalize(text):
    """L'ID Ace Stream in un link o in un testo (minuscolo), o "" se non c'è."""
    text = (text or "").strip()
    found = _LINK_RE.search(text) or ID_RE.search(text)
    return found[1 if found.re is _LINK_RE else 0].lower() if found else ""


def default_name(content_id):
    return f"Canale {content_id[:8]}"


def _clean(text):
    text = html.unescape(_TAG_RE.sub(" ", text))
    text = _LINK_RE.sub(" ", text)
    text = re.sub(r"(?:acestream://|https?://)\S*", " ", text)
    text = ID_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip(" -|:;,\t")


def _attr(block, name):
    found = re.search(_ATTR_RE.format(name), block, re.I)
    return html.unescape(found[1] if found[1] is not None else found[2]).strip() if found else ""


def _good(text):
    return bool(text) and text.lower() not in _JUNK_TEXT and not re.fullmatch(r"[\d\s.,:/+-]*", text)


def _from_m3u(text):
    found, name = [], ""
    for line in text.splitlines():
        line = line.strip()
        if line.upper().startswith("#EXTINF"):
            name = line.split(",", 1)[1].strip() if "," in line else ""
        elif line and not line.startswith("#"):
            content_id = normalize(line)
            if content_id:
                found.append((name, content_id))
            name = ""
    return found


def _from_html(text):
    found = []
    for i, block in enumerate(_BLOCK_RE.split(text)):  # righe di tabella e voci di elenco (il primo: quello prima)
        # dopo la divisione ogni riga comincia col resto del suo tag ("<tr" escluso): gli attributi, poi ">"
        head, body = block.partition(">")[::2] if i else ("", block)
        ids = []
        for match in _LINK_RE.finditer(block):
            if match[1].lower() not in ids:
                ids.append(match[1].lower())
        if not ids:
            continue
        if len(ids) == 1:
            name = _attr(block, "data-name") or _attr(head, "title")
            if not _good(name):
                name = next((t for t in (_clean(part) for part in re.split(r"<[^>]*>", body)) if _good(t)), "")
            found.append((name, ids[0]))
            continue
        for content_id in ids:  # più link nello stesso blocco: il testo del link (<a ...>nome</a>)
            anchor = re.search(r"<a\b[^>]*" + content_id + r"[^>]*>(.*?)</a>", block, re.I | re.S)
            found.append((_clean(anchor[1]) if anchor else "", content_id))
    return found


def _from_text(text):
    found, previous = [], ""
    for line in text.splitlines():
        ids = [m[1] if m.re is _LINK_RE else m[0] for m in (_LINK_RE.search(line) or ID_RE.search(line),) if m]
        if not ids:
            if line.strip():
                previous = line.strip()
            continue
        name = _clean(line)
        found.append((name if _good(name) else previous, ids[0].lower()))
        previous = ""
    return found


def _from_json(text):
    """[(nome, ID)] se il testo è JSON: una lista di voci (o un oggetto con la lista in "preferiti"/"canali"/...)
    con l'ID o il link e il nome; None se non è JSON."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    found = []
    for entry in data if isinstance(data, list) else []:
        if isinstance(entry, str):
            entry = {"id": entry}
        if not isinstance(entry, dict):
            continue
        content_id = normalize(" ".join(str(entry.get(k) or "") for k in ("id", "url", "link", "content_id")))
        if content_id:
            name = next((str(entry[k]) for k in ("nome", "name", "title", "titolo") if entry.get(k)), "")
            found.append((name, content_id))
    return found


def parse(text):
    """[(nome, ID)] dei link nel testo; il nome manca ("") se dal testo non si capisce."""
    text = text or ""
    raw = _from_json(text) if text.lstrip()[:1] in "[{" else None
    if raw is not None:
        pass
    elif "#EXTINF" in text.upper():
        raw = _from_m3u(text)
    elif re.search(r"<(?:a|tr|td|li|div|span|table)\b", text, re.I):
        raw = _from_html(text)
    else:
        raw = _from_text(text)
    seen, result = set(), []
    for name, content_id in raw:
        if content_id not in seen:
            seen.add(content_id)
            result.append((name.strip(), content_id))
    return result
