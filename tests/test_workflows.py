"""Offline integration tests. All prices here are deliberately synthetic fixtures."""
import csv
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from quanttrade.calendar import sessions
from quanttrade.config import DEFAULT
from quanttrade.engine import simulate
from quanttrade.market import import_csv, download_etf
from quanttrade.research import chronological, robustness, sweep, compare
from quanttrade.validation import prepare, Refusal
from quanttrade.workflow import run
from quanttrade.__main__ import main
from quanttrade.permissions import authorize, research_authorization


def install_fixture(root, future_multiplier=1, coverage_start="2019-11-01"):
    source = {"provider": "Synthetic software-test fixture", "source_url": "urn:quanttrade:software-tests",
              "retrieved_utc": "2020-03-01T00:00:00+00:00", "price_basis": "unadjusted",
              "authorization": {"provider": "Synthetic software-test fixture",
                                "scope": "automated_download_and_local_research_storage",
                                "basis": "Synthetic fixtures generated exclusively for automated software tests; not historical evidence.",
                                "evidence": "tests/test_workflows.py"}}
    days = sessions(coverage_start, "2020-02-28")
    for symbol in ("SPY", "QQQ", "VIX"):
        text = io.StringIO(newline="")
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow(["date", "open", "high", "low", "close", "volume", "dividend", "split", "capital_gain"])
        for i, day in enumerate(days):
            price = (65 if i % 10 < 3 else 19) if symbol == "VIX" else 100 + i * .1
            if day >= "2020-01-27":
                price *= future_multiplier
            writer.writerow([day, price, price, price, price, 1000, 1 if day == "2020-01-15" and symbol != "VIX" else 0, 0, 0])
        path = root / f"{symbol}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.getvalue(), encoding="utf-8")
        import_csv(symbol, root, path, source)
    c = deepcopy(DEFAULT)
    c.update(start="2020-01-02", end="2020-02-28")
    c["parameters"]["exit_days"] = 2
    return c


def remove_fixture_authorizations(root):
    """Simulate missing evidence on synthetic snapshots without changing bars."""
    for path in (root / "manifests").rglob("*.json"):
        item = json.loads(path.read_text(encoding="utf-8"))
        item.pop("authorization", None)
        path.write_text(json.dumps(item), encoding="utf-8")


