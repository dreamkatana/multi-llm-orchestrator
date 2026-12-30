import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fleet import GPU, NPU, GROQ_CODE, CODEX, NVIDIA, apply_combos, expiry_priority, fleet_dispatch, pool, pricing


class FleetTests(unittest.TestCase):
    def test_discovery_and_expiry(self):
        now = datetime.now(timezone.utc)
        soon = (now + timedelta(hours=1)).isoformat()
        self.assertEqual(expiry_priority([{"percentRemaining": 0, "resetAt": soon}], now), (False, 0))
        self.assertEqual(expiry_priority([{"percentRemaining": None}], now), (True, 0))
        self.assertGreater(expiry_priority([{"percentRemaining": 60, "resetAt": soon}], now)[1], 0)
        self.assertEqual(pricing({"id": CODEX, "pricing": {"prompt": "0", "completion": "0"}}), "reserved")
        self.assertEqual(pricing({"id": "openrouter/auto"}), "unknown")

    def test_only_approved_endpoints_and_premium_is_explicit(self):
        models = {k: {"cost_class": "local"} for k in (GPU, NPU)}
        models.update({k: {"cost_class": "free"} for k in (GROQ_CODE, NVIDIA)})
        models[CODEX] = {"cost_class": "reserved"}
        with patch.dict(os.environ, {"OMNI_API_KEY": "fixture"}):
            self.assertEqual(set(pool(models, {"groq": [{"percentRemaining": 0}]})), {"gpu", "npu", "nvidia"})

    def test_existing_combos_are_preserved(self):
        writes = []
        def request(path, payload=None):
            if payload is None:
                return {"combos": [{"name": "local-only"}]}
            writes.append(payload)
        result = apply_combos({GROQ_CODE: {"cost_class": "free"}}, write=True, request=request)
        self.assertEqual(result["local-only"], "preserved")
        self.assertTrue(writes)
        self.assertTrue(all(c["models"] == [GROQ_CODE] for c in writes))

    def test_arithmetic_never_uses_npu_even_with_explicit_hint(self):
        models = {k: {"cost_class": "local"} for k in (GPU, NPU)}
        with patch.dict(os.environ, {"OMNI_API_KEY": "fixture"}), patch(
                "fleet.catalog", return_value=models), patch("fleet.quota_summary", return_value={"providers": {}}), patch(
                "usage.metered_dispatch") as dispatch:
            fleet_dispatch({"a": ("npu", "Calculate 14 times 5", 20)}, None, None)
        predicate = dispatch.call_args.kwargs["eligible"]
        self.assertFalse(predicate("a", "npu"))
        self.assertTrue(predicate("a", "gpu"))
