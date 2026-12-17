const {readFileSync}=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=readFileSync('clean_caisse/history_identity_phase44.py','utf8');
const script=src.match(/<script id="history-clean-script-phase5">([\s\S]*?)<\/script>/)[1];
const node=()=>({style:{},classList:{add(){},remove(){}},setAttribute(){},addEventListener(){},appendChild(){},insertAdjacentElement(_,target){this.after=target},querySelector(){return node()}});
const nodes=Object.fromEntries(['overlay','title','sub','lines','total','actions'].map(k=>['history-clean-'+k,node()]));
const window={ORDERS:[{id:'one',source:'EMPORTER',total:25,items:[]},{id:'two',source:'LIVRAISON',items:[]}]};
const calls=[];
const ctx={window,esc:s=>String(s).replace(/</g,'&lt;'), document:{readyState:'complete',getElementById:id=>nodes[id],createElement:node,querySelectorAll:()=>[],addEventListener(){}},
  fetch:url=>new Promise(resolve=>calls.push({url,resolve})),console,Date};
vm.runInNewContext(src.match(/helper = r'''([\s\S]*?)'''/)[1]+script,ctx);
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 window.viewOrder('one');
 calls[0].resolve({ok:true,json:async()=>({ok:true,order:{phone:'0102030405',email:'client@example.org',total:19,items:[{qty:1,name:'Burger',unit_price:19,options:[{name:'Sans oignons'}]}]}})});
 await flush();
 const contact=nodes['history-clean-title'].after;
 assert.match(contact.textContent,/0102030405/);assert.match(contact.textContent,/client@example.org/);
 assert.match(nodes['history-clean-lines'].innerHTML,/Sans oignons/);
 window.viewOrder('one');window.viewOrder('two');
 calls[2].resolve({ok:true,json:async()=>({ok:true,order:{address:'12 rue Exemple',postal_code:'94120',city:'Fontenay',delivery_details:{door_code:'1234',instructions:'Sonner'}}})});
 calls[1].resolve({ok:true,json:async()=>({ok:true,order:{phone:'NE DOIT PAS APPARAÎTRE'}})});
 await flush();
 assert.match(contact.textContent,/12 rue Exemple/);assert.match(contact.textContent,/1234/);assert.match(contact.textContent,/Sonner/);
 assert.doesNotMatch(contact.textContent,/NE DOIT PAS/);
 console.log('Aperçu : coordonnées, articles, options et absence de mélange entre commandes.');
})().catch(err=>{console.error(err);process.exitCode=1;});
