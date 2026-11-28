"""The agent loop: send the conversation to the model, run any tools it asks
for, send back the results, and repeat until it replies to the user."""

import json
import os

import anthropic

from .tools import TOOL_DEFINITIONS, ToolRunner

MODEL = os.environ.get("LIST_BUILDER_MODEL", "claude-sonnet-5-5")
MAX_TOOL_ROUNDS = 8  # stops a confused model from looping forever

SYSTEM_PROMPT = """You help Cornell staff build email marketing lists from Salesforce Contacts.

How to work:
1. Call get_schema first so you know the real field names and picklist values.
2. Turn the user's request into a filter and call preview_audience.
3. Tell the user the count, show a few sample names, and explain the filter in plain English.
   Point out any part of the request you had to interpret, such as what "recent alumni" means.
4. Call create_marketing_list only when the user clearly asks you to create the list.

Rules:
- Use only fields and values from get_schema. If the request needs data that isn't
  available, say so instead of guessing.
- If a request is ambiguous in a way that changes who is on the list, ask one short question.
- If a tool returns an error, read it, fix the filter and try again, or explain the problem.
- You cannot edit or delete contacts, and you cannot include people who opted out of
  email. If asked to, explain that politely.
"""


class ListBuilderAgent:
    def __init__(self, runner: ToolRunner, client=None, model: str = MODEL):
        self.runner = runner
        self.client = client or anthropic.Anthropic()
        self.model = model
        self.messages: list[dict] = []

    def send(self, user_text: str) -> str:
        """Process one user message; return the agent's reply text."""
        self.messages.append({"role": "user", "content": user_text})

        for _ in range(MAX_TOOL_ROUNDS):
            response = self.client.messages.create(
                model=self.model,
                max_tokens=2000,
                system=SYSTEM_PROMPT,
                tools=TOOL_DEFINITIONS,
                messages=self.messages,
            )
            self.messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason != "tool_use":
                return "".join(b.text for b in response.content if b.type == "text")

            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    result = self.runner.run(block.name, block.input)
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": json.dumps(result, default=str),
                            "is_error": "error" in result,
                        }
                    )
            self.messages.append({"role": "user", "content": tool_results})

        return "I couldn't finish that request in a reasonable number of steps. Try rephrasing it."
