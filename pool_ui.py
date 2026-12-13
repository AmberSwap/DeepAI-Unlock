"""Dark editor for the ordered proxy pool, built from plain Tk widgets."""
import json
import re
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk

try:
    import windows_ui
except ImportError:  # Headless previews and tests.
    windows_ui = None
from launcher import (DATA_DIR, PROTOCOLS, format_proxy, parse_proxy, read_config,
                      split_scheme, write_config)
from appearance import BG, BLUE, EDGE, FIELD, INK

LIMIT = 8
MUTED = "#bdc8df"
GREEN = "#50eac0"
AMBER = "#ffca88"
RED = "#ffabb0"
SELECT = "#293549"
ROW = "#151b2a"
ROW_HOVER = "#1d2537"
HERO = "#26345a"
COLUMNS = ("№", "Протокол", "Название", "Адрес", "Состояние", "Метка")
WIDTHS = (40, 92, 180, 210, 116, 150)
ROW_HEIGHT = 30
HEAD_HEIGHT = 28
KEYCODE = {0x41: "all", 0x43: "copy", 0x56: "paste", 0x56 | 0: "paste", 0x58: "cut", 0x2E: "delete",
           0x71: "name", 0x24: "top", 0x23: "bottom"}
KEYSYM = {"a": "all", "c": "copy", "v": "paste", "x": "cut", "delete": "delete", "f2": "name",
          "home": "top", "end": "bottom", "prior": "pageup", "next": "pagedown",
          "up": "up", "down": "down",
          "cyrillic_ef": "all", "cyrillic_es": "copy", "cyrillic_em": "paste", "cyrillic_che": "cut"}


def _short(text, size=44):
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text if len(text) <= size else text[:size - 1] + "…"


def _label(value):
    """Host and port only: credentials never reach the interface."""
    try:
        proxy = parse_proxy(value)
        text = f"{proxy[0]}:{proxy[1]}"
    except ValueError:
        text = "скрыто"
    return _short(text, 30)


def _canonical(line, fallback):
    protocol, address = split_scheme(line, fallback)
    return format_proxy(parse_proxy(address, protocol), protocol)


def _reason(error, line):
    return "Проверьте протокол и формат адреса."


def import_rows(text, parse, existing=(), limit=LIMIT):
    """Return accepted canonical rows and (line number, reason) for rejected ones."""
    seen = {value for value in existing if value}
    rows, errors = [], []
    for number, raw in enumerate(str(text).splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            value = parse(line)
        except ValueError as error:
            errors.append((number, _reason(error, line)))
            continue
        except Exception:  # A broken parser must not leak the entry either.
            errors.append((number, "Не удалось разобрать строку."))
            continue
        if value in seen:
            continue
        seen.add(value)
        if len(rows) >= limit:
            errors.append((number, f"Сверх лимита в {limit} адресов."))
            continue
        rows.append(value)
    return rows, errors


def _load_state(stored):
    status, state = {}, None
    if not any(stored):
        return status, state
    try:
        state = json.loads((DATA_DIR / "pool-state.json").read_text("utf8"))
        if state["count"] != len(stored):
            return status, None
        failed = set(state.get("failed", []))
        for index, value in enumerate(stored):
            status[value] = "Недоступен" if index in failed else ("Активен" if index == state["index"] else "Резерв")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}, None
    return status, state


def _on_escape(widget, handler):
    # The Tk class binding for Escape lives on toplevels, not on entry or button widgets.
    widget.bind("<KeyPress-Escape>", lambda event: handler(event))


def _prepare(app):
    config = read_config()
    if not isinstance(config, dict):
        raise ValueError("config")
    reserves, names = config.get("reserves", []), config.get("poolNames", [])
    saved = config.get("pasted", "")
    if not (isinstance(saved, str) and isinstance(reserves, list) and isinstance(names, list)
            and all(isinstance(v, str) for v in reserves) and all(isinstance(v, str) for v in names)):
        raise ValueError("settings")
    try:
        address, protocol = app.proxy.get().strip(), app.protocol.get()
    except (AttributeError, tk.TclError):
        address, protocol = "", "HTTP"
    if protocol not in PROTOCOLS:
        protocol = "HTTP"
    primary = _canonical(address,protocol) if address else saved
    items = list(dict.fromkeys(([primary] if primary else []) + reserves))
    status, state = _load_state([saved] + reserves)
    if not app.session or not state or state.get("pid")!=app.session[1].pid:
        status={}
    labels = dict(zip([saved] + reserves, names))
    names = {value: " ".join(labels.get(value, "").split())[:24] for value in items}
    names = {value: label for value, label in names.items() if label}
    default = next((name for name in [protocol] + [split_scheme(v, "HTTP")[0] for v in items]
                    if name in PROTOCOLS), "HTTP")
    return items[:LIMIT], names, status, default, state


