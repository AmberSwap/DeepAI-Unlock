"""Windows integration for the launcher, scoped to the current user."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import sys
import winreg

NAME = "DeepAI Unlock"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
STARTUP_DELAY = 10
COMMAND = subprocess.list2cmdline([sys.executable, "--startup"] if getattr(sys, "frozen", False)
                                  else [str(Path(sys.executable).with_name("pythonw.exe")),
                                        str(Path(__file__).with_name("deepai-unlock-gui.py")), "--startup"])


def read_value(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, NAME)[0]
    except FileNotFoundError:
        return None


def owns_startup(value):
    if value == COMMAND:
        return True
    if not isinstance(value, str) or not value.startswith('"') or not value.endswith('" --startup'):
        return False
    candidate = Path(value[1:-11]).resolve()
    if candidate.name.lower() != 'deepai unlock.exe':
        return False
    current = Path(sys.executable).resolve()
    if not getattr(sys, 'frozen', False):
        return False
    root = current.parent.parent.parent if current.parent.parent.name.lower() == 'versions' else current.parent
    return candidate.parent == root or (candidate.parent.parent.name.lower() == 'versions' and candidate.parent.parent.parent == root)


def startup_enabled():
    approval = read_value(APPROVED)
    disabled = isinstance(approval, bytes) and approval[:1] in (b'\x03', b'\x07')
    return owns_startup(read_value(RUN)) and not disabled


def change_startup(enabled):
    current = read_value(RUN)
    if current is not None and not owns_startup(current):
        raise RuntimeError("Эта запись автозапуска принадлежит другой установке.")
    if enabled:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, COMMAND)
        if not startup_enabled():
            raise RuntimeError("Включите DeepAI Unlock в разделе «Автозагрузка» Windows.")
    elif owns_startup(current):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, NAME)


def style_caption(window):
    class HighContrast(ctypes.Structure):
        _fields_ = [('size', wintypes.UINT), ('flags', wintypes.DWORD), ('scheme', wintypes.LPWSTR)]

    user = ctypes.windll.user32
    contrast = HighContrast()
    contrast.size = ctypes.sizeof(contrast)
    if not user.SystemParametersInfoW(0x42, contrast.size, ctypes.byref(contrast), 0) or contrast.flags & 1:
        return {}
    window.update_idletasks()
    user.GetAncestor.restype = wintypes.HWND
    hwnd = user.GetAncestor(wintypes.HWND(window.winfo_id()), 2)
    if not hwnd or not user.IsWindow(wintypes.HWND(hwnd)):
        return {}
    build = sys.getwindowsversion().build
    attrs = {35: 0x342218, 36: 0xFCF3EE} if build >= 22000 else {20 if build >= 18985 else 19: 1}
    results = {}
    for attr, value in attrs.items():
        color = wintypes.DWORD(value)
        hr = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), attr, ctypes.byref(color), ctypes.sizeof(color))
        results[attr] = hr
        if hr:
            break
    return results

