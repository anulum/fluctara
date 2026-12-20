/* SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Human Holonomic Atlas research viewer
Local landmark cohort validation. */

"use strict";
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
const el=id=>document.getElementById(id);
let cases=[],version=0;
const sample={"schema":"fluctara.motion.cohort.v2","unit":"mm","fit_count":32,"reference_modality":"optical","target_modality":"mri","cases":[{"points":72,"status":"ok","rigid":{"mean":1.4500870628443283,"rms":1.5492022557070846,"p95":2.328717572448518,"max":2.7215409773256938},"local":{"mean":0.6634234387390363,"rms":0.7467079128857408,"p95":1.2494816436149896,"max":1.771761861800106}},{"points":48,"status":"ok","rigid":{"mean":0.7722018214432498,"rms":0.8011288840269556,"p95":1.0662665607363764,"max":1.0662665607363764},"local":{"mean":1.3782927886660588,"rms":1.429052245825127,"p95":2.1154218860709633,"max":2.1154218860709633}},{"points":96,"status":"pose","rigid":null,"local":null},{"points":52,"status":"ok","rigid":{"mean":1.7484120053214084e-14,"rms":1.922571644210669e-14,"p95":3.102273850532274e-14,"max":3.552713678800501e-14},"local":{"mean":4.8838154812577154e-15,"rms":6.543888774244808e-15,"p95":1.432144669219779e-14,"max":1.464821375527116e-14}},{"points":64,"status":"bound","rigid":{"mean":90.20074651655287,"rms":95.30778877434733,"p95":140.8986505887681,"max":170.0616155823842},"local":null},{"points":80,"status":"ok","rigid":{"mean":1.4199300060535578,"rms":1.5239193326067664,"p95":2.33319470058932,"max":3.0457069466211566},"local":{"mean":0.6544814617901656,"rms":0.7130022585842307,"p95":1.116726024655488,"max":1.4273706916043465}}]};
const tolerance=1e-9;
function distance(v){
 if(v<=tolerance)return "0.000";
 return v<.0005?v.toExponential(2):v.toFixed(3);
}
function change(cell,diff,limit){
 const magnitude=Math.abs(diff),tie=magnitude<=tolerance;
 cell.textContent=tie?"0.000":(diff<0?"−":"+")+distance(magnitude);
 if(!tie)cell.className=diff<0?"better":"warn";
 const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
 svg.setAttribute("aria-hidden","true");
 svg.setAttribute("viewBox","0 0 160 18");
 svg.setAttribute("preserveAspectRatio","none");
 function line(x,y,end,bottom,width,opacity){
  const l=document.createElementNS(svg.namespaceURI,"line");
  for(const [k,v] of Object.entries({x1:x,y1:y,x2:end,y2:bottom,"stroke-width":width,opacity,stroke:"currentColor"}))
   l.setAttribute(k,v);
  svg.append(l);
 }
 line(0,9,160,9,1,.35);
 line(80,0,80,18,2,1);
 if(!tie)line(80,9,80+78*diff/limit,9,7,1);
 cell.append(svg);
}
function reset(){
 version++;
 cases=[];
 el("pairTitle").textContent="All scan pairs";
 el("example").hidden=false;
 for(const id of ["rows","chart","protocol","source","blocked","result","message","kind","compared","matches","poses","bounds","range"]) el(id).replaceChildren();
 el("clear").hidden=el("review").hidden=true;
 el("metric").value="mean";
 el("file").value="";
}
function fields(value,names){
 return value&&typeof value==="object"&&!Array.isArray(value)&&
 Object.keys(value).length===names.length&&names.every(name=>Object.hasOwn(value,name));
}
// The coordinate cube bounds input points, not post-fit distances.
// See sensory-registration.md for the conservative solver output bound.
function valid(m){
 return fields(m,["mean","rms","p95","max"]) && [m.mean,m.rms,m.p95,m.max].every(x=>Number.isFinite(x)&&x>=0&&x<=1000000)
 && m.mean<=m.rms+1e-9 && m.rms<=m.max+1e-9 && m.p95<=m.max;
}
function check(c){
 return fields(c,["points","status","rigid","local"]) && Number.isInteger(c.points)&&c.points>32&&c.points<=10000 &&
 (c.status==="pose" ? c.rigid===null&&c.local===null :
 valid(c.rigid)&&(c.status==="bound" ? c.local===null : c.status==="ok"&&valid(c.local)));
}
function show(report){
 const declared=report.schema==="fluctara.motion.cohort.v2";
 const keys=["schema","fit_count","unit","cases"];
 const modalities=new Map([["ct","CT"],["mri","MRI"],["optical","Optical"]]);
 if(declared){
  keys.push("reference_modality","target_modality");
  if(!modalities.has(report.reference_modality)||!modalities.has(report.target_modality))throw Error();
 }else if(report.schema!=="fluctara.motion.cohort.v1")throw Error();
 if(!fields(report,keys)||report.fit_count!==32||report.unit!=="mm"||
 !Array.isArray(report.cases)||!report.cases.length||report.cases.length>100||!report.cases.every(check)) throw Error();
 cases=report.cases;
 const demo=report===sample;
 el("pairTitle").textContent=demo?"All scan pairs · synthetic example":"All scan pairs";
 el("example").hidden=true;
 el("kind").textContent=demo?"Synthetic example · simulated landmarks only":"Local cohort · report supplied by you";
 el("kind").classList.toggle("warn",demo);
 el("protocol").textContent=declared?
  modalities.get(report.reference_modality)+" → "+modalities.get(report.target_modality)+
  " · 32 preselected fit landmarks · One pair per declared participant. Identity unverified.":
  "Reference-based selection · Modalities and participant grouping unknown.";
 el("clear").hidden=el("review").hidden=false;
 render();
}
function render(){
 const metric=el("metric").value, pairs=cases.filter(c=>c.local);
 const chart=el("chart"),rows=el("rows");
 chart.replaceChildren();
 rows.replaceChildren();
 let lower=0,higher=0;
 const limit=Math.max(0,...pairs.map(c=>Math.abs(c.local[metric]-c.rigid[metric])));
 const matched=pairs.reduce((n,c)=>n+c.points-32,0);
 el("compared").textContent=pairs.length+" / "+cases.length;
 el("matches").textContent=matched;
 el("poses").textContent=cases.filter(c=>c.status==="pose").length;
 el("bounds").textContent=cases.filter(c=>c.status==="bound").length;
 el("range").textContent=limit>tolerance?
  "Change from rigid · Lower ← 0 → Higher · Scale ±"+distance(limit)+" mm":
  pairs.length?"All compared pairs are tied.":"No changes to plot.";
 cases.forEach((c,i)=>{
  const row=rows.insertRow(),heading=document.createElement("th");
  heading.scope="row";
  heading.textContent=i+1;
  row.append(heading);
  row.insertCell().textContent=c.points-32;
  row.insertCell().textContent=c.rigid?distance(c.rigid[metric]):"Pose";
  row.insertCell().textContent=c.local?distance(c.local[metric]):c.status==="bound"?"Bound":"—";
  const cell=row.insertCell();
  if(!c.local){
   cell.className="reason warn";
   cell.textContent=c.status==="pose"?"Pose rejected":"Local fit rejected";
   return;
  }
  const diff=c.local[metric]-c.rigid[metric];
  change(cell,diff,limit);
  if(diff>tolerance)higher++;
  if(diff< -tolerance)lower++;
 });
 el("source").textContent=pairs.length+" of "+cases.length+" pairs · "+matched+" held-out matches in comparison";
 el("blocked").textContent=(cases.length-pairs.length)+" pairs outside the comparison";
 if(cases.some(c=>c.rigid?.max>40000||c.local?.max>40000)){
  el("blocked").textContent+=" · Extreme residual above 40,000 mm. Check units, coordinate frames and point matches.";
 }
 el("result").textContent=pairs.length?"Lower in "+lower+(lower===1?" pair":" pairs")+" · higher in "+higher+" · tied in "+(pairs.length-lower-higher):"No paired estimates available.";
 if(!pairs.length)return;
 const values=["rigid","local"].map(key=>pairs.reduce((n,c)=>n+c[key][metric],0)/pairs.length);
 values.forEach((v,i)=>{
  const line=document.createElement("div"),bar=document.createElement("progress"),value=document.createElement("strong");
  const label=i?"Rigid + local":"Rigid";
  bar.max=Math.max(...values,0.001);
  bar.value=v<=tolerance?0:v;
  bar.setAttribute("aria-label",label);
  value.textContent=distance(v)+" mm";
  line.append(label,bar,value);
  chart.append(line);
 });
}
el("load").onclick=()=>el("file").click();
el("example").onclick=()=>{reset();show(sample);el("metric").focus()};
el("clear").onclick=()=>{reset();el("load").focus()};
el("metric").onchange=render;
el("file").onchange=async()=>{
 const file=el("file").files[0];
 reset();
 const current=version;
 try{
  if(!file||file.size>262144)throw Error();
  const text=await localText(file);
  if(current===version)show(localJSON(text));
 }catch{
  if(current===version){reset();el("message").textContent="Invalid cohort report. Check the format and file size.";}
 }
};
window.addEventListener("pagehide",reset);

document.getElementById("file").disabled = false;
document.getElementById("load").disabled = false;
document.getElementById("example").disabled = false;
