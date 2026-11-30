"""PostgreSQL storage for promotion drafts.

Callers own the transaction and must enforce administrator authentication.
No activation, publication, order changes or provider calls are performed here.
"""
import json
from uuid import uuid4
from .omnichannel_promotions import validate_promotion


def ensure_schema(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS caisse_omnichannel_promotions (
            id UUID PRIMARY KEY,
            definition JSONB NOT NULL,
            state TEXT NOT NULL DEFAULT 'draft'
                CHECK (state IN ('draft','active','paused','ended')),
            version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS caisse_omnichannel_promotion_channels (
            promotion_id UUID NOT NULL REFERENCES caisse_omnichannel_promotions(id)
                ON DELETE CASCADE,
            channel TEXT NOT NULL CHECK (channel IN ('RESTO','SITE','DELIVEROO','UBER_EATS')),
            state TEXT NOT NULL DEFAULT 'not_published'
                CHECK (state IN ('not_published','pending','published','failed','uncertain','revoked')),
            provider_reference TEXT,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (promotion_id,channel)
        )
    """)


def create_draft(conn, payload):
    rule = validate_promotion(payload)
    promotion_id = str(uuid4())
    definition = {k: v for k, v in rule.items() if k not in ('state','channel_states')}
    conn.execute("""
        INSERT INTO caisse_omnichannel_promotions (id,definition,state)
        VALUES (%s,%s::jsonb,'draft')
    """, (promotion_id,json.dumps(definition,ensure_ascii=False)))
    for channel in rule['channels']:
        conn.execute("""
            INSERT INTO caisse_omnichannel_promotion_channels (promotion_id,channel,state)
            VALUES (%s,%s,'not_published')
        """, (promotion_id,channel))
    return {'id': promotion_id, 'version': 1, **rule}


def get_promotion(conn, promotion_id):
    row = conn.execute("""
        SELECT id,definition,state,version FROM caisse_omnichannel_promotions WHERE id=%s
    """, (promotion_id,)).fetchone()
    if row is None:
        return None
    channels = conn.execute("""
        SELECT channel,state FROM caisse_omnichannel_promotion_channels
        WHERE promotion_id=%s ORDER BY channel
    """, (promotion_id,)).fetchall()
    return {**row['definition'], 'id': str(row['id']), 'state': row['state'],
            'version': row['version'],
            'channel_states': {c['channel']: c['state'] for c in channels}}


def update_draft(conn, promotion_id, expected_version, payload):
    rule = validate_promotion(payload)
    if type(expected_version) is not int or expected_version < 1:
        raise ValueError('Invalid draft version')
    row = conn.execute("""
        SELECT state,version FROM caisse_omnichannel_promotions
        WHERE id=%s FOR UPDATE
    """, (promotion_id,)).fetchone()
    if row is None or row['state'] != 'draft' or row['version'] != expected_version:
        raise ValueError('Draft missing, no longer editable or version conflict')
    existing = conn.execute("""
        SELECT channel,state FROM caisse_omnichannel_promotion_channels
        WHERE promotion_id=%s FOR UPDATE
    """, (promotion_id,)).fetchall()
    if any(c['state'] != 'not_published' for c in existing):
        raise ValueError('Publication already attempted')
    definition = {k: v for k,v in rule.items() if k not in ('state','channel_states')}
    conn.execute("""
        UPDATE caisse_omnichannel_promotions
        SET definition=%s::jsonb,version=version+1,updated_at=NOW() WHERE id=%s
    """, (json.dumps(definition,ensure_ascii=False),promotion_id))
    conn.execute("""
        DELETE FROM caisse_omnichannel_promotion_channels WHERE promotion_id=%s
    """, (promotion_id,))
    for channel in rule['channels']:
        conn.execute("""
            INSERT INTO caisse_omnichannel_promotion_channels (promotion_id,channel,state)
            VALUES (%s,%s,'not_published')
        """, (promotion_id,channel))
    return {'id': str(promotion_id), 'version': expected_version+1, **rule}
