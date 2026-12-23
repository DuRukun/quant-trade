# Data and dependency feasibility, checked 2026-12-05

Software is free to use; required historical-data permissions and coverage are not yet fully established. Reachability or an open-source client license is not a data license. No bypass of provider restrictions, request quotas or rate limits is intended. This document reports limitations rather than promising permanent third-party availability.

| Source / approach | Official reference checked | Verified facts | Limitation / decision |
|---|---|---|---|
| Cboe daily CSVs | [VIX history](https://www.cboe.com/tradable-products/vix/vix-historical-data/), [terms](https://www.cboe.com/terms/) | VIX/VXN CSV endpoints reachable without an account; a personal non-commercial copy is permitted by website terms | Terms also restrict other copying, alteration, storage and use without consent (subject to fair use). The normalized historical research-store use has not been established. Require documented authorization before automated acquisition or research. No published quota verified. |
| Yahoo through yfinance | [client docs](https://ranaroussi.github.io/yfinance/), [history reference](https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.history.html), [Yahoo terms linked by client docs](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) | A technical test returned SPY/QQQ daily OHLC, volume, ex-date dividends/splits and adjusted close | Current Yahoo terms restrict automated collection without express prior permission. yfinance's personal-use disclaimer does not establish that permission. New downloads and research using these snapshots are blocked until actual permission is recorded. No quota/SLA guaranteed; no bypass or special rate-limit workarounds are used. |
| SPY identity | [issuer](https://www.ssga.com/us/en/individual/etfs/spdr-sp-500-etf-trust-spy) | Official identity/inception reference available | A selected surviving ETF is not a survivorship-controlled historical universe. No general historical merger/delisting terminal-proceeds data is supplied. |
| QQQ identity | [issuer](https://www.invesco.com/qqq-etf/en/about.html) | Official identity/inception reference available | Same selected-survivor limitation; issuer page is not a point-in-time identity database. |
| Exchange calendars | [official project](https://github.com/gerrymanoim/exchange_calendars), [license](https://github.com/gerrymanoim/exchange_calendars/blob/master/LICENSE) | XNYS sessions, open/close timestamps, DST and shortened sessions; Apache 2.0 license text | Calendar data can contain errors; not market observations or a corporate-action database. The installed 4.11.3 wheel metadata reports APSL-2.0, inconsistent with its bundled Apache license; the actual text is retained in the dependency inventory. |
| Backtrader alternative | [documentation](https://www.backtrader.com/docu/), [license](https://github.com/mementum/backtrader/blob/master/LICENSE) | Existing simulation framework, GPL-3.0 | Framework alone cannot resolve cash settlement, action evidence and provider permissions. Not adopted; the small simulator keeps these assumptions explicit. |
| Tiingo / Alpha Vantage alternatives | [Tiingo pricing](https://www.tiingo.com/about/pricing), [Alpha Vantage documentation](https://www.alphavantage.co/documentation/#dailyadj) | Official pages returned HTTP 403 in this environment | Their current free-tier depth, corporate-action coverage and quotas could not be verified here. No access restriction was bypassed. Not a verified substitute. |

The initial snapshots, which are **development diagnostics with unresolved permissions**, showed:

- VIX: 1990-01-02 through 2026-12-03, 9,330 rows. Multiple OHLC inconsistencies are retained in its manifest. A daily-close-only specification does not consume index opens/highs/lows, but source-close accuracy still is not proven. Some observations fall on equity-market holidays; the strategy explicitly evaluates only equity sessions and reports those excluded non-session observations.
- VXN: 2009-09-14 through 2026-12-04, 4,336 rows. This file alone is below the 20-year target; a longer VXN history has not been verified. Do not silently replace it with VIX.
- SPY: 1993-01-29 through 2026-12-04, 8,521 rows; QQQ: 1999-03-10 through 2026-12-04, 6,979 rows. No pre-inception observations are made up. Those counts are coverage observations, not independent accuracy validation.

VIX methodology has changed and earlier history may be reconstructed; see [Cboe VIX resources](https://www.cboe.com/tradable-products/vix/). Neither adapter supplies historical publication timestamps or a point-in-time data vintage. The daily model assumes availability by local 23:59:59; actual historical delays are unresolved, and additional execution delay is a robustness scenario. Intraday data was not verified and is unsupported.

## Documenting actual authorization

Do not create a declaration as a substitute for permission. If a source's license or provider permission actually covers the use, retain its evidence. Automatic provider authorization files are `data/authorizations/cboe.json` or `data/authorizations/yahoo.json`:

```json
{
  "provider": "Yahoo Finance",
  "scope": "automated_download_and_local_research_storage",
  "basis": "Describe the actual permission and its permitted personal-research scope here.",
  "evidence": "Path or URL to the applicable permission document"
}
```

For Cboe, `provider` must be `Cboe`. There is intentionally no prefilled authorization. A user-supplied declaration is recorded evidence, not independently authenticated legal permission. It must cover the actual use; a paid plan is not proposed as a solution to these free-only requirements. Downloads use the ordinary official endpoint/client behavior after this check; authorization never changes a provider's rate limits or access controls.

For **offline research only**, these provider files may instead use `"scope": "local_research_storage"` when actual permission covers local use. The offline check accepts that narrower evidence; it does not authorize an automated download. Network adapters continue to require the broader scope. Missing or malformed evidence is still a normal-research refusal.

## Explicit local software diagnostics

The UI's **Diagnostic backtest · local snapshots only** workflow and the CLI `diagnostic` command are separate from normal research. They process already-stored snapshots for software testing without contacting a provider or creating an authorization file. Unresolved source-use evidence is retained in `validation.json` under `source_use.issues` and in report warnings. The result records `run_mode=diagnostic`, `acceptance=diagnostic_only`, a persistent `DIAGNOSTIC-ONLY.txt` marker, and prominent UI/HTML labels. Replay preserves this mode. Diagnostic mode does not grant or authenticate a license, establish accepted historical evidence, or weaken any data-integrity refusal. It is not available for parameter optimization or other research-selection workflows.

## Importing data from another permitted source

The same CSV import works for SPY, QQQ, VIX, VXN and VIX3M. For VIX3M, a two-column `date,close` CSV is sufficient. Keep the dates in `YYYY-MM-DD` order and use positive closing index levels. Accompany the CSV with a JSON metadata file:

```json
{
  "provider": "Actual source name",
  "source_url": "Actual source URL",
  "retrieved_utc": "2026-12-05T00:00:00+00:00",
  "price_basis": "unadjusted",
  "authorization": {
    "provider": "Actual source name",
    "scope": "local_research_storage",
    "basis": "Describe actual free-use and retention permission, including local normalization and research.",
    "evidence": "Actual license/permission URL or local document path"
  }
}
```

The import stores the exact original CSV bytes as base64 within a raw JSON envelope with that metadata, and stores separate normalized JSON. Both are hashed and immutable. Import does not certify actions, price basis, security lifecycle or gap-free coverage. Run validation still applies, and unsupported instruments are rejected. No user file is silently treated as licensed or accurate.

For a manually acquired file, local-storage permission suffices for this import scope; it does not assert or grant permission for automated network collection. Automatic adapters require the broader download-and-storage scope.

## Software licenses and cost

Python uses the PSF license. yfinance is Apache 2.0, exchange_calendars includes Apache 2.0 text, pandas and NumPy use BSD licenses (NumPy also bundles separate library notices), curl_cffi is MIT, tzdata is Apache 2.0 with IANA data notices, and packaging is dual Apache/BSD. The full resolved transitive inventory, installed license declarations and texts are in [DEPENDENCIES.json](DEPENDENCIES.json); frozendict includes LGPL-3.0-only obligations. These dependencies impose no required software subscription or operation quota, but redistribution obligations and provider data rights still apply. Normal operation never calls an LLM or cloud service. Runtime versions are pinned in `requirements.lock.txt` and recorded in every result.
