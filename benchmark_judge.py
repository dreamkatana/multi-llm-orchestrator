"""Optional Kaggle Benchmarks calibration on fixed, public q3 examples only."""
import argparse
import hashlib
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values

from provider_cli import ProviderError, cli, quota
from quality import KIT
from quota_ledger import Ledger
from resilient_pool import normalize, private_opener


def calibration():
    raw = (KIT / "q3.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != "b09d240a2f14233b1108dc5b3d93fdb1967900d238ee7f6a1e786858e3ecc2c9":
        raise ProviderError("Only the original synthetic q3 benchmark is eligible")
    candidates = {"q01": [12, 3, 1], "q02": {"name": "node-2", "alert": True},
                  "q03": {"id": 3, "total": 77}}
    return {row["id"]: dict(task=row["prompt"], candidate=candidates[row["id"]])
            for row in json.loads(raw)}


def proxy(path, model):
    if (path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077
            or path.resolve() == (KIT.parents[1] / ".env").resolve()):
        raise ProviderError("Use a separate private Kaggle Benchmarks environment file (mode 600)")
    values = dotenv_values(path, interpolate=False)
    try:
        url = values["MODEL_PROXY_URL"].rstrip("/")
        key = values["MODEL_PROXY_API_KEY"]
        expiry = values["MODEL_PROXY_EXPIRY_TIME"]
        expires = datetime.fromisoformat(expiry[:-1] if expiry.endswith("+00:00Z") else expiry)
        allowed = {m.strip() for m in values["LLMS_AVAILABLE"].split(",")}
        parts = urlsplit(url)
        allowed_host = parts.hostname and (parts.hostname.endswith(".kaggle.com")
                                           or parts.hostname == "mp-staging.kaggle.net")
        valid = (parts.scheme == "https" and allowed_host
                 and parts.port in (None, 443) and parts.username is None and not parts.query
                 and not parts.fragment and re.fullmatch(r"[a-zA-Z0-9._/-]*", parts.path)
                 and ".." not in parts.path)
        if not valid or not key or model not in allowed or not model:
            raise ProviderError("Unsupported proxy configuration or model")
        if (expires - datetime.now(timezone.utc)).total_seconds() < 90:
            raise ProviderError("Refresh the temporary benchmark token")
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ProviderError("Missing or invalid benchmark credentials") from None
    return url.removesuffix("/openapi").removesuffix("/genai") + "/openapi/chat/completions", key


def judge(path, model, run_id, max_usd, *, ledger=None, call=cli, opener=None):
    if not re.fullmatch(r"[a-z0-9-]{1,60}", run_id):
        raise ProviderError("Use a unique benchmark run ID")
    cases = calibration()
    expected = {"q01": True, "q02": False, "q03": True}
    url, key = proxy(path, model)
    messages = [dict(role="system", content="Evaluate each candidate against its task. Return a JSON object "
                     "mapping each task ID to true for correct and false for incorrect. No other fields."),
                dict(role="user", content=json.dumps(cases))]
    body = dict(model=model, messages=messages, max_tokens=128, stream=False)
    req = urllib.request.Request(url, json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + key})
    budget = quota("benchmarks", call)
    ledger = ledger or Ledger()
    ref = "judge-" + run_id
    ledger.reserve(ref, "benchmarks", max_usd, budget)
    try:
        with (opener or private_opener().open)(req, timeout=40) as response:
            data = json.loads(response.read(256_000))
        labels = json.loads(normalize(data["choices"][0]["message"]["content"]))
        if (not isinstance(labels, dict) or labels.keys() != expected.keys()
                or any(type(v) is not bool for v in labels.values())):
            raise ValueError("Invalid labels")
        return {"agree": sum(labels[k] == v for k, v in expected.items()), "total": len(labels)}
    except urllib.error.HTTPError as error:
        error.close()
        raise ProviderError(f"Judge HTTP {error.code}. No retry. Local results unchanged") from None
    except Exception:
        raise ProviderError("Judge unavailable or invalid response. No retry. Local results unchanged") from None
    finally:
        # Keep the entire request allowance against local caps unless reconciled.
        ledger.close(ref)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submit", action="store_true")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--run-id")
    parser.add_argument("--model")
    parser.add_argument("--max-usd")
    args = parser.parse_args()
    if args.submit and not all((args.env_file, args.run_id, args.model, args.max_usd)):
        parser.error("Submission requires --env-file, --run-id, --model and --max-usd")
    try:
        if args.submit:
            print(json.dumps(judge(args.env_file, args.model, args.run_id, args.max_usd)))
        else:
            print(json.dumps({"eligible_synthetic_ids": list(calibration()), "submitted": False}))
    except (OSError, ProviderError) as error:
        parser.error(str(error) if isinstance(error, ProviderError) else "Cannot read benchmark inputs")
