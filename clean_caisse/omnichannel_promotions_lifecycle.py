"""Pure campaign lifecycle decisions, without external or database side effects."""
from datetime import datetime
from .omnichannel_promotions import validate_promotion, timestamp


def campaign_status(promotion, now):
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Timezone-aware current time required")
    rule = validate_promotion(promotion)
    state = promotion.get("state")
    if state not in ("draft", "active", "paused", "ended"):
        raise ValueError("Invalid campaign state")
    if state in ("draft", "ended"):
        return state
    if now >= timestamp(rule["ends_at"]):
        return "ended"
    if state == "paused":
        return "paused"
    if now < timestamp(rule["starts_at"]):
        return "scheduled"
    return "active"


def lifecycle_transition(promotion, action, now):
    """Return desired state only. Explicit admin approval is caller's duty."""
    effective = campaign_status(promotion, now)
    state = promotion["state"]
    if action == "approve" and state == "draft" and now < timestamp(promotion["ends_at"]):
        return "active"
    if action == "pause" and effective in ("scheduled", "active"):
        return "paused"
    if action == "resume" and effective == "paused":
        return "active"
    if action == "end" and state in ("active", "paused"):
        return "ended"
    if action == "expire" and state in ("active", "paused") and effective == "ended":
        return "ended"
    raise ValueError("Invalid campaign transition")


def channel_action(promotion, channel, now, *, available=False):
    """Choose an action, never mark a provider publication as successful."""
    rule = validate_promotion(promotion)
    if channel not in rule["channels"]:
        return "noop"
    status = campaign_status(promotion, now)
    channel_state = promotion.get("channel_states", {}).get(channel)
    if channel_state not in ("not_published", "pending", "published", "failed", "uncertain", "revoked"):
        return "reconcile"
    if channel_state in ("pending", "uncertain"):
        return "reconcile"
    if status == "draft":
        return "noop" if channel_state == "not_published" else "reconcile"
    if status in ("paused", "ended"):
        if channel_state == "published":
            return "revoke" if available else "blocked"
        return "reconcile" if channel_state == "failed" else "noop"
    if status == "scheduled":
        # Until a provider-specific scheduling contract is validated, defer
        # publication until the start time, rather than advertising early.
        return "noop" if channel_state == "not_published" else "reconcile"
    if channel_state == "published":
        return "noop"
    if channel_state in ("failed", "revoked"):
        return "reconcile"
    return "publish" if available else "blocked"
