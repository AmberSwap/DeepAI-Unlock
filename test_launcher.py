"""Local Windows lifecycle tests. Uses a disposable target instead of DeepAI Code."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import launcher


class LauncherTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.enterContext(patch.multiple(launcher, DATA_DIR=self.directory,
                                        CONFIG=self.directory / "config.json",
                                        STATE=self.directory / "shim-state.json"))

    def test_password(self):
        for value in ("host:8000:u:p/", "http://u:p%2F@host:8000/"):
            self.assertEqual(launcher.parse_proxy(value), ("host", 8000, "u", "p/"))
        for value in ("", "host:0", "host:65536", "host:x", "host:10:user:", "socks6://host:80"):
            with self.assertRaises(ValueError):
                launcher.parse_proxy(value)

    def test_four_columns(self):
        for value in ("demo:fake:host:80","demo\t123\thost\t80","host:80:demo:fake"):
            self.assertEqual(launcher.parse_proxy(value)[:2],("host",80))
        self.assertEqual(launcher.parse_proxy("host:80:demo:123"),("host",80,"demo","123"))

    def test_table(self):
        for sep in (":", "\t", " ", ";", "|", "\n"):
            for name in ("HTTP","HTTPS","SOCKS5","SOCKS5h"):
                raw = sep.join([name,"demo","12345","proxy.example","8080"])
                self.assertEqual(launcher.split_scheme(raw)[0],name)
                self.assertEqual(launcher.parse_proxy(raw),("proxy.example",8080,"demo","12345"))
        self.assertEqual(launcher.parse_proxy("SOCKS4a\tdemo\t\tproxy.example\t1080"),("proxy.example",1080,"demo"))
        with self.assertRaises(ValueError):
            launcher.parse_proxy("HTTP:demo:dummy:host:99999")

    def test_protocols(self):
        for name in launcher.PROTOCOLS:
            value = name.lower() + "://host:8080"
            self.assertEqual(launcher.split_scheme(value), (name, "host:8080"))
            launcher.save_proxy(launcher.parse_proxy(value), name)
            self.assertEqual(launcher.split_scheme(launcher.read_config()["pasted"]), (name, "host:8080"))
        self.assertEqual(launcher.parse_proxy("socks4a://u@host:1080"), ("host", 1080, "u"))
        self.assertEqual(launcher.parse_proxy("socks5h://u:p@host:1080"), ("host", 1080, "u", "p"))
        with self.assertRaises(ValueError):
            launcher.parse_proxy("socks4://host:1080:u:p")

    def test_cli_and_gui(self):
        subprocess.run(["node.exe", str(launcher.ROOT / "deepai-unlock.js"), "--paste"],
                       env=dict(os.environ, DEEPAI_UNLOCK_DATA_DIR=str(self.directory)),
                       input=b"host:8080", check=True, capture_output=True)
        self.assertEqual(launcher.parse_proxy(launcher.read_config()["pasted"]), ("host", 8080))
        launcher.write_config({"target": "example.exe"})
        launcher.save_proxy(("host", 8000, "u", "p/"))
        self.assertEqual(launcher.read_config(), {"target": "example.exe", "pasted": "host:8000:u:p/"})

    def test_wrong_owner(self):
        launcher.STATE.write_text(json.dumps({"pid": os.getpid(), "port": 20809}))
        self.assertIsNone(launcher.bridge_session())

    @patch("launcher.external_bridge", return_value=None)
    def test_restart(self, external):
        # A temporary Windows process simulates a desktop app.
        target = self.directory / "fixture.exe"
        source = self.directory / "fixture.cs"
        source.write_text("class Target { static void Main() { System.Threading.Thread.Sleep(30000); } }")
        compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([compiler, "/nologo", "/target:winexe", f"/out:{target}", source], check=True)
        launcher.write_config({"target": str(target), "pasted": "localhost:8080"})
        session = launcher.start_launcher(None)
        try:
            self.assertEqual(launcher.bridge_session(), session)
            replacement = launcher.start_launcher(session)
            self.assertNotEqual(session[1].pid, replacement[1].pid)
            session = replacement
        finally:
            launcher.stop_session(session)
        self.assertIsNone(launcher.bridge_session())


if __name__ == "__main__":
    unittest.main()

