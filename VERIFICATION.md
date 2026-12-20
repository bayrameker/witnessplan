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

In 27 runs per toolchain, each accepted nine policies and three impossibility results for the full examples, five conditional examples, eight checks of diagram nodes and two regression examples using both kernels. Both surface checkers rejected an altered decision branch, an altered observation table and an altered counterexample. The altered observation table invalidates the displayed proof term. Recompiling a different model might still produce a different valid impossibility proof.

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
