# What the checks establish

## Contract semantics

Let W be the listed worlds. Each world w supplies one immutable observation vector O(w) and a nonempty set A(w) of allowed actions. An action function f is valid when f(O(w)) belongs to A(w) for every listed w. Its argument is an observation vector. It cannot inspect a world identifier.

A solution exists exactly when every group of identical observation vectors has a nonempty action intersection. Necessity follows because f returns one answer on that vector. For sufficiency, read every bit and choose one common action per group. This argument assumes deterministic observations of a fixed state. A changing catalog or stale receipt needs additional modeling.

A conflict certificate lists worlds in one group. Removing redundant rows until every remaining row matters gives inclusion minimality. A smaller conflict could exist elsewhere. The JSON checker verifies equality of views, emptiness of the common action set and that removing each row restores an action.

## Two different cost questions

For an unresolved set S, a read q splits it into S0 and S1. The minimum worst-case cost is zero if there is already a shared action. Otherwise it is the minimum over splitting reads of the following expression.

```text
cost(q) + max(value(S0), value(S1))
```

A nonsplitting read has positive cost and provides no information. For each splitting read, any tree with that root must cover both smaller subproblems. Combining their optimal trees attains the bound. The implementation memoizes subsets. Read order breaks cost ties. Lexical order breaks action ties.

The extension command answers a different question about interface design. It enumerates subsets of proposed additional columns and minimizes their **total** declared cost. This models the cost of providing those fields. No external evidence is invented. Candidate values and prices come entirely from the proposal. Ties prefer fewer fields and then declaration order. Both searches can grow exponentially. Limits are 16 reads, 128 rows, 512 action allowances and 50,000 explored decision states.

## Three levels of checking

1. The Python verifier walks the supplied JSON tree against the model, checks every leaf and recomputes worst-case cost. Every branch must be reachable. Without a lower bound this checks legality and the reported cost only. With `--optimal` a policy must include a lower bound. If a bound is present the verifier always checks it.
2. A separate unit test enumerates all 2,401 assignments of nonempty subsets of three actions to the four two-bit worlds. A direct cost oracle compares the best one-read solution to reading both. This tests optimality for that family.
3. AnTT checks a generated theorem about a finite type of worlds, an observation function and an allowed-action relation. In the positive case the emitted tree is a function on views. In the negative case the proof rules out **every** function on views. There are no native extensions or additional axioms in these examples.

```text
sound      : (w : World) → Allowed w (decide (observe w))
impossible : (f : View → Action) → ((w : World) → Allowed w (f (observe w))) → Void
```

The proof applies to the declarations in the generated module. Review those declarations against the input. The parser, translation, optimization, Python runner, observation adapters, real-world completeness and expense of collecting evidence remain outside the theorem. Neither kernel establishes that execution of an action is safe in a live system. A consumer must independently enforce authorization and data freshness. If an observation prefix matches no listed case, step stops. A missing world that looks like a listed case can go undetected.

## Reproduce the checks

Both toolchains were built independently on Linux using the pinned Rust nightly, debug profile, with overflow checks enabled.

