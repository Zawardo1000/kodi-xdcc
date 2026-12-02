"""Motore Outpace: quale file per quale processore, scaricamento con l'impronta, prova della versione nuova prima di
usarla, avvio col linker di sistema e arresto, motore rimasto acceso da prima. Rete e processi finti."""
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import time
import zipfile

import pytest

from resources.lib import engine
from resources.lib.engine import Engine, EngineError

ELF = b"\x7fELF" + b"\x01" * 60
EXE = b"MZ" + b"\x90" * 60


def zipball(version, triple="x86_64-pc-windows-msvc", content=EXE):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr(f"outpace-{version}-{triple}/README.md", b"leggimi")
        z.writestr(f"outpace-{version}-{triple}/outpace.exe", content)
    return data.getvalue()


def tarball(version, triple="armv7-linux-androideabi", content=ELF):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        for name, body in ((f"outpace-{version}-{triple}/README.md", b"leggimi"),
                           (f"outpace-{version}-{triple}/outpace", content)):
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return data.getvalue()


class Net:
    """GitHub finto: la release `version` come quella vera: per Android archivi con l'impronta accanto (.sha256),
    per Linux e Windows (zip) le impronte in SHA256SUMS. L'impronta può essere sbagliata."""

    def __init__(self, version="1.4.0", bad_sha=False):
        self.calls, self.files = [], {}
        self.publish(version, bad_sha)

    def publish(self, version, bad_sha=False):
        self.version = version
        assets, sums = [], []
        for triple in ("armv7-linux-androideabi", "aarch64-linux-android", "x86_64-unknown-linux-musl",
                       "x86_64-pc-windows-msvc"):
            windows = "windows" in triple
            name = f"outpace-{version}-{triple}" + (".zip" if windows else ".tar.gz")
            body = zipball(version, triple) if windows else tarball(version, triple)
            digest = "0" * 64 if bad_sha else hashlib.sha256(body).hexdigest()
            self.files[f"https://dl.test/{name}"] = body
            assets.append({"name": name, "browser_download_url": f"https://dl.test/{name}", "size": len(body)})
            if "android" in triple:
                self.files[f"https://dl.test/{name}.sha256"] = f"{digest}  {name}\n".encode()
                assets.append({"name": name + ".sha256", "browser_download_url": f"https://dl.test/{name}.sha256"})
            sums.append(f"{digest}  {name}")
        self.files["https://dl.test/SHA256SUMS"] = "\n".join(sums).encode()
        assets.append({"name": "SHA256SUMS", "browser_download_url": "https://dl.test/SHA256SUMS"})
        self.files[engine.RELEASES] = json.dumps({"tag_name": f"v{version}", "assets": assets}).encode()

    def __call__(self, url, accept=None, progress=None, timeout=30):
        self.calls.append(url)
        if url not in self.files:
            raise OSError(f"404 {url}")
        if progress:
            progress(len(self.files[url]), len(self.files[url]))
        return self.files[url]


class Proc:
    def __init__(self, cmd, alive=True, ignores_term=False, **kwargs):
        self.cmd, self.kwargs, self.pid = cmd, kwargs, 4242
        self.code = None if alive else 1
        self.ignores_term, self.signals = ignores_term, []

    def poll(self):
        return self.code

    def terminate(self):
        self.signals.append("TERM")
        if not self.ignores_term:
            self.code = 0

    def kill(self):
        self.signals.append("KILL")
        self.code = -9

    def wait(self, timeout=None):
        if self.code is None:
            raise subprocess.TimeoutExpired(self.cmd, timeout)
        return self.code


