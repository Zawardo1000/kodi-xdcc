"""
L'audio dei canali: decodificato da Kodi, non passthrough. In passthrough (AC3/E-AC3 mandato così com'è
all'amplificatore) Kodi può rimettere a posto la sincronia solo fermando l'audio per un attimo: sulla Xiaomi, a ogni
avvio e a ogni ripartenza di uno stream, lo faceva più volte di fila (sfasamento di circa 1,1 s), microblocchi per
15-30 secondi. Decodificato, corregge accelerando o rallentando di pochissimo, e non si sente. Si tocca solo il
passthrough: i canali audio di Kodi (2.0, 5.1...) restano quelli che ha l'utente (fino alla 0.5.2 si metteva anche 2.0).

Vale solo per i canali di questo addon. Prima di passare il video a Kodi l'addon (main.py) salva le impostazioni
audio di Kodi in audio.json, nella cartella dati, e mette le sue (stereo()); il servizio le rimette com'erano
(restore()) appena non si guarda più un nostro canale, all'uscita da Kodi e a ogni suo avvio.

Kodi però lo cambia solo in memoria (Settings.SetSettingValue non salva) e le scrive in guisettings.xml solo uscendo
bene o chiudendo la pagina delle impostazioni; su Android TV di solito lo chiude Android (standby), e al riavvio
riprende quelle del file. Il 29/11/2026 così sulla Xiaomi è rimasto in stereo: rimesse in memoria, audio.json
cancellato, Kodi chiuso da Android, al riavvio di nuovo stereo e niente più da rimettere. Perciò audio.json resta
finché guisettings.xml non ha più le impostazioni dei canali; fino ad allora a ogni avvio di Kodi si rimettono.

Una per una, e solo se è ancora quella dei canali: se nel frattempo l'utente l'ha cambiata a mano, resta la sua.
"""

import json
import os
import re

OURS = {"audiooutput.passthrough": False}  # le impostazioni di Kodi durante i canali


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


def read_guisettings(path):
    """Le impostazioni di OURS come le ha salvate Kodi nel file guisettings.xml (quelle che riprende all'avvio), o
    None se il file non si legge. Una che vale quanto quella di serie può mancare: Kodi allora usa quella di serie,
    che qui non si sa (None)."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    found = {}
    for key in OURS:
        m = re.search(r'<setting id="' + re.escape(key) + r'"[^>]*>([^<]*)</setting>', text)
        value = m.group(1).strip() if m else None
        if value in ("true", "false"):
            found[key] = value == "true"
        elif value is not None and value.lstrip("-").isdigit():
            found[key] = int(value)
        else:
            found[key] = None
    return found


class Audio:
    def __init__(self, path, rpc=kodi_rpc, log=lambda text: None, persisted=lambda: None):
        """persisted() -> le impostazioni salvate da Kodi (read_guisettings), o None se non si sa."""
        self.path, self.rpc, self.log, self.persisted = path, rpc, log, persisted

    def _get(self, setting):
        return self.rpc("Settings.GetSettingValue", {"setting": setting})["value"]

    def _set(self, setting, value):
        self.rpc("Settings.SetSettingValue", {"setting": setting, "value": value})

    def saved(self):
        """Le impostazioni di Kodi salvate da stereo() e non ancora rimesse per sempre, o None."""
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
        """Le impostazioni dei canali (OURS). Quelle di Kodi si salvano prima di cambiarle, e solo se non sono già
        salvate: da un canale all'altro (e finché Kodi non ha salvato quelle rimesse) restano quelle di prima."""
        if self.saved() is None:
            current = {key: self._get(key) for key in OURS}
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(current, f)
            os.replace(tmp, self.path)
            self.log(f"audio senza passthrough per i canali (quello di Kodi salvato: {current})")
        for key, value in OURS.items():
            if self._get(key) != value:
                self._set(key, value)

    def restore(self):
        """Rimette le impostazioni salvate da stereo(), quelle che sono ancora dei canali. audio.json si cancella solo
        quando anche il file di Kodi non le ha più. -> se ne ha rimessa qualcuna."""
        saved = self.saved()
        if saved is None:
            return False
        restored = {}
        for key, original in saved.items():
            if original != OURS[key] and self._get(key) == OURS[key]:  # ancora quella dei canali: si rimette
                self._set(key, original)
                restored[key] = original
        if restored:
            self.log(f"impostazioni audio di Kodi rimesse com'erano: {restored}")
        disk = self.persisted()
        if disk is not None and all(original == OURS[key] or disk.get(key) not in (None, OURS[key])
                                    for key, original in saved.items()):
            os.remove(self.path)  # nel file di Kodi non ci sono più quelle dei canali: non serve più
            self.log("impostazioni audio di Kodi salvate anche da Kodi")
        return bool(restored)
