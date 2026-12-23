"""Streaming Silero VAD v6, 32 ms frames at 16 kHz."""
from collections import deque
import numpy as np
from faster_whisper.vad import get_vad_model


class Segmenter:
    def __init__(self, submit, preview=None, accelerated=True):
        self.submit = submit
        self.preview = preview
        self.interval = 62 if accelerated else 120
        self.next_preview = self.first = 32 if accelerated else 48
        self.session = get_vad_model().session
        self.h = np.zeros((1, 1, 128), np.float32)
        self.c = np.zeros_like(self.h)
        self.context = np.zeros(64, np.float32)
        self.pre = deque(maxlen=8)
        self.frames = []
        self.silent = self.voiced = 0

    def feed(self, frame):
        samples = np.concatenate((self.context, frame))[None, :]
        self.context = frame[-64:]
        prob, self.h, self.c = self.session.run(
            None, {"input": samples, "h": self.h, "c": self.c})
        speech = prob.item() > (0.28 if self.frames else 0.40)
        if not self.frames:
            if not speech:
                self.pre.append(frame)
                return
            self.frames.extend(self.pre)
            self.pre.clear()
        self.frames.append(frame)
        self.silent = 0 if speech else self.silent + 1
        self.voiced += int(speech)
        if self.preview and len(self.frames) >= self.next_preview and speech and self.voiced >= 14:
            self.preview(np.concatenate(self.frames))
            self.next_preview = len(self.frames) + self.interval
        # Keep short pauses within a sentence. Prefer a breath to a hard cut.
        if self.silent >= 11 or (len(self.frames) >= 245 and self.silent >= 7) or len(self.frames) >= 510:
            if self.voiced >= 3:
                self.submit(np.concatenate(self.frames))
            self.frames.clear()
            self.next_preview = self.first
            self.voiced = self.silent = 0
