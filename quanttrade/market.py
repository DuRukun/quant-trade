"""Free personal-use ETF adapter and offline immutable snapshot loading.

Yahoo history is split-adjusted even with auto_adjust=False. Until an independent
raw-price reconstruction is verified, a run before/through the final split in a
snapshot is refused. Adjusted Close is retained for diagnostics, never traded.
"""
import csv
import io
import json
import base64
import math
from datetime import datetime, timezone
from pathlib import Path
from .util import canonical, digest, write_json
from .permissions import authorize, check
from .equities import EQUITY_CATALOG, download_equity, import_equity_csv

CATALOG = {
    "SPY": {"inception": "1993-01-22", "name": "SPDR S&P 500 ETF Trust", "exchange_calendar": "XNYS",
            "identity_source": "https://www.ssga.com/us/en/individual/etfs/spdr-sp-500-etf-trust-spy"},
    "QQQ": {"inception": "1999-03-10", "name": "Invesco QQQ", "exchange_calendar": "XNYS",
            "identity_source": "https://www.invesco.com/qqq-etf/en/about.html"},
}

ALL_CATALOG = {**CATALOG, **EQUITY_CATALOG}


def download_etf(symbol, root):
    if symbol in EQUITY_CATALOG:
        return download_equity(symbol, root)
    authorize(root, "Yahoo Finance")
    if symbol not in CATALOG:
        raise ValueError("instrument catalog supports SPY, QQQ, and cataloged US large-cap equities only")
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

    session = Recorder()
    try:
        history = yf.Ticker(symbol, session=session).history(period="max", auto_adjust=False,
                   back_adjust=False, actions=True, repair=False, rounding=False, raise_errors=True)
    except Exception as exc:
        raise ValueError(f"Yahoo download failed for {symbol}; no data replaced. Retry later: {exc}") from exc
    finally:
        session.close()
    if history.empty or not session.charts:
        raise ValueError(f"no history or raw chart response for {symbol}")
    # Store decoded upstream JSON, not an export pretending to be a raw response.
    raw = canonical(session.charts)
    snapshot = digest(raw)
    rows = []
    for stamp, row in history.iterrows():
        rows.append({"date": stamp.tz_convert("America/New_York").date().isoformat(),
                     **{name: float(row[column]) for name, column in {
                         "open": "Open", "high": "High", "low": "Low", "close": "Close",
                         "adjusted_close": "Adj Close", "volume": "Volume", "dividend": "Dividends",
                         "split": "Stock Splits"}.items()},
                     "capital_gain": float(row.get("Capital Gains", 0.0))})
    normalized = canonical(rows)  # rejects NaN and infinity
    raw_path = root / "raw" / symbol / f"{snapshot}.json"
    normalized_path = root / "normalized" / symbol / f"{snapshot}.json"
    manifest_path = root / "manifests" / symbol / f"{snapshot}.json"
    for path, content in ((raw_path, raw), (normalized_path, normalized)):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.read_bytes() != content:
            raise ValueError(f"immutable snapshot collision or corruption: {path}")
        path.write_bytes(content)
    meta = {"schema_version": 1, "normalizer_version": 1, "symbol": symbol,
            "provider": "Yahoo Finance via yfinance 0.2.66", "raw_sha256": snapshot,
            "normalized_sha256": digest(normalized), "format": "json",
            "retrieved_utc": datetime.now(timezone.utc).isoformat(), "rows": len(rows),
            "first_date": rows[0]["date"], "last_date": rows[-1]["date"],
            "identity": CATALOG[symbol], "last_split": max((r["date"] for r in rows if r["split"]), default=None),
            "lifecycle": "selected surviving ETF; runs after last observation or before catalog inception refused; no general delisted coverage",
            "source_url": session.charts[-1]["source_url"],
            "limitations": ["retrospective provider data; no point-in-time vintage guarantee", "Yahoo split-adjusted OHLC: refuse intervals at/before final split",
                            "dividend dates are ex-dates; payment dates absent; keep proceeds unspendable", "single-source prices and actions; not independently proven accurate"]}
    if manifest_path.exists():
        prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        if prior["normalized_sha256"] != meta["normalized_sha256"]:
            raise ValueError("same raw data produced different normalization; version adapter first")
        meta = prior
    else:
        write_json(manifest_path, meta)
    write_json(root / "manifests" / f"{symbol}-latest.json", meta)
    return meta


