"""Run-specific refusal checks. Successful checks do not prove source accuracy."""
from datetime import date, timedelta
import math
from .calendar import sessions, timestamps
from .config import signal_symbols, warmup_symbols
from .market import ALL_CATALOG, EQUITY_CATALOG, load_snapshot
from .permissions import research_authorization


class Refusal(ValueError):
    def __init__(self, report):
        self.report = report
        super().__init__("; ".join(report["errors"]))


def prepare(c, root, *, permission_policy="require", warmup_assets=False):
    if permission_policy not in ("require", "diagnostic"):
        raise ValueError("permission_policy must be require or diagnostic")
    errors, warnings, metadata, data, authorizations = [], [], {}, {}, {}
    permission_issues = []
    days = sessions(c["start"], c["end"])
    if len(days) < 2:
        raise Refusal({"passed": False, "errors": ["fewer than two trading sessions"], "warnings": []})
    before = (date.fromisoformat(c["start"]) - timedelta(days=c["warmup_sessions"] * 3 + 30)).isoformat()
    prior = [d for d in sessions(before, c["end"]) if d < days[0]][-c["warmup_sessions"]:]
    if len(prior) < c["warmup_sessions"]:
        errors.append("insufficient calendar warm-up range")
    signals = signal_symbols(c)
    warmup_input = set(warmup_symbols(c))
    if warmup_assets:
        warmup_input.update(c["assets"])
    symbols = sorted(set(c["assets"]) | set(c["benchmarks"]) | set(signals))
    for symbol in symbols:
        try:
            rows, meta = load_snapshot(root, symbol, c["snapshot_ids"].get(symbol))
            metadata[symbol] = meta
            try:
                authorizations[symbol] = research_authorization(root, meta)
            except ValueError as exc:
                issue = f"{symbol}: {exc}"
                permission_issues.append(issue)
                if permission_policy == "require":
                    errors.append(issue)
                else:
                    warnings.append(issue)
            # The VIX peak uses previous VIX closes. The VIX/VIX3M ratio starts on the first evaluated close.
            required = prior + days if symbol in warmup_input else days
            wanted = set(required)
            selected = [r for r in rows if required[0] <= r["date"] <= required[-1]]
            dates = [r["date"] for r in selected]
            if len(dates) != len(set(dates)) or dates != sorted(dates):
                errors.append(f"{symbol}: duplicate or unordered observations")
            by_day = {r["date"]: r for r in selected}
            missing = sorted(wanted - set(by_day))
            extra = sorted(set(by_day) - wanted)
            if missing:
                errors.append(f"{symbol}: missing {len(missing)} required sessions, first={missing[:8]}; download complete data or explicitly change interval")
            if extra:
                if symbol in signals:
                    warnings.append(f"{symbol}: {len(extra)} provider observations on equity non-sessions are not evaluated by the daily US-equity-session strategy; first={extra[:8]}")
                else:
                    errors.append(f"{symbol}: unexpected non-session observations {extra[:8]}")
            for r in selected:
                keys = ("close",) if symbol in signals else ("open", "high", "low", "close")
                if any(not isinstance(r.get(k), (int, float)) or not math.isfinite(r[k]) or r[k] <= 0 for k in keys):
                    errors.append(f"{symbol} {r['date']}: invalid required prices/levels")
                if symbol not in signals:
                    if r["high"] < max(r["open"], r["close"]) or r["low"] > min(r["open"], r["close"]) or r["high"] < r["low"]:
                        errors.append(f"{symbol} {r['date']}: inconsistent OHLC")
                    if any(not math.isfinite(r.get(k, float('nan'))) or r.get(k, -1) < 0 for k in ("volume", "dividend", "split", "capital_gain")):
                        errors.append(f"{symbol} {r['date']}: invalid corporate action or volume")
            if symbol in ALL_CATALOG:
                if meta.get("identity") != ALL_CATALOG[symbol]:
                    errors.append(f"{symbol}: missing or changed security identity; investigate lifecycle")
                if required[0] < ALL_CATALOG[symbol]["inception"] or required[-1] > meta["last_date"]:
                    errors.append(f"{symbol}: interval exceeds supported security lifecycle/observed coverage; terminal proceeds unsupported")
                if meta.get("price_basis") != "unadjusted" and meta.get("last_split") and required[0] <= meta["last_split"]:
                    errors.append(f"{symbol}: interval at/before last split {meta['last_split']}; vendor split-adjusted price reconstruction is unsupported")
                if meta.get("price_basis") != "unadjusted" and any(r.get("split", 0) for r in selected):
                    errors.append(f"{symbol}: split-adjusted vendor interval contains a split; raw-price evidence required")
                if not c["execution"]["fractional"] and any(r["date"] >= days[0] and r.get("split", 0) and (r["split"] < 1 or not float(r["split"]).is_integer()) for r in selected):
                    errors.append(f"{symbol}: noninteger/reverse split may require cash-in-lieu evidence, which is unsupported")
            elif any(a["date"] in wanted for a in meta.get("ohlc_anomalies", [])):
                warnings.append(f"{symbol}: provider OHLC inconsistencies exist; this run consumes only positive close levels")
            data[symbol] = by_day
        except (ValueError, OSError, KeyError, TypeError) as exc:
            errors.append(f"{symbol}: {exc}")
    years = (date.fromisoformat(c["end"]) - date.fromisoformat(c["start"])).days / 365.2425
    if years < 20:
        warnings.append(f"Explicit interval is {years:.2f} years, below the 20-year research target")
    if any(s in EQUITY_CATALOG for s in symbols):
        warnings.append("Selected surviving US large-cap equities (current top QQQ/VOO components) introduce strong survivorship and look-ahead selection bias; no general delisted universe support.")
    warnings += ["Today's selected surviving ETFs introduce selection bias; no general delisted universe support.",
                 "Single-source retrospective data: passed defined checks does not mean proven perfectly accurate.",
                 "Signals assumed available by 23:59:59 America/New_York on observation date; actual historical publication delays unverified.",
                 "Dividend/capital-gain ex-date entitlements remain unspendable receivables; payment dates not provided.",
                 "Constant modeled costs, gross distributions, no taxes; daily bars do not establish historical spreads."]
    if c["strategy"] == "composite":
        warnings.append("Composite signals use a fixed-weight daily index that reinvests ex-date distributions. Portfolio accounting still holds distributions as receivables and residual allocation as cash.")
    if permission_policy == "diagnostic":
        warnings.insert(0, "DIAGNOSTIC ONLY: existing local snapshots are processed to test the software. This does not grant data rights or establish an accepted historical research result. No data is downloaded.")
    report = {"passed": not errors, "errors": errors, "warnings": warnings, "duration_years": years,
              "run_mode": "diagnostic" if permission_policy == "diagnostic" else "research",
              "acceptance": "refused" if errors else "diagnostic_only" if permission_policy == "diagnostic" else "passed_defined_checks",
              "source_use": {"documented": not permission_issues, "issues": permission_issues},
              "requested_start": c["start"], "requested_end": c["end"], "first_session": days[0], "last_session": days[-1],
              "sessions": len(days), "warmup_sessions": len(prior), "authorizations": authorizations,
              "coverage": {s: {k: m[k] for k in ("first_date", "last_date", "rows", "raw_sha256")} for s, m in metadata.items()}}
    if errors:
        raise Refusal(report)
    return {"sessions": days, "warmup": prior, "data": data, "metadata": metadata,
            "clocks": timestamps(days[0], days[-1]), "validation": report}
