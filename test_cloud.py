import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cloud
import provider_cli
from cloud_runtime import gpu_plan, measure_chat, ollama_chat, preload
from resilient_pool import Endpoint
from provider_cli import ProviderError


TASKS = {"a": ("gpu","hello",15), "b": (None,"world",20)}
OK = dict(worker="gpu_0", answer="ok")


class FakeCLI:
    def __init__(self):
        self.calls = []
        self.sessions = set()
        self.status = "COMPLETE"
        self.fail = None
        self.units = 5
        self.rate = 1.8
        self.payload = {"a": OK}

    def __call__(self, *args, timeout):
        self.calls.append(args)
        if args[:2] == ("colab", "new"):
            self.sessions.add(args[3])
        if self.fail in args:
            raise ProviderError("timeout")
        if args[:2] == ("colab", "usage"):
            return (f"Current balance: {self.units} compute units\nUsage rate: "
                    f"{self.rate if self.sessions else 0}/hr\nActive assignments: {len(self.sessions)}")
        if args[:2] == ("colab", "sessions"):
            return "\n".join(f"[{s}] host | Hardware: T4" for s in self.sessions) or (
                "[colab] No active sessions found on server.")
        if args[:2] == ("colab", "stop"):
            self.sessions.remove(args[3])
        elif args[:2] == ("colab", "download"):
            self.receipt(Path(args[-1]), args[3])
        elif args[:2] == ("kaggle","quota"):
            return json.dumps([dict(resource="GPU",remaining="0.50h")])
        elif args[1:3] == ("kernels", "push"):
            files = list(Path(args[4]).iterdir())
            assert sorted(p.name for p in files) == ["kernel-metadata.json","worker.py"]
            return "Kernel version 1 successfully pushed. Please check progress"
        elif args[1:3] == ("kernels", "status"):
            return f'{args[3]} has status "KernelWorkerStatus.{self.status}"'
        elif args[1:3] == ("kernels", "output"):
            self.receipt(Path(args[5]) / "receipt.json", args[3].split("/")[1])
        return ""

    def receipt(self, path, job):
        cloud.write(path, dict(protocol=1, job=job, results=self.payload))


class ManagedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "job"
        self.fake = FakeCLI()

    def prepare(self, provider="colab"):
        cloud.prepare(provider, self.folder, TASKS, owner="user")
        return cloud.Job(self.folder, self.fake)

    def test_colab_partial_and_cleanup(self):
        job = self.prepare()
        job.submit()
        self.assertEqual(job.state["pending"], ["b"])
        self.assertEqual(job.state["cleanup"], "released")
        self.assertFalse(self.fake.sessions)
        with patch("cloud.local_registry",return_value={"gpu": object()}), patch(
                "cloud.metered_dispatch") as dispatch:
            dispatch.side_effect = lambda pending, endpoints, save, folder: save("b", "local", "gpu")
            job.fallback()
            self.assertEqual(list(dispatch.call_args.args[0]), ["b"])
        self.assertEqual(cloud.read(self.folder / "results.json")["a"]["answer"],"ok")
        self.assertEqual(job.state["pending"], [])

    def test_colab_lost_creation_reply_stops_only_owned(self):
        job = self.prepare()
        self.fake.fail = "new"
        with self.assertRaises(ProviderError):
            job.submit()
        self.assertFalse(self.fake.sessions)
        self.assertEqual(job.state["cleanup"], "released")
        with self.assertRaises(ProviderError):
            cloud.Job(self.folder, self.fake).submit()
        self.assertEqual(sum("new" in args for args in self.fake.calls),1)

    def test_stop_failure_keeps_receipt_and_warns(self):
        job = self.prepare()
        self.fake.fail = "stop"
        with self.assertRaisesRegex(ProviderError, "unconfirmed"):
            job.submit()
        self.assertEqual(job.state["cleanup"], "unconfirmed")
        self.assertTrue((self.folder / "results.json").exists())
        self.fake.fail = None
        job.stop()
        self.assertFalse(self.fake.sessions)

    def test_colab_rejects_high_rate(self):
        job = self.prepare()
        self.fake.rate = 60
        with self.assertRaises(ProviderError):
            job.submit()
        self.assertFalse(self.fake.sessions)
        self.assertFalse(any("exec" in a for a in self.fake.calls))

    def test_explicit_refusal_releases_only_after_empty_session_check(self):
        cloud.prepare("colab", self.folder, TASKS, colab_gpu="H100")
        ledger = cloud.Ledger(self.folder / "ledger")
        def refused(*args, **kwargs):
            if args[1] == "new":
                raise provider_cli.AcceleratorRefused("rejected")
            return self.fake(*args, **kwargs)
        job = cloud.Job(self.folder, refused, ledger)
        with self.assertRaises(provider_cli.AcceleratorRefused):
            job.submit()
        self.assertEqual(job.state["phase"], "rejected")
        self.assertEqual(job.state["cleanup"], "released")
        self.assertEqual(ledger.entries()[0]["confirmed"], 0)

    def test_no_quota_or_busy(self):
        job = self.prepare()
        self.fake.units = 0
        with self.assertRaises(ProviderError):
            job.submit()
        self.fake.units = 10
        self.fake.sessions.add("existing")
        with self.assertRaises(ProviderError):
            job.submit()
        self.assertEqual(job.state["phase"], "prepared")
        self.assertFalse(any(a[1] in ("stop","new") for a in self.fake.calls))

    def test_unknown_quota(self):
        for provider in ("kaggle","colab","benchmarks"):
            with self.assertRaises(ProviderError):
                provider_cli.quota(provider, lambda *a, **k: "unknown")

    def test_failed_auth(self):
        job = self.prepare("kaggle")
        self.fake.fail = "quota"
        with self.assertRaises(ProviderError):
            job.submit()
        self.assertFalse(any("push" in a for a in self.fake.calls))

    def test_tampering(self):
        job = self.prepare("kaggle")
        (self.folder/"worker.py").write_text("different")
        with self.assertRaises(ProviderError):
            job.submit()
        self.assertFalse(self.fake.calls)

    def test_kaggle_push_and_collect(self):
        job = self.prepare("kaggle")
        job.submit()
        self.assertEqual(job.state["version"], 1)
        job = cloud.Job(self.folder, self.fake)
        self.assertEqual(job.status(), "COMPLETE")
        self.assertTrue(job.ref.endswith("/1"))
        job.collect()
        self.assertEqual(job.state["phase"],"partial")
        self.fake.payload = {"a": dict(OK,answer="late"), "b": OK}
        job.collect()
        self.assertEqual(job.state["duplicate_results"],1)
        self.assertEqual(cloud.read(self.folder/"results.json")["a"], dict(OK,worker="kaggle/gpu_0"))
        self.assertEqual(job.state["phase"],"complete")

    def test_kaggle_lost_response_reconcile(self):
        job = self.prepare("kaggle")
        self.fake.fail = "push"
        with self.assertRaises(ProviderError):
            job.submit()
        job = cloud.Job(self.folder,self.fake)
        with self.assertRaises(ProviderError):
            job.submit()
        self.assertEqual(sum("push" in a for a in self.fake.calls),1)
        job.collect()
        self.assertEqual(job.state["phase"],"partial")

    def test_malformed_and_unknown_results(self):
        job = self.prepare("kaggle")
        job.submit()
        for bad in [{"c":OK},{"a":dict(OK,answer="  ")},{"a":None},{"a":dict(OK,worker="../x")}]:
            self.fake.payload = bad
            with self.assertRaises(ProviderError):
                job.collect()
            self.assertFalse((self.folder/"results.json").exists())
        self.fake.receipt(self.folder/"bad", "wrong")
        with self.assertRaises(ProviderError):
            cloud.merge(self.folder,self.folder/"bad")

    def test_durable_reservation_across_reconciliation(self):
        job = self.prepare("kaggle")
        ledger = cloud.Ledger(self.folder / "ledger")
        job.ledger = ledger
        self.fake.fail = "push"
        with self.assertRaises(ProviderError):
            job.submit()
        self.assertEqual(ledger.entries()[0]["active"], 1)
        cloud.Job(self.folder, self.fake, ledger).collect()
        self.assertEqual(ledger.entries()[0]["active"], 0)

    def test_expired_collection_and_kaggle_failure(self):
        job = self.prepare("kaggle")
        job.submit()
        self.fake.status = "ERROR"
        with self.assertRaises(ProviderError):
            job.collect()
        self.assertEqual(job.state["cleanup"], "terminal")
        self.assertFalse(any("output" in a for a in self.fake.calls))

    def test_cli_auth_output_is_not_logged(self):
        from subprocess import CompletedProcess
        with patch("provider_cli.subprocess.run", return_value=CompletedProcess(
                [], 1, "", "credentials missing: example private string")):
            with self.assertRaises(ProviderError) as caught:
                provider_cli.cli("kaggle", "quota")
            self.assertNotIn("private", str(caught.exception))

    def test_transient_status_backoff(self):
        values = [ProviderError("rate limited"), 'slug has status "KernelWorkerStatus.COMPLETE"']
        def check(*args, **kwargs):
            v = values.pop(0)
            if isinstance(v, Exception):
                raise v
            return v
        pauses = []
        self.assertEqual(provider_cli.wait_kaggle("u/test", check, 5, sleep=pauses.append), "COMPLETE")
        self.assertEqual(pauses, [2])

    def test_wait_bounded(self):
        self.fake.status = "RUNNING"
        clock = [0]
        def advance(s):
            clock[0] += s
        with self.assertRaises(ProviderError):
            provider_cli.wait_kaggle("u/test",self.fake,8,now=lambda:clock[0],sleep=advance)
        self.assertEqual(clock[0],8)
        self.assertEqual(len(self.fake.calls),3)

    def test_ollama_chat(self):
        ep = Endpoint("http://127.0.0.1:11434/api/chat", "qwen3:14b", "", 15)
        usage = {}
        payload = dict(message=dict(content="ok"), eval_count=1, prompt_eval_count=6)
        with patch("cloud_runtime.private_opener") as client:
            client.return_value.open.return_value = io.BytesIO(json.dumps(payload).encode())
            self.assertEqual(ollama_chat(ep, "probe", 22, usage, 10), "ok")
            sent = json.loads(client.return_value.open.call_args.args[0].data)
            self.assertIs(sent["think"], False)
            self.assertEqual(sent["options"]["num_predict"], 22)
            self.assertEqual(usage["prompt_tokens"], 6)

    def test_preload(self):
        with patch("cloud_runtime.private_opener") as client:
            client.return_value.open.side_effect = [
                io.BytesIO(b'{"done":true}'), io.BytesIO(b'{"models":[{"size":12,"size_vram":10}]}')]
            self.assertEqual(preload("127.0.0.1:11434", "test", lambda: 15)["vram"], 10)

    def test_remote_start_checkpoint_precedes_timeout(self):
        ep = Endpoint("http://127.0.0.1:11434/api/chat", "test", "", 15)
        report = {"attempts": []}
        states = []
        def checkpoint():
            states.append(report["attempts"][0]["state"])
        with patch("cloud_runtime.ollama_chat", side_effect=TimeoutError()) as send:
            with self.assertRaises(TimeoutError):
                measure_chat(ep, "gpu_0", "prompt", 10, report, checkpoint, lambda: 4)
        self.assertEqual(send.call_args.args[-1], 4)
        self.assertEqual(states, ["started", "failed"])
        self.assertNotIn('"prompt"', json.dumps(report))

    def test_gpu_capacity(self):
        self.assertEqual(gpu_plan([80000],5,"capacity"),[("0","gpt-oss:120b")])
        self.assertEqual(gpu_plan([40000],5,"capacity"),[("0","qwen3.6:35b")])
        self.assertEqual(gpu_plan([14913,14913],5,"capacity"),[("0,1","qwen3.6:35b")])
        self.assertEqual(gpu_plan([23010],5,"capacity"),[("0","qwen3.6:27b")])
        self.assertEqual(gpu_plan([10000],5,"capacity"),[])
        self.assertEqual(gpu_plan([6000, 14913], 3, "compact"), [("1", "qwen3:4b")])
        self.assertEqual(gpu_plan([15000,15000],2,"ollama"),
                         [("0","qwen3:14b"),("1","qwen3:8b")])
        self.assertEqual(gpu_plan([200,15000],1,"ollama"), [("1","qwen3:14b")])
        self.assertEqual(gpu_plan([15000,5000],1,"split"),[])
        self.assertEqual(gpu_plan([15000,15000],1,"split"),[("0,1","qwen3:32b")])

    def test_explicit_large_gpu_still_checks_burn_rate(self):
        cloud.prepare("colab", self.folder, TASKS, profile="capacity", colab_gpu="H100",
                      seconds=900, max_units=5)
        job = cloud.Job(self.folder, self.fake)
        self.fake.rate = 21
        with self.assertRaises(ProviderError):
            job.submit()
        self.assertTrue(any("H100" in args for args in self.fake.calls))
        self.assertFalse(any("exec" in args for args in self.fake.calls))
        self.assertFalse(self.fake.sessions)
