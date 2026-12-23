"""Unitra — игровые субтитры для Windows."""
import ctypes
from ctypes import wintypes as wt
import json
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
import audio
import process_audio
from streaming import Worker
from vad import Segmenter

FONT = "Segoe UI"
BG, CARD, FG, DIM, ACCENT = "#10151e", "#1a2331", "#f0f5ff", "#abbcd2", "#62e5bf"
CONFIG = Path(__file__).with_name("preferences.json")
LANGS = {"Авто": None, "Английский": "en", "Немецкий": "de", "Французский": "fr",
         "Испанский": "es", "Португальский": "pt", "Итальянский": "it", "Польский": "pl",
         "Турецкий": "tr", "Украинский": "uk", "Китайский": "zh", "Японский": "ja",
         "Корейский": "ko", "Арабский": "ar", "Чешский": "cs", "Нидерландский": "nl",
         "Шведский": "sv", "Финский": "fi", "Вьетнамский": "vi", "Румынский": "ro",
         "Индонезийский": "id", "Тайский": "th", "Венгерский": "hu"}


def screens():
    result = {}
    callback = ctypes.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    @callback
    def collect(handle, dc, rect, data):
        r = rect.contents
        result[handle] = (r.left, r.top, r.right - r.left, r.bottom - r.top)
        return True

    ctypes.windll.user32.EnumDisplayMonitors(None, None, collect, 0)
    return result


class Overlay(tk.Toplevel):
    def __init__(self, root):
        super().__init__(root, bg=BG)
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.9)
        self.width = min(960, self.winfo_screenwidth()-40)
        self.label = tk.Label(self, bg=BG, fg=FG, font=(FONT, 18, "bold"),
                              padx=20, pady=12, wraplength=self.width-40)
        self.label.pack(fill="both")
        self.timer = None
        self.refresh = None
        self.monitors = screens()
        self.monitor = 0
        self.user = ctypes.windll.user32
        self.user.MonitorFromWindow.restype = wt.HANDLE
        self.user.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
        self.user.GetForegroundWindow.restype = wt.HWND
        self.user.GetAncestor.restype = wt.HWND
        self.user.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        self.user.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                           ctypes.c_int, ctypes.c_int, wt.UINT]

    def place_above_game(self):
        u = self.user
        active = u.MonitorFromWindow(u.GetForegroundWindow(), 2)
        if self.monitor:
            active = list(self.monitors)[self.monitor-1]
        left, top, sw, sh = self.monitors.get(active, (0, 0, self.winfo_screenwidth(),
                                                       self.winfo_screenheight()))
        width = min(960, sw-40)
        if self.width != width:
            self.width = width
            self.label.config(wraplength=width-40)
        self.update_idletasks()
        height = self.winfo_reqheight()
        hwnd = u.GetAncestor(self.winfo_id(), 2)
        # WS_EX_NOACTIVATE | LAYERED | TRANSPARENT | TOOLWINDOW
        style = u.GetWindowLongW(hwnd, -20)
        u.SetWindowLongW(hwnd, -20, style | 0x080800A0)
        if self.state() == "withdrawn":
            self.deiconify()
            self.update_idletasks()
        # HWND_TOPMOST, SWP_NOACTIVATE | SWP_SHOWWINDOW. Coordinates may be negative.
        u.SetWindowPos(hwnd, -1, left+(sw-width)//2, top+max(0, sh-height-110),
                       width, height, 0x0050)
        self.refresh = self.after(500, self.place_above_game)

    def withdraw(self):
        for name in ("refresh", "timer"):
            handle = getattr(self, name, None)
            if handle:
                self.after_cancel(handle)
                setattr(self, name, None)
        super().withdraw()

    def show(self, text):
        self.label.config(text=text)
        if self.refresh:
            self.after_cancel(self.refresh)
        self.place_above_game()
        if self.timer:
            self.after_cancel(self.timer)
        self.timer = self.after(min(12000, max(4500, len(text)*75)), self.withdraw)


