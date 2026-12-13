"""Windows interface for the DeepAI Unlock launcher."""

import psutil
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
LOCAL_APP_DATA = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
DATA_DIR = Path(os.environ.get("DEEPAI_UNLOCK_DATA_DIR", LOCAL_APP_DATA / "DeepAI Unlock")).resolve()
CONFIG = DATA_DIR / "config.json"
STATE = DATA_DIR / "shim-state.json"
DEFAULT_TARGET = LOCAL_APP_DATA / "Programs" / "deepai-code-desktop" / "DeepAI Code.exe"
BUNDLED_NODE = ROOT / "runtime" / "node.exe"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def read_config():
    try:
        with CONFIG.open(encoding="utf-8-sig") as file:
            config = json.load(file)
    except FileNotFoundError:
        return {}
    if not isinstance(config, dict):
        raise json.JSONDecodeError("Expected settings object", "", 0)
    return config


PROTOCOLS = ("HTTP", "HTTPS", "SOCKS4", "SOCKS4a", "SOCKS5", "SOCKS5h")


def split_scheme(text, fallback="HTTP"):
    text = text.strip()
    # Provider table: protocol, user, password, host, port.
    if "://" not in text:
        cells = re.split(r"[\t;|,]", text) if re.search(r"[\t;|,]",text) else text.split()
        if len(cells) == 1:
            cells = text.split(":")
        cells = [x.strip() for x in cells]
        if len(cells) == 4 and cells[-1].isdigit() and (not cells[1].isdigit() or "\t" in text):
            cells.insert(0, fallback)
        if len(cells) == 5:
            kind, user, password, host, port = cells
            name = next((p for p in PROTOCOLS if p.lower()==kind.lower()), None)
            if not name or not host or not port or any(":" in x for x in cells):
                raise ValueError("Проверьте протокол и пять столбцов.")
            if user and password:
                return name, f"{host}:{port}:{user}:{password}"
            if not user and not password:
                return name, f"{host}:{port}"
            if user and name.startswith("SOCKS4"):
                return name, f"{host}:{port}:{user}"
            raise ValueError("Проверьте логин и пароль.")
    scheme, sep, address = text.partition("://")
    if not sep:
        return fallback, scheme
    for name in PROTOCOLS:
        if name.lower() == scheme.lower():
            return name, address
    raise ValueError("Поддерживаются HTTP, HTTPS, SOCKS4, SOCKS4a, SOCKS5 и SOCKS5h.")


def parse_proxy(text, protocol="HTTP"):
    protocol, text = split_scheme(text, protocol)
    v4 = protocol.startswith("SOCKS4")
    try:
        if "@" in text and not re.match(r"^[\w.-]+:\d+:", text):
            url = urlsplit("//" + text)
            if url.path not in ("", "/") or url.query or url.fragment:
                raise ValueError
            parts = [url.hostname or "", str(url.port or ""), unquote(url.username or ""),
                     unquote(url.password or "")]
        else:
            parts = text.split(":")
        if parts[2:] == ["", ""]:
            parts = parts[:2]
        if v4 and len(parts) == 4 and not parts[3]:
            parts.pop()
        host, port = parts[:2]
        if (len(parts) not in ((2, 3) if v4 else (2, 4))
                or not re.fullmatch(r"[a-zA-Z0-9_.-]+", host)
                or not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535):
            raise ValueError
        for part in parts[2:]:
            if not part or re.search(r"[:\s\x00-\x1f\x7f]", part):
                raise ValueError
            if protocol.startswith("SOCKS") and len(part.encode()) > 255:
                raise ValueError
        return host, int(port), *parts[2:]
    except ValueError:
        if v4:
            raise ValueError("Для SOCKS4/4a укажите хост:порт или хост:порт:логин без пароля.") from None
        raise ValueError("Введите хост:порт или хост:порт:логин:пароль.") from None


def format_proxy(proxy, protocol):
    prefix = "" if protocol == "HTTP" else protocol.lower() + "://"
    return prefix + ":".join(map(str, proxy))


def save_proxy(proxy, protocol="HTTP"):
    config = read_config()
    saved = format_proxy(proxy, protocol)
    if config.get("pasted") == saved:
        return
    if "reserves" in config:
        labels = dict(zip([config.get("pasted","")]+config["reserves"],config.get("poolNames",[])))
        config["reserves"] = [v for v in config["reserves"] if v != saved]
        config["poolNames"] = [labels.get(v,"") for v in [saved]+config["reserves"]]
    config["pasted"] = saved
    write_config(config)


def write_config(config):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=DATA_DIR,
                                         prefix="proxy-", suffix=".tmp", delete=False) as file:
            temp_path = Path(file.name)
            json.dump(config, file, ensure_ascii=False, indent=2)
            file.write("\n")
        temp_path.replace(CONFIG)
    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)


