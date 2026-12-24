"""Focused tests for US large-cap equity catalog, ingestion, and coverage audit."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from quanttrade.calendar import sessions
from quanttrade.equities import (
    EQUITY_CATALOG,
    UNIVERSES,
    audit_equity,
    audit_universe,
    download_equity,
    import_equity_batch,
    import_equity_csv,
    main as equities_main,
    resolve_symbol,
    resolve_universe,
    yahoo_ticker,
)
from quanttrade.market import load_snapshot
from quanttrade.util import canonical, digest, write_json


def _valid_source(provider="Test Licensed Vendor"):
    return {
        "provider": provider,
        "source_url": "https://example.invalid/licensed-unadjusted-equities",
        "retrieved_utc": "2026-12-20T00:00:00+00:00",
        "price_basis": "unadjusted",
        "authorization": {
            "provider": provider,
            "scope": "local_research_storage",
            "basis": "Test-only fixture license covering local unadjusted equity research storage.",
            "evidence": "https://example.invalid/license.txt",
        },
    }


def _write_equity_csv(path: Path, days: list[str], *, splits: dict[str, float] | None = None, dividends: dict[str, float] | None = None, base_price: float = 100.0):
    splits = splits or {}
    dividends = dividends or {}
    lines = ["date,open,high,low,close,volume,dividend,split,capital_gain"]
    for idx, day in enumerate(days):
        px = base_price + idx * 0.25
        lines.append(
            f"{day},{px:.2f},{px + 1.0:.2f},{px - 1.0:.2f},{px + 0.5:.2f},1000000,"
            f"{dividends.get(day, 0.0)},{splits.get(day, 0.0)},0.0"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class EquityCatalogTests(unittest.TestCase):
    def test_catalog_structure_and_aliases(self):
        self.assertEqual(len(EQUITY_CATALOG), 20)
        self.assertEqual(len(UNIVERSES["US_LARGE_CAP_20"]), 20)
        self.assertEqual(len(UNIVERSES["QQQ_TOP_10"]), 10)
        self.assertEqual(len(UNIVERSES["VOO_NYSE_TOP_10"]), 10)
        for sym, meta in EQUITY_CATALOG.items():
            self.assertEqual(meta["exchange_calendar"], "XNYS")
            self.assertEqual(meta["asset_class"], "equity")
            self.assertIn(meta["primary_exchange"], ("NYSE", "NASDAQ"))
            self.assertRegex(meta["inception"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(resolve_symbol("brk-b"), "BRK.B")
        self.assertEqual(yahoo_ticker("BRK.B"), "BRK-B")
        self.assertEqual(yahoo_ticker("AAPL"), "AAPL")
        self.assertEqual(len(resolve_universe("voo_nyse_top_10")), 10)
        with self.assertRaises(ValueError):
            resolve_symbol("UNKNOWN_TICKER")
        with self.assertRaises(ValueError):
            resolve_universe("NO_SUCH_UNIVERSE")


class EquityAuthorizationTests(unittest.TestCase):
    def test_download_refused_before_network_without_authorization(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch("yfinance.Ticker", side_effect=AssertionError("network must not be called")):
                with self.assertRaisesRegex(ValueError, "permission for automated download"):
                    download_equity("AAPL", root)

    def test_local_only_authorization_cannot_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_json(
                root / "authorizations" / "yahoo.json",
                {
                    "provider": "Yahoo Finance",
                    "scope": "local_research_storage",
                    "basis": "Local storage only; does not authorize automated network downloads.",
                    "evidence": "local-policy.txt",
                },
            )
            with mock.patch("yfinance.Ticker", side_effect=AssertionError("network must not be called")):
                with self.assertRaisesRegex(ValueError, "authorization must document"):
                    download_equity("MSFT", root)


class EquityImportAndAuditTests(unittest.TestCase):
    def test_import_csv_roundtrip_and_snapshot_compatibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            csv_path = Path(tmp) / "NVDA.csv"
            days = sessions("2024-06-03", "2024-06-21")
            _write_equity_csv(csv_path, days, splits={"2024-06-10": 10.0}, dividends={"2024-06-11": 0.01})

            manifest = import_equity_csv("NVDA", root, csv_path, _valid_source())
            self.assertEqual(manifest["symbol"], "NVDA")
            self.assertEqual(manifest["last_split"], "2024-06-10")
            self.assertEqual(manifest["split_events"], [{"date": "2024-06-10", "split": 10.0}])
            self.assertEqual(manifest["dividend_count"], 1)

            # Compatible with existing quanttrade.market.load_snapshot
            rows, loaded_meta = load_snapshot(root, "NVDA")
            self.assertEqual(len(rows), len(days))
            self.assertEqual(loaded_meta["raw_sha256"], manifest["raw_sha256"])

            report = audit_equity("NVDA", root, start="2024-06-03", end="2024-06-21", permission_policy="require")
            self.assertTrue(report["passed"], report["errors"])
            self.assertEqual(report["acceptance"], "passed_defined_checks")
            self.assertEqual(report["earliest_usable_date"], days[0])

    def test_import_rejects_adjusted_pre_inception_bad_ohlc_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            csv_path = Path(tmp) / "META.csv"
            days = sessions("2024-01-02", "2024-01-10")
            _write_equity_csv(csv_path, days)

            bad_basis = _valid_source()
            bad_basis["price_basis"] = "adjusted"
            with self.assertRaisesRegex(ValueError, "price_basis must be unadjusted"):
                import_equity_csv("META", root, csv_path, bad_basis)

            # Pre-inception observation (META IPO 2012-05-18)
            pre_ipo_path = Path(tmp) / "META-pre.csv"
            _write_equity_csv(pre_ipo_path, ["2012-05-17", "2012-05-18"])
            with self.assertRaisesRegex(ValueError, "precedes catalog inception"):
                import_equity_csv("META", root, pre_ipo_path, _valid_source())

            # Inconsistent OHLC (high < close)
            bad_ohlc = Path(tmp) / "META-ohlc.csv"
            bad_ohlc.write_text(
                "date,open,high,low,close,volume,dividend,split,capital_gain\n"
                "2024-01-02,100,99,98,101,1000,0,0,0\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "inconsistent OHLC"):
                import_equity_csv("META", root, bad_ohlc, _valid_source())

            # Duplicate date
            dup_path = Path(tmp) / "META-dup.csv"
            dup_path.write_text(
                "date,open,high,low,close,volume,dividend,split,capital_gain\n"
                "2024-01-02,100,101,99,100.5,1000,0,0,0\n"
                "2024-01-02,100,101,99,100.5,1000,0,0,0\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "strictly increasing"):
                import_equity_csv("META", root, dup_path, _valid_source())

    def test_batch_import_alias_and_universe_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            csv_dir = Path(tmp) / "csvs"
            csv_dir.mkdir()
            days_aapl = sessions("2024-01-02", "2024-02-01")
            days_brk = sessions("2024-01-10", "2024-02-01")
            _write_equity_csv(csv_dir / "AAPL.csv", days_aapl)
            # Use Yahoo-style filename BRK-B.csv to verify alias resolution
            _write_equity_csv(csv_dir / "BRK-B.csv", days_brk)

            summary = import_equity_batch(
                root,
                csv_dir,
                default_metadata=_valid_source(),
                symbols=["AAPL", "BRK.B", "JPM"],
            )
            self.assertEqual(summary["imported_count"], 2)
            self.assertEqual(summary["missing_files"], ["JPM"])
            self.assertEqual(summary["failed_count"], 0)

            universe_report = audit_universe(
                ["AAPL", "BRK.B"],
                root,
                start="2024-01-10",
                end="2024-02-01",
                permission_policy="require",
            )
            self.assertEqual(universe_report["ready_count"], 2)
            self.assertEqual(universe_report["blocked_count"], 0)
            self.assertEqual(
                universe_report["common_observed_window"],
                {"start": "2024-01-10", "end": "2024-02-01"},
            )
            self.assertEqual(
                universe_report["common_usable_window"],
                {"start": "2024-01-10", "end": "2024-02-01"},
            )

    def test_audit_refuses_missing_session_and_split_adjusted_vendor_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            days = sessions("2024-06-03", "2024-06-21")

            # 1) Missing session in unadjusted import must be refused
            gapped = [d for d in days if d != "2024-06-12"]
            gap_csv = Path(tmp) / "MSFT.csv"
            _write_equity_csv(gap_csv, gapped)
            import_equity_csv("MSFT", root, gap_csv, _valid_source())
            gap_audit = audit_equity("MSFT", root, start="2024-06-03", end="2024-06-21", permission_policy="require")
            self.assertFalse(gap_audit["passed"])
            self.assertIn("missing_sessions", gap_audit["categories"])
            self.assertEqual(gap_audit["missing_sessions_count"], 1)
            self.assertIsNone(audit_universe(["MSFT"], root)["common_usable_window"])
            partial = audit_universe(["MSFT"], root, start="2024-06-03", end="2024-06-07")
            self.assertEqual(partial["common_usable_window"], {"start": "2024-06-03", "end": "2024-06-07"})

            # 2) Split-adjusted Yahoo-style snapshot refuses interval at/before last_split
            rows = [
                {
                    "date": d,
                    "open": 100.0,
                    "high": 101.0,
                    "low": 99.0,
                    "close": 100.5,
                    "adjusted_close": 100.5,
                    "volume": 1000000.0,
                    "dividend": 0.0,
                    "split": 10.0 if d == "2024-06-10" else 0.0,
                    "capital_gain": 0.0,
                }
                for d in days
            ]
            raw = canonical({"synthetic_vendor_test": True})
            norm = canonical(rows)
            raw_hash = digest(raw)
            (root / "raw" / "NVDA").mkdir(parents=True, exist_ok=True)
            (root / "normalized" / "NVDA").mkdir(parents=True, exist_ok=True)
            (root / "raw" / "NVDA" / f"{raw_hash}.json").write_bytes(raw)
            (root / "normalized" / "NVDA" / f"{raw_hash}.json").write_bytes(norm)
            meta = {
                "schema_version": 1,
                "normalizer_version": 1,
                "symbol": "NVDA",
                "provider": "Yahoo Finance via yfinance 0.2.66",
                "price_basis": "split_adjusted_vendor",
                "raw_sha256": raw_hash,
                "normalized_sha256": digest(norm),
                "format": "json",
                "retrieved_utc": "2026-12-20T00:00:00+00:00",
                "rows": len(rows),
                "first_date": days[0],
                "last_date": days[-1],
                "identity": EQUITY_CATALOG["NVDA"],
                "last_split": "2024-06-10",
            }
            write_json(root / "manifests" / "NVDA" / f"{raw_hash}.json", meta)
            write_json(root / "manifests" / "NVDA-latest.json", meta)

            # Diagnostic mode still refuses split-adjusted interval on/before last_split
            pre_split = audit_equity("NVDA", root, start="2024-06-03", end="2024-06-21", permission_policy="diagnostic")
            self.assertFalse(pre_split["passed"])
            self.assertIn("split_refusal", pre_split["categories"])
            self.assertIn("permission_unresolved", pre_split["categories"])
            self.assertEqual(pre_split["earliest_usable_date"], "2024-06-11")

            # Post-split interval passes in diagnostic mode (with permission warning), refused in require mode
            post_split_diag = audit_equity("NVDA", root, start="2024-06-11", end="2024-06-21", permission_policy="diagnostic")
            self.assertTrue(post_split_diag["passed"], post_split_diag["errors"])
            self.assertEqual(post_split_diag["acceptance"], "diagnostic_only")
            self.assertTrue(post_split_diag["warnings"])

            post_split_req = audit_equity("NVDA", root, start="2024-06-11", end="2024-06-21", permission_policy="require")
            self.assertFalse(post_split_req["passed"])
            self.assertIn("permission_unresolved", post_split_req["categories"])

    def test_reverse_split_refused_unless_fractional(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            days = sessions("2024-03-01", "2024-03-15")
            csv_path = Path(tmp) / "JPM.csv"
            _write_equity_csv(csv_path, days, splits={"2024-03-07": 0.5})
            import_equity_csv("JPM", root, csv_path, _valid_source())

            whole = audit_equity("JPM", root, start="2024-03-01", end="2024-03-15", permission_policy="require", fractional=False)
            self.assertFalse(whole["passed"])
            self.assertIn("split_refusal", whole["categories"])

            frac = audit_equity("JPM", root, start="2024-03-01", end="2024-03-15", permission_policy="require", fractional=True)
            self.assertTrue(frac["passed"], frac["errors"])

    def test_standalone_cli_catalog_import_and_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            csv_path = Path(tmp) / "WMT.csv"
            meta_path = Path(tmp) / "meta.json"
            out_path = Path(tmp) / "audit.json"
            days = sessions("2024-04-01", "2024-04-15")
            _write_equity_csv(csv_path, days)
            meta_path.write_text(json.dumps(_valid_source()), encoding="utf-8")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = equities_main(["catalog", "--exchange", "NYSE"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["count"], 9)
            self.assertNotIn("WMT", [r["symbol"] for r in payload["equities"]])
            self.assertEqual(EQUITY_CATALOG["WMT"]["primary_exchange"], "NASDAQ")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = equities_main(["--data-dir", str(root), "import-csv", "WMT", "--csv", str(csv_path), "--metadata", str(meta_path)])
            self.assertEqual(rc, 0)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = equities_main([
                    "--data-dir", str(root),
                    "audit", "WMT",
                    "--start", "2024-04-01",
                    "--end", "2024-04-15",
                    "--mode", "require",
                    "--output", str(out_path),
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(out_path.exists())
            saved = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["ready_symbols"], ["WMT"])

            # Missing symbol returns refusal exit code 3
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = equities_main(["--data-dir", str(root), "audit", "AAPL"])
            self.assertEqual(rc, 3)


class EquityEngineIntegrationTests(unittest.TestCase):
    def test_end_to_end_equity_backtest_validation_and_cli_import(self):
        from copy import deepcopy
        from quanttrade.__main__ import main as cli_main
        from quanttrade.config import DEFAULT, validate
        from quanttrade.market import import_csv
        from quanttrade.validation import Refusal, prepare
        from quanttrade.workflow import run

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            out = Path(tmp) / "run-01"
            days = sessions("2024-04-01", "2024-06-28")
            source = _valid_source()

            nvda_csv = Path(tmp) / "NVDA.csv"
            jpm_csv = Path(tmp) / "JPM.csv"
            spy_csv = Path(tmp) / "SPY.csv"
            vix_csv = Path(tmp) / "VIX.csv"
            meta_json = Path(tmp) / "source.json"
            meta_json.write_text(json.dumps(source), encoding="utf-8")

            _write_equity_csv(nvda_csv, days, splits={"2024-06-10": 10.0}, base_price=120.0)
            _write_equity_csv(jpm_csv, days, dividends={"2024-06-05": 1.15}, base_price=190.0)
            _write_equity_csv(spy_csv, days, base_price=500.0)
            # VIX levels trigger entry (>= 30) on 2024-05-15 then stay neutral
            vix_lines = ["date,open,high,low,close,volume,dividend,split,capital_gain"]
            for d in days:
                lvl = 32.0 if d == "2024-05-15" else 22.0
                vix_lines.append(f"{d},{lvl},{lvl + 1},{lvl - 1},{lvl},0,0,0,0")
            vix_csv.write_text("\n".join(vix_lines) + "\n", encoding="utf-8")

            # Test core CLI import-data + status on an equity
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(["--data-dir", str(root), "import-data", "NVDA", "--csv", str(nvda_csv), "--metadata", str(meta_json)])
            self.assertEqual(rc, 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(["--data-dir", str(root), "status", "NVDA"])
            self.assertEqual(rc, 0)

            import_csv("JPM", root, jpm_csv, source)
            import_csv("SPY", root, spy_csv, source)
            import_csv("VIX", root, vix_csv, source)

            cfg = deepcopy(DEFAULT)
            cfg.update(
                start="2024-05-01",
                end="2024-06-28",
                assets={"NVDA": 0.5, "JPM": 0.5},
                benchmarks=["SPY", "NVDA"],
                warmup_sessions=15,
            )
            validated = validate(cfg)
            result = run(validated, root, out, run_mode="research")

            self.assertTrue((out / "report.html").exists())
            self.assertTrue((out / "results.json").exists())
            portfolio_names = [p["name"] for p in result["portfolios"]]
            self.assertTrue(any("NVDA" in name for name in portfolio_names))
            self.assertTrue(any("SPY" in name for name in portfolio_names))
            self.assertTrue(
                any("survivorship" in w.lower() for w in result["validation"]["warnings"])
            )
            # Confirm fills executed in both NVDA and JPM after VIX >= 30 signal
            traded_symbols = {f["symbol"] for f in result["portfolios"][0]["fills"]}
            self.assertEqual(traded_symbols, {"NVDA", "JPM"})

            # Confirm split-adjusted vendor snapshot is still refused by core prepare()
            bad_root = Path(tmp) / "bad-data"
            import_csv("JPM", bad_root, jpm_csv, source)
            import_csv("SPY", bad_root, spy_csv, source)
            import_csv("VIX", bad_root, vix_csv, source)
            rows = [
                {
                    "date": d,
                    "open": 100.0,
                    "high": 101.0,
                    "low": 99.0,
                    "close": 100.5,
                    "adjusted_close": 100.5,
                    "volume": 1000000.0,
                    "dividend": 0.0,
                    "split": 10.0 if d == "2024-06-10" else 0.0,
                    "capital_gain": 0.0,
                }
                for d in days
            ]
            raw = canonical({"vendor_split_test": True})
            norm = canonical(rows)
            raw_hash = digest(raw)
            (bad_root / "raw" / "NVDA").mkdir(parents=True, exist_ok=True)
            (bad_root / "normalized" / "NVDA").mkdir(parents=True, exist_ok=True)
            (bad_root / "raw" / "NVDA" / f"{raw_hash}.json").write_bytes(raw)
            (bad_root / "normalized" / "NVDA" / f"{raw_hash}.json").write_bytes(norm)
            write_json(
                bad_root / "manifests" / "NVDA-latest.json",
                {
                    "schema_version": 1,
                    "normalizer_version": 1,
                    "symbol": "NVDA",
                    "provider": "Yahoo Finance via yfinance 0.2.66",
                    "price_basis": "split_adjusted_vendor",
                    "raw_sha256": raw_hash,
                    "normalized_sha256": digest(norm),
                    "format": "json",
                    "retrieved_utc": "2026-12-20T00:00:00+00:00",
                    "rows": len(rows),
                    "first_date": days[0],
                    "last_date": days[-1],
                    "identity": EQUITY_CATALOG["NVDA"],
                    "last_split": "2024-06-10",
                },
            )
            with self.assertRaises(Refusal) as ctx:
                prepare(validated, bad_root, permission_policy="diagnostic")
            self.assertTrue(any("last split 2024-06-10" in e for e in ctx.exception.report["errors"]))


if __name__ == "__main__":
    unittest.main()
