"""Explicit calendar CAGR and daily-return risk conventions, undefined -> None."""
import math
from datetime import date
from statistics import mean, pstdev


def calculate(equity, fills, capital, conventions):
    previous, peak, peak_day, duration = capital, capital, date.fromisoformat(equity[0]["date"]), 0
    returns, drawdowns, annual = [], [], {}
    for row in equity:
        value, day = row["nav_usd"], date.fromisoformat(row["date"])
        r = value / previous - 1
        returns.append(r)
        year = str(day.year)
        if year not in annual:
            annual[year] = {"start_nav_usd": previous, "end_nav_usd": value}
        annual[year]["end_nav_usd"] = value
        if value >= peak:
            peak, peak_day = value, day
        duration = max(duration, (day - peak_day).days)
        drawdowns.append(value / peak - 1)
        row["return"] = r
        row["drawdown"] = drawdowns[-1]
        previous = value
    n = conventions["annualization_sessions"]
    rf = (1 + conventions["reference_return_annual"]) ** (1 / n) - 1
    excess = [r - rf for r in returns]
    sigma = pstdev(returns)
    downside = math.sqrt(mean(min(0, r) ** 2 for r in excess))
    elapsed = max(1, (date.fromisoformat(equity[-1]["date"]) - date.fromisoformat(equity[0]["date"])).days + 1) / 365.2425
    episodes, prior = 0, False
    for row in equity:
        invested = row["exposure"] > 1e-8
        episodes += invested and not prior
        prior = invested
    event_dates = sorted(set(f["date"] for f in fills))
    by_year = {}
    for d in event_dates:
        by_year[d[:4]] = by_year.get(d[:4], 0) + 1
    cagr = (previous / capital) ** (1 / elapsed) - 1 if previous > 0 else None
    max_drawdown = min(drawdowns)
    average_nav = mean(r["nav_usd"] for r in equity)
    turnover = sum(f["notional_usd"] for f in fills) / average_nav
    commission = sum(f["commission_usd"] for f in fills)
    slippage = sum(f["slippage_usd"] for f in fills)
    spread = sum(f["spread_usd"] for f in fills)
    return {"total_return": previous / capital - 1,
            "cagr": cagr, "calmar": cagr / -max_drawdown if cagr is not None and max_drawdown < 0 else None,
            "volatility": sigma * math.sqrt(n), "maximum_drawdown": max_drawdown,
            "maximum_drawdown_duration_calendar_days": duration,
            "sharpe": mean(excess) / sigma * math.sqrt(n) if sigma > 1e-15 else None,
            "sortino": mean(excess) / downside * math.sqrt(n) if downside > 1e-15 else None,
            "final_nav_usd": previous, "duration_years": elapsed, "trade_count": len(fills),
            "adjustment_days": len(event_dates), "exposure_episodes": episodes,
            "event_days_by_year": by_year, "largest_year_event_fraction": max(by_year.values()) / len(event_dates) if event_dates else None,
            "average_exposure": mean(r["exposure"] for r in equity),
            "evidence_status": "insufficient_event_counts" if len(event_dates) < 3 or episodes < 2 else "counts_only_not_statistical_assurance",
            "average_cash_allocation": mean(r["cash_allocation"] for r in equity),
            "turnover_one_way": turnover, "annualized_gross_turnover": turnover / elapsed,
            "total_friction_to_average_nav": (commission + slippage + spread) / average_nav,
            "commission_usd": commission, "slippage_usd": slippage, "spread_usd": spread,
            "annual_returns": {y: v["end_nav_usd"] / v["start_nav_usd"] - 1 for y, v in annual.items()},
            "conventions": {**conventions, "return_frequency": "daily incl. initial funding-to-first-close return",
                            "volatility_estimator": "population standard deviation",
                            "sortino_downside": "RMS of min(0, daily excess return), including zero observations",
                            "cagr_day_count": "inclusive first-to-last session / 365.2425",
                            "turnover": "gross traded notional / average NAV; both purchases and sales counted",
                            "annualized_gross_turnover": "gross turnover divided by elapsed years",
                            "total_friction_to_average_nav": "total commission, slippage and spread divided by average NAV",
                            "drawdown_duration": "calendar days since latest equal-or-higher peak, unrecovered periods included"}}