class Lab:
    """Engine con rete, processi e /healthz finti; il tempo avanza da solo a ogni attesa."""

    def __init__(self, tmp_path, net=None, abi="armv7", healthy=True, alive=True, ignores_term=False,
                 system="android"):
        self.net = net or Net()
        self.procs, self.healthy, self.alive, self.ignores_term = [], healthy, alive, ignores_term
        self.clock = [1_000_000.0]
        self.engine = Engine(str(tmp_path / "interna" / "zawardo-acestream"), str(tmp_path / "motore.log"),
                             fetch=self.net, local=self.local, popen=self.popen, abi=abi, now=lambda: self.clock[0],
                             sleep=self.sleep, system=system)

    def popen(self, cmd, **kwargs):
        kwargs["stdout"].write(b"outpace: avvio\nerrore finto\n")
        proc = Proc(cmd, alive=self.alive, ignores_term=self.ignores_term, **kwargs)
        self.procs.append(proc)
        return proc

    def local(self, url, timeout=3):
        if not self.healthy:
            raise OSError("connessione rifiutata")
        return b"ok"

    def sleep(self, seconds):
        self.clock[0] += seconds


@pytest.mark.parametrize("machine, has64, abi", [
    ("armv7l", False, "armv7"),  # Xiaomi Mi TV Q1: Cortex-A55 ma Android a 32 bit
    ("armv8l", True, "arm64"),  # Kodi a 32 bit su Android a 64 bit
    ("aarch64", True, "arm64"),
    ("aarch64", False, "armv7"),
    ("x86_64", True, "x86_64"),
])
def test_quale_motore(machine, has64, abi):
    assert engine.detect_abi(machine, exists=lambda path: has64) == abi


def test_processore_non_supportato():
    with pytest.raises(EngineError):
        engine.detect_abi("mips", exists=lambda path: False)


def test_cartella_interna_dal_pacchetto_di_kodi():
    env = {"HOME": "/storage/emulated/0/Android/data/org.xbmc.kodi.beta/files"}
    assert engine.internal_root(env, isdir=lambda p: p == "/data/user/0/org.xbmc.kodi.beta/files", system="android") \
        == "/data/user/0/org.xbmc.kodi.beta/files/zawardo-acestream"
    assert engine.internal_root({}, isdir=lambda p: p == "/data/data/org.xbmc.kodi/files",
                                system="android").startswith("/data/data/")
    with pytest.raises(EngineError):
        engine.internal_root({}, isdir=lambda p: False, system="android")


def test_cartella_su_linux_e_windows():
    """Fuori da Android il motore sta nella cartella dati dell'addon."""
    assert engine.internal_root({}, system="linux", fallback="/home/io/.kodi/addon_data/x") == \
        os.path.join("/home/io/.kodi/addon_data/x", "motore")
    with pytest.raises(EngineError):
        engine.internal_root({}, system="windows")


@pytest.mark.parametrize("env, platform_name, build_prop, system", [
    ({"ANDROID_ROOT": "/system"}, "linux", False, "android"),  # il Python di Kodi su Android dice "linux"
    ({}, "linux", True, "android"),
    ({}, "linux", False, "linux"),
    ({}, "win32", False, "windows"),
])
def test_quale_sistema(env, platform_name, build_prop, system):
    assert engine.detect_system(env, exists=lambda p: build_prop, platform_name=platform_name) == system


@pytest.mark.parametrize("machine, system, abi", [
    ("x86_64", "linux", "x86_64"), ("aarch64", "linux", "arm64"), ("armv7l", "linux", "armv7"),
    ("armv6l", "linux", "armv6"), ("AMD64", "windows", "x86_64"), ("ARM64", "windows", "arm64"),
])
def test_processore_fuori_da_android(machine, system, abi):
    assert engine.detect_abi(machine, exists=lambda p: False, system=system) == abi


def test_linux(tmp_path):
    """Linux: il file musl, l'impronta da SHA256SUMS, il motore avviato direttamente (senza linker)."""
    lab = Lab(tmp_path, abi="x86_64", system="linux")
    assert lab.engine.update(6888) == "1.4.0"
    assert any(url.endswith("x86_64-unknown-linux-musl.tar.gz") for url in lab.net.calls)
    assert "https://dl.test/SHA256SUMS" in lab.net.calls
    lab.engine.start(6888)
    proc = lab.procs[-1]
    assert proc.cmd == [lab.engine.binary("1.4.0"), "serve"] and proc.kwargs["start_new_session"]
    assert open(lab.engine.binary("1.4.0"), "rb").read() == ELF