| Checkout | Revision |
| --- | --- |
| [Anthropic Rattle](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56/antt) | 3237c1496 |
| [Open Rattle](https://github.com/openrattleorg/rattle/tree/d674e0c42f199caa71c2902a4118d46e333d5c2a/antt) | d674e0c42 |

From the selected checkout's antt directory, build with `cargo build --locked -p antt -p antt-core`. Put that checkout's target/debug directory on PATH. Run the following checks from WitnessPlan.

```sh
python3 check_antt.py
python3 check_antt.py examples/triangle.wp
(cd proof && ANTT_NO_PROJECT_YAML=1 antt check --no-cache src)
```

Each toolchain ran 34 checks using both kernels. The runs cover ten policies and three impossibility results for the full examples, five conditional examples, eight availability diagram nodes, six proposal checks and two regressions. Both surface checkers rejected an altered decision branch, an altered observation table, an altered counterexample and an extra permission for a stale approval. The altered observation table invalidates the displayed proof term. Recompiling a different model might still produce a different valid impossibility proof.

For manual review, place the output of the antt command in src/Lib.antt in a disposable copy of the proof project. Run `antt check src` with a fresh ANTT_CACHE_DIR. Then use `antt-core --kernel both --show witness.sound "$ANTT_CACHE_DIR"` or substitute witness.impossible. Follow upstream guidance and use trusted local inputs and isolated caches.

## Checking optimality without rerunning synthesis

A legal tree proves an **upper bound** by giving a strategy. To establish a matching lower bound L, the producer includes a response to each possible cheaper first read. The verifier in [check.py](witnessplan/check.py) has no dependency on the optimizer.

The `lower_bound` object maps a lowercase hexadecimal subset mask to a positive integer `bound` and an `answers` object. Bit zero denotes the first case, bit one the second, and so on. In a conditioned report the surviving rows are renumbered in source order. The empty object proves the trivial bound of zero.

For every required positive claim, the verifier checks the following.

1. No common action exists. A shared leaf would cost zero.
2. Every splitting read with price p below the claim L has a supplied answer. The verifier computes the corresponding nonempty child directly from the table.
3. That child has a checked lower bound of at least L − p. A read costing at least L already meets the bound. A constant read can be deleted from any purported cheaper tree without changing its decisions.
4. Subsets strictly shrink. When a child is shared, its bound must meet every incoming obligation. Unused claims and extraneous answers fail validation.

By induction every possible first choice has a response forcing cost at least L. The root must prove at least the exact worst cost of the supplied legal tree. This establishes optimal worst-case cost under the finite snapshot semantics. This is a separate Python certificate check. The AnTT theorems concern permitted actions and their impossibility.

## Conditioning and budget

A restriction filters rows by the bits supplied by the caller, then removes known and unavailable columns. Removing an unavailable column can make formerly different rows indistinguishable. A zero-column view is legal. Empty support yields `outside_model` with no theorem. Nonempty support with no policy yields `insufficient_evidence` even if an individual answer could have been favorable. A policy over budget is returned as evidence alongside `budget_exceeded`. A plan uses a worst-case budget, so it may stop even when some paths would fit.

The scoped report does not authenticate its origin. Replaying a report asks whether it is valid for independently supplied evidence, availability and budget. A report that is also valid under another scope can pass there. Reads must refer to the same snapshot. No timestamp or concurrency guarantee is inferred.

## Replaying a revision

`compare` validates the supplied policy on the original contract, or synthesizes one if none is supplied. Every new row follows the original tree using read names, even if columns have moved. A missing read matters only if a path reaches it. Replayed cost uses updated prices and is unavailable if any path is incomplete. A compatible result means each selected action is permitted. It does not imply cost optimality or require the original branches to remain reachable.

For a disallowed action, `compare --antt` requires all original columns. The emitted module keeps the original `sound` theorem and defines the first failing view and revised action relation. The theorem `regression : RevisedAllowed (decide revised) → Void` rules out that specific old decision. It does not rule out a different policy. A missing column alone is insufficient to emit such a proof.

## Session replay

The [session checker](witnessplan/session.py) applies the plan checker before consuming each event. Each selected read belongs to the remaining columns and is removed after one attempt. Its cost cannot exceed the remaining budget because the verified tree fits that budget. A valid bit restricts the rows. Unavailability removes only the column. A changed label ends the session before the value can enter the evidence. A complete trace therefore has at most one attempt per declared read.

The [session tests](tests/test_session.py) enumerate 4 dispatch cases × 16 outage masks × 17 budgets, including zero. For each of these 1,088 runs the test checks spend, uniqueness and the permitted actions of every row consistent with the successful reads. Separate cases alter the transcript, change the snapshot and disable synthesis during replay. The [HTTP experiments](docs/experiments.md) test the observation assumptions separately. The AnTT checks cover the finite policies, conflicts and regression examples. Session execution and the HTTP adapters remain outside those proofs.

## Availability audits

For a fixed nonempty set of rows and a set of visible columns S, call S sufficient when each group of identical visible answers admits a common action. This property is monotone. Adding observations can only split groups, and the original common action remains available to each smaller group. Equivalently, a blocking outage remains blocking when more columns are lost.

The [producer](witnessplan/outages.py) evaluates projections onto every subset of remaining reads. With n reads there are 2ⁿ projections, at most 65,536. It tests immediate predecessors to retain only inclusion-minimal sufficient sets and inclusion-minimal blocking outages. Each blocking outage includes a conflict certificate. This audit asks which observations must be available. It ignores prices, read budgets, failure probabilities and the order in which outages occur.

The [checker](witnessplan/audit_check.py) independently verifies each sufficient set by grouping tuples of answers. It checks each negative witness against the contract with the claimed reads hidden. It then propagates both families to supersets. If a smaller claim implies a larger one in the same family, the larger claim violates minimality. For each availability mask, exactly one of the following must hold.

1. The visible reads contain a reported sufficient set.
2. The missing reads contain a reported blocking outage.

Any omission of a minimal claim leaves its own mask uncovered. Overlapping positive and negative claims violate consistency. The checker performs bounded set operations without calling the producer or synthesizing a tree.

The [exhaustive test](tests/test_audit.py) enumerates 2,401 assignments of action sets across four two-bit worlds. For each of the four visibility masks it directly tries mappings from views to actions, checking 9,604 classifications. This oracle also covers contracts in which only the intersection of three or more action sets is empty.

For the [availability diagram](docs/assets/availability.svg), the runner conditions each dispatch contract on a closed attempt and an index miss. It checks all four combinations of receipt sources for each contract. Five nodes admit a policy and three admit an impossibility proof. One of these checks also appears in the conditional examples. The total counts executions, including that repeat. AnTT checks each generated finite instance. Completeness of the audit for arbitrary inputs relies on the Python checker and the argument above.

## Policy reviews

[The review builder](witnessplan/reviews.py) checks the original policy against the original model and the candidate against the revised model. The candidate carries a lower bound or an impossibility certificate. For each revised row, replay follows read names in the supplied tree and charges the revised prices. A missing read blocks only a path that reaches it. An incomplete path has no full cost. Action legality and the optional budget are separate checks. Either can block the baseline.

The JSON checker validates both certificates and reconstructs every result, including read order, costs, issues, added and removed labels, and the final decision. It compares JSON values with strict numeric types. It runs no optimizer. The builder and checker share the replay code, so a bug in that code can affect both. The tests compare the results with the existing comparison command and controlled ledger observations.

The reviewer covers only revised rows. Omitting a case can hide an unsafe behavior. The optional trusted baseline binds the review to one exact certificate. Without it, any valid baseline for the supplied original contract is eligible. A report is an unsigned explanation. It cannot establish the authenticity of either contract, the availability of the sources or deployment of the candidate. The AnTT checks cover the underlying finite examples. They do not certify the report renderer or the CLI.

## Proposed actions

Fix an action a, a finite model and evidence E. Let S be all rows matching E. Split S into Y, the rows whose allowed sets contain a, and N, the remaining rows. The [checker](witnessplan/decision_check.py) computes these sets directly from the original table.

| Y | N | Verdict |
| --- | --- | --- |
| Nonempty | Empty | Allow |
| Empty | Nonempty | Deny |
| Nonempty | Nonempty | Unresolved |
| Empty | Empty | Outside the model |

A unanimous result requires nonempty support. For a decisive result, the [producer](witnessplan/decisions.py) discards a fact if the remaining facts still force the same verdict. Each retained fact has a counterexample under the other retained facts. A counterexample remains possible when more facts are removed. Consequently no proper subset can prove the same verdict. The checker verifies both sufficiency and each named counterexample. This is inclusion minimality. It makes no claim about the fewest facts or the lowest historical cost.

For mixed evidence, replace each allowed set with the singleton containing its membership verdict for a. A decision tree over this derived model solves exactly the membership question. Existing minimax certificates bound the additional cost of answering it. The check is conservative. If two opposite cases remain indistinguishable, the verifier stops even if another branch could resolve the proposal. A separate action such as hold can be universally possible while deployment remains unresolved.

### Inspect the theorem

Run the following command and compare its output with [the checked example](examples/deploy.antt).

```sh
python3 -m witnessplan antt examples/deploy.wp --action deploy \
  --given '{"tests_passed":1,"approval_seen":1}'
```

For a feasible classifier, the emitted module includes the original permissions of the selected rows. Its theorem is

```text
exact : (w : World) → Correct w (decide (observe w))
```

The positive constructor requires a permission for the proposed command. The negative constructor requires a function from that permission to the empty type. Adding a permission to deploy a stale revision invalidates the negative proof and is a rejection control. For an impossible classifier, the module proves impossibility over the translated binary table. The user must inspect that translation against the original contract. Neither result verifies the parser, budget, recorded evidence, Git authorization or the deployed code.

### Independent checks and scope

The [decision tests](tests/test_decisions.py) enumerate 81 four-row contracts with two possible actions. Every row permits the first, the second or both. For each declared action and each of 16 combinations of missing, hidden, zero and one across two reads, a direct oracle checks the verdict. Two undeclared action and contract pairs are excluded, leaving 2,560 comparisons. A [second oracle](tests/test_decision_oracle.py) checks 2,500 seeded sparse tables with repeated views, one to six reads, variable prices and unavailable sources. For mixed cases it tries all informative first reads recursively and compares the optimal worst cost or impossibility result.

The [offline lab](examples/decision_lab.py) records two actions, four states per read across three reads and six budgets, for 768 checked records.

Replay compares the supplied scope and evidence with the record. It validates the claims against the caller's model. It does not authenticate a model version, bind action arguments, guarantee freshness or prevent reuse. A matching snapshot label is a caller assertion. The [Git experiment](docs/decisions.md#reproduce-the-race) exercises the separate conditional write.

## Hidden failures

[Budget analysis](docs/resilience.md) operates on a fixed proposed action. An erasure consumes a read and leaves every surviving row possible. Success filters rows by the returned bit. Both outcomes permanently remove the column. A pair with opposite permissions at distance at most the failure limit is a direct impossibility witness. Conversely, if no such pair exists, reading all available columns separates every opposite pair.

At a mixed node, the robust price is the minimum over informative first reads of the attempt price plus the maximum child price. The erasure child is present only while failures remain possible. A read constant on all remaining rows can be skipped by simulating success. Each remaining failure pattern has a compatible extension with that column working. Nominal replanning restricts the choice to first reads that minimize residual cost assuming no further failures. The two tie extrema minimize and maximize over that restricted set.

The [five-column case](examples/five.wp) includes 42 fixed scenarios. The CLI emits [a charged policy](examples/five.antt). The [example-specific generator](examples/five_bounds.py) also encodes all full ternary trees through depth four. Both AnTT checkouts listed above replayed twelve named results with both kernels. Target reversal, reducing the bound, and replacing failure with zero separately in each evaluator all produced type mismatches. These results concern this finite case. See the [scope and reproduction steps](docs/resilience.md#what-the-kernels-check).

## Incident policies

The [incident guide](docs/incidents.md) gives runnable examples. In a fixed scenario, one row and one hidden incident mode apply for the whole run. The set of possible views is the Cartesian product of the reply sets for its coordinates. All pairs of scenarios with opposite verdicts must be compared, including pairs in different modes.

### Evidence that no policy can work

For an opposite pair let P collect the sources whose replacement reply sets are disjoint across the pair. Let K do the same for the original sources. Given an installed set U, this pair is separated precisely if U contains a member of P or leaves out a member of K. If P and K intersect, every design separates the pair.

A failed condition gives a common reply at each coordinate. Their product is a complete view admitted by both scenarios. Every adaptive tree follows the same path on this view even though the required verdicts differ. Conversely, when every pair is separated, querying every column is sufficient. The [search](witnessplan/incidents.py) checks this condition before pricing a tree.

For an already separated pair to become ambiguous, U must contain no member of P, and we must install all remaining members of K. For a pair with disjoint P and K those additions alone suffice. Minimizing their count over such pairs gives the smallest number of further upgrades that break decidability. The [heartbeat case](docs/results/fragile.json) attains one. The guard keeps only designs that separate every pair through an installed member of P or a coordinate in both sets. This protects the existence of a tree, with no bound on its future price.

### Pricing and auditing

At each mixed state retain the scenarios admitting the reply, charge the full read price and remove the queried column. A scenario may survive in two children. If one response retains the entire state, a policy can simulate that branch for free without ruling out any remaining view. The recurrence minimizes the read price plus the maximum child price over other reads. The [runtime checker](witnessplan/incident_check.py) separately verifies the output's reachable branches and maximum charge. It shares the input normalization.

The [saved-tree audit](witnessplan/incident_audit.py) also handles partial trees and redundant queries. At a verdict or missing branch, every remaining scenario contributes the product of the sizes of its unqueried reply sets. Each complete labeled view contributes at exactly one terminal node. The [policy matrix](examples/policy_matrix.py) checks the counts by directly executing 183 input schedules per cell and deduplicating full views. The [second solver](examples/incident_oracle.py) expands replies and considers every unused read without the universal-reply shortcut. It checks feasibility, prices, smallest upgrades causing failure and recommendations on 40 fixture designs and 2,048 generated designs.

### Why seven units are necessary in the joint order example

A simultaneous outage and lag can force every unupgraded read to zero while erasing any one upgraded source, or none. Simulating those zeros at no cost reduces any successful policy to a one-erasure tree on upgraded sources. Ignoring the unupgraded sources gives the converse. Distinguishing the absent row from a new-only order needs both journal and new store. A legacy order needs one more upgraded legacy source. There are exactly three feasible installations.

Work on the projected tree, trimmed to stop as soon as the verdict is known. With the journal erased an absent order must be distinguished from both a legacy and a new-only order, costing at least five for successful reads. If the policy also asks the failed journal, the total is at least seven. If it skips the journal, erase the last successful query on the absent path instead. That path remains ambiguous at that step and any additional probe costs at least two. The [generated tree](docs/results/overlap-plan.json) attains seven.

The [order AnTT module](examples/order.antt) covers 72 labeled worlds with 28 distinct views. Both kernels in each of the Rattle builds above checked its priced upper bound. Changing a target, interpreting an outage as zero, or reducing fuel led to rejection. The argument for the lower bound is separate. Neither result checks the deployed adapter, remote timing, service semantics or incident coverage.

## Evidence before dispatch

In [preflight](docs/preflight.md) every history supplies early and late bits. Let L(S) be the worst-case price of the optimal late tree on the surviving histories S. Late failures are charged, fixed and hidden. If L(S) fits the late budget B, switching immediately achieves zero additional early cost. Otherwise an exact policy must make an early read. A constant early answer can be simulated for free. Minimize over splitting early reads the price plus the maximum remaining early cost over the two replies. An empty minimum is infinity. Each split shrinks S, so induction gives both necessity and sufficiency.

The [planner](witnessplan/preflight.py) returns an explicit early tree with a late tree at every handoff. The [checker](witnessplan/preflight_check.py) traverses all reachable paths. It verifies a positive early lower bound by demanding a late bound strictly larger than B and an adversarial reply for every splitting early root priced below the claim. The child bound plus the read price must reach the claim. Late states use the same test and also admit a paid erasure branch while failures remain possible. A late erasure preserves every surviving row and removes that source. An infinite claim must cover every splitting root with an infinite child. The checker rejects missing replies, unsupported branches, unused proof records and changed scope. It runs without a search procedure.

[Tests](tests/test_preflight.py) expand explicit failed sets and enumerate alternatives for 256 seeded tables, including repeated rows, weighted costs and inadequate budgets. The [routed counter lab](examples/preflight_lab.py) verifies the fixed and adaptive costs. After q of d address replies, there are still 2^(d−q) possible addresses. Each corresponding parity must have been measured before handoff, since changing an omitted bit at its address flips the verdict while preserving all observations. Hence q + 2^(d−q) ≥ d + 1 early reads are necessary. Querying the address and its selected counter attains the bound. This proof assumes the full product of early bits and the independent late value.

The Python preflight certificate has a separate checker from the AnTT case studies. None of these guarantees establishes the fidelity of a caller's event model, the absence of concurrent writers, or the cause of a logged action.

## Recovery tags

Let V be the complete early bit strings, one per distinct early value. Call a subset serviceable when a single late tree answers correctly on all histories in the subset within the cap. A tag can encode precisely such a subset. Its decoder must work on the entire group and any such tree suffices. Serviceability passes to subsets. A singleton obstruction rules out recovery even with complete memory. Otherwise a partition into the fewest serviceable groups gives the minimum number of tags. Only the tag can carry information about the early value across the boundary.

The [planner](witnessplan/retention.py) tests subsets in increasing size. It discards supersets of a proved obstruction and solves a subset partition recurrence on the remaining groups. The [checker](witnessplan/retention_check.py) verifies coverage, disjointness and every late policy, then validates each negative proof with the preflight checker. Every nonempty T containing no proved obstruction remains eligible. The table must satisfy L(empty) = 0 and L(S) ≤ 1 + L(S minus T) for each eligible T contained in S. Repeated removal of the groups of any feasible partition bounds L(V) by that partition's size. Equality with the supplied partition certifies optimality. Omitting an obstruction only adds inequalities. The number of fixed-width bits is the bit length of the tag count minus one, computed as `(messages - 1).bit_length()`.

In the [joint lab](examples/handoff_lab.py) early reads are also priced. On small tables we enumerate attainable early leaf partitions, keeping a refinement whenever another split is affordable. A finer partition can simulate its parent by giving both children the same tag. Each leaf becomes a fresh value for the retention solver. The [independent oracle](examples/retention_oracle.py) reverses the order, computing which tag assignments can be produced under the early cap. See [the controls and host obligations](docs/retention.md). These Python checks are separate from the AnTT case studies.

## Recovery across workers

The [retry lab](docs/recovery.md) enumerates five distinct events with a lookup before each of two writes. The two independent ordering constraints leave 5! / 4 = 30 schedules. With either outcome at closure, each rule runs on 60 cases. A duplicate means at least two rows. A missing effect means zero. A passing result requires one row everywhere.

Four duplicate cases under the closure-only rule are the two possible lookup orders followed by the two write orders, with closure first and no original insertion. With no original insertion and both lookups before closure, 16 schedules lack an order unless a worker revisits the job. The [tests](tests/test_race.py) check these conditions against each recorded outcome. This test space excludes other retries, clock failures, storage failures, lag and authorization changes.

For [local SQLite writes](witnessplan/effects.py), every worker takes a write transaction before inspecting the receipt. A successful mutation and the transition from pending to applied commit together. Once the receipt is applied, no subsequent application can run the statement again. This requires a trustworthy database, one stable intent, the same authorized handler and retention of the receipt. Progress separately requires a worker that retries pending work and a mutation that can eventually succeed. [Process and contention tests](tests/test_effects.py) interrupt writers before the statement, inside an update trigger and just after commit. This is a local transaction argument and test suite. AnTT case studies elsewhere cover different finite decision trees.
