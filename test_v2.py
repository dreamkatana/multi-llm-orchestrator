import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import batch
import cloud
import langgraph_pool as graph
from resilient_pool import dispatch


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(request["model"])
        if request["model"] == "broken":
            self.connection.close()
            return
        prompt = request["messages"][0]["content"]
        answer = "[]" if "JSON array" in prompt else "print('ok')"
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": answer}}]}).encode())


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        server.calls = []
        self.calls = server.calls
        url = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
        env = patch.dict(os.environ, WORKERS="gpu,npu", GPU_API_URL=url, NPU_API_URL=url,
                         GPU_MODEL="broken", NPU_MODEL="ok", GPU_API_KEY="", NPU_API_KEY="")
        env.start()
        self.addCleanup(env.stop)

    def test_graph_reassigns_dropped_connections(self):
        with patch.object(graph, "OUT_DIR", str(self.path)), patch.object(graph, "redis", None):
            state = graph.build_graph().invoke({"goal": "health"})
        self.assertIn("broken", self.calls)
        self.assertFalse(state["errors"])
        self.assertTrue((self.path / "usage.jsonl").exists())
        self.assertEqual(len(list(self.path.iterdir())), 8)

    def test_graph_cli(self):
        source = Path("langgraph_pool.py").resolve()
        with patch.object(graph, "OUT_DIR", str(self.path)), patch.object(graph, "redis", None), patch(
                "sys.argv", [str(source), "test"]):
            self.assertEqual(graph.main(), 0)
        self.assertIn("Static checks", json.loads((self.path / "state.json").read_text())["summary"])

    def test_failure_after_peer_finishes(self):
        def request(worker, prompt, limit):
            if worker == "gpu":
                time.sleep(.05)
                raise TimeoutError()
            return prompt
        results = []
        jobs = {"a": ("gpu", "A", 10), "b": ("npu", "B", 10)}
        missing = dispatch(jobs, {"gpu": "gpu", "npu": "npu"},
                           lambda key, out, role: results.append((key, role)), request)
        self.assertEqual(missing, [])
        self.assertCountEqual(results, [("a", "npu"), ("b", "npu")])

    def test_outage_and_resume(self):
        (self.path / "tasks.json").write_text(Path("tasks.example.json").read_text())
        previous = {"api": {"worker": "prior", "answer": "saved"}}
        (self.path / "results.json").write_text(json.dumps(previous))
        with patch.dict(os.environ, WORKERS="gpu"):
            self.assertEqual(batch.run(self.path), 2)
        self.assertEqual(batch.run(self.path), 0)
        self.assertEqual(batch.run(self.path), 0)
        self.assertEqual(self.calls.count("ok"), 2)
        self.assertEqual(json.loads((self.path / "results.json").read_text())["api"], previous["api"])

    def test_real_background(self):
        folder = self.path / "job"
        subprocess.run([sys.executable, "batch.py", str(folder), "--tasks",
                        "tasks.example.json", "--background"], check=True)
        for _ in range(100):
            if (folder / "results.json").exists():
                if len(json.loads((folder / "results.json").read_text())) == 3:
                    return
            time.sleep(.05)
        self.fail((folder / "worker.log").read_text())

    def test_queue_watch_with_local_http(self):
        folder = self.path / "queue"
        cli = [sys.executable, "task_queue.py", str(folder)]
        child = subprocess.Popen(cli + ["run", "--watch"])
        try:
            subprocess.run(cli + ["add", "tasks.example.json"], check=True)
            for _ in range(60):
                status = subprocess.check_output(cli + ["status"], text=True)
                if "3/3 complete" in status:
                    break
                time.sleep(.05)
            self.assertIn("3/3 complete", status)
            subprocess.run(cli + ["export"], check=True)
            results = json.loads((folder / "queue-results.json").read_text())
            self.assertEqual({v["worker"] for v in results.values()}, {"npu"})
            self.assertEqual(self.calls.count("ok"), 3)
        finally:
            child.terminate()
            self.assertEqual(child.wait(timeout=5), 0)

    def test_cloud_dry_run(self):
        with patch.object(cloud, "cli") as cli:
            cloud.launch("kaggle", self.path / "cloud", {"a": (None, "hello", 20)}, False)
            cli.assert_not_called()
        script = (self.path / "cloud/worker.py").read_text()
        compile(script, "worker.py", "exec")
        self.assertTrue(json.loads((self.path / "cloud/kernel-metadata.json").read_text())["is_private"])

    def test_colab_cleanup(self):
        active = False

        def fake(*args, **kwargs):
            nonlocal active
            if args[1] == "usage":
                return f"Current balance: 12.0 compute units\nUsage rate: 1.0/hr\nActive assignments: {int(active)}"
            if args[1] == "sessions":
                return "[colab] No active sessions found on server."
            if args[1] == "new":
                active = True
            if args[1] == "exec":
                raise RuntimeError("execution interrupted")
            if args[1] == "stop":
                active = False

        with patch.object(cloud, "cli", side_effect=fake) as client:
            with self.assertRaises(RuntimeError):
                cloud.launch("colab", self.path / "cloud", {"a": (None, "hello", 20)}, True, call=client)
            self.assertFalse(active)
            self.assertEqual(sum(call.args[1] == "stop" for call in client.call_args_list), 1)
