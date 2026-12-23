# Quant Trade

Local daily ETF research for Windows and Python. The working example allocates **50% SPY / 50% QQQ** within its invested exposure, as selected by the user. Exposure amounts, volatility rules, costs and research windows are illustrative.

Implemented: a local web UI for configuration and visualization, versioned local data/imports, run-specific validation, pure configurable volatility strategy, cash-account simulation, SPY/QQQ buy-and-hold benchmarks, HTML/JSON/CSV reports, parameter sweeps, chronological holdout selection, independent-account walk-forward, robustness and deterministic replay. There are no broker clients or live execution services.

**Acceptance is still blocked by data permissions.** Technical downloads and development diagnostics succeeded, but current official provider terms do not establish every required data-use right. Normal research refuses affected runs until actual permission is documented or authorized local data is imported. An explicit local-only diagnostic mode can test the software with stored snapshots, with unresolved source-use findings retained; it does not grant permission or establish accepted research. This is not a completed, verified permanently-free historical-data solution. See [source investigation](docs/SOURCES.md) and [acceptance status](docs/ACCEPTANCE.md).

## Windows setup

Python 3.12 is recommended and was tested on Windows with 3.12.7. The code requires Python 3.10+, but the exact dependency lock targets 3.12; compatibility of that lock with earlier versions is not promised. No account, payment, cloud, or LLM is needed for software operation. Data rights are separate.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m quanttrade --help
```

Activation is optional. `python -m quanttrade` below assumes the intended environment's Python. An editable installation is optional: `python -m pip install --no-deps -e .` after dependencies are installed. The installed command is `quanttrade`.

## Open the local web UI

From the repository folder, double-click `start-ui.cmd`, or run:

```powershell
cd C:\Users\Ageha\projects\quant-trade
.\.venv\Scripts\python.exe -m quanttrade serve
```

Open the address printed by the command. Startup reuses an already-running server with the same version and project paths, or chooses an available port from **8765–8784**. Old versions are not silently reused. Windows sockets bind exclusively so two versions cannot share a port. Keep the serving terminal open; press Ctrl+C to stop. The server accepts only loopback connections. To require a specific port, add `--port 8766`. The Windows launcher opens the matching app in your default browser. No npm, Node, front-end build, external fonts, CDN, or additional runtime package is needed. All UI assets are included in the Python package.

The **Strategy playground** keeps the main controls to dates, starting money, signal index, ETF mix, buy levels/investment percentages, and the low-volatility sell rule. Explanations and a dollar-allocation example appear beside the inputs. **Advanced settings** holds initial/baseline exposure, trigger/re-entry details, partial reductions, cooldown, warm-up, execution costs, settlement, interest and full JSON. Existing custom values remain effective and get a visible custom-settings badge; collapsing Advanced never resets them. The full CLI/config schema remains available. If the basic sell-day count is increased beyond the warm-up, the UI visibly extends warm-up to cover it. Save named configuration versions to ignored `workspace/configs/` without overwriting prior configurations.

The **Data library** shows local coverage and source-permission findings. It does not make provider requests or grant data permissions. The **Research results** view displays local history, charts, benchmark tables, annual returns, ledgers, experiment sensitivity and out-of-sample folds, with report/CSV/JSON downloads. Earlier artifacts with unresolved data permissions are marked as development diagnostics.

### Change parameters and preview on the same page

Use **Preview backtest** for one calculation, or enable **Update automatically after I pause editing**. The historical diagnostic preview appears beside the controls on desktop, and below them on a narrow screen. Updates wait roughly a second after your last edit. A previous curve is visibly marked out of date while calculating, invalid settings or data refusals are shown inline, and an older response cannot replace a newer configuration. This is fast recalculation of historical data, not real-time observations or intraday trading.

Previews run the same validator and simulator as saved backtests, always in explicit diagnostic mode using local snapshots. They include idle cash and the configured ETF buy-and-hold benchmarks. No provider download, authorization declaration or saved-study folder is created. Source-use warnings and all integrity refusals remain. Prepared data and recent results are bounded in-memory caches, invalidated by content hashes of the actual snapshot and permission files. Editing a threshold therefore avoids reparsing unchanged history while corruption cannot be concealed by a cache hit. Preview calculations are exploratory; their server-session count and multiple-testing warning are recorded in the response and UI.

Choose **Save this backtest** to produce the full ledger, report and source/runtime/data provenance using the preview's pinned snapshot configuration. The page stays in the playground and offers a link to the saved study. No result is automatically saved for each edit. A preview with changed settings, unapplied JSON, a failed validation or an ongoing calculation cannot be saved as current.

The less common workflows are under **Saved runs and research workflows**; experiment workflows expose their predeclared specification as editable JSON. All actions call the same engine as the CLI. One local calculation runs at a time; wait for completion before stopping the server. Saved workflow refusals and failures are retained, without inventing performance. Default examples remain illustrative, and actual data/source evidence is still required. Saved configuration versions and research outputs stay local; Git pushes do not include them.

To test existing local snapshots while source-use evidence remains unresolved, explicitly choose **Diagnostic backtest · local snapshots only**. This mode performs no download, creates no authorization declaration, and labels the UI, HTML, JSON and output directory as diagnostic. It still refuses missing bars, checksum errors, unsupported lifecycle/split assumptions and every other data-integrity failure. Normal research, optimization and data acquisition retain their source-use requirements. From the CLI, use `python -m quanttrade diagnostic --config examples/daily.json --output outputs/diagnostic-01`. This is a software diagnostic, not a certification that a data source may be used for investment research.

When every required local snapshot exists but source-use evidence remains unresolved, the UI visibly preselects Diagnostic mode and explains that recommendation. A permission-only refusal also offers **Run diagnostic with these settings**, using the refused study's recorded configuration. It never silently changes a source-reviewed run into a diagnostic. An outdated backend is detected before new actions are allowed; relaunch `start-ui.cmd` and use its printed address.

### Manage saved configurations and studies

In **Your configuration**, select a locally saved configuration and choose **Delete**. The app moves that file to `workspace/trash/configurations/`. Open **Deleted configurations** and choose **Restore** to put it back in the list. The built-in examples remain available in the same picker.

In **Research results**, use the checkboxes and **Delete selected**, **Delete study** on an open result, or **Clear refused runs**. These move result folders to ignored `workspace/trash/studies/`; downloaded market data and saved configurations are not changed. **Open Trash → Restore** returns the original files, with no overwrite if that original path is occupied. There is no permanent-delete operation. Deletion/restoration is blocked during an active local study. Deleting a parent experiment includes its nested fold/scenario artifacts. Parent studies are listed by default; enable **Show folds and scenarios** or open a parent's child-report buttons to inspect substudies. Restoring separately trashed nested reports may require restoring their containing study first.

Run the server from the repository folder so it can find `examples/`, `data/`, and `outputs/`, or pass `--project-dir PATH`. `--data-dir PATH` goes before `serve`; `--outputs-dir PATH` and `--workspace-dir PATH` can follow it. A packaged installation can serve the UI without Node; example experiment specifications are read from the chosen project's `examples/` folder.

Optional browser QA uses synthetic software-test fixtures only:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe tests/browser_smoke.py
.\.venv\Scripts\python.exe tests/browser_playground.py
```

