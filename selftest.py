"""Offline test with a synthetic Windows SAPI clip, no microphone."""
from time import perf_counter
import numpy as np
from faster_whisper.audio import decode_audio
from streaming import Engine, ROOT, accept_language
from vad import Segmenter


def test_pipeline():
    assert not accept_language([("en", .70), ("ru", .27)], None, 2)
    assert not accept_language([("fr", .38), ("en", .35)], None, 3)
    assert not accept_language([("ru", .98), ("en", .01)], "en", 3)
    assert accept_language([("ar", .92), ("ru", .01)], None, 2)
    assert accept_language([("fa", .60), ("ar", .17)], "ar", .41)
    assert accept_language([("en", .60), ("ru", .01)], None, .41)
    assert not accept_language([("ru", .88), ("ar", .02)], "ar", .45)
    engine = Engine()
    print("Device", engine.asr.model.device)
    russian = ROOT.parent / "testdata/ru-test.wav"
    if russian.exists():
        for selected in (None, "en", "ar"):
            assert engine.process(decode_audio(str(russian)), selected) is None
    clips = []
    vad = Segmenter(clips.append)
    for _ in range(200):
        vad.feed(np.zeros(512, np.float32))
    assert not clips
    sample = decode_audio(str(ROOT.parent / "test_voice.wav"))
    # Replay the first short command at increased speed with silence either side.
    for speed in (1.3, 1.55):
        phrase = sample[:14500]
        fast = np.interp(np.arange(0, len(phrase), speed), np.arange(len(phrase)),
                         phrase).astype(np.float32)
        detected = []
        short_vad = Segmenter(detected.append)
        for frame in np.pad(fast, (4096, 16384 - len(fast) % 512)).reshape(-1, 512):
            short_vad.feed(frame)
        assert len(detected) == 1
        command = engine.process(detected[0], "en")
        print("Speed", speed, command)
        assert command and command[2]
    for frame in np.pad(sample, (0, 16384 - len(sample) % 512)).reshape(-1, 512):
        vad.feed(frame)
    assert clips
    results = []
    for clip in clips:
        start = perf_counter()
        lang, original, translation = engine.process(clip, None)
        print(f"{perf_counter()-start:.2f} s | {lang} | {original} -> {translation}")
        assert lang == "en" and any("а" <= c <= "я" for c in translation.lower())
        results.append(original.lower())
    assert "door" in " ".join(results)
    assert engine.translate("Watch out!", "en") == "Осторожно!"
    assert engine.translate("Watch out for the sniper.", "en") != "Осторожно!"
    assert "снайпер" in engine.translate("Watch out for the sniper!", "en").lower()
    for lang, line in [("de", "Zwei Gegner auf der linken Seite!"),
                       ("es", "Necesito ayuda."), ("fr", "Où est mon équipe ?")]:
        result = engine.translate(line, lang)
        print(lang, result)
        assert any("а" <= c <= "я" for c in result.lower())


if __name__ == "__main__":
    test_pipeline()
