/* SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Human Holonomic Atlas research viewer
Local predicted organ motion review. */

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
const get=id=>document.getElementById(id);
const names={Heart:'Heart',Liver:'Liver',LeftKidney:'Left kidney',RightKidney:'Right kidney',Spleen:'Spleen',Brain:'Brain',Spine:'Spine',LeftLung:'Left lung',RightLung:'Right lung',Bladder:'Bladder'};
const fixed=x=>x.toFixed(3);
const percentage=(n,d)=>(100*n/d).toFixed(2)+'%';
function check(ok){if(!ok)throw Error('invalid report')}
function valid(data){
 const {schema,phase,reference,interior,scope,model}=data;
 check(schema==='fluctara.motion.surface.v1'&&model==='rigid_plus_local'&&scope==='regional_visualization_only');
 check([phase,reference].every(x=>typeof x==='string'&&/^[0-9]{2}$/.test(x))&&phase!==reference);
 check(interior.method==='voxel_center_forward_jacobian');
 const layers=interior.layers;
 check(Object.keys(layers).length>0);
 const count=n=>Number.isSafeInteger(n)&&n>=0;
 const near=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=1e-8*Math.max(1,Math.abs(a),Math.abs(b));
 for(const [name,l] of Object.entries(layers)){
  check(Object.hasOwn(names,name)&&Array.isArray(l.slices)&&l.slices.length>0&&l.slices.length<=4096);
  let k=-1;
  for(const r of [l,...l.slices]){
   check(count(r.voxels)&&r.voxels>0&&r.voxels<=134217728);
   for(const n of [r.outside_fit_hull,r.outside_source_grid])check(count(n)&&n<=r.voxels);
   check([r.mean_shift_mm,r.max_shift_mm,r.min_jacobian,r.max_jacobian].every(Number.isFinite));
   check(r.mean_shift_mm>=0&&r.mean_shift_mm<=r.max_shift_mm+1e-8&&r.max_shift_mm<1e9);
   check(r.min_jacobian>0&&r.max_jacobian>=r.min_jacobian&&r.max_jacobian<=8);
   if(r===l)continue;
   check(count(r.k)&&r.k>k&&r.k<4096);
   k=r.k;
   check(Number.isFinite(r.mean_jacobian)&&r.mean_jacobian>0&&r.mean_jacobian>=r.min_jacobian-1e-8&&r.mean_jacobian<=r.max_jacobian+1e-8);
  }
  const sum=fn=>l.slices.reduce((s,r)=>s+fn(r),0);
  for(const key of ['voxels','outside_fit_hull','outside_source_grid'])check(l[key]===sum(r=>r[key]));
  check(near(l.mean_shift_mm,sum(r=>r.voxels*r.mean_shift_mm)/l.voxels));
  check(near(l.max_shift_mm,Math.max(...l.slices.map(r=>r.max_shift_mm))));
  check(near(l.min_jacobian,Math.min(...l.slices.map(r=>r.min_jacobian)))&&near(l.max_jacobian,Math.max(...l.slices.map(r=>r.max_jacobian))));
  check(Number.isFinite(l.reference_mm3)&&l.reference_mm3>0&&l.predicted_mm3>0&&near(l.predicted_mm3/l.reference_mm3,sum(r=>r.voxels*r.mean_jacobian)/l.voxels));
 }
 return layers;
}
let layers,version=0;
const current=()=>layers[get('organ').value];
function values(){
 const key=get('metric').value;
 return current().slices.map(r=>key==='mean_jacobian'?100*(r[key]-1):key==='outside_fit_hull'?100*r[key]/r.voxels:r[key]);
}
function draw(){
 if(!layers)return;
 const canvas=get('plot'),w=canvas.clientWidth,h=canvas.clientHeight;
 if(!w||!h)return;
 const dpr=Math.min(2,devicePixelRatio);
 canvas.width=w*dpr;canvas.height=h*dpr;
 const ctx=canvas.getContext('2d');
 ctx.scale(dpr,dpr);
 const a=values(),i=+get('slice').value,r=current().slices[i];
 const lo=Math.min(0,...a),hi=Math.max(0,...a);
 const x=j=>12+(j+.5)*(w-24)/a.length;
 const y=v=>hi===lo?h/2:28+(hi-v)*(h-56)/(hi-lo);
 ctx.strokeStyle='#42626c';
 for(const v of new Set([lo,0,hi])){
  ctx.beginPath();ctx.moveTo(0,y(v));ctx.lineTo(w,y(v));ctx.stroke();
 }
 ctx.fillStyle='#cae3e8';ctx.font='13px system-ui';
 ctx.fillText(fixed(hi),0,16);ctx.fillText(fixed(lo),0,h-4);
 ctx.fillStyle='#74dacc';
 const bar=Math.max(1,.8*(w-24)/a.length);
 a.forEach((v,j)=>ctx.fillRect(x(j)-bar/2,y(0),bar,y(v)-y(0)));
 ctx.fillStyle='#ffbe76';ctx.fillRect(x(i)-1,22,2,h-44);
 ctx.beginPath();ctx.arc(x(i),y(a[i]),5,0,Math.PI*2);ctx.fill();
 get('slice').setAttribute('aria-valuetext','Slice '+r.k);
 get('readout').textContent='Slice '+r.k+' · '+r.voxels.toLocaleString('en-GB')+' voxels · mean movement '+fixed(r.mean_shift_mm)+' mm · volume change '+fixed(100*(r.mean_jacobian-1))+'% · '+percentage(r.outside_fit_hull,r.voxels)+' beyond landmarks · '+r.outside_source_grid+' outside the image';
}
function peak(){
 const a=values();
 get('slice').value=String(a.reduce((best,v,i)=>Math.abs(v)>Math.abs(a[best])?i:best,0));
 draw();
}
function profile(){
 const l=current();
 get('slice').max=String(l.slices.length-1);
 get('heading').textContent=names[get('organ').value]+' · '+get('metric').selectedOptions[0].text;
 get('coverage').textContent=l.outside_fit_hull+' of '+l.voxels+' voxel centres lie beyond the fit landmarks. '+l.outside_source_grid+' leave the image grid.';
 get('stats').replaceChildren(...[
  ['Reference volume',fixed(l.reference_mm3/1000)+' mL'],
  ['Predicted volume',fixed(l.predicted_mm3/1000)+' mL'],
  ['Mean movement',fixed(l.mean_shift_mm)+' mm'],
  ['Beyond landmarks',percentage(l.outside_fit_hull,l.voxels)]
 ].map(([label,text])=>{
  const item=document.createElement('div'),dt=document.createElement('dt'),dd=document.createElement('dd');
  dt.textContent=label;dd.textContent=text;item.append(dt,dd);return item;
 }));
 peak();
}
function clear(){
 version++;layers=null;
 get('plot').width=0;
 get('review').hidden=get('clear').hidden=true;
 get('file').value='';get('metric').selectedIndex=0;
 get('slice').max='0';get('slice').removeAttribute('aria-valuetext');
 for(const id of ['source','organ','stats','heading','coverage','readout','message'])get(id).replaceChildren();
}
get('load').onclick=()=>get('file').click();
get('clear').onclick=()=>{clear();get('load').focus()};
get('file').onchange=async e=>{
 const file=e.target.files[0];
 if(!file)return;
 clear();
 const ticket=version;
 get('clear').hidden=false;
 try{
  check(file.size>0&&file.size<=24*1024*1024);
  const text=await localText(file);
  if(ticket!==version)return;
  const data=localJSON(text);
  layers=valid(data);
  get('source').textContent='Local prediction · phase '+data.reference+' → '+data.phase;
  get('organ').replaceChildren(...Object.keys(layers).map(k=>new Option(names[k],k)));
  get('review').hidden=false;profile();get('organ').focus();
 }catch{
  if(ticket!==version)return;
  clear();get('message').textContent='Invalid report. Choose a FLUCTARA motion JSON with interior statistics up to 24 MiB.';
 }
};
get('organ').onchange=get('metric').onchange=profile;
get('slice').oninput=draw;
get('peak').onclick=peak;
get('plot').onclick=e=>{
 const canvas=get('plot');
 get('slice').value=String(Math.floor((e.clientX-canvas.getBoundingClientRect().left-12)*current().slices.length/(canvas.clientWidth-24)));
 draw();
};
window.addEventListener('resize',draw);
window.addEventListener('pagehide',clear);
clear();

document.getElementById("file").disabled = false;
document.getElementById("load").disabled = false;
