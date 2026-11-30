"""Promotion domain contract; no automatic activation or provider writes."""
from datetime import datetime
from decimal import Decimal, InvalidOperation

CHANNELS = frozenset(("RESTO", "SITE", "DELIVEROO", "UBER_EATS"))
KINDS = frozenset(("BOGO", "SECOND_HALF", "PERCENT", "AMOUNT", "GIFT_MINIMUM"))


def money(value):
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result < 0 or result > 1000000:
            raise ValueError("Invalid monetary value")
        return result.quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Invalid monetary value") from None


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Date with timezone required")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.utcoffset() is None:
        raise ValueError("Date with timezone required")
    return result


def validate_promotion(payload):
    if not isinstance(payload, dict):
        raise ValueError("Invalid promotion")
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        raise ValueError("Invalid promotion name")
    kind = payload.get("kind")
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError("Unsupported promotion type")
    channels = payload.get("channels")
    if (not isinstance(channels, list) or not channels
            or any(not isinstance(c, str) or c not in CHANNELS for c in channels)
            or len(set(channels)) != len(channels)):
        raise ValueError("Invalid sales channels")
    starts, ends = timestamp(payload.get("starts_at")), timestamp(payload.get("ends_at"))
    if starts >= ends:
        raise ValueError("Invalid promotion period")
    products = payload.get("product_ids", [])
    if (not isinstance(products, list)
            or any(not isinstance(p, str) or not p.strip() or len(p) > 120 for p in products)
            or len(set(products)) != len(products)):
        raise ValueError("Invalid product selection")
    if kind in ("BOGO", "SECOND_HALF", "GIFT_MINIMUM") and not products:
        raise ValueError("Product selection required")
    value = money(payload.get("value", 0))
    minimum = money(payload.get("minimum_order", 0))
    if kind == "PERCENT" and not 0 < value <= 100:
        raise ValueError("Invalid percentage")
    if kind == "AMOUNT" and value <= 0:
        raise ValueError("Invalid discount")
    if kind not in ("PERCENT", "AMOUNT") and value != 0:
        raise ValueError("Discount value is determined by promotion type")
    if kind == "GIFT_MINIMUM" and (minimum <= 0 or len(products) != 1):
        raise ValueError("Gift requires a positive minimum and one selected product")
    return {"name": name.strip(), "kind": kind, "channels": sorted(channels),
            "starts_at": starts.isoformat(), "ends_at": ends.isoformat(),
            "product_ids": products.copy(), "value": str(value),
            "minimum_order": str(minimum), "state": "draft",
            "channel_states": {c: "not_published" for c in sorted(channels)}}
