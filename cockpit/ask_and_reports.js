/* ---------- server calls ---------- */
// Every call goes to this page's own backend. The backend holds the TRiSM key; this page never sees it.
async function api(path,{method='GET',body,timeout=30000}={}){
  const ctl=new AbortController(), timer=setTimeout(()=>ctl.abort(),timeout);
  let res;
  try{
    res=await fetch(path,{method,credentials:'same-origin',signal:ctl.signal,
      headers:body!==undefined?{'Content-Type':'application/json'}:{},body:body!==undefined?JSON.stringify(body):undefined});
  }catch(e){
    const err=new Error(e.name==='AbortError'?`No answer within ${Math.round(timeout/1000)} seconds.`:'Could not reach the cockpit server. Check that it is running.');
    err.status=0; throw err;
  }finally{ clearTimeout(timer); }
  let data=null; try{ data=await res.json(); }catch(e){}
  if(res.status===401&&path!=='/api/login') showLogin('Your session ended. Please sign in again.');
  if(!res.ok){
    const d=data&&(data.detail??data.error), err=new Error(typeof d==='string'?d:`The server answered with an error (${res.status}).`);
    err.status=res.status; err.data=data; throw err;
  }
  return data;
}

/* ---------- drawing an agent answer ---------- */
// The answer format is trism/answer.schema.json; the backend has already checked it.
const PALETTE=['var(--c1)','var(--c2)','var(--c3)','var(--c4)','#7a5cc4','#d1495b','#8b94a3','#e3b505'];
const isMonth=l=>/^\d{4}-\d{2}$/.test(l);
const xRaw=l=>isMonth(l)?mlab(l):String(l);
const xEsc=l=>esc(xRaw(l)); // lineChart writes x labels into the SVG without escaping
const trim1=v=>(+v).toFixed(Math.abs(v)<10?1:0).replace(/\.0$/,'');
const VALUE_FMT={count:fN,SAR:sar,'%':v=>trim1(v)+'%',days:v=>trim1(v)+' days'};
const AXIS_FMT={count:fK,SAR:fK,'%':v=>trim1(v)+'%',days:fK};
const valFmt=u=>VALUE_FMT[u]||(v=>(+v).toLocaleString('en-US',{maximumFractionDigits:2}));
const axisFmt=u=>AXIS_FMT[u]||fK;
const cellFmt=v=>v==null?'–':typeof v==='number'?(Number.isInteger(v)?fN(v):v.toLocaleString('en-US',{maximumFractionDigits:2})):String(v);

function tableHTML(columns,rows){
  const num=columns.map((_,i)=>rows.some(r=>typeof r[i]==='number'));
  return `<div class="atab"><table class="t"><thead><tr>${columns.map((c,i)=>`<th class="${num[i]?'n':''}">${esc(c)}</th>`).join('')}</tr></thead><tbody>${
    rows.length?rows.map(r=>`<tr>${columns.map((_,i)=>`<td class="${typeof r[i]==='number'?'n':''}" title="${esc(cellFmt(r[i]))}">${esc(cellFmt(r[i]))}</td>`).join('')}</tr>`).join('')
    :`<tr><td colspan="${columns.length}" class="empty" style="padding:12px 6px;text-align:center">No rows</td></tr>`}</tbody></table></div>`;
}
// Any chart can also be read as a table ("See data").
const chartAsTable=c=>({columns:['',...c.series.map(s=>s.name)],rows:c.labels.map((l,i)=>[xRaw(l),...c.series.map(s=>s.data[i]??null)])});

