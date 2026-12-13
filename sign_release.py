"""Maintainer utility. Never distribute the private signing key."""
import sys
import os
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY = Path(os.environ["LOCALAPPDATA"]) / "DeepAI Unlock Signing" / "release.key"

if __name__ == "__main__":
    if sys.argv[1:] == ["--init"]:
        KEY.parent.mkdir(parents=True, exist_ok=True)
        with KEY.open("xb") as f:
            f.write(Ed25519PrivateKey.generate().private_bytes_raw())
    key = Ed25519PrivateKey.from_private_bytes(KEY.read_bytes())
    public = key.public_key().public_bytes_raw().hex()
    if sys.argv[1:] == ["--init"]:
        print(public)
    else:
        import updates
        if public != updates.PUBLIC:
            raise SystemExit("Incorrect release key")
        installer = Path(sys.argv[1])
        installer.with_suffix(".exe.sig").write_bytes(key.sign(updates.payload(installer, updates.VERSION)))
