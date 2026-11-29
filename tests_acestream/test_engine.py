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

import pytest

from resources.lib import engine
from resources.lib.engine import Engine, EngineError

ELF = b"\x7fELF" + b"\x01" * 60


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
    """GitHub finto: la release `version` con l'archivio per armv7 e arm64 (e l'impronta, giusta o no)."""

    def __init__(self, version="1.4.0", bad_sha=False):
        self.calls, self.files = [], {}
        self.publish(version, bad_sha)

    def publish(self, version, bad_sha=False):
        self.version = version
        assets = []
        for triple in ("armv7-linux-androideabi", "aarch64-linux-android"):
            name = f"outpace-{version}-{triple}.tar.gz"
            body = tarball(version, triple)
            digest = "0" * 64 if bad_sha else hashlib.sha256(body).hexdigest()
            self.files[f"https://dl.test/{name}"] = body
            self.files[f"https://dl.test/{name}.sha256"] = f"{digest}  {name}\n".encode()
            assets += [{"name": name, "browser_download_url": f"https://dl.test/{name}", "size": len(body)},
                       {"name": name + ".sha256", "browser_download_url": f"https://dl.test/{name}.sha256"}]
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

    def __init__(self, tmp_path, net=None, abi="armv7", healthy=True, alive=True, ignores_term=False):
        self.net = net or Net()
        self.procs, self.healthy, self.alive, self.ignores_term = [], healthy, alive, ignores_term
        self.clock = [1_000_000.0]
        self.engine = Engine(str(tmp_path / "interna" / "zawardo-acestream"), str(tmp_path / "motore.log"),
                             fetch=self.net, local=self.local, popen=self.popen, abi=abi, now=lambda: self.clock[0],
                             sleep=self.sleep)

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
    assert engine.internal_root(env, isdir=lambda p: p == "/data/user/0/org.xbmc.kodi.beta/files") == \
        "/data/user/0/org.xbmc.kodi.beta/files/zawardo-acestream"
    assert engine.internal_root({}, isdir=lambda p: p == "/data/data/org.xbmc.kodi/files").startswith("/data/data/")
    with pytest.raises(EngineError):
        engine.internal_root({"HOME": "/home/io"}, isdir=lambda p: False)  # non Android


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


def test_versione_nuova_che_non_parte(tmp_path):
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    lab.net.publish("1.5.0")
    lab.alive = False  # il motore nuovo esce subito
    with pytest.raises(EngineError, match="non parte.*errore finto"):
        lab.engine.update(6888, force=True)
    assert lab.engine.current() == "1.4.0" and os.listdir(lab.engine.engines) == ["1.4.0"]


def test_mai_col_motore_acceso(tmp_path):
    lab = Lab(tmp_path)
    lab.engine.update(6888)
    lab.engine.start(6888)
    lab.net.publish("1.5.0")
    assert lab.engine.update(6888, force=True) is None and lab.engine.current() == "1.4.0"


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
