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
