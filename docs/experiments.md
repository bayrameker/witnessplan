# Dispatch experiments

A timeout describes the caller's experience. What did the service commit? In the [OpenAI Agents SDK discussion](https://github.com/openai/openai-agents-python/issues/6735#issuecomment-7874075051), a contributor identified two facts needed to infer absence. A lookup needs complete coverage, and the original request must be unable to arrive later. The dispatch contract models those facts separately.

A [LangGraph report](https://github.com/langchain-ai/langgraph/issues/9622) describes a retry at the node boundary. Two Vercel AI SDK reports describe [a transport retry](https://github.com/vercel/ai/issues/25765) and [a new tool call after an error](https://github.com/vercel/ai/issues/26220). These reports motivate the schedules below. They do not measure incident rates. We exercised the Python entry points listed here. We did not run the Vercel SDK.

## Reproduce the ledger

```sh
python3 -m examples.dispatch_lab --repeat 20 > matrix.json
python3 -m examples.dispatch_lab --trace > trace.json
python3 -m examples.render_lab > dispatch-lab.html
```

Each [trial](../examples/dispatch_lab.py) creates a fresh in-memory SQLite table and an HTTP server bound to `127.0.0.1` on an ephemeral port. The first POST always returns a scripted 504. The common initial index lookup always misses and is outside the read budget. A separate request lets pending work complete after the application has decided. We count the final rows, including late arrivals.

| First POST | Server state at decision | Always retry | Never retry | Keyed retry | Planned response | Planned rows |
| --- | --- | ---: | ---: | ---: | --- | ---: |
| Committed | Row exists before 504 | 2 | 1 | 1 | `use_receipt` | 1 |
| Never accepted | No row can arrive | 1 | 0 | 1 | `retry` | 1 |
| In flight | First insert held until settlement | 2 | 1 | 1 | `wait` | 1 |

Every repetition checks the row counts and planned responses. The [saved results](results/matrix.json) give the per-trial counts for 20 repeats of 12 configurations. These 240 trials are deterministic controls. The keyed server assigns a single stable key to both submissions and enforces a unique constraint. Other runs allow duplicate writes. The common lab models one logical operation at a time. It does not simulate concurrent workers, dropped TCP packets, provider failover or key expiration.

### Break the contract

Two additional trials make the normal receipt endpoint falsely return zero for a committed job. The original model admits a retry. The revised model routes the same job through the audit ledger. Now hide that ledger.

```sh
python3 witnessplan.py plan examples/dispatch_stale.wp \
  --given '{"attempt_closed":1,"receipt_exists":0}' --without audit_receipt
```

This exits 1 with `insufficient_evidence`. The two remaining cases agree on every available answer. Any policy that retries in one must retry in the other. The [proof runner](../check_antt.py) checks this impossibility and the old policy's failure on the added row.

A separate [trace](results/trace.json) makes the primary endpoint return HTTP 503. The adapter records an unavailable read and charges for the attempt. This is a different failure from a successful read returning a stale zero.

### Inspect the figures

Open the generated HTML file offline. Its first panel uses 160 recorded decisions from five scenarios, 16 budgets and two contracts. Its second panel uses a separate 12-trial matrix with the original contract and budget 15. The scenario selector only changes the first panel. In the third panel, toggle the two receipt sources to compare the visible bits after a closed attempt and an index miss. It uses the two checked audits and ignores budget. See the [comparison panel](assets/compare.png) and [row counts](assets/counts.png) for screenshots. The README uses separate [generated diagrams](../examples/figures.py). The [renderer](../examples/render_lab.py) embeds the results into a [local template](../examples/lab.html). There are no browser network requests for data or libraries.

## Exercise SDK tool calls

Use an isolated Python 3.12 environment. The packages below are optional. No provider key is needed. Leave tracing disabled.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install openai-agents==0.28.0 langgraph==1.3.5 \
  langchain-core==1.9.5 httpx==0.29.0
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false .venv/bin/python -m examples.sdk_lab
```

The [SDK harness](../examples/sdk_lab.py) tests three server schedules with and without planning in each SDK. It starts at the 504 and skips the common index lookup. It checks both the number of submitted requests and the committed database rows. Inspect the [12 saved observations](results/sdk.json).

| Entry point | Who asks for a second submission? | Unguarded rows | Planned rows |
| --- | --- | --- | --- |
| [LangGraph](https://docs.langchain.com/oss/python/langgraph/use-graph-api) `StateGraph` and `ToolNode` | We explicitly attach `RetryPolicy` with two attempts, disable tool error handling and use the policy's built-in exception filter on an HTTPX 504 | 2, 1, 2 | 1, 1, 1 |
| [OpenAI Agents](https://openai.github.io/openai-agents-python/tools/) `function_tool` | Our test application invokes the wrapper a second time with a new call ID after the first exception propagates | 2, 1, 2 | 1, 1, 1 |

In each planned run the tool handles the first 504 internally. It submits a second POST only when the policy selects `retry`. The OpenAI experiment calls the SDK wrapper directly. No model selected a tool, no live agent session ran and no automatic OpenAI SDK retry is implied. A separate caller could still choose to ignore a result.

## Check a different domain

The [A2A completion discussion](https://github.com/a2aproject/A2A/issues/2130) prompted the first WitnessPlan example. We reran the [subscription harness](https://github.com/bayrameker/a2a-subscribe-gap/tree/d84ea145a5e95254bf06e75bbfc2463772adbc59) with `a2a-sdk==1.4.1`. In that checkout run `python -m examples.handlers > "$HOME/a2a-reports.jsonl"`. From the WitnessPlan checkout, pass the saved lines to the [bridge](../examples/from_a2a.py).

```sh
while IFS= read -r report; do
  printf '%s\n' "$report" | python3 -m examples.from_a2a
done < "$HOME/a2a-reports.jsonl"
```

The controlled schedules `legacy-paused`, `legacy-ready` and `default-paused` yielded `reconcile`, `deliver` and `deliver`. The example uses synthetic immutable markers. Matching marker counts alone cannot validate arbitrary artifact content.

## Related work

- [Temporal’s guidance on idempotent Activities](https://docs.temporal.io/activity-definition) explains why durable workflows must account for repeated execution. WitnessPlan focuses on the evidence a caller has when recovering.
- [AWS on idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/) discusses how a service can recognize repeated intent. The keyed control illustrates the simplest local version of this idea.
- [MCP Retry Lab](https://github.com/mekala27-45/mcp-retry-lab) checks the booking ledger after a lost response. [AgentReplayGuard](https://github.com/HangChi/AgentReplayGuard) exercises retries and replay paths in LangGraph. Their failure schedules can inform the rows of an observation contract. WitnessPlan asks which observations suffice to choose a permitted action across those rows.
- [Javdani et al.](https://proceedings.mlr.press/v33/javdani14.html) study decision regions under uncertainty. WitnessPlan uses a finite worst-case objective with no probability distribution. [Planning under partial observability](https://ijcai.org/proceedings/2011/324) provides broader context. A WitnessPlan session fixes the state while it collects evidence.
- [AnTT](https://github.com/anthropics/rattle/tree/main/antt) checks the generated finite theorems. WitnessPlan is independent of the upstream projects. See the [verification notes](../VERIFICATION.md) for what the kernels establish.
