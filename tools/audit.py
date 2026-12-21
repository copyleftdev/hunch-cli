"""Offline CLI artifacts, not part of the Hunch wire specification."""

import hashlib
from typing import TYPE_CHECKING

if __package__ or TYPE_CHECKING:
    from . import cli, package, reader
else:
    import cli
    import package
    import reader


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def load(path, limit=cli.MAX_RECIPE):
    raw = package.read_regular(path, limit)
    if raw is None:
        raise ValueError("missing input")
    return raw


def text_recipe(raw):
    recipe = cli.parse(raw)
    cli.require(
        "png" not in recipe["inputs"].values(), "audit supports text inputs only"
    )
    return recipe


def receipt(args):
    raw = load(args.recipe)
    recipe = text_recipe(raw)
    record, evidence = load(args.record), load(args.evidence)
    trace = []

    def observe(index, slot, value, compare, literal, matched):
        trace.append(
            dict(
                index=index,
                slot=slot,
                source=recipe["bindings"][slot],
                value=value,
                operator=compare.__name__,
                literal=literal,
                matched=matched,
            )
        )

    decision = reader.replay(
        recipe, reader.decode(record), reader.decode(evidence), None, observe=observe
    )
    cli.require(decision[1] >= 0, "incomplete replay; no receipt")
    payload = cli.encode(
        dict(
            format="hunch-replay-receipt/1",
            spec=recipe["spec"],
            recipe_id=recipe["id"],
            revision=recipe["revision"],
            model=recipe["model"],
            recipe_sha256=digest(raw),
            record_sha256=digest(record),
            evidence_sha256=digest(evidence),
            trace=trace,
            decision=decision,
            fallback=decision[1] == len(recipe["policy"][0]),
        )
    )
    cli.require(len(payload) <= cli.MAX_INDEX, "receipt too large")
    if args.verify:
        cli.require(load(args.output, cli.MAX_INDEX) == payload, "receipt mismatch")
    else:
        cli.create(args.output, payload)
    return dict(
        status="verified" if args.verify else "created",
        decision=decision,
        receipt_sha256=digest(payload),
    )


def evidence_id(recipe, evidence):
    reader.check(reader.evidence_complete(recipe["inputs"], evidence))
    return digest(cli.encode(evidence))


def evaluate(recipe, development, cases):
    reader.check(reader.seq(development) and 1 <= len(reader.seq(cases)) <= 10000)
    seen = {evidence_id(recipe, value) for value in development}
    held = set()
    errors = 0
    for case in cases:
        reader.obj(case, "record expected")
        reader.check(case["expected"] in reader.LABELS)
        record = reader.obj(case["record"], "request answers")
        evidence = reader.obj(record["request"]).get("evidence")
        key = evidence_id(recipe, evidence)
        reader.check(key not in seen and key not in held)
        held.add(key)
        label, index = reader.replay(recipe, record, evidence, None)
        reader.check(index >= 0)
        errors += label != case["expected"]
    return held, errors


def holdout(args):
    raw = load(args.recipe)
    recipe = text_recipe(raw)
    ledger = args.ledger
    cli.require(
        ledger.is_dir() and not ledger.is_symlink(),
        "use an existing private ledger directory",
    )
    try:
        dev = reader.decode(load(args.development, cli.MAX_INDEX))
        cases = reader.decode(load(args.cases, cli.MAX_INDEX))
        held, errors = evaluate(recipe, dev, cases)
    except (*reader.ERRORS, TypeError, KeyError):
        raise ValueError(
            "invalid, incomplete, duplicate or overlapping evaluation data"
        ) from None
    # Claim every case before returning any score, even for failed policies.
    markers = [ledger / key for key in sorted(held)]
    try:
        if any(path.exists() for path in markers):
            raise FileExistsError
        for path in markers:
            path.mkdir(mode=0o700)
    except FileExistsError:
        raise ValueError("holdout contains retired evidence") from None
    except OSError:
        raise ValueError("cannot retire holdout; check private ledger") from None
    return dict(
        status="failed" if errors else "passed",
        recipe_sha256=digest(raw),
        total=len(held),
        mismatches=errors,
    )
