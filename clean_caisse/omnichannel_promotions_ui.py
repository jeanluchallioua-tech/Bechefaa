"""Draft-only administration screen. Register explicitly with the protected API."""
from flask import Response

HTML = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BÉCHÉFAA · Marketing et promotions</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f7fb;color:#14213d;font:16px Arial,sans-serif}
header{background:#111;color:#e5b443;padding:20px}main{max-width:1180px;margin:auto;padding:24px}
section{background:white;border:1px solid #e5eaf1;border-radius:16px;padding:22px;margin-bottom:18px}
h1,h2{margin-top:0}p{line-height:1.5}.muted{color:#667085}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
label{display:block;font-weight:700;margin-bottom:6px}input:not([type=checkbox]),select,textarea{width:100%;padding:12px;border:1px solid #ccd5e2;border-radius:9px;font:inherit}
fieldset{border:1px solid #ccd5e2;border-radius:9px;margin:18px 0;padding:16px}fieldset label{display:flex;gap:10px;align-items:center;margin:10px 0}
input[type=checkbox]{width:20px;height:20px}button{padding:12px 18px;border:0;border-radius:9px;background:#111;color:white;font:700 15px Arial;cursor:pointer}
button:disabled{opacity:.5;cursor:default}.secondary{background:#e8edf5;color:#14213d}.actions{display:flex;gap:10px;flex-wrap:wrap}
article{border-top:1px solid #e5eaf1;padding:16px 0;display:flex;align-items:center;justify-content:space-between;gap:12px}article p{margin:6px 0}
#message{min-height:24px;font-weight:700;color:#704b06}.error{color:#a52323!important}
@media(max-width:700px){main{padding:14px}.grid{grid-template-columns:1fr}article{align-items:flex-start;flex-direction:column}}
</style></head><body><header>BÉCHÉFAA · Administration</header><main>
<h1>Marketing et promotions</h1><p class="muted">Préparation des campagnes omnicanales. Aucun brouillon ne déclenche de remise ni de publication.</p>
<p id="message" role="status" aria-live="polite"></p>
<section id="login" hidden><h2>Identification administrateur requise</h2><p>Ouvrez une session Administrateur dans la zone sécurité, puis revenez sur cet écran.</p><a href="/securite">Accéder à la zone sécurité</a> <button id="retry" type="button">Réessayer</button></section>
<div id="workspace" hidden>
<section><h2>Diagnostic des connexions marketplaces</h2><p class="muted">Vérification OAuth Deliveroo en sandbox uniquement. Aucun changement de promotion. Uber Eats : diagnostic non disponible.</p><button id="deliveroo-diagnostic" type="button" class="secondary">Vérifier les droits Deliveroo (sandbox)</button><div id="deliveroo-diagnostic-result" role="status" aria-live="polite"></div></section>
<section><h2 id="editor-title">Nouvelle promotion</h2>
<form id="editor"><div class="grid">
<div><label for="name">Nom de la promotion</label><input id="name" required maxlength="120"></div>
<div><label for="kind">Type de promotion</label><select id="kind"><option value="BOGO">1 acheté = 1 offert</option><option value="SECOND_HALF">Deuxième identique à -50 %</option><option value="PERCENT">Remise en pourcentage</option><option value="AMOUNT">Remise en euros</option><option value="GIFT_MINIMUM">Produit offert avec minimum d'achat</option></select></div>
<div><label for="start">Début (heure de Paris)</label><input id="start" type="datetime-local" required></div>
<div><label for="end">Fin (heure de Paris)</label><input id="end" type="datetime-local" required></div>
<div><label for="products">Produits concernés</label><div id="products" role="group" aria-label="Produits concernés" style="max-height:240px;overflow:auto;border:1px solid #ccd5e2;padding:10px;border-radius:9px"></div><p class="muted">Sélectionnez les articles. Pour une remise générale, laissez la sélection vide.</p></div>
<div><label for="value">Valeur de remise (% ou €)</label><input id="value" type="number" min="0" step="0.01" value="0"><label for="minimum">Minimum d'achat (€)</label><input id="minimum" type="number" min="0" step="0.01" value="0"></div>
</div><fieldset><legend>Canaux de diffusion souhaités</legend>
<label><input name="channel" type="checkbox" value="RESTO"> Restaurant — caisse</label>
<label><input name="channel" type="checkbox" value="SITE"> Site internet</label>
</fieldset><div class="actions"><button id="save" type="submit">Enregistrer le brouillon</button><button type="button" class="secondary" id="reset">Nouvelle promotion</button></div></form></section>
<section><h2>Mes campagnes</h2><div id="campaigns"></div></section></div></main>
<script>
"use strict";
const $=id=>document.getElementById(id);
const endpoint="/api/admin/omnichannel-promotions";
const channels={RESTO:"Restaurant",SITE:"Site internet",DELIVEROO:"Deliveroo",UBER_EATS:"Uber Eats"};
const directChannels=new Set(["RESTO","SITE"]);
let editing=null, catalog=[], transitionsEnabled=false;
const campaignLabels={draft:"Brouillon",scheduled:"Programmée",active:"Approuvée — période en cours",paused:"Suspendue",ended:"Terminée"};
const publicationLabels={not_published:"Non publié",pending:"En attente",published:"Publié",failed:"Échec",uncertain:"À vérifier",revoked:"Retiré"};
async function transition(p,action,label,button){if(!confirm(label+" la campagne « "+p.name+" » ? Cette commande ne publie pas directement sur les canaux."))return;button.disabled=true;try{await api(endpoint+"/"+encodeURIComponent(p.id)+"/transition",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action,version:p.version,confirmation:true})});message("État enregistré. Aucune publication directe effectuée.");await load();}catch(e){message(e.message,true);}finally{button.disabled=false;}}
function transitionButtons(p){const actions=document.createElement("div");actions.className="actions";if(!transitionsEnabled)return actions;const state=p.effective_status||p.state;const options=state==="draft"?[["approve","Valider"]]:state==="scheduled"||state==="active"?[["pause","Suspendre"],["end","Terminer"]]:state==="paused"?[["resume","Réactiver"],["end","Terminer"]]:[];for(const [action,label] of options){const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent=label;button.addEventListener("click",()=>transition(p,action,label,button));actions.append(button);}return actions;}
const parisParts=new Intl.DateTimeFormat("en-GB",{timeZone:"Europe/Paris",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
function parisLocal(value){const parts=Object.fromEntries(parisParts.formatToParts(new Date(value)).map(p=>[p.type,p.value]));return parts.year+"-"+parts.month+"-"+parts.day+"T"+parts.hour+":"+parts.minute;}
function parisInstant(value){if(!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value))throw new Error("Date et heure invalides.");const base=Date.parse(value+"Z");if(!Number.isFinite(base))throw new Error("Date et heure invalides.");const matches=[60,120].map(offset=>new Date(base-offset*60000)).filter(d=>parisLocal(d)===value);if(matches.length!==1)throw new Error("Heure inexistante ou ambiguë lors du changement d’heure. Choisissez une autre heure.");return matches[0].toISOString();}
function displayPeriod(p){const f=new Intl.DateTimeFormat("fr-FR",{timeZone:"Europe/Paris",dateStyle:"medium",timeStyle:"short"});return f.format(new Date(p.starts_at))+" — "+f.format(new Date(p.ends_at));}

function renderProducts(ids=[]){const target=$("products");target.replaceChildren();const known=new Set(catalog.map(p=>String(p.id)));const all=[...catalog,...ids.filter(id=>!known.has(id)).map(id=>({id,name:"Produit absent du catalogue : "+id,active:false}))];for(const p of all){const label=document.createElement("label"),input=document.createElement("input");input.type="checkbox";input.value=String(p.id);input.name="product";input.checked=ids.includes(input.value);label.style.display="flex";label.style.gap="8px";label.style.alignItems="center";label.append(input,document.createTextNode((p.category?p.category+" · ":"")+p.name+(p.active===false?" (inactif)":"")+(p.site_visible===false?" (masqué sur le site)":"")));target.append(label);}}
async function loadCatalog(){const data=await api("/api/admin/products");if(!Array.isArray(data.products))throw new Error("Catalogue indisponible");catalog=data.products.filter(p=>p&&p.id!=null&&typeof p.name==="string");renderProducts();}
function message(text,error=false){$("message").textContent=text;$("message").classList.toggle("error",error);}
async function api(url,options={}){const response=await fetch(url,{cache:"no-store",credentials:"same-origin",...options});if(response.status===401||response.status===403){$("login").hidden=false;$("workspace").hidden=true;throw new Error("Session administrateur requise.");}const data=await response.json();if(!response.ok||!data.ok)throw new Error(data.error||"Opération impossible");return data;}
function reset(){editing=null;$("editor").reset();renderProducts();$("editor-title").textContent="Nouvelle promotion";}
function edit(p){editing={id:p.id,version:p.version,marketplaceChannels:p.channels.filter(channel=>!directChannels.has(channel))};$("editor-title").textContent="Modifier le brouillon";$("name").value=p.name;$("kind").value=p.kind;$("start").value=parisLocal(p.starts_at);$("end").value=parisLocal(p.ends_at);renderProducts(p.product_ids);$("value").value=p.value;$("minimum").value=p.minimum_order;document.querySelectorAll("[name=channel]").forEach(c=>c.checked=p.channels.includes(c.value));$("editor-title").scrollIntoView();}
function render(promotions){const target=$("campaigns");target.replaceChildren();if(!promotions.length){target.textContent="Aucune campagne enregistrée.";return;}for(const p of promotions){const row=document.createElement("article"),body=document.createElement("div"),title=document.createElement("strong"),status=document.createElement("p");title.textContent=p.name;status.textContent=(campaignLabels[p.effective_status||p.state]||p.state)+" · "+Object.entries(p.channel_states).map(([k,v])=>(channels[k]||k)+" : "+(publicationLabels[v]||v)).join(" · ");const period=document.createElement("p");period.className="muted";period.textContent=displayPeriod(p);body.append(title,period,status);row.append(body);if(p.state==="draft"&&Object.values(p.channel_states).every(s=>s==="not_published")){const b=document.createElement("button");b.type="button";b.className="secondary";b.textContent="Modifier";b.addEventListener("click",()=>edit(p));row.append(b);}row.append(transitionButtons(p));target.append(row);}}
async function load(){try{const data=await api(endpoint);transitionsEnabled=data.transitions_enabled===true;await loadCatalog();$("login").hidden=true;$("workspace").hidden=false;render(data.promotions);}catch(e){message(e.message,true);}}
$("deliveroo-diagnostic").addEventListener("click",async()=>{if(!confirm("Vérifier les autorisations OAuth Deliveroo en sandbox ? Aucune promotion ne sera modifiée."))return;const button=$("deliveroo-diagnostic"),target=$("deliveroo-diagnostic-result");button.disabled=true;target.textContent="Diagnostic en cours…";try{const data=await api(endpoint+"/diagnostics/deliveroo",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({confirmation:true})});const d=data.diagnostic||{};const labels={confirmed:"Confirmé",not_checked:"Non vérifié",missing:"Absent",denied:"Refusé",unavailable:"Indisponible",not_configured:"Non configuré",blocked_environment:"Environnement non autorisé"};const label=v=>labels[v]||"Non vérifié";target.textContent=d.diagnostic==="blocked_environment"?"Diagnostic bloqué : environnement non autorisé.":"OAuth classique : "+label(d.standard_authentication)+(Number.isInteger(d.standard_http_status)?" (HTTP "+d.standard_http_status+")":"")+(d.standard_oauth_error?" — "+d.standard_oauth_error:"")+" · OAuth Promotions (Basic) : "+label(d.authentication)+" · Droit Promotions : "+label(d.scope)+" · Lecture des campagnes : "+label(d.campaign_read)+(Number.isInteger(d.oauth_http_status)?" · HTTP "+d.oauth_http_status:"")+(d.oauth_error?" · Motif OAuth : "+d.oauth_error:"")+" · Aucune publication effectuée.";}catch(e){target.textContent=e.message;}finally{button.disabled=false;}});
$("retry").addEventListener("click",load);$("reset").addEventListener("click",reset);
$("editor").addEventListener("submit",async e=>{e.preventDefault();$("save").disabled=true;try{const payload={name:$("name").value,kind:$("kind").value,starts_at:parisInstant($("start").value),ends_at:parisInstant($("end").value),product_ids:Array.from(document.querySelectorAll("[name=product]:checked"),p=>p.value),value:$("value").value||"0",minimum_order:$("minimum").value||"0",channels:Array.from(document.querySelectorAll("[name=channel]:checked"),c=>c.value)};if(editing){payload.version=editing.version;payload.channels.push(...editing.marketplaceChannels);}await api(editing?endpoint+"/"+encodeURIComponent(editing.id):endpoint,{method:editing?"PUT":"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});reset();message("Brouillon enregistré. Aucune publication effectuée.");await load();}catch(e){message(e.message,true);}finally{$("save").disabled=false;}});
load();
</script></body></html>"""


def register_omnichannel_promotions_ui(app):
    @app.get("/administration/promotions")
    def omnichannel_promotions_page():
        return Response(HTML, content_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-store"})
