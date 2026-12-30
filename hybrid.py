"""Run disjoint, explicitly approved job partitions alongside local inference."""
import argparse
import hashlib
import signal
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from filelock import FileLock, Timeout

import cloud
from batch import read_tasks, saved_results
from provider_cli import ProviderError
from resilient_pool import atomic, local_registry, registry
from usage import metered_dispatch


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(folder, manifest, selected, *, allow_pool=False, use_fleet=False, **options):
    source = manifest.read_text(encoding="utf-8")
    tasks = read_tasks(manifest)
    available = set(tasks)
    groups = {}
    if not selected or set(selected) - set(cloud.PROVIDERS):
        raise ValueError("Select an explicit partition for at least one provider")
    for provider, ids in selected.items():
        if not ids or len(ids) != len(set(ids)) or not set(ids) <= available:
            raise ValueError("Each remote task ID must exist and appear exactly once")
        available.difference_update(ids)
        groups[provider] = {key: tasks[key] for key in ids}
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    atomic(folder / "tasks.json", source)
    plan = dict(phase="prepared", manifest=digest(folder / "tasks.json"),
                allow_pool=bool(allow_pool), use_fleet=bool(use_fleet), jobs={})
    for provider, subset in groups.items():
        # A child folder contains only this provider's authorized prompts.
        state = cloud.prepare(provider, folder / provider, subset, **options)
        plan["jobs"][provider] = dict(id=state["job"], ids=list(subset),
                                      hashes=state["hashes"], seconds=state["seconds"],
                                      max_units=state["max_units"], colab_gpu=state["colab_gpu"])
    cloud.write(folder / "hybrid.json", plan)


def validate(folder, plan):
    manifest = folder / "tasks.json"
    if digest(manifest) != plan["manifest"]:
        raise ProviderError("Hybrid manifest changed")
    tasks = read_tasks(manifest)
    available = set(tasks)
    for provider, part in plan["jobs"].items():
        if provider not in cloud.PROVIDERS or not set(part["ids"]) <= available:
            raise ProviderError("Unexpected provider or task partition")
        job = cloud.Job(folder / provider)
        job.verify_inputs()
        subset = {key: tasks[key] for key in part["ids"]}
        if (job.provider != provider or job.name != part["id"]
                or any(job.state[k] != part[k] for k in ("hashes", "seconds", "max_units"))
                or job.state.get("colab_gpu", "T4") != part.get("colab_gpu", "T4")
                or subset != read_tasks(job.folder / "tasks.json")):
            raise ProviderError("Changed job or approval boundary")
        available.difference_update(subset)
    return tasks, available


def advance(folder, provider, submit, wait, cancel, call, ledger):
    child = folder / provider
    with FileLock(child / "cloud.lock", timeout=0):
        job = cloud.Job(child, call=call, ledger=ledger)
        try:
            if submit and not cancel.is_set():
                job.submit()
            elif provider == "colab" and job.state["cleanup"] not in ("not_started", "released"):
                # Recover only our named session after a controller interruption.
                try:
                    if job.status() == "active":
                        job.collect()
                finally:
                    job.stop()
            if (provider == "kaggle" and job.state["phase"] != "prepared"
                    and job.state["cleanup"] != "terminal"):
                job.collect(wait, cancel=cancel)
            elif (provider == "kaggle" and job.state.get("remote_status") == "COMPLETE"
                  and not job.state.get("receipt")):
                job.collect(wait, cancel=cancel)
        except (ProviderError, OSError, Timeout, ValueError) as error:
            print(provider, str(error) if isinstance(error, ProviderError) else type(error).__name__,
                  file=sys.stderr, flush=True)
        return job.state


