"""Il bit ARMV7_TICK di OpenSSL dentro Kodi spento dal servizio (hwfix_openssl.py): trovato dal codice di
OPENSSL_rdtsc com'è in libkodi.so di Kodi 21.3 per Android ARM 32 bit, scritto solo se tutto torna."""
import struct

import pytest

import hwfix_openssl as ho

BASE = 0x80000000
RDTSC = 0x228763C  # dove sta OPENSSL_rdtsc nella libkodi.so della Xiaomi
CODE = [0xE59F0014, 0xE79F0000, 0xE5D00000, 0xE3100002]  # i suoi primi 4 comandi, com'erano sulla TV
LITERAL = 0x2287658  # pc + 8 + 0x14
GOT = 0x2287648 + 0x022F41A8  # pc + 8 + il valore del letterale
RW = (0x43F0130, 0x18CBE49)  # il segmento dati scrivibile
ARMCAP = BASE + 0x5000000  # dentro RW (bss)


def fake_elf(path, symbol=b"OPENSSL_rdtsc", value=RDTSC):
    """Un ELF a 32 bit con quello che serve: un segmento eseguibile, uno scrivibile, .dynsym e .dynstr."""
    names = b"\0altro\0" + symbol + b"\0"
    symbols = struct.pack("<IIIBBH", 0, 0, 0, 0, 0, 0)  # la voce vuota
    symbols += struct.pack("<IIIBBH", 1, 0x100, 8, 0x12, 0, 12)  # «altro»
    symbols += struct.pack("<IIIBBH", 7, value, 32, 0x12, 0, 12)
    programs = struct.pack("<8I", 1, 0, 0, 0, 0x100000, 0x100000, 5, 0x1000)  # LOAD R E
    programs += struct.pack("<8I", 1, 0, RW[0], RW[0], 0x1000, RW[1], 6, 0x1000)  # LOAD RW
    phoff = 52
    dynstr_off = phoff + len(programs)
    dynsym_off = dynstr_off + len(names)
    shoff = dynsym_off + len(symbols)
    sections = struct.pack("<10I", *[0] * 10)
    sections += struct.pack("<10I", 0, 3, 2, 0, dynstr_off, len(names), 0, 0, 1, 0)  # 1: .dynstr
    sections += struct.pack("<10I", 0, 11, 2, 0, dynsym_off, len(symbols), 1, 1, 4, 16)  # 2: .dynsym -> 1
    head = b"\x7fELF" + bytes([1, 1, 1]) + bytes(9)
    head += struct.pack("<HHIIIIIHHHHHH", 3, 40, 1, 0, phoff, shoff, 0x5000400, 52, 32, 2, 40, 3, 0)
    path.write_bytes(head + programs + names + symbols + sections)
    return path


class Memory:
    def __init__(self, code=CODE, armcap=0x3F):
        self.words = {BASE + RDTSC + 4 * i: w for i, w in enumerate(code)}
        self.words.update({BASE + LITERAL: 0x022F41A8, BASE + GOT: ARMCAP, ARMCAP: armcap})
        self.written = []

    def read32(self, address):
        return self.words[address]

    def write32(self, address, value):
        self.written.append((address, value))
        self.words[address] = value


def maps(tmp_path, lib):
    path = tmp_path / "maps"
    path.write_text(f"12000000-12001000 r-xp 00000000 fd:01 1 /system/bin/app_process32\n"
                    f"{BASE:08x}-{BASE + 0x43ef000:08x} r-xp 00000000 fd:21 7 {lib}\n"
                    f"{BASE + 0x43f0000:08x}-{BASE + 0x4685000:08x} rw-p 043ef000 fd:21 7 {lib}\n", encoding="ascii")
    return str(path)


def test_spegne_il_contatore(tmp_path):
    lib = fake_elf(tmp_path / "libkodi.so")
    memory, logs = Memory(armcap=0x3F), []  # NEON, TICK, AES, SHA1, SHA256, PMULL: come sulla Xiaomi
    assert ho.disable_tick(logs.append, maps(tmp_path, lib), memory, "armv8l") is True
    assert memory.written == [(ARMCAP, 0x3D)] and "0x3f -> 0x3d" in logs[0]  # solo il bit 2


def test_gia_spento_e_altri_processori(tmp_path):
    lib = fake_elf(tmp_path / "libkodi.so")
    memory, logs = Memory(armcap=0x3D), []
    assert ho.disable_tick(logs.append, maps(tmp_path, lib), memory, "armv7l") is False
    assert memory.written == [] and "non è usato" in logs[0]
    assert ho.disable_tick(logs.append, maps(tmp_path, lib), memory, "aarch64") is False
    assert "processore aarch64" in logs[-1]


@pytest.mark.parametrize("case", ["codice_diverso", "fuori_dai_dati", "valore_strano", "senza_simbolo",
                                  "senza_libreria"])
def test_non_scrive_se_qualcosa_non_torna(tmp_path, case):
    lib = fake_elf(tmp_path / "libkodi.so", symbol=b"OPENSSL_altro" if case == "senza_simbolo" else b"OPENSSL_rdtsc")
    memory = Memory(code=[0xE59F0014, 0xE79F0000, 0xE5D00000, 0xE3100004] if case == "codice_diverso" else CODE,
                    armcap=0x12345 if case == "valore_strano" else 0x3F)
    if case == "fuori_dai_dati":
        memory.words[BASE + GOT] = BASE + 0x100  # nel codice, non nei dati
        memory.words[BASE + 0x100] = 0x3F
    path = maps(tmp_path, lib)
    if case == "senza_libreria":
        path = maps(tmp_path, tmp_path / "libaltro.so")
    logs = []
    assert ho.disable_tick(logs.append, path, memory, "armv7l") is False
    assert memory.written == [] and "niente da fare" in logs[0]


def test_trova_la_libreria_e_il_simbolo(tmp_path):
    lib = fake_elf(tmp_path / "libkodi.so")
    with open(maps(tmp_path, lib), encoding="ascii") as f:
        assert ho.find_library(f.read()) == (BASE, str(lib))
    assert ho.elf_info(str(lib)) == (RDTSC, [RW])
