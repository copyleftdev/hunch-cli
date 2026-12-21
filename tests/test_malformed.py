import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import reader

ROOT = Path(__file__).resolve().parents[1]
CLI = (
    [os.environ["HUNCH_TEST_BIN"]]
    if "HUNCH_TEST_BIN" in os.environ
    else [sys.executable, "-B", str(ROOT / "tools/cli.py")]
)


class Malformed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.recipe = json.loads((ROOT / "0.2/examples/route.json").read_bytes())
        (self.root / "hunch.toml").write_text(
            'package="1"\nversion="1.0.0"\nspec="0.2"\n'
        )
        self.save()

    def save(self):
        recipe = self.recipe.copy()
        for name in ("policy", "questions"):
            (self.root / (name + ".json")).write_text(json.dumps(recipe.pop(name)))
        (self.root / "recipe.json").write_text(json.dumps(recipe))

    def probe(self, *extra, code=0):
        p = subprocess.run(
            [*CLI, "test", ".", "--malformed", *extra],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(p.returncode, code, p.stderr)
        return json.loads(p.stdout) if not code else {}

    def test_choice(self):
        before = {f: f.read_bytes() for f in self.root.iterdir()}
        report = self.probe()
        self.assertEqual(report["status"], "passed")
        observed = {x["probe"]: x["actual"] for x in report["cases"]}
        for key in (
            "missing-confidence",
            "null-confidence",
            "negative-confidence",
            "high-confidence",
            "boolean-confidence",
            "string-confidence",
            "unknown-choice",
            "bad-total",
            "wrong-order",
        ):
            self.assertEqual(observed[key], "invalid")
        self.assertEqual(observed["absent-answer"], "incomplete")
        self.assertEqual(observed["valid"], "decision")
        self.assertEqual(before, {f: f.read_bytes() for f in self.root.iterdir()})
        self.probe("--boundaries", code=2)

    def test_mixed(self):
        self.recipe["requires"] += ["score", "noul"]
        common = dict(uses=["ticket"], instructions="Check")
        self.recipe["questions"] += [
            dict(common, id="s", kind="score", levels=["low", "high"]),
            dict(common, id="n", kind="noul", positive="yes"),
        ]
        self.recipe["bindings"]["confidence"] = ["s", "confidence"]
        self.save()
        cases = self.probe()["cases"]
        by_id = {(c["question"], c["probe"]): c["actual"] for c in cases}
        self.assertEqual(by_id["s", "absent-answer"], "incomplete")
        self.assertEqual(by_id["n", "absent-answer"], "decision")
        self.assertEqual(by_id["n", "boolean-noul"], "invalid")
        self.assertEqual(by_id["s", "high-score"], "invalid")

    def test_late_rejection(self):
        from tools import malformed

        original = reader.validate_answer

        def weakened(q, a):
            if a.get("confidence") == 2:
                return
            original(q, a)

        with patch.object(reader, "validate_answer", weakened):
            report = malformed.run(self.root)
        self.assertEqual(report["failed"], 1)

    def test_regression(self):
        from tools import malformed

        original = reader.validate_answer

        def weakened(q, a):
            if a.get("choice") == "unlisted":
                return
            original(q, a)

        with patch.object(reader, "validate_answer", weakened):
            report = malformed.run(self.root)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed"], 1)
