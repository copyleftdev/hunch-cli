import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BIN = os.getenv("HUNCH_TEST_BIN")
CLI = [BIN] if BIN else [sys.executable, "-B", str(ROOT / "tools/cli.py")]


class Doctor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        recipe = json.loads((ROOT / "0.2/examples/route.json").read_bytes())
        for field in ("questions", "policy"):
            (self.root / f"{field}.json").write_text(json.dumps(recipe.pop(field)))
        (self.root / "recipe.json").write_text(json.dumps(recipe))
        (self.root / "hunch.toml").write_text(
            'package="1"\nversion="1.2.3"\nspec="0.2"\n'
        )
        self.info = self.root / "hunch.discovery.json"
        self.info.write_text(
            json.dumps(
                dict(
                    description="Compare billing tickets",
                    category="support",
                    keywords=["billing", "support", "refund-request", "refund"],
                    examples=0,
                )
            )
        )

    def doctor(self, *args, code=0):
        r = subprocess.run(
            [*CLI, "doctor", *args],
            cwd=self.root,
            env=dict(
                os.environ,
                PATH="/nonexistent",
                HUNCH_REGISTRY="https://unreachable.invalid",
            ),
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, code, r.stderr)
        if code == 2:
            self.assertEqual(r.stdout, "")
            return {}
        return json.loads(r.stdout)

    def test_phrases(self):
        report = self.doctor(
            ".",
            "--repo",
            "org/desk",
            "--query",
            "compare refund tickets",
            "--query",
            "check billing accuracy",
            "--query",
            "org/desk@1.2.3",
            "--query",
            "org/desk@1.2.30",
            "--query",
            "the",
        )
        self.assertEqual(report["redundant_keywords"], ["billing", "support", "refund"])
        self.assertEqual(report["matched"], 2)
        self.assertEqual(report["queries"][1]["missing"], ["accuracy", "check"])
        self.assertEqual(report["queries"][3]["reason"], "identity_only")
        self.assertEqual(report["queries"][4]["reason"], "no_search_terms")

    def test_overlap(self):
        meta = json.loads(self.info.read_bytes())
        meta["keywords"] = ["refund-request", "request-refund", "the"]
        self.info.write_text(json.dumps(meta))
        report = self.doctor("--strict", "--query", "refund request")
        self.assertEqual(report["redundant_keywords"], ["request-refund", "the"])
        self.assertEqual(report["matched"], 1)

    def test_legacy(self):
        self.info.unlink()
        report = self.doctor("--query", "support-route@1")
        self.assertFalse(report["metadata_present"])
        self.assertIsNone(report["address"])
        self.assertEqual(report["matched"], 1)
        self.doctor("--strict", "--query", "missing", code=1)

    def test_invalid(self):
        self.doctor("--query", " ", code=2)
        self.doctor("--repo", "../bad", code=2)
        self.info.write_text("{}")
        self.doctor(code=2)
        self.info.unlink()
        self.info.symlink_to("absent")
        self.doctor(code=2)
