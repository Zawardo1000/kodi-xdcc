"""
Il motore Outpace (github.com/outpace-stream/outpace-engine, AGPL-3.0: un motore Ace Stream open source) dentro Kodi
su Android, senza app esterne.

Android (target API 29+) non lascia eseguire un file della cartella dati di un'app (exec), ma lascia caricarlo come
codice: il motore si avvia col linker di sistema, "/system/bin/linker <motore> serve", come fa l'app Outpace per
Android. Deve stare nella cartella interna di Kodi (/data/user/0/<pacchetto>/files): quella su /storage, dove stanno
gli addon e la cartella .kodi, è montata noexec. Verificato su Android 10 (Xiaomi Mi TV Q1, Kodi 21.3).

- Versioni: la release più recente su GitHub, il file per il processore (arm64, armv7 o x86_64; armv7 anche sui
  processori a 64 bit con Android a 32 bit, come molte TV), verificato con l'impronta SHA-256 pubblicata accanto.
  Ogni versione in engines/<versione>/outpace; quella in uso è in stato.json. Una versione nuova si prova (deve
  rispondere a /healthz) prima di diventare quella in uso; poi le altre si cancellano. Se non va, resta la vecchia.
- Processo: lo avvia e lo ferma il servizio (service.py), che ne aspetta la fine (niente processi zombi). Il numero
  del processo resta in stato.json: uno rimasto da una sessione di Kodi finita male si ferma al prossimo avvio.
- Rete: solo 127.0.0.1 (l'API del motore non ha autenticazione), cartelle dati e cache sue.

Funzioni bloccanti: dal servizio, in un suo thread.
"""

import hashlib
import io
import json
import os
import platform
import re
import shutil
import signal
import ssl
import subprocess
import tarfile
import time
import urllib.request

RELEASES = "https://api.github.com/repos/outpace-stream/outpace-engine/releases/latest"
USER_AGENT = "Kodi plugin.video.zawardo-acestream"
CHECK_EVERY = 24 * 3600  # controllo delle versioni nuove
_TRIPLES = {"arm64": "aarch64-linux-android", "armv7": "armv7-linux-androideabi", "x86_64": "x86_64-linux-android"}
_LINKERS = {"arm64": "/system/bin/linker64", "x86_64": "/system/bin/linker64", "armv7": "/system/bin/linker"}
_HEALTH_TIMEOUT = 15  # secondi perché il motore appena avviato risponda (di solito meno di uno)
_TEST_PORT_OFFSET = 1  # la prova di una versione nuova: sulla porta dopo quella del motore
_MAX_BINARY = 64 * 1024 * 1024
_CHUNK = 64 * 1024


class EngineError(Exception):
    """Il motore non si è potuto scaricare, provare o avviare (il messaggio si può mostrare)."""


def version_tuple(text):
    return tuple(int(n) for n in re.findall(r"\d+", text or "")[:3])


def detect_abi(machine=None, exists=os.path.exists):
    """Il file del motore da usare: arm64 o x86_64 se il sistema ha il linker a 64 bit (anche con Kodi a 32 bit, che
    vede "armv8l"), armv7 per Android a 32 bit."""
    machine = (machine or platform.machine()).lower()
    has64 = exists("/system/bin/linker64")
    if machine in ("aarch64", "arm64", "armv8l", "armv8") and has64:
        return "arm64"
    if machine in ("x86_64", "amd64") and has64:
        return "x86_64"
    if machine.startswith("arm") or machine in ("aarch64", "arm64"):
        return "armv7"
    raise EngineError(f"processore non supportato dal motore: {machine}")


def internal_root(env=None, isdir=os.path.isdir):
    """La cartella del motore nella memoria interna di Kodi. Il pacchetto di Kodi si ricava da HOME, che su Android è
    la cartella esterna dell'app (/storage/emulated/0/Android/data/<pacchetto>/files)."""
    env = os.environ if env is None else env
    found = re.search(r"/Android/data/([^/]+)/", (env.get("HOME") or "") + "/")
    package = found[1] if found else "org.xbmc.kodi"
    for base in (f"/data/user/0/{package}/files", f"/data/data/{package}/files"):
        if isdir(base):
            return os.path.join(base, "zawardo-acestream")
    raise EngineError("cartella interna di Kodi non trovata (il motore gira solo su Android)")


