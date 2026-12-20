"""Local, exact-version GitHub projects. No registry or author code."""

import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

if __package__ or TYPE_CHECKING:
    from . import cli, package
else:
    import cli
    import package

check = cli.require
MANIFEST = Path("hunch.project.json")
LOCK = Path("hunch.lock")
GUARD = Path(".hunch-writing")
NAME = rf"{cli.PART}/{cli.PART}"
VERSION = r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"


def validate_pin(address, pin):
    cli.reader.obj(
        pin, "address host repo_id owner_id commit target artifact recipe source"
    )
    check(
        pin["address"] == address and pin["host"] == "github.com", "wrong lock address"
    )
    for key in ("owner_id", "repo_id"):
        check(type(pin[key]) is int and pin[key] > 0, "invalid GitHub ID")
    for key in ("commit", "target"):
        check(
            isinstance(pin[key], str) and re.fullmatch("[a-f0-9]{40}", pin[key]),
            "invalid Git ID",
        )
    check(
        isinstance(pin["recipe"], str) and cli.REF.fullmatch(pin["recipe"]),
        "invalid recipe reference",
    )
    source = cli.reader.obj(pin["source"], " ".join(package.FILES))
    for digest in [pin["artifact"], *source.values()]:
        check(
            isinstance(digest, str) and re.fullmatch("[a-f0-9]{64}", digest),
            "invalid digest",
        )


def load(path, kind, field):
    check(
        not path.is_symlink() and path.is_file(),
        f"missing or unsafe {path}; use hunch init --project in a new project",
    )
    # Preserve integer GitHub IDs, unlike recipe binary64 numbers.
    data = json.loads(
        cli.read(path, cli.MAX_INDEX).decode(),
        object_pairs_hook=cli.reader.distinct_object,
    )
    cli.reader.obj(data, "format " + field)
    check(data["format"] == kind, "unsupported " + kind)
    return cli.reader.obj(data[field])


def read_project():
    deps = load(MANIFEST, "hunch-project/1", "dependencies")
    pins = load(LOCK, "hunch-lock/1", "packages")
    check(deps.keys() == pins.keys(), "manifest and lock disagree")
    for name, number in deps.items():
        check(
            re.fullmatch(NAME, name)
            and isinstance(number, str)
            and re.fullmatch(VERSION, number),
            "invalid project dependency",
        )
        validate_pin(name + "@" + number, pins[name])
    return pins


def replace(path, raw):
    with NamedTemporaryFile(dir=".", delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(raw)
            stream.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def save(pins, initial=False):
    deps = {name: p["address"].split("@")[1] for name, p in pins.items()}
    manifest = cli.encode(dict(format="hunch-project/1", dependencies=deps))
    lock = cli.encode(dict(format="hunch-lock/1", packages=pins))
    check(max(len(manifest), len(lock)) <= cli.MAX_INDEX, "project too large")
    if initial:
        cli.create(MANIFEST, manifest)
        try:
            cli.create(LOCK, lock)
        except OSError:
            MANIFEST.unlink()
            raise
    else:
        old = cli.read(LOCK, cli.MAX_INDEX)
        replace(LOCK, lock)
        try:
            replace(MANIFEST, manifest)
        except OSError:
            replace(LOCK, old)
            raise


def location(pin):
    name, number = pin["address"].split("@")
    return Path(".hunch", "packages", name, number, "recipe.json")


def materialize(pin, raw=None):
    path = location(pin)
    for folder in reversed(path.parents):
        check(not folder.is_symlink(), f"unsafe cache directory: {folder}")
        if raw is not None:
            folder.mkdir(mode=0o700, exist_ok=True)
    check(not path.is_symlink(), f"unsafe cache file: {path}")
    exists = path.exists()
    if exists:
        check(path.is_file(), f"expected regular file: {path}")
        raw = cli.read(path)
    if raw is None:
        raise ValueError(f"missing cached recipe: {path}")
    info, _ = cli.entry(raw)
    check(
        info["ref"] == pin["recipe"] and info["sha256"] == pin["artifact"],
        f"cache mismatch: {path}",
    )
    if not exists:
        cli.create(path, raw)


def listing(pins):
    return [dict(pins[k], path=location(pins[k]).as_posix()) for k in sorted(pins)]


def update(args):
    if args.command == "init":
        check(args.output is None, "--project takes no output path")
        save({}, initial=True)
        return []
    pins = read_project()
    if args.command == "add":
        match = re.fullmatch(rf"({NAME})@v?({VERSION})", args.address)
        if not match:
            raise ValueError("expected owner/repo@1.2.3")
        name, number = match.groups()
        check(
            name not in pins,
            "already pinned; remove explicitly before changing versions",
        )
        address = name + "@" + number
        pin, raw = package.fetch(package.gh, address)
        validate_pin(address, pin)
        check(args.commit is None or args.commit == pin["commit"], "commit mismatch")
        check(
            args.sha256 is None or args.sha256 == pin["artifact"],
            "SHA-256 pin mismatch",
        )
        materialize(pin, raw)
        pins[name] = pin
        save(pins)
    elif args.command == "remove":
        check(args.name in pins, "unknown project dependency")
        del pins[args.name]
        save(pins)
    elif args.command == "install":
        check(
            args.commit is None and args.sha256 is None,
            "project install uses hunch.lock pins",
        )
        for name in sorted(pins):
            pin = pins[name]
            raw = None
            if not args.offline:
                actual, raw = package.fetch(package.gh, pin["address"])
                validate_pin(pin["address"], actual)
                check(actual == pin, f"locked release changed: {name}")
            materialize(pin, raw)
    return listing(pins)


def run(args):
    if args.command == "list":
        return listing(read_project())
    try:
        GUARD.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise ValueError("project busy; check .hunch-writing") from exc
    try:
        return update(args)
    finally:
        GUARD.rmdir()
