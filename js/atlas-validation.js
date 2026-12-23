/* SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Human Holonomic Atlas research viewer
Local phase mask validation. */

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
// Synthetic example, made by scripts/build_atlas_examples.py
const sample={"schema":"fluctara.motion.validation.v1","reference":"00","label":2,"margin_mm":10.0,"held_out":[4,8,12,16,20,24,28,32,36,40,44,48],"source":{"faces":3262,"scored":3262,"touches_edge":false},"phases":{"30":{"target":{"faces":3268,"scored":3268,"touches_edge":false},"models":{"unchanged":{"forward":{"mean_mm":4.038768403246688,"p95_mm":6.928203230275509},"reverse":{"mean_mm":4.036364282487881,"p95_mm":6.928203230275509},"mean_mm":4.037566342867285,"hd95_mm":6.928203230275509,"held_out_mean_mm":5.507580962909265},"rigid":{"forward":{"mean_mm":1.7859537036606756,"p95_mm":2.864542809263632},"reverse":{"mean_mm":1.7900299672656772,"p95_mm":2.847116132011486},"mean_mm":1.7879918354631763,"hd95_mm":2.864542809263632,"held_out_mean_mm":0.8426303108087613},"rigid_plus_local":{"forward":{"mean_mm":1.7616274898000932,"p95_mm":2.6983529589132376},"reverse":{"mean_mm":1.7655570778307685,"p95_mm":2.7259077922930675},"mean_mm":1.7635922838154308,"hd95_mm":2.7259077922930675,"held_out_mean_mm":0.3810349472884195}}},"60":{"target":{"faces":3224,"scored":3224,"touches_edge":false},"models":{"unchanged":{"forward":{"mean_mm":7.912341477185929,"p95_mm":12.649110640673518},"reverse":{"mean_mm":7.7799321400581825,"p95_mm":12.649110640673518},"mean_mm":7.846136808622056,"hd95_mm":12.649110640673518,"held_out_mean_mm":11.149156669385091},"rigid":{"forward":{"mean_mm":2.1638559558988186,"p95_mm":3.4811195986269516},"reverse":{"mean_mm":2.139960009455225,"p95_mm":3.397341233221557},"mean_mm":2.151907982677022,"hd95_mm":3.4811195986269516,"held_out_mean_mm":1.6600378974719703},"rigid_plus_local":{"forward":{"mean_mm":1.8819431577106862,"p95_mm":2.861303521683999},"reverse":{"mean_mm":1.881231374890072,"p95_mm":2.9076552855440916},"mean_mm":1.8815872663003792,"hd95_mm":2.9076552855440916,"held_out_mean_mm":0.716264084491358}}}}};
// End synthetic example
const get=id=>document.getElementById(id);
const models=['unchanged','rigid','rigid_plus_local'],names=['Unchanged','Rigid','Rigid + local'];
const assert=ok=>{if(!ok)throw Error('invalid')};
const count=n=>Number.isSafeInteger(n)&&n>0;
const distance=n=>Number.isFinite(n)&&n>=0&&n<1e9;
const phaseKey=k=>typeof k==='string'&&/^[0-9]{2}$/.test(k);
const validBoundary=b=>count(b.faces)&&b.faces<=2000000&&count(b.scored)&&b.scored<=b.faces&&typeof b.touches_edge==='boolean';
function validate(d){
 assert(d.schema==='fluctara.motion.validation.v1'&&phaseKey(d.reference)&&count(d.label));
 assert(distance(d.margin_mm)&&d.margin_mm>0&&validBoundary(d.source));
 const held=d.held_out;
 assert(Array.isArray(held)&&held.length>0&&held.length<=96&&held.every(i=>count(i)&&i<=100)&&new Set(held).size===held.length);
 const keys=Object.keys(d.phases).sort();
 assert(keys.length>0&&keys.length<12);
 for(const key of keys){
  const p=d.phases[key];
  assert(phaseKey(key)&&key!==d.reference&&validBoundary(p.target));
  for(const m of models){
   const a=p.models[m],f=a.forward,r=a.reverse;
   assert([a.mean_mm,a.hd95_mm,a.held_out_mean_mm,f.mean_mm,f.p95_mm,r.mean_mm,r.p95_mm].every(distance));
   assert(Math.abs((f.mean_mm+r.mean_mm)/2-a.mean_mm)<1e-9);
   assert(Math.max(f.p95_mm,r.p95_mm)===a.hd95_mm);
  }
 }
 return keys;
}
let report,keys,version=0;
function render(){
 const field=get('metric').value,phase=get('phase').value;
 const values=k=>models.map(m=>report.phases[k].models[m][field]);
 const series=keys.map(values);
 const means=models.map((_,j)=>series.reduce((sum,row)=>sum+row[j],0)/keys.length);
 get('stats').replaceChildren(...means.map((value,j)=>{
  const box=document.createElement('div'),dt=document.createElement('dt'),dd=document.createElement('dd');
  dt.textContent=names[j]+' · phase average';dd.textContent=value.toFixed(3)+' mm';
  box.append(dt,dd);return box;
 }));
 get('heading').textContent='Phase '+phase+' · '+get('metric').selectedOptions[0].text;
 const max=Math.max(...series.flat())||1;
 get('chart').replaceChildren(...values(phase).map((v,i)=>{
  const line=document.createElement('div'),label=document.createElement('span'),num=document.createElement('strong'),bar=document.createElement('progress');
  label.textContent=names[i];num.textContent=v.toFixed(3)+' mm';bar.max=max;bar.value=v;
  bar.setAttribute('aria-label',names[i]+' distance in mm');
  line.append(label,bar,num);return line;
 }));
 const t=report.phases[phase].target,s=report.source;
 get('sample').textContent=field==='held_out_mean_mm'?report.held_out.length+' check points per phase.':
  'Boundary queries · reference '+s.scored+' of '+s.faces+' · target '+t.scored+' of '+t.faces;
 get('rows').replaceChildren(...series.map((row,i)=>{
  const tr=document.createElement('tr'),th=document.createElement('th');
  th.scope='row';th.textContent=keys[i];tr.append(th);
  if(keys[i]===phase)tr.setAttribute('aria-current','true');
  for(const value of row)tr.insertCell().textContent=value.toFixed(3);
  return tr;
 }));
 const gap=means[2]-means[1];
 get('result').textContent='Rigid + local vs rigid · '+(Math.abs(gap)<.0005?'averages differ by less than 0.0005 mm.':Math.abs(gap).toFixed(3)+' mm '+(gap>0?'higher':'lower')+' on average.');
}
function show(d,origin){
 keys=validate(d);report=d;
 get('phase').replaceChildren(...keys.map(k=>new Option(k,k)));
 get('source').textContent=origin+' · reference '+d.reference+' · label '+d.label+' · '+keys.length+' target phase(s) · '+d.margin_mm+' mm edge margin';
 get('edge').textContent=d.source.touches_edge||keys.some(k=>d.phases[k].target.touches_edge)?
 'The selected region reaches the image edge. Interpret only the visible boundaries.':'';
 get('review').hidden=false;render();
}
function reset(){
 version++;report=null;keys=null;
 get('review').hidden=get('clear').hidden=true;
 get('file').value='';get('metric').selectedIndex=0;
 for(const id of ['phase','source','edge','stats','heading','chart','sample','rows','result','message'])get(id).replaceChildren();
}
function example(){
 reset();
 show(sample,'Synthetic example · invented shapes and landmarks');
 get('source').className='warn';
}
get('load').onclick=()=>get('file').click();
get('clear').onclick=()=>{example();get('load').focus()};
get('metric').onchange=get('phase').onchange=render;
get('file').onchange=async e=>{
 const file=e.target.files[0];if(!file)return;
 reset();const ticket=version;get('clear').hidden=false;
 try{
  assert(file.size>0&&file.size<=262144);
  const text=await localText(file);
  if(version!==ticket)return;
  show(localJSON(text),'Local comparison');
  get('source').className='';
  get('metric').focus();
 }catch{
  if(version===ticket){
   reset();get('message').textContent='Invalid comparison. Check the phase report and file size.';
   get('clear').hidden=false;
  }
 }
};
window.addEventListener('pagehide',example);
example();

document.getElementById("file").disabled = false;
document.getElementById("load").disabled = false;
