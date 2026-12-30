import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from filelock import FileLock, Timeout

from capacity import admission, identity, root, snapshot, under_pressure
from resilient_pool import CapacityError, Endpoint
from usage import metered_dispatch


class CapacityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        env = patch.dict(os.environ, POOL_STATE_DIR=tmp.name, POOL_WAIT_SECONDS="2",
                         POOL_COOLDOWN_SECONDS="0")
        env.start()
        self.addCleanup(env.stop)
        self.ep = Endpoint("http://127.0.0.1:8088/v1/chat/completions", "model", "", 4)

    def test_second_process_respects_active_slot(self):
        code = ("from capacity import admission\n"
                "from resilient_pool import Endpoint, CapacityError\n"
                "try:\n"
                "    with admission(Endpoint('http://localhost:8088/alias','other','',2)): pass\n"
                "except CapacityError: raise SystemExit(4)")
        env = dict(os.environ, POOL_WAIT_SECONDS="0")
        with admission(self.ep):
            result = subprocess.run([sys.executable, "-c", code], env=env, timeout=6)
        self.assertEqual(result.returncode, 4)
        self.assertEqual(subprocess.run([sys.executable, "-c", code], env=env, timeout=6).returncode, 0)

    def test_interactive_waiter_precedes_queued_work(self):
        order = []
        entered = threading.Event()

        def run(interactive):
            entered.set()
            with admission(self.ep, interactive=interactive):
                order.append(interactive)

        with ThreadPoolExecutor(2) as pool:
            with admission(self.ep):
                user = pool.submit(run, True)
                self.assertTrue(entered.wait(1))
                turn = FileLock(root() / (identity(self.ep) + ".turn"))
                for _ in range(100):
                    try:
                        with turn.acquire(timeout=0):
                            pass
                    except Timeout:
                        break
                    time.sleep(0.005)
                else:
                    self.fail("Interactive caller never reserved a turn")
                background = pool.submit(run, False)
            user.result()
            background.result()
        self.assertEqual(order, [True, False])

    def test_cooldown_does_not_count_a_second_request(self):
        with patch.dict(os.environ, POOL_COOLDOWN_SECONDS="60"), patch(
                "usage.complete", side_effect=TimeoutError()) as send:
            for _ in range(2):
                result = metered_dispatch({"a": ("gpu", "test", 4)}, {"gpu": self.ep},
                                          self.fail, self.folder, verbose=False)
                self.assertEqual(result, ["a"])
            send.assert_called_once()
            self.assertEqual(len((self.folder / "usage.jsonl").read_text().splitlines()), 1)
        with admission(self.ep):
            pass

    def test_meminfo_and_missing_sensors(self):
        self.assertEqual(snapshot(self.folder, self.folder), {})
        (self.folder / "meminfo").write_text("MemAvailable: 524288 kB\nSwapTotal: 1024 kB\nSwapFree: 0 kB")
        self.assertEqual(snapshot(self.folder, self.folder), dict(available_mib=512, swap_used_mib=1))
        with patch.dict(os.environ, POOL_MIN_AVAILABLE_MIB="512", POOL_MAX_PRESSURE="5"):
            for value, expected in [({"available_mib": 511}, True), ({"pressure_avg10": 6}, True),
                                    ({"available_mib": 512, "pressure_avg10": 1}, False), ({}, False)]:
                with patch("capacity.snapshot", return_value=value):
                    self.assertEqual(under_pressure(), expected)

    def test_gateway_prefixes_use_separate_slots(self):
        from capacity import identity
        from resilient_pool import Endpoint
        a = Endpoint("http://127.0.0.1:20128/v1/chat/completions", "groq/qwen", "K", 10)
        b = Endpoint("http://127.0.0.1:20128/v1/chat/completions", "codex/gpt-6.2-sol", "K", 10)
        c = Endpoint("http://127.0.0.1:20128/v1/chat/completions", "groq/other", "K", 10)
        self.assertNotEqual(identity(a), identity(b))
        self.assertEqual(identity(a), identity(c))
