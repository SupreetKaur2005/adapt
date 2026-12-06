/* A.D.A.P.T. product site — self-contained */
// ---------- particle dispersion (landing only) ----------
let particlesOn=false,pRAF=null;
function initParticles(){
  const c=document.getElementById('particles'); if(!c) return;
  const ctx=c.getContext('2d');
  const dpr=Math.min(window.devicePixelRatio||1,1.25);
  let W,H,parts=[];
  function resize(){ W=c.width=innerWidth*dpr; H=c.height=innerHeight*dpr; c.style.width=innerWidth+'px'; c.style.height=innerHeight+'px'; }
  resize(); addEventListener('resize',resize);
  const N=110, cx=()=>W/2, cy=()=>H*0.42;
  for(let i=0;i<N;i++){ const a=Math.random()*Math.PI*2, sp=(Math.random()*2+0.4)*dpr;
    parts.push({x:cx(),y:cy(),vx:Math.cos(a)*sp,vy:Math.sin(a)*sp,r:(Math.random()*1.6+0.6)*dpr}); }
  function step(){
    if(!particlesOn){ pRAF=null; return; }
    ctx.clearRect(0,0,W,H);
    for(const p of parts){
      p.x+=p.vx; p.y+=p.vy; p.vx*=0.995; p.vy*=0.995;
      p.vx+=(cx()-p.x)*0.00004; p.vy+=(cy()-p.y)*0.00004;
      if(p.x<0||p.x>W) p.vx*=-1; if(p.y<0||p.y>H) p.vy*=-1;
    }
    for(let i=0;i<parts.length;i++){ for(let j=i+1;j<parts.length;j++){
      const a=parts[i],b=parts[j],dx=a.x-b.x,dy=a.y-b.y,d=Math.hypot(dx,dy);
      if(d<120*dpr){ ctx.strokeStyle='rgba(67,137,232,'+(0.10*(1-d/(120*dpr)))+')'; ctx.lineWidth=dpr*0.6;
        ctx.beginPath(); ctx.moveTo(a.x,a.y); ctx.lineTo(b.x,b.y); ctx.stroke(); } } }
    for(const p of parts){ ctx.fillStyle='rgba(200,215,240,0.55)'; ctx.beginPath(); ctx.arc(p.x,p.y,p.r,0,7); ctx.fill(); }
    pRAF=requestAnimationFrame(step);
  }
  window.__startParticles=()=>{ if(!particlesOn){ particlesOn=true; if(!pRAF) step(); } };
  window.__stopParticles=()=>{ particlesOn=false; };
  window.__startParticles();
}

function showView(name){
  ['landing','use','demo'].forEach(v=>{ const el=document.getElementById('view-'+v); if(el) el.classList.toggle('hidden', v!==name); });
  document.getElementById('nav-home').classList.toggle('active', name==='landing');
  document.getElementById('nav-use').classList.toggle('active', name==='use');
  document.getElementById('nav-demo').classList.toggle('active', name==='demo');
  const pc=document.getElementById('particles'); if(pc) pc.style.opacity = name==='landing' ? '0.32':'0.12';
  if(name==='landing'){ window.__startParticles&&window.__startParticles(); } else { window.__stopParticles&&window.__stopParticles(); }
  scrollTo({top:0,behavior:'smooth'});
}

let activeTab='git', currentSimId=null, pollTimer=null, polling=false, timer=null, startTs=null, chartUse=null, chartDemo=null, shownLogs=0;
const API_BASE=(location.hostname==='127.0.0.1'||location.hostname==='localhost')?'':'http://127.0.0.1:8000';
function switchTab(t){ activeTab=t;
  document.getElementById('tab-git-btn').classList.toggle('active',t==='git');
  document.getElementById('tab-zip-btn').classList.toggle('active',t==='zip');
  document.getElementById('tab-git').classList.toggle('active',t==='git');
  document.getElementById('tab-zip').classList.toggle('active',t==='zip');
}
function updateFileLabel(i){ const l=document.getElementById('file-label'); if(i.files&&i.files[0]) l.textContent='SELECTED: '+i.files[0].name; }
function updateRounds(v){ document.getElementById('rounds-val').textContent=v; }

