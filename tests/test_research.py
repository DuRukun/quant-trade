from copy import deepcopy
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from quanttrade.config import DEFAULT, validate
from quanttrade.market import CATALOG
from quanttrade.research import check_protocol, select_training, candidates
from quanttrade.validation import prepare, Refusal
from quanttrade.strategy import Config, State, observe
from test_accounting import fixture


class ValidationTests(unittest.TestCase):
    def mock_snapshot(self, bundle, symbol):
        rows = [{"date": d, **r, "volume": 1000} for d, r in bundle["data"][symbol].items()]
        return rows, {"symbol": symbol, "first_date": rows[0]["date"], "last_date": rows[-1]["date"], "rows": len(rows),
                      "raw_sha256": "0" * 64, "identity": CATALOG.get(symbol), "last_split": None,
                      "provider": "Synthetic fixture", "authorization": {"provider": "Synthetic fixture", "scope": "local_research_storage",
                       "basis": "Synthetic generated data exclusively for software testing", "evidence": "tests/test_research.py"}}

    def test_missing_session_refused_not_shortened(self):
        c, bundle = fixture()
        del bundle["data"]["SPY"][bundle["sessions"][2]]
        with patch("quanttrade.validation.load_snapshot", side_effect=lambda root, symbol, pin: self.mock_snapshot(bundle, symbol)):
            with self.assertRaisesRegex(Refusal, "missing 1 required"):
                prepare(c, Path("unused"))

    def test_missing_warmup_refused(self):
        c, bundle = fixture()
        del bundle["data"]["VIX"][bundle["warmup"][0]]
        with patch("quanttrade.validation.load_snapshot", side_effect=lambda root, symbol, pin: self.mock_snapshot(bundle, symbol)):
            with self.assertRaisesRegex(Refusal, "missing 1 required"):
                prepare(c, Path("unused"))

    def test_lifecycle_and_vendor_split_refusal(self):
        c, bundle = fixture()
        def source(root, symbol, pin):
            rows, meta = self.mock_snapshot(bundle, symbol)
            if symbol == "SPY":
                meta.update(last_split="2020-01-03", identity={"unknown": True})
            return rows, meta
        with patch("quanttrade.validation.load_snapshot", side_effect=source):
            with self.assertRaises(Refusal) as caught:
                prepare(c, Path("unused"))
        self.assertIn("security identity", str(caught.exception))
        self.assertIn("split", str(caught.exception))

    def test_unknown_configuration_and_leverage_refused(self):
        c = deepcopy(DEFAULT)
        c["unknown"] = 2
        with self.assertRaises(ValueError):
            validate(c)
        c = deepcopy(DEFAULT)
        c["initial_exposure"] = 1.2
        with self.assertRaises(ValueError):
            validate(c)


class ResearchTests(unittest.TestCase):
    def test_chronological_and_overlap_refusal(self):
        p = {"objective": "sharpe", "min_adjustment_days": 1, "min_exposure_episodes": 1,
             "grid": {"parameters.exit_days": [3]}, "folds": [
                 {"train_start": "2005-01-01", "train_end": "2009-12-31", "test_start": "2010-01-01", "test_end": "2012-12-31"},
                 {"train_start": "2006-01-01", "train_end": "2010-12-31", "test_start": "2011-01-01", "test_end": "2013-12-31"}]}
        with self.assertRaisesRegex(ValueError, "nonoverlapping"):
            check_protocol(p)

    def test_selection_training_only_tie_break_and_insufficient(self):
        protocol = {"objective": "sharpe"}
        rows = [{"trial": 1, "sufficient": True, "metrics": {"sharpe": 1}},
                {"trial": 0, "sufficient": True, "metrics": {"sharpe": 1}},
                {"trial": 2, "sufficient": False, "metrics": {"sharpe": 100}}]
        self.assertEqual(select_training(rows, protocol)["trial"], 0)
        self.assertIsNone(select_training([rows[2]], protocol))
        # An unrelated test-period outcome cannot enter selection's API.
        rows[0]["test_metrics"] = {"sharpe": 10000}
        self.assertEqual(select_training(rows, protocol)["trial"], 0)

    def test_assets_and_costs_cannot_be_optimized(self):
        for grid in ({"assets.SPY": [.8]}, {"execution.slippage_bps": [0, 5]}):
            with self.assertRaises(ValueError):
                candidates(DEFAULT, grid)


class StrategyExtendedTests(unittest.TestCase):
    def test_cooldown_counts_low_observations_too(self):
        config = Config(exit_days=1, cooldown_days=2)
        state = State(target=.5)
        observe(19, config, state)
        self.assertEqual(state.cooldown, 2)
        observe(19, config, state)
        self.assertEqual(state.cooldown, 1)
        observe(19, config, state)
        self.assertEqual(state.cooldown, 0)
        self.assertEqual(observe(31, config, state)[0], .25)

    def test_crossing_and_stage_reentry(self):
        config = Config(trigger="crossing", reset="below_stage")
        state = State(previous=65)
        self.assertIsNone(observe(65, config, state)[0])
        observe(25, config, state)
        self.assertEqual(observe(46, config, state)[0], .5)
        self.assertIsNone(observe(46, config, state)[0])

    def test_partial_exit_cooldown_and_incremental_jump(self):
        config = Config(exit_days=1, reduction=.5, cooldown_days=2, sizing="incremental")
        state = State()
        self.assertEqual(observe(65, config, state)[0], 1)
        self.assertEqual(observe(19, config, state)[0], .5)
        self.assertIsNone(observe(65, config, state)[0])
        self.assertIsNone(observe(65, config, state)[0])
        self.assertEqual(observe(65, config, state)[0], 1)
