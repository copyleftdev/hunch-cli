import json
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch
from argparse import Namespace

from tools import project, cli

RAW = (Path(__file__).resolve().parents[1] / "0.2/examples/route.json").read_bytes()


class Project(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.fetch = self.enterContext(
            patch.object(project.package, "fetch", side_effect=self.resolve)
        )
        self.command("init", output=None)

    def resolve(self, get, address) -> tuple[dict, bytes]:
        info, _ = cli.entry(RAW)
        return dict(
            address=address,
            host="github.com",
            owner_id=1,
            repo_id=2 if address.startswith("a/") else 3,
            commit="c" * 40,
            target="d" * 40,
            recipe=info["ref"],
            artifact=info["sha256"],
            source={k: "f" * 64 for k in project.package.FILES},
        ), RAW

    def command(self, cmd, **kw):
        return project.run(
            Namespace(
                command=cmd, **({"sha256": None, "commit": None, "offline": False} | kw)
            )
        )

    def test_lifecycle(self):
        for name in ["b/r", "a/r"]:
            self.command("add", address=name + "@v1.0.0")
        rows = self.command("list")
        self.assertEqual([r["address"] for r in rows], ["a/r@1.0.0", "b/r@1.0.0"])
        self.assertNotEqual(rows[0]["path"], rows[1]["path"])
        self.fetch.reset_mock()
        self.assertEqual(self.command("install", offline=True), rows)
        self.fetch.assert_not_called()
        path = Path(rows[0]["path"])
        path.unlink()
        with self.assertRaises(ValueError):
            self.command("install", offline=True)
        self.command("install")
        self.assertEqual(path.read_bytes(), RAW)
        self.command("remove", name="b/r")
        self.assertEqual(self.command("list"), rows[:1])

    def test_pin_integrity(self):
        with self.assertRaises(ValueError):
            self.command("add", address="a/r@1.0.0", sha256="0" * 64)
        self.command("add", address="a/r@1.0.0")
        lock = Path("hunch.lock")
        before = lock.read_bytes()
        with self.assertRaises(ValueError):
            self.command("add", address="a/r@1.1.0")
        pin, raw = self.resolve(None, "a/r@1.0.0")
        for changed in [
            dict(target="0" * 40),
            dict(owner_id=4),
            dict(repo_id=9),
            dict(commit="e" * 40),
            dict(source=dict(pin["source"], **{"recipe.json": "0" * 64})),
        ]:
            self.fetch.side_effect = None
            self.fetch.return_value = pin | changed, raw
            with self.assertRaises(ValueError):
                self.command("install")
            self.assertEqual(lock.read_bytes(), before)
        path = Path(self.command("list")[0]["path"])
        path.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.command("install", offline=True)
        self.assertEqual(path.read_bytes(), b"bad")
        lock.write_text("{}")
        with self.assertRaises(ValueError):
            self.command("install")

    def test_guards(self):
        manifest = Path("hunch.project.json")
        before = manifest.read_bytes()
        Path("elsewhere").mkdir()
        Path(".hunch").symlink_to("elsewhere")
        with self.assertRaises(ValueError):
            self.command("add", address="a/r@1.0.0")
        self.assertFalse(list(Path("elsewhere").iterdir()))
        self.assertEqual(manifest.read_bytes(), before)
        data = json.loads(before)
        data["dependencies"] = {"../outside": "1.0.0"}
        manifest.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            self.command("install")
