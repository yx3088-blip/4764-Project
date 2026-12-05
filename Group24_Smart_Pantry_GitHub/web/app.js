'use strict';
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (n) => n == null ? 'Unknown' : new Intl.NumberFormat('en-US',{maximumFractionDigits:1}).format(n);
const sourceNumber = new Intl.NumberFormat('en-US',{maximumFractionDigits:2});
const time = (s) => new Date(s).toLocaleString('en-US',{timeZone:'America/New_York',month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
let state, currentView='overview', token=sessionStorage.getItem('pantry-token') || '', lastSignature='', activeAction=null, loading=false;
let noticeTimer;
const ui = new PantryUI.Session();
function notice(message, error=false) {
  const banner=$('#banner'); banner.textContent=message; banner.hidden=false; banner.classList.toggle('error',error);
  clearTimeout(noticeTimer); if(!error) noticeTimer=setTimeout(()=>banner.hidden=true,5500);
}
async function api(path, body, signal) {
  const response=await fetch(path,{method:body===undefined?'GET':'POST',headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},body:body===undefined?undefined:JSON.stringify(body),signal});
  const value=await response.json();
  if(response.status===401){$('#auth').hidden=false;$('#content').hidden=true;throw new Error(value.error);}
  if(!response.ok) throw new Error(value.error || 'Request failed');
  return value;
}
function view(name) {
  currentView=name; document.querySelectorAll('.view').forEach(el=>el.hidden=el.id!=='view-'+name);
  document.querySelectorAll('.nav').forEach(el=>{el.classList.toggle('active',el.dataset.view===name);if(el.dataset.view===name)el.setAttribute('aria-current','page');else el.removeAttribute('aria-current');});
  const titles={overview:['Your pantry, at a glance.','See what’s in stock. Confirm what you’ve enjoyed.'],products:['Good data starts with the label.','Set up your products and check the details.'],activity:['Every change, accounted for.','Follow stock changes from the rack to your daily log.'],settings:['Make it your pantry.','Choose reminders that fit your routine.']};
  $('#page-title').textContent=titles[name][0];$('#page-subtitle').textContent=titles[name][1];
  if(name==='products')fillProduct();if(name==='settings')fillSettings();
}
function actionButton(e,action,text,secondary=false){return `<button data-event="${esc(e.id)}" data-action="${action}" class="${secondary?'secondary':''}">${text}</button>`;}
function renderIntakeSources(sources, totals, fields) {
  $('#intake-source-empty').hidden=Boolean(sources.length);
  $('#intake-source-details').hidden=!sources.length;
  $('#intake-source-rows').innerHTML=sources.map(source=>{
    const cells=fields.map(([key,,missing])=>{
      const known=source.totals[key], unlisted=source.totals[missing];
      const amount=unlisted>=source.units?'Unknown':sourceNumber.format(known);
      const share=known>0&&totals[key]>0?`<small>${Math.round(known/totals[key]*100)}% of known</small>`:'';
      const note=unlisted?`<small class="unlisted">${sourceNumber.format(unlisted)} unlisted</small>`:'';
      return `<td>${amount}${share}${note}</td>`;
    }).join('');
    return `<tr><th scope="row">${esc(source.name)}<small>${sourceNumber.format(source.units)} item${source.units===1?'':'s'}</small></th>${cells}</tr>`;
  }).join('');
}
function render() {
  $('#auth').hidden=true;$('#content').hidden=false;$('#connection').textContent='Synced '+new Date().toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit'});
  $('#mode').textContent=state.mode==='demo'?'Demo · synthetic data':'Hardware mode';
  $('#simulator').hidden=state.mode!=='demo';
  $('#day').value=state.day;
  $('#lanes').innerHTML=state.lanes.map(l=>l.product?`<article class="lane ${l.count!=null&&l.count<=state.settings.low_stock?'low':''}"><div class="lane-top"><span class="lane-number">LANE 0${l.id}</span><span>${l.count==null?'Check weight':l.count<=state.settings.low_stock?'Low stock':'In stock'}</span></div><h3>${esc(l.product.name)}</h3><div class="stock">${l.count??'—'}<span>${l.count==null?'needs review':'items left'}</span></div><p>${fmt(l.weight_g)} g on tray · ${fmt(l.product.unit_g)} g / item</p><div class="stock-track" aria-hidden="true"><span></span></div></article>`:`<article class="lane"><div class="lane-top"><span class="lane-number">LANE 0${l.id}</span><span>Not configured</span></div><h3>Your next pantry staple</h3><p>Set a product and starting count.</p><button class="text-button" data-setup="${l.id}">Set up lane →</button></article>`).join('');
  const pending=state.events.filter(e=>['pending','review'].includes(e.status));
  $('#pending-count').textContent=pending.length;
  $('#pending').innerHTML=pending.length?pending.map(e=>`<article class="event"><div class="event-top"><strong>${esc(e.product.name)}</strong><span class="pill">${e.status==='review'?'Check count':e.kind==='removal'?'Taken off rack':'Added to rack'}</span></div><p>Lane ${e.lane_id} · ${e.units==null?fmt(Math.abs(e.payload.after_g-e.payload.before_g))+' g change':e.units+' item'+(e.units===1?'':'s')} · ${time(e.payload.captured_at)}</p><div class="event-actions">${e.status==='review'?actionButton(e,'review','Review count'):e.kind==='removal'?actionButton(e,'consume','Confirm consumed'):actionButton(e,'refill','New stock')+actionButton(e,'return','Returned item',true)}${actionButton(e,'dismiss',e.kind==='removal'?'Not consumed':'Ignore change',true)}</div></article>`).join(''):`<div class="empty"><strong>All caught up.</strong><p>When an item leaves the rack, it will appear here for you to confirm.</p></div>`;
  const fields=[['calories','kcal','unknown_calories_items'],['sugar_g','g sugar','unknown_sugar_items'],['caffeine_mg','mg caffeine','unknown_caffeine_items']];
  $('#totals').innerHTML=fields.map(([key,label,missing])=>`<div class="metric"><strong>${fmt(state.totals[key])}</strong><span>${label}</span>${state.totals[missing]?`<small>+ ${fmt(state.totals[missing])} item(s) unknown</small>`:''}</div>`).join('');
  renderIntakeSources(state.intake_sources??[],state.totals,fields);
  const buckets=Array(8).fill(0);state.intake.forEach(i=>{const hour=Number(new Date(i.consumed_at).toLocaleString('en-US',{timeZone:'America/New_York',hour:'2-digit',hourCycle:'h23'}));buckets[Math.floor(hour/3)]+=i.units;});
  const peak=Math.max(1,...buckets);
  $('#chart').innerHTML=`<svg class="chart" viewBox="0 0 360 105" role="img" aria-label="Confirmed items every three hours: ${buckets.map((v,i)=>`${i*3}:00, ${fmt(v)} items`).join('; ')}"><line x1="0" y1="75" x2="360" y2="75"/>${buckets.map((v,i)=>`<rect x="${i*45+8}" y="${75-v/peak*60}" width="23" height="${v/peak*60}" rx="2"/><text x="${i*45+7}" y="96">${String(i*3).padStart(2,'0')}:00</text>`).join('')}</svg><p class="small">Confirmed items through the day</p>`;
  $('#notices').innerHTML=state.notices.map(n=>`<p class="notice">${esc(n)}</p>`).join('');
  const push=state.notifications;
  $('#ntfy-status').textContent=push.enabled
    ? `ntfy enabled. ${push.pending} waiting to send.${push.retrying?' Retrying after a delivery failure.':''}`
    : 'Set NTFY_TOPIC on the server to turn on phone reminders.';
  const testButton=$('#ntfy-test');
  testButton.disabled=!push.enabled||testButton.hasAttribute('aria-busy');
  $('#intake-push-status').textContent=state.label_extraction
    ? 'Phone summaries include a short Gemini explanation when available.'
    : 'Set GEMINI_API_KEY on the server to have Gemini phrase the explanation.';
  $('#label-config').textContent=state.label_extraction
    ? 'Sends this photo to Gemini when you click. Review the extracted values before saving.'
    : 'Set GEMINI_API_KEY on the server to enable photo reading. You can enter label values by hand.';
  $('#history').innerHTML=state.events.length?state.events.map(e=>`<div class="history-row"><div><strong>${esc(e.product.name)}</strong><small>Lane ${e.lane_id} · ${esc(e.payload.source)}</small></div><div>${e.kind==='removal'?'−':'+'}${fmt(Math.abs(e.payload.after_g-e.payload.before_g))} g<small>${time(e.payload.captured_at)}</small></div><div class="history-status">${esc(e.status)}${e.related?'<small>Linked return</small>':''}</div></div>`).join(''):'<div class="empty"><strong>No changes yet.</strong><p>Your first tray change will start the history.</p></div>';
  $('#devices').innerHTML=state.devices.length?state.devices.map(d=>`<p><strong>${esc(d.id)}</strong> · Last event ${time(d.seen)} · Sequence ${d.seq}</p>`).join(''):'<p>No device events received yet.</p>';
  const chosen=$('#sim-lane').value;$('#sim-lane').innerHTML=state.lanes.map(l=>`<option value="${l.id}">${l.id} · ${esc(l.product?.name || 'Not configured')}</option>`).join('');$('#sim-lane').value=chosen;
  if(state.simulation){$('#offline').dataset.sim=state.simulation.offline?'reconnect':'offline';$('#offline').textContent=state.simulation.offline?'Reconnect & sync':'Go offline';$('#queue-status').textContent=state.simulation.offline?`Offline simulation · ${state.simulation.queued} changes saved on the device queue. Reconnect to update the rack.`:`Online simulation · ${state.simulation.queued} queued changes. Take an item, then confirm or return it.`;}
}
async function refresh(force=false){if(loading)return;loading=true;try{const next=await api('/api/state'+ui.dayQuery());const signature=JSON.stringify(next);state=next;if(force||signature!==lastSignature){render();lastSignature=signature;}else $('#connection').textContent='Synced '+new Date().toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit'});}catch(e){$('#connection').textContent='Connection unavailable';notice(e.message,true);}finally{loading=false;}}
function fillProduct(){ui.invalidateLabel();if(!state)return;const form=$('#product-form'),lane=state.lanes[Number(form.elements.lane_id.value)-1],p=lane.product||{};['name','unit_g','basis','servings','net_g','calories','sugar_g','caffeine_mg'].forEach(k=>form.elements[k].value=p[k]??(k==='basis'?'per_item':''));form.elements.count.value=lane.count??'';form.elements.reviewed.checked=false;$('#label-status').textContent='';$('#photo').value='';}
function fillSettings(){if(!state)return;for(const [k,v] of Object.entries(state.settings))$('#settings-form').elements[k].value=v??'';}
function openAction(id,action){const e=state.events.find(e=>e.id===id);if(!e)return;activeAction={id,action};$('#action-error').textContent='';const titles={consume:'Confirm consumption',dismiss:'Close this change',review:'Review the changed item count',refill:'Confirm new stock',return:'Match a returned item'};$('#action-title').textContent=titles[action];$('#action-description').textContent=e.product.name+(action==='consume'?' · Enter how many whole-item equivalents you consumed. The remainder is left out of nutrition totals.':action==='dismiss'?' · This closes the review without changing recorded weight or adding nutrition.':action==='review'?' · Enter the number of items actually moved. Inspect the tray if the weight is unexpected.':' · The measured stock has already been updated.');let fields='';if(['consume','review'].includes(action))fields=`<label>${action==='consume'?'Items consumed (0.5 = half an item)':'Items moved'}<input name="units" type="number" value="${e.units||1}" min="${action==='consume'?'.01':'1'}" max="${action==='consume'?e.units:100}" step="${action==='consume'?'.01':'1'}" required></label>`;if(action==='return'){const matches=state.events.filter(r=>PantryUI.canReturn(r,e));fields=matches.length?`<label>Original removal<select name="removal_id">${matches.map(r=>`<option value="${esc(r.id)}">${r.units} item(s) · ${time(r.payload.captured_at)}</option>`).join('')}</select></label>`:'<p>No matching unconsumed removal. Confirm its count first, or classify this as new stock. Partial returns need manual reconciliation.</p>';$('#confirm-action').disabled=!matches.length;}else $('#confirm-action').disabled=false;$('#action-fields').innerHTML=fields;$('#action-dialog').showModal();}
document.addEventListener('click',async event=>{const button=event.target.closest('button');if(!button)return;if(button.dataset.view)view(button.dataset.view);if(button.dataset.setup){$('#product-lane').value=button.dataset.setup;view('products');}if(button.dataset.event)openAction(button.dataset.event,button.dataset.action);if(button.dataset.sim){button.disabled=true;try{await api('/api/simulate',{action:button.dataset.sim,lane_id:Number($('#sim-lane').value)});await refresh(true);if(button.dataset.sim==='noise')notice('Small noise produced no stock event.');}catch(e){notice(e.message,true);}finally{button.disabled=false;}}});
$('#close-dialog').onclick=$('#cancel-dialog').onclick=()=>$('#action-dialog').close();
$('#action-form').onsubmit=async e=>{e.preventDefault();const button=$('#confirm-action');button.disabled=true;try{const values=Object.fromEntries(new FormData(e.target));if(values.units)values.units=Number(values.units);await api('/api/events/'+encodeURIComponent(activeAction.id)+'/resolve',{action:activeAction.action,...values});$('#action-dialog').close();await refresh(true);notice('Change saved.');}catch(error){$('#action-error').textContent=error.message;}finally{button.disabled=false;}};
$('#product-lane').onchange=fillProduct;
$('#product-form').onsubmit=async e=>{e.preventDefault();ui.invalidateLabel();const form=e.target,button=form.querySelector('[type="submit"]');button.disabled=true;try{const fields=Object.fromEntries(new FormData(form));const product={name:fields.name,basis:fields.basis};for(const key of ['unit_g','servings','net_g','calories','sugar_g','caffeine_mg'])product[key]=fields[key]===''?null:Number(fields[key]);await api('/api/lanes/'+fields.lane_id,{product,count:Number(fields.count)});await refresh(true);notice('Product and baseline saved.');view('overview');}catch(error){notice(error.message,true);}finally{button.disabled=false;}};
$('#settings-form').onsubmit=async e=>{
  e.preventDefault();
  const fields=Object.fromEntries(new FormData(e.target));
  const button=e.target.querySelector('button');
  button.disabled=true;
  try {
    const limits=Object.fromEntries(['caffeine_limit_mg','calorie_limit_kcal','sugar_limit_g']
      .map(key=>[key,fields[key]===''?null:Number(fields[key])]));
    await api('/api/settings',{
      caffeine_cutoff:fields.caffeine_cutoff,
      low_stock:Number(fields.low_stock),
      ...limits,
    });
    await refresh(true);
    notice('Preferences saved.');
  } catch(error) {
    notice(error.message,true);
  } finally {
    button.disabled=false;
  }
};
$('#ntfy-test').onclick=async()=>{
  const button=$('#ntfy-test'),result=$('#ntfy-test-result');
  button.disabled=true;
  button.setAttribute('aria-busy','true');
  result.textContent='Sending test notification…';
  try {
    await api('/api/notifications/test',{});
    result.textContent='ntfy accepted the message. Check your phone.';
  } catch (error) {
    result.textContent=error.message;
  } finally {
    button.removeAttribute('aria-busy');
    button.disabled=!state?.notifications.enabled;
  }
};
$('#auth').onsubmit=async e=>{e.preventDefault();token=e.target.elements.token.value;sessionStorage.setItem('pantry-token',token);await refresh(true);};
$('#day').onchange=()=>{ui.chooseDay($('#day').value,state.today);refresh(true);};
$('#product-form').addEventListener('input',()=>ui.invalidateLabel());
$('#photo').addEventListener('change',()=>ui.invalidateLabel());
$('#export').onclick=async()=>{try{const data=await api('/api/export');const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='pantry-records-'+state.today+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){notice(e.message,true);}};
$('#extract').onclick=async()=>{const button=$('#extract');button.disabled=true;$('#label-status').textContent='Reading label…';try{const file=$('#photo').files[0];const ticket=ui.beginLabel($('#product-lane').value,file);if(!file)throw new Error('Choose a JPEG or PNG label photo first.');if(!['image/jpeg','image/png'].includes(file.type)||file.size>1000000)throw new Error('Use a JPEG or PNG under 1 MB. Crop the label photo before uploading.');const encoded=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});const result=await api('/api/labels/extract',{mime_type:file.type,image_base64:encoded});if(!ui.labelCurrent(ticket,$('#product-lane').value,$('#photo').files[0])){notice('The label request finished after the form changed. Its result was not applied.');return;}const form=$('#product-form');for(const [key,value] of Object.entries(result.draft))if(form.elements[key])form.elements[key].value=value??'';form.elements.reviewed.checked=false;$('#label-status').textContent='Review every field before saving. '+result.warnings.join(' ');}catch(e){$('#label-status').textContent=e.message;}finally{button.disabled=false;}};
refresh(true);setInterval(()=>{if(!document.hidden&&!$('#action-dialog').open)refresh();},5000);
startUsbLive(api, () => currentView === 'overview' && !$('#content').hidden);
