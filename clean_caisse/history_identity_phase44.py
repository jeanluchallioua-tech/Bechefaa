"""Phase 4.4 — identité et présentation épurée de l'Historique.

Affichage uniquement : aucune modification du moteur de commande, paiement,
remboursement, tickets ou PostgreSQL.
- Salle -> Table N
- Emporter -> À EMPORTER — Nom client
- Livraison -> LIVRAISON — Nom client
- Masque les identifiants techniques et les actions secondaires de la liste.
- Les actions opérationnelles restent accessibles derrière « Voir ».
"""
from flask import request


def register_history_identity_phase44(app):
    @app.after_request
    def history_identity_phase44(response):
        if request.method != "GET" or request.path != "/historique-modification":
            return response
        if response.status_code != 200 or response.mimetype != "text/html":
            return response

        html = response.get_data(as_text=True)
        marker = "function render(){"
        helper = r'''function channelLabel(o){
    const channel=String(o.sales_channel||'').trim().toUpperCase();
    const source=String(o.source||'').trim().toUpperCase();
    if(channel==='DELIVEROO'||source==='DELIVEROO')return 'DELIVEROO';
    if(['UBER','UBER_EATS','UBEREATS','UBER EATS'].includes(channel)||['UBER','UBER_EATS','UBEREATS','UBER EATS'].includes(source))return 'UBER EATS';
    if(['SITE','SITE INTERNET','WEB'].includes(channel)||source==='SITE')return 'SITE INTERNET';
    return 'CAISSE';
  }
function historyIdentity(o){
  let table=String(o.table_label||'').trim();
  if(table)return table.toUpperCase();
  let source=String(o.source||'').toUpperCase();
  let customer=String(o.customer_name||'').trim();
  let generic=/^client\s+(comptoir|livraison|emporter)$/i.test(customer);
  if(source==='LIVRAISON'||source==='DELIVERY')return generic||!customer?'LIVRAISON':'LIVRAISON — '+customer;
  if(source==='EMPORTER'||source==='TAKEAWAY')return generic||!customer?'À EMPORTER':'À EMPORTER — '+customer;
  return generic||!customer?'À EMPORTER':'À EMPORTER — '+customer;
}
'''
        if marker in html and "function historyIdentity(o)" not in html:
            html = html.replace(marker, helper + marker, 1)

        html = html.replace(
            "#${esc(o.num)} · ${esc(o.customer_name)} ",
            "${esc(historyIdentity(o))} ",
            1,
        )
        html = html.replace(
            "#${esc(o.num)} · ${esc(o.service_label||o.table_label||o.customer_name)}",
            "${esc(historyIdentity(o))}",
            1,
        )
        html = html.replace(
            "alert('#'+o.num+'\\n'+o.status",
            "alert(historyIdentity(o)+'\\n'+o.status",
            1,
        )
        html = html.replace(
            "document.getElementById('mtitle').textContent='Modifier commande #'+o.num;",
            "document.getElementById('mtitle').textContent='Modifier — '+historyIdentity(o);",
            1,
        )
        html = html.replace(
            "document.getElementById('mmsg').innerHTML='<div class=\"success\">Commande #'+esc(d.num)+' modifiée. Statut : '+esc(d.status)",
            "document.getElementById('mmsg').innerHTML='<div class=\"success\">Commande modifiée. Statut : '+esc(d.status)",
            1,
        )

        html = html.replace(
            '<div class="items">${esc((o.items||[])',
            '<span class="history-origin-label" data-origin="${esc(channelLabel(o))}">${esc(channelLabel(o))}</span>'
            '<div class="items">${esc((o.items||[])',
            1,
        )

        addon = r'''
<style id="history-clean-ui-phase5">
/* Historique = consultation rapide. La caisse et les moteurs métier restent inchangés. */
#list.list{gap:8px!important}
#list .order{
  padding:12px 14px!important;
  border:1px solid #e5e7eb;
  box-shadow:none!important;
  min-height:74px;
  flex-wrap:wrap;
  align-items:center!important;
}
#list .order .info{min-width:260px}
#list .order .num{font-size:17px!important;font-weight:900!important}
#list .order .meta{margin-top:4px!important;font-size:12px!important;color:#667085!important}
#list .order .items{display:none!important}
#list .order .btn.edit,#list .order .btn.locked{display:none!important}
#list .order .history-print-actions{display:none!important}
#list .order .p44-ticket-badge{display:none!important}
#list .order>.p41-pay-btn,#list .order>.p44-refund-action-btn{display:none!important}
#list .order .btn:not(.edit):not(.locked){min-width:74px;padding:9px 12px}
.history-origin-label{display:inline-block;margin-top:5px;padding:3px 8px;border-radius:6px;background:#eef2f6;color:#344054;font-size:12px;font-weight:800}
.history-origin-label[data-origin="CAISSE"]{background:#fef3c7;color:#78350f}
.history-origin-label[data-origin="SITE INTERNET"]{background:#dbeafe;color:#1e3a8a}
.history-origin-label[data-origin="DELIVEROO"]{background:#a7f3eb;color:#134e4a}
.history-origin-label[data-origin="UBER EATS"]{background:#dcfce7;color:#14532d}
.history-deliveroo-reconciliation{margin:0 0 12px;padding:12px 14px;border:1px solid #e8ad41;border-radius:8px;background:#fff3d4;color:#643700;font-weight:700}
.history-clean-date{font-size:11px;color:#98a2b3;margin-top:4px}
.history-clean-overlay{display:none;position:fixed;inset:0;z-index:18000;background:rgba(15,23,42,.62);padding:18px;align-items:center;justify-content:center}
.history-clean-overlay.open{display:flex}
.history-clean-panel{width:min(620px,96vw);max-height:90vh;overflow:auto;background:#fff;border-radius:16px;padding:18px;box-shadow:0 22px 70px #0005}
.history-clean-head{display:flex;gap:12px;align-items:flex-start;border-bottom:1px solid #e5e7eb;padding-bottom:12px;margin-bottom:12px}
.history-clean-head-main{flex:1}.history-clean-head h2{margin:0;font-size:21px}.history-clean-sub{font-size:13px;color:#667085;margin-top:5px}
.history-clean-close{width:42px;height:42px;border:0;border-radius:9px;background:#eef1f4;font-size:24px;font-weight:900;cursor:pointer}
.history-clean-lines{display:grid;gap:0}.history-clean-line{padding:11px 0;border-bottom:1px solid #eee}.history-clean-line-top{display:flex;justify-content:space-between;gap:12px;font-weight:800}.history-clean-opt{font-size:12px;color:#667085;margin-top:4px}.history-clean-total{display:flex;justify-content:space-between;font-size:20px;font-weight:900;padding:14px 0 4px}
.history-clean-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px;padding-top:14px;border-top:1px solid #e5e7eb}
.history-clean-actions button,.history-clean-actions a{min-height:44px;border:0;border-radius:9px;padding:10px 14px;font-weight:900;cursor:pointer;text-decoration:none;display:inline-flex;align-items:center;justify-content:center}.history-clean-print-client{background:#2563eb;color:#fff}.history-clean-print-kitchen{background:#d97706;color:#fff}
.history-clean-modify{background:#111827;color:#fff}.history-clean-actions .p41-pay-btn,.history-clean-actions .p44-refund-action-btn{display:inline-block!important;margin:0!important;min-height:44px}
.history-clean-empty{padding:18px 0;color:#667085;text-align:center}
@media(max-width:700px){#list .order{align-items:flex-start!important}.history-clean-actions{flex-direction:column}.history-clean-actions button{width:100%}}
</style>
<div id="history-clean-overlay" class="history-clean-overlay" aria-hidden="true">
  <div class="history-clean-panel" role="dialog" aria-modal="true">
    <div class="history-clean-head">
      <div class="history-clean-head-main"><h2 id="history-clean-title">Commande</h2><div id="history-clean-sub" class="history-clean-sub"></div></div>
      <button type="button" class="history-clean-close" aria-label="Fermer">×</button>
    </div>
    <div id="history-clean-lines" class="history-clean-lines"></div>
    <div class="history-clean-total"><span>Total</span><span id="history-clean-total">0,00 €</span></div>
    <div id="history-clean-actions" class="history-clean-actions"></div>
  </div>
</div>
<script id="history-clean-script-phase5">
(function(){
  function ready(fn){if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',fn);else fn()}
  function euro(v){return Number(v||0).toFixed(2).replace('.',',')+' €'}
  function dt(ms){if(!ms)return '';return new Date(Number(ms)).toLocaleString('fr-FR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})}
  function oid(card){
    const buttons=[...card.querySelectorAll('button')];
    for(const b of buttons){const oc=b.getAttribute('onclick')||'';let m=oc.match(/viewOrder\('([^']+)'\)/);if(!m)m=oc.match(/editOrder\('([^']+)'\)/);if(m)return m[1]}
    return null;
  }
  function decorateCards(){
    document.querySelectorAll('#list .order').forEach(card=>{
      const id=oid(card);if(!id)return;
      const o=(window.ORDERS||ORDERS||[]).find(x=>String(x.id)===String(id));if(!o)return;
      const info=card.querySelector('.info');if(!info)return;
      let date=info.querySelector('.history-clean-date');if(!date){date=document.createElement('div');date.className='history-clean-date';info.appendChild(date)}
      const dateLabel=dt(o.created_at);if(date.textContent!==dateLabel)date.textContent=dateLabel;
      const view=[...card.querySelectorAll('.btn')].find(b=>String(b.textContent||'').trim()==='Voir');
      if(view&&view.textContent!=='Voir')view.textContent='Voir';
    });
  }
  ready(function(){
    const overlay=document.getElementById('history-clean-overlay'),title=document.getElementById('history-clean-title'),sub=document.getElementById('history-clean-sub'),lines=document.getElementById('history-clean-lines'),total=document.getElementById('history-clean-total'),actions=document.getElementById('history-clean-actions');
    if(!overlay)return;
    let moved=[],previewId=null;
    const deliveryAddress=document.createElement('div');
    deliveryAddress.id='history-clean-delivery-details';
    deliveryAddress.style.cssText='display:none;margin:8px 0;font-size:17px;line-height:1.45;font-weight:700;color:#111827;white-space:pre-line';
    title.insertAdjacentElement('afterend',deliveryAddress);
    function showDeliveryAddress(o){
      const details=o.delivery_details||{};
      const labels={door_intercom:'Code / Interph.',door_code:'Code porte',intercom:'Interphone',
        building:'Bâtiment',entrance:'Entrée',floor:'Étage',apartment:'Appartement',
        instructions:'Consignes',notes:'Informations client'};
      const text=[
        o.address,[o.postal_code,o.city].filter(Boolean).join(' '),
        o.site_allergy_comment?'⚠ Allergies : '+o.site_allergy_comment:'',
        o.phone?'Tél. : '+o.phone:'',o.email?'E-mail : '+o.email:'',
        ...Object.entries(labels).map(([key,label])=>(details[key]||o[key])?label+' : '+(details[key]||o[key]):'')
      ].filter(Boolean).join('\n');
      deliveryAddress.textContent=text;deliveryAddress.style.display=text?'block':'none';
    }
    function restore(){moved.forEach(x=>{if(x.node&&x.card)x.card.appendChild(x.node)});moved=[]}
    function close(){previewId=null;restore();overlay.classList.remove('open');overlay.setAttribute('aria-hidden','true');actions.innerHTML=''}
    overlay.querySelector('.history-clean-close').onclick=close;overlay.addEventListener('click',e=>{if(e.target===overlay)close()});document.addEventListener('keydown',e=>{if(e.key==='Escape'&&overlay.classList.contains('open'))close()});

    window.viewOrder=function(id){
      const o=(window.ORDERS||ORDERS||[]).find(x=>String(x.id)===String(id));if(!o)return;
      previewId=String(id);showDeliveryAddress(o);
      function renderDetails(order){
        showDeliveryAddress(order);
        const arr=order.items||[];
        lines.innerHTML=arr.length?arr.map(i=>{
          const options=i.options_text||(Array.isArray(i.options)?i.options.map(x=>typeof x==='string'?x:(x?.name||x?.label||'')).filter(Boolean).join(' • '):'');
          return '<div class="history-clean-line"><div class="history-clean-line-top"><span>'+esc(i.qty+'× '+i.name)+'</span><span>'+euro(Number(i.unit_price||0)*Number(i.qty||0))+'</span></div>'+(options?'<div class="history-clean-opt">'+esc(options)+'</div>':'')+'</div>';
        }).join(''):'<div class="history-clean-empty">Aucun article</div>';
        total.textContent=euro(order.total);
      }
      fetch('/api/orders/'+encodeURIComponent(id),{cache:'no-store'}).then(async r=>{if(!r.ok)return;const d=await r.json();if(d.ok&&d.order&&previewId===String(id))renderDetails({...o,...d.order});}).catch(()=>{});
      restore();actions.innerHTML='';
      title.textContent=(typeof historyIdentity==='function'?historyIdentity(o):String(o.customer_name||'Commande'));
      sub.textContent=[dt(o.created_at),o.status,o.table_number?'Salle':o.ticket_type,channelLabel(o)].filter(Boolean).join(' · ');
      renderDetails(o);
      const mod=document.createElement('button');mod.type='button';mod.className='history-clean-modify';mod.textContent='Modifier';mod.onclick=function(){close();if(typeof editOrder==='function')editOrder(id)};actions.appendChild(mod);
      const clientTicket=document.createElement('button');clientTicket.type='button';clientTicket.className='history-clean-print-client';clientTicket.textContent='Ticket client';clientTicket.onclick=function(){if(typeof window.bechefaaPrintClient==='function')window.bechefaaPrintClient(id);else window.location.href='/impression/client/'+encodeURIComponent(id)};actions.appendChild(clientTicket);
      const kitchenTicket=document.createElement('button');kitchenTicket.type='button';kitchenTicket.className='history-clean-print-kitchen';kitchenTicket.textContent='Ticket cuisine';kitchenTicket.onclick=function(){if(typeof window.bechefaaPrintKitchen==='function')window.bechefaaPrintKitchen(id);else window.location.href='/impression/cuisine/'+encodeURIComponent(id)};actions.appendChild(kitchenTicket);
      const pack=document.createElement('button');pack.type='button';pack.className='history-clean-print-client';pack.textContent='Imprimer les 2 tickets';
      pack.onclick=async function(){
        if(pack.disabled)return;
        pack.disabled=true;
        try{
          if(typeof window.bechefaaPrintOrderPack==='function')await window.bechefaaPrintOrderPack(id);
          else window.location.href='/epson/print-order-pack/'+encodeURIComponent(id)+'?return_to=%2Fhistorique-modification';
        }catch(e){pack.textContent='Réessayer les 2 tickets';pack.title=e.message||'Impression indisponible';}
        finally{pack.disabled=false;}
      };
      actions.appendChild(pack);
      const card=[...document.querySelectorAll('#list .order')].find(c=>String(oid(c))===String(id));
      if(card){
        [...card.querySelectorAll(':scope > .p41-pay-btn,:scope > .p44-refund-action-btn')].forEach(node=>{moved.push({node,card});actions.appendChild(node)});
      }
      overlay.classList.add('open');overlay.setAttribute('aria-hidden','false');
    };

    if(typeof render==='function'&&!render.__historyCleanWrapped){
      const original=render;
      const wrapped=function(){const result=original.apply(this,arguments);setTimeout(decorateCards,0);return result};
      wrapped.__historyCleanWrapped=true;render=wrapped;
    }
    decorateCards();
    const list=document.getElementById('list');
    if(list){
      const warning=document.createElement('aside');
      warning.setAttribute('role','status');
      warning.className='history-deliveroo-reconciliation';
      warning.hidden=true;
      list.before(warning);
      let checking=false;
      async function refreshDeliverooWarning(){
        if(document.hidden||checking)return;
        checking=true;
        try{
          const reply=await fetch('/api/deliveroo/production-order-reconciliation',{cache:'no-store'});
          if(!reply.ok)return;
          const data=await reply.json();
          if(!data.ok||!Array.isArray(data.orders))return;
          const pending=data.orders.filter(order=>{
            if(order.result!=='accepted_without_ticket'||!Array.isArray(order.events))return false;
            const accepted=order.events.filter(event=>['accepted','confirmed'].includes(event.status));
            const timestamp=Date.parse(accepted[0]?.received_at);
            return Number.isFinite(timestamp)&&Date.now()-timestamp>=60000;
          });
          warning.hidden=!pending.length;
          if(!pending.length)return;
          const format=new Intl.DateTimeFormat('fr-FR',{hour:'2-digit',minute:'2-digit',timeZone:'Europe/Paris'});
          const times=pending.map(order=>format.format(new Date(order.first_notification)));
          const label=pending.length===1?'commande Deliveroo acceptée sans ticket':'commandes Deliveroo acceptées sans ticket';
          warning.textContent=pending.length+' '+label+' ('+times.join(', ')+'). Vérifiez les commandes dans Deliveroo.';
        }catch(e){}finally{checking=false;}
      }
      refreshDeliverooWarning();
      setInterval(refreshDeliverooWarning,60000);
      document.addEventListener('visibilitychange',refreshDeliverooWarning);
    }
    if(list)new MutationObserver(()=>setTimeout(decorateCards,0)).observe(list,{childList:true,subtree:true});
  });
})();
</script>
'''
        html = html.replace("</body>", addon + "</body>")

        response.set_data(html)
        response.headers['Cache-Control'] = 'no-store'
        response.content_length = len(response.get_data())
        return response


