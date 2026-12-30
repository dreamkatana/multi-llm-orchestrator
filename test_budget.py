import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

from provider_cli import ProviderError
from quota_ledger import Ledger, compare


class BudgetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = Ledger(Path(tmp.name) / "budget.sqlite3")

    def test_atomic_last_credit(self):
        def attempt(ref):
            try:
                self.ledger.reserve(ref, "colab", 0.6, {"units":1.0})
                return True
            except ProviderError:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(attempt, ["one", "two"])), 1)
        ref = self.ledger.entries()[0]["ref"]
        self.ledger.close(ref, 0.2)
        self.assertFalse(attempt(ref))
        self.assertTrue(attempt("three"))

    def test_daily_monthly_and_reserve(self):
        t = datetime(2026,1,30,23,59,tzinfo=timezone.utc)
        policy = dict(BENCHMARKS_DAILY_USD="2", BENCHMARKS_MONTHLY_USD="3",
                      BENCHMARKS_RESERVE_USD="10")
        balance = dict(daily_usd=7,monthly_usd=20)
        with patch.dict(os.environ,policy):
            self.ledger.reserve("a","benchmarks",2,balance,now=t)
            self.ledger.close("a")
            with self.assertRaises(ProviderError):
                self.ledger.reserve("b","benchmarks",0.01,balance,now=t)
            with self.assertRaises(ProviderError):
                self.ledger.reserve("b","benchmarks",2,balance,now=t+timedelta(days=1))
            self.ledger.reserve("b","benchmarks",1,balance,now=t+timedelta(days=1))
            self.ledger.close("b")
            with self.assertRaises(ProviderError):
                self.ledger.reserve("c","benchmarks",1,dict(balance,monthly_usd=10.5),now=t+timedelta(days=2))
            self.ledger.reserve("c","benchmarks",1,balance,now=t+timedelta(days=2))

    def test_rounding_and_unknown(self):
        with self.assertRaises(ProviderError):
            self.ledger.reserve("k","kaggle",361,{"gpu_hours":0.1})
        for bad in (None, float("nan"), -1):
            with self.assertRaises(ProviderError):
                self.ledger.reserve("c","colab",1,{"units":bad})

    def test_advice_needs_consent_and_capacity(self):
        self.assertFalse(compare(9,1,1,3,eligible=True)["prefer_remote"])
        self.assertFalse(compare(9,1,1,3,remaining_seconds=10)["prefer_remote"])
        self.assertFalse(compare(9,1,1,3,eligible=True,remaining_seconds=3)["prefer_remote"])
        self.assertFalse(compare(1,1,1,3,eligible=True,remaining_seconds=10)["prefer_remote"])
        self.assertTrue(compare(1,1,1,3,eligible=True,remaining_seconds=10,expires_in=5)["prefer_remote"])

    def test_confirm_charge_once_after_shutdown(self):
        self.ledger.reserve("r", "colab", 0.1, {"units": 10})
        with self.assertRaises(ProviderError):
            self.ledger.reserve("s", "colab", 0.1, {"units": 10})
        with self.assertRaises(ProviderError):
            self.ledger.settle("r", 0.07)
        self.ledger.close("r")
        self.ledger.settle("r", 0.07)
        self.ledger.close("r")
        with self.assertRaises(ProviderError):
            self.ledger.settle("r", 0.05)
        self.assertEqual(self.ledger.entries()[0]["confirmed"], 0.07)
