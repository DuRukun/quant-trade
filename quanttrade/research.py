"""Predeclared experiments; selection consumes training metrics only.

Walk-forward folds use fresh, independently funded accounts. Test intervals never
overlap; they are reported separately, never spliced into a continuous portfolio.
"""
from copy import deepcopy
from datetime import date
from itertools import product
from pathlib import Path
import json
import math
from .config import signal_symbols, validate
from .engine import simulate
from .report import chart, document, table
from .util import canonical, digest, write_csv, write_json
from .validation import prepare
from .workflow import provenance, run


COMPARISON_METRICS = ("cagr", "sharpe", "sortino", "maximum_drawdown", "calmar", "annualized_gross_turnover", "total_friction_to_average_nav", "average_exposure")


def override(config, changes):
    c = deepcopy(config)
    for path, value in changes.items():
        keys = path.split(".")
        node = c
        for key in keys[:-1]:
            if key not in node or not isinstance(node[key], dict):
                raise ValueError(f"unsupported parameter path: {path}")
            node = node[key]
        if keys[-1] not in node:
            raise ValueError(f"unknown parameter path: {path}")
        node[keys[-1]] = value
    return validate(c)


def candidates(base, grid):
    if not grid or any(not isinstance(v, list) or not v for v in grid.values()):
        raise ValueError("grid must contain nonempty lists of parameter values")
    if any(not k.startswith("parameters.") for k in grid):
        raise ValueError("selection/sweep grids support strategy parameters only; use robustness for costs/timing/subperiods")
    size = math.prod(len(v) for v in grid.values())
    if size > 500:
        raise ValueError("grid exceeds 500 trials; explicitly narrow it")
    keys = sorted(grid)
    configurations = [override(base, dict(zip(keys, values))) for values in product(*(grid[k] for k in keys))]
    if len({digest(canonical(c)) for c in configurations}) != len(configurations):
        raise ValueError("grid contains duplicate configurations")
    return configurations


def evidence(metrics, protocol):
    return metrics["adjustment_days"] >= protocol["min_adjustment_days"] and metrics["exposure_episodes"] >= protocol["min_exposure_episodes"]


def select_training(rows, protocol):
    # No test-period argument exists at this boundary.
    valid = [r for r in rows if r["sufficient"] and r["metrics"].get(protocol["objective"]) is not None]
    if not valid:
        return None
    # Trial ID is a predeclared deterministic tie-breaker.
    return min(valid, key=lambda r: (-r["metrics"][protocol["objective"]], r["trial"]))


def check_protocol(protocol):
    expected = {"objective", "min_adjustment_days", "min_exposure_episodes", "grid", "folds"}
    if set(protocol) != expected or protocol["objective"] not in ("cagr", "sharpe", "sortino", "total_return"):
        raise ValueError("protocol needs objective, evidence minima, grid and folds; objective maximized with trial-ID tie break")
    for k in ("min_adjustment_days", "min_exposure_episodes"):
        if not isinstance(protocol[k], int) or isinstance(protocol[k], bool) or protocol[k] < 1:
            raise ValueError("evidence minima must be positive integers")
    if not protocol["folds"]:
        raise ValueError("at least one chronological fold is required")
    prior_test_end = None
    for fold in protocol["folds"]:
        if set(fold) != {"train_start", "train_end", "test_start", "test_end"}:
            raise ValueError("fold fields must be train_start/train_end/test_start/test_end")
        ts, te, vs, ve = (date.fromisoformat(fold[k]) for k in ("train_start", "train_end", "test_start", "test_end"))
        if not ts < te < vs < ve or prior_test_end is not None and vs <= prior_test_end:
            raise ValueError("training must precede test; test windows must be ordered and nonoverlapping")
        prior_test_end = ve


def freeze(c, root, configs=()):
    bundle = prepare(c, root)
    frozen = deepcopy(c)
    pins = {s: m["raw_sha256"] for s, m in bundle["metadata"].items()}
    for config in configs:
        if set(signal_symbols(config)) - pins.keys():
            bundle = prepare({**config, "snapshot_ids": config["snapshot_ids"] | pins}, root)
            pins.update({s: m["raw_sha256"] for s, m in bundle["metadata"].items()})
    frozen["snapshot_ids"] = pins
    return frozen


