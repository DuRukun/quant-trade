"""US large-cap equity catalog, immutable snapshot ingestion, and coverage audit.

Standalone module designed to coexist cleanly with quanttrade/market.py while
preserving the same content-addressed snapshot layout, authorization guardrails,
and refusal semantics.
"""
from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .calendar import sessions
from .permissions import authorize, check, research_authorization
from .util import canonical, digest, write_json

CSV_FIELDS = ["date", "open", "high", "low", "close", "volume", "dividend", "split", "capital_gain"]

EQUITY_LIMITATIONS = [
    "Selected surviving large-cap equities introduce survivorship and look-ahead selection bias. No historical rankings or general delisted coverage.",
    "Single-source retrospective data: passed defined structural and calendar checks does not prove historical prices or corporate actions are accurate.",
    "Dividend dates are ex-dates without payment dates; conservative accounting keeps entitlements unspendable.",
    "No point-in-time data vintage or historical publication latency evidence.",
]

EQUITY_CATALOG = {
    # Top 10 NASDAQ-listed large caps (major QQQ & VOO components)
    "AAPL": {
        "name": "Apple Inc.",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["QQQ", "VOO"],
        "sector": "Information Technology",
        "inception": "1980-12-12",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0000320193",
        "lifecycle_notes": "IPO 1980-12-12; multiple forward splits including 4-for-1 on 2020-08-31.",
    },
    "MSFT": {
        "name": "Microsoft Corporation",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["QQQ", "VOO"],
        "sector": "Information Technology",
        "inception": "1986-03-13",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0000789019",
        "lifecycle_notes": "IPO 1986-03-13; last split 2-for-1 on 2003-02-18.",
    },
    "NVDA": {
        "name": "NVIDIA Corporation",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["QQQ", "VOO"],
        "sector": "Information Technology",
        "inception": "1999-01-22",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0001045810",
        "lifecycle_notes": "IPO 1999-01-22; multiple forward splits including 10-for-1 on 2024-06-10.",
    },
    "AMZN": {
        "name": "Amazon.com, Inc.",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["QQQ", "VOO"],
        "sector": "Consumer Discretionary",
        "inception": "1997-05-15",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0001018724",
        "lifecycle_notes": "IPO 1997-05-15; 20-for-1 split on 2022-06-06.",
    },
    "META": {
        "name": "Meta Platforms, Inc.",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["QQQ", "VOO"],
        "sector": "Communication Services",
        "inception": "2012-05-18",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0001326801",
        "lifecycle_notes": "IPO 2012-05-18 as Facebook (FB); ticker changed to META on 2022-06-09.",
    },
    "AVGO": {
        "name": "Broadcom Inc.",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["QQQ", "VOO"],
        "sector": "Information Technology",
        "inception": "2009-08-06",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0001730168",
        "lifecycle_notes": "IPO 2009-08-06 as Avago Technologies; acquired Broadcom Corp in 2016; 10-for-1 split on 2024-07-15.",
    },
    "GOOGL": {
        "name": "Alphabet Inc. Class A",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["QQQ", "VOO"],
        "sector": "Communication Services",
        "inception": "2004-08-19",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0001652044",
        "lifecycle_notes": "IPO 2004-08-19 as Google Inc.; Class C (GOOG) omitted to avoid dual-class duplication; 20-for-1 split on 2022-07-18.",
    },
    "TSLA": {
        "name": "Tesla, Inc.",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["QQQ", "VOO"],
        "sector": "Consumer Discretionary",
        "inception": "2010-06-29",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0001318605",
        "lifecycle_notes": "IPO 2010-06-29; 5-for-1 split in 2020 and 3-for-1 split on 2022-08-25.",
    },
    "COST": {
        "name": "Costco Wholesale Corporation",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["QQQ", "VOO"],
        "sector": "Consumer Staples",
        "inception": "1985-12-05",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0000909832",
        "lifecycle_notes": "Public since 1985-12-05; merged with Price Club in 1993; last split 2-for-1 on 2000-01-14.",
    },
    "NFLX": {
        "name": "Netflix, Inc.",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["QQQ", "VOO"],
        "sector": "Communication Services",
        "inception": "2002-05-23",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0001065280",
        "lifecycle_notes": "IPO 2002-05-23; multiple forward splits including 7-for-1 in 2015.",
    },
    # Top 10 NYSE-listed large caps (major VOO components)
    "BRK.B": {
        "name": "Berkshire Hathaway Inc. Class B",
        "asset_class": "equity",
        "primary_exchange": "NYSE",
        "exchange_calendar": "XNYS",
        "index_membership": ["VOO"],
        "sector": "Financials",
        "inception": "1996-05-09",
        "yahoo_symbol": "BRK-B",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0001067983",
        "lifecycle_notes": "Class B shares began trading 1996-05-09; 50-for-1 split on 2010-01-21; Yahoo uses ticker BRK-B.",
    },
    "LLY": {
        "name": "Eli Lilly and Company",
        "asset_class": "equity",
        "primary_exchange": "NYSE",
        "exchange_calendar": "XNYS",
        "index_membership": ["VOO"],
        "sector": "Health Care",
        "inception": "1970-07-09",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0000059478",
        "lifecycle_notes": "NYSE listing 1970-07-09; last split 2-for-1 on 1997-10-16.",
    },
    "JPM": {
        "name": "JPMorgan Chase & Co.",
        "asset_class": "equity",
        "primary_exchange": "NYSE",
        "exchange_calendar": "XNYS",
        "index_membership": ["VOO"],
        "sector": "Financials",
        "inception": "1969-03-05",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0000019617",
        "lifecycle_notes": "NYSE listing via Chemical/Chase lineage; J.P. Morgan merger closed 2000-12-31.",
    },
    "V": {
        "name": "Visa Inc.",
        "asset_class": "equity",
        "primary_exchange": "NYSE",
        "exchange_calendar": "XNYS",
        "index_membership": ["VOO"],
        "sector": "Financials",
        "inception": "2008-03-19",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0001403161",
        "lifecycle_notes": "IPO 2008-03-19; 4-for-1 split on 2015-03-19.",
    },
    "XOM": {
        "name": "Exxon Mobil Corporation",
        "asset_class": "equity",
        "primary_exchange": "NYSE",
        "exchange_calendar": "XNYS",
        "index_membership": ["VOO"],
        "sector": "Energy",
        "inception": "1970-01-02",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0000034088",
        "lifecycle_notes": "Pre-1970 NYSE listing (Standard Oil NJ / Exxon); Mobil merger closed 1999-11-30; last split 2-for-1 on 2001-07-19.",
    },
    "WMT": {
        "name": "Walmart Inc.",
        "asset_class": "equity",
        "primary_exchange": "NASDAQ",
        "exchange_calendar": "XNYS",
        "index_membership": ["VOO"],
        "sector": "Consumer Staples",
        "inception": "1972-08-25",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0000104169",
        "lifecycle_notes": "NYSE listing 1972-08-25; transferred to Nasdaq in December 2025. Retained in the legacy NYSE basket.",
    },
    "MA": {
        "name": "Mastercard Incorporated",
        "asset_class": "equity",
        "primary_exchange": "NYSE",
        "exchange_calendar": "XNYS",
        "index_membership": ["VOO"],
        "sector": "Financials",
        "inception": "2006-05-25",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0001141391",
        "lifecycle_notes": "IPO 2006-05-25; 10-for-1 split on 2014-01-22.",
    },
    "JNJ": {
        "name": "Johnson & Johnson",
        "asset_class": "equity",
        "primary_exchange": "NYSE",
        "exchange_calendar": "XNYS",
        "index_membership": ["VOO"],
        "sector": "Health Care",
        "inception": "1944-09-25",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0000200406",
        "lifecycle_notes": "NYSE listing 1944-09-25; Kenvue separation completed 2023; last split 2-for-1 on 2001-06-13.",
    },
    "UNH": {
        "name": "UnitedHealth Group Incorporated",
        "asset_class": "equity",
        "primary_exchange": "NYSE",
        "exchange_calendar": "XNYS",
        "index_membership": ["VOO"],
        "sector": "Health Care",
        "inception": "1984-10-17",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0000731766",
        "lifecycle_notes": "IPO 1984-10-17; last split 2-for-1 on 2005-05-31.",
    },
    "HD": {
        "name": "The Home Depot, Inc.",
        "asset_class": "equity",
        "primary_exchange": "NYSE",
        "exchange_calendar": "XNYS",
        "index_membership": ["VOO"],
        "sector": "Consumer Discretionary",
        "inception": "1981-09-22",
        "identity_source": "https://www.sec.gov/edgar/browse/?CIK=0000354950",
        "lifecycle_notes": "IPO 1981-09-22; last split 3-for-2 on 1999-12-31.",
    },
}

