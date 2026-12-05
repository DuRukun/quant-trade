"""Offline run orchestration and complete machine-readable artifacts."""
from copy import deepcopy
from importlib import metadata
from pathlib import Path
import platform
import subprocess
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from .config import describe, validate
from .engine import simulate
from .report import render_run
from .util import canonical, digest, write_csv, write_json
from .validation import prepare, Refusal


def provenance():
    source = {p.name: p.read_text(encoding="utf-8") for p in sorted(Path(__file__).parent.glob("*.py"))}
    dependencies, pending = {}, ["yfinance", "exchange-calendars", "tzdata", "packaging"]
    while pending:
        name = canonicalize_name(pending.pop())
        if name in dependencies:
            continue
        distribution = metadata.distribution(name)
        dependencies[name] = distribution.version
        for text in distribution.requires or []:
            requirement = Requirement(text)
            if requirement.marker is None or requirement.marker.evaluate({"extra": ""}):
                pending.append(requirement.name)
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        commit = None
    return {"source_sha256": digest(canonical(source)), "git_commit": commit,
            "source_files": {name: digest(value.encode()) for name, value in source.items()},
            "python": platform.python_version(), "dependencies": dependencies, "random_seed": None,
            "randomness": "none", "metric_and_fill_outputs_deterministic": True}, source


def evaluate(c, bundle):
    return [simulate(c, bundle)] + [simulate(c, bundle, symbol) for symbol in c["benchmarks"]]


def run(c, root, output, *, run_mode="research"):
    if run_mode not in ("research", "diagnostic"):
        raise ValueError("run_mode must be research or diagnostic")
    c = validate(c)
    output = Path(output)
    if output.exists():
        raise ValueError(f"output directory already exists: {output}; choose a new path to preserve results")
    try:
        bundle = prepare(c, root, permission_policy="diagnostic" if run_mode == "diagnostic" else "require")
    except Refusal as exc:
        write_json(output / "validation.json", exc.report)
        raise
    portfolios = evaluate(c, bundle)
    frozen = deepcopy(c)
    frozen["snapshot_ids"] = {s: m["raw_sha256"] for s, m in bundle["metadata"].items()}
    info, source = provenance()
    info["configuration_sha256"] = digest(canonical(frozen))
    info["data"] = bundle["metadata"]
    info["result_sha256"] = digest(canonical(portfolios))
    result = {"schema_version": 1, "run_mode": run_mode, "configuration": frozen, "description": describe(c),
              "validation": bundle["validation"], "provenance": info, "portfolios": portfolios}
    output.mkdir(parents=True)
    if run_mode == "diagnostic":
        (output / "DIAGNOSTIC-ONLY.txt").write_text("DIAGNOSTIC ONLY. Existing local snapshots were processed for software testing. Source permissions may remain unresolved. This does not grant data rights or constitute an accepted historical research result. See validation.json and results.json.\n", encoding="utf-8")
    write_json(output / "effective-config.json", frozen)
    write_json(output / "validation.json", bundle["validation"])
    write_json(output / "results.json", result)
    for name, content in source.items():
        target = output / "source" / "quanttrade" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    lock = Path("requirements.lock.txt")
    if lock.exists():
        (output / lock.name).write_bytes(lock.read_bytes())
    for p in portfolios:
        for key in ("equity", "fills", "distributions", "attempts"):
            write_csv(output / f"{p['name']}-{key}.csv", p[key])
        write_json(output / f"{p['name']}-decisions.json", p["decisions"])
    render_run(result, output / "report.html")
    return result
