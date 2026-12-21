import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import boundaries, package

CLI = (
    [os.environ["HUNCH_TEST_BIN"]]
    if "HUNCH_TEST_BIN" in os.environ
    else [
        sys.executable,
        "-B",
        str(Path(__file__).resolve().parents[1] / "tools/cli.py"),
    ]
)


class Boundaries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        subprocess.run(
            [*CLI, "init", "source"], cwd=self.root, check=True, capture_output=True
        )
        recipe = json.loads((self.root / "source").read_text())
        for name in ("questions", "policy"):
            (self.root / (name + ".json")).write_text(json.dumps(recipe.pop(name)))
        (self.root / "recipe.json").write_text(json.dumps(recipe))
        (self.root / "hunch.toml").write_text(
            'package="1"\nversion="1.0.0"\nspec="0.2"\n'
        )
        self.file = self.root / "hunch.tests.json"
        self.data = dict(
            version="1",
            boundaries=[
                dict(
                    choice="billing",
                    cutoff=0.925,
                    expected=[["review", 1], ["pass", 2], ["pass", 2]],
                )
            ],
            cases=[
                dict(choice="__review__", confidence=0.99, expected=["review", 0]),
                dict(choice="__review__", confidence=0.1, expected=["review", 0]),
            ],
        )
        self.file.write_text(json.dumps(self.data))

    def check(self, code):
        result = subprocess.run(
            [*CLI, "test", ".", "--boundaries"],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        if code == 2:
            self.assertNotIn("Traceback", result.stderr)
            return {}
        return json.loads(result.stdout)

    def test_neighbors(self):
        report = self.check(0)
        self.assertEqual(report["passed"], 5)
        self.assertEqual(
            [row["confidence"] for row in report["cases"]],
            [math.nextafter(0.925, 0), 0.925, math.nextafter(0.925, 1), 0.99, 0.1],
        )

    def test_mutations(self):
        path = self.root / "policy.json"
        for edit in ("threshold", "operator", "order"):
            policy = [
                [
                    ["choice", "eq", "__review__", "review"],
                    ["confidence", "lt", 0.925, "review"],
                ],
                "pass",
            ]
            if edit == "threshold":
                policy[0][1][2] = 0.90
            if edit == "operator":
                policy[0][1][1] = "ge"
            if edit == "order":
                policy[0].reverse()
            path.write_text(json.dumps(policy))
            self.assertGreater(self.check(1)["failed"], 0)

    def test_unverified(self):
        self.file.unlink()
        report = self.check(1)
        self.assertEqual(report["status"], "unverified")
        self.assertEqual(report["passed"], 0)
        self.assertTrue(report["cases"])

    def assert_swap_rejected(self, target, replace, read):
        real_open = os.open
        swapped = False

        def swap(path, flags):
            nonlocal swapped
            if Path(path) == target:
                nofollow = getattr(os, "O_NOFOLLOW", 0)
                self.assertEqual(flags & nofollow, nofollow)
                replace(target, flags)
                swapped = True
            return real_open(path, flags)

        with patch.object(os, "open", swap):
            with self.assertRaises((ValueError, OSError)):
                read(self.root)
        self.assertTrue(swapped)

    def link_to_original(self, path, flags):
        saved = path.rename(self.root / "saved")
        path.symlink_to(saved)

    def test_sidecar_replaced_at_open(self):
        self.assert_swap_rejected(self.file, self.link_to_original, boundaries.run)

    def test_sidecar_replaced_without_nofollow(self):
        with patch.object(os, "O_NOFOLLOW", 0, create=True):
            self.assert_swap_rejected(self.file, self.link_to_original, boundaries.run)

    @unittest.skipUnless(
        hasattr(os, "mkfifo") and hasattr(os, "O_NONBLOCK"), "POSIX FIFO"
    )
    def test_sidecar_replaced_by_fifo(self):
        def fifo(path, flags):
            # Never create a FIFO if the open could block.
            self.assertTrue(flags & os.O_NONBLOCK)
            path.unlink()
            os.mkfifo(path)

        self.assert_swap_rejected(self.file, fifo, boundaries.run)

    def test_package_input_replaced_at_open(self):
        def replace(path, flags):
            saved = path.rename(self.root / "saved")
            path.write_bytes(saved.read_bytes())

        self.assert_swap_rejected(
            self.root / "policy.json", replace, package.local_files
        )

    def test_bad_sidecars(self):
        original = self.file.read_text()
        for bad in [
            original.replace("billing", "invented"),
            original.replace("0.925", "true"),
            original.replace("0.925", "0"),
            original.replace("0.925", "1"),
            original.replace('"review", 1', '"review", true'),
            '{"version":"1",' + original[1:],
            "{}",
        ]:
            self.file.write_text(bad)
            self.check(2)
        self.file.unlink()
        self.file.symlink_to("absent")
        self.check(2)
