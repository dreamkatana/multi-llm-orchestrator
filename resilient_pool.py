"""One in-flight request per endpoint. Only the scheduler writes checkpoints."""
import json
import math
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4



@dataclass(frozen=True)
class Endpoint:
    url: str
    model: str
    key_env: str
    timeout: float
    backend: str = "direct"


def registry(workers=None):
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name(".env"))
    defaults = {
        "gpu": ("http://127.0.0.1:8088/v1/chat/completions", "qwen3.5-9b"),
        "npu": ("http://127.0.0.1:13305/api/v1/chat/completions", "qwen3.5-4b-FLM"),
        "colab": ("", "qwen3:14b"),
    }
    endpoints = {}
    for name in (workers or os.getenv("WORKERS", "gpu,npu")).split(","):
        name = name.strip().lower()
        if not name or not name.replace("_", "").isalnum() or name in endpoints:
            raise ValueError("Invalid or duplicate WORKERS entry")
        prefix = name.upper()
        url, model = defaults.get(name, ("", ""))
        url = os.getenv(prefix + "_API_URL", url)
        if name == "colab" and (not url or "your-colab-tunnel." in url):
            continue
        model = os.getenv(prefix + "_MODEL", model)
        parsed = urlparse(url)
        if (not model or not parsed.hostname or parsed.scheme not in ("http", "https")
                or parsed.username is not None or parsed.password is not None or parsed.fragment):
            raise ValueError(f"Check {prefix}_API_URL and {prefix}_MODEL")
        if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("Use HTTPS for remote endpoints")
        timeout = float(os.getenv(prefix + "_TIMEOUT", "90"))
        backend = os.getenv(prefix + "_BACKEND", "direct")
        if not math.isfinite(timeout) or timeout <= 0 or backend not in ("direct", "litellm"):
            raise ValueError(f"Check {prefix}_TIMEOUT and {prefix}_BACKEND")
        endpoints[name] = Endpoint(url, model, prefix + "_API_KEY", timeout, backend)
    if not endpoints:
        raise ValueError("No workers configured")
    return endpoints


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def private_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def local_registry(workers=None):
    endpoints = registry(workers)
    for role, ep in endpoints.items():
        if role not in ("gpu", "npu") or urlparse(ep.url).hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("Select only local GPU/NPU endpoints")
    return endpoints


def failure_kind(exc):
    """Classify without recording response bodies or provider messages."""
    if isinstance(exc, CapacityError):
        return exc.args[0]
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status in (400, 413, 422):
        return "invalid_request"
    if status in (401, 403):
        return "credentials"
    if status == 429:
        return "rate_limit"
    if status == 408 or isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
        return "timeout"
    if isinstance(status, int) and status >= 500:
        return "server"
    if isinstance(exc, EmptyCompletion):
        return "empty"
    return "unavailable"


class EmptyCompletion(ValueError):
    pass


class CapacityError(RuntimeError):
    """Local admission was deferred before an HTTP request was made."""


def complete(endpoint, prompt, limit, *, usage=None, opener=None, messages=None, chat=None):
    headers = {"Content-Type": "application/json"}
    token = os.getenv(endpoint.key_env)
    if token:
        headers["Authorization"] = "Bearer " + token
    body = dict(model=endpoint.model, max_tokens=limit, temperature=0.1, stream=False,
                messages=messages or [{"role": "user", "content": prompt}])
    if chat is not None:
        body.update(chat.options)
    if endpoint.backend == "litellm":
        from lite_adapter import chat as lite_chat
        data = lite_chat(endpoint, body, token)
    else:
        req = urllib.request.Request(endpoint.url, json.dumps(body).encode(), headers)
        try:
            with (opener or private_opener().open)(req, timeout=endpoint.timeout) as response:
                data = json.load(response)
        except urllib.error.HTTPError as error:
            error.close()
            raise
    if usage is not None and isinstance(data.get("usage"), dict):
        usage.update(data["usage"])
    if chat is not None:
        return chat.parse(data)
    answer = data["choices"][0]["message"]["content"] or ""
    if messages is not None:
        if not answer.strip():
            raise EmptyCompletion("Empty completion")
        return answer
    return normalize(answer)


def normalize(answer):
    answer = answer.split("</think>")[-1].strip()
    if answer.startswith("```"):
        lines = answer.splitlines()[1:]
        answer = "\n".join(lines[:-1] if lines and lines[-1].startswith("```") else lines).strip()
    if not answer:
        raise EmptyCompletion("Empty completion")
    return answer


def atomic(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + uuid4().hex)
    try:
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def dispatch(tasks, endpoints, save, request=complete, *, refill=None, verbose=True, cancel=None,
             eligible=None):
    """tasks maps id to (preferred worker, prompt, token limit). Returns unresolved IDs."""
    pending = dict(tasks)
    busy = {}
    offline = set()
    rejected = {}
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=len(endpoints)) as executor:
        while pending or busy or refill is not None:
            stopping = cancel is not None and cancel.is_set()
            idle = [] if stopping else [r for r in endpoints if r not in offline and r not in busy.values()]
            if refill is not None and idle:
                # The durable source retains unacknowledged tasks until save commits.
                pending = refill([f.task_id for f in busy] + list(rejected), len(idle))
            # Reserve preferred work first, then steal any unclaimed task.
            for steal in (False, True):
                for role in idle.copy():
                    key = next((k for k, t in pending.items()
                                if (steal or t[0] == role) and (eligible is None or eligible(k, role))), None)
                    if key is None:
                        continue
                    _, prompt, limit = pending.pop(key)
                    future = executor.submit(request, endpoints[role], prompt, limit)
                    busy[future] = role
                    future.task_id = key
                    idle.remove(role)
            if not busy:
                if refill is not None and not idle:
                    return list(rejected) + list(refill(list(rejected), len(endpoints)))
                break
            for future in wait(busy, timeout=1 if refill and idle else None, return_when=FIRST_COMPLETED).done:
                role = busy.pop(future)
                key = future.task_id
                try:
                    output = future.result()
                except Exception as exc:
                    kind = failure_kind(exc)
                    if kind == "invalid_request":
                        rejected[key] = kind
                        if verbose:
                            print(f"{key} rejected by {role} ({kind})", flush=True)
                    else:
                        offline.add(role)
                        if refill is None:
                            pending[key] = tasks[key]
                        if verbose:
                            print(f"{role} offline ({kind}), requeue {key}", flush=True)
                else:
                    save(key, output, role)
                    if verbose:
                        print(f"{key} done via {role} at {time.monotonic()-started:.1f}s", flush=True)
    return list(rejected) + list(pending)
