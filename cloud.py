"""Finite private GPU jobs. A prepared folder is a single submission intent."""
import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from filelock import FileLock, Timeout

from batch import read_tasks, saved_results
from quota_ledger import Ledger
from provider_cli import (AcceleratorRefused, ProviderError, cli, colab_sessions, download, kaggle_status,
                          kaggle_version, quota, stop_colab, wait_kaggle)
from resilient_pool import atomic, local_registry
from usage import metered_dispatch

ROOT = Path(__file__).resolve().parent
PROVIDERS = ("colab", "kaggle")
PROFILES = ("smoke", "compact", "ollama", "split", "capacity")
COLAB_GPUS = ("T4", "L4", "G4", "A100", "H100")


def render(tasks, job_id, provider, profile, seconds):
    parts = [(ROOT / name).read_text(encoding="utf-8")
             for name in ("resilient_pool.py", "cloud_runtime.py")]
    return "\n".join(parts) + f"\nserve({tasks!r}, {job_id!r}, {provider!r}, {profile!r}, {seconds!r})\n"


def write(path, data):
    atomic(path, json.dumps(data, indent=2, allow_nan=False))


def read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 32_000_000:
        raise ProviderError("Missing or unsafe job artifact")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError):
        raise ProviderError("Invalid job artifact") from None


def prepare(provider, folder, tasks, *, profile="smoke", seconds=240, owner=None, max_units=0.25,
            colab_gpu="T4"):
    if provider not in PROVIDERS or profile not in PROFILES or colab_gpu not in COLAB_GPUS:
        raise ValueError("Invalid provider or profile")
    if not tasks or not 60 <= seconds <= 7200 or not 0 < max_units <= 100:
        raise ValueError("Set a finite task, time and compute budget")
    if profile == "smoke" and (len(tasks) > 5 or any(limit > 512 for _, _, limit in tasks.values())):
        raise ValueError("Smoke profile supports up to five tasks, 512 output tokens each")
    job_id = "llm-" + uuid4().hex[:16]
    owner = owner or os.getenv("KAGGLE_USERNAME") or "owner-required"
    if provider == "kaggle" and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,49}", owner):
        raise ValueError("Invalid Kaggle owner")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    rows = [dict(id=k, worker=r, prompt=p, max_tokens=n) for k,(r,p,n) in tasks.items()]
    write(folder / "tasks.json", rows)
    atomic(folder / "worker.py", render(tasks, job_id, provider, profile, seconds))
    ref = job_id if provider == "colab" else f"{owner}/{job_id}"
    files = ["tasks.json", "worker.py"]
    if provider == "kaggle":
        metadata = dict(id=ref, title=job_id, code_file="worker.py", language="python",
                        kernel_type="script", is_private=True, enable_gpu=True,
                        enable_internet=True, dataset_sources=[], competition_sources=[],
                        kernel_sources=[])
        write(folder / "kernel-metadata.json", metadata)
        files.append("kernel-metadata.json")
    hashes = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in files}
    state = dict(job=job_id, provider=provider, ref=ref, profile=profile, seconds=seconds,
                 max_units=max_units, colab_gpu=colab_gpu, phase="prepared", hashes=hashes, pending=list(tasks),
                 created_at=time.time(), version=None, cleanup="not_started")
    write(folder / "job.json", state)
    return state


