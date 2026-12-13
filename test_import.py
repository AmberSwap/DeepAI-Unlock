import unittest

from pool_ui import import_rows, _canonical


class PoolImportTests(unittest.TestCase):
    def test_mixed_formats_and_existing(self):
        rows, errors = import_rows(
            "HTTP:demo:dummy:proxy.example:8080\ninvalid\nsocks5h://reserve.example:1080",
            lambda line: _canonical(line, "HTTP"),
            ["proxy.example:8080:demo:dummy"], 1,
        )
        self.assertEqual(rows, ["socks5h://reserve.example:1080"])
        self.assertEqual([number for number, _ in errors], [2])

    def test_capacity(self):
        rows, errors = import_rows(
            "first.example:8080\nsecond.example:8080",
            lambda line: _canonical(line, "HTTP"), (), 1,
        )
        self.assertEqual(rows, ["first.example:8080"])
        self.assertEqual([number for number, _ in errors], [2])
