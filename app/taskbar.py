"""Windows-Taskleiste: Das Fenster gehört zum angehefteten „WAI Studio.exe“ und belegt keinen eigenen Platz.

Windows legt ein Fenster nur dann auf ein angeheftetes Symbol, wenn beide dieselbe Kennung haben. Für eine
angeheftete EXE ist das ihr Pfad. Das Fenster selbst gehört aber zu pythonw.exe und muss sich deshalb so nennen."""
import ctypes
import os
import sys
from pathlib import Path

FALLBACK = "WAIStudio.App"
# So kürzt Windows Pfade in diesen Ordnern ab, wenn es daraus eine Kennung macht
_FOLDERS = (("ProgramW6432", "{6D809377-6AF0-444B-8957-A3773F02200E}"),
            ("ProgramFiles(x86)", "{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}"))


def app_id(exe: Path) -> str:
    """Kennung, die Windows der angehefteten EXE gibt. Ohne EXE oder bei zu langem Pfad die eigene."""
    if not exe.is_file():
        return FALLBACK
    path = str(exe)
    for name, short in _FOLDERS:
        base = os.environ.get(name, "").rstrip("\\")
        if base and path.lower().startswith(base.lower() + "\\"):
            path = short + path[len(base):]
            break
    return path if len(path) <= 128 else FALLBACK  # mehr nimmt Windows nicht an


def set_process(exe: Path):
    """Für den ganzen Prozess, bevor das Fenster da ist."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(app_id(exe)))
    except Exception as e:  # noqa: BLE001 – nur Aussehen
        print("Kennung für die Taskleiste nicht gesetzt:", e)


class _Guid(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]


class _Key(ctypes.Structure):  # PROPERTYKEY
    _fields_ = [("fmt", _Guid), ("pid", ctypes.c_uint32)]


class _Value(ctypes.Structure):  # PROPVARIANT mit Text
    _fields_ = [("vt", ctypes.c_uint16), ("r", ctypes.c_uint16 * 3), ("text", ctypes.c_wchar_p), ("rest", ctypes.c_void_p)]


_STORE = _Guid(0x886D8EEB, 0x8CF2, 0x4446, (ctypes.c_ubyte * 8)(0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99))
_APP = _Guid(0x9F4C2855, 0x9F79, 0x4B39, (ctypes.c_ubyte * 8)(0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3))


def set_window(hwnd: int, exe: Path, icon: Path, title: str):
    """Name, Symbol und Startbefehl des Fensters: Sonst hieße es in der Taskleiste „Python“, und wer das laufende
    Programm anheftet, bekäme ein Symbol, das nur ein leeres Python startet."""
    if sys.platform != "win32" or not exe.is_file():
        return
    store = ctypes.c_void_p()
    get = ctypes.windll.shell32.SHGetPropertyStoreForWindow
    get.argtypes, get.restype = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p], ctypes.HRESULT
    get(hwnd, ctypes.byref(_STORE), ctypes.byref(store))
    table = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    put = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(table[6])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])
    try:
        # Reihenfolge wie von Windows verlangt: die Kennung (5) zuletzt
        for pid, text in ((2, f'"{exe}"'), (3, f"{icon},0"), (4, title), (5, app_id(exe))):
            put(store, ctypes.byref(_Key(_APP, pid)), ctypes.byref(_Value(31, text=text)))
    finally:
        release(store)


def attach(win, exe: Path, icon: Path, title: str):
    """Als „shown“-Ereignis eines pywebview-Fensters: im Faden des Fensters ausführen."""
    try:
        from System import Action
        form = win.native
        form.Invoke(Action(lambda: _safe(form, exe, icon, title)))
    except Exception as e:  # noqa: BLE001 – nur Aussehen
        print("Taskleisten-Angaben nicht gesetzt:", e)


def _safe(form, exe, icon, title):
    try:
        set_window(form.Handle.ToInt64(), exe, icon, title)
    except Exception as e:  # noqa: BLE001
        print("Taskleisten-Angaben nicht gesetzt:", e)