def merge(folder, receipt):
    """Import only this job's expected IDs. Locally committed answers always win."""
    state = read(folder / "job.json")
    tasks = read_tasks(folder / "tasks.json")
    data = read(receipt)
    if (not isinstance(data, dict) or data.get("protocol") != 1 or data.get("job") != state["job"]
            or not isinstance(data.get("results"), dict)):
        raise ProviderError("Unbound or malformed receipt")
    results = data["results"]
    if results.keys() - tasks.keys():
        raise ProviderError("Unexpected remote IDs")
    accepted = {}
    for key, entry in results.items():
        if (not isinstance(entry, dict) or not isinstance(entry.get("answer"), str)
                or not entry["answer"].strip() or not isinstance(entry.get("worker"), str)
                or not re.fullmatch("gpu_[0-9]+", entry["worker"])):
            raise ProviderError("Invalid remote completion")
        accepted[key] = dict(worker=state["provider"] + "/" + entry["worker"], answer=entry["answer"])
    path = folder / "results.json"
    with FileLock(str(folder / "run.lock"), timeout=0):
        local = saved_results(path, tasks)
        duplicates = len(local.keys() & accepted.keys())
        for key, result in accepted.items():
            local.setdefault(key, result)
        write(path, local)
        missing = sorted(tasks.keys() - local.keys())
        write(folder / "missing.json", missing)
    return missing, duplicates


