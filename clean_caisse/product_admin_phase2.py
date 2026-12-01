"""Phase 2 — administration produits, PostgreSQL catalog_admin_v2 uniquement. Aucun Wix."""
import json,time,uuid
from decimal import Decimal,InvalidOperation
from flask import Response,jsonify,request


def register_product_admin_phase2(app,db):
 from .deliveroo_price_sync_phase6 import enabled, register_price_worker
 wake_price_worker=register_price_worker(app,db)
 def load(conn):
  row=conn.execute("SELECT data_json::text AS data_json FROM catalog_admin_v2 WHERE id=1").fetchone()
  if not row: raise RuntimeError("Catalogue catalog_admin_v2 introuvable")
  data=json.loads(row['data_json'] or '{}');data.setdefault('categories',[]);data.setdefault('products',[]);return data
 def cats(data):
  out=[]
  for c in data.get('categories') or []:
   n=(c if isinstance(c,str) else c.get('name','') if isinstance(c,dict) else '').strip()
   if n and n not in out:out.append(n)
  return out
 def fields(p):
  name=str(p.get('name') or '').strip();category=str(p.get('category') or '').strip();description=str(p.get('description') or p.get('ingredients') or '').strip();photo=str(p.get('photo') or '').strip()
  try:price=Decimal(str(p.get('price',''))).quantize(Decimal('0.01'))
  except (InvalidOperation,ValueError,TypeError):return None,'Prix invalide'
  if not name:return None,'Nom du produit obligatoire'
  if not category:return None,'Catégorie obligatoire'
  if price<0:return None,'Prix invalide'
  if photo and not(photo.startswith('data:image/') or photo.startswith('https://')):return None,'Format de photo invalide'
  return {'name':name,'category':category,'price':float(price),'description':description,'ingredients':description,'photo':photo,'active':bool(p.get('active',True)),'site_visible':bool(p.get('site_visible',True))},None
 def save(conn,data):
  conn.execute("UPDATE catalog_admin_v2 SET data_json=%s::jsonb, updated_at=%s WHERE id=1",(json.dumps(data,ensure_ascii=False),int(time.time()*1000)));conn.commit()

 @app.get('/api/admin/products/deliveroo-price-sync')
 def deliveroo_price_sync_status():
  try:
   with db() as conn:
    exists=conn.execute("SELECT to_regclass('deliveroo_price_sync_queue') AS relation").fetchone()
    if not exists or not exists['relation']:
     return jsonify({'ok':True,'pending':[],'publication_enabled':enabled()})
    rows=conn.execute("""SELECT product_id,desired_price::text AS desired_price,
      revision,state,updated_at::text AS updated_at
      FROM deliveroo_price_sync_queue WHERE state <> 'confirmed'
      ORDER BY updated_at,product_id""").fetchall()
    confirmed=conn.execute('''SELECT product_id,updated_at::text AS updated_at FROM deliveroo_price_sync_queue
       WHERE state='confirmed' ORDER BY updated_at DESC LIMIT 10''').fetchall()
   return jsonify({'ok':True,'confirmed':[dict(row) for row in confirmed],'pending':[dict(row) for row in rows],'publication_enabled':enabled()})
  except Exception:
   return jsonify({'ok':False,'error':'Etat de synchronisation indisponible'}),500

 @app.get('/api/admin/products')
 def admin_products():
  try:
   with db() as conn:data=load(conn)
   return jsonify({'ok':True,'categories':cats(data),'products':data['products']})
  except Exception as e:return jsonify({'ok':False,'error':'Catalogue indisponible','detail':str(e)}),500

 @app.post('/api/admin/products')
 def create_product():
  values,error=fields(request.get_json(silent=True) or {})
  if error:return jsonify({'ok':False,'error':error}),400
  try:
   with db() as conn:
    data=load(conn)
    if values['category'] not in cats(data):return jsonify({'ok':False,'error':'Catégorie inconnue'}),400
    product={'id':'p-'+uuid.uuid4().hex[:12],**values,'options':[]};data['products'].append(product);save(conn,data)
   return jsonify({'ok':True,'product':product}),201
  except Exception as e:return jsonify({'ok':False,'error':'Enregistrement impossible','detail':str(e)}),500

 @app.put('/api/admin/products/<product_id>')
 def update_product(product_id):
  values,error=fields(request.get_json(silent=True) or {})
  if error:return jsonify({'ok':False,'error':error}),400
  try:
   with db() as conn:
    data=load(conn)
    if values['category'] not in cats(data):return jsonify({'ok':False,'error':'Catégorie inconnue'}),400
    product=next((x for x in data['products'] if isinstance(x,dict) and str(x.get('id'))==product_id),None)
    if not product:return jsonify({'ok':False,'error':'Produit introuvable'}),404
    old_price=Decimal(str(product.get('price',0)))
    price_changed=old_price!=Decimal(str(values['price']))
    if price_changed:
     conn.execute("""CREATE TABLE IF NOT EXISTS deliveroo_price_sync_queue (
      product_id TEXT PRIMARY KEY, desired_price NUMERIC(12,2) NOT NULL,
      revision TEXT NOT NULL, state TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
     )""")
     conn.execute("""INSERT INTO deliveroo_price_sync_queue(product_id,desired_price,revision,state)
      VALUES (%s,%s,%s,'pending')
      ON CONFLICT(product_id) DO UPDATE SET desired_price=EXCLUDED.desired_price,
      revision=EXCLUDED.revision,state='pending',updated_at=now()""",
      (product_id,Decimal(str(values['price'])),uuid.uuid4().hex))
    product.update(values);save(conn,data)
   if price_changed and enabled():wake_price_worker.set()
   return jsonify({'ok':True,'product':product})
  except Exception as e:return jsonify({'ok':False,'error':'Modification impossible','detail':str(e)}),500

 @app.delete('/api/admin/products/<product_id>')
 def delete_product(product_id):
  try:
   with db() as conn:
    data=load(conn)
    idx=next((i for i,x in enumerate(data['products']) if isinstance(x,dict) and str(x.get('id'))==str(product_id)),None)
    if idx is None:return jsonify({'ok':False,'error':'Produit introuvable'}),404
    product=data['products'][idx]
    name=str(product.get('name') or product_id)
    category=str(product.get('category') or product.get('cat') or '')
    data['products'].pop(idx)
    save(conn,data)
   return jsonify({'ok':True,'deleted':True,'product_id':product_id,'name':name,'category':category,'message':'Produit supprimé du catalogue. Les anciennes commandes restent conservées.'})
  except Exception as e:return jsonify({'ok':False,'error':'Suppression impossible','detail':str(e)}),500

 @app.get('/administration/produits')
 def page():
  return Response(r'''<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BÉCHÉFAA • Produits</title><style>
*{box-sizing:border-box}body{margin:0;font-family:Arial;background:#f4f5f7;color:#17191c}.top{background:#111827;color:#fff;padding:14px 22px;display:flex;gap:10px;align-items:center;flex-wrap:wrap}.top a{color:#fff;text-decoration:none;background:#263244;padding:9px 12px;border-radius:8px;font-weight:700}.wrap{max-width:1150px;margin:auto;padding:24px}.card{background:#fff;border-radius:14px;padding:20px;margin-bottom:20px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}.full{grid-column:1/-1}label{display:block;font-weight:800;font-size:13px;margin-bottom:6px}input,select,textarea{width:100%;padding:12px;border:1px solid #ccd1d8;border-radius:9px;font-size:15px}textarea{min-height:70px}.photo{max-width:160px;max-height:120px;margin-top:8px;border-radius:8px;display:none}button{border:0;border-radius:9px;padding:10px 12px;background:#14804a;color:white;font-weight:800;cursor:pointer}.secondary{background:#344054}.toggle{background:#b7791f}.activate{background:#14804a}.danger{background:#b42318}.actions{display:flex;gap:7px;flex-wrap:wrap}.msg{margin:12px 0;padding:11px;border-radius:8px}.ok{background:#e8f7ee}.err{background:#fff0ee;color:#9d261d}.hint{color:#667085;font-size:13px}.check{display:flex;gap:8px;align-items:center}.check input{width:auto}.products{width:100%;border-collapse:collapse}.products td,.products th{padding:10px;border-bottom:1px solid #eee;text-align:left;vertical-align:middle}.inactive{opacity:.55}.state{font-weight:800}.state.off{color:#b54708}.state.on{color:#067647}@media(max-width:760px){.grid{grid-template-columns:1fr}.full{grid-column:auto}.products th:nth-child(2),.products td:nth-child(2){display:none}.actions{min-width:180px}}
</style></head><body><div class="top"><b>BÉCHÉFAA • Administration</b><a href="/administration">Tableau de bord</a><a href="/pos">Caisse</a><a href="/administration/categories">Catégories</a><a href="/administration/ordre-produits">↕ Ordre des produits</a></div><div class="wrap"><h1>Produits</h1><p class="hint">Désactiver conserve le produit dans le catalogue. Supprimer le retire définitivement du catalogue sans toucher aux anciennes commandes.</p><div id="msg"></div><section id="deliveroo-status" hidden><h2>Prix Deliveroo · sandbox</h2><ul></ul></section><div class="card"><h2 id="title">Nouveau produit</h2><div class="grid"><div><label>Nom *</label><input id="name"></div><div><label>Catégorie *</label><select id="category"></select></div><div><label>Prix de base € *</label><input id="price" type="number" min="0" step="0.01"></div><div class="check"><input id="active" type="checkbox" checked><label for="active" style="margin:0">Actif sur la caisse</label></div><div class="check"><input id="site_visible" type="checkbox" checked><label for="site_visible" style="margin:0">Visible sur le site internet</label></div><div class="full"><label>Description</label><textarea id="description"></textarea></div><div class="full"><label>Photo</label><input id="photo" type="file" accept="image/*"><img id="preview" class="photo"></div><div class="full"><button id="save" type="button">Enregistrer le produit</button> <button id="cancel" type="button" class="secondary" style="display:none">Annuler modification</button></div></div></div><div class="card"><h2>Produits existants</h2><table class="products"><thead><tr><th>Produit</th><th>Catégorie</th><th>Prix</th><th>Caisse</th><th>Site</th><th>Actions</th></tr></thead><tbody id="list"></tbody></table></div></div><script>
let products=[],photo='',editing=null;const $=i=>document.getElementById(i),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));function msg(t,o){$('msg').innerHTML='<div class="msg '+(o?'ok':'err')+'">'+esc(t)+'</div>'}
async function load(){let r=await fetch('/api/admin/products',{cache:'no-store'}),d=await r.json();if(!d.ok)return msg(d.error,false);products=d.products;$('category').innerHTML=d.categories.map(c=>'<option>'+esc(c)+'</option>').join('');$('list').innerHTML=products.map(p=>{let active=p.active!==false,siteVisible=p.site_visible!==false,id=esc(String(p.id));return '<tr class="'+(active?'':'inactive')+'"><td><b>'+esc(p.name)+'</b></td><td>'+esc(p.category||p.cat||'')+'</td><td>'+Number(p.price||0).toFixed(2)+' €</td><td><span class="state '+(active?'on':'off')+'">'+(active?'Actif':'Inactif')+'</span></td><td><span class="state '+(siteVisible?'on':'off')+'">'+(siteVisible?'Visible':'Masqué')+'</span></td><td><div class="actions"><button type="button" class="editbtn secondary" data-id="'+id+'">Modifier</button><button type="button" class="togglebtn '+(active?'toggle':'activate')+'" data-id="'+id+'">'+(active?'Désactiver':'Activer')+'</button><button type="button" class="deletebtn danger" data-id="'+id+'">Supprimer</button></div></td></tr>'}).join('')}
async function refreshDeliverooStatus(){
  const section=$('deliveroo-status');
  try{
    const response=await fetch('/api/admin/products/deliveroo-price-sync',{cache:'no-store'});
    const data=await response.json();
    if(!data.ok || !data.publication_enabled)return;
    const labels={pending:'En attente',submitted:'Envoyé, relecture en cours',uncertain:'À vérifier',
      failed:'Échec, nouvel essai prévu',missing_remote:'Absent du menu Deliveroo ou identifiant différent',
      price_conflict:'Tarif spécifique à vérifier',confirmed:'Prix confirmé sur Deliveroo'};
    const rows=[...data.pending,...(data.confirmed||[]).map(r=>({...r,state:'confirmed'}))];
    section.hidden=!rows.length;
    const list=section.querySelector('ul');
    list.replaceChildren(...rows.map(row=>{
      const li=document.createElement('li');
      const p=products.find(product=>String(product.id)===row.product_id);
      li.textContent=(p?p.name:row.product_id)+' — '+(labels[row.state]||row.state);
      return li;
    }));
  }catch{section.hidden=true;}
}
setInterval(refreshDeliverooStatus,30000);
function startEdit(id){let p=products.find(x=>String(x.id)===String(id));if(!p){msg('Produit introuvable.',false);return}editing=String(p.id);$('title').textContent='Modifier : '+p.name;$('name').value=p.name||'';$('category').value=p.category||p.cat||'';$('price').value=p.price||0;$('description').value=p.description||p.ingredients||'';$('active').checked=p.active!==false;$('site_visible').checked=p.site_visible!==false;photo=p.photo||'';if(photo){$('preview').src=photo;$('preview').style.display='block'}else{$('preview').removeAttribute('src');$('preview').style.display='none'}$('save').textContent='Enregistrer les modifications';$('cancel').style.display='inline-block';msg('Modification de « '+p.name+' » chargée.',true);window.scrollTo(0,0)}
function reset(){editing=null;photo='';$('title').textContent='Nouveau produit';$('name').value='';$('price').value='';$('description').value='';$('active').checked=true;$('site_visible').checked=true;$('photo').value='';$('preview').removeAttribute('src');$('preview').style.display='none';$('save').textContent='Enregistrer le produit';$('cancel').style.display='none'}
async function toggleProduct(id){let p=products.find(x=>String(x.id)===String(id));if(!p)return msg('Produit introuvable.',false);let target=p.active===false;if(!confirm((target?'Réactiver':'Désactiver')+' « '+p.name+' » ?'))return;let body={name:p.name,category:p.category||p.cat||'',price:p.price,description:p.description||p.ingredients||'',photo:p.photo||'',active:target,site_visible:p.site_visible!==false};try{let r=await fetch('/api/admin/products/'+encodeURIComponent(id),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),d=await r.json();if(!r.ok||!d.ok)throw Error(d.error||'Erreur');msg(target?'Produit réactivé.':'Produit désactivé.',true);await load()}catch(e){msg(e.message,false)}}
async function deleteProduct(id){let p=products.find(x=>String(x.id)===String(id));if(!p)return msg('Produit introuvable.',false);if(!confirm('SUPPRESSION DÉFINITIVE\n\nSupprimer « '+p.name+' » du catalogue ?\n\nLes anciennes commandes resteront conservées.'))return;try{let r=await fetch('/api/admin/products/'+encodeURIComponent(id),{method:'DELETE'}),d=await r.json();if(!r.ok||!d.ok)throw Error(d.error||'Erreur');if(editing===String(id))reset();msg('Produit « '+p.name+' » supprimé définitivement du catalogue.',true);await load()}catch(e){msg(e.message,false)}}
document.addEventListener('click',e=>{let b=e.target.closest('.editbtn');if(b){e.preventDefault();return startEdit(b.getAttribute('data-id'))}b=e.target.closest('.togglebtn');if(b){e.preventDefault();return toggleProduct(b.getAttribute('data-id'))}b=e.target.closest('.deletebtn');if(b){e.preventDefault();return deleteProduct(b.getAttribute('data-id'))}});$('cancel').addEventListener('click',reset);$('photo').addEventListener('change',e=>{let f=e.target.files[0];if(!f)return;if(f.size>1500000){msg('Photo trop volumineuse (maximum 1,5 Mo).',false);e.target.value='';return}let rd=new FileReader();rd.onload=()=>{photo=rd.result;$('preview').src=photo;$('preview').style.display='block'};rd.readAsDataURL(f)});$('save').addEventListener('click',async()=>{let body={name:$('name').value,category:$('category').value,price:$('price').value,description:$('description').value,photo,active:$('active').checked,site_visible:$('site_visible').checked},url='/api/admin/products'+(editing?'/'+encodeURIComponent(editing):''),method=editing?'PUT':'POST';try{let r=await fetch(url,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),d=await r.json();if(!r.ok||!d.ok)throw Error(d.error||'Erreur');msg(editing?'Produit modifié.':'Produit enregistré.',true);reset();await load();await refreshDeliverooStatus()}catch(e){msg(e.message,false)}});load().then(refreshDeliverooStatus)
</script></body></html>''',content_type='text/html; charset=utf-8')
