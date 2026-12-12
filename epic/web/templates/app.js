function $(id){return document.getElementById(id);}
/* T: texts in the page's language, from the server; {name} is filled in by tr(). */
function tr(k,v){let s=T[k]||k;for(const n in v||{})s=s.split('{'+n+'}').join(v[n]);return s;}
let shown=null,src=null,pics=[],mid=-1,touched=0,listKey='';
async function tick(){try{const r=await fetch('/status.json',{cache:'no-store'});const s=await r.json();
for(const k in s){const el=$('st-'+k);if(el)el.textContent=s[k];}
if(s.health_level)$('st-health').className='badge '+s.health_level;
const key=(s.current||'')+'|'+(s.pictures||'')+'|'+(s.showing||'').split(' · ')[0];
if(key!==listKey){listKey=key;loadPictures();}
}catch(e){}}
setInterval(tick,2000);tick();

/* Gallery: thumbnails while swiping, the full picture for the one in the middle. */
async function loadPictures(){try{
 const r=await fetch('/pictures.json',{cache:'no-store'});const d=await r.json();
 shown=d.current;
 if(src!==d.source){src=d.source;for(const k of ['earth','sun']){const b=$('bar-'+k);if(b)b.className=k===src?'on':'';}}
 const names=d.pictures.map(p=>p.name).join();
 let rebuilt=false;
 if(names!==pics.map(p=>p.name).join()){pics=d.pictures;build();rebuilt=true;}else{pics=d.pictures;}
 marks();
 if(pics.length&&(rebuilt||mid<0||Date.now()-touched>20000)){const i=pics.findIndex(p=>p.name===shown);
  if(i>=0||mid<0)goTo(i>=0?i:pics.length-1,false);}
}catch(e){}}
function build(){const box=$('snap');box.textContent='';
 $('g-empty').hidden=pics.length>0;$('detail').hidden=!pics.length;
 pics.forEach((p,i)=>{const s=document.createElement('div');s.className='slide';
  const img=document.createElement('img');img.loading='lazy';img.alt=p.rows[0]?p.rows[0][1]:p.name;
  img.src='/thumb/'+encodeURIComponent(p.name);img.width=280;img.height=280;
  const w=document.createElement('div');w.className='when';w.textContent=p.rows[0]?p.rows[0][1]:'';
  const o=document.createElement('div');o.className='shown';
  s.append(img,w,o);s.onclick=()=>{touched=Date.now();goTo(i,true);};box.append(s);});
 mid=-1;}
function marks(){[...$('snap').children].forEach((s,i)=>{s.lastChild.textContent=pics[i]&&pics[i].name===shown?tr('js_on_screen'):'';});
 if(mid>=0)detail(mid);}
function goTo(i,smooth){const s=$('snap').children[i];if(!s)return;
 const box=$('snap');box.scrollTo({left:s.offsetLeft-(box.clientWidth-s.offsetWidth)/2,behavior:smooth?'smooth':'auto'});setMid(i);}
function setMid(i){if(i===mid)return;mid=i;[...$('snap').children].forEach((s,j)=>{s.classList.toggle('mid',j===i);
 if(j===i){const img=s.firstChild;const full='/picture/'+encodeURIComponent(pics[i].name);if(!img.src.endsWith(full))img.src=full;}});
 detail(i);}
function detail(i){const p=pics[i];if(!p)return;
 $('d-pos').textContent=tr('js_of',{i:i+1,n:pics.length})+' · '+p.kind.toUpperCase();
 $('d-on').textContent=p.name===shown?tr('js_on_screen'):'';
 const dl=$('d-rows');dl.textContent='';
 for(const [k,v] of p.rows){const dt=document.createElement('dt');dt.textContent=k;const dd=document.createElement('dd');dd.textContent=v;dl.append(dt,dd);}
 $('d-show').disabled=p.name===shown;}
let scrollT=0;
$('snap').addEventListener('scroll',()=>{touched=Date.now();clearTimeout(scrollT);scrollT=setTimeout(()=>{
 const box=$('snap');const c=box.scrollLeft+box.clientWidth/2;let best=0,bd=1e9;
 [...box.children].forEach((s,i)=>{const d=Math.abs(s.offsetLeft+s.offsetWidth/2-c);if(d<bd){bd=d;best=i;}});setMid(best);},90);},{passive:true});
async function post2(body){const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:body});return r.json();}
async function showPic(){const p=pics[mid];if(!p)return;try{const d=await post2('do=show&v='+encodeURIComponent(p.name));
 $('actmsg').textContent=d.message||'';setTimeout(tick,800);}catch(e){$('actmsg').textContent=tr('js_failed');}}
async function setSource(k){try{const d=await post2('do=source&v='+k);$('actmsg').textContent=d.message||'';
 const r=document.querySelector('input[name=source][value='+k+']');if(r){r.checked=true;showSource();}
 for(const b of ['earth','sun']){const el=$('bar-'+b);if(el)el.className=b===k?'on':'';}
 touched=0;setTimeout(tick,1500);}catch(e){$('actmsg').textContent=tr('js_failed');}}
function showSource(){const c=document.querySelector('input[name=source]:checked');const v=c?c.value:'earth';
 $('box-earth').hidden=v!=='earth';$('box-sun').hidden=v!=='sun';}
async function act(what){
 try{const r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'do='+what});
  const d=await r.json();$('actmsg').textContent=d.message||'';setTimeout(tick,600);}
 catch(e){$('actmsg').textContent=tr('js_failed');}}
function updChannel(){const c=document.querySelector('input[name=update_channel]:checked');return c?c.value:'';}
async function post(url){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'channel='+encodeURIComponent(updChannel())});return r.json();}
async function checkUpdate(){
 $('updmsg').textContent=tr('js_checking');$('updinst').hidden=true;
 try{const d=await post('/update/check');
  if(d.error){$('updmsg').textContent=d.error;$('updmsg').className='hint caution-text';return;}
  $('updmsg').className='hint';
  const ch=(T[d.channel]||d.channel||'').toUpperCase();
  $('updmsg').textContent=tr(d.update?'js_update_new':'js_update_none',{ch:ch,latest:d.latest,current:d.current});
  if(d.update){$('updinst').hidden=false;$('updinst').textContent=tr('js_install',{v:d.latest});}}
 catch(e){$('updmsg').textContent=tr('js_check_failed');}}
async function installUpdate(){
 if(!confirm(tr('js_confirm_install')))return;
 $('updinst').hidden=true;
 const d=await post('/update/install');
 if(d.error){$('updmsg').textContent=d.error;return;}
 $('updmsg').textContent=tr('js_updating');
 const t0=Date.now();
 const poll=setInterval(async()=>{try{const r=await fetch('/update.json',{cache:'no-store'});const u=await r.json();
  if(u.state&&u.state!=='running'&&u.time*1000>t0-5000){clearInterval(poll);
   $('updmsg').textContent=u.message.toUpperCase();$('st-version').textContent=u.version||'';}}catch(e){}},4000);}
