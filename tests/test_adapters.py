import io
import importlib.util
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError

from resilient_pool import Endpoint, complete, dispatch, failure_kind


class TransportTests(unittest.TestCase):
    def test_bad_request_keeps_endpoint_alive(self):
        def send(ep, prompt, limit):
            if prompt == "bad":
                with HTTPError("", 400, "", {}, io.BytesIO()) as error:
                    raise error
            return "OK"

        tasks = {s: ("gpu", s, 5) for s in ("bad", "good")}
        answers = {}
        missing = dispatch(tasks, {"gpu": "endpoint"},
                           lambda k, a, w: answers.update({k: a}), send)
        self.assertEqual(missing, ["bad"])
        self.assertEqual(answers, {"good": "OK"})

    def test_failure_classes(self):
        for status, expected in [(401, "credentials"), (403, "credentials"), (422, "invalid_request"),
                                 (429, "rate_limit"), (500, "server"), (503, "server")]:
            with HTTPError("", status, "", {}, io.BytesIO()) as error:
                self.assertEqual(failure_kind(error), expected)

    def test_direct_single_attempt(self):
        self.exercise("direct")

    @unittest.skipUnless(importlib.util.find_spec("litellm"), "optional LiteLLM environment")
    def test_litellm_single_attempt(self):
        self.exercise("litellm")

    def exercise(self, backend):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, body["model"]))
                status = 200 if len(calls) == 1 else 429
                data = dict(id="sample", object="chat.completion", created=1, model=body["model"],
                            usage=dict(prompt_tokens=5, completion_tokens=1, total_tokens=6),
                            choices=[dict(index=0, message=dict(role="assistant", content="ok"),
                                          finish_reason="stop")])
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data if status == 200 else {"error": {"message": "limited"}}).encode())

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                ep = Endpoint(f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                              "local-test", "UNUSED_LOCAL_KEY", 3, backend)
                usage = {}
                self.assertEqual(complete(ep, "probe", 12, usage=usage), "ok")
                self.assertEqual(usage["prompt_tokens"], 5)
                with self.assertRaises(Exception) as failed:
                    complete(ep, "probe", 12)
                self.assertEqual(failure_kind(failed.exception), "rate_limit")
                self.assertEqual(calls, [("/v1/chat/completions", "local-test")] * 2)
            finally:
                server.shutdown()
