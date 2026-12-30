import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from quality import KIT, evaluate, recover


class QualityTests(unittest.TestCase):
    def test_selective_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            tasks = (KIT / "q3.json").read_text()
            (folder / "tasks.json").write_text(tasks)
            gold = json.loads((KIT/"gabarito.json").read_text())
            sample = {"q01":{"worker":"colab","answer":"```json\n"+json.dumps(gold["q01"])+"\n```"},
                      "q02":{"worker":"colab","answer":json.dumps(dict(gold["q02"],alert=0))}}
            (folder / "results.json").write_text(json.dumps(sample))
            result = evaluate(folder, "q3")[1]
            self.assertEqual(result["normalized"], ["q01"])
            self.assertEqual(result["incorrect"], ["q02"])
            self.assertEqual(result["pending"], ["q03"])
            def simulate(pending, endpoints, save, dest):
                self.assertEqual(set(pending), {"q02", "q03"})
                for key in pending:
                    save(key, json.dumps(gold[key]), "gpu")
            with patch("quality.local_registry",return_value={"gpu":object()}), patch(
                    "batch.metered_dispatch",side_effect=simulate):
                self.assertEqual(recover(folder, "q3", folder/"local")["correct"],3)
            self.assertEqual(json.loads((folder/"results.json").read_text()),sample)
            with self.assertRaises(ValueError):
                evaluate(folder,"q12")
