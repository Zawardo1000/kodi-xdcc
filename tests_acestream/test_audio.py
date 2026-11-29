"""L'audio dei canali: stereo senza passthrough, con le impostazioni di Kodi salvate prima e rimesse dopo; da un
canale all'altro restano quelle di prima del primo; un file rovinato non rimette niente."""
import json

import pytest

import fake_kodi
from resources.lib import audio


@pytest.fixture
def sound(tmp_path):
    fake_kodi.reset()
    return audio.Audio(str(tmp_path / "audio.json"))


def test_stereo_e_ritorno(sound):
    sound.stereo()
    assert fake_kodi.kodi_settings == {"audiooutput.passthrough": False, "audiooutput.channels": 1}
    assert json.load(open(sound.path)) == {"audiooutput.passthrough": True, "audiooutput.channels": 8}
    assert sound.restore()
    assert fake_kodi.kodi_settings == {"audiooutput.passthrough": True, "audiooutput.channels": 8}
    assert sound.saved() is None and not sound.restore()  # niente da rimettere due volte


def test_da_un_canale_all_altro(sound):
    sound.stereo()
    sound.stereo()  # un altro canale: le impostazioni sono già le nostre, quelle salvate non si toccano
    assert sound.saved() == {"audiooutput.passthrough": True, "audiooutput.channels": 8}
    assert [c for c in fake_kodi.calls if c[0] == "setting"] == [
        ("setting", "audiooutput.passthrough", False), ("setting", "audiooutput.channels", 1)]


def test_rimette_solo_quello_che_serve(sound):
    fake_kodi.kodi_settings["audiooutput.channels"] = 1  # Kodi già in stereo: resta in stereo
    sound.stereo()
    sound.restore()
    assert fake_kodi.kodi_settings == {"audiooutput.passthrough": True, "audiooutput.channels": 1}


def test_file_rovinato(sound):
    open(sound.path, "w").write('{"audiooutput.passth')  # Kodi chiuso mentre lo si scriveva
    assert not sound.restore() and sound.saved() is None
    sound.stereo()  # si salvano di nuovo quelle di adesso
    assert sound.saved() == {"audiooutput.passthrough": True, "audiooutput.channels": 8}


def test_kodi_non_risponde(sound):
    sound.stereo()
    fake_kodi.jsonrpc["down"] = True
    with pytest.raises(audio.AudioError):
        sound.restore()
    assert sound.saved() is not None  # il file resta: si riprova
    fake_kodi.jsonrpc["down"] = False
    assert sound.restore() and fake_kodi.kodi_settings["audiooutput.passthrough"] is True
