'use strict';
const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
const policy=fs.readFileSync('clean_caisse/notification_sound_policy_phase6.py','utf8').match(/SOUND_POLICY_JS = r'''([\s\S]*?)'''/)[1];
const raw=fs.readFileSync('clean_caisse/order_notifications_phase33.py','utf8').match(/addon = r'''([\s\S]*?)'''/)[1].match(/<script>([\s\S]*?)<\/script>/)[1];
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function approx(actual,expected){assert.ok(Math.abs(actual-expected)<1e-8,`${actual} != ${expected}`);}
class Element{
 constructor(tag){this.tag=tag;this.children=[];this.style={};this.textContent='';this.id='';this.attributes={};this.handlers={};this.classList={add(){},remove(){}};}
 appendChild(el){el.parent=this;this.children.push(el);return el;}
 setAttribute(k,v){this.attributes[k]=v;}
 addEventListener(k,v){this.handlers[k]=v;}
 remove(){if(this.parent)this.parent.children=this.parent.children.filter(child=>child!==this);}
}
function find(node,id){if(node.id===id)return node;for(const child of node.children){const result=find(child,id);if(result)return result;}return null;}
async function runtime(page,prefs,incoming=[]){
 const body=new Element('body'),cart=new Element('div');cart.id='cart';cart.textContent='Burger en cours';body.appendChild(cart);
 const calls=[],peaks=[],prints=[],timers=[];let oscillators=0;
 class Audio{
  constructor(){this.state='running';this.currentTime=0;this.destination={};}
  async resume(){this.state='running';}
  createOscillator(){oscillators++;return {type:'',frequency:{setValueAtTime(){}},connect(){},start(){},stop(){}};}
  createGain(){return{gain:{setValueAtTime(){},exponentialRampToValueAtTime(value){peaks.push(value);}},connect(){}};}
 }
 const storage=()=>{const data=new Map();return{getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,String(v)),removeItem:k=>data.delete(k)}};
 const context={console,Date,URLSearchParams,AbortController,Promise,localStorage:storage(),sessionStorage:storage(),navigator:{userAgent:'Android',userActivation:{hasBeenActive:true}},
 document:{body,hidden:false,getElementById:id=>find(body,id),createElement:tag=>new Element(tag),addEventListener(){}},
 window:{location:{search:""},confirm:()=>true,AudioContext:Audio,addEventListener(){},bechefaaPrintOrderPack:id=>{prints.push(id);return Promise.resolve();}},
 setTimeout:(fn,delay)=>{const timer={fn,delay};timers.push(timer);return timer;},clearTimeout(){},setInterval(){},
 fetch:async(url,options)=>{calls.push({url,options});return{ok:true,json:async()=>url==='/api/notification-settings'?{ok:true,...prefs}:{ok:true,orders:url==='/api/pos/incoming-orders'?incoming:[]}};}};
 const code=raw.replace('__SOUND_POLICY__',policy).replace('__PAGE__',page).replace('__PRINT_ENABLED__',page==='pos'?'true':'false').replace('__TEST_MODE__','false')
  .replace('\n})();','\nwindow.testAccess={inspect,loadSoundSettings,unlock,resumeAlerts,updateSitePrintRecovery};\n})();');
 vm.runInNewContext(code,context);await flush();await context.window.testAccess.unlock(false);
 return{context,body,cart,calls,peaks,prints,timers,get oscillators(){return oscillators;},access:context.window.testAccess};
}
function order(id,channel){return{id,sales_channel:channel,status:'À préparer',customer_name:'Test',ticket_type:'Livraison',created_at:Date.now(),updated_at:Date.now()};}
(async()=>{
 const pctx={};vm.runInNewContext(policy,pctx);
 const prefs={pos_enabled:true,pos_volume:80,kitchen_enabled:true,kitchen_volume:60,deliveroo_enabled:true,deliveroo_volume:25,ubereats_enabled:true,ubereats_volume:50,auto_print_enabled:true};
 approx(pctx.notificationSoundPolicy(prefs,'pos','DELIVEROO').volume,.25);
 approx(pctx.notificationSoundPolicy(prefs,'kitchen','Livraison Uber Eats').volume,.6);
 approx(pctx.notificationSoundPolicy(prefs,'pos','SITE').volume,.8);
 approx(pctx.notificationSoundPolicy({pos_volume:75},'pos','UBER_EATS').volume,1);
 assert.equal(pctx.notificationSoundPolicy({...prefs,deliveroo_enabled:false},'kitchen','Deliveroo').enabled,true);
 assert.equal(pctx.notificationSoundPolicy({...prefs,kitchen_enabled:false},'kitchen','Uber Eats').enabled,false);
 approx(pctx.notificationSoundPolicy({...prefs,ubereats_volume:0},'pos','UberEats').volume,0);
 const channels=['site','deliveroo','ubereats'];
 assert.equal(new Set(channels.map(channel=>JSON.stringify(pctx.notificationSoundPattern('pos',channel)))).size,3);
 assert.equal(pctx.notificationSoundPolicy(prefs,'pos','RESTO').enabled,false);
 assert.equal(pctx.notificationSoundPolicy({...prefs,pos_enabled:false},'pos','DELIVEROO').enabled,true);
 const live = await runtime('pos', {...prefs, auto_print_enabled:false},
   [{...order('site-live','SITE'),payment_status:'PAYÉE'}]);
 let paidOptions;
 live.context.window.bechefaaPrintOrderPack=(id,options)=>{
   live.prints.push(id);paidOptions=options;return Promise.resolve('direct-confirmed');
 };
 live.context.ORDER=[{name:'Burger'}];
 live.context.window.bechefaaSiteDirectPrintReady=()=>true;
 assert.ok(live.calls.some(x=>x.url==='/api/pos/incoming-orders'));
 assert.match(find(live.body,'phase6-site-order-notice').textContent,/NOUVELLE COMMANDE SITE/);
 live.timers.find(timer=>timer.delay===1200).fn();
 assert.deepEqual(live.prints,['site-live']);
 assert.equal(paidOptions.autoPaidSite,true);
 assert.equal(paidOptions.onlyDirect,true);
 assert.equal(live.context.ORDER[0].name,'Burger');
 await flush();
 assert.equal(find(live.body,'bechefaa-site-print-recovery'),null,'a confirmed direct print does not require a retry');
 const busyArrival=await runtime('pos',{...prefs,auto_print_enabled:false});
 const paidWaiting={...order('site-before-ready','SITE'),payment_status:'PAYÉE'};
 busyArrival.context.ORDER=[{name:'Burger'}];
 let probes=0,ready=false;
 busyArrival.context.window.bechefaaSiteDirectPrintReady=()=>ready;
 busyArrival.context.window.bechefaaPrepareSiteDirectPrint=()=>{probes++;ready=true;};
 busyArrival.access.inspect([paidWaiting]);
 assert.equal(probes,1);
 assert.equal(busyArrival.prints.length,0);
 busyArrival.access.inspect([paidWaiting]);
 busyArrival.timers.filter(timer=>timer.delay===1200).at(-1).fn();
 assert.deepEqual(busyArrival.prints,['site-before-ready']);
 assert.equal(busyArrival.context.ORDER[0].name,'Burger');
 const withoutPrint=await runtime('pos',{...prefs,auto_print_enabled:false});
 withoutPrint.access.inspect([order('uber-no-print','UBER_EATS')]);
 withoutPrint.context.window.bechefaaPrintIncomingDeliveroo([order('roo-no-print','DELIVEROO')]);
 assert.equal(withoutPrint.timers.filter(timer=>timer.delay===1200).length,0);
 assert.equal(withoutPrint.oscillators,3,'muting printing must preserve the Uber Eats alert');
 withoutPrint.access.inspect([order('site-print','SITE')]);
 withoutPrint.timers.filter(timer=>timer.delay===1200).at(-1).fn();
 await flush();
 assert.deepEqual(withoutPrint.prints,['site-print']);
 const deferred=await runtime('pos',{...prefs,auto_print_enabled:false});
 const siteOrder=order('site-deferred','SITE');
 deferred.access.inspect([siteOrder]);
 deferred.context.ORDER=[{name:'Burger'}];
 deferred.timers.filter(timer=>timer.delay===1200).at(-1).fn();
 await flush();
 assert.deepEqual(deferred.prints,[]);
 assert.equal(deferred.context.ORDER[0].name,'Burger');
 deferred.context.ORDER=[];
 siteOrder.updated_at=Date.now()-11*60*1000;
 deferred.access.inspect([siteOrder]);
 deferred.timers.filter(timer=>timer.delay===1200).at(-1).fn();
 await flush();
 assert.deepEqual(deferred.prints,['site-deferred']);
 const onPrep=await runtime('pos',{...prefs,auto_print_enabled:false});
 const started={...order('site-in-prep','SITE'),status:'En préparation'};
 let tracked;
 onPrep.context.window.bechefaaPrintOrderPack=(id,options)=>{onPrep.prints.push(id);tracked=options;return Promise.reject(Error('Epson unavailable'));};
 onPrep.context.LAST_SAVED_ORDER={id:'old-local',status:'Terminée'};
 onPrep.access.inspect([started]);
 onPrep.timers.filter(timer=>timer.delay===1200).at(-1).fn();
 await flush();
 assert.deepEqual(onPrep.prints,['site-in-prep']);
 assert.equal(tracked.incomingSite,true);
 const retry=find(onPrep.body,'bechefaa-site-print-recovery');
 assert.match(retry.textContent,/Relancer les 2 tickets/);
 const remembered=JSON.parse(onPrep.context.localStorage.getItem('bechefaa_site_print_attempt_v1'));
 assert.equal(remembered[0].id,'site-in-prep','failed Site prints must remain recoverable after the POS is closed');
 const reopened=await runtime('pos',{...prefs,auto_print_enabled:false});
 reopened.context.localStorage.setItem('bechefaa_site_print_attempt_v1',JSON.stringify(remembered));
 reopened.access.updateSitePrintRecovery();
 assert.match(find(reopened.body,'bechefaa-site-print-recovery').textContent,/Relancer les 2 tickets/);
 assert.equal(reopened.prints.length,0,'recovery does not reprint an unconfirmed ticket automatically');
 onPrep.context.ORDER=[{name:'Burger'}];retry.onclick();
 assert.equal(onPrep.prints.length,1,'retry must protect the order being entered');
 onPrep.context.ORDER=[];retry.onclick();
 assert.equal(onPrep.prints.length,2,'cashier retry launches the same order');
 await flush();
 const pos=await runtime('pos',prefs);
 pos.context.window.bechefaaNotifyDeliveroo();assert.equal(pos.oscillators,3);approx(Math.max(...pos.peaks),.25);
 pos.peaks.length=0;pos.context.window.bechefaaNotifyUberEats();assert.equal(pos.oscillators,6);approx(Math.max(...pos.peaks),.5);
 prefs.deliveroo_enabled=false;await pos.access.loadSoundSettings();pos.context.window.bechefaaNotifyDeliveroo();assert.equal(pos.oscillators,6,'disabled Deliveroo must remain silent');
 pos.peaks.length=0;pos.access.inspect([order('uber-1','UBER_EATS')]);assert.equal(pos.oscillators,9);approx(Math.max(...pos.peaks),.5);
 assert.match(find(pos.body,'phase6-site-order-notice').textContent,/UBER EATS/);
 assert.equal(pos.timers.filter(timer=>timer.delay===1200).length,1);
 pos.peaks.length=0;pos.access.inspect([order('uber-1','UBER_EATS'),order('site-1','SITE')]);approx(Math.max(...pos.peaks),.8);
 for(const timer of pos.timers.filter(timer=>timer.delay===1200))timer.fn();
 await flush();
 assert.deepEqual(pos.prints,['uber-1']);
 await pos.access.resumeAlerts();
 pos.access.inspect([order('uber-1','UBER_EATS'),order('site-1','SITE')]);
 pos.timers.filter(timer=>timer.delay===1200).at(-1).fn();
 await flush();
 assert.deepEqual(pos.prints,['uber-1','site-1']);
 pos.access.resumeAlerts();
 pos.context.window.bechefaaPrintIncomingDeliveroo([order('roo-1','DELIVEROO')]);
 pos.timers.filter(timer=>timer.delay===1200).at(-1).fn();
 await flush();
 assert.deepEqual(pos.prints,['uber-1','site-1','roo-1']);
 pos.access.resumeAlerts();
 const timerCount=pos.timers.filter(timer=>timer.delay===1200).length;
 pos.context.window.bechefaaPrintIncomingDeliveroo([order('roo-1','DELIVEROO')]);
 assert.equal(pos.timers.filter(timer=>timer.delay===1200).length,timerCount,'same Deliveroo order must not print twice');
 assert.equal(pos.cart.textContent,'Burger en cours');
 const kitchen=await runtime('kitchen',{...prefs,deliveroo_enabled:true});
 kitchen.access.inspect([order('roo-1','DELIVEROO')]);assert.equal(kitchen.oscillators,3);approx(Math.max(...kitchen.peaks),.6);
 kitchen.peaks.length=0;kitchen.access.inspect([order('roo-1','DELIVEROO'),order('uber-2','UBER EATS')]);assert.equal(kitchen.oscillators,6);approx(Math.max(...kitchen.peaks),.6);
 kitchen.access.inspect([order('roo-1','DELIVEROO'),order('uber-2','UBER EATS')]);assert.equal(kitchen.oscillators,6,'same order must not sound twice');
 const muted=await runtime('kitchen',{...prefs,ubereats_enabled:false});muted.access.inspect([order('muted-uber','UBEREATS')]);assert.equal(muted.oscillators,3);
 assert.deepEqual(kitchen.prints,[]);
 console.log('Marketplace notification policies, live hooks, channel muting, kitchen alerts, cart preservation and incoming marketplace printing passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