On Windows this test uses installed Microsoft Edge in headless mode. To use Playwright Chromium instead, run `python -m playwright install chromium` and set `QUANTTRADE_BROWSER_CHANNEL=chromium`. Browser tooling is optional and not required to use the UI. Playwright is Apache-2.0, pyee is MIT, and greenlet is MIT/Python-2.0; browser licenses apply separately. Test screenshots are saved under ignored `outputs/ui-qa/` and are not historical financial evidence.

## Data workflow

```powershell
python -m quanttrade status ALL
python -m quanttrade download ALL
python -m quanttrade update VIX
python -m quanttrade import-data SPY --csv path\to\spy.csv --metadata path\to\source.json
```

Downloads require documented source authorization; see [SOURCES.md](docs/SOURCES.md). `download` uses a checksum-verified snapshot retrieved in the preceding 24 hours; `update` explicitly fetches a fresh full provider file. No automatic retries, parallel download bursts, API-key requirements or rate-limit bypasses are used. No provider quotas or continued availability are guaranteed. Incremental refresh currently means retaining versioned full-file snapshots, not ranged network requests. Raw and normalized records remain separate under ignored `data/`; latest manifests are pointers, while individual data snapshots remain immutable. Keep authorized snapshots to reproduce a run offline. Do not publish vendor data with the code.

`status` shows coverage, latest observation and an update reminder after seven calendar days; that reminder is not a missing-data test. Old data can pass validation for a fully covered historical interval. `--data-dir PATH` must precede the subcommand.

