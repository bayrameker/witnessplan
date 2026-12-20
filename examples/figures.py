# SPDX-License-Identifier: AGPL-3.0-only
"""Render the two dispatch figures from contract rows and checked audits."""

import sys
from html import escape
from pathlib import Path

from witnessplan import audit, restrict, verify_audit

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


def figures():
    return {"collision.svg": collision(), "availability.svg": availability()}


if __name__ == "__main__":
    for name, svg in figures().items():
        if sys.argv[1:] == ["--write"]:
            (ASSETS / name).write_bytes(svg.encode())
        elif sys.argv[1:] or (ASSETS / name).read_bytes() != svg.encode():
            raise SystemExit(
                "Run python3 -m examples.figures --write to regenerate the diagrams."
            )
        print(name)
