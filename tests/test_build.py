"""build.py: sul repo pubblicato resta solo l'ultima versione di ogni addon (zip e impronta), le altre si tolgono."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build  # noqa: E402


def test_solo_l_ultima_versione(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "ROOT", tmp_path)
    monkeypatch.setattr(build, "REPO", tmp_path / "repo")
    addon = tmp_path / "service.prova"
    (addon / "resources").mkdir(parents=True)
    (addon / "resources" / "icon.png").write_bytes(b"png")
    (addon / "addon.xml").write_text('<addon id="service.prova" version="1.0.2"><assets><icon>resources/icon.png'
                                     '</icon></assets></addon>', encoding="utf-8")
    published = tmp_path / "repo" / "service.prova"
    published.mkdir(parents=True)
    for old in ("service.prova-1.0.0.zip", "service.prova-1.0.1.zip", "service.prova-1.0.1.zip.sha256"):
        (published / old).write_bytes(b"vecchio")
    (published / "service.prova.altro-1.0.0.zip").write_bytes(b"un altro addon")  # nome che comincia uguale
    out = build.build_zip("service.prova")
    assert sorted(p.name for p in published.iterdir()) == [
        "resources", "service.prova-1.0.2.zip", "service.prova-1.0.2.zip.sha256", "service.prova.altro-1.0.0.zip"]
    assert out.name == "service.prova-1.0.2.zip" and (published / "resources" / "icon.png").read_bytes() == b"png"
