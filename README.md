Markdown
# Oda Agent (MCP + Ollama)

An agentic grocery shopping assistant built with the **Model Context Protocol (MCP)** and a local LLM (`qwen2.5:7b` via Ollama), connecting to two MCP servers: `oda` (mock store catalog, cart, rules, orders, recipes, and prompts) and `pantry` (home inventory).

## Architecture

* `agent/main.py` — MCP client and agent loop; discovers tools, resources, and prompts, supports `/recipe <name>`, trims conversation history, and enforces human-in-the-loop confirmation on `checkout`.
* `agent/prompts.py` — System prompt and workflow instructions for structured output (`Shopping Summary`).
* `server/oda_mock_server.py` — MCP server exposing tools (`search_products`, `add_to_cart`, `get_cart`, `checkout`, `get_purchase_history`, `set_shopping_rules`, `get_shopping_rules`), resource (`oda://recipes`), and prompt (`plan_recipe_shopping`).
* `server/pantry_server.py` — MCP server for checking home inventory.
* `data/products.json` & `data/recipes.json` — Product catalog and recipe definitions.

## Guardrails

* **Allergen blocking:** Prevents adding products containing restricted allergens from active shopping rules.
* **Budget enforcement:** Blocks additions that exceed `max_budget_nok`.
* **Quantity limits:** Rejects invalid or excessive quantities (`< 1` or `> 20` per call).
* **Checkout approval:** Requires explicit user confirmation (`y/n`) before completing an order.

## Running the Agent

Make sure Ollama is running with `qwen2.5:7b` available, then start the client:

```zsh
python3 agent/main.py
```

## Useful Commands

* `/recipe pancakes` — Uses the `plan_recipe_shopping` MCP prompt template and `oda://recipes` resource.
* `checkout` — Triggers the order confirmation prompt.
* `exit` — Quits the chat.