function donut(el,labels,values,fmt){
  const tot=values.reduce((a,v)=>a+Math.max(0,v||0),0)||1, R=70, r=44, cx=80, cy=80;
  let a0=-Math.PI/2, arcs='';
  values.forEach((v,i)=>{ const f=Math.max(0,v||0)/tot; if(!f) return;
    if(f>=0.9999){ arcs+=`<circle cx="${cx}" cy="${cy}" r="${(R+r)/2}" fill="none" stroke="${PALETTE[i%8]}" stroke-width="${R-r}"/>`; return; }
    const a1=a0+f*2*Math.PI, big=f>0.5?1:0, p=(rad,ang)=>`${cx+rad*Math.cos(ang)},${cy+rad*Math.sin(ang)}`;
    arcs+=`<path d="M${p(R,a0)}A${R},${R} 0 ${big} 1 ${p(R,a1)}L${p(r,a1)}A${r},${r} 0 ${big} 0 ${p(r,a0)}Z" fill="${PALETTE[i%8]}" data-i="${i}"/>`; a0=a1; });
  el.innerHTML=`<div class="dnut"><svg viewBox="0 0 160 160" width="160" height="160">${arcs}</svg><div class="dnl">${labels.map((l,i)=>
    `<div><i style="background:${PALETTE[i%8]}"></i><span title="${esc(xRaw(l))}">${esc(xRaw(l))}</span><b>${esc(fmt(values[i]??0))}</b><em>${(100*Math.max(0,values[i]||0)/tot).toFixed(1)}%</em></div>`).join('')}</div></div>`;
  el.querySelectorAll('path').forEach(p=>{ const i=+p.dataset.i; p.onmousemove=e=>showTT(e,`<b>${esc(xRaw(labels[i]))}</b>`+ttRow(PALETTE[i%8],'',`${fmt(values[i])} · ${(100*values[i]/tot).toFixed(1)}%`)); p.onmouseleave=hideTT; });
}

function drawChart(el,c){
  const u=c.unit, series=c.series.map((s,i)=>({name:s.name,color:PALETTE[i%8],data:c.labels.map((_,k)=>+(s.data[k]??0))}));
  if(c.type==='hbar'){ hbars(el,c.labels.map((l,i)=>({label:xRaw(l),value:series[0].data[i],sub:series.slice(1).map(s=>`${s.name} ${valFmt(u)(s.data[i])}`).join(' · ')||undefined})),{fmt:valFmt(u)}); return; }
  if(c.type==='donut'){ donut(el,c.labels,series[0].data,valFmt(u)); return; }
  if(c.type==='line') lineChart(el,{labels:c.labels,series,fmt:axisFmt(u),xfmt:xEsc});
  else barChart(el,{labels:c.labels,series,stacked:c.type==='stacked_bar',fmt:axisFmt(u),xfmt:xRaw});
}
const chartHeight=c=>c.type==='hbar'?Math.min(320,Math.max(90,c.labels.length*30)):c.type==='donut'?170:210;

function kpiHTML(k){
  const f=valFmt(k.unit); let cmp='';
  if(k.compare){ const d=k.unit==='%'?k.value-k.compare.value:(k.compare.value?100*(k.value-k.compare.value)/k.compare.value:null);
    const dTxt=d==null?'':`<span class="${d>=0?'up':'dn'}">${d>=0?'▲':'▼'} ${Math.abs(d).toFixed(1)}${k.unit==='%'?' pts':'%'}</span>`;
    cmp=`<div class="d">${dTxt} vs ${esc(k.compare.label)}: ${esc(f(k.compare.value))}</div>`; }
  return `<div class="akpi"><div class="v">${esc(f(k.value))}</div>${k.label?`<div class="l">${esc(k.label)}</div>`:''}${cmp}</div>`;
}

// Draws the visual part of an answer into el. asTable switches a chart to its data table.
function drawAnswer(el,A,asTable=false){
  el.innerHTML='';
  if(A.kpi){ el.innerHTML=kpiHTML(A.kpi); return; }
  if(A.table){ el.innerHTML=tableHTML(A.table.columns,A.table.rows); return; }
  if(!A.chart) return;
  if(asTable){ const t=chartAsTable(A.chart); el.innerHTML=tableHTML(t.columns,t.rows); return; }
  const box=document.createElement('div'); box.className='cb'; box.style.cssText=`position:relative;height:${chartHeight(A.chart)}px`;
  el.appendChild(box); mount(box,b=>drawChart(b,A.chart));
}
function provenanceLine(A){
  const p=A.provenance; if(!p) return '';
  const bits=[p.tables&&p.tables.length?'From '+p.tables.join(', '):'', p.row_count!=null?fN(p.row_count)+(p.row_count===1?' row':' rows'):'', p.data_as_of?'data as of '+p.data_as_of:''].filter(Boolean);
  return bits.length?`<div class="prov">${esc(bits.join(' · '))}</div>`:'';
}

