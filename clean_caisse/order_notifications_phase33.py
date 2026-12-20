"""Phase 3.3 / Phase 6 — notifications des nouvelles commandes.

Correctif isolé : aucune écriture PostgreSQL, aucun changement de commande/ticket/TVA.
- Cuisine et Caisse utilisent des marqueurs de dernière commande distincts.
- Sur /pos, SITE et Uber Eats sont détectés ; Deliveroo conserve son bandeau dédié.
- Les commandes saisies directement en Caisse restent silencieuses sur /pos,
  mais déclenchent normalement la notification Cuisine après envoi.
- Le son Caisse et Cuisine est activé par défaut et se déverrouille automatiquement
  à la première interaction normale avec l'écran, sans bouton supplémentaire.
- La Cuisine ne mémorise que les commandes réellement au statut À préparer afin
  d'éviter de perdre le son si le polling voit l'ordre entre création et envoi cuisine.
- Activation et volume par écran et par marketplace sont pilotés depuis Administration.
"""
import time

from flask import jsonify, request
from .notification_settings_phase6 import register_notification_settings_phase6
from .notification_sound_policy_phase6 import SOUND_POLICY_JS


def register_order_notifications_phase33(app, db):
    register_notification_settings_phase6(app)

    @app.get("/api/pos/incoming-orders")
    def pos_incoming_orders():
        # Keep the till independent from the kitchen board and its display filters.
        cutoff = int(time.time() * 1000) - 2 * 60 * 60 * 1000
        with db() as conn:
            rows = conn.execute("""
                SELECT id,num,customer_name,source,sales_channel,status,payment_status,created_at,updated_at
                FROM caisse_orders
                WHERE sales_channel IN ('SITE','UBER_EATS')
                  AND status IN ('À préparer','En préparation','Prête')
                  AND updated_at >= %s
                ORDER BY updated_at DESC,num DESC
                LIMIT 100
            """, (cutoff,)).fetchall()
        response = jsonify(ok=True, orders=list(reversed(rows)))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.after_request
    def inject_order_notifications_phase33(response):
        if request.path not in ("/cuisine-preparation", "/pos", "/historique-modification", "/administration") or response.status_code != 200 or response.mimetype != "text/html":
            return response

        html = response.get_data(as_text=True)
        page = "kitchen" if request.path == "/cuisine-preparation" else "pos"
        addon = r'''
<style>
#phase6-site-order-notice{display:none;position:fixed;top:10px;left:50%;transform:translateX(-50%);z-index:2147483000;align-items:center;white-space:normal;max-width:calc(100vw - 24px);text-align:center;font-size:16px;font-weight:900;color:#111;background:#ffd21f;border:2px solid #fff3a6;border-radius:10px;padding:11px 16px;text-transform:uppercase;letter-spacing:.4px;box-shadow:0 10px 30px rgba(0,0,0,.45);pointer-events:auto;cursor:pointer}
#phase6-site-order-notice.show{display:inline-flex;animation:phase6SiteTextPulse .8s ease-in-out 4}
@keyframes phase6SiteTextPulse{0%,100%{filter:none}50%{filter:brightness(1.18);box-shadow:0 0 0 5px rgba(255,90,54,.28),0 12px 34px rgba(0,0,0,.5)}}
</style>
<script>
(function(){
 const PAGE='__PAGE__';
 __SOUND_POLICY__
 const SOUND_KEY='bechefaa_phase33_sound';
 function safeSet(key,value){try{localStorage.setItem(key,value)}catch(_){}}
 const PENDING_NOTICE='bechefaa_pending_notice_'+PAGE;
 const LAST_KEY='bechefaa_ready_notices_v5_'+PAGE;
 const PRINT_ENABLED=__PRINT_ENABLED__;
 let seen={};try{seen=JSON.parse(localStorage.getItem(LAST_KEY)||'{}')}catch(e){}
 if(!seen||typeof seen!=='object'||Array.isArray(seen))seen={};
 let pendingBeep=false,pendingSource='general';
 let audioCtx=null;
 let wanted=true;
 let unlocking=false;
 const alertSource=PAGE==='pos'?'site':'general';
 function soundAvailable(){
   const channels=PAGE==='pos'?['site','deliveroo','ubereats']:['general'];
   return channels.some(channel=>{const policy=notificationSoundPolicy(soundPreferences,PAGE,channel);return policy.enabled&&policy.volume>0;});
 }
 let soundPreferences={};
 safeSet(SOUND_KEY,'1');

 async function loadSoundSettings(){
   try{
     const r=await fetch('/api/notification-settings',{cache:'no-store'}),d=await r.json();
     if(!r.ok||!d||!d.ok)return;
     soundPreferences=d;
     updateButton();
   }catch(e){}
 }
 function getCtx(){
   try{
     const C=window.AudioContext||window.webkitAudioContext;if(!C)return null;
     if(!audioCtx||audioCtx.state==='closed')audioCtx=new C();
     return audioCtx;
   }catch(e){return null}
 }
 function isAudioReady(){return !!(audioCtx&&audioCtx.state==='running')}
 async function unlock(test){
   if(!soundAvailable()||unlocking)return isAudioReady();
   unlocking=true;
   const ctx=getCtx();
   if(!ctx){unlocking=false;return false}
   try{
     if(ctx.state!=='running'){
       const p=ctx.resume();
       if(p&&typeof p.then==='function')await Promise.race([p,new Promise(resolve=>setTimeout(resolve,1200))]);
     }
   }catch(e){}
   unlocking=false;
   if(ctx.state!=='running'){updateButton();return false}
   wanted=true;safeSet(SOUND_KEY,'1');updateButton();
   if(test||pendingBeep)beep(pendingBeep?pendingSource:alertSource);
   return true;
 }
 function tone(ctx,start,freq,duration,volume){
   const osc=ctx.createOscillator(),gain=ctx.createGain();
   osc.type='square';osc.frequency.setValueAtTime(freq,start);
   gain.gain.setValueAtTime(.001,start);
   gain.gain.exponentialRampToValueAtTime(Math.max(.001,volume),start+.015);
   gain.gain.setValueAtTime(Math.max(.001,volume),start+Math.max(.02,duration-.055));
   gain.gain.exponentialRampToValueAtTime(.001,start+duration);
   osc.connect(gain);gain.connect(ctx.destination);osc.start(start);osc.stop(start+duration+.02);
 }
 if(PAGE==='pos'){window.bechefaaNotifyDeliveroo=()=>beep('deliveroo');window.bechefaaNotifyUberEats=()=>beep('ubereats');}
 function beep(source='general'){
   try{
     const policy=notificationSoundPolicy(soundPreferences,PAGE,source);
     if(!policy.enabled||policy.volume<=0||!wanted)return;const ctx=getCtx();
     if(!ctx||ctx.state!=='running'){pendingBeep=true;pendingSource=source;updateButton();return;}
     pendingBeep=false;updateButton();
     const t=ctx.currentTime+.015,v=policy.volume;
     for(const [offset,frequency,duration,gain] of notificationSoundPattern(PAGE,policy.channel)){
       tone(ctx,t+offset,frequency,duration,v*gain);
     }
   }catch(e){}
 }
 function updateButton(){
   let button=document.getElementById('bechefaa-audio-wait');
   const policy=notificationSoundPolicy(soundPreferences,PAGE,pendingSource);
   if(!pendingBeep||isAudioReady()||!policy.enabled||policy.volume<=0){if(button)button.remove();return;}
   if(!button){button=document.createElement('button');button.id='bechefaa-audio-wait';button.type='button';button.style.cssText='position:fixed;bottom:14px;left:14px;z-index:2147483001;max-width:calc(100vw - 28px);padding:12px;background:#ffd21f;color:#111;border:2px solid white;border-radius:10px;font-weight:900';button.textContent='Alerte reçue — toucher pour activer le son';button.onclick=()=>unlock(true);document.body.appendChild(button);}
 }
 function installButton(){
   if(!__TEST_MODE__)return;
   const panel=document.createElement('section');
   panel.style.cssText='position:fixed;bottom:18px;left:18px;z-index:50001;background:white;color:#111;padding:16px;border:3px solid #d99a18;border-radius:12px;max-width:340px;box-shadow:0 4px 20px #0004';
   panel.innerHTML='<b>Test des alertes '+(PAGE==='pos'?'caisse':'cuisine')+'</b><p>Aucune commande enregistrée, aucun paiement, aucune impression.</p><button type="button">Simuler une arrivée</button> <button type="button">Fermer</button><p role="status"></p>';
   const buttons=panel.querySelectorAll('button'),status=panel.querySelector('[role="status"]');
   buttons[0].onclick=async function(){
     buttons[0].disabled=true;
     try{
       await unlock(false);await loadSoundSettings();
       const order={id:'notification-test-'+Date.now(),num:0,status:'À préparer',sales_channel:'SITE',customer_name:'TEST DES ALERTES',ticket_type:'À emporter',updated_at:Date.now()};
       const detected=inspect([order],{simulation:true});
       status.textContent=(detected?'Arrivée détectée. ':'Arrivée non détectée. ')+(notificationSoundPolicy(soundPreferences,PAGE,alertSource).enabled&&notificationSoundPolicy(soundPreferences,PAGE,alertSource).volume>0?(isAudioReady()?'Son déclenché : vérifiez que vous entendez le bip.':'Son bloqué par le navigateur. Touchez puis réessayez.'):'Son désactivé ou volume à zéro dans les réglages.');
     }catch(e){status.textContent='Test impossible : '+e.message}
     finally{buttons[0].disabled=false}
   };
   buttons[1].onclick=()=>panel.remove();document.body.appendChild(panel);
 }
 function unlockOnInteraction(){
   if(!soundAvailable()||isAudioReady()||unlocking)return;
   const ctx=getCtx();
   if(!ctx)return;
   try{
     const p=ctx.resume();
     if(p&&typeof p.then==='function'){
       p.then(()=>{wanted=true;safeSet(SOUND_KEY,'1');updateButton();if(pendingBeep)beep(pendingSource);}).catch(()=>updateButton());
     }else{
       wanted=true;safeSet(SOUND_KEY,'1');updateButton();
     }
   }catch(e){updateButton()}
 }
 ['pointerdown','mousedown','touchstart','click','keydown'].forEach(function(evt){
   document.addEventListener(evt,unlockOnInteraction,{capture:true,passive:evt!=='keydown'});
 });
 function retryUnlockIfAllowed(){
   try{
     if(soundAvailable()&&!isAudioReady()&&navigator.userActivation&&navigator.userActivation.hasBeenActive){
       unlock(false);
     }
   }catch(e){}
 }
 window.addEventListener('pageshow',retryUnlockIfAllowed);
 window.addEventListener('focus',retryUnlockIfAllowed);
 document.addEventListener('visibilitychange',function(){if(!document.hidden)retryUnlockIfAllowed();});

 function ensureSiteNotice(){
   if(PAGE!=='pos')return null;
   let el=document.getElementById('phase6-site-order-notice');if(el)return el;
   el=document.createElement('span');el.id='phase6-site-order-notice';el.setAttribute('role','button');el.setAttribute('aria-live','assertive');el.tabIndex=0;function dismiss(){el.classList.remove('show');try{sessionStorage.removeItem(PENDING_NOTICE)}catch(_){}}el.addEventListener('click',dismiss);el.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' ')dismiss();});document.body.appendChild(el);return el;
 }
 function showSiteNotice(order,simulation=false){
   if(PAGE!=='pos')return;
   const el=ensureSiteNotice();if(!el)return;
   const name=String(order.customer_name||'Client').trim();
   const mode=String(order.ticket_type||order.source||'').toLowerCase().includes('livraison')?'Livraison':'À emporter';
   const channelLabel=notificationChannel(order)==='ubereats'?'UBER EATS':'SITE';
   el.textContent=(simulation?'TEST — ':'⚡ NOUVELLE COMMANDE '+channelLabel+' — ')+name+' • '+mode;
   el.classList.remove('show');void el.offsetWidth;el.classList.add('show');
   if(!simulation){try{sessionStorage.setItem(PENDING_NOTICE,JSON.stringify({order:{id:order.id,customer_name:order.customer_name,ticket_type:order.ticket_type,sales_channel:order.sales_channel,source:order.source},at:Date.now()}))}catch(_){}}
 }

 const INCOMING_PRINT_KEY='bechefaa_site_prints_v2';
 let printing=false,directInFlight=false,printTimer=null;
 const SITE_ATTEMPT_KEY='bechefaa_site_print_attempt_v1';
 function readSiteAttempts(){
   try{
     const previous=sessionStorage.getItem(SITE_ATTEMPT_KEY);
     let saved=null;try{saved=localStorage.getItem(SITE_ATTEMPT_KEY)}catch(_){}
     const entries=new Map();
     for(const raw of [saved,previous]){
       const list=JSON.parse(raw||'[]');
       if(!Array.isArray(list))continue;
       for(const entry of list)if(entry?.id&&Date.now()-entry.at<2*60*60*1000){
         if(!entries.has(entry.id)||entry.at>=entries.get(entry.id).at)entries.set(entry.id,entry);
       }
     }
     return [...entries.values()].sort((a,b)=>a.at-b.at);
   }catch(_){return []}
 }
 function saveSiteAttempt(id, value){
   const list=readSiteAttempts().filter(x=>x.id!==id);
   if(value)list.push(value);
   const serialized=JSON.stringify(list.slice(-20));
   try{
     localStorage.setItem(SITE_ATTEMPT_KEY,serialized);
     sessionStorage.removeItem(SITE_ATTEMPT_KEY);
   }catch(_){try{sessionStorage.setItem(SITE_ATTEMPT_KEY,serialized)}catch(_){}}
 }
 function pendingSitePrintRecovery(){
   return readSiteAttempts().find(entry=>!entry.inFlight||Date.now()-entry.at>=20000);
 }
 function updateSitePrintRecovery(){
   if(!PRINT_ENABLED||PAGE!=='pos')return;
   const attempt=pendingSitePrintRecovery();
   let box=document.getElementById('bechefaa-site-print-recovery');
   const show=attempt&&attempt.id&&Date.now()-attempt.at<2*60*60*1000&&!printing;
   if(!show){if(box)box.hidden=true;return;}
   if(!box){
     box=document.createElement('button');box.type='button';box.id='bechefaa-site-print-recovery';
     box.style.cssText='position:fixed;right:12px;bottom:78px;max-width:90vw;z-index:2147482999;padding:12px;background:#ffe79e;color:#111;border:1px solid #886100;border-radius:8px;font-weight:bold';
     box.onclick=()=>{
       const current=pendingSitePrintRecovery();
       if(!current||printing)return;
       if(cashierBusy()){box.textContent='Terminez le panier avant de relancer les tickets';return;}
       if(!window.confirm('Les deux tickets sont-ils toujours manquants ?'))return;
       launchIncomingPack(current.id,true,current.num);
     };
     document.body.appendChild(box);
   }
   box.hidden=false;
   box.textContent='Impression site non confirmée — Relancer les 2 tickets'+(attempt.num?' #'+attempt.num:'');
 }
 if(PRINT_ENABLED&&PAGE==='pos'){
   const query=new URLSearchParams(window.location.search);
   if(query.get('site_print_order')&&query.get('epson')==='success')saveSiteAttempt(query.get('site_print_order'),null);
 }
 function launchIncomingPack(id, site, num, autoPaidSite=false, onlyDirect=false){
   if(typeof window.bechefaaPrintOrderPack!=='function'){
     return;
   }
   if(site)saveSiteAttempt(id,{id,num:num||readSiteAttempts().find(x=>x.id===id)?.num,at:Date.now(),inFlight:true});
   printing=true;
   directInFlight=autoPaidSite;
   const printed=printReservations();
   printed[id]=Date.now();safeSet(INCOMING_PRINT_KEY,JSON.stringify(printed));
   // Invoke synchronously so a manual retry retains its user gesture.
   try{
     Promise.resolve(window.bechefaaPrintOrderPack(id,{incomingSite:site,autoPaidSite,onlyDirect})).then(result=>{
       directInFlight=false;
       if(result==='direct-unavailable'){
         const reservations=printReservations();
         delete reservations[id];safeSet(INCOMING_PRINT_KEY,JSON.stringify(reservations));
         saveSiteAttempt(id,null);
         rememberDeferred(id);
         printing=false;
         updateSitePrintRecovery();
         return;
       }
       if(result!=='direct-confirmed')return;
       saveSiteAttempt(id,null);
       printing=false;
       updateSitePrintRecovery();
       poll();
     },onError);
   }catch(_){onError();}
   function onError(){
     directInFlight=false;
     const current=printReservations();
     if(!site){delete current[id];safeSet(INCOMING_PRINT_KEY,JSON.stringify(current));}
     else saveSiteAttempt(id,{id,num:num||readSiteAttempts().find(x=>x.id===id)?.num,at:Date.now()});
     printing=false;updateSitePrintRecovery();
     const el=ensureSiteNotice();if(el){el.textContent='Impression impossible — commande conservée';el.classList.add('show');}
   }
 }
 const DEFERRED_KEY='bechefaa_deferred_incoming_v2';
 let deferred={};
 try{deferred=JSON.parse(sessionStorage.getItem(DEFERRED_KEY)||'{}')||{}}catch(_){}
 function rememberDeferred(id){
   const now=Date.now();
   for(const key of Object.keys(deferred))if(now-Number(deferred[key])>=2*60*60*1000)delete deferred[key];
   deferred[id]=now;
   try{sessionStorage.setItem(DEFERRED_KEY,JSON.stringify(deferred))}catch(_){}
 }
 function cashierBusy(){
   return (typeof ORDER!=='undefined'&&Array.isArray(ORDER)&&ORDER.length>0)
     || (typeof SAVE_IN_FLIGHT!=='undefined'&&!!SAVE_IN_FLIGHT)
     || (typeof LAST_SAVED_ORDER!=='undefined'&&!!LAST_SAVED_ORDER?.id
         && !['À préparer','En préparation','Prête','Terminée','Annulée'].includes(LAST_SAVED_ORDER.status))
     || !!window.bechefaaPendingEdit?.isEditing()
     || !!document.querySelector?.('.pos-final-options-overlay.open');
 }
 function printReservations(){
   try{return JSON.parse(localStorage.getItem(INCOMING_PRINT_KEY)||'{}')||{}}
   catch(e){return {}}
 }
 function incomingPrintEnabled(order){
   const channel=notificationChannel(order);
   return channel==='site'||(['deliveroo','ubereats'].includes(channel)&&soundPreferences.auto_print_enabled===true);
 }
 function canPrintWhileBusy(order){
   return notificationChannel(order)==='site'&&order.payment_status==='PAYÉE'
     &&window.bechefaaSiteDirectPrintReady?.()===true;
 }
 function autoPrintIncomingOrder(order){
   if(!PRINT_ENABLED||PAGE!=='pos'||document.hidden||!/Android/i.test(navigator.userAgent||'')||!order||!order.id||printing)return;
   if(!incomingPrintEnabled(order))return;
   const printed=printReservations();
   if(printed[order.id])return;
   const busy=cashierBusy();
   if(busy&&!canPrintWhileBusy(order)){rememberDeferred(order.id);return;}
   const site=notificationChannel(order)==='site';
   launchIncomingPack(order.id,site,order.num,site&&order.payment_status==='PAYÉE',busy);
 }

 function queueIncomingPrints(orders){
   if(!PRINT_ENABLED||PAGE!=='pos'||document.hidden||printing||printTimer)return;
   updateSitePrintRecovery();
   const now=Date.now(),printed=printReservations();
   const candidates=orders.filter(order=>{
     const ts=Number(order.updated_at||order.created_at||0);
     return !printed[order.id]&&incomingPrintEnabled(order)
       &&(String(order.status||'').trim()==='À préparer'
         ||(notificationChannel(order)==='site'&&String(order.status||'').trim()==='En préparation'))
       &&(Boolean(deferred[order.id]&&now-deferred[order.id]<2*60*60*1000)
         ||(ts>0&&now-ts>=-60000&&now-ts<10*60*1000));
   }).sort((a,b)=>Number(a.num)-Number(b.num));
   if(!candidates.length)return;
   if(cashierBusy()){
     for(const order of candidates)if(!canPrintWhileBusy(order))rememberDeferred(order.id);
     if(!candidates.some(canPrintWhileBusy)){
       // Only probe the printer, never hand off to Android over an active cart.
       if(candidates.some(o=>notificationChannel(o)==='site'&&o.payment_status==='PAYÉE')){
         window.bechefaaPrepareSiteDirectPrint?.();
       }
       return;
     }
   }
   printTimer=setTimeout(()=>{
     printTimer=null;
     for(const order of candidates){
       autoPrintIncomingOrder(order);
       if(printing)break;
     }
   },1200);
 }
 if(PRINT_ENABLED&&PAGE==='pos'){
   window.bechefaaPrintIncomingDeliveroo=orders=>queueIncomingPrints(
     orders.filter(order=>notificationChannel(order)==='deliveroo')
   );
 }

 function inspect(orders,{simulation=false}={}){
   const known=simulation?{}:seen;
   const active=(orders||[]).filter(o=>o.id&&['À préparer','En préparation','Prête','Terminée'].includes(String(o.status||'').trim()));
   const eligible=PAGE==='pos'?active.filter(o=>['site','ubereats'].includes(notificationChannel(o))):active.filter(o=>String(o.status||'').trim()==='À préparer');
   const fresh=[];
   for(const order of eligible){
     if(known[order.id])continue;
     const ts=Number(order.updated_at||order.created_at||0);
     if(ts>0&&Date.now()-ts>=-60000&&Date.now()-ts<10*60*1000)fresh.push(order);
     known[order.id]=Date.now();
   }
   // Track identities only after kitchen admission: order numbers need not arrive in order.
   if(!simulation){
     const entries=Object.entries(known).sort((a,b)=>b[1]-a[1]).slice(0,500);
     seen=Object.fromEntries(entries);safeSet(LAST_KEY,JSON.stringify(seen));
   }
   if(fresh.length){
     if(PAGE==='pos')showSiteNotice(fresh[fresh.length-1],simulation);
     const audible=fresh.map(order=>notificationSoundPolicy(soundPreferences,PAGE,notificationChannel(order)))
       .filter(policy=>policy.enabled&&policy.volume>0).sort((a,b)=>b.volume-a.volume);
     if(audible.length)beep(audible[0].channel);
   }
   if(PRINT_ENABLED&&!simulation)queueIncomingPrints(eligible);
   return fresh.length;
 }
 let pollBusy=false,connectionFailures=0,connectionFailureSince=0;
 function connectionRecovered(){
   connectionFailures=0;connectionFailureSince=0;
   const warning=document.getElementById('bechefaa-alert-connection');if(warning)warning.remove();
 }
 function connectionFailed(){
   connectionFailures++;
   if(connectionFailures===1)connectionFailureSince=Date.now();
   // A single failed request does not mean that alerts have stopped.
   if(connectionFailures<3||Date.now()-connectionFailureSince<8000)return;
   let warning=document.getElementById('bechefaa-alert-connection');
   if(!warning){warning=document.createElement('div');warning.id='bechefaa-alert-connection';warning.setAttribute('role','status');warning.style.cssText='position:fixed;bottom:60px;left:14px;z-index:2147483001;background:#991b1b;color:white;padding:10px;border-radius:8px;max-width:90vw';document.body.appendChild(warning);}
   warning.textContent='Connexion aux alertes interrompue — reconnexion automatique…';
 }
 async function poll(){
   if(pollBusy)return;pollBusy=true;
   const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),10000);
   let orders;
   try{
     const endpoint=PAGE==='kitchen'?'/api/kitchen/orders':'/api/pos/incoming-orders';
     const r=await fetch(endpoint,{cache:'no-store',signal:controller.signal}),d=await r.json();
     if(!r.ok||!d||!d.ok||!Array.isArray(d.orders))throw Error('Alertes indisponibles');
     orders=d.orders;connectionRecovered();
   }catch(e){connectionFailed();}
   finally{clearTimeout(timer);pollBusy=false;}
   // Rendering errors must not be reported as a lost server connection.
   if(orders){try{inspect(orders);}catch(e){console.error('Affichage des alertes impossible',e);}}
 }
 function resumeAlerts(){if(document.hidden)return;if(!directInFlight)printing=false;retryUnlockIfAllowed();loadSoundSettings();poll();}
 window.addEventListener('bechefaa:print-return',resumeAlerts);
 window.addEventListener('pageshow',resumeAlerts);
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)resumeAlerts();});
 try{const pending=JSON.parse(sessionStorage.getItem(PENDING_NOTICE)||'null');if(pending&&pending.order&&Date.now()-pending.at<15*60*1000){showSiteNotice(pending.order);pendingBeep=true;pendingSource=notificationChannel(pending.order);updateButton();}}catch(_){}

 installButton();ensureSiteNotice();loadSoundSettings();poll();setInterval(poll,4000);setInterval(loadSoundSettings,10000);
})();
</script>
'''.replace('__SOUND_POLICY__', SOUND_POLICY_JS).replace('__PAGE__', page).replace('__PRINT_ENABLED__', 'true' if request.path == '/pos' else 'false').replace('__TEST_MODE__', 'true' if request.args.get('test_notifications') == '1' else 'false')
        html = html.replace("</body>", addon + "</body>")
        response.set_data(html)
        response.content_length = len(response.get_data())
        return response


