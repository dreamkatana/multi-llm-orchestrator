import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import batch
import cloud
import hybrid
from provider_cli import ProviderError
from quota_ledger import Ledger
from resilient_pool import Endpoint
from tests.test_cloud import FakeCLI, OK


class HybridTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.folder = base / "mixed"
        self.tasks = base / "input.json"
        self.tasks.write_text(json.dumps([dict(id=x, prompt=f"synthetic-{x}", max_tokens=16)
                                          for x in ("private", "c", "k", "extra")]))
        self.ledger = Ledger(base / "budget.sqlite3")
        self.colab = FakeCLI()
        self.kaggle = FakeCLI()
        self.colab.payload = {"c": OK}
        self.kaggle.payload = {"k": OK}
        self.calls = dict(kaggle=self.kaggle, colab=self.colab)
        self.endpoints = {"gpu": Endpoint("http://127.0.0.1:19002", "fake", "", 1)}
        env = patch.dict("os.environ", POOL_STATE_DIR=str(base / "state"))
        env.start()
        self.addCleanup(env.stop)
        handler = patch("usage.complete", return_value="local")
        self.answer = handler.start()
        self.addCleanup(handler.stop)

    def prepare(self):
        hybrid.prepare(self.folder, self.tasks, dict(colab=["c"], kaggle=["k", "extra"]), owner="test")

    def execute(self, submit=True):
        return hybrid.run(self.folder, submit=submit, calls=self.calls, ledger=self.ledger,
                          endpoints=self.endpoints)

    def test_selective_disclosure_recovery_and_resume(self):
        self.prepare()
        for name, other in [("colab", "k"), ("kaggle", "c")]:
            worker = (self.folder / name / "worker.py").read_text()
            self.assertNotIn("synthetic-private", worker)
            self.assertNotIn("synthetic-" + other, worker)
        state = self.execute()
        self.assertEqual(state["phase"], "complete")
        path = self.folder / "results.json"
        results = json.loads(path.read_text())
        self.assertEqual(results["c"]["worker"], "colab/gpu_0")
        self.assertEqual(results["k"]["worker"], "kaggle/gpu_0")
        self.assertEqual({k for k, v in results.items() if v["worker"] == "gpu"}, {"extra", "private"})
        with self.assertRaises(ProviderError):
            self.execute()
        self.execute(False)
        self.assertEqual(self.answer.call_count, 2)
        self.assertEqual(sum("push" in args for args in self.kaggle.calls), 1)
        self.assertEqual(sum("new" in args for args in self.colab.calls), 1)
        self.assertFalse(any(row["active"] for row in self.ledger.entries()))
        with self.assertRaises(ValueError):
            batch.run(self.folder)

    def test_all_partitions_start_together(self):
        self.prepare()
        rendezvous = threading.Barrier(3, timeout=3)
        seen = set()

        def guarded(name, fn):
            def call(*args, **kwargs):
                if name not in seen:
                    seen.add(name)
                    rendezvous.wait()
                return fn(*args, **kwargs)
            return call

        self.calls = {name: guarded(name, fn) for name, fn in self.calls.items()}
        self.answer.side_effect = guarded("local", lambda *args, **kw: "ok")
        self.assertEqual(self.execute()["phase"], "complete")
        self.assertEqual(seen, {"local", "colab", "kaggle"})

    def test_lost_push_does_not_duplicate_remote_work(self):
        self.prepare()
        self.kaggle.fail = "push"
        state = self.execute()
        self.assertEqual(state["unconfirmed"], ["kaggle"])
        self.assertEqual(state["pending"], ["extra", "k"])
        self.answer.assert_called_once()
        self.assertEqual(self.execute(False)["phase"], "complete")
        self.assertEqual(sum("push" in args for args in self.kaggle.calls), 1)
        self.assertEqual(self.answer.call_count, 2)

    def test_failure_isolation_and_preflight(self):
        self.prepare()
        self.kaggle.fail = "quota"
        self.colab.fail = "exec"
        self.assertEqual(self.execute()["phase"], "complete")
        self.assertFalse(self.colab.sessions)
        self.assertFalse(any("push" in args for args in self.kaggle.calls))
        self.assertEqual(self.answer.call_count, 3)

    def test_unsafe_changes_and_overlap(self):
        for invalid in [dict(kaggle=["c"], colab=["c"]), dict(kaggle=["unknown"]), {}]:
            with self.assertRaises(ValueError):
                hybrid.prepare(self.folder, self.tasks, invalid)
        self.prepare()
        (self.folder / "tasks.json").write_text("[]")
        with self.assertRaises(ProviderError):
            self.execute()
        self.assertFalse(self.kaggle.calls or self.colab.calls)

    def test_local_outage_leaves_only_missing_work(self):
        self.prepare()
        self.answer.side_effect = TimeoutError()
        self.assertEqual(self.execute()["pending"], ["extra", "private"])
        self.answer.side_effect = None
        self.assertEqual(self.execute(False)["phase"], "complete")
        self.assertEqual(self.answer.call_count, 4)

    def test_unconfirmed_shutdown_requires_reconciliation_even_with_answers(self):
        self.prepare()
        self.colab.fail = "stop"
        state = self.execute()
        self.assertEqual(state["phase"], "partial")
        self.assertEqual(state["pending"], [])
        self.assertEqual(state["unconfirmed"], ["colab"])
        self.colab.fail = None
        self.assertEqual(self.execute(False)["phase"], "complete")
        self.assertFalse(self.colab.sessions)

    def test_single_job_cannot_fallback_while_active(self):
        self.prepare()
        job = cloud.Job(self.folder / "kaggle", self.kaggle, self.ledger)
        job.submit()
        with self.assertRaises(ProviderError):
            job.fallback()

    def test_allow_pool_flag_persisted(self):
        target = self.folder / "pool-job"
        hybrid.prepare(target, self.tasks, {"colab": ["c"]}, allow_pool=True)
        self.assertTrue(cloud.read(target / "hybrid.json")["allow_pool"])
