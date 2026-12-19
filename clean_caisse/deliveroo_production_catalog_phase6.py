"""Read-only PLU contract derived from the actual menu exporter, never test fixtures."""
import hashlib
import json


def normalized_name(value):
    return ' '.join(str(value or '').split()).casefold()


def build_plu_map(catalog):
    from .deliveroo_menu_builder_phase6 import _group_values, _choice
    if not isinstance(catalog,dict): raise ValueError('Production catalogue missing')
    mapping={}
    def add(plu,name,parent=None):
        value={'name':normalized_name(name),'parent':parent}
        if plu in mapping and mapping[plu]!=value: raise ValueError('Ambiguous production PLU')
        mapping[plu]=value
    for product in catalog.get('products') or []:
        if not isinstance(product,dict): continue
        if any(product.get(key,True) is False for key in ('active','marketplace_visible','deliveroo_visible')): continue
        product_id=str(product.get('id') or '').strip();name=str(product.get('name') or '').strip()
        if not product_id or not name: continue
        add(product_id[:50],name)
        for group_index,group in enumerate(product.get('options') or []):
            for choice_index,raw in enumerate(_group_values(group)):
                choice=_choice(raw,choice_index)
                if not choice['name']: continue
                plu=f'opt:{product_id}:{group_index}:{choice_index}'
                if len(plu)>50: plu='opt_'+hashlib.sha1(plu.encode()).hexdigest()[:32]
                add(plu,choice['name'],product_id[:50])
    if not mapping: raise ValueError('Production catalogue has no usable PLUs')
    return mapping


def load_plu_map(db):
    with db() as conn:
        row=conn.execute('SELECT data_json FROM catalog_admin_v2 WHERE id=1').fetchone()
    data=row['data_json'] if row else None
    if isinstance(data,str): data=json.loads(data)
    return build_plu_map(data)


def matches_reordered_option(plu, expected, parent, received_name, mapping):
    """Recognize a position change within the same product and option group."""
    if parent is None or expected['parent'] != parent or not received_name:
        return False
    group, separator, position = plu.rpartition(':')
    if not separator or not position.isdecimal() or not group.startswith(f'opt:{parent}:'):
        return False
    prefix = group + ':'
    candidates = (
        entry for key, entry in mapping.items()
        if key.startswith(prefix) and key[len(prefix):].isdecimal()
        and entry['parent'] == parent and entry['name'] == received_name
    )
    return sum(1 for _ in candidates) == 1


def check_order_plus(order,mapping,*,allow_reordering=True):
    """Return (API fail reason, invalid field paths), or (None, [])."""
    errors=[];unknown=False
    # Real products may be nested as constituents of the two exported bundles.
    # Their own modifiers still belong to that constituent's original PLU.
    drinks={'68','70','71','72','73','74','75','76'}
    bundle_children={'2':{'42','63'} | drinks, '4':{'8','63'} | drinks}
    def walk(items,path,parent=None):
        nonlocal unknown
        for index,item in enumerate(items or []):
            current=f'{path}[{index}]'
            if not isinstance(item,dict): unknown=True;errors.append(current);continue
            plu=str(item.get('pos_item_id') or '').strip();expected=mapping.get(plu)
            received_name = normalized_name(item.get('name') or item.get('operational_name'))
            if not expected: unknown=True;errors.append(current)
            elif ((expected['parent']!=parent and not
                   (expected['parent'] is None and plu in bundle_children.get(parent,set())))
                  or (expected['name'] != received_name and not
                      (allow_reordering and matches_reordered_option(plu, expected, parent, received_name, mapping)))):
                errors.append(current)
            next_parent=plu if expected and expected['parent'] is None else parent
            walk(item.get('modifiers'),current+'.modifiers',next_parent)
    walk(order.get('items'),'items')
    return ('pos_item_id_not_found' if unknown else 'pos_item_id_mismatched',errors) if errors else (None,[])


