"""Persistent warm Colab GPU session with a local 12-hour inactivity watchdog."""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from filelock import FileLock, Timeout

import cloud
from provider_cli import (
    AcceleratorRefused,
    ProviderError,
    cli,
    colab_sessions,
    download,
    quota,
    stop_colab,
)
from quota_ledger import Ledger
from resilient_pool import atomic

ROOT = Path(__file__).resolve().parent
DEFAULT_IDLE_SECONDS = 12 * 60 * 60


def _base_bundle() -> str:
    return "\n".join((ROOT / name).read_text(encoding="utf-8")
                     for name in ("resilient_pool.py", "cloud_runtime.py"))


def render_bootstrap(session_name: str) -> str:
    return _base_bundle() + f"""

def _warm_bootstrap(session_name):
    started = time.monotonic()
    receipt = Path("/content/receipt.json")
    work = Path("/content/.llm_warm_ollama")
    host = "127.0.0.1:11434"
    report = dict(protocol=1, job=session_name, stage="init", models={{}}, devices=[], results={{}})

    info = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=name,memory.free", "--format=csv,noheader,nounits"],
        text=True, timeout=15)
    for row in info.splitlines():
        name, free = row.rsplit(",", 1)
        report["devices"].append(dict(name=name.strip(), free_mib=int(free)))

    try:
        with private_opener().open(f"http://{{host}}/api/ps", timeout=2) as resp:
            models = json.load(resp).get("models") or []
        if models:
            model = models[0]["name"]
            report.update(stage="ready", model=model, models={{"gpu_0": model}},
                          reused_daemon=True, elapsed_s=round(time.monotonic() - started, 3))
            atomic(receipt, json.dumps(report))
            print("warm_ready:", model, flush=True)
            return
    except OSError:
        pass

    plans = gpu_plan([d["free_mib"] for d in report["devices"]], 1, "capacity")
    if not plans:
        raise RuntimeError("No compatible GPU memory for capacity warm session")
    devices, model = plans[0]

    work.mkdir(parents=True, exist_ok=True)
    binary = str(work / "bin" / "ollama")
    if not Path(binary).is_file():
        print("stage: install_ollama", flush=True)
        t0 = time.monotonic()
        binary = install_ollama(work, lambda: 420)
        report["install_s"] = round(time.monotonic() - t0, 3)

    env = dict(os.environ, CUDA_VISIBLE_DEVICES=devices, OLLAMA_HOST=host,
               OLLAMA_MODELS=str(work / "models"), OLLAMA_NO_CLOUD="1",
               OLLAMA_CONTEXT_LENGTH="8192", OLLAMA_NUM_PARALLEL="1",
               OLLAMA_KEEP_ALIVE="-1", OLLAMA_LOAD_TIMEOUT="5m")
    if "," in devices:
        env["OLLAMA_SCHED_SPREAD"] = "1"

    version_ok = False
    try:
        with private_opener().open(f"http://{{host}}/api/version", timeout=2):
            version_ok = True
    except OSError:
        pass

    if not version_ok:
        print("stage: start_daemon", flush=True)
        log_handle = (work / "ollama.log").open("a", encoding="utf-8")
        subprocess.Popen([binary, "serve"], env=env, stdin=subprocess.DEVNULL,
                         stdout=log_handle, stderr=subprocess.STDOUT, start_new_session=True)
        for _ in range(60):
            try:
                with private_opener().open(f"http://{{host}}/api/version", timeout=2):
                    break
            except OSError:
                time.sleep(1)
        else:
            raise TimeoutError("Ollama warm daemon failed to start")

    print("stage: pull_model", model, flush=True)
    t_pull = time.monotonic()
    subprocess.run([binary, "pull", model], env=env, check=True, timeout=420,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    report["pull_s"] = round(time.monotonic() - t_pull, 3)

    print("stage: preload_vram", model, flush=True)
    t_load = time.monotonic()
    body = json.dumps(dict(model=model, stream=False, keep_alive=-1)).encode()
    req = urllib.request.Request(f"http://{{host}}/api/generate", body,
                                 {{"Content-Type": "application/json"}})
    with private_opener().open(req, timeout=300) as resp:
        if not json.load(resp).get("done"):
            raise RuntimeError("Warm preload failed")
    with private_opener().open(f"http://{{host}}/api/ps", timeout=5) as resp:
        resident = json.load(resp)["models"][0]

    report.update(
        stage="ready",
        model=model,
        models={{"gpu_0": model}},
        load_s=round(time.monotonic() - t_load, 3),
        vram=resident.get("size_vram"),
        size=resident.get("size"),
        elapsed_s=round(time.monotonic() - started, 3),
    )
    atomic(receipt, json.dumps(report))
    print("warm_ready:", model, flush=True)


_warm_bootstrap({session_name!r})
"""


