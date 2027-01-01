import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import goals


class GoalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = goals.database(self.folder)
        self.addCleanup(self.db.close)
        self.enterContext(patch("goals.under_pressure", return_value=False))
        self.enterContext(patch.dict(os.environ, GOAL_WEIGHTS="{}"))
        self.gid = "goal-test"

    def add(self, rows, workers=("gpu","npu"), **kw):
        return goals.submit(self.db, self.gid, "demo", rows, workers, **kw)

    def drain(self, fn):
        with patch("goals.infer", side_effect=fn):
            goals.drain(self.db, self.folder)
        return goals.status(self.db, self.gid)

    def test_priority_dependency_dedup_and_recovery(self):
        a = dict(id="a", prompt="one", priority=3)
        self.add([a, dict(id="b",prompt="two",depends_on=["a"]),dict(id="c",prompt="first")], ["gpu"])
        self.assertFalse(self.add([a], ["gpu"]))
        with self.assertRaises(ValueError):
            self.add([dict(a,prompt="different")], ["gpu"])
        calls = []
        def send(folder,role,ep,task):
            calls.append(task["id"])
            if len(calls)==1:
                raise TimeoutError
            return "yes", {}
        result = self.drain(send)
        self.assertEqual(calls, ["c","c","a","b"])
        self.assertEqual(result["report"]["recovered"], ["c"])
        self.assertEqual(result["phase"], "complete")

    def test_late_colab_and_dynamic_steal(self):
        ready = threading.Event()
        self.add([dict(id="a",prompt="one")], ["gpu","colab"])
        def prepare(*args):
            self.assertTrue(ready.wait(2))
            return dict(model="warm")
        def send(folder,role,ep,task):
            if role == "gpu":
                db = goals.database(folder)
                with db:
                    goals.submit(db,self.gid,"demo",[dict(id="b",prompt="two",worker="gpu")])
                db.close()
                ready.set()
                time.sleep(.4)
            return "yes", {}
        with patch("goals.prepare", side_effect=prepare):
            result = self.drain(send)
        self.assertEqual(result["results"]["b"]["worker"], "colab")
        self.assertEqual(result["report"]["stolen"], 1)
        self.assertEqual(result["report"]["peak_parallelism"], 2)

    def test_empty_outage_stop_resume(self):
        self.add([dict(id="a",prompt="one")])
        r = self.drain(lambda *a: (" ",{}))
        self.assertEqual(r["phase"], "pending")
        self.assertEqual(r["report"]["failures"],4)
        self.add([],resume=True)
        goals.status(self.db,self.gid,stop=True)
        self.assertEqual(self.drain(None)["phase"],"stopped")
        self.add([],resume=True)
        self.assertEqual(self.drain(lambda *a: ("OK",{}))["phase"],"complete")

    def test_weight_and_dependency_validation(self):
        with self.assertRaises(ValueError):
            self.add([dict(id="a",prompt="one",depends_on=["a"])])
        self.add([dict(id="a",prompt="one")])
        with patch.dict(os.environ,GOAL_WEIGHTS='{"npu":99}'):
            self.assertEqual(self.drain(lambda *a: ("ok",{}))["results"]["a"]["worker"], "npu")

    def test_controller_interruption_and_kilo_events(self):
        self.add([dict(id="saved",prompt="one"),dict(id="left",prompt="two")])
        with self.db:
            self.db.execute("UPDATE jobs SET answer='ok',worker='gpu' WHERE name='goal-test/saved'")
            self.db.execute("INSERT INTO events VALUES('goal-test/left','gpu','gpu',1,NULL,NULL,'{}')")
        goals.record_kilo(self.db, [
            '{"type":"tool_use","part":{"tool":"mcp_orchestrate_goal","state":{"input":{"job_id":"goal-test"},"status":"completed"}}}',
            '{"type":"step_finish","part":{"tokens":{"total":25}}}'])
        calls = []
        def send(folder,role,ep,task):
            calls.append(task["id"])
            return "ok", {}
        r = self.drain(send)
        self.assertEqual(calls, ["left"])
        self.assertEqual(r["report"]["coordinator"]["total"],25)
        self.assertEqual(r["report"]["recovered"],["left"])

    def test_gpu_fallback_only_after_confirmed_refusal(self):
        from tests.test_cloud import FakeCLI
        fake = FakeCLI()
        fake.units = 20
        requested = []
        def run(*args, **kwargs):
            if args[1] == "new":
                requested.append(args[-1])
                if args[-1] == "H100":
                    raise goals.warm.AcceleratorRefused("rejected")
            return fake(*args, **kwargs)
        with patch.dict(os.environ, GOAL_GPUS="H100,T4"):
            state, _ = goals.warm.ensure_warm(self.folder,colab_gpu="auto",call=run,spawn_watchdog=False)
        self.assertEqual(requested,["H100","T4"])
        self.assertEqual(state["colab_gpu"], "T4")
        self.assertEqual(len(fake.sessions),1)

    def test_watchdog_rechecks_expiry_and_survives_unconfirmed_stop(self):
        warm = goals.warm
        warm._write_session(self.folder, dict(session="test", phase="ready",
                                              expires_at=time.time()+60, cleanup="unconfirmed"))
        with patch.object(warm, "stop_colab", side_effect=warm.ProviderError("busy")) as stop, \
                patch.object(warm, "_stop_watchdog") as cancel:
            self.assertEqual(warm.stop_warm(self.folder, reason="expired_idle")["action"], "not_expired")
            stop.assert_not_called()
            with self.assertRaises(warm.ProviderError):
                warm.stop_warm(self.folder)
            cancel.assert_not_called()

    def test_warm_start_resumes_only_after_confirming_absence(self):
        from tests.test_cloud import FakeCLI
        warm = goals.warm
        fake = FakeCLI()
        fake.units = 20
        old = dict(session="old", phase="starting", cleanup="unconfirmed")
        warm._write_session(self.folder, old)
        with patch.dict(os.environ, GOAL_GPUS="T4"):
            fake.sessions.add("old")
            with self.assertRaises(warm.ProviderError):
                warm.ensure_warm(self.folder, colab_gpu="auto", call=fake, spawn_watchdog=False)
            self.assertEqual(fake.sessions, {"old"})
            self.assertFalse(any(args[:2] == ("colab", "new") for args in fake.calls))
            fake.sessions.clear()
            state, reused = warm.ensure_warm(self.folder, colab_gpu="auto", call=fake, spawn_watchdog=False)
            self.assertFalse(reused)
            self.assertEqual(fake.sessions, {state["session"]})

    def test_launcher_replaces_only_managed_non_a100(self):
        from tests.test_cloud import FakeCLI

        warm = goals.warm
        for hardware in ("Tesla T4", "NVIDIA A100-SXM4-40GB"):
            with self.subTest(hardware=hardware):
                fake = FakeCLI()
                fake.units = 20
                fake.sessions.add("owned")
                warm._write_session(self.folder, dict(
                    session="owned", phase="ready", cleanup="unconfirmed",
                    colab_gpu="T4", devices=[dict(name=hardware)]))
                def call(*args, timeout):
                    if args[:2] == ("colab", "new"):
                        self.assertEqual(timeout, 180)
                    return fake(*args, timeout=timeout)

                with patch.object(warm, "cli", call), patch.object(warm, "Ledger"), \
                        patch.object(warm, "_spawn_watchdog", return_value=None), patch.dict(os.environ, GOAL_GPUS="A100"):
                    state, reused = warm.prepare_warm(self.folder, replace_with_a100=True)
                mutations = [(args[1], args[-1]) for args in fake.calls if args[1] in ("stop", "new")]
                if hardware.startswith("NVIDIA A100"):
                    self.assertTrue(reused)
                    self.assertEqual(state["session"], "owned")
                    self.assertEqual(mutations, [])
                else:
                    self.assertFalse(reused)
                    self.assertEqual(state["colab_gpu"], "A100")
                    self.assertEqual(mutations, [("stop", "owned"), ("new", "A100")])
