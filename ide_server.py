"""Authenticated loopback-only Chat Completions bridge for editors."""
import argparse
import hmac
import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore
from urllib.parse import urlparse

from filelock import FileLock

from ide_chat import Chat, MAX_BODY, NoAnswer, PRIVATE_DIR, envelope, infer
from resilient_pool import atomic, local_registry


def credential(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "key"
    with FileLock(folder / "key.lock"):
        if not path.exists():
            atomic(path, secrets.token_urlsafe(32))
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            raise ValueError("Check local key permissions (mode 600 required)")
        key = path.read_text().strip()
        if len(key) < 32 or not key.isascii():
            raise ValueError("Invalid local key file")
        return key


class Handler(BaseHTTPRequestHandler):
    server_version = "LocalInference"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, *args):
        pass

    def send(self, code, body, content_type="application/json", worker=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        if worker:
            self.send_header("X-Local-Worker", worker)
        self.end_headers()
        self.wfile.write(data)

    def error(self, code, message):
        self.send(code, {"error": {"message": message, "code": code}})

    def authenticated(self):
        token = self.headers.get("Authorization", "")
        if (len(self.headers.get_all("Authorization", [])) != 1
                or not token.isascii() or not hmac.compare_digest(token, "Bearer " + self.server.key)):
            self.error(401, "Local API key required")
            return False
        return True

    def do_GET(self):
        if not self.authenticated():
            return
        if self.path != "/v1/models":
            return self.error(404, "Unknown path")
        names = ("auto", *self.server.endpoints)
        self.send(200, dict(object="list", data=[
            dict(id=name, object="model", created=0, owned_by="local") for name in names]))

    def do_POST(self):
        if not self.authenticated():
            return
        if self.path != "/v1/chat/completions":
            return self.error(404, "Unknown path")
        if self.headers.get_content_type() != "application/json":
            return self.error(415, "Expected application/json")
        if "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1:
            return self.error(400, "A single content length is required")
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= MAX_BODY:
                return self.error(413, "Request outside local limits")
            body = self.rfile.read(size)
            if len(body) != size:
                return self.error(400, "Incomplete body")
            chat = Chat(json.loads(body), self.server.endpoints)
        except (ValueError, KeyError, TypeError, RecursionError, TimeoutError):
            return self.error(400, "Invalid or unsupported local chat request")
        if not self.server.slots.acquire(blocking=False):
            return self.error(429, "Local queue full")
        try:
            result = infer(chat, self.server.endpoints, self.server.folder)
            mime, data = envelope(chat, result)
            self.send(200, data, mime, worker=result["worker"])
        except NoAnswer:
            self.error(503, "No usable response from local workers")
        finally:
            self.server.slots.release()


class LocalServer(ThreadingHTTPServer):
    daemon_threads = False
    allow_reuse_address = True

    def __init__(self, port=8765, folder=PRIVATE_DIR):
        self.endpoints = local_registry()
        self.folder = folder
        self.key = credential(folder)
        self.slots = BoundedSemaphore(4)
        super().__init__(("127.0.0.1", port), Handler)
        if any(urlparse(e.url).port == self.server_port for e in self.endpoints.values()):
            self.server_close()
            raise ValueError("The bridge cannot target itself")

    def handle_error(self, request, client_address):
        # Do not log request content, keys or upstream exception messages.
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    os.umask(0o077)
    with LocalServer(parser.parse_args().port) as server:
        print(f"Local API on http://127.0.0.1:{server.server_port}/v1")
        print("Private key file:", server.folder / "key", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
