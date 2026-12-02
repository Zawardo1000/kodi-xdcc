"""
Addon Kodi Zawardo AceStream: stream Ace Stream col motore Outpace dentro Kodi (nessuna app esterna). Il motore lo
gestisce il servizio (service.py): qui menu, preferiti, cronologia, importazione dei link e l'attesa prima del video.

«Preferiti da Telegram»: la lista condivisa che gli amministratori del bot LVI caricano da Telegram (/xdcc ace),
letta dal server (resources/lib/remote.py) con la chiave che il Kodi riceve collegandosi a Telegram (/xdcc kodi
CODICE, come gli altri addon). Si rilegge al massimo una volta l'ora (TELEGRAM_EVERY) o con «Aggiorna»; l'ultima
letta resta in telegram.json, così si vede anche col server che non risponde. Si cambia solo da Telegram: qui si
guarda e se ne copia un canale nei preferiti.

Percorsi (plugin://plugin.video.zawardo-acestream/?azione=...):
- (nessuna)                      menu principale
- preferiti / cronologia         gli stream salvati e quelli guardati (i più recenti prima)
- telegram / telegram_aggiorna   la lista condivisa da Telegram (e rileggerla subito)
- livetv / livetv_aggiorna       Live soccer: le partite di oggi di sette competizioni da LiveTV
                                 (resources/lib/livetv.py; la lista si rilegge al massimo ogni LIVETV_EVERY secondi, o
                                 con «Aggiorna»)
- livetv_partita&pagina=...      i link Ace Stream di una partita (riletti al massimo ogni LIVETV_LINKS_EVERY secondi,
                                 o con «Aggiorna i link»: livetv_partita_aggiorna); guardati senza un nome loro: nella
                                 cronologia va il nome che il canale ha già (preferiti o cronologia), se no quello del
                                 motore
- aggiorna                       rilegge la lista che si sta guardando
- collega                        collega questo Kodi a Telegram (codice da mandare al bot)
- importa                        legge i link Ace Stream da un file (pagina HTML, lista M3U, testo) e fa scegliere
                                 quali mettere nei preferiti, col loro nome
- guarda&id=...[&nome=...]       avvia il motore se serve, aspetta i peer e i primi dati, poi apre il video; anche
                                 nella forma di Horus: ?action=play&id=... (o &url=acestream://...)
- apri                           scrivere un ID o un link (solo per prove)
- pref_aggiungi / pref_rinomina / pref_sposta&dove=su|giu|cima / pref_togli / cron_togli / cron_svuota
                                 dal menu tenendo premuto OK
- motore                         controlla subito se c'è un motore più nuovo (rimette la release al posto di una
                                 versione di prova)
- motore_file&file=...&versione=...
                                 nascosta: installa una versione di prova da un file (es. 1.4.0-main), dal servizio
- impostazioni
"""

import contextlib
import importlib
import json
import os
import random
import re
import sys
import threading
import time
from urllib.parse import parse_qsl, urlencode

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

from resources.lib import links
from resources.lib.store import Store


class _Lazy:
    """Un modulo caricato al primo uso: le liste (Cronologia, Preferiti, Live soccer già letta) non usano il motore, e
    caricare questi moduli (ssl, tarfile, zipfile, urllib...) costava 0,9 s su 1,3 aprendo la Cronologia su un box
    Amlogic con Android 6 (02/12). Con un lock: Live soccer legge le 7 competizioni in 7 thread, ognuno al primo uso di
    engine.open_url, e importlib.util.LazyLoader di Python 3.11 (Kodi 21) coi thread insieme fallisce (0.6.4)."""

    def __init__(self, name):
        self._name, self._module, self._lock = name, None, threading.Lock()

    def __getattr__(self, attr):  # (solo per quello che non c'è già qui: il modulo, e i nomi messi dai test)
        if self._module is None:
            with self._lock:
                if self._module is None:
                    self._module = importlib.import_module(self._name)
        return getattr(self._module, attr)


ace, audio, dns, engine, livetv = (_Lazy("resources.lib." + name)
                                   for name in ("ace", "audio", "dns", "engine", "livetv"))
remote_lib = _Lazy("resources.lib.remote")  # (non «remote»: è la funzione che crea il client del server)

