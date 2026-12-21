/* Propvance IT Solutions — office dashboard, live backend states only */
(function(){
  'use strict';
  var DEPT_SPECS = [
    {key:'lead_research', name:'Lead Research Team', short:'Lead Research', cls:'indigo', icon:'users', defaultTask:'Research high-fit IT services prospects for today.'},
    {key:'outreach', name:'Outreach Team', short:'Outreach', cls:'sky', icon:'send', defaultTask:'Draft personalised outreach for today\'s priority leads.'},
    {key:'sales', name:'Sales Team', short:'Sales', cls:'orange', icon:'chart', defaultTask:'Review open opportunities and prepare the next sales actions.'},
    {key:'calling', name:'Calling Team', short:'Calling', cls:'blue', icon:'phone', defaultTask:'Call the newest qualified leads and note outcomes.'},
    {key:'content', name:'Content Creation Team', short:'Content Creation', cls:'red', icon:'video', defaultTask:'Create this week\'s social content plan for Propvance.'}
  ];
  var SERVICES = {
    web:{title:'Web Development', desc:'Fast, responsive and conversion-ready websites for your business. Built to look sharp, load quickly and work on every screen.', tag:'Design + engineering'},
    app:{title:'App Development', desc:'Mobile and web applications built around your workflow — from customer-facing apps to internal operations tools.', tag:'iOS · Android · Web'},
    ai:{title:'AI & Automation', desc:'AI employees, chat assistants and automated workflows that handle repetitive work and keep operations moving 24x7.', tag:'AI workforce'},
    custom:{title:'Custom Software', desc:'CRMs, portals, dashboards and internal tools tailored to how your business actually runs.', tag:'Built for your workflow'},
    marketing:{title:'Digital Marketing', desc:'Campaigns, content and lead generation that compound — planned and executed with clear reporting.', tag:'Campaigns + content'},
    whatsapp:{title:'WhatsApp Solutions', desc:'WhatsApp Business API, automated replies, broadcast flows and notifications connected to your business systems.', tag:'Business API'}
  };
  var OUR_TEAMS = [
    {name:'Frontend Development Team', icon:'code', service:'web'},
    {name:'Backend Development Team', icon:'db', service:'app'},
    {name:'AI Developer Team', icon:'cpu', service:'ai'},
    {name:'Software Development Team', icon:'monitor', service:'custom'},
    {name:'Project Management Team', icon:'users', service:'marketing'}
  ];
  var FALLBACK_COMPANY = {name:'Propvance IT Solutions Pvt. Ltd.', brand_name:'Propvance', tagline:'Build. Automate. Grow with Propvance.', owner_name:'Devesh', initials:'DJ', pack_key:'it_services', industry_label:'IT Solutions', location:'', logo_url:'/assets/propvance-logo.jpg'};
  var S = {company:Object.assign({},FALLBACK_COMPANY), departments:[], agents:[], overview:null, workforce:null, pending:[], kpis:{}, days:30, integrations:null, polling:null};

  function $(id){ return document.getElementById(id); }
  function esc(v){ return String(v == null ? '' : v).replace(/[&<>"']/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
  function toast(msg){ var t=$('pcToast'); if(!t) return; t.textContent=msg; t.classList.remove('hidden'); clearTimeout(toast._t); toast._t=setTimeout(function(){ t.classList.add('hidden'); }, 3000); }
  function initials(name){ return String(name||'NA').trim().split(/\s+/).slice(0,2).map(function(x){ return x[0]||''; }).join('').toUpperCase(); }
  function firstWord(name){ return String(name||'').trim().split(/\s+/)[0] || 'there'; }
  function colorFor(seed){ var cols=['#2563eb','#0ea5e9','#7c3aed','#f97316','#059669','#db2777','#4f46e5','#0891b2']; var n=0; for(var i=0;i<String(seed).length;i++) n=(n*31+String(seed).charCodeAt(i))%9973; return cols[n%cols.length]; }
  function num(v){ return typeof v === 'number' && isFinite(v) ? v : null; }
  function pct(v){ var n=num(v); if(n===null) return ''; return (n>0?'+':'') + (Math.round(n*10)/10) + '%'; }
  function inr(v, currency){ var n=num(v); if(n===null) return '—'; var cur=(currency||'INR').toUpperCase(); var sym=cur==='INR'?'₹':cur==='USD'?'$':cur==='GBP'?'£':'€'; if(cur==='INR'){ if(Math.abs(n)>=10000000) return sym+(n/10000000).toFixed(1).replace(/\.0$/,'')+'Cr'; if(Math.abs(n)>=100000) return sym+(n/100000).toFixed(1).replace(/\.0$/,'')+'L'; if(Math.abs(n)>=1000) return sym+(n/1000).toFixed(1).replace(/\.0$/,'')+'K'; return sym+Math.round(n).toLocaleString('en-IN'); } return sym+(Math.round(n*100)/100).toLocaleString('en-US'); }
  function ago(v, createdAt){ if(num(v)!==null){ var m=num(v); if(m<1) return 'just now'; if(m<60) return m+' min ago'; if(m<1440) return Math.round(m/60)+' hr ago'; return Math.round(m/1440)+' d ago'; } if(!createdAt) return ''; var d=new Date(createdAt); if(isNaN(d.getTime())) return ''; var diff=Math.max(0,Math.round((Date.now()-d.getTime())/60000)); return ago(diff); }
  function icon(name){
    var p={phone:'M5 4h4l2 5-2.5 1.5a14 14 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2.2 2A16 16 0 0 1 3 6.2 2 2 0 0 1 5 4Z', send:'M21 3 3 10l7 3 3 7zM10 13l11-10', chart:'M4 20V10M10 20V4M16 20v-7M22 20H2', users:'M8 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7ZM16 12a3 3 0 1 0 0-6M2.5 20a5.5 5.5 0 0 1 11 0M13.5 20a5 5 0 0 1 8-4', video:'M3 6h12v12H3zM15 10l6-3v10l-6-3z', code:'M8 6 3 12l5 6M16 6l5 6-5 6M13 4l-2 16', db:'M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3ZM4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6'};
    var raw={cpu:'<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>', monitor:'<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>'};
    if(raw[name]) return '<svg viewBox="0 0 24 24">'+raw[name]+'</svg>';
    return '<svg viewBox="0 0 24 24"><path d="'+(p[name]||p.users)+'"/></svg>';
  }
  async function getJSON(url){ var r=await fetch(url,{headers:{'Accept':'application/json'}}); if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); }
  function mergeCompany(c){
    c=c||{}; var out=Object.assign({},FALLBACK_COMPANY);
    Object.keys(c).forEach(function(k){ if(c[k]!==null && c[k]!==undefined && c[k]!=='') out[k]=c[k]; });
    return out;
  }
  function applyCompany(){
    var c=S.company; document.title=(c.brand_name||'Propvance')+' IT Solutions · AI Workforce';
    var logoSpan=document.querySelector('.pv-logo span em'); if(logoSpan) logoSpan.textContent='IT Solutions Pvt. Ltd.';
  }
  function workforceEmployees(){
    if(S.workforce && Array.isArray(S.workforce.employees) && S.workforce.employees.length) return S.workforce.employees;
    return S.agents||[];
  }
  function roleText(r){ var s=String(r==null?'':r).replace(/\s+/g,' ').trim(); s=s.replace(/\bCopyWriter\b/g,'Copywriter').replace(/\bCopy Writer\b/g,'Copywriter'); return s||'AI specialist'; }
  function deptLabel(v){ var k=String(v==null?'':v).trim(); if(!k) return ''; for(var i=0;i<DEPT_SPECS.length;i++){ if(DEPT_SPECS[i].key===k) return DEPT_SPECS[i].short; } return k.replace(/_/g,' ').replace(/\b[a-z]/g,function(c){ return c.toUpperCase(); }); }
  function allEmployees(){
    var base=(S.agents||[]).slice();
    var live=workforceEmployees(); var byId={};
    live.forEach(function(e){ byId[String(e.id)]=e; });
    if(base.length){
      return base.map(function(a){ var l=byId[String(a.id)]; var m=l?Object.assign({},a,{status:l.status||a.status,current_task:l.current_task||a.current_task,last_active:l.last_active||a.last_active}):Object.assign({},a); m.role=roleText(m.role); return m; });
    }
    return live.map(function(e){ var m=Object.assign({},e); m.role=roleText(m.role); return m; });
  }
  function agentsFor(dept){ return allEmployees().filter(function(a){ return a.department===dept; }); }
  function deptRecords(){
    var byKey={}; (S.departments||[]).forEach(function(d){ byKey[d.key||d.id]=d; });
    var wfBy={}; if(S.workforce && Array.isArray(S.workforce.departments)) S.workforce.departments.forEach(function(d){ wfBy[d.key]=d; });
    return DEPT_SPECS.map(function(spec){
      var d=byKey[spec.key]||{}, w=wfBy[spec.key]||{};
      var list=agentsFor(spec.key);
      var count=num(w.count); if(count===null) count=num(d.count); if(count===null) count=list.length;
      var working=num(w.working); if(working===null) working=num(d.working); if(working===null) working=list.filter(function(a){ return ['working','busy','running'].indexOf(a.status)>=0; }).length;
      var online=num(w.online); if(online===null) online=num(d.online); if(online===null) online=list.filter(function(a){ return a.status!=='offline'; }).length;
      return Object.assign({},spec,{count:count, working:working, online:online});
    });
  }
  function isWorking(a){ return a && ['working','busy','running'].indexOf(String(a.status||'').toLowerCase())>=0; }
  function statusWord(s){ var v=String(s==null?'':s).trim().toLowerCase(); if(!v) return 'ready'; return v==='idle' ? 'online' : v; }
  function primaryAgent(dept){ var list=agentsFor(dept); return list.filter(isWorking)[0] || list[0] || null; }

  function renderTeams(){
    var el=$('pvTeamList'); if(!el) return;
    el.innerHTML=OUR_TEAMS.map(function(t){
      return '<button class="pv-team-item" type="button" data-service="'+esc(t.service)+'"><span class="pv-team-ico">'+icon(t.icon)+'</span><span><b>'+esc(t.name)+'</b></span></button>';
    }).join('');
  }
  function renderPeople(){
    var recs=deptRecords();
    var heroEl=$('pvHeroPeople');
    if(heroEl){
      heroEl.innerHTML=OUR_TEAMS.map(function(t,i){
        return '<span class="pv-seat-tag s'+(i+1)+'">'+esc(t.name)+'</span>';
      }).join('');
    }
    var floorEl=$('pvFloorPeople');
    if(floorEl){
      floorEl.innerHTML=recs.map(function(d,i){
        var a=primaryAgent(d.key); if(!a) return '';
        var task=isWorking(a)&&a.current_task?a.current_task:(a.role||d.short);
        return '<button class="pv-floor-chip f'+(i+1)+(isWorking(a)?' working':'')+'" type="button" data-agent="'+esc(a.id)+'"><span class="ava" style="background:'+colorFor(a.department+a.name)+'">'+esc(initials(a.name))+'</span><div><b>'+esc(a.name)+'</b><small>'+esc(task)+'</small></div><span class="dot"></span></button>';
      }).join('');
    }
  }
  function renderSpotlight(){
    var el=$('pvSpotlight'); if(!el) return;
    var recs=deptRecords(); var total=0, workingTotal=0, onlineTotal=0;
    recs.forEach(function(d){ total+=d.count; workingTotal+=d.working; onlineTotal+=(d.online||0); });
    var note=$('pvSpotlightNote'); if(note) note.textContent=total+' specialists · '+onlineTotal+' online · '+(workingTotal>0?workingTotal+' working now':'none working right now')+' · live from backend';
    var ta=$('pvTotalAgents'); if(ta) ta.textContent=total>0?total:'—';
    var wf=$('pvWorkingNow'); if(wf) wf.textContent=S.workforce?workingTotal:'—';
    var fw=$('pvFloorWorking'); if(fw) fw.textContent=S.workforce ? onlineTotal+' online' : '—';
    el.innerHTML=recs.map(function(d){
      var list=agentsFor(d.key); var ordered=list.slice().sort(function(a,b){ return (isWorking(b)?1:0)-(isWorking(a)?1:0); });
      var shown=ordered.slice(0,3); var task=ordered[0]&&ordered[0].current_task||'';
      var agentsHtml=shown.length ? shown.map(function(a){ return '<button class="pv-spot-agent" type="button" data-agent="'+esc(a.id)+'"><span class="ava" style="background:'+colorFor(a.department+a.name)+'">'+esc(initials(a.name))+'</span>'+esc(firstWord(a.name))+'</button>'; }).join('') : '<span class="pv-empty">No specialists seeded yet</span>';
      var statusTxt=d.working>0 ? d.working+' working' : (d.online>0 ? d.online+' online' : (d.count? 'Offline' : 'Not ready'));
      return '<div class="pv-spot-card'+(d.working>0?' working':'')+'"><div class="pv-spot-top"><b>'+esc(d.name)+'</b><span class="pv-spot-status">'+esc(statusTxt)+'</span></div><div class="pv-spot-agents">'+agentsHtml+'</div>'+(d.working>0&&task?'<p class="pv-spot-task">'+esc(task)+'</p>':'')+'</div>';
    }).join('');
  }
  function renderDepartments(){
    var el=$('pcDeptRow'); if(!el) return;
    el.innerHTML=deptRecords().map(function(d){
      var chip = d.working>0 ? '<span class="pv-dept-chip neutral">'+d.working+' working</span>' : (d.online>0?'<span class="pv-dept-chip">'+d.online+' online</span>':'');
      return '<button class="pv-dept '+d.cls+'" data-dept="'+esc(d.key)+'" type="button"><span class="pv-dept-ico">'+icon(d.icon)+'</span><span class="pv-dept-name">'+esc(d.name)+'</span><span class="pv-dept-foot"><b class="pv-dept-count">'+d.count+'</b>'+chip+'</span></button>';
    }).join('');
  }
  function drawSpark(svg, vals, orange){
    if(!svg) return; svg.innerHTML='';
    var arr=(vals||[]).map(function(v){ return num(v)===null?0:v; });
    if(!arr.length) arr=[0,0,0,0,0,0,0]; if(arr.length===1) arr=[arr[0],arr[0],arr[0]];
    var w=220,h=54,pad=6,min=Math.min.apply(null,arr),max=Math.max.apply(null,arr),span=(max-min)||1;
    var pts=arr.map(function(v,i){ var x=pad+(w-2*pad)*(i/(arr.length-1)); var y=h-pad-((v-min)/span)*(h-2*pad-6); return [x,y]; });
    var d=pts.map(function(p,i){ return (i?'L':'M')+p[0].toFixed(1)+' '+p[1].toFixed(1); }).join(' ');
    var grad=orange?'OrangeFill':'BlueFill', gcol=orange?'#f97316':'#2563eb', ns='http://www.w3.org/2000/svg';
    var defs=document.createElementNS(ns,'defs'), lg=document.createElementNS(ns,'linearGradient'); lg.setAttribute('id',grad); lg.setAttribute('x1','0'); lg.setAttribute('y1','0'); lg.setAttribute('x2','0'); lg.setAttribute('y2','1');
    [['0',gcol,'.35'],['1',gcol,'0']].forEach(function(s){ var st=document.createElementNS(ns,'stop'); st.setAttribute('offset',s[0]); st.setAttribute('stop-color',s[1]); st.setAttribute('stop-opacity',s[2]); lg.appendChild(st); }); defs.appendChild(lg); svg.appendChild(defs);
    var area=document.createElementNS(ns,'path'); area.setAttribute('class','area'); area.setAttribute('d',d+' L '+(w-pad)+' '+h+' L '+pad+' '+h+' Z'); svg.appendChild(area);
    var line=document.createElementNS(ns,'path'); line.setAttribute('class','line'); line.setAttribute('d',d); svg.appendChild(line);
    var last=pts[pts.length-1], c=document.createElementNS(ns,'circle'); c.setAttribute('cx',last[0]); c.setAttribute('cy',last[1]); c.setAttribute('r','3'); svg.appendChild(c);
  }
  function renderBusiness(){
    var b=(S.overview && S.overview.business) || {}; var revenue=num(b.revenue_amount), leads=num(b.leads_total);
    var badge=$('pcBizBadge'); if(badge) badge.textContent = revenue===null ? 'No won deals yet' : 'DB-verified';
    if(leads===null && num(S.kpis.leads_today)!==null) leads=num(S.kpis.leads_today);
    var rv=$('pcRevenue'), ld=$('pcLeads'); if(rv) rv.textContent=inr(revenue,b.revenue_currency); if(ld) ld.textContent=leads===null?'—':leads.toLocaleString('en-IN');
    var rt=$('pcRevenueTrend'), lt=$('pcLeadsTrend');
    if(rt){ rt.textContent=pct(b.revenue_growth_pct); rt.classList.toggle('neg', num(b.revenue_growth_pct)!==null && b.revenue_growth_pct<0); }
    if(lt){ lt.textContent=pct(b.leads_growth_pct); lt.classList.toggle('neg', num(b.leads_growth_pct)!==null && b.leads_growth_pct<0); }
    drawSpark($('pcLeadsSpark'),(b.leads_by_day||[]).map(function(d){ return d.count; }),true);
    drawSpark($('pcRevenueSpark'), b.revenue_by_day ? b.revenue_by_day.map(function(d){ return d.amount!=null?d.amount:d.count; }) : [], false);
    var rSpark=$('pcRevenueSpark'); if(rSpark) rSpark.style.display=revenue===null?'none':'';
  }
  function renderCampaigns(){
    var c=(S.overview && S.overview.campaigns) || {}; var active=num(c.active_count)||0, running=num(c.running_count)||0;
    var el=$('pcCampaignCount'); if(el) el.textContent=active;
    var sub=$('pcCampaignSub'); if(sub) sub.textContent=running ? (running+' running now') : (active ? 'Active campaigns' : 'No active campaigns yet');
    var ring=$('pcCampaignRing'); if(ring) ring.style.setProperty('--pv-progress',(active>0?Math.min(360,Math.round((running||0)/active*360)):0)+'deg');
  }
  function moduleFor(kind,title,dept){
    var t=String(kind||title||'').toLowerCase();
    if(t.indexOf('lead')>=0) return ['lead','👤','lead_research'];
    if(t.indexOf('outreach')>=0||t.indexOf('campaign')>=0) return ['outreach','✉','outreach'];
    if(t.indexOf('sales')>=0||t.indexOf('deal')>=0||t.indexOf('won')>=0) return ['sales','📈','sales'];
    if(t.indexOf('call')>=0) return ['calling','☎','calling'];
    if(t.indexOf('content')>=0||t.indexOf('post')>=0||t.indexOf('reel')>=0) return ['content','▶','content'];
    return ['', '•', dept||'general'];
  }
  function renderActivity(){
    var list=(S.overview && S.overview.recent_activity) || []; var el=$('pcActivityList'); if(!el) return;
    if(!list.length){ el.innerHTML='<li class="pv-empty">No activity yet. New leads and agent work will show here.</li>'; return; }
    el.innerHTML=list.slice(0,6).map(function(a){ var m=moduleFor(a.kind,a.title,a.department); var tag=deptLabel(a.department||m[2]); return '<li><span class="pv-act-ico '+m[0]+'">'+m[1]+'</span><span class="pv-act-text"><b>'+esc(a.title||'Activity')+'</b></span><span class="pv-act-ago">'+esc(ago(a.ago_minutes,a.created_at))+'</span><span class="pv-act-tag '+m[0]+'">'+esc(tag)+'</span></li>'; }).join('');
  }
  function setLive(status, ok){
    var pill=$('pvLivePill'), txt=$('pvLiveStatus'); if(!pill) return;
    pill.classList.toggle('err', ok===false); if(txt) txt.textContent=status;
  }
  function heroSync(){ try { window.dispatchEvent(new CustomEvent("pv-hero-sync",{detail:{employees:allEmployees(),summary:(S.workforce&&S.workforce.summary)||{}}})); }catch(e){} }
  function renderAll(){ applyCompany(); renderTeams(); renderPeople(); renderSpotlight(); renderDepartments(); renderBusiness(); renderCampaigns(); renderActivity(); heroSync(); }

  async function loadOverview(days){
    S.days=days||S.days;
    try{ S.overview=await getJSON('/api/company/overview?days='+S.days); }catch(e){ S.overview=S.overview||null; }
    if(S.overview){
      S.company=mergeCompany(S.overview.company||S.company);
      if(Array.isArray(S.overview.departments)&&S.overview.departments.length) S.departments=S.overview.departments;
    }
    renderAll();
  }
  async function refreshLive(silent){
    var results=await Promise.allSettled([getJSON('/api/company/workforce?limit=200'), getJSON('/api/company/overview?days='+S.days)]);
    if(results[0].status==='fulfilled'){ S.workforce=results[0].value; S.departments=(S.workforce.departments||S.departments); }
    if(results[1].status==='fulfilled'){ S.overview=results[1].value; if(S.overview.company) S.company=mergeCompany(S.overview.company); }
    if(results[0].status==='rejected' && !silent){ setLive('Live workforce API deploying',false); } else if(results[1].status==='fulfilled'){ setLive('Live · connected',true); }
    if(!silent) renderAll(); else { renderTeams(); renderPeople(); renderSpotlight(); renderDepartments(); renderBusiness(); renderCampaigns(); renderActivity(); heroSync(); }
  }
  async function boot(){
    var results=await Promise.allSettled([getJSON('/api/bootstrap'),getJSON('/api/kpis'),getJSON('/api/health'),getJSON('/api/company/workforce?limit=200')]);
    if(results[0].status==='fulfilled'){ var b=results[0].value; S.agents=b.agents||[]; S.pending=b.pending||[]; if(b.company) S.company=mergeCompany(b.company); if(Array.isArray(b.departments)) S.departments=b.departments; }
    if(results[1].status==='fulfilled') S.kpis=results[1].value||{};
    if(results[3].status==='fulfilled') S.workforce=results[3].value;
    if(results[2].status==='fulfilled' && results[3].status==='fulfilled') setLive('Live · connected',true);
    else setLive('Live · overview mode',true);
    await loadOverview(30);
    if(!S.overview) renderAll();
    if(S.polling) clearInterval(S.polling);
    S.polling=setInterval(function(){ if(!document.hidden) refreshLive(true); }, 8000);
  }

  /* drawer */
  function openDrawer(title,html){ $('pcDrawerTitle').innerHTML=title; $('pcDrawerBody').innerHTML=html; $('pcDrawer').classList.remove('hidden'); $('pcDrawerBackdrop').classList.remove('hidden'); }
  function closeDrawer(){ var d=$('pcDrawer'), b=$('pcDrawerBackdrop'); if(d) d.classList.add('hidden'); if(b) b.classList.add('hidden'); }
  function agentIdNum(a){ var id=String(a&&a.id||'').replace(/\D/g,''); return parseInt(id,10)||null; }
  function findAgent(id){ return allEmployees().filter(function(x){ return String(x.id)===String(id); })[0] || null; }
  function openAgent(agent){
    if(!agent) return; var id=agentIdNum(agent); var color=colorFor(agent.department+agent.name);
    var skills=(agent.skills||[]).map(function(s){ return '<span class="pv-tag">'+esc(String(s).trim())+'</span>'; }).join('');
    var tools=(agent.tools||[]).map(function(t){ return '<span class="pv-tag grey">'+esc(t)+'</span>'; }).join('');
    var html='<div class="pv-detail-top"><div class="pv-detail-avatar" style="background:'+color+'">'+esc(initials(agent.name))+'</div><div><h3>'+esc(agent.name)+'</h3><p>'+esc(agent.role||'AI specialist')+' · '+esc(deptLabel(agent.department))+'</p></div></div>'
      +'<div class="pv-tagrow"><span class="pv-tag green">'+esc(statusWord(agent.status))+'</span><span class="pv-tag grey">'+esc(agent.current_task||'Waiting for work')+'</span></div>'
      +'<h4>Skills</h4><div class="pv-tagrow">'+(skills||'<span class="pv-tag grey">General assistant</span>')+'</div>'
      +'<h4>Tools</h4><div class="pv-tagrow">'+(tools||'<span class="pv-tag grey">No tools connected yet</span>')+'</div>'
      +'<h4>Ask this agent</h4><form class="pv-ask" id="pcAskForm"><input id="pcAskInput" placeholder="Ask in Hindi or English..." autocomplete="off"/><button class="pv-btn" type="submit">Ask</button></form><div id="pcAskOut"></div>';
    openDrawer('<div><h3>'+esc(agent.name)+'</h3><p>'+esc(agent.role||'AI specialist')+'</p></div>',html);
    var f=$('pcAskForm'); if(f) f.addEventListener('submit', async function(ev){
      ev.preventDefault(); var text=($('pcAskInput').value||'').trim(); if(!text) return; if(!id){ $('pcAskOut').innerHTML='<div class="pv-result err">This agent has no saved id yet.</div>'; return; }
      $('pcAskOut').innerHTML='<div class="pv-answer">Soch rahi hoon…</div>';
      try{ var res=await fetch('/api/agents/'+id+'/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:text,language:''})}); var data=await res.json(); if(!res.ok) throw new Error(data.detail||('HTTP '+res.status)); $('pcAskOut').innerHTML='<div class="pv-answer">'+esc(data.answer||'No answer returned.')+'</div>'; if(data.audio_base64){ try{ var audio=new Audio('data:'+(data.audio_mime||'audio/wav')+';base64,'+data.audio_base64); audio.play().catch(function(){}); }catch(e){} } }catch(e){ $('pcAskOut').innerHTML='<div class="pv-result err">'+esc(e.message||'Agent did not answer')+'</div>'; }
    });
  }
  function openAssistant(){
    var opts=DEPT_SPECS.map(function(d){ var a=agentsFor(d.key)[0]; return a?'<option value="'+esc(a.id)+'">'+esc(d.short)+' — '+esc(a.name)+'</option>':''; }).join('');
    var html='<p class="pv-form-note">Propvance AI assistantse poochho — answer us department ke asli AI specialist se aayega.</p><form id="pvAssistantForm"><div class="pv-field"><label>Talk to</label><select id="pvAssistantAgent">'+(opts||'<option value="">No specialist loaded</option>')+'</select></div><div class="pv-field"><label>Your question</label><textarea id="pvAssistantText" rows="3" placeholder="e.g. Aaj ke leads ke liye outreach draft karo"></textarea></div><div class="pv-row-actions"><button class="pv-btn" type="submit">Ask AI assistant</button></div></form><div id="pvAssistantOut"></div>';
    openDrawer('<div><h3>Talk to Propvance AI</h3><p>Hello Namaste! How can I help you today?</p></div>',html);
    var form=$('pvAssistantForm'); if(form) form.addEventListener('submit', async function(ev){ ev.preventDefault(); var id=$('pvAssistantAgent').value, text=($('pvAssistantText').value||'').trim(); if(!id||!text) return; var out=$('pvAssistantOut'); out.innerHTML='<div class="pv-answer">Soch rahi hoon…</div>'; try{ var res=await fetch('/api/agents/'+id+'/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:text,language:''})}); var data=await res.json(); if(!res.ok) throw new Error(data.detail||('HTTP '+res.status)); out.innerHTML='<div class="pv-answer">'+esc(data.answer||'No answer returned.')+'</div>'; }catch(e){ out.innerHTML='<div class="pv-result err">'+esc(e.message||'Assistant did not answer')+'</div>'; } });
  }
  function openService(key){
    var s=SERVICES[key]; if(!s) return;
    openDrawer('<div><h3>'+esc(s.title)+'</h3><p>Propvance IT Solutions</p></div>','<div class="pv-tagrow"><span class="pv-tag">'+esc(s.tag)+'</span><span class="pv-tag grey">Service</span></div><p style="margin-top:14px">'+esc(s.desc)+'</p><h4>Talk to our team</h4><p class="pv-form-note">Project discussion ke liye meeting book karo ya AI assistant se poochho.</p><div class="pv-row-actions"><button class="pv-btn" type="button" id="pvServiceBook">Book a Meeting</button><button class="pv-btn ghost" type="button" id="pvServiceTalk">Talk to AI Assistant</button></div>');
    var b=$('pvServiceBook'), t=$('pvServiceTalk'); if(b) b.onclick=openOutreach; if(t) t.onclick=openAssistant;
  }
  async function loadIntegrations(){ if(S.integrations) return S.integrations; try{ var data=await getJSON('/api/integrations'); S.integrations=data; return data; }catch(e){ return null; } }
  async function openDept(key){
    var spec=DEPT_SPECS.filter(function(d){ return d.key===key; })[0] || {name:key,short:key}; var list=agentsFor(key);
    var html='<div class="pv-tagrow" style="margin-bottom:12px"><span class="pv-tag">'+list.length+' specialists</span><span class="pv-tag grey">Live roster</span></div>';
    html+= list.length ? '<div class="pv-agent-grid">'+list.map(function(a){ return '<button class="pv-agent-mini" type="button" data-agent="'+esc(a.id)+'"><span class="pv-sr-avatar" style="background:'+colorFor(a.department+a.name)+'">'+esc(initials(a.name))+'</span><span><b>'+esc(a.name)+'</b><span>'+esc(a.role||'AI specialist')+'</span></span></button>'; }).join('')+'</div>' : '<p class="pv-form-note">No agents seeded in this department yet.</p>';
    html+='<h4>Connectors &amp; tools</h4><div id="pcDeptInt"><p class="pv-form-note">Loading catalogue…</p></div>';
    openDrawer('<div><h3>'+esc(spec.name)+'</h3><p>'+esc(spec.short)+' department</p></div>',html);
    var data=await loadIntegrations(); var box=$('pcDeptInt'); if(!box) return;
    var items=[]; if(data){ if(Array.isArray(data)) items=data; else if(Array.isArray(data.integrations)) items=data.integrations; else if(data.departments&&Array.isArray(data.departments[key])) items=data.departments[key]; }
    items=items.filter(function(x){ return !x.department||x.department===key; });
    if(!items.length){ box.innerHTML='<p class="pv-form-note">Connector catalogue is still loading from backend.</p>'; return; }
    box.innerHTML=items.map(function(it){ return '<div class="pv-int-item"><span class="pv-act-ico">'+icon(it.kind==='mcp'?'users':'send')+'</span><span><b>'+esc(it.name||it.key)+'</b><span>'+esc(it.kind||'connector')+(it.website?' · '+esc(it.website):'')+'</span></span><em class="'+(it.implemented||it.connected?'on':'')+'">'+(it.connected?'Connected':it.implemented?'Adapter ready':'Needs API key')+'</em></div>'; }).join('');
  }
  function openTeam(){
    var recs=deptRecords(); var html='';
    recs.forEach(function(d){ var list=agentsFor(d.key); if(!list.length) return; html+='<h4>'+esc(d.name)+' · '+list.length+'</h4><div class="pv-agent-grid">'+list.map(function(a){ return '<button class="pv-agent-mini" type="button" data-agent="'+esc(a.id)+'"><span class="pv-sr-avatar" style="background:'+colorFor(a.department+a.name)+'">'+esc(initials(a.name))+'</span><span><b>'+esc(a.name)+'</b><span>'+esc(a.role||'AI specialist')+'</span></span></button>'; }).join('')+'</div>'; });
    if(!html) html='<p class="pv-form-note">Team roster loads from backend; no agents found yet.</p>';
    openDrawer('<div><h3>Our Teams</h3><p>'+allEmployees().length+' AI specialists across '+recs.length+' departments</p></div>',html);
  }
  function openOutreach(){
    var list=agentsFor('outreach'); var opts=list.map(function(a){ return '<option value="'+esc(a.id)+'">'+esc(a.name)+' — '+esc(a.role||'Outreach specialist')+'</option>'; }).join('');
    var html='<p class="pv-form-note">Queue a real outreach run in the backend. Message approval ke bina send nahi hoga.</p><form id="pcOutreachForm" style="margin-top:12px">'
      +'<div class="pv-field"><label>Outreach agent</label><select id="pcOutAgent">'+(opts||'<option value="">No outreach agent seeded</option>')+'</select></div>'
      +'<div class="pv-field"><label>Channel</label><select id="pcOutChannel"><option value="whatsapp">WhatsApp</option><option value="email">Email</option><option value="linkedin">LinkedIn</option><option value="instagram">Instagram</option></select></div>'
      +'<div class="pv-field"><label>Lead name</label><input id="pcOutName" required placeholder="e.g. Rohan Mehta"/></div>'
      +'<div class="pv-field"><label>Phone / email / handle</label><input id="pcOutContact" required placeholder="+91 98... or name@company.com"/></div>'
      +'<div class="pv-field"><label>What should the agent say?</label><textarea id="pcOutMsg" rows="3" placeholder="Short context or offer for this lead"></textarea></div>'
      +'<div class="pv-row-actions"><button class="pv-btn" type="submit">Queue outreach run</button><button class="pv-btn ghost" type="button" id="pcOutCancel">Cancel</button></div></form><div id="pcOutResult"></div>';
    openDrawer('<div><h3>Book a Meeting</h3><p>Real workflow run · tenant scoped</p></div>',html);
    var cancel=$('pcOutCancel'); if(cancel) cancel.onclick=closeDrawer;
    var form=$('pcOutreachForm'); if(form) form.addEventListener('submit', async function(ev){ ev.preventDefault(); var name=$('pcOutName').value.trim(), contact=$('pcOutContact').value.trim(), msg=$('pcOutMsg').value.trim(), channel=$('pcOutChannel').value; if(!name||!contact) return; var out=$('pcOutResult'); out.innerHTML='<div class="pv-result">Queueing…</div>'; try{ var lead={name:name,phone:channel==='whatsapp'?contact:'',email:channel==='email'?contact:'',handle:channel!=='whatsapp'&&channel!=='email'?contact:'',message:msg,channel:channel,source:'dashboard',department:'outreach'}; var res=await fetch('/api/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({lead:lead,thread_id:'pv-'+Date.now()+'-'+Math.random().toString(36).slice(2,8)})}); var data=await res.json(); if(!res.ok) throw new Error(data.detail||('HTTP '+res.status)); out.innerHTML='<div class="pv-result ok">Outreach run queued. Run #'+esc(data.run_id)+' · '+esc(data.status||'queued')+'. Approval ke baad hi send hoga.</div>'; loadOverview(S.days); }catch(e){ out.innerHTML='<div class="pv-result err">'+esc(e.message||'Could not queue run')+'</div>'; } });
  }
  async function openReports(){
    openDrawer('<div><h3>Reports</h3><p>Last '+S.days+' days · live tenant data</p></div>','<div id="pcReportBody"><p class="pv-form-note">Loading…</p></div>');
    var body=$('pcReportBody'); try{ var data=await getJSON('/api/reports/summary?days='+S.days); var t=data.totals||data; var leads=num(t.leads), replies=num(t.replies), visits=num(t.visits), meetings=num(t.meetings), appr=num(t.approvals_pending), cpl=num(t.cost_per_lead);
      var html='<div class="pv-report-grid"><div class="pv-report-stat"><span>Total leads</span><b>'+(leads===null?'—':leads)+'</b></div><div class="pv-report-stat"><span>Replies</span><b>'+(replies===null?'—':replies)+'</b></div><div class="pv-report-stat"><span>Meetings</span><b>'+(meetings===null?'—':meetings)+'</b></div><div class="pv-report-stat"><span>Approvals pending</span><b>'+(appr===null?'—':appr)+'</b></div></div>';
      html+='<p class="pv-form-note">Metrics the backend does not track remain a dash, never zero. '+(visits!==null?'Visits: '+visits+'. ':'')+(cpl!==null?'Cost per lead: ₹'+cpl+'. ':'')+'</p>';
      try{ var top=await getJSON('/api/reports/top-services?days='+S.days); var rows=top.services||top.rows||top.items||[]; if(!Array.isArray(rows)&&top.departments) rows=top.departments; if(Array.isArray(rows)&&rows.length){ html+='<h4>Top services</h4>'+rows.map(function(r){ return '<div class="pv-int-item"><b>'+esc(r.name||r.department_key||'Service')+'</b><em>'+esc(r.count==null?'—':r.count)+'</em></div>'; }).join(''); } }catch(e){}
      body.innerHTML=html; }catch(e){ body.innerHTML='<div class="pv-result err">Reports API did not answer: '+esc(e.message)+'</div>'; }
  }
  function openCampaigns(){
    var c=(S.overview && S.overview.campaigns) || {}; var items=c.items||[];
    var html=items.length ? items.map(function(it){ return '<div class="pv-int-item"><span><b>'+esc(it.name||it.title||'Campaign')+'</b><span>'+esc(it.channel||'')+' · '+esc(it.status||'')+' · sent '+esc(it.sent==null?0:it.sent)+' · replied '+esc(it.replied==null?0:it.replied)+'</span></span></div>'; }).join('') : '<p class="pv-form-note">No active campaign in the database yet. Queue the first outreach run and it will appear here.</p>';
    html+='<div class="pv-row-actions"><button class="pv-btn" type="button" id="pcCampNew">Send outreach</button></div>';
    openDrawer('<div><h3>Active Campaigns</h3><p>'+(num(c.running_count)||0)+' running · '+(num(c.active_count)||0)+' active</p></div>',html);
    var b=$('pcCampNew'); if(b) b.onclick=openOutreach;
  }
  async function openTools(){
    openDrawer('<div><h3>Tools &amp; Connectors</h3><p>Department-wise integration catalogue</p></div>','<div id="pcToolsBody"><p class="pv-form-note">Loading…</p></div>');
    var body=$('pcToolsBody'); var data=await loadIntegrations(); if(!body) return;
    var all=[]; if(data){ if(Array.isArray(data)) all=data; else if(Array.isArray(data.integrations)) all=data.integrations; else if(data.departments){ Object.keys(data.departments).forEach(function(k){ (data.departments[k]||[]).forEach(function(x){ if(!x.department) x.department=k; all.push(x); }); }); } }
    if(!all.length){ body.innerHTML='<div class="pv-result err">Integrations catalogue API is not live yet. Supported tools will appear here after backend deploy.</div>'; return; }
    var html=''; DEPT_SPECS.forEach(function(spec){ var arr=all.filter(function(x){ return x.department===spec.key; }); if(!arr.length) return; html+='<h4>'+esc(spec.short)+' · '+arr.length+'</h4>'+arr.map(function(it){ return '<div class="pv-int-item"><span class="pv-act-ico">'+icon('send')+'</span><span><b>'+esc(it.name||it.key)+'</b><span>'+esc(it.kind||'connector')+'</span></span><em class="'+(it.connected?'on':'')+'">'+(it.connected?'Connected':it.implemented?'Adapter ready':'Needs API key')+'</em></div>'; }).join(''); });
    body.innerHTML=html||'<p class="pv-form-note">Catalogue empty.</p>';
  }
  function openSettings(){
    var c=S.company; openDrawer('<div><h3>Settings</h3><p>Company profile &amp; workspace</p></div>','<div class="pv-detail-top"><div class="pv-detail-avatar" style="background:#2563eb">'+esc((c.initials||'P').slice(0,3))+'</div><div><h3>'+esc(c.name)+'</h3><p>'+esc(c.industry_label||'IT Solutions')+'</p></div></div><dl class="pv-kv"><dt>Brand</dt><dd>'+esc(c.brand_name)+'</dd><dt>Tagline</dt><dd>'+esc(c.tagline)+'</dd><dt>Owner</dt><dd>'+esc(c.owner_name||'')+'</dd><dt>Location</dt><dd>'+esc(c.location||'—')+'</dd><dt>Industry pack</dt><dd>'+esc(c.pack_key||'—')+'</dd></dl><p class="pv-form-note">Brand and owner profile come from the backend tenant. API keys are stored only in secure server-side storage, never in chat.</p>');
  }
  function openContact(){
    var c=S.company;
    openDrawer('<div><h3>Contact Propvance</h3><p>Let\'s build something smarter</p></div>','<div class="pv-detail-top"><div class="pv-detail-avatar" style="background:#f97316">P</div><div><h3>'+esc(c.name)+'</h3><p>'+esc(c.tagline||'Build. Automate. Grow with Propvance.')+'</p></div></div><p>Project discussion ke liye meeting book karo. Hamari AI team outreach run queue karegi aur approval ke baad hi message send hoga.</p><div class="pv-row-actions"><button class="pv-btn" type="button" id="pvContactBook">Book a Meeting</button><button class="pv-btn ghost" type="button" id="pvContactTeam">Meet the team</button></div>');
    var b=$('pvContactBook'), t=$('pvContactTeam'); if(b) b.onclick=openOutreach; if(t) t.onclick=openTeam;
  }
  function openApprovals(){
    var rows=S.pending||[]; var seen={}; rows=rows.filter(function(p){ var k=p.thread_id||p.run_id; if(seen[k]) return false; seen[k]=true; return true; });
    var html=rows.length ? rows.slice(0,40).map(function(p){ var l=p.leads||{}; return '<div class="pv-approval"><b>'+esc(l.name||l.company||'Lead')+'</b><p>'+esc(l.message||l.interest||'Outreach message awaiting approval')+(l.channel?' · '+esc(l.channel):'')+'</p><div class="pv-row-actions"><button class="pv-btn small" type="button" data-approve="'+esc(p.thread_id)+'">Approve</button><button class="pv-btn ghost small" type="button" data-reject="'+esc(p.thread_id)+'">Reject</button></div></div>'; }).join('') : '<p class="pv-form-note">Nothing waiting for your decision.</p>';
    openDrawer('<div><h3>Pending Approvals</h3><p>Work waiting on your decision</p></div>',html);
  }
  async function decide(threadId, decision, btn){
    try{ var r=await fetch('/api/approvals/'+encodeURIComponent(threadId)+'?decision='+decision,{method:'POST'}); var d=await r.json(); if(!r.ok) throw new Error(d.detail||('HTTP '+r.status)); toast('Approval '+decision+'d'); btn.closest('.pv-approval').style.opacity='.45'; var b2=await getJSON('/api/bootstrap'); S.pending=b2.pending||[]; S.agents=b2.agents||S.agents; }catch(e){ toast(e.message||'Could not update approval'); }
  }
  async function startWorkday(){
    var btn=$('pvStartWorkday'), out=$('pvDispatchResult'); if(!btn) return;
    btn.disabled=true; var old=btn.textContent; btn.textContent='Starting…';
    if(out){ out.classList.remove('hidden'); out.className='pv-result'; out.textContent='Dispatching one real task per department...'; }
    var queued=[], errors=[];
    for(var i=0;i<DEPT_SPECS.length;i++){
      var d=DEPT_SPECS[i];
      try{ var r=await fetch('/api/company/workforce/dispatch',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({department:d.key,instruction:d.defaultTask})}); var data=await r.json(); if(!r.ok) throw new Error(data.detail||('HTTP '+r.status)); queued.push(d.short+' #'+data.run_id); }catch(e){ errors.push(d.short+': '+e.message); }
    }
    btn.disabled=false; btn.textContent=old;
    if(out){ if(queued.length){ out.className='pv-result ok'; out.textContent='Workday started — '+queued.join(' · ')+(errors.length?' · Not ready: '+errors.join('; '):''); } else { out.className='pv-result err'; out.textContent='Live workday dispatch is not available yet: '+errors[0]; } }
    setTimeout(function(){ refreshLive(false); },1200); setTimeout(function(){ refreshLive(true); },4500);
  }

  function wireSearch(){
    var input=$('pvSearchInput'), box=$('pvSearchResults'); if(!input||!box) return;
    function render(q){ q=(q||'').trim().toLowerCase(); if(!q){ box.classList.add('hidden'); box.innerHTML=''; return; } var found=allEmployees().filter(function(a){ return ((a.name||'')+' '+(a.role||'')+' '+(a.department||'')+' '+(a.skills||[]).join(' ')).toLowerCase().indexOf(q)>=0; }).slice(0,8); box.innerHTML=found.length ? found.map(function(a){ return '<button class="pv-sr-item" type="button" data-agent="'+esc(a.id)+'"><span class="pv-sr-avatar" style="background:'+colorFor(a.department+a.name)+'">'+esc(initials(a.name))+'</span><span><b>'+esc(a.name)+'</b><span>'+esc(a.role||'')+' · '+esc(deptLabel(a.department))+'</span></span></button>'; }).join('') : '<div style="padding:12px;font-size:10px;color:#8da6ca">No specialist matches "'+esc(q)+'"</div>'; box.classList.remove('hidden'); }
    input.addEventListener('input',function(){ render(input.value); }); input.addEventListener('focus',function(){ if(input.value.trim()) render(input.value); });
    document.addEventListener('click',function(ev){ if(!ev.target.closest('.pv-search-wrap')) box.classList.add('hidden'); });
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
    closeMobileMenu();
  }
  function closeMobileMenu(){ var m=$('pvMobileMenu'); if(m) m.classList.add('hidden'); }
  function wire(){
    document.addEventListener('click',function(ev){
      var dept=ev.target.closest('[data-dept]'); if(dept){ ev.preventDefault(); openDept(dept.getAttribute('data-dept')); return; }
      var ag=ev.target.closest('[data-agent]'); if(ag){ var a=findAgent(ag.getAttribute('data-agent')); if(a) openAgent(a); return; }
      var svc=ev.target.closest('[data-service]'); if(svc){ openService(svc.getAttribute('data-service')); return; }
      var pv=ev.target.closest('[data-pv]'); if(pv){ var p=pv.getAttribute('data-pv'); if(p==='services'){ var d=$('services'); if(d) d.scrollIntoView({behavior:'smooth',block:'center'}); } else if(p==='work'){ var w=$('work'); if(w) w.scrollIntoView({behavior:'smooth'}); } else if(p==='team'){ openTeam(); } else if(p==='contact'){ openContact(); } closeMobileMenu(); return; }
      var qa=ev.target.closest('[data-action]'); if(qa){ nav(qa.getAttribute('data-action')); return; }
      var sc=ev.target.closest('[data-scroll]'); if(sc){ var target=$(sc.getAttribute('data-scroll')); if(target) target.scrollIntoView({behavior:'smooth',block:'center'}); return; }
      var ap=ev.target.closest('[data-approve]'); if(ap){ decide(ap.getAttribute('data-approve'),'approve',ap); return; }
      var rj=ev.target.closest('[data-reject]'); if(rj){ decide(rj.getAttribute('data-reject'),'reject',rj); return; }
      var link=ev.target.closest('.pv-links a'); if(link){ document.querySelectorAll('.pv-links a').forEach(function(a){ a.classList.remove('on'); }); link.classList.add('on'); }
    });
    var dclose=$('pcDrawerClose'), dback=$('pcDrawerBackdrop'); if(dclose) dclose.onclick=closeDrawer; if(dback) dback.onclick=closeDrawer;
    var watch=$('pvWatchOffice'); if(watch) watch.onclick=function(){ var l=$('live'); if(l) l.scrollIntoView({behavior:'smooth'}); };
    window.addEventListener('pv-agent-click',function(ev){ var a=findAgent(ev.detail&&ev.detail.id); if(a) openAgent(a); });
    window.PV={openAgent:openAgent,allEmployees:allEmployees};
    var talk=$('pvTalk'), talk2=$('pvTalk2'); if(talk) talk.onclick=function(){ if(window.PVHERO3D) window.PVHERO3D.say(); openAssistant(); }; if(talk2) talk2.onclick=function(){ if(window.PVHERO3D) window.PVHERO3D.say(); openAssistant(); };
    var allTeams=$('pvTeamsAll'), meet=$('pvMeetTeam'); if(allTeams) allTeams.onclick=openTeam; if(meet) meet.onclick=openTeam;
    var start=$('pvStartWorkday'); if(start) start.onclick=startWorkday;
    var camp=$('pcCampaignBtn'); if(camp) camp.onclick=openCampaigns;
    var actAll=$('pcActivityAll'); if(actAll) actAll.onclick=function(){ openDrawer('<div><h3>Recent Activity</h3><p>All recent events</p></div>', ($('pcActivityList')&&$('pcActivityList').innerHTML)||'<p class="pv-form-note">No activity yet.</p>'); };
    var range=$('pcRange'); if(range) range.onchange=function(){ loadOverview(parseInt(this.value,10)||30); };
    var burger=$('pvBurger'), menu=$('pvMobileMenu'); if(burger&&menu) burger.onclick=function(){ menu.classList.toggle('hidden'); };
    document.addEventListener('scroll',function(){ var n=$('pvTopNav'); if(n) n.classList.toggle('scrolled',window.scrollY>30); },{passive:true});
    wireSearch();
  }
  document.addEventListener('DOMContentLoaded',function(){ wire(); boot().catch(function(e){ toast('Could not load dashboard data'); console.error(e); }); });
})();