def test_windows(tmp_path):
    """Windows: lo zip con outpace.exe, l'impronta da SHA256SUMS, il motore senza finestra della console."""
    lab = Lab(tmp_path, abi="x86_64", system="windows")
    assert lab.engine.update(6888) == "1.4.0"
    binary = lab.engine.binary("1.4.0")
    assert binary.endswith(os.path.join("1.4.0", "outpace.exe")) and open(binary, "rb").read() == EXE
    lab.engine.start(6888)
    proc = lab.procs[-1]
    assert proc.cmd == [binary, "serve"] and proc.kwargs["creationflags"] & 0x08000000
    assert "start_new_session" not in proc.kwargs


def test_windows_impronta_sbagliata(tmp_path):
    lab = Lab(tmp_path, net=Net(bad_sha=True), abi="x86_64", system="windows")
    with pytest.raises(EngineError, match="impronta"):
        lab.engine.update(6888)
    assert lab.engine.current() is None


def test_impronte_in_un_file_solo():
    sums = "a" * 64 + "  outpace-1.4.0-x.zip\n" + "b" * 64 + " *outpace-1.4.0-y.tar.gz\n"
    assert engine._digest_from(sums, "outpace-1.4.0-y.tar.gz") == "b" * 64
    assert engine._digest_from("c" * 64 + "\n", "qualsiasi") == "c" * 64  # file .sha256 con la sola impronta
    assert engine._digest_from(sums, "manca.zip") == ""


def test_primo_scaricamento_e_prova(tmp_path):
    lab = Lab(tmp_path)
    progress = []
    assert lab.engine.update(6888, progress=lambda done, total: progress.append(done)) == "1.4.0"
    binary = lab.engine.binary("1.4.0")
    assert lab.engine.current() == "1.4.0" and open(binary, "rb").read() == ELF and progress
    assert os.listdir(lab.engine.engines) == ["1.4.0"]  # niente cartelle a metà
    test = lab.procs[0]  # la prova: col linker, sulla porta dopo, poi spento
    assert test.cmd == ["/system/bin/linker", binary, "serve"] and test.signals == ["TERM"]
    assert test.kwargs["env"]["OUTPACE_BIND"] == "127.0.0.1:6889" and test.kwargs["start_new_session"]
    assert not lab.engine.running() and lab.engine.state()["pid"] is None


def test_android_vecchio_motore_avviato_direttamente(tmp_path):
    """Fino ad Android 9 il linker non avvia programmi, ma la cartella dati di Kodi si può eseguire."""
    lab = Lab(tmp_path)
    lab.engine._direct = True  # (da getprop: ro.build.version.sdk < 29)
    assert lab.engine.update(6888) == "1.4.0"
    lab.engine.start(6888)
    assert lab.procs[-1].cmd == [lab.engine.binary("1.4.0"), "serve"] and lab.engine.running()


def test_linker_che_non_avvia_programmi(tmp_path):
    """Versione di Android non nota: col linker; se risponde «helper program for shared library executables» (box
    Android 7-8, 02/12), di nuovo direttamente, e poi sempre così."""
    lab = Lab(tmp_path)
    lab.engine._direct = False
    assert lab.engine.update(6888) == "1.4.0"
    lab.engine._direct = None
    lab.engine.stop()

    def popen(cmd, **kwargs):
        linker = cmd[0].startswith("/system/bin/linker")
        kwargs["stdout"].write(b"This is /system/bin/linker, the helper program for shared library executables.\n"
                               if linker else b"outpace: avvio\n")
        proc = Proc(cmd, alive=not linker, **kwargs)
        lab.procs.append(proc)
        return proc

    lab.engine.popen = popen
    lab.engine._direct = None
    original = engine.android_sdk
    engine.android_sdk = lambda run=None: None  # (getprop non risponde)
    try:
        lab.engine.start(6888)
    finally:
        engine.android_sdk = original
    binary = lab.engine.binary("1.4.0")
    assert [p.cmd for p in lab.procs[-2:]] == [["/system/bin/linker", binary, "serve"], [binary, "serve"]]
    assert lab.engine.running() and lab.engine._direct is True


