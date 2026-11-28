"""Talk to the list builder in your terminal:  python chat.py

Each session is saved to logs/ so you can quote real transcripts in your write-up.
"""

import json
import os
from datetime import datetime

from agent.salesforce import connect, load_env

load_env()

from agent.core import ListBuilderAgent  # noqa: E402  (needs .env loaded first)
from agent.tools import ToolRunner  # noqa: E402


def ask_person(prompt: str) -> bool:
    print(prompt)
    return input("Type 'yes' to create it: ").strip().lower() == "yes"


def main():
    sf = connect()
    runner = ToolRunner(sf, confirm=ask_person)
    agent = ListBuilderAgent(runner)
    os.makedirs("logs", exist_ok=True)
    log_path = f"logs/session-{datetime.now():%Y%m%d-%H%M%S}.jsonl"

    print("Marketing list builder. Describe who you want to reach, or type 'quit'.\n")
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in {"quit", "exit"}:
            break
        if not text:
            continue
        start = len(runner.log)
        reply = agent.send(text)
        for call in runner.log[start:]:
            print(f"  [tool] {call['tool']} {json.dumps(call['args'])}")
        print(f"\nAgent: {reply}\n")
        with open(log_path, "a") as f:
            f.write(json.dumps({"user": text, "tools": runner.log[start:], "reply": reply}, default=str) + "\n")
    print(f"Transcript saved to {log_path}")


if __name__ == "__main__":
    main()
