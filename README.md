# WitnessPlan

**Can an agent make the right decision with the information its tools expose?**

WitnessPlan is a small language for answering that question before connecting a model. Write down possible situations, what the agent can read and which actions each situation permits. The compiler returns a decision tree or a set of indistinguishable cases with no shared action. Both results can be checked in AnTT.

A decision is a label. WitnessPlan never calls a tool or executes an action.

## A completed task with missing output

Suppose an agent must deliver a complete result, reconcile missing artifacts or wait. All it can see is whether the task completed.

```text
read completed 1

case incomplete 0 -> wait
case missing    1 -> reconcile
case intact     1 -> deliver
```

With Python 3.10+ and a checkout, run the following command. No dependencies or API keys are required.

```sh
python3 witnessplan.py compile examples/blind.wp
```

```json
{"status":"impossible","observations":"1","cases":["missing","intact"]}
```

Both completed cases look identical. Returning either action unconditionally violates one row. The [full example](examples/options.wp) offers three possible extra reads. Which would actually help?

```sh
python3 witnessplan.py extend examples/blind.wp examples/options.wp
```

The compiler selects **markers_match** at cost 2. Knowing that the stream closed costs less but leaves the same ambiguity. Comparing a full replay also resolves it at cost 8. These are illustrative weights. The returned source is equivalent to [subscriber.wp](examples/subscriber.wp).

```sh
python3 witnessplan.py step examples/subscriber.wp
# {"read": "completed"}
python3 witnessplan.py step examples/subscriber.wp '{"completed":1}'
# {"read": "markers_match"}
python3 witnessplan.py step examples/subscriber.wp '{"completed":1,"markers_match":0}'
# {"act": "reconcile"}
```

The same decision works with a real SDK trace. The [report bridge](examples/from_a2a.py) consumes one JSON report produced by [a2a-subscribe-gap](https://github.com/bayrameker/a2a-subscribe-gap). On three controlled Python SDK schedules it yielded reconcile, deliver, deliver. It stops on an inconclusive report. Artifact identity is sufficient only in this synthetic immutable-marker contract.

## An example that defeats pairwise checks

[triangle.wp](examples/triangle.wp) has one observation and three possible worlds. The allowed actions are:

| World | Allowed |
| --- | --- |
| first | publish, wait |
| second | wait, reconcile |
| third | publish, reconcile |

Every pair has a way forward. The intersection of all three sets is empty. Dropping any one row makes the problem look solvable. Inspect the [generated AnTT refutation](proof/src/Lib.antt), a self-contained example with no imports.

## Language and commands

Each `read NAME COST` declares a deterministic binary observation of the same stable snapshot. Each `case NAME BITS -> ACTION ...` lists the answers in declaration order and at least one permissible action. Names match `[a-z][a-z0-9_]{0,47}`. Costs are integers from 1 to 999999. A hash starts a comment.

| Command after `python3 witnessplan.py` | Result |
| --- | --- |
| `compile MODEL` | A tree minimizing worst-case read cost, or an inclusion-minimal conflicting group |
| `check MODEL CERTIFICATE` | Replay a JSON certificate independently of search. Use - for stdin |
| `step MODEL [JSON]` | Next read or action for a feasible contract. Supply accumulated answers as integer bits |
| `extend MODEL PROPOSAL` | Cheapest sufficient extra columns by sum of costs. Existing reads, cases and action sets must be preserved |
| `antt MODEL` | A standalone AnTT module expressing and checking the finite decision problem |

For an installed CLI, run `python3 -m pip install .` and use `witnessplan`. Examples and the proof runner live in the source checkout.

Exit 0 means success, including verification of a valid impossibility certificate. Exit 1 indicates an impossible compile, insufficient extension or observations outside the model. Exit 2 indicates invalid data or invocation. Exit 3 is a search or size limit. No decision follows from a limit.

## Check the compiler's output

```sh
python3 witnessplan.py compile examples/recovery.wp | python3 witnessplan.py check examples/recovery.wp -
python3 -m unittest -v
python3 witnessplan.py antt examples/triangle.wp
```

With `antt` and `antt-core` on PATH, run `python3 check_antt.py`. The optional runner creates a new cache per contract, requires both kernels, and checks that two intentionally altered certificates fail type checking. See [verification and limits](VERIFICATION.md) for toolchain revisions and the trust boundary.

## Where the idea comes from

The [A2A completion discussion](https://github.com/a2aproject/A2A/issues/2130) prompted the first example. The [OpenAI Agents SDK discussion](https://github.com/openai/openai-agents-python/issues/6735#issuecomment-7874075051) shows why even an empty lookup can leave an operation's fate unresolved. [recovery.wp](examples/recovery.wp) assumes authoritative, final acceptance information. A mere timeout or absence from a stale lookup cannot supply that bit.

The mathematics builds on [decision region determination](https://proceedings.mlr.press/v33/javdani14.html) and [planning under partial observability](https://ijcai.org/proceedings/2011/324). This prototype combines a finite input language, exact worst-case optimization, a search over proposed interface changes and positive or negative certificates for [AnTT](https://github.com/anthropics/rattle/tree/main/antt). It is an independent project. No claim of a new planning algorithm or formal verification of Python is intended.

[Contributing](CONTRIBUTING.md) · Copyright 2026 Bayram Eker · [AGPL-3.0-only](LICENSE)
