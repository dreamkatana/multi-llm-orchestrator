import asyncio
import http.client
import importlib.util
import json
import os
import sys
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
    def test_mcp_sdk_stdio(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def exercise():
            params = StdioServerParameters(command=sys.executable, args=["ide_mcp.py"], env=self.env)
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    names = {t.name for t in (await session.list_tools()).tools}
                    self.assertEqual(names, {"local_status", "local_infer"})
                    reply = await session.call_tool("local_infer", {"prompts": ["Write code", "Extract JSON"]})
                    self.assertFalse(reply.isError)
                    self.assertEqual(reply.structuredContent["pending"], [])
                    self.assertEqual({r["worker"] for r in reply.structuredContent["results"].values()},
                                     {"gpu", "npu"})
                    bad = await session.call_tool("local_infer", {"prompts": ["a"], "worker": "cloud"})
                    self.assertTrue(bad.isError)
        asyncio.run(asyncio.wait_for(exercise(), 12))
