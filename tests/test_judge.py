import io
import json
import secrets
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import benchmark_judge
from provider_cli import ProviderError
from quota_ledger import Ledger


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ledger = Ledger(self.root / "ledger")
        self.env = self.root / "benchmark.env"
        self.configure()
        self.quota = Mock(return_value=json.dumps([
            {"period": "Daily", "remaining": "$5"}, {"period": "Monthly", "remaining": "$65"}]))
        labels = json.dumps({"q01": True, "q02": False, "q03": True})
        body = {"choices": [{"message": {"content": labels}}]}
        self.call = Mock(return_value=io.BytesIO(json.dumps(body).encode()))

    def configure(self, host="proxy.kaggle.com", minutes=15):
        expiry = datetime.now(timezone.utc) + timedelta(minutes=minutes)
        self.env.write_text(f"MODEL_PROXY_URL=https://{host}/openapi\n"
                            f"MODEL_PROXY_API_KEY={secrets.token_urlsafe()}\n"
                            f"MODEL_PROXY_EXPIRY_TIME={expiry.isoformat()}\n"
                            "LLMS_AVAILABLE=example/model\n")
        self.env.chmod(0o600)

    def evaluate(self, model="example/model", cost="0.03"):
        return benchmark_judge.judge(self.env, model, "trial", cost, ledger=self.ledger,
                                     call=self.quota, opener=self.call)

    def test_synthetic_and_one_request(self):
        self.assertEqual(self.evaluate(), {"agree": 3, "total": 3})
        self.assertEqual(self.call.call_args.args[0].full_url,
                         "https://proxy.kaggle.com/openapi/chat/completions")
        with self.assertRaises(ProviderError):
            self.evaluate()
        self.call.assert_called_once()
        self.assertEqual(self.ledger.entries()[0]["active"], 0)

    def test_eligibility(self):
        self.configure("mp-staging.kaggle.net")
        self.assertEqual(benchmark_judge.proxy(self.env, "example/model")[0],
                         "https://mp-staging.kaggle.net/openapi/chat/completions")
        with self.assertRaises(ProviderError):
            self.evaluate("unsupported")
        with self.assertRaises(ProviderError):
            self.evaluate(cost=6)
        for host, minutes in [("user@proxy.kaggle.com", 5), ("kaggle.com.example.org", 5),
                              ("unverified.kaggle.net", 5),
                              ("proxy.kaggle.com", -1)]:
            self.configure(host, minutes)
            with self.assertRaises(ProviderError):
                self.evaluate()
        self.configure()
        self.env.chmod(0o644)
        with self.assertRaises(ProviderError):
            self.evaluate()
        self.call.assert_not_called()

    def test_untrusted_or_changed_inputs(self):
        (self.root / "q3.json").write_text("[]")
        with patch("benchmark_judge.KIT", self.root):
            with self.assertRaises(ProviderError):
                self.evaluate()
        self.quota.assert_not_called()

    def test_invalid_judge_is_advisory_only(self):
        self.call.return_value = io.BytesIO(b"{}")
        with self.assertRaises(ProviderError):
            self.evaluate()
        self.call.assert_called_once()
        self.assertIsNone(self.ledger.entries()[0]["confirmed"])
