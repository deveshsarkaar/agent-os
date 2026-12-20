/* Propvance IT Solutions dashboard — all values come from the backend */
(function(){
  'use strict';
  var DEPT_SPECS = [
    {key:'calling', name:'Calling Agents', short:'Calling', cls:'blue', icon:'phone'},
    {key:'outreach', name:'Outreach Agents', short:'Outreach', cls:'sky', icon:'send'},
    {key:'sales', name:'Sales Agents', short:'Sales', cls:'orange', icon:'chart'},
    {key:'lead_research', name:'Lead Research Agents', short:'Lead Research', cls:'indigo', icon:'users'},
    {key:'content', name:'Content Creation', short:'Content Creation', cls:'red', icon:'video'}
  ];
  var FALLBACK_COMPANY = {name:'Propvance IT Solutions Pvt. Ltd.', brand_name:'Propvance', tagline:'Your Growth Partner in the Digital Era', owner_name:'Devesh', initials:'DJ', pack_key:'it_services', industry_label:'IT Solutions', location:'', logo_url:'/assets/propvance-logo.jpg'};
  var S = {company:Object.assign({},FALLBACK_COMPANY), departments:[], agents:[], overview:null, pending:[], kpis:{}, days:30, integrations:null};

  function $(id){ return document.getElementById(id); }
  function esc(v){ return String(v == null ? '' : v).replace(/[&<>"']/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
  function toast(msg){ var t=$('pcToast'); t.textContent=msg; t.classList.remove('hidden'); clearTimeout(toast._t); toast._t=setTimeout(function(){ t.classList.add('hidden'); }, 2600); }
  function initials(name){ return String(name||'NA').trim().split(/\s+/).slice(0,2).map(function(x){ return x[0]||''; }).join('').toUpperCase(); }
  function firstWord(name){ return String(name||'').trim().split(/\s+/)[0] || 'there'; }
  function colorFor(seed){ var cols=['#2563eb','#0ea5e9','#7c3aed','#f97316','#059669','#db2777','#4f46e5','#0891b2']; var n=0; for(var i=0;i<String(seed).length;i++) n=(n*31+String(seed).charCodeAt(i))%9973; return cols[n%cols.length]; }
  function num(v){ return typeof v === 'number' && isFinite(v) ? v : null; }
  function pct(v){ var n=num(v); if(n===null) return ''; return (n>0?'+':'') + (Math.round(n*10)/10) + '%'; }
  function inr(v, currency){ var n=num(v); if(n===null) return '—'; var cur=(currency||'INR').toUpperCase(); var sym=cur==='INR'?'₹':cur==='USD'?'$':cur==='GBP'?'£':'€'; if(cur==='INR'){ if(Math.abs(n)>=10000000) return sym+(n/10000000).toFixed(1).replace(/\.0$/,'')+'Cr'; if(Math.abs(n)>=100000) return sym+(n/100000).toFixed(1).replace(/\.0$/,'')+'L'; if(Math.abs(n)>=1000) return sym+(n/1000).toFixed(1).replace(/\.0$/,'')+'K'; return sym+Math.round(n).toLocaleString('en-IN'); } return sym+(Math.round(n*100)/100).toLocaleString('en-US'); }
  function ago(v, createdAt){ if(num(v)!==null){ var m=num(v); if(m<1) return 'just now'; if(m<60) return m+' min ago'; if(m<1440) return Math.round(m/60)+' hr ago'; return Math.round(m/1440)+' d ago'; } if(!createdAt) return ''; var d=new Date(createdAt); if(isNaN(d.getTime())) return ''; var diff=Math.max(0,Math.round((Date.now()-d.getTime())/60000)); return ago(diff); }
  function icon(name){
    var p={phone:'M5 4h4l2 5-2.5 1.5a14 14 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2.2 2A16 16 0 0 1 3 6.2 2 2 0 0 1 5 4Z', send:'M21 3 3 10l7 3 3 7zM10 13l11-10', chart:'M4 20V10M10 20V4M16 20v-7M22 20H2', users:'M8 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7ZM16 12a3 3 0 1 0 0-6M2.5 20a5.5 5.5 0 0 1 11 0M13.5 20a5 5 0 0 1 8-4', video:'M3 6h12v12H3zM15 10l6-3v10l-6-3z'};
    return '<svg viewBox="0 0 24 24"><path d="'+(p[name]||p.users)+'"/></svg>';
  }
  async function getJSON(url){ var r=await fetch(url,{headers:{'Accept':'application/json'}}); if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); }

  function mergeCompany(c){
    c=c||{}; var out=Object.assign({},FALLBACK_COMPANY);
    Object.keys(c).forEach(function(k){ if(c[k]!==null && c[k]!==undefined && c[k]!=='') out[k]=c[k]; });
    return out;
  }
  function applyCompany(){
    var c=S.company;
    $('pcOwner').textContent=firstWord(c.owner_name||'Devesh');
    $('pcAvatar').textContent=(c.initials||initials(c.owner_name||'Devesh')).slice(0,3);
    document.title=(c.brand_name||'Propvance')+' · IT Solutions';
  }
  function deptRecords(){
    var byKey={}; S.departments.forEach(function(d){ byKey[d.key||d.id]=d; });
    return DEPT_SPECS.map(function(spec){ var d=byKey[spec.key]||{}; var fallbackCount=S.agents.filter(function(a){ return a.department===spec.key; }).length; var count=num(d.count); if(count===null) count=fallbackCount; return Object.assign({},spec,{count:count, online:num(d.online), working:num(d.working), apiName:d.name}); });
  }
  function renderDepartments(){
    var recs=deptRecords();
    $('pcDeptRow').innerHTML=recs.map(function(d){
      var chip = (d.online!==null && d.online>0) ? '<span class="pc-dept-chip">'+d.online+' online</span>' : (d.working!==null && d.working>0 ? '<span class="pc-dept-chip neutral">'+d.working+' working</span>' : '');
      return '<button class="pc-dept '+d.cls+'" data-dept="'+esc(d.key)+'" type="button"><span class="pc-dept-ico">'+icon(d.icon)+'</span><span class="pc-dept-name">'+esc(d.name)+'</span><span class="pc-dept-foot"><b class="pc-dept-count">'+d.count+'</b>'+chip+'</span></button>';
    }).join('');
    $('pcTeamChips').innerHTML=recs.map(function(d){ return '<button class="pc-team-chip" data-dept="'+esc(d.key)+'" type="button"><i></i>'+esc(d.short)+'</button>'; }).join('');
  }
  function drawSpark(svg, vals, orange){
    svg.innerHTML='';
    var arr=(vals||[]).map(function(v){ return num(v)===null?0:v; });
    if(!arr.length) arr=[0,0,0,0,0,0,0];
    if(arr.length===1) arr=[arr[0],arr[0],arr[0]];
    var w=220,h=54,pad=6,min=Math.min.apply(null,arr),max=Math.max.apply(null,arr),span=(max-min)||1;
    var pts=arr.map(function(v,i){ var x=pad+(w-2*pad)*(i/(arr.length-1)); var y=h-pad-((v-min)/span)*(h-2*pad-6); return [x,y]; });
    var d=pts.map(function(p,i){ return (i?'L':'M')+p[0].toFixed(1)+' '+p[1].toFixed(1); }).join(' ');
    var grad=orange?'OrangeFill':'BlueFill';
    var gcol=orange?'#f97316':'#2563eb';
    var ns='http://www.w3.org/2000/svg';
    var defs=document.createElementNS(ns,'defs'); var lg=document.createElementNS(ns,'linearGradient'); lg.setAttribute('id',grad); lg.setAttribute('x1','0');lg.setAttribute('y1','0');lg.setAttribute('x2','0');lg.setAttribute('y2','1');
    [['0',gcol,'.35'],['1',gcol,'0']].forEach(function(s){ var st=document.createElementNS(ns,'stop'); st.setAttribute('offset',s[0]); st.setAttribute('stop-color',s[1]); st.setAttribute('stop-opacity',s[2]); lg.appendChild(st); }); defs.appendChild(lg); svg.appendChild(defs);
    var area=document.createElementNS(ns,'path'); area.setAttribute('class','area'); area.setAttribute('d',d+' L '+(w-pad)+' '+h+' L '+pad+' '+h+' Z'); svg.appendChild(area);
    var line=document.createElementNS(ns,'path'); line.setAttribute('class','line'); line.setAttribute('d',d); svg.appendChild(line);
    var last=pts[pts.length-1]; var c=document.createElementNS(ns,'circle'); c.setAttribute('cx',last[0]); c.setAttribute('cy',last[1]); c.setAttribute('r','3'); svg.appendChild(c);
  }
  function renderBusiness(){
    var b=(S.overview && S.overview.business) || {};
    var revenue=num(b.revenue_amount), leads=num(b.leads_total);
    if(leads===null && num(S.kpis.leads_today)!==null) leads=num(S.kpis.leads_today);
    $('pcRevenue').textContent=inr(revenue,b.revenue_currency);
    $('pcLeads').textContent=leads===null?'—':leads.toLocaleString('en-IN');
    var rt=$('pcRevenueTrend'), lt=$('pcLeadsTrend');
    rt.textContent=pct(b.revenue_growth_pct); rt.classList.toggle('neg', num(b.revenue_growth_pct)!==null && b.revenue_growth_pct<0);
    lt.textContent=pct(b.leads_growth_pct); lt.classList.toggle('neg', num(b.leads_growth_pct)!==null && b.leads_growth_pct<0);
    var days=(b.leads_by_day||[]).map(function(d){ return d.count; });
    drawSpark($('pcLeadsSpark'),days,true);
    drawSpark($('pcRevenueSpark'), b.revenue_by_day ? b.revenue_by_day.map(function(d){return d.amount!=null?d.amount:d.count;}) : [], false);
  }
  function renderCampaigns(){
    var c=(S.overview && S.overview.campaigns) || {};
    var active=num(c.active_count)||0, running=num(c.running_count)||0;
    $('pcCampaignCount').textContent=active;
    $('pcCampaignSub').textContent=running ? (running+' Running Now') : (active ? 'Active' : 'No active campaigns yet');
    var deg = active>0 ? Math.min(360,Math.round((running||0)/active*360)) : 0;
    $('pcCampaignRing').style.setProperty('--pc-progress',deg+'deg');
  }
  function moduleFor(kind,title,dept){
    var t=String(kind||title||'').toLowerCase();
    if(t.indexOf('lead')>=0) return ['lead','👤','lead_research'];
    if(t.indexOf('outreach')>=0 || t.indexOf('campaign')>=0) return ['outreach','✉','outreach'];
    if(t.indexOf('sales')>=0 || t.indexOf('deal')>=0 || t.indexOf('won')>=0) return ['sales','📈','sales'];
    if(t.indexOf('call')>=0) return ['calling','☎','calling'];
    if(t.indexOf('content')>=0 || t.indexOf('post')>=0 || t.indexOf('reel')>=0) return ['content','▶','content'];
    return ['', '•', dept||'general'];
  }
  function renderActivity(){
    var list=(S.overview && S.overview.recent_activity) || [];
    var el=$('pcActivityList');
    if(!list.length){ el.innerHTML='<li class="pc-empty">No activity yet. New leads and agent work will show here.</li>'; return; }
    el.innerHTML=list.slice(0,5).map(function(a){ var m=moduleFor(a.kind,a.title,a.department); var tag=String(a.department||m[2]||'').replace(/_/g,' '); return '<li><span class="pc-act-icon '+m[0]+'">'+m[1]+'</span><span class="pc-act-text"><b>'+esc(a.title||'Activity')+'</b></span><span class="pc-act-ago">'+esc(ago(a.ago_minutes,a.created_at))+'</span><span class="pc-act-tag '+m[0]+'">'+esc(tag)+'</span></li>'; }).join('');
  }
  function setBell(){
    var n=num(S.kpis.approvals_waiting); if(n===null) n=S.pending.length;
    var b=$('pcBellCount'); if(n>0){ b.textContent=n>99?'99+':String(n); b.classList.remove('hidden'); } else { b.classList.add('hidden'); }
  }
  async function loadOverview(days){
    S.days=days||S.days;
    try{ S.overview=await getJSON('/api/company/overview?days='+S.days); }catch(e){ S.overview=S.overview||null; }
    if(S.overview){
      S.company=mergeCompany(S.overview.company||S.company);
      if(Array.isArray(S.overview.departments) && S.overview.departments.length) S.departments=S.overview.departments;
    }
    applyCompany(); renderDepartments(); renderBusiness(); renderCampaigns(); renderActivity(); setBell();
  }
  async function boot(){
    var results=await Promise.allSettled([getJSON('/api/bootstrap'),getJSON('/api/kpis'),getJSON('/api/health')]);
    if(results[0].status==='fulfilled'){ var b=results[0].value; S.agents=b.agents||[]; S.pending=b.pending||[]; if(b.company) S.company=mergeCompany(b.company); if(Array.isArray(b.departments)) S.departments=b.departments; }
    if(results[1].status==='fulfilled') S.kpis=results[1].value||{};
    $('pcLiveText').textContent=results[2].status==='fulfilled' ? 'All Systems Online' : 'Reconnecting';
    await loadOverview(30);
    if(!S.overview){ renderFallbackActivity(); }
    var deptList=$('pcDeptList'); if(deptList) deptList.innerHTML='';
  }
  function renderFallbackActivity(){
    var el=$('pcActivityList');
    if(S.pending.length){ el.innerHTML=S.pending.slice(0,3).map(function(p){ var l=p.leads||{}; return '<li><span class="pc-act-icon lead">👤</span><span class="pc-act-text"><b>'+esc(l.name||'Lead')+' waiting for approval</b></span><span class="pc-act-ago">pending</span><span class="pc-act-tag">'+esc(l.channel||'outreach')+'</span></li>'; }).join(''); }
    else el.innerHTML='<li class="pc-empty">No activity yet. New leads and agent work will show here.</li>';
  }

  /* drawer */
  function openDrawer(title,html){ $('pcDrawerTitle').innerHTML=title; $('pcDrawerBody').innerHTML=html; $('pcDrawer').classList.remove('hidden'); $('pcDrawerBackdrop').classList.remove('hidden'); }
  function closeDrawer(){ $('pcDrawer').classList.add('hidden'); $('pcDrawerBackdrop').classList.add('hidden'); }
  function agentsFor(dept){ return S.agents.filter(function(a){ return a.department===dept; }); }
  function agentIdNum(a){ var id=String(a&&a.id||'').replace(/\D/g,''); return parseInt(id,10)||null; }
  function openAgent(agent){
    if(!agent) return;
    var id=agentIdNum(agent); var color=colorFor(agent.department+agent.name);
    var skills=(agent.skills||[]).map(function(s){ return '<span class="pc-tag">'+esc(String(s).trim())+'</span>'; }).join('');
    var tools=(agent.tools||[]).map(function(t){ return '<span class="pc-tag grey">'+esc(t)+'</span>'; }).join('');
    var html='<div class="pc-detail-top"><div class="pc-detail-avatar" style="background:'+color+'">'+esc(initials(agent.name))+'</div><div><h3>'+esc(agent.name)+'</h3><p>'+esc(agent.role||'AI specialist')+' · '+esc(String(agent.department||'').replace(/_/g,' '))+'</p></div></div>'
      +'<div class="pc-tagrow"><span class="pc-tag green">'+esc(agent.status||'ready')+'</span><span class="pc-tag grey">'+esc(agent.current_task||'Waiting for work')+'</span></div>'
      +'<h4>Skills</h4><div class="pc-tagrow">'+(skills||'<span class="pc-tag grey">General assistant</span>')+'</div>'
      +'<h4>Tools</h4><div class="pc-tagrow">'+(tools||'<span class="pc-tag grey">No tools connected yet</span>')+'</div>'
      +'<h4>Ask this agent</h4><form class="pc-ask" id="pcAskForm"><input id="pcAskInput" placeholder="Ask in Hindi or English..." autocomplete="off"/><button class="pc-btn" type="submit">Ask</button></form><div id="pcAskOut"></div>';
    openDrawer('<div><h3>'+esc(agent.name)+'</h3><p>'+esc(agent.role||'AI agent')+'</p></div>',html);
    var f=$('pcAskForm'); if(f) f.addEventListener('submit', async function(ev){ ev.preventDefault(); var text=($('pcAskInput').value||'').trim(); if(!text) return; if(!id){ $('pcAskOut').innerHTML='<div class="pc-result err">This agent has no saved id yet.</div>'; return; } $('pcAskOut').innerHTML='<div class="pc-answer">Soch rahi hoon…</div>'; try{ var res=await fetch('/api/agents/'+id+'/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:text,language:''})}); var data=await res.json(); if(!res.ok) throw new Error(data.detail||('HTTP '+res.status)); $('pcAskOut').innerHTML='<div class="pc-answer">'+esc(data.answer||'No answer returned.')+'</div>'; if(data.audio_base64){ try{ var audio=new Audio('data:'+(data.audio_mime||'audio/wav')+';base64,'+data.audio_base64); audio.play().catch(function(){}); }catch(e){} } }catch(e){ $('pcAskOut').innerHTML='<div class="pc-result err">'+esc(e.message||'Agent did not answer')+'</div>'; } });
  }
  async function loadIntegrations(){
    if(S.integrations) return S.integrations;
    try{ var data=await getJSON('/api/integrations'); S.integrations=data; return data; }catch(e){ return null; }
  }
  async function openDept(key){
    var spec=DEPT_SPECS.filter(function(d){ return d.key===key; })[0] || {name:key,short:key};
    var list=agentsFor(key);
    var html='<div class="pc-tagrow" style="margin-bottom:12px"><span class="pc-tag">'+list.length+' agents</span><span class="pc-tag grey">Live team roster</span></div>';
    html+= list.length ? '<div class="pc-agent-grid">'+list.map(function(a){ return '<button class="pc-agent-mini" data-agent="'+esc(a.id)+'"><span class="pc-sr-avatar" style="background:'+colorFor(a.department+a.name)+'">'+esc(initials(a.name))+'</span><span><b>'+esc(a.name)+'</b><span>'+esc(a.role||'AI agent')+'</span></span></button>'; }).join('')+'</div>' : '<p class="pc-form-note">No agents seeded in this department yet.</p>';
    html+='<h4>Connectors &amp; tools</h4><div id="pcDeptInt"><p class="pc-form-note">Loading catalogue…</p></div>';
    openDrawer('<div><h3>'+esc(spec.name)+'</h3><p>'+esc(spec.short)+' department</p></div>',html);
    var data=await loadIntegrations(); var box=$('pcDeptInt'); if(!box) return;
    var items=[]; if(data){ if(Array.isArray(data)) items=data; else if(Array.isArray(data.integrations)) items=data.integrations; else if(data.departments && Array.isArray(data.departments[key])) items=data.departments[key]; }
    items=items.filter(function(x){ return !x.department || x.department===key; });
    if(!items.length){ box.innerHTML='<p class="pc-form-note">Connector catalogue backend abhi deploy ho raha hai. Jab aayega, yahan asli supported tools dikhenge.</p>'; return; }
    box.innerHTML=items.map(function(it){ return '<div class="pc-int-item"><span class="pc-act-icon">'+icon(it.kind==='mcp'?'users':'send')+'</span><span><b>'+esc(it.name||it.key)+'</b><span>'+esc(it.kind||'connector')+(it.website?' · '+esc(it.website):'')+'</span></span><em class="'+(it.implemented||it.connected?'on':'')+'">'+(it.connected?'Connected':it.implemented?'Adapter ready':'Needs API key')+'</em></div>'; }).join('');
  }
  async function openTeam(){
    var recs=deptRecords(); var html='';
    recs.forEach(function(d){ var list=agentsFor(d.key); if(!list.length) return; html+='<h4>'+esc(d.name)+' · '+list.length+'</h4><div class="pc-agent-grid">'+list.map(function(a){ return '<button class="pc-agent-mini" data-agent="'+esc(a.id)+'"><span class="pc-sr-avatar" style="background:'+colorFor(a.department+a.name)+'">'+esc(initials(a.name))+'</span><span><b>'+esc(a.name)+'</b><span>'+esc(a.role||'AI agent')+'</span></span></button>'; }).join('')+'</div>'; });
    if(!html) html='<p class="pc-form-note">Team roster backend se load hoti hai; abhi koi agent nahi mila.</p>';
    openDrawer('<div><h3>Team Management</h3><p>'+S.agents.length+' AI specialists across '+recs.length+' departments</p></div>',html);
  }
  function openOutreach(){
    var list=agentsFor('outreach');
    var opts=list.map(function(a){ return '<option value="'+esc(a.id)+'">'+esc(a.name)+' — '+esc(a.role||'Outreach agent')+'</option>'; }).join('');
    var html='<p class="pc-form-note">Ek asli outreach run backend me queue karo. Message approval ke bina send nahi hoga.</p>'
      +'<form id="pcOutreachForm" style="margin-top:12px">'
      +'<div class="pc-field"><label>Outreach agent</label><select id="pcOutAgent">'+(opts||'<option value="">No outreach agent seeded</option>')+'</select></div>'
      +'<div class="pc-field"><label>Channel</label><select id="pcOutChannel"><option value="whatsapp">WhatsApp</option><option value="email">Email</option><option value="linkedin">LinkedIn</option><option value="instagram">Instagram</option></select></div>'
      +'<div class="pc-field"><label>Lead name</label><input id="pcOutName" required placeholder="e.g. Rohan Mehta"/></div>'
      +'<div class="pc-field"><label>Phone / email / handle</label><input id="pcOutContact" required placeholder="+91 98... or name@company.com"/></div>'
      +'<div class="pc-field"><label>What should the agent say?</label><textarea id="pcOutMsg" rows="3" placeholder="Short context or offer for this lead"></textarea></div>'
      +'<div class="pc-row-actions"><button class="pc-btn" type="submit">Queue outreach run</button><button class="pc-btn ghost" type="button" id="pcOutCancel">Cancel</button></div></form><div id="pcOutResult"></div>';
    openDrawer('<div><h3>Send Outreach</h3><p>Real workflow run · tenant scoped</p></div>',html);
    var cancel=$('pcOutCancel'); if(cancel) cancel.onclick=closeDrawer;
    $('pcOutreachForm').addEventListener('submit', async function(ev){ ev.preventDefault(); var name=$('pcOutName').value.trim(), contact=$('pcOutContact').value.trim(), msg=$('pcOutMsg').value.trim(), channel=$('pcOutChannel').value; if(!name||!contact) return; var out=$('pcOutResult'); out.innerHTML='<div class="pc-result">Queueing…</div>'; try{ var lead={name:name,phone:channel==='whatsapp'?contact:'',email:channel==='email'?contact:'',handle:channel!=='whatsapp'&&channel!=='email'?contact:'',message:msg,channel:channel,source:'dashboard',department:'outreach'}; var res=await fetch('/api/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({lead:lead,thread_id:'pc-'+Date.now()+'-'+Math.random().toString(36).slice(2,8)})}); var data=await res.json(); if(!res.ok) throw new Error(data.detail||('HTTP '+res.status)); out.innerHTML='<div class="pc-result">Outreach run queued. Run #'+esc(data.run_id)+' · status '+esc(data.status||'queued')+'. Approval ke baad hi send hoga.</div>'; loadOverview(S.days); }catch(e){ out.innerHTML='<div class="pc-result err">'+esc(e.message||'Could not queue run')+'</div>'; } });
  }
  async function openReports(){
    openDrawer('<div><h3>Reports</h3><p>Last '+S.days+' days · live tenant data</p></div>','<div id="pcReportBody"><p class="pc-form-note">Loading…</p></div>');
    var body=$('pcReportBody'); try{
      var data=await getJSON('/api/reports/summary?days='+S.days); var t=data.totals||data; var leads=num(t.leads); var replies=num(t.replies); var visits=num(t.visits); var meetings=num(t.meetings); var appr=num(t.approvals_pending); var cpl=num(t.cost_per_lead);
      var html='<div class="pc-report-grid"><div class="pc-report-stat"><span>Total leads</span><b>'+(leads===null?'—':leads)+'</b></div><div class="pc-report-stat"><span>Replies</span><b>'+(replies===null?'—':replies)+'</b></div><div class="pc-report-stat"><span>Meetings</span><b>'+(meetings===null?'—':meetings)+'</b></div><div class="pc-report-stat"><span>Approvals pending</span><b>'+(appr===null?'—':appr)+'</b></div></div>';
      html+='<p class="pc-form-note">Jo metric backend track nahi karta woh dash rehta hai, zero nahi. '+(visits!==null?'Visits: '+visits+'. ':'')+(cpl!==null?'Cost per lead: ₹'+cpl+'. ':'')+'</p>';
      try{ var top=await getJSON('/api/reports/top-services?days='+S.days); var rows=top.services||top.rows||top.items||[]; if(!Array.isArray(rows)&&top.departments) rows=top.departments; if(Array.isArray(rows)&&rows.length){ html+='<h4>Top services</h4>'+rows.map(function(r){ return '<div class="pc-int-item"><b>'+esc(r.name||r.department_key||'Service')+'</b><em>'+esc(r.count==null?'—':r.count)+'</em></div>'; }).join(''); } }catch(e){}
      body.innerHTML=html;
    }catch(e){ body.innerHTML='<div class="pc-result err">Reports API did not answer: '+esc(e.message)+'</div>'; }
  }
  function openCampaigns(){
    var c=(S.overview && S.overview.campaigns) || {}; var items=c.items||[];
    var html= items.length ? items.map(function(it){ return '<div class="pc-int-item"><span><b>'+esc(it.name||it.title||'Campaign')+'</b><span>'+esc(it.channel||'')+' · '+esc(it.status||'')+' · sent '+esc(it.sent==null?0:it.sent)+' · replied '+esc(it.replied==null?0:it.replied)+'</span></span></div>'; }).join('') : '<p class="pc-form-note">Abhi koi active campaign DB me nahi hai. Pehla outreach run queue karne ke baad yahan asli campaign dikhega.</p>';
    html+='<div class="pc-row-actions"><button class="pc-btn" type="button" id="pcCampNew">Send outreach</button></div>';
    openDrawer('<div><h3>Active Campaigns</h3><p>'+(num(c.running_count)||0)+' running · '+(num(c.active_count)||0)+' active</p></div>',html);
    var b=$('pcCampNew'); if(b) b.onclick=openOutreach;
  }
  async function openTools(){
    openDrawer('<div><h3>Tools &amp; Connectors</h3><p>Department-wise integration catalogue</p></div>','<div id="pcToolsBody"><p class="pc-form-note">Loading…</p></div>');
    var body=$('pcToolsBody'); var data=await loadIntegrations(); if(!body) return;
    var all=[]; if(data){ if(Array.isArray(data)) all=data; else if(Array.isArray(data.integrations)) all=data.integrations; else if(data.departments){ Object.keys(data.departments).forEach(function(k){ (data.departments[k]||[]).forEach(function(x){ if(!x.department) x.department=k; all.push(x); }); }); } }
    if(!all.length){ body.innerHTML='<div class="pc-result err">Integrations catalogue API abhi live nahi hui. Backend deploy hone par yahan supported tools dikhenge.</div>'; return; }
    var html=''; DEPT_SPECS.forEach(function(spec){ var arr=all.filter(function(x){ return x.department===spec.key; }); if(!arr.length) return; html+='<h4>'+esc(spec.short)+' · '+arr.length+'</h4>'+arr.map(function(it){ return '<div class="pc-int-item"><span class="pc-act-icon">'+icon('send')+'</span><span><b>'+esc(it.name||it.key)+'</b><span>'+esc(it.kind||'connector')+'</span></span><em class="'+(it.connected?'on':'')+'">'+(it.connected?'Connected':it.implemented?'Adapter ready':'Needs API key')+'</em></div>'; }).join(''); });
    body.innerHTML=html||'<p class="pc-form-note">Catalogue empty.</p>';
  }
  function openSettings(){
    var c=S.company; openDrawer('<div><h3>Settings</h3><p>Company profile &amp; workspace</p></div>','<div class="pc-detail-top"><div class="pc-detail-avatar">'+esc((c.initials||'P').slice(0,3))+'</div><div><h3>'+esc(c.name)+'</h3><p>'+esc(c.industry_label||'IT Solutions')+'</p></div></div><dl class="pc-kv"><dt>Brand</dt><dd>'+esc(c.brand_name)+'</dd><dt>Tagline</dt><dd>'+esc(c.tagline)+'</dd><dt>Owner</dt><dd>'+esc(c.owner_name||'')+'</dd><dt>Location</dt><dd>'+esc(c.location||'—')+'</dd><dt>Industry pack</dt><dd>'+esc(c.pack_key||'—')+'</dd></dl><p class="pc-form-note">Brand aur owner profile backend tenant se aate hain. API keys sirf server-side secure storage me daali jaayengi, chat me kabhi nahi.</p>');
  }
  async function openApprovals(){
    var rows=S.pending||[]; var seen={}; rows=rows.filter(function(p){ var k=p.thread_id||p.run_id; if(seen[k]) return false; seen[k]=true; return true; });
    var html=rows.length ? rows.slice(0,40).map(function(p){ var l=p.leads||{}; return '<div class="pc-approval"><b>'+esc(l.name||l.company||'Lead')+'</b><p>'+esc(l.message||l.interest||'Outreach message awaiting approval')+(l.channel?' · '+esc(l.channel):'')+'</p><div class="pc-row-actions"><button class="pc-btn small" data-approve="'+esc(p.thread_id)+'">Approve</button><button class="pc-btn ghost small" data-reject="'+esc(p.thread_id)+'">Reject</button></div></div>'; }).join('') : '<p class="pc-form-note">Nothing waiting for your decision.</p>';
    openDrawer('<div><h3>Pending Approvals</h3><p>Work waiting on your decision</p></div>',html);
  }
  async function decide(threadId, decision, btn){
    try{ var r=await fetch('/api/approvals/'+encodeURIComponent(threadId)+'?decision='+decision,{method:'POST'}); var d=await r.json(); if(!r.ok) throw new Error(d.detail||('HTTP '+r.status)); toast('Approval '+decision+'d'); btn.closest('.pc-approval').style.opacity='.45'; var b2=await getJSON('/api/bootstrap'); S.pending=b2.pending||[]; S.agents=b2.agents||S.agents; setBell(); }catch(e){ toast(e.message||'Could not update approval'); }
  }

  /* search */
  function wireSearch(){
    var input=$('pcSearch'), box=$('pcSearchResults');
    function render(q){ q=(q||'').trim().toLowerCase(); if(!q){ box.classList.add('hidden'); box.innerHTML=''; return; } var found=S.agents.filter(function(a){ return ((a.name||'')+' '+(a.role||'')+' '+(a.department||'')+' '+(a.skills||[]).join(' ')).toLowerCase().indexOf(q)>=0; }).slice(0,8); box.innerHTML= found.length ? found.map(function(a){ return '<button class="pc-sr-item" data-agent="'+esc(a.id)+'"><span class="pc-sr-avatar" style="background:'+colorFor(a.department+a.name)+'">'+esc(initials(a.name))+'</span><span><b>'+esc(a.name)+'</b><span>'+esc(a.role||'')+' · '+esc(String(a.department||'').replace(/_/g,' '))+'</span></span></button>'; }).join('') : '<div style="padding:12px;font-size:11px;color:#7b879c">No agent matches "'+esc(q)+'"</div>'; box.classList.remove('hidden'); }
    input.addEventListener('input',function(){ render(input.value); });
    input.addEventListener('focus',function(){ if(input.value.trim()) render(input.value); });
    document.addEventListener('click',function(ev){ if(!ev.target.closest('.pc-search')) box.classList.add('hidden'); });
    document.addEventListener('keydown',function(ev){ if((ev.metaKey||ev.ctrlKey)&&ev.key.toLowerCase()==='k'){ ev.preventDefault(); input.focus(); input.select(); } if(ev.key==='Escape'){ box.classList.add('hidden'); closeDrawer(); } });
  }
  function nav(action){
    if(action==='dashboard'){ closeDrawer(); window.scrollTo({top:0,behavior:'smooth'}); }
    else if(action==='projects') openCampaigns();
    else if(action==='team') openTeam();
    else if(action==='outreach') openOutreach();
    else if(action==='reports') openReports();
    else if(action==='tools') openTools();
    else if(action==='settings') openSettings();
    closeMobileNav();
  }
  function closeMobileNav(){ var sb=$('pcSidebar'); if(sb) sb.classList.remove('open'); var sc=$('pcScrim'); if(sc) sc.classList.remove('on'); }
  function wire(){
    document.addEventListener('click',function(ev){
      var dept=ev.target.closest('[data-dept]'); if(dept){ ev.preventDefault(); ev.stopPropagation(); openDept(dept.getAttribute('data-dept')); return; }
      var ag=ev.target.closest('[data-agent]'); if(ag){ var id=ag.getAttribute('data-agent'); var a=S.agents.filter(function(x){ return String(x.id)===String(id); })[0]; if(a) openAgent(a); return; }
      var nv=ev.target.closest('[data-nav]'); if(nv){ nav(nv.getAttribute('data-nav')); return; }
      var qa=ev.target.closest('[data-action]'); if(qa){ nav(qa.getAttribute('data-action')); return; }
      var ap=ev.target.closest('[data-approve]'); if(ap){ decide(ap.getAttribute('data-approve'),'approve',ap); return; }
      var rj=ev.target.closest('[data-reject]'); if(rj){ decide(rj.getAttribute('data-reject'),'reject',rj); return; }
    });
    $('pcDrawerClose').onclick=closeDrawer; $('pcDrawerBackdrop').onclick=closeDrawer;
    $('pcBell').onclick=openApprovals; $('pcCampaignBtn').onclick=openCampaigns; $('pcLearnMore').onclick=openSettings;
    $('pcTeamZoom').onclick=openTeam; $('pcTeamVisual').addEventListener('keydown',function(ev){ if(ev.key==='Enter') openTeam(); });
    $('pcActivityAll').onclick=function(){ openDrawer('<div><h3>Recent Activity</h3><p>All recent events</p></div>', $('pcActivityList').innerHTML||'<p class="pc-form-note">No activity yet.</p>'); };
    $('pcUser').onclick=function(){ openAgent(S.agents[0]); };
    $('pcRange').onchange=function(){ loadOverview(parseInt(this.value,10)||30); };
    $('pcMenu').onclick=function(){ $('pcSidebar').classList.toggle('open'); $('pcScrim').classList.toggle('on'); };
    $('pcScrim').onclick=closeMobileNav;
    wireSearch();
  }
  document.addEventListener('DOMContentLoaded',function(){ wire(); boot().catch(function(e){ toast('Could not load dashboard data'); console.error(e); }); });
})();
