"""Windows integration check. Run with python test_ui.py on a PC with audio output."""
import time
from unittest.mock import patch
import tkinter as tk
import app
import ctypes
from ctypes import wintypes as wt


def check_overlay(root, overlay):
    u = overlay.user
    game = tk.Toplevel(root)
    game.overrideredirect(True)
    game.attributes("-topmost", True)
    game.geometry("500x200+300+800")
    root.update()
    before = u.GetForegroundWindow()
    try:
        for i, (left, top, width, height) in enumerate(overlay.monitors.values(), 1):
            overlay.monitor = i
            overlay.show("Проверка игровых субтитров")
            root.update()
            hwnd = u.GetAncestor(overlay.winfo_id(), 2)
            rect = wt.RECT()
            u.GetWindowRect(hwnd, ctypes.byref(rect))
            style = u.GetWindowLongW(hwnd, -20)
            print("Monitor", i, rect.left, rect.top, rect.right, rect.bottom, hex(style))
            assert u.IsWindowVisible(hwnd)
            assert style & 0x08080028 == 0x08080028
            assert left <= rect.left < rect.right <= left+width
            assert top <= rect.top < rect.bottom <= top+height
            assert u.GetForegroundWindow() == before, "Overlay stole focus"
        overlay.withdraw()
        overlay.monitor = 0
    finally:
        game.destroy()


def wait_for(root, condition, seconds=15):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        root.update()
        if condition():
            return
        time.sleep(0.02)
    raise AssertionError("Timed out waiting for the UI")


def check_ui():
    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda *exc: errors.append(exc)
    with patch.object(app.messagebox, "showerror", side_effect=AssertionError):
        ui = app.App(root)
        try:
            wait_for(root, lambda: ui.loaded)
            print("Loaded", len(ui.devices), "outputs")
            check_overlay(root, ui.overlay)
            ui.lang.set("Авто")
            ui.show_subs.set(True)
            ui.entry.insert(0, "Watch out!")
            ui.manual()
            wait_for(root, lambda: ui.overlay.winfo_ismapped())
            print("Subtitle", ui.overlay.label.cget("text"))
            assert ui.history.get("1.0", "end").strip()
            assert ui.start.winfo_x() >= 0
            assert ui.status.winfo_width() > 100
            ui.toggle()
            wait_for(root, lambda: "Слушаю" in ui.status.cget("text"))
            first = ui.token
            ui.toggle()
            assert first.is_set()
            ui.events.put((first, "result", ("en", "late", "late")))
            ui.toggle()
            wait_for(root, lambda: "Слушаю" in ui.status.cget("text"))
            assert "late" not in ui.history.get("1.0", "end")
            ui.toggle()
            assert not errors, errors
            print("Start, stop, restart OK")
        finally:
            if ui.token:
                ui.toggle()
            root.destroy()


if __name__ == "__main__":
    check_ui()
