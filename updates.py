"""Stable GitHub releases with detached Ed25519 signatures."""
import hashlib
import json
import re
import tempfile
import time
import urllib.request
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

VERSION = "1.4.2"
REPO = "AmberSwap/DeepAI-Unlock"
PUBLIC = "e5cf0658d27d888ba294e21da6ffc79e2d11f6843ce1e065db008be03c366b0e"
NAME = "DeepAI-Unlock-Setup-x64.exe"


def request(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={
        "User-Agent": "DeepAI-Unlock/" + VERSION}), timeout=12)


def newer(tag):
    if not isinstance(tag, str) or not re.fullmatch(r"v\d{1,6}\.\d{1,6}\.\d{1,6}", tag, re.ASCII):
        return False
    return tuple(map(int, tag[1:].split("."))) > tuple(map(int, VERSION.split(".")))


def latest():
    try:
        with request(f"https://api.github.com/repos/{REPO}/releases/latest") as response:
            data = json.loads(response.read(1024 * 1024))
        tag = data["tag_name"]
        if data.get("draft") or data.get("prerelease") or not newer(tag):
            return None
        assets = {item["name"] for item in data["assets"]}
        if {NAME, NAME + ".sig"} <= assets:
            return tag
        raise ValueError()
    except Exception as exc:
        raise RuntimeError("Не удалось проверить релиз на GitHub. Повторите позже.") from exc


def payload(path, version):
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    return f"{version}:{digest}".encode("ascii")


def download(tag):
    if not newer(tag):
        raise ValueError("Invalid version")
    base = f"https://github.com/{REPO}/releases/download/{tag}/{NAME}"
    try:
        with request(base + ".sig") as response:
            signature = response.read(65)
        if len(signature) != 64:
            raise InvalidSignature()
        path = Path(tempfile.mkdtemp(prefix="DeepAI-Update-")) / NAME
        deadline = time.monotonic() + 300
        with request(base) as response, path.open("xb") as out:
            while chunk := response.read(256 * 1024):
                if out.tell() + len(chunk) > 200 * 1024 * 1024 or time.monotonic() > deadline:
                    raise ValueError()
                out.write(chunk)
        verify(path, tag, signature)
        return path, tag, signature
    except InvalidSignature as exc:
        raise RuntimeError("Подпись обновления недействительна. Установка отменена.") from exc
    except Exception as exc:
        raise RuntimeError("Не удалось загрузить обновление. Повторите позже.") from exc


def verify(path, tag, signature):
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(PUBLIC)).verify(signature, payload(path, tag[1:]))

