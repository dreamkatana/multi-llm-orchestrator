"""One in-flight request per endpoint. Only the scheduler writes checkpoints."""
import json
import os
import time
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


def registry(workers=None):
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name(".env"))
    defaults = {
        "gpu": ("http://127.0.0.1:8088/v1/chat/completions", "qwen3.5-9b"),
        "npu": ("http://127.0.0.1:13305/api/v1/chat/completions", "qwen3.5-4b-FLM"),
        "colab": ("", "qwen3:14b"),
    }
    endpoints = {}
    for name in (workers or os.getenv("WORKERS", "colab,gpu,npu")).split(","):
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
        if not model or not parsed.hostname or parsed.scheme not in ("http", "https"):
            raise ValueError(f"Check {prefix}_API_URL and {prefix}_MODEL")
        if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("Use HTTPS for remote endpoints")
        endpoints[name] = Endpoint(url, model, prefix + "_API_KEY",
                                   float(os.getenv(prefix + "_TIMEOUT", "90")))
    if not endpoints:
        raise ValueError("No workers configured")
    return endpoints


def complete(endpoint, prompt, limit, *, usage=None, opener=None):
    headers = {"Content-Type": "application/json"}
    token = os.getenv(endpoint.key_env)
    if token:
        headers["Authorization"] = "Bearer " + token
    body = dict(model=endpoint.model, max_tokens=limit, temperature=0.1, stream=False,
                messages=[{"role": "user", "content": prompt}])
    req = urllib.request.Request(endpoint.url, json.dumps(body).encode(), headers)
    with (opener or urllib.request.urlopen)(req, timeout=endpoint.timeout) as response:
        data = json.load(response)
    if usage is not None and isinstance(data.get("usage"), dict):
        usage.update(data["usage"])
    answer = data["choices"][0]["message"]["content"]
    answer = answer.split("</think>")[-1].strip()
    if answer.startswith("```"):
        lines = answer.splitlines()[1:]
        answer = "\n".join(lines[:-1] if lines and lines[-1].startswith("```") else lines).strip()
    if not answer:
        raise ValueError("Empty completion")
    return answer


def atomic(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + uuid4().hex)
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def dispatch(tasks, endpoints, save, request=complete, *, refill=None):
    """tasks maps id to (preferred worker, prompt, token limit). Returns unresolved IDs."""
    pending = dict(tasks)
    busy = {}
    offline = set()
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=len(endpoints)) as executor:
        while pending or busy or refill is not None:
            idle = [r for r in endpoints if r not in offline and r not in busy.values()]
            if refill is not None and idle:
                # The durable source retains unacknowledged tasks until save commits.
                pending = refill([f.task_id for f in busy], len(idle))
            # Reserve preferred work first, then steal any unclaimed task.
            for steal in (False, True):
                for role in idle.copy():
                    key = next((k for k, t in pending.items() if steal or t[0] == role), None)
                    if key is None:
                        continue
                    _, prompt, limit = pending.pop(key)
                    future = executor.submit(request, endpoints[role], prompt, limit)
                    busy[future] = role
                    future.task_id = key
                    idle.remove(role)
            if not busy:
                if refill is not None and not idle:
                    return list(refill([], len(endpoints)))
                break
            for future in wait(busy, timeout=1 if refill and idle else None, return_when=FIRST_COMPLETED).done:
                role = busy.pop(future)
                key = future.task_id
                try:
                    output = future.result()
                except Exception as exc:
                    offline.add(role)
                    if refill is None:
                        pending[key] = tasks[key]
                    print(f"{role} offline ({type(exc).__name__}), requeue {key}", flush=True)
                else:
                    save(key, output, role)
                    print(f"{key} done via {role} at {time.monotonic()-started:.1f}s", flush=True)
    return list(pending)
