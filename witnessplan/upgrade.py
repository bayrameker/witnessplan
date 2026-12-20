# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Check how a candidate worker interprets tags in outstanding checkpoints."""

from functools import lru_cache

from .model import Limit


class InvalidUpgrade(ValueError):
    """A fixed diagnostic safe to print without echoing the input."""


def _name(value):
    return (
        type(value) is str
        and value.isprintable()
        and bool(value)
        and value.strip() == value
    )


def _groups(mapping, *, empty=False):
    if type(mapping) is not dict or not all(map(_name, mapping)):
        raise InvalidUpgrade("Expected an object with nonempty names.")
    for values in mapping.values():
        if (
            type(values) is not list
            or (not values and not empty)
            or not all(map(_name, values))
            or len(values) != len(set(values))
        ):
            raise InvalidUpgrade("Expected a list of distinct names in each group.")


def _validate(saved, candidate):
    _groups(saved)
    if not saved:
        raise InvalidUpgrade("The saved tag map is empty.")
    if type(candidate) is not dict or set(candidate) != {"budget", "readers", "plan"}:
        raise InvalidUpgrade("Expected exactly budget, readers and plan.")
    budget, readers, plan = (candidate[k] for k in ("budget", "readers", "plan"))
    if type(budget) is not int or budget < 0:
        raise InvalidUpgrade("The read budget must be a nonnegative integer.")
    _groups(readers)
    _groups(plan, empty=True)
    if saved.keys() != plan.keys():
        raise InvalidUpgrade("The plan must cover exactly the saved tags.")
    if any(name not in readers for order in plan.values() for name in order):
        raise InvalidUpgrade("The plan refers to an unknown reader.")
    routes = {route for group in saved.values() for route in group}
    if any(route not in routes for group in readers.values() for route in group):
        raise InvalidUpgrade("A reader names a route outside the saved map.")
    if len(readers) > 64 or any(len(group) > 16 for group in saved.values()):
        raise Limit("Upgrade check supports 64 readers and 16 routes per tag.")


def _planner(readers):
    # On a run of misses, a correct worker must cover every possible route.
    # Any cover has a reader for the first outstanding route. Try each such
    # reader first and solve the strictly smaller residual problem.
    sets = {name: frozenset(group) for name, group in sorted(readers.items())}

    @lru_cache(maxsize=None)
    def cover(remaining):
        if cover.cache_info().misses > 65536:
            raise Limit("Upgrade check exceeded 65536 distinct search states.")
        if not remaining:
            return ()
        first = min(remaining)
        best = None
        for name, group in sets.items():
            if first not in group:
                continue
            tail = cover(remaining - group)
            if tail is not None and (best is None or 1 + len(tail) < len(best)):
                best = (name, *tail)
                if len(best) == 1:
                    break
        return best

    return cover


def check_upgrade(saved, candidate):
    """Audit the supplied all-miss plans and independently find minimum covers.

    Each reader answers truthfully for a fixed intent on a closed snapshot.
    The plan stops on the first hit. A miss excludes only the reader's routes.
    The report describes the contract and never authorizes a retry.
    """
    _validate(saved, candidate)
    readers, budget = candidate["readers"], candidate["budget"]
    cover = _planner(readers)
    reports = {}
    for tag, routes in sorted(saved.items()):
        order = candidate["plan"][tag]
        prefix = order[:budget]
        missing = set(routes)
        for name in prefix:
            missing.difference_update(readers[name])
        best = cover(frozenset(routes))
        reports[tag] = {
            "passed": not missing and len(order) <= budget,
            "over_budget": len(order) > budget,
            "checked_prefix": prefix,
            "unresolved_routes": sorted(missing),
            "minimum_reads": None if best is None else len(best),
            "minimum_plan": None if best is None else list(best),
            "fits_budget": best is not None and len(best) <= budget,
        }
    return {
        "passed": all(item["passed"] for item in reports.values()),
        "feasible": all(item["fits_budget"] for item in reports.values()),
        "budget": budget,
        "tags": reports,
    }


def summarize_upgrade(report):
    status = "PASS" if report["passed"] else "FAIL"
    lines = [f"{status}  Read budget per saved tag = {report['budget']}"]
    for tag, item in report["tags"].items():
        label = f"Tag {tag!r}"
        if item["over_budget"]:
            lines.append(f"{label} exceeds the read budget.")
        if item["unresolved_routes"]:
            route = item["unresolved_routes"][0]
            prefix = item["checked_prefix"]
            lines.append(
                f"{label} cannot distinguish a missing receipt from one in {route!r} "
                f"after {prefix!r} returns no hits."
            )
        if item["minimum_plan"] is None:
            lines.append(f"{label} has no complete lookup with these readers.")
        else:
            count = item["minimum_reads"]
            noun = "lookup" if count == 1 else "lookups"
            lines.append(
                f"{label} needs at least {count} {noun}. "
                f"One option is {item['minimum_plan']!r}."
            )
    return "\n".join(lines)
