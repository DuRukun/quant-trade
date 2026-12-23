"""Synthetic inputs for timing, corporate-action and signal dependency checks."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from quanttrade.calendar import sessions
from quanttrade.composite import CompositeStrategy, DEFAULT_COMPOSITE
from quanttrade.config import composite_example, validate
from quanttrade.engine import basket_gross_return, simulate
from quanttrade.market import import_csv
from quanttrade.preview import PreviewCache
from quanttrade.research import compare
from quanttrade.validation import Refusal, prepare
from test_workflows import install_fixture, remove_fixture_authorizations


def config():
    c = composite_example()
    c.update(start="2020-01-02", end="2020-02-28")
    return c


class CompositeTests(unittest.TestCase):
    def test_example_and_discrete_parameters(self):
        example = json.loads((Path(__file__).resolve().parents[1] / "examples/composite.json").read_text())
        self.assertEqual(validate(example), composite_example())
        for key, bad in (("vix_weight", 0.20), ("mean_reversion_weight", 0.31), ("overheat_reduction_weight", .17),
                         ("vix_peak_sessions", 187), ("minimum_exposure", .23)):
            with self.subTest(key=key):
                c = config()
                c["parameters"]["composite"][key] = bad
                with self.assertRaisesRegex(ValueError, key):
                    validate(c)
        c = config()
        c["warmup_sessions"] = 199
        with self.assertRaisesRegex(ValueError, "at least 200"):
            validate(c)

    def test_saved_configuration_defaults_to_zero_minimum(self):
        original = config()
        for key in ("minimum_exposure", "overheat_reduction_weight", "extreme_vix_buy", "extreme_vix_threshold", "extreme_vix_cooldown"):
            del original["parameters"]["composite"][key]
        self.assertEqual(validate(original), config())
        self.assertNotIn("minimum_exposure", original["parameters"]["composite"])

    def test_extreme_vix_threshold_spell_and_minimum_spacing(self):
        s = CompositeStrategy({**DEFAULT_COMPOSITE, "extreme_vix_buy": True, "extreme_vix_cooldown": 3}, 252)
        levels = [60, 61, 60, 62, 63, 70, 70, 70, 60, 61, 65, 70]
        self.assertEqual([i for i, level in enumerate(levels) if s.extreme_vix_signal(level)], [1, 4, 9])

    def test_total_return_reinvests_split_and_distributions_in_signal_only(self):
        bars = {"SPY": {"close": 49, "split": 2, "dividend": 0.75, "capital_gain": 0.25, "adjusted_close": 5},
                "QQQ": {"close": 105, "split": 0, "dividend": 0, "capital_gain": 0}}
        self.assertAlmostEqual(basket_gross_return({"SPY": .5, "QQQ": .5}, bars, {"SPY": 100, "QQQ": 100}), 1.025)

    def test_vix_requires_inversion_and_recovery_then_holds_and_cools(self):
        p = {**DEFAULT_COMPOSITE, "vix_mode": "term_structure"}
        s = CompositeStrategy(p, 252)
        for vix in [40] * 9 + [50]:
            s.warmup(1.01, vix)
        self.assertEqual(s.vix_signal(44, 44)[:2], (-1, "brake"))
        self.assertEqual(s.vix_signal(43, 30)[:2], (1, "confirmed_boost"))
        for _ in range(p["vix_hold_sessions"] - 1):
            self.assertEqual(s.vix_signal(42, 48)[:2], (1, "holding_boost"))
        for _ in range(p["vix_cooldown_sessions"]):
            self.assertEqual(s.vix_signal(41, 20)[:2], (-1, "cooldown"))
        self.assertEqual(s.vix_signal(40, 20)[:2], (-1, "brake"))  # Flat recent history cannot satisfy the drop.

    def test_trend_gate_extreme_exception_and_deadband_use_actual_exposure(self):
        p = {**DEFAULT_COMPOSITE, "vix_weight": 0, "target_volatility": 0, "smoothing_sessions": 1}
        s = CompositeStrategy(p, 252)
        for _ in range(200):
            s.warmup(.995, None)
        target, _, components = s.decide(.995, None, None, .24)
        self.assertTrue(components["reversion_gated"])
        self.assertAlmostEqual(components["smoothed_target"], .20)
        self.assertIsNone(target)
        target, _, components = s.decide(.8, None, None, .24)
        self.assertFalse(components["reversion_gated"])
        self.assertAlmostEqual(target, .50)

    def test_overheat_weight_changes_only_negative_mean_reversion(self):
        p = {**DEFAULT_COMPOSITE, "vix_weight": 0, "target_volatility": 0, "smoothing_sessions": 1}
        symmetric = CompositeStrategy(p, 252)
        asymmetric = CompositeStrategy({**p, "overheat_reduction_weight": .15}, 252)
        for s in (symmetric, asymmetric):
            for _ in range(200):
                s.warmup(1.005, None)
        _, _, original = symmetric.decide(1.005, None, None, .5)
        _, _, changed = asymmetric.decide(1.005, None, None, .5)
        self.assertLess(changed["reversion_score"], 0)
        self.assertAlmostEqual(changed["raw_exposure"] - original["raw_exposure"], -.15 * changed["reversion_score"])
        _, _, original = symmetric.decide(.85, None, None, .5)
        _, _, changed = asymmetric.decide(.85, None, None, .5)
        self.assertGreater(changed["reversion_score"], 0)
        self.assertFalse(changed["reversion_gated"])
        self.assertEqual(changed["raw_exposure"], original["raw_exposure"])

    def test_minimum_applies_after_risk_scaling_and_uses_the_same_deadband(self):
        p = {**DEFAULT_COMPOSITE, "minimum_exposure": .35}
        strategy = CompositeStrategy(p, 252)
        for _ in range(100):
            strategy.warmup(1.12, 40)
            strategy.warmup(.89, 40)
        target, _, components = strategy.decide(.89, 40, None, .10)
        self.assertLess(components["raw_exposure"] * components["volatility_scale"], .35)
        self.assertEqual(components["smoothed_target"], .35)
        self.assertEqual(target, .35)
        target, reason, _ = strategy.decide(.89, 40, None, .33)
        self.assertIsNone(target)
        self.assertEqual(reason, "within exposure deadband")

    def test_initial_target_is_at_least_the_floor_and_precommitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_fixture(root, coverage_start="2019-02-01")
            c = config()
            c["parameters"]["composite"]["minimum_exposure"] = .30
            bundle = prepare(c, root)
            for initial, expected in ((0, .30), (.40, .40)):
                with self.subTest(initial=initial):
                    c["initial_exposure"] = initial
                    result = simulate(c, bundle)
                    self.assertAlmostEqual(result["equity"][0]["exposure"], expected, delta=.003)
                    self.assertEqual(result["fills"][0]["signal_date"], "precommitted_initial_allocation")
                    self.assertTrue(all(d["components"]["smoothed_target"] >= .30 for d in result["decisions"]))

    def test_future_bars_do_not_change_prior_decisions_and_fill_is_later(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            install_fixture(a, coverage_start="2019-02-01")
            install_fixture(b, future_multiplier=10, coverage_start="2019-02-01")
            c = config()
            first = simulate(c, prepare(c, a))
            revised = simulate(c, prepare(c, b))
            self.assertEqual([d for d in first["decisions"] if d["date"] < "2020-01-27"],
                             [d for d in revised["decisions"] if d["date"] < "2020-01-27"])
            self.assertEqual(first["decisions"][0]["execution_date"], "2020-01-03")
            self.assertEqual(first["fills"][0]["date"], "2020-01-03")
            self.assertEqual(first["fills"][0]["signal_date"], "2020-01-02")

    def test_extreme_deployment_uses_next_open_and_regular_rebalance_resumes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_fixture(root, coverage_start="2019-02-01")
            c = config()
            c["assets"] = {"QQQ": 1}
            c["parameters"]["composite"].update(extreme_vix_buy=True, vix_weight=0, vix_mode="term_structure",
                                                 trend_weight=0, mean_reversion_weight=0, minimum_exposure=.50)
            c["execution"]["fractional"] = True
            bundle = prepare(c, root)
            self.assertNotIn("VIX3M", bundle["data"])
            self.assertNotIn(bundle["warmup"][-1], bundle["data"]["VIX"])
            first, following, third = bundle["sessions"][:3]
            for day in bundle["sessions"]:
                bundle["data"]["VIX"][day]["close"] = 65
            result = simulate(c, bundle)
            deployments = [d for d in result["decisions"] if d.get("action") == "deploy_settled_cash"]
            self.assertEqual(len(deployments), 1)
            decision = deployments[0]
            self.assertEqual((decision["date"], decision["execution_date"]), (first, following))
            self.assertEqual(decision["components"]["vix_score"], 0)
            fill = next(f for f in result["fills"] if f["decision_id"] == decision["decision_id"])
            self.assertEqual((fill["date"], fill["reference_price"]), (following, bundle["data"]["QQQ"][following]["open"]))
            self.assertAlmostEqual(result["equity"][1]["settled_cash_usd"], 0)
            self.assertTrue(any(f["date"] == third and f["quantity"] < 0 for f in result["fills"]))

    def test_preview_refuses_missing_term_structure_and_requires_etf_warmup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_fixture(root, coverage_start="2019-02-01")
            cache = PreviewCache()
            c = config()
            self.assertEqual(cache.calculate(c, root)["portfolios"][0]["name"], "composite")
            c["parameters"]["composite"]["vix_mode"] = "term_structure"
            with self.assertRaisesRegex(Refusal, "missing VIX3M snapshot"):
                cache.calculate(c, root)
            index_meta = json.loads((root / "manifests/VIX-latest.json").read_text())
            source = {k: index_meta[k] for k in ("provider", "source_url", "retrieved_utc", "authorization", "price_basis")}
            term_path = root / "term.csv"
            term_rows = [f"{day},25" for day in sessions(c["start"], c["end"])]
            term_path.write_text("date,close\n" + "\n".join(term_rows) + "\n", encoding="utf-8")
            manifest = import_csv("VIX3M", root, term_path, source)
            self.assertEqual(manifest["first_date"], c["start"])
            self.assertIn("VIX3M", cache.calculate(c, root)["configuration"]["snapshot_ids"])
            term_path.write_text("date,close\n" + "\n".join(term_rows[1:]) + "\n", encoding="utf-8")
            import_csv("VIX3M", root, term_path, source)
            with self.assertRaisesRegex(Refusal, "VIX3M: missing 1 required sessions.*2020-01-02"):
                cache.calculate(c, root)
            term_path.write_text("date,close\n2020-01-02,0\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "finite positive closing levels"):
                import_csv("VIX3M", root, term_path, source)
            c["parameters"]["composite"]["vix_weight"] = 0
            self.assertNotIn("VIX", cache.calculate(c, root)["configuration"]["snapshot_ids"])
            rows = (root / "SPY.csv").read_text().splitlines()
            (root / "SPY.csv").write_text("\n".join(row for row in rows if not row.startswith("2019-12-05,")) + "\n")
            import_csv("SPY", root, root / "SPY.csv", source)
            with self.assertRaisesRegex(Refusal, "SPY: missing 1 required sessions.*2019-12-05"):
                prepare(c, root)

    def test_diagnostic_comparison_preserves_source_refusals_in_research(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            baseline = install_fixture(root / "data", coverage_start="2019-02-01")
            remove_fixture_authorizations(root / "data")
            with self.assertRaises(Refusal):
                compare([baseline, config()], root / "data", root / "research")
            result = compare([baseline, config()], root / "data", root / "demo", run_mode="diagnostic")
            self.assertEqual(result["run_mode"], "diagnostic")
            self.assertTrue(all(not r["validation"]["source_use"]["documented"] for r in result["rows"]))
            self.assertIn("DIAGNOSTIC ONLY", (root / "demo/report.html").read_text(encoding="utf-8"))
