"""Experimental profile 1: compile fixed data files, never repository code."""

import base64
import hashlib
import json
import re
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


def release(get, meta, tag, prior=None):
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
    tree = get(base + "commits/" + commit)["tree"]["sha"]
    root = get(base + "trees/" + tree)
    check(not root["truncated"], "partial tree")
    rows = {r["path"]: r for r in root["tree"]}
    files = {}
    for name in FILES:
        check(name in rows, "missing " + name)
        row = rows[name]
        check(
            row["type"] == "blob"
            and row["mode"] == "100644"
            and row["size"] <= cli.MAX_RECIPE,
            "invalid source",
        )
        blob = get(base + "blobs/" + row["sha"])
        check(blob["encoding"] == "base64", "encoding")
        files[name] = base64.b64decode("".join(blob["content"].split()), validate=True)
        check(len(files[name]) == row["size"], "size")
    proof = {}
    repo = meta["full_name"].lower()
    raw = resolve(repo, tag, files, proof)
    return dict(
        target=target,
        commit=commit,
        recipe=cli.entry(raw)[0]["ref"],
        **proof[repo + "@" + tag],
    ), raw


def local(directory):
    files = {}
    for name in FILES:
        path = directory / name
        check(
            not path.is_symlink() and path.is_file(), f"expected regular file: {name}"
        )
        files[name] = cli.read(path)
    return compile_recipe(files)


def fetch(get, address):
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
    pin, raw = release(get, meta, "v" + number)
    return dict(
        pin,
        host="github.com",
        repo_id=meta["id"],
        owner_id=meta["owner"]["id"],
        address=name + "@" + number,
    ), raw
