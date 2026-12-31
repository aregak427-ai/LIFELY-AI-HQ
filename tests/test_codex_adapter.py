import json
import io
from contextlib import redirect_stdout
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from lifely_hq.adapters import AgentResult
from lifely_hq.codex_adapter import CodexAdapter, parse_jsonl, require_chatgpt_auth
from lifely_hq.store import Store
from lifely_hq.__main__ import main


def stream():
    return "\n".join(json.dumps(e) for e in (
        {"type": "thread.started", "thread_id": "test-thread"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "Gotowe"}},
        {"type": "turn.completed"},
    ))


class CodexTests(unittest.TestCase):
    def test_jsonl_success(self):
        result = parse_jsonl(stream(), 0)
        self.assertTrue(result.successful)
        self.assertEqual(result.summary, "Gotowe")
        self.assertEqual(result.metadata["thread_id"], "test-thread")

    def test_invalid_or_incomplete_output(self):
        for output, code in (("{", 0), ("[]", 0), ("", 0), (stream(), 1),
                             (stream() + '\n{"type":"turn.failed"}', 0)):
            with self.subTest(output=output, code=code):
                self.assertFalse(parse_jsonl(output, code).successful)

    @patch("lifely_hq.codex_adapter.require_chatgpt_auth")
    @patch("lifely_hq.codex_adapter.shutil.which", return_value=r"C:\Tools\codex.cmd")
    @patch("lifely_hq.codex_adapter.subprocess.Popen")
    def test_process_arguments_and_stdin(self, popen, which, auth):
        process = popen.return_value
        process.communicate.return_value = (stream(), "")
        process.returncode = 0
        task = {"name": "& echo unsafe", "description": "Opis"}
        self.assertTrue(CodexAdapter(".").execute(task).successful)
        command = popen.call_args.args[0]
        self.assertLess(command.index("--ask-for-approval"), command.index("exec"))
        self.assertGreater(command.index("--no-subagents"), command.index("exec"))
        self.assertIn("--ephemeral", command)
        self.assertIn("--json", command)
        self.assertEqual(command[-1], "-")
        self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
        self.assertEqual(popen.call_args.kwargs["cwd"], Path(".").resolve())
        self.assertNotIn(task["name"], command)
        self.assertIn(task["name"], process.communicate.call_args.args[0])

    @patch("lifely_hq.codex_adapter.require_chatgpt_auth")
    @patch("lifely_hq.codex_adapter.shutil.which", return_value=r"C:\Tools\codex.cmd")
    @patch("lifely_hq.codex_adapter.subprocess.Popen")
    def test_cli_argument_error_exit_two(self, popen, which, auth):
        process = popen.return_value
        process.returncode = 2
        diagnostic = "error: unexpected argument '--no-subagents' found"
        process.communicate.return_value = ("", diagnostic + "\n\nUsage: codex [OPTIONS]\n")
        result = CodexAdapter(".").execute({"name": "Test", "description": "Opis"})
        self.assertFalse(result.successful)
        self.assertEqual(result.metadata["exit_code"], 2)
        self.assertEqual(result.metadata["reason"], "execution_failed")
        self.assertEqual(result.metadata["stderr"], diagnostic)
        self.assertIn(diagnostic, result.summary)

    def test_unrecognized_stderr_is_not_persisted(self):
        result = parse_jsonl("", 2, "error: sensitive private content")
        self.assertEqual(result.metadata["exit_code"], 2)
        self.assertNotIn("stderr", result.metadata)
        self.assertNotIn("sensitive", result.summary)

    @patch("lifely_hq.codex_adapter.require_chatgpt_auth")
    @patch("lifely_hq.codex_adapter.shutil.which", return_value=r"C:\Tools\codex.cmd")
    @patch("lifely_hq.codex_adapter.stop_process")
    @patch("lifely_hq.codex_adapter.subprocess.Popen")
    def test_timeout_and_interrupt(self, popen, stop, which, auth):
        for error, reason in ((subprocess.TimeoutExpired("codex", 1), "timeout"),
                              (KeyboardInterrupt(), "interrupted")):
            with self.subTest(reason=reason):
                popen.return_value.communicate.side_effect = error
                result = CodexAdapter(".", 1).execute({"name": "Test", "description": ""})
                self.assertFalse(result.successful)
                self.assertEqual(result.metadata["reason"], reason)
                stop.assert_called_with(popen.return_value)

    def test_auth_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with patch.dict(os.environ, {"CODEX_HOME": tmp}):
                with self.assertRaises(ValueError):
                    require_chatgpt_auth(home)
                (home / "auth.json").write_text('{"auth_mode":"apikey"}', encoding="utf-8")
                with self.assertRaises(ValueError):
                    require_chatgpt_auth(home)
                (home / "auth.json").write_text('{"auth_mode":"chatgpt"}', encoding="utf-8")
                require_chatgpt_auth(Path(home.anchor))
                (home / "config.toml").write_text('model_provider = "custom"', encoding="utf-8")
                with self.assertRaises(ValueError):
                    require_chatgpt_auth(home)

    def test_standard_mcp_and_notify_are_allowed(self):
        config = '''
model_provider = "openai"
notify = ["example-notifier", "turn-complete"]
[mcp_servers.node_repl]
command = "node"
args = ["example.js"]
'''
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "global"
            home.mkdir()
            project = root / "project"
            (project / ".codex").mkdir(parents=True)
            (home / "auth.json").write_text('{"auth_mode":"chatgpt"}', encoding="utf-8")
            global_config = home / "config.toml"
            project_config = project / ".codex" / "config.toml"
            global_config.write_text(config, encoding="utf-8")
            project_config.write_text(config, encoding="utf-8")
            with patch.dict(os.environ, {"CODEX_HOME": str(home)}):
                require_chatgpt_auth(project)
            self.assertEqual(global_config.read_text(encoding="utf-8"), config)
            self.assertEqual(project_config.read_text(encoding="utf-8"), config)

    def test_provider_restrictions_in_both_configs(self):
        invalid = (
            'model_provider = "unknown"',
            'openai_base_url = "https://example.invalid"',
            '[model_providers.custom]\nname = "custom"',
            'profile = "unverified"',
            '[profiles.unverified]\nmodel_provider = "custom"',
            'broken = [',
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "global"
            home.mkdir()
            project = root / "project"
            (project / ".codex").mkdir(parents=True)
            (home / "auth.json").write_text('{"auth_mode":"chatgpt"}', encoding="utf-8")
            global_config = home / "config.toml"
            project_config = project / ".codex" / "config.toml"
            with patch.dict(os.environ, {"CODEX_HOME": str(home)}):
                for bad in invalid:
                    for target in (global_config, project_config):
                        with self.subTest(config=bad, target=target.name, project=target == project_config):
                            global_config.write_text("", encoding="utf-8")
                            project_config.write_text("", encoding="utf-8")
                            target.write_text(bad, encoding="utf-8")
                            with self.assertRaises(ValueError):
                                require_chatgpt_auth(project)

    def test_claim_and_finish_preserve_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "test.sqlite3")
            store.initialize()
            task = store.add_task("Test", "", "Codex")
            other = store.add_task("Other", "", "Gemini")
            with self.assertRaises(ValueError):
                store.claim_task(other, "Codex")
            store.claim_task(task, "Codex")
            with self.assertRaises(ValueError):
                store.claim_task(task, "Codex")
            store.finish_execution(task, AgentResult("Gotowe", True))
            self.assertEqual(store.get_task(task)["status"], "REVIEW")
            self.assertEqual(store.get_task(other)["status"], "READY")
            self.assertEqual([e["kind"] for e in store.history(task)],
                             ["CREATED", "STATUS_CHANGED", "RESULT", "STATUS_CHANGED"])

    @patch("lifely_hq.__main__.CodexAdapter")
    def test_cli_failure_is_saved(self, adapter):
        adapter.return_value.execute.return_value = AgentResult("Błąd", False)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.sqlite3"
            store = Store(path)
            store.initialize()
            task = store.add_task("Test", "", "Codex")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--db", str(path), "run-codex", task]), 1)
            self.assertEqual(store.get_task(task)["status"], "FAILED")
            self.assertEqual(store.history(task)[-2]["kind"], "RESULT")
