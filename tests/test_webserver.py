"""HTTP UI integration tests; market fixtures here are synthetic software tests."""
from copy import deepcopy
from http.client import HTTPConnection
from pathlib import Path
import json
import tempfile
import threading
import unittest
import io
import errno
from unittest.mock import patch

from quanttrade.config import DEFAULT
from quanttrade.config import describe
from quanttrade.webserver import create_server, identifier, serve
from test_workflows import install_fixture, remove_fixture_authorizations
from quanttrade.__main__ import main


class WebServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.server = create_server(self.root, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        self.studio = self.server.studio

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.temp.cleanup()

    def request(self, path="/", body=None, headers=None, raw=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=20)
        default = {}
        if body is not None or raw is not None:
            default.update({"Content-Type": "application/json", "X-Quanttrade-Token": self.studio.token})
        default.update(headers or {})
        connection.request("POST" if body is not None or raw is not None else "GET", path,
                           body=json.dumps(body).encode() if raw is None and body is not None else raw,
                           headers=default)
        response = connection.getresponse()
        status, result, response_headers = response.status, response.read(), dict(response.getheaders())
        connection.close()
        if "application/json" in response_headers.get("Content-Type", ""):
            result = json.loads(result)
        return status, result, response_headers

    def job(self, action, configuration, specification=None):
        finished = threading.Event()
        original = self.studio._work
        def work(*args):
            try:
                original(*args)
            finally:
                finished.set()
        body = {"action": action, "configuration": configuration}
        if specification is not None:
            body["specification"] = specification
        with patch.object(self.studio, "_work", side_effect=work):
            status, job, _ = self.request("/api/jobs", body)
            self.assertEqual(status, 202, job)
            self.assertTrue(finished.wait(25), "local job did not finish")
        return self.request("/api/job?id=" + job["id"])[1]

    def test_static_assets_bootstrap_and_csrf(self):
        status, html, headers = self.request()
        self.assertEqual(status, 200)
        self.assertIn(self.studio.token.encode(), html)
        self.assertNotIn(b"__API_TOKEN__", html)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        for path in ("/app.js", "/style.css"):
            self.assertEqual(self.request(path)[0], 200)
        status, data, _ = self.request("/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertIn("VIX3M", {row["symbol"] for row in data["data"]})
        self.assertEqual({row["id"] for row in data["configurations"]}, {"default", "buy-hold", "composite"})
        self.assertEqual(data["api_version"], 10)
        self.assertEqual(self.request("/api/health")[1]["project"], str(self.root))
        self.assertEqual(self.request("/api/describe", DEFAULT, {"X-Quanttrade-Token": "bad"})[0], 403)
        self.assertEqual(self.request("/api/describe", DEFAULT, {"Origin": "https://example.com"})[0], 403)
        self.assertEqual(self.request(headers={"Host": "example.com"})[0], 403)

    def test_config_versions_and_malformed_requests(self):
        for title in ("First saved version", "../safe title, not a path"):
            status, item, _ = self.request("/api/configurations", {"title": title, "configuration": DEFAULT})
            self.assertEqual(status, 201)
            self.assertEqual(item["title"], title)
        self.assertEqual(len(list((self.root / "workspace/configs").glob("*.json"))), 2)
        self.assertEqual(len(self.studio.configurations()), 5)
        for raw in (b"[]", b"null", b"{bad"):
            self.assertEqual(self.request("/api/configurations", raw=raw)[0], 400)
        invalid = deepcopy(DEFAULT)
        invalid["initial_exposure"] = 2
        self.assertEqual(self.request("/api/describe", invalid)[0], 400)

    def test_trash_and_restore_only_the_selected_saved_configuration(self):
        _, selected, _ = self.request("/api/configurations", {"title": "Same title", "configuration": DEFAULT})
        _, other, _ = self.request("/api/configurations", {"title": "Same title", "configuration": DEFAULT})
        key = selected["id"]
        source = self.studio.workspace / "configs" / f"{key}.json"
        archived = self.studio.workspace / "trash/configurations" / source.name
        original = source.read_bytes()
        for invalid in ("default", "composite", "../configs"):
            self.assertEqual(self.request("/api/configurations/trash", {"id": invalid})[0], 400)
        status, item, _ = self.request("/api/configurations/trash", {"id": key})
        self.assertEqual((status, item["id"]), (200, key))
        ids = {row["id"] for row in self.request("/api/bootstrap")[1]["configurations"]}
        self.assertEqual(ids, {"default", "buy-hold", "composite", other["id"]})
        self.assertEqual(self.request("/api/configurations/trash")[1], [{"id": key, "title": "Same title"}])
        self.assertEqual(archived.read_bytes(), original)
        source.write_bytes(b"occupied")
        self.assertEqual(self.request("/api/configurations/restore", {"id": key})[0], 400)
        self.assertEqual(source.read_bytes(), b"occupied")
        source.unlink()
        status, restored, _ = self.request("/api/configurations/restore", {"id": key})
        self.assertEqual((status, restored), (200, selected))
        self.assertEqual(self.request("/api/configurations/trash")[1], [])
        self.assertEqual(source.read_bytes(), original)

    def test_real_http_backtest_and_artifacts(self):
        config = install_fixture(self.root / "data")
        job = self.job("backtest", config)
        self.assertEqual(job["status"], "completed", job)
        status, result, _ = self.request("/api/result?id=" + job["result_id"])
        self.assertEqual(status, 200)
        self.assertEqual(len(result["content"]["portfolios"]), 3)
        status, content, headers = self.request("/api/artifact?id=" + job["result_id"] + "&file=volatility-fills.csv")
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertIn(b"signal_date", content)
        history = self.request("/api/history")[1]
        self.assertEqual(history[0]["kind"], "daily")
        self.assertFalse(history[0]["diagnostic"])

    def test_validation_refusal_keeps_errors_without_performance(self):
        job = self.job("backtest", DEFAULT)
        self.assertEqual(job["status"], "refused")
        result = self.request("/api/result?id=" + job["result_id"])[1]
        self.assertFalse(result["content"]["passed"])
        self.assertNotIn("portfolios", result["content"])
        self.assertTrue(result["content"]["errors"])

    def test_explicit_diagnostic_job_keeps_normal_research_refusal(self):
        config = install_fixture(self.root / "data")
        remove_fixture_authorizations(self.root / "data")
        normal = self.job("backtest", config)
        self.assertEqual(normal["status"], "refused")
        diagnostic = self.job("diagnostic", config)
        self.assertEqual(diagnostic["status"], "completed", diagnostic)
        result = self.request("/api/result?id=" + diagnostic["result_id"])[1]
        self.assertTrue(result["diagnostic"])
        self.assertEqual(result["content"]["run_mode"], "diagnostic")
        self.assertFalse(result["content"]["validation"]["source_use"]["documented"])
        self.assertTrue(self.request("/api/history")[1][0]["diagnostic"])
        status, report, _ = self.request("/api/artifact?id=" + diagnostic["result_id"] + "&file=report.html")
        self.assertEqual(status, 200)
        self.assertIn(b"DIAGNOSTIC ONLY", report)

    def test_single_job_at_a_time_and_persistent_failure(self):
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        def delayed(*args):
            entered.set()
            release.wait(15)
            raise ValueError("deliberate software-test failure")
        original = self.studio._work
        def work(*args):
            try:
                original(*args)
            finally:
                finished.set()
        try:
            with patch("quanttrade.webserver.prepare", side_effect=delayed), patch.object(self.studio, "_work", side_effect=work):
                body = {"action": "validate", "configuration": DEFAULT}
                status, first, _ = self.request("/api/jobs", body)
                self.assertEqual(status, 202)
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.request("/api/jobs", body)[0], 409)
                release.set()
                self.assertTrue(finished.wait(10))
            job = self.request("/api/job?id=" + first["id"])[1]
            self.assertEqual(job["status"], "failed")
            self.assertIsNone(self.studio.active)
            self.assertEqual(self.request("/api/history")[1][0]["status"], "failed")
        finally:
            release.set()

    def test_result_traversal_and_diagnostic_label(self):
        folder = self.root / "outputs/diagnostic"
        folder.mkdir(parents=True)
        (folder / "validation.json").write_text('{"passed":true}')
        (folder / "report.html").write_text("<html><body>Development diagnostic</body></html>")
        (folder / "DATA-PERMISSION-NOT-CLEARED.txt").write_text("diagnostic")
        key = identifier(Path("diagnostic"))
        self.assertTrue(self.request("/api/result?id=" + key)[1]["diagnostic"])
        status, html, _ = self.request("/api/artifact?id=" + key + "&file=report.html")
        self.assertEqual(status, 200)
        self.assertIn(b"not an accepted historical research result", html)
        self.assertEqual(self.request("/api/result?id=" + identifier(Path("../outside")))[0], 400)
        self.assertEqual(self.request("/api/artifact?id=" + key + "&file=../secret.json")[0], 400)

    def test_invalid_research_specification_rejected(self):
        self.assertEqual(self.request("/api/jobs", {"action": "sweep", "configuration": DEFAULT, "specification": []})[0], 400)
        self.assertEqual(self.request("/api/jobs", {"action": "robustness", "configuration": DEFAULT, "specification": {}})[0], 400)

    def test_cli_serve_wiring(self):
        with patch("quanttrade.webserver.serve") as serve:
            self.assertEqual(main(["serve", "--project-dir", str(self.root), "--port", "8766"]), 0)
            self.assertEqual(serve.call_args.args[0], self.root)
            self.assertEqual(serve.call_args.args[1], self.root / "data")
            self.assertEqual(serve.call_args.args[-1], 8766)

    def test_buy_hold_description_matches_execution(self):
        config = deepcopy(DEFAULT)
        config["strategy"] = "buy_hold"
        description = describe(config)
        self.assertIn("100% exposure", description)
        self.assertIn("No subsequent rebalancing", description)
        self.assertNotIn("triggers at", description)

    def make_study(self, name):
        folder = self.root / "outputs" / name
        folder.mkdir(parents=True)
        (folder / "validation.json").write_text('{"passed":false,"errors":["software test"],"warnings":[]}')
        (folder / "ledger.csv").write_text("fixture-only\n")
        return identifier(Path(name)), folder

    def test_delete_to_trash_and_restore_preserve_files(self):
        key, folder = self.make_study("refused-study")
        untouched = self.root / "data/provider.csv"
        untouched.parent.mkdir()
        untouched.write_text("market-data-must-not-change")
        original = (folder / "ledger.csv").read_bytes()
        status, result, _ = self.request("/api/studies/trash", {"ids": [key]})
        self.assertEqual(status, 200, result)
        self.assertEqual(result["count"], 1)
        self.assertFalse(folder.exists())
        self.assertEqual(self.request("/api/history")[1], [])
        trash = self.request("/api/trash")[1]
        self.assertEqual(len(trash), 1)
        status, restored, _ = self.request("/api/studies/restore", {"trash_id": trash[0]["trash_id"]})
        self.assertEqual(status, 200, restored)
        self.assertEqual((folder / "ledger.csv").read_bytes(), original)
        self.assertEqual(untouched.read_text(), "market-data-must-not-change")
        self.assertEqual(self.request("/api/trash")[1], [])
        self.assertEqual(len(self.request("/api/history")[1]), 1)

    def test_nested_deletion_groups_children_and_root_is_protected(self):
        parent, folder = self.make_study("experiment")
        child, _ = self.make_study("experiment/fold-01")
        entries = self.request("/api/history")[1]
        self.assertEqual(next(e for e in entries if e["id"] == child)["parent_id"], parent)
        self.assertEqual(len(self.request("/api/result?id=" + parent)[1]["children"]), 1)
        status, result, _ = self.request("/api/studies/trash", {"ids": [parent, child]})
        self.assertEqual(status, 200, result)
        self.assertEqual(result["count"], 1)
        self.assertFalse(folder.exists())
        self.request("/api/studies/restore", {"trash_id": result["moved"][0]["trash_id"]})
        self.assertTrue((folder / "fold-01/validation.json").exists())
        (self.root / "outputs/validation.json").write_text('{"passed":false}')
        self.assertEqual(self.request("/api/studies/trash", {"ids": [identifier(Path("."))]})[0], 400)
        self.assertTrue(folder.exists())

    def test_trash_scope_active_job_and_restore_collision(self):
        key, folder = self.make_study("kept-study")
        self.assertEqual(self.request("/api/studies/trash", {"ids": [identifier(Path("../data"))]})[0], 400)
        self.assertTrue(folder.exists())
        self.studio.active = "software-test-active"
        self.assertEqual(self.request("/api/studies/trash", {"ids": [key]})[0], 409)
        self.studio.active = None
        moved = self.request("/api/studies/trash", {"ids": [key]})[1]
        folder.mkdir()
        (folder / "new-file.txt").write_text("do-not-overwrite")
        status, _, _ = self.request("/api/studies/restore", {"trash_id": moved["moved"][0]["trash_id"]})
        self.assertEqual(status, 400)
        self.assertEqual((folder / "new-file.txt").read_text(), "do-not-overwrite")
        self.assertEqual(len(self.request("/api/trash")[1]), 1)

    def test_automatic_start_reuses_matching_server(self):
        response = io.BytesIO(json.dumps(self.studio.health()).encode())
        with patch("quanttrade.webserver.urlopen", return_value=response), patch("quanttrade.webserver.create_server") as create:
            serve(self.root)
            create.assert_not_called()

    def test_automatic_start_selects_available_port(self):
        from unittest.mock import MagicMock
        fake = MagicMock()
        fake.server_address = ("127.0.0.1", 8766)
        fake.serve_forever.side_effect = KeyboardInterrupt
        with patch("quanttrade.webserver.urlopen", side_effect=OSError("no matching service")), patch("quanttrade.webserver.create_server", side_effect=[OSError(errno.EADDRINUSE, "in use"), fake]) as create:
            serve(self.root)
            self.assertEqual(create.call_args.args[-1], 8766)

    def test_port_binding_is_exclusive(self):
        with self.assertRaises(OSError):
            another = create_server(self.root, port=self.port)
            another.server_close()

    def test_preview_endpoint_never_adds_history_and_preserves_refusals(self):
        config = install_fixture(self.root / "data")
        status, preview, _ = self.request("/api/preview", config)
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview["run_mode"], "diagnostic")
        self.assertEqual(len(preview["portfolios"]), 3)
        self.assertEqual(self.request("/api/history")[1], [])
        status, cached, _ = self.request("/api/preview", config)
        self.assertEqual(status, 200)
        self.assertTrue(cached["preview"]["cached"])
        config["end"] = "2020-03-02"
        status, refused, _ = self.request("/api/preview", config)
        self.assertEqual(status, 422)
        self.assertFalse(refused["validation"]["passed"])
        self.assertEqual(self.request("/api/history")[1], [])