def render_infer(session_name: str, req_id: str, prompts: dict[str, tuple[str, int]],
                 fallback_model: str) -> str:
    return _base_bundle() + f"""

def _warm_infer(session_name, req_id, tasks, fallback_model):
    host = "127.0.0.1:11434"
    receipt = Path("/content/receipt.json")
    model = fallback_model
    try:
        with private_opener().open(f"http://{{host}}/api/ps", timeout=5) as resp:
            loaded = json.load(resp).get("models") or []
            if loaded:
                model = loaded[0]["name"]
    except OSError:
        pass

    results = {{}}
    attempts = []
    for key, (prompt, limit) in tasks.items():
        t0 = time.monotonic()
        payload = dict(
            model=model,
            messages=[dict(role="user", content=prompt)],
            options=dict(num_predict=limit, temperature=0.1),
            think="low" if model.startswith("gpt-oss:") else False,
            keep_alive=-1,
            stream=False,
        )
        req = urllib.request.Request(f"http://{{host}}/api/chat", json.dumps(payload).encode(),
                                     {{"Content-Type": "application/json"}})
        with private_opener().open(req, timeout=240) as resp:
            body = json.load(resp)
        answer = normalize(body["message"]["content"])
        elapsed = round(time.monotonic() - t0, 6)
        in_tok = body.get("prompt_eval_count")
        out_tok = body.get("eval_count")
        results[key] = dict(worker="gpu_0", answer=answer)
        attempts.append(dict(key=key, model=model, seconds=elapsed,
                             input_tokens=in_tok, output_tokens=out_tok))
        print("done:", key, elapsed, flush=True)

    report = dict(protocol=1, job=session_name, req_id=req_id, model=model,
                  results=results, attempts=attempts)
    atomic(receipt, json.dumps(report))


_warm_infer({session_name!r}, {req_id!r}, {prompts!r}, {fallback_model!r})
"""


def _session_path(folder: Path) -> Path:
    return folder / "session.json"


def read_session(folder: Path) -> dict[str, Any] | None:
    path = _session_path(folder)
    if not path.is_file() or path.is_symlink():
        return None
    return cloud.read(path)


def _write_session(folder: Path, state: dict[str, Any]) -> None:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    cloud.write(_session_path(folder), state)


def _watchdog_alive(pid: Any, folder: Path) -> bool:
    if type(pid) is not int or pid <= 1:
        return False
    proc = Path(f"/proc/{pid}")
    if proc.is_dir():
        try:
            stat = (proc / "stat").read_text(encoding="utf-8")
            if stat.rsplit(")", 1)[1].split()[0] == "Z":
                return False
            cmdline = (proc / "cmdline").read_bytes().decode("utf-8", errors="replace").split("\x00")
            return any("colab_session.py" in a for a in cmdline) and str(folder) in cmdline
        except (OSError, IndexError):
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _spawn_watchdog(folder: Path) -> int:
    options = (dict(creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
               if os.name == "nt" else dict(start_new_session=True))
    log_path = folder / "watchdog.log"
    cmd = [sys.executable, "-u", str(Path(__file__).resolve()), "--watchdog", str(folder)]
    with log_path.open("a", encoding="utf-8") as log:
        child = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, **options)
    return child.pid