UNIVERSES = {
    "US_LARGE_CAP_20": tuple(EQUITY_CATALOG.keys()),
    "QQQ_TOP_10": tuple(s for s, m in EQUITY_CATALOG.items() if "QQQ" in m["index_membership"]),
    # Keep the original research basket stable across Walmart's exchange transfer.
    "VOO_NYSE_TOP_10": tuple(s for s, m in EQUITY_CATALOG.items() if m["primary_exchange"] == "NYSE" or s == "WMT"),
    "VOO_TOP_20": tuple(s for s, m in EQUITY_CATALOG.items() if "VOO" in m["index_membership"]),
}

SYMBOL_ALIASES = {
    meta["yahoo_symbol"]: sym
    for sym, meta in EQUITY_CATALOG.items()
    if "yahoo_symbol" in meta
}


def resolve_symbol(symbol: str) -> str:
    """Normalize a ticker or vendor alias (e.g. BRK-B -> BRK.B) against EQUITY_CATALOG."""
    cleaned = symbol.strip().upper()
    canonical_sym = SYMBOL_ALIASES.get(cleaned, cleaned)
    if canonical_sym not in EQUITY_CATALOG:
        raise ValueError(
            f"unsupported equity symbol {symbol!r}; supported symbols: {', '.join(EQUITY_CATALOG)}"
        )
    return canonical_sym


