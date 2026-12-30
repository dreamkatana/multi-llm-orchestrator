"""Score a fixed synthetic benchmark and optionally recover misses in a new local batch."""
import argparse
import json
from pathlib import Path

from batch import read_tasks, run
from resilient_pool import atomic, local_registry, normalize

KIT = Path(__file__).parent / "benchmarks" / "v2"
SUITES = ("q3", "q12", "q30", "q30-320")


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def evaluate(folder, suite):
    if suite not in SUITES:
        raise ValueError("Unknown suite")
    expected = read_tasks(KIT / (suite + ".json"))
    if read_tasks(folder / "tasks.json") != expected:
        raise ValueError("Manifest differs from the original synthetic benchmark")
    gold = json.loads((KIT / "gabarito.json").read_text())
    path = folder / "results.json"
    results = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(results, dict) or results.keys() - expected.keys():
        raise ValueError("Unexpected results")
    success = {}
    report = {"strict": [], "normalized": [], "incorrect": [], "pending": []}
    for key in expected:
        if key not in results:
            report["pending"].append(key)
            continue
        answer = results[key]["answer"]
        for mode, transform in [("strict", str.strip), ("normalized", normalize)]:
            try:
                if canonical(json.loads(transform(answer))) == canonical(gold[key]):
                    success[key] = results[key]
                    report[mode].append(key)
                    break
            except (TypeError, ValueError):
                continue
        else:
            report["incorrect"].append(key)
    report["correct"] = len(success)
    report["total"] = len(expected)
    return success, report


def recover(source, suite, target):
    accepted, _ = evaluate(source, suite)
    endpoints = local_registry()
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    atomic(target / "tasks.json", (KIT / (suite + ".json")).read_text())
    atomic(target / "results.json", json.dumps(accepted))
    run(target, endpoints)
    return evaluate(target, suite)[1]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("suite", choices=SUITES)
    parser.add_argument("--recover-to", type=Path)
    args = parser.parse_args()
    _, summary = evaluate(args.folder, args.suite)
    print(json.dumps(summary))
    if args.recover_to:
        summary = recover(args.folder, args.suite, args.recover_to)
        print(json.dumps(summary))
    raise SystemExit(0 if summary["total"] == summary["correct"] else 2)
