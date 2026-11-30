"""Conservative multi-campaign quote for server-validated local baskets."""
from .omnichannel_promotions import validate_promotion
from .omnichannel_promotions_pricing import quote_promotion


def quote_campaigns(promotions, lines, channel, now):
    if channel not in ("RESTO", "SITE"):
        raise ValueError("Local channels only")
    if not isinstance(promotions, list) or len(promotions) > 200:
        raise ValueError("Invalid campaign list")
    candidates = []
    subtotal = None
    ids = set()
    for promotion in promotions:
        rule = validate_promotion(promotion)
        pid = promotion.get("id")
        if not isinstance(pid, str) or not pid or pid in ids:
            raise ValueError("Missing or duplicate campaign identifier")
        ids.add(pid)
        quote = quote_promotion(promotion, lines, channel, now)
        subtotal = quote["subtotal_cents"]
        if quote["discount_cents"] > 0:
            candidates.append((quote["discount_cents"], pid, set(rule["product_ids"])))
    if subtotal is None:
        # Validate even an empty campaign list against the same basket rules.
        from datetime import datetime
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise ValueError("Timezone-aware current time required")
        if not isinstance(lines, list) or len(lines) > 500:
            raise ValueError("Invalid basket")
        subtotal = 0
        for line in lines:
            if not isinstance(line, dict):
                raise ValueError("Invalid basket line")
            pid, qty, base, extra = (line.get("product_id"), line.get("quantity"),
                                    line.get("base_cents"), line.get("extra_cents", 0))
            if not isinstance(pid, str) or not pid or type(qty) is not int or not 1 <= qty <= 1000:
                raise ValueError("Invalid product or quantity")
            if any(type(x) is not int or not 0 <= x <= 100000000 for x in (base, extra)):
                raise ValueError("Invalid price in cents")
            subtotal += qty * (base + extra)
    # Highest individual discount first, stable tie-break by campaign id.
    # A basket-wide campaign reserves the whole basket; selected products
    # are reserved conservatively even when not every unit is discounted.
    used = set()
    whole_basket = False
    applied = []
    for amount, pid, products in sorted(candidates, key=lambda x: (-x[0], x[1])):
        if whole_basket or (not products and applied) or used.intersection(products):
            continue
        applied.append({"promotion_id": pid, "discount_cents": amount})
        if not products:
            whole_basket = True
        used.update(products)
    discount = sum(p["discount_cents"] for p in applied)
    if discount > subtotal:
        raise ValueError("Discount exceeds basket subtotal")
    return {"subtotal_cents": subtotal, "discount_cents": discount,
            "total_cents": subtotal - discount, "applied_promotions": applied}
