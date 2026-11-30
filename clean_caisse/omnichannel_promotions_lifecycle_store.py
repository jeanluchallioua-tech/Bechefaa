"""Transactional lifecycle persistence. No provider calls or order mutations."""
from .omnichannel_promotions_lifecycle import lifecycle_transition
from .omnichannel_promotions_store import get_promotion


def ensure_lifecycle_schema(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS caisse_omnichannel_promotion_events (
            id BIGSERIAL PRIMARY KEY,
            promotion_id UUID NOT NULL REFERENCES caisse_omnichannel_promotions(id),
            previous_state TEXT NOT NULL,
            new_state TEXT NOT NULL,
            action TEXT NOT NULL,
            actor TEXT NOT NULL,
            version INTEGER NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (promotion_id, version)
        )
    """)


def transition_campaign(conn, promotion_id, expected_version, action, now, *, actor):
    """Caller owns transaction, authentication and explicit approval."""
    if type(expected_version) is not int or expected_version < 1:
        raise ValueError("Invalid campaign version")
    if action == "expire":
        if actor != "SYSTEM":
            raise ValueError("Expiry requires system actor")
    elif actor != "ADMIN":
        raise ValueError("Administrator required")
    row = conn.execute("""
        SELECT state,version FROM caisse_omnichannel_promotions
        WHERE id=%s FOR UPDATE
    """, (promotion_id,)).fetchone()
    if not row or row["version"] != expected_version:
        raise ValueError("Campaign missing or version conflict")
    promotion = get_promotion(conn, promotion_id)
    new_state = lifecycle_transition(promotion, action, now)
    if action == "approve" and any(
        state != "not_published" for state in promotion["channel_states"].values()
    ):
        raise ValueError("Unexpected publication history")
    version = expected_version + 1
    conn.execute("""
        UPDATE caisse_omnichannel_promotions
        SET state=%s,version=%s,updated_at=NOW() WHERE id=%s
    """, (new_state, version, promotion_id))
    conn.execute("""
        INSERT INTO caisse_omnichannel_promotion_events
        (promotion_id,previous_state,new_state,action,actor,version)
        VALUES (%s,%s,%s,%s,%s,%s)
    """, (promotion_id,row["state"],new_state,action,actor,version))
    return {**promotion,"state":new_state,"version":version}
