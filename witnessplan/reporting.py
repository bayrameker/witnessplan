# SPDX-License-Identifier: AGPL-3.0-only
"""Standalone and CI-friendly presentations of a checked review."""

import json
from importlib.resources import files


def _path(result):
    if result is None:
        return "No policy"
    steps = [f"{s['read']}={s['value']}" for s in result["path"]]
    steps.append(result["action"] or "missing " + result["missing"])
    return "`" + " → ".join(steps) + "`"


def _markdown(report):
    candidate = report["candidate"]
    total = len(report["cases"])
    failed = report["failed"]
    verdict = "Block" if failed else "Pass"
    lines = [
        f"## WitnessPlan · {verdict}",
        "",
        f"Current policy passed **{total - failed} of {total}** revised cases.",
    ]
    if report["removed"]:
        lines.append(
            "Cases omitted from replay — "
            + ", ".join(f"`{label}`" for label in report["removed"])
            + "."
        )
    if report["budget"] is not None:
        lines.append(f"Read budget per case is {report['budget']}.")
    if report["current_cost"] is None:
        lines.append("At least one required read is missing.")
    else:
        lines.append(
            f"Current worst cost at revised prices is {report['current_cost']}."
        )
    if candidate["status"] == "impossible":
        labels = ", ".join(f"`{label}`" for label in candidate["cases"])
        lines.extend(
            [
                "",
                f"No policy exists. These cases share a view and have no common action — {labels}.",
            ]
        )
    else:
        cost = candidate["worst_cost"]
        lines.append(f"The minimum worst cost is {cost}.")
        if report["budget"] is not None and cost > report["budget"]:
            lines.append("No policy fits the budget.")
    if failed:
        lines.extend(
            [
                "",
                "| Case | Current path | Candidate path | Reason |",
                "| --- | --- | --- | --- |",
            ]
        )
        for row in report["cases"]:
            if row["issues"]:
                issues = ", ".join(key.replace("_", " ") for key in row["issues"])
                lines.append(
                    f"| `{row['name']}` | {_path(row['current'])} | {_path(row['candidate'])} | {issues} |"
                )
    return "\n".join(lines)


def render(report, fmt):
    if fmt == "markdown":
        return _markdown(report)
    if fmt == "json":
        return json.dumps(report, indent=2)
    if fmt == "html":
        template = (
            files("witnessplan").joinpath("review.html").read_text(encoding="utf-8")
        )
        payload = json.dumps(report, separators=(",", ":")).replace("<", "\\u003c")
        return template.replace("/*REPORT*/null", payload)
    raise ValueError("unknown review format")
