"""Il DNS di Quad9 (DNS-over-TLS) per LiveTV: domanda e risposta nel formato di rete (anche con CNAME e nomi
abbreviati), il secondo server se il primo non risponde, e socket.getaddrinfo che finché resolving() è aperto usa
Quad9, lascia passare gli indirizzi numerici e ricade sul DNS di sistema se Quad9 non risponde."""
import socket
import struct

import pytest

from resources.lib import dns


def answer(query, records, rcode=0):
    """Risposta a query: records = [(tipo, dati)], col nome abbreviato (rimando alla domanda, 0xC00C)."""
    ident = struct.unpack(">H", query[:2])[0]
    head = struct.pack(">HHHHHH", ident, 0x8180 | rcode, 1, len(records), 0, 0)
    body = b"".join(struct.pack(">HHHIH", 0xC00C, rtype, 1, 300, len(data)) + data for rtype, data in records)
    return head + query[12:] + body


def a(address):
    return dns.TYPE_A, socket.inet_aton(address)


def test_domanda():
    q = dns.build_query("livetv.sx", ident=0x1234)
    assert q[:12] == struct.pack(">HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0)
    assert q[12:] == b"\x06livetv\x02sx\x00" + struct.pack(">HH", 1, 1)


def test_risposta_con_cname():
    q = dns.build_query("livetv.sx", ident=7)
    cname = (dns.TYPE_CNAME, b"\x03www\xc0\x0c")
    data = answer(q, [cname, a("31.58.210.186"), a("31.58.210.188")])
    assert dns.parse_answers(data, 7) == ["31.58.210.186", "31.58.210.188"]


def test_risposte_sbagliate():
    q = dns.build_query("livetv.sx", ident=7)
    with pytest.raises(dns.DnsError):
        dns.parse_answers(answer(q, [], rcode=3), 7)  # NXDOMAIN
    with pytest.raises(dns.DnsError):
        dns.parse_answers(answer(q, [a("1.2.3.4")]), 8)  # risposta a un'altra domanda
    with pytest.raises(dns.DnsError):
        dns.parse_answers(b"\x00\x07", 7)


class FakeTls:
    """Una connessione DoT finta: risponde alla domanda ricevuta con records."""

    def __init__(self, records):
        self.records, self.out = records, b""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def sendall(self, data):
        reply = answer(data[2:], self.records)
        self.out = struct.pack(">H", len(reply)) + reply

    def recv(self, count):
        chunk, self.out = self.out[:count], self.out[count:]
        return chunk


def test_secondo_server_se_il_primo_non_risponde():
    tried = []

    def connect(server, timeout):
        tried.append(server)
        if server == "9.9.9.9":
            raise OSError("niente")
        return FakeTls([a("31.58.210.186")])

    assert dns.resolve("livetv.sx", connect=connect) == ["31.58.210.186"]
    assert tried == ["9.9.9.9", "149.112.112.112"]


def test_nessun_server():
    def connect(server, timeout):
        raise OSError("niente rete")

    with pytest.raises(OSError):
        dns.resolve("livetv.sx", connect=connect)


def test_getaddrinfo_con_quad9():
    asked, logs = [], []

    def resolver(host):
        asked.append(host)
        return ["31.58.210.186"]

    original = socket.getaddrinfo
    with dns.resolving(log=logs.append, resolver=resolver):
        assert socket.getaddrinfo("livetv.sx", 443, 0, socket.SOCK_STREAM) == [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("31.58.210.186", 443))]
        socket.getaddrinfo("livetv.sx", 443)  # la seconda volta dalla copia
        assert socket.getaddrinfo("127.0.0.1", 80)[0][4][0] == "127.0.0.1"  # un indirizzo passa com'è
    assert socket.getaddrinfo is original  # chiuso: il DNS di sistema
    assert asked == ["livetv.sx"] and logs == ["livetv.sx: 31.58.210.186 (Quad9)"]


def test_se_quad9_non_risponde_dns_di_sistema():
    logs = []

    def resolver(host):
        raise OSError("bloccato")

    with dns.resolving(log=logs.append, resolver=resolver):
        found = socket.getaddrinfo("localhost", 80, 0, socket.SOCK_STREAM)
    assert any(info[4][0] in ("127.0.0.1", "::1") for info in found)
    assert "uso il DNS di sistema" in logs[0]
