"""Explicit production menu publication; independent of order-routing activation."""
import copy
import hashlib
import json
import os
import re
from decimal import Decimal, ROUND_HALF_UP
import urllib.error
import urllib.parse
import urllib.request
from flask import Response, jsonify, request, session
from .deliveroo_menu_builder_phase6 import build_deliveroo_menu_preview
from .deliveroo_production_phase6 import API_HOST, AUTH_HOST, PRODUCTION_APP, NoRedirect

MENU_ID = 'bechefaa-menu-01'
REVISION = 'production-menu-v10-kids-options-20261102'
INTEGRATOR_USER_AGENT = 'BECHEFAA-POS/1.0 (+https://caisse.bechefaa.fr)'
LEGACY_WRITES = {'/api/deliveroo/menu-upload-phase6'}


def target():
    brand = os.environ.get('BECHEFAA_DELIVEROO_PRODUCTION_BRAND_ID', '').strip()
    site = os.environ.get('BECHEFAA_DELIVEROO_PRODUCTION_SITE_ID', '').strip()
    if (os.environ.get('CC_APP_ID') != PRODUCTION_APP
        or os.environ.get('BECHEFAA_DELIVEROO_API_URL', '').rstrip('/') != API_HOST
        or os.environ.get('BECHEFAA_DELIVEROO_AUTH_URL', '').rstrip('/') != AUTH_HOST
        or not brand or brand == 'bceaa87a-74db-434e-b548-6da7e7de67a6'
        or not site or site == '101'
        or not os.environ.get('BECHEFAA_DELIVEROO_CLIENT_ID', '').strip()
        or not os.environ.get('BECHEFAA_DELIVEROO_CLIENT_SECRET', '').strip()):
        raise ValueError('Configuration production incomplète ou cible sandbox.')
    return {'brand_id': brand, 'site_id': site, 'menu_id': MENU_ID}


