"""Only Windows playback endpoints can be captured."""
import numpy as np
import soundcard as sc


def devices():
    default = sc.default_speaker()
    endpoints = [d for d in sc.all_microphones(include_loopback=True) if d.isloopback]
    return sorted(endpoints, key=lambda d: d.id != getattr(default, "id", None))


def capture(endpoint, stop, feed, notify):
    import ctypes
    ole = ctypes.windll.ole32
    result = ole.CoInitializeEx(None, 0)
    try:
        device = next((d for d in devices() if d.id == endpoint), None)
        if device is None:
            raise RuntimeError("Выход отключён. Обновите список устройств.")
        # WASAPI single-channel recording can corrupt stereo loopback.
        with device.recorder(samplerate=48000, blocksize=1536) as recorder:
            notify("ready", device.name)
            while not stop.is_set():
                data = recorder.record(numframes=1536)
                if stop.is_set():
                    break
                mono = data.reshape(512, -1).mean(axis=1, dtype=np.float32)
                feed(mono)
    except Exception as exc:
        notify("error", str(exc))
    finally:
        if result >= 0:
            ole.CoUninitialize()
