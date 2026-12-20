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
function reset(){
 version++;
 cases=[];
 for(const id of ["rows","chart","protocol","source","blocked","result","message"]) el(id).replaceChildren();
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
 cases.forEach((c,i)=>{
  const row=rows.insertRow(),heading=document.createElement("th");
  heading.scope="row";
  heading.textContent=i+1;
  row.append(heading);
  row.insertCell().textContent=c.points-32;
  row.insertCell().textContent=c.rigid?c.rigid[metric].toFixed(3):"Pose";
  row.insertCell().textContent=c.local?c.local[metric].toFixed(3):c.status==="bound"?"Bound":"—";
  const diff=c.local?c.local[metric]-c.rigid[metric]:null;
  row.insertCell().textContent=diff===null?"—":diff.toFixed(3);
  if(diff>1e-9) higher++;
  if(diff< -1e-9) lower++;
 });
 el("source").textContent=pairs.length+" of "+cases.length+" pairs · "+pairs.reduce((n,c)=>n+c.points-32,0)+" held-out matches in comparison";
 el("blocked").textContent=(cases.length-pairs.length)+" pairs outside the comparison";
 if(cases.some(c=>c.rigid?.max>40000||c.local?.max>40000)){
  el("blocked").textContent+=" · Extreme residual above 40,000 mm. Check units, coordinate frames and point matches.";
 }
 el("result").textContent=pairs.length?"Lower in "+lower+" pairs · higher in "+higher+" · tied in "+(pairs.length-lower-higher):"No paired estimates available.";
 if(!pairs.length)return;
 const values=["rigid","local"].map(key=>pairs.reduce((n,c)=>n+c[key][metric],0)/pairs.length);
 values.forEach((v,i)=>{
  const line=document.createElement("div"),bar=document.createElement("progress"),value=document.createElement("strong");
  const label=i?"Rigid + local":"Rigid";
  bar.max=Math.max(...values,0.001);
  bar.value=v;
  bar.setAttribute("aria-label",label);
  value.textContent=v.toFixed(3)+" mm";
  line.append(label,bar,value);
  chart.append(line);
 });
}
el("load").onclick=()=>el("file").click();
el("clear").onclick=reset;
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
