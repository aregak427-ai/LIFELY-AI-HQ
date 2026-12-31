import io
import json
import os
from contextlib import redirect_stdout, closing
from pathlib import Path
import subprocess
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from lifely_hq.adapters import AgentResult
from lifely_hq.store import Store, SCHEMA
from lifely_hq.__main__ import main


class AntigravityTests(unittest.TestCase):
    def test_detects_standard_location_then_path(self):
        from lifely_hq.antigravity_adapter import find_antigravity
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "agy" / "bin" / "agy.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            with patch.dict(os.environ, {"LOCALAPPDATA": tmp}), \
                 patch("lifely_hq.antigravity_adapter.shutil.which", return_value="C:/Other/agy.exe") as which:
                self.assertEqual(find_antigravity(), str(exe))
                which.assert_not_called()
                with patch.object(Path, "is_file", return_value=False):
                    self.assertEqual(find_antigravity(), "C:/Other/agy.exe")

    def test_legacy_database_adds_agent_without_losing_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.sqlite3"
            with closing(sqlite3.connect(path)) as db:
                with db:
                    db.executescript(SCHEMA)
                    db.execute("INSERT INTO agents(name) VALUES ('Codex')")
            store = Store(path)
            old = store.add_task("Keep", "", "Codex")
            new = store.add_task("Plan", "", "Antigravity")
            store.register_agents()
            self.assertEqual(store.get_task(old)["status"], "READY")
            self.assertEqual(store.get_task(new)["agent"], "Antigravity")
            self.assertIn("Antigravity", store.agents())

    def test_success_and_safe_arguments(self):
        from lifely_hq.antigravity_adapter import AntigravityAdapter
        envelope = {"status": "SUCCESS", "response": "Plan gotowy", "conversation_id": "abc"}
        with patch("lifely_hq.antigravity_adapter.find_antigravity", return_value="C:/Tools/agy.exe"), \
             patch("lifely_hq.antigravity_adapter.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, json.dumps(envelope), "")
            result = AntigravityAdapter(".", model="gemini-helium-high").execute(
                {"name": 'Test " &', "description": "Opisz projekt"})
        self.assertTrue(result.successful)
        self.assertEqual(result.summary, "Plan gotowy")
        args = run.call_args.args[0]
        self.assertEqual(args[0], "C:/Tools/agy.exe")
        self.assertIn("--sandbox", args)
        self.assertEqual(args[args.index("--mode") + 1], "plan")
        self.assertEqual(args[args.index("--model") + 1], "gemini-helium-high")
        self.assertTrue(args[-1].startswith("--print="))
        self.assertNotIn("--dangerously-skip-permissions", args)
        self.assertNotIn("auto", args)
        self.assertFalse(run.call_args.kwargs.get("shell", False))

    def test_failures_and_timeout(self):
        from lifely_hq.antigravity_adapter import AntigravityAdapter
        cases = [
            (subprocess.CompletedProcess([], 2, "", "private"), "execution_failed"),
            (subprocess.CompletedProcess([], 0, "not json", ""), "invalid_json"),
            (subprocess.CompletedProcess([], 0, '{"status":"ERROR","error":"private"}', ""), "execution_failed"),
            (subprocess.TimeoutExpired("agy", 1), "timeout"),
        ]
        for outcome, reason in cases:
            with self.subTest(reason=reason), \
                 patch("lifely_hq.antigravity_adapter.find_antigravity", return_value="C:/agy.exe"), \
                 patch("lifely_hq.antigravity_adapter.subprocess.run") as run:
                if isinstance(outcome, Exception):
                    run.side_effect = outcome
                else:
                    run.return_value = outcome
                result = AntigravityAdapter(".", timeout=1).execute({"name": "T", "description": ""})
                self.assertFalse(result.successful)
                self.assertEqual(result.metadata["reason"], reason)
                self.assertNotIn("private", result.summary)

    def test_existing_database_and_cli_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "existing.sqlite3"
            store = Store(db)
            store.initialize()
            old = store.add_task("Keep", "", "Codex")
            task = store.add_task("Plan", "Opis", "Antigravity")
            with patch("lifely_hq.__main__.AntigravityAdapter") as adapter, redirect_stdout(io.StringIO()):
                adapter.return_value.execute.return_value = AgentResult("Plan", True)
                self.assertEqual(main(["--db", str(db), "run-antigravity", task]), 0)
            self.assertEqual(store.get_task(task)["status"], "REVIEW")
            self.assertEqual(store.get_task(old)["status"], "READY")
            self.assertEqual(store.history(task)[-2]["kind"], "RESULT")
            with self.assertRaises(ValueError):
                store.finish_execution(old, AgentResult("Wrong", True), agent="Antigravity")

    def test_missing_executable_and_invalid_options(self):
        from lifely_hq.antigravity_adapter import AntigravityAdapter
        with self.assertRaises(ValueError):
            AntigravityAdapter(".", timeout=0)
        with self.assertRaises(ValueError):
            AntigravityAdapter(".", model="--dangerously-skip-permissions")
        with patch("lifely_hq.antigravity_adapter.find_antigravity", return_value=None):
            result = AntigravityAdapter(".").execute({"name": "T", "description": ""})
        self.assertEqual(result.metadata["reason"], "missing_cli")
