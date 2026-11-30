"""Deliveroo Promotions API preview only; never sends provider requests.

Bulk uploads replace the brand's promotion state. Do not enable publication
until restaurant eligibility, scope and a complete authoritative inventory
have been verified.
"""
from datetime import timezone
from decimal import Decimal
from uuid import UUID
from .omnichannel_promotions import validate_promotion, timestamp


def preview_deliveroo(promotion, *, site_id, product_mapping):
    rule = validate_promotion(promotion)
    if "DELIVEROO" not in rule["channels"]:
        raise ValueError("Deliveroo not selected")
    if not isinstance(site_id,str) or not site_id.strip():
        raise ValueError("Explicit site identifier required")
    if not isinstance(product_mapping,dict):
        raise ValueError("Verified catalogue mapping required")
    if len(rule["product_ids"]) != 1:
        raise ValueError("Initial adapter supports one product per campaign")
    if Decimal(rule["minimum_order"]) != 0:
        raise ValueError("Basket minimum not supported for these mechanics")
    item = product_mapping.get(rule["product_ids"][0])
    if not isinstance(item,str) or not item.strip():
        raise ValueError("Missing verified Deliveroo catalogue identifier")
    campaign_id = str(UUID(str(promotion.get("id"))))
    condition = {"items":[item]}
    kind = rule["kind"]
    if kind == "BOGO":
        # Explicit same-item multibuy: 50% off two identical base-price units.
        # Customer-facing equivalence and options must be verified in sandbox.
        mechanic = "PERCENTAGE_OFF_ON_SINGLE_ITEM_MULTIBUY"
        condition["quantity"] = 2
        reward = {"percentage":50}
    elif kind == "SECOND_HALF":
        mechanic = "PERCENTAGE_OFF_ON_SECOND_ITEM"
        condition["quantity"] = 2
        reward = {"percentage":50}
    elif kind == "PERCENT":
        value = Decimal(rule["value"])
        if value != value.to_integral_value():
            raise ValueError("Deliveroo requires integer percentage")
        mechanic = "PERCENTAGE_OFF_ON_ITEMS"
        reward = {"percentage":int(value)}
    else:
        raise ValueError("No verified equivalent mechanic for this campaign")
    document = {"promotion_id":"BECHEFAA-"+campaign_id,
                "promotion_type":mechanic,"name":rule["name"],
                "sites":[site_id],"user_target":"ALL_CUSTOMERS",
                "fulfillment_method":"DELIVERY",
                "start_at":timestamp(rule["starts_at"]).astimezone(timezone.utc).isoformat(),
                "end_at":timestamp(rule["ends_at"]).astimezone(timezone.utc).isoformat(),
                "condition":condition,"reward":reward}
    return {"document":document,"preview_only":True,"publication_allowed":False,
            "blockers":["restaurant_api_eligibility_unverified",
                        "promotion_scope_unverified","existing_inventory_unverified",
                        "sandbox_mechanic_unverified"]}


def bulk_upload(*args, **kwargs):
    raise RuntimeError("Bulk promotion replacement disabled to preserve existing offers")
