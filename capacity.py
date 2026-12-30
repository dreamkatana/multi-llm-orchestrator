"""Admission controls shared by local coordinators using the same state directory."""
import hashlib
import json
import math
import os
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

from filelock import FileLock, Timeout

from resilient_pool import CapacityError, atomic, failure_kind

ROOT = Path(__file__).parent / ".runs" / "runtime"


def policy(key, default, limit):
    value = float(os.getenv(key, str(default)))
    if not math.isfinite(value) or not 0 <= value <= limit:
        raise ValueError(f"Check {key}")
    return value


def identity(endpoint):
    url = urlparse(endpoint.url)
    host = url.hostname
    if host in ("127.0.0.1", "::1", "localhost"):
        host = "loopback"
    port = url.port or (443 if url.scheme == "https" else 80)
    target = f"{host}:{port}"
    gateway = int(os.getenv("GATEWAY_PORT", "20128"))
    if host == "loopback" and port == gateway and "/" in getattr(endpoint, "model", ""):
        target += ":" + endpoint.model.split("/", 1)[0]
    return hashlib.sha256(target.encode()).hexdigest()[:20]


def root():
    folder = Path(os.getenv("POOL_STATE_DIR") or ROOT)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def read_health(path):
    try:
        record = json.loads(path.read_text())
        if isinstance(record, dict) and type(record.get("retry_at")) in (int, float):
            return record
    except (OSError, ValueError):
        pass
    return {"retry_at": 0}


@contextmanager
def admission(endpoint, *, interactive=False):
    """One HTTP request per origin. Interactive waiters get the next available slot."""
    url = urlparse(endpoint.url)
    if url.hostname not in ("127.0.0.1", "::1", "localhost"):
        yield
        return
    folder = root()
    key = identity(endpoint)
    turn = FileLock(folder / (key + ".turn"))
    active = FileLock(folder / (key + ".lock"))
    path = folder / (key + ".json")
    wait = policy("POOL_WAIT_SECONDS", 30, 600)
    cooldown = policy("POOL_COOLDOWN_SECONDS", 0, 3600)
    deadline = time.monotonic() + wait
    try:
        while True:
            # Interactive callers hold the turnstile while waiting. Queued work yields.
            with turn.acquire(timeout=max(0, deadline - time.monotonic())):
                try:
                    active.acquire(timeout=max(0, deadline - time.monotonic()) if interactive else 0)
                    break
                except Timeout:
                    if time.monotonic() >= deadline:
                        raise
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))
    except Timeout:
        raise CapacityError("busy") from None

    try:
        if cooldown and read_health(path)["retry_at"] > time.time():
            raise CapacityError("cooldown")
        kind = None
        try:
            yield
        except Exception as exc:
            kind = failure_kind(exc)
            raise
        finally:
            delay = cooldown if kind and kind != "invalid_request" else 0
            now = time.time()
            try:
                atomic(path, json.dumps(dict(last_failure=kind, updated=now, retry_at=now + delay)))
            except OSError:
                # A health log write cannot invalidate a successful inference.
                pass
    finally:
        active.release()


def read_number(path):
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def snapshot(proc=Path("/proc"), sysfs=Path("/sys")):
    """Linux readings in MiB. Treat missing sensors as unknown, never as zero."""
    stats = {}
    try:
        rows = (proc / "meminfo").read_text().splitlines()
        values = {row.split(":")[0]: int(row.split()[1]) for row in rows}
        stats["available_mib"] = values["MemAvailable"] // 1024
        stats["swap_used_mib"] = (values["SwapTotal"] - values["SwapFree"]) // 1024
    except (OSError, KeyError, IndexError, ValueError):
        pass
    try:
        some = (proc / "pressure/memory").read_text().splitlines()[0]
        stats["pressure_avg10"] = float(some.split("avg10=")[1].split()[0])
    except (OSError, IndexError, ValueError):
        pass
    for stat in sysfs.glob("block/zram*/mm_stat"):
        try:
            data, compressed, memory = map(int, stat.read_text().split()[:3])
            stats[stat.parent.name] = dict(data_mib=data // 2**20, compressed_mib=compressed // 2**20,
                                           memory_mib=memory // 2**20)
        except (OSError, ValueError):
            pass
    for device in sysfs.glob("class/drm/card[0-9]*/device"):
        if "-" in device.parent.name:
            continue
        mem = {}
        for name in ("vram_used", "vram_total", "gtt_used", "gtt_total"):
            value = read_number(device / ("mem_info_" + name))
            if value is not None:
                mem[name + "_mib"] = value // 2**20
        if mem:
            stats[device.parent.name] = mem
    return stats


def under_pressure():
    readings = snapshot()
    minimum = policy("POOL_MIN_AVAILABLE_MIB", 1536, 2**31)
    maximum = policy("POOL_MAX_PRESSURE", 5, 100)
    return (("available_mib" in readings and readings["available_mib"] < minimum)
            or ("pressure_avg10" in readings and readings["pressure_avg10"] > maximum))


if __name__ == "__main__":
    from resilient_pool import local_registry

    state = {role: read_health(root() / (identity(ep) + ".json"))
             for role, ep in local_registry().items()}
    print(json.dumps(dict(system=snapshot(), workers=state, defer_background=under_pressure()), indent=2))
