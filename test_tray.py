import runpy
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

import launcher
import tray


class TrayTest(unittest.TestCase):
    def test_tray(self):
        self.enterContext(patch.object(tray, "DATA_DIR", Path("test-tray-only").resolve()))
        self.enterContext(patch.object(launcher, "read_config", return_value={}))
        self.enterContext(patch.object(launcher, "session_status", return_value=(None, 20810, False)))
        app_class = runpy.run_path(str(Path(__file__).with_name("deepai-unlock-gui.py")))["App"]
        desktop = tray.DesktopSession()
        self.addCleanup(desktop.close)
        window = tk.Tk()
        app = app_class(window)
        desktop.attach(window, app)
        self.addCleanup(desktop.icon.stop)

        def wait_for(predicate):
            limit = time.monotonic() + 20
            while not predicate() and time.monotonic() < limit:
                window.update()
                time.sleep(0.02)
            self.assertTrue(predicate(), (desktop.icon.visible, desktop.snapshot, desktop.worker.is_alive()))

        wait_for(lambda: desktop.icon.visible and '20810' in desktop.snapshot[0])
        self.assertFalse(desktop.snapshot[3])
        self.assertFalse(desktop.snapshot[5])
        self.assertTrue(desktop.icon._menu_handle)
        window.tk.call(window.protocol("WM_DELETE_WINDOW"))
        self.assertEqual(window.state(), "withdrawn")
        other = tray.DesktopSession()
        self.assertTrue(other.existing)
        other.request_open()
        other.close()
        wait_for(lambda: window.state() == "normal")
        desktop.hide()
        desktop.icon()
        wait_for(lambda: window.state() == "normal")
        with patch.object(app, "check") as check:
            next(item for item in desktop.icon.menu.items if item.text == "Проверить прокси")(desktop.icon)
            wait_for(lambda: check.called)
        with patch.object(app, "toggle_startup") as toggle:
            next(item for item in desktop.icon.menu.items if item.text.startswith("Запускать"))(desktop.icon)
            wait_for(lambda: toggle.called)
        desktop.hide()
        with patch.object(app, "open_pool") as pool:
            next(item for item in desktop.icon.menu.items if item.text.startswith("Выбрать прокси"))(desktop.icon)
            wait_for(lambda: pool.called)
        for timer in window.tk.call("after", "info"):
            window.after_cancel(timer)
        desktop.icon.menu.items[-1](desktop.icon)
        desktop.poll()

