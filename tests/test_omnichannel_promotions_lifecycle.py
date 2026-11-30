import unittest
from datetime import datetime
from clean_caisse.omnichannel_promotions_lifecycle import campaign_status, lifecycle_transition, channel_action
from test_omnichannel_promotions import draft

BEFORE = datetime.fromisoformat("2026-11-30T12:00:00+01:00")
DURING = datetime.fromisoformat("2026-12-03T12:00:00+01:00")
AFTER = datetime.fromisoformat("2026-12-15T22:30:00+01:00")


def campaign(state="active", channel_state="not_published"):
    return draft(state=state, channel_states={"SITE": channel_state})


class LifecycleTests(unittest.TestCase):
    def test_draft_never_publishes(self):
        self.assertEqual(channel_action(campaign("draft"), "SITE", DURING, available=True), "noop")

    def test_approval_schedules_future_campaign(self):
        p = campaign("draft")
        p["state"] = lifecycle_transition(p, "approve", BEFORE)
        self.assertEqual(campaign_status(p, BEFORE), "scheduled")
        self.assertEqual(channel_action(p, "SITE", BEFORE, available=True), "noop")

    def test_due_campaign_requests_publication(self):
        self.assertEqual(channel_action(campaign(), "SITE", DURING, available=True), "publish")

    def test_unavailable_connector_blocks_publication(self):
        self.assertEqual(channel_action(campaign(), "SITE", DURING), "blocked")

    def test_published_campaign_is_not_republished(self):
        self.assertEqual(channel_action(campaign(channel_state="published"), "SITE", DURING, available=True), "noop")

    def test_pause_requests_revocation(self):
        p = campaign(channel_state="published")
        p["state"] = lifecycle_transition(p, "pause", DURING)
        self.assertEqual(channel_action(p, "SITE", DURING, available=True), "revoke")

    def test_expiry_requests_revocation(self):
        p = campaign(channel_state="published")
        self.assertEqual(campaign_status(p, AFTER), "ended")
        self.assertEqual(channel_action(p, "SITE", AFTER, available=True), "revoke")
        self.assertEqual(lifecycle_transition(p, "expire", AFTER), "ended")

    def test_ambiguous_results_require_reconciliation(self):
        for state in ("pending", "uncertain", "failed", "revoked"):
            self.assertEqual(channel_action(campaign(channel_state=state), "SITE", DURING, available=True), "reconcile")

    def test_no_approval_after_expiry(self):
        with self.assertRaises(ValueError):
            lifecycle_transition(campaign("draft"), "approve", AFTER)

    def test_resume_before_expiry(self):
        self.assertEqual(lifecycle_transition(campaign("paused"), "resume", DURING), "active")

    def test_no_resume_after_expiry(self):
        with self.assertRaises(ValueError):
            lifecycle_transition(campaign("paused"), "resume", AFTER)

    def test_unselected_channel_is_ignored(self):
        p = campaign()
        p["channels"] = ["SITE"]
        self.assertEqual(channel_action(p, "DELIVEROO", DURING, available=True), "noop")