class Editor:
    """All state of one pool window; also the testable core of the dialog."""

    def __init__(self, parent, font, items, names, status, protocol):
        self.items, self.names, self.status = list(items), dict(names), dict(status)
        self.sel, self.anchor = set(), 0
        self.hover = {}
        self.family = font
        self._build(parent, font, protocol)
        self.paint()

    # ---- small helpers -----------------------------------------------------
    def font_of(self, size, weight="normal"):
        return (self.family, max(11,size), weight)

    def text(self, parent, value, size, weight="normal", color=INK, bg=BG, **extra):
        return tk.Label(parent, text=value, font=self.font_of(size, weight), bg=bg, fg=color,
                        anchor="w", justify="left", **extra)

    def input(self, parent, masked=False, mono=False):
        return tk.Entry(parent, show="•" if masked else "", bg=FIELD, fg=INK, insertbackground=INK,
                        selectbackground=SELECT, selectforeground=INK, disabledbackground=FIELD,
                        disabledforeground=MUTED, relief="flat", bd=6, highlightthickness=0,
                        exportselection=False, font=("Consolas", 14) if mono else self.font_of(11))

    def notice(self, text_value="", color=MUTED, details=()):
        self.note.configure(text=text_value, fg=color)
        self.detail.configure(text="   ".join(f"Строка {number}: {reason}" for number, reason in details[:3]))

    def condition(self, row):

        value = self.items[row] if row < len(self.items) else ""
        return self.status.get(value, "Ожидает") if value else ""

    def pick(self):
        rows = sorted(row for row in self.sel if row < len(self.items))
        return rows[0] if rows else None

    def select(self, rows):
        self.sel = set(rows)
        self.anchor = rows[0] if rows else 0

    # ---- layout ------------------------------------------------------------
    def _build(self, parent, font, protocol):
        self.parent = parent
        main = tk.Frame(parent, bg=BG, padx=22, pady=18)
        main.pack(fill="both", expand=True)
        head = tk.Frame(main, bg=BG)
        head.pack(fill="x")
        self.text(head, "Пул прокси", 20, "bold").pack(side="left")
        self.counter = self.text(head, "", 11, color=BLUE)
        self.counter.pack(side="right")
        self.text(main, "Первый адрес — основной, остальные резервные по порядку.",
                  11, color=MUTED).pack(anchor="w", pady=(0, 10))

        self.table = tk.Canvas(main, bg=BG, highlightthickness=0, width=sum(WIDTHS) + 16,
                               height=HEAD_HEIGHT + LIMIT * ROW_HEIGHT + 1)
        self.table.pack(fill="x")
        table = self.table
        table.bind("<Button-1>", self._click)
        table.bind("<Double-Button-1>", self._double)
        table.bind("<Motion>", lambda event: self._paint(self._row(event)))
        table.bind("<Leave>", lambda event: self._paint(-1))
        table.bind("<Configure>", lambda event: self.paint())
        table.bind("<Shift-MouseWheel>", lambda event: "break")
        table.bind("<Prior>", lambda event: self._page(-1))
        table.bind("<Next>", lambda event: self._page(1))

        bar = tk.Frame(main, bg=BG)
        bar.pack(fill="x", pady=(8, 0))
        for title, command, key in (("↑ Выше", lambda: self.move(-1), "Ctrl+↑"),
                                    ("↓ Ниже", lambda: self.move(1), "Ctrl+↓"),
                                    ("Сделать главным", self.promote, "Ctrl+Home"),
                                    ("Переименовать", self.rename, "F2"),
                                    ("Удалить", self.delete, "Del")):
            ttk.Button(bar, text=title, style="Link.TButton", command=command, cursor="hand2",
                       takefocus=True,width=0).pack(side="left", expand=True)


        self.text(main, "Добавить адрес", 12, "bold").pack(anchor="w", pady=(12, 4))
        outline = tk.Frame(main, bg=EDGE, padx=1, pady=1)
        outline.pack(fill="x")
        inside = tk.Frame(outline, bg=FIELD)
        inside.pack(fill="x")
        self.protocol = tk.StringVar(value=protocol)
        self.selector = tk.Label(inside, text=f"{protocol}  ▾", font=self.font_of(12, "bold"), bg=FIELD,
                                  fg=INK, relief="flat",
                                  bd=0, highlightthickness=0, padx=10, cursor="hand2", takefocus=False)
        self.selector.bind("<Button-1>",lambda e:self.open_menu())
        self.selector.pack(side="left", fill="y")
        tk.Frame(inside, bg=EDGE, width=1).pack(side="left", fill="y", pady=5)
        self.field = self.input(inside, masked=True, mono=True)
        self.field.pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(inside, text="Добавить", style="Action.TButton", takefocus=False,
                   command=self.add).pack(side="right", padx=3, pady=3)
        self.field.bind("<Return>", lambda event: self.add())
        self.field.bind("<KP_Enter>", lambda event: self.add())
        self.field.bind("<<Paste>>", lambda event: self.paste())
        self.field.bind("<Control-KeyPress>",lambda event:self.paste() if event.keycode==86 else None)
        self.menu = self._build_menu()

        self.note = self.text(main, "", 12, "bold", color=MUTED, wraplength=700)
        self.note.pack(anchor="w", pady=(10, 0))
        self.detail = self.text(main, "", 10, color=AMBER, wraplength=700)
        self.detail.pack(anchor="w")
        footer = tk.Frame(main, bg=BG)
        footer.pack(fill="x", pady=(12, 0))
        self.commit_btn = ttk.Button(footer, text="Сохранить пул", style="Primary.TButton", command=self.commit,
                   cursor="hand2", takefocus=False)
        self.commit_btn.pack(side="right")
        self.text(footer, "Tab и Enter — элементы · Esc — закрыть", 10, color=MUTED).pack(side="left")

        parent.bind("<KeyPress>", self.key)
        parent.bind("<Control-Home>", self.key)
        parent.bind("<Control-End>", self.key)

    def _build_menu(self):
        menu = tk.Toplevel(self.parent)
        menu.withdraw()
        menu.overrideredirect(True)
        menu.configure(bg=EDGE, padx=1, pady=1)
        self.choices = {}
        for name in PROTOCOLS:
            item = self.text(menu, name, 12, "bold", INK, FIELD, padx=12, pady=5, cursor="hand2")
            item.pack(fill="x")
            item.bind("<Enter>", lambda event, item=item: self._shade(item))
            item.bind("<Button-1>", lambda event, name=name: self.choose(name))
            _on_escape(item, lambda event: self.close_menu())
            self.choices[name] = item
        menu.bind("<FocusOut>", lambda event: self.close_menu())
        menu.bind("<Motion>", lambda event: self._shade_at(event))
        _on_escape(menu, lambda event: self.close_menu())
        return menu

    def _shade(self, current):
        for item in self.choices.values():
            item.configure(bg=SELECT if item is current else FIELD, fg="#ffffff" if item is current else INK)

    def _shade_at(self, event):
        target = event.widget.winfo_containing(event.x_root, event.y_root)
        for item in self.choices.values():
            if item is target or str(item) == str(target):
                self._shade(item)
                return
        self._shade(None)

    def open_menu(self):
        if self.menu.winfo_ismapped():
            self.close_menu()
            return
        self.selector.update_idletasks()
        x = self.selector.winfo_rootx()
        y = self.selector.winfo_rooty() + self.selector.winfo_height() + 2
        self.menu.geometry(f"+{x}+{y}")
        self.menu.deiconify()
        self.menu.lift()
        self._reveal(self.menu, grab=True)
        self.menu.focus_force()

    def choose(self, name):
        self.protocol.set(name)
        self.selector.configure(text=f"{name}  ▾")
        self.close_menu()
        self.field.focus_set()

    def close_menu(self):
        try:
            self.menu.grab_release()
        except tk.TclError:
            pass
        self.menu.withdraw()

    # ---- drawing -----------------------------------------------------------
    def paint(self):
        self._paint(None)

    def _paint(self, hover):
        if hover is not None:
            self.hover = {hover: ROW_HOVER} if 0 <= hover < len(self.items) else {}
        table = self.table
        table.delete("all")
        width = max(table.winfo_width(), sum(WIDTHS) + 16)
        xs, x = [], 8
        for name in COLUMNS:
            xs.append(x)
            x += dict(zip(COLUMNS, WIDTHS))[name]
        table.create_rectangle(0, 0, width, HEAD_HEIGHT, fill=FIELD, outline="")
        for name, column in zip(COLUMNS, xs):
            table.create_text(column, HEAD_HEIGHT // 2, text=name, anchor="w", fill=MUTED,
                              font=self.font_of(9, "bold"))
        for row in range(LIMIT):
            value = self.items[row] if row < len(self.items) else None
            top = HEAD_HEIGHT + 1 + row * ROW_HEIGHT
            fill = SELECT if row in self.sel else (HERO if value is not None and row == 0
                                                  else ROW if row % 2 else BG)
            table.create_rectangle(0, top, width, top + ROW_HEIGHT - 1,
                                   fill=self.hover.get(row, fill), outline="")
            if value is None:
                table.create_line(0, top + ROW_HEIGHT - 1, width, top + ROW_HEIGHT - 1, fill=EDGE)
                hint = {0: "Ctrl+V — вставить строки или ссылки", 1: "Свободный слот"}.get(row, "")
                if hint:
                    table.create_text(xs[0], top + 14, text=hint, anchor="w", fill=MUTED,
                                      font=self.font_of(10))
                continue
            table.create_rectangle(0, top, 3, top + ROW_HEIGHT - 1, fill=GREEN if row == 0 else BG, outline="")
            scheme = split_scheme(value, "HTTP")[0]
            name = self.names.get(value, "")
            state = self.condition(row)
            cells = (str(row + 1), scheme, name or "—", _label(value), state, "основной" if row == 0 else "")
            for column, (cell, column_x) in enumerate(zip(cells, xs)):
                if column == 3:
                    color = BLUE
                elif column == 4:
                    color = {"Активен": GREEN, "Недоступен": RED}.get(state, MUTED)
                elif column == 2 and not name:
                    color = MUTED
                else:
                    color = INK
                table.create_text(column_x, top + 14, text=cell, anchor="w", fill=color,
                                  font=self.font_of(12, "bold" if column in (1, 2) else "normal"))
        self.counter.configure(text=f"{len(self.items)} из {LIMIT}")

    def _row(self, event):
        if event.y < HEAD_HEIGHT:
            return None
        row = int(self.table.canvasy(event.y) - HEAD_HEIGHT - 1) // ROW_HEIGHT
        return row if 0 <= row <= len(self.items) else None

    def _click(self, event):
        self.parent.focus_set()
        row = self._row(event)
        if row is None or row >= len(self.items):
            self.select([])
        elif event.state & 0x0001:
            low, high = sorted((self.anchor, row))
            self.sel = set(range(low, high + 1))
            self.anchor = row
        elif event.state & 0x0004:
            self.sel.symmetric_difference_update({row})
            self.anchor = row
        else:
            self.select([row])
            self.parent.after_idle(self.focus)
        self.paint()

    def _double(self, event):
        row = self._row(event)
        if row is not None and row < len(self.items):
            self.select([row])
            self.promote()

    def focus(self):
        try:
            self.parent.focus_set()
        except tk.TclError:
            pass

    # ---- actions -----------------------------------------------------------
    def move(self, step):
        index = self.pick()
        if index is None or not step:
            return
        target = index + step
        while 0 <= target < len(self.items) and target in self.sel:
            target += step
        if 0 <= target < len(self.items) and target != index:
            self.items.insert(target, self.items.pop(index))
            self.select([target])
            self.paint()

    def promote(self):
        index = self.pick()
        if index:
            self.items.insert(0, self.items.pop(index))
            self.select([0])
            self.paint()

    def delete(self):
        rows = sorted((row for row in self.sel if row < len(self.items)), reverse=True)
        if not rows:
            return
        for row in rows:
            self.items.pop(row)
        self.select([min(rows[-1], len(self.items) - 1)] if self.items else [])
        self.paint()
        self.notice("Удалено. Нажмите «Сохранить пул», чтобы применить.")

    def rename(self):
        index = self.pick()
        if index is None:
            return
        value = self.items[index]
        dialog = Prompt(self, self.parent, "Название прокси", "До 24 символов, пустое поле убирает название.",
                        self.names.get(value, ""))
        name = dialog.run()
        if name is None:
            return
        if name:
            self.names[value] = name
        else:
            self.names.pop(value, None)
        self.select([index])
        self.paint()

    def add(self):
        raw = self.field.get().strip()
        if not raw:
            return self.paste()
        fallback = self.protocol.get()
        rows, errors = import_rows(raw, lambda line: _canonical(line, fallback),
                                   self.items, LIMIT - len(self.items))
        if errors and not rows:
            self.notice(f"Строка {errors[0][0]}: {errors[0][1]}.", RED)
            self.field.selection_range(0, "end")
            return "break"
        if rows:
            self.items.extend(rows)
            self.field.delete(0, "end")
            self.select([len(self.items) - 1])
            self.paint()
            self.notice("Адрес добавлен. Не забудьте сохранить пул.", GREEN)
        else:
            self.notice("Этот адрес уже есть в пуле.", AMBER)
        return "break"

    def paste(self):
        try:
            data = self.parent.clipboard_get()
        except tk.TclError:
            self.notice("В буфере обмена нет текста.", AMBER)
            return "break"
        if self.parent.focus_get() is not self.field:
            self.field.delete(0, "end")
        fallback = self.protocol.get()
        rows, errors = import_rows(data, lambda line: _canonical(line, fallback),
                                   self.items, LIMIT - len(self.items))
        if rows:
            start = len(self.items)
            self.items.extend(rows)
            self.select(range(start, len(self.items)))
            self.paint()
        if errors:
            skipped = ", ".join(str(number) for number, _ in errors[:6]) + ("…" if len(errors) > 6 else "")
            head = f"Добавлено: {len(rows)}. " if rows else "Ничего не добавлено. "
            self.notice(f"{head}Пропущено строк: {len(errors)} (№ {skipped}).", AMBER, errors[:3])
        elif rows:
            self.notice(f"Добавлено адресов: {len(rows)}. Не забудьте сохранить пул.", GREEN)
        else:
            self.notice("Новых адресов нет: всё уже в пуле.", AMBER)
        return "break"

    def commit(self):
        if self.field.get().strip():
            self.add()
            if self.field.get().strip():
                return
        if not self.items:
            self.notice("Добавьте хотя бы один адрес или закройте окно.", AMBER)
            self.field.focus_set()
            return False
        ordered = self.items[:LIMIT]
        try:
            config = read_config()
            if not isinstance(config, dict):
                config = {}
            config.update(pasted=ordered[0], reserves=ordered[1:],
                          poolNames=[self.names.get(value, "")[:24] for value in ordered],
                          poolRevision=str(time.time_ns()))
            write_config(config)
        except (OSError, ValueError, TypeError):
            self.notice("Не удалось сохранить настройки.", RED)
            return False
        return ordered

    def apply(self, app):
        try:
            app.protocol.set("HTTP")
            app.set_proxy(self.items[0])
            app.saved_input = (app.proxy.get(), app.protocol.get())
            app.saved_notice()
        except (AttributeError, tk.TclError, ValueError):
            return
        pending = getattr(app, "pool_errors", None)
        if pending is not None:
            pending[:] = []

    def _page(self, step):
        index = self.pick()
        if index is None:
            self.select([0] if step < 0 and self.items else [len(self.items) - 1])
        else:
            self.select([max(0, min(len(self.items) - 1, index + step * LIMIT))])
        self.paint()
        return "break"

    # ---- keyboard ----------------------------------------------------------
    def key(self, event):
        if event.state & 0x0008:  # Alt / AltGr: never capture.
            return None
        action = KEYCODE.get(event.keycode) or KEYSYM.get(event.keysym.lower())
        if action is None:
            return None
        focus = self.parent.focus_get()
        in_field = focus is self.field
        control, shift = bool(event.state & 0x0004), bool(event.state & 0x0001)
        if action in ("paste","copy","cut","all") and not control: return None
        if action == "paste" and in_field: return None
        if action == "paste":
            return self.paste()
        if action in ("all", "copy", "cut"):
            if in_field:
                return None
            if action == "all":
                self.select(range(len(self.items)))
                self.paint()
            return None if action == "copy" else "break"
        if action == "delete":
            if in_field:
                return None
            self.delete()
            return "break"
        if action == "name":
            self.rename()
            return "break"
        if action in ("top", "bottom") and control:
            index = self.pick()
            if index is not None:
                self.move(-index if action == "top" else len(self.items) - 1 - index)
            return "break"
        if in_field and action in ("up", "down", "pageup", "pagedown"):
            return None
        if action in ("pageup", "pagedown"):
            return self._page(-1 if action == "pageup" else 1)
        index = self.pick()
        if index is None:
            if self.items and not in_field:
                self.select([0 if action == "up" else len(self.items) - 1])
                self.paint()
                return "break"
            return None
        if control:
            self.move(-1 if action == "up" else 1)
        else:
            self.select([(index - 1) % len(self.items) if action == "up"
                         else (index + 1) % len(self.items)])
            self.paint()
        return "break"

    # ---- reveal ------------------------------------------------------------
    def _reveal(self, top, grab=False):
        """Style the caption and widgets, then map: no unstyled white first frame."""
        try:
            top.update_idletasks()
        except tk.TclError:
            return
        if windows_ui is not None:
            try:
                windows_ui.style_caption(top)
            except Exception:
                pass
        try:
            top.deiconify()
            if grab:
                top.grab_set()
        except tk.TclError:
            pass