def resolve_universe(name: str) -> list[str]:
    key = name.strip().upper()
    if key not in UNIVERSES:
        raise ValueError(f"unsupported universe {name!r}; supported universes: {', '.join(UNIVERSES)}")
    return list(UNIVERSES[key])


def yahoo_ticker(symbol: str) -> str:
    canonical_sym = resolve_symbol(symbol)
    return EQUITY_CATALOG[canonical_sym].get("yahoo_symbol", canonical_sym)


def _split_events(rows: list[dict]) -> list[dict]:
    return [{"date": r["date"], "split": r["split"]} for r in rows if r.get("split")]


def _validate_equity_rows(symbol: str, rows: list[dict]) -> None:
    if not rows:
        raise ValueError(f"{symbol}: empty dataset")
    inception = EQUITY_CATALOG[symbol]["inception"]
    dates = [r["date"] for r in rows]
    if len(dates) != len(set(dates)) or dates != sorted(dates):
        raise ValueError(f"{symbol}: dates must be strictly increasing and free of duplicates")
    if dates[0] < inception:
        raise ValueError(f"{symbol}: observation {dates[0]} precedes catalog inception {inception}")
    for r in rows:
        day = r["date"]
        if datetime.strptime(day, "%Y-%m-%d").date().isoformat() != day:
            raise ValueError(f"{symbol}: invalid ISO date {day!r}")
        for key in ("open", "high", "low", "close"):
            val = r.get(key)
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val) or val <= 0:
                raise ValueError(f"{symbol} {day}: invalid {key} price {val!r}")
        if r["high"] < max(r["open"], r["close"]) or r["low"] > min(r["open"], r["close"]) or r["high"] < r["low"]:
            raise ValueError(f"{symbol} {day}: inconsistent OHLC")
        for key in ("volume", "dividend", "split", "capital_gain"):
            val = r.get(key)
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val) or val < 0:
                raise ValueError(f"{symbol} {day}: invalid {key} value {val!r}")


