"""Optional browser QA. Synthetic test data only; no provider network requests.

Install requirements-dev.txt and use an installed Edge, or install Playwright
Chromium and set QUANTTRADE_BROWSER_CHANNEL=chromium.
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
from test_workflows import install_fixture, remove_fixture_authorizations


def main():
    repo = Path(__file__).resolve().parents[1]
    artifacts = repo / "outputs/ui-qa"
    artifacts.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        config = install_fixture(root / "data")
        with create_server(repo, root / "data", root / "outputs", root / "workspace", 0) as server:
            saved = server.studio.save("Synthetic software-test fixture", config)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with sync_playwright() as p:
                    channel = os.environ.get("QUANTTRADE_BROWSER_CHANNEL", "msedge" if os.name == "nt" else "chromium")
                    browser = p.chromium.launch(headless=True, **({"channel": channel} if channel != "chromium" else {}))
                    try:
                        page = browser.new_page(viewport={"width": 1500, "height": 1000})
                        errors = []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        base = f"http://127.0.0.1:{server.server_address[1]}"
                        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                        page.goto(base)
                        expect(page.locator("#description")).to_contain_text("ILLUSTRATIVE")
                        page.screenshot(path=str(artifacts / "workspace-desktop.png"), full_page=True)
                        page.select_option("#config-select", saved["id"])
                        page.click("#load-config")
                        expect(page.locator("#start")).to_have_value("2020-01-02")
                        page.locator("#spy-weight").evaluate("el => {el.value='70'; el.dispatchEvent(new Event('input',{bubbles:true}));}")
                        expect(page.locator("#qqq-label")).to_have_text("QQQ 30%")
                        page.get_by_label("Stage 1 exposure percent", exact=True).fill("35")
                        page.fill("#config-name", "Browser test saved version")
                        expect(page.locator("#save-config")).to_be_enabled()
                        page.click("#save-config")
                        expect(page.locator("#global-message")).to_contain_text("Saved a new local configuration")
                        assert len(list((root / "workspace/configs").glob("*.json"))) == 2

                        page.locator("#advanced-settings > summary").click()
                        page.locator("details.advanced summary").filter(has_text="Complete configuration").click()
                        advanced = json.loads(page.input_value("#config-json"))
                        assert advanced["assets"] == {"SPY": .7, "QQQ": .3}
                        assert advanced["parameters"]["targets"][0] == .35
                        advanced["execution"]["slippage_bps"] = 7
                        page.fill("#config-json", json.dumps(advanced))
                        expect(page.locator("#run-study")).to_be_disabled()
                        page.click("#apply-json")
                        expect(page.locator("#slippage")).to_have_value("7")
                        expect(page.locator("#run-study")).to_be_enabled()
                        page.locator("#research-tools > summary").click()
                        page.click("#run-study")
                        expect(page.locator("#job-status")).to_have_text("Completed", timeout=30000)
                        expect(page.locator("#result-panel #chart svg")).to_be_visible(timeout=10000)
                        expect(page.locator("#result-panel")).to_contain_text("Benchmark comparison")
                        page.click('[data-chart="exposure"]')
                        expect(page.locator("#chart-title")).to_have_text("Invested exposure")
                        page.locator("#chart svg").hover(position={"x": 200, "y": 100})
                        expect(page.locator(".chart-tooltip")).to_be_visible()
                        metrics = page.locator("#result-panel .metric-grid").inner_text()
                        plot = page.locator("#chart svg")
                        dates = plot.locator('text[y="306"]')
                        full = dates.all_text_contents()
                        box = plot.bounding_box()
                        plot.hover(position={"x": box["width"] * .25, "y": 100})
                        page.mouse.down()
                        page.mouse.move(box["x"] + box["width"] * .8, box["y"] + 100)
                        page.mouse.up()
                        expect(page.locator("#chart-range button")).to_be_visible()
                        assert dates.all_text_contents() != full
                        assert page.locator("#result-panel .metric-grid").inner_text() == metrics
                        page.click("#chart-range button")
                        assert dates.all_text_contents() == full
                        page.screenshot(path=str(artifacts / "results-desktop.png"), full_page=True)
                        page.set_viewport_size({"width": 390, "height": 844})
                        page.screenshot(path=str(artifacts / "results-mobile.png"), full_page=True)
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), page.evaluate("[...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().right>innerWidth+1).slice(0,12).map(e=>[e.tagName,e.className,e.getBoundingClientRect().width])")
                        page.locator('.nav-button[data-view="workspace"]').click()
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "mobile workspace overflow"
                        page.locator('.nav-button[data-view="data"]').click()
                        expect(page.locator("#data-cards")).to_contain_text("Synthetic software-test fixture")
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "mobile data library overflow"
                        page.locator('.nav-button[data-view="workspace"]').click()
                        page.select_option("#signal", "VXN")
                        page.select_option("#action", "validate")
                        expect(page.locator("#run-study")).to_be_enabled()
                        page.click("#run-study")
                        expect(page.locator("#job-status")).to_have_text("Refused", timeout=30000)
                        expect(page.locator("#result-panel")).to_contain_text("missing VXN snapshot")
                        expect(page.locator("#result-panel .metric-card")).to_have_count(0)
                        page.locator('.nav-button[data-view="workspace"]').click()
                        page.select_option("#signal", "VIX")
                        remove_fixture_authorizations(root / "data")
                        page.select_option("#action", "backtest")
                        expect(page.locator("#run-study")).to_be_enabled()
                        page.click("#run-study")
                        expect(page.locator("#job-status")).to_have_text("Refused", timeout=30000)
                        expect(page.locator("#retry-diagnostic")).to_be_visible()
                        page.click("#retry-diagnostic")
                        expect(page.locator("#job-status")).to_have_text("Completed", timeout=30000)
                        expect(page.locator("#result-panel")).to_contain_text("DIAGNOSTIC ONLY")
                        expect(page.locator("#result-panel #chart svg")).to_be_visible()
                        assert not (root / "data/authorizations").exists()
                        selected = page.locator("#history-list [data-check-study]").first
                        selected.check()
                        page.click("#delete-selected")
                        expect(page.locator("#global-message")).to_contain_text("moved to local Trash")
                        page.click("#trash-toggle")
                        expect(page.locator("#history-list [data-restore-study]")).to_have_count(1)
                        page.locator("#history-list [data-restore-study]").click()
                        expect(page.locator("#global-message")).to_contain_text("Study restored")
                        page.click("#trash-toggle")
                        page.click("#clear-refused")
                        expect(page.locator("#global-message")).to_contain_text("moved to local Trash")
                        assert all(e['status']!='refused' for e in server.studio.history())
                        page.reload()
                        expect(page.locator("#description")).to_contain_text("ILLUSTRATIVE")
                        expect(page.locator("#action")).to_have_value("diagnostic")
                        expect(page.locator("#workflow-recommendation")).to_contain_text("preselected")
                        expect(page.locator("#job-panel")).to_be_hidden()
                        page.locator('.nav-button[data-view="workspace"]').click()
                        page.locator("#research-tools > summary").click()
                        expect(page.locator("#diagnostic-note")).to_be_visible()
                        page.locator("#advanced-settings > summary").click()
                        page.locator("details.advanced summary").filter(has_text="Complete configuration").click()
                        page.fill("#config-json", "{")
                        page.click("#apply-json")
                        expect(page.locator("#global-message")).to_contain_text("JSON was not applied")
                        expect(page.locator("#run-study")).to_be_disabled()
                        page.click("#discard-json")
                        expect(page.locator("#run-study")).to_be_enabled()
                        def outdated(route):
                            response = route.fetch()
                            body = response.json()
                            body.pop('api_version', None)
                            route.fulfill(response=response, json=body)
                        page.route('**/api/bootstrap', outdated)
                        page.reload()
                        expect(page.locator("#global-message")).to_contain_text("outdated server")
                        expect(page.locator("#run-study")).to_be_disabled()
                        assert not errors, errors
                        print("Browser QA passed: forms, save versions, advanced JSON, job execution, benchmark charts, tooltips, data library, refusals, desktop/mobile layout; no JavaScript errors.")
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                worker.join(timeout=5)


if __name__ == "__main__":
    main()
