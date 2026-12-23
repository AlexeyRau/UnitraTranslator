"""WASAPI process tree loopback. No fallback to a microphone or device mix."""
import ctypes as c
from ctypes import wintypes as w
import sys
import threading
import time
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Source:
    name: str
    pid: int

    @property
    def id(self):
        return "app:" + self.name

    @property
    def label(self):
        return f"Только {self.name.removesuffix('.exe')}  ·  PID {self.pid}"


class Process(c.Structure):
    _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD),
                ("heap", c.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD),
                ("name", w.WCHAR * 260)]


def processes():
    kernel = c.windll.kernel32
    kernel.CreateToolhelp32Snapshot.restype = w.HANDLE
    snap = kernel.CreateToolhelp32Snapshot(2, 0)
    if snap == w.HANDLE(-1).value:
        raise c.WinError()
    table = {}
    try:
        p = Process(c.sizeof(Process))
        more = kernel.Process32FirstW(w.HANDLE(snap), c.byref(p))
        while more:
            table[p.pid] = (p.name, p.parent)
            more = kernel.Process32NextW(w.HANDLE(snap), c.byref(p))
    finally:
        kernel.CloseHandle(w.HANDLE(snap))
    return table


def applications():
    """Group child processes under their parent, including Discord's audio service."""
    table = processes()
    visible = set()

    @c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def visit(hwnd, _):
        if c.windll.user32.IsWindowVisible(hwnd) and c.windll.user32.GetWindowTextLengthW(hwnd):
            pid = w.DWORD()
            c.windll.user32.GetWindowThreadProcessId(hwnd, c.byref(pid))
            visible.add(pid.value)
        return True

    c.windll.user32.EnumWindows(visit, 0)
    roots = set()
    for pid, (name, parent) in table.items():
        if pid not in visible and name.lower() not in ("discord.exe", "discordptb.exe", "discordcanary.exe"):
            continue
        seen = set()
        while parent in table and table[parent][0] == name and parent not in seen:
            seen.add(pid)
            pid, parent = parent, table[parent][1]
        if pid != c.windll.kernel32.GetCurrentProcessId():
            roots.add((name, pid))
    return sorted(roots, key=lambda a: (not a[0].lower().startswith("discord"), a[0], a[1]))


def capture(pid, stop, feed, notify):
    if sys.getwindowsversion().build < 19041:
        raise RuntimeError("Обновите Windows или выберите звук устройства.")
    # comtypes must initialize with the same apartment as SoundCard.
    sys.coinit_flags = 0
    import comtypes as com
    from comtypes import GUID, IUnknown, COMMETHOD, HRESULT, COMObject
    from ctypes import POINTER as P

    class Operation(IUnknown):
        _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-172CBFA754A3}")
        _methods_ = [COMMETHOD([], HRESULT, "GetActivateResult",
                                (["out"], P(HRESULT), "hr"),
                                (["out"], P(P(IUnknown)), "obj"))]

    class Completion(IUnknown):
        _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
        _methods_ = [COMMETHOD([], HRESULT, "ActivateCompleted", (["in"], P(Operation), "op"))]

    class Agile(IUnknown):
        _iid_ = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
        _methods_ = []

    ready = threading.Event()
    class Handler(COMObject):
        _com_interfaces_ = [Completion, Agile]
        def ActivateCompleted(self, op):
            ready.set()

    class Client(IUnknown):
        _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
        _methods_ = [
            com.STDMETHOD(HRESULT, "Initialize", [c.c_int, w.DWORD, c.c_int64, c.c_int64, c.c_void_p, c.c_void_p]),
            *[com.STDMETHOD(HRESULT, name, []) for name in
              ("GetBufferSize", "GetStreamLatency", "GetCurrentPadding", "IsFormatSupported",
               "GetMixFormat", "GetDevicePeriod", "Start", "Stop", "Reset", "SetEventHandle")],
            com.STDMETHOD(HRESULT, "GetService", [P(GUID), P(c.c_void_p)])]

    class Reader(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
        _methods_ = [
            com.STDMETHOD(HRESULT, "GetBuffer", [P(c.c_void_p), P(w.UINT), P(w.DWORD), c.c_void_p, c.c_void_p]),
            com.STDMETHOD(HRESULT, "ReleaseBuffer", [w.UINT]),
            com.STDMETHOD(HRESULT, "GetNextPacketSize", [P(w.UINT)])]

    class Variant(c.Structure):
        _fields_ = [("vt", c.c_ushort), ("reserved", c.c_ushort * 3),
                    ("length", w.ULONG), ("blob", c.c_void_p)]

    def stream():
        import struct

        handler = Handler()
        params = (w.DWORD * 3)(1, pid, 0)  # process loopback, include descendants
        variant = Variant(vt=65, length=c.sizeof(params), blob=c.addressof(params))
        op = P(Operation)()
        activate = c.oledll.Mmdevapi.ActivateAudioInterfaceAsync
        activate.argtypes = [w.LPCWSTR, P(GUID), P(Variant), P(Completion), P(P(Operation))]
        activate("VAD\\Process_Loopback", c.byref(Client._iid_), c.byref(variant),
                 handler.QueryInterface(Completion), c.byref(op))
        if not ready.wait(8):
            raise RuntimeError("Windows не ответила на запрос захвата приложения.")
        hr, obj = op.GetActivateResult()
        if hr < 0:
            raise OSError(f"Ошибка WASAPI 0x{hr & 0xffffffff:08X}")
        client = obj.QueryInterface(Client)
        fmt = c.create_string_buffer(struct.pack("<HHIIHHH", 1, 2, 48000, 192000, 4, 16, 0))
        client.Initialize(0, 0x20000 | 0x80000000, 1000000, 0, fmt, None)
        ptr = c.c_void_p()
        client.GetService(c.byref(Reader._iid_), c.byref(ptr))
        reader = c.cast(ptr, P(Reader))
        size, flags, data = w.UINT(), w.DWORD(), c.c_void_p()
        pending = bytearray()
        client.Start()
        try:
            notify("ready", pid)
            check_at = last = time.monotonic()
            while not stop.wait(0.008):
                now = time.monotonic()
                if now >= check_at:
                    if pid not in processes():
                        raise RuntimeError("Приложение закрыто. Обновите список и выберите источник снова.")
                    check_at = now + 2
                reader.GetNextPacketSize(c.byref(size))
                if not size.value and now - last > 0.065:
                    pending.extend(bytes(6144))
                    last += 0.032
                while size.value and not stop.is_set():
                    reader.GetBuffer(c.byref(data), c.byref(size), c.byref(flags), None, None)
                    try:
                        n = size.value * 4
                        pending.extend(bytes(n) if flags.value & 2 else c.string_at(data, n))
                        last = now
                    finally:
                        reader.ReleaseBuffer(size)
                    reader.GetNextPacketSize(c.byref(size))
                while len(pending) >= 6144:
                    pcm = np.frombuffer(pending[:6144], dtype="<i2").reshape(512, 6)
                    del pending[:6144]
                    feed(pcm.mean(axis=1, dtype=np.float32) / 32768)
        finally:
            client.Stop()

    com.CoInitializeEx(0)
    try:
        stream()
    except OSError as exc:
        raise RuntimeError(f"Захват приложения недоступен. Выберите устройство или обновите Windows. {exc}") from exc
    finally:
        com.CoUninitialize()