def import_csv(symbol, root, path, source):
    """Import explicitly authorized, unadjusted ETF, equity, or index daily observations."""
    if symbol in EQUITY_CATALOG:
        return import_equity_csv(symbol, root, path, source)
    if symbol not in {*CATALOG, "VIX", "VXN", "VIX3M"}:
        raise ValueError("unsupported import symbol")
    required_meta = {"provider", "source_url", "retrieved_utc", "authorization", "price_basis"}
    if not isinstance(source, dict) or set(source) != required_meta or not source["provider"] or not source["source_url"]:
        raise ValueError("import metadata requires provider/source_url/retrieved_utc/authorization/price_basis")
    check(source["authorization"], source["provider"], local_only=True)
    retrieved = datetime.fromisoformat(source["retrieved_utc"])
    if retrieved.tzinfo is None or source["price_basis"] != "unadjusted":
        raise ValueError("retrieval time needs a timezone and price_basis must be unadjusted")
    content = Path(path).read_bytes()
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    fields = ["date", "open", "high", "low", "close", "volume", "dividend", "split", "capital_gain"]
    if symbol == "VIX3M" and reader.fieldnames == ["date", "close"]:
        fields = reader.fieldnames
    elif reader.fieldnames != fields:
        if symbol == "VIX3M":
            raise ValueError(f"VIX3M CSV fields must be date,close or {fields}")
        raise ValueError(f"CSV fields must be {fields}; do not use adjusted prices or omit actions")
    rows = []
    for r in reader:
        day = datetime.strptime(r["date"], "%Y-%m-%d").date()
        row = {"date": r["date"], **{k: float(r[k]) for k in fields[1:]}}
        if symbol == "VIX3M" and (day.isoformat() != row["date"] or not math.isfinite(row["close"]) or row["close"] <= 0):
            raise ValueError("VIX3M requires YYYY-MM-DD dates and finite positive closing levels")
        rows.append(row)
    if not rows or [r["date"] for r in rows] != sorted(set(r["date"] for r in rows)):
        raise ValueError("import must be nonempty, ordered, and free of duplicate dates")
    raw = canonical({"original_csv_base64": base64.b64encode(content).decode("ascii"), "source_metadata": source})
    normalized = canonical(rows)
    snapshot = digest(raw)
    meta = {"schema_version": 1, "normalizer_version": 1, "symbol": symbol,
            **source, "raw_sha256": snapshot, "normalized_sha256": digest(normalized), "format": "json",
            "first_date": rows[0]["date"], "last_date": rows[-1]["date"], "rows": len(rows),
            "last_split": max((r["date"] for r in rows if r.get("split")), default=None),
            "identity": CATALOG.get(symbol), "limitations": ["User-supplied provenance and rights evidence; not independently authenticated"]}
    for directory, payload in (("raw", raw), ("normalized", normalized)):
        target = root / directory / symbol / f"{snapshot}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.read_bytes() != payload:
            raise ValueError("immutable imported snapshot collision")
        target.write_bytes(payload)
    write_json(root / "manifests" / symbol / f"{snapshot}.json", meta)
    write_json(root / "manifests" / f"{symbol}-latest.json", meta)
    return meta


def load_snapshot(root, symbol, snapshot=None):
    path = root / "manifests" / symbol / f"{snapshot}.json" if snapshot else root / "manifests" / f"{symbol}-latest.json"
    if not path.exists():
        if symbol == "VIX3M":
            raise ValueError("missing VIX3M snapshot; import authorized VIX3M daily closes")
        raise ValueError(f"missing {symbol} snapshot; run download {symbol}")
    meta = json.loads(path.read_text(encoding="utf-8"))
    if meta.get("symbol") != symbol or snapshot and meta.get("raw_sha256") != snapshot:
        raise ValueError("snapshot manifest identity does not match request")
    extension = meta.get("format", "csv")
    raw = root / "raw" / symbol / f"{meta['raw_sha256']}.{extension}"
    normalized = root / "normalized" / symbol / f"{meta['raw_sha256']}.{extension}"
    for file, expected in ((raw, meta["raw_sha256"]), (normalized, meta["normalized_sha256"])):
        if not file.exists() or digest(file.read_bytes()) != expected:
            raise ValueError(f"snapshot missing or checksum mismatch: {file}")
    if extension == "json":
        rows = json.loads(normalized.read_bytes())
    else:
        rows = [{"date": r["date"], **{k: float(v) for k, v in r.items() if k != "date"}}
                for r in csv.DictReader(io.StringIO(normalized.read_text(encoding="utf-8")))]
    return rows, meta
