/* SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Human Holonomic Atlas research viewer
Data under CC BY 4.0. Morin et al. doi:10.1038/s41598-020-73684-y, Ley et al. doi:10.3390/s19071707. */
(()=>{
 const model={"human":{"0":[0.0136,4,0.991,16],"1":[0.0051,10,0.831,16],"2":[0.0062,8,0.764,16],"3":[0.0095,5,0.997,16]},"temp":{"12":[[0.0057,9,0.985,16],[0.0085,6,0.998,16],null],"22":[[0.0048,11,0.962,16],[0.008,6,0.964,16],[0.0034,15,0.904,16]],"32":[[0.0054,9,0.996,16],[0.0072,7,0.99,16],[0.0027,18,0.836,16]],"42":[[0.0044,12,0.993,16],[0.0074,7,0.999,16],[0.0033,15,0.997,6]],"52":[[0.0034,15,0.946,16],null,[0.0026,19,0.903,6]],"72":[[0.0046,11,0.978,16],null,[0.0025,20,0.984,6]]},"thermal":{"Liver":[0.2,[[0.0006634,-0.1427,10.61],[0.0008595,-0.1616,46.1],[2.693,-0.3705,17.12],[0.0,0.0,6000.0],[0.1259,-18.83,955.8],[-0.0436,6.603,107.6]]],"Muscle":[0.18,[[0.001047,-0.1675,9.513],[0.001495,-0.2068,56.33],[2.651,-0.3266,15.07],[0.0,0.0,7000.0],[0.1053,-11.89,606.8],[0.214,-5.352,437.5]]],"Fat":[0.4,[[8.45e-05,-0.0221,3.789],[0.0002014,-0.0356,4.679],[1.163,-0.2815,19.74],[0.0,-0.0002,15.0],[0.0779,-9.398,299.5],[0.0043,0.5504,18.5]]],"Blood":[0.1,[[0.0002158,-0.1399,8.362],[0.0004829,-0.1652,60.96],[2.865,-0.3479,14.84],[0.0,0.0,5200.0],[0.0712,-8.314,339.2],[0.1434,-3.063,540.6]]]}};
 const $=id=>document.getElementById(id),set=(id,text)=>$(id).textContent=text;
 const humanMethods=['HP conductance · 300 kHz','NE conductance · 315 kHz','NE impedance · 1 kHz','NE MIX index'];
 const animalMethods=['4E conductance · 251 kHz','4E resistance · 1 kHz','4E MIX index'];
 const options=(id,items)=>$(id).replaceChildren(...items.map((item,i)=>new Option(item,i)));
 const modeButtons=['kinetics','dielectric','personal'];
 let mode=0;
 function panel(n){
  if(mode===2&&n!==2)clear();
  mode=n;
  modeButtons.forEach((k,i)=>$(k).setAttribute('aria-pressed',String(i===n)));
  $('study').hidden=n===2;$('localPanel').hidden=n!==2;
  $('skinSetup').hidden=$('skinRef').hidden=n!==0;
  $('thermalSetup').hidden=$('tempRef').hidden=n!==1;
  render();
 }
 function prep(){
  const pig=$('specimenKind').selectedIndex===1;
  options('signalKind',pig?animalMethods:humanMethods);
  $('bathLabel').hidden=!pig;
  set('protocol',pig?'Four-electrode measurements on isolated pig skin membranes. Only published temperature and method combinations have fitted curves.':'Four participants. Three regions on each left inner forearm. Temperature was not a variable in these human fits.');
  render();
 }
 const fmt=v=>Number(v.toPrecision(5)).toString();
 function chart(fn,lo,hi,x,label,unit){
  const svg=$('fitPlot');svg.replaceChildren();
  const ys=Array.from({length:101},(_,i)=>fn(lo+(hi-lo)*i/100));
  const top=mode===0?100:Math.max(...ys)*1.02;
  const bottom=mode===0?0:Math.min(...ys)*.98;
  const py=y=>210-180*(y-bottom)/(top-bottom);
  const px=v=>88+(v-lo)/(hi-lo)*390;
  function draw(tag,attrs,text){
   const el=document.createElementNS(svg.namespaceURI,tag);
   for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
   if(text!==undefined)el.textContent=text;
   svg.append(el);
  }
  const ink={fill:'#bdd3db','font-size':17};
  for(let i=0;i<=4;i++){
   const v=bottom+(top-bottom)*i/4,z=lo+(hi-lo)*i/4;
   draw('line',{x1:88,x2:478,y1:py(v),y2:py(v),stroke:'#36535b'});
   draw('text',{...ink,x:79,y:py(v)+5,'text-anchor':'end'},Number(v.toPrecision(4)));
   draw('text',{...ink,x:px(z),y:240,'text-anchor':'middle'},fmt(z));
  }
  draw('polyline',{points:ys.map((v,i)=>(88+3.9*i)+','+py(v)).join(' '),stroke:'#72e8ce','stroke-width':3,fill:'none'});
  draw('line',{x1:px(x),x2:px(x),y1:30,y2:210,stroke:'#ffc98c','stroke-dasharray':'5 5'});
  draw('circle',{cx:px(x),cy:py(fn(x)),r:6,fill:'#ffc98c'});
  set('fitAxis',label);set('fitValue',fmt(fn(x))+unit);
  svg.setAttribute('aria-label',label+' '+x+', '+$('fitLabel').textContent+' '+$('fitValue').textContent);
 }
 function skin(){
  const pig=$('specimenKind').selectedIndex===1;
  const k=$('signalKind').selectedIndex;
  const fit=pig?model.temp[$('bath').value][k]:model.human[k];
  set('fitLabel','Modelled fraction of initial electrical change');
  set('caution','The fraction describes progress toward a fitted electrical endpoint. It is not a percentage of body water. Laboratory temperatures are not recommendations for skin exposure.');
  $('elapsed').disabled=!fit;
  if(!fit){
   set('timeLabel','—');set('fitValue','No published fit');set('fitAxis','');
   set('fitNote','Choose another method or study temperature. No interpolation was applied.');
   $('fitPlot').replaceChildren();$('fitPlot').setAttribute('hidden','');$('fitPlot').removeAttribute('aria-label');
   return;
  }
  $('fitPlot').removeAttribute('hidden');
  const [rate,reported,r2,end]=fit;
  $('elapsed').max=end;
  const t=+$('elapsed').value;
  set('timeLabel',t+' min');
  chart(v=>-100*Math.expm1(-rate*v*60),0,end,t,'Elapsed time · min',' %');
  set('fitNote','k = '+rate+' s⁻¹ · R² = '+r2+' · Fit window 0–'+end+' min. Reported time to 95% is '+reported+' min'+(reported>end?' (outside the fit window).':'.'));
 }
 function thermal(){
  const key=$('medium').value,ghz=+$('microwave').value,quantity=$('thermalUnit').selectedIndex;
  const omega=2*Math.PI*ghz*1e9,epsilon0=8.8541878128e-12;
  const [alpha,rows]=model.thermal[key];
  function at(t){
   const [base,a,ps,b,ns,ms]=rows.map(([u,v,w],i)=>((i<3?u/1000:u)*t+v)*t+w);
   let real=base,loss=ms/1000/(omega*epsilon0);
   for(const [strength,tau] of [[a,ps*1e-12],[b,ns*1e-9]]){
    const magnitude=(omega*tau)**(1-alpha),phase=(1-alpha)*Math.PI/2;
    const re=1+magnitude*Math.cos(phase),im=magnitude*Math.sin(phase);
    const factor=strength/(re*re+im*im);
    real+=factor*re;loss+=factor*im;
   }
   return quantity?real:omega*epsilon0*loss;
  }
  const t=+$('sampleTemp').value,unit=quantity?'':' S/m';
  set('freqLabel',ghz+' GHz');set('tempLabel',t+' °C');
  set('fitLabel',key+' · '+(quantity?'Relative permittivity':'Conductivity'));
  chart(at,30,50,t,'Sample temperature · °C',unit);
  set('fitNote','Change relative to the model at 30 °C at this frequency: '+fmt(at(t)-at(30))+unit+'. Vertical scale adjusts to the selected curve.');
  set('caution','Porcine samples outside the body. This model cannot calibrate a human sensor, predict heat delivery or define stimulation parameters.');
 }
 function render(){if(mode===0)skin();else if(mode===1)thermal()}
 for(const n of Object.keys(model.temp))$('bath').add(new Option(n+' °C',n));
 for(const n of Object.keys(model.thermal))$('medium').add(new Option(n,n));
 function defaults(){
  $('specimenKind').selectedIndex=0;$('bath').value='22';$('elapsed').max=16;$('elapsed').value=4;
  $('medium').value='Muscle';$('thermalUnit').selectedIndex=0;
  $('microwave').value=2.45;$('sampleTemp').value=37;prep();
 }
 $('specimenKind').onchange=prep;
 for(const id of ['bath','signalKind','elapsed','microwave','medium','thermalUnit','sampleTemp'])$(id).oninput=render;
 modeButtons.forEach((key,i)=>$(key).onclick=()=>panel(i));
 $('resetStudy').onclick=defaults;
 // The structure cards of the body page link one sample each.
 function follow(){
  const tissue={'#muscle':'Muscle','#blood':'Blood','#liver':'Liver','#fat':'Fat'}[location.hash];
  if(location.hash==='#pig-skin'){$('specimenKind').selectedIndex=1;prep();panel(0)}
  if(tissue){$('medium').value=tissue;panel(1)}
 }
 const visits=$('visits'),summary=$('localSummary');
 const demo='30.2,36,4.2\n31,39,4.7\n30.7,38,4.4\n31.2,40,4.9\n30.9,38,4.6';
 function clear(){visits.value='';inspect()}
 function median(vals){
  const sorted=[...vals].sort((a,b)=>a-b),i=Math.floor(sorted.length/2);
  return sorted.length%2?sorted[i]:(sorted[i-1]+sorted[i])/2;
 }
 function inspect(){
  summary.replaceChildren();
  const input=visits.value.trim();
  set('baselineKind',input===demo?'Synthetic example':input?'Local input · unverified':'No data');
  if(!input){summary.textContent='Paste prior visits followed by the visit to compare.';return}
  const lines=input.split(/\r?\n/);
  if(lines.length<4||lines.length>100||input.length>6400){summary.textContent='Enter 4–100 visits, up to 6,400 characters.';return}
  const rows=[];
  for(const [i,line] of lines.entries()){
   const fields=line.split(',').map(v=>v.trim());
   if(fields.length!==3||!fields.every(v=>/^-?\d{1,8}(?:\.\d{1,8})?$/.test(v))||+fields[0]<-273.15||+fields[1]<0||+fields[2]<0){
    summary.textContent='Check row '+(i+1)+'. Use three decimal values. Probe and conductance readings must be nonnegative.';return
   }
   rows.push(fields.map(Number));
  }
  const last=rows.pop();
  summary.textContent=$('localSite').value+' · '+rows.length+' prior visits';
  ['Skin temperature','Hydration probe','Skin conductance'].forEach((name,j)=>{
   const col=rows.map(r=>r[j]),m=median(col),min=Math.min(...col),max=Math.max(...col);
   const delta=Number((last[j]-m).toFixed(10)),unit=[' °C',' a.u.',' µS'][j];
   const row=document.createElement('p');
   row.textContent=name+' · '+fmt(last[j])+unit+'\nMedian '+fmt(m)+unit+' · change '+(delta>0?'+':'')+fmt(delta)+unit+'\nObserved range '+fmt(min)+' to '+fmt(max)+unit+(last[j]<min||last[j]>max?' · outside prior range':'');
   summary.append(row);
  });
 }
 visits.oninput=inspect;$('clearVisits').onclick=clear;$('demoVisits').onclick=()=>{visits.value=demo;inspect()};
 $('localSite').onchange=clear;window.addEventListener('pagehide',clear);
 document.querySelectorAll('nav button').forEach(b=>b.addEventListener('click',clear));
 defaults();panel(0);clear();
 addEventListener('hashchange',follow);follow();
})();

document.getElementById("specimenKind").disabled = false;
