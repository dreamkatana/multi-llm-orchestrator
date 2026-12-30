import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batch
import langgraph_pool as graph
from resilient_pool import dispatch
from routing import preference


class RoutingTests(unittest.TestCase):
    def test_batch_precedence(self):
        rows = [
            dict(id="explicit", worker="extra", task_type="math", prompt="JSON"),
            dict(id="typed", task_type="documentation", prompt="Python"),
            dict(id="mixed", prompt="Calculate 14 times 5 and return JSON"),
            dict(id="data", prompt="Extract fields from CSV"),
            dict(id="unknown", prompt="Hello"),
        ]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tasks.json"
            path.write_text(json.dumps(rows))
            tasks = batch.read_tasks(path)
            self.assertEqual([x[0] for x in tasks.values()], ["extra", "npu", "gpu", "npu", None])
            self.assertEqual([x[1] for x in tasks.values()], [r["prompt"] for r in rows])

    def test_invalid_type(self):
        with self.assertRaises(ValueError):
            preference("Hello", "typo")

    def test_work_stealing_keeps_idle_device_busy(self):
        jobs = {k: (preference("Python"), k, 10) for k in ("a", "b")}
        seen = {}
        missing = dispatch(jobs, {"npu": 1, "gpu": 2},
                           lambda k, out, role: seen.update({k: role}),
                           lambda ep, prompt, limit: prompt)
        self.assertEqual(missing, [])
        self.assertEqual(seen, {"a": "gpu", "b": "npu"})

    def test_local_planner_and_fallback(self):
        def simulate(tasks, endpoints, save, folder):
            return dispatch(tasks, endpoints, save, lambda ep, prompt, limit: ep)
        with patch.object(graph, "metered_dispatch", simulate):
            for roles, expected in [(("npu", "gpu"), "gpu"), (("npu",), "npu"),
                                    (("gpu", "colab"), "colab")]:
                with patch.object(graph, "registry", return_value={r: r for r in roles}):
                    self.assertEqual(graph.call_llm("colab", "Hello"), expected)
