"""Finto Kodi (moduli xbmc, xbmcaddon, xbmcgui, xbmcplugin) per provare l'addon senza Kodi: registra cosa
l'addon mostra e cosa risolve, e risponde ai dialoghi con valori preparati dal test."""
import sys
import types

calls = []  # (funzione, argomenti) di xbmcplugin e dei dialoghi
settings = {}
info = {"id": "plugin.video.xdcc", "version": "0.3.0"}
window = {}  # proprietà della finestra principale (Window(10000))
home = {"path": ""}  # cartella vera al posto di special://home/
labels = {}  # InfoLabel di Kodi (System.FriendlyName, ...)
conditions = set()  # condizioni vere (System.Platform.Android, ...)
kodi_settings = {}  # impostazioni di Kodi lette e cambiate via JSON-RPC (Settings.GetSettingValue/SetSettingValue)
jsonrpc = {"down": False}  # down: Kodi risponde con un errore a ogni chiamata JSON-RPC
answers = {"input": "", "yesno": False, "select": -1, "canceled": [], "browse": "", "multiselect": None}
# canceled: iscanceled() a ogni giro (poi False); browse: il file scelto; multiselect: gli indici scelti (None: annullato)


def reset():
    calls.clear()
    settings.clear()
    settings.update({"server": "https://server.test", "chiave": "", "dispositivo": "Kodi prova"})
    answers.update({"input": "", "yesno": False, "select": -1, "canceled": [], "browse": "", "multiselect": None})
    info.update({"version": "0.3.0"})
    window.clear()
    home["path"] = ""
    labels.clear()
    conditions.clear()
    added.clear()
    kodi_settings.clear()
    kodi_settings.update({"audiooutput.passthrough": True, "audiooutput.channels": 8})
    jsonrpc["down"] = False


class _Tag:
    def __init__(self):
        self.info = {}

    def __getattr__(self, name):  # setTitle, setMediaType, setSeason, setResumePoint(secondi, durata), ...
        return lambda *values: self.info.__setitem__(name[3:].lower(), values[0] if len(values) == 1 else values)


class ListItem:
    def __init__(self, label="", path=""):
        self.label, self.path, self.props, self.tag, self.mime = label, path, {}, _Tag(), None

    def setProperty(self, key, value):
        self.props[key] = value

    def getVideoInfoTag(self):
        return self.tag

    def setContentLookup(self, value):
        self.props["contentlookup"] = value

    def setMimeType(self, value):
        self.mime = value

    def setArt(self, art):
        self.props["art"] = art

    def addContextMenuItems(self, items):
        self.props.setdefault("menu", []).extend(items)


class Dialog:
    def ok(self, heading, message):
        calls.append(("ok", message))
        return True

    def yesno(self, heading, message, **labels):  # nolabel, yeslabel
        calls.append(("yesno", message))
        return answers["yesno"]

    def notification(self, heading, message, *args):
        calls.append(("notification", message))

    def input(self, heading, defaultt="", *args, **kwargs):
        calls.append(("input", heading))
        return answers["input"]

    def browse(self, type_, heading, shares, mask="", *args, **kwargs):
        calls.append(("browse", heading, mask))
        return answers["browse"]

    def multiselect(self, heading, options, autoclose=0, preselect=None, useDetails=False):
        calls.append(("multiselect", heading, list(options), list(preselect or [])))
        return answers["multiselect"]

    def select(self, heading, options):
        calls.append(("select", heading, list(options)))
        return answers["select"]


class DialogProgress:
    def create(self, heading, message=""):
        calls.append(("progress", message))

    def update(self, percent, message=""):
        calls.append(("update", percent, message))

    def iscanceled(self):
        return answers["canceled"].pop(0) if answers["canceled"] else False

    def close(self):
        calls.append(("close",))


class Monitor:
    def abortRequested(self):
        return False

    def waitForAbort(self, seconds):
        return False


class Player:
    def play(self, item="", listitem=None, *args):
        calls.append(("play", item))

    def isPlaying(self):
        return False

    def getPlayingFile(self):
        return ""


class File:
    """xbmcvfs.File su un file vero (percorso già tradotto)."""

    def __init__(self, path, mode="r"):
        self.path = path

    def readBytes(self, count=0):
        with open(self.path, "rb") as f:
            return bytearray(f.read())

    def close(self):
        pass


added = {}  # controlli aggiunti dagli addon alle finestre di Kodi: id della finestra -> [controlli]


