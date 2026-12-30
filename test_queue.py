import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from filelock import FileLock, Timeout
from resilient_pool import Endpoint
from task_queue import connect, enqueue, drain, local_endpoints


class QueueTests(unittest.TestCase):
    def setUp(self):
        pressure = patch("task_queue.under_pressure", return_value=False)
        self.pressure = pressure.start()
        self.addCleanup(pressure.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = connect(self.folder)
        self.addCleanup(self.db.close)
        self.stop = threading.Event()
        self.ep = {k: Endpoint("http://127.0.0.1", k, "", 1) for k in ("gpu", "npu")}

    def add(self, name, priority=2, prompt=None):
        path = self.folder / "input.json"
        path.write_text(json.dumps([dict(id=name, prompt=prompt or name)]))
        enqueue(self.db, path, priority)

    def test_priority_dedup_stop_resume(self):
        self.add("later", 4)
        self.add("now", 3)
        self.add("now", 0)
        with self.assertRaises(ValueError):
            self.add("now", prompt="changed")

        def send(ep, prompt, limit, **kwargs):
            self.stop.set()
            return prompt
        with patch("usage.complete", side_effect=send):
            drain(self.db, self.folder, {"gpu": self.ep["gpu"]}, self.stop)
        self.assertEqual(self.db.execute("SELECT answer FROM jobs WHERE answer IS NOT NULL").fetchall(),
                         [("now",)])
        other = connect(self.folder)
        self.addCleanup(other.close)
        with patch("usage.complete", return_value="done") as send:
            drain(other, self.folder, self.ep, threading.Event())
            self.add("now")
            drain(other, self.folder, self.ep, threading.Event())
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[1], "later")

    def test_outage_and_fallback(self):
        self.add("one")
        with patch("usage.complete", side_effect=TimeoutError()) as send:
            self.assertEqual(drain(self.db, self.folder, self.ep, self.stop), 2)
            self.assertEqual(send.call_count, 2)
        with patch("usage.complete", side_effect=[TimeoutError(), "ok"]):
            self.assertEqual(drain(self.db, self.folder, self.ep, self.stop), 0)
        self.assertEqual(self.db.execute("SELECT worker,answer FROM jobs").fetchone(), ("npu","ok"))

    def test_single_consumer(self):
        with FileLock(str(self.folder / "consumer.lock")), self.assertRaises(Timeout):
            drain(self.db, self.folder, self.ep, self.stop)

    def test_pause_low_priority_and_resume(self):
        self.add("maintenance", 4)
        self.add("interactive", 0)
        self.pressure.return_value = True
        with patch("usage.complete", return_value="done") as send:
            self.assertEqual(drain(self.db, self.folder, self.ep, self.stop), 2)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[1], "interactive")
            self.pressure.return_value = False
            self.assertEqual(drain(self.db, self.folder, self.ep, self.stop), 0)
            self.assertEqual(send.call_args.args[1], "maintenance")

    def test_reject_remote(self):
        with patch.dict(os.environ, WORKERS="gpu", GPU_API_URL="https://example.org"):
            with self.assertRaises(ValueError):
                local_endpoints()
