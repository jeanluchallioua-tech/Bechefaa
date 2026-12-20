"""Display-only pricing of uniformly priced sauce groups in the POS."""

OPTION_GROUP_PRICE_DISPLAY_JS = r"""
function uniformSaucePrice(title, prices){
  const label=String(title||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').trim().toLowerCase().replace(/\s+/g,' ');
  if(!/^(?:choix des )?sauces? supplementaires?$/.test(label)||!prices.length)return '';
  const amount=prices[0];
  if(!Number.isFinite(amount)||amount<=0||!prices.every(value=>value===amount))return '';
  const cents=Math.round(amount*100);
  if(!cents||Math.abs(cents/100-amount)>1e-8)return '';
  return ' · +'+new Intl.NumberFormat('fr-FR',{minimumFractionDigits:cents%100?2:0,maximumFractionDigits:2}).format(cents/100)+' € chacune';
}
"""
