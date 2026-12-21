/* SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Offline segmentation surface review */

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
const $ = id => document.getElementById(id);

function mountSurfaceMap({basis, organs}, labels){
const {names, locale} = labels;
const keys = Object.keys(organs);
const ceiling = Math.max(1, ...keys.map(k => Math.ceil(organs[k].metrics.hausdorff_mm)));
const number = (x,d=2) => x.toFixed(d).replace(".",labels.decimal);
const mm = n => number(n)+" mm";
const canvas = $("map"), ctx = canvas.getContext("2d");
const colors = [[41,104,117],[68,223,208],[255,228,138],[255,131,85],[255,66,117]];
const palette = Array.from({length:257}, (_,i) => {
  const n=Math.min(3,i>>6), t=i/64-n;
  return colors[n].map((v,j) => v*(1-t)+colors[n+1][j]*t);
});
$("cutoff").max=ceiling;
for(let n=0;n<=4;n++){
  const tick=document.createElement("span");
  tick.textContent=number(ceiling*n/4,2).replace(/[.,]00$/,"");
  $("ticks").append(tick);
}
function decode(encoded){
  const bytes=Uint8Array.from(atob(encoded), c=>c.charCodeAt(0)), data=new DataView(bytes.buffer);
  const size=bytes.length/10, coords=new Float64Array(3*size), near=new Uint32Array(size);
  const ijk=i=>[0,2,4].map(offset=>data.getUint16(i*10+offset,true));
  for(let i=0;i<size;i++){
    const [u,v,w]=ijk(i);
    for(let j=0;j<3;j++){
      const row=basis[j];
      coords[3*i+j]=u*row[0]+v*row[1]+w*row[2];
    }
    near[i]=data.getUint32(10*i+6,true);
  }
  return {size,coords,near,ijk};
}
let zoom=1;
let pair, source, target, dist, selected, worst, radius, center, yaw=0, pitch=0, picks, pending=false;
function showPoint(i){
  selected=i;
  $("status").textContent=i===worst ? labels.maximum : labels.selected;
  $("distance").textContent=mm(dist[i]);
  $("coordinates").textContent=labels.point+" I, J, K    "+source.ijk(i).join(" · ")+"\n"+labels.nearest+"    "+target.ijk(source.near[i]).join(" · ");
  schedule();
}
function threshold(){
  const limit=Number($("cutoff").value);
  let count=0;
  for(const d of dist) if(d>=limit) count++;
  $("value").textContent=number(limit,1)+" mm";
  $("count").textContent=count.toLocaleString(locale)+labels.of+dist.length.toLocaleString(locale)+labels.points;
  schedule();
}
function peak(){
  const i=3*worst, x=source.coords[i]-center[0], y=source.coords[i+1]-center[1], z=source.coords[i+2]-center[2];
  yaw=Math.atan2(x,y)+0.34;
  pitch=Math.atan2(z,Math.hypot(x,y))*0.8;
  showPoint(worst);
}
function direction(){
  zoom=1;
  const forward=$("direction").value==="candidate";
  source=forward ? pair.candidate : pair.reference;
  target=forward ? pair.reference : pair.candidate;
  dist=new Float64Array(source.size);
  worst=0;
  for(let i=0;i<source.size;i++){
    const a=3*i,b=3*source.near[i],p=source.coords,q=target.coords;
    dist[i]=Math.hypot(p[a]-q[b],p[a+1]-q[b+1],p[a+2]-q[b+2]);
    if(dist[i]>dist[worst]) worst=i;
  }
  threshold();
  peak();
}
function choose(k){
  const item=organs[k], m=item.metrics;
  pair={reference:decode(item.reference),candidate:decode(item.candidate)};
  for(const button of $("organs").children) button.setAttribute("aria-pressed",button.value===k);
  $("title").textContent=names[k];
  $("dice").textContent=number(m.dice,3);
  $("hd").textContent=mm(m.hd95_mm);
  $("maximum").textContent=mm(m.hausdorff_mm);
  $("centroid").textContent=mm(m.centroid_mm);
  const lo=[Infinity,Infinity,Infinity],hi=lo.map(v=>-v);
  for(const {coords:p} of Object.values(pair)) for(let i=0;i<p.length;i++){
    const j=i%3; lo[j]=Math.min(lo[j],p[i]); hi[j]=Math.max(hi[j],p[i]);
  }
  center=lo.map((v,j)=>(v+hi[j])/2);
  radius=1;
  for(const {coords:p} of Object.values(pair)) for(let i=0;i<p.length;i+=3)
    radius=Math.max(radius,Math.hypot(p[i]-center[0],p[i+1]-center[1],p[i+2]-center[2]));
  $("cutoff").value=0;
  direction();
  // Start on the larger directed maximum so that it agrees with the summary.
  if(dist[worst]+1e-7<m.hausdorff_mm){
    $("direction").selectedIndex=1-$("direction").selectedIndex;
    direction();
  }
}
function schedule(){
  if(!pending){pending=requestAnimationFrame(draw)}
}
function draw(){
  pending=false;
  const W=canvas.width=Math.max(1,canvas.clientWidth), H=canvas.height=Math.max(1,canvas.clientHeight);
  const limit=Number($("cutoff").value);
  const ca=Math.cos(yaw),sa=Math.sin(yaw),ce=Math.cos(pitch),se=Math.sin(pitch);
  const xAxis=[-ca,sa,0], yAxis=[sa*se,ca*se,-ce], zAxis=[sa*ce,ca*ce,se];
  // Fit both projected surfaces at 1x. Zoom about the selected pair's midpoint.
  const offset=[0,0,0];
  let scale=Infinity;
  for(const {coords:q} of Object.values(pair)){
    let dx=0,dy=0;
    for(let i=0;i<q.length;i+=3){
      const x=q[i]-center[0],y=q[i+1]-center[1],z=q[i+2]-center[2];
      dx=Math.max(dx,Math.abs(sa*y-ca*x));
      dy=Math.max(dy,Math.abs(se*(sa*x+ca*y)-ce*z));
    }
    scale=Math.min(scale,.433*W/Math.max(1,dx),.406*H/Math.max(1,dy));
  }
  for(let k=0;k<3;k++){
    const mid=(source.coords[3*selected+k]+target.coords[3*source.near[selected]+k])/2;
    offset[k]=zoom===1?center[k]:mid;
  }
  // Limit zoom only by the visible projection, not separation along the viewing axis.
  const limits=[xAxis,yAxis].map((axis,j)=>{
    const span=axis.reduce((sum,v,k)=>sum+v*(source.coords[3*selected+k]-target.coords[3*source.near[selected]+k]),0);
    return .88*(j?H:W)/Math.max(1e-9,Math.abs(span)*scale);
  });
  const factor=Math.max(1,Math.min(zoom,...limits));
  scale*=factor;
  $("ratio").textContent=number(factor,1)+"×";
  $("out").disabled=zoom===1;
  $("in").disabled=zoom>=3 || factor<zoom;
  const pixels=ctx.createImageData(W,H), depth=new Float32Array(W*H).fill(-Infinity);
  picks=new Int32Array(W*H).fill(-1);
  const [du,dv]=[xAxis,yAxis].map(axis=>scale*axis.reduce((a,v,k)=>a+v*(center[k]-offset[k]),0));
  const p=source.coords;
  const r=Math.max(1,Math.min(13,Math.ceil(scale*.77*Math.max(...basis.map(row=>Math.hypot(...row))))));
  for(let i=0;i<source.size;i++){
    const x=p[3*i]-center[0],y=p[3*i+1]-center[1],z=p[3*i+2]-center[2];
    const u=Math.round(W/2+du+scale*(-ca*x+sa*y)),v=Math.round(H/2+dv+scale*(se*(sa*x+ca*y)-ce*z));
    if(u < -r || u >= W+r || v < -r || v >= H+r) continue;
    const h=(ce*(sa*x+ca*y)+se*z)/radius;
    const hot=dist[i]>=limit, col=hot?palette[Math.round(256*dist[i]/ceiling)]:[67,87,102];
    const shade=.77+.23*h;
    for(let j=-r;j<=r;j++) for(let k=-r;k<=r;k++){
      if(j*j+k*k>r*r || u+k<0 || u+k>=W || v+j<0 || v+j>=H) continue;
      const loc=(v+j)*W+u+k;
      if(h<=depth[loc]) continue;
      depth[loc]=h; picks[loc]=i;
      for(let c=0;c<3;c++) pixels.data[4*loc+c]=col[c]*shade;
      pixels.data[4*loc+3]=255;
    }
  }
  ctx.putImageData(pixels,0,0);
  const project=(obj,i)=>[xAxis,yAxis].map((axis,j)=>(j?H:W)/2+scale*axis.reduce((a,v,k)=>a+v*(obj.coords[3*i+k]-offset[k]),0));
  const [u,v]=project(source,selected),[x,y]=project(target,source.near[selected]);
  for(const [color,width] of [["#051522",4],["white",1.6]]){
    ctx.strokeStyle=color;ctx.lineWidth=width;ctx.beginPath();
    ctx.moveTo(u,v);ctx.lineTo(x,y);ctx.moveTo(x-5,y);ctx.lineTo(x+5,y);ctx.moveTo(x,y-5);ctx.lineTo(x,y+5);
    ctx.moveTo(u+10,v);ctx.arc(u,v,10,0,2*Math.PI);ctx.stroke();
  }
  ctx.font="12px system-ui";ctx.textAlign="center";ctx.fillStyle="#d3e9ef";
  for(let i=0;i<3;i++){
    if(Math.abs(zAxis[i])>.97) continue;
    ctx.beginPath();ctx.moveTo(39,H-42);ctx.lineTo(39+xAxis[i]*23,H-42+yAxis[i]*23);
    ctx.strokeStyle="#94b6bd";ctx.stroke();
    ctx.fillText("RAS"[i],39+xAxis[i]*32,H-38+yAxis[i]*32);
  }
  const length=[50,20,10,5,2,1].find(n=>n*scale<W*.23) || .1;
  ctx.fillRect(W-12-length*scale,H-19,length*scale,2);
  ctx.fillText(length+" mm",W-12-length*scale/2,H-27);
}
let start;
canvas.onpointerdown=e=>{
  canvas.setPointerCapture(e.pointerId);
  start={x:e.clientX,y:e.clientY,yaw,pitch};
};
canvas.onpointermove=e=>{
  if(!start)return;
  yaw=start.yaw+(e.clientX-start.x)*.009;
  pitch=start.pitch+(e.clientY-start.y)*.009;
  schedule();
};
canvas.onpointerup=e=>{
  if(picks && start && Math.hypot(e.clientX-start.x,e.clientY-start.y)<4){
    const box=canvas.getBoundingClientRect();
    const i=picks[Math.floor(e.clientY-box.top)*canvas.width+Math.floor(e.clientX-box.left)];
    if(i>=0)showPoint(i);
  }
  start=null;
};
canvas.onpointercancel=()=>start=null;
canvas.onkeydown=e=>{
  const move={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
  if(move){e.preventDefault();yaw+=move[0]*.15;pitch+=move[1]*.15;schedule()}
};
for(const [id,a,b] of [["front",0,0],["back",Math.PI,0],["side",Math.PI/2,0],["top",0,Math.PI/2]]){
  $(id).onclick=()=>{yaw=a;pitch=b;schedule()};
}
for(const k of keys){
  const button=document.createElement("button");
  button.value=k;button.textContent=names[k];button.onclick=()=>choose(k);
  $("organs").append(button);
}
$("direction").onchange=direction;
$("cutoff").oninput=threshold;
$("peak").onclick=peak;
$("in").onclick=()=>{zoom=Math.min(3,zoom+.5);schedule()};
$("out").onclick=()=>{zoom=Math.max(1,zoom-.5);schedule()};
$("reset").onclick=()=>{zoom=1;schedule()};
const observer=new ResizeObserver(schedule);
observer.observe(canvas);
choose(keys.reduce((a,b)=>organs[a].metrics.hausdorff_mm>=organs[b].metrics.hausdorff_mm?a:b));
return () => {
  observer.disconnect();
  if(pending) cancelAnimationFrame(pending);
};
}

const names={Heart:"Heart", Liver:"Liver", LeftKidney:"Left kidney", RightKidney:"Right kidney",
             Spleen:"Spleen", Bladder:"Bladder", Brain:"Brain"};
const english={names,locale:"en",decimal:".",maximum:"LARGEST GAP IN THIS DIRECTION",
               selected:"SELECTED POINT",point:"Voxel",nearest:"Nearest",of:" of ",points:" points"};
function check(ok){
  if(!ok) throw new Error("Invalid map");
}
function unpack(text){
  check(typeof text==="string" && text.length>0 && text.length<=13333336);
  const bytes=Uint8Array.from(atob(text),c=>c.charCodeAt(0));
  check(bytes.length>0 && bytes.length%10===0 && bytes.length<=10000000);
  return new DataView(bytes.buffer);
}
function directed(from,to,basis){
  const distances=new Float64Array(from.byteLength/10);
  for(let offset=0;offset<from.byteLength;offset+=10){
    const link=from.getUint32(offset+6,true)*10;
    check(link<to.byteLength);
    const u=from.getUint16(offset,true)-to.getUint16(link,true);
    const v=from.getUint16(offset+2,true)-to.getUint16(link+2,true);
    const w=from.getUint16(offset+4,true)-to.getUint16(link+4,true);
    let square=0;
    for(const row of basis) square+=(u*row[0]+v*row[1]+w*row[2])**2;
    distances[offset/10]=Math.sqrt(square);
  }
  distances.sort();
  const pos=.95*(distances.length-1), t=pos-Math.floor(pos);
  return [distances.at(-1),distances[Math.floor(pos)]*(1-t)+distances[Math.ceil(pos)]*t];
}
function readReport(text){
  // Never parse imported HTML as a document or attach it to the page.
  const marker='<'+'script id="data" type="application/json">';
  const start=text.indexOf(marker);
  const end=text.indexOf('<'+'/script>',start+marker.length);
  check(start>=0 && text.lastIndexOf(marker)===start && end>start+marker.length);
  const map=localJSON(text.slice(start+marker.length,end));
  const {basis,organs}=map;
  const triple=a=>Array.isArray(a)&&a.length===3;
  check(triple(basis)&&basis.every(row=>triple(row)&&row.every(n=>Number.isFinite(n)&&Math.abs(n)<10000)));
  const [[a,b,c],[d,e,f],[g,h,i]]=basis;
  check(Math.abs(a*(e*i-f*h)-b*(d*i-f*g)+c*(d*h-e*g))>1e-12);
  const keys=Object.keys(organs);
  check(keys.length>0 && keys.every(k=>Object.hasOwn(names,k)));
  for(const key of keys){
    const {reference,candidate,metrics:m}=organs[key];
    check([m.dice,m.centroid_mm,m.hd95_mm,m.hausdorff_mm].every(n=>Number.isFinite(n)&&n>=0));
    check(m.dice<=1 && m.hd95_mm<=m.hausdorff_mm && m.hausdorff_mm<=10000);
    const ref=unpack(reference),pred=unpack(candidate);
    const left=directed(ref,pred,basis),right=directed(pred,ref,basis);
    check(Math.abs(Math.max(left[0],right[0])-m.hausdorff_mm)<1e-6);
    check(Math.abs(Math.max(left[1],right[1])-m.hd95_mm)<1e-6);
  }
  return map;
}
const empty=$("review").cloneNode(true);
let dispose, generation=0;
function clearReview(){
  generation++;
  dispose?.();
  dispose=undefined;
  $("review").replaceWith(empty.cloneNode(true));
  $("intro").hidden=false;
  $("clear").hidden=true;
  $("message").textContent="";
  $("file").value="";
}
$("clear").onclick=()=>{clearReview();$("load").focus()};
window.addEventListener("pagehide",clearReview);
$("load").onclick=()=>$("file").click();
$("file").onchange=async event=>{
  const file=event.target.files[0];
  if(!file) return;
  clearReview();
  const ticket=generation;
  $("message").textContent="Checking the local surface map…";
  $("clear").hidden=false;
  try{
    check(file.size>0 && file.size<=48*1024*1024);
    const text=await localText(file);
    if(ticket!==generation) return;
    const data=readReport(text);
    $("intro").hidden=true;
    $("review").hidden=false;
    dispose=mountSurfaceMap(data,english);
    $("message").textContent="";
    $("organs").querySelector('[aria-pressed="true"]').focus();
  }catch{
    if(ticket!==generation) return;
    clearReview();
    $("message").textContent="Could not load this map. Choose a valid FLUCTARA surface report up to 48 MiB.";
  }
};

document.getElementById("file").disabled = false;
document.getElementById("load").disabled = false;