def _stop_watchdog(state: dict[str, Any], folder: Path) -> None:
    pid = state.get("watchdog_pid")
    if _watchdog_alive(pid, folder):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def warm_status(folder: Path, *, call=None, check_remote: bool = False) -> dict[str, Any]:
    state = read_session(folder)
    if state is None:
        return dict(active=False, phase="none")
    now = time.time()
    remaining = max(0, int(round((state.get("expires_at") or 0) - now)))
    active = state.get("phase") == "ready" and state.get("cleanup") != "released"
    remote_present = None
    if check_remote and active:
        try:
            remote_present = state["session"] in colab_sessions(call or cli)
            if not remote_present:
                active = False
        except ProviderError:
            remote_present = None
    return dict(
        active=active,
        session=state.get("session"),
        phase=state.get("phase"),
        cleanup=state.get("cleanup"),
        colab_gpu=state.get("colab_gpu"),
        model=state.get("model"),
        idle_timeout_seconds=state.get("idle_timeout_seconds"),
        idle_remaining_seconds=remaining if active else 0,
        setup_seconds=state.get("setup_seconds"),
        remote_present=remote_present,
        watchdog_running=_watchdog_alive(state.get("watchdog_pid"), folder),
    )


def stop_warm(folder: Path, *, reason: str = "stopped", call=None, ledger: Ledger | None = None) -> dict[str, Any]:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with FileLock(str(folder / "colab_warm.lock"), timeout=60):
        return _stop_warm_locked(folder, reason=reason, call=call, ledger=ledger)


def _stop_warm_locked(folder, *, reason="stopped", call=None, ledger=None):
    runner = call or cli
    managed = call is None
    state = read_session(folder)
    if state is None:
        return dict(action="no_session", cleanup="not_started")
    if reason == "expired_idle" and (state.get("phase") != "ready"
                                     or time.time() < (state.get("expires_at") or 0)):
        return dict(action="not_expired")
    if state.get("cleanup") == "released":
        return dict(action="already_released", session=state["session"], cleanup="released")
    name = state["session"]
    stop_colab(name, runner)
    if reason != "expired_idle":
        _stop_watchdog(state, folder)
    if managed and ledger is None:
        ledger = Ledger()
    if ledger is not None:
        ledger.close(name)
    balance_after = None
    try:
        balance_after = quota("colab", runner)
    except ProviderError:
        pass
    state.update(phase=reason, cleanup="released", stopped_at=time.time(),
                 balance_after=balance_after)
    _write_session(folder, state)
    return dict(action="stopped_and_released", session=name, phase=reason,
                cleanup="released", balance_after=balance_after)