Import CSV headers, in order:

```text
date,open,high,low,close,volume,dividend,split,capital_gain
```

Dates use `YYYY-MM-DD`; prices must be unadjusted USD prices, dividends/capital gains USD per share on the ex-date, splits a new/old share ratio (zero when no event), and volume nonnegative shares. Populate explicit zeros only when the source establishes no action. Do not invent missing corporate actions or turn an adjusted series into alleged raw prices. For index signals use index levels and zero nonapplicable volume/actions. Metadata format is described in [SOURCES.md](docs/SOURCES.md). Selected instruments are limited to the SPY/QQQ identity catalog. Delisted/merged instruments and unsupported cash-in-lieu events are refused.

## Run and research commands

Run validation and reports only after authorized data covers the explicit interval and warm-up. Outputs require new paths; existing artifacts are preserved.

```powershell
python -m quanttrade init-config my-strategy.json
python -m quanttrade describe --config examples/daily.json
python -m quanttrade validate --config examples/daily.json --output outputs/validation.json
python -m quanttrade backtest --config examples/daily.json --output outputs/run-01
python -m quanttrade compare --configs examples/daily.json examples/buy-hold-basket.json --output outputs/comparison-01
python -m quanttrade sweep --config examples/daily.json --spec examples/sweep.json --output outputs/sweep-01
python -m quanttrade evaluate --config examples/daily.json --spec examples/evaluate.json --output outputs/evaluation-01
python -m quanttrade optimize --config examples/daily.json --spec examples/holdout.json --output outputs/holdout-01
python -m quanttrade walk-forward --config examples/daily.json --spec examples/walk-forward.json --output outputs/walk-forward-01
python -m quanttrade robustness --config examples/daily.json --spec examples/robustness.json --output outputs/robustness-01
python -m quanttrade report --run outputs/run-01 --output outputs/run-01/regenerated.html
python -m quanttrade replay --run outputs/run-01 --output outputs/replay-01
```

Exit codes: **0** completed command, **1** configuration/provider/file error, **2** CLI usage error, **3** run validation refused. A refused run writes an actionable `validation.json`, without silently dropping symbols, shortening the interval, interpolating prices or carrying signals forward. An existing output path is never deliberately overwritten by a run. No environment has an implicit default data-access grant.

`backtest` produces the strategy and both mandatory benchmarks, funded with the same capital and using the same costs, dates, cash/distribution assumptions. Starting capital is all settled cash; initial exposure is a precommitted first-session allocation. Reports include equity, drawdown, exposure and cash curves, annual returns, risk/return metrics, ledgers, distributions, fees, unfilled attempts and signal-state decision records. Report HTML is local and needs no internet or third-party JavaScript. Return ratios are fractions. Cash-allocation curves include receivables and unsettled proceeds, with each component separate in the ledger.

## Strategy and accounting assumptions

Schema version 1 is the explicit JSON example in [examples/daily.json](examples/daily.json), validated by `quanttrade/config.py`; unknown keys are rejected. `describe` generates the plain-English description from the effective configuration. Units appear in key names or are described below.

