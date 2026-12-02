"""
Il crash di Kodi più frequente sulla Xiaomi (SIGILL in _armv7_tick, libkodi.so) e come lo si evita.

OpenSSL 1.1.1 dentro libkodi, all'avvio, prova se il processore lascia leggere il suo contatore (mrrc p15 CNTVCT:
_armv7_tick). Se la prova va, accende il bit ARMV7_TICK di OPENSSL_armcap_P, e da lì ogni volta che prepara numeri
casuali (rand_pool_add_additional_data, a ogni connessione HTTPS) legge il contatore. Sulla Xiaomi la lettura a volte
è vietata: SIGILL e Kodi muore, quasi sempre all'avvio, quando le connessioni HTTPS sono tante (repository, PVR,
addon). OpenSSL stesso poi ha smesso di fidarsi di questa prova («known to produce unreliable results»: la usa solo se
chiesta con OPENSSL_armcap). Qui si spegne il bit appena parte il servizio: per quei dati OpenSSL usa l'orologio.

OPENSSL_armcap_P non è esportato: lo si trova dal codice di OPENSSL_rdtsc (esportato), che in Kodi 21.3 per Android
ARM 32 bit è
    ldr  r0, [pc, #imm]   @ dove sta, rispetto al codice, la voce della GOT
    ldr  r0, [pc, r0]     @ la GOT: l'indirizzo di OPENSSL_armcap_P
    ldrb r0, [r0]
    tst  r0, #2           @ ARMV7_TICK
Si scrive solo se il codice è esattamente questo e l'indirizzo cade in un segmento dati di libkodi.so; se no niente.
"""
import os
import struct

LIBRARY = "libkodi.so"
SYMBOL = b"OPENSSL_rdtsc"
ARMV7_TICK = 2
_LDR_LITERAL, _LDR_PC_R0, _LDRB_R0, _TST_TICK = 0xE59F0000, 0xE79F0000, 0xE5D00000, 0xE3100002


class Skip(Exception):
    """Niente da fare qui (altro sistema, altra build di Kodi): si spiega nel log e basta."""


def find_library(maps_text, name=LIBRARY):
    """(indirizzo di caricamento, file) della libreria da /proc/self/maps: la mappatura con scostamento 0."""
    for line in maps_text.splitlines():
        fields = line.split()
        if len(fields) >= 6 and fields[-1].endswith("/" + name) and int(fields[2], 16) == 0:
            return int(fields[0].split("-")[0], 16), fields[-1]
    raise Skip(f"{name} non è caricata")


def elf_info(path, symbol=SYMBOL):
    """Dal file ELF a 32 bit: (indirizzo del simbolo dinamico, [(inizio, lunghezza)] dei segmenti scrivibili)."""
    with open(path, "rb") as f:
        head = f.read(52)
        if head[:4] != b"\x7fELF" or head[4] != 1 or head[5] != 1:
            raise Skip("non è un ELF ARM a 32 bit little endian")
        phoff, shoff = struct.unpack_from("<II", head, 28)
        phentsize, phnum, shentsize, shnum = struct.unpack_from("<HHHH", head, 42)
        f.seek(phoff)
        programs = f.read(phentsize * phnum)
        writable = []
        for i in range(phnum):
            kind, _, vaddr, _, _, memsz, flags, _ = struct.unpack_from("<8I", programs, i * phentsize)
            if kind == 1 and flags & 2:  # PT_LOAD scrivibile
                writable.append((vaddr, memsz))
        f.seek(shoff)
        sections = [struct.unpack_from("<10I", f.read(shentsize)) for _ in range(shnum)]
        dynsym = next((s for s in sections if s[1] == 11), None)  # SHT_DYNSYM
        if dynsym is None:
            raise Skip("niente simboli dinamici")
        strtab = sections[dynsym[6]]
        f.seek(strtab[4])
        names = f.read(strtab[5])
        f.seek(dynsym[4])
        table = f.read(dynsym[5])
    at = names.find(b"\0" + symbol + b"\0")
    if at < 0:
        raise Skip(f"{symbol.decode()} non c'è")
    wanted = struct.pack("<I", at + 1)
    pos = table.find(wanted)
    while pos >= 0 and pos % 16:
        pos = table.find(wanted, pos + 1)
    if pos < 0:
        raise Skip(f"{symbol.decode()} senza voce")
    return struct.unpack_from("<I", table, pos + 4)[0] & ~1, writable


def armcap_address(func, read32):
    """L'indirizzo di OPENSSL_armcap_P dal codice di OPENSSL_rdtsc caricato in func."""
    words = [read32(func + 4 * i) for i in range(4)]
    if ((words[0] & 0xFFFFF000) != _LDR_LITERAL or words[1:] != [_LDR_PC_R0, _LDRB_R0, _TST_TICK]):
        raise Skip("codice di OPENSSL_rdtsc diverso da quello conosciuto: " + " ".join(f"{w:08x}" for w in words))
    literal = func + 8 + (words[0] & 0xFFF)  # pc = istruzione + 8
    got = (func + 4) + 8 + read32(literal)
    return read32(got)


class Memory:
    """La memoria di questo processo (Kodi) con ctypes."""

    def __init__(self):
        import ctypes
        self.ctypes = ctypes

    def read32(self, address):
        return self.ctypes.c_uint32.from_address(address).value

    def write32(self, address, value):
        self.ctypes.c_uint32.from_address(address).value = value


def disable_tick(log, maps="/proc/self/maps", memory=None, machine=None):
    """Spegne ARMV7_TICK in OpenSSL dentro Kodi. -> True se l'ha spento ora."""
    try:
        machine = machine or os.uname().machine
        if not machine.startswith("arm"):
            raise Skip(f"processore {machine}")
        with open(maps, encoding="ascii", errors="replace") as f:
            base, path = find_library(f.read())
        rdtsc, writable = elf_info(path)
        memory = memory or Memory()
        armcap = armcap_address(base + rdtsc, memory.read32)
        if not any(base + start <= armcap < base + start + size for start, size in writable):
            raise Skip(f"OPENSSL_armcap_P fuori dai dati di {LIBRARY}: {armcap:#x}")
        value = memory.read32(armcap)
        if value > 0xFF:
            raise Skip(f"OPENSSL_armcap_P strano: {value:#x}")
        if not value & ARMV7_TICK:
            log(f"OpenSSL: il contatore del processore non è usato (armcap {value:#x})")
            return False
        memory.write32(armcap, value & ~ARMV7_TICK)
        log(f"OpenSSL: lettura del contatore del processore spenta (armcap {value:#x} -> "
            f"{memory.read32(armcap):#x}): niente più crash SIGILL in _armv7_tick")
        return True
    except Skip as e:
        log(f"OpenSSL: niente da fare ({e})")
    except (OSError, ValueError, struct.error, ImportError, AttributeError) as e:
        log(f"OpenSSL: non riesco a controllarlo: {e!r}")
    return False
