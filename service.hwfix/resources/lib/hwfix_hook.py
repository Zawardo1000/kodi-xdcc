"""Usato dall'hook inserito in s4me: passa l'URL dal proxy di service.hwfix se il servizio è attivo."""
import xbmcgui


def wrap(url):
    try:
        port = xbmcgui.Window(10000).getProperty("hwfix.port")
        if not port:
            return url
        from hwfix_proxy import wrap as proxy_wrap
        return proxy_wrap(url, int(port))
    except Exception:
        return url