class Prompt:
    """Small dark modal prompt: in-place rename without native dialogs."""

    def __init__(self, editor, parent, title, hint, initial=""):
        self.editor, self.owner = editor, parent
        self.top = tk.Toplevel(parent)
        self.top.withdraw()
        self.top.title(title)
        self.top.configure(bg=BG, padx=18, pady=16)
        self.top.resizable(False, False)
        self.value = None
        self.done = False
        editor.text(self.top, title, 12, "bold").pack(anchor="w")
        editor.text(self.top, hint, 10, color=MUTED).pack(anchor="w", pady=(0, 8))
        self.field = editor.input(self.top)
        self.field.configure(width=34)
        self.field.pack(fill="x")
        self.field.insert(0, initial)
        loader = ttk.Progressbar(self.top, mode="indeterminate", length=1)
        loader.pack(fill="x", pady=(0, 0))
        bar = tk.Frame(self.top, bg=BG)
        bar.pack(fill="x", pady=(12, 0))
        ok = ttk.Button(bar, text="Сохранить", style="Action.TButton", command=lambda: self.finish(True),
                        takefocus=False)
        ok.pack(side="right")
        self.cancel = ttk.Button(bar, text="Отмена", style="Link.TButton", command=lambda: self.finish(False),
                                 takefocus=False)
        self.cancel.pack(side="right", padx=(0, 8))
        self.field.bind("<Return>", lambda event: self.finish(True))
        _on_escape(self.field, lambda event: self.finish(False))
        _on_escape(self.top, lambda event: self.finish(False))
        self.top.bind("<Tab>", lambda event: (self.field.focus_set(), "break")[1])
        self.top.bind("<Shift-Tab>", lambda event: (ok.focus_set(), "break")[1])
        self.top.protocol("WM_DELETE_WINDOW", lambda: self.finish(False))
        try:
            self.top.transient(parent)
        except tk.TclError:
            pass

    def run(self):
        self.top.grab_set()
        self.editor._reveal(self.top)
        self.field.focus_set()
        self.field.selection_range(0, "end")
        self.owner.wait_window(self.top)
        return self.value

    def finish(self, accept):
        if self.done:
            return
        self.done = True
        if accept:
            self.value = " ".join(self.field.get().split())[:24]
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()


