"""Schema version 1. JSON rejects unknown fields and requires explicit units."""
import json
import math
from copy import deepcopy
from datetime import date
from pathlib import Path
from .strategy import Config

DEFAULT = {
    "schema_version": 1, "illustrative": True, "start": "2005-01-03", "end": "2025-12-31",
    "initial_cash_usd": 100000, "assets": {"SPY": 0.5, "QQQ": 0.5}, "benchmarks": ["SPY", "QQQ"],
    "signal": "VIX", "strategy": "volatility", "initial_exposure": 0.0,
    "parameters": {"thresholds": [30, 45, 60], "targets": [0.25, 0.5, 0.75],
                   "exit_level": 20, "exit_days": 5, "baseline": 0.0,
                   "trigger": "level", "sizing": "target", "jump": "highest",
                   "reset": "exit", "reduction": 1.0, "cooldown_days": 0},
    "execution": {"delay_sessions": 1, "price": "open", "fractional": False,
                  "minimum_trade_usd": 1.0, "commission_usd": 0.0,
                  "slippage_bps": 5.0, "spread_bps": 2.0, "settlement_sessions": 3,
                  "cash_rate_annual": 0.0, "distributions": "receivable_only"},
    "metrics": {"annualization_sessions": 252, "reference_return_annual": 0.0},
    "warmup_sessions": 20, "missing_signal": "refuse", "max_adjustments_per_session": 1,
    "snapshot_ids": {}, "notes": "Illustrative research settings; not user-approved investment rules."
}


def validate(config):
    if not isinstance(config, dict):
        raise ValueError("configuration must be a JSON object")
    c = deepcopy(config)
    if set(c) != set(DEFAULT):
        raise ValueError(f"configuration fields differ: {sorted(set(c) ^ set(DEFAULT))}")
    if c["schema_version"] != 1:
        raise ValueError("unsupported schema_version")
    for key in ("execution", "parameters", "metrics"):
        if not isinstance(c[key], dict) or set(c[key]) != set(DEFAULT[key]):
            raise ValueError(f"unknown or missing {key} fields")
    if not isinstance(c["illustrative"], bool) or not isinstance(c["notes"], str):
        raise ValueError("illustrative must be boolean; notes must be text")
    start, end = date.fromisoformat(c["start"]), date.fromisoformat(c["end"])
    if start >= end:
        raise ValueError("start must precede end; both are inclusive calendar dates")
    if not isinstance(c["assets"], dict) or not c["assets"] or set(c["assets"]) - {"SPY", "QQQ"}:
        raise ValueError("verified identity catalog currently supports SPY and QQQ only")
    def number(v, minimum=0, maximum=None):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= minimum and (maximum is None or v <= maximum)
    if not all(number(v, 0, 1) and v > 0 for v in c["assets"].values()) or abs(sum(c["assets"].values()) - 1) > 1e-9:
        raise ValueError("asset weights must be positive and sum to one")
    if not isinstance(c["benchmarks"], list) or not c["benchmarks"] or len(set(c["benchmarks"])) != len(c["benchmarks"]) or set(c["benchmarks"]) - {"SPY", "QQQ"}:
        raise ValueError("at least one unique SPY/QQQ buy-and-hold benchmark is required")
    if c["signal"] not in ("VIX", "VXN", "max(VIX,VXN)") or c["strategy"] not in ("volatility", "buy_hold"):
        raise ValueError("unsupported signal or strategy")
    if not number(c["initial_cash_usd"]) or c["initial_cash_usd"] <= 0 or not number(c["initial_exposure"], 0, 1):
        raise ValueError("capital must be positive and exposure must be in [0,1]")
    p = c["parameters"]
    if any(not isinstance(p[k], list) or not p[k] or not all(number(v) for v in p[k]) for k in ("thresholds", "targets")):
        raise ValueError("thresholds and targets must be nonempty numeric lists")
    if not number(p["exit_level"]) or p["exit_level"] == 0 or not number(p["baseline"], 0, 1):
        raise ValueError("exit_level must be positive; baseline must be in [0,1]")
    Config(**{k: tuple(p[k]) if k in ("thresholds", "targets") else p[k] for k in ("thresholds", "targets", "exit_level", "exit_days", "baseline")})
    for key, choices in {"trigger": ("level", "crossing"), "sizing": ("target", "incremental"), "jump": ("highest", "one"), "reset": ("exit", "below_stage")}.items():
        if p[key] not in choices:
            raise ValueError(f"unsupported parameters.{key}")
    if not number(p["reduction"], 0, 1) or p["reduction"] == 0:
        raise ValueError("reduction is a fraction of excess exposure, in (0,1]")
    e = c["execution"]
    for group, keys in [(e, ("delay_sessions", "settlement_sessions")), (p, ("cooldown_days",)), (c, ("warmup_sessions",))]:
        for key in keys:
            if not isinstance(group[key], int) or isinstance(group[key], bool) or group[key] < (1 if key == "delay_sessions" else 0):
                raise ValueError(f"{key} must be an integer with supported nonnegative timing")
    if e["price"] not in ("open", "close") or not isinstance(e["fractional"], bool):
        raise ValueError("execution price must be open/close, fractional must be boolean")
    if e["settlement_sessions"] < 3:
        raise ValueError("v1 uses conservative fixed settlement of at least three exchange sessions")
    if not all(number(e[k]) for k in ("minimum_trade_usd", "commission_usd", "slippage_bps", "spread_bps", "cash_rate_annual")) or e["slippage_bps"] + e["spread_bps"] / 2 >= 10000:
        raise ValueError("invalid cost or interest parameters")
    if e["distributions"] != "receivable_only" or c["missing_signal"] != "refuse" or c["max_adjustments_per_session"] != 1:
        raise ValueError("only receivable_only dividends, missing-signal refusal, and one daily adjustment are supported")
    if not isinstance(c["warmup_sessions"], int) or c["warmup_sessions"] < max(1, p["exit_days"]):
        raise ValueError("warmup_sessions must cover exit_days and at least one prior observation")
    if not number(c["metrics"]["annualization_sessions"], 1) or not number(c["metrics"]["reference_return_annual"], 0):
        raise ValueError("invalid metric conventions")
    if not isinstance(c["snapshot_ids"], dict) or any(k not in {"VIX", "VXN", "SPY", "QQQ"} or not isinstance(v, str) or len(v) != 64 or any(ch not in "0123456789abcdef" for ch in v) for k, v in c["snapshot_ids"].items()):
        raise ValueError("snapshot_ids must map supported symbols to SHA-256 identifiers")
    return c


