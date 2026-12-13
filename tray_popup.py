"""Dark Windows notification-area popup. Only enqueue from the icon thread."""
import ctypes
from ctypes import wintypes
import tkinter as tk
import pystray

class TrayIcon(pystray.Icon):
    def _on_notify(self, wparam, lparam):
        if lparam == 0x0205 and hasattr(self, "actions"):  # WM_RBUTTONUP
            point = wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
            self.actions.put(("popup", point.x, point.y))
            return 0
        return super()._on_notify(wparam, lparam)


class Monitor(ctypes.Structure):
    _fields_ = [('size',wintypes.DWORD),('screen',wintypes.RECT),('work',wintypes.RECT),('flags',wintypes.DWORD)]


def popup(desktop,x,y):
    previous = getattr(desktop,"popup",None)
    if previous and previous.winfo_exists():
        previous.destroy()
    bg="#192131"
    win=desktop.popup=tk.Toplevel(desktop.window,bg="#394762",padx=1,pady=1)
    win.withdraw()
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    body=tk.Frame(win,bg=bg,padx=7,pady=7)
    body.pack(fill="both",expand=True)
    enabled=[]
    chosen=[-1]
    def highlight(i):
        if chosen[0]>=0: enabled[chosen[0]][0].configure(bg=bg)
        chosen[0]=i%len(enabled)
        enabled[chosen[0]][0].configure(bg="#304569")
    def select(i):
        if i<0: return
        win.destroy()
        enabled[i][1](desktop.icon)
    for n,item in enumerate(desktop.icon.menu.items):
        if item is pystray.Menu.SEPARATOR:
            tk.Frame(body,bg="#354158",height=1).pack(fill="x",pady=5)
            continue
        ready=item.enabled
        prefix="✓   " if item.checked else ""
        row=tk.Label(body,text=prefix+item.text.strip(),bg=bg,anchor="w",padx=13,pady=5,
            fg="#a6c2ff" if n==0 else "#edf3ff" if ready else "#9cacc6",
            font=("Manrope Unlock",11,"bold" if n==0 else "normal"),cursor="hand2" if ready else "")
        row.pack(fill="x")
        if ready:
            i=len(enabled)
            enabled.append((row,item))
            row.bind("<Enter>",lambda e,i=i: highlight(i))
            row.bind("<ButtonRelease-1>",lambda e,i=i: select(i))
    win.bind("<Down>",lambda e:highlight(chosen[0]+1))
    win.bind("<Up>",lambda e:highlight(chosen[0]-1 if chosen[0]>=0 else -1))
    win.bind("<Return>",lambda e:select(chosen[0]))
    win.bind("<Escape>",lambda e:win.destroy())
    win.bind("<FocusOut>",lambda e:win.destroy() if e.widget==win else None)
    win.update_idletasks()
    width,height=win.winfo_reqwidth(),win.winfo_reqheight()
    user=ctypes.windll.user32
    user.MonitorFromPoint.restype=wintypes.HANDLE
    monitor=user.MonitorFromPoint(wintypes.POINT(x,y),2)
    info=Monitor()
    info.size=ctypes.sizeof(info)
    user.GetMonitorInfoW(wintypes.HANDLE(monitor),ctypes.byref(info))
    area=info.work
    left=max(area.left,min(x-width,area.right-width))
    top=max(area.top,min(y-height,area.bottom-height))
    win.geometry(f"+{left}+{top}")
    win.deiconify()
    win.lift()
    win.focus_force()
