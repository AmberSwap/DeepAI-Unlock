import os
import runpy
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace
import json

import launcher
import windows_ui as win


class WindowsTests(unittest.TestCase):
    def test_registration(self):
        registry = {}
        with patch.object(win, 'read_value', side_effect=registry.get), \
             patch.object(win.winreg, 'CreateKeyEx'), patch.object(win.winreg, 'OpenKey'), \
             patch.object(win.winreg, 'SetValueEx', side_effect=lambda *a: registry.update({win.RUN: a[-1]})), \
             patch.object(win.winreg, 'DeleteValue', side_effect=lambda *a: registry.pop(win.RUN)):
            self.assertFalse(win.startup_enabled())
            win.change_startup(True)
            self.assertTrue(win.startup_enabled())
            self.assertTrue(registry[win.RUN].endswith(' --startup'))
            registry[win.APPROVED] = b'\x03'
            self.assertFalse(win.startup_enabled())
            win.change_startup(False)
            self.assertNotIn(win.RUN, registry)
            registry[win.RUN] = "other"
            with self.assertRaises(RuntimeError):
                win.change_startup(False)
            self.assertEqual(registry[win.RUN], "other")

    def test_startup_version_migration(self):
        root = Path('C:/Apps/DeepAI Unlock')
        with patch.object(win.sys, 'frozen', True, create=True), patch.object(win.sys, 'executable', str(root/'versions/1.4.2/DeepAI Unlock.exe')):
            self.assertTrue(win.owns_startup('"' + str(root/'versions/1.4.1/DeepAI Unlock.exe') + '" --startup'))
            self.assertTrue(win.owns_startup('"' + str(root/'DeepAI Unlock.exe') + '" --startup'))
            self.assertFalse(win.owns_startup('"C:/Other/DeepAI Unlock.exe" --startup'))
            self.assertFalse(win.owns_startup('"' + str(root/'versions/1.4.1/DeepAI Unlock.exe') + '" --startup --other'))

    def test_traffic(self):
        proc = Mock(pid=2400)
        child = Mock()
        proc.children.return_value = [child]
        proc.create_time.return_value = time.time() - 90
        child.name.return_value = "DeepAI Code.exe"
        child.children.return_value = []
        child.net_connections.return_value = [SimpleNamespace(status="ESTABLISHED",
            raddr=("127.0.0.1", 20810), laddr=SimpleNamespace(port=10500))]
        with patch.object(launcher, 'DATA_DIR') as data:
            for age, port, expected in [(0, 10500, True), (35, 10500, False), (0, 10501, False)]:
                data.__truediv__.return_value.read_text.return_value = json.dumps(
                    dict(time=(time.time()-age)*1000, pid=2400, clients=[port]))
                self.assertEqual(launcher.recent_traffic((20810, proc)), expected)

    def test_window(self):
        app_class = runpy.run_path(str(Path(__file__).with_name('deepai-unlock-gui.py')))['App']
        for scale in [96, 144]:
            root = tk.Tk()
            root.geometry("+30+30")
            root.tk.call('tk', 'scaling', scale / 72)
            with patch.object(launcher, 'CONFIG', Path('dummy-unused.test')), patch.object(win,'startup_enabled',return_value=False):
                app = app_class(root)
                print(scale, app.caption_result, root.winfo_reqwidth(), root.winfo_reqheight())
                root.update()
                artwork = app.background
                width = app.panel.winfo_width()
                for size in (1100, 1300, 900, 1180, 980):
                    root.geometry(f"{size}x900")
                    root.update()
                    self.assertIs(app.background, artwork)
                    self.assertEqual(app.panel.winfo_width(), width)
                    self.assertLessEqual(abs(2*app.main.winfo_x()+app.main.winfo_width()-root.winfo_width()),1)
                app.show_session(None, 20810)
                for button in app.launch_button, app.stop_button:
                    self.assertTrue(button.instate(['disabled']))
                root.clipboard_get = lambda: "proxy.test:8080"
                events = []
                for action in ['Copy', 'Cut']:
                    app.entry.bind('<<'+action+'>>', lambda e, name=action: events.append(name) or 'break', add='+')
                for codes in [('a','c','v','x'), ('Cyrillic_ef','Cyrillic_es','Cyrillic_em','Cyrillic_che')]:
                    for hidden in [True, False]:
                        events.clear()
                        app.entry.configure(show='•' if hidden else '')
                        for index in (2, 0, 1, 3):
                            event = SimpleNamespace(state=4, keycode=ord("ACVX"[index]), keysym=codes[index])
                            self.assertEqual(app.edit_shortcut(event), 'break')
                        self.assertEqual(app.proxy.get(), "proxy.test:8080")
                        self.assertTrue(app.entry.selection_present())
                        self.assertEqual(events, [] if hidden else ['Copy','Cut'])
            for timer in root.tk.call("after", "info"):
                root.after_cancel(timer)
            root.destroy()

