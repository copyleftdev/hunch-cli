import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = (
    [os.environ["HUNCH_TEST_BIN"]]
    if "HUNCH_TEST_BIN" in os.environ
    else [sys.executable, "-B", str(ROOT / "tools/cli.py")]
)


class Audit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.inputs = ["route.json", "record.json", "evidence.json"]
        for name in self.inputs:
            (self.path / name).write_bytes((ROOT / "0.2/examples" / name).read_bytes())
        self.args = ["receipt", *self.inputs, "receipt.json"]
        self.hold = [
            "holdout",
            "route.json",
            "private.json",
            "--development",
            "dev.json",
            "--ledger",
            "ledger",
        ]
        (self.path / "ledger").mkdir(mode=0o700)
        self.save("dev.json", [{"ticket": "development"}])

    def run_cli(self, *args, code=0):
        run = subprocess.run(
            [*CLI, *args], cwd=self.path, capture_output=True, text=True, timeout=8
        )
        self.assertEqual(run.returncode, code, run.stderr)
        return run.stdout + run.stderr

    def load(self, name):
        return json.loads((self.path / name).read_bytes())

    def save(self, name, data):
        (self.path / name).write_text(json.dumps(data))

    def test_receipt(self):
        self.run_cli(*self.args)
        obj = self.load("receipt.json")
        self.assertEqual(obj["decision"], ["review", 1])
        self.assertEqual(obj["model"], "fixture-1")
        self.assertEqual(
            obj["trace"][1],
            dict(
                index=1,
                slot="confidence",
                source=["queue", "confidence"],
                value=0.9,
                operator="lt",
                literal=0.925,
                matched=True,
            ),
        )
        self.assertNotIn("subscription", json.dumps(obj))
        self.run_cli(*self.args, "--verify")
        self.run_cli(*self.args, code=2)
        obj["trace"][1]["value"] = 0.95
        self.save("receipt.json", obj)
        self.run_cli(*self.args, "--verify", code=2)

    def test_fallback_and_identity(self):
        recipe = self.load("route.json")
        recipe["policy"][0][1][2] = 0.9
        self.save("route.json", recipe)
        self.run_cli(*self.args)
        obj = self.load("receipt.json")
        self.assertTrue(obj["fallback"])
        self.assertEqual(obj["decision"], ["pass", 2])
        with (self.path / "record.json").open("ab") as f:
            f.write(b" ")
        self.run_cli(*self.args, "--verify", code=2)

    def test_incomplete(self):
        self.save("evidence.json", {})
        self.run_cli(*self.args, code=2)
        self.assertFalse((self.path / "receipt.json").exists())

    def case(self, text, expected="review"):
        record = self.load("record.json")
        record["request"]["evidence"] = {"ticket": text}
        return dict(record=record, expected=expected)

    def test_retire_on_failure(self):
        self.save("private.json", [self.case("hidden"), self.case("other", "pass")])
        report = json.loads(self.run_cli(*self.hold, code=1))
        self.assertEqual((report["total"], report["mismatches"]), (2, 1))
        self.assertNotIn("hidden", str(report))
        self.save("private.json", [self.case("other")])
        self.assertIn("retired", self.run_cli(*self.hold, code=2))

    def test_separation(self):
        for cases in (
            [],
            [self.case("development")],
            [self.case("hidden")] * 2,
            [self.case("hidden", "invalid")],
        ):
            self.save("private.json", cases)
            self.run_cli(*self.hold, code=2)
        self.assertFalse(list((self.path / "ledger").iterdir()))
        self.save("private.json", [self.case("hidden")])
        self.assertEqual(json.loads(self.run_cli(*self.hold))["status"], "passed")
        self.run_cli(*self.hold, code=2)