def ensure_warm(
    folder: Path,
    *,
    colab_gpu: str = "T4",
    idle_timeout_seconds: int = DEFAULT_IDLE_SECONDS,
    max_units: float = 4.5,
    call=None,
    ledger: Ledger | None = None,
    spawn_watchdog: bool = True,
) -> tuple[dict[str, Any], bool]:
    """Ensure a warm Colab session is ready. Returns (state, warm_reused). Caller holds lock."""
    if colab_gpu == "auto":
        order = os.getenv("GOAL_GPUS", "H100,A100,G4,L4,T4").split(",")
        if len(set(order)) != len(order) or not set(order) <= set(cloud.COLAB_GPUS):
            raise ValueError("Invalid GOAL_GPUS")
        previous = read_session(folder)
        if previous and previous.get("cleanup") != "released":
            runner = call or cli
            sessions = colab_sessions(runner)
            if previous["session"] not in sessions and not sessions and not quota("colab", runner)["active"]:
                if ledger is not None or call is None:
                    (ledger if ledger is not None else Ledger()).close(previous["session"])
                previous.update(phase="absent", cleanup="released", stopped_at=time.time())
                _write_session(folder, previous)
            elif previous["phase"] != "ready" or previous["session"] not in sessions:
                raise ProviderError("Reconcile pending Colab assignment first")
            else:
                order = [previous["colab_gpu"]]
        for gpu in order:
            try:
                return ensure_warm(folder, colab_gpu=gpu, idle_timeout_seconds=idle_timeout_seconds,
                                   max_units=max_units, call=call, ledger=ledger, spawn_watchdog=spawn_watchdog)
            except AcceleratorRefused:
                if read_session(folder)["cleanup"] != "released":
                    raise
        raise ProviderError("No requested Colab accelerator available")
    if colab_gpu not in cloud.COLAB_GPUS:
        raise ValueError(f"Unsupported colab_gpu: {colab_gpu}")
    if type(idle_timeout_seconds) is not int or not 60 <= idle_timeout_seconds <= 43200:
        raise ValueError("idle_timeout_seconds must be between 60 and 43200 (12 hours)")
    if not 0 < max_units <= 100:
        raise ValueError("Invalid max_units ceiling")

    runner = call or cli
    managed = call is None
    if managed and ledger is None:
        ledger = Ledger()

    existing = read_session(folder)
    sessions = colab_sessions(runner)
    if (existing and existing.get("phase") == "ready" and existing.get("cleanup") != "released"
            and existing.get("session") in sessions):
        if existing.get("colab_gpu") != colab_gpu:
            raise ProviderError(
                f"Warm Colab session {existing['session']} is active on {existing.get('colab_gpu')}; "
                "stop it first before switching GPU type"
            )
        now = time.time()
        existing.update(
            idle_timeout_seconds=idle_timeout_seconds,
            last_activity=now,
            expires_at=now + idle_timeout_seconds,
        )
        if spawn_watchdog and not _watchdog_alive(existing.get("watchdog_pid"), folder):
            existing["watchdog_pid"] = _spawn_watchdog(folder)
        _write_session(folder, existing)
        return existing, True

    # Reconcile any stale local reservation whose remote session already disappeared.
    if existing and existing.get("cleanup") != "released" and existing.get("session") not in sessions:
        if ledger is not None:
            ledger.close(existing["session"])
        existing.update(phase="absent", cleanup="released", stopped_at=time.time())
        _write_session(folder, existing)

    budget = quota("colab", runner)
    if budget["units"] < max_units or budget["active"] or sessions:
        raise ProviderError("Insufficient Colab balance or an unmanaged Colab session is already active")

    session_name = "llm-warm-" + uuid4().hex[:12]
    if ledger is not None:
        ledger.reserve(session_name, "colab", max_units, budget)

    started = time.monotonic()
    now = time.time()
    state: dict[str, Any] = dict(
        session=session_name,
        colab_gpu=colab_gpu,
        model="qwen3:14b",
        phase="starting",
        cleanup="unconfirmed",
        idle_timeout_seconds=idle_timeout_seconds,
        max_units=max_units,
        created_at=now,
        last_activity=now,
        expires_at=now + idle_timeout_seconds,
        balance_before=budget,
        watchdog_pid=None,
    )
    _write_session(folder, state)

    created = False
    try:
        runner("colab", "new", "-s", session_name, "--gpu", colab_gpu,
               timeout=180 if colab_gpu == "A100" else 90)
        created = True
        bootstrap_file = folder / "bootstrap.py"
        atomic(bootstrap_file, render_bootstrap(session_name))
        runner("colab", "exec", "-s", session_name, "--timeout", "600",
               "-f", str(bootstrap_file), timeout=620)
        archive = folder / "downloads" / uuid4().hex
        receipt_path = download("colab", session_name, archive, runner)
        receipt = cloud.read(receipt_path)
        if receipt.get("job") != session_name:
            raise ProviderError("Mismatched warm Colab bootstrap receipt")
        now_ready = time.time()
        state.update(
            phase="ready",
            model=receipt.get("model") or "qwen3:14b",
            devices=receipt.get("devices") or [],
            setup_seconds=round(time.monotonic() - started, 3),
            last_activity=now_ready,
            expires_at=now_ready + idle_timeout_seconds,
        )
        if spawn_watchdog:
            _write_session(folder, state)
            state["watchdog_pid"] = _spawn_watchdog(folder)
        _write_session(folder, state)
        return state, False
    except AcceleratorRefused:
        state.update(phase="rejected")
        if not colab_sessions(runner) and not quota("colab", runner)["active"]:
            if ledger is not None:
                ledger.close(session_name, actual=0)
            state.update(cleanup="released")
        _write_session(folder, state)
        raise
    except BaseException:
        if created or session_name in colab_sessions(runner):
            try:
                stop_colab(session_name, runner)
                state.update(phase="failed", cleanup="released", stopped_at=time.time())
                if ledger is not None:
                    ledger.close(session_name)
            except ProviderError:
                state.update(phase="failed", cleanup="verify_assignments")
        elif state["phase"] == "rejected" and not quota("colab", runner)["active"]:
            state.update(cleanup="released", stopped_at=time.time())
            if ledger is not None:
                ledger.close(session_name, actual=0)
        _write_session(folder, state)
        raise


