"""Synthetic policy inputs, never model records or executable test code."""

import math
from typing import TYPE_CHECKING

if __package__ or TYPE_CHECKING:
    from . import cli, discover, package, reader
else:
    import cli
    import discover
    import package
    import reader


def neighbors(cutoff):
    return (math.nextafter(cutoff, -math.inf), cutoff, math.nextafter(cutoff, math.inf))


def run(directory):
    recipe = cli.parse(package.local(directory))
    table, bindings = reader.validate_recipe(recipe)
    cli.require(
        "choice" in bindings
        and "confidence" in bindings
        and bindings["choice"][0] == bindings["confidence"][0]
        and table.required <= {"choice", "confidence"},
        "expected choice and confidence bound to one Choice question",
    )
    question = next(q for q in recipe["questions"] if q["id"] == bindings["choice"][0])
    options = [key for key, _ in question["options"]]
    cli.require(
        len(options) <= 64 and all(len(x) <= 128 for x in options),
        "oversized Choice test domain",
    )
    cases = []

    def probe(choice, confidence, expected=None):
        cli.require(choice in options, "unknown test choice")
        actual = table.decide(dict(choice=choice, confidence=confidence))
        cases.append(
            dict(choice=choice, confidence=confidence, expected=expected, actual=actual)
        )

    path = directory / "hunch.tests.json"
    raw = package.read_regular(path, 65536, optional=True)
    if raw is None:
        for key, _, threshold, _ in table.rules:
            if key == "confidence":
                for choice in options:
                    for value in neighbors(threshold):
                        if 0 <= value <= 1:
                            probe(choice, value)
        cli.require(cases, "no confidence boundary")
        return dict(status="unverified", passed=0, failed=0, cases=cases)

    suite = reader.obj(discover.decode(raw), "version boundaries cases")
    cli.require(suite["version"] == "1", "unsupported test version")
    groups = reader.seq(suite["boundaries"])
    controls = reader.seq(suite["cases"])
    cli.require(
        groups and len(groups) + len(controls) <= 128,
        "expected boundaries and at most 128 groups and controls",
    )

    def checked(choice, confidence, expected):
        label, index = reader.seq(expected, 2)
        cli.require(
            label in reader.LABELS and type(index) is int and 0 <= index <= 32,
            "invalid expected label or rule index",
        )
        probe(choice, confidence, expected)

    # Never move the test inputs with the policy under test.
    for group in groups:
        reader.obj(group, "choice cutoff expected")
        cutoff = reader.real(group["cutoff"])
        cli.require(0 < cutoff < 1, "three-point tests require an interior cutoff")
        for value, expected in zip(neighbors(cutoff), reader.seq(group["expected"], 3)):
            checked(group["choice"], value, expected)
    for case in controls:
        reader.obj(case, "choice confidence expected")
        checked(case["choice"], reader.real(case["confidence"]), case["expected"])
    failed = sum(row["actual"] != row["expected"] for row in cases)
    return dict(
        status="failed" if failed else "passed",
        passed=len(cases) - failed,
        failed=failed,
        cases=cases,
    )
