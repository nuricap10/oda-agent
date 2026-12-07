import json
from datetime import datetime
from pathlib import Path
from mcp.server.mcpserver import MCPServer

mcp = MCPServer("Fake-Oda")

DATA_DIR = Path(__file__).parent.parent / "data"
PRODUCTS_FILE = DATA_DIR / "products.json"
CART_FILE = DATA_DIR / "cart.json"
ORDERS_FILE = DATA_DIR / "orders.json"
RULES_FILE = DATA_DIR / "rules.json"
RECIPES_FILE = DATA_DIR / "recipes.json"


def load_json(path: Path, default):
    if not path.exists():
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


@mcp.resource("oda://recipes")
def get_recipes_resource() -> str:
    """Read-only recipe catalog with exact ingredient lists and suggested product IDs."""
    recipes = load_json(RECIPES_FILE, [])
    return json.dumps(recipes, indent=2, ensure_ascii=False)


@mcp.prompt()
def plan_recipe_shopping(
    recipe_name: str,
    max_budget_nok: float | None = None,
    avoid_allergens: str = "",
) -> str:
    """Prompt template for shopping for a specific recipe while respecting pantry, budget, and allergen rules."""
    allergen_list = [a.strip() for a in avoid_allergens.split(",") if a.strip()]
    return (
        f"Plan and shop for the recipe '{recipe_name}'. "
        f"First check active rules and set rules if needed (max_budget_nok={max_budget_nok}, avoid_allergens={allergen_list}). "
        f"Check the home pantry, compare against the recipe ingredients, search for missing items, "
        f"respect all server guardrails, and finish with the structured Shopping Summary."
    )


@mcp.tool()
def set_shopping_rules(
    max_budget_nok: float | None = None,
    avoid_allergens: list[str] | None = None,
) -> str:
    """Set hard shopping constraints for budget (in NOK) and allergens to avoid (e.g., ['milk', 'gluten', 'eggs']). Pass None or empty list to clear."""
    rules = {
        "max_budget_nok": max_budget_nok,
        "avoid_allergens": [a.lower().strip() for a in (avoid_allergens or [])],
    }
    save_json(RULES_FILE, rules)
    return (
        f"Shopping rules updated: max_budget={rules['max_budget_nok']} NOK, "
        f"avoid_allergens={rules['avoid_allergens']}."
    )


@mcp.tool()
def get_shopping_rules() -> str:
    """Check the current active budget limit and allergen restrictions."""
    rules = load_json(RULES_FILE, {"max_budget_nok": None, "avoid_allergens": []})
    return json.dumps(rules)


@mcp.tool()
def search_products(query: str) -> str:
    """Search for a single grocery item by keyword (e.g., 'milk', 'eggs', 'flour', 'butter'). Returns price and allergens."""
    products = load_json(PRODUCTS_FILE, [])
    query = query.lower()
    matches = [
        p
        for p in products
        if query in p["name"].lower() or query in p["category"].lower()
    ]
    if not matches:
        return (
            f"No products found for '{query}'. Try searching for a single basic "
            f"ingredient like 'milk', 'eggs', 'flour', or 'butter'."
        )
    return json.dumps(matches)


@mcp.tool()
def add_to_cart(product_id: str, quantity: int = 1) -> str:
    """Add a product to the persistent shopping cart using its product_id. Enforces active allergen, quantity, and budget rules."""
    if quantity < 1 or quantity > 20:
        return (
            f"BLOCKED BY GUARDRAIL: Invalid quantity ({quantity}). "
            f"Please specify a reasonable quantity between 1 and 20."
        )

    products = load_json(PRODUCTS_FILE, [])
    product = next((p for p in products if p["id"] == product_id), None)
    if not product:
        return (
            f"No product found with ID {product_id}. "
            f"Search for the product first to find the correct ID."
        )

    rules = load_json(RULES_FILE, {"max_budget_nok": None, "avoid_allergens": []})

    # Guardrail 1: Allergen check
    blocked_allergens = set(rules.get("avoid_allergens", []))
    product_allergens = {a.lower() for a in product.get("allergens", [])}
    conflict = blocked_allergens.intersection(product_allergens)
    if conflict:
        return (
            f"BLOCKED BY GUARDRAIL: '{product['name']}' contains restricted "
            f"allergen(s): {', '.join(conflict)}. Find a safe alternative."
        )

    # Guardrail 2: Budget check
    cart = load_json(CART_FILE, [])
    current_total = sum(item["subtotal"] for item in cart)
    added_cost = round(product["price"] * quantity, 2)
    max_budget = rules.get("max_budget_nok")
    if max_budget is not None and (current_total + added_cost) > max_budget:
        remaining = round(max_budget - current_total, 2)
        return (
            f"BLOCKED BY GUARDRAIL: Adding {quantity}x '{product['name']}' ({added_cost} NOK) "
            f"exceeds the max budget of {max_budget} NOK (remaining budget: {remaining} NOK)."
        )

    existing_item = next((item for item in cart if item["id"] == product_id), None)
    if existing_item:
        existing_item["quantity"] += quantity
        existing_item["subtotal"] = round(
            product["price"] * existing_item["quantity"], 2
        )
        save_json(CART_FILE, cart)
        return (
            f"Updated {product['name']} in cart "
            f"(now {existing_item['quantity']}x, subtotal {existing_item['subtotal']} NOK)."
        )

    cart.append({
        "id": product["id"],
        "product": product["name"],
        "quantity": quantity,
        "subtotal": added_cost,
    })
    save_json(CART_FILE, cart)
    return f"Added {quantity}x {product['name']} ({added_cost} NOK) to the cart."


@mcp.tool()
def get_cart() -> dict:
    """View all items currently in the shopping cart, total price, and remaining budget."""
    cart = load_json(CART_FILE, [])
    rules = load_json(RULES_FILE, {"max_budget_nok": None, "avoid_allergens": []})
    total = round(sum(item["subtotal"] for item in cart), 2)
    max_budget = rules.get("max_budget_nok")
    return {
        "items": cart,
        "total_price": total,
        "max_budget_nok": max_budget,
        "remaining_budget": round(max_budget - total, 2)
        if max_budget is not None
        else None,
    }


@mcp.tool()
def checkout() -> str:
    """ONLY call this tool when the user explicitly says 'checkout', 'pay', or 'complete order'. Never call this automatically after adding items."""
    cart = load_json(CART_FILE, [])
    if not cart:
        return "The shopping cart is empty. Add items before checking out."

    total = round(sum(item["subtotal"] for item in cart), 2)
    items_summary = ", ".join(
        f"{item['quantity']}x {item['product']}" for item in cart
    )

    orders = load_json(ORDERS_FILE, [])
    orders.append({
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "items": cart,
        "total_price": total,
    })
    save_json(ORDERS_FILE, orders)

    save_json(CART_FILE, [])
    return (
        f"Order confirmed! Paid {total} NOK for: {items_summary}. "
        f"Order saved to history and cart is now empty."
    )


@mcp.tool()
def get_purchase_history() -> str:
    """View past completed orders and items the user bought previously."""
    orders = load_json(ORDERS_FILE, [])
    if not orders:
        return "No previous orders found."
    return json.dumps(orders)


if __name__ == "__main__":
    mcp.run()