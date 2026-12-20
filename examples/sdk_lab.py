# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise real SDK tool entry points against the loopback fixture without a model."""

import asyncio
from importlib.metadata import version
import json

from agents import function_tool, set_tracing_disabled
from agents.tool_context import ToolContext
import httpx
from langchain_core.messages import AIMessage
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import RetryPolicy

from examples.dispatch_lab import decide, request, SCENARIOS, service


def make_tool(address, guarded):
    def submit_job() -> str:
        """Submit one synthetic job to the local ledger."""
        with httpx.Client(trust_env=False, timeout=5) as client:
            url = f"http://{address[0]}:{address[1]}/jobs"
            reply = client.post(url)
            if guarded and reply.status_code == 504:
                outcome = decide(address)["next"]
                if outcome == {"act": "retry"}:
                    client.post(url).raise_for_status()
                return json.dumps(outcome)
            reply.raise_for_status()
            return "submitted"

    return submit_job


def langgraph(tool):
    graph = StateGraph(MessagesState)
    node = ToolNode([tool], handle_tool_errors=False)
    graph.add_node(
        "tools",
        node,
        retry_policy=RetryPolicy(max_attempts=2, initial_interval=0.01, jitter=False),
    )
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    call = AIMessage(
        content="", tool_calls=[dict(name="submit_job", args={}, id="call_1")]
    )
    result = graph.compile().invoke({"messages": [call]})
    return result["messages"][-1].content


async def agents(tool):
    wrapped = function_tool(tool, failure_error_function=None)

    async def invoke(call_id):
        ctx = ToolContext(
            context=None,
            tool_name=wrapped.name,
            tool_call_id=call_id,
            tool_arguments="{}",
        )
        return await wrapped.on_invoke_tool(ctx, "{}")

    try:
        return await invoke("call_1")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 504:
            raise
        # The application explicitly issues another call, independent of SDK defaults.
        return await invoke("call_2")


def experiment():
    set_tracing_disabled(True)
    results = []
    for sdk in ("langgraph", "openai-agents"):
        for guarded in (False, True):
            for scenario, action in SCENARIOS.items():
                with service(scenario) as address:
                    tool = make_tool(address, guarded)
                    outcome = (
                        langgraph(tool)
                        if sdk == "langgraph"
                        else asyncio.run(agents(tool))
                    )
                    data = request(address, "POST", "/settle")
                expected = 1 if guarded or scenario == "never_accepted" else 2
                expected_posts = 2 if not guarded or action == "retry" else 1
                if data != {"rows": expected, "posts": expected_posts}:
                    raise RuntimeError((sdk, scenario, guarded, data))
                if guarded and json.loads(outcome) != {"act": action}:
                    raise RuntimeError(outcome)
                results.append(
                    dict(sdk=sdk, guarded=guarded, scenario=scenario, **data)
                )
    return dict(
        versions={
            k: version(k)
            for k in ("openai-agents", "langgraph", "langchain-core", "httpx")
        },
        trials=results,
    )


if __name__ == "__main__":
    print(json.dumps(experiment(), indent=2))