class Job:
    def __init__(self, folder, call=None, ledger=None):
        self.folder = Path(folder)
        self.call = call or cli
        self.ledger = ledger
        self.managed = call is None
        self.state = read(self.folder / "job.json")
        s = self.state
        if not re.fullmatch("llm-[a-f0-9]{16}", s["job"]) or s["provider"] not in PROVIDERS:
            raise ProviderError("Invalid job identity")
        if s["provider"] == "colab":
            if s["ref"] != s["job"]:
                raise ProviderError("Invalid Colab session name")
        elif not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,49}/" + s["job"], s["ref"]):
            raise ProviderError("Invalid Kaggle job name")
        self.name = s["job"]
        self.provider = s["provider"]

    def update(self, **fields):
        self.state.update(fields)
        write(self.folder / "job.json", self.state)

    @property
    def ref(self):
        version = self.state["version"]
        return self.state["ref"] + (f"/{version}" if version else "")

    def verify_inputs(self):
        required = {"worker.py", "tasks.json"}
        if self.provider == "kaggle":
            required.add("kernel-metadata.json")
        if set(self.state["hashes"]) != required:
            raise ProviderError("Incomplete job fingerprints")
        for name, digest in self.state["hashes"].items():
            path = self.folder / name
            if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ProviderError("Job inputs changed")

    def preflight(self):
        self.verify_inputs()
        s = self.state
        if (s.get("colab_gpu", "T4") not in COLAB_GPUS or not 60 <= s["seconds"] <= 7200
                or not 0 < s["max_units"] <= 100):
            raise ProviderError("Invalid allocation or budget")
        if self.provider == "kaggle":
            if self.ref.startswith("owner-required/"):
                raise ProviderError("Set --owner before preparing a live job")
            meta = read(self.folder / "kernel-metadata.json")
            if meta["id"] != self.ref or meta["is_private"] is not True or meta["code_file"] != "worker.py":
                raise ProviderError("Private job metadata required")
        budget = quota(self.provider, self.call)
        if self.provider == "colab":
            if budget["units"] < s["max_units"] or budget["active"] or colab_sessions(self.call):
                raise ProviderError("Insufficient Colab balance or an existing session is active")
        elif budget["gpu_hours"] * 3600 < s["seconds"] + 36:
            raise ProviderError("Insufficient Kaggle GPU time")
        self.update(balance_before=budget)

    def submit(self):
        if self.state["phase"] != "prepared":
            raise ProviderError("Job already attempted. Use status or collect instead")
        self.preflight()
        if self.managed and self.ledger is None:
            self.ledger = Ledger()
        if self.ledger is not None:
            requested = self.state["max_units" if self.provider == "colab" else "seconds"]
            if self.provider == "kaggle":
                # The CLI reports GPU hours to two decimals. Leave one tick of headroom.
                requested += 36
            self.ledger.reserve(self.name, self.provider, requested, self.state["balance_before"])
        # Persist intent BEFORE the request. An ambiguous response never triggers another push.
        self.update(phase="submitting", started_at=time.time(), cleanup="unconfirmed")
        if self.provider == "colab":
            self.run_colab()
        else:
            with tempfile.TemporaryDirectory(dir=self.folder) as staging:
                for name in ("kernel-metadata.json", "worker.py"):
                    shutil.copyfile(self.folder / name, Path(staging) / name)
                text = self.call("kaggle", "kernels", "push", "-p", staging,
                                 "--accelerator", "NvidiaTeslaT4", "--timeout",
                                 str(self.state["seconds"]), timeout=60)
                self.update(phase="submitted", version=kaggle_version(text), submitted_at=time.time())

    def run_colab(self):
        s = self.state
        deadline = time.monotonic() + s["seconds"]
        created = False
        try:
            self.call("colab", "new", "-s", self.name, "--gpu", s.get("colab_gpu", "T4"),
                      timeout=min(75, s["seconds"]))
            created = True
            self.update(phase="running", submitted_at=time.time())
            active = quota("colab", self.call)
            for _ in range(3):
                if (active["active"] and active["units_per_hour"]) or time.monotonic() + 40 >= deadline:
                    break
                time.sleep(2)
                active = quota("colab", self.call)
            self.update(balance_active=active)
            if (active["units"] <= 0 or active["active"] != 1 or active["units_per_hour"] <= 0
                    or active["units_per_hour"] * s["seconds"] / 3600 > s["max_units"]):
                raise ProviderError("Unknown or excessive Colab burn rate")
            left = int(deadline - time.monotonic()) - 30
            if left < 1:
                raise ProviderError("Colab startup exceeded execution window")
            try:
                self.call("colab", "exec", "-s", self.name, "--timeout", str(left),
                          "-f", str(self.folder / "worker.py"), timeout=left)
            except ProviderError:
                self.update(execution_uncertain=True)
            self.collect()
        except AcceleratorRefused:
            self.update(phase="rejected")
            raise
        finally:
            # Even a failed assignment may have reached the service.
            if created or self.name in colab_sessions(self.call):
                self.stop()
            elif self.state["phase"] == "rejected" and not quota("colab", self.call)["active"]:
                self.update(cleanup="released", stopped_at=time.time())
                if self.ledger is not None:
                    self.ledger.close(self.name, actual=0)
            else:
                self.update(cleanup="verify_assignments")

    def stop(self):
        if self.provider != "colab":
            raise ProviderError("Kaggle CLI has no stop command. Check the kernel in Kaggle")
        if self.state["phase"] == "prepared":
            raise ProviderError("Job never submitted")
        stop_colab(self.name, self.call)
        self.update(cleanup="released", stopped_at=time.time())
        self.release_budget()
        try:
            after = quota("colab", self.call)
        except ProviderError:
            return
        self.update(balance_after=after)

    def release_budget(self):
        if self.managed and self.ledger is None:
            self.ledger = Ledger()
        if self.ledger is not None:
            self.ledger.close(self.name)

    def status(self):
        if self.state["phase"] == "prepared":
            return "prepared"
        if self.provider == "colab":
            return "active" if self.name in colab_sessions(self.call) else "absent"
        return kaggle_status(self.ref, self.call)

    def collect(self, wait=120, cancel=None):
        if self.state["phase"] == "prepared":
            raise ProviderError("Job never submitted")
        self.verify_inputs()
        if self.provider == "kaggle":
            status = wait_kaggle(self.ref, self.call, wait, cancel=cancel)
            self.update(remote_status=status, cleanup="terminal", stopped_at=time.time())
            self.release_budget()
            if status != "COMPLETE":
                self.update(phase="failed")
                raise ProviderError("Kaggle run failed or was cancelled")
        archive = self.folder / "downloads" / uuid4().hex
        path = download(self.provider, self.ref, archive, self.call)
        missing, duplicates = merge(self.folder, path)
        self.update(pending=missing, duplicate_results=duplicates,
                    phase="partial" if missing else "complete",
                    receipt=str(path.relative_to(self.folder)), collected_at=time.time())

    def fallback(self):
        """Explicit local recovery only. Never submit unresolved IDs to another provider."""
        if self.state["cleanup"] not in ("released", "terminal"):
            raise ProviderError("Confirm the remote job has stopped before local recovery")
        self.verify_inputs()
        with FileLock(str(self.folder / "run.lock"), timeout=0):
            tasks = read_tasks(self.folder / "tasks.json")
            path = self.folder / "results.json"
            results = saved_results(path, tasks)
            pending = {key: task for key, task in tasks.items() if key not in results}

            def save(key, answer, role):
                results[key] = dict(worker=role, answer=answer)
                write(path, results)

            if pending:
                metered_dispatch(pending, local_registry(), save, self.folder)
            missing = sorted(tasks.keys() - results.keys())
            write(self.folder / "missing.json", missing)
            self.update(phase="partial" if missing else "complete", pending=missing)


