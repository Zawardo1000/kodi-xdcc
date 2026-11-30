"""L'audio dei canali: passthrough spento, com'era salvato prima e rimesso dopo; da un canale all'altro resta quello di
prima del primo; il file resta finché Kodi non ha salvato quello rimesso (lo cambia solo in memoria); quello che
l'utente cambia a mano resta; i canali audio di Kodi non si toccano; un file rovinato non rimette niente."""
import json

import pytest

import fake_kodi
from resources.lib import audio

KODI = {"audiooutput.passthrough": True, "audiooutput.channels": 8}  # fake_kodi.reset
CHANNEL = {"audiooutput.passthrough": False, "audiooutput.channels": 8}  # durante i canali
DISK = {}  # guisettings.xml: quello che Kodi riprende all'avvio (lo scrive solo uscendo bene o dalle impostazioni)


def kodi_saves():
    DISK.clear()
    DISK.update(fake_kodi.kodi_settings)


def kodi_restarts():
    """Kodi chiuso da Android e riaperto: in memoria quello del suo file."""
    fake_kodi.kodi_settings.clear()
    fake_kodi.kodi_settings.update(DISK)


@pytest.fixture
def sound(tmp_path):
    fake_kodi.reset()
    kodi_saves()
    return audio.Audio(str(tmp_path / "audio.json"), persisted=lambda: dict(DISK))


def test_spento_e_riacceso(sound):
    sound.stereo()
    assert fake_kodi.kodi_settings == CHANNEL  # i canali audio di Kodi restano com'erano
    assert json.load(open(sound.path)) == {"audiooutput.passthrough": True}
    assert sound.restore()
    assert fake_kodi.kodi_settings == KODI
    assert sound.saved() is None and not sound.restore()  # il file di Kodi non l'aveva mai avuto spento


def test_da_un_canale_all_altro(sound):
    sound.stereo()
    sound.stereo()  # un altro canale: è già spento, quello salvato non si tocca
    assert sound.saved() == {"audiooutput.passthrough": True}
    assert [c for c in fake_kodi.calls if c[0] == "setting"] == [("setting", "audiooutput.passthrough", False)]


def test_gia_spento_resta_spento(sound):
    fake_kodi.kodi_settings["audiooutput.passthrough"] = False
    kodi_saves()
    sound.stereo()
    assert not sound.restore() and fake_kodi.kodi_settings["audiooutput.passthrough"] is False
    assert sound.saved() is None


def test_il_file_resta_finche_kodi_non_salva(sound):
    sound.stereo()
    kodi_saves()  # Kodi salva mentre c'è il canale (uscita pulita, pagina delle impostazioni)
    assert sound.restore() and fake_kodi.kodi_settings == KODI
    assert sound.saved() == {"audiooutput.passthrough": True}  # riacceso solo in memoria
    kodi_restarts()  # chiuso da Android: al riavvio di nuovo spento (il 29/11 sulla Xiaomi)
    assert fake_kodi.kodi_settings == CHANNEL
    assert sound.restore() and fake_kodi.kodi_settings == KODI  # e si riaccende ancora
    kodi_saves()  # questa volta Kodi lo salva
    assert not sound.restore() and sound.saved() is None  # niente più da fare


def test_riacceso_a_mano(sound):
    sound.stereo()
    kodi_saves()
    kodi_restarts()
    fake_kodi.kodi_settings["audiooutput.passthrough"] = True  # dalla pagina delle impostazioni...
    kodi_saves()  # ...che Kodi salva chiudendola
    assert not sound.restore() and sound.saved() is None  # già com'era: il file non serve più


def test_file_di_kodi_illeggibile(sound):
    sound.persisted = lambda: None
    sound.stereo()
    assert sound.restore() and sound.saved() == {"audiooutput.passthrough": True}  # non si sa: il file resta


def test_file_rovinato(sound):
    open(sound.path, "w").write('{"audiooutput.passth')  # Kodi chiuso mentre lo si scriveva
    assert not sound.restore() and sound.saved() is None
    sound.stereo()  # si salva di nuovo quello di adesso
    assert sound.saved() == {"audiooutput.passthrough": True}


def test_file_della_versione_di_prima(sound):
    open(sound.path, "w").write('{"audiooutput.passthrough": true, "audiooutput.channels": 8}')  # 0.4.0-0.5.2
    fake_kodi.kodi_settings.update({"audiooutput.passthrough": False, "audiooutput.channels": 1})
    assert sound.restore()
    assert fake_kodi.kodi_settings == {"audiooutput.passthrough": True, "audiooutput.channels": 1}  # i canali no


def test_kodi_non_risponde(sound):
    sound.stereo()
    fake_kodi.jsonrpc["down"] = True
    with pytest.raises(audio.AudioError):
        sound.restore()
    assert sound.saved() is not None  # il file resta: si riprova
    fake_kodi.jsonrpc["down"] = False
    assert sound.restore() and fake_kodi.kodi_settings["audiooutput.passthrough"] is True


def test_legge_guisettings(tmp_path):
    path = tmp_path / "guisettings.xml"
    path.write_text("\n".join(['<settings version="2">',
                               '    <setting id="audiooutput.channels" default="true">1</setting>',
                               '    <setting id="audiooutput.passthrough">true</setting>',
                               '</settings>']), encoding="utf-8")
    assert audio.read_guisettings(str(path)) == {"audiooutput.passthrough": True}
    assert audio.read_guisettings(str(tmp_path / "manca.xml")) is None
