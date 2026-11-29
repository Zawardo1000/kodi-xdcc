"""
Il server (bot LVI, /xdcc/api/...): collegamento del Kodi a Telegram e la lista Ace Stream condivisa, che gli
amministratori caricano da Telegram (/xdcc ace). Ogni richiesta, tranne i due passi del collegamento, porta la
chiave nell'header X-Api-Key; il server la dà dopo "/xdcc kodi CODICE" sul bot.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from resources.lib import engine

DEFAULT_SERVER = "https://xdcc.zawardo.duckdns.org"
USER_AGENT = "plugin.video.zawardo-acestream"


class RemoteError(Exception):
    """Errore del server (status HTTP e messaggio da mostrare) o server non raggiungibile (status 0)."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class Remote:
    def __init__(self, server, key="", timeout=20):
        self.base = (server or DEFAULT_SERVER).rstrip("/") + "/xdcc/api"
        self.key = key
        self.timeout = timeout

    def get(self, path, **params):
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        if self.key:
            request.add_header("X-Api-Key", self.key)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout, context=engine._context()) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise RemoteError(e.code, _detail(e)) from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise RemoteError(0, f"Server non raggiungibile ({e})") from None

    def pair_start(self, device):
        return self.get("/abbina/inizio", dispositivo=device)

    def pair_status(self, code, token):
        return self.get("/abbina/stato", codice=code, token=token)

    def ace_list(self):
        """{"lista": il file com'è, "file": il suo nome, "aggiornata": "GG/MM/AAAA hh:mm"} ("" se non c'è)."""
        return self.get("/acestream")


def _detail(error):
    try:
        detail = json.loads(error.read().decode("utf-8")).get("detail")
    except (OSError, ValueError, AttributeError):
        detail = None
    return detail if isinstance(detail, str) and detail else f"Errore del server ({error.code})"