def colab_warm_infer(
    folder: Path,
    prompts: list[str],
    *,
    max_tokens: int = 1024,
    colab_gpu: str = "T4",
    idle_timeout_seconds: int = DEFAULT_IDLE_SECONDS,
    max_units: float = 4.5,
    call=None,
    ledger: Ledger | None = None,
    spawn_watchdog: bool = True,
    expected_session: str | None = None,
) -> dict[str, Any]:
    """Run prompts on a persistent warm Colab GPU session (booting on first call, instant thereafter)."""
    runner = call or cli
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    started_total = time.monotonic()

    with FileLock(str(folder / "colab_warm.lock"), timeout=660):
        if expected_session:
            current = read_session(folder)
            if (not current or current["session"] != expected_session or current["phase"] != "ready"
                    or expected_session not in colab_sessions(runner)):
                raise ProviderError("Warm session ended")
            state, warm_reused = current, True
            idle_timeout_seconds = current["idle_timeout_seconds"]
        else:
            state, warm_reused = ensure_warm(
                folder, colab_gpu=colab_gpu, idle_timeout_seconds=idle_timeout_seconds,
                max_units=max_units, call=call, ledger=ledger, spawn_watchdog=spawn_watchdog)
        session_name = state["session"]
        req_id = "req-" + uuid4().hex[:10]
        tasks = {str(i): (p, max_tokens) for i, p in enumerate(prompts)}
        script_path = folder / f"{req_id}.py"
        atomic(script_path, render_infer(session_name, req_id, tasks, state["model"]))
        t_req = time.monotonic()
        try:
            runner("colab", "exec", "-s", session_name, "--timeout", "300",
                   "-f", str(script_path), timeout=max(320, 120 * len(prompts)))
            archive = folder / "downloads" / uuid4().hex
            receipt_path = download("colab", session_name, archive, runner)
            receipt = cloud.read(receipt_path)
        finally:
            script_path.unlink(missing_ok=True)

        if (receipt.get("job") != session_name or (expected_session and receipt.get("req_id") != req_id)
                or not isinstance(receipt.get("results"), dict)):
            raise ProviderError("Invalid warm Colab inference receipt")

        req_elapsed = round(time.monotonic() - t_req, 6)
        model = receipt.get("model") or state["model"]
        attempts_by_key = {
            str(a.get("key")): a for a in (receipt.get("attempts") or []) if isinstance(a, dict)
        }
        results: dict[str, dict[str, Any]] = {}
        missing: list[str] = []
        for key in tasks:
            entry = receipt["results"].get(key)
            if isinstance(entry, dict) and isinstance(entry.get("answer"), str) and entry["answer"].strip():
                att = attempts_by_key.get(key, {})
                sec = att.get("seconds") if isinstance(att.get("seconds"), (int, float)) else round(req_elapsed / len(tasks), 6)
                in_tok = att.get("input_tokens") if type(att.get("input_tokens")) is int else None
                out_tok = att.get("output_tokens") if type(att.get("output_tokens")) is int else None
                results[key] = dict(
                    worker="colab",
                    model=model,
                    answer=entry["answer"],
                    seconds=sec,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                )
            else:
                missing.append(key)

        now = time.time()
        state.update(
            model=model,
            last_activity=now,
            expires_at=now + idle_timeout_seconds,
        )
        _write_session(folder, state)

        in_vals = [r["input_tokens"] for r in results.values() if r["input_tokens"] is not None]
        out_vals = [r["output_tokens"] for r in results.values() if r["output_tokens"] is not None]
        return dict(
            session_id=session_name,
            colab_gpu=state["colab_gpu"],
            warm_reused=warm_reused,
            idle_timeout_seconds=idle_timeout_seconds,
            idle_expires_in_seconds=idle_timeout_seconds,
            results=results,
            pending=missing,
            metrics=dict(
                elapsed_seconds=round(time.monotonic() - started_total, 6),
                setup_seconds=0.0 if warm_reused else state.get("setup_seconds", 0.0),
                request_seconds=round(sum(r["seconds"] or 0.0 for r in results.values()), 6),
                input_tokens=sum(in_vals) if in_vals else None,
                output_tokens=sum(out_vals) if out_vals else None,
                workers_used=["colab"] if results else [],
                models_used=[model] if results else [],
            ),
        )


