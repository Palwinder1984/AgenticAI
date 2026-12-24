"""Quick live smoke test: one read-only question for each Step 2 specialist."""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from fixit.agents import create_specialist_agents  # noqa: E402

QUESTIONS = {
    "support": "How should I prepare my laptop before bringing it in for repair?",
    "quote": "What is the price of a laptop battery replacement?",
    "booking": "Show me the next two free drop-off slots from 2026-12-29.",
}


def _last_text(result: dict) -> str:
    message = result["messages"][-1]
    return message.content if isinstance(message.content, str) else str(message.content)


def main() -> None:
    agents = create_specialist_agents()
    for name, question in QUESTIONS.items():
        result = agents[name].invoke({"messages": [{"role": "user", "content": question}]})
        print(f"\n{name.upper()}\nQ: {question}\nA: {_last_text(result)}")


if __name__ == "__main__":
    main()
