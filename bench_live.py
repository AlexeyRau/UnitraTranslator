"""Replay local clips at real-time speed. Includes VAD, queue and model latency."""
import queue
import threading
import time

import numpy as np
from faster_whisper.audio import decode_audio

from quality_check import samples
from streaming import Worker
from vad import Segmenter


def measure(worker, events, label, audio, accelerated):
    token = threading.Event()
    results = []
    pending = 0

    def submit(chunk):
        nonlocal pending
        pending += 1
        worker.submit(token, chunk, None)

    def receive():
        nonlocal pending
        session, kind, value = events.get(timeout=30)
        assert session is token
        if kind == "warning":
            raise RuntimeError(value)
        if kind == "result":
            pending -= 1
        results.append((kind, round(time.monotonic() - start, 2)))

    vad = Segmenter(submit, lambda chunk: worker.submit(token, chunk, None, True), accelerated)
    frames = np.pad(audio, (0, 16384 - len(audio) % 512)).reshape(-1, 512)
    start = time.monotonic()
    cpu = time.process_time()
    for i, frame in enumerate(frames, 1):
        time.sleep(max(0, start + 0.032 * i - time.monotonic()))
        vad.feed(frame)
        while not events.empty():
            receive()
    while pending:
        receive()
    print(label, results, "CPU seconds", round(time.process_time() - cpu, 2), flush=True)


if __name__ == "__main__":
    events = queue.Queue()
    worker = Worker(events)
    worker.start()
    _, state, device = events.get(timeout=90)
    assert state == "loaded", device
    print(device)
    measure(worker, events, "en", decode_audio("test_voice.wav"), device == "CUDA")
    measure(worker, events, "ar", next(samples("ar"))[1], device == "CUDA")
