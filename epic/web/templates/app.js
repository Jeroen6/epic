function $(id){return document.getElementById(id);}
/* T: texts in the page's language, from the server; {name} is filled in by tr(). */
function tr(k,v){let s=T[k]||k;for(const n in v||{})s=s.split('{'+n+'}').join(v[n]);return s;}
let shown=null;
async function tick(){try{const r=await fetch('/status.json',{cache:'no-store'});const s=await r.json();
for(const k in s){const el=$('st-'+k);if(el)el.textContent=s[k];}
if(s.health_level)$('st-health').className='badge '+s.health_level;
if(s.current!==undefined&&s.current!==shown){shown=s.current;$('preview').src='/current.jpg?n='+encodeURIComponent(s.current);}
}catch(e){}}
setInterval(tick,2000);tick();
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