def run_watchdog(folder: Path, *, poll_seconds: float = 15.0) -> int:
    while True:
        state = read_session(folder)
        if not state or state.get("phase") != "ready" or state.get("cleanup") == "released":
            return 0
        expires_at = state.get("expires_at") or 0
        remaining = expires_at - time.time()
        if remaining <= 0:
            try:
                result = stop_warm(folder, reason="expired_idle")
                if result["action"] == "not_expired":
                    continue
            except (Timeout, ProviderError):
                time.sleep(15.0)
                continue
            return 0
        time.sleep(min(poll_seconds, max(0.5, remaining)))


def prepare_warm(folder: Path, *, replace_with_a100: bool = False) -> tuple[dict[str, Any], bool]:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with FileLock(str(folder / "colab_warm.lock"), timeout=660):
        if replace_with_a100:
            current = read_session(folder)
            if (current and current["phase"] == "ready" and current["cleanup"] != "released"
                    and current["session"] in colab_sessions(cli)):
                names = [device["name"] for device in current.get("devices", []) if device.get("name")]
                if not names:
                    raise ProviderError("Cannot verify the accelerator on the current session")
                if any(re.search(r"\bA100\b", name, re.IGNORECASE) for name in names):
                    return ensure_warm(folder, colab_gpu=current["colab_gpu"])
                _stop_warm_locked(folder)
        return ensure_warm(folder, colab_gpu="auto")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--watchdog", type=Path)
    actions.add_argument("--prepare", type=Path)
    args = parser.parse_args()
    if args.watchdog:
        return run_watchdog(args.watchdog.resolve())
    try:
        state, reused = prepare_warm(args.prepare.resolve(), replace_with_a100=True)
    except (ProviderError, Timeout, ValueError) as exc:
        print(f"Colab startup unavailable: {exc}", file=sys.stderr)
        return 1
    if reused:
        print("Colab already has an A100. Keeping the current session.")
        return 0
    devices = ", ".join(device["name"] for device in state.get("devices", []) if device.get("name"))
    print(f"Colab ready ({devices or state['colab_gpu']}, {state['model']}, "
          f"{state['idle_timeout_seconds']} s inactivity timeout).")
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    sys.exit(main())
