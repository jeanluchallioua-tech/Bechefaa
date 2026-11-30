import unittest
from clean_caisse.deliveroo_menu_sync_plan import decide_menu_sync


class MenuSyncPlanTests(unittest.TestCase):
    def decision(self, digest="new", attempt=None, **options):
        return decide_menu_sync(digest, attempt, **{"enabled": True, **options})

    def test_disabled_by_default(self):
        self.assertEqual(decide_menu_sync("new").action, "disabled")

    def test_missing_digest(self):
        self.assertEqual(self.decision("").action, "blocked")

    def test_initial_publication_requires_confirmation(self):
        self.assertEqual(self.decision().action, "blocked")

    def test_unchanged_catalog(self):
        self.assertEqual(self.decision("old", {"digest": "old", "state": "success"}).action, "noop")

    def test_changed_catalog(self):
        self.assertEqual(self.decision(attempt={"digest": "old", "state": "success"}).action, "publish")

    def test_debounce(self):
        self.assertEqual(self.decision(attempt={"digest": "old", "state": "success"}, settled=False).action, "wait")

    def test_submitted_job_polled_before_another_publication(self):
        result = self.decision(attempt={"digest": "old", "state": "submitted", "job_id": "job-1"})
        self.assertEqual((result.action, result.job_id), ("poll", "job-1"))

    def test_unresolved_claim_blocks(self):
        for state in ("started", "uncertain", "submitted"):
            with self.subTest(state=state):
                self.assertEqual(self.decision(attempt={"digest": "old", "state": state}).action, "blocked")

    def test_failed_or_unknown_attempt_blocks(self):
        for state in ("failed", "unknown", None):
            self.assertEqual(self.decision(attempt={"digest": "old", "state": state}).action, "blocked")

    def test_older_unresolved_claim_not_ignored(self):
        self.assertEqual(self.decision(attempt={"digest": "old", "state": "success"},
            unresolved_attempts=[{"digest": "older", "state": "uncertain"}]).action, "blocked")

    def test_multiple_active_claims_block(self):
        attempts = [{"digest": "a", "state": "submitted", "job_id": "1"},
                    {"digest": "b", "state": "started"}]
        self.assertEqual(self.decision(unresolved_attempts=attempts).action, "blocked")

    def test_same_active_claim_not_counted_twice(self):
        attempt = {"digest": "a", "state": "submitted", "job_id": "1"}
        self.assertEqual(self.decision(attempt=attempt, unresolved_attempts=[attempt]).action, "poll")


if __name__ == "__main__":
    unittest.main()