def download_equity(symbol: str, root: Path) -> dict:
    """Download daily equity history via Yahoo Finance after verifying authorization.

    Yahoo history is split-adjusted even with auto_adjust=False. Intervals on or
    before the final split are flagged/refused by audit and validation until
    unadjusted raw-price evidence is imported.
    """
    canonical_sym = resolve_symbol(symbol)
    root = Path(root)
    authorize(root, "Yahoo Finance")

    from curl_cffi.requests import Session
    import yfinance as yf

    class Recorder(Session):
        def __init__(self):
            super().__init__(impersonate="chrome")
            self.charts = []

        def get(self, url, **kwargs):
            response = super().get(url, **kwargs)
            if "/finance/chart/" in url and response.status_code == 200:
                self.charts.append({"source_url": url.split("?")[0], "body": response.json()})
            return response

    provider_symbol = yahoo_ticker(canonical_sym)
    session = Recorder()
    try:
        history = yf.Ticker(provider_symbol, session=session).history(
            period="max",
            auto_adjust=False,
            back_adjust=False,
            actions=True,
            repair=False,
            rounding=False,
            raise_errors=True,
        )
    except Exception as exc:
        raise ValueError(
            f"Yahoo download failed for {canonical_sym} ({provider_symbol}); no data replaced. Retry later: {exc}"
        ) from exc
    finally:
        session.close()

    if history.empty or not session.charts:
        raise ValueError(f"no history or raw chart response for {canonical_sym}")

    raw = canonical(session.charts)
    snapshot = digest(raw)
    rows = []
    for stamp, row in history.iterrows():
        rows.append({
            "date": stamp.tz_convert("America/New_York").date().isoformat(),
            "open": float(row["Open"]),
            "high": float(row["High"]),
            "low": float(row["Low"]),
            "close": float(row["Close"]),
            "adjusted_close": float(row["Adj Close"]),
            "volume": float(row["Volume"]),
            "dividend": float(row["Dividends"]),
            "split": float(row["Stock Splits"]),
            "capital_gain": float(row.get("Capital Gains", 0.0)),
        })
    _validate_equity_rows(canonical_sym, rows)
    normalized = canonical(rows)

    raw_path = root / "raw" / canonical_sym / f"{snapshot}.json"
    normalized_path = root / "normalized" / canonical_sym / f"{snapshot}.json"
    manifest_path = root / "manifests" / canonical_sym / f"{snapshot}.json"
    for path, content in ((raw_path, raw), (normalized_path, normalized)):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.read_bytes() != content:
            raise ValueError(f"immutable snapshot collision or corruption: {path}")
        if not path.exists():
            path.write_bytes(content)

    splits = _split_events(rows)
    meta = {
        "schema_version": 1,
        "normalizer_version": 1,
        "symbol": canonical_sym,
        "provider_symbol": provider_symbol,
        "provider": "Yahoo Finance via yfinance 0.2.66",
        "price_basis": "split_adjusted_vendor",
        "raw_sha256": snapshot,
        "normalized_sha256": digest(normalized),
        "format": "json",
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "rows": len(rows),
        "first_date": rows[0]["date"],
        "last_date": rows[-1]["date"],
        "identity": EQUITY_CATALOG[canonical_sym],
        "last_split": splits[-1]["date"] if splits else None,
        "split_events": splits,
        "dividend_count": sum(1 for r in rows if r["dividend"] > 0),
        "lifecycle": (
            "selected surviving US large-cap equity; runs after last observation or before "
            "catalog inception refused; no general delisted coverage"
        ),
        "source_url": session.charts[-1]["source_url"],
        "limitations": [
            *EQUITY_LIMITATIONS,
            "Yahoo split-adjusted OHLC: refuse intervals at/before final split until unadjusted raw-price evidence is imported.",
        ],
    }
    if manifest_path.exists():
        prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        if prior["normalized_sha256"] != meta["normalized_sha256"]:
            raise ValueError("same raw data produced different normalization; version adapter first")
        meta = prior
    else:
        write_json(manifest_path, meta)
    write_json(root / "manifests" / f"{canonical_sym}-latest.json", meta)
    return meta


def import_equity_csv(symbol: str, root: Path, path: Path, source: dict) -> dict:
    """Import explicitly authorized, unadjusted daily equity observations from CSV."""
    canonical_sym = resolve_symbol(symbol)
    root = Path(root)
    required_meta = {"provider", "source_url", "retrieved_utc", "authorization", "price_basis"}
    if not isinstance(source, dict) or set(source) != required_meta or not source["provider"] or not source["source_url"]:
        raise ValueError("import metadata requires provider/source_url/retrieved_utc/authorization/price_basis")
    check(source["authorization"], source["provider"], local_only=True)
    retrieved = datetime.fromisoformat(source["retrieved_utc"])
    if retrieved.tzinfo is None or source["price_basis"] != "unadjusted":
        raise ValueError("retrieval time needs a timezone and price_basis must be unadjusted")

    content = Path(path).read_bytes()
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    if reader.fieldnames != CSV_FIELDS:
        raise ValueError(f"CSV fields must be {CSV_FIELDS}; do not use adjusted prices or omit actions")

    rows = []
    for raw_row in reader:
        if any(raw_row.get(field) is None or str(raw_row[field]).strip() == "" for field in CSV_FIELDS):
            raise ValueError(f"{canonical_sym}: blank or missing CSV cell on row {raw_row.get('date')!r}")
        rows.append({"date": raw_row["date"].strip(), **{k: float(raw_row[k]) for k in CSV_FIELDS[1:]}})

    _validate_equity_rows(canonical_sym, rows)
    raw = canonical({"original_csv_base64": base64.b64encode(content).decode("ascii"), "source_metadata": source})
    return _store_equity(root, canonical_sym, rows, raw, source,
                         "User-supplied provenance and rights evidence; not independently authenticated.")


