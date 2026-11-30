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
