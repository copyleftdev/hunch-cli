import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tools import package as p

RAW = b"[]"
INFO = dict(
    description="Check CLI help", keywords=["help"], category="docs", examples=1
)
DIGEST = hashlib.sha256(RAW).hexdigest()


class Sidecar(unittest.TestCase):
    def test_local(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            info = root / "hunch.discovery.json"
            demo = root / "hunch.examples.json"
            info.write_text(json.dumps(dict(INFO, demo=DIGEST)))
            demo.write_bytes(RAW)

            self.assertEqual(p.local_examples(root), (1, RAW))
            demo.write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "digest"):
                p.local_examples(root)
            demo.unlink()
            demo.symlink_to(info)
            with self.assertRaises(ValueError):
                p.local_examples(root)
            demo.unlink()
            demo.write_bytes(RAW)
            for text in [
                '{"examples":0,"examples":1}',
                json.dumps(dict(INFO, demo=DIGEST, examples=True)),
                json.dumps(dict(INFO, demo=DIGEST, url="https://bad.invalid")),
                json.dumps(dict(INFO, demo=DIGEST, description="bad\n")),
            ]:
                info.write_text(text)
                with self.assertRaises(ValueError):
                    p.local_examples(root)

    def test_blob(self):
        commit = "c" * 40
        pin = dict(repo_id=123, commit=commit, demo=DIGEST, discovery=INFO)
        row = dict(
            path="hunch.examples.json",
            type="blob",
            mode="100644",
            size=len(RAW),
            sha="b" * 40,
        )
        responses = {
            "commits/" + commit: {"tree": {"sha": "a" * 40}},
            "trees/" + "a" * 40: dict(tree=[row], truncated=False),
            "blobs/" + "b" * 40: dict(
                encoding="base64", content=base64.b64encode(RAW).decode()
            ),
        }

        def get(path):
            self.assertTrue(path.startswith("repositories/123/git/"))
            return responses[path.removeprefix("repositories/123/git/")]

        self.assertEqual(p.example_blob(get, pin), RAW)
        with self.assertRaisesRegex(ValueError, "digest"):
            p.example_blob(get, dict(pin, demo="0" * 64))
        row["mode"] = "120000"
        with self.assertRaises(ValueError):
            p.example_blob(get, pin)
