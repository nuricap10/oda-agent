import asyncio
import json
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from prompts import SYSTEM_PROMPT

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
MAX_HISTORY_MESSAGES = 12  # Keep system prompt + last 12 messages to manage context window

SERVER_SCRIPT = str(Path(__file__).parent.parent / "server" / "oda_mock_server.py")

llm = OpenAI(base_url=OLLAMA_BASE_URL, api_key="ollama")

def trim_messages(messages: list) -> list:
    """Keep the system prompt and only the most recent messages to avoid overflowing the context window."""
    if len(messages) <= MAX_HISTORY_MESSAGES + 1:
        return messages
    trimmed = [messages[0]] + messages[-MAX_HISTORY_MESSAGES:]
    # Ensure we don't start the history slice on an orphaned 'tool' message
    while len(trimmed) > 1 and isinstance(trimmed[1], dict) and trimmed[1].get("role") == "tool":
        trimmed.pop(1)
    return trimmed

async def run_chat():
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[SERVER_SCRIPT],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            mcp_tools = await session.list_tools()
            tools = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.input_schema,
                    },
                }
                for t in mcp_tools.tools
            ]

            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
            ]

            print("Oda Agent is ready! Type 'exit' to quit.\n")

            while True:
                user_message = input("You: ")
                if user_message.strip().lower() in ["exit", "quit"]:
                    print("Goodbye!")
                    break

                if not user_message.strip():
                    continue

                messages.append({"role": "user", "content": user_message})
                messages = trim_messages(messages)

                steps = 0
                while steps < 8:
                    steps += 1
                    response = llm.chat.completions.create(
                        model=OLLAMA_MODEL,
                        messages=messages,
                        tools=tools,
                    )
                    msg = response.choices[0].message

                    if not msg.tool_calls and not msg.content:
                        continue

                    messages.append(msg)

                    if not msg.tool_calls:
                        print(f"\nAgent:\n{msg.content}\n")
                        break

                    for tool_call in msg.tool_calls:
                        name = tool_call.function.name
                        args = json.loads(tool_call.function.arguments)
                        print(f"  [MCP Tool]     {name}({args})")

                        # Human-in-the-Loop guardrail for critical actions
                        if name == "checkout":
                            confirm = input("  ⚠️  Approve checkout and payment? [y/n]: ")
                            if confirm.strip().lower() != "y":
                                response_text = "Checkout was cancelled by the user. Do not retry checkout unless asked again."
                                print(f"  [MCP Blocked]  {response_text}")
                                messages.append({
                                    "role": "tool",
                                    "tool_call_id": tool_call.id,
                                    "content": response_text,
                                })
                                continue

                        result = await session.call_tool(name, arguments=args)
                        response_text = result.content[0].text if result.content else "No results found."
                        print(f"  [MCP Response] {response_text}")

                        messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": response_text,
                        })
                else:
                    print("\nAgent:\nStopped after reaching maximum tool steps (8). Let me know how you want to proceed.\n")

if __name__ == "__main__":
    asyncio.run(run_chat())