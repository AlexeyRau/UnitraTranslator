"""Local speech and text inference. One consumer owns both models."""
from pathlib import Path
import json
import os
import queue
import re
import threading
import sys
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")
os.environ.setdefault("KMP_BLOCKTIME", "0")
import numpy as np
import ctranslate2
import sentencepiece
from faster_whisper import WhisperModel

ROOT = Path(__file__).resolve().parent / "models"
MT = ROOT / "game-mt"
OPUS = ROOT / "opus-en-ru"
MEDIUM = ROOT / "whisper/models--Systran--faster-whisper-medium/snapshots/08e178d48790749d25932bbc082711ddcfdfbc4f"
THREADS = min(2, max(1, (os.cpu_count() or 2) // 2))
CALLOUTS = {
    "en": {
        "watch out": "Осторожно!", "look out": "Осторожно!",
        "behind you": "Сзади!", "on your left": "Слева от тебя!",
        "on your right": "Справа от тебя!", "cover me": "Прикрой меня!",
        "fall back": "Отступаем!", "push": "Вперёд!", "rush b": "Быстро на B!",
        "hold fire": "Не стрелять!", "reloading": "Перезаряжаюсь!",
        "revive me": "Подними меня!", "need backup": "Нужна поддержка!",
        "enemy spotted": "Вижу противника!",
        "good game": "Хорошая игра!", "nice try": "Хорошая попытка!",
    }
}


class LiveWhisper(WhisperModel):
    """Single worker, one utterance at a time. Share identical encoder inputs."""
    cached = None

    def detect_language(self, *args, **kwargs):
        # In faster-whisper 1.2.1 the decoder excludes the final padding frame.
        features = kwargs.get("features")
        if features is not None and 1 < features.shape[-1] < 3000:
            kwargs["features"] = features[..., :-1]
        return super().detect_language(*args, **kwargs)

    def encode(self, features):
        if self.cached is not None and np.array_equal(self.cached[0], features):
            return self.cached[1]
        encoded = super().encode(features)
        self.cached = features.copy(), encoded
        return encoded


def load_asr():
    model = MEDIUM if (MEDIUM / "tokenizer.json").exists() else ROOT / "whisper/base"
    if sys.platform == "win32" and os.getenv("UNITRA_CPU") != "1":
        nvidia = Path(sys.prefix) / "Lib/site-packages/nvidia"
        bins = [nvidia / pkg / "bin" for pkg in ("cublas", "cuda_runtime")]
        if all(any((d / name).exists() for d in bins) for name in
               ("cublas64_12.dll", "cudart64_12.dll")):
            os.environ["PATH"] = os.pathsep.join([*map(str, bins), os.environ["PATH"]])
            try:
                if ctranslate2.get_cuda_device_count():
                    asr = LiveWhisper(str(model), device="cuda", compute_type="int8_float16",
                                       local_files_only=True)
                    asr.detect_language(audio=np.zeros(16000, dtype=np.float32))
                    return asr
            except (RuntimeError, ValueError, OSError) as exc:
                print(f"CUDA unavailable: {exc}")
    # Medium on CPU takes longer than many live utterances.
    return LiveWhisper(str(ROOT / "whisper/base"), device="cpu", compute_type="int8",
                       cpu_threads=THREADS, local_files_only=True)


def accept_language(scores, selected, seconds):
    """Reject ambiguous fragments before decoding, even in manual mode."""
    lang, confidence = scores[0]
    if lang == "ru" or (selected and selected != lang):
        return False
    ru = dict(scores).get("ru", 0)
    if ru >= 0.12 or seconds < 0.55:
        return False
    threshold = 0.80 if seconds < 1.5 else 0.55
    return confidence >= threshold - (0.12 if selected else 0)


class Engine:
    def __init__(self):
        self.asr = load_asr()
        self.en = ctranslate2.Translator(str(OPUS), device="cpu", compute_type="int8",
                                         intra_threads=THREADS)
        self.src = sentencepiece.SentencePieceProcessor(model_file=str(OPUS / "source.spm"))
        self.tgt = sentencepiece.SentencePieceProcessor(model_file=str(OPUS / "target.spm"))
        try:
            self.mt = ctranslate2.Translator(str(MT), device=self.asr.model.device,
                    compute_type="int8_float16" if self.asr.model.device == "cuda" else "int8",
                    intra_threads=THREADS)
        except RuntimeError:
            self.mt = ctranslate2.Translator(str(MT), device="cpu", compute_type="int8",
                                             intra_threads=THREADS)
        self.sp = sentencepiece.SentencePieceProcessor(model_file=str(MT / "sentencepiece.bpe.model"))
        self.tags = set(json.loads((MT / "shared_vocabulary.json").read_text("utf8")))

    def translate(self, text, lang, preview=False):
        key = " ".join(re.findall(r"\w+", text.casefold()))
        command = CALLOUTS.get(lang, {}).get(key)
        if command:
            return command
        if lang == "en":
            tokens = [*self.src.encode(text, out_type=str), "</s>"]
            result = self.en.translate_batch([tokens], beam_size=1 if preview else 5, no_repeat_ngram_size=4,
                                             max_decoding_length=180)[0]
            translated = self.tgt.decode(result.hypotheses[0]).strip()
            if re.search("[а-яё]", translated, re.I):
                return translated
        tag = f"__{lang}__"
        if tag not in self.tags:
            raise ValueError(f"Модель перевода не поддерживает язык {lang}. Выберите язык вручную.")
        tokens = [tag, *self.sp.encode(text, out_type=str), "</s>"]
        pivot = lang == "ar" and len(text.split()) >= 5
        result = self.mt.translate_batch([tokens], target_prefix=[["__en__" if pivot else "__ru__"]],
                                         beam_size=1 if preview else 4, no_repeat_ngram_size=4, max_decoding_length=180)[0]
        translated = self.sp.decode(result.hypotheses[0][1:]).strip()
        return self.translate(translated, "en", preview) if pivot and translated else translated

    def process(self, data, lang, preview=False):
        if isinstance(data, np.ndarray):
            # transcribe returns a lazy segment generator. Check language before decoding.
            segments, info = self.asr.transcribe(data, language=None, beam_size=1 if preview else 4,
                temperature=0, condition_on_previous_text=False, without_timestamps=True,
                no_repeat_ngram_size=4)
            if not accept_language(info.all_language_probs, lang, len(data)/16000):
                return None
            lang = info.language
            text = " ".join(s.text.strip() for s in segments
                            if s.avg_logprob > -1 and s.no_speech_prob < 0.75)
            if lang not in {"uk", "bg", "sr", "mk", "kk", "be", "mn", "tg"} and re.search(
                    r"[а-яё]{3}", text, re.I):
                return None
        else:
            if not isinstance(data, str):
                from ocr import recognize
                data = recognize(data, lang)
                if not data:
                    raise ValueError("Текст не найден")
            text = data.strip()
        if text:
            return lang, text, self.translate(text, lang, preview)


class Worker(threading.Thread):
    def __init__(self, events):
        super().__init__(daemon=True)
        self.events = events
        self.jobs = queue.Queue(maxsize=3)
        self.busy = threading.Event()

    def submit(self, token, data, lang, preview=False):
        if preview and (self.busy.is_set() or not self.jobs.empty()):
            return
        try:
            self.jobs.put_nowait((token, data, lang, preview))
        except queue.Full:
            self.events.put((token, "warning", "Очередь заполнена, пропуск фразы"))

    def run(self):
        try:
            engine = Engine()
        except Exception as exc:
            self.events.put((None, "fatal", str(exc)))
            return
        self.events.put((None, "loaded", engine.asr.model.device.upper()))
        while True:
            token, data, lang, preview = self.jobs.get()
            if (token and token.is_set()) or (preview and not self.jobs.empty()):
                continue
            try:
                self.busy.set()
                result = engine.process(data, lang, preview)
                if result:
                    self.events.put((token, "preview" if preview else "result", result))
            except Exception as exc:
                self.events.put((token, "warning", str(exc)))
            finally:
                self.busy.clear()
