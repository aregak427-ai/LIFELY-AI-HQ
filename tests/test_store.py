import tempfile
import unittest
from pathlib import Path

from lifely_hq.adapters import AGENTS
from lifely_hq.store import Store


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "test.sqlite3")
        self.store.initialize()

    def test_agents_and_empty_tasks(self):
        self.assertEqual(set(self.store.agents()), set(AGENTS))
        self.assertEqual(self.store.list_tasks(), [])

    def test_task_lifecycle_and_results(self):
        task_id = self.store.add_task("Test", "Opis", "FreeBuff")
        task = self.store.list_tasks()[0]
        self.assertEqual(task["id"], task_id)
        self.assertEqual(task["status"], "READY")
        self.store.set_status(task_id, "RUNNING")
        self.store.record_result(task_id, "Gotowe", True)
        self.store.set_status(task_id, "REVIEW")
        self.store.set_status(task_id, "DONE")
        events = self.store.history(task_id)
        self.assertEqual([e["kind"] for e in events],
                         ["CREATED", "STATUS_CHANGED", "RESULT", "STATUS_CHANGED", "STATUS_CHANGED"])
        self.assertTrue(events[2]["payload"]["successful"])
        self.assertEqual(self.store.list_tasks()[0]["status"], "DONE")

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            self.store.add_task(" ", "", "Codex")
        with self.assertRaises(ValueError):
            self.store.add_task("Test", "", "Unknown")
        task_id = self.store.add_task("Test", "", "Codex")
        with self.assertRaises(ValueError):
            self.store.set_status(task_id, "UNKNOWN")
        with self.assertRaises(ValueError):
            self.store.history("missing")
        with self.assertRaises(ValueError):
            self.store.record_result(task_id, " ", False)
        self.assertEqual(len(self.store.history(task_id)), 1)

    def test_existing_database_is_preserved(self):
        task_id = self.store.add_task("Keep", "", "Gemini")
        with self.assertRaises(FileExistsError):
            self.store.initialize()
        self.assertEqual(self.store.list_tasks()[0]["id"], task_id)

    def test_missing_database_is_not_created(self):
        path = Path(self.temp.name) / "missing.sqlite3"
        with self.assertRaises(Exception):
            Store(path).list_tasks()
        self.assertFalse(path.exists())
