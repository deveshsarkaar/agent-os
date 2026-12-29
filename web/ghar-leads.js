/* Ghar Leads — real estate AI office, live backend states only */
(function(){
  'use strict';
  var DEPT_SPECS = [
    {key:'leads', name:'Leads Team', short:'Leads', cls:'indigo', icon:'users', defaultTask:'Reply to new property enquiries and capture budget, area and BHK.'},
    {key:'calling', name:'Calling Team', short:'Calling', cls:'blue', icon:'phone', defaultTask:'Call new leads and confirm budget, area and site-visit intent.'},
    {key:'followup', name:'Follow-up Team', short:'Follow-up', cls:'orange', icon:'send', defaultTask:'Follow up on site visits and nudge warm buyers.'},
    {key:'crm', name:'CRM Team', short:'CRM', cls:'sky', icon:'db', defaultTask:'Keep lead records, property matches and visit notes up to date.'},
    {key:'outreach', name:'Outreach Team', short:'Outreach', cls:'indigo', icon:'chart', defaultTask:'Draft personalised outreach for fresh property matches.'},
    {key:'content', name:'Content Team', short:'Content', cls:'red', icon:'video', defaultTask:'Create property highlights and area guides for social.'}
  ];
  var SERVICES = {
    capture:{title:'Lead Capture', desc:'Every enquiry from your website, WhatsApp and portals lands in one place with name, phone, budget and message — nothing is typed twice.', tag:'Website · WhatsApp · Portals'},
    qualify:{title:'Lead Qualification', desc:'AI callers confirm budget, preferred area, BHK and timeline, then score each lead as hot, warm or cold before a human spends time on it.', tag:'Budget · Area · BHK'},
    match:{title:'Property Matching', desc:'Each qualified lead is matched against listed properties by budget, area, BHK and intent, with a match score you can see.', tag:'Buy · Rent · Investment'},
    visits:{title:'Site Visits', desc:'Visit booking and reminders: the team proposes slots, confirms them and records who is visiting which property and when.', tag:'Scheduling · Reminders'},
    followup:{title:'Follow-ups', desc:'After a visit the follow-up team checks interest, answers questions and brings the lead back to a decision.', tag:'Calls · WhatsApp'},
    reports:{title:'Reports', desc:'Live pipeline numbers from the backend: new leads, first-reply time, visits booked and cost per lead.', tag:'Live pipeline data'},
    outreach:{title:'Outreach', desc:'New listings and price drops go out to matching buyers in a personal message, not a broadcast blast.', tag:'Listings · Price drops'}
  };
  var OUR_TEAMS = [
    {name:'Leads Team', icon:'users', service:'capture'},
    {name:'Calling Team', icon:'phone', service:'qualify'},
    {name:'Follow-up Team', icon:'send', service:'followup'},
    {name:'CRM Team', icon:'db', service:'reports'},
    {name:'Outreach Team', icon:'chart', service:'outreach'}
  ];
  var FALLBACK_COMPANY = {name:'Ghar Leads', brand_name:'Ghar Leads', tagline:'Har property, sahi grahak tak', owner_name:'Devesh', initials:'GL', pack_key:'real_estate', industry_label:'Real Estate', location:'Dewas, Madhya Pradesh, India', logo_url:''};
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
  var PACK_SLUG='real_estate', PACK_INFO=null, PACK_DEMO=null;
  try{ var _pk=new URLSearchParams(location.search).get('pack'); if(_pk && /^[a-z0-9_-]{1,48}$/.test(_pk)) PACK_SLUG=_pk; }catch(e){}
  function isRealPack(){ return PACK_SLUG==='real_estate'; }
  try{ window.PV_PACK_SLUG=PACK_SLUG; }catch(e){}
  function packUrl(u){
    if(PACK_SLUG==='real_estate') return u;
    var pre=['/api/bootstrap','/api/kpis','/api/agents','/api/company/workforce','/api/industry-demo','/api/reports','/api/overview','/api/events','/api/runs'];
    for(var i=0;i<pre.length;i++){ if(u.indexOf(pre[i])===0) return u + (u.indexOf('?')>=0?'&':'?') + 'pack=' + encodeURIComponent(PACK_SLUG); }
    return u;
  }
  function packName(){ if(PACK_INFO && PACK_INFO.name) return String(PACK_INFO.name); return PACK_SLUG.replace(/[_-]/g,' ').replace(/\b[a-z]/g,function(c){ return c.toUpperCase(); }); }
  function packSummary(){ return (PACK_INFO && PACK_INFO.summary) ? String(PACK_INFO.summary) : ''; }
  /* FE-PROD-15: non-real-estate packs are rendered from the pack demo API (departments + agents), never from the hard-coded real-estate lists. */
  function packDeptSource(){
    if(PACK_DEMO && Array.isArray(PACK_DEMO.departments) && PACK_DEMO.departments.length) return PACK_DEMO.departments;
    return S.departments||[];
  }
  function deptSpecs(){
    if(isRealPack()) return DEPT_SPECS;
    var src=packDeptSource(), seen={}, out=[];
    src.forEach(function(d,i){
      var key=String((d&&(d.key||d.id||d.name))||('dept'+i));
      if(seen[key]) return; seen[key]=1;
      var nm=String((d&&(d.name||d.title||d.key))||key);
      out.push({key:key, name:nm, short:nm, cls:['indigo','blue','orange','sky','red'][i%5], icon:['users','phone','send','chart','db','video'][i%6], defaultTask:'Pick up the next task for this department.'});
    });
    return out;
  }
  function teamItems(){
    if(isRealPack()) return OUR_TEAMS;
    return deptRecords().map(function(d){ return {name:d.name, icon:d.icon, dept:d.key}; });
  }
  function applyPackDemo(d){
    if(!d || typeof d!=='object') return;
    PACK_DEMO=d;
    if(d.company) S.company=mergeCompany(d.company);
    if(Array.isArray(d.departments)) S.departments=d.departments;
    if(Array.isArray(d.agents)) S.agents=d.agents;
    if(d.kpis) S.kpis=d.kpis;
    /* /api/company/workforce is not pack-aware yet; build the workforce view from the pack demo so real-estate staff never leak in. */
    S.workforce={employees:(d.agents||[]).slice(), departments:(d.departments||[]).slice(), summary:{total:(d.agents||[]).length, online:(d.agents||[]).length, working:0}};
  }
  function applyPackBranding(){
    if(PACK_SLUG==='real_estate') return;
    var name=packName(), sum=packSummary();
    var wb=document.querySelector('.gl-word b'); if(wb) wb.textContent=name;
    var we=document.querySelector('.gl-word em'); if(we) we.textContent='AI Team';
    document.title=name+' \u00b7 Powered by AI Workforce';
    var h1=document.querySelector('.pv-hero-copy h1'); if(h1) h1.innerHTML='Apna office.<br/>Powered by <span>'+esc(name)+'</span>';
    var hp=document.querySelector('.pv-hero-copy p'); if(hp) hp.textContent=sum||('Live AI team for '+name);
    /* FE-PROD-17: pack pages must not announce the real-estate office image or logo as Ghar Leads. */
    var officeImg=document.querySelector('.pv-floor img'); if(officeImg) officeImg.alt=name+' office';
    var logoLink=document.querySelector('.pv-logo'); if(logoLink) logoLink.setAttribute('aria-label',name+' home');
    var w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT,null,false), n, list=[];
    while((n=w.nextNode())){ list.push(n); }
    list.forEach(function(t){ var v=t.nodeValue; if(!v) return; if(v.indexOf('Ghar Leads')>=0){ t.nodeValue=v.split('Ghar Leads').join(name); } if(v.indexOf('Har property, sahi grahak tak')>=0){ t.nodeValue=v.split('Har property, sahi grahak tak').join(sum||name); } });
    var md=document.querySelector('meta[name="description"]'); if(!md){ md=document.createElement('meta'); md.setAttribute('name','description'); document.head.appendChild(md); } md.setAttribute('content',sum||name);
  }
  async function getJSON(url){ var r=await fetch(packUrl(url),{headers:{'Accept':'application/json'}}); if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); }
  function mergeCompany(c){
    c=c||{};
    /* real-estate fallback company must never fill the gaps of a pack profile */
    var out=isRealPack()?Object.assign({},FALLBACK_COMPANY):{name:'',brand_name:'',tagline:'',owner_name:'',initials:'',pack_key:PACK_SLUG,industry_label:'',location:'',logo_url:''};
    Object.keys(c).forEach(function(k){ if(c[k]!==null && c[k]!==undefined && c[k]!=='') out[k]=c[k]; });
    return out;
  }
  function applyCompany(){
    if(PACK_SLUG!=='real_estate'){ applyPackBranding(); return; }
    var c=S.company; document.title=(c.brand_name||'Ghar Leads')+' · AI Workforce';
    var logoSpan=document.querySelector('.gl-word em'); if(logoSpan) logoSpan.textContent=(c.industry_label||'Real Estate')+' · AI Team';
  }
  function workforceEmployees(){
    if(S.workforce && Array.isArray(S.workforce.employees) && S.workforce.employees.length) return S.workforce.employees;
    return S.agents||[];
  }
  function roleText(r){ var s=String(r==null?'':r).replace(/\s+/g,' ').trim(); s=s.replace(/\bCopyWriter\b/g,'Copywriter').replace(/\bCopy Writer\b/g,'Copywriter'); return s||'AI specialist'; }
  function deptLabel(v){ var k=String(v==null?'':v).trim(); if(!k) return ''; var _dl=deptSpecs(); for(var i=0;i<_dl.length;i++){ if(_dl[i].key===k) return _dl[i].short; } return k.replace(/_/g,' ').replace(/\b[a-z]/g,function(c){ return c.toUpperCase(); }); }
  function allEmployees(){
    var base=(S.agents||[]).slice();
    var live=workforceEmployees(); var byId={};
    live.forEach(function(e){ byId[String(e.id)]=e; });
    if(base.length){
      return base.map(function(a){ var l=byId[String(a.id)]; var m=l?Object.assign({},a,{status:l.status||a.status,current_task:l.current_task||a.current_task,last_active:l.last_active||a.last_active,gender:l.gender||a.gender,voice:l.voice||a.voice}):Object.assign({},a); m.role=roleText(m.role); return m; });
    }
    return live.map(function(e){ var m=Object.assign({},e); m.role=roleText(m.role); return m; });
  }
  function agentsFor(dept){ return allEmployees().filter(function(a){ return a.department===dept; }); }
  function deptRecords(){
    var byKey={}; (S.departments||[]).forEach(function(d){ byKey[d.key||d.id]=d; });
    var wfBy={}; if(S.workforce && Array.isArray(S.workforce.departments)) S.workforce.departments.forEach(function(d){ wfBy[d.key]=d; });
    return deptSpecs().map(function(spec){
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
    if(!isRealPack()){
      el.innerHTML=teamItems().map(function(t){
        return '<button class="pv-team-item" type="button" data-dept="'+esc(t.dept)+'"><span class="pv-team-ico">'+icon(t.icon)+'</span><span><b>'+esc(t.name)+'</b></span></button>';
      }).join('');
      return;
    }
    el.innerHTML=OUR_TEAMS.map(function(t){
      return '<button class="pv-team-item" type="button" data-service="'+esc(t.service)+'"><span class="pv-team-ico">'+icon(t.icon)+'</span><span><b>'+esc(t.name)+'</b></span></button>';
    }).join('');
  }
  function renderPeople(){
    var recs=deptRecords();
    var heroEl=$('pvHeroPeople');
    if(heroEl){
      heroEl.innerHTML=teamItems().map(function(t,i){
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
    if(!isRealPack()){
      var _keys={}; deptSpecs().forEach(function(d){ _keys[d.key]=1; });
      list=list.filter(function(a){ return a && _keys[String(a.department||'')]; });
    }
    if(!list.length){ el.innerHTML='<li class="pv-empty">'+(isRealPack()?'No activity yet. New leads and agent work will show here.':'No activity yet. New work from your team will show here.')+'</li>'; return; }
    el.innerHTML=list.slice(0,6).map(function(a){ var m=moduleFor(a.kind,a.title,a.department); var tag=deptLabel(a.department||m[2]); return '<li><span class="pv-act-ico '+m[0]+'">'+m[1]+'</span><span class="pv-act-text"><b>'+esc(a.title||'Activity')+'</b></span><span class="pv-act-ago">'+esc(ago(a.ago_minutes,a.created_at))+'</span><span class="pv-act-tag '+m[0]+'">'+esc(tag)+'</span></li>'; }).join('');
  }
  function setLive(status, ok){
    var pill=$('pvLivePill'), txt=$('pvLiveStatus'); if(!pill) return;
    pill.classList.toggle('err', ok===false); if(txt) txt.textContent=status;
  }
  function heroSync(){ try { window.dispatchEvent(new CustomEvent("pv-hero-sync",{detail:{employees:allEmployees(),summary:(S.workforce&&S.workforce.summary)||{}}})); }catch(e){} }
  function renderPackShell(){
    if(isRealPack()) return;
    var name=packName(), sum=packSummary(), recs=deptRecords();
    /* Our Services dock: the static buttons are real-estate services; for a pack show its own departments from the API instead. */
    var dock=$('services');
    if(dock){
      var lbl=dock.querySelector('.pv-dock-label');
      if(lbl) lbl.innerHTML='<b>Our Departments</b><span>Explore your team \u2192</span>';
      var old=dock.querySelectorAll('.pv-service'); for(var i=0;i<old.length;i++){ if(old[i].parentNode) old[i].parentNode.removeChild(old[i]); }
      recs.forEach(function(d){
        var b=document.createElement('button'); b.className='pv-service'; b.type='button'; b.setAttribute('data-dept', d.key);
        b.innerHTML='<span class="pv-sico">'+icon(d.icon)+'</span><b>'+esc(d.name)+'</b>';
        dock.appendChild(b);
      });
    }
    var cta=document.querySelector('.pv-hero-cta [data-scroll="services"]');
    if(cta) cta.innerHTML='Explore Our Departments <span>\u2192</span>';
    /* About / overview copy: real-estate BHK paragraph -> pack summary + its departments and agents from the API. */
    var about=$('about');
    if(about){
      var copy=about.querySelector('.pv-about-copy');
      if(copy){
        var pts=recs.slice(0,3).map(function(d){
          var list=agentsFor(d.key);
          var who=list.length ? list.map(function(a){ return String(a.name||'')+(a.role?' \u2014 '+a.role:''); }).join(', ') : 'Team ready';
          return '<div><b>'+esc(d.name)+'</b><span>'+esc(who)+'</span></div>';
        }).join('');
        copy.innerHTML='<span class="pv-kicker">About '+esc(name)+'</span><h2>'+esc(name)+'</h2><p>'+esc(sum||('Live AI team for '+name+'.'))+'</p>'
          +'<div class="pv-about-points">'+pts+'</div>'
          +'<div class="pv-about-actions"><button class="pv-cta orange" type="button" data-action="outreach">Book a Meeting <span>\u2192</span></button><button class="pv-cta dark" type="button" data-action="tools">Explore connectors</button></div>';
      }
      var card=about.querySelector('.pv-about-card');
      if(card){
        var bb=card.querySelector('.pv-about-brand b'); if(bb) bb.textContent=name;
        var bs=card.querySelector('.pv-about-brand div span'); if(bs) bs.textContent='AI Team';
        var ul=card.querySelector('ul');
        if(ul){
          var rows=recs.map(function(d,n){
            var list=agentsFor(d.key);
            var txt=list.length ? list.map(function(a){ return String(a.name||'')+(a.role?' \u2014 '+a.role:''); }).join(', ') : 'Team ready';
            return '<li><i>'+('0'+(n+1)).slice(-2)+'</i><div><b>'+esc(d.name)+'</b><span>'+esc(txt)+'</span></div></li>';
          });
          ul.innerHTML=rows.length ? rows.join('') : '<li><i>01</i><div><b>'+esc(name)+'</b><span>Team ready</span></div></li>';
        }
      }
    }
  }
  function renderAll(){ applyCompany(); renderTeams(); renderPeople(); renderSpotlight(); renderDepartments(); renderBusiness(); renderCampaigns(); renderActivity(); renderPackShell(); heroSync(); try{ if(!isRealPack()) document.documentElement.classList.remove('pv-pack-boot'); }catch(e){} }

  async function loadOverview(days){
    S.days=days||S.days;
    /* /api/company/overview is not pack-aware yet; a non-real-estate pack must never show real-estate business or activity rows. */
    if(!isRealPack()){ S.overview=null; renderAll(); return; }
    try{ S.overview=await getJSON('/api/company/overview?days='+S.days); }catch(e){ S.overview=S.overview||null; }
    if(S.overview){
      S.company=mergeCompany(S.overview.company||S.company);
      if(Array.isArray(S.overview.departments)&&S.overview.departments.length) S.departments=S.overview.departments;
    }
    renderAll();
  }
  async function refreshLive(silent){
    if(!isRealPack()){
      try{ var _pd=await getJSON('/api/industry-demo'); applyPackDemo(_pd); }catch(e){}
      renderAll();
      return;
    }
    var results=await Promise.allSettled([getJSON('/api/company/workforce?limit=200'), getJSON('/api/company/overview?days='+S.days)]);
    if(results[0].status==='fulfilled'){ S.workforce=results[0].value; S.departments=(S.workforce.departments||S.departments); }
    if(results[1].status==='fulfilled'){ S.overview=results[1].value; if(S.overview.company) S.company=mergeCompany(S.overview.company); }
    if(results[0].status==='rejected' && !silent){ setLive('Live workforce API deploying',false); } else if(results[1].status==='fulfilled'){ setLive('Live · connected',true); }
    if(!silent) renderAll(); else { renderTeams(); renderPeople(); renderSpotlight(); renderDepartments(); renderBusiness(); renderCampaigns(); renderActivity(); renderPackShell(); heroSync(); }
  }
  async function boot(){
    var packDemo=null;
    if(!isRealPack()){
      try{ var _dr=await fetch(packUrl('/api/industry-demo'),{headers:{'Accept':'application/json'}}); if(_dr.ok){ packDemo=await _dr.json(); } }catch(e){}
      try{ var _ind=await getJSON('/api/industries'); var _arr=Array.isArray(_ind)?_ind:((_ind&&_ind.industries)||[]); _arr.forEach(function(x){ if(x.slug===PACK_SLUG) PACK_INFO=x; }); }catch(e){}
      try{ window.PV_PACK_INFO={slug:PACK_SLUG, name:packName(), summary:packSummary()}; }catch(e){}
    }
    var results=await Promise.allSettled([getJSON('/api/bootstrap'),getJSON('/api/kpis'),getJSON('/api/health'),getJSON('/api/company/workforce?limit=200')]);
    if(results[0].status==='fulfilled'){ var b=results[0].value; S.agents=b.agents||[]; S.pending=b.pending||[]; if(b.company) S.company=mergeCompany(b.company); if(Array.isArray(b.departments)) S.departments=b.departments; }
    if(results[1].status==='fulfilled') S.kpis=results[1].value||{};
    if(results[3].status==='fulfilled') S.workforce=results[3].value;
    if(results[2].status==='fulfilled' && results[3].status==='fulfilled') setLive('Live · connected',true);
    else setLive('Live · overview mode',true);
    if(packDemo){ applyPackDemo(packDemo); }
    if(!isRealPack()){
      if(!S.company || !S.company.brand_name || S.company.brand_name==='Ghar Leads'){ S.company=Object.assign({},S.company,{brand_name:packName(),name:packName(),industry_label:packName(),tagline:packSummary()}); }
      /* workforce/overview responses fetched above are not pack-aware, so only the pack demo workforce is kept */
      if(!packDemo) S.workforce=null;
    }
    applyPackBranding();
    await loadOverview(30);
    if(!S.overview && isRealPack()) renderAll();
    if(S.polling) clearInterval(S.polling);
    S.polling=setInterval(function(){ if(!document.hidden) refreshLive(true); }, 8000);
  }

  /* drawer */
  function openDrawer(title,html){ $('pcDrawerTitle').innerHTML=title; $('pcDrawerBody').innerHTML=html; $('pcDrawer').classList.remove('hidden'); $('pcDrawerBackdrop').classList.remove('hidden'); }
  function closeDrawer(){ var d=$('pcDrawer'), b=$('pcDrawerBackdrop'); if(d) d.classList.add('hidden'); if(b) b.classList.add('hidden'); }
  function agentIdNum(a){ var id=String(a&&a.id||'').replace(/\D/g,''); return parseInt(id,10)||null; }
  function findAgent(id){ return allEmployees().filter(function(x){ return String(x.id)===String(id); })[0] || null; }
  /* ---------- Voice helpers: per-agent gender + voice ---------- */
  function pvvErr(d){ if(!d) return ''; if(typeof d==='string') return d; if(Array.isArray(d)) return d.map(function(x){ return (x&&(x.msg||x.message))||''; }).filter(Boolean).join(' '); return d.message||''; }
  function voiceMeta(a){ var g=String(a&&a.gender||'').trim().toLowerCase(); if(g!=='male'&&g!=='female') g=''; return {gender:g,voice:String(a&&a.voice||'').trim()}; }
  function voiceLabel(a){ var m=voiceMeta(a); if(!m.gender) return 'Voice loading…'; return (m.gender==='male'?'Male voice':'Female voice')+(m.voice?' · '+m.voice:''); }
  function storeAgentVoice(id,g,v){
    function patch(list){ if(!Array.isArray(list)) return; list.forEach(function(e){ if(e&&String(e.id)===String(id)){ if(g) e.gender=g; if(v) e.voice=v; } }); }
    patch(S.agents); patch(S.workforce&&S.workforce.employees);
  }
  function pvvPaintDrawer(agent,profile){
    var chip=$('pcVoiceChip'); if(!chip) return;
    var g=String((profile&&profile.gender)||agent.gender||'').trim().toLowerCase(); var v=String((profile&&profile.voice)||agent.voice||'').trim();
    chip.textContent=(profile&&profile.label)?profile.label+(v?' · '+v:''):voiceLabel({gender:g,voice:v});
    var box=$('pcVoiceChoose');
    if(box){ box.querySelectorAll('[data-vg]').forEach(function(b){ var on=b.getAttribute('data-vg')===g; b.classList.toggle('on',on); b.setAttribute('aria-pressed',on?'true':'false'); }); }
  }
  function openAgent(agent){
    if(!agent) return; var id=agentIdNum(agent); var color=colorFor(agent.department+agent.name);
    var skills=(agent.skills||[]).map(function(s){ return '<span class="pv-tag">'+esc(String(s).trim())+'</span>'; }).join('');
    var tools=(agent.tools||[]).map(function(t){ return '<span class="pv-tag grey">'+esc(t)+'</span>'; }).join('');
    var html='<div class="pv-detail-top"><div class="pv-detail-avatar" style="background:'+color+'">'+esc(initials(agent.name))+'</div><div><h3>'+esc(agent.name)+'</h3><p>'+esc(agent.role||'AI specialist')+' · '+esc(deptLabel(agent.department))+'</p></div></div>'
      +'<div class="pv-tagrow"><span class="pv-tag green">'+esc(statusWord(agent.status))+'</span><span class="pv-tag grey">'+esc(agent.current_task&&!/^waiting for work$/i.test(String(agent.current_task).trim())?agent.current_task:'abhi koi task nahi')+'</span></div>'
      +'<div id="pcAgentWork" class="as-work"></div>'
      +'<button class="pv-btn pv-talk-agent" type="button" id="pcTalkAgent"><svg class="pvt-mic" viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8"/></svg>Talk to '+esc(pvvFirstName(agent)||agent.name)+'</button>'
      +'<h4>Skills</h4><div class="pv-tagrow">'+(skills||'<span class="pv-tag grey">General assistant</span>')+'</div>'
      +(window.AgentScreen?'':'<h4>Tools</h4><div class="pv-tagrow">'+(tools||'<span class="pv-tag grey">No tools connected yet</span>')+'</div>')
      +'<h4>Ask this agent</h4>'
      +'<div class="pv-voice-row"><div class="pv-voice-info"><span class="pv-voice-lab">आवाज़</span><span class="pv-voice-chip" id="pcVoiceChip">'+esc(voiceLabel(agent))+'</span></div>'
      +'<div class="pv-voice-choose" id="pcVoiceChoose" role="group" aria-label="आवाज़ — voice gender"><button type="button" data-vg="male" aria-pressed="false">Male</button><button type="button" data-vg="female" aria-pressed="false">Female</button></div></div>'
      +'<form class="pv-ask" id="pcAskForm"><input id="pcAskInput" placeholder="Ask in Hindi or English..." autocomplete="off"/><button class="pv-btn" type="submit">Ask</button></form><div id="pcAskOut"></div>';
    openDrawer('<div><h3>'+esc(agent.name)+'</h3><p>'+esc(agent.role||'AI specialist')+'</p></div>',html);
    if(window.AgentScreen && window.AgentScreen.mount){ try{ window.AgentScreen.mount(agent); }catch(e){} }
    var talkAgent=document.getElementById('pcTalkAgent'); if(talkAgent) talkAgent.onclick=function(){ openAssistant(pvvFirstName(agent)||''); };
    pvvPaintDrawer(agent,null);
    if(id){ getJSON('/api/agents/'+id+'/voice-profile').then(function(p){ if(p){ storeAgentVoice(id,p.gender,p.voice); pvvPaintDrawer(agent,p); } }).catch(function(){}); }
    var choose=$('pcVoiceChoose');
    if(choose) choose.addEventListener('click', async function(ev){
      var b=ev.target.closest('[data-vg]'); if(!b||!id||choose.classList.contains('busy')) return;
      var g=b.getAttribute('data-vg'); if(b.classList.contains('on')&&!choose.classList.contains('busy')) { /* re-affirm is harmless */ }
      choose.classList.add('busy'); choose.querySelectorAll('[data-vg]').forEach(function(x){ x.disabled=true; });
      try{
        var res=await fetch('/api/agents/'+id+'/voice',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({gender:g})});
        var data=await res.json().catch(function(){return {};});
        if(!res.ok) throw new Error(pvvErr(data.detail)||('HTTP '+res.status));
        var ng=data.gender||g, nv=data.voice||''; storeAgentVoice(id,ng,nv); pvvPaintDrawer(agent,data);
        toast('आवाज़ set: '+(ng==='male'?'Male':'Female')+(nv?' · '+nv:''));
      }catch(e){ toast('Voice change nahi hua: '+(e.message||'try again')); }
      choose.classList.remove('busy'); choose.querySelectorAll('[data-vg]').forEach(function(x){ x.disabled=false; });
    });
    var f=$('pcAskForm'); if(f) f.addEventListener('submit', async function(ev){
      ev.preventDefault(); var text=($('pcAskInput').value||'').trim(); if(!text) return; if(!id){ $('pcAskOut').innerHTML='<div class="pv-result err">This agent has no saved id yet.</div>'; return; }
      $('pcAskOut').innerHTML='<div class="pv-answer">Soch rahi hoon…</div>';
      try{
        var res=await fetch('/api/agents/'+id+'/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:text,language:''})});
        var data=await res.json(); if(!res.ok) throw new Error(pvvErr(data.detail)||('HTTP '+res.status));
        var out=$('pcAskOut'); out.innerHTML='<div class="pv-answer">'+esc(data.answer||'No answer returned.')+'</div>';
        if(data.audio_base64){
          var url='data:'+(data.audio_mime||'audio/wav')+';base64,'+data.audio_base64;
          out.innerHTML+='<button type="button" class="pv-replay" id="pcAskReplay">▶ Replay answer</button>';
          var au=new Audio(url); var pr=au.play(); if(pr&&pr.catch) pr.catch(function(){});
          var rb=$('pcAskReplay'); if(rb) rb.onclick=function(){ try{ au.currentTime=0; au.play().catch(function(){}); }catch(e){} };
        }
      }catch(e){ $('pcAskOut').innerHTML='<div class="pv-result err">'+esc(e.message||'Agent did not answer')+'</div>'; }
    });
  }

  /* ---------- Name-based voice assistant (SpeechRecognition + per-agent voice) ---------- */
  var PVV={rec:null,listening:false,lang:'hi-IN',retryLang:false,finalText:'',interim:'',audio:null,audioUrl:'',audioEl:null,seq:0,panel:null,error:'',SR:null,handsfree:false,hfMuted:false,hfRec:null,hfTimer:null,speaking:false,activeAgentId:null,historyByAgent:{}};
  var PVV_DEVA={'अ':'a','आ':'aa','इ':'i','ई':'ee','उ':'u','ऊ':'oo','ऋ':'ri','ए':'e','ऐ':'ai','ओ':'o','औ':'au','ा':'aa','ि':'i','ी':'ee','ु':'u','ू':'oo','ृ':'ri','े':'e','ै':'ai','ो':'o','ौ':'au','ं':'n','ँ':'n','ः':'h','्':'','क':'k','ख':'kh','ग':'g','घ':'gh','ङ':'ng','च':'ch','छ':'chh','ज':'j','झ':'jh','ञ':'ny','ट':'t','ठ':'th','ड':'d','ढ':'dh','ण':'n','त':'t','थ':'th','द':'d','ध':'dh','न':'n','प':'p','फ':'ph','ब':'b','भ':'bh','म':'m','य':'y','र':'r','ल':'l','ळ':'l','व':'v','श':'sh','ष':'sh','स':'s','ह':'h','क़':'q','ख़':'kh','ग़':'gh','ज़':'z','ड़':'r','ढ़':'rh','फ़':'f','ॉ':'o','ॅ':'e','़':'','ऽ':''};
  function pvvToLatin(s){ s=String(s||''); var out=''; for(var i=0;i<s.length;i++){ var ch=s.charAt(i); var m=PVV_DEVA[ch]; out+=(m!==undefined?m:ch); } return out; }
  function pvvLatin(s){ return pvvToLatin(s).toLowerCase().replace(/[^a-z]/g,''); }
  function pvvSkel(s){ var l=pvvLatin(s); var v=l.replace(/[aeiou]/g,''); return v||l; }
  function pvvFirstName(a){ return String(a&&a.name||'').trim().split(/\s+/)[0]||''; }
  function pvvTokens(text){
    var raw=String(text||'').split(/[^A-Za-z\u0900-\u097F]+/); var out=[];
    raw.forEach(function(t){ var lat=pvvLatin(t); if(lat) out.push({lat:lat,sk:pvvSkel(t)}); });
    return out;
  }
  function findAgentByName(text){
    var list=allEmployees().filter(function(a){ return pvvFirstName(a); });
    var toks=pvvTokens(text); if(!list.length||!toks.length) return null;
    var best=null;
    list.forEach(function(a){
      var fn=pvvFirstName(a); var lat=pvvLatin(fn); if(!lat) return; var sk=pvvSkel(fn);
      toks.forEach(function(t){
        var s=0;
        if(t.lat===lat) s=100;
        else if(t.lat.length>=3&&lat.length>=3&&t.sk===sk) s=80+(t.lat.length===lat.length?5:0);
        else if(lat.length>=4&&t.lat.length>=4&&(t.lat.indexOf(lat)===0||lat.indexOf(t.lat)===0)) s=60;
        if(s>0){ var dl=Math.abs(t.lat.length-lat.length); if(!best||s>best.score||(s===best.score&&dl<best.dl)){ best={agent:a,name:fn,score:s,dl:dl}; } }
      });
    });
    return best;
  }
  function pvvSetActive(a){ if(!a) return; PVV.activeAgentId=String(agentIdNum(a)||a.id||''); pvvPaintActive(); }
  function pvvActiveAgent(){ if(PVV.activeAgentId==null) return null; var list=allEmployees(); for(var i=0;i<list.length;i++){ if(String(agentIdNum(list[i]))===String(PVV.activeAgentId)) return list[i]; } return null; }
  function pvvPaintActive(){ var el=$('pvVoiceActive'); if(!el) return; var a=pvvActiveAgent(); if(!a){ el.classList.add('hidden'); el.textContent=''; return; } var nm=pvvFirstName(a)||a.name||''; el.textContent=nm+' se baat jaari hai'; el.classList.remove('hidden'); }
  function pvvStatus(t){ var s=$('pvVoiceStatus'); if(s) s.textContent=t; }
  function pvvHeard(t){ var s=$('pvVoiceHeard'); if(s) s.textContent=t; }
  function pvvAudioGraph(){
    var AC=window.AudioContext||window.webkitAudioContext; if(!AC) return null;
    try{
      if(!PVV.audioCtx){ PVV.audioCtx=new AC(); PVV.analyser=PVV.audioCtx.createAnalyser(); PVV.analyser.fftSize=512; PVV.analyser.smoothingTimeConstant=0.55; PVV.analyser.connect(PVV.audioCtx.destination); }
      if(PVV.audioCtx.state==='suspended'){ var pr=PVV.audioCtx.resume(); if(pr&&pr.catch) pr.catch(function(){}); }
      return PVV.audioCtx;
    }catch(e){ return null; }
  }
  function pvvPlay(url){
    try{
      PVV.audioUrl=url;
      if(PVV.srcNode){ try{ PVV.srcNode.disconnect(); }catch(e){} PVV.srcNode=null; }
      if(PVV.audioEl){ try{ PVV.audioEl.onended=null; PVV.audioEl.onerror=null; PVV.audioEl.pause(); }catch(e){} }
      var au=new Audio(); PVV.audioEl=au;
      var ctx=pvvAudioGraph();
      if(ctx){ try{ PVV.srcNode=ctx.createMediaElementSource(au); PVV.srcNode.connect(PVV.analyser); }catch(e){ PVV.srcNode=null; } }
      au.src=url; try{ au.currentTime=0; }catch(e){}
      PVV.speaking=true;
      if(window.PVAvatarStage){
        if(window.PVAvatarStage.setAnalyser) window.PVAvatarStage.setAnalyser(ctx?PVV.analyser:null);
        if(PVV.activeAgentId && window.PVAvatarStage.setSpeaker) window.PVAvatarStage.setSpeaker(PVV.activeAgentId);
      }
      au.onended=pvvHfAfterSpeech; au.onerror=pvvHfAfterSpeech;
      var p=au.play(); if(p&&p.catch) p.catch(function(){ pvvHfAfterSpeech(); });
    }catch(e){ pvvHfAfterSpeech(); }
  }
  function pvvReset(){
    PVV.finalText=''; PVV.interim=''; PVV.seq++; PVV.audioUrl='';
    if(PVV.audioEl){ try{ PVV.audioEl.pause(); }catch(e){} PVV.audioEl=null; }
    pvvPcmStop();
    var a=$('pvVoiceAnswer'); if(a){ a.classList.add('hidden'); a.innerHTML=''; }
    var r=$('pvVoiceReplay'), g=$('pvVoiceAgain'); if(r) r.classList.add('hidden'); if(g) g.classList.add('hidden');
    pvvHeard(''); pvvStatus('Mic tap karo aur apne teammate ka naam bolo');
  }
  function pvvStop(){ PVV.listening=false; try{ if(PVV.rec){ PVV.rec.onend=null; PVV.rec.stop(); } }catch(e){} var m=$('pvVoiceMic'); if(m){ m.classList.remove('listening'); m.setAttribute('aria-pressed','false'); } }
  function pvvClose(){
    PVV.finalText=''; PVV.interim=''; PVV.seq++; pvvStop(); pvvPcmStop(); PVV.activeAgentId=null; PVV.historyByAgent={}; pvvPaintActive();
    var p=$('pvVoicePanel'), b=$('pvVoiceBackdrop'); if(p) p.classList.add('hidden'); if(b) b.classList.add('hidden');
    document.body.classList.remove('pvv-open');
    if(PVV.audioEl){ try{ PVV.audioEl.pause(); }catch(e){} }
    PVV.speaking=false; if(PVV.handsfree){ pvvHfStop(); pvvHfPaintMute(); }
  }
  function pvvListen(lang){
    if(!PVV.SR) return;
    var rec; try{ rec=new PVV.SR(); }catch(e){ pvvStatus('Voice start nahi ho payi. Neeche likh kar poochho.'); return; }
    PVV.rec=rec; PVV.lang=lang; PVV.listening=true;
    rec.lang=lang; rec.continuous=false; rec.interimResults=true; rec.maxAlternatives=3;
    rec.onstart=function(){ if(rec!==PVV.rec) return; pvvStatus('Sun rahi hoon…'); var m=$('pvVoiceMic'); if(m){ m.classList.add('listening'); m.setAttribute('aria-pressed','true'); } };
    rec.onresult=function(ev){ if(rec!==PVV.rec) return; var fin='', inter=''; for(var i=ev.resultIndex;i<ev.results.length;i++){ var r=ev.results[i]; if(r.isFinal) fin+=r[0].transcript; else inter+=r[0].transcript; } PVV.finalText=fin; PVV.interim=inter; pvvHeard('“'+(fin||inter).trim()+'”'); };
    rec.onerror=function(ev){
      if(rec!==PVV.rec) return;
      var err=(ev&&ev.error)||'';
      if((err==='language-not-supported'||err==='bad-grammar')&&lang==='hi-IN'&&!PVV.retryLang){ PVV.retryLang=true; PVV.listening=false; try{ rec.onend=null; rec.abort(); }catch(e){} pvvListen('en-IN'); return; }
      PVV.error=err;
      if(err==='not-allowed'||err==='service-not-allowed') pvvStatus('Mic permission nahi mila. Browser me mic allow karo, ya neeche likh kar poochho.');
      else if(err==='no-speech') pvvStatus('Kuch suna nahi. Phir se mic tap karo.');
      else if(err==='audio-capture') pvvStatus('Mic nahi mila. Neeche likh kar poochho.');
      else if(err==='network') pvvStatus('Voice service network par nahi mili. Neeche likh kar poochho.');
      else if(err!=='aborted') pvvStatus('Sun nahi payi ('+err+'). Phir se try karo ya likh kar poochho.');
    };
    rec.onend=function(){
      if(rec!==PVV.rec) return;
      PVV.listening=false; var m=$('pvVoiceMic'); if(m){ m.classList.remove('listening'); m.setAttribute('aria-pressed','false'); }
      var text=(PVV.finalText||PVV.interim||'').trim(); var hadErr=PVV.error; PVV.error='';
      if(text) pvvRoute(text);
      else if(!hadErr) pvvStatus('Kuch suna nahi. Phir se mic tap karo.');
    };
    try{ rec.start(); }catch(e){ PVV.listening=false; pvvStatus('Voice start nahi ho payi. Neeche likh kar poochho.'); }
  }
  function pvvMic(){
    pvvHfHold();
    if(PVV.listening){ pvvStop(); pvvStatus('Ruk gaya. Phir se mic tap karo.'); return; }
    if(!PVV.SR) return;
    pvvReset(); PVV.retryLang=false; PVV.error=''; pvvListen('hi-IN');
  }
  function pvvPcmStop(){
    PVV.audioGen=(PVV.audioGen||0)+1; PVV.pcmNext=0; PVV.pcmCount=0;
    var nodes=PVV.pcmNodes||[];
    for(var i=0;i<nodes.length;i++){ try{ nodes[i].onended=null; nodes[i].stop(); }catch(e){} try{ nodes[i].disconnect(); }catch(e){} }
    PVV.pcmNodes=[];
  }
  function pvvPcmChunk(b64){
    try{
      var ctx=pvvAudioGraph(); if(!ctx||!PVV.analyser) return false;
      var raw=atob(String(b64||'')); var len=raw.length>>1; if(!len) return true;
      var buf=ctx.createBuffer(1,len,24000); var ch=buf.getChannelData(0);
      for(var i=0;i<len;i++){ var v=raw.charCodeAt(2*i)|(raw.charCodeAt(2*i+1)<<8); if(v>=32768) v-=65536; ch[i]=v/32768; }
      var src=ctx.createBufferSource(); src.buffer=buf; src.connect(PVV.analyser);
      var gen=PVV.audioGen||0; var now=ctx.currentTime;
      if(!PVV.pcmNext||PVV.pcmNext<now+0.04) PVV.pcmNext=now+0.07;
      PVV.pcmCount=(PVV.pcmCount||0)+1; PVV.audioStarted=true; PVV.speaking=true;
      if(!PVV.pcmNodes) PVV.pcmNodes=[]; PVV.pcmNodes.push(src);
      if(window.PVAvatarStage){ if(window.PVAvatarStage.setAnalyser) window.PVAvatarStage.setAnalyser(PVV.analyser); if(PVV.activeAgentId && window.PVAvatarStage.setSpeaker) window.PVAvatarStage.setSpeaker(PVV.activeAgentId); }
      src.onended=function(){ PVV.pcmCount=Math.max(0,(PVV.pcmCount||0)-1); var ix=PVV.pcmNodes.indexOf(src); if(ix>=0) PVV.pcmNodes.splice(ix,1); if(PVV.pcmCount===0 && PVV.streamDone && (PVV.audioGen||0)===gen){ PVV.pcmNext=0; pvvHfAfterSpeech(); } };
      src.start(PVV.pcmNext); PVV.pcmNext+=buf.duration; return true;
    }catch(e){ return false; }
  }
  async function pvvAsk(agent,question,heardName){
    var id=agentIdNum(agent); if(!id){ pvvStatus(heardName+' ka id nahi mila.'); return; }
    pvvSetActive(agent); var hkey=PVV.activeAgentId; var prevHist=(PVV.historyByAgent[hkey]||[]).slice(-8);
    meetAsking(agent,heardName);
    meetBanterPause();
    var mine=++PVV.seq; var vm=voiceMeta(agent);
    var ans=$('pvVoiceAnswer'); ans.classList.remove('hidden'); ans.innerHTML='<span class="pvv-thinking">Soch raha hai…</span>';
    var rep=$('pvVoiceReplay'), again=$('pvVoiceAgain'); rep.classList.add('hidden'); again.classList.add('hidden');
    pvvPcmStop(); PVV.streamDone=false; PVV.audioStarted=false;
    if(PVV.audioEl){ try{ PVV.audioEl.onended=null; PVV.audioEl.onerror=null; PVV.audioEl.pause(); }catch(e){} PVV.audioEl=null; } PVV.audioUrl='';
    pvvStatus(heardName+' sun raha hai');
    pvvHeard('“'+question+'”'+(vm.gender?' · '+(vm.gender==='male'?'Male voice':'Female voice')+(vm.voice?' ('+vm.voice+')':''):''));
    try{
      var res=await fetch('/api/agents/'+id+'/ask/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:question,language:PVV.lang==='hi-IN'?'hi':(PVV.lang==='en-IN'?'en':''),history:prevHist})});
      if(!res.ok){ var errData=await res.json().catch(function(){return {};}); throw new Error(pvvErr(errData.detail)||('HTTP '+res.status)); }
      var reader=res.body && res.body.getReader ? res.body.getReader() : null;
      if(!reader) throw new Error('Is browser me stream support nahi hai');
      var decoder=new TextDecoder(); var buf=''; var liveTxt=''; var doneTxt=''; var streamErr=''; var sawAudio=false; var doneSeen=false;
      function applyText(t){ ans.innerHTML='<span class="pvv-who">'+esc(heardName)+'</span><span class="pvv-text">'+esc(t)+'</span>'; }
      function handle(ev){
        if(!ev||!ev.type) return;
        if(ev.type==='text'){ if(ev.text){ liveTxt+=ev.text; applyText(liveTxt); meetAnswer(agent,liveTxt); } }
        else if(ev.type==='audio'){
          if(ev.format==='pcm16'||String(ev.audio_mime||ev.mime||'').indexOf('pcm')>=0){ if(pvvPcmChunk(ev.audio_base64)) sawAudio=true; }
          else if(ev.audio_base64){ sawAudio=true; pvvPcmStop(); if(PVV.audioEl){ try{ PVV.audioEl.onended=null; PVV.audioEl.onerror=null; PVV.audioEl.pause(); }catch(e){} PVV.audioEl=null; } PVV.audioUrl='data:'+(ev.audio_mime||ev.mime||'audio/wav')+';base64,'+ev.audio_base64; rep.classList.remove('hidden'); pvvPlay(PVV.audioUrl); }
        } else if(ev.type==='interrupted'){ pvvPcmStop(); if(PVV.audioEl){ try{ PVV.audioEl.pause(); }catch(e){} } pvvStatus('Ruk gaya — bolo, sun rahi hoon'); }
        else if(ev.type==='error'){ streamErr=ev.message||'Live audio stream interrupted'; }
        else if(ev.type==='done'){ doneSeen=true; doneTxt=(ev.answer||'').trim() || doneTxt; }
      }
      while(true){
        var rd=await reader.read(); if(rd.done) break;
        buf+=decoder.decode(rd.value,{stream:true}); var nl;
        while((nl=buf.indexOf('\n'))>=0){ var line=buf.slice(0,nl).trim(); buf=buf.slice(nl+1); if(!line) continue; var ev=null; try{ ev=JSON.parse(line); }catch(e){} handle(ev); }
      }
      buf+=decoder.decode(); if(buf.trim()){ try{ handle(JSON.parse(buf.trim())); }catch(e){} }
      if(mine!==PVV.seq) return;
      var finalTxt=(doneTxt||liveTxt||'').trim();
      if(!finalTxt && streamErr) throw new Error(streamErr);
      if(!finalTxt && sawAudio) finalTxt='(awaaz mein jawab aaya)';
      if(!finalTxt) finalTxt='No answer returned.';
      applyText(finalTxt);
      if(window.PVHERO3D && window.PVHERO3D.talk){ try{ window.PVHERO3D.talk(heardName); }catch(e){} }
      meetAnswer(agent, finalTxt);
      again.classList.remove('hidden');
      if(doneTxt||liveTxt){ var hist=PVV.historyByAgent[hkey]||[]; hist.push({role:'user',text:String(question||'').slice(0,1500)}); hist.push({role:'assistant',text:String(finalTxt).slice(0,4000)}); PVV.historyByAgent[hkey]=hist.slice(-8); pvvPaintActive(); }
      PVV.streamDone=true;
      var audioStill=(PVV.pcmCount||0)>0 || (PVV.audioEl && !PVV.audioEl.paused && !PVV.audioEl.ended);
      if(!doneSeen && !streamErr) pvvStatus(heardName+' ka jawab aa gaya');
      if(!audioStill){ if(sawAudio && !((PVV.audioEl&&!PVV.audioEl.paused))) pvvStatus(heardName+' sun raha hai · jawab poora hua'); pvvHfAfterSpeech(); }
    }catch(e){
      if(mine!==PVV.seq) return;
      pvvPcmStop(); PVV.streamDone=true;
      ans.innerHTML='<span class="pvv-text pvv-err">'+esc(e.message||'Agent did not answer')+'</span>';
      meetAnswer(agent, e.message||'Agent did not answer'); again.classList.remove('hidden');
      pvvStatus('Jawab nahi mila — phir try karo ya neeche likho.'); pvvHfAfterSpeech();
    }
  }
  function pvvRoute(text){
    var q=String(text||'').trim(); if(!q) return;
    if(!allEmployees().length){ pvvStatus('Roster abhi load ho raha hai - ek second baad phir try karo.'); $('pvVoiceAgain').classList.remove('hidden'); return; }
    var toks=pvvTokens(q); var first=(toks[0]&&toks[0].lat)||'';
    var headHit=first?findAgentByName(first):null;
    var anyHit=headHit||findAgentByName(q);
    var active=pvvActiveAgent();
    if(headHit){ pvvSetActive(headHit.agent); pvvAsk(headHit.agent,q,headHit.name); return; }
    if(anyHit && !active){ pvvSetActive(anyHit.agent); pvvAsk(anyHit.agent,q,anyHit.name); return; }
    if(active){ var nm=pvvFirstName(active)||active.name; pvvAsk(active,q,nm); return; }
    pvvStatus('Naam samajh nahi aaya. Pehle teammate ka naam bolo - jaise Amit, aaj kitna kaam hua?'); pvvHeard('"'+q+'"'); $('pvVoiceAgain').classList.remove('hidden');
  }
  /* ---------- hands-free "Alexa" mode: page khud sunta hai, naam bolo bas ---------- */
  function pvvHfPaint(){
    var b=$('pvHfBtn'); if(!b) return;
    b.textContent = PVV.handsfree ? '🎙 सुन रही हूँ — नाम बोलिए' : '🎙 Naam bolkar poochho';
    b.style.background = PVV.handsfree ? '#0f7a4a' : '#111827';
    b.setAttribute('aria-pressed', PVV.handsfree ? 'true' : 'false');
  }
  function pvvHfToast(msg){ var b=$('pvHfBtn'); if(!b) return; b.textContent=msg; setTimeout(function(){ pvvHfPaint(); }, 4500); }
  function pvvHfHold(){
    clearTimeout(PVV.hfTimer);
    try{ if(PVV.hfRec){ PVV.hfRec.onend=null; PVV.hfRec.onresult=null; PVV.hfRec.onerror=null; PVV.hfRec.stop(); } }catch(e){}
    PVV.hfRec=null;
  }
  function pvvHfAfterSpeech(){
    PVV.speaking=false;
    if(window.PVAvatarStage && window.PVAvatarStage.setAnalyser) window.PVAvatarStage.setAnalyser(null);
    if(MEET && MEET.el) meetSetSpeak(null);
    meetBanterResume();
    if(PVV.handsfree){ clearTimeout(PVV.hfTimer); PVV.hfTimer=setTimeout(pvvHfListen, 420); }
  }
  function pvvHfStart(){
    PVV.SR=PVV.SR||window.SpeechRecognition||window.webkitSpeechRecognition||null;
    if(!PVV.SR){ pvvHfToast('Is browser me voice sunna supported nahi hai'); return; }
    if(PVV.handsfree) return;
    PVV.handsfree=true; pvvHfPaint(); pvvHfPaintMute(); pvvStatus('Sun rahi hoon - naam bolo, jaise Amit, aaj kitna kaam hua?'); pvvHfListen();
  }
  function pvvHfStop(){ PVV.handsfree=false; pvvHfHold(); pvvHfPaint(); }
  function pvvHfPaintMute(){ var b=document.getElementById('pvVoiceMute'); if(!b) return; b.textContent=PVV.handsfree?'Listening - tap to mute':(PVV.hfMuted?'Muted - tap to talk':'Tap to talk'); b.setAttribute('aria-pressed', PVV.handsfree?'true':'false'); b.classList.toggle('muted', !PVV.handsfree); }
  function pvvHfToggleMute(){ if(PVV.handsfree){ PVV.hfMuted=true; pvvHfStop(); pvvStatus('Mic muted - tap the pill to talk again'); } else { PVV.hfMuted=false; pvvHfStart(); } pvvHfPaintMute(); }
  function pvvHfListen(){
    if(!PVV.handsfree || !PVV.SR || PVV.listening || PVV.speaking) return;
    var rec; try{ rec=new PVV.SR(); }catch(e){ return; }
    PVV.hfRec=rec; rec.lang='hi-IN'; rec.continuous=true; rec.interimResults=true; rec.maxAlternatives=1;
    var handled=false;
    rec.onresult=function(ev){
      if(rec!==PVV.hfRec || handled) return;
      var fin=''; for(var i=ev.resultIndex;i<ev.results.length;i++){ var r=ev.results[i]; if(r.isFinal) fin+=r[0].transcript+' '; }
      fin=fin.trim(); if(!fin) return;
      pvvHfOnHeard(fin, function(){ handled=true; });
    };
    rec.onerror=function(ev){
      if(rec!==PVV.hfRec) return;
      var err=(ev&&ev.error)||'';
      if(err==='not-allowed'||err==='service-not-allowed'){ PVV.handsfree=false; pvvHfPaint(); pvvHfToast('Mic allow karo — ek baar Allow, phir bina click'); }
      else if(err==='language-not-supported'||err==='bad-grammar'){ try{ rec.lang='en-IN'; }catch(e){} }
    };
    rec.onend=function(){
      if(rec!==PVV.hfRec) return;
      PVV.hfRec=null;
      if(PVV.handsfree && !PVV.listening && !PVV.speaking){ clearTimeout(PVV.hfTimer); PVV.hfTimer=setTimeout(pvvHfListen, 300); }
    };
    try{ rec.start(); }catch(e){ PVV.hfRec=null; if(PVV.handsfree) PVV.hfTimer=setTimeout(pvvHfListen, 900); }
  }
  function pvvMeetingCommand(text){
    var raw=String(text||'');
    var t=' '+pvvToLatin(raw).toLowerCase().replace(/[^a-z]+/g,' ')+' ';
    var meet=/\b(meeting|meetng|miti?ng|meetin|mitin)\b/.test(t) || /(मीटिंग|मिटिंग)/.test(raw);
    if(meet) return /\b(khatam|khatm|khatma|band|end|over|samapt|samaapt|wind|khallas)\b/.test(t) ? 'stop' : 'start';
    if(/\b(sab|sabko|sablog|team|sabhi)\b/.test(t) && /\b(wapas|apni|jagah|jaga|jagha|seat|kaam|desk)\b/.test(t)) return 'stop';
    return '';
  }
  function pvvQuestionFor(text, name){
    var rest=String(text||'').replace(new RegExp(name,'ig'),' ').replace(/[\s,.;:!?।]+/g,' ').trim();
    if(rest.length<3) return String(text||'').trim()+' aaj ka update do';
    return String(text||'').trim();
  }
  function pvvHfOnHeard(text, mark){
    var mode=pvvMeetingCommand(text);
    if(mode){ mark(); pvvMeetingRun(mode); return; }
    meetHeard(text);
    var toks=pvvTokens(text); var first=(toks[0]&&toks[0].lat)||'';
    var headHit=first?findAgentByName(first):null;
    var anyHit=headHit||findAgentByName(text);
    var active=pvvActiveAgent();
    var agent=null, nm='';
    if(headHit){ agent=headHit.agent; nm=headHit.name; }
    else if(anyHit && !active){ agent=anyHit.agent; nm=anyHit.name; }
    else if(active){ agent=active; nm=pvvFirstName(active)||active.name; }
    if(!agent){ pvvStatus('Naam bolkar shuru karo - Amit, Neha...'); return; }
    pvvSetActive(agent); mark();
    pvvHfAsk(agent, nm, text);
  }
  function pvvShowPanel(){
    pvvEnsure();
    PVV.SR=PVV.SR||window.SpeechRecognition||window.webkitSpeechRecognition||null;
    var b=$('pvVoiceBackdrop'), p=$('pvVoicePanel'); if(b) b.classList.remove('hidden'); if(p) p.classList.remove('hidden');
    document.body.classList.add('pvv-open');
  }
  function pvvMeetingRun(mode){
    var on=(mode!=='stop');
    pvvHfHold(); PVV.speaking=true;
    pvvShowPanel();
    var ans=$('pvVoiceAnswer'); var again=$('pvVoiceAgain'), rep=$('pvVoiceReplay');
    if(rep) rep.classList.add('hidden'); if(again) again.classList.add('hidden');
    if(window.PVHERO3D && window.PVHERO3D.meeting){ try{ window.PVHERO3D.meeting(on); }catch(e){} }
    if(ans){ ans.classList.remove('hidden'); ans.innerHTML = on
      ? '<span class="pvv-text">Sab log meeting table par aa gaye hain. Ab kisi ka bhi naam lo — ek-ek karke apna update denge.</span>'
      : '<span class="pvv-text">Meeting khatam — sab apni-apni jagah wapas chale gaye.</span>'; }
    pvvHeard('');
    pvvStatus(on ? 'Meeting chal rahi hai — ek-ek naam bolo' : 'Meeting khatam');
    PVV.speaking=false;
    if(PVV.handsfree){ clearTimeout(PVV.hfTimer); PVV.hfTimer=setTimeout(pvvHfListen, 500); }
  }
  function pvvHfAsk(agent, name, text){
    pvvHfHold(); PVV.speaking=true;
    pvvShowPanel();
    var ans=$('pvVoiceAnswer'); if(ans){ ans.innerHTML=''; }
    var rep=$('pvVoiceReplay'), again=$('pvVoiceAgain'); if(rep) rep.classList.add('hidden'); if(again) again.classList.add('hidden');
    pvvHeard('“'+text+'”');
    if(window.PVHERO3D && window.PVHERO3D.talk){ try{ window.PVHERO3D.talk(name); }catch(e){} }
    pvvAsk(agent, pvvQuestionFor(text, name), name);
  }
  function pvvHfBoot(){
    PVV.SR=PVV.SR||window.SpeechRecognition||window.webkitSpeechRecognition||null;
    if($('pvHfBtn')) return;
    var b=document.createElement('button');
    b.id='pvHfBtn'; b.type='button'; b.setAttribute('aria-pressed','false');
    b.style.cssText='position:fixed;right:14px;bottom:86px;z-index:9999;border:0;border-radius:999px;padding:11px 16px;background:#111827;color:#fff;font:600 13px/1.2 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;box-shadow:0 8px 24px rgba(0,0,0,.30);cursor:pointer;letter-spacing:.1px;max-width:70vw';
    b.onclick=function(){ meetOpen(); };
    document.body.appendChild(b);
    pvvHfPaint();
    if(!PVV.SR) return;
  }

  /* ---------- FE-PROD-07: meeting call screen ---------- */
  var MEET={el:null,stream:null,camOn:true,captions:true,timer:null,t0:0,speakingId:null,agents:[],facing:'user',camToken:0,banter:{turns:[],i:0,source:'',roster:0,on:false,paused:false,tok:0,timer:null,cur:null}};
  var MEET_COLORS=['#3b82f6','#22c55e','#f97316','#eab308'];
  var MEET_MASCOTS=["data:image/webp;base64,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","data:image/webp;base64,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","data:image/webp;base64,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","data:image/webp;base64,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"];
  function meetAgentPool(){
    var all=allEmployees(), out=[], used={};
    all.forEach(function(a){ if(out.length<1 && /senior|head/i.test(String(a.role||''))){ out.push(a); used[String(a.id)]=1; } });
    ['leads','calling','followup','content'].forEach(function(d){ var list=agentsFor(d)||[]; for(var i=0;i<list.length;i++){ var a=list[i]; if(out.length<4 && !used[String(a.id)]){ out.push(a); used[String(a.id)]=1; break; } } });
    all.forEach(function(a){ if(out.length<4 && !used[String(a.id)]){ out.push(a); used[String(a.id)]=1; } });
    return out.slice(0,4);
  }
  function meetEnsure(){
    if(MEET.el) return MEET.el;
    pvvEnsure();
    var d=document.createElement('div'); d.id='pvMeet'; d.className='pvm hidden';
    d.setAttribute('role','dialog'); d.setAttribute('aria-modal','true'); d.setAttribute('aria-label','Team update meeting');
    d.innerHTML=''
      +'<div class="pvm-sheet">'
      +'<div class="pvm-head"><button type="button" id="pvMeetBack" class="pvm-back" aria-label="Back"><svg viewBox="0 0 24 24"><path d="M15 5l-7 7 7 7"/></svg></button><div class="pvm-title"><b>Team update meeting</b><i class="pvm-dot"></i><span class="pvm-time" id="pvMeetTimer">00:00</span></div>'
      +'<div class="pvm-headbtns"><button type="button" id="pvMeetSpk" aria-label="Speaker"><svg viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9H4Z"/><path d="M16.5 8.5a5 5 0 0 1 0 7"/></svg></button>'
      +'<button type="button" id="pvMeetSwap" aria-label="Switch camera"><svg viewBox="0 0 24 24"><path d="M4 8h3l2-2h6l2 2h3v11H4V8Z"/><path d="M9 13a3 3 0 0 1 5-2M15 14a3 3 0 0 1-5 2"/></svg></button></div></div>'
      +'<div class="pvm-host" id="pvMeetHost"><video id="pvMeetVideo" autoplay muted playsinline></video>'
      +'<div class="pvm-hostph" id="pvMeetHostPh"><span class="pvm-av big" id="pvMeetHostAv">A</span><b>Aap (Host)</b><span class="pvm-sub" id="pvMeetHostMsg">Camera off</span><button type="button" id="pvMeetCamRetry" class="pvm-sub hidden" style="margin-top:8px;border:0;border-radius:999px;padding:8px 14px;background:#f97316;color:#111827;font:700 12px/1.2 system-ui,sans-serif;cursor:pointer">Camera retry</button></div>'
      +'<span class="pvm-tag">Aap \u00b7 Host</span></div>'
      +'<div class="pvm-grid" id="pvMeetGrid"></div>'
      +'<div class="pvm-caption" id="pvMeetCaption"><span class="pvm-chip" id="pvMeetChip">Aap \u00b7 Host</span><span class="pvm-text" id="pvMeetText">Naam bolo, jaise Amit, aaj kitna kaam hua?</span><span class="pvm-int hidden" id="pvMeetInt">\u26a1 Interrupt</span></div>'
      +'<form class="pvm-ask hidden" id="pvMeetForm" autocomplete="off"><input id="pvMeetInput" type="text" placeholder="Amit, aaj kitna kaam hua?" aria-label="Type a question"/><button type="submit">Ask</button></form>'
      +'<div class="pvm-controls">'
      +'<button type="button" id="pvMeetCam" aria-label="Camera" aria-pressed="true"><svg viewBox="0 0 24 24"><rect x="3" y="6" width="12" height="12" rx="2"/><path d="M15 10l5-3v10l-5-3"/></svg></button>'
      +'<button type="button" id="pvMeetMic" aria-label="Mute microphone" aria-pressed="false"><svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8"/></svg></button>'
      +'<button type="button" id="pvMeetReact" aria-label="Send a smile"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8.5 14.5a4.5 4.5 0 0 0 7 0M9 9.6h.01M15 9.6h.01"/></svg></button>'
      +'<button type="button" id="pvMeetMore" aria-label="More options"><svg viewBox="0 0 24 24"><circle cx="5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="19" cy="12" r="1.4"/></svg></button>'
      +'<button type="button" id="pvMeetEnd" class="pvm-end" aria-label="End call"><svg viewBox="0 0 24 24"><path d="M4 14c4-4 12-4 16 0l-2 3-3-1v-2a10 10 0 0 0-6 0v2l-3 1-2-3Z"/></svg><span>End call</span></button>'
      +'</div></div>';
    document.body.appendChild(d);
    MEET.el=d;
    $('pvMeetEnd').onclick=closeMeeting;
    $('pvMeetMic').onclick=meetToggleMic;
    $('pvMeetCam').onclick=meetToggleCam;
    var mr=$('pvMeetCamRetry'); if(mr) mr.onclick=function(ev){ if(ev&&ev.stopPropagation) ev.stopPropagation(); meetStartCam(); };
    var ms=$('pvMeetSwap'); if(ms) ms.onclick=meetSwitchCam;
    $('pvMeetBack').onclick=closeMeeting;
    $('pvMeetReact').onclick=meetReact;
    $('pvMeetMore').onclick=meetToggleAsk;
    $('pvMeetForm').addEventListener('submit',function(ev){ ev.preventDefault(); var inp=$('pvMeetInput'); var q=(inp.value||'').trim(); if(!q) return; inp.value=''; PVV.lang=''; pvvRoute(q); });
    $('pvMeetGrid').addEventListener('click',function(ev){ var t=ev.target.closest?ev.target.closest('.pvm-tile'):null; if(!t) return; var ag=findAgent(t.getAttribute('data-agent')); if(ag) pvvSetActive(ag); var f=$('pvMeetForm'), i=$('pvMeetInput'); if(f) f.classList.remove('hidden'); if(i){ i.value=t.getAttribute('data-name')+', '; try{ i.focus(); }catch(e){} } });
    return d;
  }
  function meetFillTiles(list){
    var g=$('pvMeetGrid'); if(!g) return;
    MEET.agents=list||meetAgentPool();
    g.innerHTML=MEET.agents.map(function(a,i){ var nm=pvvFirstName(a)||a.name; var c=MEET_COLORS[i%4]; return '<button class="pvm-tile" type="button" style="--c:'+c+'" data-agent="'+esc(a.id)+'" data-name="'+esc(nm)+'">'
      +'<span class="pvm-ring"><canvas class="pvm-ava" data-avatar-index="'+i+'" aria-hidden="true" style="width:100%;height:100%;display:block;border-radius:50%"></canvas></span>'
      +'<b>'+esc(a.name||nm)+'</b><span class="pvm-role">'+esc(a.role||'AI specialist')+'</span>'
      +'<i class="pvm-micg"><svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8"/></svg></i>'
      +'<span class="pvm-badge">'+esc(meetChip(a))+'</span>'
      +'<span class="pvm-wave" aria-hidden="true"><i></i><i></i><i></i><i></i></span></button>'; }).join('');
    if(window.PVAvatarStage && window.PVAvatarStage.mount){
      var cvs=g.querySelectorAll('canvas.pvm-ava');
      for(var ci=0;ci<cvs.length;ci++){ var ca=MEET.agents[parseInt(cvs[ci].getAttribute('data-avatar-index'),10)||ci]; if(ca) window.PVAvatarStage.mount(cvs[ci],ca,{index:ci}); }
    }
  }
  function meetChip(a){ var r=String((a&&((a.department||'')+' '+(a.role||'')+' '+(a.name||'')))||'').toLowerCase(); if(r.indexOf('lead')>=0) return 'Naye leads'; if(r.indexOf('call')>=0) return 'Call queue'; if(r.indexOf('follow')>=0) return 'Follow-up set'; if(r.indexOf('crm')>=0) return 'CRM updated'; if(r.indexOf('outreach')>=0) return 'Outreach sent'; if(r.indexOf('instagram')>=0) return 'Guide sent'; if(r.indexOf('facebook')>=0) return 'Ad live'; if(r.indexOf('content')>=0||r.indexOf('editor')>=0||r.indexOf('thumbnail')>=0||r.indexOf('design')>=0) return 'Draft ready'; return 'Online'; }
  function meetIdx(agent){ if(!agent||!MEET.agents) return -1; for(var i=0;i<MEET.agents.length;i++){ if(String(MEET.agents[i].id)===String(agent.id)) return i; } return -1; }
  function meetCaption(chip,text,idx,opts){
    var c=$('pvMeetChip'), t=$('pvMeetText'); if(!c) return;
    var cap=$('pvMeetCaption'), it=$('pvMeetInt');
    var isBanter=!!(opts&&opts.banter), isInt=isBanter&&!!(opts&&opts.interrupt);
    if(cap){ cap.classList.toggle('banter', isBanter); cap.classList.toggle('interrupt', isInt); if(isBanter&&opts.mood) cap.setAttribute('data-mood', opts.mood); else cap.removeAttribute('data-mood'); }
    if(it) it.classList.toggle('hidden', !isInt);
    if(idx===undefined||idx===null||idx<0){ c.innerHTML=''; c.textContent=chip; c.style.color='#f59e0b'; }
    else { c.innerHTML='<img src="'+MEET_MASCOTS[idx%4]+'" alt=""/>'; var sp=document.createElement('span'); sp.textContent=chip; c.appendChild(sp); c.style.color=MEET_COLORS[idx%4]; }
    if(t) t.textContent=text||'';
  }
  function meetHeard(text){ if(MEET && MEET.el && !MEET.el.classList.contains('hidden')){ meetCaption('Aap \u00b7 Host','\u201c'+text+'\u201d'); } }
  function meetSetSpeak(agent){
    if(!MEET || !MEET.el) return;
    var id=agent?String(agent.id):''; MEET.speakingId=id;
    if(agent && meetIdx(agent)<0 && MEET.agents.length){ MEET.agents[MEET.agents.length-1]=agent; meetFillTiles(MEET.agents.slice()); }
    var tiles=MEET.el.querySelectorAll('.pvm-tile');
    for(var i=0;i<tiles.length;i++){ tiles[i].classList.toggle('speaking', tiles[i].getAttribute('data-agent')===id); tiles[i].classList.remove('interrupting'); }
    if(window.PVAvatarStage && window.PVAvatarStage.setSpeaker) window.PVAvatarStage.setSpeaker(id||null);
  }
  function meetAsking(agent,heardName){ if(!MEET || !MEET.el) return; meetSetSpeak(agent); var role=(agent&&agent.role)||'AI specialist'; meetCaption((heardName||'')+' \u00b7 '+role,'\u2026',meetIdx(agent)); }
  function meetAnswer(agent,text){ if(!MEET || !MEET.el) return; var role=(agent&&agent.role)||'AI specialist'; var nm=pvvFirstName(agent)||agent.name||''; meetSetSpeak(agent); meetCaption(nm+' \u00b7 '+role, text||'', meetIdx(agent)); }
  /* ---------- FE-PROD-20: ambient meeting banter (sequential captions + active speaker + interrupt) ---------- */
  function meetBanterLocalAgent(turn,pool){
    if(!turn) return null;
    var tid=String(turn.agent_id==null?'':turn.agent_id), i, a;
    for(i=0;i<pool.length;i++){ a=pool[i]; if(String(agentIdNum(a))===tid || String(a.id)===tid) return a; }
    var tn=pvvLatin(turn.name); if(!tn) return null;
    for(i=0;i<pool.length;i++){ a=pool[i]; if(pvvLatin(a.name)===tn) return a; }
    return null;
  }
  function meetBanterClean(data){
    var src=(data&&Array.isArray(data.turns))?data.turns:[]; var out=[];
    for(var i=0;i<src.length;i++){
      var t=src[i]; if(!t||typeof t!=='object') continue;
      var text=String(t.text==null?'':t.text).replace(/\s+/g,' ').trim(); if(!text) continue;
      var name=String(t.name==null?'':t.name).trim(); if(!name) continue;
      out.push({agent_id:t.agent_id,name:name,department:String(t.department==null?'':t.department),role:String(t.role==null?'':t.role),text:text.slice(0,400),mood:String(t.mood==null?'neutral':t.mood).toLowerCase(),interrupt:t.interrupt===true});
    }
    return out;
  }
  function meetBanterRoster(turns){
    var pool=allEmployees(), out=[], seen={};
    for(var i=0;i<turns.length && out.length<4;i++){
      var a=meetBanterLocalAgent(turns[i],pool); if(!a) continue;
      var key=String(a.id); if(seen[key]) continue;
      seen[key]=1; out.push(a);
    }
    if(out.length>=4){
      var cur='', nxt='', j;
      for(j=0;j<MEET.agents.length;j++) cur+=String(MEET.agents[j].id)+'|';
      for(j=0;j<out.length;j++) nxt+=String(out[j].id)+'|';
      if(cur!==nxt){ MEET.agents=out; meetFillTiles(out); }
    }
  }
  function meetBanterDwell(text){ return Math.max(2600, Math.min(7200, 1500 + String(text||'').length*55)); }
  function meetBanterClearStyle(){
    var cap=$('pvMeetCaption'); if(cap){ cap.classList.remove('interrupt'); cap.removeAttribute('data-mood'); }
    var it=$('pvMeetInt'); if(it) it.classList.add('hidden');
    if(MEET.el){ var tiles=MEET.el.querySelectorAll('.pvm-tile'); for(var i=0;i<tiles.length;i++) tiles[i].classList.remove('interrupting'); }
  }
  function meetBanterShow(turn){
    var a=meetBanterLocalAgent(turn, allEmployees()) || {id:turn.agent_id,name:turn.name,role:turn.role||'AI specialist',department:turn.department||''};
    var idx=meetIdx(a);
    if(idx>=0){ meetSetSpeak(a); }
    else if(MEET.el){
      MEET.speakingId=''; var tiles0=MEET.el.querySelectorAll('.pvm-tile');
      for(var k=0;k<tiles0.length;k++){ tiles0[k].classList.remove('speaking'); tiles0[k].classList.remove('interrupting'); }
      if(window.PVAvatarStage && window.PVAvatarStage.setSpeaker) window.PVAvatarStage.setSpeaker(null);
    }
    if(window.PVAvatarStage && window.PVAvatarStage.setBanterSpeaker) window.PVAvatarStage.setBanterSpeaker(idx>=0?a.id:null);
    meetCaption(turn.name+' \u00b7 '+(turn.role||'AI specialist'), turn.text, idx, {banter:true, interrupt:turn.interrupt, mood:turn.mood||'neutral'});
    if(turn.interrupt && MEET.el && idx>=0){
      var tiles=MEET.el.querySelectorAll('.pvm-tile');
      for(var i=0;i<tiles.length;i++){ if(tiles[i].classList.contains('speaking')) tiles[i].classList.add('interrupting'); }
    }
    MEET.banter.cur=turn;
  }
  function meetBanterNext(){
    var B=MEET.banter; if(!B.on || B.paused || !B.turns.length) return;
    if(!MEET.el || MEET.el.classList.contains('hidden')) return;
    if(PVV.speaking){ B.paused=true; return; }
    var turn=B.turns[B.i % B.turns.length];
    meetBanterShow(turn); B.i++;
    var wait=meetBanterDwell(turn.text);
    if((B.i % B.turns.length)===0) wait+=5000;
    clearTimeout(B.timer); B.timer=setTimeout(meetBanterNext, wait);
  }
  function meetBanterPause(){ var B=MEET.banter; if(!B.on) return; B.paused=true; clearTimeout(B.timer); B.timer=null; }
  function meetBanterResume(){
    var B=MEET.banter; if(!B.on || !B.paused) return;
    if(!MEET.el || MEET.el.classList.contains('hidden') || PVV.speaking) return;
    B.paused=false; clearTimeout(B.timer); B.timer=setTimeout(meetBanterNext, 1400);
  }
  function meetBanterStop(){
    var B=MEET.banter; B.tok++; clearTimeout(B.timer); B.timer=null;
    B.turns=[]; B.i=0; B.source=''; B.roster=0; B.on=false; B.paused=false; B.cur=null;
    meetBanterClearStyle(); var cap=$('pvMeetCaption'); if(cap) cap.classList.remove('banter');
  }
  function meetBanterStart(){
    var B=MEET.banter; B.tok++; var tok=B.tok; clearTimeout(B.timer); B.timer=null;
    B.turns=[]; B.i=0; B.source=''; B.roster=0; B.on=false; B.paused=false; B.cur=null;
    var seed='meet-'+Date.now().toString(36)+'-'+Math.floor(Math.random()*1e9).toString(36);
    fetch('/api/meetings/banter?seed='+encodeURIComponent(seed),{headers:{'Accept':'application/json'}}).then(function(r){
      if(!r.ok) throw new Error('HTTP '+r.status); return r.json();
    }).then(function(data){
      if(tok!==B.tok || !MEET.el || MEET.el.classList.contains('hidden')) return;
      var turns=meetBanterClean(data); if(!turns.length) return;
      B.source=String((data&&data.source)||''); B.roster=Number((data&&data.roster_size)||0)||0;
      B.turns=turns; B.i=0; B.on=true;
      meetBanterRoster(turns);
      if(PVV.speaking){ B.paused=true; return; }
      clearTimeout(B.timer); B.timer=setTimeout(meetBanterNext, 2200);
    }).catch(function(){ /* ambient only: manual meeting still works without banter */ });
  }
  function meetReact(){ var el=MEET.el; if(!el) return; var host=el.querySelector('.pvm-host'); if(!host) return; var em=['\ud83d\udc4d','\u2764\ufe0f','\ud83d\udd25','\ud83d\ude0d']; var s=document.createElement('span'); s.className='pvm-react'; s.textContent=em[Math.floor(Math.random()*em.length)]; host.appendChild(s); setTimeout(function(){ try{ s.remove(); }catch(e){} },950); }
  function meetClock(){ var el=$('pvMeetTimer'); if(!el) return; var s=Math.max(0,Math.floor((Date.now()-MEET.t0)/1000)); var m=Math.floor(s/60); s=s%60; el.textContent=(m<10?'0':'')+m+':'+(s<10?'0':'')+s; }
  function meetHostMsg(msg){ var m=$('pvMeetHostMsg'); if(m) m.textContent=msg||'Camera off'; }
  function meetRetryShow(on){ var r=$('pvMeetCamRetry'); if(r) r.classList.toggle('hidden',!on); }
  function meetHostFallback(){ var v=$('pvMeetVideo'); if(v){ v.classList.remove('on'); try{ v.srcObject=null; }catch(e){} } var ph=$('pvMeetHostPh'); if(ph) ph.classList.remove('hidden'); }
  function meetPaintCam(){ var b=$('pvMeetCam'); if(b){ b.classList.toggle('off',!MEET.camOn); b.setAttribute('aria-pressed', MEET.camOn?'true':'false'); } }
  function meetCamErr(err){
    var n=String((err&&err.name)||''); var insecure=(typeof location!=='undefined' && location.protocol!=='https:' && location.hostname!=='localhost' && location.hostname!=='127.0.0.1');
    if(insecure||!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia) return 'Camera is browser/WebView me support nahi hai - Chrome ya Safari me kholein';
    if(n==='NotAllowedError'||n==='PermissionDeniedError'||n==='SecurityError') return 'Browser mein camera Allow karein aur retry dabayein';
    if(n==='NotFoundError'||n==='DevicesNotFoundError') return 'Is device par camera nahi mila';
    if(n==='NotReadableError'||n==='TrackStartError') return 'Camera kisi aur app me busy hai - use band karke retry karein';
    if(n==='OverconstrainedError') return 'Camera setting support nahi hui - retry dabayein';
    if(n==='AbortError') return 'Camera shuru hote hi ruk gaya - retry dabayein';
    return 'Camera nahi chal paya - retry dabayein';
  }
  function meetStopStream(){ if(MEET.stream){ try{ MEET.stream.getTracks().forEach(function(t){ t.stop(); }); }catch(e){} MEET.stream=null; } }
  function meetStartCam(){
    if(!MEET.camOn) return;
    var token=++MEET.camToken;
    if(!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia){ meetPaintCam(); meetHostFallback(); meetHostMsg(meetCamErr()); meetRetryShow(true); return; }
    meetStopStream();
    meetHostFallback(); meetHostMsg('Camera shuru ho raha hai...'); meetRetryShow(false);
    var primary={video:{facingMode:{ideal:MEET.facing||'user'},width:{ideal:640},height:{ideal:480}},audio:false};
    var fallback={video:true,audio:false};
    function attempt(c){ return navigator.mediaDevices.getUserMedia(c); }
    attempt(primary).catch(function(err){
      var n=String((err&&err.name)||'');
      if(n==='OverconstrainedError'||n==='NotFoundError'||n==='DevicesNotFoundError'){ return attempt(fallback); }
      throw err;
    }).then(function(st){
      if(token!==MEET.camToken){ try{ st.getTracks().forEach(function(t){ t.stop(); }); }catch(e){} return; }
      MEET.stream=st; MEET.camOn=true; meetPaintCam(); meetRetryShow(false);
      var v=$('pvMeetVideo');
      if(v){
        v.srcObject=st; v.classList.add('on');
        var start=function(){ try{ var p=v.play(); if(p&&p.catch) p.catch(function(){}); }catch(e){} };
        if(v.readyState>=1) start(); else { v.addEventListener('loadedmetadata',start,{once:true}); setTimeout(start,1200); }
      }
      try{ st.getVideoTracks().forEach(function(track){ track.addEventListener('ended', function(){ if(MEET.stream===st){ MEET.stream=null; MEET.camOn=true; meetPaintCam(); meetHostFallback(); meetHostMsg('Camera band ho gaya - retry dabayein'); meetRetryShow(true); } }); }); }catch(e){}
      var ph=$('pvMeetHostPh'); if(ph) ph.classList.add('hidden');
    }).catch(function(err){
      if(token!==MEET.camToken) return;
      MEET.stream=null; MEET.camOn=true; meetPaintCam(); meetHostFallback(); meetHostMsg(meetCamErr(err)); meetRetryShow(true);
    });
  }
  function meetStopCam(){ MEET.camToken++; meetStopStream(); meetHostFallback(); meetHostMsg('Camera off'); meetRetryShow(false); }
  function meetToggleCam(){ MEET.camOn=!MEET.camOn; if(MEET.camOn){ meetStartCam(); } else { meetStopCam(); meetPaintCam(); } }
  function meetSwitchCam(){ if(!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia){ meetHostFallback(); meetHostMsg(meetCamErr()); meetRetryShow(true); return; } MEET.facing=(MEET.facing==='user'?'environment':'user'); MEET.camOn=true; meetPaintCam(); meetStopCam(); meetHostMsg('Camera switch ho raha hai...'); meetRetryShow(false); meetStartCam(); }
  function meetToggleMic(){ PVV.hfMuted=!PVV.hfMuted; if(PVV.hfMuted){ pvvHfStop(); } else { pvvHfStart(); } var b=$('pvMeetMic'); if(b){ b.classList.toggle('off',PVV.hfMuted); b.setAttribute('aria-pressed', PVV.hfMuted?'true':'false'); } pvvHfPaintMute(); }
  function meetToggleCc(){ MEET.captions=!MEET.captions; var b=$('pvMeetCc'); if(b){ b.classList.toggle('off',!MEET.captions); b.setAttribute('aria-pressed', MEET.captions?'true':'false'); } var cap=$('pvMeetCaption'); if(cap) cap.classList.toggle('hidden',!MEET.captions); }
  function meetToggleAsk(){ var f=$('pvMeetForm'); if(!f) return; f.classList.toggle('hidden'); var i=$('pvMeetInput'); if(i && !f.classList.contains('hidden')){ try{ i.focus(); }catch(e){} } }
  function meetOpen(){
    PVV.activeAgentId=null; PVV.historyByAgent={}; pvvPaintActive();
    var m=meetEnsure(); meetFillTiles();
    var av=$('pvMeetHostAv'); if(av){ var on=(S.company&&S.company.owner_name)||''; av.textContent=(on.trim().charAt(0)||'A').toUpperCase(); }
    m.classList.remove('hidden'); document.body.classList.add('pvm-open');
    MEET.t0=Date.now(); if(MEET.timer) clearInterval(MEET.timer); MEET.timer=setInterval(meetClock,500); meetClock();
    var fn0=pvvFirstName(MEET.agents[0])||'Amit'; meetCaption('Aap \u00b7 Host','Naam bolo, jaise '+fn0+', aaj kitna kaam hua?');
    PVV.hfMuted=false; if(!PVV.SR){ PVV.SR=window.SpeechRecognition||window.webkitSpeechRecognition||null; }
    if(PVV.SR && !PVV.handsfree){ pvvHfStart(); }
    meetStartCam();
    meetBanterStart();
  }
  function closeMeeting(){ var m=MEET.el; if(!m) return; m.classList.add('hidden'); document.body.classList.remove('pvm-open'); if(MEET.timer){ clearInterval(MEET.timer); MEET.timer=null; } meetBanterStop(); meetStopCam(); meetSetSpeak(null); if(PVV.handsfree){ pvvHfStop(); } }
  function pvvEnsure(){
    if(PVV.panel) return PVV.panel;
    var wrap=document.createElement('div'); wrap.id='pvVoiceRoot';
    wrap.innerHTML='<div class="pvv-backdrop hidden" id="pvVoiceBackdrop"></div>'
      +'<section class="pvv-panel hidden" id="pvVoicePanel" role="dialog" aria-modal="true" aria-labelledby="pvVoiceTitle">'
      +'<div class="pvv-grab" aria-hidden="true"></div>'
      +'<div class="pvv-head"><div><h3 id="pvVoiceTitle">Talk to Ghar Leads AI</h3><p>Bol kar ya likh kar poochho — jawab us teammate ki apni aawaz mein aata hai.</p></div>'
      +'<button type="button" class="pvv-close" id="pvVoiceClose" aria-label="Close voice assistant">✕</button></div>'
      +'<div class="pvv-microw"><button type="button" class="pvv-mic" id="pvVoiceMic" aria-label="Tap to speak" aria-pressed="false"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8"/></svg></button>'
      +'<div class="pvv-state"><b class="pvv-status" id="pvVoiceStatus" aria-live="polite">Mic tap karo aur apne teammate ka naam bolo</b><span class="pvv-heard" id="pvVoiceHeard"></span><em id="pvVoiceActive" class="hidden" style="display:block;margin-top:4px;font:600 12px/1.3 system-ui,sans-serif;color:#34d399"></em></div></div>'
      +'<div class="pvv-hfrow"><button type="button" class="pvv-hfpill" id="pvVoiceMute" aria-pressed="false">Tap to talk</button></div>'
      +'<div class="pvv-answer hidden" id="pvVoiceAnswer" aria-live="polite"></div>'
      +'<div class="pvv-actions"><button type="button" class="pvv-replay hidden" id="pvVoiceReplay">▶ Replay answer</button><button type="button" class="pvv-again hidden" id="pvVoiceAgain">Ask another</button></div>'
      +'<form class="pvv-form" id="pvVoiceForm" autocomplete="off"><input id="pvVoiceText" type="text" placeholder="Ya likho: Amit, aaj kitna kaam hua?" aria-label="Question with agent name" autocomplete="off"/><button type="submit" class="pvv-send">Ask</button></form>'
      +'<p class="pvv-note" id="pvVoiceNote">Naam pehle, phir sawaal — jaise “Amit, aaj kitna kaam hua?”</p>'
      +'</section>';
    document.body.appendChild(wrap);
    PVV.panel=$('pvVoicePanel');
    $('pvVoiceClose').onclick=pvvClose;
    $('pvVoiceBackdrop').onclick=pvvClose;
    $('pvVoiceMic').onclick=pvvMic;
    $('pvVoiceMute').onclick=pvvHfToggleMute;
    $('pvVoiceReplay').onclick=function(){ if(PVV.audioUrl) pvvPlay(PVV.audioUrl); };
    $('pvVoiceAgain').onclick=function(){ if(PVV.SR) pvvMic(); else { var i=$('pvVoiceText'); if(i) i.focus(); } };
    $('pvVoiceForm').addEventListener('submit',function(ev){ ev.preventDefault(); var inp=$('pvVoiceText'); var q=(inp.value||'').trim(); if(!q) return; PVV.lang=''; pvvRoute(q); });
    document.addEventListener('keydown',function(ev){ if(ev.key==='Escape' && PVV.panel && !PVV.panel.classList.contains('hidden')) pvvClose(); });
    document.addEventListener('visibilitychange',function(){ if(document.hidden && PVV.handsfree){ pvvHfStop(); pvvHfPaintMute(); } });
    return PVV.panel;
  }
  function openVoicePanel(agentName){
    pvvEnsure();
    PVV.SR=window.SpeechRecognition||window.webkitSpeechRecognition||null;
    var mic=$('pvVoiceMic'), note=$('pvVoiceNote');
    if(!PVV.SR){ if(mic){ mic.disabled=true; mic.classList.add('off'); mic.setAttribute('aria-label','Voice input not supported in this browser'); } if(note) note.textContent='Voice input is browser me supported nahi hai — neeche likh kar poochho, text mode kaam karta hai.'; }
    else {
      var names=[]; allEmployees().forEach(function(a){ var f=pvvFirstName(a); if(f&&names.indexOf(f)<0&&pvvLatin(f).length>=3) names.push(f); });
      if(note&&names.length) note.textContent='Naam pehle, phir sawaal — jaise “'+names.slice(0,3).join('”, “')+'”. Mic se bolo ya neeche likho.';
    }
    PVV.finalText=''; PVV.interim=''; PVV.seq++;
    $('pvVoiceBackdrop').classList.remove('hidden'); $('pvVoicePanel').classList.remove('hidden');
    document.body.classList.add('pvv-open');
    if(PVV.SR && !PVV.hfMuted && !PVV.handsfree){ pvvHfStart(); }
    pvvHfPaintMute();
    if(!PVV.listening){ var a=$('pvVoiceAnswer'); if(a){ a.classList.add('hidden'); a.innerHTML=''; } var r=$('pvVoiceReplay'), g=$('pvVoiceAgain'); if(r) r.classList.add('hidden'); if(g) g.classList.add('hidden'); pvvHeard(''); pvvStatus(PVV.handsfree?'Sun rahi hoon - naam bolo, jaise Amit, aaj kitna kaam hua?':(PVV.SR?'Mic tap karo aur apne teammate ka naam bolo':'Voice input supported nahi — neeche likh kar poochho')); }
    if(agentName){ var hinit=findAgentByName(agentName); if(hinit) pvvSetActive(hinit.agent); var tin=document.getElementById('pvVoiceText'); if(tin){ tin.value=agentName+', '; setTimeout(function(){ try{ tin.focus(); }catch(e){} },80); } }
  }
  function openAssistant(agentName){ closeDrawer(); openVoicePanel(agentName||''); }
  function openService(key){
    var s=SERVICES[key]; if(!s) return;
    openDrawer('<div><h3>'+esc(s.title)+'</h3><p>Ghar Leads · Real Estate</p></div>','<div class="pv-tagrow"><span class="pv-tag">'+esc(s.tag)+'</span><span class="pv-tag grey">Service</span></div><p style="margin-top:14px">'+esc(s.desc)+'</p><h4>Talk to our team</h4><p class="pv-form-note">Property ke baare me meeting book karo ya AI assistant se poochho.</p><div class="pv-row-actions"><button class="pv-btn" type="button" id="pvServiceBook">Book a Meeting</button><button class="pv-btn ghost" type="button" id="pvServiceTalk">Talk to AI Assistant</button></div>');
    var b=$('pvServiceBook'), t=$('pvServiceTalk'); if(b) b.onclick=openOutreach; if(t) t.onclick=openAssistant;
  }
  async function loadIntegrations(){ if(S.integrations) return S.integrations; try{ var data=await getJSON('/api/integrations'); S.integrations=data; return data; }catch(e){ return null; } }
  /* FE-PROD-17: /api/integrations groups tools by generic connector departments (lead_research, calling, sales, ...),
     while pack departments use their own keys (frontdesk, billing, ...). Map them instead of showing an endless loader. */
  var CONNECTOR_DEPT_GROUPS = {leads:['lead_research','outreach'], calling:['calling'], followup:['outreach','calling'], crm:['sales'], outreach:['outreach','calling'], content:['content'], frontdesk:['calling','outreach'], scheduling:['outreach','calling'], billing:['sales'], nursing:['calling'], finance:['sales'], test_drive:['outreach','calling'], service:['outreach','calling'], sales:['sales']};
  function integrationsList(data){
    if(!data) return [];
    if(Array.isArray(data)) return data;
    if(Array.isArray(data.integrations)) return data.integrations;
    if(data.departments && typeof data.departments==='object'){ var all=[]; Object.keys(data.departments).forEach(function(k){ (data.departments[k]||[]).forEach(function(x){ if(x && !x.department) x.department=k; all.push(x); }); }); return all; }
    return [];
  }
  function connectorsForDept(all,key){ var groups=CONNECTOR_DEPT_GROUPS[key]; if(!groups) return all.slice(); var m=all.filter(function(x){ return x && groups.indexOf(String(x.department||''))>=0; }); return m.length ? m : all.slice(); }
  function connectorItemHtml(it){ return '<div class="pv-int-item"><span class="pv-act-ico">'+icon(it.kind==='mcp'?'users':'send')+'</span><span><b>'+esc(it.name||it.key)+'</b><span>'+esc(it.kind||'connector')+(it.website?' \u00b7 '+esc(it.website):'')+'</span></span><em class="'+(it.implemented||it.connected?'on':'')+'">'+(it.connected?'Connected':it.implemented?'Adapter ready':'Needs API key')+'</em></div>'; }
  async function openDept(key){
    var spec=deptSpecs().filter(function(d){ return d.key===key; })[0] || {name:key,short:key}; var list=agentsFor(key);
    var html='<div class="pv-tagrow" style="margin-bottom:12px"><span class="pv-tag">'+list.length+' specialists</span><span class="pv-tag grey">Live roster</span></div>';
    html+= list.length ? '<div class="pv-agent-grid">'+list.map(function(a){ return '<button class="pv-agent-mini" type="button" data-agent="'+esc(a.id)+'"><span class="pv-sr-avatar" style="background:'+colorFor(a.department+a.name)+'">'+esc(initials(a.name))+'</span><span><b>'+esc(a.name)+'</b><span>'+esc(a.role||'AI specialist')+'</span></span></button>'; }).join('')+'</div>' : '<p class="pv-form-note">No agents seeded in this department yet.</p>';
    html+='<h4>Connectors &amp; tools</h4><div id="pcDeptInt"><p class="pv-form-note">Loading catalogue…</p></div>';
    openDrawer('<div><h3>'+esc(spec.name)+'</h3><p>'+esc(spec.short)+' department</p></div>',html);
    var data=await loadIntegrations(); var box=$('pcDeptInt'); if(!box) return;
    if(data===null){ box.innerHTML='<p class="pv-form-note">Connector catalogue backend se load nahi hua. Page refresh karke dobara try karo.</p>'; return; }
    var all=integrationsList(data);
    if(!all.length){ box.innerHTML='<p class="pv-form-note">Connector catalogue abhi khaali hai \u2014 backend me koi tool list nahi hua.</p>'; return; }
    var items=connectorsForDept(all,key);
    box.innerHTML=items.map(connectorItemHtml).join('');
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
    if(data===null){ body.innerHTML='<div class="pv-result err">Connector catalogue backend se load nahi hua \u2014 page refresh karke dobara try karo.</div>'; return; }
    var all=integrationsList(data);
    if(!all.length){ body.innerHTML='<div class="pv-result err">Connector catalogue abhi khaali hai \u2014 backend me koi tool list nahi hua.</div>'; return; }
    var html='', used={}; deptSpecs().forEach(function(spec){ var groups=CONNECTOR_DEPT_GROUPS[spec.key]; if(!groups) return; var arr=all.filter(function(x){ var k=String(x.key||x.name); return groups.indexOf(String(x.department||''))>=0 && !used[k]; }); if(!arr.length) return; arr.forEach(function(x){ used[String(x.key||x.name)]=1; }); html+='<h4>'+esc(spec.short)+' \u00b7 '+arr.length+'</h4>'+arr.map(connectorItemHtml).join(''); });
    var rest=all.filter(function(x){ return !used[String(x.key||x.name)]; }); if(rest.length) html+='<h4>All connectors \u00b7 '+rest.length+'</h4>'+rest.map(connectorItemHtml).join('');
    body.innerHTML=html||'<p class="pv-form-note">Catalogue empty.</p>';
  }
  function openSettings(){
    var c=S.company; openDrawer('<div><h3>Settings</h3><p>Company profile &amp; workspace</p></div>','<div class="pv-detail-top"><div class="pv-detail-avatar" style="background:#2563eb">'+esc((c.initials||initials(c.name||packName())).slice(0,3))+'</div><div><h3>'+esc(c.name)+'</h3><p>'+esc(c.industry_label||packName())+'</p></div></div><dl class="pv-kv"><dt>Brand</dt><dd>'+esc(c.brand_name)+'</dd><dt>Tagline</dt><dd>'+esc(c.tagline)+'</dd><dt>Owner</dt><dd>'+esc(c.owner_name||'')+'</dd><dt>Location</dt><dd>'+esc(c.location||'—')+'</dd><dt>Industry pack</dt><dd>'+esc(c.pack_key||'—')+'</dd></dl><p class="pv-form-note">Brand and owner profile come from the backend tenant. API keys are stored only in secure server-side storage, never in chat.</p>');
  }
  function openContact(){
    var c=S.company;
    var nm=isRealPack()?'Ghar Leads':packName();
    var tag=isRealPack()?'Har property, sahi grahak tak':(packSummary()||('Live AI team for '+nm));
    var intro=isRealPack()?'Site visit book karna ho ya property ke baare me poochhna ho — hamari AI team outreach run queue karegi aur approval ke baad hi message send hoga.':'Koi bhi sawaal ho — hamari AI team outreach run queue karegi aur approval ke baad hi message send hoga.';
    openDrawer('<div><h3>Contact '+esc(nm)+'</h3><p>'+esc(tag)+'</p></div>','<div class="pv-detail-top"><div class="pv-detail-avatar" style="background:#f97316">'+esc((c.initials||initials(nm)).slice(0,3))+'</div><div><h3>'+esc(c.name||nm)+'</h3><p>'+esc(c.tagline||tag)+'</p></div></div><p>'+esc(intro)+'</p><div class="pv-row-actions"><button class="pv-btn" type="button" id="pvContactBook">Book a Meeting</button><button class="pv-btn ghost" type="button" id="pvContactTeam">Meet the team</button></div>');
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
    var _workSpecs=deptSpecs();
    for(var i=0;i<_workSpecs.length;i++){
      var d=_workSpecs[i];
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
    window.__pvVoiceState=function(){ return {activeAgentId:PVV.activeAgentId,historyByAgent:PVV.historyByAgent}; };
    window.__pvMeetBanterState=function(){ var B=MEET.banter; return {on:B.on,paused:B.paused,source:B.source,roster:B.roster,index:B.i,total:B.turns.length,current:B.cur?{agent_id:B.cur.agent_id,name:B.cur.name,mood:B.cur.mood,interrupt:B.cur.interrupt,text:B.cur.text}:null}; };
    var talkTeam=document.getElementById('pvTalkTeam'); if(talkTeam) talkTeam.onclick=function(){ meetOpen(); };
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