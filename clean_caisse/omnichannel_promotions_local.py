"""Reconcile local publication states; never mutate marketplace channels.

Caller owns transaction and enables local reconciliation only after the
corresponding checkout integration is ready.
"""
from .omnichannel_promotions_store import get_promotion
from .omnichannel_promotions_lifecycle import campaign_status


def reconcile_local_channel(conn, promotion_id, channel, now, *, checkout_ready=False):
    if channel not in ("RESTO", "SITE"):
        raise ValueError("Only local channels are supported")
    if checkout_ready is not True:
        return "disabled"
    row = conn.execute(
        "SELECT id FROM caisse_omnichannel_promotions WHERE id=%s FOR UPDATE",
        (promotion_id,),
    ).fetchone()
    if not row:
        raise ValueError("Campaign not found")
    promotion = get_promotion(conn, promotion_id)
    if channel not in promotion["channels"]:
        return "not_selected"
    state = promotion["channel_states"].get(channel)
    if state not in ("not_published", "published", "revoked"):
        return "reconcile"
    effective = campaign_status(promotion, now)
    if effective == "draft":
        return "noop" if state == "not_published" else "reconcile"
    desired = "published" if effective == "active" else (
        "revoked" if state == "published" else state
    )
    if desired == state:
        return "noop"
    conn.execute(
        """UPDATE caisse_omnichannel_promotion_channels
           SET state=%s,updated_at=NOW()
           WHERE promotion_id=%s AND channel=%s AND state=%s""",
        (desired,promotion_id,channel,state),
    )
    return desired
