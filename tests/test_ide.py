import asyncio
import http.client
import importlib.util
import json
import os
import sys
import subprocess
import time
import tempfile
import threading
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from ide_chat import MAX_BODY
from ide_server import LocalServer, credential

REQUEST = {"model": "auto", "messages": [{"role": "user", "content": "Extract JSON data"}]}
TOOL = {"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}


class LocalWorker(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        item = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, item, self.headers.get("Authorization")))
        model = item["model"]
        if model in self.server.down:
            self.connection.close()
            return
        msg = dict(role="assistant", content="**ok**")
        if item.get("tools"):
            msg["tool_calls"] = [{"type": "function", "id": "test-call",
                                  "function": dict(name=self.server.tool, arguments="{}")}]
            msg["content"] = None
        if model in self.server.empty:
            msg = {"content": " "}
        data = {"choices": [{"message": msg}], "usage": {"prompt_tokens": 2, "completion_tokens": 3}}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


class EditorTests(unittest.TestCase):
    def start(self, server):
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.02), daemon=True).start()
        return server

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.worker = self.start(ThreadingHTTPServer(("127.0.0.1", 0), LocalWorker))
        self.worker.calls, self.worker.down, self.worker.empty, self.worker.tool = [], set(), set(), "lookup"
        url = f"http://127.0.0.1:{self.worker.server_port}/v1/chat/completions"
        self.env = dict(WORKERS="gpu,npu", GPU_API_URL=url, NPU_API_URL=url,
                        GPU_MODEL="big", NPU_MODEL="small", NPU_API_KEY="", GPU_API_KEY="",
                        GPU_BACKEND="direct", NPU_BACKEND="direct", POOL_COOLDOWN_SECONDS="0",
                        POOL_STATE_DIR=str(self.folder / "state"), IDE_STATE_DIR=str(self.folder))
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.service = self.start(LocalServer(0, self.folder))

    def request(self, item=REQUEST, path="/v1/chat/completions", authorized=True, method="POST"):
        with closing(http.client.HTTPConnection("127.0.0.1", self.service.server_port, timeout=5)) as conn:
            headers = {"Content-Type": "application/json"}
            if authorized:
                headers["Authorization"] = "Bearer " + self.service.key
            conn.request(method, path, json.dumps(item), headers)
            reply = conn.getresponse()
            return reply.status, reply.read(), reply.headers

    def test_auth_and_no_local_secret_forwarded(self):
        self.assertEqual(self.request(authorized=False)[0], 401)
        self.assertEqual(self.request(path="/v1/unknown")[0], 404)
        self.assertFalse(self.worker.calls)
        status, data, _ = self.request(path="/v1/models", method="GET")
        self.assertEqual(status, 200)
        self.assertEqual([x["id"] for x in json.loads(data)["data"]], ["auto", "gpu", "npu"])
        self.assertEqual(credential(self.folder), self.service.key)
        (self.folder / "key").chmod(0o644)
        with self.assertRaises(ValueError):
            credential(self.folder)

    def test_history_and_failover_without_content_logs(self):
        self.worker.down.add("small")
        history = [dict(role="system", content="private system prompt"), *REQUEST["messages"]]
        item = dict(REQUEST, messages=history, max_completion_tokens=42, temperature=0,
                    api_base="https://example.invalid", api_key="ignored")
        status, data, headers = self.request(item)
        self.assertEqual(status, 200)
        self.assertEqual(headers["X-Local-Worker"], "gpu")
        self.assertEqual(json.loads(data)["choices"][0]["message"]["content"], "**ok**")
        self.assertEqual([c[1]["model"] for c in self.worker.calls], ["small", "big"])
        for path, body, auth in self.worker.calls:
            self.assertIsNone(auth)
            self.assertEqual(path, "/v1/chat/completions")
            self.assertEqual(body["messages"], history)
            self.assertEqual(body["max_tokens"], 42)
            self.assertEqual(body["temperature"], 0)
            self.assertNotIn("api_base", body)
            self.assertNotIn("api_key", body)
        log = (self.folder / "usage.jsonl").read_text()
        self.assertNotIn("private", log)
        self.assertNotIn("**ok**", log)
        self.assertNotIn(self.service.key, log)

    def test_stream_and_tool_round_trip(self):
        item = dict(REQUEST, stream=True, tools=[TOOL], tool_choice="required",
                    stream_options={"include_usage": True})
        status, data, headers = self.request(item)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/event-stream")
        lines = data.decode().strip().split("\n\n")
        self.assertEqual(lines[-1], "data: [DONE]")
        events = [json.loads(line.removeprefix("data: ")) for line in lines[:-1]]
        self.assertEqual(events[-1]["usage"]["total_tokens"], 5)
        self.assertEqual(events[-2]["choices"][0]["finish_reason"], "tool_calls")
        call = events[1]["choices"][0]["delta"]["tool_calls"][0]
        self.assertEqual(call["function"]["name"], "lookup")
        history = [*REQUEST["messages"], dict(role="assistant", content=None, tool_calls=[call]),
                   dict(role="tool", tool_call_id=call["id"], content="result")]
        self.assertEqual(self.request(dict(REQUEST, messages=history))[0], 200)
        self.assertEqual(self.worker.calls[-1][1]["messages"][-1], history[-1])

    def test_unknown_tool_empty_and_invalid_input(self):
        self.worker.tool = "unexpected"
        self.assertEqual(self.request(dict(REQUEST, tools=[TOOL]))[0], 503)
        self.worker.empty.update(("small", "big"))
        self.assertEqual(self.request()[0], 503)
        self.worker.calls.clear()
        for bad in [{"model": "remote"}, {"max_tokens": 0}, {"n": 2},
                    {"messages": []}, {"messages": [{"role": "user", "content": [{"type": "image_url"}]}]},
                    {"tools": ["unknown"]}, {"stream": "yes"}]:
            self.assertEqual(self.request(dict(REQUEST, **bad))[0], 400)
        # Send just the headers. The server may reject and close the socket
        # before a client has finished uploading an oversized request body.
        with closing(http.client.HTTPConnection("127.0.0.1", self.service.server_port, timeout=5)) as conn:
            conn.request("POST", "/v1/chat/completions", headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.service.key,
                "Content-Length": str(MAX_BODY + 1),
            })
            with conn.getresponse() as reply:
                self.assertEqual(reply.status, 413)
        self.assertFalse(self.worker.calls)

    def test_remote_endpoint_rejected(self):
        with patch.dict(os.environ, GPU_API_URL="https://example.org/v1/chat/completions"):
            with self.assertRaises(ValueError):
                LocalServer(0, self.folder)

    @unittest.skipUnless(importlib.util.find_spec("openai"), "optional OpenAI client")
    def test_openai_client_stream_on_loopback(self):
        import httpx
        from openai import OpenAI
        base = f"http://127.0.0.1:{self.service.server_port}/v1"
        with httpx.Client(trust_env=False) as http:
            client = OpenAI(base_url=base, api_key=self.service.key, http_client=http, max_retries=0)
            chunks = list(client.chat.completions.create(**REQUEST, stream=True))
            self.assertEqual(chunks[-1].choices[0].finish_reason, "stop")
            self.assertEqual(chunks[1].choices[0].delta.content, "**ok**")

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK")
    def test_deterministic_goal_submission(self):
        manifest = dict(project="fixture", job_id="goal-fixture", workers=["gpu"], goal="One")
        helper = "skills/distributed-development/submit.py"
        proc = subprocess.run([sys.executable, helper], input=json.dumps(manifest), text=True,
                              capture_output=True, check=True, timeout=20)
        self.assertEqual(json.loads(proc.stdout)["job_id"], manifest["job_id"])
        report = self.folder / "goals" / "project-fixture.json"
        deadline = time.monotonic() + 10
        while not report.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertEqual(json.loads(report.read_text())[0]["completed"], 1)
        self.assertEqual(len(self.worker.calls), 1)

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK")
    def test_mcp_sdk_stdio(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def exercise():
            params = StdioServerParameters(command=sys.executable, args=["ide_mcp.py"], env=self.env)
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    names = {t.name for t in (await session.list_tools()).tools}
                    self.assertEqual(names, {"orchestrate_goal", "local_status", "local_infer", "fleet_infer",
                                             "colab_infer", "hybrid_infer", "job_status", "job_stop"})
                    reply = await session.call_tool("local_infer", {"prompts": ["Write code", "Extract JSON"]})
                    self.assertFalse(reply.isError)
                    payload = reply.structuredContent
                    self.assertEqual(payload["pending"], [])
                    self.assertEqual({r["worker"] for r in payload["results"].values()}, {"gpu", "npu"})
                    self.assertEqual(payload["metrics"]["input_tokens"], 4)
                    self.assertEqual(payload["metrics"]["output_tokens"], 6)
                    self.assertEqual(payload["metrics"]["models_used"], ["big", "small"])
                    for item in payload["results"].values():
                        self.assertIsNotNone(item["seconds"])
                        self.assertEqual((item["input_tokens"], item["output_tokens"]), (2, 3))

                    fleet_reply = await session.call_tool("fleet_infer", {"prompts": ["Extract JSON"]})
                    self.assertFalse(fleet_reply.isError)
                    self.assertEqual(fleet_reply.structuredContent["pending"], [])

                    for forbidden in ("cloud", "codex", "gemini"):
                        bad_fleet = await session.call_tool("fleet_infer",
                                                            {"prompts": ["a"], "worker": forbidden})
                        self.assertTrue(bad_fleet.isError)

                    bad = await session.call_tool("local_infer", {"prompts": ["a"], "worker": "cloud"})
                    self.assertTrue(bad.isError)

                    prep = await session.call_tool("hybrid_infer", {
                        "tasks": [{"id": "loc1", "prompt": "local task"},
                                  {"id": "c1", "prompt": "colab task"}],
                        "colab_ids": ["c1"],
                        "job_id": "mcp-prep-1",
                        "submit": False,
                    })
                    self.assertFalse(prep.isError)
                    self.assertFalse(prep.structuredContent["submitted"])
                    self.assertEqual(prep.structuredContent["partitions"]["local"], ["loc1"])

                    listed = await session.call_tool("job_status", {})
                    self.assertFalse(listed.isError)
                    self.assertFalse(listed.structuredContent["colab_warm"]["active"])
                    self.assertEqual([j["job_id"] for j in listed.structuredContent["jobs"]], ["mcp-prep-1"])

                    traversal = await session.call_tool("job_status", {"job_id": "../escape"})
                    self.assertTrue(traversal.isError)
        asyncio.run(asyncio.wait_for(exercise(), 15))

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK")
    def test_mcp_warm_colab_session_and_12h_watchdog(self):
        import colab_session
        from quota_ledger import Ledger
        from tests.test_cloud import FakeCLI

        fake = FakeCLI()
        fake.units = 20
        fake.payload = {"0": {"worker": "gpu_0", "answer": "warm-answer-1"}}
        warm_dir = self.folder / "colab_warm"
        ledger = Ledger(self.folder / "warm_ledger.sqlite3")

        # 1st call: cold start -> sync wait warm-up (1 colab new + bootstrap + infer)
        first = colab_session.colab_warm_infer(
            warm_dir, ["First prompt"], call=fake, ledger=ledger, spawn_watchdog=False
        )
        self.assertFalse(first["warm_reused"])
        self.assertEqual(first["idle_timeout_seconds"], 43200)
        self.assertEqual(first["results"]["0"]["answer"], "warm-answer-1")
        self.assertEqual(sum(args[:2] == ("colab", "new") for args in fake.calls), 1)
        self.assertEqual(len(fake.sessions), 1)

        # 2nd call: reuses the ALREADY WARM session (still only 1 colab new!)
        fake.payload = {"0": {"worker": "gpu_0", "answer": "warm-answer-2"}}
        second = colab_session.colab_warm_infer(
            warm_dir, ["Second prompt"], call=fake, ledger=ledger, spawn_watchdog=False
        )
        self.assertTrue(second["warm_reused"])
        self.assertEqual(second["session_id"], first["session_id"])
        self.assertEqual(second["results"]["0"]["answer"], "warm-answer-2")
        self.assertEqual(sum(args[:2] == ("colab", "new") for args in fake.calls), 1)

        # Simulate 12-hour inactivity expiration -> watchdog releases Colab VM and ledger
        state = colab_session.read_session(warm_dir)
        state["expires_at"] = 0
        colab_session._write_session(warm_dir, state)
        with patch("colab_session.cli", fake), patch("colab_session.Ledger", return_value=ledger):
            self.assertEqual(colab_session.run_watchdog(warm_dir, poll_seconds=0.05), 0)
        self.assertFalse(fake.sessions)
        self.assertEqual(colab_session.read_session(warm_dir)["phase"], "expired_idle")
        self.assertEqual(colab_session.read_session(warm_dir)["cleanup"], "released")
        self.assertFalse(any(row["active"] for row in ledger.entries()))

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK")
    def test_mcp_fleet_and_hybrid_stop_recovery(self):
        import cloud
        from fleet import CODEX, GROQ_CODE, GPU
        import ide_mcp
        from quota_ledger import Ledger
        from resilient_pool import Endpoint
        from tests.test_cloud import FakeCLI

        url = f"http://127.0.0.1:{self.worker.server_port}/v1/chat/completions"
        models = {GPU: {"cost_class": "local"}, GROQ_CODE: {"cost_class": "free"},
                  CODEX: {"cost_class": "reserved"}}
        fake_pool = {"groq": Endpoint(url, "big", "", 5), "gpu": Endpoint(url, "big", "", 5)}
        with patch("fleet.catalog", return_value=models), patch(
                "fleet.quota_summary", return_value={"providers": {}}), patch(
                "fleet.pool", return_value=fake_pool):
            out = ide_mcp.fleet_infer(["Write Python function"], max_tokens=64, worker="groq")
        self.assertEqual(out["pending"], [])
        self.assertEqual(out["results"]["0"]["worker"], "groq")
        self.assertEqual(out["metrics"]["input_tokens"], 2)

        # Default hybrid_infer runs immediately in sync-wait mode (submit=True, wait=True)
        sync_cli = FakeCLI()
        sync_cli.payload = {"c_sync": {"worker": "gpu_0", "answer": "colab-sync-ok"}}
        sync_ledger = Ledger(self.folder / "sync_ledger.sqlite3")
        orig_run = ide_mcp.hybrid.run
        with patch("ide_mcp.hybrid.run",
                   side_effect=lambda f, **kw: orig_run(f, calls={"colab": sync_cli},
                                                        ledger=sync_ledger, **kw)):
            direct = ide_mcp.hybrid_infer(
                tasks=[{"id": "l_sync", "prompt": "local"}, {"id": "c_sync", "prompt": "colab"}],
                colab_ids=["c_sync"],
                use_fleet=False,
                profile="smoke",
                seconds=240,
                max_units=0.25,
                job_id="hyb-direct-sync",
            )
        self.assertTrue(direct["submitted"])
        self.assertTrue(direct["waited"])
        self.assertEqual(direct["phase"], "complete")
        self.assertEqual(direct["results"]["c_sync"]["answer"], "colab-sync-ok")

        prepared = ide_mcp.hybrid_infer(
            tasks=[
                {"id": "loc", "prompt": "local work", "max_tokens": 32},
                {"id": "col", "prompt": "colab work", "max_tokens": 32},
                {"id": "kag", "prompt": "kaggle work", "max_tokens": 32},
            ],
            colab_ids=["col"],
            kaggle_ids=["kag"],
            owner="tester",
            profile="smoke",
            seconds=240,
            max_units=0.25,
            job_id="hyb-stop-check",
            submit=False,
        )
        self.assertEqual(prepared["phase"], "prepared")
        folder = self.folder / "jobs" / "hyb-stop-check"

        with patch("ide_mcp._spawn_supervisor", return_value=999999) as spawn:
            launched = ide_mcp.hybrid_infer(job_id="hyb-stop-check", submit=True, wait=False)
            self.assertTrue(launched["submitted"])
            self.assertFalse(launched["waited"])
            spawn.assert_called_once()

        colab_cli = FakeCLI()
        kaggle_cli = FakeCLI()
        kaggle_cli.status = "RUNNING"
        kaggle_cli.payload = {"kag": {"worker": "gpu_0", "answer": "kaggle-ok"}}
        ledger = Ledger(self.folder / "ledger.sqlite3")
        colab_job = cloud.Job(folder / "colab", call=colab_cli, ledger=ledger)
        colab_job.update(phase="running", cleanup="unconfirmed")
        colab_cli.sessions.add(colab_job.name)
        ledger.reserve(colab_job.name, "colab", 0.25, {"units": 10.0, "active": 0})

        kaggle_job = cloud.Job(folder / "kaggle", call=kaggle_cli, ledger=ledger)
        kaggle_job.submit()

        # Duplicate submit on an already-submitted job must be rejected.
        with self.assertRaises(ValueError):
            ide_mcp.hybrid_infer(job_id="hyb-stop-check", submit=True)

        orig_job = cloud.Job

        def fake_job(path, call=None, ledger=None):
            provider = Path(path).name
            return orig_job(path, call=colab_cli if provider == "colab" else kaggle_cli,
                            ledger=ledger or ledger_inst)

        ledger_inst = ledger
        with patch("ide_mcp._terminate_supervisor", return_value=True), patch(
                "cloud.Job", side_effect=fake_job):
            stopped = ide_mcp.job_stop("hyb-stop-check", recover_local=True)

        self.assertEqual(stopped["actions"]["colab"]["action"], "stopped_and_released")
        self.assertFalse(colab_cli.sessions)
        self.assertEqual(stopped["actions"]["kaggle"]["action"], "manual_cancel_required_in_kaggle_ui")
        self.assertIn("https://www.kaggle.com/code/tester/", stopped["actions"]["kaggle"]["kaggle_url"])
        # Local and released Colab tasks recover locally, while still-running Kaggle task stays pending!
        self.assertEqual(set(stopped["status"]["results"].keys()), {"loc", "col"})
        self.assertEqual(stopped["status"]["progress"]["pending"], ["kag"])
        self.assertEqual(stopped["status"]["phase"], "partial")

        # Once Kaggle reaches COMPLETE, job_status(reconcile=True) collects the final partition cleanly.
        kaggle_cli.status = "COMPLETE"
        with patch("cloud.Job", side_effect=fake_job):
            reconciled = ide_mcp.job_status("hyb-stop-check", reconcile=True, wait_seconds=5)
        self.assertEqual(reconciled["phase"], "complete")
        self.assertEqual(reconciled["progress"]["pending"], [])
        self.assertEqual(reconciled["results"]["kag"]["worker"], "kaggle/gpu_0")