def ensure_output(path):
    path = Path(path)
    if path.exists():
        raise ValueError(f"output directory exists: {path}")
    return path


def publish(output, kind, spec, rows, extras=None):
    output.mkdir(parents=True, exist_ok=True)
    info, source = provenance()
    result = {"schema_version": 1, "kind": kind, "specification": spec, "rows": rows,
              "experiment_count": len(rows), "multiple_testing": "Exploratory comparisons increase false-discovery risk; test observations must never choose parameters or costs.",
              "experiment_count_scope": "counts in this workflow only; prior independent experiments are not inferred",
              "provenance": info, **(extras or {})}
    info["research_result_sha256"] = digest(canonical({"specification": spec, "rows": rows, "extras": extras}))
    write_json(output / "research.json", result)
    metrics = COMPARISON_METRICS if kind == "Strategy comparison" else ("cagr", "sharpe", "maximum_drawdown", "adjustment_days", "exposure_episodes")
    write_csv(output / "results.csv", [{"trial": r.get("trial"), "name": r.get("name"), "fold": r.get("fold"), "status": r.get("status", "evaluated"),
               "sufficient": r.get("sufficient"), **{k: r.get("metrics", {}).get(k) for k in ("total_return", *metrics)}} for r in rows])
    for name, content in source.items():
        p = output / "source" / "quanttrade" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    scalar = [{"trial": r.get("trial"), "name": r.get("name"), "fold": r.get("fold"), "status": r.get("status", "evaluated"), "sufficient": r.get("sufficient"),
               "changes": r.get("changes", {}), **{k: r.get("metrics", {}).get(k) for k in metrics}} for r in rows]
    body = '<p class="warning"><strong>DIAGNOSTIC ONLY</strong> · Local snapshots used for software testing. Review the source-use findings for each configuration.</p>' if result.get("run_mode") == "diagnostic" else ''
    body += f'<p>{result["experiment_count"]} logged configurations. {result["multiple_testing"]}</p>'
    body += '<h2>Specification declared before evaluation</h2><pre>' + json.dumps(spec, indent=2).replace("<", "&lt;") + '</pre>'
    body += '<h2>Result table (return metrics are fractions)</h2>' + table(scalar)
    plotted = [{"date": f"trial {r.get('trial')}", "cagr": r.get("metrics", {}).get("cagr")} for r in rows if r.get("metrics", {}).get("cagr") is not None]
    if plotted:
        body += chart([("Training/sensitivity CAGR; trial labels mapped in table", plotted)], "Parameter sensitivity (trial order)", "cagr", True)
    if extras:
        body += '<h2>Evaluation and state conventions</h2><pre>' + json.dumps(extras, indent=2).replace("<", "&lt;") + '</pre>'
    body += '<p>Full effective trial configurations, data pins, counts and selection results: <a href="research.json">research.json</a>. Evaluation subdirectories contain detailed ledgers and reports. No aggregate walk-forward performance is calculated because accounts reset between folds.</p>'
    (output / "report.html").write_text(document(kind, body), encoding="utf-8")
    return result


def sweep(c, root, output, grid, progress=lambda message: None):
    output = ensure_output(output)
    configs = candidates(c, grid)  # validate entire design before any evaluation
    frozen = freeze(c, root, configs)
    rows = []
    for index, config in enumerate(configs):
        config["snapshot_ids"] = frozen["snapshot_ids"]
        bundle = prepare(config, root)
        result = simulate(config, bundle)
        rows.append({"trial": index, "configuration": config, "changes": {k: _get(config, k) for k in grid},
                     "metrics": result["metrics"], "validation": bundle["validation"],
                     "sufficient": evidence(result["metrics"], {"min_adjustment_days": 3, "min_exposure_episodes": 2}),
                     "result_sha256": digest(canonical(result)), "status": "exploratory_no_selection"})
        progress(f"sweep trial {index+1}/{len(configs)} complete")
    baseline_bundle = prepare(frozen, root)
    benchmarks = {symbol: simulate(frozen, baseline_bundle, symbol)["metrics"] for symbol in frozen["benchmarks"]}
    return publish(output, "Parameter sweep", {"configuration": frozen, "grid": grid}, rows,
                   {"mandatory_buy_hold_benchmarks": benchmarks,
                    "evidence_convention": "Sensitivity trials with fewer than 3 adjustment days or 2 exposure episodes are marked insufficient. Counts are illustrative minima, not statistical assurance."})