def _store_equity(root, canonical_sym, rows, raw, source, limitation):
    normalized = canonical(rows)
    snapshot = digest(raw)
    splits = _split_events(rows)

    meta = {
        "schema_version": 1,
        "normalizer_version": 1,
        "symbol": canonical_sym,
        **source,
        "raw_sha256": snapshot,
        "normalized_sha256": digest(normalized),
        "format": "json",
        "first_date": rows[0]["date"],
        "last_date": rows[-1]["date"],
        "rows": len(rows),
        "last_split": splits[-1]["date"] if splits else None,
        "split_events": splits,
        "dividend_count": sum(1 for r in rows if r["dividend"] > 0),
        "identity": EQUITY_CATALOG[canonical_sym],
        "lifecycle": (
            "selected surviving US large-cap equity; runs after last observation or before "
            "catalog inception refused; no general delisted coverage"
        ),
        "limitations": [
            *EQUITY_LIMITATIONS,
            limitation,
        ],
    }
    for directory, payload in (("raw", raw), ("normalized", normalized)):
        target = root / directory / canonical_sym / f"{snapshot}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.read_bytes() != payload:
            raise ValueError(f"immutable imported snapshot collision: {target}")
        if not target.exists():
            target.write_bytes(payload)

    manifest_path = root / "manifests" / canonical_sym / f"{snapshot}.json"
    if manifest_path.exists():
        prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        if prior["normalized_sha256"] != meta["normalized_sha256"]:
            raise ValueError("same raw data produced different normalization; version adapter first")
        meta = prior
    else:
        write_json(manifest_path, meta)
    write_json(root / "manifests" / f"{canonical_sym}-latest.json", meta)
    return meta


def import_equity_batch(
    root: Path,
    csv_dir: Path,
    default_metadata: dict | None = None,
    symbols: list[str] | None = None,
) -> dict:
    """Batch-import authorized unadjusted equity CSVs from a local directory.

    Looks for <SYMBOL>.csv (or <YAHOO_SYMBOL>.csv, e.g. BRK-B.csv) and optional
    per-symbol <SYMBOL>.meta.json overriding default_metadata. Never fabricates
    missing files; missing symbols are explicitly reported.
    """
    root = Path(root)
    csv_dir = Path(csv_dir)
    if not csv_dir.is_dir():
        raise ValueError(f"CSV directory does not exist: {csv_dir}")

    target_symbols = [resolve_symbol(s) for s in symbols] if symbols else list(EQUITY_CATALOG.keys())
    imported, missing_files, failed = {}, [], {}

    for sym in target_symbols:
        candidates = [csv_dir / f"{sym}.csv"]
        alias = EQUITY_CATALOG[sym].get("yahoo_symbol")
        if alias:
            candidates.append(csv_dir / f"{alias}.csv")
        csv_path = next((p for p in candidates if p.exists()), None)
        if csv_path is None:
            missing_files.append(sym)
            continue

        meta_candidates = [csv_dir / f"{sym}.meta.json"]
        if alias:
            meta_candidates.append(csv_dir / f"{alias}.meta.json")
        meta_path = next((p for p in meta_candidates if p.exists()), None)
        if meta_path is not None:
            source = json.loads(meta_path.read_text(encoding="utf-8"))
        elif default_metadata is not None:
            source = json.loads(json.dumps(default_metadata))
        else:
            failed[sym] = "no per-symbol .meta.json and no default metadata provided"
            continue

        try:
            manifest = import_equity_csv(sym, root, csv_path, source)
            imported[sym] = {
                "raw_sha256": manifest["raw_sha256"],
                "first_date": manifest["first_date"],
                "last_date": manifest["last_date"],
                "rows": manifest["rows"],
                "last_split": manifest["last_split"],
            }
        except (ValueError, OSError, KeyError, TypeError) as exc:
            failed[sym] = str(exc)

    return {
        "requested": len(target_symbols),
        "imported_count": len(imported),
        "missing_count": len(missing_files),
        "failed_count": len(failed),
        "imported": imported,
        "missing_files": missing_files,
        "failed": failed,
    }


def _next_session_after(day_iso: str, max_end_iso: str) -> str | None:
    start_probe = (date.fromisoformat(day_iso) + timedelta(days=1)).isoformat()
    if start_probe > max_end_iso:
        return None
    following = sessions(start_probe, max_end_iso)
    return following[0] if following else None


