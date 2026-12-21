"""Exercise the real replay path with one synthetic answer fault at a time."""

from typing import TYPE_CHECKING

if __package__ or TYPE_CHECKING:
    from . import cli, package, reader
else:
    import cli
    import package
    import reader


def baseline(q):
    if q["kind"] == "noul":
        return {"noul": 0.5}
    if q["kind"] == "choice":
        keys = [key for key, _ in q["options"]]
        answer = {"choice": keys[0]}
    else:
        keys = [str(i) for i in range(len(q["levels"]))]
        answer = {"score": 0}
    return dict(
        answer,
        confidence=1.0,
        distribution=[[key, float(i == 0)] for i, key in enumerate(keys)],
    )


def faults(answer):
    for field in answer:
        yield "missing-" + field, {k: v for k, v in answer.items() if k != field}
        yield "null-" + field, {**answer, field: None}
    yield "extra-field", dict(answer, extra=True)
    for key in ("confidence", "noul", "score"):
        if key not in answer:
            continue
        upper = len(answer["distribution"]) if key == "score" else 2
        for name, value in [
            ("boolean", True),
            ("string", "1"),
            ("negative", -0.01),
            ("high", upper),
        ]:
            yield name + "-" + key, {**answer, key: value}
    if "distribution" not in answer:
        return
    dist = answer["distribution"]
    if "choice" in answer:
        unknown = "unlisted"
        options = {k for k, _ in dist}
        while unknown in options:
            unknown += "!"
        yield "unknown-choice", dict(answer, choice=unknown)
    yield "wrong-order", dict(answer, distribution=dist[::-1])
    yield "short-distribution", dict(answer, distribution=dist[:-1])
    yield "bad-total", dict(answer, distribution=[[k, 0.0] for k, _ in dist])
    yield (
        "boolean-probability",
        dict(answer, distribution=[[dist[0][0], True], *dist[1:]]),
    )
    yield (
        "negative-probability",
        dict(answer, distribution=[[dist[0][0], 1.1], [dist[1][0], -0.1], *dist[2:]]),
    )


def run(directory):
    recipe = cli.parse(package.local(directory))
    table, bindings = reader.validate_recipe(recipe)
    cli.require(
        "png" not in recipe["inputs"].values(), "malformed probes require text inputs"
    )
    cli.require(len(recipe["questions"]) <= 32, "at most 32 questions per test")
    evidence = {k: "synthetic" for k in recipe["inputs"]}
    request = {k: recipe[k] for k in ("model", "questions", "inputs")}
    request["evidence"] = evidence
    answers = {q["id"]: baseline(q) for q in recipe["questions"]}
    questions = {q["id"]: q for q in recipe["questions"]}
    required = {bindings[key][0] for key in table.required}
    cases = []

    def check(qid, name, values, expected):
        comparisons = []
        record = dict(request=request, answers=values)
        try:
            result = reader.replay(
                recipe,
                record,
                evidence,
                None,
                observe=lambda *args: comparisons.append(args),
            )
        except ValueError:
            actual = "invalid" if not comparisons else "evaluated-before-rejection"
            # A downstream slot check can mask a broken answer validator.
            if expected == "invalid" and not comparisons:
                try:
                    reader.validate_answer(questions[qid], values[qid])
                except ValueError:
                    pass
                else:
                    actual = "accepted-by-validator"
        except (KeyError, TypeError, IndexError):
            actual = "reader-error"
        else:
            if result == ["incomplete", -1] and not comparisons:
                actual = "incomplete"
            elif comparisons and result[0] in reader.LABELS:
                actual = "decision"
            else:
                actual = "unexpected"
        cases.append(dict(question=qid, probe=name, expected=expected, actual=actual))

    check(None, "valid", answers, "decision")
    for qid, answer in answers.items():
        absent = answers.copy()
        del absent[qid]
        check(
            qid,
            "absent-answer",
            absent,
            "incomplete" if qid in required else "decision",
        )
        for name, broken in faults(answer):
            check(qid, name, {**answers, qid: broken}, "invalid")
    failed = sum(case["actual"] != case["expected"] for case in cases)
    return dict(
        status="failed" if failed else "passed",
        passed=len(cases) - failed,
        failed=failed,
        cases=cases,
    )
