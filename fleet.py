"""Discover OmniRoute, manage explicit combos and run bounded synthetic probes."""
import argparse
import csv
import json
import math
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request

from dotenv import dotenv_values

from resilient_pool import Endpoint, atomic, complete, local_registry, private_opener
from routing import preference

ROOT = Path(__file__).parent
GATEWAY = "http://127.0.0.1:20128"
STATE = ROOT / ".runs" / "advance" / "omni-architecture"
GROQ_FAST = "groq/qwen/qwen3.8-27b"
GROQ_CODE = "groq/openai/gpt-oss-120b"
NVIDIA = "nvidia/nvidia/nemotron-3-ultra-550b-a55b"
NVIDIA_SMALL = "nvidia/nvidia/nemotron-3.5-lightning-30b-a3b"
GPU = "local-gpu/qwen3.5-9b"
NPU = "local-npu/qwen3.5-4b-FLM"
GEMINI = "gemini/gemini-3.8-flash"
CODEX = "codex/codex-auto-review"
HORDE = "aihorde/koboldcpp/Apertus-v1.5-8B"
BILIBILI = "bilibili-index-translate/Index-Translate-35B-A3B"

COMBOS = {
    "free-fast": (GROQ_FAST, GROQ_CODE),
    "free-reasoning": (NVIDIA, GROQ_CODE),
    "free-coding": (GROQ_CODE, NVIDIA),
    "long-context": (NVIDIA, GEMINI),
    "local-only": (GPU, NPU),
    "premium": (CODEX, GEMINI),
    "background": (NPU, GPU, GROQ_FAST, NVIDIA),
}
PREMIUM = {"codex", "gemini", "google"}
LIVE_PROBES = {NVIDIA, NVIDIA_SMALL, HORDE, BILIBILI}
MODEL_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_./:@+-]{0,199}")


def gateway(path, payload=None, *, method=None):
    key = os.getenv("OMNI_API_KEY") or dotenv_values(ROOT / ".env", interpolate=False).get("OMNI_API_KEY")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    body = json.dumps(payload).encode() if payload is not None else None
    with private_opener().open(Request(GATEWAY + path, data=body, headers=headers, method=method),
                               timeout=12) as result:
        return json.load(result)


def pricing(row):
    model = row["id"]
    prefix = model.split("/", 1)[0]
    if model in (GPU, NPU):
        return "local"
    if prefix in PREMIUM:
        return "reserved"
    rates = row.get("pricing") or {}
    try:
        prices = [float(rates[k]) for k in ("prompt", "completion")]
        if all(math.isfinite(n) and n >= 0 for n in prices):
            return "free" if prices == [0, 0] else "metered"
    except (TypeError, ValueError, KeyError):
        pass
    return "unknown"


def catalog():
    rows = gateway("/v1/models")["data"]
    return {r["id"]: dict(r, cost_class=pricing(r)) for r in rows
            if isinstance(r.get("id"), str) and MODEL_ID.fullmatch(r["id"])
            and r.get("type") in (None, "chat", "text")}


def quota_summary(*, include_cloud=False):
    pools = {}
    report = gateway("/api/usage/quota")
    for row in report.get("providers", []):
        provider = row.get("provider")
        if not isinstance(provider, str):
            continue
        pools.setdefault(provider, []).append({
            k: row.get(k) for k in ("quotaUsed", "quotaTotal", "percentRemaining", "resetAt", "tokenStatus")
        })
    result = {"generated_at": report.get("meta", {}).get("generatedAt"), "providers": pools}
    if include_cloud:
        from provider_cli import ProviderError, quota
        result["cloud"] = {}
        for provider in ("colab", "kaggle", "benchmarks"):
            try:
                result["cloud"][provider] = quota(provider)
            except ProviderError:
                result["cloud"][provider] = {"status": "unavailable"}
    return result


def quality_history():
    with (ROOT / "benchmarks/v2/fleet_summary.csv").open(newline="", encoding="utf-8") as handle:
        return {r["model"]: int(r["correct"]) / int(r["total"])
                   for r in csv.DictReader(handle) if r["correct"] and r["total"]}


def pool(models, quotas):
    """Choose one measured model per provider. Keep subscription accounts reserved."""
    now = datetime.now(timezone.utc)
    if not os.getenv("OMNI_API_KEY"):
        key = dotenv_values(ROOT / ".env", interpolate=False).get("OMNI_API_KEY")
        if key:
            os.environ["OMNI_API_KEY"] = key
    available = {}
    quality = quality_history()
    candidates = (("gpu", GPU, "local"), ("npu", NPU, "local"),
                  ("groq", GROQ_CODE, "free"), ("nvidia", NVIDIA, "free"))
    for role, model, expected in candidates:
        if models.get(model, {}).get("cost_class") != expected:
            continue
        allowed, urgency = expiry_priority(quotas.get(role, []), now)
        if allowed:
            score = (urgency, expected == "local", quality.get(model, 0))
            available[role] = (score, Endpoint(GATEWAY + "/v1/chat/completions",
                                               model, "OMNI_API_KEY", 45))
    return {role: ep for role, (_, ep) in sorted(available.items(), key=lambda item: item[1][0], reverse=True)}


