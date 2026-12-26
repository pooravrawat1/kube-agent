import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from agent import execute_tool, run_agent
from workspace import ToolError, Workspace, csv_statistics


def request_tool(name, arguments):
    return {"function": {"name": name, "arguments": arguments}}


def assistant(content="", *calls):
    return {"role": "assistant", "content": content, "tool_calls": list(calls)}


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enter_directory()
        self.directory = temporary / "workspace"
        self.directory.mkdir()
        self.outside = temporary / "outside.txt"
        self.outside.write_text("outside", encoding="utf-8")
        self.workspace = Workspace(self.directory)
        self.workspace.__enter__()
        self.addCleanup(self.workspace.__exit__, None, None, None)

    def enter_directory(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return Path(directory.name)

    def test_refuses_non_workspace_paths(self):
        for path in ("../outside.txt", str(self.outside), "nested/file.txt", "result.json"):
            with self.subTest(path=path):
                with self.assertRaises(ToolError):
                    self.workspace.read_text(path)
                with self.assertRaises(ToolError):
                    self.workspace.write_text(path, "changed")
        self.assertEqual(self.outside.read_text(encoding="utf-8"), "outside")

    def test_refuses_symlinks_for_reads_writes_and_csv(self):
        (self.directory / "link.csv").symlink_to(self.outside)
        self.assertEqual(self.workspace.list_files()["files"], [])
        with self.assertRaises(OSError):
            self.workspace.read_text("link.csv")
        with self.assertRaises(OSError):
            self.workspace.analyze_csv("link.csv")
        with self.assertRaises(ToolError):
            self.workspace.write_text("link.csv", "changed")
        self.assertEqual(self.outside.read_text(encoding="utf-8"), "outside")

    def test_rejects_invalid_arguments_and_unknown_tools(self):
        invalid = [
            ("write_text", {"path": "report.md"}),
            ("write_text", {"path": "report.md", "content": 4}),
            ("write_text", {"path": "report.md", "content": "report", "extra": "no"}),
            ("unknown_tool", {}),
        ]
        for name, arguments in invalid:
            with self.subTest(name=name, arguments=arguments), self.assertRaises(ToolError):
                execute_tool(self.workspace, name, arguments)
        self.assertFalse((self.directory / "report.md").exists())


class CSVTests(unittest.TestCase):
    def test_sample_values(self):
        sample = Path(__file__).resolve().parents[1] / "examples" / "sample.csv"
        self.assertEqual(csv_statistics(sample.read_text(encoding="utf-8")), {
            "row_count": 4,
            "numeric_columns": {
                "orders": {"count": 4, "sum": 100, "mean": 25, "min": 10, "max": 40},
                "revenue": {"count": 4, "sum": 700, "mean": 175, "min": 100, "max": 250},
            },
        })

    def test_ignores_blank_cells_and_supports_negative_and_decimal_values(self):
        stats = csv_statistics("label,value\na,-1.5\nb,\nc,2\n")
        self.assertEqual(stats["row_count"], 3)
        self.assertEqual(stats["numeric_columns"], {
            "value": {"count": 2, "sum": 0.5, "mean": 0.25, "min": -1.5, "max": 2},
        })

    def test_rejects_ragged_rows_and_nonfinite_values(self):
        for text in ("a,b\n1\n", "a\nNaN\n", "a,a\n1,2\n"):
            with self.subTest(text=text), self.assertRaises(ToolError):
                csv_statistics(text)


class AgentLoopTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.workspace = Workspace(self.directory)
        self.workspace.__enter__()
        self.addCleanup(self.workspace.__exit__, None, None, None)
        self.client = Mock()

    def run_task(self, max_steps=3):
        with contextlib.redirect_stderr(io.StringIO()):
            return run_agent(self.client, self.workspace, "Write a report", max_steps)

    def test_returns_every_tool_result_in_order_and_keeps_going_after_an_error(self):
        self.client.chat.side_effect = [
            assistant("", request_tool("write_text", {"path": "report.md", "content": "hi"}),
                      request_tool("read_text", {"path": "report.md"}),
                      request_tool("read_text", {"path": 123})),
            assistant("Saved report.md"),
        ]
        self.assertEqual(self.run_task(), {"status": "succeeded", "steps": 2,
                                          "reply": "Saved report.md"})
        follow_up = self.client.chat.call_args.args[0]
        self.assertEqual([message["tool_name"] for message in follow_up[-3:]],
                         ["write_text", "read_text", "read_text"])
        self.assertEqual(json.loads(follow_up[-2]["content"]), {"content": "hi"})
        self.assertIn("error", json.loads(follow_up[-1]["content"]))

    def test_step_limit_prevents_unfollowed_writes(self):
        write = request_tool("write_text", {"path": "report.md", "content": "hi"})
        self.client.chat.side_effect = [assistant("", request_tool("list_files", {})),
                                        assistant("", write)]
        result = self.run_task(max_steps=2)
        self.assertEqual(result, {"status": "failed", "steps": 2,
                                  "error": "Reached the limit of 2 model requests"})
        self.assertEqual(self.client.chat.call_count, 2)
        self.assertFalse((self.directory / "report.md").exists())

    def test_malformed_calls_fail_without_running_any_tool(self):
        write = request_tool("write_text", {"path": "report.md", "content": "hi"})
        self.client.chat.return_value = assistant("", write, request_tool("list_files", []))
        result = self.run_task()
        self.assertEqual(result["status"], "failed")
        self.assertIn("Malformed tool call", result["error"])
        self.assertFalse((self.directory / "report.md").exists())


if __name__ == "__main__":
    unittest.main()
