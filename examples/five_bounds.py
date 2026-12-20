# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Generate adversary certificates for all ternary trees on the seven-row table.

Specific to examples/five.wp. Print the complete module with python3 -m examples.five_bounds.
"""

from functools import cache
from pathlib import Path

header = """
-- Even repeated reads are allowed in the lower-bound argument.
data Void : Type 0 where
data Agrees : Verdict → Verdict → Type 0 where
  matchAllow : Agrees allow allow
  matchDeny : Agrees deny deny

clash : (v : Verdict) → Agrees allow v → Agrees deny v → Void
clash allow a b = elim b [ ]
clash deny a b = elim a [ ]

data Query : Type 0 where
  q1 : Query
  q2 : Query
  q3 : Query
  q4 : Query
  q5 : Query

lookup : Query → View → Answer
lookup q1 (bits a b c d e) = a
lookup q2 (bits a b c d e) = b
lookup q3 (bits a b c d e) = c
lookup q4 (bits a b c d e) = d
lookup q5 (bits a b c d e) = e

select : Answer → Verdict → Verdict → Verdict → Verdict
select lo a b c = a
select hi a b c = b
select lost a b c = c
"""


def generate(source):
    view = {
        r.split()[1]: r.split()[4:]
        for r in source.splitlines()
        if r.startswith("observe w")
    }
    target = {
        r.split()[1]: r.split()[-1]
        for r in source.splitlines()
        if r.startswith("target w")
    }
    assert len(view) == len(target) == 42 and all(len(v) == 5 for v in view.values())
    intact = tuple(w for w in view if "lost" not in view[w])
    assert len(intact) == 7
    out = [header]
    for d in range(1, 5):
        child = "Verdict" if d == 1 else f"Tree{d - 1}"
        rhs = " ".join(x if d == 1 else f"(run{d - 1} {x} v)" for x in "abc")
        out.append(f"""data Tree{d} : Type 0 where
  node{d} : Query → {child} → {child} → {child} → Tree{d}
run{d} : Tree{d} → View → Verdict
run{d} (node{d} q a b c) v = select (lookup q v) {rhs}
""")

    # Search for a branch preserving ambiguity, then retain only the worlds
    # actually used in that contradiction. The kernels check the chosen branch.
    @cache
    def witness(rows, depth):
        pos = [w for w in rows if target[w] == "allow"]
        neg = [w for w in rows if target[w] == "deny"]
        if not (pos and neg):
            return None
        if depth == 0:
            return ("clash", (pos[0], neg[0]))
        children = []
        for j in range(5):
            ans = answer(rows, depth, j)
            if not ans:
                return None
            children.append(ans)
        key = f"obstruction{len(out)}"
        used = sorted(set(w for (_, (_, ws)) in children for w in ws))
        assumptions = " → ".join(
            f"Agrees {target[w]} (run{depth} t (observe {w}))" for w in used
        )
        lines = [
            f"{key} : (t : Tree{depth}) → {assumptions} → Void",
            f"unfolding run{depth} observe lookup select",
        ]
        names = " ".join("h" + w for w in used)
        for i, (var, (child, ws)) in enumerate(children, 1):
            args = " ".join("h" + w for w in ws)
            lines.append(
                f"{key} (node{depth} q{i} a b c) {names} = {child} {var} {args}"
            )
        out.append("\n".join(lines) + "\n")
        return key, tuple(used)

    def answer(rows, depth, j):
        for label, var in zip(("lo", "hi", "lost"), "abc"):
            group = tuple(w for w in rows if view[w][j] == label)
            child = witness(group, depth - 1)
            if child:
                return var, child

    def theorem(name, depth, j=None):
        rows = tuple(view) if depth >= 3 else intact
        if j is None:
            lemma, ws = witness(rows, depth)
            var = "t"
            args = f"(t : Tree{depth})"
            tree = "t"
            clause = "t"
        else:
            var, (lemma, ws) = answer(rows, depth, j - 1)
            args = f"(a b c : Tree{depth - 1})"
            tree = f"(node{depth} q{j} a b c)"
            clause = "a b c"
        if rows == intact:
            statement = " → ".join(
                f"Agrees (target {w}) (run{depth} {tree} (observe {w}))" for w in rows
            )
            hs = " ".join("h" + w for w in rows)
            proof = " ".join("h" + w for w in ws)
        else:
            statement = (
                f"((w : World) → Agrees (target w) (run{depth} {tree} (observe w)))"
            )
            hs = "h"
            proof = " ".join(f"(h {w})" for w in ws)
        out.append(f"""{name} : {args} → {statement} → Void
unfolding target observe lookup select run{depth}
{name} {clause} {hs} = {lemma} {var} {proof}
""")

    theorem("noThree", 3)
    for j in (1, 2, 3, 5):
        theorem(f"noFourFrom{j}", 4, j)
    theorem("noOneIntact", 1)
    for j in (1, 4, 5):
        theorem(f"noTwoFrom{j}Intact", 2, j)
    for j, next_query, yes, no in ((2, 3, "allow", "deny"), (3, 1, "deny", "allow")):
        out.append(f"""intact{j} : Tree2
intact{j} = node2 q{j} (node1 q4 allow deny deny) (node1 q{next_query} {yes} {no} deny) (node1 q1 deny deny deny)
""")
        out.append(f"data Clean{j} : World → Type 0 where")
        for w in intact:
            out.append(f"  row{j}_{w} : Clean{j} {w}")
        out.append(
            f"twoFrom{j} : (w : World) → Clean{j} w → Agrees (target w) (run2 intact{j} (observe w))"
        )
        out.append(f"unfolding target observe lookup select run1 run2 intact{j}")
        for w in intact:
            out.append(f"twoFrom{j} {w} row{j}_{w} = match{target[w].capitalize()}")
        for w in view:
            if w not in intact:
                out.append(f"twoFrom{j} {w} h = elim h [ ]")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    upper = Path(__file__).with_name("five.antt").read_text(encoding="utf-8")
    print(upper + generate(upper), end="")
