"""Windows tray callbacks run outside Tk. Dispatch all window changes on the Tk thread."""
import ctypes
from ctypes import wintypes
import hashlib
import os
import queue
import threading
import time

from PIL import Image
import pystray
import tray_popup

from launcher import DATA_DIR, ROOT


class DesktopSession:
    def __init__(self):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateEventW.restype = wintypes.HANDLE
        for function in (kernel.SetEvent, kernel.CloseHandle):
            function.argtypes = [wintypes.HANDLE]
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.kernel = kernel
        namespace = hashlib.sha256(os.fsencode(DATA_DIR)).hexdigest()[:16]
        self.event = kernel.CreateEventW(None, False, False, rf"Local\DeepAIUnlock.Show.{namespace}")
        if not self.event:
            raise ctypes.WinError(ctypes.get_last_error())
        self.existing = ctypes.get_last_error() == 183
        self.actions = queue.SimpleQueue()

    def request_open(self):
        self.kernel.SetEvent(self.event)

    def close(self):
        self.kernel.CloseHandle(self.event)

    def attach(self, window, app):
        self.app = app
        self.snapshot = None
        self.update_snapshot()
        self.window = window
        self.icon = tray_popup.TrayIcon("DeepAIUnlock", Image.open(ROOT / "unlock.ico"), "DeepAI Unlock",
            pystray.Menu(
                pystray.MenuItem("Открыть DeepAI Unlock", lambda: self.actions.put("open"), default=True),
                pystray.MenuItem(lambda item: self.snapshot[0], None, enabled=False),
                pystray.MenuItem(lambda item: self.snapshot[1], None, enabled=False),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Выбрать прокси…", lambda: self.actions.put("pool")),
                pystray.MenuItem("Проверить прокси", lambda: self.actions.put("check"),
                                 enabled=lambda item: self.snapshot[4]),
                pystray.MenuItem(lambda item: self.snapshot[2], lambda: self.actions.put("launch"),
                                 enabled=lambda item: self.snapshot[3]),
                pystray.MenuItem(lambda item:self.snapshot[7], lambda: self.actions.put("stop"),
                                 enabled=lambda item: self.snapshot[5]),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Запускать при входе в Windows", lambda: self.actions.put("startup"),
                                 checked=lambda item: self.snapshot[6]),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Проверить обновления", lambda: self.actions.put("update")),
                pystray.MenuItem("Выйти из лаунчера", lambda: self.actions.put("quit")),
            ))
        self.icon.actions = self.actions
        self.worker = threading.Thread(target=self.icon.run, daemon=True)
        self.worker.start()
        self.deadline = time.monotonic() + 5
        window.protocol("WM_DELETE_WINDOW", self.hide)
        window.after(100, self.poll)

    def hide(self):
        if self.icon.visible and self.worker.is_alive():
            self.window.withdraw()
        else:
            self.window.iconify()

    def show(self):
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()

    def update_snapshot(self):
        app = self.app
        current = (app.bridge_status.cget("text"), app.traffic.cget("text"),
                   app.launch_button.cget("text"), not app.launch_button.instate(["disabled"]),
                   not app.checking, not app.stop_button.instate(["disabled"]), app.startup.get(),app.stop_button.cget("text").strip())
        if self.snapshot != current:
            self.snapshot = current
            if hasattr(self, "icon") and self.icon.visible:
                self.icon.update_menu()

    def control(self, action):
        from tkinter import messagebox
        app = self.app
        if action == "pool":
            self.show()
            app.open_pool()
        elif action == "update":
            self.show()
            app.manual_update()
        elif action == "startup":
            app.startup.set(not app.startup.get())
            app.toggle_startup()
        elif action == "check":
            self.show()
            app.check()
        elif action in ("launch", "stop"):
            button = app.launch_button if action == "launch" else app.stop_button
            if button.instate(["disabled"]):
                return
            if action == "launch" and not app.proxy.get():
                self.show()
                app.entry.focus_set()
                return
            button.invoke()
        else:
            self.show()

    def poll(self):
        self.update_snapshot()
        if self.kernel.WaitForSingleObject(self.event, 0) == 0:
            self.show()
        while not self.actions.empty():
            action = self.actions.get()
            if isinstance(action, tuple):
                tray_popup.popup(self,*action[1:])
                continue
            if action == "quit":
                if self.app.operation or getattr(self.app, "downloading", False):
                    self.show()
                    continue
                self.window.destroy()
                return
            self.control(action)
        if self.window.state() == "withdrawn" and time.monotonic() > self.deadline:
            if not self.worker.is_alive() or not self.icon.visible:
                self.show()
        self.window.after(85, self.poll)