def speak(text, stop, busy, events):
    initialized = False
    try:
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        initialized = True
        voice = comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True)
        voices = voice.GetVoices("Language=419")
        if not voices.Count:
            raise RuntimeError("Установите русский голос SAPI в Windows")
        voice.Voice = voices.Item(0)
        voice.Speak(text, 17)  # asynchronous plain text
        while not voice.WaitUntilDone(60):
            if stop.is_set():
                voice.Speak("", 3)
                break
        time.sleep(0.18)
    except Exception as exc:
        events.put((stop, "warning", f"Озвучка недоступна: {exc}"))
    finally:
        busy.clear()
        if initialized:
            comtypes.CoUninitialize()


class App:
    def __init__(self, root):
        self.root = root
        root.title("Unitra  •  Игровой переводчик")
        root.configure(bg=BG, padx=24, pady=20)
        root.geometry("820x675")
        root.minsize(720, 575)
        self.overlay = Overlay(root)
        self.events = queue.Queue()
        self.worker = Worker(self.events)
        self.token = None
        self.busy = threading.Event()
        self.level = 0
        self.loaded = False
        try:
            prefs = json.loads(CONFIG.read_text("utf8"))
        except (OSError, ValueError):
            prefs = {}
        self.show_subs = tk.BooleanVar(value=prefs.get("overlay", True))
        self.voice = tk.BooleanVar(value=False)

        def row():
            f = tk.Frame(root, bg=BG)
            f.pack(fill="x", pady=5)
            return f

        def button(parent, title, action, primary=False):
            b = tk.Button(parent, text=title, command=action, relief="flat", cursor="hand2",
                          bg=ACCENT if primary else CARD, fg=BG if primary else FG,
                          padx=14, pady=6, font=(FONT, 10, "bold"))
            b.pack(side="left", padx=(0, 8))
            return b

        def label(parent, text, size=10, color=DIM):
            l = tk.Label(parent, text=text, bg=BG, fg=color, font=(FONT, size))
            l.pack(side="left", padx=(0, 10))
            return l

        header = row()
        label(header, "Unitra", 21, ACCENT)
        label(header, "Игровые субтитры   /   Перевод на русский", 12, FG)
        label(row(), "Источник звука   •   Для голосового чата выберите Discord, для всех звуков — наушники.")
        f = row()
        self.output = ttk.Combobox(f, state="readonly", font=(FONT, 11))
        self.missing_source = None
        self.output.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.refresh = button(f, "Обновить", self.scan)
        f = row()
        label(f, "Язык")
        self.lang = ttk.Combobox(f, values=list(LANGS), width=15, state="readonly", font=(FONT, 10))
        self.lang.pack(side="left")
        self.lang.set(prefs.get("lang") if prefs.get("lang") in LANGS else "Авто")
        for title, var in [("Поверх игры", self.show_subs), ("Озвучка RU", self.voice)]:
            tk.Checkbutton(f, text=title, variable=var, bg=BG, fg=FG, activebackground=BG,
                           activeforeground=FG, selectcolor=CARD, font=(FONT, 10),
                           command=self.options).pack(side="left", padx=8)
        f = row()
        label(f, "Экран субтитров")
        monitors = ["Активное окно"] + [f"Экран {i}  ·  {w}×{h}" for i, (_, _, w, h)
                                          in enumerate(self.overlay.monitors.values(), 1)]
        self.display = ttk.Combobox(f, values=monitors, width=23, state="readonly")
        self.display.pack(side="left", padx=(0, 10))
        chosen = prefs.get("monitor")
        self.display.current(monitors.index(chosen) if chosen in monitors else 0)
        self.overlay.monitor = self.display.current()
        self.display.bind("<<ComboboxSelected>>", lambda _: setattr(
            self.overlay, "monitor", self.display.current()))
        button(f, "Пример", lambda: self.overlay.show("Осторожно! За дверью два противника."))
        self.live = tk.Label(root, text="", bg=BG, fg=ACCENT, wraplength=620, font=(FONT, 11))
        self.live.pack(fill="x")
        f = row()
        self.start = button(f, "Начать перевод", self.toggle, True)
        self.start.config(state="disabled")
        self.meter = ttk.Progressbar(f, length=100)
        self.meter.pack(side="left", padx=8)
        self.status = label(f, "Загрузка локальных моделей…", 10, ACCENT)
        self.status.config(wraplength=365, justify="left")
        f = row()
        self.outgoing = button(f, "С русского…", self.open_reply, True)
        self.reply = None
        self.target = tk.StringVar(value=prefs.get("target", "Английский"))
        if self.target.get() not in list(LANGS)[1:]:
            self.target.set("Английский")
        self.reply_busy = False
        self.outgoing.config(state="disabled")
        self.entry = ttk.Entry(f, font=(FONT, 11))
        self.entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.entry.bind("<Return>", lambda e: self.manual())
        self.chat = button(f, "На русский", self.manual)
        self.screen = button(f, "Область экрана", self.pick)
        self.chat.config(state="disabled")
        self.screen.config(state="disabled")
        label(row(), "Для текста и экрана «Авто» означает английский. История хранится до закрытия.")
        self.history = tk.Text(root, bg=CARD, fg=FG, relief="flat", font=(FONT, 13),
                               wrap="word", padx=16, pady=12, state="disabled", height=5)
        self.history.pack(fill="both", expand=True)
        self.history.tag_config("source", foreground=DIM, font=(FONT, 10))
        self.scan(prefs.get("device"))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.worker.start()
        self.pump()

    def scan(self, preferred=None):
        if preferred is None and self.output.current() >= 0:
            preferred = self.devices[self.output.current()].id
        preferred = preferred or self.missing_source
        self.missing_source = None
        try:
            self.devices = audio.devices()
        except Exception as exc:
            self.devices = []
            self.status.config(text=str(exc))
        try:
            apps = [process_audio.Source(name, pid) for name, pid in process_audio.applications()]
        except OSError:
            apps = []
        self.devices.extend(apps)
        self.output["values"] = [d.label if isinstance(d, process_audio.Source)
                                 else f"Все звуки  ·  {d.name}" for d in self.devices]
        if self.devices:
            found = next((i for i,d in enumerate(self.devices) if d.id == preferred), None)
            if found is None and str(preferred).startswith("app:"):
                self.output.set("")
                self.missing_source = preferred
                self.status.config(text="Откройте приложение и нажмите «Обновить»")
            else:
                self.output.current(found or 0)
        else:
            self.output.set("")
            self.status.config(text="Нет доступных выходов Windows")
        self.start.config(state="normal" if self.loaded and self.devices else "disabled")

    def options(self):
        if not self.show_subs.get():
            self.overlay.withdraw()
        if self.voice.get() and self.output.current() >= 0 and not isinstance(
                self.devices[self.output.current()], process_audio.Source):
            self.status.config(text="Во время озвучки захват приостанавливается")

    def toggle(self):
        if self.token:
            self.token.set()
            self.token = None
            self.start.config(text="Начать перевод")
            self.status.config(text="Остановлено")
            self.lang.config(state="readonly")
            self.output.config(state="readonly")
            self.refresh.config(state="normal")
            self.overlay.withdraw()
            self.level = 0
            self.live.config(text="")
            return
        token = self.token = threading.Event()
        if self.output.current() < 0:
            self.token = None
            self.status.config(text="Выберите источник звука")
            return
        source = self.devices[self.output.current()]
        isolated = isinstance(source, process_audio.Source)
        lang = LANGS[self.lang.get()]
        for control in (self.lang, self.output, self.refresh):
            control.config(state="disabled")
        self.start.config(text="Остановить")
        self.status.config(text="Подключение…")
        self.signal_at = time.monotonic()

        def notify(kind, value):
            self.events.put((token, kind, value))

        def run():
            try:
                vad = Segmenter(lambda a: self.worker.submit(token, a, lang),
                                lambda a: self.worker.submit(token, a, lang, preview=True),
                                self.accelerated)
                def feed(frame):
                    self.level = min(100, abs(frame).max()*350)
                    if self.level > 0.1:
                        self.signal_at = time.monotonic()
                    vad.feed(frame * 0 if not isolated and self.busy.is_set() else frame)
                if isolated:
                    process_audio.capture(source.pid, token, feed, notify)
                else:
                    audio.capture(source.id, token, feed, notify)
            except Exception as exc:
                notify("error", str(exc))
        threading.Thread(target=run, daemon=True).start()

    def open_reply(self):
        if self.reply and self.reply.winfo_exists():
            self.reply.deiconify()
            self.reply.lift()
            return
        dialog = self.reply = tk.Toplevel(self.root, bg=BG, padx=20, pady=18)
        dialog.title("Unitra • Написать ответ")
        dialog.protocol("WM_DELETE_WINDOW", dialog.withdraw)
        tk.Label(dialog, text="Русский  →", fg=FG, bg=BG, font=(FONT, 11)).grid(row=0, column=0)
        ttk.Combobox(dialog, values=list(LANGS)[1:], textvariable=self.target,
                     state="readonly").grid(row=0, column=1, sticky="w")
        self.draft = tk.Text(dialog, wrap="word", height=5, width=54, font=(FONT, 12))
        self.draft.grid(row=1, column=0, columnspan=3, pady=12)
        self.draft.focus_set()
        self.draft.bind("<Control-Return>", lambda e: self.send_reply())
        self.translate_reply = ttk.Button(dialog, text="Перевести", command=self.send_reply)
        self.translate_reply.grid(row=0, column=2, sticky="e")
        self.answer = tk.Text(dialog, wrap="word", height=5, width=54, font=(FONT, 12),
                              bg=CARD, fg=FG, state="disabled")
        self.answer.grid(row=2, column=0, columnspan=3)
        self.reply_status = tk.Label(dialog, text="Введите сообщение по-русски", bg=BG,
                                     fg=ACCENT, wraplength=320)
        self.reply_status.grid(row=3, column=0, columnspan=2, sticky="w")
        self.copy = ttk.Button(dialog, text="Копировать", state="disabled", command=self.copy_reply)
        self.copy.grid(row=3, column=2, sticky="e", pady=(12, 0))

    def send_reply(self):
        text = self.draft.get("1.0", "end").strip()
        if text and not self.reply_busy:
            self.reply_busy = self.worker.submit(None, text, LANGS[self.target.get()], outgoing=True)
            self.reply_status.config(text="Перевожу…" if self.reply_busy else "Очередь занята, повторите")
            self.copy.config(state="disabled")
            if self.reply_busy:
                self.translate_reply.config(state="disabled")
        return "break"

    def copy_reply(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.answer.get("1.0", "end-1c"))
        self.reply_status.config(text="Скопировано")

    def manual(self, image=None):
        if not self.loaded:
            return
        data = image if image is not None else self.entry.get().strip()
        if not data:
            return
        self.worker.submit(None, data, LANGS[self.lang.get()] or "en")

    def pick(self):
        from PIL import ImageGrab
        self.root.withdraw()
        self.overlay.withdraw()
        def grab():
            try:
                image = ImageGrab.grab(all_screens=True)
            finally:
                self.root.deiconify()
            RegionPicker(self.root, image, self.manual)
        self.root.after(300, grab)

    def pump(self):
        self.meter["value"] = self.level
        if self.token and time.monotonic() - self.signal_at > 8:
            self.status.config(text="Нет звука. Проверьте источник и громкость.")
        elif self.token and self.status.cget("text").startswith("Нет звука."):
            self.status.config(text="Слушаю выбранный источник")
        while not self.events.empty():
            token, kind, value = self.events.get()
            if token and token is not self.token:
                continue
            if kind == "loaded":
                self.loaded = True
                self.outgoing.config(state="normal")
                self.accelerated = value == "CUDA"
                self.chat.config(state="normal")
                self.screen.config(state="normal")
                if self.devices:
                    self.start.config(state="normal")
                    self.status.config(text=f"Готово  •  локально  •  {value}")
            elif kind == "ready":
                self.status.config(text="Слушаю выбранный источник")
            elif kind in ("outgoing", "text_error"):
                self.reply_busy = False
                self.translate_reply.config(state="normal")
                self.answer.config(state="normal")
                self.answer.delete("1.0", "end")
                if kind == "outgoing":
                    self.answer.insert("1.0", value)
                    self.copy.config(state="normal")
                self.answer.config(state="disabled")
                self.reply_status.config(text="Готово" if kind == "outgoing" else value)
            elif kind == "skipped":
                self.live.config(text="")
                self.status.config(text=value)
            elif kind in ("error", "fatal", "warning"):
                if kind == "error":
                    self.toggle()
                self.status.config(text=value[:150])
                if kind == "fatal":
                    messagebox.showerror("Запустите setup.bat", value)
            elif kind == "preview":
                self.live.config(text=value[2][-110:] + " …")
                if self.show_subs.get():
                    self.overlay.show(value[2] + " …")
            elif kind == "result":
                self.live.config(text="")
                lang, original, translation = value
                self.history.config(state="normal")
                self.history.insert("end", f"{lang.upper()}   {original}\n", "source")
                self.history.insert("end", translation+"\n\n")
                if int(self.history.index("end").split(".")[0]) > 650:
                    self.history.delete("1.0", "4.0")
                self.history.see("end")
                self.history.config(state="disabled")
                if self.show_subs.get():
                    self.overlay.show(translation)
                if token:
                    self.status.config(text=f"Слушаю  •  {lang.upper()} → RU")
                    if self.voice.get() and not self.busy.is_set():
                        self.busy.set()
                        threading.Thread(target=speak, args=(translation, token, self.busy, self.events),
                                         daemon=True).start()
        self.root.after(60, self.pump)

    def close(self):
        if self.token:
            self.toggle()
        prefs = dict(lang=self.lang.get(), overlay=self.show_subs.get(), monitor=self.display.get(),
                     target=self.target.get(),
                     device=self.devices[self.output.current()].id if self.output.current() >= 0 else self.missing_source)
        try:
            CONFIG.write_text(json.dumps(prefs), "utf8")
        finally:
            self.root.destroy()

