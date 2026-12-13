import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import updates


class Updates(unittest.TestCase):
    def test_latest(self):
        data = dict(tag_name="v99.0.0", assets=[dict(name=updates.NAME + x) for x in ("", ".sig")])
        with patch.object(updates, "request", side_effect=lambda url: io.BytesIO(json.dumps(data).encode())):
            self.assertEqual(updates.latest(), "v99.0.0")
            data["prerelease"] = True
            self.assertIsNone(updates.latest())
            data.update(prerelease=False, draft=True)
            self.assertIsNone(updates.latest())
            data.update(draft=False, assets=[])
            with self.assertRaises(RuntimeError):
                updates.latest()

    def test_version(self):
        for tag in ("v" + updates.VERSION, "v0.1.2", "../v9.1.0", "v99.0.1-beta", None):
            self.assertFalse(updates.newer(tag))
        with patch.object(updates, "VERSION", "1.9.9"):
            self.assertTrue(updates.newer("v1.10.0"))

    def test_signature(self):
        private = Ed25519PrivateKey.generate()
        with tempfile.TemporaryDirectory() as folder, patch.object(
                updates, "PUBLIC", private.public_key().public_bytes_raw().hex()):
            fixture = Path(folder) / "fixture"
            fixture.write_bytes(b"fixture")
            sig = private.sign(updates.payload(fixture, "99.0.0"))
            with patch.object(updates, "request", side_effect=[io.BytesIO(sig), io.BytesIO(b"fixture")]), \
                    patch.object(updates.tempfile, "mkdtemp", return_value=folder):
                path, tag, sig = updates.download("v99.0.0")
            updates.verify(path, tag, sig)
            with self.assertRaises(updates.InvalidSignature):
                updates.verify(path, "v99.0.1", sig)
            path.write_bytes(b"tampered")
            with self.assertRaises(updates.InvalidSignature):
                updates.verify(path, tag, sig)

