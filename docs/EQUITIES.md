# US Large-Cap Equity Historical Data (`quanttrade.equities`)

This module provides the offline historical-data layer for individual US large-cap equities and is wired into `quanttrade/market.py` (`ALL_CATALOG`), `quanttrade/config.py`, `quanttrade/validation.py`, `quanttrade/__main__.py`, and `quanttrade/webserver.py`. It uses the same content-addressed snapshot layout (`data/raw/`, `data/normalized/`, `data/manifests/`), SHA-256 verification, authorization guardrails, and refusal semantics as the ETF adapters.

## Universe (`US_LARGE_CAP_20`)

All 20 equities use the US equity regular trading calendar (`XNYS`). These are fixed research baskets inspired by QQQ and VOO. Their names do not establish current or historical rankings. Nine names are NYSE-listed and eleven Nasdaq-listed. [Nasdaq's directory](https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt) lists Walmart on Nasdaq as of 2026-12-23. The original basket retains WMT for continuity.

| Subset | Count | Symbols |
|---|---|---|
| `QQQ_TOP_10` (NASDAQ, in QQQ & VOO) | 10 | `AAPL`, `MSFT`, `NVDA`, `AMZN`, `META`, `AVGO`, `GOOGL`, `TSLA`, `COST`, `NFLX` |
| `VOO_NYSE_TOP_10` (legacy basket) | 10 | `BRK.B` (Yahoo alias `BRK-B`), `LLY`, `JPM`, `V`, `XOM`, `WMT`, `MA`, `JNJ`, `UNH`, `HD` |
| `US_LARGE_CAP_20` | 20 | All 20 symbols above |

`GOOG` (Alphabet Class C) is omitted to avoid dual-class duplication alongside `GOOGL`.

## Local daily history

Source is [parsalatifi, S&P 500 US Stock Market Data 2026, version 3](https://www.kaggle.com/datasets/parsalatifi/s-and-p-500-us-stock-market-data/versions/3), published under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The publisher's license declaration is the basis for this import. Upstream rights and accuracy have not been independently verified. Retain attribution and ShareAlike when sharing adaptations. No Yahoo download permission is inferred.

Run `python -m quanttrade.largecap_archive --download` for initial acquisition or omit the flag to rebuild from the cached archive. The importer pins the version and archive checksum and refuses to replace another source. Use `--data-dir` for a separate store. Data stays local and is ignored by Git.

The importer selects 20 symbols, maps BRK-B to BRK.B, preserves source records and normalizes daily OHLC, volume, dividends, split factors and adjusted close. It records zero for the inapplicable fund capital-gains field. The catalog starts XOM in 1970, so 1,987 earlier observations remain in raw storage only. Zero volumes and missing sessions are listed in `data/equity-sources/coverage.json`. No prices are imputed. The XNYS calendar before 1970 has known discrepancies with this archive.

Despite the publisher's description, closes around splits such as NVDA on 2024-06-10 are on a continuous split-adjusted scale. The engine refuses intervals at or before the final split. Never apply another split to these prices or trade at adjusted close.

- `data/equity-sources/adjusted-close.csv` contains the retrospective adjusted series for signal exploration, with blanks outside coverage and at gaps. All 20 share 3,589 complete sessions from 2012-05-18 through 2026-08-27. Avoid adding dividends again or using future-adjusted levels as historical execution prices.
- Ten symbols lack 2026-08-28. The available 2026-08-31 bars are retained. No observations beyond that date are available from this version.
- `post-split-audit.json` verifies all 20 for 2025-11-18 through 2026-08-27. This is 194 sessions before any strategy warm-up. Benchmarks and external signals need their own coverage.
- For longer research, run `python -m quanttrade.equities audit --mode require --start 2012-05-18 --end 2026-08-27 MSFT META COST BRK.B LLY JPM XOM JNJ UNH HD`. These ten passed for that interval without warm-up. Selecting by split history adds selection bias.

## Key Assumptions and Limitations

1. **Survivorship and selection bias**: Selecting today's top QQQ/VOO components introduces strong survivorship and look-ahead bias. There is no historical index-constituent or delisted/merged/bankrupt universe coverage.
2. **Split-adjusted vendor history (`Yahoo Finance`)**: Even with `auto_adjust=False`, Yahoo historical OHLC is split-adjusted. Consistent with `quanttrade/validation.py`, intervals starting on or before `last_split` are refused for split-adjusted snapshots until unadjusted raw-price evidence is imported. Because many mega-cap stocks split recently (e.g., `NVDA` 2024-06-10, `AVGO` 2024-07-15, `WMT` 2024-02-26, `AMZN`/`GOOGL`/`TSLA` 2022, `AAPL` 2020), multi-year research across splits requires **unadjusted** daily OHLC + corporate-action CSV imports from an authorized source.
3. **Different IPO/inception dates**: `META` (2012-05-18), `TSLA` (2010-06-29), `AVGO` (2009-08-06), `V` (2008-03-19), `MA` (2006-05-25), and `GOOGL` (2004-08-19) have shorter histories than older constituents. Pre-inception intervals are refused rather than silently truncated or padded.
4. **Provider permissions**: `download` enforces `data/authorizations/yahoo.json` with `"scope": "automated_download_and_local_research_storage"` before any network request. CSV imports require local-use authorization metadata with `"price_basis": "unadjusted"`. No authorization is prefilled or bypassed.
5. **Corporate actions and single-source limits**: Dividend dates are ex-dates without payment dates (proceeds remain unspendable receivables). Reverse or non-integer splits are refused under whole-share rules (`fractional=False`) because cash-in-lieu evidence is unsupported. Passing structural and calendar checks does not prove single-source accuracy.

## Stock strategies tab

Open **Stock strategies** in the sidebar. The first visit runs an illustrative JPM trend test if JPM is available, otherwise the first listed local stock. Stock settings, unsaved results and chart zoom are separate from the ETF workspace. Switching views retains them until reload. Changing inputs clears the old results. **Use available dates** explicitly selects the longest continuous post-split interval after the chosen warm-up. Runs refuse missing sessions, unsupported splits and undocumented source use.

Both rules start in cash. The closing signal chains close-to-close returns including split factors and ex-date distributions. The simple moving average includes today's close. One full window of prior sessions is required before the test. No adjusted close is used for fills.

- **Trend following** enters above the average plus the selected percentage and exits below the average.
- **Mean reversion** enters below the average minus the selected percentage and exits at or above the average.

Entry allocation is a one-time target. Holdings drift between entry and exit. The minimum hold counts invested closes from the fill session. A trailing stop uses the highest closing signal while invested, takes precedence over the hold and is disabled at zero. All signals trade at the next session's open, subject to available cash and costs. A stop cannot guarantee an exit price. The same-stock benchmark commits to buying at the first open. The last close values any open position. The tab shows completed fills only.

## Standalone CLI Usage

```powershell
# Inspect the catalog (optionally filter by universe or exchange)
.\.venv\Scripts\python.exe -m quanttrade.equities catalog
.\.venv\Scripts\python.exe -m quanttrade.equities catalog --exchange NYSE

# Check local snapshot coverage
.\.venv\Scripts\python.exe -m quanttrade.equities status --universe US_LARGE_CAP_20

# Import a single authorized unadjusted CSV
.\.venv\Scripts\python.exe -m quanttrade.equities import-csv NVDA --csv path\to\NVDA.csv --metadata path\to\source.json

# Batch-import a folder of <SYMBOL>.csv (supports BRK-B.csv -> BRK.B)
.\.venv\Scripts\python.exe -m quanttrade.equities import-batch --dir path\to\csvs --metadata path\to\source.json

# Download via Yahoo Finance (only after recording actual permission in data/authorizations/yahoo.json)
.\.venv\Scripts\python.exe -m quanttrade.equities download --universe US_LARGE_CAP_20

# Audit integrity, XNYS calendar completeness, split refusals, and common usable windows
.\.venv\Scripts\python.exe -m quanttrade.equities audit --universe US_LARGE_CAP_20 --start 2015-01-02 --end 2025-12-31 --mode diagnostic
```

Import CSV headers must be, in order:

```text
date,open,high,low,close,volume,dividend,split,capital_gain
```

## Core Engine Integration

`EQUITY_CATALOG` is wired into the core backtesting engine:
- `quanttrade/market.py`: exposes `ALL_CATALOG = {**CATALOG, **EQUITY_CATALOG}` and routes equity imports/downloads through `import_equity_csv` and `download_equity`.
- `quanttrade/config.py`: accepts any symbol in `ALL_CATALOG` for `assets`, `benchmarks`, and `snapshot_ids`.
- `quanttrade/validation.py`: enforces identity, inception, XNYS calendar alignment, corporate-action/split-refusal rules, and survivorship warnings for all cataloged equities.
- `quanttrade/__main__.py`: supports equity symbols (and `EQUITIES`) in `status`, `download`, `update`, and `import-data`.
- `quanttrade/webserver.py`: automatically surfaces stored equity snapshots in the local Data Library alongside `SPY`, `QQQ`, `VIX`, `VXN`, and `VIX3M`.
