"""Consume committed product price changes on the Béchéfaa sandbox."""
import os
import threading
from copy import deepcopy

from .deliveroo_menu_builder_phase6 import _cents, _marked_price, _markup_percentage, _safe_id
from .deliveroo_menu_upload_phase6 import _api_json, _oauth_token, _read_published_menu

API = "https://api-sandbox.developers.deliveroo.com"
AUTH = "https://auth-sandbox.developers.deliveroo.com"
MENU = "/brands/bceaa87a-74db-434e-b548-6da7e7de67a6/menus/bechefaa-menu-01"


def enabled():
    return (os.getenv("CC_APP_ID") == "app_fad0809f-954d-47e7-983d-afb7c3867cd0"
            and os.getenv("BECHEFAA_DELIVEROO_API_URL", API).rstrip("/") == API
            and os.getenv("BECHEFAA_DELIVEROO_AUTH_URL", AUTH).rstrip("/") == AUTH)


def price_batch(menu, rows, markup):
    candidate = deepcopy(menu)
    items = {item["id"]: item for item in candidate["items"]}
    if len(items) != len(candidate["items"]):
        raise ValueError("Identifiants Deliveroo dupliqués")
    states = {}
    for row in rows:
        key = row["product_id"]
        item = items.get(_safe_id("item", key))
        if not item or item.get("plu") != key[:50]:
            states[key] = "missing_remote"
            continue
        info = item["price_info"]
        if info.get("overrides") or type(info.get("price")) is not int:
            states[key] = "price_conflict"
            continue
        target = _cents(_marked_price(row["desired_price"], markup))
        if info["price"] == target:
            states[key] = "confirmed"
        else:
            info["price"] = target
            states[key] = "pending"
    return candidate, states


def synchronize(db):
    with db() as conn:
        if not conn.execute("SELECT pg_try_advisory_xact_lock(72630101) AS locked").fetchone()["locked"]:
            return
        if not conn.execute("SELECT to_regclass('deliveroo_price_sync_queue') AS q").fetchone()["q"]:
            return
        rows = conn.execute("""SELECT product_id,revision,state,desired_price,
            updated_at > now()-interval '5 minutes' AS recent
            FROM deliveroo_price_sync_queue WHERE state <> 'confirmed'
            AND (state NOT IN ('missing_remote','price_conflict','failed')
                 OR updated_at < now()-interval '10 minutes')""").fetchall()
        if not rows:
            return
        # A committed timestamp also throttles concurrent web processes after lock release.
        conn.execute("""CREATE TABLE IF NOT EXISTS deliveroo_price_sync_clock
            (id integer PRIMARY KEY, checked_at timestamptz NOT NULL)""")
        claimed = conn.execute("""INSERT INTO deliveroo_price_sync_clock VALUES (1,now())
            ON CONFLICT(id) DO UPDATE SET checked_at=now()
            WHERE deliveroo_price_sync_clock.checked_at < now()-interval '62 seconds'
            RETURNING id""").fetchone()
        if not claimed:
            return
        token = _oauth_token()
        status, metadata = _api_json(API+"/menu/v3"+MENU, token)
        if status != 200:
            return
        document = _read_published_menu(metadata)
        menu = document.get("menu", document)
        candidate, states = price_batch(menu, rows, _markup_percentage(conn))
        waiting = any(row["state"] in ("submitted","uncertain") and row["recent"]
                      and states[row["product_id"]] == "pending" for row in rows)
        if "pending" in states.values() and not waiting:
            try:
                status, _ = _api_json(API+"/menu/v1"+MENU, token, method="PUT",
                                      payload={"site_ids":["101"], "menu":candidate})
                result = "submitted" if 200 <= status < 300 else "failed"
            except OSError:
                result = "uncertain"
            states = {key: result if state == "pending" else state for key,state in states.items()}
        for row in rows:
            state = states[row["product_id"]]
            if waiting and state == "pending":
                continue
            conn.execute("""UPDATE deliveroo_price_sync_queue SET state=%s,updated_at=now()
                 WHERE product_id=%s AND revision=%s""", (state,row["product_id"],row["revision"]))


def register_price_worker(app, db):
    guard = threading.Lock()
    worker = None
    wake = threading.Event()

    def run():
        while True:
            wake.clear()
            try:
                synchronize(db)
            except Exception:
                app.logger.warning("Synchronisation des prix Deliveroo reportée")
            wake.wait(65)

    @app.before_request
    def start_worker():
        nonlocal worker
        if enabled():
            with guard:
                if worker is None or not worker.is_alive():
                    worker = threading.Thread(target=run, daemon=True, name="deliveroo-price-sync")
                    worker.start()
    return wake
