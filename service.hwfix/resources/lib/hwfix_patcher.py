"""Correzioni a lunghezza costante sui flussi video, per i decoder MStar/MediaTek (Xiaomi Mi TV).

Ogni correzione sostituisce byte con altrettanti byte: le posizioni nel file non cambiano, quindi Range,
seek e indici del container restano validi. Funziona su qualunque pezzo del file (anche a metà).

- DivX: firma "DivX..." nei dati utente MPEG-4 (00 00 01 B2) -> "Zzzz...". Il decoder M4V la rifiuta (0x90000008).
- H.264: SPS con timing VUI assurdo (es. num_units_in_tick=1, time_scale=48000 -> "24000 fps") -> tick plausibile
  con SPS della stessa lunghezza. Il decoder AVC lo rifiuta (Error Code 1000001 / 0x90000001).
"""
import re

DIVX = b"\x00\x00\x01\xb2DivX"
DIVX_FIX = b"\x00\x00\x01\xb2Zzzz"

# SPS H.264: header NAL (tipo 7) + profile_idc noto, preceduto da start code o da un campo lunghezza (avcC/in-band)
_SPS_RE = re.compile(rb"(?:\x00\x00\x01|\x00[\x08-\x7f])[\x27\x47\x67][\x42\x4d\x58\x64\x6e\x7a\xf4\x2c\x53\x56\x76\x80\x86\x8a]")
_HIGH = {100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135}
MAX_FPS = 300.0
HOLD = 512  # byte trattenuti tra un pezzo e l'altro per non spezzare un pattern


class _Bits:
    def __init__(self, data):
        self.d = data
        self.p = 0

    def u(self, n):
        v = 0
        for _ in range(n):
            byte = self.d[self.p >> 3]  # IndexError se finisce: gestito da chi chiama
            v = (v << 1) | ((byte >> (7 - (self.p & 7))) & 1)
            self.p += 1
        return v

    def ue(self):
        z = 0
        while self.u(1) == 0:
            z += 1
            if z > 31:
                raise ValueError("exp-golomb")
        return (1 << z) - 1 + self.u(z)

    def se(self):
        k = self.ue()
        return (k + 1) // 2 if k & 1 else -(k // 2)


def _unescape(nal):
    out = bytearray()
    zeros = 0
    for b in nal:
        if zeros >= 2 and b == 3:
            zeros = 0
            continue
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return bytes(out)


def _escape(rbsp):
    out = bytearray()
    zeros = 0
    for b in rbsp:
        if zeros >= 2 and b <= 3:
            out.append(3)
            zeros = 0
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return bytes(out)


_LEVELS = {9, 10, 11, 12, 13, 20, 21, 22, 30, 31, 32, 40, 41, 42, 50, 51, 52, 60, 61, 62}


def _hrd(r):
    cnt = r.ue() + 1
    if cnt > 32:
        raise ValueError("hrd")
    r.u(8)
    for _ in range(cnt):
        r.ue()
        r.ue()
        r.u(1)
    r.u(20)


def _timing_pos(rbsp):
    """Posizione in bit di num_units_in_tick nell'RBSP dell'SPS (header NAL incluso), o None.
    Valida l'SPS per intero (deve finire esattamente sul bit di stop): dati a caso non passano."""
    r = _Bits(rbsp)
    r.u(8)  # header NAL
    profile = r.u(8)
    r.u(8)
    if r.u(8) not in _LEVELS:
        raise ValueError("level")
    if r.ue() > 31:  # sps id
        raise ValueError("sps id")
    if profile in _HIGH:
        chroma = r.ue()
        if chroma == 3:
            r.u(1)
        r.ue()
        r.ue()
        r.u(1)
        if r.u(1):  # scaling matrix
            for i in range(12 if chroma == 3 else 8):
                if r.u(1):
                    last, nxt = 8, 8
                    for _ in range(16 if i < 6 else 64):
                        if nxt:
                            nxt = (last + r.se() + 256) % 256
                        last = nxt or last
    r.ue()  # log2_max_frame_num
    poc = r.ue()
    if poc == 0:
        r.ue()
    elif poc == 1:
        r.u(1)
        r.se()
        r.se()
        for _ in range(r.ue()):
            r.se()
    r.ue()
    r.u(1)
    r.ue()
    r.ue()
    if not r.u(1):  # frame_mbs_only
        r.u(1)
    r.u(1)
    if r.u(1):  # cropping
        for _ in range(4):
            r.ue()
    if not r.u(1):  # vui
        return None
    if r.u(1):
        if r.u(8) == 255:
            r.u(16)
            r.u(16)
    if r.u(1):
        r.u(1)
    if r.u(1):
        r.u(3)
        r.u(1)
        if r.u(1):
            r.u(24)
    if r.u(1):
        r.ue()
        r.ue()
    if not r.u(1):  # timing_info_present
        return None
    pos = r.p
    r.u(65)  # num_units_in_tick, time_scale, fixed_frame_rate_flag
    nal_hrd, vcl_hrd = r.u(1), 0
    if nal_hrd:
        _hrd(r)
    vcl_hrd = r.u(1)
    if vcl_hrd:
        _hrd(r)
    if nal_hrd or vcl_hrd:
        r.u(1)
    r.u(1)  # pic_struct_present
    if r.u(1):  # bitstream_restriction
        r.u(1)
        for _ in range(6):
            r.ue()
    if r.u(1) != 1:  # rbsp_stop_one_bit
        raise ValueError("stop bit")
    rest = rbsp[(r.p + 7) >> 3:]
    tail_bits = r.p & 7
    if tail_bits and rbsp[r.p >> 3] & ((1 << (8 - tail_bits)) - 1):
        raise ValueError("trailing bits")
    if rest.strip(b"\x00"):
        raise ValueError("dati dopo lo stop bit")
    return pos