def run(folder, *, submit=False, wait=120, calls=None, ledger=None, endpoints=None):
    """Submit once. Resume may reconcile existing jobs but never starts another one."""
    with FileLock(folder / "run.lock", timeout=0):
        plan = cloud.read(folder / "hybrid.json")
        tasks, local = validate(folder, plan)
        results = saved_results(folder / "results.json", tasks)
        if submit != (plan["phase"] == "prepared"):
            raise ProviderError("Use submit once for a prepared job, then resume")
        if submit and (results or any(cloud.read(folder / k / "job.json")["phase"] != "prepared"
                                      for k in plan["jobs"])):
            raise ProviderError("Existing work detected. Review the job before submission")
        use_fleet = plan.get("use_fleet") is True and endpoints is None
        if endpoints is None and not use_fleet:
            endpoints = registry() if plan.get("allow_pool") else local_registry()
        plan["phase"] = "running"
        cloud.write(folder / "hybrid.json", plan)
        cancel = threading.Event()
        states = {}

        def remote(provider):
            return advance(folder, provider, submit, wait, cancel, (calls or {}).get(provider), ledger)

        def save(key, answer, worker):
            results.setdefault(key, dict(answer=answer, worker=worker))
            cloud.write(folder / "results.json", results)

        def local_work(ids):
            pending = {key: task for key, task in tasks.items() if key in ids and key not in results}
            if pending:
                if use_fleet:
                    from fleet import fleet_dispatch
                    fleet_dispatch(pending, save, folder, cancel=cancel)
                else:
                    metered_dispatch(pending, endpoints, save, folder, cancel=cancel)

        # Keep Colab on the main thread so Ctrl+C reaches its shutdown handler.
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                local_job = pool.submit(local_work, local)
                kaggle = pool.submit(remote, "kaggle") if "kaggle" in plan["jobs"] else None
                if "colab" in plan["jobs"]:
                    states["colab"] = remote("colab")
                if kaggle:
                    states["kaggle"] = kaggle.result()
                local_job.result()
            except BaseException:
                cancel.set()
                raise

        safe, unresolved = set(), []
        for provider, state in states.items():
            ids = plan["jobs"][provider]["ids"]
            saved = saved_results(folder / provider / "results.json", {k: tasks[k] for k in ids})
            for key, row in saved.items():
                save(key, row["answer"], row["worker"])
            if state["cleanup"] in ("terminal", "released") or state["phase"] == "prepared":
                safe.update(ids)
            else:
                unresolved.append(provider)
        # Reassign only missing remote IDs with no possible running submission.
        local_work(safe)
        missing = sorted(tasks.keys() - results.keys())
        cloud.write(folder / "missing.json", missing)
        plan.update(phase="partial" if missing or unresolved else "complete",
                    pending=missing, unconfirmed=unresolved)
        cloud.write(folder / "hybrid.json", plan)
        return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    setup = sub.add_parser("prepare")
    setup.add_argument("folder", type=Path)
    setup.add_argument("tasks", type=Path)
    for name in cloud.PROVIDERS:
        setup.add_argument("--" + name, nargs="+", metavar="ID")
    setup.add_argument("--owner")
    setup.add_argument("--profile", choices=cloud.PROFILES, default="smoke")
    setup.add_argument("--seconds", type=int, default=240)
    setup.add_argument("--max-units", type=float, default=0.25)
    setup.add_argument("--colab-gpu", choices=cloud.COLAB_GPUS, default="T4")
    pool_modes = setup.add_mutually_exclusive_group()
    pool_modes.add_argument("--allow-pool", action="store_true")
    pool_modes.add_argument("--fleet", action="store_true")
    for action in ("submit", "resume", "status"):
        command = sub.add_parser(action)
        command.add_argument("folder", type=Path)
        if action != "status":
            command.add_argument("--wait", type=int, choices=range(1, 7201), metavar="SECONDS", default=120)
    args = parser.parse_args()
    folder = args.folder
    if args.action == "prepare":
        selected = {k: getattr(args, k) for k in cloud.PROVIDERS if getattr(args, k)}
        prepare(folder, args.tasks, selected, allow_pool=args.allow_pool, use_fleet=args.fleet, owner=args.owner,
                profile=args.profile, seconds=args.seconds, max_units=args.max_units,
                colab_gpu=args.colab_gpu)
    elif args.action != "status":
        run(folder, submit=args.action == "submit", wait=args.wait)
    state = cloud.read(folder / "hybrid.json")
    tasks, local = validate(folder, state)
    saved = saved_results(folder / "results.json", tasks)
    print("Local IDs:", sorted(local))
    for provider, part in state["jobs"].items():
        job = cloud.read(folder / provider / "job.json")
        print(provider, part["ids"], job["phase"], job["cleanup"])
    print(state["phase"], f"{len(saved)}/{len(tasks)}", "pending:", sorted(tasks.keys() - saved.keys()))
    return 0 if state["phase"] in ("prepared", "complete") else 2


if __name__ == "__main__":
    def interrupt(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Interrupted. Check managed sessions and use resume on this folder.", file=sys.stderr)
        sys.exit(130)
    except (OSError, ProviderError, Timeout, ValueError) as error:
        print(str(error) if isinstance(error, ProviderError) else type(error).__name__, file=sys.stderr)
        sys.exit(2)
