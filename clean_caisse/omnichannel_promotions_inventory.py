"""Read-only reconciliation of normalized marketplace campaign inventories.

Provider adapters must establish authenticity, scope, completeness and exact
mechanics before marking an inventory verified. A match never adopts ownership
or authorizes mutation of an externally created promotion.
"""
from datetime import datetime, timedelta
from .omnichannel_promotions import timestamp


def reconcile_inventory(desired, inventory, now):
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Timezone-aware current time required")
    if desired.get("provider") not in ("DELIVEROO", "UBER_EATS"):
        raise ValueError("Unknown provider")
    if not desired.get("target_id"):
        raise ValueError("Missing target")
    if (inventory.get("verified") is not True
            or inventory.get("complete") is not True
            or inventory.get("provider") != desired["provider"]
            or inventory.get("target_id") != desired["target_id"]):
        return {"decision":"blocked_inventory", "publication_allowed":False}
    try:
        age = now - timestamp(inventory["observed_at"])
    except (KeyError, ValueError, TypeError):
        return {"decision":"blocked_inventory", "publication_allowed":False}
    if not timedelta(0) <= age <= timedelta(minutes=5):
        return {"decision":"blocked_inventory", "publication_allowed":False}
    offers = inventory.get("offers")
    if not isinstance(offers, list):
        return {"decision":"blocked_inventory", "publication_allowed":False}
    wanted = desired.get("item_ids")
    if not isinstance(wanted, list) or not wanted or any(not isinstance(x,str) or not x for x in wanted):
        return {"decision":"blocked_mechanic", "publication_allowed":False}
    try:
        start, end = timestamp(desired["starts_at"]), timestamp(desired["ends_at"])
        if start >= end:
            raise ValueError("Invalid period")
        overlapping = []
        seen = set()
        for offer in offers:
            ref = offer["external_id"]
            if not isinstance(ref,str) or not ref or ref in seen:
                raise ValueError("Invalid external identity")
            seen.add(ref)
            state = offer["state"]
            if state not in ("active","scheduled","ended","revoked"):
                raise ValueError("Unknown campaign state")
            if state in ("ended","revoked"):
                continue
            items = offer["item_ids"]
            if not isinstance(items,list) or any(not isinstance(x,str) or not x for x in items):
                raise ValueError("Unknown campaign products")
            a,b = timestamp(offer["starts_at"]),timestamp(offer["ends_at"])
            if a >= b:
                raise ValueError("Invalid external period")
            if a < end and start < b and (not items or set(wanted).intersection(items)):
                overlapping.append(offer)
    except (KeyError, TypeError, ValueError):
        return {"decision":"blocked_inventory","publication_allowed":False}
    if overlapping:
        return {"decision":"existing_overlap","external_ids":[o["external_id"] for o in overlapping],
                "publication_allowed":False}
    return {"decision":"no_known_overlap","publication_allowed":False,
            "reason":"Separate provider contract and explicit publication authorization required"}
