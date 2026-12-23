## QQQ 003 exposure diagnostics

Local diagnostic replay, 2005-01-03 through 2021-09-30, 4,216 sessions. Both candidates retain QQQ 003's 50% minimum target, 10 percentage point rebalance gap, 4% annual cash assumption, whole shares, next-open execution and configured costs. The base is added to the signals before volatility scaling and clipping. With full trend, neutral mean reversion, no brake and no scaling, the original target is 20% + 50% = 70%. Overheat reductions can subtract up to 15 points. The floor applies to targets, so actual weights can drift below it.

| Variant | Smoothing span | Base | Mean invested | Adjustment days | Median sessions from buy to immediately following sell | CAGR | Max drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|
| QQQ 003 | 5 | 20% | 61.33% | 185 | 8 | 11.31% | -30.66% |
| Slower adjustments | 10 | 20% | 61.76% | 124 | 15 | 11.15% | -31.30% |
| Slower, higher exposure | 10 | 35% | 71.53% | 136 | 18 | 11.66% | -34.73% |

Count only adjacent positive then negative QQQ fills, measured by session index. Of 48, 29 and 31 such pairs, respectively 12, 4 and 3 reversed within five sessions. This measures adjustment timing, not lot holding periods. Smoothing also delays risk reductions. These are exploratory comparisons on reused development data with diagnostic snapshots, without independent validation or a guarantee of future performance.
