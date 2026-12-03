"""Shared volume calculation for admin previews and actual order alerts."""
SOUND_POLICY_JS = r'''
function notificationChannel(value){
 const raw=value&&typeof value==='object'?(value.sales_channel||value.source||''):value;
 const text=String(raw||'').toUpperCase().replace(/[\s_-]/g,'');
 if(text.includes('DELIVEROO'))return 'deliveroo';
 if(text==='UBER'||text.includes('UBEREATS'))return 'ubereats';
 if(text.includes('SITE')||text==='WEB'||text==='WIX')return 'site';
 return 'general';
}
function notificationSoundPolicy(settings,page,source='general'){
 const percent=(value,fallback)=>{if(value===undefined||value===null)return fallback/100;const n=Number(value);return Number.isFinite(n)?Math.max(0,Math.min(100,n))/100:fallback/100;};
 const screen=page==='kitchen'?'kitchen':'pos',channel=notificationChannel(source);
 const settingsKey=screen==='kitchen'?'kitchen':({deliveroo:'deliveroo',ubereats:'ubereats',site:'pos'})[channel];
 // The persisted pos fields now control the site sound.
 const fallback=settingsKey==='deliveroo'||settingsKey==='ubereats'?100:82;
 return {enabled:!!settingsKey&&settings[settingsKey+'_enabled']!==false,
  volume:settingsKey?percent(settings[settingsKey+'_volume'],fallback):0,channel};
}
function notificationSoundPattern(page,channel){
 const kitchen=[[0,920,.22,.88],[.28,1080,.22,.95],[.56,920,.30,1]];
 if(page==='kitchen')return kitchen;
 return ({
  site:[[0,660,.19,.88],[.24,880,.28,1]],
  deliveroo:[[0,1100,.15,.88],[.20,1100,.15,.95],[.40,830,.30,1]],
  ubereats:[[0,520,.15,.88],[.20,690,.15,.95],[.40,920,.30,1]],
 })[channel]||[];
}
'''
