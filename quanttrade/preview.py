"""Unsaved local diagnostic previews, sharing validation and portfolio simulation.

Cache keys include content hashes of actual source files and permission records.
This avoids reparsing unchanged market data without hiding modified/corrupt files.
No download, output-directory creation, or experiment selection occurs here.
"""
from collections import OrderedDict
from copy import deepcopy
import json
from pathlib import Path
from time import perf_counter

from .config import describe, signal_symbols, validate, warmup_symbols
from .util import canonical, digest
from .validation import prepare
from .workflow import evaluate, provenance


def input_fingerprint(config, root):
    signals = signal_symbols(config)
    symbols = sorted(set(config["assets"]) | set(config["benchmarks"]) | set(signals))
    files = []
    for symbol in symbols:
        pin = config["snapshot_ids"].get(symbol)
        manifest = root / "manifests" / symbol / f"{pin}.json" if pin else root / "manifests" / f"{symbol}-latest.json"
        files.append(manifest)
        try:
            metadata = json.loads(manifest.read_text(encoding="utf-8"))
            for directory in ("raw", "normalized"):
                file = root / directory / symbol / f"{metadata['raw_sha256']}.{metadata.get('format', 'csv')}"
                if not file.resolve().is_relative_to(root.resolve()):
                    raise ValueError("invalid snapshot path")
                files.append(file)
        except (OSError, ValueError, KeyError, TypeError):
            # Full prepare() supplies the normal actionable refusal, not a cache hit.
            pass
    files += [root / "authorizations" / name for name in ("cboe.json", "yahoo.json")]
    hashes = []
    for file in files:
        try:
            content_hash = digest(file.read_bytes())
        except OSError:
            content_hash = "missing"
        hashes.append((str(file), content_hash))
    return digest(canonical(hashes))


class PreviewCache:
    def __init__(self):
        self.bundles = OrderedDict()
        self.results = OrderedDict()
        self.evaluations = 0

    @staticmethod
    def retain(cache, key, value, limit):
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > limit:
            cache.popitem(last=False)

    def calculate(self, configuration, root):
        started = perf_counter()
        config = validate(configuration)
        root = Path(root)
        data_key = input_fingerprint(config, root)
        key = digest(canonical({"configuration": config, "data": data_key}))
        if key in self.results:
            self.results.move_to_end(key)
            result = deepcopy(self.results[key])
            result["preview"].update(cached=True, calculation_ms=round((perf_counter() - started) * 1000), session_calculations=self.evaluations)
            return result
        requirements = {k: config[k] for k in ("start", "end", "strategy", "signal", "assets", "benchmarks", "warmup_sessions", "snapshot_ids")}
        requirements["signal_symbols"] = signal_symbols(config)
        requirements["warmup_symbols"] = warmup_symbols(config)
        requirements["fractional"] = config["execution"]["fractional"]
        bundle_key = digest(canonical({"requirements": requirements, "data": data_key}))
        if bundle_key in self.bundles:
            bundle = self.bundles[bundle_key]
            self.bundles.move_to_end(bundle_key)
        else:
            bundle = prepare(config, root, permission_policy="diagnostic")
            self.retain(self.bundles, bundle_key, bundle, 2)
        portfolios = evaluate(config, bundle)
        frozen = deepcopy(config)
        frozen["snapshot_ids"] = {symbol: meta["raw_sha256"] for symbol, meta in bundle["metadata"].items()}
        info, _ = provenance()
        info.update(result_sha256=digest(canonical(portfolios)), configuration_sha256=digest(canonical(frozen)), data=bundle["metadata"])
        self.evaluations += 1
        result = {"schema_version": 1, "run_mode": "diagnostic", "configuration": frozen,
                  "description": describe(config), "validation": bundle["validation"], "provenance": info,
                  "portfolios": [{"name": p["name"], "metrics": p["metrics"],
                                  "adjustment_dates": sorted({f["date"] for f in p["fills"]}),
                                  "equity": [{k: row[k] for k in ("date", "nav_usd", "drawdown", "exposure", "cash_allocation")} for row in p["equity"]]} for p in portfolios],
                  "preview": {"key": key, "cached": False, "saved": False, "calculation_ms": round((perf_counter() - started) * 1000),
                              "session_calculations": self.evaluations,
                              "multiple_testing": "Interactive changes are exploratory. Repeatedly selecting parameters on the same interval can overfit; use chronological holdout evaluation."}}
        self.retain(self.results, key, deepcopy(result), 4)
        return result
