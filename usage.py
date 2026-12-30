"""Private per-attempt accounting for the local coordinator."""
import argparse
import json
import os
import sys
import threading
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from capacity import admission
from resilient_pool import complete, dispatch, failure_kind


def rate(role, direction):
    key = f"{role.upper()}_{direction}_USD_PER_MILLION"
    try:
        value = Decimal(os.environ[key])
        if value.is_finite() and 0 <= value <= 1_000_000:
            return value
    except (KeyError, InvalidOperation):
        pass
    return None


def token_count(value):
    return value if type(value) is int and value >= 0 else None


def metered_dispatch(tasks, endpoints, save, folder, *, refill=None, opener=None, messages=None,
                     interactive=False, verbose=True, chat=None, cancel=None, eligible=None,
                     stats=None):
    """Record each HTTP attempt, including failed attempts before reassignment."""
    roles = {id(endpoint): name for name, endpoint in endpoints.items()}
    lock = threading.Lock()
    path = Path(folder) / "usage.jsonl"
    latest = {}

    def record(key, answer, role):
        with lock:
            if role in latest:
                stats[key] = latest[role]
        save(key, answer, role)

    def request(endpoint, prompt, limit):
        with admission(endpoint, interactive=interactive):
            return attempt(endpoint, prompt, limit)

    def attempt(endpoint, prompt, limit):
        role = roles[id(endpoint)]
        usage = {}
        started = time.monotonic()
        success = False
        failure = None
        try:
            answer = complete(endpoint, prompt, limit, usage=usage, opener=opener,
                              messages=messages, chat=chat)
            success = True
            return answer
        except Exception as exc:
            failure = failure_kind(exc)
            raise
        finally:
            elapsed = time.monotonic() - started
            counts = [token_count(usage.get(k)) for k in ("prompt_tokens", "completion_tokens")]
            prices = [rate(role, k) for k in ("INPUT", "OUTPUT")]
            cost = None
            if None not in counts + prices:
                cost = str(sum(n * p for n, p in zip(counts, prices)) / Decimal(1_000_000))
            event = dict(worker=role, model=endpoint.model, success=success,
                         backend=endpoint.backend, failure=failure,
                         seconds=round(elapsed, 6), input_tokens=counts[0],
                         output_tokens=counts[1], estimated_usd=cost)
            with lock:
                if success and stats is not None:
                    latest[role] = dict(worker=role, model=endpoint.model,
                                        seconds=event["seconds"],
                                        input_tokens=counts[0], output_tokens=counts[1])
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("a", encoding="utf-8") as stream:
                        stream.write(json.dumps(event) + "\n")
                except OSError:
                    # A logging failure must never trigger a second inference.
                    print("Warning: usage record unavailable", file=sys.stderr)

    return dispatch(tasks, endpoints, record if stats is not None else save, request,
                    refill=refill, verbose=verbose, cancel=cancel, eligible=eligible)


def summarize(path):
    groups = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            e = json.loads(line)
            key = e["worker"], e["model"]
            g = groups.setdefault(key, dict(worker=key[0], model=key[1], attempts=0,
                failures=0, input_tokens=0, output_tokens=0, incomplete_usage=0,
                unpriced=0, priced_usd=Decimal(0), request_seconds=0.0))
            g["attempts"] += 1
            g["failures"] += int(not e["success"])
            g["request_seconds"] += e["seconds"]
            g["incomplete_usage"] += int(None in (e["input_tokens"], e["output_tokens"]))
            for name in ("input_tokens", "output_tokens"):
                g[name] += e[name] or 0
            if e["estimated_usd"] is None:
                g["unpriced"] += 1
            else:
                g["priced_usd"] += Decimal(e["estimated_usd"])
    for g in groups.values():
        g["priced_usd"] = str(g["priced_usd"]) if g["unpriced"] < g["attempts"] else None
        g["request_seconds"] = round(g["request_seconds"], 6)
    return list(groups.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(summarize(parser.parse_args().folder / "usage.jsonl"), indent=2))
