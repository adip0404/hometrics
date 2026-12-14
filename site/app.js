'use strict';
const $=id=>document.getElementById(id), fmt=n=>n==null?'—':Number(n.toFixed(2)).toLocaleString('en-US'), pct=n=>fmt(n)+'%', gib=n=>fmt(n/1024);
const dt=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Jakarta',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
const stamp=t=>dt.format(t*1000).replace(',','');
let result,end=0,seq=0,charts=[];
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n};
function logout(){++seq;result=null;charts=[];$('login').hidden=false;$('panel').hidden=true;for(const id of ['charts','rows','events','health','range'])$(id).replaceChildren()}
function post(path,obj){return fetch(path,{method:'POST',headers:{'X-Panel':'1','Content-Type':'application/json'},body:JSON.stringify(obj)})}
$('auth').onsubmit=async e=>{e.preventDefault();$('message').textContent='';const p=$('pass').value;$('pass').value='';try{const r=await post('/login',{password:p});if(r.ok)await refresh();else $('message').textContent=r.status===429?'Too many attempts. Try again in a minute.':'Sign-in failed. Check your password.'}catch{$('message').textContent='Unable to connect to the server.'}};
$('out').onclick=async()=>{try{const r=await post('/logout',{});if(!r.ok)throw Error();logout()}catch{$('problem').textContent='Could not sign out. Try again.'}};
function plot(c,k,unit,max,hover){
 const {points,start,end,step}=result,w=c.clientWidth,h=c.clientHeight,d=window.devicePixelRatio||1;
 if(!w)return;
 c.width=Math.round(w*d);c.height=Math.round(h*d);const g=c.getContext('2d');g.scale(d,d);
 const css=getComputedStyle(c),col=s=>css.getPropertyValue('--'+s).trim(),x=t=>5+(w-10)*(t-start)/(end-start),y=n=>10+(h-20)*(1-n/max);
 g.font='11px system-ui';g.lineWidth=1;g.textAlign='right';
 for(const n of [0,max/2,max]){g.strokeStyle=col('grid');g.beginPath();g.moveTo(5,y(n)+.5);g.lineTo(w-5,y(n)+.5);g.stroke()}
 if(matchMedia('(forced-colors: active)').matches)g.setLineDash([5,2]);
 g.strokeStyle=col('data');g.fillStyle=col('data');g.lineWidth=2;g.lineJoin='round';g.beginPath();let prev=null,best;
 for(const r of points){if(r[k]==null){prev=null;continue}const a=x(r[0]),b=y(r[k]);if(!prev||r[11]||r[0]-prev>step*2.1)g.moveTo(a,b);else g.lineTo(a,b);prev=r[0];if(!best||Math.abs(a-hover)<Math.abs(x(best[0])-hover))best=r}
 g.stroke();if(!best){g.fillStyle=col('muted');g.textAlign='center';g.fillText('No samples yet',w/2,h/2);return}
 if(hover==null)best=points.findLast(r=>r[k]!=null);
 const a=x(best[0]),b=y(best[k]);g.beginPath();g.arc(a,b,4,0,Math.PI*2);g.fill();
 if(hover==null)return;
 g.lineWidth=1;g.strokeStyle=col('muted');g.beginPath();g.moveTo(a,8);g.lineTo(a,h-8);g.stroke();
 const when=stamp(best[0]),txt=(w<180?(end-start>=86400?when.slice(0,6):when.slice(-8)):when)+' · '+fmt(best[k])+unit;
 const tw=Math.min(w-2,g.measureText(txt).width+18),left=Math.max(1,Math.min(w-tw-1,a-tw/2)),top=b<h/2?h-29:2;
 g.fillStyle=col('ink');g.beginPath();g.roundRect(left,top,tw,27,6);g.fill();g.fillStyle=col('paper');g.textAlign='left';g.fillText(txt,left+9,top+18,tw-18)
}
function metric(title,k,value,meta,limit,unit='%'){
 const row=el('article'),label=el('div',null,'metric'),c=el('canvas');
 const current=el('strong',value==null?'—':value.toFixed(1));
 if(value!=null)current.append(el('small',unit));
 if(value>=limit)current.className='warning';
 label.append(el('h2',title),current,el('div',meta,'meta'));
 const peak=result.points.reduce((m,p)=>Math.max(m,p[k]??0),value??0);
 const max=unit==='°C'?Math.max(100,Math.ceil(peak/10)*10):title.startsWith('Disk')?100:([5,10,20,25,50,75,100].find(n=>n>=peak)||100);
 const scale=el('div',null,'scale');scale.append(el('span',max+unit),el('span','0'));
 c.setAttribute('aria-label',`${title}, 0 to ${max}${unit}. Values available in the data table.`);
 c.setAttribute('role','img');row.append(label,c,scale);$('charts').append(row);
 const draw=p=>plot(c,k,unit,max,p);charts.push(draw);draw();
 c.onpointermove=e=>draw(e.clientX-c.getBoundingClientRect().left);c.onpointerleave=()=>draw();
}
function axis(){
 const a=el('div',null,'axis'),{start,end}=result;
 for(const f of [0,.5,1]){
  const t=start+(end-start)*f;
  const tick=el('time',end-start>86400?stamp(t).slice(0,6):stamp(t).slice(-8,-3));
  tick.title=stamp(t)+' WIB';a.append(tick);
 }
 for(const article of $('charts').querySelectorAll('article'))article.append(a.cloneNode(true));
 $('charts').append(a);
}
function setLayout(view){
 $('charts').classList.toggle('cards',view==='cards');
 for(const button of $('layout').children){
  button.setAttribute('aria-pressed',String(button.dataset.view===view));
 }
 charts.forEach(draw=>draw());
}
const layoutKey='hometrics.layout';
try{if(localStorage.getItem(layoutKey)==='cards')setLayout('cards')}catch{}
for(const button of $('layout').children){
 button.onclick=()=>{
  setLayout(button.dataset.view);
  try{localStorage.setItem(layoutKey,button.dataset.view)}catch{}
 };
}
function events(){
 if(!result)return;const target=$('events');target.replaceChildren();const type=$('filter').value;
 for(const r of result.events){if(type&&type!==r.kind)continue;const row=el('div',null,'event'),b=el('button',stamp(r.t)),info=el('div');
 b.title='Show the previous 15 minutes';
 b.onclick=()=>{end=r.t;$('span').value='900';refresh();window.scrollTo(0,0)};
 info.append(el('b',r.title));
 if(r.detail && r.kind==='warn' && !r.detail.includes('Grouped'))info.append(el('span',r.detail));
 else if(r.detail)info.title=r.detail;
 row.append(b,r.kind==='warn'?el('span','△ Warning','warning'):el('span','System'),info);target.append(row)}
 if(!target.children.length)target.append(el('p','No matching events.','hint'));
 $('more').textContent=result.more?'Showing the latest 200 events. Narrow the time range to see more detail.':'';
}
function table(){const body=$('rows');body.replaceChildren();if(!document.querySelector('details').open||!result)return;for(const p of result.points.slice().reverse()){const tr=el('tr');tr.append(el('td',stamp(p[0])));for(const v of p.slice(1,11))tr.append(el('td',fmt(v)));body.append(tr)}}
function render(){
 const {last:s,now,start,step}=result;$('panel').hidden=false;$('login').hidden=true;
 $('live').hidden=!end;$('next').disabled=!end;$('back').disabled=start<=now-14*86400;
 const range=$('range');range.hidden=!end&&step===15;
 range.textContent=stamp(start).slice(0,-3)+' – '+stamp(result.end).slice(0,-3)+' WIB';
 if(step>15)range.append(' · Peaks per '+(step%60===0?fmt(step/60)+' min':step+' s'));
 const health=$('health'),status=$('status');health.replaceChildren();status.replaceChildren();
 const stale=!s||result.end-s.t>45;
 health.append(el('span',stale?'△ No recent data':end?'History':'Live',stale?'warning':end?'':'ok'));
 if(s){
  const last=el('time',stamp(s.t).slice(-8)+' WIB');last.title=stamp(s.t)+' WIB';health.append(last);
  const up=el('span','Uptime '),wd=el('span','Watchdog '),days=Math.floor(s.uptime/86400);
  up.append(el('b',`${days?days+'d ':''}${Math.floor(s.uptime/3600)%24}h ${Math.floor(s.uptime/60)%60}m`));
  wd.append(s.watchdog?el('b',s.watchdog+' s'):el('span','△ unavailable','warning'));status.append(up,wd);
  if(s.journal===0)status.append(el('span','△ Log delayed','warning'));
  if(result.portable)status.append(el('span','Docker Linux'));
 }
 charts=[];$('charts').replaceChildren();if(s){
  const capacity=(used,total)=>`${gib(used)} / ${gib(total)} GiB`;
  metric('CPU',1,s.cpu,`I/O wait ${pct(s.wait)}`+(s.blocked?` · ${s.blocked} blocked`:''),95);
  metric('RAM',2,100*s.ram/s.total,capacity(s.ram,s.total)+(s.swap?` · Swap ${s.swap} MiB`:''),90);
  const ioLabel=result.portable?'Disk I/O':'NVMe',dataLabel=result.portable?'Disk data':'Disk /home';
  $('data-label').textContent=result.portable?'Data %':'/home %';
  $('io-label').textContent=ioLabel+' busy %';
  if(s.temp!=null||!result.portable)metric('Temp',6,s.temp,s.temp==null?'Sensor unavailable':s.temp>=90?'△ High CPU temperature':'CPU',90,'°C');
  if(s.busy!=null||!result.portable)metric(ioLabel,5,s.busy,`R ${fmt(s.rd)} · W ${fmt(s.wr)} MiB/s`,95);
  if(s.rootmax)metric('Disk /',3,100*s.root/s.rootmax,capacity(s.root,s.rootmax),90);
  metric(dataLabel,4,100*s.home/s.homemax,capacity(s.home,s.homemax),90);
  axis();
 }else $('charts').append(el('p','No metrics for this period.','empty'));
 events();table();
}
async function refresh(){const id=++seq;try{const r=await fetch('/api?span='+$('span').value+(end?'&end='+end:''),{cache:'no-store'});if(id!==seq)return;if(r.status===401){logout();return}if(!r.ok)throw Error();const v=await r.json();if(id!==seq)return;result=v;render();$('problem').textContent=''}catch{if(id!==seq)return;$('health').replaceChildren(el('span','△ Offline','warning'));$('problem').textContent='Refresh failed. Showing the last available data.';if($('panel').hidden){$('login').hidden=false;$('message').textContent='Unable to load the dashboard.'}}}
$('filter').onchange=events;$('span').onchange=refresh;$('live').onclick=()=>{end=0;refresh()};$('back').onclick=()=>{end=result.start;refresh()};$('next').onclick=()=>{end+=Number($('span').value);if(end>=result.now)end=0;refresh()};
document.querySelector('details').ontoggle=table;const redraw=()=>charts.forEach(f=>f());window.onresize=redraw;matchMedia('(prefers-color-scheme: dark)').onchange=redraw;
setInterval(()=>{if(!document.hidden&&!end&&!$('panel').hidden)refresh()},15000);document.onvisibilitychange=()=>{if(!document.hidden&&!$('panel').hidden)refresh()};refresh();