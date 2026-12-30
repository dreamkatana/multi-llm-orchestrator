import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from functional import check


SERVER = """
import http.server, json, os, socket, subprocess, sys
assert not any(os.path.exists(p) for p in ("/home","/etc","/proc","/root"))
assert "OUTSIDE_ENVIRONMENT" not in os.environ
assert [name for _, name in socket.if_nameindex()] == ["lo"]
try:
    subprocess.run([sys.executable, "-V"])
except OSError:
    pass
else:
    raise RuntimeError("Unexpected extra process")

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/api/health" else 404)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"status":"ok","free_ram_gb":1.5}).encode())
http.server.HTTPServer(("127.0.0.1",5055),Handler).serve_forever()
"""


class FunctionalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "backend.py"
        self.file.write_text(SERVER)

    def test_isolated_http(self):
        with patch.dict("os.environ", OUTSIDE_ENVIRONMENT="test"):
            status = check(self.file)
        if status == "isolation_unavailable":
            self.skipTest("Bubblewrap or unprivileged user namespaces unavailable")
        self.assertEqual(status, "passed")
        self.file.write_text(SERVER.replace("1.5", "True"))
        self.assertEqual(check(self.file), "invalid_response")
        self.file.write_text("pass")
        self.assertEqual(check(self.file), "server_exited")

    def test_no_host_execution_when_isolation_unavailable(self):
        with patch("functional.sys.platform", "unsupported"), patch("functional.subprocess.run") as run:
            self.assertEqual(check(self.file), "isolation_unavailable")
            run.assert_not_called()
