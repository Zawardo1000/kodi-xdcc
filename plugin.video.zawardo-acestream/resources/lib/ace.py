"""
API del motore compatibile con quella di Ace Stream (Outpace la ha accesa con OUTPACE_ACE_COMPAT): si chiede lo
stream in JSON e si ottengono gli indirizzi per guardarlo (MPEG-TS), per lo stato (peer, velocità, scaricato) e per
i comandi (stop); la diretta si chiude con l'API sua (close). Solo 127.0.0.1, senza proxy.
"""

import json
import urllib.request

_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class AceError(Exception):
    pass


def _get_json(url, timeout):
    try:
        with _LOCAL.open(url, timeout=timeout) as response:
            data = json.loads(response.read())
    except (OSError, ValueError) as e:
        raise AceError(f"il motore non risponde: {e}") from None
    if not isinstance(data, dict):
        raise AceError("risposta del motore non valida")
    if data.get("error"):
        raise AceError(str(data["error"]))
    return data.get("response") or {}


def start_stream(port, content_id, timeout=20):
    """{"playback_url", "stat_url", "command_url", "title", "is_live"} per lo stream content_id."""
    response = _get_json(f"http://127.0.0.1:{port}/ace/getstream?id={content_id}&format=json", timeout)
    if not response.get("playback_url"):
        raise AceError("il motore non ha dato l'indirizzo dello stream")
    metadata = response.get("metadata") or {}
    return {"playback_url": response["playback_url"], "stat_url": response.get("stat_url") or "",
            "command_url": response.get("command_url") or "", "title": str(metadata.get("title") or "").strip(),
            "is_live": bool(response.get("is_live"))}


def stat(stat_url, timeout=5):
    """{"status", "peers", "speed_down" (KB/s), "downloaded" (byte)} dello stream."""
    response = _get_json(stat_url, timeout)
    return {"status": str(response.get("status") or ""), "peers": int(response.get("peers") or 0),
            "speed_down": float(response.get("speed_down") or 0), "downloaded": int(response.get("downloaded") or 0)}


def status(port, content_id, timeout=3):
    """Lo stato della diretta nell'API nativa del motore: peer, bitrate, uploaded, recovery e dalla 1.5.0 phase
    («ended» con reason: source_ended, stopped, idle; resta leggibile circa 60 s), stalled, lag. {} se non risponde
    (o se la diretta non c'è più da tempo)."""
    try:
        with _LOCAL.open(f"http://127.0.0.1:{port}/streams/ace/cid:{content_id}/status", timeout=timeout) as response:
            data = json.loads(response.read())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def close(port, content_id, timeout=5):
    """Chiude la diretta nel motore. Lo stop toglie solo il permesso di guardarla: senza spettatori il motore la
    tiene aperta altri 30 s, e chi la riapre in quel tempo la prende al punto in cui è, senza i 30 s di riserva
    iniziale (Kodi senza margine: ogni intoppo dei peer diventa un blocco). Errori ignorati (404: già chiusa)."""
    request = urllib.request.Request(f"http://127.0.0.1:{port}/streams/ace/cid:{content_id}", method="DELETE")
    try:
        with _LOCAL.open(request, timeout=timeout):
            pass
    except OSError:
        pass


def stop(command_url, timeout=5):
    """Ferma lo stream nel motore (smette di scaricarlo). Errori ignorati: il motore lo chiude comunque da solo."""
    if not command_url:
        return
    try:
        with _LOCAL.open(command_url + ("&" if "?" in command_url else "?") + "method=stop", timeout=timeout):
            pass
    except OSError:
        pass
