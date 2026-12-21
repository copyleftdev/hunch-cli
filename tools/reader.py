"""Draft 0.2 checker 0.2.0, derived from the H16 Python candidate."""

import hashlib
import json
import math
import operator
from pathlib import Path
import re
import sys


CAPABILITIES = {"choice", "noul", "score", "png"}
LABELS = ("review", "pass", "keep", "drop_result", "drop_call")
MEMBERS = {
    "choice": ("choice",),
    "confidence": ("choice", "score"),
    "noul": ("noul",),
    "call": ("noul",),
    "result": ("noul",),
}
OPS = {"eq": operator.eq, "lt": operator.lt, "ge": operator.ge}
ERRORS = (ValueError, OverflowError, RecursionError, OSError)


def check(condition):
    if not condition:
        raise ValueError("invalid Hunch data")


def obj(value, fields=None):
    check(isinstance(value, dict))
    if fields is not None:
        check(value.keys() == set(fields.split()))
    return value


def seq(value, size=None):
    check(isinstance(value, list) and (size is None or len(value) == size))
    return value


def text(value):
    check(isinstance(value, str) and value)
    value.encode("utf8")
    return value


def names(values):
    result = {text(v) for v in seq(values)}
    check(len(result) == len(values))
    return result


def real(value, upper=1):
    check(type(value) in (int, float) and 0 <= float(value) <= upper)
    return float(value)


def distinct_object(pairs):
    keys = set()
    for key, _ in pairs:
        check(key not in keys)
        keys.add(key)
    return dict(pairs)


def finite(token):
    x = float(token)
    check(math.isfinite(x))
    return x


def decode(raw):
    value = json.loads(
        raw.decode("utf8"),
        object_pairs_hook=distinct_object,
        parse_float=finite,
        parse_int=finite,
        parse_constant=finite,
    )
    # Includes scalar validation in otherwise uninterpreted metadata and keys.
    json.dumps(value, ensure_ascii=False).encode("utf8")
    return value


def slot(name, value):
    check(text(name) in MEMBERS)
    return text(value) if name == "choice" else real(value)


class Table:
    def __init__(self, value):
        rules, self.fallback = seq(value, 2)
        check(self.fallback in LABELS and 1 <= len(seq(rules)) <= 32)
        self.rules = []
        self.required = set()
        for row in rules:
            key, op, literal, label = seq(row, 4)
            threshold = slot(key, literal)
            check(label in LABELS)
            check(op == "eq" if key == "choice" else op in ("lt", "ge"))
            self.required.add(key)
            self.rules.append((key, OPS[op], threshold, label))

    def decide(self, data, *, observe=None):
        values = {k: slot(k, v) for k, v in obj(data).items()}
        if not self.required <= values.keys():
            return ["incomplete", -1]
        for i, (key, compare, threshold, label) in enumerate(self.rules):
            matched = compare(values[key], threshold)
            if observe is not None:
                observe(i, key, values[key], compare, threshold, matched)
            if matched:
                return [label, i]
        return [self.fallback, len(self.rules)]


def policy(table, data):
    try:
        return Table(table).decide(data)
    except ERRORS:
        return None


def batch(source, capabilities):
    text(source["model"])
    inputs = obj(source["inputs"])
    for key, kind in inputs.items():
        text(key)
        check(kind == "text" or (kind == "png" and "png" in capabilities))
    questions = {}
    for q in seq(source["questions"]):
        kind = text(obj(q).get("kind"))
        field = {"choice": "options", "score": "levels", "noul": "positive"}.get(
            kind, ""
        )
        check(field and kind in capabilities)
        obj(q, "id kind instructions uses " + field)
        key = text(q["id"])
        check(key not in questions and names(q["uses"]) <= inputs.keys())
        text(q["instructions"])
        if kind == "choice":
            ids = []
            for pair in seq(q["options"]):
                option, description = seq(pair, 2)
                text(description)
                ids.append(text(option))
            check(len(ids) >= 2 and len(set(ids)) == len(ids))
        elif kind == "score":
            check(len(seq(q["levels"])) >= 2)
            for level in q["levels"]:
                text(level)
        else:
            text(q["positive"])
        questions[key] = q
    check(questions)
    return questions


