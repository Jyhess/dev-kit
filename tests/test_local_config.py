"""Tests of dev-kit's per-machine configuration (plugins/core/scripts/local_config.py)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "core" / "scripts"))
import local_config  # noqa: E402


class RecordRootTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / ".dev-kit" / "config.json"
        self.clone = Path(tmp.name) / "dev-kit"

    def test_writes_the_root(self):
        local_config.record_root(self.clone, self.config)
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), {"root": str(self.clone.resolve())})

    def test_keeps_the_other_entries_and_is_idempotent(self):
        self.config.parent.mkdir()
        self.config.write_text(json.dumps({"connectors": {"linear": "mcp__x"}, "root": "/old"}), encoding="utf-8")
        self.assertTrue(local_config.record_root(self.clone, self.config))
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")),
                         {"connectors": {"linear": "mcp__x"}, "root": str(self.clone.resolve())})
        self.assertEqual(local_config.record_root(self.clone, self.config), [])

    def test_unreadable_config_is_an_error_not_overwritten(self):
        self.config.parent.mkdir()
        self.config.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            local_config.record_root(self.clone, self.config)
        self.assertEqual(self.config.read_text(encoding="utf-8"), "{not json")


class ConnectorsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "config.json"

    def test_only_mcp_prefixes_are_connectors(self):
        self.config.write_text("﻿" + json.dumps({"connectors": {"drive": "mcp__d", "odd": "x"}}), encoding="utf-8")
        self.assertEqual(local_config.connectors(self.config), {"drive": "mcp__d"})

    def test_absent_or_unreadable_configuration_has_none(self):
        self.assertEqual(local_config.connectors(self.config), {})
        self.config.write_text("{not json", encoding="utf-8")
        self.assertEqual(local_config.connectors(self.config), {})

    def test_paths_are_under_the_home_folder(self):
        home = Path("home")
        self.assertEqual(local_config.config_file(home), home / ".dev-kit" / "config.json")
        self.assertEqual(local_config.rules_link(home), home / ".dev-kit" / "rules")


if __name__ == "__main__":
    unittest.main()
