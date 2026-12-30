"""Private, explicitly populated SQLite queue for local inference."""
import argparse
import json
import os
import signal
import sqlite3
import urllib.request
from contextlib import closing
from pathlib import Path
from threading import Event
from urllib.parse import urlparse

from filelock import FileLock, Timeout

from batch import read_tasks
from resilient_pool import atomic, registry
from usage import metered_dispatch


def connect(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "jobs.sqlite3", timeout=10)
    db.execute("""CREATE TABLE IF NOT EXISTS jobs (
        seq INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
        priority INTEGER NOT NULL CHECK(priority BETWEEN 0 AND 4),
        answer TEXT, worker TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS waiting ON jobs(priority,seq) WHERE answer IS NULL")
    return db


def enqueue(db, manifest, priority):
    with db:
        for name, task in read_tasks(manifest).items():
            payload = json.dumps(task)
            changed = db.execute("""INSERT INTO jobs(name,payload,priority) VALUES(?,?,?)
                ON CONFLICT(name) DO UPDATE SET priority=min(priority,excluded.priority)
                WHERE payload=excluded.payload""", (name, payload, priority))
            if not changed.rowcount:
                raise ValueError(f"Different content for {name}. Use a new task ID.")


def local_endpoints():
    endpoints = registry(os.getenv("WORKERS") or "gpu,npu")
    for role, ep in endpoints.items():
        url = urlparse(ep.url)
        if role not in ("gpu", "npu") or url.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("Set WORKERS=gpu,npu or select a single local device")
    return endpoints


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def drain(db, folder, endpoints, stop, watch=False):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def refill(busy, slots):
        if stop.is_set():
            return {}
        marks = ",".join("?" for _ in busy)
        rows = db.execute(f"""SELECT name,payload FROM jobs WHERE answer IS NULL
            AND name NOT IN ({marks}) ORDER BY priority,seq LIMIT ?""", (*busy, slots))
        return {name: json.loads(payload) for name, payload in rows}

    def save(name, answer, worker):
        with db:
            db.execute("UPDATE jobs SET answer=?,worker=? WHERE name=?", (answer, worker, name))

    with FileLock(str(folder / "consumer.lock"), timeout=0):
        while not stop.is_set():
            if refill([], 1):
                missing = metered_dispatch({}, endpoints, save, folder, refill=refill, opener=opener.open)
                if stop.is_set():
                    break
                if missing:
                    print("Outstanding work remains. Check endpoints and rerun.")
                    return 2
            if not watch:
                break
            stop.wait(1)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    actions = parser.add_subparsers(dest="action", required=True)
    add = actions.add_parser("add")
    add.add_argument("manifest", type=Path)
    add.add_argument("--priority", type=int, choices=range(5), default=2)
    run = actions.add_parser("run")
    run.add_argument("--watch", action="store_true")
    actions.add_parser("status")
    actions.add_parser("export")
    args = parser.parse_args()
    with closing(connect(args.folder)) as db:
        if args.action == "add":
            enqueue(db, args.manifest, args.priority)
        elif args.action == "run":
            stop = Event()
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: stop.set())
            try:
                return drain(db, args.folder, local_endpoints(), stop, args.watch)
            except Timeout:
                parser.error("A consumer already owns this queue")
        elif args.action == "export":
            results = {k: dict(worker=w, answer=a) for k,w,a in db.execute(
                "SELECT name,worker,answer FROM jobs WHERE answer IS NOT NULL")}
            atomic(args.folder / "queue-results.json", json.dumps(results, indent=2))
        done, total = db.execute("SELECT count(answer),count(*) FROM jobs").fetchone()
        print(f"{done}/{total} complete")
        for name, level in db.execute(
                "SELECT name,priority FROM jobs WHERE answer IS NULL ORDER BY priority,seq"):
            print(f"P{level} {name}")


if __name__ == "__main__":
    raise SystemExit(main())