def test_versione_di_android():
    ok = lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=b"25\n")
    assert engine.android_sdk(ok) == 25

    def missing(*a, **k):
        raise FileNotFoundError("getprop")
    assert engine.android_sdk(missing) is None
    assert engine.android_sdk(lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=b"")) is None


def test_impronta_sbagliata(tmp_path):
    lab = Lab(tmp_path, net=Net(bad_sha=True))
    with pytest.raises(EngineError, match="impronta"):
        lab.engine.update(6888)
    assert lab.engine.current() is None and not lab.procs


def test_un_controllo_al_giorno_e_versione_nuova(tmp_path):
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    lab.net.publish("1.5.0")
    calls = len(lab.net.calls)
    assert lab.engine.update(6888) is None and len(lab.net.calls) == calls  # controllato da poco: niente rete
    lab.clock[0] += engine.CHECK_EVERY + 1
    assert lab.engine.update(6888) == "1.5.0"
    assert lab.engine.current() == "1.5.0" and os.listdir(lab.engine.engines) == ["1.5.0"]  # la vecchia via
    lab.clock[0] += engine.CHECK_EVERY + 1
    assert lab.engine.update(6888) is None  # già l'ultima


def test_controllo_a_ogni_avvio_di_kodi(tmp_path):
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    lab.net.publish("1.5.0")  # esce la sera
    calls = len(lab.net.calls)
    lab.clock[0] += engine.RECHECK_AFTER - 60
    assert lab.engine.update(6888) is None and len(lab.net.calls) == calls  # Kodi riaperto subito: niente rete
    lab.clock[0] += 120  # riaperto dopo più di un'ora: si controlla (prima: dopo un giorno)
    assert lab.engine.update(6888) == "1.5.0"


def test_versione_nuova_che_non_parte(tmp_path):
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    lab.net.publish("1.5.0")
    lab.alive = False  # il motore nuovo esce subito
    with pytest.raises(EngineError, match="non parte.*errore finto"):
        lab.engine.update(6888, force=True)
    assert lab.engine.current() == "1.4.0" and os.listdir(lab.engine.engines) == ["1.4.0"]


def test_versione_di_prova(tmp_path):
    lab = Lab(tmp_path)
    lab.engine.update(6888)  # la release 1.4.0
    built = tmp_path / "outpace"
    built.write_bytes(ELF)
    assert lab.engine.install_file("1.4.0-main", str(built), 6888) == "1.4.0-main"
    assert lab.engine.current() == "1.4.0-main" and os.listdir(lab.engine.engines) == ["1.4.0-main"]
    assert open(lab.engine.binary("1.4.0-main"), "rb").read() == ELF
    assert lab.procs[-1].kwargs["env"]["OUTPACE_BIND"] == "127.0.0.1:6889"  # provata sulla porta di prova
    lab.clock[0] += engine.CHECK_EVERY + 1
    assert lab.engine.update(6888) is None and lab.engine.current() == "1.4.0-main"  # il controllo giornaliero la tiene
    assert lab.engine.update(6888, force=True) == "1.4.0"  # «Aggiorna il motore»: torna la release
    assert lab.engine.current() == "1.4.0"
    lab.engine.install_file("1.4.0-main", str(built), 6888)
    lab.net.publish("1.5.0")
    lab.clock[0] += engine.CHECK_EVERY + 1
    assert lab.engine.update(6888) == "1.5.0" and os.listdir(lab.engine.engines) == ["1.5.0"]  # la release nuova


