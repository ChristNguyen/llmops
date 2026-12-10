"""Stream a chat completion token by token.

Usage: python examples/chat_streaming.py "your question" [model]
"""

from __future__ import annotations

import sys

from client import openai_client


def main(question: str, model: str = "chat-default") -> None:
    stream = openai_client().chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": question}],
        max_tokens=300,
        stream=True,
    )
    for chunk in stream:
        if chunk.choices and (text := chunk.choices[0].delta.content):
            sys.stdout.write(text)
            sys.stdout.flush()
    sys.stdout.write("\n")


if __name__ == "__main__":
    main(*sys.argv[1:3]) if len(sys.argv) > 1 else sys.exit(__doc__)