def audit_equity(
    symbol: str,
    root: Path,
    *,
    start: str | None = None,
    end: str | None = None,
    warmup_sessions: int = 0,
    permission_policy: str = "require",
    fractional: bool = False,
) -> dict:
    """Validate a stored equity snapshot for integrity, calendar completeness, splits, and permissions."""
    if permission_policy not in ("require", "diagnostic"):
        raise ValueError("permission_policy must be require or diagnostic")
    if warmup_sessions < 0 or type(warmup_sessions) is not int:
        raise ValueError("warmup_sessions must be a non-negative integer")

    canonical_sym = resolve_symbol(symbol)
    catalog_entry = EQUITY_CATALOG[canonical_sym]
    root = Path(root)
    errors, warnings, categories = [], [], set()

    from .market import load_snapshot
    try:
        rows, meta = load_snapshot(root, canonical_sym)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return {
            "symbol": canonical_sym,
            "present": False,
            "passed": False,
            "acceptance": "refused",
            "categories": ["missing_snapshot"],
            "errors": [str(exc)],
            "warnings": [],
            "identity": catalog_entry,
        }

    permission_issue = None
    authorization = None
    try:
        authorization = research_authorization(root, meta)
    except ValueError as exc:
        permission_issue = str(exc)
        categories.add("permission_unresolved")
        if permission_policy == "require":
            errors.append(permission_issue)
        else:
            warnings.append(permission_issue)

    if meta.get("identity") != catalog_entry:
        errors.append(f"{canonical_sym}: missing or changed security identity; investigate lifecycle")
        categories.add("identity_mismatch")

    first_obs = meta["first_date"]
    last_obs = meta["last_date"]
    eval_start = start or first_obs
    eval_end = end or last_obs

    if eval_start >= eval_end:
        errors.append(f"{canonical_sym}: start {eval_start} must precede end {eval_end}")
        categories.add("invalid_interval")
        required_days = []
        eval_days = []
    else:
        eval_days = sessions(eval_start, eval_end)
        if len(eval_days) < 2:
            errors.append(f"{canonical_sym}: fewer than two XNYS trading sessions in [{eval_start}, {eval_end}]")
            categories.add("invalid_interval")
            required_days = eval_days
        else:
            prior = []
            if warmup_sessions > 0:
                before = (date.fromisoformat(eval_start) - timedelta(days=warmup_sessions * 3 + 30)).isoformat()
                prior = [d for d in sessions(before, eval_end) if d < eval_days[0]][-warmup_sessions:]
                if len(prior) < warmup_sessions:
                    errors.append(f"{canonical_sym}: insufficient calendar warm-up range")
                    categories.add("missing_sessions")
            required_days = prior + eval_days

    selected = []
    missing_sessions = []
    extra_sessions = []
    if required_days:
        wanted = set(required_days)
        selected = [r for r in rows if required_days[0] <= r["date"] <= required_days[-1]]
        dates = [r["date"] for r in selected]
        if len(dates) != len(set(dates)) or dates != sorted(dates):
            errors.append(f"{canonical_sym}: duplicate or unordered observations")
            categories.add("integrity_error")
        by_day = {r["date"]: r for r in selected}
        missing_sessions = sorted(wanted - set(by_day))
        extra_sessions = sorted(set(by_day) - wanted)
        if missing_sessions:
            errors.append(
                f"{canonical_sym}: missing {len(missing_sessions)} required XNYS sessions, "
                f"first={missing_sessions[:8]}; obtain complete data or explicitly change interval"
            )
            categories.add("missing_sessions")
        if extra_sessions:
            errors.append(f"{canonical_sym}: unexpected non-session observations {extra_sessions[:8]}")
            categories.add("integrity_error")

        for r in selected:
            if any(
                not isinstance(r.get(k), (int, float)) or isinstance(r.get(k), bool) or not math.isfinite(r[k]) or r[k] <= 0
                for k in ("open", "high", "low", "close")
            ):
                errors.append(f"{canonical_sym} {r['date']}: invalid required OHLC prices")
                categories.add("integrity_error")
                break
            if r["high"] < max(r["open"], r["close"]) or r["low"] > min(r["open"], r["close"]) or r["high"] < r["low"]:
                errors.append(f"{canonical_sym} {r['date']}: inconsistent OHLC")
                categories.add("integrity_error")
                break
            if any(
                not isinstance(r.get(k), (int, float)) or isinstance(r.get(k), bool) or not math.isfinite(r[k]) or r[k] < 0
                for k in ("volume", "dividend", "split", "capital_gain")
            ):
                errors.append(f"{canonical_sym} {r['date']}: invalid corporate action or volume")
                categories.add("integrity_error")
                break

        if required_days[0] < catalog_entry["inception"] or required_days[-1] > last_obs:
            errors.append(
                f"{canonical_sym}: interval [{required_days[0]}, {required_days[-1]}] exceeds supported "
                f"lifecycle/observed coverage [{catalog_entry['inception']}, {last_obs}]"
            )
            categories.add("lifecycle_inception")

        is_unadjusted = meta.get("price_basis") == "unadjusted"
        last_split = meta.get("last_split")
        if not is_unadjusted and last_split and required_days[0] <= last_split:
            errors.append(
                f"{canonical_sym}: interval starts on/before last split {last_split}; "
                "vendor split-adjusted price reconstruction is unsupported"
            )
            categories.add("split_refusal")
        if not is_unadjusted and any(r.get("split", 0) for r in selected):
            errors.append(
                f"{canonical_sym}: split-adjusted vendor interval contains a split; unadjusted raw-price evidence required"
            )
            categories.add("split_refusal")
        if not fractional and any(
            r["date"] >= eval_days[0]
            and r.get("split", 0)
            and (r["split"] < 1 or not float(r["split"]).is_integer())
            for r in selected
        ):
            errors.append(
                f"{canonical_sym}: noninteger/reverse split may require cash-in-lieu evidence, which is unsupported"
            )
            categories.add("split_refusal")

    # Compute earliest usable start date for this snapshot given inception & split policy.
    earliest_usable = max(first_obs, catalog_entry["inception"])
    if meta.get("price_basis") != "unadjusted" and meta.get("last_split"):
        post_split = _next_session_after(meta["last_split"], last_obs)
        earliest_usable = max(earliest_usable, post_split) if post_split else None

    return {
        "symbol": canonical_sym,
        "present": True,
        "passed": not errors,
        "acceptance": "refused" if errors else "diagnostic_only" if permission_policy == "diagnostic" else "passed_defined_checks",
        "categories": sorted(categories),
        "errors": errors,
        "warnings": warnings,
        "source_use": {"documented": permission_issue is None, "issue": permission_issue},
        "authorization": authorization,
        "price_basis": meta.get("price_basis", "split_adjusted_vendor"),
        "provider": meta.get("provider"),
        "raw_sha256": meta["raw_sha256"],
        "rows": meta["rows"],
        "first_date": first_obs,
        "last_date": last_obs,
        "last_split": meta.get("last_split"),
        "earliest_usable_date": earliest_usable,
        "missing_sessions_count": len(missing_sessions),
        "extra_sessions_count": len(extra_sessions),
        "identity": catalog_entry,
    }


