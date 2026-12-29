"""Embedded in a finite cloud job by cloud.py. Runs on the remote Linux GPU."""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


def serve(tasks):
    memory = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
        text=True)
    devices = [int(x) for x in memory.splitlines()]
    if not shutil.which("ollama"):
        if not shutil.which("zstd"):
            subprocess.run(["apt-get", "update", "-qq"], check=True)
            subprocess.run(["apt-get", "install", "-y", "zstd"], check=True)
        subprocess.run(["curl", "-fsSL", "--max-time", "480",
                        "https://ollama.com/download/ollama-linux-amd64.tar.zst",
                        "-o", "/tmp/runtime.tar.zst"], check=True)
        subprocess.run(["tar", "--zstd", "-xf", "/tmp/runtime.tar.zst", "-C", "/usr/local"], check=True)
        Path("/tmp/runtime.tar.zst").unlink()
    processes = []
    endpoints = {}
    results = {}
    try:
        for index, free in enumerate(devices[:len(tasks)]):
            if free < 8000:
                continue
            host = f"127.0.0.1:{11434+index}"
            model = ("qwen3:32b" if free >= 36000 else
                     "qwen3:14b" if free >= 14000 and index == 0 else "qwen3:8b")
            env = dict(os.environ, CUDA_VISIBLE_DEVICES=str(index), OLLAMA_HOST=host,
                       OLLAMA_CONTEXT_LENGTH="8192", OLLAMA_NUM_PARALLEL="1")
            try:
                proc = subprocess.Popen(["ollama", "serve"], env=env)
                processes.append(proc)
                for _ in range(60):
                    if proc.poll() is not None:
                        raise RuntimeError("Ollama exited")
                    try:
                        with urllib.request.urlopen(f"http://{host}/api/version", timeout=2):
                            break
                    except OSError:
                        time.sleep(1)
                else:
                    raise TimeoutError("Ollama startup")
                subprocess.run(["ollama", "pull", model], env=env, check=True, timeout=900)
                endpoints[f"gpu_{index}"] = Endpoint(f"http://{host}/v1/chat/completions",
                                                     model, "UNUSED_LOCAL_KEY", 240)
            except Exception as exc:
                print(f"GPU {index} unavailable: {type(exc).__name__}", flush=True)

        def save(key, answer, role):
            results[key] = dict(worker=role, answer=answer)
            atomic("results.json", json.dumps(results))

        missing = dispatch(tasks, endpoints, save) if endpoints else list(tasks)
        atomic("missing.json", json.dumps(missing))
        if not results:
            raise RuntimeError("No GPU results")
    finally:
        for proc in processes:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
