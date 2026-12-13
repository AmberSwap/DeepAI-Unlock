"""Windows interface for the DeepAI Unlock launcher."""

import ctypes
import sys
import windows_ui
from tray import DesktopSession
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

from launcher import (ROOT, PROTOCOLS, split_scheme, DATA_DIR, DEFAULT_TARGET, session_status, check_proxy, parse_proxy,
                      read_config, save_proxy, start_launcher, stop_session, write_config)
import json
import psutil

import appearance as art
from appearance import BG, FIELD, EDGE as BORDER, INK as TEXT, BLUE as ACCENT
from tkinter import messagebox
import updates
import pool_ui

MUTED = "#bdc8df"
GREEN = "#50eac0"
AMBER = "#ffca88"
RED = "#ffabb0"


def load_font():
    add = ctypes.windll.gdi32.AddFontResourceExW
    add.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
    for style in ("Regular", "Bold"):
        if not add(str(ROOT / f"Manrope-{style}.ttf"), 0x10, None):
            return "Segoe UI"
    return "Manrope Unlock"


FONT = load_font()


class App:
    def __init__(self, window):
        self.window = window
        self.external = None
        self.session = None
        self.paused=False
        self.operation = None
        self.checking = False
        self.results = queue.Queue()
        self.status_pending = False
        self.status_due = 0

        window.title("DeepAI Unlock")
        window.iconbitmap(default=str(ROOT / "unlock.ico"))
        self.window_icons = [art.ImageTk.PhotoImage(art.Image.open(ROOT / "logo.png").convert("RGBA").resize((size, size))) for size in (16, 32, 48)]
        window.iconphoto(True, *self.window_icons)


        window.configure(bg=BG)
        self.resources = art.styles(window, FONT)
        self.icons = {key: art.glyph(key, 22) for key in
                      ("eye", "hidden", "paste", "copy", "restart", "start", "stop", "pulse", "windows")}
        self.updating = False
        self.downloading = False

        self.protocol = tk.StringVar(value="HTTP")
        self.proxy = tk.StringVar()
        try:
            self.set_proxy(read_config().get("pasted") or "")
        except (OSError, ValueError):
            pass


        self.saved_input = (self.proxy.get(), self.protocol.get())
        main = tk.Frame(window, bg=BG, padx=26, pady=16)
        window.grid_columnconfigure(0, weight=1)
        window.grid_rowconfigure(0, weight=1)
        main.grid(row=0, column=0)
        self.main = main
        header = tk.Frame(main, bg=BG)
        header.pack(fill="x", pady=(0, 14))
        self.logo = tk.PhotoImage(file=str(ROOT / "logo.png"))
        tk.Label(header, image=self.logo, bg=BG).pack(side="left", padx=(0, 14))
        self.label(header, "DeepAI Unlock", 24, "bold").pack(side="left")
        self.label(header,"v"+updates.VERSION,10,color=MUTED).pack(side="left",padx=8)
        self.update_button = ttk.Button(header, text="Проверить обновления", style="Link.TButton",
                                        command=self.manual_update, cursor="hand2")
        self.update_button.pack(side="right")
        ttk.Button(header,text="Пул прокси",style="Link.TButton",cursor="hand2",
                   command=self.open_pool).pack(side="right")
        self.panel = tk.Canvas(main, bg=BG, height=108, highlightthickness=0, width=1)
        self.panel.pack(fill="x")
        self.panel.bind("<Map>", self.draw_panel)

        self.bridge_status = self.label(main, "Проверяю мост…", 12)
        self.traffic = self.label(main, "Трафик не подтверждён", 12)
        self.address = ""
        self.copy = self.panel.create_image(230, 76, image=self.icons["copy"], state="hidden")
        self.panel.tag_bind(self.copy, "<Button-1>", self.copy_address)
        self.panel.tag_bind(self.copy, "<Enter>", lambda _: self.panel.configure(cursor="hand2"))
        self.panel.tag_bind(self.copy, "<Leave>", lambda _: self.panel.configure(cursor=""))
        self.label(main, "Протокол", 14, "bold").pack(anchor="w", pady=(13, 7))
        row = tk.Frame(main, bg=BORDER, padx=1, pady=1)
        row.pack(fill="x")
        self.choices = {}
        def paint(*args):
            for value, label in self.choices.items():
                label.configure(bg="#394f98" if self.protocol.get()==value else FIELD)
        for i, name in enumerate(PROTOCOLS):
            row.columnconfigure(i, weight=1, uniform="protocol")
            choice = tk.Label(row,text=name,font=(FONT,12,"bold"),padx=0,pady=8,bd=0,
                              relief="flat",fg=TEXT,bg=FIELD,highlightthickness=1,
                              highlightbackground=FIELD,highlightcolor=ACCENT,takefocus=True,cursor="hand2")
            self.choices[name]=choice
            for event in ("<Button-1>","<space>","<Return>"):
                choice.bind(event,lambda e,value=name:self.protocol.set(value))
            choice.grid(row=0,column=i,sticky="ew",padx=(int(i>0),0))
        self.protocol.trace_add("write",paint)
        paint()

        head = tk.Frame(main, bg=BG)
        head.pack(fill="x", pady=(13,7))
        self.label(head, "Адрес прокси", 14, "bold").pack(side="left")
        self.hint = self.label(head, "", 11, color=MUTED)
        self.hint.pack(side="right")
        self.update_hint()
        self.outline = tk.Frame(main, bg=BORDER, padx=1, pady=1)
        self.outline.pack(fill="x")
        field = tk.Frame(self.outline, bg=FIELD, padx=10, pady=5)
        field.pack(fill="x")
        self.entry = tk.Entry(field, relief="flat", borderwidth=0, highlightthickness=0,
                              bg=FIELD, fg=TEXT, insertbackground=TEXT, textvariable=self.proxy,
                              show="•", exportselection=False, font=("Consolas", 14))
        self.entry.bind("<FocusIn>", lambda _: self.outline.configure(bg=ACCENT))
        self.entry.bind("<FocusOut>", lambda _: self.outline.configure(bg=BORDER))
        self.entry.pack(side="left", fill="x", expand=True, padx=6)
        self.reveal = ttk.Button(field, image=self.icons["eye"], style="Input.TButton",
                                 command=self.toggle_mask, cursor="hand2")
        self.reveal.pack(side="left")
        tk.Frame(field, width=1, bg=BORDER, height=23).pack(side="left",padx=9)
        ttk.Button(field, text="  Вставить", image=self.icons["paste"], compound="left",
                   style="Input.TButton", command=self.paste, cursor="hand2").pack(side="right")

        actions = tk.Frame(main, bg=BG, height=max(78, int(window.winfo_fpixels("1i") * 0.72)))
        actions.pack(fill="x", pady=(8,14))
        actions.pack_propagate(False)
        self.save_button = ttk.Button(actions, text="Сохранить", command=self.save, style="Action.TButton",cursor="hand2")
        self.save_button.pack(side="right", padx=(12,0), pady=10)
        self.check_button = ttk.Button(actions, text="Проверить", command=self.check, style="Action.TButton",cursor="hand2")
        self.check_button.pack(side="right", padx=(12,12), pady=10)
        self.proxy_status = self.label(actions, "", 11, color=MUTED, wrap=405)
        self.proxy_status.pack(side="left", fill="x", expand=True)
        self.proxy_status.configure(anchor="w", text="Прокси сохранён" if self.proxy.get() else "Вставьте данные прокси")
        launch = tk.Frame(main, bg=BG)
        launch.pack(fill="x")
        self.launch_button = ttk.Button(launch, text="Запустить DeepAI", style="Primary.TButton",
                                        image=self.icons["start"], compound="left", cursor="hand2", command=self.launch)
        self.launch_button.pack(side="left", fill="x", expand=True)
        self.stop_button = ttk.Button(launch, text="  Остановить", style="Stop.TButton", width=16,
                                      image=self.icons["stop"], compound="left", command=self.stop, cursor="hand2")
        self.stop_button.pack(side="left", padx=(12,0))
        tk.Frame(main,bg="#313949",height=1).pack(fill="x",pady=(21,14))
        self.startup = tk.BooleanVar(value=False)
        self.sync_startup()
        footer = tk.Frame(main,bg=BG)
        footer.pack(fill="x")
        tk.Label(footer, image=self.icons["windows"],bg=BG).pack(side="left",padx=(4,14))
        switch = tk.Checkbutton(footer, variable=self.startup, command=self.toggle_startup, bg=BG,
                                image=self.resources[False], selectimage=self.resources[True],
                                indicatoron=False, relief="flat", offrelief="flat", borderwidth=0,
                                highlightbackground=BG,highlightcolor=ACCENT,activebackground=BG,
                                selectcolor=BG,cursor="hand2")
        switch.pack(side="right")
        self.label(footer,"Автозапуск в трее",13,"bold").pack(anchor="w")
        self.label(footer,"Через 10 секунд после входа в Windows",11,color=MUTED).pack(anchor="w")
        window.bind("<FocusIn>", lambda event: self.sync_startup() if event.widget == window else None)
        self.caption_result = windows_ui.style_caption(window)
        window.bind("<Map>",lambda e: window.after_idle(windows_ui.style_caption,window) if e.widget==window else None,add="+")
        window.update_idletasks()
        width = max(770, main.winfo_reqwidth()+36)
        height = main.winfo_reqheight()+4
        main.configure(width=width, height=height)
        main.pack_propagate(False)
        window.minsize(width, height)
        window.maxsize(width, height)
        window.resizable(False,False)
        window.update_idletasks()
        self.draw_panel()
        self.launch_button.state(["disabled"])
        self.stop_button.state(["disabled"])
        self.window.after(2000, self.manual_update, False)

        self.entry.bind("<<Paste>>", self.replace_clipboard)
        self.entry.bind("<<Copy>>", self.guard_hidden_selection)
        self.entry.bind("<<Cut>>", self.guard_hidden_selection)
        self.entry.bind("<Control-KeyPress>", self.edit_shortcut)
        self.entry.bind("<Return>", lambda event: self.check())
        self.protocol.trace_add("write", self.proxy_changed)
        self.proxy.trace_add("write", self.proxy_changed)
        window.after(50, self.read_results)
        window.after(50, self.refresh_session)

    def open_pool(self):
        pool_ui.edit(self,FONT)

    def manual_update(self, manual=True):
        if self.updating or (not manual and (not hasattr(self, "desktop") or os.getenv("DEEPAI_UNLOCK_DATA_DIR"))):
            return
        self.updating = True
        self.manual_check = manual
        if manual:
            self.update_button.configure(text="Проверяю…")
        self.in_background("update_check", updates.latest)

    def ready_to_update(self):
        if self.session or self.operation or self.checking:
            messagebox.showinfo("Обновление", "Завершите текущую операцию и остановите управляемый мост перед обновлением.", parent=self.window)
            return False
        if (self.proxy.get(), self.protocol.get()) != self.saved_input:
            return messagebox.askyesno("Обновление", "Сохранить изменённый прокси перед установкой?", parent=self.window) and self.save()
        return True

    def update_result(self, kind, result):
        self.updating = self.downloading = False
        self.update_button.configure(text="Проверить обновления")
        if kind.endswith("_error"):
            if self.manual_check or kind == "update_download_error":
                messagebox.showwarning("Обновление", result, parent=self.window)
            return
        if kind == "update_check":
            if not result:
                if self.manual_check:
                    messagebox.showinfo("Обновление", "Установлена актуальная версия.", parent=self.window)
                return
            self.update_button.configure(text="Обновить до " + result)
            if self.window.state() in ("withdrawn", "iconic"):
                try:
                    self.desktop.icon.notify("Откройте приложение и нажмите на версию.", "Доступно обновление " + result)
                except (OSError, NotImplementedError):
                    pass
                return
            note = "Настройки и прокси сохранятся."
            if not (Path(sys.executable).parent / "unins000.exe").exists():
                note += "\nУстановщик обновит или создаст установленную версию Windows. Переносная копия останется прежней."
            if messagebox.askyesno("DeepAI Unlock", f"Скачать и установить {result} с GitHub?\n{note}", parent=self.window) and self.ready_to_update():
                self.updating = self.downloading = True
                self.update_button.configure(text="Загрузка…")
                self.in_background("update_download", lambda: updates.download(result))
        elif kind == "update_download" and self.ready_to_update():
            path, tag, signature = result
            try:
                updates.verify(path, tag, signature)
                subprocess.Popen([str(path), "/SILENT", "/NORESTART", "/UPDATE=1"], cwd=path.parent)
            except (OSError, ValueError, updates.InvalidSignature):
                messagebox.showerror("Обновление", "Установка не запущена. Проверьте обновление повторно.", parent=self.window)
                return
            self.window.after_idle(self.window.destroy)


    def sync_startup(self):
        try:
            self.startup.set(windows_ui.startup_enabled())
        except OSError:
            self.proxy_status.configure(text="Не удалось проверить автозапуск.", fg=RED)

    def toggle_startup(self):
        try:
            windows_ui.change_startup(self.startup.get())
        except (RuntimeError, OSError) as exc:
            self.proxy_status.configure(text=str(exc), fg=RED)
        self.sync_startup()

    def draw_panel(self, event=None):
        width = self.panel.winfo_width()
        if width < 10:
            return
        if not hasattr(self, "background") or self.background.width() != width:
            self.background = art.status_card(width,108)
            self.panel.delete("bg")
            self.panel.create_image(0,0,image=self.background,anchor="nw",tags="bg")
            self.panel.tag_lower("bg")
        self.panel.delete("info")
        text = self.bridge_status.cget("text")
        title, _, self.address = text.partition(" · ")
        color = self.bridge_status.cget("fg")
        self.panel.create_oval(19,21,45,47,fill="#28364a",outline="",tags="info")
        self.panel.create_oval(26,28,38,40,fill=color,outline="",tags="info")
        self.panel.create_text(55,34,text=title,fill=TEXT,font=(FONT,16,"bold"),anchor="w",tags="info",
                               width=width-350 if self.address else width-75)
        if self.address:
            self.panel.create_text(width-58,34,text=self.address,fill=MUTED,font=(FONT,12),
                                   anchor="e",tags="info")
        self.panel.coords(self.copy,width-31,34)
        self.panel.itemconfigure(self.copy,state="normal" if self.address else "hidden")
        self.panel.create_image(32,76,image=self.icons["pulse"],tags="info")
        self.panel.create_text(55,76,text=self.traffic.cget("text"),anchor="w",
                               font=(FONT,12),fill=self.traffic.cget("fg"),tags="info")

    def copy_address(self, event):
        if self.address:
            self.window.clipboard_clear()
            self.window.clipboard_append(self.address)
            self.proxy_status.configure(text="Адрес моста скопирован",fg=GREEN)

    def label(self, parent, text, size, weight="normal", bg=BG, color=TEXT, wrap=0):
        return tk.Label(parent, text=text, font=(FONT, size, weight), bg=bg, fg=color,
                        justify="left", wraplength=wrap)

    def toggle_mask(self):
        hidden = bool(self.entry.cget("show"))
        self.entry.configure(show="" if hidden else "•", font=(FONT,13) if hidden else ("Consolas",14))
        self.reveal.configure(image=self.icons["hidden" if hidden else "eye"])

    def edit_shortcut(self, event):
        # Windows virtual-key codes stay the same when the layout changes.
        if event.state & (0x0008 | 0x20000 | 0x0001):  # Leave Alt/AltGr/Shift alone.
            return None
        actions = {0x41: "all", 0x43: "copy", 0x56: "paste", 0x58: "cut"}
        keysyms = {
            "a": "all", "c": "copy", "v": "paste", "x": "cut",
            "cyrillic_ef": "all", "cyrillic_es": "copy",
            "cyrillic_em": "paste", "cyrillic_che": "cut",
        }
        action = actions.get(event.keycode) or keysyms.get(event.keysym.lower())
        if action == "all":
            self.entry.selection_range(0, "end")
            self.entry.icursor("end")
        elif action == "paste":
            return self.replace_clipboard(event)
        elif action in {"copy", "cut"}:
            self.entry.event_generate("<<Copy>>" if action == "copy" else "<<Cut>>")
        else:
            return None
        return "break"

    def guard_hidden_selection(self, event):
        # Keep masked credentials out of the system clipboard.
        if self.entry.cget("show"):
            return "break"
        return None

    def replace_clipboard(self, event):
        self.paste()
        return "break"

    def update_hint(self):
        protocol = self.protocol.get()
        hint = "хост:порт:логин" if protocol.startswith("SOCKS4") else "хост:порт:логин:пароль"
        if protocol.startswith("SOCKS"):
            hint += "   •   DNS через прокси" if protocol.endswith(("a", "h")) else "   •   Локальный DNS"
        self.hint.configure(text="протокол · логин · пароль · хост · порт" if not protocol.startswith("SOCKS4") else hint)

    def set_proxy(self, value):
        name, address = split_scheme(value, self.protocol.get())
        self.protocol.set(name)
        self.proxy.set(address)

    def paste(self):
        try:
            value = self.window.clipboard_get().strip()
            if not value:
                raise tk.TclError
            self.set_proxy(value)
        except ValueError as error:
            self.proxy_status.configure(text=str(error), fg=RED)
            return
        except tk.TclError:
            self.proxy_status.configure(text="В буфере обмена нет текста.", fg=AMBER)
            return
        self.entry.focus_set()
        self.entry.icursor("end")

    def proxy_changed(self, *_):
        if "://" in self.proxy.get() or self.proxy.get().count(":") == 4 or "\t" in self.proxy.get():
            try:
                self.set_proxy(self.proxy.get())
            except ValueError as error:
                self.proxy_status.configure(text=str(error), fg=RED)
                return
        self.update_hint()
        self.proxy_status.configure(text="Данные изменились. Сохраните их или запустите DeepAI.",
                                    fg=MUTED)

    def save(self):
        try:
            protocol, address = split_scheme(self.proxy.get(), self.protocol.get())
            proxy = parse_proxy(address, protocol)
            save_proxy(proxy, protocol)
            self.saved_input = (self.proxy.get(), self.protocol.get())
        except ValueError as error:
            message = str(error) if not isinstance(error, json.JSONDecodeError) else "Файл настроек повреждён."
            self.proxy_status.configure(text=message, fg=RED)
            return False
        except OSError:
            self.proxy_status.configure(text="Не удалось сохранить настройки.", fg=RED)
            return False

        self.saved_notice()
        return True

    def saved_notice(self):
        if self.external:
            message = "Сохранено. Внешний мост использует свои настройки."
        elif self.session:
            message = "Сохранено для новых соединений."
        else:
            message = "Прокси сохранён."
        self.proxy_status.configure(text=message, fg=AMBER if self.external else GREEN)

    def check(self):
        if self.checking:
            return
        raw = (self.proxy.get(), self.protocol.get())
        try:
            protocol, address = split_scheme(*raw)
            proxy = parse_proxy(address, protocol)
        except ValueError as error:
            self.proxy_status.configure(text=str(error), fg=RED)
            return
        self.checking = True
        self.check_button.state(["disabled"])
        self.proxy_status.configure(text="Проверяю соединение с api2.deepai.org…", fg=MUTED)
        self.in_background("check", lambda: (raw, check_proxy(proxy, protocol)))

    def in_background(self, kind, work):
        def run():
            try:
                self.results.put((kind, work()))
            except RuntimeError as error:
                self.results.put((kind + "_error", str(error)))
            except (OSError, ValueError, subprocess.SubprocessError, psutil.Error, TypeError):
                self.results.put((kind + "_error", "Операция не завершилась. Попробуйте ещё раз."))
        threading.Thread(target=run, daemon=True).start()

    def refresh_session(self):
        if not self.operation and not self.status_pending:
            self.status_pending = True
            self.in_background("status", session_status)
        self.window.after(2500, self.refresh_session)

    def read_results(self):
        while not self.results.empty():
            kind, result = self.results.get_nowait()
            if kind.startswith("update"):
                self.update_result(kind, result)
            elif kind.startswith("check"):
                self.checking = False
                self.check_button.state(["!disabled"])
                if kind == "check":
                    raw, (message, ok) = result
                    color = GREEN if ok else RED
                    if raw != (self.proxy.get(), self.protocol.get()):
                        continue
                else:
                    message, color = result, RED
                self.proxy_status.configure(text=message, fg=color)
            elif kind.startswith("status"):
                self.status_pending = False
                if not self.operation:
                    if kind == "status":
                        self.show_session(*result)
                    else:
                        self.bridge_status.configure(text=result, fg=RED)
            else:
                self.operation = None
                self.save_button.state(["!disabled"])
                if kind.endswith("_error"):
                    self.bridge_status.configure(text=result, fg=RED)
                    self.status_due = time.monotonic() + 6

                else:
                    self.show_session(result)
                    if result and self.proxy.get() == self.launch_input:
                        self.proxy_status.configure(text="DeepAI Code запущен с сохранённым прокси.", fg=GREEN)
        state = (self.bridge_status.cget("text"), self.traffic.cget("text"), self.bridge_status.cget("fg"))
        if getattr(self, "displayed", None) != state:
            self.displayed = state
            self.draw_panel()
        self.window.after(90, self.read_results)

    def show_session(self, session, external=None, verified=False):
        self.external = external
        self.session=session
        self.paused=False
        self.stop_button.state(["disabled"])
        self.launch_button.state(["disabled"])
        self.stop_button.configure(text="  Остановить")
        self.launch_button.configure(text="  Запустить DeepAI",image=self.icons["start"])
        if external:
            title=f"Внешний мост · 127.0.0.1:{external}"
            note="Управление и статистика доступны в исходном лаунчере"
        elif not session:
            title="Проксирование выключено"
            note="Для подключения запустите DeepAI"
            self.launch_button.state(["!disabled"])
        else:
            title=f"Мост работает · 127.0.0.1:{session[0]}"
            note="Управление недоступно · проверьте версию моста"
            self.launch_button.configure(text="  Следующий прокси",image=self.icons["restart"])
            try:
                state=json.loads((DATA_DIR/"pool-state.json").read_text("utf8"))
                if state["pid"]==session[1].pid and "ack" in state:
                    self.paused=state["paused"]
                    self.stop_button.state(["!disabled"])
                    if self.paused:
                        title=f"На паузе · 127.0.0.1:{session[0]}"
                        self.stop_button.configure(text="  Включить")
                    elif state["count"]>1:
                        self.launch_button.state(["!disabled"])
                    last=time.strftime("%H:%M:%S",time.localtime(state["last"]/1000)) if state["last"] else "нет данных"
                    note=f'Прокси {state["index"]+1}/{state["count"]}   ·   ↑ {state["sent"]/1024:.1f} КБ   ↓ {state["received"]/1024:.1f} КБ   ·   Приём {last}'
                    if state["index"] in state["failed"]:
                        note=f'Прокси {state["index"]+1} · ошибка соединения {state["error"]}'
            except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError):
                pass
        self.traffic.configure(text=note,fg=GREEN if verified and not self.paused else MUTED)
        if time.monotonic()>=self.status_due:
            self.bridge_status.configure(text=title,fg=AMBER if external or self.paused else GREEN if session else MUTED)

    def send_control(self,action):
        if self.operation or not self.session: return
        session=self.session
        def request():
            ident=str(time.time_ns())
            path=DATA_DIR/"control.json"
            tmp=path.with_name(f"control-{ident}.tmp")
            tmp.write_text(json.dumps(dict(id=ident,pid=session[1].pid,time=int(time.time()*1000),action=action)),"utf8")
            tmp.replace(path)
            for _ in range(40):
                time.sleep(.06)
                try:
                    state=json.loads((DATA_DIR/"pool-state.json").read_text("utf8"))
                    if state.get("pid")==session[1].pid and state.get("ack")==ident:
                        return session
                except (ValueError,OSError): pass
            raise RuntimeError("Мост не подтвердил команду")
        self.launch_input=None
        self.start_operation("Применяю…",request)

    def launch(self):
        if self.session: return self.send_control("next")
        if self.downloading or self.operation or not self.save():
            return
        try:
            config = read_config()
            target = Path(config.get("target") or DEFAULT_TARGET).expanduser()
            if not target.is_file():
                chosen = filedialog.askopenfilename(
                    parent=self.window, title="Выберите DeepAI Code.exe",
                    filetypes=[("Приложения Windows", "*.exe")],
                )
                if not chosen:
                    self.bridge_status.configure(text="Для запуска укажите DeepAI Code.exe.", fg=AMBER)
                    self.status_due = time.monotonic() + 6
                    return
                config["target"] = chosen
                write_config(config)
        except (OSError, ValueError):
            self.bridge_status.configure(text="Не удалось сохранить путь к DeepAI Code.", fg=RED)
            self.status_due = time.monotonic() + 6
            return
        self.launch_input = self.proxy.get()
        previous = self.session
        self.start_operation("Перезапускаю DeepAI…" if previous else "Запускаю DeepAI…",
                             lambda: start_launcher(previous))

    def stop(self):
        if self.operation or not self.session:
            return
        self.send_control("resume" if self.paused else "pause")

    def start_operation(self, message, work):
        self.operation = True
        self.save_button.state(["disabled"])
        self.status_due = 0
        self.launch_button.state(["disabled"])
        self.stop_button.state(["disabled"])
        self.bridge_status.configure(text=message, fg=MUTED)
        self.in_background("control", work)


def main():
    startup = "--startup" in sys.argv
    if startup:
        time.sleep(windows_ui.STARTUP_DELAY)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AmberSwap.DeepAIUnlock")
    desktop = DesktopSession()
    try:
        if desktop.existing:
            if not startup:
                desktop.request_open()
            return
        window = tk.Tk()
        window.withdraw()
        app = App(window)
        app.desktop = desktop
        desktop.attach(window, app)
        windows_ui.style_caption(window)
        if not startup:
            window.deiconify()
        try:
            window.mainloop()
        finally:
            desktop.icon.stop()
    finally:
        desktop.close()


if __name__ == "__main__":
    main()
