"""Client del server: richieste con la chiave, errori del server col suo messaggio, server non raggiungibile."""
import io
import json
import urllib.error
import urllib.request

import pytest

from resources.lib.remote import Remote, RemoteError


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def test_lista_con_la_chiave(monkeypatch):
    seen = []

    def urlopen(request, timeout=None, context=None):
        seen.append((request.full_url, request.get_header("X-api-key")))
        return Response(json.dumps({"lista": "x", "file": "", "aggiornata": ""}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert Remote("https://server.test/", "k").ace_list()["lista"] == "x"
    Remote("", "").pair_start("Kodi prova")
    assert seen == [("https://server.test/xdcc/api/acestream", "k"),
                    ("https://xdcc.zawardo.duckdns.org/xdcc/api/abbina/inizio?dispositivo=Kodi+prova", None)]


def test_errori(monkeypatch):
    def refused(request, timeout=None, context=None):
        raise urllib.error.HTTPError(request.full_url, 401, "no", {}, io.BytesIO(b'{"detail": "Kodi non collegato"}'))

    monkeypatch.setattr(urllib.request, "urlopen", refused)
    with pytest.raises(RemoteError) as e:
        Remote("https://s.test", "k").ace_list()
    assert e.value.status == 401 and e.value.message == "Kodi non collegato"

    def down(request, timeout=None, context=None):
        raise urllib.error.URLError("timeout")

    monkeypatch.setattr(urllib.request, "urlopen", down)
    with pytest.raises(RemoteError) as e:
        Remote("https://s.test", "k").ace_list()
    assert e.value.status == 0 and "non raggiungibile" in e.value.message
