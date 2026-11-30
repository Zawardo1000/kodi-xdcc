"""
Nomi risolti con Quad9 (9.9.9.9, 149.112.112.112) in DNS-over-TLS, per le richieste a LiveTV: il DNS del provider può
bloccare o falsare livetv.sx. Il DoH di Quad9 sulla 443 va solo in HTTP/2, che urllib non ha; DoT (porta 853,
certificato dns.quad9.net) è cifrato allo stesso modo e si fa con ssl: una domanda DNS normale, preceduta dalla sua
lunghezza, dentro una connessione TLS (RFC 7858). Se Quad9 non risponde, si usa il DNS di sistema.

resolving(): finché è aperto, socket.getaddrinfo risolve i nomi così (gli indirizzi numerici passano come sono). Vale
per tutto il processo dell'addon, quindi lo si apre dove non ci sono altre richieste in corso (main.py, Live soccer).
"""

import contextlib
import random
import socket
import ssl
import struct
import threading

SERVERS = ("9.9.9.9", "149.112.112.112")
SERVER_NAME = "dns.quad9.net"
PORT = 853
TYPE_A, TYPE_CNAME, CLASS_IN = 1, 5, 1


class DnsError(Exception):
    pass


def build_query(name, ident=None):
    """Domanda DNS (formato di rete) per i record A di name."""
    ident = random.randrange(1 << 16) if ident is None else ident
    labels = b"".join(bytes([len(part)]) + part.encode("idna") for part in name.rstrip(".").split("."))
    return struct.pack(">HHHHHH", ident, 0x0100, 1, 0, 0, 0) + labels + b"\0" + struct.pack(">HH", TYPE_A, CLASS_IN)


def _skip_name(data, offset):
    """La posizione dopo un nome (etichette, o un rimando a un nome già scritto: 2 byte)."""
    while True:
        if offset >= len(data):
            raise DnsError("risposta DNS troncata")
        length = data[offset]
        if length & 0xC0 == 0xC0:
            return offset + 2
        offset += 1 + length
        if length == 0:
            return offset


def parse_answers(data, ident=None):
    """Gli indirizzi IPv4 (record A) di una risposta DNS. DnsError se è un errore o non è la risposta attesa."""
    if len(data) < 12:
        raise DnsError("risposta DNS troppo corta")
    got_id, flags, questions, answers = struct.unpack(">HHHH", data[:8])
    if ident is not None and got_id != ident:
        raise DnsError("risposta DNS a un'altra domanda")
    if flags & 0x000F:
        raise DnsError(f"il DNS risponde errore {flags & 0x000F}")
    offset = 12
    for _ in range(questions):
        offset = _skip_name(data, offset) + 4
    found = []
    for _ in range(answers):
        offset = _skip_name(data, offset)
        rtype, rclass, _ttl, length = struct.unpack(">HHIH", data[offset:offset + 10])
        offset += 10
        if rtype == TYPE_A and rclass == CLASS_IN and length == 4:
            found.append(socket.inet_ntoa(data[offset:offset + 4]))
        offset += length  # CNAME e altri: le A che seguono sono già del nome finale
    return found


def _read(sock, count):
    data = b""
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise DnsError("Quad9 ha chiuso la connessione")
        data += chunk
    return data


def resolve(name, timeout=5, connect=None):
    """Gli indirizzi IPv4 di name secondo Quad9 (DoT). DnsError o OSError se nessun server risponde bene."""
    connect = connect or _connect
    problem = None
    for server in SERVERS:
        query = build_query(name)
        try:
            with connect(server, timeout) as conn:
                conn.sendall(struct.pack(">H", len(query)) + query)
                size = struct.unpack(">H", _read(conn, 2))[0]
                return parse_answers(_read(conn, size), struct.unpack(">H", query[:2])[0])
        except (OSError, DnsError, struct.error) as e:
            problem = e
    raise problem


def _connect(server, timeout):
    raw = socket.create_connection((server, PORT), timeout=timeout)
    try:
        return ssl.create_default_context().wrap_socket(raw, server_hostname=SERVER_NAME)
    except BaseException:
        raw.close()
        raise


def _is_address(host):
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            socket.inet_pton(family, host)
            return True
        except (OSError, ValueError):
            pass
    return False


@contextlib.contextmanager
def resolving(log=lambda text: None, resolver=resolve):
    """Finché è aperto, i nomi si risolvono con resolver (Quad9); se non riesce, col DNS di sistema."""
    original = socket.getaddrinfo
    cache, lock = {}, threading.Lock()

    def getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        if not isinstance(host, str) or not host or _is_address(host) or family == socket.AF_INET6:
            return original(host, port, family, type, proto, flags)
        with lock:
            if host not in cache:
                try:
                    cache[host] = resolver(host)
                    log(f"{host}: {', '.join(cache[host]) or 'nessun indirizzo'} (Quad9)")
                except (OSError, DnsError) as e:
                    cache[host] = []
                    log(f"{host}: Quad9 non risponde ({e}), uso il DNS di sistema")
            addresses = cache[host]
        if not addresses:
            return original(host, port, family, type, proto, flags)
        number = int(port) if port not in (None, "") and str(port).isdigit() else (
            socket.getservbyname(port) if isinstance(port, str) and port else 0)
        kinds = [type] if type else [socket.SOCK_STREAM]
        return [(socket.AF_INET, kind, proto, "", (address, number)) for address in addresses for kind in kinds]

    socket.getaddrinfo = getaddrinfo
    try:
        yield
    finally:
        socket.getaddrinfo = original
