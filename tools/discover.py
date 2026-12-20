"""Search public releases and replay data-only examples."""

import json
import re
from datetime import datetime, timezone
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


def vocabulary(row):
    meta = row.get("discovery", {})
    fields = [
        row["address"],
        row["recipe"],
        meta.get("description", ""),
        meta.get("category", ""),
    ]
    fields.extend(meta.get("keywords", []))
    return words(" ".join(fields)) - STOP


def explain(row, query):
    query = query.strip().lower()
    identities = (row["address"].lower(), row["recipe"].lower())
    exact = re.fullmatch(rf"(?:(.+)@)?({VERSION})", query)
    if exact:
        repo, _, version = identities[0].rpartition("@")
        hit = query == identities[1] or (
            exact[1] in (None, repo, repo.rpartition("/")[2])
            and version.removeprefix("v") == exact[2].removeprefix("v")
        )
        return hit, "identity" if hit else "identity_only", []
    if any(query in identity for identity in identities):
        return True, "identity", []
    if "@" in query or "/" in query or re.search(VERSION, query):
        return False, "identity_only", []
    terms = words(query) - STOP
    if not terms:
        return False, "no_search_terms", []
    missing = sorted(terms - vocabulary(row))
    return not missing, "missing_terms" if missing else "terms", missing


def matches(row, query):
    return explain(row, query)[0]


def doctor(directory, repo, queries):
    files = package.local_files(directory)
    ref = cli.entry(package.compile_recipe(files))[0]["ref"]
    version = package.manifest(files)["version"]
    address = ""
    if repo is not None:
        cli.require(re.fullmatch(f"{cli.PART}/{cli.PART}", repo), "expected owner/repo")
        address = f"{repo}@v{version}"
    path = directory / package.DISCOVERY
    meta = {}
    if path.is_symlink() or path.exists():
        cli.require(
            not path.is_symlink() and path.is_file(), "expected regular discovery file"
        )
        meta = package.metadata(cli.read(path, 4096))["discovery"]
    row = dict(address=address, recipe=ref, discovery=meta)
    # Remove later duplicates first, so the whole suggested set preserves coverage.
    kept = list(meta.get("keywords", []))
    redundant = []
    for keyword in reversed(kept.copy()):
        others = [k for k in kept if k != keyword]
        if words(keyword) - STOP <= vocabulary(
            dict(row, discovery=dict(meta, keywords=others))
        ):
            redundant.append(keyword)
            kept = others
    results = []
    for query in queries:
        cli.require(query.strip(), "expected a nonblank search query")
        hit, reason, missing = explain(row, query)
        results.append(dict(query=query, matched=hit, reason=reason, missing=missing))
    return dict(
        recipe=ref,
        version=version,
        address=address or None,
        metadata_present=bool(meta),
        redundant_keywords=redundant[::-1],
        matched=sum(r["matched"] for r in results),
        queries=results,
    )


def age(stamp):
    if isinstance(stamp, str) and re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|\+00:00)", stamp
    ):
        try:
            delta = datetime.now(timezone.utc) - datetime.fromisoformat(stamp)
            if delta.days >= 0:
                return int(delta.total_seconds())
        except ValueError:
            pass
    return None


def direct(repo) -> dict:
    """One current GitHub observation, not an update to accepted pin history."""
    cli.require(
        re.fullmatch(rf"{cli.PART}/{cli.PART}", repo), "expected lowercase owner/repo"
    )
    get = package.gh
    try:
        meta = get("repos/" + repo)
        cli.require(
            meta["full_name"].lower() == repo
            and package.TOPIC in meta["topics"]
            and all(
                meta[k] is False for k in ("private", "archived", "disabled", "fork")
            ),
            "not an eligible public playbook repository",
        )
        rid, owner = meta["id"], meta["owner"]["id"]
        cli.require(
            all(type(x) is int and x > 0 for x in (rid, owner)),
            "invalid repository identity",
        )
        tags = reader.seq(get(f"repositories/{rid}/tags?per_page=100"))
        cli.require(len(tags) < 100, "100-tag limit; refusing partial results")
        rows = []
        revisions = {}
        for item in tags:
            tag = item["name"]
            if not package.version.fullmatch(tag):
                continue
            pin, _ = package.release(get, meta, tag, discovery=True)
            cli.require(
                pin["commit"] == item["commit"]["sha"], "tag changed during scan"
            )
            cli.require(
                revisions.setdefault(pin["recipe"], pin["artifact"]) == pin["artifact"],
                "revision changed",
            )
            row = dict(address=repo + "@" + tag, repo_id=str(rid), owner_id=owner)
            for field in ("target", "commit", "artifact", "recipe", "discovery"):
                if field in pin:
                    row[field] = pin[field]
            rows.append(row)
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError("invalid GitHub release response") from exc
    return dict(
        updated=datetime.now(timezone.utc).isoformat(timespec="seconds"), releases=rows
    )


def search(query, path, save=None, *, status=False, refresh=None):
    if refresh is not None:
        cli.require(save is None, "cannot save a direct check as a public catalog")
        raw = None
        catalog = direct(refresh)
        source = "github:" + refresh
    else:
        raw = cli.read(path, cli.MAX_INDEX) if path else cli.download(CATALOG)
        catalog = reader.obj(decode(raw))
        source = "catalog" if path else "public"
    results = []
    releases = catalog.get("releases")
    if not isinstance(releases, list):
        raise ValueError("expected catalog releases")
    for row in releases:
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

    def order(row):
        repo, _, tag = row["address"].partition("@")
        version = (
            tuple(-int(x) for x in tag.removeprefix("v").split("."))
            if re.fullmatch(VERSION, tag)
            else (1,)
        )
        return repo, version

    results.sort(key=order)
    if save is not None:
        assert raw is not None
        cli.create(save, raw)
    if status:
        stamp = catalog.get("updated")
        seconds = age(stamp)
        return dict(
            source=source,
            updated=stamp if seconds is not None else None,
            age_seconds=seconds,
            releases=results,
        )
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