def edit(app, font):
    window = getattr(app, "pool_window", None)
    if window is not None and window.winfo_exists():
        window.deiconify()
        window.lift()
        window.focus_force()
        return window
    try:
        items, names, status, protocol, _ = _prepare(app)
    except (ValueError, OSError, TypeError, AttributeError):
        messagebox.showwarning("Пул прокси", "Проверьте основной адрес и настройки.", parent=app.window)
        return None
    window = app.pool_window = tk.Toplevel(app.window)
    window.withdraw()
    window.title("Пул прокси")
    window.configure(bg=BG)
    window.resizable(False, False)
    try:
        window.iconbitmap(default=app.window.iconbitmap() or "")
    except (tk.TclError, AttributeError):
        pass
    editor = Editor(window, font, items, names, status, protocol)

    def commit():
        ordered = editor.commit()
        if ordered:
            editor.apply(app)
            editor.close_menu()
            try:
                window.grab_release()
            except tk.TclError:
                pass
            window.destroy()

    def close():
        editor.close_menu()
        try:
            window.grab_release()
        except tk.TclError:
            pass
        window.destroy()

    editor.commit_btn.configure(command=commit)
    window.protocol("WM_DELETE_WINDOW", close)
    window.bind("<Escape>", lambda event: close() if not editor.menu.winfo_ismapped() else None)
    window.after(0, editor._reveal, window)
    try:
        window.transient(app.window)
        window.grab_set()
    except tk.TclError:
        pass
    editor.field.focus_set()
    return window
