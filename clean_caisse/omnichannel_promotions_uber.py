"""Internal Uber Eats campaign preview, not an Uber API request payload."""
from uuid import UUID
from .omnichannel_promotions import validate_promotion
from .omnichannel_promotions_pricing import cents


def preview_uber(promotion, *, store_id, product_mapping):
    rule = validate_promotion(promotion)
    if "UBER_EATS" not in rule["channels"]:
        raise ValueError("Uber Eats not selected")
    store_id = str(UUID(str(store_id)))
    campaign_id = str(UUID(str(promotion.get("id"))))
    if not isinstance(product_mapping, dict):
        raise ValueError("Verified product mapping required")
    mapped = []
    for product in rule["product_ids"]:
        external = product_mapping.get(product)
        if not isinstance(external, str) or not external.strip():
            raise ValueError("Missing verified Uber Eats item mapping")
        mapped.append(external)
    if len(set(mapped)) != len(mapped):
        raise ValueError("Ambiguous item mapping")
    return {
        "provider": "UBER_EATS",
        "store_id": store_id,
        "campaign_id": campaign_id,
        "name": rule["name"],
        "kind": rule["kind"],
        "item_ids": mapped,
        "starts_at": rule["starts_at"],
        "ends_at": rule["ends_at"],
        "discount_value": rule["value"],
        "minimum_order_cents": cents(rule["minimum_order"]),
        "currency": "EUR",
        "preview_only": True,
        "publication_allowed": False,
        "blockers": ["campaign_api_contract_unverified",
                     "campaign_permissions_unverified",
                     "existing_campaign_inventory_unverified"],
    }


def publish_uber(*args, **kwargs):
    raise RuntimeError("Uber campaign publication requires verified API contract and permissions")
