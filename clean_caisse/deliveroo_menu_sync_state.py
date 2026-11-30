"""Read-only publication history adapter for the Deliveroo sync planner.

Never creates tables, modifies orders, or contacts Deliveroo.
A future executor must acquire the shared brand advisory lock before
re-reading this state and claiming a publication.
"""
from .deliveroo_menu_sync_plan import SyncDecision, decide_menu_sync


def read_publication_state(conn, target, desired_digest, *, enabled=False, settled=True):
    if not enabled:
        return SyncDecision("disabled", "automatic_publication_not_enabled")
    if not isinstance(desired_digest, str) or not desired_digest.strip():
        return SyncDecision("blocked", "missing_catalog_digest")
    brand, site, menu = (target.get(k) for k in ("brand_id", "site_id", "menu_id"))
    if not all(isinstance(v, str) and v.strip() for v in (brand, site, menu)):
        return SyncDecision("blocked", "invalid_publication_target")
    exists = conn.execute(
        "SELECT to_regclass('deliveroo_production_menu_attempts') AS name"
    ).fetchone()
    if not exists or not exists["name"]:
        return SyncDecision("blocked", "initial_publication_requires_confirmation")
    active = conn.execute(
        """SELECT digest,state,job_id,site_id,menu_id
           FROM deliveroo_production_menu_attempts
           WHERE brand_id=%s AND state IN ('started','submitted','uncertain')""",
        (brand,),
    ).fetchall()
    if any(row["site_id"] != site or row["menu_id"] != menu for row in active):
        return SyncDecision("blocked", "other_target_publication_unresolved")
    latest = conn.execute(
        """SELECT digest,state,job_id FROM deliveroo_production_menu_attempts
           WHERE brand_id=%s AND site_id=%s AND menu_id=%s
           ORDER BY created_at DESC,digest DESC LIMIT 1""",
        (brand, site, menu),
    ).fetchone()
    decision = decide_menu_sync(desired_digest, latest, enabled=True,
                                settled=settled, unresolved_attempts=active)
    if decision.action == "publish":
        # The existing schema uses digest as its primary key. Reverting to
        # an older digest cannot safely reuse a historical publication claim.
        prior = conn.execute(
            "SELECT digest FROM deliveroo_production_menu_attempts WHERE digest=%s",
            (desired_digest,),
        ).fetchone()
        if prior:
            return SyncDecision("blocked", "historical_digest_requires_reconciliation")
    return decision