def audit_universe(
    symbols: list[str],
    root: Path,
    *,
    start: str | None = None,
    end: str | None = None,
    warmup_sessions: int = 0,
    permission_policy: str = "diagnostic",
    fractional: bool = False,
) -> dict:
    """Audit a multi-stock universe and compute common observed and usable date windows."""
    resolved = [resolve_symbol(s) for s in symbols]
    results = {
        sym: audit_equity(
            sym,
            root,
            start=start,
            end=end,
            warmup_sessions=warmup_sessions,
            permission_policy=permission_policy,
            fractional=fractional,
        )
        for sym in resolved
    }
    present = [r for r in results.values() if r["present"]]
    ready = [sym for sym, r in results.items() if r["passed"]]
    blocked = {sym: r["categories"] for sym, r in results.items() if not r["passed"]}

    common_observed = None
    if present and len(present) == len(resolved):
        obs_start = max(r["first_date"] for r in present)
        obs_end = min(r["last_date"] for r in present)
        if obs_start < obs_end:
            common_observed = {"start": obs_start, "end": obs_end}

    common_usable = None
    if common_observed and not blocked:
        # Never extend the verified range past the interval checked for gaps.
        checked = sessions(start or common_observed["start"], end or common_observed["end"])
        if len(checked) >= 2:
            common_usable = {"start": checked[0], "end": checked[-1]}

    return {
        "run_mode": permission_policy,
        "requested_start": start,
        "requested_end": end,
        "warmup_sessions": warmup_sessions,
        "total_symbols": len(resolved),
        "present_count": len(present),
        "ready_count": len(ready),
        "blocked_count": len(blocked),
        "ready_symbols": ready,
        "blocked_symbols": blocked,
        "common_observed_window": common_observed,
        "common_usable_window": common_usable,
        "limitations": EQUITY_LIMITATIONS,
        "symbols": results,
    }


