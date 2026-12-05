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
from test_workflows import install_fixture, remove_fixture_authorizations


def main():
    repo = Path(__file__).resolve().parents[1]
    artifacts = repo / "outputs/ui-qa"
    artifacts.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        config = install_fixture(root / "data")
        config["execution"]["slippage_bps"] = 7
        config["parameters"].update(cooldown_days=2, reduction=.5)
        remove_fixture_authorizations(root / "data")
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
                        expect(page.locator("#advanced-settings")).not_to_have_attribute("open", "")
                        expect(page.locator("#research-tools")).not_to_have_attribute("open", "")
                        page.select_option("#config-select", saved["id"])
                        page.click("#load-config")
                        expect(page.locator("#advanced-settings-badge")).to_contain_text("custom")
                        expect(page.locator("#sell-summary")).to_contain_text("50%")
                        expect(page.locator("#stage-example")).to_contain_text("$25,000")
                        page.click("#preview-once")
                        expect(page.locator("#preview-chart svg")).to_be_visible(timeout=30000)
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
