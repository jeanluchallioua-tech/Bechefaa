"""Nightly menu sync. All uploads share the interactive publisher's lock."""
import hashlib
import json
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

from .deliveroo_production_catalog_phase6 import remember_published_plu_map


def _applicable_time(now):
    return now.astimezone(ZoneInfo('Europe/Paris'))


def _job_state(value):
    return {'success': 'success', 'failed': 'failed', 'failure': 'failed'}.get(value)


def _night_key(dest, date):
    value = '|'.join([dest['brand_id'], dest['site_id'], dest['menu_id'], date.isoformat()])
    return 'nightly:' + hashlib.sha256(value.encode()).hexdigest()


def _same_menu(prepared, published):
    """Compare fields sent by our exporter, ignoring provider-generated metadata."""
    from .deliveroo_production_menu_phase6 import menu_option_changes, menu_price_changes, MenuComparisonError
    left = prepared['menu']
    right = published.get('menu', published)
    if not isinstance(right, dict):
        raise MenuComparisonError('Menu Deliveroo illisible.')
    if menu_option_changes(left, right) != ([], []) or menu_price_changes(left, right)[1]:
        return False

    def label(value):
        return {k: v for k, v in (value or {}).items() if v}

    def projection(menu):
        categories = [(c['id'], label(c.get('name')), list(c.get('item_ids') or []))
                      for c in menu['categories']]
        products = {
            i['id']: (i.get('type'), i.get('plu'), label(i.get('name')), label(i.get('description')),
                      (i.get('image') or {}).get('url') or '')
            for i in menu['items'] if i.get('type') in ('ITEM', 'BUNDLE')
        }
        return categories, products
    return projection(left) == projection(right)


def sync_deliveroo_menu(db, client, dest, prepare, now=None):
    """Only starts a new upload during 01:00–01:59 Paris; never repeats one that night."""
    from .deliveroo_production_menu_phase6 import API_HOST, ensure_table, fetch_live_menu
    local = _applicable_time(now or datetime.now(ZoneInfo('UTC')))
    if local.hour != 1:
        return 'outside_window'

    key = _night_key(dest, local.date())
    target = (dest['brand_id'], dest['site_id'], dest['menu_id'])
    lock = 'deliveroo-production-menu:' + dest['brand_id']

    with db() as conn:
        acquired = conn.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS acquired', (lock,)).fetchone()['acquired']
        conn.commit()
        if not acquired:
            return 'busy'
        try:
            with conn.transaction():
                ensure_table(conn)
                active = conn.execute("""
                    SELECT digest, state, job_id, site_id, menu_id
                    FROM deliveroo_production_menu_attempts
                    WHERE brand_id=%s AND state IN ('started','submitted','uncertain')
                    ORDER BY created_at LIMIT 1
                """, (dest['brand_id'],)).fetchone()

            if active:
                if ((active['site_id'], active['menu_id']) != target[1:]
                        or active['state'] != 'submitted' or not active['job_id']):
                    return 'previous_publication_unresolved'
                brand, job = (urllib.parse.quote(value, safe='') for value in (target[0], active['job_id']))
                data = client.send(f'{API_HOST}/menu/v3/brands/{brand}/jobs/{job}', 'GET',
                                   token=client.token(), stage='job_status')
                state = _job_state(data.get('status'))
                if state is None:
                    return 'pending'
                with conn.transaction():
                    conn.execute("""
                        UPDATE deliveroo_production_menu_attempts SET state=%s
                        WHERE digest=%s AND state='submitted'
                    """, (state, active['digest']))
                if state == 'failed':
                    return 'publication_failed'
                # Record the published version before doing anything else. If it
                # is not yet visible, the next scheduled check re-reads it.
                live = fetch_live_menu(client, dest)
                remember_published_plu_map(conn, live)
                return 'publication_confirmed'

            live = fetch_live_menu(client, dest)
            remember_published_plu_map(conn, live)

            with conn.transaction():
                prior = conn.execute("""
                    SELECT state FROM deliveroo_production_menu_attempts WHERE digest=%s
                """, (key,)).fetchone()
            if prior:
                return prior['state']

            planned = prepare()
            if _same_menu(planned['document'], live):
                with conn.transaction():
                    conn.execute("""
                        INSERT INTO deliveroo_production_menu_attempts(digest,brand_id,site_id,menu_id,state,stage)
                        VALUES(%s,%s,%s,%s,'unchanged','compared')
                    """, (key, *target))
                return 'unchanged'

            with conn.transaction():
                conn.execute("""
                    INSERT INTO deliveroo_production_menu_attempts(digest,brand_id,site_id,menu_id,state,stage)
                    VALUES(%s,%s,%s,%s,'started','oauth')
                """, (key, *target))

            def progress(stage):
                with conn.transaction():
                    conn.execute('UPDATE deliveroo_production_menu_attempts SET stage=%s WHERE digest=%s',
                                 (stage, key))

            try:
                job = client.publish(planned, progress)
                with conn.transaction():
                    conn.execute("""
                        UPDATE deliveroo_production_menu_attempts
                        SET state='submitted',stage='job_created',job_id=%s WHERE digest=%s
                    """, (job, key))
                return 'submitted'
            except Exception as exc:
                with conn.transaction():
                    conn.execute("""
                        UPDATE deliveroo_production_menu_attempts
                        SET state='uncertain',stage=COALESCE(%s,stage),http_status=%s
                        WHERE digest=%s
                    """, (getattr(exc, 'stage', None), getattr(exc, 'status', None), key))
                return 'publication_uncertain'
        finally:
            conn.execute('SELECT pg_advisory_unlock(hashtext(%s))', (lock,))
            conn.commit()
