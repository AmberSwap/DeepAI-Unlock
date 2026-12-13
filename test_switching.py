import runpy
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import ImageGrab
import launcher


class Switching(unittest.TestCase):
    @patch.object(launcher,'session_status',return_value=(None,None,False))
    @patch.object(launcher,'read_config',return_value={})
    def test_restore(self,*_):
        w=tk.Tk()
        self.addCleanup(w.destroy)
        a=runpy.run_path(str(Path(__file__).with_name('deepai-unlock-gui.py')))['App'](w)
        w.update()
        size=(w.winfo_width(),w.winfo_height())
        artwork=a.background
        for i in range(60):
            a.protocol.set(launcher.PROTOCOLS[i%6])
            if i%3==0:
                w.withdraw()
                w.update()
                w.deiconify()
            w.update()
            self.assertEqual(size,(w.winfo_width(),w.winfo_height()))
            self.assertIs(artwork,a.background)
            frame=ImageGrab.grab(window=w.winfo_id()).convert("RGB")
            self.assertEqual(size,frame.size)
            self.assertLess(frame.getcolors(1000000) and sum(n for n,c in frame.getcolors(1000000) if c==(0,0,0)),size[0]*size[1]*.01)
        for timer in w.tk.call("after","info"):
            w.after_cancel(timer)