def virtual_screen() -> tuple[int, int, int, int]:
    try:
        u = ctypes.windll.user32
        x, y = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
        w, h = u.GetSystemMetrics(78), u.GetSystemMetrics(79)
        if w <= 0 or h <= 0:
            w, h = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
            x = y = 0
        return x, y, w, h
    except Exception:
        return 0, 0, 1920, 1080


class RegionPicker(tk.Toplevel):
    def __init__(self, master: tk.Misc, image, on_done) -> None:
        super().__init__(master)
        from PIL import Image, ImageTk

        self.on_done = on_done
        self.image = image
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        x, y, w, h = virtual_screen()
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.canvas = tk.Canvas(self, bg="#000000", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)

        max_w, max_h = int(w * 0.92), int(h * 0.92)
        self.scale = min(max_w / image.width, max_h / image.height, 1.0)
        disp = image.resize(
            (max(1, int(image.width * self.scale)), max(1, int(image.height * self.scale))),
            Image.LANCZOS,
        )
        self.photo = ImageTk.PhotoImage(disp)
        self.ox = (w - disp.width) // 2
        self.oy = (h - disp.height) // 2
        self.canvas.create_image(self.ox, self.oy, anchor="nw", image=self.photo)
        self.canvas.create_text(
            w // 2, 24, text="Выделите область мышью · Esc — отмена",
            fill="#ffffff", font=(FONT, 12, "bold"),
        )
        self.start = None
        self.rect = None
        self.canvas.bind("<ButtonPress-1>", self._down)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._up)
        self.bind("<Escape>", lambda e: self._cancel())
        self.focus_force()

    def _down(self, event) -> None:
        self.start = (event.x, event.y)
        if self.rect:
            self.canvas.delete(self.rect)
        self.rect = self.canvas.create_rectangle(
            event.x, event.y, event.x, event.y, outline=ACCENT, width=2
        )

    def _drag(self, event) -> None:
        if self.start and self.rect:
            self.canvas.coords(self.rect, self.start[0], self.start[1], event.x, event.y)

    def _up(self, event) -> None:
        if not self.start:
            return
        x1, y1 = self.start
        x2, y2 = event.x, event.y
        if abs(x2 - x1) < 12 or abs(y2 - y1) < 12:
            self._cancel()
            return
        left = (min(x1, x2) - self.ox) / self.scale
        top = (min(y1, y2) - self.oy) / self.scale
        right = (max(x1, x2) - self.ox) / self.scale
        bottom = (max(y1, y2) - self.oy) / self.scale
        box = (
            max(0, int(left)),
            max(0, int(top)),
            min(self.image.width, int(right)),
            min(self.image.height, int(bottom)),
        )
        if box[2] <= box[0] or box[3] <= box[1]:
            return self._cancel()
        crop = self.image.crop(box)
        self.destroy()
        self.on_done(crop)

    def _cancel(self) -> None:
        self.destroy()


if __name__ == "__main__":
    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    App(root)
    root.mainloop()
