"""Single-stock research rules and offline backtests."""
from collections import deque
from copy import deepcopy
from math import isfinite
from statistics import fmean

from .calendar import sessions
from .config import DEFAULT, validate
from .engine import simulate
from .equities import resolve_symbol
from .market import load_snapshot
from .validation import prepare


class StockRule:
    """Consume completed bars. Only actual positions start the holding clock."""

    def __init__(self, mode, window, band, size, hold, stop):
        self.mode = mode
        self.levels = deque(maxlen=window)
        self.band, self.size, self.hold, self.stop = band, size, hold, stop
        self.previous = None
        self.held = self.peak = 0

    def observe(self, bar):
        close = bar["close"]
        level = 100.0
        if self.previous is not None:
            level = self.levels[-1] * (bar["split"] or 1) * (
                close + bar["dividend"] + bar["capital_gain"]) / self.previous
        self.previous = close
        self.levels.append(level)
        return level

    @property
    def average(self):
        return fmean(self.levels)

    def decide(self, invested):
        if len(self.levels) < self.levels.maxlen:
            raise ValueError("Insufficient stock history")
        level = self.levels[-1]
        gap = level / self.average - 1
        trend = self.mode == "trend"
        if not invested:
            self.held = self.peak = 0
            if (gap > self.band if trend else gap < -self.band):
                return self.size, "Trend entry" if trend else "Pullback entry"
            return None, "Waiting for entry"
        self.held += 1
        self.peak = max(self.peak, level)
        if self.stop and level <= self.peak * (1 - self.stop):
            return 0.0, "Trailing stop"
        if self.held >= self.hold and (gap < 0 if trend else gap >= 0):
            return 0.0, "Trend exit" if trend else "Recovery exit"
        return None, "Hold"


def stock_window(root, symbol, window):
    """Suggest dates only. The submitted interval always undergoes full validation."""
    symbol = resolve_symbol(symbol)
    if type(window) is not int or not 5 <= window <= 250:
        raise ValueError("Moving average must cover 5–250 sessions")
    rows, meta = load_snapshot(root, symbol)
    split = meta.get("last_split") if meta.get("price_basis") != "unadjusted" else None
    observed = {r["date"] for r in rows}
    days = sessions(max(meta["first_date"], split or meta["first_date"]), meta["last_date"])
    run, longest = [], []
    for day in days:
        if day not in observed or (split and day <= split):
            run = []
        else:
            run.append(day)
            if len(run) >= len(longest):
                longest = run
    if len(longest) < window + 2:
        raise ValueError(f"{symbol} has too few continuous sessions for this warm-up. Try a shorter average.")
    return {"start": longest[window], "end": longest[-1], "last_split": split}


def stock_test(root, params):
    limits = {"window": (5, 250), "hold": (1, 252), "size": (1, 100),
              "band": (0, 50), "stop": (0, 99), "cash": (1, 1e10)}
    if set(params) != {*limits, "symbol", "mode", "start", "end"}:
        raise ValueError("Unexpected or missing stock settings")
    for key, (low, high) in limits.items():
        value = params[key]
        if (type(value) not in (int, float) or not low <= value <= high or not isfinite(value)
                or key in ("window", "hold") and type(value) is not int):
            raise ValueError(f"Invalid {key}. Expected {low} to {high}.")
    if params["mode"] not in ("trend", "pullback") or not isinstance(params["symbol"], str):
        raise ValueError("Unknown stock or rule")
    symbol = resolve_symbol(params["symbol"])
    # Use the shared single-asset execution settings without any ETF or VIX inputs.
    config = deepcopy(DEFAULT)
    config.update(strategy="buy_hold", assets={symbol: 1.0}, benchmarks=[symbol],
                  initial_cash_usd=params["cash"], start=params["start"], end=params["end"],
                  warmup_sessions=params["window"])
    config = validate(config)
    bundle = prepare(config, root, warmup_assets=True)
    rule = StockRule(params["mode"], params["window"], params["band"]/100,
                     params["size"]/100, params["hold"], params["stop"]/100)
    active = simulate(config, bundle, stock_rule=rule)
    passive = simulate(config, bundle, benchmark=symbol)
    reasons = {d["decision_id"]: d["reason"] for d in active["decisions"]}
    trades = [dict(fill, reason=reasons[fill["decision_id"]]) for fill in active["fills"]]
    portfolios = []
    for name, result in (("Trend following" if rule.mode == "trend" else "Mean reversion", active),
                         (f"Buy & hold {symbol}", passive)):
        portfolios.append({"name": name, "metrics": result["metrics"],
                           "equity": [{k: row[k] for k in ("date", "nav_usd", "drawdown", "exposure")}
                                      for row in result["equity"]]})
    return {"settings": params, "portfolios": portfolios, "trades": trades,
            "validation": bundle["validation"], "execution": config["execution"],
            "provider": bundle["metadata"][symbol]["provider"]}