/* ---------- reports: a draft of pinned items and saved reports, kept on the server ---------- */
// Dashboard cards keep their recipe (what they show and with which filters) and rebuild from the page's sample data.
// Answers keep the standalone question, so Refresh can ask TRiSM again.
const PAGE_OF={brief:'overview',paidwritten:'overview',claimsvol:'overview',pipeline:'overview',odout:'claims',paid:'claims',reject:'claims',sev:'claims',
  backlog:'journey',wstable:'network',recov:'network',written:'portfolio',sales:'portfolio',makes:'customers'};
const PIN=k=>{ if(k==='brief') return {title:'What needs attention · '+W().label, html:'<ul>'+[...$('#brief').children].map(li=>`<li>${li.innerHTML}</li>`).join('')+'</ul>'};
  if(k==='reject') return {title:'Rejection reasons · own damage', html:'<ul>'+[{label:'No reason recorded',value:REJECT_NONE},...REJECT].map(r=>`<li>${esc(r.label)}: ${fN(r.value)}</li>`).join('')+'</ul>'};
  const o=SNAP[k]; return {...o, html:typeof o.html==='function'?o.html():o.html}; };
const flLabel=fl=>{ const w=windowOf(fl), x=(fl.x||[]).filter(r=>r.on);
  return [w.label+' ('+w.range+')', prodLabel(fl.product), fl.region?(fl.region.length>2?fl.region.length+' regions':fl.region.join(' & ')):'All regions', ...x.map(xLabel), ...(fl.rules||[]).map(ruleText)].join(' · '); };
const plainChart=c=>c?{t:c.t,labels:c.labels,series:c.series,stacked:c.stacked,hi:c.hi,fmt:c.fmt===fM||c.fmt==='M'?'M':'K',xfmt:c.xfmt===wlab||c.xfmt==='w'?'w':'m'}:null;
function metricItem(r){ const s=ser(r.key), w=W(), fmt=r.sar?sar:fN, cur=r.avg?avgv(s,w.cur):sumv(s,w.cur);
  return {title:r.title, text:`${fmt(cur)}, ${wl()}.`, chart:plainChart({t:'bar',labels:M,hi:w.cur,series:[{name:r.title,color:C.c1,data:arr(s)}],fmt:r.sar?fM:fK})}; }
// Build a dashboard item from its recipe with that recipe's filters, then put the dashboard back exactly as it was.
function materialize(rec){ const keep=clone(FL), cur=CUR_PAGE; let out;
  Object.assign(FL,clone(DEF),clone(rec.fl)); X=computeX();
  try{
    if(rec.t==='card'){ const pg=PAGE_OF[rec.key]; document.querySelectorAll('.page').forEach(s=>s.classList.toggle('on',s.id==='p-'+pg)); PAGES[pg](); const o=PIN(rec.key); out={...o,chart:plainChart(o.chart)}; }
    else out=metricItem(rec);
  } finally {
    Object.assign(FL,clone(DEF),keep); VER++; X=computeX(); renderBar();
    document.querySelectorAll('.page').forEach(s=>s.classList.toggle('on',s.id==='p-'+cur));
    if(cur!=='ask'){ BUILT[cur]=VER; PAGES[cur](); } else BUILT.ask=VER; }
  return {rec, out, at:Date.now(), scope:flLabel(rec.fl)}; }
const answerPin=(A,asked)=>({rec:{t:'ask',q:A.standalone_question||asked}, out:{title:A.title,text:A.text,answer:A}, at:Date.now(), scope:'Asked: '+asked});

const PINS=[];
let draftTimer=null;
function saveDraft(){ clearTimeout(draftTimer); draftTimer=setTimeout(()=>api('/api/draft',{method:'PUT',body:{cards:PINS}}).catch(e=>toast('Could not save your pinned items: '+e.message)),300); }
function pinsChanged(){ renderPins(); saveDraft(); }
function addPin(rec, btn){ if(!USER) return showLogin(); PINS.push(materialize({...rec,fl:clone(FL)})); pinsChanged();
  if(btn){ btn.classList.add('ok'); btn.textContent='✓'; setTimeout(()=>{ btn.classList.remove('ok'); btn.textContent='+'; },1400); } }
