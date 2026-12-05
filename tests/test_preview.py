"""Ephemeral-preview correctness with synthetic software fixtures only."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from quanttrade.preview import PreviewCache
from quanttrade.validation import prepare, Refusal
from quanttrade.webserver import Studio
from quanttrade.workflow import run
from test_workflows import install_fixture, remove_fixture_authorizations


class PreviewTests(unittest.TestCase):
    def test_unsaved_preview_matches_saved_engine(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = install_fixture(root / "data")
            remove_fixture_authorizations(root / "data")
            studio = Studio(root)
            with patch("quanttrade.data.urlopen", side_effect=AssertionError("no provider downloads")):
                preview = studio.preview(config)
            self.assertFalse((root / "outputs").exists())
            self.assertFalse((root / "workspace").exists())
            self.assertEqual(studio.history(), [])
            self.assertEqual(preview["validation"]["acceptance"], "diagnostic_only")
            self.assertFalse(preview["validation"]["source_use"]["documented"])
            self.assertFalse(preview["preview"]["saved"])
            saved = run(preview["configuration"], root / "data", root / "saved", run_mode="diagnostic")
            self.assertEqual(preview["provenance"]["result_sha256"], saved["provenance"]["result_sha256"])
            for light, full in zip(preview["portfolios"], saved["portfolios"]):
                self.assertEqual(light["metrics"], full["metrics"])
                self.assertEqual(light["equity"][-1]["nav_usd"], full["equity"][-1]["nav_usd"])

    def test_parameter_edits_reuse_validated_data_but_not_old_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = install_fixture(root / "data")
            cache = PreviewCache()
            with patch("quanttrade.preview.prepare", wraps=prepare) as validator:
                first = cache.calculate(config, root / "data")
                cached = cache.calculate(config, root / "data")
                changed = deepcopy(config)
                changed["parameters"]["thresholds"] = [32, 47, 62]
                second = cache.calculate(changed, root / "data")
                self.assertEqual(validator.call_count, 1)
            self.assertTrue(cached["preview"]["cached"])
            self.assertEqual(cached["preview"]["session_calculations"], 1)
            self.assertNotEqual(first["preview"]["key"], second["preview"]["key"])
            self.assertEqual(second["configuration"]["parameters"]["thresholds"][0], 32)
            self.assertEqual(cache.evaluations, 2)

    def test_data_corruption_invalidates_cache_even_with_same_file_stats(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = install_fixture(root / "data")
            cache = PreviewCache()
            cache.calculate(config, root / "data")
            meta = json.loads((root / "data/manifests/SPY-latest.json").read_text())
            file = root / "data/raw/SPY" / (meta["raw_sha256"] + ".json")
            stat = file.stat()
            content = file.read_bytes()
            file.write_bytes(content.replace(b"Synthetic", b"Synthetix", 1))
            os.utime(file, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            with self.assertRaisesRegex(Refusal, "checksum"):
                cache.calculate(config, root / "data")

    def test_permission_changes_invalidate_cached_warnings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = install_fixture(root / "data")
            cache = PreviewCache()
            first = cache.calculate(config, root / "data")
            remove_fixture_authorizations(root / "data")
            second = cache.calculate(config, root / "data")
            self.assertTrue(first["validation"]["source_use"]["documented"])
            self.assertFalse(second["validation"]["source_use"]["documented"])
            self.assertFalse(second["preview"]["cached"])

    def test_preview_refuses_gaps_and_releases_calculation_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = install_fixture(root / "data")
            config["end"] = "2020-03-02"
            studio = Studio(root)
            with self.assertRaisesRegex(Refusal, "missing 1 required"):
                studio.preview(config)
            self.assertFalse(studio.preview_busy)
            self.assertFalse((root / "outputs").exists())
            studio.active = "saved-study"
            with self.assertRaises(RuntimeError):
                studio.preview(config)
