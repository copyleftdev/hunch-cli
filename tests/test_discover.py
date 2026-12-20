import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import cli, package

ROW = dict(
    address="org/desk@v1.2.3",
    recipe="route@1",
    artifact="a" * 64,
    commit="b" * 40,
    discovery=dict(
        description="Compare billing tickets 2.0.0",
        keywords=["refund-request"],
        category="support",
        examples=1,
    ),
)
CATALOG = json.dumps(dict(updated="today", releases=[ROW])).encode()


class CommandTest(unittest.TestCase):
    def command(self, *args, error=False):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("sys.argv", ["hunch", *args]),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            if error:
                with self.assertRaises(SystemExit) as raised:
                    cli.main()
                self.assertEqual(raised.exception.code, 2)
                self.assertEqual(out.getvalue(), "")
                self.assertNotIn("subscription", err.getvalue())
                return
            cli.main()
        return json.loads(out.getvalue())


class Discovery(CommandTest):
    def test_save_catalog(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(cli, "download", return_value=CATALOG) as get,
        ):
            path = Path(tmp) / "saved.json"
            args = ("search", "absent", "--public", "--save-catalog", str(path))
            self.assertEqual(self.command(*args), [])
            self.assertEqual(path.read_bytes(), CATALOG)
            get.return_value = b'{"releases":[]}'
            self.command(*args, error=True)
            self.assertEqual(path.read_bytes(), CATALOG)
            get.reset_mock()
            self.assertEqual(
                self.command("search", "desk", "--catalog", str(path)), [ROW]
            )
            self.command("search", "--catalog", str(path), "--public", error=True)
            self.command("--registry", "other", "search", "--public", error=True)
            get.assert_not_called()
            path.unlink()
            get.return_value = b'{"releases":[{}]}'
            self.command(*args, error=True)
            self.assertFalse(path.exists())

    def test_public_override(self):
        with (
            patch.dict("os.environ", HUNCH_REGISTRY="https://unreachable.invalid/"),
            patch.object(cli, "download", side_effect=OSError("DNS")) as get,
        ):
            err = io.StringIO()
            with (
                redirect_stderr(err),
                patch("sys.argv", ["hunch", "search", "desk"]),
                self.assertRaises(SystemExit),
            ):
                cli.main()
            self.assertIn("--public", err.getvalue())
            get.assert_called_once_with("https://unreachable.invalid/")
            get.side_effect = None
            get.return_value = CATALOG
            self.assertEqual(self.command("search", "desk", "--public"), [ROW])
            self.assertEqual(
                get.call_args.args[0],
                "https://copyleftdev.github.io/hunch-registry/catalog.json",
            )

    def test_search(self):
        with patch.object(cli, "download", return_value=CATALOG) as get:
            self.assertEqual(self.command("search", "billing"), [ROW])
            get.assert_called_once_with(
                "https://copyleftdev.github.io/hunch-registry/catalog.json"
            )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.json"
            path.write_bytes(CATALOG)
            self.assertEqual(
                self.command("search", "ORG/desk@1.2.3", "--catalog", str(path)), [ROW]
            )
            for bad in (b"[]", b'{"releases":[{}]}', b'{"releases":{},"releases":[]}'):
                path.write_bytes(bad)
                self.command("search", "desk", "--catalog", str(path), error=True)

    def test_matches(self):
        from tools.discover import matches

        for query in (
            "",
            "esK",
            "v1.2.3",
            "org/desk@1.2.3",
            "route billing vs refund for SUPPORT",
        ):
            self.assertTrue(matches(ROW, query), query)
        for query in (
            "bill",
            "billing unknown",
            "the",
            "refund/request",
            "billing@tickets",
            "2.0.0",
            "v2.0.0",
            "org/desk@v1.2.30",
        ):
            self.assertFalse(matches(ROW, query), query)
        self.assertTrue(matches(dict(ROW, address="org/desk@1.2.3"), "v1.2.3"))
        self.assertFalse(
            matches(dict(ROW, address="org/desk@v1.2.30"), "org/desk@v1.2.3")
        )
        self.assertFalse(matches(dict(ROW, address="org/desk@v11.2.3"), "1.2.3"))
        self.assertTrue(matches(ROW, "desk@1.2.3"))


EX = Path(__file__).resolve().parents[1] / "0.2/examples"
RAW = (EX / "route.json").read_bytes()
CASE = dict(
    name="ticket-1",
    record=json.loads((EX / "record.json").read_bytes()),
    evidence=json.loads((EX / "evidence.json").read_bytes()),
    expected=["review", 1],
)
DATA = json.dumps([CASE]).encode()
RESULT = [dict(name="ticket-1", decision=["review", 1])]


class TryExamples(CommandTest):
    def test_remote(self):
        pin = dict(ROW, demo="d" * 64)
        address = ROW["address"]
        with (
            patch.object(package, "fetch", return_value=(pin, RAW)) as fetch,
            patch.object(package, "example_blob", return_value=DATA) as blob,
        ):
            for flag in ("--sha256", "--commit"):
                self.command("try", address, flag, "bad", error=True)
            blob.assert_not_called()
            result = self.command(
                "try", address, "--commit", pin["commit"], "--sha256", pin["artifact"]
            )
            self.assertEqual(result, RESULT)
            fetch.assert_called_with(package.gh, address, discovery=True)
            blob.assert_called_once_with(package.gh, pin)
            fetch.return_value = (ROW, RAW)
            self.command("try", address, error=True)
            self.assertEqual(blob.call_count, 1)

    def test_local(self):
        with (
            patch.object(package, "local", return_value=RAW) as local,
            patch.object(package, "local_examples", return_value=(1, DATA)) as examples,
            patch.object(cli.reader, "replay", wraps=cli.reader.replay) as replay,
        ):
            self.assertEqual(self.command("try", "."), RESULT)
            local.assert_called_once_with(Path("."))
            examples.assert_called_once_with(Path("."))
            self.assertIsNone(replay.call_args.kwargs["assets"])
            self.command("try", ".", "--commit", "bad", error=True)

    def test_invalid_examples(self):
        bad = [
            [],
            [dict(CASE, name=f"item-{i}") for i in range(9)],
            [CASE, CASE],
            [dict(CASE, name="../bad")],
            [dict(CASE, script="bad")],
            [dict(CASE, expected=["review", True])],
            [dict(CASE, expected=[[], 0])],
            [dict(CASE, expected=["review", 1.0])],
            [dict(CASE, expected=["pass", 1])],
            [dict(CASE, evidence={}, expected=["incomplete", -1])],
            [dict(CASE, record=[])],
        ]
        payloads = [(len(rows), json.dumps(rows).encode()) for rows in bad]
        payloads.extend(
            [(2, DATA), (1, DATA.replace(b'"answers":', b'"answers":{},"answers":'))]
        )
        with (
            patch.object(package, "local", return_value=RAW),
            patch.object(package, "local_examples") as examples,
        ):
            for i, payload in enumerate(payloads):
                with self.subTest(i=i):
                    examples.return_value = payload
                    self.command("try", ".", error=True)
