import json
from datetime import datetime
from pathlib import Path
from mcp.server.mcpserver import MCPServer

mcp = MCPServer("Fake-Oda")

DATA_DIR = Path(__file__).parent.parent / "data"
PRODUCTS_FILE = DATA_DIR / "products.json"
CART_FILE = DATA_DIR / "cart.json"
ORDERS_FILE = DATA_DIR / "orders.json"

def load_json(path: Path, default):
    if not path.exists():
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

@mcp.tool()
def search_products(query: str) -> str:
    """Search for a single grocery item by keyword (e.g., 'milk', 'eggs', 'flour', 'butter'). Search one ingredient at a time."""
    products = load_json(PRODUCTS_FILE, [])
    query = query.lower()
    matches = [p for p in products if query in p["name"].lower() or query in p["category"].lower()]
    if not matches:
        return f"No products found for '{query}'. Try searching for a single basic ingredient like 'milk', 'eggs', 'flour', or 'butter'."
    return json.dumps(matches)

@mcp.tool()
def add_to_cart(product_id: str, quantity: int = 1) -> str:
    """Add a product to the persistent shopping cart using its product_id."""
    products = load_json(PRODUCTS_FILE, [])
    product = next((p for p in products if p["id"] == product_id), None)
    if not product:
        return f"No product found with ID {product_id}. Search for the product first to find the correct ID."
    
    cart = load_json(CART_FILE, [])
    existing_item = next((item for item in cart if item["id"] == product_id), None)
    
    if existing_item:
        existing_item["quantity"] += quantity
        existing_item["subtotal"] = round(product["price"] * existing_item["quantity"], 2)
        save_json(CART_FILE, cart)
        return f"Updated {product['name']} in cart (now {existing_item['quantity']}x, subtotal {existing_item['subtotal']} NOK)."
    
    cart.append({
        "id": product["id"],
        "product": product["name"],
        "quantity": quantity,
        "subtotal": round(product["price"] * quantity, 2)
    })
    save_json(CART_FILE, cart)
    return f"Added {quantity}x {product['name']} to the cart."

@mcp.tool()
def get_cart() -> dict:
    """View all items currently in the shopping cart and the total price."""
    cart = load_json(CART_FILE, [])
    total = sum(item["subtotal"] for item in cart)
    return {"items": cart, "total_price": round(total, 2)}

@mcp.tool()
def checkout() -> str:
    """ONLY call this tool when the user explicitly says 'checkout', 'pay', or 'complete order'. Never call this automatically after adding items."""
    cart = load_json(CART_FILE, [])
    if not cart:
        return "The shopping cart is empty. Add items before checking out."
    
    total = round(sum(item["subtotal"] for item in cart), 2)
    items_summary = ", ".join(f"{item['quantity']}x {item['product']}" for item in cart)
    
    # Save completed order to persistent purchase history
    orders = load_json(ORDERS_FILE, [])
    orders.append({
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "items": cart,
        "total_price": total
    })
    save_json(ORDERS_FILE, orders)
    
    # Clear the persistent cart
    save_json(CART_FILE, [])
    return f"Order confirmed! Paid {total} NOK for: {items_summary}. Order saved to history and cart is now empty."

@mcp.tool()
def get_purchase_history() -> str:
    """View past completed orders and items the user bought previously."""
    orders = load_json(ORDERS_FILE, [])
    if not orders:
        return "No previous orders found."
    return json.dumps(orders)

if __name__ == "__main__":
    mcp.run()