def normalized_modifiers(items):
    result=[]
    for item in items or []:
        if not isinstance(item,dict): raise ValueError('Invalid modifier')
        name=str(item.get('name') or item.get('operational_name') or '').strip()
        qty=item.get('quantity',1)
        if not name or not isinstance(qty,int) or isinstance(qty,bool) or qty<=0:
            raise ValueError('Invalid modifier name or quantity')
        result.append({'name':(str(qty)+'× ' if qty>1 else '')+name,'source_name':name,
                       'quantity':qty,'plu':str(item.get('pos_item_id') or '')})
        result.extend(normalized_modifiers(item.get('modifiers')))
    return result



def build_published_plu_map(document):
    """Use only the option tree actually published, including the parent product."""
    menu = document.get('menu', document)
    items = {row['id']: row for row in menu['items']}
    groups = {row['id']: row for row in menu.get('modifiers', [])}
    mapping = {}

    def add(plu, label, parent=None):
        value = {'name': normalized_name(label), 'parent': parent}
        if not plu or not value['name'] or (plu in mapping and mapping[plu] != value):
            raise ValueError('Référence publiée manquante ou ambiguë.')
        mapping[plu] = value

    def item_name(row):
        labels = row.get('name') or {}
        return labels.get('fr') or row.get('operational_name') or next(iter(labels.values()), '')

    for row in items.values():
        plu = str(row.get('plu') or '')
        if not plu or plu.startswith(('opt:', 'opt_')):
            continue
        add(plu, item_name(row))
        for group_id in row.get('modifier_ids') or []:
            group = groups[group_id]
            for item_id in group['item_ids']:
                choice = items[item_id]
                choice_plu = str(choice.get('plu') or '')
                if not choice_plu:
                    raise ValueError('Option publiée sans référence.')
                if choice_plu.startswith(('opt:', 'opt_')):
                    add(choice_plu, item_name(choice), plu)
    if not mapping:
        raise ValueError('Aucune référence publiée.')
    return mapping


def remember_published_plu_map(conn, document):
    mapping = build_published_plu_map(document)
    raw = json.dumps(mapping, sort_keys=True, ensure_ascii=False)
    ref = hashlib.sha256(raw.encode()).hexdigest()
    with conn.transaction():
        conn.execute("""CREATE TABLE IF NOT EXISTS deliveroo_published_plu_maps (
            digest TEXT PRIMARY KEY, mapping JSONB NOT NULL, verified_at TIMESTAMPTZ NOT NULL
        )""")
        conn.execute("""
            INSERT INTO deliveroo_published_plu_maps(digest,mapping,verified_at)
            VALUES(%s,%s::jsonb,NOW())
            ON CONFLICT(digest) DO UPDATE SET verified_at=EXCLUDED.verified_at
        """, (ref, raw))
        conn.execute("""
            DELETE FROM deliveroo_published_plu_maps WHERE verified_at < NOW() - INTERVAL '2 days'
              AND digest <> %s
        """, (ref,))


def check_production_order_plus(order, db):
    with db() as conn:
        exists = conn.execute("SELECT to_regclass('deliveroo_published_plu_maps') AS present").fetchone()
        rows = conn.execute("""
            SELECT mapping FROM deliveroo_published_plu_maps
            WHERE verified_at >= NOW() - INTERVAL '2 days'
               OR digest = (SELECT digest FROM deliveroo_published_plu_maps ORDER BY verified_at DESC LIMIT 1)
            ORDER BY verified_at DESC LIMIT 10
        """).fetchall() if exists and exists['present'] else []
    # Validate a complete order against a single coherent version. Never
    # substitute another sauce when an ID was reused during a catalogue edit.
    if not rows:
        return check_order_plus(order, load_plu_map(db))
    latest_error = None
    for row in rows:
        mapping = row['mapping']
        if isinstance(mapping, str):
            mapping = json.loads(mapping)
        reason, paths = check_order_plus(order, mapping, allow_reordering=False)
        if not paths:
            return None, []
        if latest_error is None:
            latest_error = reason, paths
    return latest_error
