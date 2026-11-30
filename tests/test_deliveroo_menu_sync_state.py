import unittest
from types import SimpleNamespace
from clean_caisse.deliveroo_menu_sync_state import read_publication_state

TARGET = {"brand_id": "brand", "site_id": "site", "menu_id": "menu"}


class MemoryConnection:
    def __init__(self, *, exists=True, latest=None, active=(), historical=False):
        self.exists = exists
        self.latest = latest
        self.active = active
        self.historical = historical
        self.calls = []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if not sql.lstrip().startswith("SELECT"):
            raise AssertionError("Unexpected write: " + sql)
        if "to_regclass" in sql:
            return SimpleNamespace(fetchone=lambda: {"name": "attempts" if self.exists else None})
        if "state IN" in sql:
            assert params == ("brand",)
            return SimpleNamespace(fetchall=lambda: list(self.active))
        if "ORDER BY" in sql:
            assert params == ("brand", "site", "menu")
            return SimpleNamespace(fetchone=lambda: self.latest)
        if "WHERE digest=" in sql:
            assert params == ("new",)
            return SimpleNamespace(fetchone=lambda: {"digest": "new"} if self.historical else None)
        raise AssertionError(sql)


class PublicationStateTests(unittest.TestCase):
    def decision(self, conn, **kwargs):
        return read_publication_state(conn, TARGET, "new", **{"enabled": True, **kwargs})

    def test_disabled_no_database_access(self):
        conn = MemoryConnection()
        self.assertEqual(self.decision(conn, enabled=False).action, "disabled")
        self.assertEqual(conn.calls, [])

    def test_missing_table(self):
        self.assertEqual(self.decision(MemoryConnection(exists=False)).action, "blocked")

    def test_empty_history(self):
        self.assertEqual(self.decision(MemoryConnection()).action, "blocked")

    def test_changed_catalog(self):
        conn = MemoryConnection(latest={"digest": "old", "state": "success"})
        self.assertEqual(self.decision(conn).action, "publish")

    def test_unchanged_catalog(self):
        conn = MemoryConnection(latest={"digest": "new", "state": "success"})
        self.assertEqual(self.decision(conn).action, "noop")

    def test_historical_digest_blocks_reuse(self):
        conn = MemoryConnection(latest={"digest": "old", "state": "success"}, historical=True)
        result = self.decision(conn)
        self.assertEqual((result.action, result.reason),
                         ("blocked", "historical_digest_requires_reconciliation"))

    def test_unsettled_catalog_waits(self):
        conn = MemoryConnection(latest={"digest": "old", "state": "success"})
        self.assertEqual(self.decision(conn, settled=False).action, "wait")

    def test_pending_job(self):
        row = {"digest": "old", "state": "submitted", "job_id": "job",
               "site_id": "site", "menu_id": "menu"}
        result = self.decision(MemoryConnection(latest=row, active=[row]))
        self.assertEqual((result.action, result.job_id), ("poll", "job"))

    def test_other_target_blocks(self):
        row = {"digest": "old", "state": "submitted", "job_id": "job",
               "site_id": "other", "menu_id": "menu"}
        result = self.decision(MemoryConnection(active=[row]))
        self.assertEqual(result.reason, "other_target_publication_unresolved")

    def test_invalid_target_no_database_access(self):
        conn = MemoryConnection()
        result = read_publication_state(conn, {}, "new", enabled=True)
        self.assertEqual(result.reason, "invalid_publication_target")
        self.assertEqual(conn.calls, [])

    def test_empty_digest_no_database_access(self):
        conn = MemoryConnection()
        self.assertEqual(read_publication_state(conn, TARGET, "", enabled=True).action, "blocked")
        self.assertEqual(conn.calls, [])


if __name__ == "__main__":
    unittest.main()
