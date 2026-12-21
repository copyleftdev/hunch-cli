"""Publish and consume Hunch recipes without model calls."""

import argparse
import hashlib
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

if __package__:
    from . import reader
else:
    import reader

MAX_RECIPE = 1024 * 1024
MAX_INDEX = 16 * MAX_RECIPE
PART = r"[a-z0-9][a-z0-9._-]{0,63}"
REF = re.compile(f"{PART}@{PART}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path, limit=MAX_RECIPE):
    with path.open("rb") as f:
        data = f.read(limit + 1)
    require(len(data) <= limit, "file too large")
    return data


def create(path, raw):
    # Link only after the complete payload is written. Never replace an existing name.
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.close()
            os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def parse(raw):
    require(len(raw) <= MAX_RECIPE, "recipe exceeds 1 MiB")
    recipe = reader.decode(raw)
    reader.validate_recipe(recipe)
    return recipe


def summary(raw, recipe):
    return {
        "ref": recipe["id"] + "@" + recipe["revision"],
        "spec": recipe["spec"],
        "model": recipe["model"],
        "requires": recipe["requires"],
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def entry(raw):
    recipe = parse(raw)
    info = summary(raw, recipe)
    require(
        REF.fullmatch(info["ref"]),
        "registry needs slug@revision (lowercase ASCII, 1-64 characters each)",
    )
    require("metadata" not in recipe, "remove optional metadata before sharing")
    return info, {"sha256": info["sha256"], "source": raw.decode("utf8")}


def encode(obj):
    return (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode()


def unpack(item, ref):
    reader.obj(item, "source sha256")
    raw = reader.text(item["source"]).encode()
    info, expected = entry(raw)
    require(
        info["ref"] == ref and item == expected,
        "registry identity or checksum mismatch",
    )
    return info, raw


def snapshot(raw):
    value = reader.obj(reader.decode(raw), "format recipes")
    require(value["format"] == "hunch-registry/1", "unsupported registry format")
    return {
        key: unpack(item, key)
        for key, item in sorted(reader.obj(value["recipes"]).items())
    }


def download(url):
    parts = urlsplit(url)
    require(
        parts.scheme == "https"
        and parts.hostname
        and parts.username is None
        and not parts.fragment
        and not parts.query,
        "use a plain HTTPS catalog URL",
    )
    conn = HTTPSConnection(parts.hostname, parts.port, timeout=10)
    try:
        conn.request("GET", parts.path or "/")
        response = conn.getresponse()
        require(response.status == 200, f"registry returned HTTP {response.status}")
        raw = response.read(MAX_INDEX + 1)
        require(len(raw) <= MAX_INDEX, "catalog exceeds 16 MiB")
        return raw
    finally:
        conn.close()


def catalog(location):
    if "://" in location:
        return snapshot(download(location))
    root = Path(location)
    if root.is_file():
        return snapshot(read(root, MAX_INDEX))
    if not root.exists():
        return {}
    require(root.is_dir(), "expected registry directory")
    items = {}
    for path in sorted(root.glob("*.entry")):
        require(path.is_file() and not path.is_symlink(), "unsafe registry entry")
        items[path.stem] = unpack(reader.decode(read(path, 8 * MAX_RECIPE)), path.stem)
    return items


def execute(args):
    cmd = args.command
    if cmd in ("receipt", "holdout"):
        if __package__:
            from . import audit
        else:
            import audit
        return audit.receipt(args) if cmd == "receipt" else audit.holdout(args)
    if cmd == "test":
        if __package__:
            from . import boundaries, malformed
        else:
            import boundaries
            import malformed
        return (malformed if args.malformed else boundaries).run(args.directory)
    if cmd in ("try", "doctor") or (
        cmd == "search" and (args.catalog or args.registry is None)
    ):
        if __package__:
            from . import discover
        else:
            import discover
        if cmd == "doctor":
            return discover.doctor(args.directory, args.repo, args.query)
        if cmd == "try":
            return discover.try_examples(args.address, args.commit, args.sha256)
        return discover.search(
            args.query,
            args.catalog,
            args.save_catalog,
            status=args.status,
            refresh=args.refresh,
        )
    if (
        cmd in ("add", "remove", "list")
        or (cmd == "init" and args.project)
        or (cmd == "install" and args.address is None)
    ):
        if __package__:
            from . import project
        else:
            import project
        return project.run(args)
    if cmd in ("install", "build"):
        if __package__:
            from . import package
        else:
            import package
        if cmd == "build":
            raw = package.local(args.directory)
            info, _ = entry(raw)
        else:
            require(
                args.output is not None and not args.offline,
                "direct install requires ADDRESS OUTPUT and network access",
            )
            info, raw = package.fetch(package.gh, args.address)
            require(
                args.sha256 is None or args.sha256 == info["artifact"],
                "SHA-256 pin mismatch",
            )
            require(
                args.commit is None or args.commit == info["commit"], "commit mismatch"
            )
        create(args.output, raw)
        return info
    if cmd == "init":
        path = (
            Path(__file__).with_name("route.json")
            if __package__ == "hunch_cli"
            else Path(__file__).resolve().parents[1] / "0.2/examples/route.json"
        )
        raw = read(path)
        info = summary(raw, parse(raw))
        create(args.output or Path("recipe.json"), raw)
        return info
    if cmd in ("replay", "compare"):
        record = reader.decode(read(args.record, MAX_INDEX))
        evidence = reader.decode(read(args.evidence, MAX_INDEX))

        def decide(path):
            return reader.replay(parse(read(path)), record, evidence, args.assets)

        before = decide(args.recipe)
        if cmd == "replay":
            return before
        after = decide(args.other)
        return {
            "before": before,
            "after": after,
            "changed": None if -1 in (before[1], after[1]) else before != after,
        }
    if cmd in ("validate", "inspect", "publish"):
        raw = read(args.file)
        if cmd == "publish":
            require("://" not in args.registry, "remote catalogs are read-only")
            info, item = entry(raw)
            root = Path(args.registry)
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            create(root / (info["ref"] + ".entry"), encode(item))
            return info
        recipe = parse(raw)
        return recipe if cmd == "inspect" else summary(raw, recipe)
    items = catalog(args.registry)
    if cmd == "export":
        data = encode(
            {
                "format": "hunch-registry/1",
                "recipes": {key: entry(raw)[1] for key, (_, raw) in items.items()},
            }
        )
        require(len(data) <= MAX_INDEX, "catalog exceeds 16 MiB")
        create(args.output, data)
        return {"recipes": len(items)}
    if cmd == "search":
        return [
            info
            for info, raw in items.values()
            if args.query.casefold() in raw.decode().casefold()
            or args.query.casefold() in info["ref"]
        ]
    require(args.ref in items, "unknown recipe; use an exact id@revision")
    info, raw = items[args.ref]
    require(
        args.sha256 is None or args.sha256 == info["sha256"], "SHA-256 pin mismatch"
    )
    create(args.output, raw)
    return info


def main():
    p = argparse.ArgumentParser(prog="hunch", description=__doc__)
    p.add_argument(
        "--registry",
        help="directory, snapshot file or HTTPS snapshot URL",
    )
    sub = p.add_subparsers(dest="command", required=True)
    receipt = sub.add_parser("receipt", help="save or verify a private replay trace")
    for name in ("recipe", "record", "evidence", "output"):
        receipt.add_argument(name, type=Path)
    receipt.add_argument(
        "--verify",
        action="store_true",
        help="check the existing receipt instead of creating it",
    )
    hold = sub.add_parser("holdout", help="evaluate and retire private cases once")
    hold.add_argument("recipe", type=Path)
    hold.add_argument("cases", type=Path)
    hold.add_argument("--development", type=Path, required=True)
    hold.add_argument("--ledger", type=Path, required=True)
    hold.add_argument(
        "--check",
        action="store_true",
        help="validate private inputs without scoring or retiring cases",
    )
    build = sub.add_parser("build", help="compile a local playbook directory")
    build.add_argument("directory", type=Path)
    build.add_argument("output", type=Path)
    install = sub.add_parser(
        "install", help="restore project lock or install ADDRESS OUTPUT directly"
    )
    install.add_argument("address", nargs="?", metavar="owner/repo@1.2.3")
    install.add_argument("output", nargs="?", type=Path)
    install.add_argument(
        "--offline", action="store_true", help="verify local project packages only"
    )
    add = sub.add_parser("add", help="pin a project dependency")
    add.add_argument("address", metavar="owner/repo@1.2.3")
    test = sub.add_parser("test", help="check local policy expectations offline")
    test.add_argument("directory", nargs="?", type=Path, default=Path("."))
    mode = test.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--boundaries",
        action="store_true",
        help="probe confidence cutoffs and verify hunch.tests.json",
    )
    mode.add_argument(
        "--malformed",
        action="store_true",
        help="check synthetic answer rejection before policy evaluation",
    )
    doctor = sub.add_parser(
        "doctor", help="check local discovery keywords and search phrases offline"
    )
    doctor.add_argument("directory", nargs="?", type=Path, default=Path("."))
    doctor.add_argument(
        "--repo",
        metavar="OWNER/REPO",
        help="include the intended repository address in search",
    )
    doctor.add_argument(
        "--query",
        action="append",
        default=[],
        help="expected search phrase (repeatable)",
    )
    doctor.add_argument(
        "--strict", action="store_true", help="exit 1 if any supplied phrase misses"
    )
    trial = sub.add_parser("try", help="replay verified examples without installing")
    trial.add_argument("address", metavar="ADDRESS")
    for command in (install, add, trial):
        command.add_argument("--sha256")
        command.add_argument("--commit")
    sub.add_parser("list", help="list locked packages and paths")
    sub.add_parser(
        "remove", help="forget a dependency, retaining its cache"
    ).add_argument("name", metavar="owner/repo")
    init = sub.add_parser("init", help="create a starter recipe or project")
    init.add_argument("output", nargs="?", type=Path)
    init.add_argument(
        "--project",
        action="store_true",
        help="create project manifest and lock instead",
    )
    sub.add_parser("export", help="write a portable read-only catalog").add_argument(
        "output", type=Path
    )
    for name, description in [
        ("replay", "evaluate one recorded answer batch"),
        ("compare", "compare two recipes on the same record"),
    ]:
        action = sub.add_parser(name, help=description)
        action.add_argument("recipe", type=Path)
        if name == "compare":
            action.add_argument("other", type=Path)
        action.add_argument("record", type=Path)
        action.add_argument("evidence", type=Path)
        action.add_argument("--assets", type=Path)
    for name, help_text in [
        ("validate", "check recipe structure and semantics"),
        ("inspect", "show the validated recipe"),
        ("publish", "add a reviewed recipe locally"),
    ]:
        sub.add_parser(name, help=help_text).add_argument("file", type=Path)
    search = sub.add_parser("search", help="find playbooks or list all")
    search.add_argument("query", nargs="?", default="")
    search.add_argument(
        "--status",
        action="store_true",
        help="include discovery source and snapshot age in seconds",
    )
    source = search.add_mutually_exclusive_group()
    source.add_argument(
        "--refresh",
        metavar="OWNER/REPO",
        help="check one public playbook repository directly via gh; no installation",
    )
    source.add_argument(
        "--catalog",
        type=Path,
        metavar="PATH",
        help="search a saved discovery catalog offline",
    )
    source.add_argument(
        "--public",
        action="store_true",
        help="use public discovery even when HUNCH_REGISTRY is set",
    )
    search.add_argument(
        "--save-catalog",
        type=Path,
        metavar="PATH",
        help="with --public, save the entire catalog to a new file",
    )
    pull = sub.add_parser("pull", help="verify and copy an exact revision")
    pull.add_argument("ref")
    pull.add_argument("output", type=Path)
    pull.add_argument("--sha256")
    args = p.parse_args()
    if args.command == "search" and args.save_catalog and not args.public:
        p.error("--save-catalog requires --public")
    if args.command == "search" and (args.public or args.refresh is not None):
        if args.registry is not None:
            p.error("choose --registry, --public or --refresh")
    elif args.registry is None:
        args.registry = os.getenv("HUNCH_REGISTRY")
    if (
        args.command == "search"
        and args.status
        and not args.catalog
        and args.registry is not None
    ):
        p.error(
            "legacy registry has no discovery status; choose --public or --catalog PATH"
        )
    if args.command != "search" and args.registry is None:
        args.registry = str(Path.home() / ".hunch/registry")
    try:
        result = execute(args)
        print(json.dumps(result, ensure_ascii=True))
        if args.command == "test" or (args.command == "holdout" and not args.check):
            assert isinstance(result, dict)
            if result["status"] != "passed":
                raise SystemExit(1)
        if args.command == "doctor" and args.strict:
            assert isinstance(result, dict)
            matched = result["matched"]
            assert isinstance(matched, int)
            if matched < len(args.query):
                raise SystemExit(1)
    except FileExistsError:
        p.error("revision or output already exists; use a new revision or path")
    except (*reader.ERRORS, HTTPException) as exc:
        if args.command == "search" and not args.catalog:
            if args.refresh is not None:
                p.error(f"direct GitHub discovery: {exc}")
            if args.registry is not None:
                p.error(
                    f"legacy registry (--registry or HUNCH_REGISTRY): {exc}; use search --public for public discovery"
                )
            p.error(
                f"public discovery: {exc}; use search --catalog PATH with a saved catalog"
            )
        p.error(str(exc))


if __name__ == "__main__":
    main()
