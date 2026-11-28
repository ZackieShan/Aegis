"""The voice list offers only voices that can speak.

Seen live 2026-11-25: the provider was "local" (Kokoro) but the kokoro package was not installed, so the picker listed
28 built-in voices that each answered "TTS unavailable"; only the recorded voice worked.
"""
from services.tts import tts_service as module
from services.tts.tts_service import KOKORO_VOICES, TTSService


class _Kokoro:
    def __init__(self, available):
        self.available = available


def _service(monkeypatch, kokoro_ok, recorded, chatterbox=True):
    service = TTSService()
    monkeypatch.setattr(service, "_load_settings", lambda: {"tts_enabled": True, "tts_provider": "local", "tts_voice": "zac", "tts_speed": "1"})
    monkeypatch.setattr(service, "_get_kokoro", lambda: _Kokoro(kokoro_ok))
    monkeypatch.setattr(service, "_find_chatterbox_endpoint", lambda: ("endpoint-1", {}) if chatterbox else (None, None))
    monkeypatch.setattr(module, "cloned_voice_catalog", lambda: [{"id": name, "name": name} for name in recorded])
    return service


def test_without_the_built_in_engine_only_recorded_voices_are_offered(monkeypatch):
    ids = [voice["id"] for voice in _service(monkeypatch, False, ["zac"]).list_voices()]
    assert ids == ["zac"]
    assert _service(monkeypatch, False, ["zac"], chatterbox=False).list_voices() == []
    assert _service(monkeypatch, False, []).list_voices() == []


def test_with_the_built_in_engine_both_are_offered(monkeypatch):
    ids = [voice["id"] for voice in _service(monkeypatch, True, ["zac"]).list_voices()]
    assert ids[0] == "zac" and len(ids) == 1 + len(KOKORO_VOICES)
