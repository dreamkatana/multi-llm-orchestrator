"""Embedded in a private, finite job. No credentials or external listeners."""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path


if __name__ == "cloud_runtime":  # Standalone unit tests. Remote bundles inline the pool.
    from resilient_pool import Endpoint, atomic, dispatch, normalize, private_opener


SMALL_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
SMALL_REVISION = "989aa7980e4cf806f80c7fef2b1adb7bc71aa306"
OLLAMA_VERSION = "v0.40.26"
OLLAMA_SHA256 = "af4d3fd9162092b20626fcf1c28903d45fffe4b32a58a10343121467122a802d"


def gpu_plan(free_mib, count, profile):
    """Use only the memory on each device. A split experiment is explicit."""
    available = [(i, n) for i, n in enumerate(free_mib) if n >= 8000]
    if profile == "capacity":
        if not available:
            return []
        ranked = sorted(available, key=lambda pair: pair[1], reverse=True)
        device, free = ranked[0]
        for minimum, model in ((73000, "gpt-oss:120b"), (57000, "qwen3-coder-next:q4_K_M"),
                               (26500, "qwen3.6:35b")):
            if free >= minimum:
                return [(str(device), model)]
        if len(ranked) >= 2 and ranked[1][1] >= 13500:
            return [(",".join(str(i) for i, _ in ranked[:2]), "qwen3.6:35b")]
        if free >= 21000:
            return [(str(device), "qwen3.6:27b")]
        if free >= 14000:
            return [(str(device), "qwen3:14b")]
        return []
    if profile == "compact":
        return [(str(available[0][0]), "qwen3:4b")] if available else []
    if profile == "split":
        if len(available) < 2 or min(n for i, n in available[:2]) < 13000:
            return []
        return [(",".join(str(i) for i, n in available[:2]), "qwen3:32b")]
    plans = []
    for i, n in available[:count]:
        model = ("qwen3:32b" if n >= 36000 else
                 "qwen3:14b" if n >= 14000 and not plans else "qwen3:8b")
        plans.append((str(i), model))
    return plans


def install_ollama(directory, remaining):
    if not shutil.which("zstd"):
        subprocess.run(["apt-get", "update", "-qq"], check=True, timeout=remaining())
        subprocess.run(["apt-get", "install", "-y", "zstd"], check=True, timeout=remaining())
    archive = directory / "runtime.tar.zst"
    url = f"https://github.com/ollama/ollama/releases/download/{OLLAMA_VERSION}/ollama-linux-amd64.tar.zst"
    subprocess.run(["curl", "-fsSL", "--proto", "=https", url, "-o", str(archive)],
                   check=True, timeout=remaining())
    digest = hashlib.sha256()
    with archive.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != OLLAMA_SHA256:
        raise ValueError("Unexpected Ollama archive")
    subprocess.run(["tar", "--zstd", "-xf", str(archive), "-C", str(directory)],
                   check=True, timeout=remaining())
    archive.unlink()
    return str(directory / "bin" / "ollama")


def smoke(tasks, save, report, checkpoint, remaining):
    """Small CUDA inference probe with public weights and no serving process."""
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable")
    torch.ones(8, device="cuda").sum().item()
    report["cuda"] = True
    checkpoint()
    from transformers import AutoModelForCausalLM, AutoTokenizer

    opts = dict(revision=SMALL_REVISION, trust_remote_code=False, token=False)
    t = time.monotonic()
    tokenizer = AutoTokenizer.from_pretrained(SMALL_MODEL, **opts)
    model = AutoModelForCausalLM.from_pretrained(
        SMALL_MODEL, torch_dtype=torch.float16, use_safetensors=True, **opts).to("cuda").eval()
    report["model_load_s"] = round(time.monotonic() - t, 3)
    report["models"]["gpu_0"] = SMALL_MODEL
    checkpoint()
    for key, (_, prompt, limit) in tasks.items():
        remaining()
        t = time.monotonic()
        text = tokenizer.apply_chat_template([dict(role="user", content=prompt)],
                                              tokenize=False, add_generation_prompt=True)
        inputs = tokenizer(text, return_tensors="pt", add_special_tokens=False).to("cuda")
        n = inputs.input_ids.shape[1]
        with torch.inference_mode():
            output = model.generate(**inputs, max_new_tokens=limit, do_sample=False,
                                    pad_token_id=tokenizer.eos_token_id)
        answer = tokenizer.decode(output[0, n:], skip_special_tokens=True).strip()
        report["attempts"].append(dict(worker="gpu_0", input_tokens=n, output_tokens=output.shape[1]-n,
                                       seconds=round(time.monotonic() - t, 3), success=bool(answer)))
        if answer:
            save(key, answer, "gpu_0")