def _select_symbols(args) -> list[str]:
    if getattr(args, "symbols", None):
        return [resolve_symbol(s) for s in args.symbols]
    return resolve_universe(args.universe)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m quanttrade.equities")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("catalog", help="list supported US large-cap equities and metadata")
    p.add_argument("--universe", default="US_LARGE_CAP_20", choices=sorted(UNIVERSES))
    p.add_argument("--exchange", choices=("NYSE", "NASDAQ"))

    p = sub.add_parser("status", help="check local snapshot coverage and freshness")
    p.add_argument("--universe", default="US_LARGE_CAP_20", choices=sorted(UNIVERSES))
    p.add_argument("symbols", nargs="*")

    p = sub.add_parser("download", help="download equity history via Yahoo Finance (requires authorization)")
    p.add_argument("--universe", default="US_LARGE_CAP_20", choices=sorted(UNIVERSES))
    p.add_argument("--refresh", action="store_true", help="bypass 24h local cache check")
    p.add_argument("symbols", nargs="*")

    p = sub.add_parser("import-csv", help="import an authorized unadjusted equity CSV")
    p.add_argument("symbol")
    p.add_argument("--csv", type=Path, required=True)
    p.add_argument("--metadata", type=Path, required=True)

    p = sub.add_parser("import-batch", help="batch-import authorized unadjusted equity CSVs from a folder")
    p.add_argument("--dir", type=Path, required=True)
    p.add_argument("--metadata", type=Path)
    p.add_argument("--universe", default="US_LARGE_CAP_20", choices=sorted(UNIVERSES))
    p.add_argument("symbols", nargs="*")

    p = sub.add_parser("audit", help="audit integrity, calendar completeness, splits, and permissions")
    p.add_argument("--universe", default="US_LARGE_CAP_20", choices=sorted(UNIVERSES))
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--warmup", type=int, default=0)
    p.add_argument("--mode", choices=("require", "diagnostic"), default="diagnostic")
    p.add_argument("--fractional", action="store_true")
    p.add_argument("--output", type=Path)
    p.add_argument("symbols", nargs="*")

    args = parser.parse_args(argv)
    try:
        if args.command == "catalog":
            syms = resolve_universe(args.universe)
            items = [
                {"symbol": s, **EQUITY_CATALOG[s]}
                for s in syms
                if not args.exchange or EQUITY_CATALOG[s]["primary_exchange"] == args.exchange
            ]
            print(json.dumps({"universe": args.universe, "count": len(items), "equities": items}, indent=2))
            return 0

        if args.command == "status":
            from .market import load_snapshot
            syms = _select_symbols(args)
            rows = {}
            for sym in syms:
                try:
                    _, cached = load_snapshot(args.data_dir, sym)
                    age = (date.today() - date.fromisoformat(cached["last_date"])).days
                    rows[sym] = {
                        "present": True,
                        "first_date": cached["first_date"],
                        "last_date": cached["last_date"],
                        "rows": cached["rows"],
                        "last_split": cached.get("last_split"),
                        "price_basis": cached.get("price_basis", "split_adjusted_vendor"),
                        "raw_sha256": cached["raw_sha256"],
                        "calendar_days_since_latest": age,
                        "update_check_due": age >= 7,
                    }
                except ValueError as exc:
                    rows[sym] = {"present": False, "error": str(exc)}
            print(json.dumps(rows, indent=2))
            return 0

        if args.command == "download":
            from .market import load_snapshot
            syms = _select_symbols(args)
            results = []
            for sym in syms:
                cached = None
                try:
                    _, cached = load_snapshot(args.data_dir, sym)
                except ValueError:
                    pass
                recent = (
                    cached
                    and not args.refresh
                    and (datetime.now(timezone.utc) - datetime.fromisoformat(cached["retrieved_utc"])).total_seconds() < 86400
                )
                if recent:
                    results.append({"symbol": sym, "cache": "verified snapshot less than 24 hours old", "snapshot": cached["raw_sha256"]})
                else:
                    meta = download_equity(sym, args.data_dir)
                    results.append({
                        "symbol": sym,
                        "first_date": meta["first_date"],
                        "last_date": meta["last_date"],
                        "rows": meta["rows"],
                        "last_split": meta["last_split"],
                        "snapshot": meta["raw_sha256"],
                    })
            print(json.dumps(results, indent=2))
            return 0

        if args.command == "import-csv":
            source = json.loads(args.metadata.read_text(encoding="utf-8"))
            meta = import_equity_csv(args.symbol, args.data_dir, args.csv, source)
            print(json.dumps({
                "symbol": meta["symbol"],
                "raw_sha256": meta["raw_sha256"],
                "first_date": meta["first_date"],
                "last_date": meta["last_date"],
                "rows": meta["rows"],
                "last_split": meta["last_split"],
            }, indent=2))
            return 0

        if args.command == "import-batch":
            default_meta = json.loads(args.metadata.read_text(encoding="utf-8")) if args.metadata else None
            syms = _select_symbols(args)
            summary = import_equity_batch(args.data_dir, args.dir, default_metadata=default_meta, symbols=syms)
            print(json.dumps(summary, indent=2))
            return 0 if summary["failed_count"] == 0 else 1

        if args.command == "audit":
            syms = _select_symbols(args)
            report = audit_universe(
                syms,
                args.data_dir,
                start=args.start,
                end=args.end,
                warmup_sessions=args.warmup,
                permission_policy=args.mode,
                fractional=args.fractional,
            )
            if args.output:
                if args.output.exists():
                    raise ValueError(f"audit output already exists: {args.output}")
                write_json(args.output, report)
            print(json.dumps(report, indent=2))
            return 0 if report["blocked_count"] == 0 else 3

    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