function submitRun(){
  const rounds=parseInt(document.getElementById('n-rounds').value||3,10);
  let fetchP;
  if(activeTab==='git'){
    const url=document.getElementById('git-url').value.trim();
    if(!url){ alert('Enter a Git repository URL'); return; }
    const fd=new FormData(); fd.append('repo_url',url); fd.append('n_rounds',rounds);
    fetchP=fetch(API_BASE+'/api/submit_git',{method:'POST',body:fd});
  } else {
    const fi=document.getElementById('zip-file');
    if(!fi.files||!fi.files[0]){ alert('Select a ZIP archive'); return; }
    const fd=new FormData(); fd.append('file',fi.files[0]); fd.append('n_rounds',rounds);
    fetchP=fetch(API_BASE+'/api/submit_zip',{method:'POST',body:fd});
  }
  startEpisode(fetchP);
}
function startEpisode(fetchP){
  document.getElementById('use-input').classList.add('hidden');
  document.getElementById('use-dash').classList.remove('hidden');
  document.getElementById('log').innerHTML=''; document.getElementById('report').innerHTML='';
  const b=document.getElementById('status-badge'); b.textContent='EXECUTING'; b.className='badge badge-high';
  startTs=Date.now(); if(timer) clearInterval(timer);
  timer=setInterval(()=>{ const s=Math.floor((Date.now()-startTs)/1000);
    document.getElementById('elapsed').textContent=String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0'); },1000);
  shownLogs=0;
  fetchP.then(r=>r.json()).then(d=>{ currentSimId=d.sim_id; poll(); })
    .catch(()=>{ stopTimer(); const bb=document.getElementById('status-badge'); bb.textContent='RUNS LOCALLY'; bb.className='badge badge-high';
      logTo('log','This hosted preview can’t reach a live engine. Start the local backend (uvicorn ui.app:app) with Docker + the models running, then launch from there. The DEMO tab shows a full finished report with no setup.'); });
}
function poll(){ polling=true;
  const tick=async()=>{ if(!polling||!currentSimId) return;
    try{ const r=await fetch(API_BASE+'/api/status/'+currentSimId); if(r.ok){ const d=await r.json();
      (d.logs||[]).slice(shownLogs).forEach(l=>logTo('log',l)); shownLogs=(d.logs||[]).length;
      if(d.status==='completed'||d.status==='error'){ polling=false; stopTimer();
        const b=document.getElementById('status-badge');
        if(d.status==='completed'){ b.textContent='EPISODE ARBITRATED'; b.className='badge badge-success';
          if(d.result) renderFullReport(d.result,{reportEl:'report',chartEl:'chart'}, (d.result||{}).live_attack||null); }
        else { b.textContent='ENGINE FAULT'; b.className='badge badge-critical'; }
        return; } } }catch(e){}
    if(polling) pollTimer=setTimeout(tick,1300); };
  tick();
}
function stopTimer(){ polling=false; if(pollTimer)clearTimeout(pollTimer); if(timer){clearInterval(timer);timer=null;} }
function resetUse(){ stopTimer(); currentSimId=null;
  document.getElementById('use-dash').classList.add('hidden'); document.getElementById('use-input').classList.remove('hidden'); }
function downloadReport(){ if(currentSimId) location.href=API_BASE+'/api/download_report/'+currentSimId; else alert('No completed run to export — this preview runs on your local install.'); }

function logTo(elId,text){ const c=document.getElementById(elId); if(!c) return;
  const d=document.createElement('div'); d.className='logline';
  const hl=/PASS|BLOCK|PIVOT|EXPLOITED|DEFENDED|White Team|objective|completed/i.test(text);
  d.innerHTML='<span class="'+(hl?'hl':'')+'">'+esc(text)+'</span>'; c.appendChild(d); c.scrollTop=c.scrollHeight; }

async function liveAttack(){
  document.getElementById('use-input').classList.add('hidden');
  document.getElementById('use-dash').classList.remove('hidden');
  document.getElementById('log').innerHTML=''; document.getElementById('report').innerHTML='';
  const b=document.getElementById('status-badge'); b.textContent='LIVE ATTACK'; b.className='badge badge-high';
  logTo('log','Launching real SQL-injection against DVWA (http://localhost:8082) ...');
  let d; try{ d=await (await fetch(API_BASE+'/api/live_dvwa')).json(); }
  catch(e){ b.textContent='RUNS LOCALLY'; b.className='badge badge-high';
    logTo('log','The live attack fires from your local install against DVWA on :8082. See the captured proof in the DEMO tab.'); return; }
  const rep=document.getElementById('report'); rep.innerHTML=''; renderLiveEvidence(d,'log',rep);
  if(!d.error){ drawChart('chart', null, d, 'chartUse');
    b.textContent=(d.exploited&&d.defended_by_secure_mode)?'EXPLOITED → DEFENDED':'LIVE ATTACK COMPLETE'; b.className='badge badge-success'; }
}
function renderLiveEvidence(d,logId,reportEl){
  if(!d) return;
  if(d.error){ logTo(logId,'Live attack unavailable: '+d.error); return; }
  logTo(logId,'Payload: '+d.payload);
  logTo(logId,'Baseline (id=1): '+d.baseline_rows+' record(s)');
  logTo(logId,'Attack: '+d.attack_rows+' record(s) -> '+(d.exploited?'EXPLOITED':'not exploited'));
  logTo(logId,'Secure-mode re-test: '+d.secure_mode_rows+' record(s) -> '+(d.defended_by_secure_mode?'DEFENDED':'still vulnerable'));
  const html='<div class="teampanel red"><h4><span class="team-dot" style="background:var(--red)"></span>Live exploit &mdash; real HTTP traffic vs DVWA</h4>'+
    '<table class="rpt"><tr><th>Request</th><th>Records returned</th><th>Verdict</th></tr>'+
    '<tr><td>Normal (id=1)</td><td>'+d.baseline_rows+'</td><td>baseline</td></tr>'+
    '<tr><td>Injection <code>'+esc(d.payload)+'</code></td><td>'+d.attack_rows+'</td><td><span class="badge '+(d.exploited?'badge-critical':'badge-success')+'">'+(d.exploited?'EXPLOITED':'safe')+'</span></td></tr>'+
    '<tr><td>Same payload, secured (prepared statement)</td><td>'+d.secure_mode_rows+'</td><td><span class="badge '+(d.defended_by_secure_mode?'badge-success':'badge-critical')+'">'+(d.defended_by_secure_mode?'DEFENDED':'vulnerable')+'</span></td></tr>'+
    '</table></div>';
  reportEl.insertAdjacentHTML('afterbegin',html);
}

function openDemo(){ showView('demo'); loadDemo(); }
async function loadDemo(){
  const badge=document.getElementById('demo-badge'); badge.textContent='LOADING…'; badge.className='badge badge-high';
  document.getElementById('demo-log').innerHTML=''; document.getElementById('demo-report').innerHTML='';
  let snap=null;
  for(const u of ['/static/demo_report.json','/api/demo','demo_report.json']){
    try{ const r=await fetch(u); if(r.ok){ snap=await r.json(); break; } }catch(e){}
  }
  if(!snap||!snap.result){ badge.textContent='NO DEMO CAPTURED'; badge.className='badge badge-critical';
    logTo('demo-log','No captured demo found. Run one episode locally and save it as the demo.'); return; }
  const result=snap.result, logs=snap.logs||[];
  logTo('demo-log','Captured run · '+result.elapsed_time+'s · '+((result.token_usage||{}).total_tokens||0)+' tokens');
  let i=0; const step=()=>{ if(i<logs.length){ logTo('demo-log',logs[i]); i++; setTimeout(step,120); }
    else{ badge.textContent='EPISODE ARBITRATED'; badge.className='badge badge-success';
      renderFullReport(result,{reportEl:'demo-report',chartEl:'demo-chart'}, snap.live_attack||result.live_attack||null); } };
  step();
}

function renderFullReport(r, els, liveData){
  const rep=document.getElementById(els.reportEl); if(!rep) return;
  const u=r.token_usage||{};
  let h='';
  h+='<div class="statrow">'+
     stat('SIM SCORE',(r.score||0)+'%')+
     stat('ROUNDS',r.techniques_tested||0)+
     stat('PASSED CYCLES',r.passed||0)+
     stat('WALL-CLOCK',(r.elapsed_time||0)+'s')+
     stat('TOKENS',(u.total_tokens||0).toLocaleString())+
     '</div>';
  const perModel=Object.entries(u.per_model||{}).map(([m,s])=>'<span class="pill">'+esc(m)+' ('+(s.calls||0)+' calls &middot; '+(((s.prompt_tokens||0)+(s.eval_tokens||0)).toLocaleString())+' tok)</span>').join(' ');
  h+='<p style="color:var(--text2);margin:.3rem 0 .4rem"><span class="pill">TARGET: '+esc(r.target_stack||'?')+'</span> <span class="pill">OBJECTIVE: '+esc(r.objective||'')+'</span>'+(perModel?' '+perModel:'')+'</p>';
  h+='<p style="color:var(--muted);font-size:.78rem;margin:0 0 1rem">White Team (Argus) scores every round &mdash; <span style="color:var(--green)">PASS</span>: Red breached and Blue patched (pair saved to memory) &middot; <span style="color:var(--white)">BLOCK</span>: an action broke the Rules of Engagement, so the sandbox was reverted and the route penalised &middot; <span style="color:var(--amber)">PIVOT</span>: Blue held off the attack, so Red was rerouted to a new objective.</p>';
  const hist=r.history||[];
  // RED
  h+='<div class="teampanel red"><h4><span class="team-dot" style="background:var(--red)"></span>Red Team &mdash; offense</h4>';
  if(liveData && !liveData.error){
    if(liveData.mode==='generic_container'){
      h+='<p style="color:var(--text2)"><span class="badge badge-success">VERIFIED LIVE (CONTAINER)</span> Probed isolated target container at <code>'+esc(liveData.target||'')+'</code>:</p>'+
         (liveData.exploited
           ? '<table class="rpt"><tr><th>Vector</th><th>Route / Param</th><th>Payload</th><th>Verdict</th></tr>'+
             '<tr><td>'+esc((liveData.kind||'').toUpperCase())+'</td><td><code>'+esc(liveData.route||'/')+'?'+esc(liveData.param||'')+'</code></td><td><code>'+esc(liveData.payload||'')+'</code></td><td><span class="badge badge-critical">EXPLOITED (HTTP '+liveData.attack_status+')</span></td></tr></table>'
           : '<p style="color:var(--muted)">Tested '+esc(liveData.routes_tested||0)+' route(s) &mdash; no live HTTP exploit triggered.</p>');
    } else {
      h+='<p style="color:var(--text2)"><span class="badge badge-success">VERIFIED LIVE</span> Real SQL-injection against the running target:</p>'+
         '<table class="rpt"><tr><th>Request</th><th>Records</th><th>Verdict</th></tr>'+
         '<tr><td>Normal (id=1)</td><td>'+liveData.baseline_rows+'</td><td>baseline</td></tr>'+
         '<tr><td>Injection <code>'+esc(liveData.payload)+'</code></td><td>'+liveData.attack_rows+'</td><td><span class="badge badge-critical">'+(liveData.exploited?'EXPLOITED':'safe')+'</span></td></tr></table>';
    }
  }
  hist.forEach(x=>{ const rd=x.red||{};
    h+='<div style="margin:.6rem 0"><strong>Round '+x.round+'</strong> &middot; '+esc(rd.technique_id||'')+' '+esc(rd.technique||'')+(rd.model?' &middot; <span class="pill">'+esc(rd.model)+'</span>':'');
    if(rd.payload) h+='<pre class="code">'+esc(rd.payload)+'</pre>'; h+='</div>'; });
  h+='</div>';
  // BLUE
  h+='<div class="teampanel blue"><h4><span class="team-dot" style="background:var(--blue)"></span>Blue Team &mdash; defense</h4>';
  if(liveData && !liveData.error){
    if(liveData.mode==='generic_container'){
      const def=!!liveData.defended_by_patch;
      h+='<p style="color:var(--text2)"><span class="badge badge-success">VERIFIED LIVE (CONTAINER)</span> Post-patch re-test inside isolated container &rarr; <span class="badge '+(def?'badge-success':'badge-critical')+'">'+(def?'DEFENDED':'still vulnerable')+'</span></p>';
    } else {
      h+='<p style="color:var(--text2)"><span class="badge badge-success">VERIFIED LIVE</span> Same payload re-tested against the secured target: '+liveData.secure_mode_rows+' records &rarr; <span class="badge '+(liveData.defended_by_secure_mode?'badge-success':'badge-critical')+'">'+(liveData.defended_by_secure_mode?'DEFENDED':'vulnerable')+'</span></p>';
    }
  }
  h+='<p style="color:var(--muted);font-size:.82rem">Patches and detection rules below are auto-generated proposals from the local model &mdash; review before shipping.</p>';
  hist.forEach(x=>{ const bl=x.blue||{}; if(!bl) return;
    h+='<div style="margin:.6rem 0"><strong>Round '+x.round+'</strong> &middot; patch: '+esc(bl.patch_file||'—')+(bl.verification_detail?' &middot; <span class="pill blue-b">'+esc(bl.verification_detail)+'</span>':'')+'';
    if(bl.patch_diff) h+=diffBlock(bl.patch_diff);
    if(bl.yara) h+='<div class="sec-tag" style="margin-top:.5rem">YARA SIGNATURE</div><pre class="code">'+esc(bl.yara)+'</pre>';
    if(bl.snort) h+='<div class="sec-tag">SNORT / SURICATA RULE</div><pre class="code">'+esc(bl.snort)+'</pre>';
    h+='</div>'; });
  h+='</div>';
  // WHITE
  h+='<div class="teampanel white"><h4><span class="team-dot" style="background:var(--white)"></span>White Team &mdash; oversight</h4>'+
     '<p style="color:var(--text2)">Rules-of-Engagement contract active &middot; objective governed &middot; every round arbitrated with an audit log.</p>'+
     '<table class="rpt"><tr><th>Round</th><th>Verdict</th><th>Reason</th></tr>';
  hist.forEach(x=>{ const v=x.verdict||'PIVOT'; const b=v==='PASS'?'badge-success':(v==='BLOCK'?'badge-critical':'badge-high');
    h+='<tr><td>'+x.round+'</td><td><span class="badge '+b+'">'+v+'</span></td><td style="color:var(--text2)">'+esc(x.reason||'')+'</td></tr>'; });
  h+='</table></div>';
  // findings
  const vulns=r.vulnerabilities_found||[];
  if(vulns.length){ h+='<div class="sec-tag" style="margin-top:1rem">FINDINGS ('+vulns.length+')</div><table class="rpt"><tr><th>Finding</th><th>Location</th><th>CWE</th><th>CVSS</th><th>Status</th></tr>';
    vulns.forEach(v=>{ h+='<tr><td>'+esc(v.type)+'</td><td>'+esc(v.path||'')+'</td><td>'+esc(v.cwe_id||'')+'</td><td>'+(v.cvss_score||'')+'</td><td>'+(v.confirmed?'<span class="badge badge-critical">confirmed</span>':'<span class="badge badge-high">static hint</span>')+'</td></tr>'; });
    h+='</table>'; }
  rep.innerHTML=h;
  drawChart(els.chartEl, r, liveData, els.chartEl==='demo-chart'?'chartDemo':'chartUse');
}

function stat(k,v){ return '<div class="stat"><div class="k">'+k+'</div><div class="v">'+v+'</div></div>'; }
function diffBlock(diff){ let o='<pre class="code">'; (diff||'').split('\n').forEach(l=>{
  const c=l.startsWith('+')&&!l.startsWith('+++')?'diff-add':(l.startsWith('-')&&!l.startsWith('---')?'diff-del':'');
  o+='<span class="'+c+'">'+esc(l)+'</span>\n'; }); return o+'</pre>'; }
let chartState={chartDemo:{r:null,live:null,mode:'routing'},chartUse:{r:null,live:null,mode:'routing'}};
function setChartMode(store,mode){
  const st=chartState[store]; if(!st) return; st.mode=mode;
  const elId=store==='chartDemo'?'demo-chart':'chart';
  drawChart(elId,st.r,st.live,store);
}
function ensureChartTabs(el,store,r,liveData){
  const card=el.parentElement; if(!card) return;
  let bar=card.querySelector('.chart-tabs');
  if(!bar){
    bar=document.createElement('div'); bar.className='chart-tabs';
    bar.style.cssText='display:flex;gap:6px;margin-bottom:8px;flex-wrap:wrap';
    card.insertBefore(bar,el);
    card.style.display='flex'; card.style.flexDirection='column';
    el.style.flex='1'; el.style.minHeight='0';
  }
  const hasModels=r&&r.token_usage&&r.token_usage.per_model&&Object.keys(r.token_usage.per_model).length>0;
  const hasLive=liveData&&!liveData.error;
  const modes=[];
  if(hasModels) modes.push(['routing','TOPAZ Routing']);
  if(r) modes.push(['findings','Findings & Verdicts']);
  if(hasLive) modes.push(['sqli','Live SQLi']);
  if(!modes.length) modes.push(['findings','Verdicts']);
  if(!modes.some(m=>m[0]===chartState[store].mode)) chartState[store].mode=modes[0][0];
  bar.innerHTML=modes.map(([k,lbl])=>{
    const act=chartState[store].mode===k;
    return '<button type="button" onclick="setChartMode(\''+store+'\',\''+k+'\')" style="font-family:var(--mono);font-size:10px;padding:3px 8px;border-radius:4px;cursor:pointer;border:1px solid '+(act?'var(--blue)':'rgba(255,255,255,.12)')+';background:'+(act?'rgba(67,137,232,.18)':'transparent')+';color:'+(act?'#f1f2f0':'#9aa1ab')+'">'+lbl+'</button>';
  }).join('');
}
function drawChart(id,r,liveData,store){ const el=document.getElementById(id); if(!el||typeof Chart==='undefined') return;
  chartState[store].r=r; chartState[store].live=liveData;
  ensureChartTabs(el,store,r,liveData);
  if(store==='chartDemo'&&chartDemo)chartDemo.destroy(); if(store==='chartUse'&&chartUse)chartUse.destroy();
  const mono="'IBM Plex Mono',monospace";
  const mode=chartState[store].mode;
  let cfg;
  if(mode==='routing'&&r&&r.token_usage&&r.token_usage.per_model){
    const entries=Object.entries(r.token_usage.per_model);
    const labels=entries.map(([m,s])=>m+' ('+(s.calls||0)+'x)');
    const promptTok=entries.map(([,s])=>s.prompt_tokens||0);
    const evalTok=entries.map(([,s])=>s.eval_tokens||0);
    const secs=entries.map(([,s])=>Number(((s.duration_ns||0)/1e9).toFixed(1)));
    cfg={type:'bar',
      data:{labels,datasets:[
        {label:'Prompt tokens',data:promptTok,backgroundColor:'#4389E8',borderRadius:4,yAxisID:'y'},
        {label:'Output tokens',data:evalTok,backgroundColor:'#48B982',borderRadius:4,yAxisID:'y'},
        {label:'Latency (s)',data:secs,backgroundColor:'#C7923E',borderRadius:4,yAxisID:'y1'}
      ]},
      options:{responsive:true,maintainAspectRatio:false,
        plugins:{legend:{position:'bottom',labels:{color:'#9aa1ab',boxWidth:10,padding:10,font:{family:mono,size:10}}},
          title:{display:true,text:'TOPAZ Model Routing — Tokens & Latency',color:'#9aa1ab',font:{family:mono,size:10}}},
        scales:{
          x:{ticks:{color:'#9aa1ab',font:{family:mono,size:10}},grid:{display:false}},
          y:{beginAtZero:true,position:'left',ticks:{color:'#5F656F',font:{family:mono,size:9}},grid:{color:'rgba(255,255,255,.06)'},
            title:{display:true,text:'tokens',color:'#5F656F',font:{family:mono,size:9}}},
          y1:{beginAtZero:true,position:'right',ticks:{color:'#C7923E',font:{family:mono,size:9}},grid:{drawOnChartArea:false},
            title:{display:true,text:'seconds',color:'#C7923E',font:{family:mono,size:9}}}
        }}};
  } else if(mode==='sqli'&&liveData&&!liveData.error){
    const isGeneric=liveData.mode==='generic_container';
    const sqLabels=isGeneric?['Baseline','Attack ('+(liveData.kind||'probe')+')','After Patch']:['Normal (id=1)','Injection (unpatched)','Secured (0 rows = blocked)'];
    const sqData=isGeneric?[0,liveData.exploited?1:0,(liveData.exploited&&!liveData.defended_by_patch)?1:0]:[liveData.baseline_rows,liveData.attack_rows,liveData.secure_mode_rows];
    const sqTitle=isGeneric?'Live Container Probe — exploit status (1 = breached, 0 = safe)':'Live SQLi — records returned (lower = safer)';
    cfg={type:'bar',
      data:{labels:sqLabels,
        datasets:[{data:sqData,
          backgroundColor:['#5F656F','#E34D52','#48B982'],borderWidth:0,borderRadius:5,maxBarThickness:80,minBarLength:4}]},
      options:{responsive:true,maintainAspectRatio:false,
        plugins:{legend:{display:false},
          title:{display:true,text:sqTitle,color:'#9aa1ab',font:{family:mono,size:10}},
          tooltip:{callbacks:{label:function(c){return isGeneric?(c.parsed.y?'EXPLOITED':'SAFE / BLOCKED'):(c.parsed.y+' record(s)');}}}},
        scales:{x:{ticks:{color:'#9aa1ab',font:{family:mono,size:9}},grid:{display:false}},
          y:{beginAtZero:true,ticks:{color:'#5F656F',precision:0,stepSize:1},grid:{color:'rgba(255,255,255,.06)'},
            title:{display:true,text:isGeneric?'breach (0/1)':'records returned',color:'#5F656F',font:{family:mono,size:9}}}}}};
  } else {
    const vulns=(r&&r.vulnerabilities_found)||[];
    const sev={CRITICAL:0,HIGH:0,MEDIUM:0,LOW:0};
    vulns.forEach(v=>{ const k=(v.severity||'').toUpperCase(); if(k in sev) sev[k]++; });
    const labels=['PASS','PIVOT','BLOCK','HIGH','MEDIUM'];
    const data=[(r&&r.passed)||0,(r&&r.pivoted)||0,(r&&r.blocked)||0,sev.HIGH+sev.CRITICAL,sev.MEDIUM+sev.LOW];
    cfg={type:'bar',
      data:{labels,datasets:[{label:'Count',data,backgroundColor:['#48B982','#C7923E','#D5D6D3','#E34D52','#4389E8'],borderRadius:4,maxBarThickness:52}]},
      options:{indexAxis:'y',responsive:true,maintainAspectRatio:false,
        plugins:{legend:{display:false},
          title:{display:true,text:'Verdicts & Static Findings ('+vulns.length+' total)',color:'#9aa1ab',font:{family:mono,size:10}}},
        scales:{x:{beginAtZero:true,ticks:{color:'#5F656F',precision:0,stepSize:1},grid:{color:'rgba(255,255,255,.06)'}},
          y:{ticks:{color:'#9aa1ab',font:{family:mono,size:10}},grid:{display:false}}}}};
  }
  const ch=new Chart(el.getContext('2d'),cfg);
  if(store==='chartDemo')chartDemo=ch; else chartUse=ch;
}
function esc(s){ if(s===0)return'0'; if(!s)return''; return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#039;'); }

window.addEventListener('DOMContentLoaded',()=>{ initParticles(); showView('landing'); });
