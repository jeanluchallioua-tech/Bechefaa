"""Calculate one local promotion using server-validated basket prices.

Marketplace discounts must come from the provider, never this engine.
No stacking, payment changes, order writes or automatic gift insertion.
"""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from .omnichannel_promotions import validate_promotion, timestamp


def cents(value):
    return int((Decimal(value) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def quote_promotion(promotion, lines, channel, now):
    """Return a provisional quote; inputs must originate from the server.

    Each line has product_id, quantity, base_cents and optional extra_cents.
    Gifts must already be in the basket; the qualifying minimum excludes
    one unit of the gift, including its extras.
    """
    rule = validate_promotion(promotion)
    if channel not in ("RESTO", "SITE"):
        raise ValueError("Marketplace discounts are provider-authoritative")
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Timezone-aware current time required")
    if not isinstance(lines, list) or len(lines) > 500:
        raise ValueError("Invalid basket")
    selected = set(rule["product_ids"])
    eligible = defaultdict(list)
    subtotal = 0
    for line in lines:
        if not isinstance(line, dict):
            raise ValueError("Invalid basket line")
        pid = line.get("product_id")
        qty, base, extra = (line.get("quantity"), line.get("base_cents"), line.get("extra_cents", 0))
        if not isinstance(pid, str) or not pid or type(qty) is not int or not 1 <= qty <= 1000:
            raise ValueError("Invalid product or quantity")
        if any(type(x) is not int or not 0 <= x <= 100000000 for x in (base, extra)):
            raise ValueError("Invalid price in cents")
        subtotal += qty * (base + extra)
        if not selected or pid in selected:
            eligible[pid].append((base, extra, qty))
    def result(discount=0, reason="eligible"):
        return {"subtotal_cents": subtotal, "discount_cents": discount,
                "total_cents": subtotal - discount, "reason": reason}
    if promotion.get("state") != "active" or promotion.get("channel_states", {}).get(channel) != "published":
        return result(reason="not_active")
    if channel not in rule["channels"] or not timestamp(rule["starts_at"]) <= now < timestamp(rule["ends_at"]):
        return result(reason="outside_channel_or_period")
    minimum = cents(rule["minimum_order"])
    if subtotal < minimum:
        return result(reason="minimum_not_met")
    kind = rule["kind"]
    discount = 0
    eligible_base = sum(base * qty for group in eligible.values() for base, extra, qty in group)
    if kind in ("BOGO", "SECOND_HALF"):
        for group in eligible.values():
            # Pair within the same product, discount cheapest eligible units.
            count = sum(qty for base, extra, qty in group) // 2
            for base, extra, qty in sorted(group):
                take = min(count, qty)
                per_unit = base if kind == "BOGO" else int((Decimal(base) / 2).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                discount += take * per_unit
                count -= take
                if not count:
                    break
    elif kind == "PERCENT":
        discount = int((Decimal(eligible_base) * Decimal(rule["value"]) / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    elif kind == "AMOUNT":
        discount = min(cents(rule["value"]), eligible_base)
    elif kind == "GIFT_MINIMUM":
        candidates = [base for group in eligible.values() for base, extra, qty in group
                      if subtotal - base - extra >= minimum]
        discount = min(candidates, default=0)
    return result(discount, "eligible" if discount else "no_eligible_discount")
