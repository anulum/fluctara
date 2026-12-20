/* SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Human Holonomic Atlas research viewer
Study data adapted under CC BY 4.0. Kangasmaa et al., doi:10.1002/bem.22541 and Aydinalp et al., doi:10.3390/diagnostics11020338. */
(() => {
  // Kangasmaa, Laakso & Schmid (2025), Table 3. DC, infinite limit, µs, alpha.
  const models = [[0.107,0.711,0.901,0.198],[0.513,0.808,3.099,0.318],[0.194,0.209,38.367,0]];
  function real([dc,limit,microseconds,alpha],hz) {
    const amplitude=(2*Math.PI*hz*microseconds*1e-6)**(1-alpha);
    const inPhase=1+amplitude*Math.cos((1-alpha)*Math.PI/2);
    const quadrature=amplitude*Math.sin((1-alpha)*Math.PI/2);
    return limit+(dc-limit)*inPhase/(inPhase**2+quadrature**2);
  }
  const get=id=>document.getElementById(id);
  const slider=get('hzHuman'), direction=get('orientation'), graph=get('hCurve');
  function shape(tag,attrs,label) {
    const node=document.createElementNS(graph.namespaceURI,tag);
    for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
    if(label)node.textContent=label;
    graph.append(node);
    return node;
  }
  const colours=['#70ead1','#c1adff','#ffcb88'];
  const names=['Across fibres','Along fibres','Subcutaneous fat'];
  for(let i=0;i<=4;i++){
    const y=176-40*i;
    shape('line',{x1:50,x2:385,y1:y,y2:y,stroke:'#32505a'});
    shape('text',{x:2,y:y+5,fill:'#c3d6da'},String(i/4));
    shape('text',{x:50+83.75*i,y:201,'text-anchor':'middle',fill:'#c3d6da'},['100','1k','10k','100k','1M'][i]);
  }
  const lines=models.map((model,j)=>shape('polyline',{
    points:Array.from({length:201},(_,i)=>[50+335*i/200,176-160*real(model,10**(2+i/50))].join(',')).join(' '),
    fill:'none',stroke:colours[j],'stroke-width':3,'stroke-dasharray':['none','8 3','3 4'][j]
  }));
  const cursor=shape('line',{y1:16,y2:176,stroke:'white'});
  const dots=models.map((_,j)=>shape('circle',{r:5,fill:colours[j]}));
  const paint=v=>'rgb('+[45+198*v,133+91*v,158-59*v].map(Math.round).join(',')+')';
  function render(){
    const hz=10**slider.value,x=50+335*(slider.value-2)/4;
    const values=models.map(m=>real(m,hz));
    get('hzRead').textContent=Number(hz.toPrecision(6)).toLocaleString('en-GB')+' Hz';
    slider.setAttribute('aria-valuetext',get('hzRead').textContent);
    for(const key of ['x1','x2'])cursor.setAttribute(key,x);
    get('muscleMap').setAttribute('fill',paint(values[direction.selectedIndex]));
    get('fatMap').setAttribute('fill',paint(values[2]));
    const panel=get('humanResults'); panel.replaceChildren();
    values.forEach((v,i)=>{
      dots[i].setAttribute('cx',x);dots[i].setAttribute('cy',176-160*v);
      lines[i].setAttribute('stroke-width',direction.selectedIndex===i?4:2);
      const row=document.createElement('div');
      row.className='hline';
      const num=document.createElement('strong');num.textContent=v.toFixed(4)+' S/m';
      row.append(names[i],num);panel.append(row);
    });
  }
  slider.oninput=direction.onchange=render;
  render();
})();
(()=>{
const rows=[{"label": "Mlie\u010dna \u017e\u013eaza", "table": 4, "sd": [1.13, 5.84, 0.2, 5.73], "pts": [[0.5, 43.2, 0.72], [1.05, 40.8, 0.86], [2.04, 39.1, 1.3], [3.03, 38.0, 1.76], [6.0, 34.7, 3.83]]}, {"label": "Vlhk\u00e1 ko\u017ea", "table": 7, "sd": [1.97, 6.0, 0.3, 6.0], "pts": [[0.5, 30.5, 0.33], [1.05, 27.7, 0.49], [2.04, 25.5, 0.91], [3.03, 23.9, 1.3], [6.0, 20.4, 2.67]]}],sk=document.documentElement.lang.startsWith('sk');
const tr=(a,b)=>sk?a:b,el=k=>document.getElementById('mt'+k),set=(k,v)=>el(k).textContent=v;
const num=n=>n.toLocaleString(sk?'sk-SK':'en-GB',{maximumFractionDigits:4});
const tissue=el('Tissue'),prop=el('Property'),freq=el('Freq');
const names=sk?rows.map(r=>r.label):['Mammary tissue','Wet skin'];
const properties=[tr('Relatívna permitivita','Relative permittivity'),tr('Vodivosť','Conductivity')];
const colors=['#7de7d1','#b8acff'];
set('Title',tr('Elektrické vlastnosti tkanív','Electrical properties of tissues'));
set('Intro',tr('Potkan · ex vivo · 0,5 až 6 GHz. Vyber meranie a porovnaj ho s odhadom z dvoch susedných frekvencií.','Rat · ex vivo · 0.5 to 6 GHz. Compare a measurement with an estimate from its two neighbouring frequencies.'));
set('Note',tr('Maximálna smerodajná odchýlka (SD) je z piatich meraní na vzorku v pásme so 101 frekvenciami. Nevyjadruje neistotu každého bodu ani rozdiely medzi jedincami.','Maximum standard deviation (SD) comes from five measurements per sample across 101 frequencies. It does not quantify uncertainty at every point or variation between animals.'));
set('Method',tr('Ako vznikol odhad a kde sú jeho hranice?','How is the estimate calculated and what are its limits?'));
set('Explain',tr('Vybraný bod vynecháme. Medzi jeho susedmi použijeme priamku podľa frekvencie v GHz. Koncové body nemajú dvoch susedov. Prerušovaná čiara ukazuje odhad, plné čiary iba spájajú merania.','We omit the selected point and draw a straight line between its neighbours on a linear GHz axis. Endpoints have no pair of neighbours. The dashed line shows the estimate. Solid lines only connect measurements.'));
set('Bounds',tr('Ide o kontrolu interpolácie v jednej štúdii. Relatívna permitivita a vodivosť nie sú normalizovaná Debyeova strata. Nepoužívať na odhad vlastností človeka, prenos do THz ani na nastavenie stimulácie.','This checks interpolation within one study. Relative permittivity and conductivity differ from normalised Debye loss. Do not extrapolate to humans or THz frequencies, or use these values to set stimulation parameters.'));
set('Credit',tr('Výber z tabuliek 3, 4 a 7. Preklad, graf a interpolácia FLUCTARA','Selected data from tables 3, 4 and 7. Chart and interpolation by FLUCTARA'));
for(const [control,caption,opts] of [[prop,tr('Veličina','Property'),properties],[tissue,tr('Tkanivo','Tissue'),names],[freq,tr('Vynechaná frekvencia','Held-out frequency'),rows[0].pts.slice(1,4).map(p=>num(p[0])+' GHz')]]){
 control.setAttribute('aria-label',caption);
 opts.forEach((name,i)=>control.add(new Option(name,i)));
 control.onchange=render;
}
freq.value='1';
function render(){
 const j=+prop.value+1,k=+tissue.value,i=+freq.value+1,r=rows[k],p=r.pts[i],a=r.pts[i-1],b=r.pts[i+1];
 const est=a[j]+(b[j]-a[j])*(p[0]-a[0])/(b[0]-a[0]),err=Math.abs(est-p[j]);
 const unit=j===1?'':' S/m',tag=j===1?'εᵣ':'σ (S/m)',sd=r.sd.slice(2*(j-1));
 set('Current',names[k]+' · '+num(p[0])+' GHz · '+tag);
 set('Measured',num(p[j])+unit);
 set('Fit',tr('Lineárny odhad','Linear estimate')+'　'+num(est)+unit);
 set('Error',tr('Absolútna chyba','Absolute error')+'　'+num(err)+unit+' ('+num(err/p[j]*100)+' %)');
 set('Spread',tr('Maximum SD','Maximum SD')+'　'+num(sd[0])+unit+' · '+num(sd[1])+' GHz');
 const svg=el('Plot'),max=j===1?50:4,x=f=>58+440*(f-.5)/5.5,y=v=>248-212*v/max;
 svg.setAttribute('aria-label',properties[j]+' · '+names.join(' / '));svg.replaceChildren();
 function draw(type,attrs,text){
  const n=document.createElementNS(svg.namespaceURI,type);
  for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
  if(text!==undefined)n.textContent=text;svg.append(n);
 }
 const ink={fill:'#c0d7db','font-size':17,'text-anchor':'middle'};
 for(let h=0;h<=4;h++){
  const v=max*h/4;
  draw('line',{x1:58,x2:498,y1:y(v),y2:y(v),stroke:'#31505a'});
  draw('text',{...ink,x:27,y:y(v)+5},num(v));
 }
 draw('text',{...ink,x:58,y:18},tag);
 draw('text',{...ink,x:280,y:295},'GHz');
 for(const [f] of r.pts)draw('text',{...ink,x:x(f),y:272},num(f));
 el('Key').replaceChildren();
 rows.forEach(({pts},idx)=>{
  const color=colors[idx],label=document.createElement('span');
  label.textContent=(idx?'■ ':'● ')+names[idx];el('Key').append(label);
  draw('polyline',{points:pts.map(q=>x(q[0])+','+y(q[j])).join(' '),stroke:color,'stroke-width':idx===k?3:1.5,fill:'none'});
  for(const q of pts)idx?draw('rect',{x:x(q[0])-5,y:y(q[j])-5,width:10,height:10,fill:color}):draw('circle',{cx:x(q[0]),cy:y(q[j]),r:5,fill:color});
 });
 draw('line',{x1:x(a[0]),x2:x(b[0]),y1:y(a[j]),y2:y(b[j]),stroke:'#ffca85','stroke-width':2,'stroke-dasharray':'6 5'});
 draw('circle',{cx:x(p[0]),cy:y(est),r:9,fill:'none',stroke:'#ffca85','stroke-width':2});
 const legend=document.createElement('span');legend.textContent='○ '+tr('Odhad','Estimate');el('Key').append(legend);
 el('Head').replaceChildren();const head=el('Head').insertRow();
 for(const title of ['GHz',...names.map(n=>n+' · '+tag)]){const th=document.createElement('th');th.textContent=title;head.append(th)}
 el('Values').replaceChildren();
 r.pts.forEach(([f],n)=>{
  const line=el('Values').insertRow();if(n===i)line.className='mtActive';
  for(const v of [f,...rows.map(row=>row.pts[n][j])])line.insertCell().textContent=num(v);
 });
}
render();
})();
