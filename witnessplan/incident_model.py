# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Finite, mutually exclusive incident modes. A miss can only hide a one."""

import re
from typing import NamedTuple

from .check import require
from .model import Limit


class Scenario(NamedTuple):
    row: str
    permits: bool
    mode: str
    # Position j maps to the string of possible replies. "-" denotes unavailable.
    current: tuple[str, ...]
    replacement: tuple[str, ...]


def _names(values, legal):
    require(type(values) is list and all(type(v) is str and v in legal for v in values))
    require(len(values) == len(set(values)))
    return set(values)


def normalize(model, action, spec, installed):
    require(type(action) is str and any(action in r.actions for r in model.cases))
    require(type(spec) is dict and set(spec) == {"incidents", "upgrades"})
    incidents, upgrades = spec["incidents"], spec["upgrades"]
    require(type(incidents) is dict and type(upgrades) is dict)
    require("healthy" not in incidents and set(upgrades) <= set(model.reads))
    require(isinstance(installed, (list, tuple)))
    live = _names(list(installed), upgrades)
    modes = {"healthy": (set(), set())}
    for name, item in incidents.items():
        require(type(name) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name))
        require(type(item) is dict and set(item) <= {"down", "may_miss"})
        down = _names(item.get("down", []), model.reads)
        lag = _names(item.get("may_miss", []), model.reads)
        require(not down & lag)
        modes[name] = (down, lag)
    if len(model.cases) * len(modes) > 1024:
        raise Limit("more than 1024 row and incident combinations")
    unavailable = {}
    for key, item in upgrades.items():
        require(
            type(item) is dict
            and {"setup", "cost"} <= set(item) <= {"setup", "cost", "down_in"}
        )
        require(
            all(
                type(item[x]) is int and 0 < item[x] <= 999999
                for x in ("setup", "cost")
            )
        )
        unavailable[key] = _names(item.get("down_in", []), incidents)
    worlds = []
    for row in model.cases:
        for mode, (down, lag) in modes.items():
            current = []
            replacement = []
            for key, bit in zip(model.reads, row.bits, strict=True):
                value = (
                    "-" if key in down else ("01" if bit == "1" and key in lag else bit)
                )
                current.append(value)
                if key in upgrades:
                    value = "-" if mode in unavailable[key] else bit
                replacement.append(value)
            worlds.append(
                Scenario(
                    row.name,
                    action in row.actions,
                    mode,
                    tuple(current),
                    tuple(replacement),
                )
            )
    return worlds, live


def profile(model, spec, worlds, active):
    prices = tuple(
        spec["upgrades"][key]["cost"] if key in active else c
        for key, c in zip(model.reads, model.costs, strict=True)
    )
    views = [
        tuple(
            (w.replacement if k in active else w.current)[i]
            for i, k in enumerate(model.reads)
        )
        for w in worlds
    ]
    return prices, views


def overlap_incidents(model, action, spec):
    """Add every pairing of one pure lag mode and one pure outage mode.

    The outage determines unavailable reads. Upgrades inherit the outage-mode
    and lag-mode failures of their own route. This does not combine two outages.
    """
    from copy import deepcopy

    normalize(model, action, spec, ())
    result = deepcopy(spec)
    modes = spec["incidents"]
    lag = [k for k, v in modes.items() if v.get("may_miss") and not v.get("down")]
    outages = [k for k, v in modes.items() if v.get("down") and not v.get("may_miss")]
    require(lag and outages)
    if (1 + len(modes) + len(lag) * len(outages)) * len(model.cases) > 1024:
        raise Limit("more than 1024 row and incident combinations")
    for i, a in enumerate(lag):
        for j, b in enumerate(outages):
            name = f"overlap_{i}_{j}"
            require(name not in modes)
            down = modes[b]["down"]
            result["incidents"][name] = dict(
                down=list(down),
                may_miss=[k for k in modes[a]["may_miss"] if k not in down],
            )
            for item in result["upgrades"].values():
                if a in item.get("down_in", []) or b in item.get("down_in", []):
                    item["down_in"].append(name)
    return result
