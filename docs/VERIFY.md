# Your verification checklist

Routine engineering decisions and tests do not need your approval. The 50% SPY / 50% QQQ basket is already selected. The following choices remain yours before a strategy specification is considered approved.

1. **Confirm the signal and timing.** The working example uses completed daily VIX levels and next-session opening execution. Daily timing is a fallback, not your eventual intraday trigger. VXN and `max(VIX,VXN)` are supported only when both the selected interval and warm-up have complete data. VXN's currently observed file is shorter than 20 years.
2. **Review exposure rules in `examples/daily.json`.** Levels 30/45/60, target exposures 25%/50%/75%, zero initial/baseline exposure, and five consecutive sessions below 20 followed by a full reduction are illustrative. Confirm or replace sizes, baseline, low-day count, reduction, stage reset, crossings versus levels, jump handling and cooldown. The basket percentages apply inside whatever total exposure is selected.
3. **Review financial assumptions.** $100,000 starting cash, whole shares, $1 minimum notional, zero commission, modeled spread/slippage, three-session settlement, zero cash interest, and ex-date dividend receivables that cannot be spent. The last convention is conservative and changes comparisons against an automatically reinvested dividend benchmark. There is no tax model. Final positions remain invested and marked to market.
4. **Resolve the data-use boundary.** The current source investigation has not established all required automated-download/normalized-storage rights. If you already have actual permission or a free source with a suitable license, retain that evidence; do not click through or invent permission. Local import supports authorized data. Current validation refuses missing source authorization. This is the material unresolved data requirement, not a request to buy a subscription.
5. **Choose the research design before evaluating.** The example interval is explicitly 2005-01-03 through 2025-12-31. Holdout/walk-forward windows, Sharpe objective, candidate counts and event minima are illustrative. Freeze choices before viewing holdout results. Walk-forward starts a fresh account for each test window and reports folds separately; verify whether this answers your question or whether you later need continuous-account evaluation.
6. **Inspect the evidence after an authorized run.** Open `report.html` and `validation.json`; check requested/actual session boundaries, data coverage and warnings, first few signal-date/fill-date pairs, distributions, idle cash, cash-limited fills, event counts and out-of-sample status. Run `replay` and check its matching result hash. Passing checks does not prove a profitable strategy or perfect source accuracy.

For software testing before the data-use question is resolved, explicitly choose **Diagnostic backtest · local snapshots only**. You do not need to create a fictitious permission file. That separate mode preserves source-use warnings and all data-integrity checks and marks its output as diagnostic; it does not satisfy the accepted-research criteria above.

To inspect the effective behavior without any market-data access:

```powershell
.\.venv\Scripts\python.exe -m quanttrade describe --config examples/daily.json
```

You can edit the same configuration in the local web UI: run `python -m quanttrade serve`, then open the printed local address. Save a named version, validate, and inspect results there. Permission-only refusals have an explicit diagnostic retry using the recorded settings. Saved studies can be moved to Trash and restored from Research results. You can also change the illustrative JSON and ask the coding agent to adjust strategy logic. Keep a result's pinned effective config and source archive unchanged so it remains reproducible. Source changes are managed through Git; saved configurations, downloaded data and generated results stay local.
