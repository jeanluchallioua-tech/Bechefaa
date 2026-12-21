"""Pure calculation for SITE pickup offers."""
from collections import Counter
from decimal import Decimal

ZERO = Decimal("0.00")
PICKUP = {"À EMPORTER", "A EMPORTER", "EMPORTER", "COMPTOIR", "TAKEAWAY", "PICKUP"}


def calculate_discount(items, products, eligible, mode, channel="SITE"):
    if channel != "SITE" or str(mode).strip().upper() not in PICKUP:
        return ZERO
    counts = Counter()
    for item in items:
        pid = str(item.get("product_id") or item.get("id") or "")
        qty = item.get("qty", 1)
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= 99:
            raise ValueError("Quantité invalide")
        if pid in eligible and pid in products and products[pid].get("active", True):
            counts[pid] += qty
    # The base item is free; all optional paid supplements remain chargeable.
    return sum((Decimal(str(products[pid].get("price") or 0)).quantize(Decimal("0.01")) * (qty // 2)
                for pid, qty in counts.items()), ZERO)

