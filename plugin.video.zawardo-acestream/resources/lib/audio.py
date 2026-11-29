"""
L'audio dei canali: stereo decodificato da Kodi, non passthrough. In passthrough (AC3/E-AC3 mandato così com'è
all'amplificatore) Kodi può rimettere a posto la sincronia solo fermando l'audio per un attimo: sulla Xiaomi, a ogni
avvio e a ogni ripartenza di uno stream, lo faceva più volte di fila (sfasamento di circa 1,1 s), microblocchi per
15-30 secondi. Decodificato, corregge accelerando o rallentando di pochissimo, e non si sente.

Vale solo per i canali di questo addon. Prima di passare il video a Kodi l'addon (main.py) salva le impostazioni
audio di Kodi in audio.json, nella cartella dati, e mette le sue (stereo()); il servizio le rimette com'erano
(restore()) appena non si guarda più un nostro canale, all'uscita da Kodi (se fa in tempo: su Android Kodi chiude il
processo un paio di secondi dopo, e salva le impostazioni com'erano in quel momento) e, se non le ha rimesse (uscita,
crash, chiuso da Android), al suo avvio successivo: il file resta finché non sono state rimesse. Provato sulla Xiaomi.
"""

import json
import os

STEREO = 1  # audiooutput.channels: 1 = 2.0 (8 = 5.1, 10 = 7.1)
OURS = {"audiooutput.passthrough": False, "audiooutput.channels": STEREO}


class AudioError(Exception):
    pass


def kodi_rpc(method, params):
    """Una chiamata JSON-RPC a Kodi (dall'addon o dal servizio)."""
    import xbmc
    reply = json.loads(xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                                                       "params": params})))
    if "error" in reply:
        raise AudioError(f"{method} {params.get('setting', '')}: {reply['error'].get('message', reply['error'])}")
    return reply.get("result")


class Audio:
    def __init__(self, path, rpc=kodi_rpc, log=lambda text: None):
        self.path, self.rpc, self.log = path, rpc, log

    def _get(self, setting):
        return self.rpc("Settings.GetSettingValue", {"setting": setting})["value"]

    def _set(self, setting, value):
        self.rpc("Settings.SetSettingValue", {"setting": setting, "value": value})

    def saved(self):
        """Le impostazioni di Kodi salvate da stereo() e non ancora rimesse, o None."""
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return None
        except ValueError:  # file rovinato (Kodi chiuso mentre lo si scriveva): non c'è niente di sicuro da rimettere
            os.remove(self.path)
            return None
        return {key: value for key, value in data.items() if key in OURS}

    def stereo(self):
        """Le impostazioni dei canali. Quelle di Kodi si salvano prima di cambiarle, e solo se non sono già salvate:
        da un canale all'altro restano quelle di prima del primo."""
        if self.saved() is None:
            current = {key: self._get(key) for key in OURS}
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(current, f)
            os.replace(tmp, self.path)
            self.log(f"audio stereo senza passthrough per i canali (quello di Kodi salvato: {current})")
        for key, value in OURS.items():
            if self._get(key) != value:
                self._set(key, value)

    def restore(self):
        """Rimette le impostazioni salvate da stereo(). False se non c'era niente da rimettere."""
        saved = self.saved()
        if saved is None:
            return False
        for key, value in saved.items():
            if self._get(key) != value:
                self._set(key, value)
        os.remove(self.path)  # solo a impostazioni rimesse: se qualcosa va storto si riprova
        self.log(f"impostazioni audio di Kodi rimesse com'erano: {saved}")
        return True