def _get(c, path):
    for key in path.split("."):
        c = c[key]
    return c


def chronological(c, root, output, protocol, progress=lambda message: None):
    check_protocol(protocol)
    output = ensure_output(output)
    configs = candidates(c, protocol["grid"])
    # Pin inputs once. No portfolio metrics or test-period values are used here.
    frozen = freeze(c, root, configs)
    for fold in protocol["folds"]:
        if fold["train_start"] < c["start"] or fold["test_end"] > c["end"]:
            raise ValueError("fold interval lies outside explicit base interval")
    all_rows, folds = [], []
    for number, fold in enumerate(protocol["folds"]):
        rows = []
        for index, config in enumerate(configs):
            training = deepcopy(config)
            training.update(start=fold["train_start"], end=fold["train_end"], snapshot_ids=frozen["snapshot_ids"])
            bundle = prepare(training, root)
            result = simulate(training, bundle)
            row = {"trial": index, "fold": number, "configuration": training, "changes": {k: _get(training, k) for k in protocol["grid"]},
                   "metrics": result["metrics"], "sufficient": evidence(result["metrics"], protocol),
                   "result_sha256": digest(canonical(result)), "validation": bundle["validation"]}
            rows.append(row)
            progress(f"fold {number+1}/{len(protocol['folds'])}, training trial {index+1}/{len(configs)} complete")
        selected = select_training(rows, protocol)
        all_rows.extend(rows)
        fold_result = {"fold": number, **fold, "status": "insufficient_training_evidence", "selected_trial": None}
        if selected:
            testing = deepcopy(selected["configuration"])
            testing.update(start=fold["test_start"], end=fold["test_end"])
            # Parameters now frozen. Only this selected configuration sees test values.
            tested = run(testing, root, output / f"fold-{number:02}-out-of-sample")
            metrics = tested["portfolios"][0]["metrics"]
            fold_result.update(status="evaluated" if evidence(metrics, protocol) else "insufficient_test_evidence",
                               selected_trial=selected["trial"], test_metrics=metrics,
                               frozen_parameters=testing["parameters"], test_result_sha256=tested["provenance"]["result_sha256"])
        folds.append(fold_result)
    return publish(output, "Chronological / walk-forward evaluation", {"configuration": frozen, "protocol": protocol}, all_rows,
                   {"folds": folds, "account_continuity": "fresh account at each test start, same original starting cash; no pooled performance",
                    "state_transition": "fresh strategy and pending orders; preceding observations seed indicators only, without trading or consuming entry state",
                    "parameter_freezing": "training-only objective maximization; lower trial ID breaks ties; selected parameters frozen for entire next test window",
                    "test_evaluation_count": sum(f["selected_trial"] is not None for f in folds),
                    "overlap_policy": "test intervals strictly nonoverlapping; training intervals may overlap earlier tests"})


