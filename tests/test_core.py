import math
import tempfile
import unittest
from pathlib import Path

from quanttrade.data import ingest, normalize, status
from quanttrade.strategy import Config, State, observe

CSV = b"DATE,OPEN,HIGH,LOW,CLOSE\n01/02/2020,10,12,9,11\n01/03/2020,11,13,10,12\n"


class DataTests(unittest.TestCase):
    def test_snapshot_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            meta = ingest("VIX", root, CSV, "2020-01-04T00:00:00+00:00")
            self.assertEqual(status("VIX", root)["rows"], 2)
            (root / "raw" / "VIX" / (meta["raw_sha256"] + ".csv")).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "checksum"):
                status("VIX", root)

    def test_duplicates_and_bad_prices_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            normalize(CSV + b"01/03/2020,11,13,10,12\n")
        with self.assertRaisesRegex(ValueError, "invalid index"):
            normalize(CSV.replace(b"10,12,9,11", b"0,12,9,11"))

    def test_ohlc_anomaly_is_reported(self):
        bad = CSV.replace(b"10,12,9,11", b"15,12,9,11")
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            normalize(bad)
        anomalies = []
        self.assertEqual(len(normalize(bad, anomalies)), 2)
        self.assertEqual(anomalies[0]["date"], "2020-01-02")


class StrategyTests(unittest.TestCase):
    def test_jump_repeat_and_reset(self):
        config, state = Config(exit_days=2), State()
        self.assertEqual(observe(65, config, state)[0], .75)
        self.assertIsNone(observe(65, config, state)[0])
        self.assertIsNone(observe(19, config, state)[0])
        self.assertIsNone(observe(20, config, state)[0])  # equality resets counter
        self.assertIsNone(observe(19, config, state)[0])
        self.assertEqual(observe(19, config, state)[0], 0)
        self.assertEqual(observe(45, config, state)[0], .5)

    def test_missing_data_and_invalid_configuration(self):
        with self.assertRaises(ValueError):
            observe(math.nan, Config(), State())
        with self.assertRaises(ValueError):
            Config(targets=(.5, .4, .8))


if __name__ == "__main__":
    unittest.main()
