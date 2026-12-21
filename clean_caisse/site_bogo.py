"""Automatic buy-one-get-one offer, restricted to website pickup."""
from decimal import Decimal
from flask import jsonify, request, Response
from .order_price_guard_phase26 import _catalog_products, _money

from .site_bogo_engine import calculate_discount, ZERO, PICKUP


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS site_bogo_rules (
        product_id TEXT PRIMARY KEY, selected BOOLEAN NOT NULL DEFAULT TRUE, active BOOLEAN NOT NULL DEFAULT FALSE,
        starts_on DATE, ends_on DATE, CHECK (ends_on IS NULL OR starts_on IS NULL OR ends_on >= starts_on)
    )""")


def active_ids(db):
    with db() as conn:
        ensure(conn)
        rows = conn.execute("""SELECT product_id FROM site_bogo_rules WHERE active AND selected
            AND (starts_on IS NULL OR starts_on <= (NOW() AT TIME ZONE 'Europe/Paris')::date)
            AND (ends_on IS NULL OR ends_on >= (NOW() AT TIME ZONE 'Europe/Paris')::date)""").fetchall()
        conn.commit()
    return {str(row["product_id"]) for row in rows}


def quote(db, items, mode, channel="SITE"):
    if channel != "SITE" or str(mode).strip().upper() not in PICKUP:
        return ZERO
    eligible = active_ids(db)
    if not eligible:
        return ZERO
    products, duplicates = _catalog_products(db)
    return calculate_discount(items, products, eligible - duplicates, mode, channel)


def register_site_bogo(app, db):
    @app.get("/api/public/site-bogo")
    def site_bogo_public():
        try:
            products, duplicates = _catalog_products(db)
            ids = active_ids(db)
            return jsonify(ok=True, products=[{"id": p, "price": float(_money(products[p].get("price")))}
                for p in sorted(ids - duplicates) if p in products and products[p].get("active", True)])
        except Exception:
            app.logger.exception("site bogo catalogue")
            return jsonify(ok=False, error="Promotions indisponibles"), 503

    @app.route("/api/admin/site-bogo", methods=["GET", "POST"])
    def site_bogo_admin():
        try:
            products, duplicates = _catalog_products(db)
            if request.method == "POST":
                from datetime import date
                p = request.get_json(silent=True) or {}
                ids = p.get("ids")
                if not isinstance(ids, list) or not all(isinstance(i, str) and i in products and i not in duplicates and products[i].get("active", True) for i in ids):
                    return jsonify(ok=False, error="Sélection de produits invalide"), 400
                try:
                    start = date.fromisoformat(p["start"]) if p.get("start") else None
                    end = date.fromisoformat(p["end"]) if p.get("end") else None
                except (TypeError, ValueError):
                    return jsonify(ok=False, error="Dates invalides"), 400
                if start and end and end < start:
                    return jsonify(ok=False, error="La fin doit suivre le début"), 400
                with db() as conn:
                    with conn.transaction():
                        ensure(conn)
                        conn.execute("LOCK TABLE site_bogo_rules IN EXCLUSIVE MODE")
                        conn.execute("UPDATE site_bogo_rules SET active=FALSE, selected=FALSE")
                        for pid in set(ids):
                            conn.execute("""INSERT INTO site_bogo_rules(product_id,active,starts_on,ends_on)
                                VALUES (%s,%s,%s,%s) ON CONFLICT(product_id) DO UPDATE SET
                                active=EXCLUDED.active,selected=TRUE,starts_on=EXCLUDED.starts_on,ends_on=EXCLUDED.ends_on""",
                                (pid, p.get("active") is True, start, end))
                return jsonify(ok=True)
            with db() as conn:
                ensure(conn)
                rows = conn.execute("SELECT * FROM site_bogo_rules").fetchall()
                conn.commit()
            rules = {str(r["product_id"]): {"active": r["active"], "selected": r["selected"], "start": str(r["starts_on"] or ""), "end": str(r["ends_on"] or "")} for r in rows}
            return jsonify(ok=True, products=[{"id": pid, "name": str(p.get("name") or pid), "category": str(p.get("category") or ""), "price": float(_money(p.get("price"))), "rule": rules.get(pid)}
                for pid,p in products.items() if pid not in duplicates and p.get("active",True)])
        except Exception:
            app.logger.exception("site bogo admin")
            return jsonify(ok=False, error="Promotions indisponibles"), 503

    @app.get("/administration/promotions-site")
    def site_bogo_page():
        return Response(ADMIN, mimetype="text/html")


ADMIN = """<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Promotions site – Béchéfaa</title>
<style>body{font:16px Arial;background:#f4f7fb;color:#14213d;margin:0}main{max-width:900px;margin:auto;padding:20px}section{background:white;border:1px solid #dfe5eb;border-radius:12px;padding:20px}button,input{font:inherit;padding:9px}button{background:#14213d;color:white;border:0;border-radius:8px;cursor:pointer}label{display:block;padding:9px 0}.product{display:flex;align-items:center;gap:12px;border-bottom:1px solid #eee}.price{margin-left:auto;white-space:nowrap}input[type=checkbox]{width:20px;height:20px}#search{width:90%;margin:12px 0}#list{max-height:450px;overflow:auto}#message{font-weight:bold}.dates{display:flex;gap:18px;flex-wrap:wrap}</style>
<main><a href="/administration">← Administration</a><h1>1 acheté = 1 offert</h1><section><p>Uniquement sur bechefaa.fr, à emporter. Le deuxième article identique est offert hors suppléments. Non cumulable avec un code promo.</p>
<label><input id="enabled" type="checkbox"> Activer la promotion</label><div class="dates"><label>Début (facultatif)<input type="date" id="start"></label><label>Fin (incluse)<input type="date" id="end"></label></div>
<h2>Articles concernés</h2><input id="search" placeholder="Rechercher un article ou une catégorie"><div id="list"></div><p id="count"></p><button id="save" disabled>Enregistrer</button><p id="message" role="status"></p></section></main>
<script>
const $=id=>document.getElementById(id);let selected=new Set(),products=[];
function draw(){
 const term=$('search').value.toLowerCase();$('list').replaceChildren();
 for(const p of products){if(!(p.name+' '+p.category).toLowerCase().includes(term))continue;
 const row=document.createElement('label');row.className='product';const input=document.createElement('input');input.type='checkbox';input.checked=selected.has(p.id);input.onchange=()=>{input.checked?selected.add(p.id):selected.delete(p.id);count()};row.append(input);
 const name=document.createElement('span');name.textContent=p.name+' – '+p.category;row.append(name);const price=document.createElement('span');price.className='price';price.textContent=p.price.toFixed(2)+' €';row.append(price);$('list').append(row);}
 count();}
function count(){$('count').textContent=selected.size+' article(s) sélectionné(s)'}
$('search').oninput=draw;
async function load(){try{const r=await fetch('/api/admin/site-bogo',{cache:'no-store'}),d=await r.json();if(!r.ok||!d.ok)throw Error(d.error);products=d.products;const configured=products.filter(p=>p.rule?.selected);selected=new Set(configured.map(p=>p.id));$('enabled').checked=configured.some(p=>p.rule.active);if(configured.length){$('start').value=configured[0].rule.start;$('end').value=configured[0].rule.end}draw();$('save').disabled=false}catch(e){$('message').textContent=e.message||'Chargement impossible'}}
$('save').onclick=async()=>{if($('enabled').checked&&!selected.size){$('message').textContent='Sélectionnez au moins un article.';return}$('save').disabled=true;try{const r=await fetch('/api/admin/site-bogo',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids:[...selected],active:$('enabled').checked,start:$('start').value,end:$('end').value})}),d=await r.json();if(!r.ok||!d.ok)throw Error(d.error);$('message').textContent='Promotion enregistrée.'}catch(e){$('message').textContent=e.message||'Enregistrement impossible'}finally{$('save').disabled=false}};load();
</script></html>"""