def test_versione_di_prova_sbagliata(tmp_path):
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    good, page = tmp_path / "outpace", tmp_path / "pagina.html"
    good.write_bytes(ELF)
    page.write_bytes(b"<html>")
    with pytest.raises(EngineError, match="non valida"):
        lab.engine.install_file("main", str(good), 6888)
    with pytest.raises(EngineError, match="non è un motore"):
        lab.engine.install_file("1.4.0-main", str(page), 6888)
    with pytest.raises(EngineError, match="non letto"):
        lab.engine.install_file("1.4.0-main", str(tmp_path / "manca"), 6888)
    lab.alive = False  # compilato male: esce subito
    with pytest.raises(EngineError, match="non parte"):
        lab.engine.install_file("1.4.0-main", str(good), 6888)
    assert lab.engine.current() == "1.4.0" and os.listdir(lab.engine.engines) == ["1.4.0"]  # resta la release


def test_mai_col_motore_acceso(tmp_path):
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    lab.engine.start(6888)
    lab.net.publish("1.5.0")
    assert lab.engine.update(6888, force=True) is None and lab.engine.current() == "1.4.0"


def test_porte_libere():
    """La prima porta libera; una occupata (come la P2P dall'app ufficiale Ace Stream) si salta."""
    import socket
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        taken = busy.getsockname()[1]
        assert engine.free_port(taken) == taken + 1 or engine.free_port(taken) > taken
        assert engine.free_port(taken, avoid={taken + 1}) not in (taken, taken + 1)
    with pytest.raises(EngineError):
        engine.free_port(taken, tries=0)


def test_porte_del_motore(tmp_path):
    """P2P non sulla 8621 del motore ufficiale, RTMP su una porta qualsiasi: il motore non si scontra con l'app
    ufficiale Ace Stream accesa."""
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    lab.engine.start(6888)
    env = lab.procs[-1].kwargs["env"]
    assert env["OUTPACE_PEER_LISTEN"].startswith("0.0.0.0:") and env["OUTPACE_PEER_LISTEN"] != "0.0.0.0:8621"
    assert int(env["OUTPACE_PEER_LISTEN"].rsplit(":", 1)[1]) >= engine.PEER_PORT
    assert env["OUTPACE_RTMP_BIND"] == "127.0.0.1:0"


def test_peer_e_log_precedente(tmp_path):
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    open(lab.engine.log_path, "wb").write(b"visione di prima\n")
    lab.engine.peers = 10
    lab.engine.start(6888)
    env = lab.procs[-1].kwargs["env"]
    assert env["OUTPACE_MAX_ACTIVE_UPSTREAMS"] == "10" and env["OUTPACE_MAX_PARALLEL_CONNECT"] == "30"
    assert "OUTPACE_STALE_UPSTREAM_TIMEOUT_MS" not in env  # quella di serie (12 s): con 6 il motore girava a vuoto
    assert env["OUTPACE_PREBUFFER_TIMEOUT_MS"] == "8000" and "OUTPACE_PREBUFFER_MS" not in env  # posizione invariata
    assert env["OUTPACE_HLS_AS_TS"] == "true" and env["OUTPACE_ENABLE_SEEDING"] == "true"
    assert env["OUTPACE_ENABLE_PORT_MAPPING"] == "0" and env["OUTPACE_ADOPT_INBOUND"] == "0"  # UPnP spento di serie
    old = os.path.join(os.path.dirname(lab.engine.log_path), "motore.old.log")
    assert open(old, "rb").read() == b"visione di prima\n"  # il log della volta prima resta
    assert engine.Engine("x", "y", system="linux").peers == 16  # di serie 16 (Outpace da solo ne usa 4)
    lab.engine.stop()
    lab.engine.seeding = False  # «Manda ai peer» spento
    lab.engine.start(6888)
    assert lab.procs[-1].kwargs["env"]["OUTPACE_ENABLE_SEEDING"] == "false"
    lab.engine.stop()
    lab.engine.port_mapping = True  # «Apri la porta sul router»: la mappa e scarica anche da chi si collega a noi
    lab.engine.start(6888)
    env = lab.procs[-1].kwargs["env"]
    assert env["OUTPACE_ENABLE_PORT_MAPPING"] == "1" and env["OUTPACE_ADOPT_INBOUND"] == "1"
    assert env["OUTPACE_PEER_LISTEN"] == "0.0.0.0:8631"


