import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batch
from usage import summarize


class AccountingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "tasks.json").write_text(json.dumps([
            {"id": "test", "prompt": "private text", "worker": "gpu"}]))
        env = patch.dict(os.environ, WORKERS="gpu,npu", GPU_MODEL="one", NPU_MODEL="two",
                         GPU_API_URL="http://127.0.0.1:8088", NPU_API_URL="http://127.0.0.1:13305",
                         GPU_INPUT_USD_PER_MILLION="2", GPU_OUTPUT_USD_PER_MILLION="4",
                         NPU_INPUT_USD_PER_MILLION="", NPU_OUTPUT_USD_PER_MILLION="")
        env.start()
        self.addCleanup(env.stop)

    def test_usage_on_empty_response_and_resume(self):
        def response(text, usage):
            return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=text))],
                                              usage=usage)).encode())
        replies = [response("", dict(prompt_tokens=10, completion_tokens=5)),
                   response("private answer", None)]
        with patch("urllib.request.OpenerDirector.open", side_effect=replies) as send:
            self.assertEqual(batch.run(self.folder), 0)
            self.assertEqual(batch.run(self.folder), 0)
            self.assertEqual(send.call_count, 2)
        path = self.folder / "usage.jsonl"
        self.assertNotIn("private", path.read_text())
        a, b = summarize(path)
        self.assertEqual((a["failures"], a["priced_usd"]), (1, "0.00004"))
        self.assertEqual((b["incomplete_usage"], b["priced_usd"]), (1, None))

    def test_timeout_unknown_spend(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=TimeoutError()):
            self.assertEqual(batch.run(self.folder), 2)
        groups = summarize(self.folder / "usage.jsonl")
        self.assertEqual(sum(r["unpriced"] for r in groups), 2)
        self.assertEqual(sum(r["failures"] for r in groups), 2)
