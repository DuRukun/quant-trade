"""Self-contained HTML/SVG reports; no remote resources or dashboard service."""
import html
import json
from pathlib import Path
from statistics import StatisticsError, correlation


def chart(series, title, field, percent=False):
    colors = ["#59d3be", "#f9b865", "#b6a2ff", "#66b5ff", "#e58bc4", "#f49481", "#dce37c"]
    values = [row[field] for _, rows in series for row in rows]
    if not values:
        return ""
    lo, hi = min(values), max(values)
    if hi - lo < 1e-12:
        hi = lo + 1
    width, height = 960, 260
    pieces = []
    for i, (name, rows) in enumerate(series):
        points = " ".join(f"{70 + j / max(1, len(rows) - 1) * 865:.2f},{20 + (hi - r[field]) / (hi-lo) * 200:.2f}" for j, r in enumerate(rows))
        pieces.append(f'<polyline fill="none" stroke="{colors[i % len(colors)]}" stroke-width="1.5" points="{points}"/>')
    def fmt(v):
        return f"{v:.1%}" if percent else f"{v:,.0f}"
    grid = "".join(f'<line x1="70" y1="{20 + j*50}" x2="935" y2="{20+j*50}" stroke="#29384c"/><text x="3" y="{24+j*50}" fill="#c7d4e5" font-size="11">{fmt(hi-(hi-lo)*j/4)}</text>' for j in range(5))
    legend = " · ".join(f'<span style="color:{colors[i % len(colors)]}">{html.escape(name)}</span>' for i, (name, _) in enumerate(series))
    return f'<h2>{html.escape(title)}</h2><p>{legend}</p><svg viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(title)}">{grid}{"".join(pieces)}<text x="70" y="245" fill="#c7d4e5">{series[0][1][0]["date"]}</text><text x="835" y="245" fill="#c7d4e5">{series[0][1][-1]["date"]}</text></svg>'


def table(rows, columns=None):
    if not rows:
        return "<p>No records.</p>"
    columns = columns or list(rows[0])
    def cell(v):
        if v is None:
            return "undefined"
        if isinstance(v, float):
            return f"{v:.6g}"
        return html.escape(str(v))
    return '<div class="table"><table><thead><tr>' + "".join(f"<th>{html.escape(k)}</th>" for k in columns) + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{cell(r.get(k))}</td>" for k in columns) + "</tr>" for r in rows) + "</tbody></table></div>"


def document(title, content):
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title><style>
    body{{font:15px/1.6 system-ui,sans-serif;background:#101925;color:#d9e3ef;max-width:1150px;margin:32px auto;padding:0 24px}}h1,h2{{color:#f4f7fa}}h2{{margin-top:36px}}p,li{{max-width:100ch}}a{{color:#59d3be}}svg{{width:100%;background:#152132;border-radius:8px}}.table{{overflow:auto}}table{{border-collapse:collapse;width:100%}}td,th{{padding:10px;text-align:left;border-bottom:1px solid #304156;white-space:nowrap}}pre{{white-space:pre-wrap;background:#152132;padding:16px}}.warning{{border-left:3px solid #f9b865;padding:12px 20px;background:#222335}}</style>
    <h1>{html.escape(title)}</h1>{content}</html>'''


def signal_correlations(config, decisions):
    p = config["parameters"]["composite"]
    scores = {}
    if p["trend_weight"]:
        scores["Trend"] = [d["components"]["trend"] for d in decisions]
    if p["mean_reversion_weight"] or p.get("overheat_reduction_weight"):
        scores["Gated mean reversion"] = [k.get("reversion_contribution", 0.0 if k["reversion_gated"] else k["reversion_score"])
                                           for k in (d["components"] for d in decisions)]
    if p["vix_weight"]:
        scores["VIX"] = [d["components"]["vix_score"] for d in decisions]
    if p["target_volatility"]:
        scores["Volatility multiplier"] = [d["components"]["volatility_scale"] for d in decisions]
    rows = []
    for name, values in scores.items():
        row = {"Component": name}
        for other, series in scores.items():
            try:
                row[other] = correlation(values, series)
            except StatisticsError:
                row[other] = None
        rows.append(row)
    return rows


def render_run(result, output):
    c, v = result["configuration"], result["validation"]
    portfolios = result["portfolios"]
    summary = [{"portfolio": p["name"], **{k: p["metrics"].get(k) for k in ("total_return", "cagr", "volatility", "maximum_drawdown", "sharpe", "sortino", "calmar", "annualized_gross_turnover", "total_friction_to_average_nav", "average_exposure", "final_nav_usd")}} for p in portfolios]
    diagnostic = result.get("run_mode") == "diagnostic"
    body = '<div class="warning"><strong>DIAGNOSTIC ONLY</strong><p>Existing local snapshots were processed for software testing. Source-use permissions may remain unresolved. This does not grant data rights or establish an accepted historical research result.</p></div>' if diagnostic else ''
    body += f'<p>{html.escape(result["description"])}</p><p>Requested interval: {c["start"]} through {c["end"]}; {v["duration_years"]:.2f} years. First/last sessions: {v["first_session"]} / {v["last_session"]}. Research target: 20 years.</p>'
    body += '<div class="warning"><strong>Research assumptions and limitations</strong><ul>' + "".join(f"<li>{html.escape(w)}</li>" for w in v["warnings"]) + '</ul><p>Final positions are marked to market; no terminal liquidation. No external cash flows. Benchmarks use the same interval, capital, costs, cash interest and distribution model.</p></div>'
    body += '<h2>Performance (ratios are fractions)</h2>' + table(summary)
    body += chart([(p["name"], p["equity"]) for p in portfolios], "Equity including idle cash and receivables (USD)", "nav_usd")
    body += chart([(p["name"], p["equity"]) for p in portfolios], "Drawdown", "drawdown", True)
    body += chart([(p["name"], p["equity"]) for p in portfolios], "Invested exposure", "exposure", True)
    body += chart([(p["name"], p["equity"]) for p in portfolios], "Cash and receivables allocation", "cash_allocation", True)
    body += '<h2>Annual returns (fractions; first/last may be partial years)</h2>' + table([{"year": year, **{p["name"]: p["metrics"]["annual_returns"].get(year) for p in portfolios}} for year in portfolios[0]["metrics"]["annual_returns"]])
    if c["strategy"] == "composite":
        body += '<h2>Daily signal correlations</h2><p>Pearson correlations across active components. Undefined entries indicate a constant series.</p>'
        body += table(signal_correlations(c, portfolios[0]["decisions"]))
    for p in portfolios:
        body += f'<h2>{html.escape(p["name"])}: costs, activity and conventions</h2><pre>{html.escape(json.dumps(p["metrics"], indent=2))}</pre>'
        body += f'<p>Trade records: <a href="{p["name"]}-fills.csv">CSV</a>; daily ledger: <a href="{p["name"]}-equity.csv">CSV</a>. Full decision state, distributions and unfilled intents are in <a href="results.json">results.json</a>.</p>'
    body += '<h2>Validation and reproducibility</h2><pre>' + html.escape(json.dumps({"validation": v, "provenance": result["provenance"]}, indent=2)) + '</pre>'
    body += '<h2>Effective configuration</h2><pre>' + html.escape(json.dumps(c, indent=2)) + '</pre>'
    Path(output).write_text(document("DIAGNOSTIC ONLY - daily backtest" if diagnostic else "Daily strategy research", body), encoding="utf-8")