def _context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def open_url(url, accept=None, progress=None, timeout=30):
    """Scarica url (byte). progress(fatti, totale) durante lo scaricamento."""
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout, context=_context()) as response:
        total = int(response.headers.get("Content-Length") or 0)
        data = bytearray()
        while True:
            chunk = response.read(_CHUNK)
            if not chunk:
                break
            data += chunk
            if progress:
                progress(len(data), total)
        return bytes(data)


_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 127.0.0.1: mai da un proxy


def local_get(url, timeout=3):
    with _LOCAL.open(url, timeout=timeout) as response:
        return response.read()


def extract_binary(data):
    """Il programma "outpace" dall'archivio della release (.tar.gz), senza estrarre altro."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for member in tar.getmembers():
                if member.isfile() and os.path.basename(member.name) == "outpace" and member.size <= _MAX_BINARY:
                    with tar.extractfile(member) as f:
                        binary = f.read()
                    if binary[:4] == b"\x7fELF":
                        return binary
    except (tarfile.TarError, OSError, EOFError) as e:
        raise EngineError(f"archivio del motore illeggibile: {e}") from None
    raise EngineError("nell'archivio del motore non c'è il programma")


class Engine:
    def __init__(self, root, log_path, log=lambda text: None, fetch=open_url, local=local_get,
                 popen=subprocess.Popen, abi=None, now=time.time, sleep=time.sleep):
        self.root = root
        self.engines = os.path.join(root, "engines")
        self.state_path = os.path.join(root, "stato.json")
        self.log_path = log_path
        self.log, self.fetch, self.local, self.popen = log, fetch, local, popen
        self.now, self.sleep = now, sleep
        self._abi = abi
        self.proc = None
        self.port = None

    @property
    def abi(self):
        if self._abi is None:
            self._abi = detect_abi()
        return self._abi

    # ---- stato ----

    def state(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self, **changes):
        data = self.state()
        data.update(changes)
        os.makedirs(self.root, exist_ok=True)
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, self.state_path)

    def binary(self, version):
        return os.path.join(self.engines, version, "outpace")

    def current(self):
        """La versione in uso, se il suo file c'è."""
        version = self.state().get("attuale")
        return version if version and os.path.isfile(self.binary(version)) else None

    # ---- versioni ----

    def latest(self):
        """(versione, url dell'archivio, url dell'impronta, byte) dell'ultima release per questo processore."""
        try:
            data = json.loads(self.fetch(RELEASES, accept="application/vnd.github+json"))
            version = str(data["tag_name"]).lstrip("v")
            assets = {a["name"]: a for a in data.get("assets") or []}
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise EngineError(f"versioni del motore non lette da GitHub: {e}") from None
        name = f"outpace-{version}-{_TRIPLES[self.abi]}.tar.gz"
        if name not in assets or name + ".sha256" not in assets:
            raise EngineError(f"nella versione {version} manca il motore per {self.abi}")
        return (version, assets[name]["browser_download_url"], assets[name + ".sha256"]["browser_download_url"],
                int(assets[name].get("size") or 0))

    def install(self, version, url, sha_url, progress=None):
        """Scarica e verifica la versione, la mette in engines/<versione> (non la rende quella in uso)."""
        try:
            data = self.fetch(url, progress=progress, timeout=120)
            want = self.fetch(sha_url).decode("ascii", "replace").split()[0].lower()
        except (OSError, ValueError, IndexError) as e:
            raise EngineError(f"motore {version} non scaricato: {e}") from None
        if hashlib.sha256(data).hexdigest() != want:
            raise EngineError(f"motore {version}: l'impronta non corrisponde, scaricamento scartato")
        binary = extract_binary(data)
        tmp = os.path.join(self.engines, version + ".nuovo")
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        with open(os.path.join(tmp, "outpace"), "wb") as f:
            f.write(binary)
        os.chmod(os.path.join(tmp, "outpace"), 0o700)
        final = os.path.join(self.engines, version)
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)

    def update(self, port, force=False, progress=None):
        """Se c'è una versione più nuova (al massimo un controllo ogni CHECK_EVERY, salvo force o motore mancante), la
        scarica, la prova e la rende quella in uso; le altre si cancellano. Mai col motore acceso. -> la versione
        nuova, o None. EngineError se non riesce (resta quella di prima)."""
        if self.running():
            return None
        current = self.current()
        if current and not force and self.now() - self.state().get("controllato", 0) < CHECK_EVERY:
            return None
        version, url, sha_url, _ = self.latest()
        self._save_state(controllato=int(self.now()))
        if current and version_tuple(version) <= version_tuple(current):
            return None
        self.log(f"motore {version} disponibile (in uso: {current or 'nessuno'}): lo scarico")
        self.install(version, url, sha_url, progress)
        try:
            self.start(port + _TEST_PORT_OFFSET, version)
        except EngineError:
            shutil.rmtree(os.path.join(self.engines, version), ignore_errors=True)
            raise
        finally:
            self.stop()
        self._save_state(attuale=version)
        for name in os.listdir(self.engines):
            if name != version:
                shutil.rmtree(os.path.join(self.engines, name), ignore_errors=True)
        self.log(f"motore {version} in uso")
        return version

    # ---- processo ----

    def env(self, port):
        return dict(os.environ, OUTPACE_BIND=f"127.0.0.1:{port}", OUTPACE_DATA_DIR=os.path.join(self.root, "data"),
                    OUTPACE_CACHE_DIR=os.path.join(self.root, "cache"), OUTPACE_ACE_COMPAT="true")

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def healthy(self, port):
        try:
            return self.local(f"http://127.0.0.1:{port}/healthz", timeout=2).strip() == b"ok"
        except (OSError, ValueError):
            return False

    def start(self, port, version=None):
        """Avvia il motore (se non è già acceso) e aspetta che risponda. EngineError se non parte."""
        if self.running() and self.port == port:
            return
        self.stop()
        self.stop_leftover()
        version = version or self.current()
        if not version:
            raise EngineError("motore non ancora scaricato")
        cmd = [_LINKERS[self.abi], self.binary(version), "serve"]
        os.makedirs(self.root, exist_ok=True)
        with open(self.log_path, "wb") as log:
            self.proc = self.popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=self.env(port), cwd=self.root,
                                   start_new_session=True)
        self.port = port
        self._save_state(pid=self.proc.pid)
        deadline = self.now() + _HEALTH_TIMEOUT
        while self.now() < deadline:
            if self.proc.poll() is not None:
                break
            if self.healthy(port):
                self.log(f"motore {version} acceso su 127.0.0.1:{port}")
                return
            self.sleep(0.25)
        tail = self._log_tail()
        self.stop()
        raise EngineError(f"il motore {version} non parte" + (f": {tail}" if tail else ""))

    def stop(self):
        proc, self.proc, self.port = self.proc, None, None
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)
        else:
            proc.wait()
        self._save_state(pid=None)

    def stop_leftover(self):
        """Un motore rimasto acceso da una sessione di Kodi finita male (pid in stato.json, ed è proprio il nostro)."""
        pid = self.state().get("pid")
        if not pid:
            return
        try:
            with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
                ours = self.engines.encode() in f.read()
        except (OSError, ValueError):
            ours = False
        if ours:
            self.log(f"fermo il motore rimasto acceso (pid {pid})")
            try:
                os.kill(int(pid), signal.SIGTERM)
                for _ in range(20):
                    self.sleep(0.25)
                    os.kill(int(pid), 0)
                os.kill(int(pid), signal.SIGKILL)
            except OSError:
                pass
        self._save_state(pid=None)

    def _log_tail(self):
        try:
            with open(self.log_path, "rb") as f:
                lines = f.read()[-2000:].decode("utf-8", "replace").strip().splitlines()
        except OSError:
            return ""
        return " | ".join(lines[-3:])[-300:]
