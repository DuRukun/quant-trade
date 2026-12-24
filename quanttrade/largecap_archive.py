"""Acquire and verify one fixed, attributed large-cap research dataset."""
import argparse
import csv
import io
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from .calendar import sessions
from .equities import (EQUITY_CATALOG, _store_equity, _validate_equity_rows,
                       audit_universe, yahoo_ticker)
from .permissions import SCOPE, check
from .util import canonical, digest, write_csv, write_json

REF = "parsalatifi/s-and-p-500-us-stock-market-data"
VERSION = 3
SHA = "ccdd8ad2150dd3ddb5c080e162b7980be06b5a1b2952e2b5e6296f1afebe528c"
PAGE = f"https://www.kaggle.com/datasets/{REF}/versions/{VERSION}"
API = "https://www.kaggle.com/api/v1/datasets/"
PROVIDER = "parsalatifi / Kaggle, S&P 500 US Stock Market Data 2026 v3"
LICENSE = "CC BY-SA 4.0"
FIELDS = {"Open": "open", "High": "high", "Low": "low", "Close": "close",
          "Adj Close": "adjusted_close", "Volume": "volume", "Dividends": "dividend",
          "Stock Splits": "split"}


def acquire(folder, download):
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / "parsalatifi-v3.zip"
    receipt = archive.with_suffix(".json")
    if download and not archive.exists() and not receipt.exists():
        with urlopen(API + "view/" + REF, timeout=30) as response:
            info = json.load(response)
        if info["currentVersionNumber"] != VERSION or info["licenseName"] != LICENSE:
            raise ValueError("Dataset version or license changed. Review before downloading.")
        with urlopen(API + "download/" + REF + "?datasetVersionNumber=3", timeout=120) as response:
            payload = response.read()
        if digest(payload) != SHA:
            raise ValueError("Unexpected archive checksum")
        archive.write_bytes(payload)
        write_json(receipt, dict(ref=REF, version=VERSION, license=LICENSE, sha256=SHA,
                                 description=info["description"], retrieved=datetime.now(timezone.utc).isoformat()))
    info = json.loads(receipt.read_text(encoding="utf-8"))
    if (info["ref"], info["version"], info["license"], info["sha256"]) != (REF, VERSION, LICENSE, SHA):
        raise ValueError("Source receipt mismatch")
    payload = archive.read_bytes()
    if digest(payload) != SHA:
        raise ValueError("Unexpected archive checksum")
    return payload, info["retrieved"]


def extract(stream, symbols):
    aliases = {yahoo_ticker(s): s for s in symbols}
    records = {s: [] for s in symbols}
    reader = csv.reader(stream)
    header = next(reader)
    if len(header) != len(FIELDS) + 2 or set(header) != {"Date", "Ticker", *FIELDS}:
        raise ValueError("Unexpected master CSV schema")
    ticker = header.index("Ticker")
    for values in reader:
        if len(values) != len(header):
            raise ValueError(f"Malformed row {reader.line_num}")
        symbol = aliases.get(values[ticker])
        if symbol:
            records[symbol].append(dict(zip(header, values)))
    return records


def normalize(symbol, records):
    rows = []
    for record in records:
        row = {dest: float(record[key]) for key, dest in FIELDS.items()}
        if not math.isfinite(row["adjusted_close"]) or row["adjusted_close"] <= 0:
            raise ValueError(f"{symbol}: invalid adjusted close")
        # Common stock, no separate fund capital-gains distribution field.
        rows.append(dict(row, date=record["Date"], capital_gain=0.0))
    _validate_equity_rows(symbol, rows)
    return rows


def build(root, download=False):
    folder = root / "equity-sources"
    payload, retrieved = acquire(folder, download)
    symbols = list(EQUITY_CATALOG)
    with ZipFile(io.BytesIO(payload)) as archive, archive.open("master_stock_data.csv") as member:
        records = extract(io.TextIOWrapper(member, encoding="utf-8-sig", newline=""), symbols)
    auth = check(dict(provider=PROVIDER, scope=SCOPE, evidence=PAGE,
                      basis="Dataset publisher lists CC BY-SA 4.0 for this version. Attribution and ShareAlike apply."), PROVIDER)
    series = {}
    for symbol, original in records.items():
        # Catalog support for XOM starts in 1970. Preserve earlier records in raw.
        supported = [r for r in original if not (symbol == "XOM" and r["Date"] < "1970-01-02")]
        series[symbol] = normalize(symbol, supported)

    dates = sessions(min(r[0]["date"] for r in series.values()), max(r[-1]["date"] for r in series.values()))
    coverage, panel, pending = {}, {d: {"date": d} for d in dates}, {}
    for symbol, rows in series.items():
        source = dict(provider=PROVIDER, source_url=PAGE, retrieved_utc=retrieved,
                      authorization=auth, archive_sha256=SHA, price_basis="split_adjusted_vendor",
                      license_url="https://creativecommons.org/licenses/by-sa/4.0/",
                      provider_symbol=yahoo_ticker(symbol), excluded_before_catalog=len(records[symbol])-len(rows))
        raw = canonical(dict(source=source, records=records[symbol]))
        latest = root / "manifests" / f"{symbol}-latest.json"
        if latest.exists() and json.loads(latest.read_text())["raw_sha256"] != digest(raw):
            raise ValueError(f"{symbol}: refusing to replace another source. Use a separate --data-dir.")
        for row in rows:
            if row["date"] not in panel:
                raise ValueError(f"{symbol}: unexpected non-session {row['date']}")
            panel[row["date"]][symbol] = row["adjusted_close"]
        missing = [d for d in dates if rows[0]["date"] <= d <= rows[-1]["date"] and symbol not in panel[d]]
        coverage[symbol] = dict(missing_sessions=missing, zero_volume=[r["date"] for r in rows if not r["volume"]])
        pending[symbol] = raw, source
    for symbol, (raw, source) in pending.items():
        meta = _store_equity(root, symbol, series[symbol], raw, source,
                             "Split-adjusted OHLC. Adj Close for diagnostics only. No separate capital gains field for stocks.")
        coverage[symbol].update({k: meta[k] for k in ("first_date", "last_date", "rows", "last_split",
                                                       "raw_sha256", "excluded_before_catalog")})
    write_csv(folder / "adjusted-close.csv", [dict(date=d, **{s: panel[d].get(s) for s in symbols}) for d in dates])
    write_json(folder / "coverage.json", dict(provider=PROVIDER, source=PAGE, license=LICENSE, symbols=coverage))
    start = max(max(r[0]["date"] for r in series.values()),
                max(r["date"] for rows in series.values() for r in rows if r["split"]))
    first = next(d for d in dates if d > start)
    gap = next((d for d in dates if d >= first and len(panel[d]) != len(symbols)+1), None)
    last = dates[dates.index(gap)-1] if gap else dates[-1]
    if last <= first:
        raise ValueError("No continuous post-split common window")
    audit = audit_universe(symbols, root, start=first, end=last, permission_policy="require")
    write_json(folder / "post-split-audit.json", audit)
    print(sum(m["rows"] for m in coverage.values()), "observations;", audit["ready_count"],
          "symbols passed", first, "through", last)
    if audit["blocked_count"]:
        raise ValueError(audit["blocked_symbols"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--download", action="store_true", help="Fetch the pinned archive if absent")
    args = parser.parse_args()
    build(args.data_dir, args.download)
