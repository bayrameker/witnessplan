# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Parse a finite contract and project it onto the available observations."""

import re
from dataclasses import dataclass

from .check import require


class Limit(Exception):
    """The search budget was exhausted. This says nothing about feasibility."""


@dataclass(frozen=True)
class Case:
    name: str
    bits: str
    actions: frozenset[str]


@dataclass(frozen=True)
class Model:
    reads: tuple[str, ...]
    costs: tuple[int, ...]
    cases: tuple[Case, ...]


def parse(source):
    reads, costs, rows = [], [], []

    def name(s):
        return re.fullmatch(r"[a-z][a-z0-9_]{0,47}", s)

    for n, line in enumerate(source.splitlines(), 1):
        parts = line.partition("#")[0].split()
        if not parts:
            continue
        match parts:
            case ["read", key, cost] if (
                not rows
                and name(key)
                and key not in reads
                and re.fullmatch("[1-9][0-9]{0,5}", cost)
            ):
                reads.append(key)
                costs.append(int(cost))
            case ["case", label, bits, "->", *actions] if (
                name(label)
                and not any(r.name == label for r in rows)
                and re.fullmatch("[01]+", bits)
                and len(bits) == len(reads)
                and actions
                and all(map(name, actions))
                and len(actions) == len(set(actions))
            ):
                rows.append(Case(label, bits, frozenset(actions)))
            case _:
                raise ValueError(f"invalid or duplicate declaration on line {n}")
        if (
            len(reads) > 16
            or len(rows) > 128
            or sum(len(c.actions) for c in rows) > 512
        ):
            raise Limit("model exceeds 16 reads, 128 cases or 512 allowances")
    if not rows:
        raise ValueError("expected reads followed by cases")
    return Model(tuple(reads), tuple(costs), tuple(rows))


def matching(model, answers):
    require(
        isinstance(answers, dict)
        and all(
            k in model.reads and type(v) is int and v in (0, 1)
            for k, v in answers.items()
        )
    )
    evidence = [(model.reads.index(k), str(v)) for k, v in answers.items()]
    return tuple(r for r in model.cases if all(r.bits[i] == v for i, v in evidence))


def restrict(model, answers, without=()):
    """Condition the listed worlds on evidence, then hide unavailable columns."""
    rows = matching(model, answers)
    require(
        isinstance(without, (list, tuple))
        and all(key in model.reads and key not in answers for key in without)
    )
    require(len(set(without)) == len(without))
    keep = [
        i for i, k in enumerate(model.reads) if k not in answers and k not in without
    ]
    return Model(
        tuple(model.reads[i] for i in keep),
        tuple(model.costs[i] for i in keep),
        tuple(Case(r.name, "".join(r.bits[i] for i in keep), r.actions) for r in rows),
    )