- Completed daily **VIX** levels 30/45/60 request target exposure 25%/50%/75%. Signal choices are VIX, VXN or the maximum of both levels (not normalized scores). The latter requires complete aligned observations for both. Levels are index points, never percentage changes.
- The example uses level-at-or-above triggers, highest-stage jumps, and one trigger per stage per exit cycle. A jump consumes all reached stages in one adjustment. Crossing mode instead requires a preceding level strictly below a threshold. Warm-up seeds the previous level and low-day counter without trading or consuming stages. First-day level mode can trigger an already-high level; crossing mode requires the warm-up crossing.
- Five consecutive equity trading sessions strictly below 20 request a full reduction to zero baseline. A level at or above 20 resets the low counter; missing required data refuses the run. Partial `reduction` is a fraction of excess target exposure above baseline and may repeat after another complete low-day block. `cooldown_days` blocks entries for that many subsequent observations. `reset=below_stage` explicitly permits stage reuse after a decline below it; default reset is on exit.
- `sizing=target` uses `targets` as exposure fractions; `incremental` instead adds the triggered fractions, capped at 100%. `jump=one` consumes the lowest eligible stage per observation: level mode may consume the next stage on a later still-elevated day, while crossing mode needs another genuine crossing. These are deliberately different behavior settings.
- Decisions are placed after the completed signal date, assuming the index close is known by **23:59:59 America/New_York**. Historical publication latency is not established. Default execution is at the next equity-session open; slower next-session close or additional-session delays are available for robustness. Daily close logic does not reproduce intraday threshold timing. XNYS sessions supply equity holidays, DST and shortened-session clocks, also used for the QQQ cash-equity schedule.
- The basket is rebalanced only when a target intent executes, with a maximum of one adjustment per session. Whole shares are the default. Alphabetical sales then purchases make cash-constrained basket allocation deterministic. Skipped/partial fills are logged; consumed stages are not automatically retried when cash later settles. Actual exposure may differ from the target because of prices, costs and cash constraints.
- Default modeled costs are zero commission, 5 bps slippage plus half of a 2 bps full spread per side, a $1 minimum order notional and zero cash interest. Historical daily bars do not verify spreads. Interest is a configurable annual effective constant, accrued on previously settled cash with ACT/365 calendar-day fractions. No taxes or external cash flows are modeled.
- Sales fund future purchases only after a conservative fixed **three equity sessions**; this is not a date-varying recreation of historical US settlement rules. Dividend/capital-gain entitlements accrue on the ex-date to holdings from before that session's trades. They remain **unspendable receivables through the run**, because payment dates are absent. NAV includes them once; adjusted closes are not traded or used to add returns. This is a conservative capital-availability model, not a dividend-reinvestment benchmark.
- Raw-price imports can apply forward splits to share counts. The Yahoo adapter cannot establish unadjusted historical prices before/through its final split and refuses such intervals. Reverse/noninteger splits with whole-share rules are refused because cash-in-lieu proceeds are unsupported. No forced end liquidation occurs.

### Composite exposure research

Load **Composite signals · SPY + QQQ** in the playground, or use [examples/composite.json](examples/composite.json). The example uses the 50/50 basket and explicitly sets a development interval of 2005-01-03 through 2021-09-30. CLI and UI share the same close-of-session strategy.

| Component | Example settings |
| --- | --- |
| Trend | 55% weight split equally across close > SMA 200, SMA 50 > SMA 100 and SMA 100 > SMA 200. |
| Mean reversion | 30% weight using the negative 50-session price z-score, clipped at ±2 standard deviations and scaled to ±1. Positive scores require trend of at least 0.5 or a z-score of −3 or lower. |
| VIX | 15% maximum weight. Brake score changes linearly from 0 at VIX 20 to −1 at VIX 40. Set weight to 0 for a VIX-free ablation. |
| Exposure | Add scores to a 20% base, apply 20-session realized volatility scaling toward 15% annualized with a 0.25 to 1 multiplier, and clip to [0%, 100%]. A 5-session EMA and a 5 percentage point gap from actual equity exposure govern adjustments. |

**Minimum target exposure** in the Composite exposure panel (`parameters.composite.minimum_exposure` in JSON) sets a floor after volatility scaling and before smoothing. The first session's precommitted target is the higher of this floor and the starting exposure. The default is 0%, including for existing saved configurations. Market moves, the rebalance deadband, whole-share rounding and available cash can put actual invested exposure below the floor between fills.

The **Rebalance gap** is expressed in percentage points. A regular adjustment is scheduled when the absolute gap between actual exposure and the smoothed target exceeds this value. **Buy-the-dip weight** controls positive mean reversion subject to the trend gate. **Overheat reduction weight** independently scales negative mean reversion. Leave it blank (`null` in JSON) to use the buy-the-dip weight for both signs, which is also the default for existing configurations.

The 200-session warm-up requires complete ETF and enabled index observations. The signal index compounds daily, fixed-weight ETF gross returns from raw closes, splits and ex-date distributions, with same-close reinvestment in the indicator. Execution uses the existing price and cash ledger. Residual funds remain cash and actual distributions remain receivables. Daily decision records include signal scores, VIX state, scaled and smoothed targets, and actual exposure. Composite reports include Pearson correlations of active components for redundancy checks.

For `vix_mode: "term_structure"`, import an authorized `VIX3M` snapshot with either `date,close` or the full index CSV format above. VIX3M needs a close for each evaluated session. The warm-up still requires ETF history and VIX closes. A positive score requires VIX/VIX3M of at least 1.05 and a decline from both the previous close and the prior 10-session peak, with a drop of at least 10% from the peak. The boost lasts three signal sessions with ten subsequent cooldown sessions. These settings govern the VIX contribution. The volatility scaler and other signals still govern the final exposure. Missing VIX3M observations refuse the run. The included example uses the brake mode, which only requires VIX. Use weight zero to remove both index requirements. Set `target_volatility` to zero to disable scaling.

