"""Preferiti e cronologia su disco."""
from conftest import ID1, ID2, ID3
from resources.lib import store as store_module
from resources.lib.store import Store


def test_preferiti(tmp_path):
    s = Store(str(tmp_path / "dati"))
    assert s.favorites() == [] and s.add_favorites([("Uno", ID1), ("Due", ID2), ("Uno bis", ID1)]) == 2
    assert s.add_favorites([("Ancora", ID2)]) == 0  # già c'era: resta il nome di prima
    s.rename_favorite(ID1, "Primo")
    assert [(e["nome"], e["id"]) for e in s.favorites()] == [("Primo", ID1), ("Due", ID2)]
    s.remove_favorite(ID1)
    assert [e["id"] for e in s.favorites()] == [ID2] and s.is_favorite(ID2) and not s.is_favorite(ID1)


def test_spostare_i_preferiti(tmp_path):
    s = Store(str(tmp_path))
    s.add_favorites([("Uno", ID1), ("Due", ID2), ("Tre", ID3)])
    order = lambda: [e["nome"] for e in s.favorites()]  # noqa: E731
    assert s.move_favorite(ID3, "su") and order() == ["Uno", "Tre", "Due"]
    assert s.move_favorite(ID1, "giu") and order() == ["Tre", "Uno", "Due"]
    assert s.move_favorite(ID2, "cima") and order() == ["Due", "Tre", "Uno"]
    assert not s.move_favorite(ID2, "su") and not s.move_favorite(ID1, "giu")  # già in cima, già in fondo
    assert not s.move_favorite("f" * 40, "su") and order() == ["Due", "Tre", "Uno"]


def test_cronologia(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "HISTORY_MAX", 2)
    s = Store(str(tmp_path))
    s.add_history(ID1, "Uno", now=1)
    s.add_history(ID2, "Due", now=2)
    s.add_history(ID1, "Uno", now=3)  # riguardato: torna in cima, una volta sola
    assert [e["id"] for e in s.history()] == [ID1, ID2]
    s.add_history(ID3, "Tre", now=4)
    assert [e["id"] for e in s.history()] == [ID3, ID1]  # al massimo HISTORY_MAX
    assert s.name_of(ID1) == "Uno" and s.name_of(ID2) == ""
    s.remove_history(ID3)
    s.clear_history()
    assert s.history() == []


def test_file_rovinato_vale_vuoto(tmp_path):
    (tmp_path / "preferiti.json").write_text("{non è json", encoding="utf-8")
    (tmp_path / "cronologia.json").write_text('[{"nome": "senza id"}, 3]', encoding="utf-8")
    s = Store(str(tmp_path))
    assert s.favorites() == [] and s.history() == []
    assert s.add_favorites([("Uno", ID1)]) == 1 and not list(tmp_path.glob("*.tmp"))
