"""Finite, resumable JSON batches. One local coordinator per run directory."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from resilient_pool import atomic, registry
from usage import metered_dispatch
from routing import preference


def read_tasks(path):
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a non-empty JSON list")
    tasks = {}
    for row in rows:
        key = row["id"]
        prompt = row["prompt"]
        limit = row.get("max_tokens", 512)
        if not isinstance(key, str) or not key or key in tasks:
            raise ValueError("Task IDs must be unique non-empty strings")
        if not isinstance(prompt, str) or not prompt.strip() or type(limit) != int or limit < 1:
            raise ValueError("Invalid prompt or token limit")
        role = preference(prompt, row.get("task_type"), row.get("worker"))
        if role is not None and (not isinstance(role, str) or not role.replace("_", "").isalnum()):
            raise ValueError("Invalid worker preference")
        tasks[key] = (role, prompt, limit)
    return tasks


def saved_results(path, tasks):
    results = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(results, dict) or results.keys() - tasks.keys():
        raise ValueError("Unexpected result IDs")
    for row in results.values():
        if (not isinstance(row, dict) or not isinstance(row.get("worker"), str)
                or not row["worker"].strip() or not isinstance(row.get("answer"), str)
                or not row["answer"].strip()):
            raise ValueError("Empty or invalid saved result")
    return results


def run(folder, endpoints=None, *, use_fleet=False):
    import filelock
    with filelock.FileLock(str(folder / "run.lock"), timeout=0):
        if (folder / "hybrid.json").exists() or (folder / "job.json").exists():
            raise ValueError("Use the owning cloud or hybrid controller to resume this job")
        tasks = read_tasks(folder / "tasks.json")
        path = folder / "results.json"
        done = saved_results(path, tasks)
        pending = {key: t for key, t in tasks.items() if key not in done}
        mode = folder / "fleet.json"
        use_fleet = use_fleet or mode.is_file()
        if use_fleet and not mode.exists():
            if done:
                raise ValueError("Choose fleet mode before saving answers in a new batch")
            atomic(mode, '{"pool": "reviewed"}\n')

        def save(key, answer, role):
            done[key] = dict(worker=role, answer=answer)
            atomic(path, json.dumps(done, indent=2, ensure_ascii=False))

        if pending:
            if use_fleet:
                from fleet import fleet_dispatch
                missing = fleet_dispatch(pending, save, folder)
            else:
                missing = metered_dispatch(pending, endpoints if endpoints is not None else registry(), save, folder)
            if missing:
                print("Unresolved:", missing, flush=True)
                return 2
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--tasks", type=Path, help="New run only")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--fleet", action="store_true", help="Use the reviewed local and free OmniRoute pool")
    args = parser.parse_args()
    folder = args.folder.resolve()
    manifest = folder / "tasks.json"
    if args.tasks:
        read_tasks(args.tasks)
        folder.mkdir(parents=True, mode=0o700, exist_ok=False)
        atomic(manifest, args.tasks.read_text(encoding="utf-8"))
    tasks = read_tasks(manifest)
    if args.status:
        path = folder / "results.json"
        done = saved_results(path, tasks)
        print(f"{len(done)}/{len(tasks)} complete. Pending:", sorted(tasks.keys() - done.keys()))
        return 0
    if args.background:
        options = (dict(creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
                   if os.name == "nt" else dict(start_new_session=True))
        with (folder / "worker.log").open("a", encoding="utf-8") as log:
            command = [sys.executable, "-u", str(Path(__file__).resolve()), str(folder)]
            if args.fleet:
                command.append("--fleet")
            child = subprocess.Popen(command,
                                     stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                     **options)
        print(f"PID {child.pid}, log {folder / 'worker.log'}")
        return 0
    return run(folder, use_fleet=args.fleet)


if __name__ == "__main__":
    sys.exit(main())