def fleet_dispatch(tasks, save, folder, *, cancel=None, interactive=False, verbose=True, stats=None):
    from usage import metered_dispatch

    try:
        models = catalog()
    except (OSError, ValueError, KeyError):
        models = {}
    try:
        quotas = quota_summary()["providers"]
    except (OSError, ValueError, KeyError):
        quotas = {}
    endpoints = pool(models, quotas)
    if not models:
        endpoints = local_registry("gpu,npu")
    if not endpoints:
        return list(tasks)
    choices = {}
    planned = {}
    for task_id, (hint, prompt, limit) in tasks.items():
        compute = hint == "gpu" or preference(prompt) == "gpu"
        choices[task_id] = set(endpoints) - ({"npu"} if compute else set())
        # Preserve qualified direct preferences. Otherwise use the highest-ranked
        # eligible endpoint and let independent tasks occupy other slots.
        eligible = [role for role in endpoints if role in choices[task_id]]
        first = hint if hint in choices[task_id] else next(iter(eligible), None)
        planned[task_id] = first, prompt, limit
    extra = {}
    if interactive:
        extra["interactive"] = True
    if not verbose:
        extra["verbose"] = False
    if stats is not None:
        extra["stats"] = stats
    return metered_dispatch(planned, endpoints, save, folder, cancel=cancel,
                            eligible=lambda key, role: role in choices[key], **extra)


def expiry_priority(windows, now):
    """Treat stale or missing resets as unknown. Do not equate allowance units."""
    imminent = 0.0
    known = []
    for row in windows:
        remaining = row.get("percentRemaining")
        if type(remaining) not in (int, float) or not 0 <= remaining <= 100:
            continue
        known.append(remaining)
        try:
            delay = (datetime.fromisoformat(row["resetAt"].replace("Z", "+00:00")) - now).total_seconds()
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
        if 0 < delay <= 86400:
            imminent = max(imminent, remaining / 100 * (1 - delay / 86400))
    return (any(n > 0 for n in known) or not known), imminent


def apply_combos(models, *, write=False, request=gateway):
    existing = {c["name"]: c for c in request("/api/combos")["combos"]}
    result = {}
    for name, candidates in COMBOS.items():
        targets = [m for m in candidates if m in models and (
            models[m]["cost_class"] in ("free", "local") or
            (name in ("premium", "long-context") and models[m]["cost_class"] == "reserved"))]
        if name in existing:
            result[name] = "preserved"
        elif not targets:
            result[name] = "no eligible model"
        elif write:
            request("/api/combos", dict(name=name, strategy="priority", enabled=True,
                                        models=targets, config={}))
            result[name] = targets
        else:
            result[name] = targets
    return result


def probe(model):
    # A direct model ID avoids the fallback and account selection of auto aliases.
    endpoint = Endpoint(GATEWAY + "/v1/chat/completions", model, "OMNI_API_KEY", 42)
    if not os.getenv(endpoint.key_env):
        key = dotenv_values(ROOT / ".env", interpolate=False).get(endpoint.key_env)
        if key:
            os.environ[endpoint.key_env] = key
    translation = model == BILIBILI
    prompt = ("Translate to English. Output only the translation: Bonjour le monde."
              if translation else 'Return only a JSON array with the numbers 2 and 5 in ascending order.')
    start = time.monotonic()
    usage = {}
    try:
        answer = complete(endpoint, prompt, 256, usage=usage)
        if translation:
            correct = answer.strip().lower().rstrip(".!") == "hello world"
        else:
            try:
                correct = json.loads(answer) == [2, 5]
            except ValueError:
                correct = False
        state = "accepted" if correct else "incorrect"
    except Exception as error:
        state = str(getattr(error, "code", type(error).__name__))
    return dict(model=model, state=state, seconds=round(time.monotonic() - start, 3),
                input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inventory", "quota", "combos", "probe"))
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--include-cloud", action="store_true", help="Also read Colab and Kaggle balances")
    parser.add_argument("--model", choices=sorted(LIVE_PROBES), action="append")
    args = parser.parse_args()
    try:
        if args.action == "quota":
            result = quota_summary(include_cloud=args.include_cloud)
        else:
            models = catalog()
            if args.action == "inventory":
                result = [dict(model=m, cost_class=r["cost_class"],
                               context=r.get("context_length"), capabilities=r.get("capabilities"))
                          for m, r in models.items()]
            elif args.action == "combos":
                result = apply_combos(models, write=args.apply)
            else:
                ids = list(dict.fromkeys(args.model or []))
                if not ids or any(m not in models for m in ids):
                    parser.error("Select an explicit model present in the gateway catalogue")
                STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
                result = [probe(m) for m in ids]
                atomic(STATE / "probes.json", json.dumps(result, indent=2))
        print(json.dumps(result, indent=2))
    except (URLError, ValueError, OSError, KeyError) as error:
        parser.exit(2, f"Gateway request failed ({getattr(error, 'code', type(error).__name__)})\n")


if __name__ == "__main__":
    main()