def ollama_chat(ep, prompt, limit, usage, timeout):
    """Keep the original prompt while disabling hidden thinking for short tasks."""
    data = dict(model=ep.model, messages=[dict(role="user", content=prompt)],
                options=dict(num_predict=limit, temperature=0.1),
                think="low" if ep.model.startswith("gpt-oss:") else False, stream=False)
    req = urllib.request.Request(ep.url, json.dumps(data).encode(), {"Content-Type": "application/json"})
    with private_opener().open(req, timeout=timeout) as response:
        body = json.load(response)
    usage.update(prompt_tokens=body.get("prompt_eval_count"), completion_tokens=body.get("eval_count"),
                 load_ns=body.get("load_duration"), eval_ns=body.get("eval_duration"),
                 done_reason=body.get("done_reason"))
    return normalize(body["message"]["content"])


def preload(host, model, remaining):
    start = time.monotonic()
    body = json.dumps(dict(model=model, stream=False, keep_alive="10m")).encode()
    req = urllib.request.Request(f"http://{host}/api/generate", body, {"Content-Type": "application/json"})
    with private_opener().open(req, timeout=min(remaining(), 300)) as response:
        if not json.load(response).get("done"):
            raise RuntimeError("Preload failed")
    with private_opener().open(f"http://{host}/api/ps", timeout=5) as response:
        resident = json.load(response)["models"][0]
    return dict(load_s=round(time.monotonic() - start, 3), size=resident["size"],
                vram=resident["size_vram"])


def measure_chat(ep, role, prompt, limit, report, checkpoint, remaining):
    start = time.monotonic()
    usage = {}
    record = dict(worker=role, success=None, state="started")
    report["attempts"].append(record)
    checkpoint()
    try:
        answer = ollama_chat(ep, prompt, limit, usage, min(ep.timeout, remaining()))
        record.update(success=True, state="answered")
        return answer
    except Exception as error:
        record.update(success=False, state="failed", failure=type(error).__name__)
        raise
    finally:
        record.update(input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
                      seconds=round(time.monotonic() - start, 3), load_ns=usage.get("load_ns"),
                      eval_ns=usage.get("eval_ns"), done_reason=usage.get("done_reason"))
        checkpoint()


