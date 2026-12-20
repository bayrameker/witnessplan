# How many attempts will a verdict cost?

Use `resilience` at design time to price an exact yes or no answer about a named action. Use [assess](decisions.md) to check evidence from a particular snapshot. A successful planning command never grants permission to perform the action.

## Read the budget before choosing a source

```sh
python3 -m witnessplan resilience examples/five.wp release --failures 1 --budget 4
```

The [synthetic example](../examples/five.wp) has five sources, all priced at one. A source may return an explicit failure, which costs the full price. Each source can be queried once. The result is a ternary policy with keys `0`, `1` and, while a failure remains possible, `unavailable`. Every leaf gives the verdict on the action.

| Field in [the report](results/five.json) | Value | Question |
| --- | ---: | --- |
| `nominal` | 2 | How much is needed with no failures? |
| `announced` | 3 | What if we learn which sources are down for free at the start? |
| `hidden` | 4 | What if we learn about each failure on the attempt? |
| `best_replan` | 5 | What if we always choose a cheapest failure-free continuation, resolving ties as well as possible? |
| `worst_replan` | 5 | How expensive can another such tie rule be? |

These are separate worst cases. In `first_reads`, each price includes the named first attempt and an optimal continuation for its column. The difference between `announced` and `hidden` measures what advance notice would save in the worst case. The gap between `hidden` and `best_replan` survives every local tie rule.

A good first read still leaves a choice. After a zero from `r4`, all four remaining sources can start a two-read plan when everything works. Only `r2` and `r3` keep the remaining three attempts sufficient under failure. The returned tree picks `r2`.

Follow one path on row `p2` with `r3` down. The answer to `r4` is zero, the answer to `r2` is one, and the request to `r3` fails. The last read, `r5`, returns one and separates `p2` from `n1`. Returning zero instead would forbid release. Treating the failed read itself as zero would discard a possible world.

Lower the budget to three and the CLI exits 1 with `over_budget`. JSON retains the cheapest policy for inspection. It exceeds the supplied cap. When no policy can work, `impossible` contains an opposite pair and a set of lost sources that hides every difference. For instance, try `--failures 2` on this example. Invalid inputs exit 2. A search or export limit exits 3 and leaves the mathematical question open.

## Check a supplied tree

```python
import json
from pathlib import Path
from witnessplan import parse, verify_resilient_policy

model = parse(Path("examples/five.wp").read_text())
report = json.loads(Path("docs/results/five.json").read_text())
verify_resilient_policy(model, "release", report["policy"], failures=1, cost=4)
```

The [replay code](../witnessplan/resilience_check.py) checks every reachable branch against the original permissions and recomputes the tree's exact worst cost. It rejects repeated reads, missing failure branches, incorrect verdicts and misstated costs. It checks this policy. The search computes the comparative prices and global optimum. Pin the contract, action, failure count and acceptable price independently of any report you receive.

## What the kernels check

The general exporter supports unit prices and at most 128 combinations of row and failure set. It emits a proof of the supplied policy's verdict and cost bound. The extra lower bounds below are specific to the five-column example.

```sh
python3 -m witnessplan resilience examples/five.wp release --failures 1 --format antt > /tmp/five.antt
cmp /tmp/five.antt examples/five.antt
python3 -m examples.five_bounds > /tmp/five-bounds.antt
python3 check_antt.py
```

The final command needs [AnTT and antt-core on PATH](../VERIFICATION.md). It regenerates the module, checks it in a fresh cache, replays the named results with both kernels and tests four altered copies.

| Results | Statement on these rows |
| --- | --- |
| `bounded` | A charged decision expression resolves all 42 scenarios within four attempts. |
| `noThree` | No ternary tree of depth three resolves them all. |
| Four `noFourFrom*` terms | Starting with 1, 2, 3 or 5 cannot meet the four-attempt limit. |
| `noOneIntact` and three `noTwoFrom*Intact` terms | On intact rows one read fails to suffice, and starting with 1, 4 or 5 rules out depth two. |
| `twoFrom2` and `twoFrom3` | Both other starts work at depth two on intact rows. |

The [lower-bound generator](../examples/five_bounds.py) chooses a response for each possible query that leaves two verdicts indistinguishable by the remaining depth. The kernel checks the resulting case splits. The lower-bound type permits repeated queries. A shorter tree can be padded to full depth with constant-verdict subtrees, so impossibility carries over to the read-once setting.

Review the generated rows, targets and placement of charges. The conversion from an input file to the encoded problem and the link between the two representations of trees are outside the kernel proof. The model assumes a fixed snapshot and fixed unavailable sources. An incorrect bit, a changing target or a correlated outage affecting more columns than allowed invalidates the guarantee.

## Computational limits

The [planner](../witnessplan/resilience.py) counts distinct mixed states and emitted tree nodes, including leaves, against a combined limit of 50,000 by default. It checks which equal-cost column swaps preserve the verdict-labeled rows. Within such a group, only the counts of zeros, ones and failed attempts affect future prices. Query names are recovered from the actual history when building the tree.

On the [16-source regression case](../tests/test_resilience.py), the same policy needed 1,154,481 distinct mixed states with exchange detection disabled and 9,756 with it enabled. Both trees have 90 nodes. These are counts of states, not a timing guarantee. With distinct columns, the worst case is exponential. Start with a small contract and keep all prices in the same units.

## Run a policy on a closed attempt

The [order lab](../examples/order_lab.py) tests two stores during a migration. A legacy order has an index entry and receipt. A new order can have neither, one or both. The journal tracks every commit. Each predicate refers to one immutable attempt. A failed GET returns HTTP 503. The first POST always disconnects before sending any status line. The key control sends the same identifier twice and SQLite enforces uniqueness. For background see [Making retries safe with idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/).

Here is the missing-order schedule with the journal offline. The measurements happen through a callback. The verifier performs no writes.

```python
from pathlib import Path
from witnessplan import parse, resilience, run_resilient

model = parse(Path("examples/order.wp").read_text())
report = resilience(model, "retry", failures=1, budget=5)
assert report["status"] == "feasible"
answers = {"legacy_index": 0, "legacy_receipt": 0, "journal": None, "new_store": 0}
trace = run_resilient(
    model, "retry", report["policy"], lambda key: ("order-7.closed", answers[key]),
    snapshot="order-7.closed", failures=1, cost=report["costs"]["hidden"], budget=5,
)
assert trace["next"] == {"act": "allow"} and trace["spent"] == 4
```

The adapter replays the tree before asking for observations. Each reply must carry the snapshot label and a binary integer or `None` for unavailability. It stops before the first read if the bound is too high. It also stops if the label changes or too many reads fail. An invalid reply raises an error. Real callers must bind the operation ID, establish closure, handle callback errors by withholding action and guard the eventual write against races. A label alone cannot provide these properties.

To see the boundary, append `case pending 0000 -> hold` to a copy of the order model and rerun with zero failures. The conflicting rows agree on all four sources. A closure check or durable server key is necessary before relying on this interface to retry.
