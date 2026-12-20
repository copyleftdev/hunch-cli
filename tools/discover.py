"""Search public releases and replay data-only examples."""

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

if __package__ or TYPE_CHECKING:
    from . import cli, package, reader
else:
    import cli
    import package
    import reader

CATALOG = "https://copyleftdev.github.io/hunch-registry/catalog.json"
STOP = set("a an the for vs against to with and of in".split())
VERSION = r"v?[0-9]+\.[0-9]+\.[0-9]+"


def decode(raw):
    # Unlike recipe numbers, rule indices and repository IDs must stay integers.
    value = json.loads(
        raw.decode("utf8"),
        object_pairs_hook=reader.distinct_object,
        parse_float=reader.finite,
        parse_constant=reader.finite,
    )
    json.dumps(value, ensure_ascii=False).encode("utf8")
    return value


def words(text):
    return set(re.findall("[a-z0-9]+", text.lower()))


def matches(row, query):
    query = query.strip().lower()
    identities = (row["address"].lower(), row["recipe"].lower())
    exact = re.fullmatch(rf"(?:(.+)@)?({VERSION})", query)
    if exact:
        repo, _, version = identities[0].rpartition("@")
        return query == identities[1] or (
            exact[1] in (None, repo, repo.rpartition("/")[2])
            and version.removeprefix("v") == exact[2].removeprefix("v")
        )
    if any(query in identity for identity in identities):
        return True
    if "@" in query or "/" in query or re.search(VERSION, query):
        return False
    terms = words(query) - STOP
    meta = row.get("discovery", {})
    fields = [*identities, meta.get("description", ""), meta.get("category", "")]
    fields.extend(meta.get("keywords", []))
    return bool(terms) and terms <= words(" ".join(fields))


def search(query, path, save=None):
    raw = cli.read(path, cli.MAX_INDEX) if path else cli.download(CATALOG)
    catalog = reader.obj(decode(raw))
    results = []
    for row in reader.seq(catalog.get("releases")):
        reader.obj(row)
        for key in ("address", "recipe", "artifact", "commit"):
            reader.text(row.get(key))
        if "discovery" in row:
            meta = reader.obj(
                row["discovery"], "description category keywords examples"
            )
            reader.text(meta["description"])
            reader.text(meta["category"])
            reader.names(meta["keywords"])
            reader.check(type(meta["examples"]) is int and 0 <= meta["examples"] <= 8)
        if matches(row, query):
            results.append(row)
    if save is not None:
        cli.create(save, raw)
    return results


def try_examples(address, commit=None, sha256=None):
    if address == ".":
        cli.require(commit is None and sha256 is None, "pins require a remote address")
        raw = package.local(Path("."))
        count, data = package.local_examples(Path("."))
    else:
        pin, raw = package.fetch(package.gh, address, discovery=True)
        cli.require(commit is None or commit == pin["commit"], "commit mismatch")
        cli.require(sha256 is None or sha256 == pin["artifact"], "SHA-256 pin mismatch")
        cli.require(pin.get("demo") and pin.get("discovery"), "no published examples")
        count = pin["discovery"]["examples"]
        data = package.example_blob(package.gh, pin)
    recipe = cli.parse(raw)
    cli.require(type(count) is int and 1 <= count <= 8, "expected 1–8 examples")
    names = set()
    results = []
    for case in reader.seq(decode(data), count):
        reader.obj(case, "name record evidence expected")
        name = reader.text(case["name"])
        reader.check(re.fullmatch(cli.PART, name) and name not in names)
        names.add(name)
        label, rule = reader.seq(case["expected"], 2)
        reader.check(label in reader.LABELS and type(rule) is int and rule >= 0)
        decision = reader.replay(recipe, case["record"], case["evidence"], assets=None)
        cli.require(decision[1] != -1, "incomplete example")
        cli.require(decision == case["expected"], "example decision mismatch")
        results.append(dict(name=name, decision=decision))
    return results
