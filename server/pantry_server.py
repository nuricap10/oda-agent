import json
from pathlib import Path
from mcp.server.mcpserver import MCPServer

mcp = MCPServer("Home-Pantry")

PANTRY_FILE = Path(__file__).parent.parent / "data" / "pantry.json"

def load_pantry() -> list[dict]:
    if not PANTRY_FILE.exists():
        return []
    with open(PANTRY_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def save_pantry(items: list[dict]):
    PANTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(PANTRY_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)

@mcp.tool()
def check_pantry() -> str:
    """Check what groceries and ingredients the user already has at home in their fridge and pantry."""
    items = load_pantry()
    if not items:
        return "The fridge and pantry at home are completely empty."
    return json.dumps(items)

@mcp.tool()
def add_to_pantry(item: str, quantity: str) -> str:
    """Add an ingredient to the user's home fridge or pantry."""
    items = load_pantry()
    items.append({"item": item, "quantity": quantity})
    save_pantry(items)
    return f"Added {quantity} of {item} to the home pantry."

if __name__ == "__main__":
    mcp.run()