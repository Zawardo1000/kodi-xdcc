"""
Il motore Outpace (github.com/outpace-stream/outpace-engine, AGPL-3.0: un motore Ace Stream open source) dentro Kodi,
senza app esterne: su Android, Linux (anche LibreELEC/CoreELEC) e Windows.

- Android (target API 29+) non lascia eseguire un file della cartella dati di un'app (exec), ma lascia caricarlo come
  codice: il motore si avvia col linker di sistema, "/system/bin/linker <motore> serve", come fa l'app Outpace per
  Android. Deve stare nella cartella interna di Kodi (/data/user/0/<pacchetto>/files): quella su /storage, dove
  stanno gli addon e la cartella .kodi, è montata noexec. Verificato su Android 10 (Xiaomi Mi TV Q1, Kodi 21.3).
  Fino ad Android 9 il linker non avvia programmi («This is /system/bin/linker, the helper program for shared
  library executables», su un box Android 7-8) ma la cartella dati si può ancora eseguire: lì il motore si avvia
  direttamente (direct(): la versione da getprop; se non si sa, col linker e, se risponde così, direttamente).
- Linux e Windows: il motore si avvia direttamente, dalla cartella dati dell'addon (motore/). Su Linux i file
  "musl" della release, che non dipendono dalle librerie del sistema; su Windows senza finestra della console.

- Versioni: la release più recente su GitHub, il file per sistema e processore, verificato con l'impronta SHA-256
  pubblicata (accanto al file, o in SHA256SUMS). Ogni versione in engines/<versione>/; quella in uso è in
  stato.json. Una versione nuova si prova (deve rispondere a /healthz) prima di diventare quella in uso; poi le altre
  si cancellano. Se non va, resta la vecchia.
- Versione di prova (install_file): un motore compilato a mano, per provare correzioni non ancora in una release. Si
  chiama «<release>-<nome>» (es. 1.4.0-main): il controllo giornaliero la tiene finché non esce una release più nuova
  dei suoi primi tre numeri, «Aggiorna il motore» (force) rimette la release.
- Processo: lo avvia e lo ferma il servizio (service.py), che ne aspetta la fine (niente processi zombi). Il numero
  del processo resta in stato.json: uno rimasto da una sessione di Kodi finita male si ferma al prossimo avvio.
- Rete: l'API solo su 127.0.0.1 (non ha autenticazione), cartelle dati e cache sue. Le porte le sceglie l'addon:
  di serie Outpace apre la P2P su 0.0.0.0:8621, la stessa dell'app ufficiale Ace Stream (se è accesa il motore non
  parte: «AddrInUse», visto su Windows), e l'RTMP su 127.0.0.1:1935, che non serve. Qui la P2P è PEER_PORT (o la
  prima libera dopo), l'RTMP una qualsiasi libera, e l'API la prima libera dalla porta chiesta.

Funzioni bloccanti: dal servizio, in un suo thread.
"""

import errno
import hashlib
import http.client
import io
import json
import os
import platform
import re
import selectors
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile

