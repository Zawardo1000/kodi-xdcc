"""service.hwfix: proxy che corregge i video per il decoder della TV + aggancio a s4me + fallback software sicuro.
Per primo spegne in OpenSSL dentro Kodi la lettura del contatore che lo fa morire (SIGILL, resources/lib/
hwfix_openssl.py)."""
import json
import os
import re
import sys
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON = xbmcaddon.Addon()
sys.path.insert(0, xbmcvfs.translatePath(os.path.join(ADDON.getAddonInfo("path"), "resources", "lib")))
if __name__ == "__main__":  # prima di tutto il resto: all'avvio di Kodi le connessioni HTTPS sono tante
    from hwfix_openssl import disable_tick  # noqa: E402
    disable_tick(lambda msg: xbmc.log("[service.hwfix] %s" % msg, xbmc.LOGINFO))
from hwfix_proxy import Proxy, is_proxied, wrap_any  # noqa: E402

PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo("profile"))
FLAG = os.path.join(PROFILE, "sw_fallback_attivo")
GUISETTINGS = xbmcvfs.translatePath("special://profile/guisettings.xml")
PENDING = os.path.join(PROFILE, "da_riprendere.json")
LOGFILE = xbmcvfs.translatePath("special://logpath/kodi.log")
HW_SETTINGS = ("videoplayer.usemediacodecsurface", "videoplayer.usemediacodec")

S4ME = xbmcvfs.translatePath("special://home/addons/plugin.video.s4me/platformcode/platformtools.py")
ANCHOR = '        logger.info("mediaurl=" + mediaurl)\n'
HOOK = (
    '        # hwfix-hook (service.hwfix): passa il video dal proxy che lo corregge per il decoder della TV\n'
    '        try:\n'
    '            import sys as _hs, xbmcvfs as _hv\n'
    '            _hp = _hv.translatePath("special://home/addons/service.hwfix/resources/lib")\n'
    '            if _hp not in _hs.path: _hs.path.append(_hp)\n'
    '            from hwfix_hook import wrap as _hw\n'
    '            mediaurl = _hw(mediaurl)\n'
    '            xlistitem.setPath(mediaurl)\n'
    '        except Exception:\n'
    '            pass\n'
)


def log(msg, level=xbmc.LOGINFO):
    xbmc.log("[service.hwfix] %s" % msg, level)


def rpc(method, **params):
    return json.loads(xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})))


def set_hw(enabled):
    for s in HW_SETTINGS:
        rpc("Settings.SetSettingValue", setting=s, value=enabled)


def hw_enabled():
    return all(rpc("Settings.GetSettingValue", setting=s).get("result", {}).get("value") for s in HW_SETTINGS)


def _hw_saved_on_disk():
    """Kodi salva le impostazioni su disco solo a una chiusura pulita: dopo un crash o un force-stop
    resta il valore vecchio. Il flag si toglie solo quando sul disco l'hardware risulta di nuovo acceso."""
    try:
        with open(GUISETTINGS, encoding="utf-8") as f:
            s = f.read()
    except OSError:
        return False
    return all(re.search(r'id="%s"[^>]*>true<' % re.escape(k), s) for k in HW_SETTINGS)


def restore_hw(reason):
    if os.path.exists(FLAG):
        set_hw(True)
        log("decodifica hardware ripristinata (%s)" % reason)
        if _hw_saved_on_disk():
            os.remove(FLAG)


def _drop_pending():
    try:
        os.remove(PENDING)
    except OSError:
        pass


def resume_pending(monitor):
    """Dopo un crash di Kodi durante il riavvio di un video: lo riprende (corretto dal proxy) se è recente."""
    try:
        with open(PENDING) as f:
            p = json.load(f)
    except (OSError, ValueError):
        return
    _drop_pending()
    if time.time() - p.get("t", 0) > 180:
        return
    if monitor.waitForAbort(6):  # lascia finire l'avvio di Kodi
        return
    if p.get("software"):
        open(FLAG, "w").close()
        set_hw(False)
    item = xbmcgui.ListItem(p.get("label") or "", path=p["path"])
    item.setProperty("StartOffset", str(p.get("pos", 0)))
    log("riprendo dopo il crash: %s" % p["path"][:80])
    xbmcgui.Dialog().notification("HW Decode Fix", "Riprendo il video corretto", xbmcgui.NOTIFICATION_INFO, 3000)
    xbmc.Player().play(p["path"], item)


def ensure_s4me_hook():
    """Inserisce l'hook in s4me se manca (s4me si aggiorna da solo e lo cancellerebbe)."""
    try:
        if not os.path.exists(S4ME):
            return
        with open(S4ME, encoding="utf-8") as f:
            src = f.read()
        if "hwfix-hook" in src or src.count(ANCHOR) != 1:
            return
        with open(S4ME, "w", encoding="utf-8") as f:
            f.write(src.replace(ANCHOR, ANCHOR + HOOK))
        log("hook inserito in s4me")
    except Exception as e:
        log("hook s4me non inserito: %r" % (e,), xbmc.LOGWARNING)