def test_avvio_e_arresto(tmp_path):
    lab = Lab(tmp_path, abi="arm64")
    lab.engine.update(6888)
    lab.engine.start(6888)
    proc = lab.procs[-1]
    assert proc.cmd[0] == "/system/bin/linker64" and proc.cmd[-1] == "serve"
    env = proc.kwargs["env"]
    assert env["OUTPACE_BIND"] == "127.0.0.1:6888" and env["OUTPACE_ACE_COMPAT"] == "true"
    assert env["OUTPACE_DATA_DIR"].startswith(lab.engine.root) and lab.engine.state()["pid"] == 4242
    lab.engine.start(6888)  # già acceso: niente secondo processo
    assert lab.procs[-1] is proc and lab.engine.running()
    lab.engine.stop()
    assert proc.signals == ["TERM"] and not lab.engine.running()


def test_motore_che_non_risponde(tmp_path):
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    lab.healthy, lab.ignores_term = False, True
    with pytest.raises(EngineError, match="non parte"):
        lab.engine.start(6888)
    assert lab.procs[-1].signals == ["TERM", "KILL"]  # non si chiude da solo: ucciso


def test_motore_non_scaricato(tmp_path):
    with pytest.raises(EngineError, match="non ancora scaricato"):
        Lab(tmp_path).engine.start(6888)


def test_archivio_senza_programma():
    with pytest.raises(EngineError):
        engine.extract_binary(tarball("1.4.0", content=b"non un ELF"))
    with pytest.raises(EngineError):
        engine.extract_binary(b"non un archivio")
    with pytest.raises(EngineError):
        engine.extract_binary(zipball("1.4.0", content=b"non un exe"), windows=True)
    assert engine.extract_binary(zipball("1.4.0"), windows=True) == EXE


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="serve /proc")
def test_motore_rimasto_acceso_da_prima(tmp_path):
    """Kodi finito male: il motore della volta prima (pid in stato.json, riconosciuto dalla riga di comando) si
    ferma prima di avviarne uno nuovo; un processo che non è il nostro no."""
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    ours = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", lab.engine.binary("1.4.0")])
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        lab.engine.sleep = time.sleep
        lab.engine._save_state(pid=other.pid)
        lab.engine.stop_leftover()
        assert other.poll() is None
        lab.engine._save_state(pid=ours.pid)
        lab.engine.stop_leftover()
        assert ours.wait(5) is not None and lab.engine.state()["pid"] is None
    finally:
        for proc in (ours, other):
            proc.kill()
            proc.wait()


def test_connessione_al_primo_indirizzo_che_risponde(monkeypatch):
    """livetv.sx ha due indirizzi e uno non risponde: si prova tutti insieme, vince quello vivo, subito."""
    import socket
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(4)
    port = server.getsockname()[1]
    real = socket.getaddrinfo

    def two_addresses(host, port_, *a, **k):
        if host == "due.test":  # prima uno che non risponde (TEST-NET-1), poi quello vivo
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", port_)),
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port_))]
        return real(host, port_, *a, **k)

    monkeypatch.setattr(socket, "getaddrinfo", two_addresses)
    started = time.monotonic()
    sock = engine.race_connect(("due.test", port), timeout=15)
    try:
        assert sock.getpeername() == ("127.0.0.1", port) and time.monotonic() - started < 3
        assert sock.gettimeout() == 15  # poi il timeout normale per leggere
    finally:
        sock.close()
        server.close()


def test_connessione_nessun_indirizzo_risponde(monkeypatch):
    import socket
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()  # nessuno in ascolto: rifiutata subito
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port_, *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port_))] * 2)
    with pytest.raises(OSError):
        engine.race_connect(("due.test", port), timeout=3)


def test_contesto_tls_uno_per_processo():
    assert engine._context() is engine._context()
