"""Schema version 1. JSON rejects unknown fields and requires explicit units."""
import json
import math
from copy import deepcopy
from datetime import date
from pathlib import Path
from .composite import DEFAULT_COMPOSITE, warmup_required
from .market import ALL_CATALOG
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


def composite_example():
    c = deepcopy(DEFAULT)
    c.update(strategy="composite", warmup_sessions=200, end="2021-09-30",
             notes="Predeclared development example for composite exposure. VIX3M is required to enable positive VIX boosts.")
    c["parameters"]["composite"] = deepcopy(DEFAULT_COMPOSITE)
    return c


def signal_symbols(c):
    if c["strategy"] == "buy_hold":
        return ()
    if c["strategy"] == "composite":
        p = c["parameters"]["composite"]
        if p["vix_weight"] and p["vix_mode"] == "term_structure":
            return ("VIX", "VIX3M")
        return ("VIX",) if p["vix_weight"] or p["extreme_vix_buy"] else ()
    return ("VIX", "VXN") if c["signal"] == "max(VIX,VXN)" else (c["signal"],)


def warmup_symbols(c):
    if c["strategy"] == "composite":
        return tuple(sorted(set(c["assets"]) | ({"VIX"} if c["parameters"]["composite"]["vix_weight"] else set())))
    return signal_symbols(c)


def validate_composite(p, number):
    if not isinstance(p, dict):
        raise ValueError("parameters.composite must be an object")
    for key in ("minimum_exposure", "overheat_reduction_weight", "extreme_vix_buy", "extreme_vix_threshold", "extreme_vix_cooldown"):
        p.setdefault(key, DEFAULT_COMPOSITE[key])
    if p.keys() != DEFAULT_COMPOSITE.keys():
        raise ValueError("unknown or missing parameters.composite fields")
    coarse = {
        "base_exposure": (0.05, 0, 1), "minimum_exposure": (0.05, 0, 1), "trend_weight": (0.05, 0, 1),
        "mean_reversion_weight": (0.05, 0, 1), "vix_weight": (0.05, 0, 0.15),
        "trend_floor": (0.05, 0, 1), "z_cap": (0.25, 0.25, 5), "extreme_z": (0.25, 0.25, 6),
        "target_volatility": (0.05, 0, 1), "min_vol_scale": (0.05, 0, 1),
        "deadband": (0.025, 0.025, 0.20), "vix_brake_start": (5, 5, 60),
        "vix_brake_full": (5, 10, 100), "inversion_ratio": (0.05, 1.05, 2),
        "vix_peak_drop": (0.05, 0.05, 0.95),
        "extreme_vix_threshold": (5, 40, 100),
    }
    if p["overheat_reduction_weight"] is not None:
        coarse["overheat_reduction_weight"] = (0.05, 0, 1)
    for key, (step, minimum, maximum) in coarse.items():
        value = p[key]
        if not number(value, minimum, maximum) or not math.isclose(value / step, round(value / step), rel_tol=0, abs_tol=1e-8):
            raise ValueError(f"composite.{key} must be in [{minimum}, {maximum}] at step {step}")
    sessions = {"mean_reversion_window": (20, 50, 100), "smoothing_sessions": (1, 3, 5, 10, 20),
                "vix_peak_sessions": (5, 10, 20), "vix_hold_sessions": (3, 5, 10),
                "vix_cooldown_sessions": (5, 10, 20), "extreme_vix_cooldown": (3, 5, 10, 15, 20, 30)}
    for key, choices in sessions.items():
        if type(p[key]) is not int or p[key] not in choices:
            raise ValueError(f"composite.{key} must be one of {choices}")
    if p["vix_mode"] not in ("brake", "term_structure") or p["vix_brake_start"] >= p["vix_brake_full"]:
        raise ValueError("invalid composite VIX mode or brake levels")
    if not isinstance(p["extreme_vix_buy"], bool):
        raise ValueError("composite.extreme_vix_buy must be boolean")
    reversion_weight = max(p["mean_reversion_weight"], p["overheat_reduction_weight"] or 0)
    if p["extreme_z"] < p["z_cap"] or p["trend_weight"] + reversion_weight + p["vix_weight"] > 1 + 1e-9:
        raise ValueError("composite extreme_z must cover z_cap and signal weights on each side must sum to at most one")