class Watch(xbmc.Player):
    """Se il decoder hardware muore (Kodi resta appeso con 'dequeueOutputBuffer failed'), riavvia in software."""

    def __init__(self, monitor):
        super().__init__()
        self.monitor = monitor
        self.retrying = False
        self.ignore_stop_until = 0.0
        self.log_offset = 0
        self.session = 0
        self.port = 0

    def onPlayBackStarted(self):
        # non onAVStarted: con il decoder morto il primo frame non arriva mai e quell'evento non scatta
        try:
            self.log_offset = os.path.getsize(LOGFILE)
        except OSError:
            self.log_offset = 0
        self.session += 1
        if not self.retrying and self.port:  # se l'hardware è spento, _check non fa nulla
            threading.Thread(target=self._check, args=(self.log_offset, self.session), daemon=True).start()

    def _decoder_dead(self, offset):
        try:
            with open(LOGFILE, "rb") as f:
                f.seek(offset)
                data = f.read()
            # conta solo dopo l'apertura del decoder MediaCodec di questa riproduzione: subito dopo un cambio
            # file il decoder vecchio (morto) logga ancora qualche errore mentre si chiude
            i = data.rfind(b"CDVDVideoCodecAndroidMediaCodec::Open Using codec")
            return i >= 0 and data[i:].count(b"dequeueOutputBuffer failed") >= 20
        except OSError:
            return False

    def _check(self, offset, session):
        for _ in range(8):  # fino a ~8 s: il decoder muore entro pochi decimi dall'apertura
            if self.monitor.waitForAbort(1) or session != self.session or not self.isPlaying():
                return
            if self._decoder_dead(offset):
                break
        else:
            return
        if not hw_enabled():
            return
        try:
            path, pos = self.getPlayingFile(), self.getTime()
            item = self.getPlayingItem()
        except RuntimeError:
            return
        proxied = is_proxied(path)
        new_path = path if proxied else wrap_any(path, self.port)
        software = proxied or new_path == path  # già corretto dal proxy (o non correggibile): resta il software
        log("decoder hardware morto su %s: riprovo %s" % (path.split("|")[0], "in software" if software else "dal proxy in hardware"), xbmc.LOGWARNING)
        self.retrying = True
        # Kodi 21.3 crasha se si ferma un decoder morto: allo stop svuota il decoder (SignalEndOfStream) e una
        # riga di log sbagliata lancia un'eccezione. Ma SignalEndOfStream agisce solo nello stato RUNNING, e un
        # seek chiama Reset() che porta il decoder in FLUSHED: quindi prima seek, poi stop (sicuro), poi si
        # riapre da zero la versione corretta (un cambio file "al volo" non basta: MediaCodec ammette una sola
        # istanza e quella morta resterebbe aperta, il nuovo video partirebbe senza immagine).
        self.ignore_stop_until = time.time() + 20  # gli stop di questa manovra sono nostri
        try:
            os.makedirs(PROFILE, exist_ok=True)
            with open(PENDING, "w") as f:  # rete di sicurezza: se Kodi crasha comunque, main() lo riprende
                json.dump({"path": new_path, "pos": max(pos - 2, 0), "software": software,
                           "label": item.getLabel(), "t": time.time()}, f)
            self.seekTime(max(pos, 0) + 0.5)
            if self.monitor.waitForAbort(1.5):
                return
            self.stop()
            for _ in range(40):
                if not self.isPlaying() or self.monitor.waitForAbort(0.25):
                    break
            if software:
                open(FLAG, "w").close()  # prima il flag: se Kodi crasha, all'avvio si ripristina l'hardware
                set_hw(False)
            item.setPath(new_path)
            item.setProperty("StartOffset", str(max(pos - 2, 0)))
            msg = "Decoder in errore: riprovo in software" if software else "Video difettoso: lo correggo al volo"
            xbmcgui.Dialog().notification("HW Decode Fix", msg, xbmcgui.NOTIFICATION_INFO, 3000)
            self.play(new_path, item)
        finally:
            self.retrying = False

    def onAVStarted(self):
        _drop_pending()  # il primo frame è arrivato: il riavvio (se c'era) è riuscito

    def _ended(self, reason):
        if time.time() < self.ignore_stop_until:
            return
        restore_hw(reason)

    def onPlayBackStopped(self):
        self._ended("stop")

    def onPlayBackEnded(self):
        self._ended("fine")

    def onPlayBackError(self):
        self._ended("errore")


def main():
    monitor = xbmc.Monitor()
    restore_hw("avvio di Kodi")
    ensure_s4me_hook()
    proxy = Proxy(log=log)
    port = proxy.start()
    xbmcgui.Window(10000).setProperty("hwfix.port", str(port))
    log("proxy attivo su 127.0.0.1:%d" % port)
    watch = Watch(monitor)  # deve restare vivo per ricevere gli eventi
    watch.port = port
    resume_pending(monitor)
    while not monitor.waitForAbort(300):
        ensure_s4me_hook()
    xbmcgui.Window(10000).clearProperty("hwfix.port")
    proxy.stop()


if __name__ == "__main__":
    main()