document.querySelectorAll('[data-pin]').forEach(b=>b.onclick=()=>addPin({t:'card',key:b.dataset.pin},b));
function renderPins(){ $('#pinN').textContent=PINS.length;
  $('#pins').innerHTML=PINS.length?PINS.map((p,i)=>`<div class="it"><span title="${esc(p.out.title)}">${esc(p.out.title)}</span><button class="x" aria-label="Remove" data-i="${i}">✕</button></div>`).join(''):'<div class="empty">Pin an answer, or use + on any dashboard card.</div>';
  $('#pins').querySelectorAll('.x').forEach(x=>x.onclick=()=>{ PINS.splice(+x.dataset.i,1); pinsChanged(); }); }

let REPORTS=[];        // summaries: {id,name,card_count,created_at,updated_at}
let OPEN=null;         // null = the draft, otherwise the open saved report {id,name,cards,...}
const when=t=>new Date(t).toLocaleString('en-GB',{day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'});
const openItems=()=>OPEN?OPEN.cards:PINS;
async function loadReports(){ try{ REPORTS=(await api('/api/reports')).reports; }catch(e){ toast('Could not load saved reports: '+e.message); } }
// Saves the open report's cards (order, removals, refreshed data) or the draft.
async function persistOpen(){ if(!OPEN){ pinsChanged(); return; }
  try{ await api(`/api/reports/${OPEN.id}`,{method:'PUT',body:{cards:OPEN.cards}}); await loadReports(); }catch(e){ toast('Could not save the report: '+e.message); } }

async function openReport(id){
  $('#modal').classList.add('on');
  if(id==null) OPEN=null;
  else{ $('#repBody').innerHTML='<section><p class="empty">Opening report…</p></section>';
    try{ OPEN=await api(`/api/reports/${id}`); }catch(e){ OPEN=null; toast('Could not open the report: '+e.message); } }
  await loadReports(); drawReport();
}
function drawReport(note=''){
  const items=openItems(), rep=OPEN;
  $('#repRail').innerHTML=`<div class="rh">Draft</div><button data-r="" class="${rep?'':'on'}"><b>Current draft</b><span>${PINS.length} item${PINS.length===1?'':'s'}</span></button>
    <div class="rh">Saved reports</div>${REPORTS.length?REPORTS.map(r=>`<button data-r="${esc(r.id)}" class="${rep&&rep.id===r.id?'on':''}"><b>${esc(r.name)}</b><span>${r.card_count} item${r.card_count===1?'':'s'} · ${when(r.updated_at)}</span></button>`).join(''):'<div class="empty" style="padding:4px 10px">None saved yet</div>'}`;
  $('#repRail').querySelectorAll('button').forEach(b=>b.onclick=()=>openReport(b.dataset.r===''?null:b.dataset.r));
  $('#repTitle').textContent=rep?rep.name:'Mobility executive report';
  $('#repMeta').textContent=note||(rep?`${items.length} item${items.length===1?'':'s'} · saved ${when(rep.created_at)} · last changed ${when(rep.updated_at)}`:`Draft · ${items.length} item${items.length===1?'':'s'}`);
  $('#repName').value=rep?rep.name:''; $('#repName').placeholder=rep?'Rename report':'Report name';
  $('#repSave').textContent=rep?'Rename':'Save'; $('#repDel').style.display=rep?'':'none';
  $('#repBody').innerHTML=(items.length?'':'<section><p class="empty">Nothing here yet. Pin an answer, or use + on any dashboard card.</p></section>')+
    items.map((p,k)=>`<section><div class="rsh"><h4>${k+1}. ${esc(p.out.title)}</h4><span class="noprint">
      <button class="lnk" data-up="${k}" ${k?'':'disabled'} title="Move up">↑</button><button class="lnk" data-dn="${k}" ${k<items.length-1?'':'disabled'} title="Move down">↓</button>
      <button class="lnk" data-open="${k}">${p.rec.t==='ask'?'Ask again':'Open in dashboard'}</button><button class="lnk" data-rm="${k}">Remove</button></span></div>
      <div class="rscope">${esc(p.scope)} · as of ${when(p.at)}${p.stale?' · <span class="bad">Refresh failed, showing the previous data</span>':''}</div>
      ${p.out.text?`<p>${p.out.answer?esc(p.out.text):p.out.text}</p>`:''}${p.out.answer?`<div class="ra" data-k="${k}"></div>`:p.out.chart?`<div class="rc" data-k="${k}"></div>`:''}${p.out.html&&!p.out.chart?`<div class="rh2">${p.out.html}</div>`:''}</section>`).join('');
  $('#repBody').querySelectorAll('.rc').forEach(el=>{ const c=items[+el.dataset.k].out.chart; (c.t==='line'?lineChart:barChart)(el,{labels:c.labels,series:c.series,stacked:c.stacked,hi:c.hi,fmt:c.fmt==='M'?fM:fK,xfmt:c.xfmt==='w'?wlab:mlab}); });
  $('#repBody').querySelectorAll('.ra').forEach(el=>drawAnswer(el,items[+el.dataset.k].out.answer));
  const move=(k,d)=>{ const [it]=items.splice(k,1); items.splice(k+d,0,it); drawReport(); persistOpen(); };
  $('#repBody').querySelectorAll('[data-up]').forEach(b=>b.onclick=()=>move(+b.dataset.up,-1));
  $('#repBody').querySelectorAll('[data-dn]').forEach(b=>b.onclick=()=>move(+b.dataset.dn,1));
  $('#repBody').querySelectorAll('[data-rm]').forEach(b=>b.onclick=()=>{ items.splice(+b.dataset.rm,1); drawReport(); persistOpen(); });
  $('#repBody').querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>{ const r=items[+b.dataset.open].rec; $('#modal').classList.remove('on');
    if(r.t==='ask'){ go('ask'); ask(r.q); return; }
    SEL=null; selBar(); Object.assign(FL,clone(DEF),clone(r.fl)); go(r.t==='card'?PAGE_OF[r.key]:'overview'); refresh(); });
}
// Refresh: dashboard items rebuild from sample data; answers are asked again in a fresh TRiSM conversation.
$('#repRefresh').onclick=async()=>{ const btn=$('#repRefresh'), items=openItems(); if(!items.length||btn.disabled) return;
  btn.disabled=true; let failed=0;
  try{
    for(let k=0;k<items.length;k++){ const p=items[k]; drawReport(`Refreshing ${k+1} of ${items.length}…`);
      if(p.rec.t!=='ask'){ items[k]=materialize(p.rec); continue; }
      try{ const r=await api('/api/refresh',{method:'POST',body:{question:p.rec.q,view:p.out.answer.view},timeout:60000});
        // Keep the old card if the new answer lost its numbers (format problem, or the agent could not answer this time).
        if(r.fallback||(r.answer.view==='text'&&p.out.answer.view!=='text')){ failed++; p.stale=true; continue; }
        items[k]={...answerPin(r.answer,p.rec.q),rec:p.rec,scope:p.scope}; }
      catch(e){ failed++; p.stale=true; if(e.status===401) break; } }
    await persistOpen();
  } finally { btn.disabled=false; }
  drawReport(failed===1?'1 item could not be refreshed and still shows the previous data.':failed?`${failed} items could not be refreshed and still show the previous data.`:'');
};
$('#repSave').onclick=async()=>{ const n=$('#repName').value.trim();
  try{
    if(OPEN){ if(!n||n===OPEN.name) return; await api(`/api/reports/${OPEN.id}`,{method:'PUT',body:{name:n}}); OPEN.name=n; await loadReports(); drawReport(); return; }
    if(!PINS.length) return toast('Pin something first, then save it as a report.');
    const r=await api('/api/reports',{method:'POST',body:{name:n||'Report '+when(Date.now()),cards:clone(PINS)}});
    await openReport(r.id);
  }catch(e){ toast('Could not save: '+e.message); } };
$('#repDel').onclick=async()=>{ if(!OPEN||!confirm(`Delete the report "${OPEN.name}"?`)) return;
  try{ await api(`/api/reports/${OPEN.id}`,{method:'DELETE'}); openReport(null); }catch(e){ toast('Could not delete: '+e.message); } };
$('#repBtn').onclick=()=>openReport(null); $('#genRep').onclick=()=>openReport(null);
$('#clBtn').onclick=()=>$('#modal').classList.remove('on');
$('#modal').onclick=e=>{ if(e.target.id==='modal') $('#modal').classList.remove('on'); };
addEventListener('keydown',e=>{ if(e.key==='Escape') $('#modal').classList.remove('on'); });
$('#prBtn').onclick=()=>print();
$('#clrPins').onclick=()=>{ if(PINS.length&&confirm('Remove all pinned items?')){ PINS.length=0; pinsChanged(); } };

/* ---------- Ask your data ---------- */
const SAMPLE_QUESTIONS=['How many own-damage claims did we get last month, vs the month before?','Monthly claims by type over the last 24 months',
  'Top 10 cities by claims, with how many were rejected','Which repair centres take the longest from assignment to delivery?',
  'Average paid amount by vehicle make, top 15','Split of claims by customer type','Renewal rate by line of business, last 6 months',
  'List the 20 largest open claims with city and workshop','How many suspected-fraud claims are still open, and how old are they?',
  'Which month had the most total-loss claims, and which makes drove it?'];
const CKEY_CONV='cockpit-conversation';
let CONV=(()=>{ try{ return sessionStorage.getItem(CKEY_CONV); }catch(e){ return null; } })();
const setConv=id=>{ CONV=id; try{ id?sessionStorage.setItem(CKEY_CONV,id):sessionStorage.removeItem(CKEY_CONV); }catch(e){} };
let BUSY=false;

function renderAnswer(A,q,meta){
  const el=document.createElement('div'); el.className='m a';
  const hasViz=!!(A.chart||A.table||A.kpi), sql=(A.provenance&&A.provenance.sql)||[];
  const gov=meta.fallback?'<span class="warn">Shown as text: the answer did not match the expected format</span>'
    :A.view==='text'?'<span>Read-only</span><span>No number shown</span>':'<span>Read-only</span><span>Checked by the cockpit</span>';
  el.innerHTML=`<div><b>${esc(A.title)}</b></div><div class="atext">${esc(A.text)}</div><div class="viz"></div>${provenanceLine(A)}
    <div class="gov">${gov}<span>Answered in ${(meta.elapsed_ms/1000).toFixed(1)} s</span></div>
    ${meta.fallback?'':`<div class="acts"><button class="btn pa">Pin to report</button>${A.chart?'<button class="btn sd">See data</button>':''}${sql.length?'<button class="btn sq">Show SQL</button>':''}</div>`}
    <div class="qb" style="display:none"></div>`;
  $('#msgs').appendChild(el);
  const viz=el.querySelector('.viz'); if(hasViz) drawAnswer(viz,A);
  const pb=el.querySelector('.pa'); if(pb) pb.onclick=()=>{ PINS.push(answerPin(A,q)); pinsChanged(); pb.textContent='Pinned ✓'; pb.disabled=true; };
  const sd=el.querySelector('.sd'); if(sd){ let asTable=false; sd.onclick=()=>{ asTable=!asTable; drawAnswer(viz,A,asTable); sd.textContent=asTable?'Show chart':'See data'; }; }
  const sb=el.querySelector('.sq'); if(sb) sb.onclick=()=>{ const b=el.querySelector('.qb'), on=b.style.display==='none';
    b.style.display=on?'':'none'; b.innerHTML=`<div class="trace" style="margin:8px 0 0">${sql.map(s=>esc(s)).join('\n\n')}</div>`; sb.textContent=on?'Hide SQL':'Show SQL'; };
  $('#msgs').scrollTop=1e9;
}
function renderError(q,err,userEl){
  const el=document.createElement('div'); el.className='m a err';
  const what=err.status===504||err.status===0&&/seconds/.test(err.message)?'The answer took too long.'
    :err.status===502?'TRiSM could not answer this time.':err.status===401?'You are signed out.':'Something went wrong.';
  el.innerHTML=`<div><b>${esc(what)}</b></div><div class="atext">${esc(err.message)}</div><div class="acts"><button class="btn p ra2">Try again</button></div>`;
  el.querySelector('.ra2').onclick=()=>{ el.remove(); userEl.remove(); ask(q); };
  $('#msgs').appendChild(el); $('#msgs').scrollTop=1e9;
}
function setBusy(on){ BUSY=on; $('#q').disabled=on; $('#composer button').disabled=on; $('#newConv').disabled=on;
  $('#suggs').classList.toggle('off',on); if(!on) $('#q').focus(); }

async function ask(q){ q=(q||'').trim(); if(!q||BUSY) return;
  if(!USER) return showLogin();
  if(CUR_PAGE!=='ask') go('ask');
  setBusy(true);
  const u=document.createElement('div'); u.className='m u'; u.textContent=q; $('#msgs').appendChild(u);
  const w=document.createElement('div'); w.className='m a wait'; $('#msgs').appendChild(w); $('#msgs').scrollTop=1e9;
  const t0=Date.now(), tick=()=>{ const s=Math.round((Date.now()-t0)/1000); w.textContent=`Asking the agent… ${s}s`+(s>=20?' (bigger questions can take up to 45 seconds)':''); };
  tick(); const timer=setInterval(tick,1000);
  try{
    let r;
    try{ r=await api('/api/ask',{method:'POST',body:{question:q,conversation_id:CONV},timeout:60000}); }
    catch(e){ if(e.status!==400||!CONV) throw e; // the server no longer knows this conversation: start a new one
      setConv(null); r=await api('/api/ask',{method:'POST',body:{question:q},timeout:60000}); }
    setConv(r.conversation_id); w.remove(); renderAnswer(r.answer,q,r);
  }catch(e){ w.remove(); renderError(q,e,u); }
  finally{ clearInterval(timer); setBusy(false); }
}
let CHAT_READY=false;
function initChat(force=false){ if(CHAT_READY&&!force) return; CHAT_READY=true;
  $('#msgs').innerHTML=`<div class="m a"><b>Ask me about Tawuniya's motor business.</b><div style="margin-top:3px">Claims, payments, policies and renewals, repair centres, vehicle makes, cities and customer types. Ask follow-ups like "now only Riyadh". Every answer can be pinned to a report.</div><div class="gov"><span>Read-only</span><span>Answers come from the TRiSM agent</span></div></div>`;
  $('#suggs').innerHTML=SAMPLE_QUESTIONS.map(s=>`<button class="sg" title="${esc(s)}">${esc(s)}</button>`).join('');
  $('#suggs').querySelectorAll('.sg').forEach(b=>b.onclick=()=>ask(b.textContent)); renderPins(); }
$('#composer').onsubmit=e=>{ e.preventDefault(); const q=$('#q').value; if(BUSY||!q.trim()) return; $('#q').value=''; ask(q); };
$('#newConv').onclick=()=>{ if(BUSY) return; if(CONV) api(`/api/conversations/${encodeURIComponent(CONV)}`,{method:'DELETE'}).catch(()=>{}); setConv(null); initChat(true); $('#q').focus(); };

/* ---------- sign-in ---------- */
let USER=null;
function toast(msg){ const t=$('#toast'); t.textContent=msg; t.classList.add('on'); clearTimeout(toast.t); toast.t=setTimeout(()=>t.classList.remove('on'),5000); }
function showLogin(msg=''){ USER=null; $('#who').textContent=''; $('#signOut').style.display='none'; $('#modal').classList.remove('on');
  $('#loginErr').textContent=msg; $('#login').classList.add('on'); setTimeout(()=>$('#lu').focus(),50); }
async function signedIn(user){ USER=user; $('#login').classList.remove('on'); $('#who').textContent=user; $('#signOut').style.display='';
  try{ const d=await api('/api/draft'); PINS.length=0; PINS.push(...d.cards); renderPins(); }catch(e){ toast('Could not load your pinned items: '+e.message); }
  loadReports(); }
$('#loginForm').onsubmit=async e=>{ e.preventDefault(); const b=$('#loginForm button'); b.disabled=true; $('#loginErr').textContent='';
  try{ const r=await api('/api/login',{method:'POST',body:{username:$('#lu').value.trim(),password:$('#lp').value}}); $('#lp').value=''; await signedIn(r.user); }
  catch(err){ $('#loginErr').textContent=err.message; }
  finally{ b.disabled=false; } };
$('#signOut').onclick=async()=>{ clearTimeout(draftTimer); try{ await api('/api/logout',{method:'POST'}); }catch(e){}
  PINS.length=0; renderPins(); REPORTS=[]; OPEN=null; setConv(null); initChat(true); showLogin(); };
async function boot(){ try{ const me=await api('/api/me'); await signedIn(me.user); }catch(e){ if(e.status!==401) showLogin(e.message); } }
