"""Cboe daily index ingestion with immutable raw snapshots."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from .permissions import authorize

URLS = {name: f"https://cdn.cboe.com/api/global/us_indices/daily_prices/{name}_History.csv"
        for name in ("VIX", "VXN")}


def normalize(payload: bytes, anomalies: list | None = None) -> list[dict]:
    try:
        reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig")))
        if reader.fieldnames != ["DATE", "OPEN", "HIGH", "LOW", "CLOSE"]:
            raise ValueError("unexpected CSV columns")
        rows, seen = [], set()
        for line, raw in enumerate(reader, 2):
            day = datetime.strptime(raw["DATE"], "%m/%d/%Y").date().isoformat()
            if day in seen:
                raise ValueError(f"duplicate date {day}")
            seen.add(day)
            prices = {key.lower(): float(raw[key]) for key in ("OPEN", "HIGH", "LOW", "CLOSE")}
            if not all(math.isfinite(v) and v > 0 for v in prices.values()):
                raise ValueError(f"invalid index level on line {line}")
            if prices["low"] > min(prices["open"], prices["close"]) or prices["high"] < max(prices["open"], prices["close"]) or prices["low"] > prices["high"]:
                if anomalies is None:
                    raise ValueError(f"inconsistent OHLC on line {line} ({day})")
                anomalies.append({"date": day, "issue": "inconsistent OHLC", "line": line})
            rows.append({"date": day, **prices})
        if not rows:
            raise ValueError("empty data")
        if any(a["date"] >= b["date"] for a, b in zip(rows, rows[1:])):
            raise ValueError("dates are not strictly increasing")
        return rows
    except (UnicodeError, KeyError, TypeError) as exc:
        raise ValueError(f"invalid Cboe CSV: {exc}") from exc


def ingest(symbol: str, root: Path, payload: bytes, retrieved: str | None = None) -> dict:
    symbol = symbol.upper()
    if symbol not in URLS:
        raise ValueError("supported indices are VIX and VXN")
    anomalies = []
    rows = normalize(payload, anomalies)  # structural errors prevent writing
    digest = hashlib.sha256(payload).hexdigest()
    raw = root / "raw" / symbol / f"{digest}.csv"
    normalized = root / "normalized" / symbol / f"{digest}.csv"
    raw.parent.mkdir(parents=True, exist_ok=True)
    normalized.parent.mkdir(parents=True, exist_ok=True)
    if raw.exists() and hashlib.sha256(raw.read_bytes()).hexdigest() != digest:
        raise ValueError(f"existing raw snapshot has been altered: {raw}")
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=["date", "open", "high", "low", "close"], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    normalized_bytes = buffer.getvalue().encode("utf-8")
    if normalized.exists() and normalized.read_bytes() != normalized_bytes:
        raise ValueError(f"existing normalized snapshot has been altered: {normalized}")
    if not raw.exists():
        raw.write_bytes(payload)
    if not normalized.exists():
        normalized.write_bytes(normalized_bytes)
    metadata = {"schema_version": 1, "normalizer_version": 1, "symbol": symbol, "provider": "Cboe", "source_url": URLS[symbol],
                "retrieved_utc": retrieved or datetime.now(timezone.utc).isoformat(),
                "raw_sha256": digest, "normalized_sha256": hashlib.sha256(normalized.read_bytes()).hexdigest(),
                "first_date": rows[0]["date"], "last_date": rows[-1]["date"], "rows": len(rows),
                "ohlc_anomalies": anomalies,
                "frequency": "daily", "adjustments": "index levels supplied by Cboe; no local adjustment",
                "limitations": "Structural checks only; OHLC anomalies listed; no exchange-calendar gap or independent source validation. Not cleared for backtesting."}
    manifest = root / "manifests" / symbol / f"{digest}.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    # Keep first retrieval time for a content-addressed snapshot.
    if not manifest.exists():
        manifest.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    else:
        metadata = json.loads(manifest.read_text(encoding="utf-8"))
    latest = root / "manifests" / f"{symbol}-latest.json"
    latest.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return metadata


def download(symbol: str, root: Path) -> dict:
    authorize(root, "Cboe")
    symbol = symbol.upper()
    if symbol not in URLS:
        raise ValueError("supported indices are VIX and VXN")
    try:
        request = Request(URLS[symbol], headers={"User-Agent": "quant-trade-research/0.1"})
        with urlopen(request, timeout=30) as response:
            return ingest(symbol, root, response.read())
    except (HTTPError, URLError, TimeoutError) as exc:
        raise ValueError(f"download failed for {symbol}: {exc}; retry later, especially after rate limits") from exc


def status(symbol: str, root: Path) -> dict:
    path = root / "manifests" / f"{symbol.upper()}-latest.json"
    if not path.exists():
        raise ValueError(f"no {symbol.upper()} snapshot; run download first")
    metadata = json.loads(path.read_text(encoding="utf-8"))
    digest = metadata["raw_sha256"]
    for file, expected in [(root / "raw" / symbol.upper() / f"{digest}.csv", digest),
                           (root / "normalized" / symbol.upper() / f"{digest}.csv", metadata["normalized_sha256"])]:
        if not file.exists() or hashlib.sha256(file.read_bytes()).hexdigest() != expected:
            raise ValueError(f"snapshot missing or checksum mismatch: {file}")
    metadata["calendar_days_since_latest"] = (date.today() - date.fromisoformat(metadata["last_date"])).days
    metadata["update_reminder"] = "Check for a newer snapshot before current research; historical runs need only complete data for their interval."
    return metadata
