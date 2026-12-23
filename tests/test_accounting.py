"""Synthetic fixtures test accounting only; they are not market evidence."""
from copy import deepcopy
import unittest
from quanttrade.accounting import CashDeploymentIntent, Portfolio, TargetIntent
from quanttrade.config import DEFAULT
from quanttrade.engine import simulate
from quanttrade.metrics import calculate
from quanttrade.calendar import sessions, timestamps


def fixture():
    c = deepcopy(DEFAULT)
    c.update(start="2020-01-02", end="2020-01-10", assets={"SPY": 1.0}, benchmarks=["SPY"], warmup_sessions=2)
    c["parameters"].update(exit_days=2)
    c["execution"].update(slippage_bps=0, spread_bps=0)
    days = sessions(c["start"], c["end"])
    prior = ["2019-12-30", "2019-12-31"]
    bundle = {"sessions": days, "warmup": prior, "clocks": timestamps(c["start"], c["end"]),
              "data": {"SPY": {}, "VIX": {}}}
    for d in prior + days:
        bundle["data"]["VIX"][d] = {"close": 65 if d == days[0] else 25}
        bundle["data"]["SPY"][d] = {"open": 100.0, "high": 110.0, "low": 90.0, "close": 100.0,
                                    "dividend": 0.0, "split": 0.0, "capital_gain": 0.0}
    return c, bundle