class OfflineWorkflowTests(unittest.TestCase):
    def test_local_use_evidence_does_not_authorize_downloads(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            file = root / "authorizations/yahoo.json"
            file.parent.mkdir()
            evidence = {"provider": "Yahoo Finance", "scope": "local_research_storage",
                        "basis": "Synthetic permission document for unit testing scope isolation only.", "evidence": "urn:software-test:local-only"}
            file.write_text(json.dumps(evidence))
            self.assertEqual(research_authorization(root, {"provider": "Yahoo Finance via yfinance"}), evidence)
            with self.assertRaises(ValueError):
                authorize(root, "Yahoo Finance")

    def test_diagnostic_marks_unresolved_permissions_without_downloading(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = install_fixture(root / "data")
            remove_fixture_authorizations(root / "data")
            with self.assertRaises(Refusal):
                prepare(config, root / "data")
            with patch("quanttrade.data.urlopen", side_effect=AssertionError("network download is forbidden")):
                result = run(config, root / "data", root / "diagnostic", run_mode="diagnostic")
                replay = run(result["configuration"], root / "data", root / "replay", run_mode="diagnostic")
            self.assertEqual(result["run_mode"], "diagnostic")
            self.assertEqual(result["validation"]["acceptance"], "diagnostic_only")
            self.assertFalse(result["validation"]["source_use"]["documented"])
            self.assertEqual(len(result["validation"]["source_use"]["issues"]), 3)
            self.assertEqual(result["validation"]["authorizations"], {})
            self.assertEqual(result["provenance"]["result_sha256"], replay["provenance"]["result_sha256"])
            self.assertTrue((root / "diagnostic/DIAGNOSTIC-ONLY.txt").exists())
            self.assertIn("DIAGNOSTIC ONLY", (root / "diagnostic/report.html").read_text(encoding="utf-8"))
            self.assertFalse((root / "data/authorizations").exists())
            self.assertEqual(main(["--data-dir", str(root / "data"), "replay", "--run", str(root / "diagnostic"), "--output", str(root / "cli-replay")]), 0)

    def test_diagnostic_still_refuses_missing_bars_and_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = install_fixture(root / "data")
            remove_fixture_authorizations(root / "data")
            config["end"] = "2020-03-02"
            with self.assertRaisesRegex(Refusal, "missing 1 required"):
                run(config, root / "data", root / "missing", run_mode="diagnostic")
            config["end"] = "2020-02-28"
            manifest = json.loads((root / "data/manifests/SPY-latest.json").read_text())
            (root / "data/normalized/SPY" / (manifest["raw_sha256"] + ".json")).write_text("[]")
            with self.assertRaisesRegex(Refusal, "checksum"):
                run(config, root / "data", root / "corrupt", run_mode="diagnostic")

    def test_complete_run_replay_and_required_benchmarks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            c = install_fixture(root / "data")
            first = run(c, root / "data", root / "first")
            second = run(first["configuration"], root / "data", root / "second")
            self.assertEqual(first["provenance"]["result_sha256"], second["provenance"]["result_sha256"])
            self.assertEqual([p["name"] for p in first["portfolios"]], ["volatility", "buy_hold_SPY", "buy_hold_QQQ"])
            self.assertTrue((root / "first/report.html").exists())
            self.assertEqual(main(["--data-dir", str(root / "data"), "replay", "--run", str(root / "first"), "--output", str(root / "cli-replay")]), 0)

    def test_unauthorized_download_fails_before_network(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "permission"):
                download_etf("SPY", Path(directory))

    def test_missing_permission_refuses_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            c = install_fixture(root)
            latest = root / "manifests/SPY-latest.json"
            meta = json.loads(latest.read_text())
            del meta["authorization"]
            latest.write_text(json.dumps(meta))
            with self.assertRaisesRegex(Refusal, "provider"):
                prepare(c, root)

    def test_actual_train_test_isolation_with_adversarial_future(self):
        protocol = {"objective": "cagr", "min_adjustment_days": 1, "min_exposure_episodes": 1,
                    "grid": {"parameters.exit_days": [1, 2]}, "folds": [
                        {"train_start": "2020-01-02", "train_end": "2020-01-24", "test_start": "2020-01-27", "test_end": "2020-02-28"}]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            c = install_fixture(root / "data-a")
            install_fixture(root / "data-b", future_multiplier=10)
            with patch("quanttrade.research.simulate", wraps=simulate) as train_simulator:
                a = chronological(c, root / "data-a", root / "a", protocol)
                for call in train_simulator.call_args_list:
                    self.assertLessEqual(call.args[1]["sessions"][-1], "2020-01-24")
            b = chronological(c, root / "data-b", root / "b", protocol)
            self.assertEqual([r["metrics"] for r in a["rows"]], [r["metrics"] for r in b["rows"]])
            self.assertEqual(a["folds"][0]["selected_trial"], b["folds"][0]["selected_trial"])
            self.assertIsNotNone(a["folds"][0]["selected_trial"])

    def test_sweep_comparison_robustness_and_walkforward(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            c = install_fixture(root / "data")
            results = sweep(c, root / "data", root / "sweep", {"parameters.exit_days": [1, 2]})
            self.assertEqual(results["experiment_count"], 2)
            bh = deepcopy(c)
            bh["strategy"] = "buy_hold"
            compare([c, bh], root / "data", root / "compare")
            scenarios = [
                {"name": "costs", "category": "costs", "changes": {"execution.slippage_bps": 10}},
                {"name": "timing", "category": "timing", "changes": {"execution.delay_sessions": 2}},
                {"name": "parameters", "category": "parameters", "changes": {"parameters.exit_days": 3}},
                {"name": "subperiod", "category": "subperiod", "changes": {"start": "2020-01-15"}}]
            robustness(c, root / "data", root / "robustness", scenarios)
            protocol = {"objective": "cagr", "min_adjustment_days": 1, "min_exposure_episodes": 1,
                        "grid": {"parameters.exit_days": [1, 2]}, "folds": [
                            {"train_start": "2020-01-02", "train_end": "2020-01-17", "test_start": "2020-01-20", "test_end": "2020-01-31"},
                            {"train_start": "2020-01-02", "train_end": "2020-01-31", "test_start": "2020-02-03", "test_end": "2020-02-28"}]}
            result = chronological(c, root / "data", root / "walk", protocol)
            self.assertEqual(len(result["folds"]), 2)
            self.assertIn("fresh account", result["account_continuity"])
