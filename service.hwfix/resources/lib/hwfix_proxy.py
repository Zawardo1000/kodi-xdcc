"""Proxy HTTP locale: Kodi chiede http://127.0.0.1:PORT/p/<token>/<nome>, il proxy scarica l'URL originale
(con Range e header dell'addon) e corregge al volo i byte con hwfix_patcher.Patcher (correzioni a lunghezza costante)."""
import base64
import json
import socket
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from hwfix_patcher import Patcher

CHUNK = 64 * 1024
_PASS_RESP = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Last-Modified", "ETag")
_SPS_CACHE = {}


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


_CTX = _ssl_context()


def encode(url, headers):
    raw = json.dumps({"u": url, "h": headers}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode(token):
    data = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    return data["u"], data.get("h") or {}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    log = None  # funzione di log (impostata dal servizio)

    def log_message(self, fmt, *args):
        pass

    def _upstream(self, method):
        parts = self.path.split("/")
        if len(parts) < 3 or parts[1] != "p":
            raise ValueError("percorso")
        url, headers = decode(parts[2])
        req = urllib.request.Request(url, method=method, headers=dict(headers))
        for h in ("Range", "If-Range"):
            if self.headers.get(h):
                req.add_header(h, self.headers[h])
        return urllib.request.urlopen(req, timeout=30, context=_CTX)

    def _serve(self, method):
        try:
            resp = self._upstream(method)
        except urllib.error.HTTPError as e:
            resp = e
        except Exception as e:
            if self.log:
                self.log("upstream: %r" % (e,))
            self.send_error(502)
            return
        try:
            self.send_response(resp.status if hasattr(resp, "status") else resp.code)
            for h in _PASS_RESP:
                v = resp.headers.get(h)
                if v:
                    self.send_header(h, v)
            if not resp.headers.get("Content-Length"):
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            if method == "HEAD":
                return
            p = Patcher(_SPS_CACHE)
            while True:
                b = resp.read(CHUNK)
                if not b:
                    break
                out = p.feed(b)
                if out:
                    self.wfile.write(out)
            self.wfile.write(p.flush())
            if self.log and (p.fixed["divx"] or p.fixed["sps"]):
                self.log("corretti %s (%s)" % (p.fixed, self.headers.get("Range", "tutto")))
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            pass  # Kodi ha chiuso (seek, stop)
        finally:
            resp.close()

    def _serve_vfs(self, method):
        """File via filesystem di Kodi (smb://, nfs://, locale...) con supporto Range."""
        import xbmcvfs
        path = decode(self.path.split("/")[2])[0]
        f = xbmcvfs.File(path)
        try:
            size = f.size()
            if size <= 0:
                self.send_error(404)
                return
            start, end = 0, size - 1
            rng = self.headers.get("Range", "")
            if rng.startswith("bytes="):
                a, _, b = rng[6:].split(",")[0].partition("-")
                if a:
                    start, end = int(a), int(b) if b else size - 1
                elif b:
                    start = max(size - int(b), 0)
                end = min(end, size - 1)
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            if method == "HEAD":
                return
            if start:
                f.seek(start, 0)
            p = Patcher(_SPS_CACHE)
            left = end - start + 1
            while left > 0:
                b = bytes(f.readBytes(min(CHUNK, left)))
                if not b:
                    break
                left -= len(b)
                out = p.feed(b)
                if out:
                    self.wfile.write(out)
            self.wfile.write(p.flush())
            if self.log and (p.fixed["divx"] or p.fixed["sps"]):
                self.log("corretti %s (%s)" % (p.fixed, rng or "tutto"))
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            pass
        finally:
            f.close()

    def _dispatch(self, method):
        try:
            if self.path.startswith("/v/"):
                self._serve_vfs(method)
            else:
                self._serve(method)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            if self.log:
                self.log("errore: %r" % (e,))

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("HEAD")


class Proxy:
    def __init__(self, log=None, ports=range(52111, 52121)):
        _Handler.log = staticmethod(log) if log else None  # senza staticmethod diventerebbe un metodo
        self.server = None
        for port in ports:
            try:
                self.server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
                break
            except OSError:
                continue
        if not self.server:
            raise OSError("nessuna porta libera")
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, name="hwfix-proxy", daemon=True)

    def start(self):
        self.thread.start()
        return self.port

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def wrap(url, port):
    """URL Kodi (eventualmente con |Header=...) -> URL del proxy. Lascia stare ciò che non è un file http(s)."""
    base, _, hdrs = url.partition("|")
    low = base.lower()
    if not low.startswith(("http://", "https://")) or "127.0.0.1" in low or "localhost" in low:
        return url
    path = urllib.parse.urlparse(base).path.lower()
    if any(x in low for x in (".m3u8", ".mpd", "manifest")):
        return url
    if not path.endswith((".mp4", ".mkv", ".avi", ".m4v", ".mov", ".divx", ".xvid")):
        return url
    headers = dict(urllib.parse.parse_qsl(hdrs)) if hdrs else {}
    name = urllib.parse.quote(path.rsplit("/", 1)[-1] or "video.mp4")
    return "http://127.0.0.1:%d/p/%s/%s" % (port, encode(base, headers), name)


def is_proxied(url):
    return url.startswith("http://127.0.0.1:") and ("/p/" in url or "/v/" in url)


def wrap_any(url, port):
    """Come wrap(), ma anche per i file del filesystem di Kodi (smb://, nfs://, locali): usato per il riavvio."""
    if is_proxied(url):
        return url
    if url.lower().startswith(("http://", "https://")):
        w = wrap(url, port)
        if w != url:
            return w
        base, _, hdrs = url.partition("|")
        headers = dict(urllib.parse.parse_qsl(hdrs)) if hdrs else {}
        name = urllib.parse.quote(urllib.parse.urlparse(base).path.rsplit("/", 1)[-1] or "video")
        return "http://127.0.0.1:%d/p/%s/%s" % (port, encode(base, headers), name)
    if "://" in url and not url.startswith(("smb://", "nfs://", "special://", "file://", "ftp://", "sftp://", "dav://", "davs://")):
        return url  # plugin://, pvr://, ecc.
    name = urllib.parse.quote(url.rstrip("/").rsplit("/", 1)[-1] or "video")
    return "http://127.0.0.1:%d/v/%s/%s" % (port, encode(url, {}), name)