RELEASES = "https://api.github.com/repos/outpace-stream/outpace-engine/releases/latest"
USER_AGENT = "Kodi plugin.video.zawardo-acestream"
CHECK_EVERY = 6 * 3600  # controllo delle versioni nuove mentre Kodi resta acceso
RECHECK_AFTER = 3600  # ...e a ogni avvio di Kodi, se l'ultimo ha più di tanto (fino alla 0.5.6: uno al giorno, e la
# 1.5.0, uscita la sera, si è dovuta cercare a mano)
PREBUFFER_DEADLINE_MS = 8000  # il video parte al più tanto dopo il primo dato, anche con meno dei 30 s di riserva: la
# posizione resta quella (circa 30 s dietro la diretta) e il resto della riserva arriva mentre si guarda (di serie
# 15 s).
# Provati 5 s sulla Xiaomi (02/12): al più 3 s guadagnati, solo sui canali lenti, che partivano con 6 s di riserva e si
# fermavano subito (SkySP PL: 52 s fermo su 81); l'utente ha preferito il margine
# il file della release per (sistema, processore)
_TRIPLES = {
    ("android", "arm64"): "aarch64-linux-android", ("android", "armv7"): "armv7-linux-androideabi",
    ("android", "x86_64"): "x86_64-linux-android",
    ("linux", "x86_64"): "x86_64-unknown-linux-musl", ("linux", "arm64"): "aarch64-unknown-linux-musl",
    ("linux", "armv7"): "armv7-unknown-linux-musleabihf", ("linux", "armv6"): "arm-unknown-linux-musleabihf",
    ("windows", "x86_64"): "x86_64-pc-windows-msvc", ("windows", "arm64"): "aarch64-pc-windows-msvc",
}
_LINKERS = {"arm64": "/system/bin/linker64", "x86_64": "/system/bin/linker64", "armv7": "/system/bin/linker"}
LINKER_MIN_SDK = 29  # Android 10: da qui il linker avvia anche i programmi (e la cartella dati non si esegue più)
_LINKER_HELP = "helper program for shared library executables"  # la risposta del linker di Android 9 e prima
_HEALTH_TIMEOUT = 15  # secondi perché il motore appena avviato risponda (di solito meno di uno)
PEER_PORT = 8631  # P2P: non la 8621 del motore ufficiale Ace Stream
DEFAULT_PEERS = 16  # peer da cui un canale scarica insieme (di serie Outpace ne usa 4: sulla Xiaomi, non raggiungibile
# da fuori, 2-4 peer attivi e blocchi di 12 s quando smettevano di consegnare; con 8, su DAZN1, i peer avevano i pezzi
# ma ce li mandavano più piano della diretta, 0,59 pezzi/s contro 0,74: ognuno serve molti spettatori)
_PORT_TRIES = 20
_TEST_PORT_OFFSET = 1  # la prova di una versione nuova: sulla porta dopo quella del motore
_MAX_BINARY = 64 * 1024 * 1024
_TEST_VERSION = re.compile(r"^\d+\.\d+\.\d+-[0-9A-Za-z][0-9A-Za-z._-]{0,30}$")  # 1.4.0-main
_CHUNK = 64 * 1024
_NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: su Windows il motore senza finestra della console
_NEW_GROUP = 0x00000200  # CREATE_NEW_PROCESS_GROUP


class EngineError(Exception):
    """Il motore non si è potuto scaricare, provare o avviare (il messaggio si può mostrare)."""


def version_tuple(text):
    return tuple(int(n) for n in re.findall(r"\d+", text or "")[:3])


def detect_system(env=None, exists=os.path.exists, platform_name=None):
    """"android", "linux" o "windows" (il Python di Kodi su Android dice "linux": lo si riconosce da Android)."""
    env = os.environ if env is None else env
    name = platform_name or sys.platform
    if name.startswith("win"):
        return "windows"
    if name == "android" or env.get("ANDROID_ROOT") or env.get("ANDROID_DATA") or exists("/system/build.prop"):
        return "android"
    if name.startswith("linux"):
        return "linux"
    raise EngineError(f"sistema non supportato dal motore: {name}")


def detect_abi(machine=None, exists=os.path.exists, system="android"):
    """Il processore per il file del motore. Su Android arm64 o x86_64 se il sistema ha il linker a 64 bit (anche con
    Kodi a 32 bit, che vede "armv8l"), armv7 per Android a 32 bit."""
    machine = (machine or platform.machine()).lower()
    if system == "android":
        has64 = exists("/system/bin/linker64")
        if machine in ("aarch64", "arm64", "armv8l", "armv8") and has64:
            return "arm64"
        if machine in ("x86_64", "amd64") and has64:
            return "x86_64"
        if machine.startswith("arm") or machine in ("aarch64", "arm64"):
            return "armv7"
    else:
        if machine in ("x86_64", "amd64"):
            return "x86_64"
        if machine in ("aarch64", "arm64"):
            return "arm64"
        if system == "linux" and machine in ("armv7l", "armv8l", "armv7"):
            return "armv7"
        if system == "linux" and machine.startswith("armv6"):
            return "armv6"
    raise EngineError(f"processore non supportato dal motore: {machine} ({system})")


