"""
Preferiti e cronologia: due file JSON nella cartella dati dell'addon, scritti per intero ogni volta (prima un file
nuovo, poi al posto del vecchio: un'interruzione non lascia un file a metà). Un file illeggibile vale come vuoto.

- Preferiti: nell'ordine in cui si aggiungono; ognuno {"id", "nome", "aggiunto"}.
- Cronologia: i più recenti prima, al massimo HISTORY_MAX; ognuno {"id", "nome", "quando"}. Riguardare uno stream lo
  riporta in cima (non si duplica).
"""

import json
import os
import time

HISTORY_MAX = 50


class Store:
    def __init__(self, folder):
        self.folder = folder

    def _path(self, name):
        return os.path.join(self.folder, name)

    def _read(self, name):
        try:
            with open(self._path(name), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return []
        return [e for e in data if isinstance(e, dict) and e.get("id")] if isinstance(data, list) else []

    def _write(self, name, entries):
        os.makedirs(self.folder, exist_ok=True)
        tmp = self._path(name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._path(name))

    # ---- preferiti ----

    def favorites(self):
        return self._read("preferiti.json")

    def is_favorite(self, content_id):
        return any(e["id"] == content_id for e in self.favorites())

    def add_favorites(self, pairs):
        """pairs: [(nome, id)]; quelli già nei preferiti restano com'erano. -> quanti aggiunti."""
        entries = self.favorites()
        have = {e["id"] for e in entries}
        added = 0
        for name, content_id in pairs:
            if content_id in have:
                continue
            entries.append({"id": content_id, "nome": name, "aggiunto": int(time.time())})
            have.add(content_id)
            added += 1
        if added:
            self._write("preferiti.json", entries)
        return added

    def rename_favorite(self, content_id, name):
        entries = self.favorites()
        for e in entries:
            if e["id"] == content_id:
                e["nome"] = name
        self._write("preferiti.json", entries)

    def move_favorite(self, content_id, where):
        """Sposta un preferito: "su", "giu" (di un posto) o "cima". -> se si è mosso."""
        entries = self.favorites()
        i = next((n for n, e in enumerate(entries) if e["id"] == content_id), None)
        if i is None:
            return False
        target = {"su": i - 1, "giu": i + 1, "cima": 0}.get(where, i)
        if target == i or not 0 <= target < len(entries):
            return False
        entries.insert(target, entries.pop(i))
        self._write("preferiti.json", entries)
        return True

    def remove_favorite(self, content_id):
        self._write("preferiti.json", [e for e in self.favorites() if e["id"] != content_id])

    def name_of(self, content_id):
        """Il nome con cui lo stream è nei preferiti, se no nella cronologia; "" se non c'è."""
        for e in self.favorites() + self.history():
            if e["id"] == content_id and e.get("nome"):
                return e["nome"]
        return ""

    # ---- cronologia ----

    def history(self):
        return self._read("cronologia.json")

    def add_history(self, content_id, name, now=None):
        entries = [e for e in self.history() if e["id"] != content_id]
        entries.insert(0, {"id": content_id, "nome": name, "quando": int(now if now is not None else time.time())})
        self._write("cronologia.json", entries[:HISTORY_MAX])

    def remove_history(self, content_id):
        self._write("cronologia.json", [e for e in self.history() if e["id"] != content_id])

    def clear_history(self):
        self._write("cronologia.json", [])