ADDON = xbmcaddon.Addon()
ADDON_ID = "plugin.video.zawardo-acestream"
BASE = sys.argv[0] if sys.argv else f"plugin://{ADDON_ID}/"
HANDLE = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].lstrip("-").isdigit() else -1
TITLE = "Zawardo AceStream"
P = "zawardoace."
_ENGINE_TIMEOUT = 300  # secondi: la prima volta il motore si scarica (circa 5 MB)
_PEERS_TIMEOUT = 90  # senza dati per tanto: lo stream non c'è o nessuno lo trasmette
READY_BYTES = 2 * 1024 * 1024  # dati del motore prima di aprire il video (Kodi molla dopo ~20 s senza dati)
_READY_AFTER = 15  # ... o, se scarica ma piano, dopo tanti secondi dal primo dato
_IMPORT_MASK = ".html|.htm|.txt|.m3u|.m3u8|.json"
_ANDROID_DOWNLOADS = "/storage/emulated/0/Download/"
TELEGRAM_EVERY = 3600  # secondi tra una lettura e l'altra della lista da Telegram
LIVETV_EVERY = 600  # secondi: le partite di oggi da LiveTV si rileggono al massimo così spesso (tornando indietro)
LIVETV_LINKS_EVERY = 300  # secondi: i link di una partita, idem (tornando da un canale Kodi rifà la lista)
_PAIR_POLL = 3


def plugin_url(**params):
    return BASE + "?" + urlencode(params)


def log(text):
    xbmc.log(f"[{TITLE}] {text}", xbmc.LOGINFO)


def store():
    return Store(xbmcvfs.translatePath(ADDON.getAddonInfo("profile")))


def refresh():
    xbmc.executebuiltin("Container.Refresh")


def profile_path(name):
    return os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo("profile")), name)


def remote(with_key=True):
    return remote_lib.Remote(ADDON.getSetting("server").strip() or remote_lib.DEFAULT_SERVER,
                  ADDON.getSetting("chiave") if with_key else "")


# ---- motore (lo gestisce il servizio) ----

def request_engine(dialog):
    """Chiede il motore al servizio e aspetta che sia acceso. -> la porta; None se annullato. engine.EngineError se
    non parte."""
    home = xbmcgui.Window(10000)
    request = f"{time.time():.3f}-{random.randint(0, 9999)}"
    home.setProperty(P + "vivo", str(time.time()))
    home.setProperty(P + "richiesta", request)
    monitor = xbmc.Monitor()
    deadline = time.time() + _ENGINE_TIMEOUT
    while time.time() < deadline:
        if dialog.iscanceled():
            return None
        if home.getProperty(P + "risposta") == request:
            state = home.getProperty(P + "stato")
            if state == "pronto":
                return int(home.getProperty(P + "porta"))
            raise engine.EngineError(home.getProperty(P + "messaggio") or "motore non avviato")
        dialog.update(0, home.getProperty(P + "messaggio") or "Avvio il motore…")
        home.setProperty(P + "vivo", str(time.time()))
        if monitor.waitForAbort(0.3):
            return None
    raise engine.EngineError("il servizio dell'addon non risponde: riavvia Kodi")


def engine_label():
    try:
        version = engine.Engine(engine.internal_root(fallback=profile_path("")), "").current()
    except engine.EngineError as e:
        return f"Motore Outpace: {e}"
    return f"Motore Outpace {version}" if version else "Motore Outpace: si scarica alla prima visione"


# ---- visione ----

def _progress_text(st, title):
    head = title or "Collegamento allo stream…"
    if st["status"] == "prebuf" or not st["peers"]:
        return f"{head}\nCerco i peer… ({st['peers']})"
    return f"{head}\nPeer: {st['peers']} · {st['speed_down']:.0f} KB/s · {st['downloaded'] / 1048576:.1f} MB"