class AccountingTests(unittest.TestCase):
    def test_cash_interest_uses_calendar_day_gaps(self):
        c, bundle = fixture()
        bundle["sessions"] = ["2020-01-03", "2020-01-06"]
        for r in bundle["data"]["VIX"].values():
            r["close"] = 25
        c["execution"]["cash_rate_annual"] = .1
        result = simulate(c, bundle)
        self.assertEqual(result["equity"][0]["nav_usd"], c["initial_cash_usd"])
        self.assertAlmostEqual(result["equity"][-1]["nav_usd"], c["initial_cash_usd"] * 1.1 ** (3/365))

    def test_no_same_day_signal_fill_or_future_signal_lookahead(self):
        c, bundle = fixture()
        result = simulate(c, bundle)
        self.assertEqual(result["fills"][0]["date"], bundle["sessions"][1])
        self.assertEqual(result["fills"][0]["signal_date"], bundle["sessions"][0])
        future = deepcopy(bundle)
        for d in bundle["sessions"][3:]:
            future["data"]["VIX"][d]["close"] = 19
        changed = simulate(c, future)
        self.assertEqual(result["equity"][:3], changed["equity"][:3])
        self.assertEqual(result["decisions"][:3], changed["decisions"][:3])

    def test_next_open_price_is_not_signal_close_price(self):
        c, bundle = fixture()
        bundle["data"]["SPY"][bundle["sessions"][1]]["open"] = 150
        result = simulate(c, bundle)
        self.assertEqual(result["fills"][0]["fill_price"], 150)

    def test_dividend_entitlement_and_split_no_double_counting(self):
        p = Portfolio(0, {"SPY": 10})
        p.corporate_actions("synthetic", {"SPY": {"split": 2, "dividend": 1}})
        self.assertEqual(p.positions["SPY"], 20)
        self.assertEqual(p.receivables, 20)
        self.assertEqual(p.cash, 0)
        self.assertEqual(p.value({"SPY": 49}), 1000)  # 10*100 before, then 2:1 and $1/share ex-dividend

    def test_ex_date_buyer_has_no_entitlement(self):
        c, bundle = fixture()
        bundle["data"]["SPY"][bundle["sessions"][1]]["dividend"] = 10
        result = simulate(c, bundle)
        self.assertEqual(result["distributions"], [])
        self.assertGreater(result["final_positions"]["SPY"], 0)  # no end liquidation

    def test_cash_fees_and_settlement_prevent_borrowing(self):
        c, _ = fixture()
        e = c["execution"]
        e.update(commission_usd=1, slippage_bps=100, spread_bps=20)
        p = Portfolio(1000)
        buy = TargetIntent("b", "synthetic", 0, 1, "buy")
        fills, _ = p.rebalance(buy, 0, "synthetic", {"SPY": 100}, {"SPY": 1}, e)
        self.assertEqual(fills[0]["quantity"], 9)
        self.assertGreaterEqual(p.cash, 0)
        sell = TargetIntent("s", "synthetic", 1, 0, "sell")
        p.rebalance(sell, 1, "synthetic", {"SPY": 100}, {"SPY": 1}, e)
        before = p.cash
        _, attempts = p.rebalance(buy, 1, "synthetic", {"SPY": 100}, {"SPY": 1}, e)
        self.assertEqual(p.cash, before)
        self.assertEqual(attempts[0]["status"], "unfilled_insufficient_settled_cash")
        p.settle(3)
        self.assertEqual(p.cash, before)
        p.settle(4)
        self.assertGreater(p.cash, before)

    def test_fractional_shares_cash_limit(self):
        c, _ = fixture()
        c["execution"]["fractional"] = True
        p = Portfolio(99)
        fills, _ = p.rebalance(TargetIntent("b", "synthetic", 0, 1, "buy"), 0, "synthetic", {"SPY": 100}, {"SPY": 1}, c["execution"])
        self.assertAlmostEqual(fills[0]["quantity"], .99)
        self.assertGreaterEqual(p.cash, 0)

    def test_extreme_deployment_spends_only_settled_cash_and_never_sells(self):
        c, _ = fixture()
        c["execution"].update(commission_usd=2, slippage_bps=5, spread_bps=2, fractional=True)
        p = Portfolio(1000, positions={"QQQ": 20}, unsettled=[(4, 500)], receivables=100)
        intent = CashDeploymentIntent("spike", "2020-01-02", 1, "extreme VIX cash deployment")
        fills, attempts = p.deploy_cash(intent, 1, "2020-01-03", {"QQQ": 300, "SPY": 100},
                                        {"QQQ": .5, "SPY": .5}, c["execution"])
        self.assertFalse(attempts)
        self.assertEqual(len(fills), 2)
        self.assertTrue(all(f["quantity"] > 0 for f in fills))
        for fill in fills:
            self.assertAlmostEqual(fill["notional_usd"] + fill["commission_usd"], 500)
        self.assertAlmostEqual(p.cash, 0)
        self.assertEqual(p.unsettled, [(4, 500)])
        self.assertEqual(p.receivables, 100)

    def test_deterministic_replay_and_no_final_liquidation(self):
        c, bundle = fixture()
        self.assertEqual(simulate(c, bundle), simulate(c, bundle))
        self.assertGreater(simulate(c, bundle)["final_positions"]["SPY"], 0)

    def test_idle_periods_and_undefined_ratios(self):
        c, bundle = fixture()
        for row in bundle["data"]["VIX"].values():
            row["close"] = 25
        result = simulate(c, bundle)
        self.assertEqual(len(result["equity"]), len(bundle["sessions"]))
        self.assertIsNone(result["metrics"]["sharpe"])
        self.assertIsNone(result["metrics"]["sortino"])
        self.assertIsNone(result["metrics"]["calmar"])
        self.assertEqual(result["metrics"]["annualized_gross_turnover"], 0)

    def test_comparison_metrics_match_trade_ledger(self):
        c, bundle = fixture()
        c["execution"].update(commission_usd=1, slippage_bps=5, spread_bps=2)
        result = simulate(c, bundle)
        metrics = result["metrics"]
        mean_nav = sum(row["nav_usd"] for row in result["equity"]) / len(result["equity"])
        friction = sum(fill["commission_usd"] + fill["slippage_usd"] + fill["spread_usd"] for fill in result["fills"])
        traded = sum(fill["notional_usd"] for fill in result["fills"])
        self.assertAlmostEqual(metrics["calmar"], metrics["cagr"] / -metrics["maximum_drawdown"])
        self.assertAlmostEqual(metrics["annualized_gross_turnover"], traded / mean_nav / metrics["duration_years"])
        self.assertAlmostEqual(metrics["total_friction_to_average_nav"], friction / mean_nav)


class CalendarTests(unittest.TestCase):
    def test_holiday_short_session_and_dst(self):
        self.assertEqual(sessions("2020-07-03", "2020-07-06"), ["2020-07-06"])
        self.assertTrue(timestamps("2020-11-27", "2020-11-27")["2020-11-27"]["close"].startswith("2020-11-27T18:00"))
        self.assertIn("14:30", timestamps("2020-03-06", "2020-03-06")["2020-03-06"]["open"])
        self.assertIn("13:30", timestamps("2020-03-09", "2020-03-09")["2020-03-09"]["open"])
