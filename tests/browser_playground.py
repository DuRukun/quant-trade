"""Optional headless UI test for debouncing, stale responses and unsaved previews.
All data is synthetic software-test input, not historical financial evidence.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright, expect
from quanttrade.webserver import create_server
from quanttrade.calendar import sessions
from quanttrade.equities import import_equity_csv
from test_equities import _valid_source, _write_equity_csv
from test_workflows import install_fixture, remove_fixture_authorizations


def main():
    repo = Path(__file__).resolve().parents[1]
    artifacts = repo / "outputs/ui-qa"
    artifacts.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        config = install_fixture(root / "data", coverage_start="2019-02-01")
        config["execution"]["slippage_bps"] = 7
        config["parameters"].update(cooldown_days=2, reduction=.5)
        remove_fixture_authorizations(root / "data")
        csv_path = root / "JPM.csv"
        _write_equity_csv(csv_path, sessions("2023-01-03", "2023-07-31"))
        import_equity_csv("JPM", root / "data", csv_path, _valid_source())
        with create_server(repo, root / "data", root / "outputs", root / "workspace", 0) as server:
            saved = server.studio.save("Synthetic playground fixture", config)
            original = server.studio.preview_cache.calculate
            gate, release = threading.Event(), threading.Event()
            requested = []
            def calculate(c, data):
                requested.append(c["parameters"]["thresholds"][0])
                if c["parameters"]["thresholds"][0] == 31:
                    gate.set()
                    release.wait(10)
                return original(c, data)
            server.studio.preview_cache.calculate = calculate
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with sync_playwright() as p:
                    channel = os.environ.get("QUANTTRADE_BROWSER_CHANNEL", "msedge" if os.name == "nt" else "chromium")
                    browser = p.chromium.launch(headless=True, **({"channel": channel} if channel != "chromium" else {}))
                    try:
                        page = browser.new_page(viewport={"width": 1580, "height": 1050})
                        errors = []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        base = f"http://127.0.0.1:{server.server_address[1]}"
                        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                        page.goto(base)
                        expect(page.locator("#save-config")).to_be_enabled()
                        expect(page.locator("#delete-config")).to_be_disabled()
                        expect(page.locator("#advanced-settings")).not_to_have_attribute("open", "")
                        expect(page.locator("#research-tools")).not_to_have_attribute("open", "")
                        page.select_option("#config-select", saved["id"])
                        page.click("#load-config")
                        expect(page.locator("#advanced-settings-badge")).to_contain_text("custom")
                        expect(page.locator("#sell-summary")).to_contain_text("50%")
                        expect(page.locator("#stage-example")).to_contain_text("$25,000")
                        etf = page.evaluate("state.configuration")
                        page.click('.nav-button[data-view="stocks"]')
                        expect(page.locator("#stocks-chart-legend")).to_contain_text("Buy & hold JPM")
                        page.select_option("#stock-mode", "pullback")
                        expect(page.locator("#stocks-chart")).to_have_count(0)
                        page.click("#stock-run")
                        expect(page.locator("#stocks-chart-legend")).to_contain_text("Mean reversion")
                        page.click('#view-stocks [data-chart="exposure"]')
                        expect(page.locator("#stocks-chart-title")).to_have_text("Invested exposure")
                        page.click('.nav-button[data-view="workspace"]')
                        assert page.evaluate("state.configuration") == etf
                        assert server.studio.history() == []
                        target = page.locator('[data-stage="0"][data-stage-field="targets"]')
                        slider = page.get_by_role("slider", name="Stage 1 exposure percent slider")
                        original_target = target.input_value()
                        slider.press("ArrowRight")
                        assert float(target.input_value()) == float(original_target) + 1
                        assert page.evaluate("state.configuration.parameters.targets[0]") == float(target.input_value()) / 100
                        target.fill(original_target)
                        expect(slider).to_have_value(original_target)
                        page.click("#preview-once")
                        expect(page.locator("#preview-chart svg")).to_be_visible(timeout=30000)
                        for label, key in [("Sharpe ratio", "sharpe"), ("Sortino ratio", "sortino"),
                                           ("Calmar ratio", "calmar"), ("Annualized volatility", "volatility")]:
                            value = page.evaluate("key => state.preview.result.portfolios[0].metrics[key]", key)
                            expected = "—" if value is None else (f"{value:.2%}" if key == "volatility" else f"{value:.2f}")
                            expect(page.locator(".preview-metrics .metric-card").filter(has_text=label).locator("strong")).to_have_text(expected)
                        expect(page.locator("#preview-freshness")).to_contain_text("Matches the current settings")
                        assert server.studio.history() == []
                        assert page.locator('#view-workspace').is_visible()
                        assert page.evaluate("state.preview.result.configuration.execution.slippage_bps") == 7
                        assert page.evaluate("state.preview.result.configuration.parameters.reduction") == .5
                        first = page.evaluate("state.preview.result.provenance.result_sha256")
                        page.screenshot(path=str(artifacts / "playground-desktop.png"), full_page=True)

                        # Hold an older response while new input arrives. Only the
                        # latest revision may be presented as the current result.
                        page.evaluate("window.presented=[];const render=renderPreview;renderPreview=()=>{window.presented.push(state.preview.result.configuration.parameters.thresholds[0]);render();}")
                        page.check("#preview-live")
                        expect(page.locator("#preview-freshness")).to_contain_text("Matches the current settings")
                        expect(page.locator("#preview-result")).to_have_attribute("aria-busy", "false")
                        page.get_by_label("Stage 1 index level", exact=True).fill("31")
                        expect(page.locator("#preview-result")).to_have_attribute("aria-busy", "true", timeout=10000)
                        page.wait_for_timeout(150)
                        assert gate.is_set()
                        page.get_by_label("Stage 1 index level", exact=True).fill("32")
                        expect(page.locator("#preview-freshness")).to_contain_text("out of date")
                        expect(page.locator("#preview-save")).to_be_disabled()
                        release.set()
                        expect(page.locator("#preview-result")).to_have_attribute("data-threshold", "32", timeout=30000)
                        expect(page.locator("#preview-result")).to_have_attribute("aria-busy", "false")
                        assert 31 not in page.evaluate("window.presented")
                        assert 32 in page.evaluate("window.presented")
                        assert server.studio.history() == []

                        # Many quick edits should coalesce into a single request.
                        count = len(requested)
                        for level in (33, 34, 35):
                            page.get_by_label("Stage 1 index level", exact=True).fill(str(level))
                        expect(page.locator("#preview-result")).to_have_attribute("data-threshold", "35", timeout=30000)
                        expect(page.locator("#preview-result")).to_have_attribute("aria-busy", "false")
                        assert requested[count:] == [35], requested[count:]

                        page.click('[data-chart-context="preview"][data-chart="drawdown"]')
                        expect(page.locator("#preview-chart-title")).to_have_text("Drawdown")
                        page.locator("#preview-chart svg").hover(position={"x":200,"y":80})
                        expect(page.locator("#preview-chart .chart-tooltip")).to_be_visible()
                        metrics = page.locator(".preview-metrics").inner_text()
                        chart = page.locator("#preview-chart svg")
                        dates = chart.locator('text[y="306"]')
                        full = dates.all_text_contents()
                        for start, end in ((.85, .25), (.3, .75)):
                            before = dates.all_text_contents()
                            box = chart.bounding_box()
                            y = box["y"] + box["height"] / 2
                            page.mouse.move(box["x"] + box["width"] * start, y)
                            page.mouse.down()
                            page.mouse.move(box["x"] + box["width"] * end, y, steps=5)
                            page.mouse.up()
                            after = dates.all_text_contents()
                            assert before[0] < after[0] < after[-1] < before[-1]
                        page.click('[data-chart-context="preview"][data-chart="exposure"]')
                        assert dates.all_text_contents() == after
                        assert page.locator(".preview-metrics").inner_text() == metrics
                        page.click("#preview-chart-range button")
                        assert dates.all_text_contents() == full
                        page.click("#preview-save")
                        expect(page.locator("#preview-save-status")).to_contain_text("Saved with the full ledger", timeout=30000)
                        expect(page.locator("#preview-save")).to_have_text("Saved")
                        assert page.locator('#view-workspace').is_visible()
                        history = server.studio.history()
                        assert len(history) == 1
                        result = server.studio.result(history[0]["id"])["content"]
                        assert result["provenance"]["result_sha256"] == page.evaluate("state.preview.result.provenance.result_sha256")

                        # A refused interval must never leave the old curve looking current.
                        page.fill("#end", "2020-03-02")
                        expect(page.locator("#preview-error")).to_contain_text("missing 1 required", timeout=30000)
                        expect(page.locator("#preview-save")).to_be_disabled()
                        expect(page.locator("#preview-result")).to_have_class("preview-stale")
                        assert len(server.studio.history()) == 1
                        page.fill("#end", "2020-02-28")
                        expect(page.locator("#preview-result")).not_to_have_class("preview-stale", timeout=30000)
                        expect(page.locator("#preview-result")).to_have_attribute("aria-busy", "false")
                        page.uncheck("#preview-live")
                        page.set_viewport_size({"width":390,"height":844})
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "mobile playground overflow"
                        page.screenshot(path=str(artifacts / "playground-mobile.png"), full_page=True)
                        page.select_option("#config-select", "composite")
                        page.click("#load-config")
                        expect(page.locator("#volatility-settings")).to_be_hidden()
                        expect(page.locator("#strategy")).to_have_value("composite")
                        page.click("#show-extreme-vix")
                        expect(page.locator("#extreme-vix-buy")).to_be_focused()
                        expect(page.locator("#vix-weight")).to_have_value("15")
                        expect(page.locator("#overheat-weight")).to_have_value("")
                        page.fill("#overheat-weight", "15")
                        page.fill("#rebalance-gap", "10")
                        expect(page.locator("#minimum-exposure")).to_have_value("0")
                        page.fill("#minimum-exposure", "20")
                        expect(page.locator("#minimum-exposure + .setting-slider")).to_have_value("20")
                        expect(page.locator("#simple-description")).to_contain_text("20% minimum")
                        page.fill("#start", "2020-01-02")
                        page.fill("#end", "2020-02-28")
                        page.select_option("#vix-mode", "term_structure")
                        expect(page.locator("#readiness-list")).to_contain_text("VIX3M")
                        expect(page.locator("#vix3m-notice")).to_be_visible()
                        page.click("#use-vix-brake")
                        expect(page.locator("#vix-mode")).to_have_value("brake")
                        expect(page.locator("#vix3m-notice")).to_be_hidden()
                        expect(page.locator("#start")).to_have_value("2020-01-02")
                        expect(page.locator("#end")).to_have_value("2020-02-28")
                        page.select_option("#vix-mode", "term_structure")
                        page.fill("#vix-weight", "0")
                        expect(page.locator("#readiness-list")).not_to_contain_text("VIX")
                        expect(page.locator("#vix3m-notice")).to_be_hidden()
                        expect(page.locator("#extreme-vix-buy")).not_to_be_checked()
                        page.check("#extreme-vix-buy")
                        expect(page.locator("#extreme-vix-threshold")).to_have_value("60")
                        expect(page.locator("#extreme-vix-cooldown")).to_have_value("10")
                        page.select_option("#extreme-vix-cooldown", "5")
                        expect(page.locator("#readiness-list")).to_contain_text("VIX")
                        expect(page.locator("#readiness-list")).not_to_contain_text("VIX3M")
                        page.click("#preview-once")
                        expect(page.locator("#preview-freshness")).to_contain_text("Matches the current settings")
                        expect(page.locator("#preview-chart-legend")).to_contain_text("Composite exposure")
                        assert page.evaluate("state.preview.result.configuration.parameters.composite.minimum_exposure") == .20
                        assert page.evaluate("state.preview.result.configuration.parameters.composite.overheat_reduction_weight") == .15
                        assert page.evaluate("state.preview.result.configuration.parameters.composite.deadband") == .10
                        assert page.evaluate("state.preview.result.configuration.parameters.composite.extreme_vix_cooldown") == 5
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "mobile composite overflow"
                        page.select_option("#config-select", saved["id"])
                        expect(page.locator("#delete-config")).to_be_enabled()
                        page.click("#delete-config")
                        expect(page.locator("#config-select option", has_text=saved["title"])).to_have_count(0)
                        expect(page.locator("#strategy")).to_have_value("composite")
                        expect(page.locator("#minimum-exposure")).to_have_value("20")
                        page.get_by_text("Deleted configurations", exact=True).click()
                        page.get_by_role("button", name=f"Restore {saved['title']}").click()
                        expect(page.locator("#config-select")).to_have_value(saved["id"])
                        expect(page.locator("#config-trash-list")).to_contain_text("No deleted configurations")
                        assert not errors, errors
                        print("Playground browser QA passed: no autosaves, preserved advanced values, stale-response rejection, debounced edits, saved-run parity, refusal labeling, desktop/mobile and chart interaction.")
                    finally:
                        release.set()
                        browser.close()
            finally:
                server.shutdown()
                worker.join(timeout=5)


if __name__ == "__main__":
    main()