def internal_root(env=None, isdir=os.path.isdir, system=None, fallback=None):
    """La cartella del motore. Android: nella memoria interna di Kodi (il pacchetto si ricava da HOME, che su
    Android è la cartella esterna dell'app, /storage/emulated/0/Android/data/<pacchetto>/files). Linux e Windows:
    fallback/motore (la cartella dati dell'addon)."""
    env = os.environ if env is None else env
    system = system or detect_system(env)
    if system != "android":
        if not fallback:
            raise EngineError("cartella dati dell'addon non indicata")
        return os.path.join(fallback, "motore")
    found = re.search(r"/Android/data/([^/]+)/", (env.get("HOME") or "") + "/")
    package = found[1] if found else "org.xbmc.kodi"
    for base in (f"/data/user/0/{package}/files", f"/data/data/{package}/files"):
        if isdir(base):
            return os.path.join(base, "zawardo-acestream")
    raise EngineError("cartella interna di Kodi non trovata")


def android_sdk(run=subprocess.run):
    """La versione delle API di Android (ro.build.version.sdk), None se non si sa."""
    try:
        out = run(["/system/bin/getprop", "ro.build.version.sdk"], capture_output=True, timeout=5).stdout
        return int(out.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def free_port(preferred, host="127.0.0.1", tries=_PORT_TRIES, avoid=()):
    """La prima porta libera da preferred in poi (su host), salvo quelle in avoid. EngineError se nessuna."""
    for port in range(preferred, preferred + tries):
        if port in avoid:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
        return port
    raise EngineError(f"nessuna porta libera tra {preferred} e {preferred + tries - 1}")


_CONTEXT = []  # il contesto TLS di questo processo


def _context():
    """Il contesto TLS, uno per processo. I certificati del sistema se Python li trova (Kodi su Android e Windows,
    Linux), se no quelli di certifi: prima certifi a ogni connessione, 0,4 s per rileggerne 140 sulla Xiaomi (0,06
    così)."""
    if not _CONTEXT:
        paths = ssl.get_default_verify_paths()
        if sys.platform == "win32" or paths.cafile or paths.capath:
            _CONTEXT.append(ssl.create_default_context())
        else:
            try:
                import certifi
                _CONTEXT.append(ssl.create_default_context(cafile=certifi.where()))
            except Exception:
                _CONTEXT.append(ssl.create_default_context())
    return _CONTEXT[0]


def race_connect(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    """Connessione TCP a tutti gli indirizzi del nome insieme: si tiene il primo che risponde e gli altri si chiudono
    (come i browser). socket.create_connection li prova uno alla volta, ognuno per tutto il timeout: livetv.sx ha due
    indirizzi e uno non risponde (31.58.210.186, 02/12), e una pagina poteva aspettare 15 s, 30 con un redirect."""
    host, port = address
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    if len(infos) < 2:
        return socket.create_connection(address, timeout, source_address)
    wait = None if timeout is socket._GLOBAL_DEFAULT_TIMEOUT else timeout
    deadline = None if wait is None else time.monotonic() + wait
    error = None
    with selectors.DefaultSelector() as selector:
        try:
            for family, kind, proto, _, addr in infos:
                sock = socket.socket(family, kind, proto)
                sock.setblocking(False)
                try:
                    if source_address:
                        sock.bind(source_address)
                    code = sock.connect_ex(addr)
                except OSError as e:
                    sock.close()
                    error = e
                    continue
                if code not in (0, errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY):
                    sock.close()
                    error = OSError(code, os.strerror(code))
                    continue
                selector.register(sock, selectors.EVENT_WRITE)
            while selector.get_map():
                left = None if deadline is None else deadline - time.monotonic()
                if left is not None and left <= 0:
                    break
                for key, _ in selector.select(left):
                    sock = key.fileobj
                    selector.unregister(sock)
                    code = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                    if code:
                        sock.close()
                        error = OSError(code, os.strerror(code))
                        continue
                    sock.setblocking(True)
                    sock.settimeout(wait)
                    return sock
        finally:
            for key in list(selector.get_map().values()):
                key.fileobj.close()
    raise error or socket.timeout("timed out")


class _RacingHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS con race_connect al posto di socket.create_connection."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = race_connect


class _RacingHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_RacingHTTPSConnection, req, context=self._context)


def open_url(url, accept=None, progress=None, timeout=30):
    """Scarica url (byte). progress(fatti, totale) durante lo scaricamento."""
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    request = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(_RacingHTTPSHandler(context=_context()))
    with opener.open(request, timeout=timeout) as response:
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


def extract_binary(data, windows=False):
    """Il programma dall'archivio della release ("outpace" da un .tar.gz, "outpace.exe" da uno .zip per Windows),
    senza estrarre altro."""
    name, magic = ("outpace.exe", b"MZ") if windows else ("outpace", b"\x7fELF")
    binary = None
    try:
        if windows:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for info in archive.infolist():
                    if os.path.basename(info.filename) == name and info.file_size <= _MAX_BINARY:
                        binary = archive.read(info)
                        break
        else:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                for member in tar.getmembers():
                    if member.isfile() and os.path.basename(member.name) == name and member.size <= _MAX_BINARY:
                        with tar.extractfile(member) as f:
                            binary = f.read()
                        break
    except (tarfile.TarError, zipfile.BadZipFile, OSError, EOFError) as e:
        raise EngineError(f"archivio del motore illeggibile: {e}") from None
    if binary and binary.startswith(magic):
        return binary
    raise EngineError("nell'archivio del motore non c'è il programma")


def _digest_from(text, name):
    """L'impronta di name in un file di impronte ("<impronta>  <nome>" per riga, o solo l'impronta)."""
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 1 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
        if len(parts) >= 2 and parts[-1].lstrip("*") == name:
            return parts[0].lower()
    return ""


class Engine:
    def __init__(self, root, log_path, log=lambda text: None, fetch=open_url, local=local_get,
                 popen=subprocess.Popen, abi=None, now=time.time, sleep=time.sleep, system=None, direct=None):
        self.root = root
        self.engines = os.path.join(root, "engines")
        self.state_path = os.path.join(root, "stato.json")
        self.log_path = log_path
        self.log, self.fetch, self.local, self.popen = log, fetch, local, popen
        self._direct = direct  # Android: motore avviato direttamente (True) o col linker (False); None: da sapere
        self.now, self.sleep = now, sleep
        self.system = system or detect_system()
        self.peers = DEFAULT_PEERS
        self.seeding = True  # manda ai peer i pezzi che ha (OUTPACE_ENABLE_SEEDING; dalla 1.5.0 anche a quelli da cui
        # scarica: centinaia di kB/s sui canali pieni)
        self.port_mapping = False  # apre la porta P2P sul router (UPnP-IGD, poi NAT-PMP) e scarica anche dai peer che
        # si collegano a noi: OUTPACE_ENABLE_PORT_MAPPING + OUTPACE_ADOPT_INBOUND (di serie a quelli solo si manda)
        self._abi = abi
        self.proc = None
        self.port = None

    @property
    def abi(self):
        if self._abi is None:
            self._abi = detect_abi(system=self.system)
        return self._abi

    @property
    def windows(self):
        return self.system == "windows"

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
        return os.path.join(self.engines, version, "outpace.exe" if self.windows else "outpace")

    def current(self):
        """La versione in uso, se il suo file c'è."""
        version = self.state().get("attuale")
        return version if version and os.path.isfile(self.binary(version)) else None

    # ---- versioni ----

    def latest(self):
        """(versione, url dell'archivio, url delle impronte, nome dell'archivio) dell'ultima release per questo
        sistema e processore."""
        try:
            data = json.loads(self.fetch(RELEASES, accept="application/vnd.github+json"))
            version = str(data["tag_name"]).lstrip("v")
            assets = {a["name"]: a["browser_download_url"] for a in data.get("assets") or []}
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise EngineError(f"versioni del motore non lette da GitHub: {e}") from None
        triple = _TRIPLES.get((self.system, self.abi))
        name = f"outpace-{version}-{triple}" + (".zip" if self.windows else ".tar.gz")
        sums = assets.get(name + ".sha256") or assets.get("SHA256SUMS")
        if not triple or name not in assets or not sums:
            raise EngineError(f"nella versione {version} manca il motore per {self.system} {self.abi}")
        return version, assets[name], sums, name

    def install(self, version, url, sha_url, name="", progress=None):
        """Scarica e verifica la versione, la mette in engines/<versione> (non la rende quella in uso)."""
        try:
            data = self.fetch(url, progress=progress, timeout=120)
            want = _digest_from(self.fetch(sha_url).decode("ascii", "replace"), name or url.rsplit("/", 1)[-1])
        except (OSError, ValueError) as e:
            raise EngineError(f"motore {version} non scaricato: {e}") from None
        if not want or hashlib.sha256(data).hexdigest() != want:
            raise EngineError(f"motore {version}: l'impronta non corrisponde, scaricamento scartato")
        self._place(version, extract_binary(data, self.windows))

    def _place(self, version, binary):
        """Il motore in engines/<versione> (non lo rende quello in uso)."""
        tmp = os.path.join(self.engines, version + ".nuovo")
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        path = os.path.join(tmp, os.path.basename(self.binary(version)))
        with open(path, "wb") as f:
            f.write(binary)
        os.chmod(path, 0o700)
        final = os.path.join(self.engines, version)
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)

    def update(self, port, force=False, progress=None):
        """Se c'è una versione più nuova (al massimo un controllo ogni RECHECK_AFTER, salvo force o motore mancante), la
        scarica, la prova e la rende quella in uso; le altre si cancellano. Mai col motore acceso. -> la versione
        nuova, o None. EngineError se non riesce (resta quella di prima)."""
        if self.running():
            return None
        current = self.current()
        if current and not force and self.now() - self.state().get("controllato", 0) < RECHECK_AFTER:
            return None
        version, url, sha_url, name = self.latest()
        self._save_state(controllato=int(self.now()))
        if current and version_tuple(version) <= version_tuple(current) and not (force and current != version):
            return None  # (con force, una versione di prova torna la release)
        self.log(f"motore {version} disponibile (in uso: {current or 'nessuno'}): lo scarico")
        self.install(version, url, sha_url, name, progress)
        self._adopt(version, port)
        return version

    def install_file(self, version, path, port):
        """Una versione di prova da un file (il motore, o l'archivio come quelli delle release): provata e resa quella
        in uso come una release nuova. Mai col motore acceso. -> la versione. EngineError se non va (resta quella di
        prima)."""
        if not _TEST_VERSION.match(version or ""):
            raise EngineError(f"versione di prova non valida: «{version}» (es. 1.4.0-main)")
        if self.running():
            raise EngineError("il motore è acceso: si installa a motore spento")
        try:
            with open(path, "rb") as f:
                data = f.read(_MAX_BINARY + 1)
        except OSError as e:
            raise EngineError(f"file del motore non letto: {e}") from None
        if path.endswith((".tar.gz", ".tgz", ".zip")):
            data = extract_binary(data, self.windows)
        if len(data) > _MAX_BINARY or not data.startswith(b"MZ" if self.windows else b"\x7fELF"):
            raise EngineError("il file non è un motore per questo sistema")
        self.log(f"motore di prova {version} da {path}")
        self._place(version, data)
        self._adopt(version, port)
        return version

    def _adopt(self, version, port):
        """Prova la versione (sulla porta di prova) e la rende quella in uso; le altre si cancellano."""
        try:
            self.start(free_port(port + _TEST_PORT_OFFSET), version)
        except EngineError:
            shutil.rmtree(os.path.join(self.engines, version), ignore_errors=True)
            raise
        finally:
            self.stop()
        self._save_state(attuale=version)
        for entry in os.listdir(self.engines):
            if entry != version:
                shutil.rmtree(os.path.join(self.engines, entry), ignore_errors=True)
        self.log(f"motore {version} in uso")

    # ---- processo ----

    def env(self, port, peer_port=PEER_PORT):
        return dict(os.environ, OUTPACE_BIND=f"127.0.0.1:{port}", OUTPACE_DATA_DIR=os.path.join(self.root, "data"),
                    OUTPACE_CACHE_DIR=os.path.join(self.root, "cache"), OUTPACE_ACE_COMPAT="true",
                    OUTPACE_PEER_LISTEN=f"0.0.0.0:{peer_port}", OUTPACE_RTMP_BIND="127.0.0.1:0",
                    OUTPACE_MAX_ACTIVE_UPSTREAMS=str(self.peers),
                    OUTPACE_MAX_PARALLEL_CONNECT=str(max(12, self.peers * 3)),  # dopo un blocco: peer nuovi prima
                    OUTPACE_PREBUFFER_TIMEOUT_MS=str(PREBUFFER_DEADLINE_MS),
                    OUTPACE_ENABLE_SEEDING="true" if self.seeding else "false",
                    OUTPACE_ENABLE_PORT_MAPPING="1" if self.port_mapping else "0",
                    OUTPACE_ADOPT_INBOUND="1" if self.port_mapping else "0",
                    OUTPACE_HLS_AS_TS="true")  # i canali che nel catalogo sono HLS: come TS, quello che diciamo a Kodi
    # L'attesa prima di buttare via tutti i peer (OUTPACE_STALE_UPSTREAM_TIMEOUT_MS) resta quella di serie, 12 s: con 6
    # (0.4.0-0.5.1) il motore ripartiva da 1-4 peer, dopo 6 s li buttava di nuovo e così via (11 volte in 88 s sulla
    # Xiaomi, 4 MB arrivati), finché Kodi, 20 s senza dati, chiudeva lo stream.

    def direct(self):
        """Android: il motore si esegue direttamente (fino ad Android 9) o col linker di sistema (da Android 10)."""
        if self._direct is None:
            sdk = android_sdk()
            self._direct = sdk is not None and sdk < LINKER_MIN_SDK
        return self._direct

    def command(self, version):
        binary = self.binary(version)
        if self.system == "android" and not self.direct():
            return [_LINKERS[self.abi], binary, "serve"]
        return [binary, "serve"]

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
        extra = {"creationflags": _NO_WINDOW | _NEW_GROUP} if self.windows else {"start_new_session": True}
        peer = free_port(PEER_PORT, "0.0.0.0", avoid={port})
        os.makedirs(self.root, exist_ok=True)
        if os.path.exists(self.log_path):  # quello della volta prima resta (motore.old.log), per capire cos'è successo
            base, ext = os.path.splitext(self.log_path)
            try:
                os.replace(self.log_path, base + ".old" + ext)
            except OSError:
                pass
        with open(self.log_path, "wb") as log:
            self.proc = self.popen(self.command(version), stdout=log, stderr=subprocess.STDOUT,
                                   env=self.env(port, peer), cwd=self.root, **extra)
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
        if self.system == "android" and not self._direct and _LINKER_HELP in tail:
            self.log("il linker di questo Android non avvia programmi: avvio il motore direttamente")
            self._direct = True
            return self.start(port, version)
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

    def _is_ours(self, pid):
        """Il processo pid è un nostro motore? Linux e Android: dalla riga di comando; Windows: dal nome."""
        if self.windows:
            try:
                out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                     text=True, timeout=10, creationflags=_NO_WINDOW).stdout
            except (OSError, subprocess.SubprocessError):
                return False
            return out.lower().startswith('"outpace.exe"')
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                return self.engines.encode() in f.read()
        except OSError:
            return False

    def stop_leftover(self):
        """Un motore rimasto acceso da una sessione di Kodi finita male (pid in stato.json, ed è proprio il nostro)."""
        pid = self.state().get("pid")
        if not pid:
            return
        try:
            pid = int(pid)
        except ValueError:
            pid = 0
        if pid and self._is_ours(pid):
            self.log(f"fermo il motore rimasto acceso (pid {pid})")
            try:
                if self.windows:
                    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=10,
                                   creationflags=_NO_WINDOW)
                else:
                    os.kill(pid, signal.SIGTERM)
                    for _ in range(20):
                        self.sleep(0.25)
                        os.kill(pid, 0)
                    os.kill(pid, signal.SIGKILL)
            except (OSError, subprocess.SubprocessError):
                pass
        self._save_state(pid=None)

    def _log_tail(self):
        try:
            with open(self.log_path, "rb") as f:
                lines = f.read()[-2000:].decode("utf-8", "replace").strip().splitlines()
        except OSError:
            return ""
        return " | ".join(lines[-3:])[-300:]
