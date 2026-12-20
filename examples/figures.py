# SPDX-License-Identifier: AGPL-3.0-only
"""Render the dispatch figures from contract rows and checked audits."""

import json
import sys
from html import escape
from pathlib import Path

from witnessplan import audit, restrict, review, verify_audit

from .dispatch_lab import MODEL, REVISED

ASSETS = Path(__file__).resolve().parents[1] / "docs" / "assets"
GIVEN = {"lookup_hit": 0, "attempt_closed": 1}


def _svg(title, description, height, body):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="{height}" viewBox="0 0 1040 {height}" role="img" aria-labelledby="title description">
<title id="title">{escape(title)}</title>
<desc id="description">{escape(description)}</desc>
<style>
text {{ font: 20px "IBM Plex Sans", "Segoe UI", sans-serif; fill:#152f43 }}
.heading {{ font-weight:600; font-size:23px }}
.caption {{ font-size:18px; fill:#465d70 }}
.code {{ font: 600 19px "IBM Plex Mono", monospace }}
.yes {{ fill:#086557 }}
.no {{ fill:#a03623 }}
</style>
<rect width="1040" height="{height}" fill="#f7f9fa"/>
{body}
</svg>
'''


def _text(x, y, label, style="", anchor="middle"):
    return f'<text class="{style}" text-anchor="{anchor}" x="{x}" y="{y}">{escape(str(label))}</text>'


def collision():
    """Follow the actual conflicting pair across the four columns."""
    report = audit(REVISED)
    verify_audit(REVISED, report)
    cut = next(cut for cut in report["cuts"] if cut["without"] == ["audit_receipt"])
    by_name = {r.name: r for r in REVISED.cases}
    rows = [by_name[key] for key in cut["conflict"]["cases"]]
    titles = {"never_accepted": "Never accepted", "stale_receipt": "Already committed"}
    labels = {
        "lookup_hit": "Index hit",
        "attempt_closed": "Closed",
        "receipt_exists": "Receipt",
        "audit_receipt": "Audit",
    }
    centers = (320, 453, 586, 735)
    parts = [
        '<rect x="250" y="21" width="406" height="232" rx="8" fill="#e6edf2"/>',
        '<rect x="674" y="21" width="122" height="232" rx="8" fill="#d9efe8"/>',
        _text(26, 57, "Actual state", "heading", "start"),
        _text(914, 57, "Action", "heading"),
    ]
    for x, read in zip(centers, REVISED.reads, strict=True):
        parts.append(_text(x, 57, labels[read], "heading"))
    for row, y, color in zip(rows, (114, 204), ("#24518c", "#006656"), strict=True):
        (action,) = row.actions
        parts.extend(
            [
                _text(26, y + 6, titles[row.name], "", "start"),
                f'<path d="M239 {y}H818" stroke="{color}" stroke-width="2.5"/>',
                f'<path d="M808 {y - 6}l12 6-12 6" fill="{color}"/>',
                _text(836, y + 6, action, "code", "start"),
            ]
        )
        for x, bit in zip(centers, row.bits, strict=True):
            fill = color if x == centers[-1] else "white"
            ink = "white" if fill == color else color
            parts.extend(
                [
                    f'<circle cx="{x}" cy="{y}" r="23" stroke="{color}" stroke-width="2" fill="{fill}"/>',
                    f'<text x="{x}" y="{y + 7}" text-anchor="middle" class="code" style="fill:{ink}">{bit}</text>',
                ]
            )
    parts.extend(
        [
            _text(453, 284, "Identical answers", "caption"),
            _text(735, 284, "Decisive bit", "caption"),
        ]
    )
    return _svg(
        "Which observation separates the two outcomes?",
        "The index, closure and receipt bits agree. The audit bit separates retry from use_receipt.",
        308,
        "\n".join(parts),
    )


def _node(x, y, label, sufficient):
    fill, stroke, style, status = (
        ("#d9efe8", "#549686", "yes", "Decidable")
        if sufficient
        else ("#fbe7df", "#c58770", "no", "Blocked")
    )
    return f'''<rect x="{x - 98}" y="{y - 35}" width="196" height="70" rx="7" stroke="{stroke}" fill="{fill}"/>
{_text(x, y - 5, label, "heading")}
{_text(x, y + 21, status, style)}'''


def availability():
    """Draw the full availability lattice after conditioning on a closed attempt."""
    parts = ['<path d="M520 25V380" stroke="#bccbd5"/>']
    for model, x, heading in (
        (MODEL, 260, "Primary is authoritative"),
        (REVISED, 780, "Primary may lag"),
    ):
        subset = restrict(model, GIVEN)
        report = audit(subset)
        verify_audit(subset, report)
        parts.append(_text(x, 42, heading, "heading"))
        parts.append(
            f'<path d="M{x} 108l-128 113 128 113 128-113Z" fill="none" stroke="#748897" stroke-width="2.5"/>'
        )
        for dx, y, label, available in [
            (0, 108, "Both", subset.reads),
            (-128, 221, "Primary only", ["receipt_exists"]),
            (128, 221, "Audit only", ["audit_receipt"]),
            (0, 334, "Neither", []),
        ]:
            ok = any(set(group) <= set(available) for group in report["sufficient"])
            parts.append(_node(x + dx, y, label, ok))
    return _svg(
        "What happens when receipt sources go offline?",
        "Each step down loses one data source. Only the primary-only state changes from decidable to blocked.",
        400,
        "\n".join(parts),
    )


def workflow():
    """Compare policy predictions to the ledger for the same stale-receipt trial."""
    report = review(MODEL, REVISED)
    cases = [row for row in report["cases"] if row["issues"]]
    if len(cases) != 1 or cases[0]["name"] != "stale_receipt":
        raise ValueError("update the example for the new regression")
    result = json.loads((ASSETS.parent / "results" / "matrix.json").read_text())[
        "stale_receipt"
    ]
    parts = [
        '<rect width="1040" height="74" fill="#132f40"/>',
        '<text x="30" y="46" class="heading" style="fill:white">One job committed before the HTTP 504.</text>',
        '<text x="1010" y="46" text-anchor="end" class="code" style="fill:#a3e6cf">INDEX MISS  /  ATTEMPT CLOSED</text>',
    ]
    for x, label in [
        (117, "Policy"),
        (365, "Receipt check"),
        (651, "Decision"),
        (909, "SQLite result"),
    ]:
        parts.append(_text(x, 116, label, "caption"))
    for y, key, trial, title, shade, ink in [
        (171, "current", "original", "Current", "#fbe7df", "#a03623"),
        (272, "candidate", "revised", "Candidate", "#d9efe8", "#086557"),
    ]:
        path = cases[0][key]
        actual = result[trial]
        if (
            actual["action"] != path["action"]
            or actual["spent"] != path["cost"]
            or actual["reads"] != [s["read"] for s in path["path"]]
        ):
            raise ValueError("ledger run and checked decision disagree")
        last = path["path"][-1]
        rows = actual["rows"]
        parts.extend(
            [
                _text(117, y, title, "heading"),
                _text(117, y + 26, f"{path['cost']} units", "caption"),
                f'<path d="M204 {y + 5}H820" stroke="#79919d" stroke-width="2"/>',
                f'<rect x="231" y="{y - 25}" width="268" height="60" rx="6" fill="white" stroke="#adc2ce"/>',
                _text(365, y + 12, f"{last['read']} = {last['value']}", "code"),
                f'<rect x="547" y="{y - 25}" width="208" height="60" rx="6" fill="white" stroke="#adc2ce"/>',
                _text(651, y + 12, path["action"], "code"),
                f'<rect x="814" y="{y - 25}" width="190" height="60" rx="6" fill="{shade}"/>',
                f'<text x="909" y="{y + 12}" text-anchor="middle" class="heading" style="fill:{ink}">{rows} '
                + ("rows" if rows != 1 else "row")
                + "</text>",
            ]
        )
        for x in (228, 544, 811):
            parts.append(f'<path d="M{x - 10} {y}l10 5-10 5" fill="#79919d"/>')
    return _svg(
        "A duplicate write and a checked alternative",
        "The stale primary leads to retry and two rows. The audit ledger leads to using the existing receipt and one row.",
        342,
        "\n".join(parts),
    )


def figures():
    return {
        "workflow.svg": workflow(),
        "collision.svg": collision(),
        "availability.svg": availability(),
    }


if __name__ == "__main__":
    for name, svg in figures().items():
        if sys.argv[1:] == ["--write"]:
            (ASSETS / name).write_bytes(svg.encode())
        elif sys.argv[1:] or (ASSETS / name).read_bytes() != svg.encode():
            raise SystemExit(
                "Run python3 -m examples.figures --write to regenerate the diagrams."
            )
        print(name)
