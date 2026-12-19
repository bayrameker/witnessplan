# What the checks establish

## Contract semantics

Let W be the listed worlds. Each world w supplies one immutable observation vector O(w) and a nonempty set A(w) of allowed actions. An action function f is valid when f(O(w)) belongs to A(w) for every listed w. Its argument is an observation vector. It cannot inspect a world identifier.

A solution exists exactly when every group of identical observation vectors has a nonempty action intersection. Necessity follows because f returns one answer on that vector. For sufficiency, read every bit and choose one common action per group. This argument assumes deterministic observations of a fixed state. A changing catalog or stale receipt needs additional modeling.

A conflict certificate lists worlds in one group. Removing redundant rows until every remaining row matters gives inclusion minimality. A smaller conflict could exist elsewhere. The JSON checker verifies equality of views, emptiness of the common action set and that removing each row restores an action.

## Two different cost questions

For an unresolved set S, a read q splits it into S0 and S1. The minimum worst-case cost is zero if there is already a shared action. Otherwise it is the minimum over splitting reads of:

```text
cost(q) + max(value(S0), value(S1))
```

A nonsplitting read has positive cost and provides no information. For each splitting read, any tree with that root must cover both smaller subproblems. Combining their optimal trees attains the bound. The implementation memoizes subsets. Read order breaks cost ties. Lexical order breaks action ties.

The extension command answers a different question about interface design. It enumerates subsets of proposed additional columns and minimizes their **total** declared cost. This models the cost of providing those fields. No external evidence is invented. Candidate values and prices come entirely from the proposal. Ties prefer fewer fields and then declaration order. Both searches can grow exponentially. Limits are 16 reads, 128 rows, 512 action allowances and 50,000 explored decision states.

## Three levels of checking

1. The Python verifier walks the supplied JSON tree against the model, checks every leaf and recomputes worst-case cost. Every branch must be reachable. This tests legality and the reported cost. It accepts a legal, honestly priced, suboptimal tree.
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

From the selected checkout's antt directory, build with `cargo build --locked -p antt -p antt-core`. Put that checkout's target/debug directory on PATH. From WitnessPlan run:

```sh
python3 check_antt.py
python3 check_antt.py examples/triangle.wp
(cd proof && ANTT_NO_PROJECT_YAML=1 antt check --no-cache src)
```

Each toolchain accepted six policies and three impossibility results using both kernels. Both rejected a modified decision branch and a modified observation table in the surface checker. The altered observation table invalidates the displayed proof term. Recompiling a different model might still produce a different valid impossibility proof.

For manual review, place the output of the antt command in src/Lib.antt in a disposable copy of the proof project. Run `antt check src` with a fresh ANTT_CACHE_DIR. Then use `antt-core --kernel both --show witness.sound "$ANTT_CACHE_DIR"` or substitute witness.impossible. Follow upstream guidance and use trusted local inputs and isolated caches.
