/* SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Human Holonomic Atlas research viewer
Sampled anatomy adapted under CC BY 4.0 from HuBMAP, K. Browne and H. Schlehlein (2026).
DOIs 10.48539/HBM637.DWBM.744 and 10.48539/HBM833.WZWN.425.
Study data adapted under CC BY 4.0. Kangasmaa et al., doi:10.1002/bem.22541 and Aydinalp et al., doi:10.3390/diagnostics11020338. */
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
    drawSection(values);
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
  // Anatomical data © 2025 Otto Kangasmaa, adapted under CC BY-SA-4.0, doi:10.5281/zenodo.14901199
  const anatomy={"size":76,"step":1.535,"names":["Outside","Fat (proxy)","Cortical bone","Skin","Vessel","Ligament","Unclassified muscle","Right flexor carpi radialis \u00b7 #144","Right palmaris longus \u00b7 #164","Right flexor digitorum superficialis \u00b7 #101","Right flexor digitorum superficialis \u00b7 #159","Right flexor digitorum profundus \u00b7 #91","Humeral head of right flexor carpi ulnaris \u00b7 #134","Right pronator quadratus \u00b7 #207","Right flexor pollicis longus \u00b7 #219","Right brachioradialis \u00b7 #64","Ulnar head of right flexor carpi ulnaris \u00b7 #148","Right extensor pollicis longus \u00b7 #230","Right extensor pollicis brevis \u00b7 #259","Right extensor carpi radialis longus \u00b7 #139","Right extensor indicis \u00b7 #273","Right extensor carpi ulnaris \u00b7 #209","Right extensor carpi radialis brevis \u00b7 #154","Right abductor pollicis longus \u00b7 #161","Right extensor carpi ulnaris \u00b7 #187","Right extensor digiti minimi \u00b7 #204","Right extensor digitorum \u00b7 #130","Left flexor carpi radialis \u00b7 #143","Left palmaris longus \u00b7 #163","Left flexor digitorum superficialis \u00b7 #102","Left flexor digitorum superficialis \u00b7 #160","Left flexor digitorum profundus \u00b7 #92","Humeral head of left flexor carpi ulnaris \u00b7 #133","Left flexor pollicis longus \u00b7 #220","Left pronator quadratus \u00b7 #208","Left brachioradialis \u00b7 #63","Ulnar head of left flexor carpi ulnaris \u00b7 #150","Left extensor pollicis longus \u00b7 #229","Left extensor carpi radialis longus \u00b7 #140","Left extensor pollicis brevis \u00b7 #260","Left extensor indicis \u00b7 #272","Left extensor carpi ulnaris \u00b7 #210","Left extensor carpi radialis brevis \u00b7 #153","Left abductor pollicis longus \u00b7 #162","Left extensor carpi ulnaris \u00b7 #188","Left extensor digitorum \u00b7 #129","Left extensor digiti minimi \u00b7 #203","Humeral head of right pronator teres \u00b7 #179","Ulnar head of right pronator teres \u00b7 #232","Right supinator \u00b7 #184","Humeral head of left pronator teres \u00b7 #180","Ulnar head of left pronator teres \u00b7 #231","Left supinator \u00b7 #183","Right anconeus \u00b7 #195","Left anconeus \u00b7 #196","Long head of right biceps brachii \u00b7 #57","Right brachialis \u00b7 #67","Medial head of right triceps brachii \u00b7 #75","Long head of right triceps brachii \u00b7 #39","Lateral head of right triceps brachii \u00b7 #43","Long head of left biceps brachii \u00b7 #58","Left brachialis \u00b7 #68","Medial head of left triceps brachii \u00b7 #76","Long head of left triceps brachii \u00b7 #40"],"greys":["#091e27","","#dedac9","#788d9c","#a2929f","#aaa8a0","#6c7079"],"firstMuscle":7,"sections":[[{"z":1870,"x":1032,"y":386,"offset":0},{"z":1960,"x":1013,"y":367,"offset":23104},{"z":2050,"x":999,"y":348,"offset":46208},{"z":2140,"x":988,"y":330,"offset":69312},{"z":2230,"x":980,"y":317,"offset":92416}],[{"z":1870,"x":49,"y":386,"offset":11552},{"z":1960,"x":69,"y":367,"offset":34656},{"z":2050,"x":83,"y":348,"offset":57760},{"z":2140,"x":94,"y":330,"offset":80864},{"z":2230,"x":102,"y":317,"offset":103968}]],"data":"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"};
  const canvas=get('muscleMap'),ctx=canvas.getContext('2d'),side=get('armSide'),level=get('armLevel');
  const size=anatomy.size;
  level.replaceChildren(...anatomy.sections[0].map((s,i)=>new Option(String(i+1)+' / '+anatomy.sections[0].length,i)));
  level.selectedIndex=Math.floor(anatomy.sections[0].length/2);
  const zoom=4;
  canvas.width=canvas.height=size*zoom;
  let pixels=null,selectedX=Math.floor(size/2),selectedY=selectedX;
  function slice(){return anatomy.sections[side.selectedIndex][level.selectedIndex]}
  const stack=get('armStack'), pen=stack.getContext('2d');
  let previous='';
  function drawStack(){
    if(!pixels||!pen)return;
    const key=side.value+'/'+level.value;
    if(previous===key)return;
    previous=key;
    const sections=anatomy.sections[side.selectedIndex];
    stack.hidden=false;
    stack.setAttribute('aria-valuenow',String(level.selectedIndex+1));
    stack.setAttribute('aria-valuetext',side.value+' forearm · Section '+(+level.value+1)+' of '+sections.length);
    stack.title='Select a section or use the arrow keys';
    pen.setTransform(2,0,0,2,0,0);
    pen.clearRect(0,0,340,160);
    // Separate the five source planes for inspection. No interpolated slices.
    sections.forEach(({offset},i)=>{
      const active=i===level.selectedIndex;
      pen.save();
      pen.transform(1.16,-.52,0,1.2,9+i*58,54);
      const tissue=(x,y)=>x<0||y<0||x>=size||y>=size?0:pixels[offset+2*(y*size+x)];
      pen.fillStyle=active?'#10323d':'#0b1d24';
      pen.strokeStyle=active?'#76eef7':'#438896';
      pen.lineWidth=active?1:.65;
      pen.beginPath();
      for(let y=0;y<size;y++)for(let x=0;x<size;x++){
        const v=tissue(x,y);
        if(!v)continue;
        pen.fillRect(x,y,1.1,1.1);
        if(v!==tissue(x-1,y)){pen.moveTo(x,y);pen.lineTo(x,y+1)}
        if(v!==tissue(x,y-1)){pen.moveTo(x,y);pen.lineTo(x+1,y)}
        if(!tissue(x+1,y)){pen.moveTo(x+1,y);pen.lineTo(x+1,y+1)}
        if(!tissue(x,y+1)){pen.moveTo(x,y+1);pen.lineTo(x+1,y+1)}
      }
      pen.stroke();
      pen.restore();
      pen.font='12px monospace';
      pen.textAlign='center';
      pen.fillStyle=active?'#ffcb88':'#94abb3';
      pen.fillText(String(i+1).padStart(2,'0'),53+i*58,150);
    });
  }
  function selectPlane(i){
    level.selectedIndex=Math.min(level.length-1,Math.max(0,i));render();
  }
  stack.onclick=e=>{
    const r=stack.getBoundingClientRect();
    selectPlane(Math.round(((e.clientX-r.left)*340/r.width-53)/58));
  };
  stack.onkeydown=e=>{
    if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(e.key))return;
    e.preventDefault();
    selectPlane(e.key==='Home'?0:e.key==='End'?level.length-1:level.selectedIndex+(e.key==='ArrowLeft'||e.key==='ArrowDown'?-1:1));
  };
  function drawSection(values){
    drawStack();
    if(!pixels||!ctx)return;
    const plane=slice(),base=plane.offset;
    let readout='';
    const selected=pixels[base+2*(selectedY*size+selectedX)];
    const palette=Array.from({length:256},(_,q)=>paint(values[0]+(values[1]-values[0])*q/255));
    for(let y=0;y<size;y++)for(let x=0;x<size;x++){
      const p=base+2*(x+y*size),code=pixels[p],q=pixels[p+1];
      const muscle=code>=anatomy.firstMuscle;
      const colour=direction.selectedIndex===0?0:direction.selectedIndex===1?255:q;
      const sigma=muscle?values[0]+(values[1]-values[0])*colour/255:code===1?values[2]:null;
      ctx.fillStyle=muscle?palette[colour]:code===1?paint(values[2]):anatomy.greys[code];
      ctx.fillRect(x*zoom,y*zoom,zoom,zoom);
      if(x===selectedX&&y===selectedY){
        readout=anatomy.names[code]+(sigma===null?' · no estimate':' · '+sigma.toFixed(3)+' S/m');
        if(muscle&&direction.selectedIndex===2)readout+=' · uZ² '+(q/255).toFixed(3);
      }
    }
    // Delineate named muscles without altering the colour at voxel centres.
    for(let y=0;y<size;y++)for(let x=0;x<size;x++){
      const p=base+2*(x+y*size),code=pixels[p];
      if(code<anatomy.firstMuscle)continue;
      ctx.fillStyle=code===selected?'#fff1af':'#08293588';
      if(pixels[p-2]!==code)ctx.fillRect(x*zoom,y*zoom,1,zoom);
      if(pixels[p+2]!==code)ctx.fillRect((x+1)*zoom-1,y*zoom,1,zoom);
      if(pixels[p-2*size]!==code)ctx.fillRect(x*zoom,y*zoom,zoom,1);
      if(pixels[p+2*size]!==code)ctx.fillRect(x*zoom,(y+1)*zoom-1,zoom,1);
    }
    const cx=(selectedX+.5)*zoom,cy=(selectedY+.5)*zoom;
    for(const [width,style] of [[5,'#081924'],[2,'#fff']]){
      ctx.lineWidth=width;ctx.strokeStyle=style;ctx.beginPath();
      ctx.arc(cx,cy,10,0,Math.PI*2);ctx.stroke();
    }
    get('voxel').textContent=readout+' · grid '+(selectedX+1)+', '+(selectedY+1);
    get('sliceInfo').textContent='Alvar · '+side.value+' forearm · Z index '+plane.z+' · '+anatomy.step+' mm grid · anterior up';
  }
  const bound=n=>Math.max(0,Math.min(n,size-1));
  canvas.onclick=e=>{
    const r=canvas.getBoundingClientRect();
    selectedX=bound(Math.floor((e.clientX-r.left)*size/r.width));
    selectedY=bound(Math.floor((e.clientY-r.top)*size/r.height));render();
  };
  canvas.onkeydown=e=>{
    const move={ArrowUp:[0,-1],ArrowDown:[0,1],ArrowLeft:[-1,0],ArrowRight:[1,0]}[e.key];
    if(!move)return;
    e.preventDefault();selectedX=bound(selectedX+move[0]);selectedY=bound(selectedY+move[1]);render();
  };
  side.onchange=level.onchange=render;
  async function openSections(){
    if(!ctx)throw new Error("Missing canvas");
    const compressed=Uint8Array.from(atob(anatomy.data),ch=>ch.charCodeAt(0));
    const stream=new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip'));
    const bytes=new Uint8Array(await new Response(stream).arrayBuffer());
    if(bytes.length!==4*size*size*level.options.length)throw new Error('Unexpected reference size');
    pixels=bytes;render();
  }
  openSections().catch(()=>{
    canvas.hidden=true;
    get('voxel').textContent='Section unavailable. Conductivity curves and study summaries remain available.';
  });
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
// The cards of the skin and the breasts on the body page link their samples here.
function follow(){
 const sample={'#mammary':'0','#wet-skin':'1'}[location.hash];
 if(!sample)return;
 tissue.value=sample;render();
 document.getElementById('mat').scrollIntoView();
}
render();addEventListener('hashchange',follow);follow();
})();
(()=>{
// Shading is optional. The original paths carry all links and hit targets.
async function shade(canvas){
 if(!window.DecompressionStream||!window.Path2D)return;
 const {width,height}=canvas,svg=canvas.nextElementSibling,box=svg.viewBox.baseVal;
 const packed=Uint8Array.from(atob(canvas.dataset.relief),c=>c.charCodeAt(0));
 const stream=new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip'));
 const light=new Uint8Array(await new Response(stream).arrayBuffer());
 if(light.length!==width*height)return;
 const tile=document.createElement('canvas');
 tile.width=width;tile.height=height;
 const grid=tile.getContext('2d'),surface=canvas.getContext('2d');
 if(!grid||!surface)return;
 const pixels=grid.createImageData(width,height);
 for(let i=0;i<light.length;i++){
  const t=light[i];
  if(!t)continue;
  const p=4*i;
  pixels.data[p]=7+2*t;
  pixels.data[p+1]=27+4*t;
  pixels.data[p+2]=41+4*t;
  pixels.data[p+3]=255;
 }
 grid.putImageData(pixels,0,0);
 canvas.width=box.width*2;canvas.height=box.height*2;
 surface.setTransform(2,0,0,2,-2*box.x,-2*box.y);
 const skin=svg.querySelector('a[href$="/skin"] path');
 surface.clip(new Path2D(skin.getAttribute('d')));
 surface.drawImage(tile,box.x,box.y,box.width,box.height);
 canvas.hidden=false;
}
for(const canvas of document.querySelectorAll('.atlas-model canvas'))shade(canvas).catch(()=>{
 // A saved page still has its vector drawing if the local decoder is unavailable.
 canvas.hidden=true;
});
const caption=document.getElementById('structureName'),rest=caption.textContent;
const items=[...document.querySelectorAll('.atlas-start li a')];
const shapes=[...document.querySelectorAll('.atlas-figure a')];
const key=link=>link.getAttribute('href').split('/').pop();
const names=new Map(items.map(link=>[key(link),link.textContent])),links=[...items,...shapes];
// Read all bounds before changing the layout. Each key uses the model its card opens.
const paths=new Map(shapes.map(link=>[link.getAttribute('href'),link.firstElementChild]));
const icons=items.map(link=>{
 const path=paths.get(link.getAttribute('href')),box=path.getBBox();
 const icon=document.createElementNS(path.namespaceURI,'svg');
 icon.setAttribute('aria-hidden','true');
 icon.setAttribute('viewBox',[box.x,box.y,box.width,box.height].join(' '));
 icon.append(path.cloneNode());
 return icon;
});
items.forEach((link,i)=>link.prepend(icons[i]));
let pointed,focused;
function mark(active){
 caption.textContent=names.get(active)||rest;
 for(const link of links)link.classList.toggle('atlas-match',key(link)===active);
}
for(const link of links){
 link.onpointerenter=()=>{pointed=key(link);mark(pointed)};
 link.onpointerleave=()=>{pointed=null;mark(focused)};
 link.onfocus=()=>{focused=key(link);mark(focused)};
 link.onblur=()=>{focused=null;mark(pointed)};
}
})();
