# SPDX-License-Identifier: AGPL-3.0-only
"""Render diagrams from checked contracts and local experiment results."""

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


def git_timeline():
    """Connect the decision snapshot to the outcome of each Git transaction."""
    results = json.loads((ASSETS.parent / "results" / "git.json").read_text())
    records = {row["scenario"]: row for row in results}
    labels = [
        ("stale", "Approval for A", "No write attempted"),
        ("lookup_offline", "Lookup offline", "No write attempted"),
        ("target_moved", "Approval for B", "Target moves to C"),
        ("approval_revoked", "Approval for B", "Approval revoked"),
        ("approved", "Approval for B", "Both refs unchanged"),
    ]
    colors = {
        "allow": ("#daefe8", "#075f52"),
        "deny": ("#fbe6df", "#982d14"),
        "unresolved": ("#fff0cf", "#805309"),
    }
    parts = [
        '<rect width="1040" height="66" fill="#132f40"/>',
        '<text x="26" y="42" class="heading" style="fill:white">Agent proposes deploy</text>',
        '<text x="1010" y="41" class="code" text-anchor="end" style="fill:#a3e6cf">TARGET B   /   TESTS PASSED</text>',
    ]
    for x, label in [
        (24, "Evidence"),
        (300, "WitnessPlan"),
        (535, "Before the write"),
        (823, "Git marker"),
    ]:
        parts.append(_text(x, 108, label, "heading", "start"))
    for i, (name, evidence, detail) in enumerate(labels):
        y = 155 + 64 * i
        row = records[name]
        verdict = row["verdict"]
        bg, ink = colors[verdict]
        status = {"changed": "Blocked", "created": "Created", "skipped": "Skipped"}[
            row["transaction"]
        ]
        if (row["transaction"] == "created") != row["marker"]:
            raise ValueError("inconsistent Git marker")
        parts += [
            f'<path d="M24 {y - 30}H1016" stroke="#d3dfe4"/>',
            _text(24, y + 7, evidence, "", "start"),
            f'<rect x="294" y="{y - 20}" width="155" height="40" rx="5" fill="{bg}"/>',
            f'<text x="371" y="{y + 7}" text-anchor="middle" class="code" style="fill:{ink}">{verdict}</text>',
            _text(535, y + 7, detail, "", "start"),
            _text(
                823,
                y + 7,
                status,
                {"changed": "no", "created": "yes", "skipped": "caption"}[
                    row["transaction"]
                ],
                "start",
            ),
        ]
        for x in [266, 507, 799]:
            parts.append(
                f'<path d="M{x - 28} {y}h28m-7 -5l7 5-7 5" stroke="#879ca8" stroke-width="1.7" fill="none"/>'
            )
    return _svg(
        "A valid proposal can still be stopped at write time",
        "Five Git lab runs. Two valid snapshot decisions meet changed refs. Only unchanged refs create a marker.",
        452,
        "\n".join(parts),
    )


def first_reads():
    """Compare the best continuation after each forced first read."""
    from witnessplan import parse, resilience

    model = parse(Path(__file__).with_name("five.wp").read_text())
    report = resilience(model, "release", failures=1, budget=4)
    if report != json.loads((ASSETS.parent / "results" / "five.json").read_text()):
        raise ValueError("the five-read report changed")
    parts = [
        '<rect width="1040" height="70" fill="#152f43"/>',
        '<text x="30" y="44" class="heading" style="fill:white">Which source should the verifier read first?</text>',
        '<text x="1010" y="43" text-anchor="end" class="code" style="fill:#a3e6cf">BUDGET    4 READS</text>',
        _text(33, 114, "Start", "heading", "start"),
        _text(170, 114, "All available", "heading", "start"),
        _text(488, 114, "One hidden failure", "heading", "start"),
        _text(855, 114, "Budget", "heading", "start"),
    ]
    for i, row in enumerate(report["first_reads"]):
        y = 157 + i * 52
        ok = row["hidden"] <= report["budget"]
        if ok:
            parts.append(
                f'<rect x="14" y="{y - 23}" width="1012" height="46" rx="4" fill="#d9efe8"/>'
            )
        parts.append(_text(36, y + 6, row["read"], "code", "start"))
        for x, key in [(170, "nominal"), (488, "hidden")]:
            value = row[key]
            for j in range(value):
                color = (
                    "#365a73" if key == "nominal" else ("#086557" if ok else "#859baa")
                )
                if j >= report["budget"]:
                    color = "#a03623"
                parts.append(
                    f'<rect x="{x + j * 50}" y="{y - 11}" width="46" height="22" rx="2" fill="{color}"/>'
                )
            parts.append(_text(x + value * 50 + 10, y + 6, value, "code", "start"))
        parts.append(
            _text(
                855,
                y + 6,
                "Fits" if ok else "Over by 1",
                "yes" if ok else "no",
                "start",
            )
        )
    parts.extend(
        [
            '<path d="M686 133V390" stroke="#152f43" stroke-dasharray="4 4" stroke-width="1.5"/>',
            _text(
                33,
                423,
                "Each block is one paid attempt. Both columns include the first read and an optimal continuation.",
                "caption",
                "start",
            ),
        ]
    )
    return _svg(
        "The first read changes the required budget",
        "Only r4 guarantees a decision within four attempts if one read can fail.",
        448,
        "\n".join(parts),
    )


