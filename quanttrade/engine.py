"""Deterministic completed-daily-signal / later-session execution simulation."""
from datetime import date
from .accounting import Portfolio, TargetIntent
from .strategy import DailyStrategy
from .metrics import calculate


def signal_level(c, bundle, day):
    names = ("VIX", "VXN") if c["signal"] == "max(VIX,VXN)" else (c["signal"],)
    return max(bundle["data"][s][day]["close"] for s in names)


def simulate(c, bundle, benchmark=None):
    assets = {benchmark: 1.0} if benchmark else c["assets"]
    buy_hold = benchmark is not None or c["strategy"] == "buy_hold"
    portfolio = Portfolio(float(c["initial_cash_usd"]))
    strategy = DailyStrategy(c)
    if not buy_hold:
        strategy.warmup([signal_level(c, bundle, d) for d in bundle["warmup"]])
    pending = [TargetIntent("initial", "precommitted_initial_allocation", 0,
                            1.0 if buy_hold else c["initial_exposure"], "initial allocation")]
    equity, fills, attempts, decisions = [], [], [], []
    prior_date = None
    for index, day in enumerate(bundle["sessions"]):
        bars = {s: bundle["data"][s][day] for s in assets}
        interest = 0.0
        if prior_date:
            elapsed = (date.fromisoformat(day) - date.fromisoformat(prior_date)).days
            interest = portfolio.cash * ((1 + c["execution"]["cash_rate_annual"]) ** (elapsed / 365) - 1)
            portfolio.cash += interest
        portfolio.settle(index)
        portfolio.corporate_actions(day, bars)
        due = [intent for intent in pending if intent.execute_index == index]
        if len(due) > 1:
            raise ArithmeticError("more than one exposure adjustment in a session")
        for intent in due:
            prices = {s: bars[s][c["execution"]["price"]] for s in assets}
            new_fills, new_attempts = portfolio.rebalance(intent, index, day, prices, assets, c["execution"])
            for fill in new_fills:
                fill["execution_timestamp_utc"] = bundle["clocks"][day][c["execution"]["price"]]
            fills.extend(new_fills)
            attempts.extend(new_attempts)
        pending = [intent for intent in pending if intent.execute_index > index]
        if not buy_hold:
            level = signal_level(c, bundle, day)
            before = strategy.snapshot()
            target, reason = strategy.decide(level)
            decision_id = f"decision-{index:06}"
            execute_index = index + c["execution"]["delay_sessions"]
            if target is not None:
                pending.append(TargetIntent(decision_id, day, execute_index, target, reason))
            decisions.append({"date": day, "decision_id": decision_id, "signal": c["signal"], "level": level,
                              "assumed_available_at": f"{day}T23:59:59 America/New_York",
                              "target": target, "reason": reason, "state_before": before, "state_after": strategy.snapshot(),
                              "execution_date": bundle["sessions"][execute_index] if execute_index < len(bundle["sessions"]) and target is not None else None,
                              "status": "no_adjustment" if target is None else "scheduled" if execute_index < len(bundle["sessions"]) else "beyond_test_end_unexecuted"})
        closing = {s: bars[s]["close"] for s in assets}
        nav = portfolio.value(closing)
        invested = sum(q * closing[s] for s, q in portfolio.positions.items())
        equity.append({"date": day, "nav_usd": nav, "settled_cash_usd": portfolio.cash,
                       "unsettled_cash_usd": sum(v for _, v in portfolio.unsettled),
                       "distribution_receivables_usd": portfolio.receivables,
                       "interest_usd": interest, "invested_usd": invested,
                       "exposure": invested / nav, "cash_allocation": (nav - invested) / nav,
                       **{f"shares_{s}": portfolio.positions.get(s, 0.0) for s in sorted(assets)}})
        prior_date = day
    metrics = calculate(equity, fills, c["initial_cash_usd"], c["metrics"])
    return {"name": f"buy_hold_{benchmark}" if benchmark else c["strategy"], "equity": equity, "fills": fills,
            "attempts": attempts, "decisions": decisions, "distributions": portfolio.distributions,
            "metrics": metrics, "final_positions": portfolio.positions,
            "pending_intents": [vars(intent) for intent in pending],
            "ending_policy": "mark to market at last close, no liquidation"}