def check_proxy(proxy, protocol="HTTP"):
    node = str(BUNDLED_NODE) if BUNDLED_NODE.is_file() else "node.exe"
    try:
        result = subprocess.run(
            [node, str(ROOT / "deepai-unlock.js"), "--check", "--stdin"],
            input=format_proxy(proxy, protocol).encode(), capture_output=True,
            creationflags=NO_WINDOW, timeout=24,
        )
    except subprocess.TimeoutExpired:
        return "Прокси не ответил вовремя.", False
    if result.returncode == 0:
        return "Сайт доступен через прокси.", True
    site = re.search(rb"SITE (\d{3})", result.stdout)
    if site:
        return f"Туннель открыт. Сайт ответил HTTP {site[1].decode()}.", False
    if b"CURL 60" in result.stdout:
        return "Не удалось проверить сертификат сайта.", False
    if b"CURL 28" in result.stdout:
        return "Истекло время ожидания ответа.", False
    if b"HTTP 407" in result.stdout:
        return "Прокси отклонил авторизацию. Проверьте логин и пароль.", False
    code = re.search(rb"HTTP ([1-5][0-9]{2})", result.stdout)
    if code:
        return f"Ошибка HTTP {code[1].decode()}. Проверьте доступ через {protocol}.", False
    return f"Нет соединения через {protocol}. Проверьте протокол, адрес и порт.", False


def bridge_session():
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
        port, pid = int(state["port"]), int(state["pid"])
        if not (0 < port <= 65535 and 0 < pid < 2**32):
            return None
        process = psutil.Process(pid)
        if process.name().lower() != "node.exe":
            return None
        args = process.cmdline()
        if len(args) < 2 or Path(args[1]).resolve() != ROOT / "deepai-unlock.js":
            return None
        if any(c.status == psutil.CONN_LISTEN and c.laddr == ("127.0.0.1", port)
               for c in process.net_connections(kind="tcp4")):
            return port, process
    except (FileNotFoundError, ValueError, KeyError, TypeError, psutil.NoSuchProcess):
        return None
    except psutil.AccessDenied as error:
        raise RuntimeError("Не удалось проверить владельца моста.") from error
    return None


def external_bridge():
    # A listening port by itself could be a VPN, an unrelated proxy or another app.
    for child in psutil.process_iter(["name"]):
        if (child.info["name"] or "").lower() != "deepai code.exe":
            continue
        try:
            parent = child.parent()
            if not parent or parent.name().lower() != "node.exe":
                continue
            args = parent.cmdline()
            if len(args) < 2 or Path(args[1]).name.lower() != "deepai-unlock.js":
                continue
            for conn in parent.net_connections(kind="tcp4"):
                if conn.status == psutil.CONN_LISTEN and conn.laddr.ip == "127.0.0.1":
                    return conn.laddr.port
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return None


def recent_traffic(session):
    port, owner = session
    try:
        record = json.loads((DATA_DIR / "traffic.json").read_text(encoding="utf-8"))
        stamp = record["time"] / 1000
        if record["pid"] != owner.pid or stamp < owner.create_time() or not 0 <= time.time() - stamp <= 30:
            return False
        for child in owner.children():
            if child.name().lower() != "deepai code.exe":
                continue
            for process in [child, *child.children(recursive=True)]:
                try:
                    for conn in process.net_connections(kind="tcp4"):
                        if (conn.raddr == ("127.0.0.1", port) and conn.laddr.port in record["clients"]
                                and conn.status == psutil.CONN_ESTABLISHED):
                            return True
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
    except (OSError, ValueError, TypeError, KeyError, psutil.Error):
        pass
    return False


def session_status():
    managed = bridge_session()
    if managed:
        return managed, None, recent_traffic(managed)
    return None, external_bridge(), False


def stop_session(session):
    if bridge_session() != session:
        raise RuntimeError("Состояние моста изменилось. Повторите после обновления.")
    _, process = session
    children = process.children(recursive=True)
    for child in children:
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    try:
        process.terminate()
    except psutil.NoSuchProcess:
        pass
    _, alive = psutil.wait_procs([process, *children], timeout=6)
    if alive:
        raise RuntimeError("Закройте DeepAI Code и повторите запуск.")


def start_launcher(previous):
    if previous:
        stop_session(previous)
    elif bridge_session() or external_bridge():
        raise RuntimeError("Мост уже запущен. Нажмите «Перезапустить DeepAI».")
    node = str(BUNDLED_NODE) if BUNDLED_NODE.is_file() else "node.exe"
    environment = dict(os.environ, DEEPAI_UNLOCK_DATA_DIR=str(DATA_DIR))
    launcher = subprocess.Popen([node, str(ROOT / "deepai-unlock.js")], cwd=ROOT, env=environment,
                                creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if launcher.poll() is not None:
            raise RuntimeError("DeepAI Code не запустился. Если он уже открыт, закройте его и повторите.")
        session = bridge_session()
        if session and session[1].pid == launcher.pid:
            time.sleep(0.7)
            if launcher.poll() is None:
                threading.Thread(target=launcher.wait, daemon=True).start()
                return session
        time.sleep(0.35)
    launcher.terminate()
    launcher.wait(timeout=3)
    raise RuntimeError("Мост не запустился вовремя.")


