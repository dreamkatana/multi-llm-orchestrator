import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import langgraph_pool as graph


@unittest.skipUnless(importlib.util.find_spec("langgraph.checkpoint.sqlite"), "optional SQLite checkpointer")
class GraphCheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "flow"

    def test_resume_between_nodes_once(self):
        def generate(tasks, endpoints, save, folder):
            for name in tasks:
                save(name, "[]" if name.endswith(".json") else "pass", "gpu")
            return []

        with patch.object(graph, "registry", return_value={"gpu": object()}), patch.object(
                graph, "call_llm", return_value="contract") as planner, patch.object(
                graph, "metered_dispatch", side_effect=generate) as workers:
            graph.persistent_run(self.folder, "test", interrupt_after=["planner"])
            workers.assert_not_called()
            self.assertFalse(graph.persistent_run(self.folder, "", True)["errors"])
            self.assertFalse(graph.persistent_run(self.folder, "", True)["errors"])
            planner.assert_called_once()
            workers.assert_called_once()
            with self.assertRaises(ValueError):
                graph.persistent_run(self.folder, "changed", True)

    def test_resume_mid_node_retains_committed_artifacts(self):
        calls = []
        def generate(tasks, endpoints, save, folder):
            for name in tasks:
                calls.append(name)
                save(name, "[]" if name.endswith(".json") else "pass", "gpu")
                if len(calls) == 1:
                    raise RuntimeError("interruption")
            return []

        with patch.object(graph, "registry", return_value={"gpu": object()}), patch.object(
                graph, "call_llm", return_value="contract"), patch.object(
                graph, "metered_dispatch", side_effect=generate):
            with self.assertRaisesRegex(RuntimeError, "interruption"):
                graph.persistent_run(self.folder, "test")
            self.assertFalse(graph.persistent_run(self.folder, "", True)["errors"])
            self.assertEqual(len(calls), 6)
            self.assertEqual(len(set(calls)), 6)
