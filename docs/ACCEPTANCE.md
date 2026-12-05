# Acceptance status

This delivery implements the daily software workflows but does not claim full acceptance of the original requirements. The permanently free, permission-verified data workflow and an accepted real-data end-to-end research result remain unresolved.

| Criterion | Status / evidence |
|---|---|
| Windows setup with free dependencies | Python 3.12.7; pinned runtime lock; isolated virtual-environment installation checked. |
| Versioned data storage / import / manual refresh | Implemented; raw/normalized hashes, source metadata, immutable snapshots, cached downloads and explicit refresh. Provider permissions must be supplied from real evidence. Full-file updates, not ranged incremental downloads. |
| Data validation/refusal | Implemented for required sessions/warm-up, identity/inception/coverage, unsupported lifecycle/splits, duplicates, invalid prices/OHLC, actions and checksums. Single-source accuracy and provider action completeness remain unproven. |
| Daily strategy / accounting / mandatory benchmarks | Implemented; no-look-ahead, dividends/splits, settlement, costs and cash limits tested. Conservative unspendable dividend receivables are an explicit limitation. |
| Comparisons / sweeps / holdout / walk-forward / robustness | Implemented and covered by offline integration tests. Walk-forward uses independent accounts, no combined performance. Few-event evidence flags and counts are reported. |
| Reports / deterministic replay | Local HTML/SVG, JSON and CSV, configuration/data/code/runtime hashes, archived source; matching result hashes checked in integration tests. |
| Local web UI | Configuration forms and JSON editing, named versions, data inspection, serialized background jobs, history, interactive charts, ledger/benchmark tables and artifact downloads. HTTP integration tests and headless browser checks cover desktop/mobile behavior. No additional runtime dependency. |
| Study management and startup | Reversible delete-to-Trash, bulk refused-run cleanup, restore, grouped fold/scenario history, permission-only diagnostic retry, compatible-server reuse and available-port selection. Scoped paths and active-job protections are tested. |
| Same-page interactive preview | Simplified core rules with explanations, preserved Advanced settings, opt-in debounced diagnostic previews, content-validated bounded caches, stale-response rejection, no automatic saved studies, and preview/saved-run parity tests. This does not resolve source permissions or provide intraday data. |
| Explicit diagnostic mode | Local snapshots can exercise the daily engine with source-use warnings retained. No network calls or fabricated authorization files; all integrity checks remain. Diagnostic output is persistently marked and does not satisfy accepted historical research criteria. Offline local-use evidence is checked separately from automated-download scope. |
| Real-data technical path | Development diagnostics processed a 2005–2025 VIX/50:50 SPY:QQQ run with 5,283 sessions, benchmarks and research workflows before the provider-terms limitation was established. These are software diagnostics with uncleared permissions, not accepted financial evidence. |
| Free-data terms and offline rights | **Blocked:** Yahoo automated collection permission is not established; Cboe terms permit a personal copy but do not clearly establish the normalized-store use. No claim that these services will remain unchanged or free forever. |
| 20-year target for VXN | **Blocked by currently verified file coverage:** begins 2009-09-14. No automatic truncation/substitution. |
| Accepted real-data end-to-end demonstration | **Not met:** requires source-permission resolution followed by a fresh validated run and replay. Synthetic integration tests establish software behavior only. |
| Intraday / future IBKR | Not implemented. Minimal portfolio/intent/order/fill structures exist; there is no live executor, broker dependency or order submission. |

User review points are in [VERIFY.md](VERIFY.md), source findings in [SOURCES.md](SOURCES.md). No data licensing or accuracy claim should be inferred from the technical diagnostics.
