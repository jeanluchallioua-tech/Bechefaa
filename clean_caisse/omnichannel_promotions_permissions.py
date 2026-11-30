"""Classify sanitized OAuth and read-only provider probe results.

No credentials, tokens, raw responses or provider writes are accepted here.
An OAuth scope alone does not establish access to a particular restaurant.
"""
def permission_diagnostic(provider, *, configured=False, oauth_status=None,
                          granted_scopes=None, required_scope=None,
                          read_status=None, target_verified=False,
                          inventory_complete=False):
    if provider not in ("DELIVEROO", "UBER_EATS"):
        raise ValueError("Unknown provider")
    if provider == "DELIVEROO":
        required_scope = "promotions"
    result = {"provider":provider, "authentication":"not_checked",
              "scope":"not_checked", "campaign_read":"not_checked",
              "inventory_verified":False, "publication_allowed":False}
    if configured is not True:
        result["authentication"] = "not_configured"
        return result
    if oauth_status != 200:
        result["authentication"] = (
            "denied" if oauth_status in (400,401,403) else
            "not_checked" if oauth_status is None else "unavailable"
        )
        return result
    result["authentication"] = "confirmed"
    if required_scope and isinstance(granted_scopes, (list, tuple, set)):
        result["scope"] = "confirmed" if required_scope in granted_scopes else "missing"
    if read_status in (401,403):
        result["campaign_read"] = "denied"
    elif read_status == 404:
        result["campaign_read"] = "endpoint_or_target_unverified"
    elif read_status == 200:
        result["campaign_read"] = "confirmed" if target_verified is True else "target_unverified"
    elif read_status is not None:
        result["campaign_read"] = "unavailable"
    result["inventory_verified"] = (
        result["campaign_read"] == "confirmed"
        and result["scope"] != "missing"
        and inventory_complete is True
    )
    return result
