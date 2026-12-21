"""Experimental profile 1: compile fixed data files, never repository code."""

import base64
import hashlib
import json
import os
import re
import stat
import subprocess
import tomllib
from typing import TYPE_CHECKING

if __package__ or TYPE_CHECKING:
    from . import cli
else:
    import cli
check = cli.require
TOPIC = "hunch-playbook"
FILES = ("hunch.toml", "recipe.json", "questions.json", "policy.json")


def manifest(files):
    cli.require(
        all(k in files and len(files[k]) <= cli.MAX_RECIPE for k in FILES),
        "missing or oversized source",
    )
    data = tomllib.loads(files["hunch.toml"].decode())
    cli.reader.obj(data, "package version spec")
    cli.require(data["package"] == "1" and data["spec"] == "0.2", "unsupported profile")
    cli.require(
        re.fullmatch(
            r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}",
            cli.reader.text(data["version"]),
        ),
        "invalid version",
    )
    return data


def compile_recipe(files):
    m = manifest(files)
    base = cli.reader.obj(
        cli.reader.decode(files["recipe.json"]),
        "spec id revision model requires inputs bindings",
    )
    cli.require(base["spec"] == m["spec"], "wire mismatch")
    for field in ("questions", "policy"):
        base[field] = cli.reader.decode(files[field + ".json"])
    raw = cli.encode(base)
    cli.entry(raw)
    return raw


def resolve(repo, tag, files, lock):
    cli.require(re.fullmatch(f"{cli.PART}/{cli.PART}", repo), "invalid repository")
    cli.require(tag == "v" + manifest(files)["version"], "tag mismatch")
    raw = compile_recipe(files)

    def digest(b):
        return hashlib.sha256(b).hexdigest()

    pin = {"source": {k: digest(files[k]) for k in FILES}, "artifact": digest(raw)}
    key = f"{repo}@{tag}"
    cli.require(lock.get(key, pin) == pin, "release changed")
    lock[key] = pin
    return raw


version = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")


def gh(path):
    try:
        return json.loads(
            subprocess.check_output(
                ["gh", "api", "--hostname", "github.com", "-X", "GET", path], timeout=20
            )
        )
    except subprocess.SubprocessError as e:
        raise OSError("API unavailable") from e


DISCOVERY = "hunch.discovery.json"
EXAMPLES = "hunch.examples.json"


def validate_discovery(info, demo=None):
    cli.reader.obj(info, "description category keywords examples")
    desc = cli.reader.text(info["description"])
    check(
        desc.isprintable() and desc.strip() and len(desc) <= 240, "invalid description"
    )
    words = cli.reader.seq(info["keywords"])
    check(1 <= len(words) <= 12, "invalid keywords")
    for word in [info["category"], *words]:
        check(
            re.fullmatch("[a-z0-9][a-z0-9-]{0,31}", cli.reader.text(word)),
            "invalid discovery slug",
        )
    check(len(set(words)) == len(words), "duplicate keyword")
    count = info["examples"]
    check(type(count) is int and 0 <= count <= 8, "invalid example count")
    if count:
        check(
            isinstance(demo, str) and re.fullmatch("[a-f0-9]{64}", demo),
            "invalid demo digest",
        )
    else:
        check(demo is None, "unexpected demo digest")


def metadata(raw):
    info = cli.reader.obj(
        json.loads(raw.decode(), object_pairs_hook=cli.reader.distinct_object)
    )
    demo = info.pop("demo", None)
    validate_discovery(info, demo)
    return dict(discovery=info, **({"demo": demo} if demo else {}))


def _root(get, base, commit):
    tree = get(base + "commits/" + commit)["tree"]["sha"]
    root = get(base + "trees/" + tree)
    check(not root["truncated"], "partial tree")
    return {r["path"]: r for r in root["tree"]}


def _row(rows, name, limit):
    check(name in rows, "missing " + name)
    row = rows[name]
    check(
        row["type"] == "blob" and row["mode"] == "100644" and 0 <= row["size"] <= limit,
        "invalid source: " + name,
    )
    return row