def retry_trace():
    """Compare recorded decisions after the same lost response and joint incident."""
    data = json.loads((ASSETS.parent / "results" / "overlap.json").read_text())
    rows = {
        row["strategy"]: row
        for row in data["runs"]
        if row["case"] == "legacy"
        and row["outage"] == "legacy_index"
        and row["behind"] == ["legacy_receipt"]
    }
    sources = {
        "legacy_index": "Index",
        "legacy_receipt": "Receipt",
        "journal": "Journal",
        "new_store": "Store",
    }
    policies = {
        "resilient": "Outage only",
        "upgraded": "Separate incidents",
        "overlap": "Joint incidents",
    }
    parts = [
        _text(
            26,
            41,
            "Order committed   /   Reply lost   /   Index offline   /   Receipt stale",
            "heading",
            "start",
        ),
        '<path d="M25 62H1015" stroke="#bfd1d9"/>',
        _text(26, 96, "Policy", "caption", "start"),
        _text(256, 96, "Reads in sequence", "caption", "start"),
        _text(790, 96, "Cost", "caption"),
        _text(922, 96, "Final state", "caption"),
    ]
    for i, (strategy, label) in enumerate(policies.items()):
        row = rows[strategy]
        y = 146 + i * 78
        parts.append(_text(26, y + 7, label, "", "start"))
        for j, event in enumerate(row["events"]):
            x = 256 + j * 166
            value = event["value"]
            bg = "#fbe7df" if value is None else "#d9efe8" if value else "#e2ebf0"
            if j:
                parts.append(_text(x - 13, y + 6, "→", "caption"))
            parts.append(
                f'<rect x="{x}" y="{y - 25}" width="140" height="50" rx="6" fill="{bg}"/>'
            )
            parts.append(
                _text(
                    x + 70,
                    y + 6,
                    sources[event["read"]]
                    + " "
                    + ("off" if value is None else str(value)),
                    "code",
                )
            )
        parts.append(_text(790, y + 7, row["spent"], "code"))
        parts.append(
            _text(
                922,
                y + 7,
                "Duplicate" if row["orders"] == 2 else "One order",
                "no heading" if row["orders"] == 2 else "yes heading",
            )
        )
    parts.extend(
        [
            '<path d="M25 351H1015" stroke="#bfd1d9"/>',
            _text(
                26,
                392,
                "The receipt returns 0 with HTTP 200. Only the last policy asks the current journal.",
                "caption",
                "start",
            ),
        ]
    )
    return _svg(
        "Which policy retries a committed order?",
        "When the index is offline the first two trees accept a stale receipt. The third sees the commit in the journal and stops the retry.",
        418,
        "\n".join(parts),
    )