def validate(config):
    if not isinstance(config, dict):
        raise ValueError("configuration must be a JSON object")
    c = deepcopy(config)
    if set(c) != set(DEFAULT):
        raise ValueError(f"configuration fields differ: {sorted(set(c) ^ set(DEFAULT))}")
    if c["schema_version"] != 1:
        raise ValueError("unsupported schema_version")
    for key in ("execution", "parameters", "metrics"):
        expected = set(DEFAULT[key])
        if key == "parameters" and c["strategy"] == "composite":
            expected.add("composite")
        if not isinstance(c[key], dict) or set(c[key]) != expected:
            raise ValueError(f"unknown or missing {key} fields")
    if not isinstance(c["illustrative"], bool) or not isinstance(c["notes"], str):
        raise ValueError("illustrative must be boolean; notes must be text")
    start, end = date.fromisoformat(c["start"]), date.fromisoformat(c["end"])
    if start >= end:
        raise ValueError("start must precede end; both are inclusive calendar dates")
    if not isinstance(c["assets"], dict) or not c["assets"] or set(c["assets"]) - set(ALL_CATALOG):
        raise ValueError("verified identity catalog supports SPY, QQQ, and cataloged US large-cap equities only")
    def number(v, minimum=0, maximum=None):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= minimum and (maximum is None or v <= maximum)
    if not all(number(v, 0, 1) and v > 0 for v in c["assets"].values()) or abs(sum(c["assets"].values()) - 1) > 1e-9:
        raise ValueError("asset weights must be positive and sum to one")
    if not isinstance(c["benchmarks"], list) or not c["benchmarks"] or len(set(c["benchmarks"])) != len(c["benchmarks"]) or set(c["benchmarks"]) - set(ALL_CATALOG):
        raise ValueError("at least one unique cataloged ETF or equity buy-and-hold benchmark is required")
    if c["signal"] not in ("VIX", "VXN", "max(VIX,VXN)") or c["strategy"] not in ("volatility", "buy_hold", "composite"):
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
    if c["strategy"] == "composite":
        if c["signal"] != "VIX":
            raise ValueError("composite uses VIX for its optional volatility overlay")
        validate_composite(p["composite"], number)
        required = warmup_required(p["composite"])
        if c["warmup_sessions"] < required:
            raise ValueError(f"composite warmup_sessions must be at least {required}")
    if not number(c["metrics"]["annualization_sessions"], 1) or not number(c["metrics"]["reference_return_annual"], 0):
        raise ValueError("invalid metric conventions")
    if not isinstance(c["snapshot_ids"], dict) or any(k not in {"VIX", "VXN", "VIX3M", *ALL_CATALOG} or not isinstance(v, str) or len(v) != 64 or any(ch not in "0123456789abcdef" for ch in v) for k, v in c["snapshot_ids"].items()):
        raise ValueError("snapshot_ids must map supported symbols to SHA-256 identifiers")
    return c


def load(path):
    return validate(json.loads(Path(path).read_text(encoding="utf-8")))


def describe(c):
    p, e = c["parameters"], c["execution"]
    if c["strategy"] == "composite":
        s = p["composite"]
        vix = "disabled" if not s["vix_weight"] else f"{s['vix_weight']:.0%} ({s['vix_mode']})"
        vol = f"{s['target_volatility']:.0%} annual target" if s["target_volatility"] else "disabled"
        initial_target = max(c["initial_exposure"], s["minimum_exposure"])
        reversion = f"gated mean reversion {s['mean_reversion_weight']:.0%}"
        if s["overheat_reduction_weight"] is not None:
            reversion += f" on dips and {s['overheat_reduction_weight']:.0%} on overheated closes"
        extreme_buy = (f"A VIX close above {s['extreme_vix_threshold']:g} requests deployment of settled cash once per spell, "
                       f"with at least {s['extreme_vix_cooldown']} sessions between such signals. " if s["extreme_vix_buy"] else "")
        return (f"{'ILLUSTRATIVE. ' if c['illustrative'] else ''}Composite exposure for {c['assets']} from completed daily total-return signals. "
                f"Base allocation {s['base_exposure']:.0%}, trend {s['trend_weight']:.0%}, "
                f"{reversion}, VIX {vix}. Volatility scaling: {vol}. "
                f"Minimum target exposure after scaling is {s['minimum_exposure']:.0%}. "
                f"Smooth over {s['smoothing_sessions']} sessions and require a gap above {s['deadband']:.1%} from actual exposure. "
                f"Start with an exposure target of {initial_target:.0%} and ${c['initial_cash_usd']:,.2f} of capital. "
                f"{extreme_buy}"
                f"Execute after {e['delay_sessions']} sessions at {e['price']}. Unallocated funds stay in cash.")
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
