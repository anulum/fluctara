/* SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Human Holonomic Atlas research viewer
Sampled anatomy adapted under CC BY 4.0 from HuBMAP, K. Browne and H. Schlehlein (2026).
DOIs 10.48539/HBM637.DWBM.744 and 10.48539/HBM833.WZWN.425. */
(()=>{
  let pack;
  async function loadSections(){
    const own=document.getElementById('wpack');
    pack=own?JSON.parse(own.textContent):self.atlasSections||{};
    const save=document.querySelector('a[download="body.html"]:not([href])');
    // Capture only the packed outlines, before unpack adds the decoded coordinates.
    const source=save?JSON.stringify(pack):null;
    await Promise.all([unpack(pack.female),unpack(pack.male)]);
    if(save)offerDownload(save,source);
  }
  function offerDownload(save,source){
    // This file travels alone. Resolve links to the app before the file loses its origin.
    const copy=document.documentElement.cloneNode(true);
    copy.querySelector('.atlas-save').remove();
    for(const link of copy.querySelectorAll('a[href]'))link.setAttribute('href',link.href);
    copy.querySelector('script[src="/ui-init.js"]').remove();
    copy.querySelector('script[src="./body-sections.js"]').replaceWith(document.createComment('outlines'));
    const block='<script type="application/json" id="wpack">'+source.replaceAll('<','\\u003c')+'<\/script>';
    const page=copy.outerHTML.replace('<!--outlines-->',()=>block);
    save.href=URL.createObjectURL(new Blob(['<!DOCTYPE html>'+page],{type:'text/html'}));
    save.hidden=false;
  }
  const el=k=>document.getElementById('w'+k);
  const sex=el('s'),organ=el('o'),level=el('l'),rotation=el('r'),zoom=el('fit');
  const body=el('b'),cut=el('x'),ctx=body.getContext('2d'),slice=cut.getContext('2d');
  let ref,present=[],transform,site;
  const extent=(points,axis)=>{
    const along=points.map(p=>p[axis]);
    return along.length?[Math.min(...along),Math.max(...along)]:[0,0];
  };
  // scripts/atlas_sections.py describes the stream. All coordinates are whole millimetres.
  async function unpack(r){
    if(pack.version!==3)throw Error('Unknown sections');
    const data=Uint8Array.from(atob(r.packed),c=>c.charCodeAt(0));
    const stream=new Blob([data]).stream().pipeThrough(new DecompressionStream('gzip'));
    const bytes=new Uint8Array(await new Response(stream).arrayBuffer()),half=bytes.length/2;
    let pos=0;
    const read=()=>{const n=bytes[pos]+256*bytes[pos+half];pos++;return n};
    const distance=()=>{const n=read();return n%2?-(n+1)/2:n/2};
    const outline=([x,y])=>{
      const size=read(),line=Array.from({length:size>>1},()=>[x+=distance(),y+=distance()]);
      if(size%2)line.push(line[0]);
      return line;
    };
    r.levels=Array.from({length:r.sections},(_,i)=>pack.first+i*pack.step);
    r.groups=r.layers.map(([key,title,colour])=>{
      const rows=r.levels.map(()=>{
        let start=[0,0];
        return Array.from({length:read()},()=>{
          const line=outline(start);
          start=line[0];
          return line;
        });
      });
      // The largest distance between two outline points of one section.
      const span=axis=>Math.max(...rows.map(row=>{
        const [low,high]=extent(row.flat(),axis);
        return high-low;
      }));
      return {key,title,colour,rows,width:span(0),depth:span(1),sections:rows.flatMap((row,i)=>row.length?[i]:[])};
    });
    if(pos!==half)throw Error('Trailing data');
  }
  function chosen(){return ref.groups.find(g=>g.key===organ.value)}
  // Canvas pixels for each millimetre of the projection.
  const tall=.359,row=z=>12+z*tall,y=i=>row(ref.levels[i]);
  const linked=()=>site?.model===sex.value;
  function pin(c,x,y,a,b){
    c.fillStyle='#ff9fcf';
    c.beginPath();
    c.moveTo(x+a,y+b);
    c.lineTo(x-b/2,y+a/2);
    c.lineTo(x+b/2,y-a/2);
    c.fill();
  }
  // Cache the projection separately from the movable section guide.
  const buffer=document.createElement('canvas'),image=buffer.getContext('2d');
  buffer.width=body.width;buffer.height=body.height;
  const depth=el('depth'),views=el('views').querySelectorAll('button');
  let lastView='';
  function renderFlat(a){
    image.clearRect(0,0,420,700);
    // Y increases posteriorly. Sensory uses positive anterior Z.
    const dx=tall*Math.cos(a),dz=-tall*Math.sin(a),half=tall*pack.step/2;
    const order=[...ref.groups].reverse().filter(g=>g!==chosen());
    for(const g of [...order,chosen()]){
      const skin=g.key==='skin',selected=g===chosen();
      image.fillStyle=skin?'#649caa':g.colour;
      g.rows.forEach((lines,i)=>{
        if(!lines.length)return;
        const top=y(i);
        image.globalAlpha=skin?(selected?.3:.13):selected?.93:.36;
        for(const line of lines)line.slice(1).forEach((to,n)=>{
          const [left,right]=[line[n],to].map(([u,v])=>[210+u*dx+v*dz,u*dz-v*dx]).sort((p,q)=>p[0]-q[0]);
          const wide=right[0]-left[0];
          return image.fillRect(left[0]-.6,top-half,wide+1.2,2*half);
        });
      });
    }
  }
  // Reuse the largest layer's scratch space. Clear its guard rows as well.
  let zBuffer=new Float32Array(0),opacity=new Float32Array(0);
  // Only pair runs that overlap in the same order. A split or join keeps its own section.
  function matchRuns(a,b){
    return a.length===b.length&&a.every(([l,r],n)=>
      l<b[n][1]&&r>b[n][0]&&(!n||l>b[n-1][1])&&(n+1===b.length||r<b[n+1][0]));
  }
  function sampleLayer(pixels,alpha,spans,i,pitch,offset,red,green,blue){
    const mid=y(i),self=spans[i];
    for(const sign of [-1,1]){
      const neighbour=offset+sign*840,other=spans[i+sign]||[];
      const match=matchRuns(self,other);
      const start=Math.round(mid+(sign<0?-pitch/2:0));
      const end=Math.round(mid+(sign>0?pitch/2:0));
      for(let h=start;h<end;h++){
        const t=Math.abs(h+.5-mid)/pitch;
        for(let n=0;n<self.length;n++){
          const [l,r]=self[n],[u,v]=match?other[n]:self[n];
          const left=l+(u-l)*t,right=r+(v-r)*t;
          for(let j=Math.floor(left);j<Math.ceil(right);j++){
            const phase=(j+.5-left)/(right-left);
            const a=alpha[offset+Math.min(r-1,Math.max(l,Math.floor(l+phase*(r-l))))];
            const b=match?alpha[neighbour+Math.min(v-1,Math.max(u,Math.floor(u+phase*(v-u))))]:a;
            const cover=Math.min(j+1,right)-Math.max(j,left);
            blend(pixels,(h*840+j)*4,(a+(b-a)*t)*cover,red,green,blue);
          }
        }
      }
    }
  }
  function blend(pixels,p,weight,red,green,blue){
    const under=pixels[p+3]*(1-weight)/255,sum=weight+under;
    pixels[p]=(red*weight+pixels[p]*under)/sum;
    pixels[p+1]=(green*weight+pixels[p+1]*under)/sum;
    pixels[p+2]=(blue*weight+pixels[p+2]*under)/sum;
    pixels[p+3]=255*sum;
  }
  // Sample twice per horizontal pixel before reducing to the display width.
  const rows=document.createElement('canvas'),raster=rows.getContext('2d');
  rows.width=840;rows.height=700;
  function projectRow(line,offset,depth,dx,dz){
    let x=0,z=0;
    for(let n=0;n<line.length;n++){
      const u=line[n][0],v=line[n][1],px=420+2*(u*dx+v*dz),pz=u*dz-v*dx;
      if(n){
        const left=Math.max(0,Math.floor(Math.min(x,px)));
        const right=Math.min(839,Math.floor(Math.max(x,px)));
        for(let j=left;j<=right;j++){
          const t=px===x?0:Math.min(1,Math.max(0,(j+.5-x)/(px-x)));
          depth[offset+j]=Math.max(depth[offset+j],z+t*(pz-z));
        }
      }
      x=px;z=pz;
    }
  }
  function tone(d,k,pitch){
    const left=d[k-4],right=d[k+4],above=d[k-840],below=d[k+840];
    const x=Number.isFinite(left+right)?(right-left)/4:0;
    const y=Number.isFinite(above+below)?(below-above)/(2*pitch):0;
    const light=Math.max(0,(1+.55*x+.48*y)/Math.sqrt(1+x*x+y*y));
    return .31+.51*light+.18*Math.tanh(d[k]/60);
  }
  function shadeLayer(pixels,g,dx,dz,pitch){
    const skin=g.key==='skin',selected=g===chosen();
    const rgb=parseInt((skin?'#649caa':g.colour).slice(1),16);
    const red=rgb>>16,green=(rgb>>8)&255,blue=rgb&255;
    const first=g.sections[0],last=g.sections.at(-1);
    if(first===undefined)return;
    const length=840*(last-first+3);
    if(zBuffer.length<length){
      zBuffer=new Float32Array(length);
      opacity=new Float32Array(length);
    }
    const z=zBuffer.fill(-Infinity,0,length),alpha=opacity,spans=[];
    for(const i of g.sections){
      const offset=(i-first+1)*840;
      for(const line of g.rows[i])projectRow(line,offset,z,dx,dz);
    }
    for(const i of g.sections){
      const offset=(i-first+1)*840;
      // Record each visible interval once. Only those pixels are read from alpha.
      const row=spans[i]=[];
      let start=-1;
      for(let j=0;j<840;j++){
        const k=offset+j;
        if(!Number.isFinite(z[k])){
          if(start>=0)row.push([start,j]);
          start=-1;
          continue;
        }
        if(start<0)start=j;
        const s=tone(z,k,pitch);
        alpha[k]=skin?s*(selected?.54:.4):selected?Math.min(1,.34+.78*s):s*.64;
      }
      if(start>=0)row.push([start,840]);
    }
    for(const i of g.sections)sampleLayer(pixels,alpha,spans,i,pitch,(i-first+1)*840,red,green,blue);
  }
  const pixels=raster.createImageData(840,700);
  function renderContours(a,shaded){
    if(!shaded)return renderFlat(a);
    pixels.data.fill(0);
    const dx=tall*Math.cos(a),dz=-tall*Math.sin(a);
    const order=[...ref.groups].reverse().filter(g=>g!==chosen());
    for(const g of [...order,chosen()])shadeLayer(pixels.data,g,dx,dz,tall*pack.step);
    image.globalAlpha=1;
    raster.putImageData(pixels,0,0);
    image.clearRect(0,0,420,700);
    image.drawImage(rows,0,0,420,700);
  }
  function projection(){
    const shaded=depth.getAttribute('aria-pressed')==='true';
    const key=[sex.value,organ.value,rotation.value,shaded].join('/');
    if(lastView!==key){
      renderContours(rotation.value*Math.PI/180,shaded);
      lastView=key;
    }
    const yaw=+rotation.value;
    const end=Math.abs(yaw)<90?'Front':'Back';
    let side=end+(yaw<0?' left':' right');
    for(const button of views){
      const active=+button.dataset.yaw===(yaw===-180?180:yaw);
      if(button.getAttribute('aria-pressed')!==String(active))
        button.setAttribute('aria-pressed',String(active));
      if(active)side=button.textContent;
    }
    const pose=side+' · '+yaw+'°';
    if(el('a').textContent!==pose)el('a').textContent=pose;
    rotation.setAttribute('aria-valuetext',pose);
    ctx.clearRect(0,0,420,700);
    ctx.drawImage(buffer,0,0);
    ctx.fillStyle='#ffcc83';ctx.fillRect(0,y(+level.value)-1,420,2);
    if(linked()){
      const h=row(site.z);
      pin(ctx,0,h,18,0);
      pin(ctx,420,h,-18,0);
    }
  }
  const track=el('track'),strip=track.getContext('2d');
  const earlier=el('earlier'),later=el('later');
  const mark=i=>position(ref.levels[i]);
  function position(height){
    const z=ref.levels;
    return 16+1368*(height-z[0])/(z.at(-1)-z[0]);
  }
  function jump(index){
    if(index===undefined||+level.value===index)return;
    level.value=index;
    draw();
  }
  function coverage(i,focus){
    const hits=focus.sections;
    const previous=hits.findLast(j=>j<i),next=hits.find(j=>j>i);
    earlier.disabled=previous===undefined;
    later.disabled=next===undefined;
    earlier.onclick=()=>jump(previous);
    later.onclick=()=>jump(next);
    const count=hits.length+(hits.length===1?' section':' sections');
    el('count').textContent=focus.title+' · '+count;
    track.setAttribute('aria-valuemax',String(ref.levels.length));
    track.setAttribute('aria-valuenow',String(i+1));
    track.setAttribute('aria-valuetext',level.getAttribute('aria-valuetext')+' · '+focus.title+
      (focus.rows[i].length?' present':' outside this section'));
    strip.clearRect(0,0,1400,96);
    strip.fillStyle='#78939c';
    ref.levels.forEach((_,j)=>strip.fillRect(mark(j)-1.5,37,3,22));
    strip.fillStyle='#54dcee';
    for(const j of hits)strip.fillRect(mark(j)-3,16,6,64);
    strip.fillStyle='#ffcc83';
    strip.fillRect(mark(i)-2,0,4,96);
    strip.beginPath();
    strip.moveTo(mark(i)-10,0);strip.lineTo(mark(i),14);strip.lineTo(mark(i)+10,0);
    strip.fill();
    if(linked())pin(strip,Math.max(16,Math.min(1384,position(site.z))),96,0,-32);
  }
  const card=el('card'),facts=[...card.querySelectorAll('[data-for]')],notes=card.querySelectorAll('[data-note]');
  const about=(fact,key)=>fact.dataset.for.split(' ').includes(key);
  function describe({key,title,width,depth:deep,sections}){
    const first=ref.levels[sections[0]],last=ref.levels[sections.at(-1)];
    const place=sections.length===1?'at '+first:'from '+first+' to '+last;
    const held=facts.some(fact=>about(fact,key))?key:'none';
    el('name').textContent=title+' · what this atlas holds';
    el('model').hash='structure/'+sex.value+'/'+key;
    el('model').hidden=ref.atlasOnly.includes(key);
    el('shape').textContent='In '+sections.length+' of '+ref.levels.length+' sections, '+place+
      ' mm below the top of the head. At most '+width+' mm from side to side and '+
      deep+' mm from front to back in one section.';
    for(const fact of facts)fact.hidden=!about(fact,held)&&!about(fact,sex.value);
    for(const text of notes)text.hidden=text.dataset.note!==key;
    card.hidden=false;
  }
  // Say so when the reference lacks the structure, instead of passing off another one.
  function note(who,key){
    const named=[...pack.female.groups,...pack.male.groups].find(g=>g.key===key);
    el('missing').textContent=(who&&named?'The '+who+' reference has no structure “'+named.title+'”.':
      'The link names a structure that this atlas does not have.')+
      ' Shown: '+chosen().title+', '+sex.value+' reference.';
    el('missing').scrollIntoView({block:'nearest'});
  }
  function draw(){
    el('missing').textContent='';
    const i=+level.value,focus=chosen();
    el('i').textContent='Section '+(i+1)+' / '+ref.levels.length;
    const height=ref.levels[i];
    let text=height+' mm';
    if(site){
      const delta=height-site.z;
      text+=site.model!==sex.value?' · Different reference':
        !delta?' · At site height':
        ' · '+Math.abs(delta).toFixed(1)+' mm '+(delta<0?'above':'below')+' site';
    }
    el('d').textContent=text;
    level.setAttribute('aria-valuetext',el('i').textContent+' · '+el('d').textContent);
    el('prev').disabled=i===0;el('next').disabled=i===ref.levels.length-1;
    coverage(i,focus);
    describe(focus);
    present=ref.groups.filter(g=>g.rows[i].length);
    const active=present.includes(focus);
    zoom.disabled=!active||focus.key==='skin';
    if(zoom.disabled)zoom.setAttribute('aria-pressed','false');
    // One scale for all sections of a body. The skin is its widest structure.
    let cx=0,cy=0,scale=Math.min(760/ref.groups.at(-1).width,354/ref.groups.at(-1).depth);
    if(zoom.getAttribute('aria-pressed')==='true'){
      const points=focus.rows[i].flat(),[west,east]=extent(points,0),[front,back]=extent(points,1);
      cx=(west+east)/2;cy=(front+back)/2;
      scale=Math.min(660/(east-west+18),300/(back-front+18),4);
    }
    transform=([u,v])=>[400+(u-cx)*scale,195+(v-cy)*scale];
    slice.clearRect(0,0,800,390);
    // The decoder repeats the first point by reference only for closed outlines.
    const closed=focus.rows[i].filter(line=>line.at(-1)===line[0]);
    const open=focus.rows[i].length-closed.length;
    el('open').textContent=open?' '+focus.title+' · '+open+' open contour'+(open===1?'':'s')+' shown without fill.':'';
    slice.lineJoin=slice.lineCap='round';
    const order=present.filter(g=>g!==focus).reverse();
    if(active)order.push(focus);
    const trace=line=>line.forEach((p,n)=>n?slice.lineTo(...transform(p)):slice.moveTo(...transform(p)));
    for(const g of order){
      slice.beginPath();
      for(const line of g.rows[i])trace(line);
      slice.strokeStyle=slice.fillStyle=g.colour;
      slice.lineWidth=g===focus?3:1.5;
      slice.stroke();
      if(g===focus&&g.key!=='skin'&&closed.length){
        // Canvas would implicitly close every open path in a fill.
        slice.beginPath();
        for(const line of closed)trace(line);
        slice.globalAlpha=.16;
        slice.fill('evenodd');
        slice.globalAlpha=1;
      }
    }
    const mm=scale>1.3?20:100;
    el('scale').textContent='Scale bar · '+mm+' mm';
    slice.fillStyle='#d2e3ee';slice.fillRect(18,367,scale*mm,3);
    slice.font='18px system-ui';slice.fillText(mm+' mm',18,359);
    el('list').replaceChildren();
    for(const g of present){
      const b=document.createElement('button'),dot=document.createElement('span');
      dot.style.color=g.colour;dot.setAttribute('aria-hidden','true');
      b.append(dot,g.title);b.setAttribute('aria-pressed',String(g===focus));
      b.onclick=()=>{organ.value=g.key;draw();el('list').children[present.indexOf(g)].focus({preventScroll:true})};
      el('list').append(b);
    }
    el('status').textContent=active?'Selected · '+focus.title:focus.title+' is outside this section. Choose a visible structure.';
    projection();
  }
  function find(){
    // Open the section with the longest outline.
    const long=chosen().rows.map(lines=>lines.reduce((sum,line)=>
      sum+line.slice(1).reduce((all,[u,v],n)=>all+Math.hypot(u-line[n][0],v-line[n][1]),0),0));
    level.value=long.indexOf(Math.max(...long));
    draw();
  }
  function change(key=organ.value,index){
    ref=pack[sex.value];
    const names=[...ref.groups].sort((a,b)=>a.title.localeCompare(b.title,'en'));
    organ.replaceChildren(...names.map(g=>new Option(g.title,g.key)));
    organ.value=ref.groups.some(g=>g.key===key)?key:'heart';
    level.max=ref.levels.length-1;
    if(index===undefined)find();
    else{level.value=index;draw()}
  }
  function pick(e){
    const rect=body.getBoundingClientRect(),py=(e.clientY-rect.top)*700/rect.height;
    jump(ref.levels.reduce((b,v,i)=>Math.abs(y(i)-py)<Math.abs(y(b)-py)?i:b,0));
  }
  loadSections().then(()=>{
    depth.onclick=()=>{depth.setAttribute('aria-pressed',String(depth.getAttribute('aria-pressed')!=='true'));projection()};
    for(const b of views)b.onclick=()=>{rotation.value=b.dataset.yaw;projection()};
    sex.onchange=()=>{const key=organ.value;change();if(organ.value!==key)note(sex.value,key)};
    organ.onchange=find;level.oninput=draw;rotation.oninput=projection;
    zoom.onclick=()=>{zoom.setAttribute('aria-pressed',String(zoom.getAttribute('aria-pressed')!=='true'));draw()};
    el('prev').onclick=()=>{level.stepDown();draw()};
    el('next').onclick=()=>{level.stepUp();draw()};
    track.onclick=e=>{
      const r=track.getBoundingClientRect(),x=(e.clientX-r.left)*track.width/r.width;
      const hits=chosen().sections;
      if(hits.length)jump(hits.reduce((a,b)=>Math.abs(mark(a)-x)<=Math.abs(mark(b)-x)?a:b));
    };
    track.onkeydown=e=>{
      const hits=chosen().sections;
      switch(e.key){
        case 'Home': jump(hits[0]);break;
        case 'End': jump(hits.at(-1));break;
        case 'ArrowLeft':case 'ArrowDown':earlier.click();break;
        case 'ArrowRight':case 'ArrowUp':later.click();break;
        default:return;
      }
      e.preventDefault();
    };
    body.onpointerdown=e=>{body.setPointerCapture(e.pointerId);pick(e)};
    body.onpointermove=e=>{if(body.hasPointerCapture(e.pointerId))pick(e)};
    cut.onclick=e=>{
      const r=cut.getBoundingClientRect(),px=(e.clientX-r.left)*800/r.width,py=(e.clientY-r.top)*390/r.height;
      // Use CSS pixels on small screens and prefer the topmost contour on ties.
      let best=Math.max(18*r.width/800,10),target;
      const order=[chosen(),...present.filter(g=>g!==chosen())];
      const across=r.width/800,down=r.height/390;
      for(const g of order)for(const line of g.rows[+level.value]){
        const spots=line.map(p=>{const [x,y]=transform(p);return [(x-px)*across,(y-py)*down]});
        spots.slice(1).forEach(([x,y],n)=>{
          const [u,v]=spots[n],dx=x-u,dy=y-v,part=Math.min(1,Math.max(0,-(u*dx+v*dy)/(dx*dx+dy*dy)));
          const dist=Math.hypot(u+part*dx,v+part*dy);
          if(dist<best){best=dist;target=g}
        });
      }
      if(target){organ.value=target.key;draw()}
    };
    // A link names a section, which can lie below the first screen of a phone.
    const show=()=>cut.scrollIntoView({block:'nearest'});
    function follow(){
      // Stock site height in tenths of a millimetre.
      if(ref&&location.hash==='#main-content')return;
      const [,who,key]=/^#structure\/(female|male)\/([a-z]+)$/.exec(location.hash)||[];
      const lost=location.hash.startsWith('#structure/')&&!pack[who]?.groups.some(g=>g.key===key);
      if(ref&&lost)return note(who,key);
      const [,model,value]=/^#hra1\/(female|male)\/(0|[1-9]\d{0,4})$/.exec(location.hash)||[];
      const levels=pack[model]?.levels,z=value/10;
      const panel=el('origin'),back=el('return');
      if(!levels||value>pack[model].end){
        if(ref&&!site&&!who)return;
        site=back.onclick=null;
        panel.hidden=true;
        el('originText').textContent='';
        sex.value=who||'female';
        change(lost||!key?'heart':key);
        if(lost)note(who,key);
        else if(who)show();
        return;
      }
      site={model,z};
      const nearest=levels.reduce((a,b,i)=>Math.abs(b-z)<Math.abs(levels[a]-z)?i:a,0);
      const restore=()=>{
        sex.value=model;
        change('skin',nearest);
      };
      back.onclick=restore;
      restore();
      panel.hidden=false;
      el('originText').textContent='Sensory · '+sex.selectedOptions[0].textContent+
        ' reference · Original site height '+z.toFixed(1)+' mm from the top. Nearest section '+
        (nearest+1)+' at '+levels[nearest]+' mm ('+
        Math.abs(levels[nearest]-z).toFixed(1)+' mm apart). Local calibration is excluded. On this reference, pink triangles mark the site height and amber lines mark the current section.';
      show();
    }
    addEventListener('hashchange',follow);
    follow();
  }).catch(()=>{el('status').textContent='Sections unavailable. Reload the page, or use a browser with gzip decompression support.'});
})();
