"""Synthetic unit tests for the independent stock workspace."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from quanttrade.calendar import sessions
from quanttrade.equities import import_equity_csv
from quanttrade.stocks import StockRule, stock_test, stock_window
from quanttrade.validation import Refusal
from test_equities import _valid_source, _write_equity_csv


def bar(close, split=0, dividend=0):
    return dict(close=close, split=split, dividend=dividend, capital_gain=0)


class StockTests(unittest.TestCase):
    def test_minimum_hold_counts_invested_closes_and_stop_overrides(self):
        for stop, expected in [(0, None), (.05, 0.0)]:
            rule = StockRule("trend", 5, .02, .6, 3, stop)
            for close in (100, 100, 100, 100, 110):
                rule.observe(bar(close))
            self.assertEqual(rule.decide(False)[0], .6)
            rule.observe(bar(110))
            self.assertIsNone(rule.decide(True)[0])
            rule.observe(bar(95))
            self.assertEqual(rule.decide(True)[0], expected)
            if not stop:
                rule.observe(bar(94))
                self.assertEqual(rule.decide(True), (0, "Trend exit"))

    def test_pullback_recovery_and_actions(self):
        rule = StockRule("pullback", 5, .02, .5, 1, 0)
        for close in (100, 100, 100, 100, 90):
            rule.observe(bar(close))
        self.assertEqual(rule.decide(False)[0], .5)
        self.assertAlmostEqual(rule.observe(bar(44, split=2, dividend=1)), 90)
        self.assertIsNone(rule.decide(True)[0])
        rule.observe(bar(52))
        self.assertEqual(rule.decide(True), (0, "Recovery exit"))

    def test_next_open_benchmark_and_gap_refusal(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "JPM.csv"
            days = sessions("2024-02-01", "2024-03-01")
            _write_equity_csv(path, days)
            import_equity_csv("JPM", root, path, _valid_source())
            settings = dict(symbol="JPM", mode="trend", start=days[5], end=days[-1],
                            window=5, band=0, size=50, hold=1, stop=0, cash=10000)
            result = stock_test(root, settings)
            trade, = result["trades"]
            self.assertEqual((trade["signal_date"], trade["date"]), (days[5], days[6]))
            self.assertEqual(trade["quantity"], 49)
            active, passive = result["portfolios"]
            self.assertEqual(active["equity"][0]["exposure"], 0)
            self.assertGreater(passive["equity"][0]["exposure"], .95)
            self.assertEqual(len(active["equity"]), len(days)-5)
            for key, value in [("symbol", "QQQ"), ("window", True), ("size", 101), ("hold", 1.5)]:
                with self.assertRaises(ValueError):
                    stock_test(root, {**settings, key: value})
            _write_equity_csv(path, days[:3] + days[4:])
            import_equity_csv("JPM", root, path, _valid_source())
            self.assertEqual(stock_window(root, "JPM", 5)["start"], days[9])
            with self.assertRaisesRegex(Refusal, "missing 1 required"):
                stock_test(root, settings)
