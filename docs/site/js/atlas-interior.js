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
// Synthetic example, made by scripts/build_atlas_examples.py
const sample={"schema":"fluctara.motion.surface.v1","reference":"00","phase":"60","held_out":[4,8,12,16,20,24,28,32,36,40,44,48],"tolerance_mm":5.0,"residual_lipschitz_bound":0.17682906851127628,"model":"rigid_plus_local","scope":"regional_visualization_only","fit":{"count":36,"max_mm":0.6540090416546975,"rms_mm":0.32593595069278436,"rigid_max_mm":3.3793072834704465},"check":{"count":12,"max_mm":1.7621771063030576,"rms_mm":0.906671566284268,"rigid_max_mm":3.1238484395430213},"interior":{"method":"voxel_center_forward_jacobian","layers":{"Heart":{"label":1,"voxels":4407,"outside_fit_hull":407,"outside_source_grid":0,"reference_mm3":282047.9999999999,"predicted_mm3":291289.1974825309,"mean_shift_mm":11.401768931236678,"max_shift_mm":13.56767931885106,"min_jacobian":0.996301338743726,"max_jacobian":1.0531304049651404,"slices":[{"k":27,"voxels":29,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":12.370186977334576,"max_shift_mm":13.021008693158961,"min_jacobian":0.9968046656183294,"max_jacobian":1.007619768183723,"mean_jacobian":1.0018947302291887},{"k":28,"voxels":84,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":12.299585294803375,"max_shift_mm":13.399821305906991,"min_jacobian":0.996301338743726,"max_jacobian":1.016451403326861,"mean_jacobian":1.0074151022972917},{"k":29,"voxels":133,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":12.250863047183367,"max_shift_mm":13.56767931885106,"min_jacobian":0.9975401203577283,"max_jacobian":1.0222587317025433,"mean_jacobian":1.012584103292005},{"k":30,"voxels":175,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":12.172442113894203,"max_shift_mm":13.564974951232273,"min_jacobian":0.9987300903469087,"max_jacobian":1.0269516102699519,"mean_jacobian":1.0172968379302212},{"k":31,"voxels":212,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":12.09434594401093,"max_shift_mm":13.446571889468006,"min_jacobian":1.0009062562584148,"max_jacobian":1.0316768804434198,"mean_jacobian":1.0218162306800287},{"k":32,"voxels":241,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":12.017261643562085,"max_shift_mm":13.351235214776036,"min_jacobian":1.002992173314493,"max_jacobian":1.0358622630215932,"mean_jacobian":1.0259526900678761},{"k":33,"voxels":268,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":11.890395483338512,"max_shift_mm":13.183931767507783,"min_jacobian":1.0044298177244078,"max_jacobian":1.0397128875195558,"mean_jacobian":1.0294465244994968},{"k":34,"voxels":290,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":11.815135531595448,"max_shift_mm":13.0327631923244,"min_jacobian":1.0067563893277622,"max_jacobian":1.043126153185363,"mean_jacobian":1.032907573546722},{"k":35,"voxels":302,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":11.672062762616488,"max_shift_mm":12.881968118853754,"min_jacobian":1.0097581323488003,"max_jacobian":1.0461460644352403,"mean_jacobian":1.0352710396328793},{"k":36,"voxels":312,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":11.547043764873834,"max_shift_mm":12.764170357389467,"min_jacobian":1.0123321146850366,"max_jacobian":1.0485983347307128,"mean_jacobian":1.0373685128278396},{"k":37,"voxels":315,"outside_fit_hull":5,"outside_source_grid":0,"mean_shift_mm":11.41723359935452,"max_shift_mm":12.63287042326965,"min_jacobian":1.0130130630923617,"max_jacobian":1.0505440438354003,"mean_jacobian":1.038775136985212},{"k":38,"voxels":312,"outside_fit_hull":15,"outside_source_grid":0,"mean_shift_mm":11.29021538655245,"max_shift_mm":12.502477320091918,"min_jacobian":1.0154279347041213,"max_jacobian":1.0519364585543158,"mean_jacobian":1.0396745638206997},{"k":39,"voxels":302,"outside_fit_hull":24,"outside_source_grid":0,"mean_shift_mm":11.159731857772599,"max_shift_mm":12.391186639440901,"min_jacobian":1.0157180410021769,"max_jacobian":1.052824241602068,"mean_jacobian":1.0398827261770698},{"k":40,"voxels":290,"outside_fit_hull":36,"outside_source_grid":0,"mean_shift_mm":11.051944102429182,"max_shift_mm":12.294199823263446,"min_jacobian":1.017262298493999,"max_jacobian":1.0531304049651404,"mean_jacobian":1.0397470222118865},{"k":41,"voxels":268,"outside_fit_hull":42,"outside_source_grid":0,"mean_shift_mm":10.897763553380873,"max_shift_mm":12.17572659665529,"min_jacobian":1.0171860651939395,"max_jacobian":1.0529854646114853,"mean_jacobian":1.038763744263157},{"k":42,"voxels":241,"outside_fit_hull":50,"outside_source_grid":0,"mean_shift_mm":10.795098632206216,"max_shift_mm":11.943500227536967,"min_jacobian":1.0161585082050821,"max_jacobian":1.0523115137722423,"mean_jacobian":1.037560940922612},{"k":43,"voxels":212,"outside_fit_hull":54,"outside_source_grid":0,"mean_shift_mm":10.676556617080472,"max_shift_mm":11.81738399649477,"min_jacobian":1.0166140780943302,"max_jacobian":1.0512820068497877,"mean_jacobian":1.0358401599963363},{"k":44,"voxels":175,"outside_fit_hull":54,"outside_source_grid":0,"mean_shift_mm":10.570418931520548,"max_shift_mm":11.58244418922131,"min_jacobian":1.0151605363133835,"max_jacobian":1.049785861110962,"mean_jacobian":1.0337504017095471},{"k":45,"voxels":133,"outside_fit_hull":51,"outside_source_grid":0,"mean_shift_mm":10.481317775084163,"max_shift_mm":11.325561299753922,"min_jacobian":1.0126065454100301,"max_jacobian":1.0477898649521598,"mean_jacobian":1.0312962677515571},{"k":46,"voxels":84,"outside_fit_hull":51,"outside_source_grid":0,"mean_shift_mm":10.388612226038772,"max_shift_mm":11.085522289846917,"min_jacobian":1.011247605953316,"max_jacobian":1.0439466867705742,"mean_jacobian":1.0285207509980778},{"k":47,"voxels":29,"outside_fit_hull":25,"outside_source_grid":0,"mean_shift_mm":10.307780484095794,"max_shift_mm":10.715791980250762,"min_jacobian":1.0141628099374234,"max_jacobian":1.0357812410893978,"mean_jacobian":1.0249181205365776}]},"Liver":{"label":2,"voxels":9140,"outside_fit_hull":2355,"outside_source_grid":0,"reference_mm3":584959.9999999998,"predicted_mm3":573772.3067663484,"mean_shift_mm":13.56271910193034,"max_shift_mm":15.249489258357809,"min_jacobian":0.9251410079668605,"max_jacobian":1.0625377797743156,"slices":[{"k":7,"voxels":110,"outside_fit_hull":110,"outside_source_grid":0,"mean_shift_mm":13.328187872433315,"max_shift_mm":13.983167467734146,"min_jacobian":0.9326560877325701,"max_jacobian":0.9925031229488325,"mean_jacobian":0.9578712586483138},{"k":8,"voxels":244,"outside_fit_hull":244,"outside_source_grid":0,"mean_shift_mm":13.275825319206094,"max_shift_mm":14.235769265186253,"min_jacobian":0.9265425074650557,"max_jacobian":1.009761405710213,"mean_jacobian":0.9598926669085626},{"k":9,"voxels":360,"outside_fit_hull":253,"outside_source_grid":0,"mean_shift_mm":13.244799266279385,"max_shift_mm":14.429387956033112,"min_jacobian":0.9254742671849651,"max_jacobian":1.0217195982376401,"mean_jacobian":0.9621078967764173},{"k":10,"voxels":454,"outside_fit_hull":199,"outside_source_grid":0,"mean_shift_mm":13.233267097771252,"max_shift_mm":14.580553078141653,"min_jacobian":0.9251410079668605,"max_jacobian":1.027422990920743,"mean_jacobian":0.9642862904667833},{"k":11,"voxels":540,"outside_fit_hull":142,"outside_source_grid":0,"mean_shift_mm":13.226897959553934,"max_shift_mm":14.710568030980076,"min_jacobian":0.9253398776769876,"max_jacobian":1.03182634510769,"mean_jacobian":0.9667204717819432},{"k":12,"voxels":610,"outside_fit_hull":143,"outside_source_grid":0,"mean_shift_mm":13.239791642191589,"max_shift_mm":14.81465904202,"min_jacobian":0.9262084120222532,"max_jacobian":1.0356025102366189,"mean_jacobian":0.9691271896874841},{"k":13,"voxels":662,"outside_fit_hull":159,"outside_source_grid":0,"mean_shift_mm":13.260956806665284,"max_shift_mm":14.906189203750378,"min_jacobian":0.927787426315715,"max_jacobian":1.0380388653292412,"mean_jacobian":0.971669845842261},{"k":14,"voxels":700,"outside_fit_hull":170,"outside_source_grid":0,"mean_shift_mm":13.313287457188094,"max_shift_mm":14.996598679789917,"min_jacobian":0.9300596884901463,"max_jacobian":1.039910160449822,"mean_jacobian":0.9740800639035914},{"k":15,"voxels":716,"outside_fit_hull":169,"outside_source_grid":0,"mean_shift_mm":13.393834039512413,"max_shift_mm":15.081124801549857,"min_jacobian":0.9329307803473471,"max_jacobian":1.041467855662286,"mean_jacobian":0.9763289762839159},{"k":16,"voxels":718,"outside_fit_hull":166,"outside_source_grid":0,"mean_shift_mm":13.469255619531395,"max_shift_mm":15.147816664973856,"min_jacobian":0.9365130310603036,"max_jacobian":1.0434695052195277,"mean_jacobian":0.9792726557857288},{"k":17,"voxels":712,"outside_fit_hull":153,"outside_source_grid":0,"mean_shift_mm":13.552903100502055,"max_shift_mm":15.200995318780556,"min_jacobian":0.9407379006485889,"max_jacobian":1.045840553595481,"mean_jacobian":0.9824991480706368},{"k":18,"voxels":676,"outside_fit_hull":129,"outside_source_grid":0,"mean_shift_mm":13.669711033635766,"max_shift_mm":15.236733450239441,"min_jacobian":0.9455275248553067,"max_jacobian":1.0484380087584857,"mean_jacobian":0.9859532881458679},{"k":19,"voxels":636,"outside_fit_hull":115,"outside_source_grid":0,"mean_shift_mm":13.776619499769751,"max_shift_mm":15.249489258357809,"min_jacobian":0.9508437713490112,"max_jacobian":1.0518519055331075,"mean_jacobian":0.9896372963000818},{"k":20,"voxels":576,"outside_fit_hull":92,"outside_source_grid":0,"mean_shift_mm":13.895239404174475,"max_shift_mm":15.240996540939054,"min_jacobian":0.9566626362654577,"max_jacobian":1.0555271961241746,"mean_jacobian":0.9940320195497839},{"k":21,"voxels":500,"outside_fit_hull":64,"outside_source_grid":0,"mean_shift_mm":14.027856234958781,"max_shift_mm":15.210656110796226,"min_jacobian":0.9628666323105947,"max_jacobian":1.058978796030747,"mean_jacobian":0.998720984086282},{"k":22,"voxels":410,"outside_fit_hull":38,"outside_source_grid":0,"mean_shift_mm":14.145312262045447,"max_shift_mm":15.160593464185027,"min_jacobian":0.9693646825788739,"max_jacobian":1.0622611436365066,"mean_jacobian":1.004196692779097},{"k":23,"voxels":302,"outside_fit_hull":9,"outside_source_grid":0,"mean_shift_mm":14.330479727006846,"max_shift_mm":15.08688197819628,"min_jacobian":0.9760979330917903,"max_jacobian":1.0625377797743156,"mean_jacobian":1.0084998313004132},{"k":24,"voxels":174,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":14.489670554408999,"max_shift_mm":14.992660145316158,"min_jacobian":0.9842442228080739,"max_jacobian":1.0583226389679075,"mean_jacobian":1.0143618883109076},{"k":25,"voxels":40,"outside_fit_hull":0,"outside_source_grid":0,"mean_shift_mm":14.63907881478902,"max_shift_mm":14.863687763188063,"min_jacobian":1.0028533321630444,"max_jacobian":1.0406120783288038,"mean_jacobian":1.0209438672200182}]}}},"layers":{"Region":{"vertices":8,"outside_fit_hull":8,"omitted_zero_area_faces":0,"max_local_shift_mm":1.8508406895647118,"max_total_shift_mm":17.775682505062914}}};
// End synthetic example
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
function show(data,origin){
 layers=valid(data);
 get('source').textContent=origin+' · phase '+data.reference+' → '+data.phase;
 get('organ').replaceChildren(...Object.keys(layers).map(k=>new Option(names[k],k)));
 get('review').hidden=false;profile();
}
function example(){
 clear();
 show(sample,'Synthetic example · invented shapes and landmarks');
 get('source').className='warn';
}
get('load').onclick=()=>get('file').click();
get('clear').onclick=()=>{example();get('load').focus()};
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
  show(localJSON(text),'Local prediction');
  get('source').className='';
  get('organ').focus();
 }catch{
  if(ticket!==version)return;
  clear();get('message').textContent='Invalid report. Choose a FLUCTARA motion JSON with interior statistics up to 24 MiB.';
  get('clear').hidden=false;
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
window.addEventListener('pagehide',example);
example();

document.getElementById("file").disabled = false;
document.getElementById("load").disabled = false;