def production_formulas(menu, markup):
    """Confirmed production recipes; leave certified sandbox builder unchanged."""
    # The shared certification builder invents diet labels rather than reading
    # verified product data. Do not publish those assertions in production.
    for item in menu.get('items', []):
        if 'diets' in item:
            item['diets'] = []
    items = {item['id']: item for item in menu.get('items', [])}
    modifiers = {row['id']: row for row in menu.get('modifiers', [])}
    falafel = items.get('item_2')
    if falafel and falafel.get('type') == 'BUNDLE':
        if falafel.get('price_info', {}).get('price') != 1800:
            raise ValueError('La Formule Falafel Deliveroo doit rester à 18 €.')
        # Remove the certification-only premium Coca. All bundle drinks included.
        for item_id in modifiers['bundle_2_drink']['item_ids']:
            for override in items[item_id]['price_info'].get('overrides', []):
                if override.get('id') == 'item_2' and override.get('type') == 'ITEM':
                    override['price'] = 0
    child_bundle = items.get('item_4')
    if not child_bundle or child_bundle.get('type') != 'BUNDLE':
        return
    tender = copy.deepcopy(items['item_8'])
    original_groups = [modifiers[key] for key in tender.get('modifier_ids', [])]
    type_group = next((group for group in original_groups
                       if any(items[key].get('name', {}).get('fr', '').casefold().startswith('classic')
                              for key in group['item_ids'])), None)
    if type_group is None:
        raise ValueError('Choix Classique/Crispy introuvable pour la Formule Enfant.')
    selected = [key for key in type_group['item_ids']
                if items[key].get('name', {}).get('fr', '').casefold().startswith(('classic', 'crispy'))]
    if len(selected) != 2:
        raise ValueError('La Formule Enfant exige uniquement Classique ou Crispy.')
    # Context-specific copy: do not remove quantity/Cheesy options on standalone tenders.
    tender_id, group_id = 'prod_kids_tender', 'prod_kids_tender_type'
    if tender_id in items or group_id in modifiers:
        raise ValueError('Identifiants de formule déjà utilisés.')
    tender['id'] = tender_id
    # A normal composed ITEM can offer this context-only CHOICE. The active
    # production bundle validator rejects CHOICE children under BUNDLE.
    tender['type'] = 'CHOICE'
    tender['modifier_ids'] = [group_id]
    tender['price_info']['overrides'] = [{'type': 'ITEM', 'id': 'item_4', 'price': 0}]
    group = copy.deepcopy(type_group)
    group.update(id=group_id, item_ids=selected, min_selection=1, max_selection=1)
    menu['items'].append(tender)
    menu['modifiers'].append(group)
    modifiers['bundle_4_main']['item_ids'] = [tender_id]
    child_bundle['type']='ITEM'
    child_bundle.pop('party_size',None)
    for modifier_id in child_bundle['modifier_ids']:
        if modifier_id not in ('bundle_4_main','bundle_4_side','bundle_4_drink'):
            raise ValueError('Option inattendue dans la Formule Enfant.')
        modifiers[modifier_id]['type']=('product-variation' if modifier_id=='bundle_4_main'
                                        else 'up-sell-existing-items')
    # The kids menu keeps its drinks even if the Falafel bundle is hidden.
    drinks = [key for key in ('item_68', 'item_70', 'item_71', 'item_72',
                              'item_73', 'item_74', 'item_75', 'item_76') if key in items]
    if 'item_76' not in drinks:
        raise ValueError('Capri-Sun absent du choix de boissons.')
    premium = int((Decimal('1.50') * (1 + Decimal(str(markup)) / 100) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    modifiers['bundle_4_drink']['item_ids'] = list(drinks)
    for item_id in drinks:
        price_info = items[item_id]['price_info']
        overrides = [row for row in price_info.get('overrides', [])
                     if not (row.get('id') == 'item_4' and row.get('type') == 'ITEM')]
        overrides.append({'type': 'ITEM', 'id': 'item_4', 'price': 0 if item_id == 'item_76' else premium})
        price_info['overrides'] = overrides


def validate_category_assignments(menu):
    categorized={key for row in menu.get('categories',[]) for key in row.get('item_ids',[])}
    for item in menu.get('items',[]):
        kind=item.get('type','ITEM')
        if kind in ('ITEM','BUNDLE') and item['id'] not in categorized:
            raise ValueError('Article sans catégorie : '+item['id'])
        if kind=='CHOICE' and item['id'] in categorized:
            raise ValueError('Un choix de formule/option ne doit pas figurer dans une catégorie : '+item['id'])


def validate_bundle_structure(menu):
    items={x['id']:x for x in menu['items']}
    modifiers={x['id']:x for x in menu['modifiers']}
    for item in menu['items']:
        if item.get('type')!='BUNDLE':continue
        for key in item.get('modifier_ids',[]):
            group=modifiers[key]
            if group.get('type')!='bundle-item':
                raise ValueError('Groupe bundle invalide : '+key)
            for child_id in group.get('item_ids',[]):
                if items[child_id].get('type','ITEM')!='ITEM':
                    raise ValueError('Un bundle exige un article ITEM : '+child_id)


def make_preview(preview, destination):
    if not preview.get('ok') or preview.get('warnings') or preview.get('summary', {}).get('warnings'):
        raise ValueError('Corrigez les avertissements avant publication.')
    menu = copy.deepcopy(preview['payload']['menu'])
    production_formulas(menu, preview.get('markup_percentage', 20))
    items, categories, modifiers = menu.get('items', []), menu.get('categories', []), menu.get('modifiers', [])
    if not items or not categories or menu.get('currency_code') != 'EUR':
        raise ValueError('Menu vide ou devise inattendue.')
    def index(rows):
        result = {str(x.get('id', '')): x for x in rows}
        if '' in result or len(result) != len(rows):
            raise ValueError('Identifiants absents ou dupliqués dans le menu.')
        return result
    item_map, modifier_map = index(items), index(modifiers)
    index(categories)
    for item in items:
        if not item.get('plu') or not item.get('name') or any(x not in modifier_map for x in item.get('modifier_ids', [])):
            raise ValueError('PLU, nom ou références des options invalides.')
        price = item.get('price_info', {}).get('price')
        if type(price) is not int or price < 0:
            raise ValueError('Prix invalide dans le menu.')
    for row in categories + modifiers:
        if any(x not in item_map for x in row.get('item_ids', [])):
            raise ValueError('Référence article inconnue.')
    validate_category_assignments(menu)
    validate_bundle_structure(menu)
    document = {'menu': menu, 'site_ids': [destination['site_id']], 'pos_name': 'BECHEFAA'}
    content = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    digest = hashlib.sha256(json.dumps(destination, sort_keys=True).encode() + b'\n' + content).hexdigest()
    summary = {**preview['summary'], 'main_items': sum(x.get('type') == 'ITEM' for x in items),
               'choice_items': sum(x.get('type') == 'CHOICE' for x in items),
               'bundles': sum(x.get('type') == 'BUNDLE' for x in items), 'modifiers': len(modifiers),
               'required_modifiers': sum(x.get('min_selection', 0) > 0 for x in modifiers)}
    return {'ok': True, 'revision': REVISION, 'target': destination, 'digest': digest,
            'summary': summary, 'markup_percentage': preview.get('markup_percentage'),
            'bytes': len(content), 'upload_performed': False, 'calls_deliveroo': False,
            'document': document, 'confirmation': f"PUBLIER {destination['brand_id']} / {destination['site_id']}"}


class ProviderFailure(Exception):
    def __init__(self, stage, status=None, detail=None):
        self.stage, self.status, self.detail = stage, status, detail


def provider_error_summary(raw, token=None):
    """Bounded diagnostic fields only; omit raw bodies and reflected secrets."""
    try:data=json.loads(raw)
    except (ValueError,UnicodeError):return {'format':'non_json'}
    secrets=[token]+[os.environ.get(k) for k in ('BECHEFAA_DELIVEROO_CLIENT_ID','BECHEFAA_DELIVEROO_CLIENT_SECRET','BECHEFAA_DELIVEROO_WEBHOOK_SECRET')]
    def clean(value,depth=0):
        if depth>3:return None
        if isinstance(value,str):
            for secret in secrets:
                if secret:value=value.replace(secret,'[masqué]')
            value=re.sub(r'https?://[^\s"<>]+','[URL masquée]',value)
            value=re.sub(r'(?i)bearer\s+\S+','Bearer [masqué]',value)
            value=re.sub(r'[A-Za-z0-9_=-]{48,}','[valeur masquée]',value)
            return re.sub(r'[\x00-\x1f<>]',' ',value)[:240]
        if isinstance(value,list):return [clean(v,depth+1) for v in value[:8]]
        if isinstance(value,dict):return {k:clean(v,depth+1) for k,v in value.items() if k in ('code','error','error_code','message','detail','details','errors','field','loc','type')}
        return value if isinstance(value,(bool,int,float)) or value is None else None
    return {'format':'json','fields':clean(data)}


def job_result_summary(data,token):
    """Expose validation diagnostics, bounded and redacted, without raw menu data."""
    secrets=[token]+[os.environ.get(k) for k in ('BECHEFAA_DELIVEROO_CLIENT_ID','BECHEFAA_DELIVEROO_CLIENT_SECRET','BECHEFAA_DELIVEROO_WEBHOOK_SECRET')]
    remaining=5000
    truncated=False
    def clean(value,depth=0):
        nonlocal remaining,truncated
        remaining-=1
        if remaining<0 or depth>12:
            truncated=True;return '[tronqué]'
        if isinstance(value,str):
            for secret in secrets:
                if secret:value=value.replace(secret,'[masqué]')
            value=re.sub(r'https?://[^\s"<>]+','[URL masquée]',value)
            value=re.sub(r'(?i)bearer\s+\S+','Bearer [masqué]',value)
            value=re.sub(r'[A-Za-z0-9_=-]{48,}','[valeur masquée]',value)
            if len(value)>2000:truncated=True
            return re.sub(r'[\x00-\x1f<>]',' ',value)[:2000]
        if isinstance(value,list):
            if len(value)>100:truncated=True
            return [clean(v,depth+1) for v in value[:100]]
        if isinstance(value,dict):
            if len(value)>100:truncated=True
            result={}
            for k,v in list(value.items())[:100]:
                if re.search(r'(?i)token|secret|password|authorization|cookie|headers',k):result[k[:120]]='[masqué]'
                else:result[k[:120]]=clean(v,depth+1)
            return result
        return value
    result={k:clean(data[k]) for k in ('id','status','type','details','outcome','error','errors','validation','warnings','message') if k in data}
    return result,truncated


class MenuTransport:
    def __init__(self, opener=None):
        self.opener = opener or urllib.request.build_opener(NoRedirect())

    def send(self, url, method, data=None, token=None, stage='provider', json_response=True):
        headers = {'Accept': 'application/json', 'User-Agent': INTEGRATOR_USER_AGENT}
        if data is not None: headers['Content-Type'] = 'application/json'
        if token: headers['Authorization'] = 'Bearer ' + token
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=25) as response:
                raw = response.read()
                if not 200 <= response.status < 300: raise ProviderFailure(stage, response.status)
                return json.loads(raw) if json_response else None
        except urllib.error.HTTPError as exc:
            code = exc.code
            try:detail=provider_error_summary(exc.read(16384),token)
            finally:exc.close()
            raise ProviderFailure(stage, code, detail) from None

    def token(self):
        body = urllib.parse.urlencode({'client_id': os.environ['BECHEFAA_DELIVEROO_CLIENT_ID'],
                                      'client_secret': os.environ['BECHEFAA_DELIVEROO_CLIENT_SECRET'],
                                      'grant_type': 'client_credentials'}).encode()
        req = urllib.request.Request(AUTH_HOST + '/oauth2/token', data=body,
              headers={'Content-Type': 'application/x-www-form-urlencoded'}, method='POST')
        try:
            with self.opener.open(req, timeout=15) as response: data = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            code = exc.code; exc.close(); raise ProviderFailure('oauth', code) from None
        token = data.get('access_token')
        if not isinstance(token, str) or not token: raise ProviderFailure('oauth')
        return token

    def probe(self, path, token, identified_client=False):
        """Allowlisted read-only API probes. Never returns provider bodies/secrets."""
        if not (path.startswith('/site/v1/restaurant_locations/') or
                re.fullmatch(r'/menu/v1/brands/[^/]+/menus/[^/]+', path)):
            raise ValueError('Diagnostic path not permitted')
        request_headers={'Accept':'application/json','Authorization':'Bearer '+token}
        if identified_client:request_headers['User-Agent']=INTEGRATOR_USER_AGENT
        req=urllib.request.Request(API_HOST+path, headers=request_headers, method='GET')
        try:
            response=self.opener.open(req,timeout=15)
        except urllib.error.HTTPError as exc:
            response=exc
        try:
            status=getattr(response,'status',None) or response.code
            raw=response.read(2_000_000)
            headers=response.headers
            content_type=headers.get('Content-Type','').split(';')[0][:100]
            result={'method':'GET','path':path,'http_status':status,'content_type':content_type}
            result['request_profile']='identified_integrator' if identified_client else 'python_default'
            for header in ('X-Request-Id','X-Correlation-Id','CF-Ray','Server'):
                value=headers.get(header)
                if value and re.fullmatch(r'[A-Za-z0-9._:/ -]{1,160}',value):
                    result[header.lower()]=value
            try: data=json.loads(raw)
            except (ValueError,UnicodeError):data=None
            if isinstance(data,dict):
                result['response_format']='json'
                # Codes only; arbitrary error messages can contain reflected credentials.
                for key in ('code','error_code','error'):
                    value=data.get(key)
                    if isinstance(value,str) and re.fullmatch(r'[A-Z][A-Z0-9_.-]{0,79}|[a-z_]{1,60}',value):
                        result['provider_'+key]=value
                if path.startswith('/site/') and 200<=status<300:
                    brands=data.get('brand_id') or data.get('brand_ids') or []
                    if isinstance(brands,str):brands=[brands]
                    result['configured_brand_associated']=os.environ.get('BECHEFAA_DELIVEROO_PRODUCTION_BRAND_ID') in brands if isinstance(brands,list) else None
            else:
                result['response_format']='non_json'
                lower=raw[:100000].lower()
                result['response_class']='access_denied' if b'access denied' in lower else 'forbidden' if b'forbidden' in lower else 'other'
                # Return only fixed classifications, never arbitrary HTML/text.
                if headers.get('cf-mitigated','').lower()=='challenge' or b'cf-chl-' in lower or b'just a moment' in lower:
                    result['response_class']='cloudflare_challenge'
                elif b'sorry, you have been blocked' in lower:
                    result['response_class']='cloudflare_block_page'
                for code in ('1006','1007','1008','1010','1015','1020'):
                    if re.search(rb'(?:error\s*(?:code)?\s*:?\s*|error-code[^>]*>\s*)'+code.encode()+rb'\b',lower):
                        result['cloudflare_error_code']=code
                        break
            return result
        finally:
            response.close()

    @staticmethod
    def upload_url(data):
        if isinstance(data, dict):
            for value in data.values():
                found = MenuTransport.upload_url(value)
                if found: return found
        elif isinstance(data, list):
            for value in data:
                found = MenuTransport.upload_url(value)
                if found: return found
        elif isinstance(data, str):
            parsed = urllib.parse.urlsplit(data)
            if (parsed.scheme == 'https' and not parsed.username and not parsed.password
                and parsed.port in (None, 443) and not parsed.fragment
                and re.fullmatch(r'(?:[a-z0-9-]+\.)*s3(?:[.-][a-z0-9-]+)*\.amazonaws\.com', parsed.hostname or '')):
                return data
        return None

    def publish(self, prepared, progress):
        token = self.token()
        dest = prepared['target']
        brand = urllib.parse.quote(dest['brand_id'], safe='')
        menu = urllib.parse.quote(dest['menu_id'], safe='')
        progress('generate_s3')
        result = self.send(API_HOST + '/menu/v3/brands/' + brand + '/menus/' + menu,
                           'PUT', token=token, stage='generate_s3')
        url = self.upload_url(result)
        if not url: raise ProviderFailure('generate_s3')
        progress('s3_upload')
        content = json.dumps(prepared['document'], ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
        self.send(url, 'PUT', data=content, stage='s3_upload', json_response=False)
        progress('publish_job')
        return self.publish_job(dest,token)

    def publish_job(self,dest,token):
        brand=urllib.parse.quote(dest['brand_id'],safe='')
        result = self.send(API_HOST + '/menu/v3/brands/' + brand + '/jobs', 'POST',
               data=json.dumps({'action':'publish_menu_to_live','params':{'menu_id':dest['menu_id']}},separators=(',',':')).encode(), token=token, stage='publish_job')
        job = result.get('job_id') or result.get('id') if isinstance(result, dict) else None
        if not isinstance(job, str) or not job: raise ProviderFailure('publish_job')
        return job



def trial_schedule(before):
    days = {'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'}
    if not isinstance(before, dict) or set(before) != days:
        raise ValueError('Planning incomplet.')
    trial = copy.deepcopy(before)
    for day, key, old, new in (
        ('friday', 'local_end_time', '14:30', '13:30'),
        ('saturday', 'local_start_time', '19:30', '18:45'),
    ):
        periods = trial[day]
        if len(periods) != 1 or periods[0].get(key) != old:
            raise ValueError('Les horaires ont changé depuis le diagnostic.')
        periods[0][key] = new
    return trial


def run_hours_trial(conn, client, token, url):
    def read():
        return client.send(url, 'GET', token=token)['opening_hours']

    def write(hours):
        client.send(url, 'POST', data=json.dumps({'opening_hours': hours}).encode(),
                    token=token, json_response=False)

    conn.execute('CREATE TABLE IF NOT EXISTS deliveroo_hours_trial (id integer PRIMARY KEY, original jsonb NOT NULL)')
    row = conn.execute('SELECT original FROM deliveroo_hours_trial WHERE id=1').fetchone()
    before = row['original'] if row else read()
    trial = trial_schedule(before)
    confirmed = False
    refusal = None
    if not row:
        conn.execute('INSERT INTO deliveroo_hours_trial VALUES (1, %s::jsonb)', (json.dumps(before),))
        conn.commit()
        try:
            write(trial)
            confirmed = read() == trial
        except Exception as exc:
            refusal = getattr(exc, 'status', None)
    # A previous interrupted request enters here without issuing another trial.
    try:
        current = read()
    except Exception:
        current = None
    if current is None or current == trial:
        write(before)
        current = read()
    if current != before:
        return {'ok': False, 'message': 'Restauration non confirmée. Vérifiez le planning Deliveroo. La sauvegarde est conservée.'}
    conn.execute('DELETE FROM deliveroo_hours_trial WHERE id=1')
    conn.commit()
    if row:
        message = 'Planning initial vérifié après récupération.'
    elif confirmed:
        message = 'Modification confirmée. Planning initial restauré et relu.'
    else:
        message = 'Modification non confirmée. Planning initial relu et vérifié.'
    return {'ok': confirmed or bool(row), 'message': message, 'provider_http_status': refusal}

def read_stock_lists(data):
    if not isinstance(data, dict) or not {'unavailable_ids', 'hidden_ids'} <= data.keys():
        raise ValueError('Format de disponibilité inattendu.')
    values = tuple([] if data[key] is None else data[key]
                   for key in ('unavailable_ids', 'hidden_ids'))
    if not all(isinstance(value, list) for value in values):
        raise ValueError('Format de disponibilité inattendu.')
    return values


class MenuComparisonError(ValueError):
    pass


def menu_price_changes(local_document, live_document):
    """Compare base prices by Deliveroo item ID, excluding modifier choices."""
    def items(document):
        menu = document.get('menu', document) if isinstance(document, dict) else None
        rows = menu.get('items') if isinstance(menu, dict) else None
        if not isinstance(rows, list) or not rows:
            raise MenuComparisonError('Menu Deliveroo vide ou incomplet.')
        items_by_id = {}
        for item in rows:
            if item.get('type') not in ('ITEM', 'BUNDLE'):
                continue
            if item['id'] in items_by_id:
                raise MenuComparisonError('Référence produit en double.')
            items_by_id[item['id']] = item
        return menu.get('currency_code'), items_by_id

    def overrides(info):
        entries = info.get('overrides')
        if entries is None:
            return {}
        if not isinstance(entries, list):
            raise MenuComparisonError('Tarifs spécifiques du menu illisibles.')
        result = {}
        for entry in entries:
            key = (entry['type'], entry['id'])
            if key in result or type(entry.get('price')) is not int:
                raise MenuComparisonError('Tarif spécifique ambigu ou illisible.')
            result[key] = entry['price']
        return result

    currency, local = items(local_document)
    live_currency, live = items(live_document)
    if not currency or currency != live_currency or not local or not live:
        raise MenuComparisonError('Les deux menus ne sont pas comparables.')
    changes = []
    for item_id in sorted(local.keys() | live.keys()):
        planned = local.get(item_id)
        published = live.get(item_id)
        name = (planned or published).get('name') or {}
        left = (published or {}).get('price_info') or {}
        right = (planned or {}).get('price_info') or {}
        old, new = left.get('price'), right.get('price')
        label = name.get('fr') or next(iter(name.values()), item_id) if isinstance(name, dict) else str(name)
        if planned is not None and published is not None:
            live_overrides, planned_overrides = overrides(left), overrides(right)
            if live_overrides != planned_overrides:
                changes.append(dict(item_id=item_id, name=label, published_cents=None,
                                    planned_cents=None, status='override'))
        if published is None:
            status = 'added'
        elif planned is None:
            status = 'removed'
        elif type(old) is not int or type(new) is not int:
            status = 'unverified'
        elif old != new:
            status = 'changed'
        else:
            continue
        changes.append(dict(item_id=item_id, name=label, published_cents=old,
                            planned_cents=new, status=status))
    return currency, changes


def menu_option_changes(local_document, live_document):
    """Compare option trees attached to products, independently of photos and base prices."""
    def index(rows, label, empty=False):
        if not isinstance(rows, list) or (not rows and not empty):
            raise MenuComparisonError(f'{label} du menu illisibles.')
        result = {}
        for row in rows:
            key = row.get('id') if isinstance(row, dict) else None
            if not isinstance(key, str) or not key or key in result:
                raise MenuComparisonError(f'Identifiants {label} du menu ambigus.')
            result[key] = row
        return result

    def name(row):
        value = row.get('name')
        if isinstance(value, dict):
            value = value.get('fr') or next(iter(value.values()), '')
        return str(value or row.get('operational_name') or row['id'])

    def extract(document):
        menu = document.get('menu', document) if isinstance(document, dict) else None
        if not isinstance(menu, dict):
            raise MenuComparisonError('Document du menu illisible.')
        items = index(menu.get('items'), 'articles')
        modifiers = index(menu.get('modifiers', []), 'groupes', empty=True)
        owners, plus = {}, {}
        for key, item in items.items():
            parents = item.get('modifier_ids') or []
            if not isinstance(parents, list) or any(not isinstance(x, str) for x in parents):
                raise MenuComparisonError('Références des groupes illisibles.')
            if not parents and item.get('type') == 'CHOICE':
                continue
            groups = []
            for group_id in parents:
                group = modifiers.get(group_id)
                if group is None:
                    raise MenuComparisonError('Groupe d’options référencé mais absent.')
                choices = []
                ids = group.get('item_ids')
                if not isinstance(ids, list):
                    raise MenuComparisonError('Liste d’options illisible.')
                group_name = name(group)
                for option_id in ids:
                    option = items.get(option_id) if isinstance(option_id, str) else None
                    if option is None:
                        raise MenuComparisonError('Option référencée mais absente.')
                    plu = str(option.get('plu') or '')
                    pricing = option.get('price_info') or {}
                    price = pricing.get('price')
                    for override in pricing.get('overrides') or []:
                        if override.get('type') == 'ITEM' and override.get('id') == key:
                            price = override.get('price')
                    choice = {'name': name(option), 'plu': plu, 'price_cents': price}
                    choices.append(choice)
                    if plu:
                        plus.setdefault((key, plu), set()).add((group_name, choice['name']))
                groups.append({'name': group_name, 'minimum': group.get('min_selection', 0),
                               'maximum': group.get('max_selection', len(choices)),
                               'repeatable': bool(group.get('repeatable', False)),
                               'choices': choices})
            owners[key] = {'name': name(item), 'groups': groups}
        return owners, plus

    planned, planned_plus = extract(local_document)
    live, live_plus = extract(live_document)
    changed = []
    for key in sorted(planned.keys() | live.keys()):
        old, new = live.get(key), planned.get(key)
        if (old or {}).get('groups', []) == (new or {}).get('groups', []):
            continue
        changed.append({'product_id': key, 'name': (new or old)['name'],
                        'published': (old or {}).get('groups', []),
                        'planned': (new or {}).get('groups', [])})
    conflicts = []
    for key, plu in sorted(planned_plus.keys() & live_plus.keys()):
        old, new = live_plus[key, plu], planned_plus[key, plu]
        if {name for _, name in old} != {name for _, name in new}:
            conflicts.append({'product_id': key, 'product': (planned.get(key) or live[key])['name'],
                              'plu': plu, 'published': [list(x) for x in sorted(old)],
                              'planned': [list(x) for x in sorted(new)]})
    return changed, conflicts


def fetch_live_menu(client, dest):
    brand = urllib.parse.quote(dest['brand_id'], safe='')
    menu_id = urllib.parse.quote(dest['menu_id'], safe='')
    endpoint = API_HOST + f'/menu/v3/brands/{brand}/menus/{menu_id}'
    metadata = client.send(endpoint, 'GET', token=client.token(), stage='live_menu')
    url = metadata.get('s3_url')
    if not isinstance(url, str):
        raise MenuComparisonError('Deliveroo n’a pas fourni le lien du menu publié.')
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != 'https' or parsed.netloc not in {
                'partner-menu-uploads-dp-production.s3.eu-west-1.amazonaws.com',
                'partner-menu-uploads-production.s3.eu-west-1.amazonaws.com',
            }
            or not parsed.path.startswith('/LiveMenu/')
            or not parsed.path.endswith(f'/menus/{menu_id}/liveUpload.json')):
        host = parsed.hostname or ''
        host = host if re.fullmatch(r'[a-z0-9.-]{1,120}', host) else 'inconnu'
        parts = parsed.path.strip('/').split('/')
        allowed_labels = {'LiveMenu', 'Menu', 'menus', 'brands', 'liveUpload.json', 'menu.json', 'upload.json'}
        shape = '/'.join(part if part in allowed_labels else '{segment}' for part in parts[:10])
        raise MenuComparisonError(f'Adresse Deliveroo inattendue : {host} / {shape}.')
    limit = 16 * 1024 * 1024
    try:
        with urllib.request.build_opener(NoRedirect()).open(url, timeout=15) as response:
            payload = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise MenuComparisonError(f'Téléchargement du menu publié refusé (HTTP {exc.code}).') from None
    except (TimeoutError, urllib.error.URLError):
        raise MenuComparisonError('Téléchargement du menu publié indisponible.') from None
    if len(payload) > limit:
        raise MenuComparisonError('Le menu Deliveroo dépasse la taille de lecture autorisée.')
    try:
        return json.loads(payload)
    except ValueError:
        raise MenuComparisonError('Le document publié n’est pas un JSON lisible.') from None


def ensure_table(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS deliveroo_production_menu_attempts(
        digest TEXT PRIMARY KEY, brand_id TEXT NOT NULL, site_id TEXT NOT NULL,
        menu_id TEXT NOT NULL, state TEXT NOT NULL, stage TEXT NOT NULL,
        job_id TEXT, http_status INTEGER, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())''')
    conn.execute('ALTER TABLE deliveroo_production_menu_attempts ADD COLUMN IF NOT EXISTS error_detail JSONB')


def register_deliveroo_production_menu_phase6(app, db):
    if os.environ.get('CC_APP_ID') != PRODUCTION_APP: return
    transport = MenuTransport()
    app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT'] = transport

    def prepare(): return make_preview(build_deliveroo_menu_preview(db), target())

    @app.cli.command('sync-deliveroo-menu')
    def sync_deliveroo_menu_command():
        from .deliveroo_menu_nightly_phase6 import sync_deliveroo_menu
        try:
            dest = target()
            status = sync_deliveroo_menu(
                db, app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT'], dest,
                lambda: make_preview(build_deliveroo_menu_preview(db, read_only=True), dest),
            )
        except Exception as exc:
            status = 'read_or_validation_failed'
            print('Deliveroo menu 01h: ' + status + ' (' + type(exc).__name__ + ')')
            raise SystemExit(1) from None
        print('Deliveroo menu 01h: ' + status)


    @app.before_request
    def block_legacy_production_menu_tests():
        if request.method == 'POST' and (request.path in LEGACY_WRITES or request.path.startswith('/api/deliveroo/scenario')):
            return jsonify(ok=False, error='Outil de certification indisponible sur la caisse production.'), 409

    @app.get('/api/deliveroo/production-menu-preview')
    def production_menu_preview():
        try: return jsonify(prepare())
        except ValueError as exc: return jsonify(ok=False, error=str(exc), upload_performed=False), 409
        except Exception: return jsonify(ok=False, error='Aperçu production indisponible.', upload_performed=False), 503

    @app.get('/api/deliveroo/production-menu-prices')
    def production_menu_prices():
        if session.get('caisse_auth') is not True:
            return jsonify(ok=False, error='Session caisse requise.'), 403
        try:
            prepared = prepare()
            client = app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT']
            published = fetch_live_menu(client, prepared['target'])
            currency, changes = menu_price_changes(prepared['document'], published)
            result = jsonify(ok=True, currency=currency, changes=changes, read_only=True)
            result.headers['Cache-Control'] = 'no-store'
            return result
        except ProviderFailure as exc:
            return jsonify(ok=False, error='Lecture du menu publié refusée par Deliveroo.',
                           provider_http_status=exc.status), 502
        except MenuComparisonError as exc:
            return jsonify(ok=False, error=str(exc)), 502
        except Exception:
            return jsonify(ok=False, error='Comparaison indisponible. Le menu publié n’a pas pu être vérifié.'), 502

    @app.get('/api/deliveroo/production-menu-options')
    def production_menu_options():
        if session.get('caisse_auth') is not True:
            return jsonify(ok=False, error='Session caisse requise.'), 403
        try:
            dest = target()
            planned = make_preview(build_deliveroo_menu_preview(db, read_only=True), dest)
            client = app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT']
            published = fetch_live_menu(client, dest)
            changes, conflicts = menu_option_changes(planned['document'], published)
            limit = 100
            response = jsonify(ok=True, read_only=True, products_changed=len(changes),
                               plu_conflicts=len(conflicts), changes=changes[:limit],
                               conflicts=conflicts[:limit],
                               truncated=len(changes)>limit or len(conflicts)>limit)
            response.headers['Cache-Control'] = 'no-store'
            return response
        except ProviderFailure as exc:
            return jsonify(ok=False, error='Lecture du menu publié refusée par Deliveroo.',
                           provider_http_status=exc.status), 502
        except (MenuComparisonError, ValueError) as exc:
            return jsonify(ok=False, error=str(exc)), 502
        except Exception:
            return jsonify(ok=False, error='Comparaison des options indisponible.'), 502

    @app.get('/api/deliveroo/production-menu-access')
    def production_menu_access():
        try:
            dest=target()
            client=app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT']
            token=client.token()
            site_path='/site/v1/restaurant_locations/'+urllib.parse.quote(dest['site_id'],safe='')
            menu_path='/menu/v1/brands/'+urllib.parse.quote(dest['brand_id'],safe='')+'/menus/'+urllib.parse.quote(dest['menu_id'],safe='')
            probes=[]
            for path in (site_path,menu_path):
                try:
                    first=client.probe(path,token)
                    probes.append(first)
                    if first.get('http_status')==403 and first.get('content_type')=='text/html':
                        probes.append(client.probe(path,token,identified_client=True))
                except Exception: probes.append({'method':'GET','path':path,'error':'lecture_non_confirmee'})
            return jsonify(ok=True,revision=REVISION,target=dest,oauth_token_obtained=True,
                probes=probes,read_only=True,writes_database=False,
                s3_url_requested=False,upload_performed=False,order_routing_changed=False,
                note='Un menu absent peut répondre 404 avant son premier envoi. Un jeton valide ne prouve pas les droits sur la marque ni sur V3.')
        except ProviderFailure as exc:
            return jsonify(ok=False,stage=exc.stage,http_status=exc.status,upload_performed=False),502
        except Exception:
            return jsonify(ok=False,error='Diagnostic indisponible. Aucun envoi effectué.',upload_performed=False),503


    @app.post('/api/deliveroo/production-site-hours/trial')
    def production_hours_trial():
        from .security_pin_phase44 import COOKIE_NAME
        from flask import session
        if (request.headers.get('Origin') != 'https://caisse.bechefaa.fr'
                or not request.is_json or session.get('caisse_auth') is not True):
            return jsonify(ok=False, message='Session administrateur requise.'), 403
        try:
            dest = target()
            if (dest['brand_id'], dest['site_id']) != ('bechefaa-fr', 'bechefaa-fontenay-01'):
                return jsonify(ok=False, message='Établissement inattendu.'), 409
            with db() as conn:
                admin = conn.execute("""SELECT 1 FROM caisse_security_sessions s
                    JOIN caisse_security_users u ON u.user_key=s.user_key
                    WHERE s.token=%s AND s.user_key='ADMIN' AND u.pin_hash <> ''
                    AND s.expires_at > EXTRACT(EPOCH FROM NOW()) * 1000""",
                    (request.cookies.get(COOKIE_NAME, ''),)).fetchone()
                if not admin:
                    return jsonify(ok=False, message='Ouvrez une session Administrateur dans la zone sécurité.'), 403
                key = 'deliveroo-hours-trial:bechefaa-fontenay-01'
                if not conn.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS locked', (key,)).fetchone()['locked']:
                    return jsonify(ok=False, message='Un test est déjà en cours.'), 409
                try:
                    client = app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT']
                    url = API_HOST + '/site/v1/brands/bechefaa-fr/sites/bechefaa-fontenay-01/opening_hours'
                    result = run_hours_trial(conn, client, client.token(), url)
                    return jsonify(result)
                finally:
                    conn.rollback()
                    conn.execute('SELECT pg_advisory_unlock(hashtext(%s))', (key,))
        except Exception:
            return jsonify(ok=False, message='Test interrompu. Vérifiez les horaires. Toute sauvegarde en attente sera traitée avant un nouvel essai.'), 502

    @app.post('/api/deliveroo/production-item-availability')
    def production_item_availability():
        from flask import session
        from .deliveroo_menu_builder_phase6 import _safe_id
        from .security_pin_phase44 import COOKIE_NAME
        import time

        if (request.headers.get('Origin') != 'https://caisse.bechefaa.fr'
                or not request.is_json or session.get('caisse_auth') is not True):
            return jsonify(ok=False, message='Session administrateur requise.'), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(ok=False, message='Requête invalide.'), 400
        product_id, status = body.get('product_id'), body.get('status')
        if not isinstance(product_id, str) or not product_id or status not in ('available', 'unavailable'):
            return jsonify(ok=False, message='Produit ou état invalide.'), 400

        stage = 'configuration'
        try:
            dest = target()
            if (dest['brand_id'], dest['menu_id'], dest['site_id']) != (
                    'bechefaa-fr', 'bechefaa-menu-01', 'bechefaa-fontenay-01'):
                return jsonify(ok=False, message='Cible Deliveroo inattendue.'), 409
            url = API_HOST + '/menu/v1/brands/bechefaa-fr/menus/bechefaa-menu-01/item_unavailabilities/bechefaa-fontenay-01'
            with db() as conn, conn.transaction():
                admin = conn.execute("""SELECT 1 FROM caisse_security_sessions s
                    JOIN caisse_security_users u ON u.user_key=s.user_key
                    WHERE s.token=%s AND s.user_key='ADMIN' AND u.pin_hash <> ''
                    AND s.expires_at > EXTRACT(EPOCH FROM NOW()) * 1000""",
                    (request.cookies.get(COOKIE_NAME, ''),)).fetchone()
                if not admin:
                    return jsonify(ok=False, message='Ouvrez une session Administrateur dans la zone sécurité.'), 403
                key = 'deliveroo-item-availability-trial:bechefaa-fontenay-01'
                if not conn.execute('SELECT pg_try_advisory_xact_lock(hashtext(%s)) AS locked', (key,)).fetchone()['locked']:
                    return jsonify(ok=False, message='Une opération de disponibilité est déjà en cours.'), 409
                row = conn.execute("""SELECT product FROM catalog_admin_v2,
                    jsonb_array_elements(data_json::jsonb->'products') AS products(product)
                    WHERE id=1 AND product->>'id'=%s""", (product_id,)).fetchone()
                if not row or row['product'].get('deliveroo_visible') is False:
                    return jsonify(ok=False, message='Ce produit ne fait pas partie du catalogue Deliveroo.'), 404
                item = _safe_id('item', product_id)
                trial_table = conn.execute("SELECT to_regclass('deliveroo_item_availability_trial') AS name").fetchone()['name']
                if trial_table and conn.execute('SELECT 1 FROM deliveroo_item_availability_trial WHERE item_id=%s', (item,)).fetchone():
                    return jsonify(ok=False, message='Une remise en vente après essai est en attente.'), 409

                client = app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT']
                token = client.token()
                stage = 'lecture'
                before = client.send(url, 'GET', token=token)
                ids = read_stock_lists(before)
                if item in ids[1]:
                    return jsonify(ok=False, message='Le produit est masqué dans Deliveroo. Vérifiez sa visibilité dans le Hub.'), 409
                time.sleep(1.1)
                stage = 'mise_a_jour'
                payload = {'item_unavailabilities': [{'item_id': item, 'status': status}]}
                client.send(url, 'POST', data=json.dumps(payload).encode(),
                            token=token, json_response=False)
                time.sleep(1.1)
                stage = 'relecture'
                unavailable, hidden = read_stock_lists(client.send(url, 'GET', token=token))
                if item in hidden or (item in unavailable) != (status == 'unavailable'):
                    return jsonify(ok=False, stage=stage, message='Le changement n’a pas été confirmé par Deliveroo.'), 502
                message = 'Produit remis en vente sur Deliveroo.' if status == 'available' else 'Produit marqué indisponible sur Deliveroo.'
                return jsonify(ok=True, status=status, item_id=item, message=message)
        except Exception as exc:
            return jsonify(ok=False, stage=stage, provider_http_status=getattr(exc, 'status', None),
                           message='Disponibilité Deliveroo non confirmée.'), 502

    @app.post('/api/deliveroo/production-item-availability/trial')
    def production_item_availability_trial():
        from flask import session
        from .security_pin_phase44 import COOKIE_NAME
        import time

        if (request.headers.get('Origin') != 'https://caisse.bechefaa.fr'
                or not request.is_json or session.get('caisse_auth') is not True):
            return jsonify(ok=False, message='Session administrateur requise.'), 403
        class AvailabilityFormatError(ValueError):
            pass

        item = 'item_68'
        stage = 'configuration'
        try:
            dest = target()
            if (dest['brand_id'], dest['menu_id'], dest['site_id']) != (
                    'bechefaa-fr', 'bechefaa-menu-01', 'bechefaa-fontenay-01'):
                return jsonify(ok=False, message='Établissement ou menu inattendu.'), 409
            url = API_HOST + '/menu/v1/brands/bechefaa-fr/menus/bechefaa-menu-01/item_unavailabilities/bechefaa-fontenay-01'
            with db() as conn:
                admin = conn.execute("""SELECT 1 FROM caisse_security_sessions s
                    JOIN caisse_security_users u ON u.user_key=s.user_key
                    WHERE s.token=%s AND s.user_key='ADMIN' AND u.pin_hash <> ''
                    AND s.expires_at > EXTRACT(EPOCH FROM NOW()) * 1000""",
                    (request.cookies.get(COOKIE_NAME, ''),)).fetchone()
                if not admin:
                    return jsonify(ok=False, message='Ouvrez une session Administrateur dans la zone sécurité.'), 403
                key = 'deliveroo-item-availability-trial:bechefaa-fontenay-01'
                if not conn.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS locked', (key,)).fetchone()['locked']:
                    return jsonify(ok=False, message='Un essai est déjà en cours.'), 409
                try:
                    client = app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT']
                    token = client.token()

                    last_request = None

                    def pace():
                        nonlocal last_request
                        if last_request is not None:
                            time.sleep(max(0, 1.1 - (time.monotonic() - last_request)))
                        last_request = time.monotonic()

                    def read():
                        pace()
                        data = client.send(url, 'GET', token=token)
                        fields = data if isinstance(data, dict) else {}
                        unavailable, hidden = fields.get('unavailable_ids'), fields.get('hidden_ids')
                        # Deliveroo serializes an empty list as null on this endpoint.
                        if 'unavailable_ids' in fields and unavailable is None:
                            unavailable = []
                        if 'hidden_ids' in fields and hidden is None:
                            hidden = []
                        if not isinstance(unavailable, list) or not isinstance(hidden, list):
                            shape = ', '.join(
                                key + '=' + type(value).__name__ for key, value in list(data.items())[:12]
                                if re.fullmatch(r'[a-z_]{1,40}', key)
                            ) if isinstance(data, dict) else type(data).__name__
                            raise AvailabilityFormatError('Format Deliveroo inattendu (' + (shape or 'vide') + ').')
                        return 'hidden' if item in hidden else 'unavailable' if item in unavailable else 'available'

                    def write(status):
                        pace()
                        payload = {'item_unavailabilities': [{'item_id': item, 'status': status}]}
                        client.send(url, 'POST', data=json.dumps(payload).encode(),
                                    token=token, json_response=False)

                    conn.execute('CREATE TABLE IF NOT EXISTS deliveroo_item_availability_trial (item_id text PRIMARY KEY)')
                    pending = conn.execute('SELECT 1 FROM deliveroo_item_availability_trial WHERE item_id=%s', (item,)).fetchone()
                    stage = 'lecture_initiale'
                    before = read()
                    if before == 'hidden' or (not pending and before != 'available'):
                        return jsonify(ok=False, message='Evian est déjà indisponible ou masqué. Essai non lancé.'), 409

                    confirmed = False
                    provider_status = None
                    if not pending:
                        conn.execute('INSERT INTO deliveroo_item_availability_trial VALUES (%s)', (item,))
                        conn.commit()
                        stage = 'indisponibilite'
                        try:
                            write('unavailable')
                            confirmed = read() == 'unavailable'
                        except Exception as exc:
                            provider_status = getattr(exc, 'status', None)

                    stage = 'restauration'
                    if not pending or before != 'available':
                        write('available')
                    if read() != 'available':
                        return jsonify(ok=False, stage=stage, message='Remise en vente non confirmée. Vérifiez Evian dans Deliveroo.'), 502
                    conn.execute('DELETE FROM deliveroo_item_availability_trial WHERE item_id=%s', (item,))
                    conn.commit()
                    if pending:
                        message = 'Remise en vente après interruption confirmée par Deliveroo.'
                    elif confirmed:
                        message = 'Indisponibilité confirmée. Evian remis en vente et relu chez Deliveroo.'
                    else:
                        message = 'Indisponibilité non confirmée. Evian est disponible chez Deliveroo.'
                    return jsonify(ok=bool(pending) or confirmed, message=message, provider_http_status=provider_status)
                finally:
                    conn.rollback()
                    conn.execute('SELECT pg_advisory_unlock(hashtext(%s))', (key,))
        except AvailabilityFormatError as exc:
            return jsonify(ok=False, stage=stage, message=str(exc)), 502
        except Exception as exc:
            return jsonify(ok=False, stage=stage, provider_http_status=getattr(exc, 'status', None),
                           message='Essai interrompu à l’étape ' + stage + '. Consultez le statut d’Evian chez Deliveroo.'), 502

    @app.get('/api/deliveroo/production-site-hours')
    def production_site_hours():
        try:
            dest = target()
            client = app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT']
            token = client.token()
            base = API_HOST + '/site/v1/brands/' + urllib.parse.quote(dest['brand_id'], safe='') + '/sites'
            result = {'read_only': True, 'target': dest, 'site_access': None}
            for key, url in (
                ('permissions', base),
                ('hours', base + '/' + urllib.parse.quote(dest['site_id'], safe='') + '/opening_hours'),
            ):
                try:
                    data = client.send(url, 'GET', token=token, stage=key)
                    result[key + '_http_status'] = 200
                    if key == 'permissions':
                        sites = data.get('sites', [])
                        site = next((s for s in sites if s.get('location_id') == dest['site_id']), {})
                        access = site.get('api_access') or {}
                        result['site_access'] = access.get('site') if isinstance(access.get('site'), bool) else None
                    else:
                        hours = data.get('opening_hours')
                        if isinstance(hours, dict):
                            result['opening_hours'] = {
                                day: [{k: p[k] for k in ('local_start_time', 'local_end_time', 'start_time', 'end_time', 'start', 'end', 'opens_at', 'closes_at', 'open', 'close')
                                       if isinstance(p.get(k), str) and re.fullmatch(r'[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?', p[k])}
                                      for p in periods if isinstance(p, dict)]
                                for day, periods in hours.items()
                                if day in ('monday','tuesday','wednesday','thursday','friday','saturday','sunday')
                                and isinstance(periods, list)
                            }
                        if isinstance(hours, dict):
                            result['period_fields'] = sorted({k for periods in hours.values() if isinstance(periods, list) for p in periods if isinstance(p, dict) for k in p if re.fullmatch(r'[a-zA-Z_]{1,40}', k)})
                except ProviderFailure as exc:
                    result[key + '_http_status'] = exc.status
                except Exception:
                    result[key + '_error'] = 'lecture_non_confirmee'
            result['ok'] = 'opening_hours' in result and result['site_access'] is not None
            return jsonify(result)
        except Exception:
            return jsonify(ok=False, read_only=True, error='Diagnostic indisponible.'),503

    @app.post('/api/deliveroo/production-menu-publish')
    def production_menu_publish():
        if request.headers.get('Origin') != 'https://caisse.bechefaa.fr':
            return jsonify(ok=False, error='Publication uniquement depuis la caisse.'), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict): return jsonify(ok=False, error='Confirmation manquante.'), 400
        try: prepared = prepare()
        except Exception: return jsonify(ok=False, error='Aperçu ou configuration invalide.'), 409
        if body.get('digest') != prepared['digest'] or body.get('confirmation') != prepared['confirmation']:
            return jsonify(ok=False, error='Catalogue modifié ou confirmation incorrecte. Rechargez l’aperçu.'), 409
        dest, digest = prepared['target'], prepared['digest']
        # Session lock serializes the S3/job sequence for this brand. The durable
        # claim is committed before any external request and survives a crash.
        with db() as conn:
            locked = conn.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS acquired',
                                  ('deliveroo-production-menu:' + dest['brand_id'],)).fetchone()['acquired']
            conn.commit()
            if not locked: return jsonify(ok=False, error='Une publication est déjà en cours.'), 409
            try:
                with conn.transaction():
                    ensure_table(conn)
                    prior_rows = conn.execute("SELECT * FROM deliveroo_production_menu_attempts WHERE digest=%s OR (brand_id=%s AND state IN ('started','submitted','uncertain')) ORDER BY created_at DESC LIMIT 2", (digest, dest['brand_id'])).fetchall()
                    prior = prior_rows[0] if prior_rows else None
                    retry = (len(prior_rows)==1 and body.get('retry_denied_s3') is True
                        and prior['digest']==digest and prior['brand_id']==dest['brand_id']
                        and prior['site_id']==dest['site_id'] and prior['menu_id']==dest['menu_id']
                        and prior['state']=='uncertain' and prior['stage']=='generate_s3'
                        and prior['http_status']==403 and prior['job_id'] is None)
                    if prior and not retry:
                        return jsonify(ok=False, error='Tentative déjà enregistrée. Consultez son statut avant tout nouvel envoi.', attempt={k:prior[k] for k in ('digest','state','stage','job_id','http_status')}), 409
                    if retry:
                        # Preserve the refused pre-upload attempt; allow one explicitly
                        # confirmed recovery only. Never recover upload/job ambiguity.
                        conn.execute('''CREATE TABLE IF NOT EXISTS deliveroo_production_menu_recoveries(
                            digest TEXT PRIMARY KEY, previous_attempt JSONB NOT NULL,
                            recovered_at TIMESTAMPTZ NOT NULL DEFAULT NOW())''')
                        archived=conn.execute('''INSERT INTO deliveroo_production_menu_recoveries(digest,previous_attempt)
                            SELECT digest,to_jsonb(a) FROM deliveroo_production_menu_attempts a WHERE digest=%s
                            ON CONFLICT DO NOTHING RETURNING digest''',(digest,)).fetchone()
                        if not archived:
                            return jsonify(ok=False,error='Reprise unique déjà utilisée. Aucun nouvel envoi.'),409
                        conn.execute("UPDATE deliveroo_production_menu_attempts SET state='started',stage='oauth',http_status=NULL,error_detail=NULL,created_at=NOW() WHERE digest=%s",(digest,))
                    else:
                        conn.execute("INSERT INTO deliveroo_production_menu_attempts(digest,brand_id,site_id,menu_id,state,stage) VALUES(%s,%s,%s,%s,'started','oauth')", (digest,dest['brand_id'],dest['site_id'],dest['menu_id']))
                def progress(stage):
                    with conn.transaction(): conn.execute('UPDATE deliveroo_production_menu_attempts SET stage=%s WHERE digest=%s', (stage,digest))
                try:
                    job = app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT'].publish(prepared, progress)
                    with conn.transaction(): conn.execute("UPDATE deliveroo_production_menu_attempts SET state='submitted',stage='job_created',job_id=%s WHERE digest=%s", (job,digest))
                    return jsonify(ok=True, published=False, submitted=True, digest=digest, job_id=job, target=dest, next='Vérifier le statut du job et le menu dans le Hub. Les commandes ne sont pas activées.')
                except Exception as exc:
                    stage, status = getattr(exc,'stage',None), getattr(exc,'status',None)
                    detail=getattr(exc,'detail',None)
                    with conn.transaction(): conn.execute("UPDATE deliveroo_production_menu_attempts SET state='uncertain',stage=COALESCE(%s,stage),http_status=%s,error_detail=%s::jsonb WHERE digest=%s", (stage,status,json.dumps(detail),digest))
                    return jsonify(ok=False, error='Résultat non confirmé. Ne pas renvoyer le menu.', digest=digest, stage=stage, http_status=status,deliveroo_error=detail), 502
            finally:
                conn.execute('SELECT pg_advisory_unlock(hashtext(%s))', ('deliveroo-production-menu:' + dest['brand_id'],))
                conn.commit()

    @app.post('/api/deliveroo/production-menu-resume-job')
    def production_menu_resume_job():
        if request.headers.get('Origin')!='https://caisse.bechefaa.fr':return jsonify(ok=False,error='Origine invalide.'),403
        body=request.get_json(silent=True)
        try:prepared=prepare()
        except Exception:return jsonify(ok=False,error='Aperçu indisponible.'),409
        if not isinstance(body,dict) or any(body.get(k)!=prepared[k] for k in ('digest','confirmation')):
            return jsonify(ok=False,error='Vérifiez l’aperçu et la confirmation.'),409
        dest,digest=prepared['target'],prepared['digest']
        with db() as conn:
            locked=conn.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS acquired',('deliveroo-production-menu:'+dest['brand_id'],)).fetchone()['acquired']
            conn.commit()
            if not locked:return jsonify(ok=False,error='Une publication est déjà en cours.'),409
            try:
                with conn.transaction():
                    ensure_table(conn)
                    rows=conn.execute("SELECT * FROM deliveroo_production_menu_attempts WHERE digest=%s OR (brand_id=%s AND state IN ('started','submitted','uncertain')) LIMIT 2",(digest,dest['brand_id'])).fetchall()
                    prior=rows[0] if len(rows)==1 else None
                    if not prior or any(prior[k]!=dest[k] for k in ('brand_id','site_id','menu_id')) or prior['digest']!=digest or prior['state']!='uncertain' or prior['stage']!='publish_job' or prior['http_status']!=400 or prior['job_id'] is not None:
                        return jsonify(ok=False,error='Reprise job interdite pour cet état. Aucun envoi.'),409
                    detail=prior['error_detail']
                    fields=detail.get('fields') if isinstance(detail,dict) else None
                    error=fields.get('error') if isinstance(fields,dict) else None
                    missing_menu_id=(isinstance(error,dict) and error.get('code')=='bad_request'
                        and error.get('message')=='menu_id is required')
                    conn.execute('''CREATE TABLE IF NOT EXISTS deliveroo_production_menu_job_param_repairs(
                        digest TEXT PRIMARY KEY, previous_attempt JSONB NOT NULL,
                        recovered_at TIMESTAMPTZ NOT NULL DEFAULT NOW())''')
                    if conn.execute('SELECT digest FROM deliveroo_production_menu_job_param_repairs WHERE digest=%s',(digest,)).fetchone():
                        return jsonify(ok=False,error='Correction menu_id déjà tentée. Aucun nouvel envoi.'),409
                    # Separate, one-time correction only for the recorded explicit
                    # missing-menu-id rejection. Preserve the previous recovery audit.
                    audit_table=('deliveroo_production_menu_job_param_repairs' if missing_menu_id
                                 else 'deliveroo_production_menu_job_recoveries')
                    conn.execute(f'''CREATE TABLE IF NOT EXISTS {audit_table}(
                        digest TEXT PRIMARY KEY, previous_attempt JSONB NOT NULL,
                        recovered_at TIMESTAMPTZ NOT NULL DEFAULT NOW())''')
                    claimed=conn.execute(f'''INSERT INTO {audit_table}(digest,previous_attempt)
                        SELECT digest,to_jsonb(a) FROM deliveroo_production_menu_attempts a WHERE digest=%s
                        ON CONFLICT DO NOTHING RETURNING digest''',(digest,)).fetchone()
                    if not claimed:return jsonify(ok=False,error='Reprise job unique déjà utilisée.'),409
                    conn.execute("UPDATE deliveroo_production_menu_attempts SET state='started',stage='publish_job',http_status=NULL,error_detail=NULL,created_at=NOW() WHERE digest=%s",(digest,))
                try:
                    client=app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT']
                    job=client.publish_job(dest,client.token())
                    with conn.transaction():conn.execute("UPDATE deliveroo_production_menu_attempts SET state='submitted',stage='job_created',job_id=%s WHERE digest=%s",(job,digest))
                    return jsonify(ok=True,submitted=True,job_id=job,upload_performed=False,s3_url_requested=False,order_routing_changed=False)
                except Exception as exc:
                    stage,status,detail=getattr(exc,'stage','publish_job'),getattr(exc,'status',None),getattr(exc,'detail',None)
                    with conn.transaction():conn.execute("UPDATE deliveroo_production_menu_attempts SET state='uncertain',stage=%s,http_status=%s,error_detail=%s::jsonb WHERE digest=%s",(stage,status,json.dumps(detail),digest))
                    return jsonify(ok=False,stage=stage,http_status=status,deliveroo_error=detail,error='Ne pas recommencer. Motif du refus enregistré.',upload_performed=False),502
            finally:
                conn.execute('SELECT pg_advisory_unlock(hashtext(%s))',('deliveroo-production-menu:'+dest['brand_id'],));conn.commit()

    @app.get('/api/deliveroo/production-menu-job')
    def production_menu_job():
        try:
            dest = target()
            with db() as conn:
                exists=conn.execute("SELECT to_regclass('deliveroo_production_menu_attempts') AS name").fetchone()['name']
                if not exists: return jsonify(ok=True, attempt=None, calls_deliveroo=False)
                row = conn.execute("SELECT digest,state,stage,job_id,http_status,to_jsonb(a)->'error_detail' AS error_detail FROM deliveroo_production_menu_attempts a WHERE brand_id=%s AND site_id=%s AND menu_id=%s ORDER BY created_at DESC LIMIT 1", (dest['brand_id'],dest['site_id'],dest['menu_id'])).fetchone()
            if not row or not row['job_id']: return jsonify(ok=True, attempt=dict(row) if row else None, calls_deliveroo=False)
            client=app.config['BECHEFAA_DELIVEROO_MENU_TRANSPORT']
            token=client.token()
            data=client.send(API_HOST+'/menu/v3/brands/'+urllib.parse.quote(dest['brand_id'],safe='')+'/jobs/'+urllib.parse.quote(row['job_id'],safe=''), 'GET',token=token,stage='job_status')
            if data.get('status') in ('success','failed','failure'):
                with db() as conn: conn.execute('UPDATE deliveroo_production_menu_attempts SET state=%s WHERE digest=%s', ('success' if data['status']=='success' else 'failed',row['digest']))
                row['state']='success' if data['status']=='success' else 'failed'
                if row['state'] == 'success':
                    try:
                        from .deliveroo_production_catalog_phase6 import remember_published_plu_map
                        live = fetch_live_menu(client, dest)
                        with db() as conn:
                            remember_published_plu_map(conn, live)
                    except Exception:
                        app.logger.warning('Le menu Deliveroo publié n’a pas encore pu être relu.')
            response,truncated=job_result_summary(data,token)
            return jsonify(ok=True, revision=REVISION,target=dest, attempt=dict(row), response=response,diagnostic_truncated=truncated,calls_deliveroo=True, order_routing_changed=False,upload_performed=False,s3_url_requested=False)
        except Exception: return jsonify(ok=False, error='Statut indisponible. Aucun nouvel envoi effectué.'), 502

    @app.get('/administration/deliveroo-production-menu')
    def production_menu_page():
        return Response(PAGE, content_type='text/html; charset=utf-8')


PAGE = '''<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Menu Deliveroo production</title>
<style>body{font:16px Arial;background:#f4f7fb;color:#14213d;margin:0}main{max-width:900px;margin:30px auto;padding:24px;background:white;border-radius:16px}button,input{padding:12px;font:inherit;margin:8px 0;max-width:100%;box-sizing:border-box}input{width:100%}button{cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf3fa;padding:16px}#publish{background:#a1271c;color:white}button:disabled{opacity:.5;cursor:not-allowed}</style>
<main><h1>Menu Deliveroo — Production</h1><p>Vérifiez la cible, les prix, les options, les formules, les photos et les horaires avant publication. Ce menu remplacera celui des établissements ciblés. La connexion des commandes reste une étape distincte dans le Partner Hub.</p>
<section><h2>Horaires Deliveroo</h2><p>Essai ponctuel en production. Dernière commande vendredi à 13 h 30 et reprise samedi à 18 h 45, puis restauration immédiate du planning initial.</p><button id="hoursTrial" type="button">Tester les horaires et les restaurer</button><p id="hoursResult" role="status"></p></section>
<section><h2>Disponibilité Deliveroo</h2><button id="stockTrial" type="button">Tester Evian et le remettre en vente</button><p id="stockResult" role="status"></p></section>
<section><h2>Prix du menu Deliveroo</h2><button id="comparePrices" type="button">Comparer les prix au menu publié</button><p id="priceStatus" role="status"></p><ul id="priceChanges"></ul></section>
<section><h2>Options du menu Deliveroo</h2><p>Compare le menu publié avec l’export actuel de la caisse. Aucun envoi.</p><button id="compareOptions" type="button">Comparer les options au menu publié</button><p id="optionStatus" role="status"></p><div id="optionChanges"></div></section>
<button id="load">1. Préparer l’aperçu sans envoyer</button><pre id="summary">Aucun aperçu chargé.</pre><a id="document" hidden>Télécharger le menu à vérifier</a>
<label for="confirm">Pour publier, recopiez exactement la phrase affichée dans l’aperçu :</label><input id="confirm" autocomplete="off"><button id="publish" disabled>2. Publier ce menu en production</button>
<label style="display:block"><input id="retry" type="checkbox" style="width:auto"> Autoriser une reprise unique si la tentative précédente a été refusée avant l’envoi du menu (403 à la création de l’URL).</label>
<button id="resume" disabled>4. Reprendre uniquement le job après refus 400</button><br><button id="status">3. Lire le statut de la dernière tentative</button><pre id="result" role="status">Aucun envoi effectué depuis cet écran.</pre></main>
<script>let preview=null,blobUrl=null;const el=id=>document.getElementById(id);const show=x=>el('result').textContent=JSON.stringify(x,null,2);
el('hoursTrial').onclick=async()=>{
  el('hoursTrial').disabled=true;
  el('hoursResult').textContent='Test et vérification de la restauration en cours…';
  try {
    const response=await fetch('/api/deliveroo/production-site-hours/trial',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
    const result=await response.json();
    el('hoursResult').textContent=result.message+(result.provider_http_status?' (HTTP '+result.provider_http_status+')':'');
  } catch {
    el('hoursResult').textContent='Réponse interrompue. Vérifiez le planning avant toute autre action.';
  }
};
el('stockTrial').onclick=async()=>{
  if(!window.confirm('Marquer Evian temporairement indisponible sur Deliveroo, puis le remettre en vente ?'))return;
  el('stockTrial').disabled=true;
  const result=el('stockResult');
  result.textContent='Contrôle en cours…';
  try {
    const response=await fetch('/api/deliveroo/production-item-availability/trial',{
      method:'POST',headers:{'Content-Type':'application/json'},body:'{}'
    });
    const data=await response.json();
    result.textContent=data.message+(data.provider_http_status?' (HTTP '+data.provider_http_status+')':'');
  } catch {
    result.textContent='Réponse interrompue. Vérifiez Evian chez Deliveroo.';
  }
};
el('comparePrices').onclick=async()=>{
  const button=el('comparePrices'),status=el('priceStatus'),list=el('priceChanges');
  button.disabled=true;
  list.replaceChildren();
  status.textContent='Lecture du menu publié…';
  try {
    const response=await fetch('/api/deliveroo/production-menu-prices',{cache:'no-store'});
    const data=await response.json();
    if(!response.ok||!data.ok)throw Error(data.error||'Comparaison indisponible.');
    const labels={added:'Ajout au menu',removed:'Retrait du menu',override:'Écart de tarif spécifique à vérifier',unverified:'Prix à vérifier'};
    const format=new Intl.NumberFormat('fr-FR',{style:'currency',currency:data.currency});
    status.textContent=data.changes.length?data.changes.length+' ligne(s) à vérifier.':'Les prix de base et les tarifs de formule correspondent au menu publié.';
    for(const row of data.changes){
      const line=document.createElement('li');
      const amounts=row.status==='changed'?format.format(row.published_cents/100)+' → '+format.format(row.planned_cents/100):labels[row.status];
      line.textContent=row.name+' ('+row.item_id+') · '+amounts;
      list.append(line);
    }
  } catch(error) {
    status.textContent=error.message;
  } finally {
    button.disabled=false;
  }
};
el('compareOptions').onclick=async()=>{
  const button=el('compareOptions'),status=el('optionStatus'),list=el('optionChanges');
  button.disabled=true;list.replaceChildren();status.textContent='Lecture des options publiées…';
  const append=(parent,tag,value)=>{const x=document.createElement(tag);x.textContent=value;parent.appendChild(x);return x;};
  try{
    const response=await fetch('/api/deliveroo/production-menu-options',{cache:'no-store'});
    const data=await response.json();
    if(!response.ok||!data.ok)throw Error(data.error||'Comparaison indisponible.');
    status.textContent=data.products_changed+' produit(s) avec des écarts et '+data.plu_conflicts+' référence(s) d’option réutilisée(s) pour un libellé différent.'+(data.truncated?' Affichage limité aux 100 premiers résultats par liste.':'');
    for(const row of data.conflicts){
      const label=entries=>entries.map(([group,name])=>group+' : '+name).join(' / ');
      append(list,'p',row.product+' · '+row.plu+' · Deliveroo : '+label(row.published)+' · Export caisse : '+label(row.planned));
    }
    const euro=new Intl.NumberFormat('fr-FR',{style:'currency',currency:'EUR'});
    for(const row of data.changes){
      const details=append(list,'details','');
      append(details,'summary',row.name);
      for(const [label,groups] of [['Deliveroo',row.published],['Export caisse',row.planned]]){
        append(details,'strong',label);
        const lines=append(details,'ul','');
        if(!groups.length)append(lines,'li','Aucun groupe.');
        for(const group of groups){
          const choices=group.choices.map(x=>x.name+(x.price_cents>0?' (+'+euro.format(x.price_cents/100)+')':'')).join(', ');
          append(lines,'li',group.name+' ('+group.minimum+' à '+group.maximum+') : '+choices);
        }
      }
    }
  }catch(error){status.textContent=error.message;}finally{button.disabled=false;}
};
el('load').onclick=async()=>{el('resume').disabled=true;el('publish').disabled=true;el('confirm').value='';preview=null;try{let r=await fetch('/api/deliveroo/production-menu-preview',{cache:'no-store'}),d=await r.json();if(!r.ok||!d.ok){show(d);return}preview=d;let {document,...summary}=d;el('summary').textContent=JSON.stringify(summary,null,2);if(blobUrl)URL.revokeObjectURL(blobUrl);blobUrl=URL.createObjectURL(new Blob([JSON.stringify(document,null,2)],{type:'application/json'}));el('document').href=blobUrl;el('document').download='bechefaa-menu-production.json';el('document').textContent='Télécharger le menu à vérifier';el('document').hidden=false;}catch(e){show({error:'Aperçu indisponible.'})}};
el('confirm').oninput=()=>{el('publish').disabled=el('resume').disabled=!preview||el('confirm').value!==preview.confirmation};
el('publish').onclick=async()=>{if(!preview||el('confirm').value!==preview.confirmation)return;el('resume').disabled=true;el('publish').disabled=true;el('load').disabled=true;try{let r=await fetch('/api/deliveroo/production-menu-publish',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({digest:preview.digest,confirmation:el('confirm').value,retry_denied_s3:el('retry').checked})});show(await r.json())}catch(e){show({error:'Réponse interrompue. Consultez le statut ; ne renvoyez pas.'})}finally{preview=null;el('confirm').value='';el('retry').checked=false;el('load').disabled=false}};
el('resume').onclick=async()=>{if(!preview||el('confirm').value!==preview.confirmation)return;el('resume').disabled=true;el('publish').disabled=true;el('load').disabled=true;try{let r=await fetch('/api/deliveroo/production-menu-resume-job',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({digest:preview.digest,confirmation:el('confirm').value})});show(await r.json())}catch(e){show({error:'Réponse interrompue. Ne pas recommencer.'})}finally{preview=null;el('confirm').value='';el('load').disabled=false}};
el('status').onclick=async()=>{el('status').disabled=true;try{let r=await fetch('/api/deliveroo/production-menu-job',{cache:'no-store'});show(await r.json())}catch(e){show({error:'Statut indisponible.'})}finally{el('status').disabled=false}};
</script></html>'''