def ollama_batch(tasks, plans, save, report, checkpoint, remaining):
    processes = []
    endpoints = {}
    if not plans:
        raise RuntimeError("No compatible GPU allocation")
    with tempfile.TemporaryDirectory() as work:
        report["stage"] = "install"
        t = time.monotonic()
        checkpoint()
        binary = install_ollama(Path(work), remaining)
        report["install_s"] = round(time.monotonic() - t, 3)
        try:
            for index, (devices, model) in enumerate(plans):
                role = f"gpu_{index}"
                host = f"127.0.0.1:{11434+index}"
                env = dict(os.environ, CUDA_VISIBLE_DEVICES=devices, OLLAMA_HOST=host,
                           OLLAMA_MODELS=str(Path(work) / "models"), OLLAMA_NO_CLOUD="1",
                           OLLAMA_CONTEXT_LENGTH="4096" if model == "qwen3:4b" else "8192",
                           OLLAMA_NUM_PARALLEL="1", OLLAMA_LOAD_TIMEOUT="5m")
                if "," in devices:
                    env["OLLAMA_SCHED_SPREAD"] = "1"
                try:
                    report["stage"] = "start"
                    checkpoint()
                    proc = subprocess.Popen([binary, "serve"], env=env, start_new_session=True,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    processes.append(proc)
                    for _ in range(60):
                        remaining()
                        if proc.poll() is not None:
                            raise RuntimeError("Ollama exited")
                        try:
                            with private_opener().open(f"http://{host}/api/version", timeout=2):
                                break
                        except OSError:
                            time.sleep(1)
                    else:
                        raise TimeoutError("Ollama startup")
                    report["stage"] = "pull"
                    checkpoint()
                    t = time.monotonic()
                    subprocess.run([binary, "pull", model], env=env, check=True, timeout=remaining(),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    report.setdefault("pull_s", {})[role] = round(time.monotonic() - t, 3)
                    report["stage"] = "load"
                    report["models"][role] = model
                    checkpoint()
                    report.setdefault("resident", {})[role] = preload(host, model, remaining)
                    memory = subprocess.check_output(
                        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                        text=True, timeout=min(10, remaining()))
                    report["used_mib"] = [int(n) for n in memory.splitlines()]
                    checkpoint()
                    resident = report["resident"][role]
                    if (report.get("profile") == "capacity"
                            and resident["vram"] < 0.95 * resident["size"]):
                        raise MemoryError("Insufficient GPU residency")
                    endpoints[role] = Endpoint(f"http://{host}/api/chat",
                                               model, "UNUSED_LOCAL_KEY", min(240, remaining()))
                    checkpoint()
                except Exception as exc:
                    report["errors"].append(type(exc).__name__)

            def request(ep, prompt, limit):
                remaining()
                role = next(k for k, v in endpoints.items() if v is ep)
                return measure_chat(ep, role, prompt, limit, report, checkpoint, remaining)

            if endpoints:
                report["stage"] = "inference"
                checkpoint()
                dispatch(tasks, endpoints, save, request)
        finally:
            for proc in processes:
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
                    except ProcessLookupError:
                        pass


def serve(tasks, job_id, provider, profile, seconds):
    started = time.monotonic()
    path = Path("/content" if provider == "colab" else "/kaggle/working") / "receipt.json"
    report = dict(protocol=1, job=job_id, profile=profile, results={}, models={}, attempts=[], errors=[], devices=[])
    checkpoint_lock = threading.Lock()
    # Leave room for setup, receipt collection and shutdown outside the worker.
    budget = seconds - (45 if provider == "colab" else 10)

    def remaining():
        left = budget - (time.monotonic() - started)
        if left <= 0:
            raise TimeoutError("Worker deadline")
        return left

    def checkpoint():
        with checkpoint_lock:
            report["missing"] = sorted(tasks.keys() - report["results"].keys())
            report["elapsed_s"] = round(time.monotonic() - started, 3)
            atomic(path, json.dumps(report))

    def save(key, answer, role):
        report["results"][key] = dict(worker=role, answer=answer)
        checkpoint()

    checkpoint()
    try:
        info = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.free", "--format=csv,noheader,nounits"],
            text=True, timeout=12)
        for row in info.splitlines():
            name, free = row.rsplit(",", 1)
            report["devices"].append(dict(name=name.strip(), free_mib=int(free)))
        checkpoint()
        if profile == "smoke":
            smoke(tasks, save, report, checkpoint, remaining)
        else:
            plans = gpu_plan([d["free_mib"] for d in report["devices"]], len(tasks), profile)
            ollama_batch(tasks, plans, save, report, checkpoint, remaining)
        if len(report["results"]) == len(tasks):
            report["stage"] = "complete"
    except Exception as exc:
        # Keep the partial receipt available even if a model cannot be loaded.
        report["errors"].append(type(exc).__name__)
    finally:
        checkpoint()
