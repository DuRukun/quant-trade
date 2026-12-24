"""Deterministic completed-daily-signal / later-session execution simulation."""
from datetime import date
from .accounting import CashDeploymentIntent, Portfolio, TargetIntent
from .composite import CompositeStrategy
from .config import signal_symbols
from .strategy import DailyStrategy
from .metrics import calculate


def signal_level(c, bundle, day):
    return max(bundle["data"][s][day]["close"] for s in signal_symbols(c))


def basket_gross_return(assets, bars, previous_closes):
    # Reinvest ex-date distributions at the close in the signal index only.
    # Distributions are per post-split share, as in the portfolio ledger.
    return sum(weight * (bars[s]["split"] or 1) * (bars[s]["close"] + bars[s]["dividend"] + bars[s]["capital_gain"])
               / previous_closes[s] for s, weight in assets.items())


def simulate(c, bundle, benchmark=None, *, stock_rule=None):
    assets = {benchmark: 1.0} if benchmark else c["assets"]
    buy_hold = benchmark is not None or (stock_rule is None and c["strategy"] == "buy_hold")
    portfolio = Portfolio(float(c["initial_cash_usd"]))
    composite = not buy_hold and c["strategy"] == "composite"
    initial_target = 1.0 if buy_hold else c["initial_exposure"]
    if stock_rule is not None:
        symbol, = assets
        for day in bundle["warmup"]:
            stock_rule.observe(bundle["data"][symbol][day])
    elif composite:
        p = c["parameters"]["composite"]
        strategy = CompositeStrategy(p, c["metrics"]["annualization_sessions"])
        initial_target = max(initial_target, p["minimum_exposure"])
        indices = signal_symbols(c)
        previous_closes = {}
        for day in bundle["warmup"]:
            bars = {s: bundle["data"][s][day] for s in assets}
            gross = basket_gross_return(assets, bars, previous_closes) if previous_closes else 1.0
            level = bundle["data"]["VIX"][day]["close"] if p["vix_weight"] else None
            strategy.warmup(gross, level)
            previous_closes = {s: bars[s]["close"] for s in assets}
    elif not buy_hold:
        strategy = DailyStrategy(c)
        strategy.warmup([signal_level(c, bundle, d) for d in bundle["warmup"]])
    pending = [TargetIntent("initial", "precommitted_initial_allocation", 0,
                            initial_target, "initial allocation")]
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
            execute = portfolio.deploy_cash if isinstance(intent, CashDeploymentIntent) else portfolio.rebalance
            new_fills, new_attempts = execute(intent, index, day, prices, assets, c["execution"])
            for fill in new_fills:
                fill["execution_timestamp_utc"] = bundle["clocks"][day][c["execution"]["price"]]
            fills.extend(new_fills)
            attempts.extend(new_attempts)
        pending = [intent for intent in pending if intent.execute_index > index]
        closing = {s: bars[s]["close"] for s in assets}
        nav = portfolio.value(closing)
        invested = sum(q * closing[s] for s, q in portfolio.positions.items())
        if not buy_hold:
            decision_id = f"decision-{index:06}"
            execute_index = index + c["execution"]["delay_sessions"]
            intent = None
            if stock_rule is not None:
                level = stock_rule.observe(bars[symbol])
                target, reason = stock_rule.decide(invested > 0)
                details = {"signal": stock_rule.mode, "average": stock_rule.average}
            elif composite:
                level = bundle["data"]["VIX"][day]["close"] if indices else None
                term = bundle["data"]["VIX3M"][day]["close"] if "VIX3M" in indices else None
                gross = basket_gross_return(assets, bars, previous_closes)
                target, reason, components = strategy.decide(gross, level, term, invested / nav)
                previous_closes = closing
                details = {"components": components}
                if components.get("extreme_vix_buy_signal"):
                    target = None
                    if any(isinstance(order, CashDeploymentIntent) for order in pending):
                        reason = "previous cash deployment still pending"
                    else:
                        reason = "extreme VIX cash deployment"
                        intent = CashDeploymentIntent(decision_id, day, execute_index, reason)
                        details["action"] = "deploy_settled_cash"
                elif target is not None and pending:
                    target, reason = None, "previous target still pending"
            else:
                level = signal_level(c, bundle, day)
                before = strategy.snapshot()
                target, reason = strategy.decide(level)
                details = {"state_before": before, "state_after": strategy.snapshot()}
            if target is not None:
                intent = TargetIntent(decision_id, day, execute_index, target, reason)
            if intent is not None:
                pending.append(intent)
            decisions.append({"date": day, "decision_id": decision_id, "signal": "composite" if composite else c["signal"], "level": level,
                              "assumed_available_at": f"{day}T23:59:59 America/New_York",
                              "target": target, "reason": reason, **details,
                              "execution_date": bundle["sessions"][execute_index] if execute_index < len(bundle["sessions"]) and intent is not None else None,
                              "status": "no_adjustment" if intent is None else "scheduled" if execute_index < len(bundle["sessions"]) else "beyond_test_end_unexecuted"})
        equity.append({"date": day, "nav_usd": nav, "settled_cash_usd": portfolio.cash,
                       "unsettled_cash_usd": sum(v for _, v in portfolio.unsettled),
                       "distribution_receivables_usd": portfolio.receivables,
                       "interest_usd": interest, "invested_usd": invested,
                       "exposure": invested / nav, "cash_allocation": (nav - invested) / nav,
                       **{f"shares_{s}": portfolio.positions.get(s, 0.0) for s in sorted(assets)}})
        prior_date = day
    metrics = calculate(equity, fills, c["initial_cash_usd"], c["metrics"])
    name = stock_rule.mode if stock_rule is not None else f"buy_hold_{benchmark}" if benchmark else c["strategy"]
    return {"name": name, "equity": equity, "fills": fills,
            "attempts": attempts, "decisions": decisions, "distributions": portfolio.distributions,
            "metrics": metrics, "final_positions": portfolio.positions,
            "pending_intents": [vars(intent) for intent in pending],
            "ending_policy": "mark to market at last close, no liquidation"}
