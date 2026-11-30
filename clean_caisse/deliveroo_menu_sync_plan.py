"""Pure decision engine for automatic Deliveroo menu synchronization.

No database writes, network calls or publication side effects.
The caller must hold the existing brand publication lock and recheck
the current menu digest before performing any external action.
"""
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class SyncDecision:
    action: str
    reason: str
    job_id: Optional[str] = None


def decide_menu_sync(desired_digest, latest_attempt=None, *, enabled=False,
                     settled=True, unresolved_attempts=()):
    """Decide the next safe action from durable publication state.

    Unresolved attempts must include every active claim for the target
    brand, not just the most recent attempt or the desired digest.
    Never retry a failed or uncertain publication without reconciliation.
    """
    if not enabled:
        return SyncDecision("disabled", "automatic_publication_not_enabled")
    if not isinstance(desired_digest, str) or not desired_digest.strip():
        return SyncDecision("blocked", "missing_catalog_digest")
    active = list(unresolved_attempts)
    if latest_attempt and latest_attempt.get("state") in ("started", "submitted", "uncertain"):
        if not any(row.get("digest") == latest_attempt.get("digest") for row in active):
            active.append(latest_attempt)
    if len(active) > 1:
        return SyncDecision("blocked", "multiple_unresolved_attempts")
    if active:
        attempt = active[0]
        state = attempt.get("state")
        if state == "submitted" and attempt.get("job_id"):
            return SyncDecision("poll", "publication_pending", attempt["job_id"])
        return SyncDecision("blocked", "publication_requires_reconciliation")
    if latest_attempt:
        state = latest_attempt.get("state")
        if state != "success":
            return SyncDecision("blocked", "previous_publication_not_confirmed")
        if latest_attempt.get("digest") == desired_digest:
            return SyncDecision("noop", "catalog_already_published")
    else:
        return SyncDecision("blocked", "initial_publication_requires_confirmation")
    if not settled:
        return SyncDecision("wait", "catalog_changes_settling")
    return SyncDecision("publish", "catalog_changed")
