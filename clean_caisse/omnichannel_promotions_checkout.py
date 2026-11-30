"""Read-only local checkout quotation; no order or payment writes."""
from datetime import datetime
from .omnichannel_promotions_multi import quote_campaigns
from .omnichannel_promotions_store import get_promotion


def quote_local_checkout(conn, lines, channel, now, *, enabled=False):
    if channel not in ("RESTO", "SITE"):
        raise ValueError("Marketplace orders are provider-authoritative")
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Timezone-aware current time required")
    if enabled is not True:
        return quote_campaigns([], lines, channel, now)
    rows = conn.execute("""
        SELECT p.id FROM caisse_omnichannel_promotions p
        JOIN caisse_omnichannel_promotion_channels c ON c.promotion_id=p.id
        WHERE p.state='active' AND c.channel=%s AND c.state='published'
          AND (p.definition->>'starts_at')::timestamptz <= %s
          AND (p.definition->>'ends_at')::timestamptz > %s
        ORDER BY p.id LIMIT 201
    """, (channel, now, now)).fetchall()
    if len(rows) > 200:
        raise ValueError("Too many active campaigns")
    campaigns = []
    for row in rows:
        campaign = get_promotion(conn, row["id"])
        if campaign is None:
            raise ValueError("Campaign changed during quotation")
        campaigns.append(campaign)
    return quote_campaigns(campaigns, lines, channel, now)