def load(path):
    return validate(json.loads(Path(path).read_text(encoding="utf-8")))


def describe(c):
    p, e = c["parameters"], c["execution"]
    if c["strategy"] == "buy_hold":
        return (f"{'ILLUSTRATIVE. ' if c['illustrative'] else ''}Buy and hold basket {c['assets']} funded from "
                f"${c['initial_cash_usd']:,.2f}. Request 100% exposure at the first session's {e['price']} "
                f"as a precommitted initial allocation, subject to cash, fees and share rounding. "
                f"No subsequent rebalancing or volatility-signal decisions. "
                f"Commission=${e['commission_usd']}, slippage={e['slippage_bps']} bps, full spread={e['spread_bps']} bps; "
                "distribution entitlements remain unspendable receivables. Final holdings remain marked to market.")
    return (f"{'ILLUSTRATIVE. ' if c['illustrative'] else ''}{c['strategy']} on {c['signal']} daily completed closes; "
            f"{p['trigger']} triggers at index levels {p['thresholds']}, {p['sizing']} exposure fractions {p['targets']}; "
            f"jump={p['jump']}, reset={p['reset']}. After {p['exit_days']} consecutive sessions below {p['exit_level']}, "
            f"reduce {p['reduction']:.0%} of exposure above baseline {p['baseline']:.0%}; cooldown={p['cooldown_days']} sessions. "
            f"Initial exposure {c['initial_exposure']:.0%} funded from ${c['initial_cash_usd']:,.2f}; basket={c['assets']}. "
            f"Execute after {e['delay_sessions']} sessions at {e['price']}; one adjustment/session; "
            f"commission=${e['commission_usd']}, slippage={e['slippage_bps']} bps, full spread={e['spread_bps']} bps. "
            f"Sale proceeds settle after {e['settlement_sessions']} sessions; distribution entitlements remain unspendable receivables.")
