"""One private SQLite queue and one scheduler across MCP clients."""
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from graphlib import TopologicalSorter
from pathlib import Path

from filelock import FileLock, Timeout

import colab_session as warm
import fleet
from capacity import under_pressure
from ide_chat import MAX_BODY, MAX_OUTPUT
from resilient_pool import local_registry, failure_kind, atomic
from routing import preference
from task_queue import connect
from usage import metered_dispatch

WEIGHTS = dict(nvidia=51, colab=25, groq=14, gpu=6, npu=4)
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")


def database(folder):
    db = connect(folder)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS goals(id TEXT PRIMARY KEY, project TEXT, workers TEXT, phase TEXT);
        CREATE TABLE IF NOT EXISTS events(name TEXT, role TEXT, preferred TEXT, started REAL,
            ended REAL, error TEXT, meta TEXT);
        CREATE TABLE IF NOT EXISTS coordinator(id TEXT PRIMARY KEY, summary TEXT);
        CREATE INDEX IF NOT EXISTS history ON events(name);
    """)
    return db


def submit(db, gid, project, tasks, workers=None, resume=False):
    policy()
    if not gid.startswith("goal-") or not ID.fullmatch(gid) or not ID.fullmatch(project):
        raise ValueError("Invalid goal or project ID")
    if not tasks and not resume:
        raise ValueError("Use job_status to inspect an existing goal")
    if len(tasks) > 64 or len(json.dumps(tasks).encode()) > MAX_BODY:
        raise ValueError("Goal submission too large")
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT project,workers,phase FROM goals WHERE id=?", (gid,)).fetchone()
        if workers is None:
            workers = json.loads(old[1]) if old else list(WEIGHTS)
        if not workers or not set(workers) <= WEIGHTS.keys():
            raise ValueError("Invalid worker selection")
        if old and (project != old[0] or set(workers) != set(json.loads(old[1]))):
            raise ValueError("Goal project and workers are immutable")
        if not old:
            if not tasks:
                raise ValueError("Unknown goal")
            db.execute("INSERT INTO goals VALUES(?,?,?,?)", (gid, project, json.dumps(workers), "running"))
        seen = set()
        added = False
        for row in tasks:
            tid, prompt = row["id"], row["prompt"]
            priority = row.get("priority", 2)
            limit = row.get("max_tokens", 512)
            if (not ID.fullmatch(tid) or tid in seen or not prompt.strip()
                    or type(priority) != int or not 0 <= priority <= 4
                    or type(limit) != int or not 1 <= limit <= MAX_OUTPUT
                    or row.get("worker") and row["worker"] not in workers):
                raise ValueError("Invalid task")
            seen.add(tid)
            preference(prompt, row.get("task_type"))
            key = gid + "/" + tid
            payload = json.dumps({k:v for k,v in row.items() if k != "priority"}, sort_keys=True)
            inserted = db.execute("INSERT OR IGNORE INTO jobs(name,payload,priority) VALUES(?,?,?)",
                                  (key, payload, priority))
            if inserted.rowcount:
                added = True
            elif not db.execute("UPDATE jobs SET priority=min(priority,?) WHERE name=? AND payload=?",
                                (priority,key,payload)).rowcount:
                raise ValueError("Changed task needs a new ID")
        graph = {k.split("/")[1]: json.loads(v).get("depends_on", []) for k,v in db.execute(
            "SELECT name,payload FROM jobs WHERE name GLOB ?", (gid+"/*",))}
        if any(d not in graph for deps in graph.values() for d in deps):
            raise ValueError("Unknown dependency")
        TopologicalSorter(graph).prepare()
        if resume or added:
            if old and old[2] == "stopped" and not resume:
                raise ValueError("Resume stopped goal explicitly")
            db.execute("UPDATE goals SET phase='running' WHERE id=?", (gid,))
        return added or resume


def start(folder):
    with FileLock(str(folder/"launch.lock")):
        try:
            with FileLock(str(folder/"consumer.lock"), timeout=0):
                with (folder/"controller.log").open("a") as log:
                    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(folder.resolve())],
                                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        except Timeout:
            pass


def record_kilo(db, stream):
    """Import one isolated Kilo run, retaining counters only."""
    ids, calls, tokens = set(), Counter(), []
    for line in stream:
        event = json.loads(line)
        part = event.get("part", {})
        if event["type"] == "step_finish" and "tokens" in part:
            tokens.append(part["tokens"])
        if event["type"] == "tool_use":
            state = part["state"]
            for tool in ("orchestrate_goal", "job_status", "job_stop"):
                if part["tool"].endswith("_" + tool):
                    ids.add(state["input"].get("job_id"))
                    calls[tool + "_" + state["status"]] += 1
    if len(ids) != 1 or not calls["orchestrate_goal_completed"]:
        raise ValueError("Expected one explicit goal per Kilo run")
    gid = ids.pop()
    summary = dict(calls=dict(calls), steps=len(tokens))
    for k in ("input", "output", "total"):
        if tokens and all(type(t.get(k)) is int for t in tokens):
            summary[k] = sum(t[k] for t in tokens)
    with db:
        if not db.execute("SELECT 1 FROM goals WHERE id=?", (gid,)).fetchone():
            raise ValueError("Unknown goal")
        db.execute("INSERT OR REPLACE INTO coordinator VALUES(?,?)", (gid,json.dumps(summary)))
    return summary


def status(db, gid, stop=False, answers=True):
    with db:
        db.execute("BEGIN IMMEDIATE" if stop else "BEGIN")
        if stop:
            db.execute("UPDATE goals SET phase='stopped' WHERE id=? AND phase='running'", (gid,))
        row = db.execute("SELECT project,phase FROM goals WHERE id=?", (gid,)).fetchone()
        if not row:
            raise ValueError("Unknown goal")
        coordinator = db.execute("SELECT summary FROM coordinator WHERE id=?", (gid,)).fetchone()
        results, pending, attempts = {}, [], []
        for key,answer,worker in db.execute("SELECT name,answer,worker FROM jobs WHERE name GLOB ?", (gid+"/*",)):
            tid = key.split("/")[1]
            if answer is None:
                pending.append(tid)
            else:
                results[tid] = dict(worker=worker)
                if answers:
                    results[tid]["answer"] = answer
        for key,role,pref,t,end,error,meta in db.execute(
                "SELECT * FROM events WHERE name GLOB ? ORDER BY started", (gid+"/*",)):
            attempts.append(dict(task=key.split("/")[1], worker=role, preferred=pref, started=t,
                                 ended=end, error=error, **json.loads(meta)))
    counts = Counter(v["worker"] for v in results.values())
    busy = Counter()
    spans = []
    for a in attempts:
        if a["ended"] and a["task"]:
            busy[a["worker"]] += a["ended"] - a["started"]
            spans.extend([(a["started"],1),(a["ended"],-1)])
    active = peak = 0
    for _,delta in sorted(spans):
        active += delta
        peak = max(active,peak)
    elapsed = max(spans)[0]-min(spans)[0] if spans else 0
    failures = [a for a in attempts if a["error"]]
    report = dict(completed=len(results), pending=pending, attempts=attempts, failures=len(failures),
                  recovered=sorted({a["task"] for a in failures} & results.keys()),
                  stolen=sum(a["task"] != "" and a["worker"] != a["preferred"] and
                             bool(a["ended"]) and not a["error"] for a in attempts),
                  distribution={k:round(100*v/len(results),2) for k,v in counts.items()},
                  busy_seconds=dict(busy), idle_in_window={k:elapsed-v for k,v in busy.items()},
                  peak_parallelism=peak, mean_parallelism=sum(busy.values())/elapsed if elapsed else None,
                  coordinator=json.loads(coordinator[0]) if coordinator else None, validated=None)
    report["startup"] = [a for a in attempts if not a["task"]]
    for event in report["startup"]:
        if event["ended"]:
            event["seconds"] = event["ended"] - event["started"]
    report["attempts"] = [a for a in attempts if a["task"]]
    for field in ("input_tokens", "output_tokens"):
        counts_reported = [a[field] for a in attempts if a.get(field) is not None]
        report[field] = sum(counts_reported) if counts_reported else None
    return dict(job_id=gid, project=row[0], phase=row[1], results=results, report=report)


def export_reports(db, folder):
    projects = {}
    for gid, project in db.execute("SELECT id,project FROM goals"):
        item = status(db, gid, answers=False)
        atomic(folder/(gid+".json"), json.dumps(item, indent=2))
        projects.setdefault(project, []).append(dict(job_id=gid, phase=item["phase"],
                                                     completed=item["report"]["completed"],
                                                     failures=item["report"]["failures"],
                                                     distribution=item["report"]["distribution"],
                                                     coordinator=item["report"]["coordinator"],
                                                     input_tokens=item["report"]["input_tokens"],
                                                     output_tokens=item["report"]["output_tokens"]))
    for project, items in projects.items():
        atomic(folder/("project-"+project+".json"), json.dumps(items, indent=2))


def prepare(folder, role):
    if role == "colab":
        path = folder.parent/"colab_warm"
        path.mkdir(mode=0o700, exist_ok=True)
        with FileLock(str(path/"colab_warm.lock"), timeout=660):
            return warm.ensure_warm(path, colab_gpu="auto")[0]
    return fleet.pool(fleet.catalog(), fleet.quota_summary()["providers"])


def infer(folder, role, ep, task):
    prompt, limit = task["prompt"], task.get("max_tokens",512)
    if role == "colab":
        result = warm.colab_warm_infer(folder.parent/"colab_warm", [prompt], max_tokens=limit,
                                        expected_session=ep["session"])["results"]["0"]
        result.pop("worker")
        return result.pop("answer"), result
    stats, answers = {}, []
    metered_dispatch({"0":(role,prompt,limit)}, {role:ep}, lambda _,a,w: answers.append(a),
                      folder, interactive=True, verbose=False, stats=stats)
    if not answers:
        raise RuntimeError("Unavailable")
    stats["0"].pop("worker")
    return answers[0], stats["0"]


def compatible(role, task):
    context = int(os.getenv(role.upper()+"_CONTEXT", 32768 if role in ("groq","nvidia") else 4096))
    return (len(task["prompt"].encode()) + task.get("max_tokens",512) + 128 <= context
            and (role != "npu" or preference(task["prompt"],task.get("task_type")) != "gpu"))


def policy():
    weights = WEIGHTS | json.loads(os.getenv("GOAL_WEIGHTS","{}"))
    if weights.keys() != WEIGHTS.keys() or any(type(v)!=int or v<=0 for v in weights.values()):
        raise ValueError("Invalid GOAL_WEIGHTS")
    for role in WEIGHTS:
        if int(os.getenv(role.upper()+"_CONTEXT", "4096")) < 1:
            raise ValueError("Invalid worker context")
    return weights


def drain(db, folder):
    weights = policy()
    quality = fleet.quality_history()
    endpoints, futures, tried, cooldown, speed = {}, {}, Counter(), Counter(), {}
    assigned = Counter()
    initialized = set()
    gateway_attempts = 0
    with db:
        db.execute("UPDATE events SET error='interrupted' WHERE ended IS NULL AND error IS NULL")
    with ThreadPoolExecutor(max_workers=len(WEIGHTS)+1) as pool:
        while True:
            for f in list(futures):
                if not f.done():
                    continue
                key, role, event, started = futures.pop(f)
                error, meta = None, dict(model=getattr(endpoints.get(role),"model",None))
                with db:
                    try:
                        value = f.result()
                        if key.endswith("/"):
                            if role == "colab":
                                endpoints[role] = value
                                meta["model"] = value["model"]
                            else:
                                endpoints.update({k:v for k,v in value.items() if k in ("groq","nvidia")})
                        else:
                            answer, meta = value
                            if not answer.strip():
                                raise ValueError("Empty")
                    except Exception as exc:
                        error = failure_kind(exc)
                        cooldown[role] = time.time()+1
                    else:
                        if not key.endswith("/"):
                            db.execute("UPDATE jobs SET answer=?,worker=? WHERE name=?", (answer,role,key))
                            speed[role] = time.time()-started
                    db.execute("UPDATE events SET ended=?,error=?,meta=? WHERE rowid=?",
                               (time.time(),error,json.dumps(meta),event))
            with db:
                db.execute("BEGIN IMMEDIATE")
                active = dict(db.execute("SELECT id,workers FROM goals WHERE phase='running'"))
                allowed = {gid:set(json.loads(v)) for gid,v in active.items()}
                busy = {v[1] for v in futures.values()}
                claimed = {v[0] for v in futures.values()}
                rows = list(db.execute("""SELECT name,payload,priority FROM jobs JOIN goals
                    ON goals.id=substr(name,1,instr(name,'/')-1)
                    WHERE phase='running' AND answer IS NULL ORDER BY priority,seq"""))
                pending = {key for key,_,_ in rows}
                if ("gateway" in initialized and gateway_attempts < 2 and "gateway" not in busy
                        and not {"groq", "nvidia"}.intersection(endpoints)
                        and cooldown["gateway"] <= time.time()):
                    initialized.remove("gateway")
                for gid, roles in allowed.items():
                    if not any(k.startswith(gid+"/") for k in pending):
                        db.execute("UPDATE goals SET phase='complete' WHERE id=?", (gid,))
                        continue
                    for role in roles:
                        source = "gateway" if role in ("groq","nvidia") else role
                        if source in initialized:
                            continue
                        initialized.add(source)
                        if source in ("gpu","npu"):
                            try:
                                endpoints.update(local_registry(source))
                            except ValueError:
                                pass
                        else:
                            if source == "gateway":
                                gateway_attempts += 1
                            t = time.time()
                            ev = db.execute("INSERT INTO events VALUES(?,?,?,?,NULL,NULL,'{}')",
                                            (gid+"/",source,source,t)).lastrowid
                            futures[pool.submit(prepare,folder,source)] = gid+"/",source,ev,t
                pressure = under_pressure() if rows else False
                cooling = False
                # Preserve priority and leave scarce compatible slots for constrained tasks.
                ready = []
                for key,raw,level in rows:
                    gid = key.split("/")[0]
                    task = json.loads(raw)
                    if key in claimed or any(gid+"/"+d in pending for d in task.get("depends_on",[])):
                        continue
                    candidates = [r for r in weights if r in allowed[gid] and r in endpoints
                                  and compatible(r,task) and tried[key,r]<2
                                  and not (pressure and level>2 and r in ("gpu","npu"))]
                    if not candidates:
                        continue
                    ready.append((level, len(candidates), key, task, candidates))
                ready.sort(key=lambda row: row[:2])
                for _, _, key, task, candidates in ready:
                    hint = preference(task["prompt"], task.get("task_type"))
                    def score(r):
                        model = getattr(endpoints[r],"model",None)
                        return (r == task.get("worker"), -tried[key,r],
                                weights[r]*(1.5 if hint==r else 1)*(1+quality.get(model,0))
                                / ((1+speed.get(r,0)/10)*(1+assigned[r])))
                    pref = task.get("worker") or max(candidates,key=score)
                    free = [r for r in candidates if r not in busy and cooldown[r]<=time.time()]
                    if not free:
                        cooling |= any(r not in busy for r in candidates)
                        continue
                    role = max(free,key=score)
                    assigned[role] += 1
                    busy.add(role)
                    tried[key,role] += 1
                    t = time.time()
                    ev = db.execute("INSERT INTO events VALUES(?,?,?,?,NULL,NULL,?)",
                                    (key,role,pref,t,json.dumps(dict(model=getattr(endpoints[role],"model",None))))).lastrowid
                    futures[pool.submit(infer,folder,role,endpoints[role],task)] = key,role,ev,t
                if (gateway_attempts == 1 and cooldown["gateway"] > time.time()
                        and any(allowed[k.split("/")[0]] & {"groq","nvidia"} for k in pending)):
                    cooling = True
                if not futures and not cooling:
                    db.execute("UPDATE goals SET phase='pending' WHERE phase='running'")
                    return
            if futures:
                wait(futures,timeout=.15,return_when=FIRST_COMPLETED)
            else:
                time.sleep(.15)


if __name__ == "__main__":
    os.umask(0o077)
    folder = Path(sys.argv[1])
    if sys.argv[2:] == ["--kilo-events"]:
        with FileLock(str(folder/"consumer.lock"), timeout=0), closing(database(folder)) as db:
            print(json.dumps(record_kilo(db, sys.stdin)))
            export_reports(db, folder)
        raise SystemExit
    with FileLock(str(folder/"consumer.lock")) as lock, closing(database(folder)) as db:
        while True:
            try:
                drain(db,folder)
            except Exception:
                with db:
                    db.execute("UPDATE goals SET phase='pending' WHERE phase='running'")
                raise
            export_reports(db,folder)
            with FileLock(str(folder/"launch.lock")):
                if not db.execute("SELECT 1 FROM goals WHERE phase='running'").fetchone():
                    lock.release()
                    break
