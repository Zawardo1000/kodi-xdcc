"""La chiusura della diretta nel motore (DELETE /streams/ace/cid:<id>), con un finto motore su 127.0.0.1: 204 se
c'era, 404 se già chiusa (ignorato), motore spento (ignorato)."""
import http.server
import threading

import pytest

from resources.lib import ace


@pytest.fixture
def engine_api():
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_DELETE(self):
            seen.append(self.path)
            self.send_response(204 if self.path.endswith("aaa") else 404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port, seen
    server.shutdown()
    server.server_close()


def test_chiude_la_diretta(engine_api):
    port, seen = engine_api
    ace.close(port, "aaa")
    ace.close(port, "bbb")  # già chiusa: 404, nessun errore
    assert seen == ["/streams/ace/cid:aaa", "/streams/ace/cid:bbb"]


def test_motore_spento(engine_api):
    port, seen = engine_api
    ace.close(1, "aaa")  # niente in ascolto: nessun errore
    assert seen == []