def retry_evidence():
    """Report only decisions visible at the first repeat, in archived call order."""
    data = json.loads((ASSETS.parent / "results" / "saferetry.json").read_text())[
        "full"
    ]["all"]
    groups = [
        ("Decided already", "retry_needed", "hold_duplicate", "#006660"),
        ("One more lookup", "read_needed", "read_duplicate", "#24518c"),
        ("Baseline missing", "ambiguous_needed", "ambiguous_duplicate", "#964328"),
    ]
    n = data["proposals"]
    parts = [
        _text(
            29,
            43,
            f"What could a verifier know before {n} first retries?",
            "heading",
            "start",
        )
    ]
    x = 30
    for name, left, right, color in groups:
        size = data[left] + data[right]
        width = 980 * size / n
        parts.append(
            f'<rect x="{x:.2f}" y="73" width="{width:.2f}" height="44" fill="{color}"/>'
        )
        parts.append(
            f'<text x="{x + width / 2:.2f}" y="102" text-anchor="middle" class="code" style="fill:white">{size}</text>'
        )
        x += width
    if abs(x - 1010) > 0.001:
        raise ValueError("unaccounted first retries")
    for x, label in [(469, "Needed retry"), (705, "Duplicate"), (913, "Total")]:
        parts.append(_text(x, 162, label, "caption"))
    for j, (label, left, right, color) in enumerate(groups):
        y = 207 + 52 * j
        parts.extend(
            [
                f'<rect x="30" y="{y - 15}" width="16" height="16" fill="{color}"/>',
                _text(63, y, label, "", "start"),
                _text(469, y, data[left], "code"),
                _text(705, y, data[right], "code"),
                _text(913, y, data[left] + data[right], "code"),
            ]
        )
    parts.extend(
        [
            '<path d="M30 336H1010" stroke="#bfd1d9"/>',
            _text(
                30,
                374,
                "SafeRetry-Bench   /   Single writes, no key   /   Offline replay of published agent calls",
                "caption",
                "start",
            ),
        ]
    )
    return _svg(
        "Evidence available at retry time",
        "The first group already has enough evidence. One additional lookup resolves the middle group. The last group lacks the original aggregate value.",
        400,
        "\n".join(parts),
    )


def retention():
    """Show why individual route pairs fit, yet the worker needs three tags."""
    run = json.loads((ASSETS.parent / "results/restart.json").read_text())
    choices = run["frontier"]
    groups = {}
    for trial in run["runs"]:
        groups.setdefault(trial["tag"], set()).add(trial["route"])
    parts = [
        _text(35, 44, "What must survive a restart?", "heading", "start"),
        _text(
            35,
            78,
            "Six routes   /   One possible failed read   /   Every attempt costs one",
            "caption",
            "start",
        ),
        '<path d="M34 104H1006M34 312H1006" stroke="#bfd1d9"/>',
    ]
    for y, label in ((144, "Read budget"), (208, "Tags needed"), (272, "Bits per tag")):
        parts.append(_text(35, y, label, "heading", "start"))
    for i, point in enumerate(choices):
        x = 278 + 114 * i
        selected = point["budget"] == run["max_cost"]
        if selected:
            parts.append(
                f'<rect x="{x - 48}" y="114" width="96" height="186" rx="8" fill="#c5ece3"/>'
            )
        for y, field in ((144, "budget"), (208, "messages"), (272, "bits")):
            v = point[field]
            parts.append(
                _text(
                    x,
                    y,
                    "×" if v is None else v,
                    "code " + ("no" if v is None else "yes" if selected else ""),
                )
            )
    parts.append(_text(35, 358, "At three reads", "heading yes", "start"))
    for tag, routes in sorted(groups.items()):
        x = 242 + 261 * tag
        label = " or ".join(map(str, sorted(routes)))
        parts.extend(
            [
                f'<rect x="{x}" y="326" width="242" height="48" rx="6" fill="#e1eaef"/>',
                _text(x + 121, 357, f"{tag:02b}  →  route {label}", "code"),
            ]
        )
    parts.append(
        _text(
            35,
            416,
            "×   No exact decision fits. Bits count route information only. The host still needs the intent and policy version.",
            "caption",
            "start",
        )
    )
    return _svg(
        "Durable route information versus recovery reads",
        "Three reads require three labels. Four reads require two labels. Seven reads need no route information.",
        448,
        "\n".join(parts),
    )


def figures():
    return {
        "retention.svg": retention(),
        "evidence.svg": retry_evidence(),
        "order.svg": retry_trace(),
        "first-reads.svg": first_reads(),
        "git.svg": git_timeline(),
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
