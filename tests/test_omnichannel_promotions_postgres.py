import os
import unittest
from uuid import uuid4
import psycopg
from psycopg.rows import dict_row
from clean_caisse.omnichannel_promotions_store import ensure_schema, create_draft, get_promotion, update_draft
from test_omnichannel_promotions import draft

URL = os.environ.get("DELIVEROO_TEST_DATABASE_URL")

@unittest.skipUnless(URL, "Requires disposable CI PostgreSQL")
class PromotionStoreTests(unittest.TestCase):
    def setUp(self):
        from psycopg.conninfo import conninfo_to_dict
        cfg = conninfo_to_dict(URL)
        if cfg.get("dbname") != "deliveroo_ci" or cfg.get("host") not in ("127.0.0.1", "localhost"):
            self.fail("Refusing non-local or non-disposable database")
        self.conn = psycopg.connect(URL, row_factory=dict_row)
        self.addCleanup(self.conn.close)
        self.schema = "promo_test_" + uuid4().hex
        from psycopg import sql
        self.conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(self.schema)))
        ensure_schema(self.conn)
        self.addCleanup(self.conn.rollback)

    def test_round_trip(self):
        saved = create_draft(self.conn, draft())
        self.assertEqual(get_promotion(self.conn, saved["id"]), saved)

    def test_draft_update(self):
        saved = create_draft(self.conn, draft())
        updated = update_draft(self.conn, saved["id"], 1, draft(name="Nouvelle offre", channels=["SITE"]))
        self.assertEqual(updated["version"], 2)
        self.assertEqual(updated["channel_states"], {"SITE": "not_published"})
        self.assertEqual(get_promotion(self.conn, saved["id"]), updated)

    def test_stale_version_rejected(self):
        saved = create_draft(self.conn, draft())
        update_draft(self.conn, saved["id"], 1, draft(name="Version 2"))
        with self.assertRaises(ValueError):
            update_draft(self.conn, saved["id"], 1, draft(name="Version obsolete"))
        self.assertEqual(get_promotion(self.conn, saved["id"])["name"], "Version 2")

    def test_publication_attempt_blocks_edit(self):
        saved = create_draft(self.conn, draft())
        self.conn.execute("UPDATE caisse_omnichannel_promotion_channels SET state='pending' WHERE promotion_id=%s AND channel='SITE'", (saved["id"],))
        with self.assertRaises(ValueError):
            update_draft(self.conn, saved["id"], 1, draft())

    def test_active_campaign_blocks_draft_edit(self):
        saved = create_draft(self.conn, draft())
        self.conn.execute("UPDATE caisse_omnichannel_promotions SET state='active' WHERE id=%s", (saved["id"],))
        with self.assertRaises(ValueError):
            update_draft(self.conn, saved["id"], 1, draft())

    def test_unknown_id(self):
        self.assertIsNone(get_promotion(self.conn, str(uuid4())))

    def test_local_campaign_lifecycle_and_checkout(self):
        from datetime import datetime
        from clean_caisse.omnichannel_promotions_lifecycle_store import ensure_lifecycle_schema, transition_campaign
        from clean_caisse.omnichannel_promotions_local import reconcile_local_channel
        from clean_caisse.omnichannel_promotions_checkout import quote_local_checkout
        now = datetime.fromisoformat("2026-12-03T12:00:00+01:00")
        ensure_lifecycle_schema(self.conn)
        saved = create_draft(self.conn, draft())
        pid = saved["id"]
        lines = [{"product_id":"burger","quantity":2,"base_cents":1200,"extra_cents":200}]
        self.assertEqual(quote_local_checkout(self.conn,lines,"SITE",now,enabled=True)["total_cents"],2800)
        approved = transition_campaign(self.conn,pid,1,"approve",now,actor="ADMIN")
        self.assertEqual(approved["version"],2)
        self.assertEqual(reconcile_local_channel(self.conn,pid,"SITE",now),"disabled")
        self.assertEqual(reconcile_local_channel(self.conn,pid,"SITE",now,checkout_ready=True),"published")
        self.assertEqual(reconcile_local_channel(self.conn,pid,"SITE",now,checkout_ready=True),"noop")
        self.assertEqual(quote_local_checkout(self.conn,lines,"SITE",now,enabled=True)["total_cents"],1600)
        self.assertEqual(quote_local_checkout(self.conn,lines,"RESTO",now,enabled=True)["total_cents"],2800)
        self.assertEqual(quote_local_checkout(self.conn,lines,"SITE",now)["total_cents"],2800)
        transition_campaign(self.conn,pid,2,"pause",now,actor="ADMIN")
        self.assertEqual(quote_local_checkout(self.conn,lines,"SITE",now,enabled=True)["total_cents"],2800)
        self.assertEqual(reconcile_local_channel(self.conn,pid,"SITE",now,checkout_ready=True),"revoked")
        transition_campaign(self.conn,pid,3,"resume",now,actor="ADMIN")
        self.assertEqual(reconcile_local_channel(self.conn,pid,"SITE",now,checkout_ready=True),"published")
        after = datetime.fromisoformat("2026-12-16T00:00:00+01:00")
        self.assertEqual(quote_local_checkout(self.conn,lines,"SITE",after,enabled=True)["total_cents"],2800)
        transition_campaign(self.conn,pid,4,"expire",after,actor="SYSTEM")
        self.assertEqual(reconcile_local_channel(self.conn,pid,"SITE",after,checkout_ready=True),"revoked")
        current = get_promotion(self.conn,pid)
        self.assertEqual(current["channel_states"]["DELIVEROO"],"not_published")
        self.assertEqual(current["channel_states"]["UBER_EATS"],"not_published")
        events = self.conn.execute("SELECT action,actor,version FROM caisse_omnichannel_promotion_events WHERE promotion_id=%s ORDER BY version",(pid,)).fetchall()
        self.assertEqual([(e["action"],e["actor"],e["version"]) for e in events],
                         [("approve","ADMIN",2),("pause","ADMIN",3),("resume","ADMIN",4),("expire","SYSTEM",5)])

    def test_transition_rejects_unauthorized_actor_and_stale_version(self):
        from datetime import datetime
        from clean_caisse.omnichannel_promotions_lifecycle_store import ensure_lifecycle_schema, transition_campaign
        now = datetime.fromisoformat("2026-12-03T12:00:00+01:00")
        ensure_lifecycle_schema(self.conn)
        pid = create_draft(self.conn,draft())["id"]
        for version,actor in [(1,"CAISSE"),(1,"SYSTEM"),(2,"ADMIN")]:
            with self.assertRaises(ValueError):
                transition_campaign(self.conn,pid,version,"approve",now,actor=actor)
        self.assertEqual(get_promotion(self.conn,pid)["state"],"draft")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) AS n FROM caisse_omnichannel_promotion_events").fetchone()["n"],0)
