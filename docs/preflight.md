# The read you cannot make later

A retry handler can ask how many orders exist now. It cannot go back and ask how many existed a moment before the first write. The `preflight` command prices that distinction. Use it when you design a tool, or in CI when a dependency changes.

## Start with the possible histories

[This example](../examples/counter.wp) assumes one closed operation and an isolated counter. It increments once for a committed operation. A missing operation leaves it unchanged. Each read returns just the parity.

| Prior | Current | What happened | Retry |
| ---: | ---: | --- | --- |
| 0 | 0 | No increment | Allow |
| 0 | 1 | Committed | Deny |
| 1 | 1 | No increment | Allow |
| 1 | 0 | Committed | Deny |

Every value of the current bit occurs with both verdicts. Observing the prior bit makes a one-read recovery possible.

```sh
python3 -m witnessplan preflight examples/counter.wp retry --before prior --budget 1 > plan.json
python3 -m witnessplan check-preflight examples/counter.wp retry plan.json --before prior --budget 1
```

**Read the [result](results/preflight.json) in order.** The policy asks for `prior`. Persist that reply with the operation identity. Both branches reach an `after` node. If recovery is needed once the attempt is closed, follow only that subtree. Read `current` and compare the two bits. The application enforces the association with the original operation, checks closure and owns any subsequent write.

A plan is valid only for the supplied costs, column timing and allowed histories. If a pending operation and an absent one can produce the same two bits, add a pending row that forbids retry. The original problem then becomes impossible. External writers and resets also need their own rows. In a shared order ledger a record lookup by stable operation ID is usually more informative.

## What the budgets mean

- Repeat `--before NAME` for every column that can only be read before dispatch. All remaining columns are available only afterward. Classifying a historical measurement as a late read grants the planner impossible access to the past.
- `--budget B` is the maximum sum of charges on every recovery path. `--failures K` allows up to K failed late reads. Each attempt costs its full price and a failed read returns `unavailable`. Early replies must be reliable. Every specified history and every allowed failure pattern must be covered.
- `capture_cost` is the **minimum worst-case cost before dispatch** for the specified recovery budget. The planner may choose the next early read based on earlier replies. It can stop collecting facts as soon as the remaining histories admit an affordable late tree. This objective prices the two phases separately.
- Exit 0 means a feasible tree. A verified impossibility exits 1 in either command. Invalid input exits 2. A search or proof limit exits 3 and leaves the question open. A passing plan never authorizes a particular action.
- Supply the expected contract and flags to the checker yourself. Each state in `lower_bound` has a hex mask of surviving rows, an early marker or mask of unread late columns, and the remaining number of failures. A null bound means impossible. [How the proof works](../VERIFICATION.md#evidence-before-dispatch).

All reads are binary, read once, and the handoff does not itself select which history occurs. Each row describes an entire possible history. Model correlated stale answers with [incident policies](incidents.md) separately. A `preflight` tree assumes all successful answers are truthful. The solver caps its combined search and policy expansion at 50,000 nodes, within the standard model size limits.

## An example where early choices matter

Suppose a route selects one of four counters. The two route bits and all four prior parities are available before dispatch. Afterward the selected counter has two redundant read paths. One can fail. The late cap is two.

A fixed list must include six observations. Every counter can be selected and flipping either address bit can change the verdict. An adaptive plan reads two route bits and just the selected counter. It spends **three** units before dispatch. It then asks one current read, using the second if the first is unavailable. At a late cap of one, no early plan can guarantee a decision.

```sh
python3 -m examples.preflight_lab
```

The [lab](../examples/preflight_lab.py) generates all histories for zero, one and two route bits. It compares all fixed subsets against certified adaptive plans, both with and without a possible late failure. [Recorded prices](results/preflight-lab.json) include the impossible cases. This construction adapts the classical [address function](https://wdaochen.com/teaching/undergrad/lecture7.pdf) and does not predict general savings in production.
