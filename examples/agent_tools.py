"""A minimal tool-using agent: the model asks, the program decides and executes.

The tool list is an allowlist: a name the model invents is refused, arguments are
validated, and the loop has a hard step limit.

Usage: python examples/agent_tools.py "What is the status of order A-1001?"
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any

from client import openai_client

MAX_STEPS = 4
ORDERS = {"A-1001": "shipped", "A-1002": "awaiting payment"}


def order_status(order_id: str) -> str:
    return ORDERS.get(order_id, "unknown order")


TOOLS: dict[str, Callable[..., str]] = {"order_status": order_status}
SPECS: list[Any] = [
    {
        "type": "function",
        "function": {
            "name": "order_status",
            "description": "Look up the status of one order",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False,
            },
        },
    }
]


def execute(name: str, arguments: str) -> str:
    """Run an allowlisted tool; errors go back to the model as text."""
    if name not in TOOLS:
        return f"error: unknown tool {name}"
    try:
        return TOOLS[name](**json.loads(arguments))
    except (json.JSONDecodeError, TypeError) as exc:
        return f"error: invalid arguments ({exc})"


def run(question: str, model: str = "chat-pro") -> str:
    client = openai_client()
    messages: list[Any] = [{"role": "user", "content": question}]
    for _ in range(MAX_STEPS):
        reply = client.chat.completions.create(
            model=model, messages=messages, tools=SPECS, max_tokens=300, temperature=0
        )
        message = reply.choices[0].message
        if not message.tool_calls:
            return message.content or ""
        messages.append(message.model_dump(exclude_none=True))
        for call in message.tool_calls:
            result = execute(call.function.name, call.function.arguments)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
    return "stopped: step limit reached"


if __name__ == "__main__":
    sys.stdout.write(run(" ".join(sys.argv[1:]) or "Status of order A-1001?") + "\n")