def validate_answer(q, answer):
    kind = q["kind"]
    if kind == "noul":
        real(obj(answer, "noul")["noul"])
        return
    obj(answer, kind + " confidence distribution")
    real(answer["confidence"])
    if kind == "choice":
        ids = [pair[0] for pair in q["options"]]
        check(answer["choice"] in ids)
    else:
        ids = [str(i) for i in range(len(q["levels"]))]
        real(answer["score"], len(ids) - 1)
    total = 0.0
    for expected, pair in zip(ids, seq(answer["distribution"], len(ids))):
        key, p = seq(pair, 2)
        check(key == expected)
        total += real(p)
    check(abs(total - 1.0) <= 0.000001)


def evidence_complete(inputs, evidence, assets=None):
    complete = obj(evidence).keys() == inputs.keys()
    for key, value in evidence.items():
        check(key in inputs)
        if inputs[key] == "text":
            check(isinstance(value, str))
            continue
        digest = text(obj(value, "sha256")["sha256"])
        check(re.fullmatch("[0-9a-f]{64}", digest))
        if assets is not None:
            path = assets / digest
            check(not path.is_symlink())
            try:
                raw = path.read_bytes()
            except FileNotFoundError:
                complete = False
                continue
            check(
                raw.startswith(b"\x89PNG\r\n\x1a\n")
                and hashlib.sha256(raw).hexdigest() == digest
            )
    return complete


def validate_recipe(recipe):
    fields = "spec id revision model requires inputs questions bindings policy"
    obj(recipe, fields + (" metadata" if "metadata" in obj(recipe) else ""))
    obj(recipe.get("metadata", {}))
    check(recipe["spec"] == "0.2")
    text(recipe["id"])
    text(recipe["revision"])
    caps = names(recipe["requires"])
    check(caps <= CAPABILITIES)
    questions = batch(recipe, caps)
    table = Table(recipe["policy"])
    bindings = obj(recipe["bindings"])
    check(table.required <= bindings.keys())
    for key, pair in bindings.items():
        qid, member = seq(pair, 2)
        check(key in MEMBERS and text(qid) in questions)
        check(questions[qid]["kind"] in MEMBERS[key])
        check(member == ("noul" if key in ("call", "result") else key))
    return table, bindings


def prepare_replay(recipe, record, evidence, assets):
    """Validate inputs and bindings without comparing any policy rules."""
    table, bindings = validate_recipe(recipe)

    complete = evidence_complete(recipe["inputs"], evidence, assets)
    if assets is None and "png" in recipe["inputs"].values():
        complete = False
    obj(record, "request answers")
    answers = obj(record["answers"])
    request = obj(record["request"], "model inputs evidence questions")
    recorded = batch(request, CAPABILITIES)
    intended = {k: recipe[k] for k in ("model", "inputs", "questions")}
    intended["evidence"] = evidence
    if request != intended:
        evidence_complete(request["inputs"], request["evidence"], assets)
        complete = False
    # Even ineligible records must be valid against their own definitions.
    for qid, answer in answers.items():
        check(qid in recorded)
        validate_answer(recorded[qid], answer)
    if not complete:
        return None
    data = {
        key: answers[qid][member]
        for key, (qid, member) in bindings.items()
        if qid in answers
    }
    return (table, data) if table.required <= data.keys() else None


def replay(recipe, record, evidence, assets, *, observe=None):
    ready = prepare_replay(recipe, record, evidence, assets)
    if ready is None:
        return ["incomplete", -1]
    table, data = ready
    return table.decide(data, observe=observe)


def main(paths):
    try:
        check(len(paths) in (3, 4))
        recipe, record, evidence = [decode(Path(p).read_bytes()) for p in paths[:3]]
        return replay(
            recipe, record, evidence, Path(paths[3]) if len(paths) == 4 else None
        )
    except ERRORS:
        return None


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1:]), separators=(",", ":")))
