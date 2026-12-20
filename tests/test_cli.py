import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "0.2/examples"


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.registry = self.home / "registry"

    def cli(self, *args, err=False) -> Any:
        command = (
            [os.environ["HUNCH_TEST_BIN"]]
            if "HUNCH_TEST_BIN" in os.environ
            else [sys.executable, ROOT / "tools/cli.py"]
        )
        p = subprocess.run(
            [*command, "--registry", self.registry, *args],
            cwd=self.home,
            capture_output=True,
            text=True,
        )
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(p.returncode, 2 if err else 0, p.stderr or p.stdout)
        return p.stderr if err else json.loads(p.stdout)

    def test_project(self):
        self.cli("init", "--project")
        self.assertFalse((self.home / "recipe.json").exists())
        self.assertEqual(self.cli("list"), [])
        self.assertEqual(self.cli("install", "--offline"), [])
        self.cli("init", "--project", err=True)
        self.cli("add", "../bad@1.0.0", err=True)
        self.cli("install", "--commit", "bad", err=True)
        self.cli("remove", "a/b", err=True)
        self.assertEqual(self.cli("init")["ref"], "support-route@1")

    def test_exchange(self):
        raw = (EX / "route.json").read_bytes()
        a = self.cli("publish", EX / "route.json")
        self.assertEqual(a["ref"], "support-route@1")
        self.assertEqual(self.cli("search", "billing"), [a])
        self.cli("pull", a["ref"], "copy.json", "--sha256", a["sha256"])
        self.assertEqual((self.home / "copy.json").read_bytes(), raw)
        self.cli("pull", a["ref"], "copy.json", err=True)
        self.cli("pull", a["ref"], "wrong.json", "--sha256", "0" * 64, err=True)
        self.assertFalse((self.home / "wrong.json").exists())
        self.cli("publish", EX / "route.json", err=True)
        self.assertEqual(
            self.cli("inspect", "copy.json")["policy"], json.loads(raw)["policy"]
        )
        self.assertEqual(self.cli("validate", "copy.json")["spec"], "0.2")

    def test_decisions(self):
        self.cli("init", "first.json")
        self.cli("init", "first.json", err=True)
        first = (self.home / "first.json").read_bytes()
        self.assertEqual(first, (EX / "route.json").read_bytes())
        (self.home / "next.json").write_bytes(
            first.replace(b"0.925", b"0.90").replace(
                b'"revision":"1"', b'"revision":"2"'
            )
        )
        inputs = [EX / "record.json", EX / "evidence.json"]
        self.assertEqual(self.cli("replay", "first.json", *inputs), ["review", 1])
        self.assertEqual(
            self.cli("compare", "first.json", "next.json", *inputs),
            {"before": ["review", 1], "after": ["pass", 2], "changed": True},
        )
        (self.home / "other.json").write_text("{}")
        self.assertEqual(
            self.cli("replay", "first.json", inputs[0], "other.json"),
            ["incomplete", -1],
        )
        self.cli("replay", "first.json", "other.json", inputs[1], err=True)

    def test_snapshot(self):
        self.cli("publish", EX / "route.json")
        self.cli("export", "index.json")
        self.registry = self.home / "index.json"
        self.assertNotIn("billed twice", self.registry.read_text())
        self.cli("pull", "support-route@1", "recipe.json")
        self.assertEqual(
            (self.home / "recipe.json").read_bytes(), (EX / "route.json").read_bytes()
        )
        self.registry.write_text(self.registry.read_text().replace("0.925", "0.800"))
        self.cli("search", err=True)

    def test_registry_guards(self):
        for name in ["record.json", "evidence.json"]:
            self.cli("publish", EX / name, err=True)
        path = self.home / "bad.json"
        for change in [
            {"metadata": {"answers": {}}},
            {"id": "../escape"},
            {"spec": "0.3"},
            {"bindings": {}},
        ]:
            path.write_text(
                json.dumps(json.loads((EX / "route.json").read_bytes()) | change)
            )
            self.cli("publish", path, err=True)
        self.assertEqual(self.cli("search"), [])
        self.registry = "https://example.invalid/registry.json"
        self.cli("publish", EX / "route.json", err=True)
        self.assertFalse((self.home / "https:").exists())

    def test_packages(self):
        self.registry = "https://unreachable.invalid/"
        base = json.loads((EX / "route.json").read_text())
        for key in ["policy", "questions"]:
            (self.home / (key + ".json")).write_text(json.dumps(base.pop(key)))
        (self.home / "recipe.json").write_text(json.dumps(base))
        (self.home / "hunch.toml").write_text(
            'package="1"\nversion="1.0.0"\nspec="0.2"'
        )
        self.assertEqual(self.cli("build", ".", "built.json")["ref"], "support-route@1")
        self.cli("build", ".", "built.json", err=True)
        (self.home / "policy.json").unlink()
        (self.home / "policy.json").symlink_to("recipe.json")
        self.assertIn("regular", self.cli("build", ".", "bad", err=True))
        self.assertIn(
            "package address", self.cli("install", "../route@1.0.0", "bad", err=True)
        )
