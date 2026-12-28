import json
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import Mock

from task_queue import attempt_directory, read_json, save_record
from worker import run_next


class WorkerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.metadata = self.root / "task-metadata"
        self.metadata.mkdir()
        self.workspaces = self.root / "tasks"

    def enqueue(self, task_id, second=0, attempts=None):
        workspace = self.workspaces / task_id
        workspace.mkdir(parents=True)
        (workspace / "sample.csv").write_text("value\n4\n", encoding="utf-8")
        record = {"id": task_id, "prompt": "Analyze the CSV", "executor": "workers",
                  "created_at": f"2026-12-28T00:00:{second:02d}+00:00",
                  "status": "Running" if attempts else "Pending", "attempts": attempts or []}
        save_record(self.metadata, record)

    def record(self, task_id):
        return read_json(self.metadata / f"{task_id}.json")

    @staticmethod
    def succeed(workspace, _prompt, output, _fd):
        assert (workspace / "sample.csv").is_file()
        (workspace / "result.json").write_text(json.dumps({"status": "succeeded"}), encoding="utf-8")
        output.write(b"task finished\n")
        return 0

    def test_two_workers_share_one_claim_and_process_tasks_in_order(self):
        self.enqueue("second", second=1)
        self.enqueue("first")
        started = Event()
        release = Event()

        def slow_agent(*args):
            started.set()
            if not release.wait(5):
                raise AssertionError("Test did not release the first agent")
            return self.succeed(*args)

        blocked = Mock()
        with ThreadPoolExecutor(max_workers=1) as executor:
            first = executor.submit(run_next, self.root, "worker-1", slow_agent)
            try:
                self.assertTrue(started.wait(3))
                self.assertEqual(self.record("first")["status"], "Running")
                self.assertEqual(self.record("second")["status"], "Pending")
                self.assertFalse(run_next(self.root, "worker-2", blocked))
            finally:
                release.set()
            self.assertTrue(first.result(timeout=3))
        blocked.assert_not_called()
        self.assertTrue(run_next(self.root, "worker-2", self.succeed))
        self.assertFalse(run_next(self.root, "worker-1", blocked))
        self.assertEqual(self.record("first")["attempts"][0]["pod"], "worker-1")
        self.assertEqual(self.record("second")["attempts"][0]["pod"], "worker-2")

    def test_interrupted_task_retries_in_a_fresh_workspace(self):
        self.enqueue("task", attempts=[{"number": 1, "pod": "old-worker", "status": "Running"}])
        previous = attempt_directory(self.workspaces, "task", 1) / "workspace"
        previous.mkdir(parents=True)
        (previous / "partial.md").write_text("partial", encoding="utf-8")

        def fresh_agent(workspace, *args):
            self.assertFalse((workspace / "partial.md").exists())
            return self.succeed(workspace, *args)

        self.assertTrue(run_next(self.root, "replacement", fresh_agent))
        record = self.record("task")
        self.assertEqual(record["status"], "Succeeded")
        self.assertEqual(record["attempts"][0]["reason"], "WorkerInterrupted")
        self.assertEqual(record["attempts"][1]["pod"], "replacement")
        self.assertTrue(record["result_ready"])

    def test_second_interruption_is_terminal(self):
        self.enqueue("task", attempts=[{"number": 1, "pod": "first", "status": "Failed"},
                                       {"number": 2, "pod": "second", "status": "Running"}])
        unused = Mock()
        self.assertTrue(run_next(self.root, "third", unused))
        unused.assert_not_called()
        record = self.record("task")
        self.assertEqual((record["status"], record["reason"]), ("Failed", "WorkerInterrupted"))
        self.assertFalse(record["result_ready"])

    def test_deadline_is_reported_as_a_failure(self):
        self.enqueue("task")
        timeout = Mock(side_effect=subprocess.TimeoutExpired(cmd="agent.py", timeout=150))
        self.assertTrue(run_next(self.root, "worker", timeout))
        record = self.record("task")
        self.assertEqual((record["status"], record["reason"]), ("Failed", "DeadlineExceeded"))
        self.assertFalse(record["result_ready"])


if __name__ == "__main__":
    unittest.main()