def wait_stream(dialog, stream):
    """Aspetta che il motore abbia i primi dati. -> True pronto, False annullato. ace.AceError se non arrivano."""
    started, first_data = time.time(), None
    monitor = xbmc.Monitor()
    home = xbmcgui.Window(10000)
    while True:
        if dialog.iscanceled():
            return False
        st = ace.stat(stream["stat_url"]) if stream["stat_url"] else {"status": "dl", "peers": 1, "speed_down": 0,
                                                                        "downloaded": READY_BYTES}
        if st["status"] == "err":
            raise ace.AceError("il motore non riesce a scaricare lo stream")
        if st["downloaded"] and first_data is None:
            first_data = time.time()
        if st["downloaded"] >= READY_BYTES or (first_data is not None and time.time() - first_data >= _READY_AFTER):
            return True
        if first_data is None and time.time() - started > _PEERS_TIMEOUT:
            raise ace.AceError("nessun dato: lo stream non c'è o in questo momento nessuno lo trasmette")
        dialog.update(min(99, st["downloaded"] * 100 // READY_BYTES), _progress_text(st, stream["title"]))
        home.setProperty(P + "vivo", str(time.time()))
        if monitor.waitForAbort(1):
            return False


def playing_channel(content_id):
    """Kodi sta riproducendo questo canale (dal nostro motore)?"""
    try:
        player = xbmc.Player()
        playing = player.getPlayingFile() if player.isPlaying() else ""
    except RuntimeError:
        return False
    return bool(playing) and xbmcgui.Window(10000).getProperty(P + "cid:" + playing) == content_id


def watch(content_id, name=""):
    if not content_id:
        xbmcgui.Dialog().ok(TITLE, "Link Ace Stream non valido.")
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    dialog = xbmcgui.DialogProgress()
    dialog.create(TITLE, "Avvio il motore…")
    stream, ok, port = None, False, None
    try:
        port = request_engine(dialog)
        if port is not None:
            stream = ace.start_stream(port, content_id)
            ok = wait_stream(dialog, stream)
    except (engine.EngineError, ace.AceError) as e:
        log(f"{content_id}: {e}")
        dialog.close()
        xbmcgui.Dialog().ok(TITLE, str(e))
    finally:
        dialog.close()
    if not ok:
        if stream:
            ace.stop(stream["command_url"])
            if not playing_channel(content_id):  # rilanciato mentre lo si guardava: quello che va resta
                ace.close(port, content_id)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    name = name or store().name_of(content_id) or stream["title"] or links.default_name(content_id)
    store().add_history(content_id, name)
    home = xbmcgui.Window(10000)
    home.setProperty(P + "cmd:" + stream["playback_url"], stream["command_url"])  # per il servizio
    home.setProperty(P + "cid:" + stream["playback_url"], content_id)
    home.setProperty(P + "aperto", json.dumps({"t": time.time(), "url": stream["playback_url"], "nome": name,
                                               "stat": stream["stat_url"]}))
    try:  # niente passthrough (resources/lib/audio.py); dopo «aperto», se no il servizio lo rimetterebbe subito
        audio.Audio(profile_path("audio.json"), log=log).stereo()
    except (audio.AudioError, OSError, KeyError, TypeError, ValueError) as e:
        log(f"audio dei canali non impostato: {e}")
    log(f"passo a Kodi {name} ({content_id})")
    item = xbmcgui.ListItem(name, path=stream["playback_url"])
    item.setMimeType("video/mp2t")  # l'indirizzo non ha estensione: se no Kodi lo prende per audio
    item.setContentLookup(False)
    tag = item.getVideoInfoTag()
    tag.setTitle(name)
    tag.setMediaType("video")
    xbmcplugin.setResolvedUrl(HANDLE, True, item)


# ---- liste ----

def folder(label, **params):
    return plugin_url(**params), xbmcgui.ListItem(label), True


def action(label, **params):
    item = xbmcgui.ListItem(label)
    item.setProperty("IsPlayable", "false")
    return plugin_url(**params), item, False


def playable(entry, menu):
    name = entry.get("nome") or links.default_name(entry["id"])
    item = xbmcgui.ListItem(name)
    item.setProperty("IsPlayable", "true")
    tag = item.getVideoInfoTag()
    tag.setTitle(name)
    tag.setMediaType("video")
    item.addContextMenuItems(menu)
    return plugin_url(azione="guarda", id=entry["id"], nome=name), item, False


def end(items, content="videos"):
    xbmcplugin.setContent(HANDLE, content)
    xbmcplugin.addDirectoryItems(HANDLE, items, len(items))
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=False)


def main_menu():
    s = store()
    favorites, history = len(s.favorites()), len(s.history())
    end([
        folder("Live soccer", azione="livetv"),
        folder(f"Preferiti ({favorites})" if favorites else "Preferiti", azione="preferiti"),
        folder("Preferiti da Telegram", azione="telegram"),
        folder("Cronologia", azione="cronologia"),
        action("Importa link (pagina, lista M3U, testo)", azione="importa"),
        action(engine_label(), azione="motore"),
        action("Apri un ID o un link (prova)", azione="apri"),
        action("Impostazioni", azione="impostazioni"),
    ], content="files")


def run(**params):
    return f"RunPlugin({plugin_url(**params)})"


def show_favorites():
    entries = store().favorites()
    items = []
    for n, e in enumerate(entries):
        menu = [("Rinomina", run(azione="pref_rinomina", id=e["id"]))]
        if n > 0:
            menu += [("Sposta su", run(azione="pref_sposta", id=e["id"], dove="su"))]
        if n < len(entries) - 1:
            menu += [("Sposta giù", run(azione="pref_sposta", id=e["id"], dove="giu"))]
        if n > 1:
            menu += [("Sposta in cima", run(azione="pref_sposta", id=e["id"], dove="cima"))]
        menu += [("Togli dai preferiti", run(azione="pref_togli", id=e["id"]))]
        items.append(playable(e, menu))
    if not items:
        items = [action("Nessun preferito: «Importa link», o dalla cronologia tenendo premuto OK", azione="importa")]
    end(items)


def show_history():
    s = store()
    items = []
    for e in s.history():
        menu = [] if s.is_favorite(e["id"]) else [
            ("Aggiungi ai preferiti", run(azione="pref_aggiungi", id=e["id"], nome=e.get("nome") or ""))]
        menu += [("Togli dalla cronologia", run(azione="cron_togli", id=e["id"])),
                 ("Svuota la cronologia", run(azione="cron_svuota"))]
        items.append(playable(e, menu))
    end(items)


def channel_item(content_id, label, menu):
    """Un canale da guardare senza un nome suo (dalla pagina di una partita): watch() userà quello che ha già nei
    preferiti o nella cronologia, se no quello del motore."""
    item = xbmcgui.ListItem(label)
    item.setProperty("IsPlayable", "true")
    tag = item.getVideoInfoTag()
    tag.setTitle(label)
    tag.setMediaType("video")
    item.addContextMenuItems(menu)
    return plugin_url(azione="guarda", id=content_id), item, False


# ---- Live soccer (LiveTV) ----

def livetv_base():
    return livetv.base_url(ADDON.getSetting("livetv"))


def livetv_fetch(url):
    return engine.open_url(url, timeout=15).decode("utf-8", "replace")


def livetv_dns():
    """Il DNS per LiveTV: Quad9 cifrato (resources/lib/dns.py; il provider può bloccare livetv.sx), se non è spento
    nelle impostazioni."""
    if ADDON.getSetting("livetv_dns") == "false":
        return contextlib.nullcontext()
    return dns.resolving(log=lambda text: log("LiveTV: " + text))


def livetv_today():
    """Le partite di oggi: (partite, competizioni non lette). Dalla copia di prima se è di oggi, dello stesso sito e
    letta da meno di LIVETV_EVERY secondi (Kodi rilegge la lista tornando indietro da una partita)."""
    now = time.localtime()
    day, base = time.strftime("%Y-%m-%d", now), livetv_base()
    try:
        with open(profile_path("livetv.json"), encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    if (isinstance(cache, dict) and cache.get("giorno") == day and cache.get("sito") == base
            and 0 <= time.time() - cache.get("letto", 0) < LIVETV_EVERY):
        return cache.get("partite") or [], []
    with livetv_dns():
        matches, failed = livetv.today_matches(base, livetv_fetch, now.tm_mday, now.tm_mon,
                                               log=lambda text: log("LiveTV, non letta: " + text, xbmc.LOGWARNING))
    if not failed:  # con qualche pagina non letta si riprova la prossima volta
        os.makedirs(os.path.dirname(profile_path("livetv.json")), exist_ok=True)
        tmp = profile_path("livetv.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"giorno": day, "sito": base, "letto": time.time(), "partite": matches}, f, ensure_ascii=False)
        os.replace(tmp, profile_path("livetv.json"))
    return matches, failed


def show_livetv():
    matches, failed = livetv_today()
    if failed:
        xbmcgui.Dialog().notification(TITLE, "LiveTV non risponde per: " + ", ".join(failed),
                                      xbmcgui.NOTIFICATION_ERROR, 6000)
    items = []
    for m in matches:
        label = f"{m['ora']}  {m['nome']}  ·  {m['competizione']}"
        if m["pagina"]:
            items.append(folder(label, azione="livetv_partita", pagina=m["pagina"], nome=m["nome"]))
        else:  # la pagina della partita non c'è ancora
            items.append(action(label + "  (ancora senza pagina)", azione="livetv_aggiorna"))
    if not items and len(failed) < len(livetv.COMPETITIONS):
        items.append(action("Oggi nessuna partita di " + ", ".join(n for _, n in livetv.COMPETITIONS),
                            azione="livetv_aggiorna"))
    items.append(action("Aggiorna", azione="livetv_aggiorna"))
    end(items, content="files")


def _links_cache():
    try:
        with open(profile_path("livetv_link.json"), encoding="utf-8") as f:
            cache = json.load(f)
        return cache if isinstance(cache, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_links_cache(cache):
    os.makedirs(os.path.dirname(profile_path("livetv_link.json")), exist_ok=True)
    tmp = profile_path("livetv_link.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)
    os.replace(tmp, profile_path("livetv_link.json"))


def match_links(page_url):
    """I link Ace Stream di una partita: dalla copia letta da meno di LIVETV_LINKS_EVERY secondi, se c'è. OSError o
    ValueError se LiveTV non risponde. Una pagina ancora senza link non si tiene (arrivano poco prima dell'inizio)."""
    now = time.time()
    cache = {url: entry for url, entry in _links_cache().items()
             if isinstance(entry, dict) and 0 <= now - entry.get("letto", 0) < LIVETV_LINKS_EVERY}
    if page_url in cache:
        return cache[page_url].get("link") or []
    with livetv_dns():
        found = livetv.parse_links(livetv_fetch(page_url))
    if found:
        cache[page_url] = {"letto": now, "link": found}
    _save_links_cache(cache)
    return found


def forget_match_links(page_url):
    cache = _links_cache()
    if cache.pop(page_url, None) is not None:
        _save_links_cache(cache)


def show_match(page_url, match_name):
    base = livetv_base()
    if not page_url.startswith(base + "/"):  # solo pagine del sito delle impostazioni
        end([action("Pagina non di LiveTV", azione="livetv")], content="files")
        return
    try:
        found = match_links(page_url)
    except (OSError, ValueError) as e:
        log(f"LiveTV {page_url}: {e}")
        xbmcgui.Dialog().notification(TITLE, f"LiveTV non risponde: {e}", xbmcgui.NOTIFICATION_ERROR, 6000)
        end([action("Riprova", azione="aggiorna")], content="files")
        return
    s = store()
    items = []
    for link in found:
        known = s.name_of(link["id"])
        label = livetv.link_label(link)
        menu = [] if s.is_favorite(link["id"]) else [
            ("Aggiungi ai preferiti", run(azione="pref_aggiungi", id=link["id"],
                                          nome=known or f"{link['lingua'] or 'Ace Stream'} · {match_name}"))]
        items.append(channel_item(link["id"], f"{known} · {label}" if known else label, menu))
    if items:
        items.append(action("Aggiorna i link", azione="livetv_partita_aggiorna", pagina=page_url))
    else:
        items.append(action("Ancora nessun link Ace Stream: di solito arrivano poco prima dell'inizio (OK per "
                            "riprovare)", azione="aggiorna"))
    end(items)


# ---- preferiti da Telegram ----

def _read_cache():
    try:
        with open(profile_path("telegram.json"), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_cache(data):
    os.makedirs(os.path.dirname(profile_path("telegram.json")), exist_ok=True)
    tmp = profile_path("telegram.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, profile_path("telegram.json"))


def telegram_list(force=False):
    """La lista da Telegram: (dati, problema). Si rilegge dal server se è vecchia (o con force); se il server non
    risponde resta l'ultima letta, col problema da mostrare."""
    cache = _read_cache()
    if not force and time.time() - cache.get("letto", 0) < TELEGRAM_EVERY:
        return cache, ""
    try:
        data = remote().ace_list()
    except remote_lib.RemoteError as e:
        if e.status == 401:
            return cache, "Kodi non collegato o non più autorizzato: ricollegalo a Telegram."
        return cache, e.message
    cache = {"lista": str(data.get("lista") or ""), "file": str(data.get("file") or ""),
             "aggiornata": str(data.get("aggiornata") or ""), "letto": time.time()}
    _write_cache(cache)
    return cache, ""


def show_telegram(force=False):
    if not ADDON.getSetting("chiave"):
        end([action("Collega a Telegram (codice da mandare al bot)", azione="collega")], content="files")
        return
    data, problem = telegram_list(force)
    if problem:
        xbmcgui.Dialog().notification(TITLE, problem, xbmcgui.NOTIFICATION_ERROR, 6000)
    s = store()
    items = []
    for name, content_id in links.parse(data.get("lista", "")):
        entry = {"id": content_id, "nome": name or links.default_name(content_id)}
        menu = [] if s.is_favorite(content_id) else [
            ("Aggiungi ai preferiti", run(azione="pref_aggiungi", id=content_id, nome=entry["nome"]))]
        items.append(playable(entry, menu))
    when = f" · aggiornata il {data['aggiornata']}" if data.get("aggiornata") else ""
    if not items:
        items.append(action("Nessuna lista: la caricano gli amministratori del bot (/xdcc ace)",
                            azione="telegram_aggiorna"))
    items.append(action(f"Aggiorna da Telegram{when}", azione="telegram_aggiorna"))
    if problem.startswith("Kodi non collegato"):
        items.append(action("Collega a Telegram", azione="collega"))
    end(items)


def device_label():
    """Il nome di questo Kodi su Telegram: l'addon e il nome del dispositivo in Kodi, senza l'IP di casa."""
    friendly = re.sub(r"\s*\(.*?\)", "", xbmc.getInfoLabel("System.FriendlyName")).strip()
    friendly = "" if re.search(r"\d+\.\d+\.\d+\.\d+", friendly) else friendly
    return f"Zawardo AceStream · {friendly}" if friendly and friendly.lower() != "kodi" else "Zawardo AceStream"


def pair():
    """Collega questo Kodi a Telegram: il server dà un codice, la persona scrive al bot "/xdcc kodi CODICE" e qui
    arriva la chiave. Niente da digitare col telecomando."""
    api = remote(with_key=False)
    try:
        started = api.pair_start(device_label())
    except remote_lib.RemoteError as e:
        xbmcgui.Dialog().ok(TITLE, e.message)
        return False
    code, token, lifetime = started["codice"], started["token"], int(started.get("scade_tra") or 600)
    deadline = time.time() + lifetime
    monitor = xbmc.Monitor()
    dialog = xbmcgui.DialogProgress()
    dialog.create("Collega a Telegram", f"Scrivi al bot LVI su Telegram:\n[B]/xdcc kodi {code}[/B]")
    try:
        while time.time() < deadline:
            if dialog.iscanceled():
                return False
            status = api.pair_status(code, token)
            if status.get("stato") == "ok":
                ADDON.setSetting("chiave", status["chiave"])
                if status.get("utente"):
                    ADDON.setSetting("utente_telegram", str(status["utente"]))
                xbmcgui.Dialog().notification(TITLE, "Collegato a Telegram")
                refresh()
                return True
            if status.get("stato") == "scaduto":
                break
            left = deadline - time.time()
            dialog.update(int(100 * (1 - left / lifetime)),
                          f"Scrivi al bot LVI su Telegram:\n[B]/xdcc kodi {code}[/B]\n"
                          f"Il codice vale ancora {int(left // 60) + 1} min.")
            if monitor.waitForAbort(_PAIR_POLL):
                return False
    except remote_lib.RemoteError as e:
        xbmcgui.Dialog().ok(TITLE, e.message)
        return False
    finally:
        dialog.close()
    xbmcgui.Dialog().ok(TITLE, "Codice scaduto: riprova da «Collega a Telegram».")
    return False


# ---- importazione e menu ----

def read_file(path):
    f = xbmcvfs.File(path)
    try:
        data = f.readBytes()
    finally:
        f.close()
    return bytes(data).decode("utf-8", "replace")


def import_links():
    start = _ANDROID_DOWNLOADS if xbmcvfs.exists(_ANDROID_DOWNLOADS) else ""
    path = xbmcgui.Dialog().browse(1, "Importa link Ace Stream", "files", _IMPORT_MASK, False, False, start)
    if not path:
        return
    found = links.parse(read_file(path))
    if not found:
        xbmcgui.Dialog().ok(TITLE, "Nel file non ci sono link Ace Stream.")
        return
    s = store()
    labels, preselect = [], []
    for i, (name, content_id) in enumerate(found):
        already = s.is_favorite(content_id)
        labels.append((name or links.default_name(content_id)) + ("  (già nei preferiti)" if already else ""))
        if not already:
            preselect.append(i)
    chosen = xbmcgui.Dialog().multiselect(f"Aggiungi ai preferiti ({len(found)} trovati)", labels,
                                          preselect=preselect)
    if not chosen:
        return
    added = s.add_favorites([(found[i][0] or links.default_name(found[i][1]), found[i][1]) for i in chosen])
    xbmcgui.Dialog().notification(TITLE, f"{added} aggiunti ai preferiti" if added else "Erano già nei preferiti")
    refresh()


def open_link():
    text = xbmcgui.Dialog().input("ID o link Ace Stream")
    content_id = links.normalize(text)
    if not content_id:
        if text:
            xbmcgui.Dialog().ok(TITLE, "Qui non c'è un ID Ace Stream (40 cifre esadecimali).")
        return
    xbmc.Player().play(plugin_url(azione="guarda", id=content_id))


def rename_favorite(content_id):
    s = store()
    current = next((e.get("nome") or "" for e in s.favorites() if e["id"] == content_id), "")
    name = xbmcgui.Dialog().input("Nome", defaultt=current).strip()
    if name and name != current:
        s.rename_favorite(content_id, name)
        refresh()


def router(paramstring):
    params = dict(parse_qsl(paramstring.lstrip("?")))
    act = params.get("azione") or {"play": "guarda"}.get(params.get("action", ""), params.get("action", ""))
    content_id = links.normalize(params.get("id") or params.get("url") or "")
    name = params.get("nome") or params.get("title") or ""
    if act == "guarda":
        watch(content_id, name)
    elif act == "preferiti":
        show_favorites()
    elif act == "cronologia":
        show_history()
    elif act == "telegram":
        show_telegram()
    elif act == "telegram_aggiorna":
        show_telegram(force=True)
    elif act == "livetv":
        show_livetv()
    elif act == "livetv_aggiorna":
        try:
            os.remove(profile_path("livetv.json"))
        except OSError:
            pass
        refresh()
    elif act == "livetv_partita":
        show_match(params.get("pagina", ""), name)
    elif act == "livetv_partita_aggiorna":
        forget_match_links(params.get("pagina", ""))
        refresh()
    elif act == "aggiorna":
        refresh()
    elif act == "collega":
        pair()
    elif act == "importa":
        import_links()
    elif act == "apri":
        open_link()
    elif act == "motore":
        xbmcgui.Window(10000).setProperty(P + "aggiorna", str(time.time()))
        xbmcgui.Dialog().notification(TITLE, "Controllo se c'è un motore più nuovo…")
    elif act == "motore_file":
        xbmcgui.Window(10000).setProperty(P + "motore_file", json.dumps(
            {"file": params.get("file", ""), "versione": params.get("versione", "")}))
        xbmcgui.Dialog().notification(TITLE, "Installo il motore di prova…")
        if HANDLE >= 0:
            end([], content="files")
    elif act == "impostazioni":
        ADDON.openSettings()
    elif act == "pref_aggiungi":
        added = store().add_favorites([(name or links.default_name(content_id), content_id)])
        xbmcgui.Dialog().notification(TITLE, "Aggiunto ai preferiti" if added else "Era già nei preferiti")
        refresh()
    elif act == "pref_rinomina":
        rename_favorite(content_id)
    elif act == "pref_sposta":
        if store().move_favorite(content_id, params.get("dove", "")):
            refresh()
    elif act == "pref_togli":
        store().remove_favorite(content_id)
        refresh()
    elif act == "cron_togli":
        store().remove_history(content_id)
        refresh()
    elif act == "cron_svuota":
        if xbmcgui.Dialog().yesno(TITLE, "Svuotare la cronologia?"):
            store().clear_history()
            refresh()
    else:
        main_menu()


if __name__ == "__main__":
    router(sys.argv[2] if len(sys.argv) > 2 else "")
