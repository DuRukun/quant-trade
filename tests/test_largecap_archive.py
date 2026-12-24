"""Synthetic parsing fixtures only. No network or price evidence."""
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from quanttrade.largecap_archive import acquire, extract, normalize, REF, VERSION, SHA, LICENSE
from quanttrade.util import write_json


class ArchiveTests(unittest.TestCase):
    def test_alias_and_price_basis(self):
        raw = io.StringIO("Date,Ticker,Adj Close,Close,Dividends,High,Low,Open,Stock Splits,Volume\n"
                          "2010-01-21,BRK-B,67,68,0,70,62,66,50,100\n")
        records = extract(raw, ["BRK.B"])
        row, = normalize("BRK.B", records["BRK.B"])
        self.assertEqual((row["close"], row["adjusted_close"], row["split"]), (68, 67, 50))

    def test_missing_action_or_corrupt_adjusted_close_refused(self):
        with self.assertRaises(ValueError):
            extract(io.StringIO("Date,Ticker,Close\n"), ["JPM"])
        raw = io.StringIO("Date,Ticker,Adj Close,Close,Dividends,High,Low,Open,Stock Splits,Volume\n"
                          "2024-06-03,JPM,NaN,100,0,102,98,99,0,200\n")
        with self.assertRaisesRegex(ValueError, "adjusted close"):
            normalize("JPM", extract(raw, ["JPM"])["JPM"])

    def test_pinned_checksum_required_even_with_matching_receipt(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "parsalatifi-v3.zip"
            path.write_bytes(b"unexpected")
            write_json(path.with_suffix(".json"), dict(ref=REF, version=VERSION, license=LICENSE, sha256=SHA))
            with self.assertRaisesRegex(ValueError, "checksum"):
                acquire(Path(tmp), False)
