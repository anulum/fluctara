/* SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Human Holonomic Atlas research viewer
Synthetic motion demonstration. */
'use strict';
// Shared local JSON reader
async function localText(file) {
	return new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
}

function localJSON(text) {
	// Native parsing verifies syntax but silently overwrites duplicate keys.
	// Walk the original tokens too, skipping large encoded surfaces as strings.
	const result = JSON.parse(text);
	const tokens = /["{}[\]]/g;
	const stack = [];
	let token;
	while ((token = tokens.exec(text)) !== null) {
		const ch = token[0];
		if (ch === '{' || ch === '[') {
			if (stack.length >= 32) throw Error();
			stack.push(ch === '{' ? new Set() : null);
		} else if (ch === '}' || ch === ']') {
			stack.pop();
		} else {
			let end = tokens.lastIndex;
			for (;;) {
				end = text.indexOf('"', end);
				let before = end;
				while (text[before - 1] === '\\') before--;
				if ((end - before) % 2 === 0) break;
				end++;
			}
			tokens.lastIndex = end + 1;
			let next = end + 1;
			while (next < text.length && text.charCodeAt(next) <= 32) next++;
			if (text[next] !== ':') continue;
			const keys = stack[stack.length - 1];
			const key = JSON.parse(text.slice(token.index, end + 1));
			if (keys.has(key)) throw Error();
			keys.add(key);
		}
	}
	return result;
}
// End local JSON reader
// Construct two abstract point clouds, a rigid transform and a smooth local displacement.
const points=Array.from({length:40},(_,i)=>{
 const a=i*2.399963, z=(i%8)*25-88;
 return [(i%2?65:-65)+39*Math.cos(a),54*Math.sin(a),z];
});
const pose=points.map(([x,y,z])=>[y+4,-x+6,z-5]);
const sample={unit:'mm',frame:'common-xyz',reference:'00',phases:{
 '00':points,'30':pose,'60':points.map(([x,y,z])=>[x*1.025,y+3*Math.cos(z/90),z+10*Math.exp(-(z+88)/90)*(x>0?1:.6)])
}};
const el=s=>document.getElementById('mo'+s), sub=(a,b)=>a.map((v,i)=>v-b[i]);
const distance=(a,b)=>Math.hypot(...sub(a,b));
const kernel=(a,b)=>Math.exp(-Math.pow(distance(a,b)/60,2)/2);
const mean=a=>a.reduce((s,v)=>s+v,0)/a.length;
const assert=ok=>{if(!ok)throw Error('series')};
function validate(data){
 const {unit,frame,reference,phases}=data;
 assert(Object.keys(data).length===4&&unit==='mm'&&frame==='common-xyz'&&typeof reference==='string'&&!Array.isArray(phases));
 const names=Object.keys(phases);
 assert(names.length>=2&&names.length<=12&&names.includes(reference)&&names.every(k=>/^[0-9]{2}$/.test(k)));
 const n=phases[reference].length;
 assert(n>=10&&n<=100);
 for(const points of Object.values(phases)){
  assert(Array.isArray(points)&&points.length===n&&new Set(points.map(p=>JSON.stringify(p))).size===n);
  for(const p of points)assert(Array.isArray(p)&&p.length===3&&p.every(x=>Number.isFinite(x)&&Math.abs(x)<=10000));
 }
 return names.sort().filter(k=>k!==reference);
}
// Solve both sets of displacement components together. Gaussian Gram matrix + positive diagonal.
function solve(A,n){
 for(let k=0;k<n;k++){
  const pivot=A[k][k];
  assert(pivot>0);
  for(let j=k;j<A[k].length;j++)A[k][j]/=pivot;
  for(let i=0;i<n;i++)if(i!==k){
   const scale=A[i][k];
   for(let j=k;j<A[k].length;j++)A[i][j]-=scale*A[k][j];
  }
 }
 return A.map(row=>row.slice(n));
}
// Horn absolute orientation. Jacobi diagonalization selects the largest
// algebraic eigenvalue of the symmetric quaternion matrix.
function rigid(ref,target,fit){
 const center=points=>[0,1,2].map(d=>mean(fit.map(i=>points[i][d])));
 const a=center(ref),b=center(target);
 const [[xx,xy,xz],[yx,yy,yz],[zx,zy,zz]]=[0,1,2].map(d=>[0,1,2].map(e=>
   fit.reduce((s,i)=>s+(ref[i][d]-a[d])*(target[i][e]-b[e]),0)));
 const m=[
  [xx+yy+zz,yz-zy,zx-xz,xy-yx],
  [yz-zy,xx-yy-zz,xy+yx,zx+xz],
  [zx-xz,xy+yx,yy-xx-zz,yz+zy],
  [xy-yx,zx+xz,yz+zy,zz-xx-yy]
 ];
 const v=m.map((row,i)=>row.map((_,j)=>Number(i===j)));
 for(let sweep=0;sweep<20;sweep++){
  for(let i=0;i<3;i++)for(let j=i+1;j<4;j++){
   if(Math.abs(m[i][j])<1e-12)continue;
   const theta=Math.atan2(2*m[i][j],m[j][j]-m[i][i])/2;
   const c=Math.cos(theta),s=Math.sin(theta);
   function rotate(row){
    const x=row[i],y=row[j];
    row[i]=c*x-s*y;row[j]=s*x+c*y;
   }
   m.forEach(rotate);v.forEach(rotate);
   for(let k=0;k<4;k++){
    const x=m[i][k],y=m[j][k];
    m[i][k]=c*x-s*y;m[j][k]=s*x+c*y;
   }
  }
 }
 const best=[0,1,2,3].reduce((i,j)=>m[i][i]>m[j][j]?i:j);
 const [w,x,y,z]=v.map(row=>row[best]);
 const R=[
  [1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],
  [2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],
  [2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]
 ];
 return p=>R.map((row,d)=>b[d]+row.reduce((s,r,k)=>s+r*(p[k]-a[k]),0));
}
function evaluate(ref,target){
 const order=ref.map((_,i)=>i).sort((a,b)=>ref[a][0]-ref[b][0]);
 const rows=[];
 for(let f=0;f<5;f++){
  const test=order.slice(Math.floor(f*ref.length/5),Math.floor((f+1)*ref.length/5));
  const fit=order.filter(i=>!test.includes(i));
  // Non-collinear training correspondences are needed to determine rotation.
  for(const cloud of [ref,target]){
   const origin=cloud[fit[0]];
   const [x,y,z]=sub(cloud[fit[1]],origin);
   assert(fit.some(i=>{
    const [u,v,w]=sub(cloud[i],origin);
    return Math.hypot(y*w-z*v,z*u-x*w,x*v-y*u)>1e-8;
   }));
  }
  const transform=rigid(ref,target,fit);
  const delta=fit.map(i=>sub(target[i],ref[i]));
  const shift=[0,1,2].map(d=>mean(delta.map(v=>v[d])));
  const weights=solve(fit.map((i,r)=>fit.map(j=>kernel(ref[i],ref[j])+(i===j ? 0.05 : 0))
   .concat(sub(delta[r],shift),sub(target[i],transform(ref[i])))),fit.length);
  for(const i of test){
   const p=ref[i],q=target[i],t=p.map((x,d)=>x+shift[d]),rotated=transform(p);
   const basis=fit.map(j=>kernel(p,ref[j]));
   const local=(base,offset)=>base.map((x,d)=>x+fit.reduce((s,j,r)=>s+basis[r]*weights[r][d+offset],0));
   const predictions=[p,t,rotated,local(t,0),local(rotated,3)];
   rows[i]={p,q,predictions,errors:predictions.map(v=>distance(v,q)),fold:f+1,
    nearest:Math.min(...fit.map(j=>distance(p,ref[j])))};
  }
 }
 const stats=models.map((_,d)=>{
  const a=rows.map(r=>r.errors[d]).sort((x,y)=>x-y);
  return [mean(a),Math.sqrt(mean(a.map(x=>x*x))),a[Math.ceil(.95*a.length)-1],a.at(-1)];
 });
 return {rows,stats};
}
const models=['Unchanged','Translation','Rigid','Nonlinear','Rigid + local'];
let results,version=0;
function inspect(i){
 el('Point').value=String(i);
 draw();
}
function draw(){
 const rows=results[el('Phase').value].rows,angle=+el('Angle').value*Math.PI/180;
 const model=+el('Model').value,index=+el('Point').value,selected=rows[index];
 const mm=value=>value.toFixed(3)+' mm';
 el('Detail').textContent='Point '+(index+1)+' · held-out group '+selected.fold+'/5 · nearest training point '+mm(selected.nearest)
  +' · observed motion '+mm(selected.errors[0])+' · '+models[model]+' error '+mm(selected.errors[model]);
 const project=([x,y,z])=>[x*Math.cos(angle)-y*Math.sin(angle),-z];
 const points=rows.map(({p,q,predictions})=>[p,q,predictions[model]].map(v=>project(v.map((x,i)=>p[i]+(x-p[i])*(el('Zoom').checked?5:1)))));
 const axes=[0,1].map(d=>points.flat().map(v=>v[d]));
 const center=axes.map(a=>(Math.min(...a)+Math.max(...a))/2);
 const scale=Math.min(...axes.map((a,i)=>(i?340:460)/Math.max(1,Math.max(...a)-Math.min(...a))));
 function svg(tag,attrs={}){
  const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
  for(const [name,value] of Object.entries(attrs))node.setAttribute(name,String(value));
  return node;
 }
 el('Plot').replaceChildren(...points.map((set,i)=>{
  const [[x,y],[u,v],[a,b]]=set.map(pair=>pair.map((val,j)=>(val-center[j])*scale+(j?190:250)));
  const group=svg('g'),title=svg('title');
  title.textContent=`Point ${i+1} · error ${rows[i].errors[model].toFixed(2)} mm`;
  group.append(title,
   svg('path',{d:`M${u} ${v} L${x} ${y} ${a} ${b}`,stroke:'#a7c7ce',fill:'none'}),
   svg('circle',{cx:x,cy:y,r:5,fill:'none',stroke:'white'}),
   svg('circle',{cx:u,cy:v,r:3.5,fill:'#73efda'}),
   svg('path',{d:`M${a} ${b-4}l4 4 -4 4 -4 -4z`,stroke:'#ffbc72',fill:'none'}));
  group.append(svg('circle',{cx:x,cy:y,r:10,fill:'transparent'}));
  if(index===i)group.append(svg('circle',{cx:x,cy:y,r:12,fill:'none',stroke:'#ffdc85','stroke-width':2}));
  group.onclick=()=>inspect(i);
  return group;
 }));
}
function tr(name,nums){
 const row=document.createElement('tr'),heading=document.createElement('th');
 heading.scope='row';
 heading.textContent=name;
 row.append(heading);
 for(const value of nums)row.insertCell().textContent=value.toFixed(3);
 return row;
}
function render(){
 const {stats,rows}=results[el('Phase').value];
 el('Stats').replaceChildren(...stats.map((s,i)=>tr(models[i],s)));
 const model=+el('Model').value;
 const worst=rows.findIndex(r=>r.errors[model]===stats[model][3]);
 el('Peak').onclick=()=>inspect(worst);
 el('Worst').textContent=models[model]+' · largest error at point '+(worst+1)+' · '+stats[model][3].toFixed(3)+' mm';
 const baseline=model===2?1:2,diff=stats[model][0]-stats[baseline][0];
 el('Result').textContent=models[model]+' vs '+models[baseline]+' · '+(Math.abs(diff)<.0005?'Mean errors differ by less than 0.0005 mm.':Math.abs(diff).toFixed(3)+' mm '+(diff>0?'higher':'lower')+' mean error.');
 draw();
}
function load(data){
 const keys=validate(data),ref=data.phases[data.reference];
 results=Object.fromEntries(keys.map(k=>[k,evaluate(ref,data.phases[k])]));
 el('Point').replaceChildren(...ref.map((_,i)=>new Option(String(i+1),String(i))));
 el('Model').value='4';
 el('Phase').replaceChildren(...keys.map(k=>new Option(data===sample?(k==='30'?'30 · Rotation and translation':'60 · Asymmetric motion'):k,k)));
 el('Phase').value=data===sample?'60':keys[0];
 el('All').replaceChildren(...keys.map(k=>tr(k,results[k].stats.map(s=>s[0]))));
 el('Example').hidden=data!==sample;
 el('Source').textContent=(data===sample?'Synthetic example':'Local series')+' · reference '+data.reference+' · '+ref.length+' points · '+keys.length+' comparisons';
 el('Error').textContent='';
 render();
}
el('Phase').onchange=el('Model').onchange=render;
el('Point').onchange=draw;
el('Zoom').onchange=el('Angle').oninput=draw;
el('File').onchange=async e=>{
 const file=e.target.files[0]; e.target.value='';
 if(!file)return;
 const token=++version;
 try{
  assert(file.size<=262144);
  const text=await localText(file);
  if(token===version)load(localJSON(text));
 }catch{
  if(token===version){load(sample);el('Error').textContent='Invalid series. Check size, schema, units and point geometry. Showing the synthetic example.'}
 }
};
function reset(){version++;load(sample)}
el('Clear').onclick=reset;
window.addEventListener('pagehide',reset);
reset();

document.getElementById("moFile").disabled = false;