def _set_bits(rbsp, pos, n, value):
    b = bytearray(rbsp)
    for i in range(n):
        bit = (value >> (n - 1 - i)) & 1
        idx, sh = (pos + i) >> 3, 7 - ((pos + i) & 7)
        b[idx] = (b[idx] & ~(1 << sh)) | (bit << sh)
    return bytes(b)


def fix_sps(nal):
    """SPS escaped (header NAL incluso) -> SPS corretto della stessa lunghezza, o None se va bene così."""
    try:
        rbsp = _unescape(nal)
        pos = _timing_pos(rbsp)
        if pos is None:
            return None
        r = _Bits(rbsp)
        r.p = pos
        tick, scale = r.u(32), r.u(32)
    except (IndexError, ValueError):
        return None
    if not tick or not scale or scale / (2.0 * tick) <= MAX_FPS:
        return None
    for fps in (23.976, 24.0, 25.0, 29.97, 30.0, 50.0, 59.94, 60.0):
        base = scale / (2.0 * fps)
        for delta in range(0, 40):
            for new_tick in {int(round(base)) + delta, int(round(base)) - delta}:
                if new_tick < 1 or scale / (2.0 * new_tick) > MAX_FPS:
                    continue
                cand = _escape(_set_bits(rbsp, pos, 32, new_tick))
                if len(cand) == len(nal):
                    return cand
    return None


def _sps_end(buf, start):
    """Fine dell'SPS che inizia a start (dopo un start code): fino al prossimo start code o 0x00 di fine."""
    nxt = buf.find(b"\x00\x00\x01", start + 4)
    if nxt < 0:
        return None
    end = nxt
    while end > start and buf[end - 1] == 0:  # zeri finali / start code a 4 byte
        end -= 1
    return end


class Patcher:
    """Applica le correzioni a un flusso a pezzi. feed() restituisce i byte pronti, flush() il resto."""

    def __init__(self, cache=None):
        self.carry = b""
        self.cache = cache if cache is not None else {}  # SPS originale -> corretto (o None)
        self.fixed = {"divx": 0, "sps": 0}

    def _patch(self, buf):
        if DIVX in buf:
            n = buf.count(DIVX)
            buf = buf.replace(DIVX, DIVX_FIX)
            self.fixed["divx"] += n
        if b"\x27" in buf or b"\x47" in buf or b"\x67" in buf:
            out = None
            for m in _SPS_RE.finditer(buf):
                hdr = m.start()
                if buf[hdr:hdr + 3] == b"\x00\x00\x01":
                    start = hdr + 3
                    end = _sps_end(buf, start)
                else:  # campo lunghezza a 2 byte (avcC) o ultimi 2 di uno a 4 byte (in-band)
                    start = hdr + 2
                    end = start + int.from_bytes(buf[hdr:hdr + 2], "big")
                if end is None or end > len(buf) or end - start < 8:
                    continue
                nal = bytes(buf[start:end])
                if nal not in self.cache:
                    self.cache[nal] = fix_sps(nal)
                new = self.cache[nal]
                if new:
                    if out is None:
                        out = bytearray(buf)
                    out[start:end] = new
                    self.fixed["sps"] += 1
            if out is not None:
                buf = bytes(out)
        return buf

    def feed(self, chunk):
        buf = self._patch(self.carry + chunk)
        if len(buf) <= HOLD:
            self.carry = buf
            return b""
        self.carry = buf[-HOLD:]
        return buf[:-HOLD]

    def flush(self):
        out, self.carry = self.carry, b""
        return out
