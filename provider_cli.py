"""Small, injectable adapters to the official Colab and Kaggle CLIs."""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


class ProviderError(RuntimeError):
    """Only operator-safe messages should cross the CLI boundary."""


class AcceleratorRefused(ProviderError):
    """CLI explicitly reports a rejected accelerator before allocation."""


def cli(*args, timeout=30):
    if args[0] not in ("kaggle", "colab") or timeout <= 0:
        raise ProviderError("Invalid provider or expired deadline")
    sibling = Path(sys.executable).with_name(args[0])
    user_local = Path.home() / ".local" / "bin" / args[0]
    default = (str(sibling) if sibling.is_file() else
               args[0] if shutil.which(args[0]) else
               str(user_local) if user_local.is_file() else args[0])
    command = [os.getenv(args[0].upper() + "_CLI", default), *args[1:]]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, env=dict(os.environ, BROWSER="/bin/false"))
    except subprocess.TimeoutExpired:
        raise ProviderError(f"{args[0]} {args[1]}: timed out after {timeout:g}s") from None
    except (OSError, UnicodeError):
        raise ProviderError(f"{args[0]} CLI unavailable") from None
    if proc.returncode:
        # CLI failures can include credentials, VM URLs or private output.
        details = (proc.stderr + proc.stdout).lower()
        if args[:2] == ("colab", "new") and "backend rejected accelerator" in details:
            raise AcceleratorRefused("Colab rejected the requested accelerator")
        reason = "command failed"
        for pattern, label in [
            ("login|authenticate|credentials|oauth|401", "authentication required"),
            ("403|permission denied", "access denied"),
            ("429|rate limit", "rate limited"), ("not found|404", "not found"),
            ("quota|balance", "quota unavailable"), ("capacity|unavailable|503", "capacity unavailable"),
        ]:
            if re.search(pattern, details):
                reason = label
                break
        raise ProviderError(f"{args[0]} {args[1]}: {reason}")
    return proc.stdout


def amount(text, prefix="", suffix=""):
    match = re.fullmatch(re.escape(prefix) + r"(\d+(?:\.\d+)?)" + re.escape(suffix), str(text))
    if not match or not math.isfinite(float(match[1])):
        raise ProviderError("Unknown quota format")
    return float(match[1])


def quota(provider, call=cli):
    """Read fresh balances. Missing or malformed values never authorize use."""
    if provider == "colab":
        text = call("colab", "usage", timeout=20)
        balance = re.search(r"^Current balance: ([\d.]+) compute units\s*$", text, re.M)
        rate = re.search(r"^Usage rate: ([\d.]+)/hr\s*$", text, re.M)
        active = re.search(r"^Active assignments: (\d+)\s*$", text, re.M)
        if not (balance and rate and active):
            raise ProviderError("Unknown Colab balance, rate or assignment count")
        return dict(units=amount(balance[1]), units_per_hour=amount(rate[1]), active=int(active[1]))
    if provider not in ("kaggle", "benchmarks"):
        raise ProviderError("Unknown provider")
    args = ["kaggle"] + (["benchmarks"] if provider == "benchmarks" else [])
    try:
        rows = json.loads(call(*args, "quota", "--format", "json", timeout=20))
        if provider == "kaggle":
            gpu = next(row for row in rows if row["resource"] == "GPU")
            return dict(gpu_hours=amount(gpu["remaining"], suffix="h"),
                        refresh=gpu.get("refreshAt") or gpu.get("refresh_at"))
        periods = {row["period"]: amount(row["remaining"], prefix="$") for row in rows}
        return dict(daily_usd=periods["Daily"], monthly_usd=periods["Monthly"])
    except (KeyError, StopIteration, ValueError, TypeError):
        raise ProviderError("Unable to read Kaggle quota") from None


def colab_sessions(call):
    text = call("colab", "sessions", timeout=20)
    if "No active sessions found on server." in text:
        return set()
    names = re.findall(r"^\[([^\]]+)\] .*?\| Hardware:", text, re.M)
    if not names:
        raise ProviderError("Cannot verify Colab sessions")
    return set(names)


def stop_colab(name, call):
    """Only stop the named session. Never release unrelated assignments."""
    try:
        call("colab", "stop", "-s", name, timeout=35)
    except ProviderError:
        # The provider may have accepted a stop before losing its reply.
        pass
    sessions = colab_sessions(call)
    if name in sessions or "?" in sessions:
        raise ProviderError("Colab shutdown unconfirmed. Check colab sessions")


def kaggle_version(text):
    match = re.search(r"Kernel version (\d+) successfully pushed\b", text)
    if not match:
        raise ProviderError("Unconfirmed Kaggle push. Reconcile this job without resubmitting")
    return int(match[1])


def kaggle_status(ref, call, timeout=20):
    text = call("kaggle", "kernels", "status", ref, timeout=timeout)
    match = re.search(r'has status "(?:KernelWorkerStatus\.)?([A-Z_]+)"', text)
    if not match or match[1] not in {"QUEUED", "RUNNING", "COMPLETE", "ERROR", "CANCEL_REQUESTED",
                                     "CANCEL_ACKNOWLEDGED", "NEW_SCRIPT"}:
        raise ProviderError("Unknown Kaggle job state")
    return match[1]


def wait_kaggle(ref, call, seconds, *, now=time.monotonic, sleep=time.sleep, cancel=None):
    deadline = now() + seconds
    delay = 2
    while now() < deadline:
        if cancel is not None and cancel.is_set():
            raise ProviderError("Polling interrupted. Reconcile this job with collect")
        try:
            status = kaggle_status(ref, call, timeout=min(20, deadline - now()))
        except ProviderError as error:
            if not any(k in str(error) for k in ("rate limited", "timeout", "capacity unavailable")):
                raise
        else:
            if status in ("COMPLETE", "ERROR", "CANCEL_ACKNOWLEDGED"):
                return status
        (cancel.wait if cancel is not None else sleep)(max(0, min(delay, deadline - now())))
        delay = min(delay * 2, 20)
    raise ProviderError("Kaggle wait limit reached. Resume with collect")


def download(provider, ref, destination, call):
    destination = Path(destination)
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    if provider == "colab":
        call("colab", "download", "-s", ref, "/content/receipt.json",
             str(destination / "receipt.json"), timeout=30)
    else:
        call("kaggle", "kernels", "output", ref, "-p", str(destination),
             "--file-pattern", r"^receipt\.json$", "--quiet", timeout=45)
    return destination / "receipt.json"