def _blob(get, base, rows, name, limit=cli.MAX_RECIPE):
    row = _row(rows, name, limit)
    blob = get(base + "blobs/" + row["sha"])
    check(blob["encoding"] == "base64", "encoding")
    raw = base64.b64decode("".join(blob["content"].split()), validate=True)
    check(len(raw) == row["size"], "size")
    return raw


def _verified(raw, digest):
    check(hashlib.sha256(raw).hexdigest() == digest, "example digest mismatch")
    return raw


def example_blob(get, pin):
    check(pin.get("demo"), "no published examples for this release")
    base = f"repositories/{pin['repo_id']}/git/"
    rows = _root(get, base, pin["commit"])
    return _verified(_blob(get, base, rows, EXAMPLES), pin["demo"])


def local_examples(directory):
    def read(name, limit):
        path = directory / name
        check(
            not path.is_symlink() and path.is_file(), "expected regular file: " + name
        )
        return cli.read(path, limit)

    pin = metadata(read(DISCOVERY, 4096))
    check(pin.get("demo"), "no published examples")
    return pin["discovery"]["examples"], _verified(
        read(EXAMPLES, cli.MAX_RECIPE), pin["demo"]
    )


def release(get, meta, tag, prior=None, *, discovery=False):
    check(version.fullmatch(tag), "invalid version")
    base = f"repositories/{meta['id']}/git/"
    obj = get(base + "ref/tags/" + tag)["object"]
    target = obj["sha"]
    if prior:
        check(prior["target"] == target, "moved tag")
        return prior, None
    if obj["type"] == "tag":
        obj = get(base + "tags/" + target)["object"]
    check(obj["type"] == "commit", "unsupported target")
    commit = obj["sha"]
    rows = _root(get, base, commit)
    files = {name: _blob(get, base, rows, name) for name in FILES}
    extra = {}
    if discovery and DISCOVERY in rows:
        extra = metadata(_blob(get, base, rows, DISCOVERY, 4096))
        if "demo" in extra:
            _row(rows, EXAMPLES, cli.MAX_RECIPE)
    proof = {}
    repo = meta["full_name"].lower()
    raw = resolve(repo, tag, files, proof)
    return dict(
        target=target,
        commit=commit,
        recipe=cli.entry(raw)[0]["ref"],
        **extra,
        **proof[repo + "@" + tag],
    ), raw


def read_regular(path, limit, *, optional=False):
    message = (
        "expected regular test file"
        if optional
        else f"expected regular file: {path.name}"
    )
    try:
        before = path.lstat()
    except FileNotFoundError as exc:
        if optional:
            return None
        raise ValueError(message) from exc
    if optional:
        check(not stat.S_ISLNK(before.st_mode), "symlinked tests")
    check(stat.S_ISREG(before.st_mode), message)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        opened = os.fstat(fd)
        check(
            stat.S_ISREG(opened.st_mode) and os.path.samestat(before, opened), message
        )
        # Without O_NOFOLLOW even a link back to the original inode must fail.
        current = path.lstat()
        check(
            stat.S_ISREG(current.st_mode) and os.path.samestat(opened, current), message
        )
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(limit + 1)
    finally:
        os.close(fd)
    check(len(data) <= limit, "file too large")
    return data


def local_files(directory):
    return {name: read_regular(directory / name, cli.MAX_RECIPE) for name in FILES}


def local(directory):
    return compile_recipe(local_files(directory))


def fetch(get, address, *, discovery=False):
    match = re.fullmatch(
        rf"({cli.PART}/{cli.PART})@v?([0-9]+[.][0-9]+[.][0-9]+)", address
    )
    if match is None:
        raise ValueError("expected package address owner/repo@1.2.3")
    name, number = match.groups()
    meta = get("repos/" + name)
    check(
        meta["full_name"].lower() == name
        and not meta["private"]
        and not meta["disabled"],
        "unavailable or renamed",
    )
    pin, raw = release(get, meta, "v" + number, discovery=discovery)
    return dict(
        pin,
        host="github.com",
        repo_id=meta["id"],
        owner_id=meta["owner"]["id"],
        address=name + "@" + number,
    ), raw