Use `compare --configs ...` with identical intervals, capital, costs and benchmark conventions. Compare buy-and-hold, trend, trend plus mean reversion, and versions that add realized-volatility scaling or the VIX overlay. Use `--diagnostic` explicitly when checking the software against existing local snapshots with unresolved source-use evidence. The parent comparison and each child report retain the diagnostic status. Calmar is CAGR divided by absolute maximum drawdown. Annualized gross turnover counts buys and sells and divides gross notional by mean NAV and elapsed years. Compare these figures with the attachment's 20% drawdown and 150% annualized turnover thresholds before interpreting a higher Sharpe.

[examples/trend-volatility.json](examples/trend-volatility.json) records the exploratory follow-up prompted by the development comparison. It keeps the trend and volatility scaler, with both mean reversion and VIX at zero. The hypothesis was that removing the high-turnover mean reversion and the VIX brake would preserve most of the drawdown benefit while reducing trading. The follow-up evaluated the same development interval.

Factor independence and blind-test performance remain unverified. The current workflow can restrict evaluated dates, and it loads versioned snapshots as whole files. A physically isolated blind dataset and single-use final evaluation remain separate research work. Credit, rates, breadth, defensive routing and multi-asset rotation require additional authorized aligned data.

Choose **Go to extreme VIX buy** next to the loaded composite strategy to reach **Use settled cash after an extreme VIX close**. This rule is disabled by default, including for existing saved configurations. It independently checks the VIX close strictly above 60 and requires at least 10 sessions between signals by default. A sustained spell above the threshold can trigger once. A close at or below it rearms the rule for a later signal after the minimum gap. The triggering close schedules one cash-only intent in place of that close's normal target, using the configured execution delay and price. At execution, purchase budgets follow the ETF weights and include fees and modeled price impact. Whole-share rounding and minimum trade sizes can leave residual cash. Pending sale proceeds and distribution receivables are excluded. The usual rebalancing can trade again on later signals, so the cooldown limits cash deployments and does not impose a minimum holding period. The cash-only rule uses VIX even with the regular VIX weight set to zero.

## Research integrity and reproducibility

Example research protocols are predeclared demonstrations, not inferred optimal investment rules. Sweeps enumerate a deterministic strategy-only grid (at most 500 trials). `evaluate` uses a single preselected configuration. `optimize` maximizes a declared training-only objective, breaks ties by trial ID, freezes parameters, and evaluates once on the following holdout. Costs/assets cannot be selected through the optimization grid. Robustness scenarios explicitly vary costs, nearby parameters, execution timing and subperiods without choosing a winner. Comparison commands require identical intervals, funding, cost and metric conventions.

Walk-forward uses ordered nonoverlapping test intervals and **fresh accounts per fold**, with reset stages/orders and indicator-only warm-up. Training windows may overlap previous test windows, as in ordinary rolling research. Fold results are separate; there is no stitched equity curve or implied continuously funded portfolio. A continuous-account implementation is future work. Evidence minima and experiment counts are logged; insufficient windows remain insufficient. Minimum event counts are a demonstration convention, not statistical confidence. Sensitivity tables/plots are exploratory and multiple testing can overfit. Counts are scoped to the current workflow, not every experiment the user may have conducted elsewhere.

Each run saves effective config with pinned snapshot IDs, data manifests, code/dependency/runtime versions, source hashes and a copy of the source, deterministic result hash, and complete machine-readable portfolios. There is no randomness. `replay` requires matching code, Python, dependencies and retained snapshot manifests; changed versions require the archived source/environment, not an unannounced substitution. Offline reproduction also requires retaining the permitted raw/normalized snapshots, authorization evidence, and dependency wheels or an installed environment. See the [dependency license inventory](docs/DEPENDENCIES.json).

## What to review

Read [your verification checklist](docs/VERIFY.md) for the decisions you need to make. No routine engineering approval is required. Data permissions and the investment settings still need an explicit resolution before treating these examples as approved research specifications.

Roadmap: establish a source with confirmed free-use and offline-storage rights; independently cross-check actions and prices; add reliable payment-date data and continuous-account walk-forward; extend identity/lifecycle evidence; only then evaluate intraday sources. Intraday observations, broker connectivity and IBKR are not implemented.