class _Control:
    def __init__(self, *args, **kwargs):
        self.args, self.kwargs, self.visible, self.text = args, kwargs, None, ""

    def setVisibleCondition(self, condition, allowHiddenFocus=False):
        self.visible = condition

    def setText(self, text):
        self.text = text

    def setLabel(self, label):
        self.text = label

    def setHeight(self, height):
        self.kwargs["height"] = height

    def setWidth(self, width):
        self.kwargs["width"] = width

    def setPosition(self, x, y):
        self.kwargs["x"], self.kwargs["y"] = x, y

    def setColorDiffuse(self, color):
        self.kwargs["colorDiffuse"] = color


class ControlImage(_Control):
    pass


class ControlTextBox(_Control):
    pass


class ControlLabel(_Control):
    pass


class Window:
    def __init__(self, window_id):
        self.id = window_id

    def addControls(self, controls):
        added.setdefault(self.id, []).extend(controls)

    def removeControls(self, controls):
        for control in controls:
            added[self.id].remove(control)

    def getProperty(self, key):
        return window.get(key, "")

    def setProperty(self, key, value):
        window[key] = value

    def clearProperty(self, key):
        window.pop(key, None)


class Addon:
    def __init__(self, addon_id=None):
        pass

    def getAddonInfo(self, key):
        return info.get(key, "")

    def getSetting(self, key):
        return settings.get(key, "")

    def setSetting(self, key, value):
        settings[key] = value

    def openSettings(self):
        calls.append(("impostazioni",))


def _jsonrpc(request):
    """xbmc.executeJSONRPC: solo la lettura e il cambio delle impostazioni."""
    import json
    req = json.loads(request)
    method, params = req["method"], req.get("params", {})
    reply = {"id": req.get("id"), "jsonrpc": "2.0"}
    setting = params.get("setting")
    if jsonrpc["down"] or setting not in kodi_settings:
        reply["error"] = {"code": -32602, "message": "Invalid params."}
    elif method == "Settings.GetSettingValue":
        reply["result"] = {"value": kodi_settings[setting]}
    elif method == "Settings.SetSettingValue":
        calls.append(("setting", setting, params["value"]))
        kodi_settings[setting] = params["value"]
        reply["result"] = True
    else:
        reply["error"] = {"code": -32601, "message": "Method not found."}
    return json.dumps(reply)


def _plugin_call(name):
    return lambda *args, **kwargs: calls.append((name, args, kwargs))


def install():
    """Mette i finti moduli in sys.modules (prima di importare main.py)."""
    xbmc = types.ModuleType("xbmc")
    xbmc.Monitor = Monitor
    xbmc.Player = Player
    xbmc.executebuiltin = lambda command: calls.append(("builtin", command))
    xbmc.executeJSONRPC = _jsonrpc
    xbmc.log = lambda message, level=0: calls.append(("log", message))
    xbmc.LOGINFO, xbmc.LOGWARNING = 1, 2
    xbmc.getInfoLabel = lambda label: labels.get(label, "")
    xbmc.getCondVisibility = lambda condition: condition in conditions
    xbmc.Actor = lambda name="", role="", order=-1, thumbnail="": (name, role, order, thumbnail)
    xbmcvfs = types.ModuleType("xbmcvfs")
    xbmcvfs.translatePath = lambda path: path.replace("special://home/", home["path"])
    xbmcvfs.File = File
    xbmcvfs.exists = lambda path: __import__("os").path.exists(path)
    xbmcaddon = types.ModuleType("xbmcaddon")
    xbmcaddon.Addon = Addon
    xbmcgui = types.ModuleType("xbmcgui")
    xbmcgui.ListItem, xbmcgui.Dialog, xbmcgui.DialogProgress, xbmcgui.Window = ListItem, Dialog, DialogProgress, Window
    xbmcgui.ControlImage, xbmcgui.ControlTextBox, xbmcgui.ControlLabel = ControlImage, ControlTextBox, ControlLabel
    xbmcgui.NOTIFICATION_INFO, xbmcgui.NOTIFICATION_ERROR = "info", "error"
    xbmcplugin = types.ModuleType("xbmcplugin")
    for name in ("setContent", "addDirectoryItems", "endOfDirectory", "setResolvedUrl"):
        setattr(xbmcplugin, name, _plugin_call(name))
    sys.modules.update({"xbmc": xbmc, "xbmcaddon": xbmcaddon, "xbmcgui": xbmcgui, "xbmcplugin": xbmcplugin,
                        "xbmcvfs": xbmcvfs})