def robustness(c, root, output, specification, progress=lambda message: None):
    output = ensure_output(output)
    expected = {"name", "category", "changes"}
    categories = {"costs", "parameters", "timing", "subperiod"}
    if not isinstance(specification, list) or not specification or any(set(s) != expected or s["category"] not in categories for s in specification):
        raise ValueError("robustness scenarios need name/category/changes")
    if {s["category"] for s in specification} != categories:
        raise ValueError("robustness must include costs, parameters, timing and subperiod scenarios")
    if len({s["name"] for s in specification}) != len(specification):
        raise ValueError("robustness scenario names must be unique")
    allowed = {"costs": {"execution.commission_usd", "execution.slippage_bps", "execution.spread_bps"},
               "timing": {"execution.delay_sessions", "execution.price"}, "subperiod": {"start", "end"}}
    for s in specification:
        if not s["changes"] or any(not k.startswith("parameters.") if s["category"] == "parameters" else k not in allowed[s["category"]] for k in s["changes"]):
            raise ValueError(f"changes do not match category {s['category']}")
    configurations = [override(c, s["changes"]) for s in specification]
    if any(x["start"] < c["start"] or x["end"] > c["end"] for x in configurations):
        raise ValueError("robustness subperiod lies outside explicit base interval")
    frozen = freeze(c, root, configurations)
    rows = []
    for index, (scenario, config) in enumerate(zip(specification, configurations)):
        config["snapshot_ids"] = frozen["snapshot_ids"]
        result = run(config, root, output / f"scenario-{index:02}")
        rows.append({"trial": index, "name": scenario["name"], "category": scenario["category"], "changes": scenario["changes"],
                     "configuration": result["configuration"], "metrics": result["portfolios"][0]["metrics"],
                     "sufficient": evidence(result["portfolios"][0]["metrics"], {"min_adjustment_days": 3, "min_exposure_episodes": 2}),
                     "result_sha256": result["provenance"]["result_sha256"], "status": "sensitivity_only_no_selection"})
        progress(f"robustness scenario {index+1}/{len(configurations)} complete")
    return publish(output, "Robustness analysis", {"configuration": frozen, "scenarios": specification}, rows)


def compare(configs, root, output, *, run_mode="research"):
    output = ensure_output(output)
    intervals = {(c["start"], c["end"], c["initial_cash_usd"]) for c in configs}
    conventions = {canonical({"execution": c["execution"], "metrics": c["metrics"], "benchmarks": c["benchmarks"]}) for c in configs}
    if len(configs) < 2 or len(intervals) != 1 or len(conventions) != 1:
        raise ValueError("comparison needs at least two configurations with identical intervals, capital, costs, funding and metric assumptions")
    rows, curves = [], []
    pins = {}
    for index, c in enumerate(configs):
        config = deepcopy(c)
        for symbol, pin in pins.items():
            if symbol in config["snapshot_ids"] and config["snapshot_ids"][symbol] != pin:
                raise ValueError("comparison configurations use conflicting data snapshots")
        config["snapshot_ids"].update(pins)
        result = run(config, root, output / f"configuration-{index:02}", run_mode=run_mode)
        pins.update(result["configuration"]["snapshot_ids"])
        name = f"{index} {config['strategy']}"
        if config["strategy"] == "composite":
            p = config["parameters"]["composite"]
            name += f" (trend {p['trend_weight']:.0%}, reversion {p['mean_reversion_weight']:.0%}, VIX {p['vix_weight']:.0%}, vol target {p['target_volatility']:.0%})"
            if p.get("overheat_reduction_weight") is not None:
                name += f" · overheat reduction {p['overheat_reduction_weight']:.0%}"
        rows.append({"trial": index, "name": name, "configuration": result["configuration"],
                     "metrics": result["portfolios"][0]["metrics"], "status": "comparison_no_selection",
                     "validation": result["validation"]})
        curves.append((name, result["portfolios"][0]["equity"]))
    result = publish(output, "Strategy comparison", {"intervals": list(intervals)[0], "snapshots": pins}, rows, {"run_mode": run_mode})
    report = output / "report.html"
    links = '<h2>Configuration reports</h2><ul>' + ''.join(f'<li><a href="configuration-{r["trial"]:02}/report.html">Configuration {r["trial"]}</a></li>' for r in rows) + '</ul>'
    charts = chart(curves, "Comparable strategy equity", "nav_usd") + chart(curves, "Comparable drawdowns", "drawdown", True)
    report.write_text(report.read_text(encoding="utf-8").replace("</html>", links + charts + "</html>"), encoding="utf-8")
    return result
