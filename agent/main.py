import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI, APITimeoutError
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from prompts import SYSTEM_PROMPT

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
MAX_HISTORY_MESSAGES = 12

SERVER_DIR = Path(__file__).parent.parent / "server"
MCP_SERVERS = {
    "oda": str(SERVER_DIR / "oda_mock_server.py"),
    "pantry": str(SERVER_DIR / "pantry_server.py"),
}

llm = OpenAI(base_url=OLLAMA_BASE_URL, api_key="ollama", timeout=60.0)


def trim_messages(messages: list) -> list:
    """Keep the system prompt and only the most recent messages to avoid overflowing the context window."""
    if len(messages) <= MAX_HISTORY_MESSAGES + 1:
        return messages
    trimmed = [messages[0]] + messages[-MAX_HISTORY_MESSAGES:]
    while len(trimmed) > 1 and isinstance(trimmed[1], dict) and trimmed[1].get("role") == "tool":
        trimmed.pop(1)
    return trimmed


async def run_chat():
    async with AsyncExitStack() as stack:
        tools = []
        tool_to_session = {}
        prompts_map = {}
        resources_text = []

        # Start and connect to all MCP servers and discover tools, resources, and prompts
        for server_name, script_path in MCP_SERVERS.items():
            params = StdioServerParameters(command=sys.executable, args=[script_path])
            read, write = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()

            mcp_tools = await session.list_tools()
            for t in mcp_tools.tools:
                tool_to_session[t.name] = (server_name, session)
                tools.append({
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.input_schema,
                    },
                })

            try:
                mcp_resources = await session.list_resources()
                for r in mcp_resources.resources:
                    uri_str = str(r.uri)
                    res_data = await session.read_resource(r.uri)
                    content_text = "\n".join(
                        item_text
                        for item in res_data.contents
                        if isinstance((item_text := getattr(item, "text", None)), str)
                    )
                    if content_text:
                        resources_text.append(f"[Resource: {uri_str} ({server_name})]\n{content_text}")
            except Exception:
                pass

            try:
                mcp_prompts = await session.list_prompts()
                for p in mcp_prompts.prompts:
                    prompts_map[p.name] = (server_name, session)
            except Exception:
                pass

        full_system_prompt = SYSTEM_PROMPT
        if resources_text:
            full_system_prompt += "\n\nAvailable MCP Resources:\n" + "\n\n".join(resources_text)

        messages = [
            {"role": "system", "content": full_system_prompt},
        ]

        print(f"Connected to {len(MCP_SERVERS)} MCP servers ({', '.join(MCP_SERVERS.keys())}).")
        print(f"Loaded {len(resources_text)} resource(s) and {len(prompts_map)} prompt template(s).")
        if "plan_recipe_shopping" in prompts_map:
            print("Tip: Type '/recipe pancakes' to trigger the MCP server prompt template.")
        print("Oda Agent is ready! Type 'exit' to quit.\n")

        while True:
            user_message = input("You: ")
            if user_message.strip().lower() in ["exit", "quit"]:
                print("Goodbye!")
                break

            if not user_message.strip():
                continue

            # Support slash command /recipe <name> using the MCP prompt template
            if user_message.strip().startswith("/recipe "):
                recipe_query = user_message.strip()[len("/recipe "):].strip()
                if "plan_recipe_shopping" in prompts_map:
                    srv_name, prompt_session = prompts_map["plan_recipe_shopping"]
                    print(f"  [MCP Prompt <- {srv_name}] plan_recipe_shopping(recipe_name='{recipe_query}')")
                    prompt_result = await prompt_session.get_prompt(
                        "plan_recipe_shopping",
                        arguments={"recipe_name": recipe_query},
                    )
                    rendered_texts = [
                        m.content.text
                        for m in prompt_result.messages
                        if hasattr(m.content, "text")
                    ]
                    user_message = "\n".join(rendered_texts) if rendered_texts else user_message

            messages.append({"role": "user", "content": user_message})
            messages = trim_messages(messages)

            steps = 0
            while steps < 8:
                steps += 1
                print(f"  [Thinking... step {steps}/8]")
                try:
                    response = llm.chat.completions.create(
                        model=OLLAMA_MODEL,
                        messages=messages,
                        tools=tools,
                        temperature=0.1,
                    )
                except APITimeoutError:
                    print("\nAgent:\nOllama timed out after 60 seconds. Check that Ollama is running and try again.\n")
                    break

                msg = response.choices[0].message

                if not msg.tool_calls and not msg.content:
                    continue

                messages.append(msg)

                if not msg.tool_calls:
                    print(f"\nAgent:\n{msg.content}\n")
                    break

                for tool_call in msg.tool_calls:
                    if tool_call.type != "function":
                        continue

                    name = tool_call.function.name
                    args = json.loads(tool_call.function.arguments)

                    if name not in tool_to_session:
                        response_text = f"Error: Unknown tool '{name}'."
                        messages.append({"role": "tool", "tool_call_id": tool_call.id, "content": response_text})
                        continue

                    server_name, target_session = tool_to_session[name]
                    print(f"  [MCP -> {server_name}] {name}({args})")

                    # Human-in-the-Loop guardrail for critical actions
                    if name == "checkout":
                        confirm = input("  ⚠️  Approve checkout and payment? [y/n]: ")
                        if confirm.strip().lower() != "y":
                            response_text = "Checkout was cancelled by the user. Do not retry checkout unless asked again."
                            print(f"  [MCP Blocked]  {response_text}")
                            messages.append({"role": "tool", "tool_call_id": tool_call.id, "content": response_text})
                            continue

                    result = await target_session.call_tool(name, arguments=args)
                    response_text = result.content[0].text if result.content else "No results found."
                    print(f"  [MCP <- {server_name}] {response_text}")

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": response_text,
                    })
            else:
                print("\nAgent:\nStopped after reaching maximum tool steps (8). Let me know how you want to proceed.\n")


if __name__ == "__main__":
    asyncio.run(run_chat())