"""Play two quiet tones from separate processes and verify WASAPI separation."""
import subprocess
import sys
import threading
import time
import numpy as np
import process_audio


def play(freq):
    import soundcard
    wave = .002 * np.sin(np.arange(48000)*2*np.pi*freq/48000)
    print("ready", flush=True)
    input()
    soundcard.default_speaker().play(np.column_stack([wave, wave]), samplerate=48000)
    time.sleep(2)


def test_separation():
    children = [subprocess.Popen([sys.executable, __file__, str(f)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE) for f in (450, 900)]
    stop = threading.Event()
    frames = []
    def ready(*args):
        for p in children:
            p.stdin.write(bytes([10]))
            p.stdin.flush()
        timer = threading.Timer(1.7, stop.set)
        timer.daemon = True
        timer.start()
    try:
        for p in children:
            assert p.stdout.readline().strip() == b"ready"
        process_audio.capture(children[0].pid, stop, frames.append, ready)
        signal = np.concatenate(frames)
        spectrum = np.abs(np.fft.rfft(signal))
        def peak(freq):
            i = round(freq*len(signal)/16000)
            return max(spectrum[i-5:i+6])
        print("Selected, other", peak(450), peak(900))
        assert peak(450) > 0.1 and peak(450) > 10 * peak(900)
    finally:
        for p in children:
            if p.poll() is None:
                p.terminate()
            p.wait()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        play(int(sys.argv[1]))
    else:
        test_separation()
