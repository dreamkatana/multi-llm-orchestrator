"""Explicit one-shot submission. Never invoked by local batch.py."""
import argparse
import json
import subprocess
from pathlib import Path
from uuid import uuid4

from batch import read_tasks
from resilient_pool import atomic

ROOT = Path(__file__).resolve().parent


def render(tasks):
    pool = (ROOT / "resilient_pool.py").read_text(encoding="utf-8")
    runtime = (ROOT / "cloud_runtime.py").read_text(encoding="utf-8")
    return pool + "\n" + runtime + "\nserve(" + repr(tasks) + ")\n"


def cli(*args):
    subprocess.run(args, check=True)


def launch(provider, folder, tasks, submit):
    name = "llm-" + uuid4().hex[:12]
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    script = folder / "worker.py"
    atomic(script, render(tasks))
    if provider == "kaggle":
        slug = f"mreduardo/{name}"
        metadata = dict(id=slug, title=name, code_file="worker.py", language="python",
                        kernel_type="script", is_private=True, enable_gpu=True,
                        enable_internet=True, dataset_sources=[], competition_sources=[],
                        kernel_sources=[])
        atomic(folder / "kernel-metadata.json", json.dumps(metadata, indent=2))
        print("Kaggle:", slug, flush=True)
        if submit:
            cli("kaggle", "kernels", "push", "-p", str(folder),
                "--accelerator", "NvidiaTeslaT4", "--timeout", "7200")
        return
    print("Colab:", name, flush=True)
    if submit:
        cli("colab", "new", "-s", name, "--gpu", "T4")
        try:
            cli("colab", "exec", "-s", name, "-f", str(script))
            for filename in ("results.json", "missing.json"):
                cli("colab", "download", "-s", name, "/content/" + filename, str(folder / filename))
        finally:
            cli("colab", "stop", "-s", name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=["colab", "kaggle"])
    parser.add_argument("tasks", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--submit", action="store_true", help="Upload prompts and consume quota")
    args = parser.parse_args()
    launch(args.provider, args.folder, read_tasks(args.tasks), args.submit)