def launch(provider, folder, tasks, submit, *, call=None, ledger=None, **options):
    prepare(provider, folder, tasks, **options)
    if submit:
        with FileLock(str(folder / "cloud.lock"), timeout=0):
            job = Job(folder, call=call, ledger=ledger)
            job.submit()
            return job
    return Job(folder, call=call, ledger=ledger)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for provider in PROVIDERS:
        sub = commands.add_parser(provider)
        sub.add_argument("tasks", type=Path)
        sub.add_argument("folder", type=Path)
        sub.add_argument("--owner")
        sub.add_argument("--profile", choices=PROFILES, default="smoke")
        sub.add_argument("--seconds", type=int, default=240)
        sub.add_argument("--max-units", type=float, default=0.25)
        if provider == "colab":
            sub.add_argument("--colab-gpu", choices=COLAB_GPUS, default="T4")
        sub.add_argument("--submit", action="store_true")
    for action in ("submit", "status", "collect", "stop", "local"):
        sub = commands.add_parser(action)
        sub.add_argument("folder", type=Path)
        if action == "collect":
            sub.add_argument("--wait", type=int, default=120, choices=range(1, 7201), metavar="SECONDS")
    commands.add_parser("quota").add_argument("provider", choices=(*PROVIDERS, "benchmarks"))
    args = parser.parse_args()
    if args.action == "quota":
        print(json.dumps(quota(args.provider, cli)))
        return 0
    if args.action in PROVIDERS:
        prepare(args.action, args.folder, read_tasks(args.tasks), profile=args.profile,
                owner=args.owner, seconds=args.seconds, max_units=args.max_units,
                colab_gpu=getattr(args, "colab_gpu", "T4"))
        if not args.submit:
            print("Prepared only:", args.folder)
            return 0
        args.action = "submit"
    if not args.folder.is_dir():
        parser.error("Unknown job folder")
    if args.action in ("submit", "local") and (args.folder.resolve().parent / "hybrid.json").is_file():
        parser.error("Use the owning hybrid controller to avoid duplicate work")
    with FileLock(str(args.folder / "cloud.lock"), timeout=0):
        job = Job(args.folder)
        print(job.ref, flush=True)
        if args.action == "submit":
            job.submit()
        elif args.action == "status":
            print(job.status())
        elif args.action == "collect":
            job.collect(args.wait)
        elif args.action == "stop":
            job.stop()
        elif args.action == "local":
            job.fallback()
        print("Phase:", job.state["phase"], "cleanup:", job.state["cleanup"],
              "pending:", len(job.state["pending"]))
        if job.state["phase"] in ("partial", "failed", "rejected"):
            return 2
    return 0


if __name__ == "__main__":
    def interrupt(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (ProviderError, OSError, ValueError, Timeout) as exc:
        print(str(exc) if isinstance(exc, ProviderError) else type(exc).__name__, file=sys.stderr)
        sys.exit(2)
