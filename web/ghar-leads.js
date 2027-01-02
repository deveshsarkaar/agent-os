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
  var PVV={rec:null,listening:false,lang:'hi-IN',retryLang:false,finalText:'',interim:'',audio:null,audioUrl:'',audioEl:null,seq:0,panel:null,error:'',SR:null,handsfree:false,hfMuted:false,hfRec:null,hfTimer:null,speaking:false,activeAgentId:null,historyByAgent:{},confirm:null,confirmRec:null,confirmTimer:null,lastAlternatives:null,speakerOverrideId:null,pcmDone:null};
  var PVV_DEVA={'अ':'a','आ':'aa','इ':'i','ई':'ee','उ':'u','ऊ':'oo','ऋ':'ri','ए':'e','ऐ':'ai','ओ':'o','औ':'au','ा':'aa','ि':'i','ी':'ee','ु':'u','ू':'oo','ृ':'ri','े':'e','ै':'ai','ो':'o','ौ':'au','ं':'n','ँ':'n','ः':'h','्':'','क':'k','ख':'kh','ग':'g','घ':'gh','ङ':'ng','च':'ch','छ':'chh','ज':'j','झ':'jh','ञ':'ny','ट':'t','ठ':'th','ड':'d','ढ':'dh','ण':'n','त':'t','थ':'th','द':'d','ध':'dh','न':'n','प':'p','फ':'ph','ब':'b','भ':'bh','म':'m','य':'y','र':'r','ल':'l','ळ':'l','व':'v','श':'sh','ष':'sh','स':'s','ह':'h','क़':'q','ख़':'kh','ग़':'gh','ज़':'z','ड़':'r','ढ़':'rh','फ़':'f','ॉ':'o','ॅ':'e','़':'','ऽ':''};
  function pvvToLatin(s){ s=String(s||''); var out=''; for(var i=0;i<s.length;i++){ var ch=s.charAt(i); var m=PVV_DEVA[ch]; out+=(m!==undefined?m:ch); } return out; }
  function pvvLatin(s){ return pvvToLatin(s).toLowerCase().replace(/[^a-z]/g,''); }
  function pvvSkel(s){ var l=pvvLatin(s); var v=l.replace(/[aeiou]/g,''); return v||l; }
  function pvvPhon(s){ var t=String(s||'').toLowerCase().replace(/[^a-z]/g,''); [['sh','s'],['chh','c'],['ch','c'],['kh','k'],['gh','g'],['jh','j'],['th','t'],['dh','d'],['ph','f'],['bh','b'],['aa','a'],['ee','i'],['oo','u'],['ai','e'],['au','o']].forEach(function(p){ t=t.split(p[0]).join(p[1]); }); t=t.replace(/v/g,'b').replace(/w/g,'b').replace(/z/g,'j').replace(/f/g,'p').replace(/([aeiou])y(?=[aeiou])/g,'$1').replace(/(.)\1+/g,'$1'); return t; }
  function pvvEdit(a,b){ if(Math.abs(a.length-b.length)>2) return 3; var prev=[],i,j; for(j=0;j<=b.length;j++) prev[j]=j; for(i=1;i<=a.length;i++){ var cur=[i]; for(j=1;j<=b.length;j++) cur[j]=Math.min(prev[j]+1,cur[j-1]+1,prev[j-1]+(a.charAt(i-1)!==b.charAt(j-1)?1:0)); prev=cur; } return prev[b.length]; }
  function pvvFirstName(a){ return String(a&&a.name||'').trim().split(/\s+/)[0]||''; }
  function pvvTokens(text){
    var raw=String(text||'').split(/[^A-Za-z\u0900-\u097F]+/); var out=[];
    raw.forEach(function(t){ var lat=pvvLatin(t); if(lat) out.push({lat:lat,sk:pvvSkel(t)}); });
    return out;
  }
  function findAgentByName(text){
    var list=allEmployees().filter(function(a){ return pvvFirstName(a); });
    var toks=pvvTokens(text); if(!list.length||!toks.length) return null;
    var scored=[];
    list.forEach(function(a){
      var fn=pvvFirstName(a); var lat=pvvLatin(fn); if(!lat) return; var sk=pvvSkel(fn); var phon=pvvPhon(lat); var best=0,heard='',dl=0;
      toks.forEach(function(t){
        var s=0; var tp=pvvPhon(t.lat); var d=Math.abs(t.lat.length-lat.length);
        if(t.lat===lat) s=100;
        else if(t.lat.length>=3&&lat.length>=3&&t.sk===sk) s=80+(t.lat.length===lat.length?5:0);
        else if(lat.length>=4&&t.lat.length>=4&&(t.lat.indexOf(lat)===0||lat.indexOf(t.lat)===0)) s=60;
        else if(t.lat.length>=3&&lat.length>=3&&tp===phon) s=55+(t.lat.length===lat.length?5:0);
        else if(t.lat.length>=3&&lat.length>=3&&(pvvEdit(tp,phon)<=1||pvvEdit(t.lat,lat)<=1)) s=45+(t.lat.length===lat.length?5:0);
        if(s>best){ best=s; heard=t.lat; dl=d; }
      });
      if(best>0) scored.push({agent:a,name:fn,score:best,dl:dl,heard:heard});
    });
    if(!scored.length) return null;
    scored.sort(function(x,y){ return y.score-x.score||x.dl-y.dl; });
    var top=scored.filter(function(x){ return x.score===scored[0].score; });
    var w=top[0]; w.corrected=w.score<80;
    if(top.length>1){ var ids={}; top.forEach(function(x){ ids[String(x.agent.id)]=1; }); if(Object.keys(ids).length>1){ w.ambiguous=true; w.candidates=top.map(function(x){ return x.name; }); } }
    return w;
  }
  function pvvAltList(r){
    var out=[]; if(!r) return out;
    for(var j=0;j<r.length;j++){ var tx=String((r[j]&&r[j].transcript)||'').trim(); if(tx) out.push(tx); }
    return out;
  }
  function pvvBestAlt(r){
    var list=pvvAltList(r); if(!list.length) return {text:'',hit:null,count:0};
    var best=list[0], hit=findAgentByName(best), sc=hit?hit.score:0;
    for(var i=1;i<list.length;i++){
      var h=findAgentByName(list[i]); var sc2=h?h.score:0;
      if(sc2>sc || (sc2===sc && sc2>0 && hit && hit.ambiguous && h && !h.ambiguous)){ best=list[i]; hit=h; sc=sc2; }
    }
    PVV.lastAlternatives={heard:list,picked:best,score:sc,count:list.length};
    return {text:best,hit:hit,count:list.length};
  }
  function pvvHeardAlias(hit,name){ var h=String(hit&&hit.heard||''); return h && pvvLatin(h)!==pvvLatin(name) ? h : ''; }
  function pvvNeedsConfirm(hit){ return !!(hit && (hit.corrected || hit.ambiguous)); }
  function pvvSetActive(a){ if(!a) return; PVV.activeAgentId=String(agentIdNum(a)||a.id||''); pvvPaintActive(); }
  function pvvActiveAgent(){ if(PVV.activeAgentId==null) return null; var list=allEmployees(); for(var i=0;i<list.length;i++){ if(String(agentIdNum(list[i]))===String(PVV.activeAgentId)) return list[i]; } return null; }
  function pvvPaintActive(){ var el=$('pvVoiceActive'); if(!el) return; var a=pvvActiveAgent(); if(!a){ el.classList.add('hidden'); el.textContent=''; return; } var nm=pvvFirstName(a)||a.name||''; el.textContent=nm+' se baat jaari hai'; el.classList.remove('hidden'); }
  function pvvStatus(t){ var s=$('pvVoiceStatus'); if(s) s.textContent=t; }
  function pvvHeard(t){ var s=$('pvVoiceHeard'); if(s) s.textContent=t; }
  function pvvAudioGraph(){
    var AC=window.AudioContext||window.webkitAudioContext; if(!AC) return null;
    try{
      if(!PVV.audioCtx){ PVV.audioCtx=new AC(); PVV.analyser=PVV.audioCtx.createAnalyser(); PVV.analyser.fftSize=512; PVV.analyser.smoothingTimeConstant=0.55; PVV.master=PVV.audioCtx.createGain(); PVV.master.gain.value=(MEET&&MEET.soundOn===false)?0:1; PVV.analyser.connect(PVV.master); PVV.master.connect(PVV.audioCtx.destination); }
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
        var spk=pvvActiveAgent(); var sid=PVV.speakerOverrideId||(spk&&spk.id); if(sid && window.PVAvatarStage.setSpeaker) window.PVAvatarStage.setSpeaker(sid);
      }
      au.onended=pvvHfAfterSpeech; au.onerror=pvvHfAfterSpeech;
      var p=au.play(); if(p&&p.catch) p.catch(function(){ pvvHfAfterSpeech(); });
    }catch(e){ pvvHfAfterSpeech(); }
  }
  function pvvReset(){
    pvvConfirmClear();
    PVV.finalText=''; PVV.interim=''; PVV.seq++; PVV.audioUrl='';
    if(PVV.audioEl){ try{ PVV.audioEl.pause(); }catch(e){} PVV.audioEl=null; }
    pvvPcmStop();
    var a=$('pvVoiceAnswer'); if(a){ a.classList.add('hidden'); a.innerHTML=''; }
    var r=$('pvVoiceReplay'), g=$('pvVoiceAgain'); if(r) r.classList.add('hidden'); if(g) g.classList.add('hidden');
    pvvHeard(''); pvvStatus('Mic tap karo aur apne teammate ka naam bolo');
  }
  function pvvStop(){ PVV.listening=false; try{ if(PVV.rec){ PVV.rec.onend=null; PVV.rec.stop(); } }catch(e){} var m=$('pvVoiceMic'); if(m){ m.classList.remove('listening'); m.setAttribute('aria-pressed','false'); } }
  function pvvClose(){
    PVV.finalText=''; PVV.interim=''; PVV.seq++; pvvStop(); pvvPcmStop(); pvvConfirmClear(); PVV.activeAgentId=null; PVV.historyByAgent={}; PVV.speakerOverrideId=null; PVV.pcmDone=null; pvvPaintActive();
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
    rec.onresult=function(ev){ if(rec!==PVV.rec) return; var fin='', inter=''; for(var i=ev.resultIndex;i<ev.results.length;i++){ var r=ev.results[i]; if(r.isFinal){ var pick=pvvBestAlt(r); fin+=pick.text+' '; } else { inter+=String((r[0]&&r[0].transcript)||''); } } PVV.finalText=fin; PVV.interim=inter; pvvHeard('“'+(fin||inter).trim()+'”'); };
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
      if(window.PVAvatarStage){ if(window.PVAvatarStage.setAnalyser) window.PVAvatarStage.setAnalyser(PVV.analyser); var spk=pvvActiveAgent(); var sid=PVV.speakerOverrideId||(spk&&spk.id); if(sid && window.PVAvatarStage.setSpeaker) window.PVAvatarStage.setSpeaker(sid); }
      src.onended=function(){ PVV.pcmCount=Math.max(0,(PVV.pcmCount||0)-1); var ix=PVV.pcmNodes.indexOf(src); if(ix>=0) PVV.pcmNodes.splice(ix,1); if(PVV.pcmCount===0 && PVV.streamDone && (PVV.audioGen||0)===gen){ PVV.pcmNext=0; var pcmCb=PVV.pcmDone||pvvHfAfterSpeech; try{ pcmCb(gen); }catch(e){ pvvHfAfterSpeech(); } } };
      src.start(PVV.pcmNext); PVV.pcmNext+=buf.duration; return true;
    }catch(e){ return false; }
  }
  function pvvConfirmHide(){
    var c=$('pvVoiceConfirm'); if(c) c.classList.add('hidden');
    var m=$('pvMeetConfirm'); if(m) m.classList.add('hidden');
    meetApplyCaptions();
  }
  function pvvConfirmHold(){
    clearTimeout(PVV.confirmTimer); PVV.confirmTimer=null;
    var rec=PVV.confirmRec; PVV.confirmRec=null;
    if(rec){ try{ rec.onresult=null; rec.onerror=null; rec.onend=null; rec.stop(); }catch(e){} }
  }
  function pvvConfirmClear(){ pvvConfirmHold(); PVV.confirm=null; pvvConfirmHide(); }
  function pvvYesNo(text){
    var t=' '+pvvToLatin(text).toLowerCase().replace(/[^a-z]+/g,' ').trim()+' ';
    if(/\b(haan|han|haa|ha|yes|yeah|yep|ji|bilkul|sahi|theek)\b/.test(t)) return 'yes';
    if(/\b(nahi|nahin|naheen|nheen|nhee|nhi|nai|na|no|nope|mat|galat|ruko)\b/.test(t)) return 'no';
    return '';
  }
  function pvvConfirmListen(){
    if(!PVV.handsfree || !PVV.confirm || PVV.confirmRec || PVV.listening || PVV.speaking || !PVV.SR) return;
    var rec; try{ rec=new PVV.SR(); }catch(e){ return; }
    PVV.confirmRec=rec; rec.lang=PVV.lang==='en-IN'?'en-IN':'hi-IN'; rec.continuous=false; rec.interimResults=false; rec.maxAlternatives=3;
    rec.onresult=function(ev){
      if(rec!==PVV.confirmRec) return;
      var ans='';
      for(var i=ev.resultIndex;i<ev.results.length;i++){
        var alts=pvvAltList(ev.results[i]);
        for(var j=0;j<alts.length;j++){ var y=pvvYesNo(alts[j]); if(y){ ans=y; break; } }
        if(ans) break;
      }
      if(ans==='yes') pvvConfirmYes();
      else if(ans==='no') pvvConfirmNo();
      else pvvStatus('Haan ya Nahi bolo');
    };
    rec.onerror=function(ev){
      if(rec!==PVV.confirmRec) return;
      var err=(ev&&ev.error)||'';
      if(err==='language-not-supported'||err==='bad-grammar'){ PVV.lang='en-IN'; try{ rec.lang='en-IN'; }catch(e){} }
    };
    rec.onend=function(){
      if(rec!==PVV.confirmRec) return;
      PVV.confirmRec=null;
      if(PVV.confirm && PVV.handsfree && !PVV.listening && !PVV.speaking && !PVV.confirmTimer){
        PVV.confirmTimer=setTimeout(function(){ PVV.confirmTimer=null; pvvConfirmListen(); }, 500);
      }
    };
    try{ rec.start(); }catch(e){ PVV.confirmRec=null; }
  }
  function pvvConfirmShow(c){
    PVV.confirm=c;
    var nm=c.name||pvvFirstName(c.agent)||'';
    var qtext='Kya aap '+nm+' se poochh rahe hain?';
    var tx=$('pvVoiceConfirmText'); if(tx) tx.textContent=qtext;
    var box=$('pvVoiceConfirm'); if(box) box.classList.remove('hidden');
    pvvStatus(qtext); pvvHeard('“'+(c.text||'')+'”'+(c.heard?' · Suna: '+c.heard:''));
    if(MEET && MEET.el && !MEET.el.classList.contains('hidden')){
      meetBanterPause(); meetSetSpeak(null); meetCaption('Aap \u00b7 Host',qtext);
      var mc=$('pvMeetConfirm'); if(mc) mc.classList.remove('hidden');
      var mcap=$('pvMeetCaption'); if(mcap) mcap.classList.remove('hidden');
    }
    if(PVV.handsfree) pvvHfHold();
    pvvConfirmListen();
  }
  function pvvConfirmYes(){
    var c=PVV.confirm; if(!c) return;
    pvvConfirmClear();
    var agent=c.agent, nm=c.name||pvvFirstName(agent)||'';
    pvvSetActive(agent);
    if(c.mode==='hf'){ pvvHfAsk(agent,nm,c.text,c.heard||''); }
    else { pvvAsk(agent,pvvQuestionFor(c.text,nm,c.heard||''),nm,c.heard||''); }
  }
  function pvvConfirmNo(){
    if(!PVV.confirm) return;
    pvvConfirmClear();
    var msg=PVV.handsfree?'Theek hai — dobara bolo':'Theek hai. Phir se mic tap karo.';
    pvvStatus(msg);
    if(MEET && MEET.el && !MEET.el.classList.contains('hidden')) meetCaption('Aap \u00b7 Host',msg);
    if(PVV.handsfree){ clearTimeout(PVV.hfTimer); PVV.hfTimer=setTimeout(pvvHfListen,350); }
    else if(MEET && MEET.el && !MEET.el.classList.contains('hidden')) meetBanterResume();
  }
  async function pvvAsk(agent,question,heardName,correctedFrom){
    pvvConfirmClear();
    var id=agentIdNum(agent); if(!id){ pvvStatus(heardName+' ka id nahi mila.'); return; }
    pvvSetActive(agent); var hkey=PVV.activeAgentId; var prevHist=(PVV.historyByAgent[hkey]||[]).slice(-8);
    meetAsking(agent,heardName);
    meetBanterPause();
    MEET.banter.silenced=false;
    pvvAudioGraph();
    var mine=++PVV.seq; var vm=voiceMeta(agent);
    var ans=$('pvVoiceAnswer'); ans.classList.remove('hidden'); ans.innerHTML='<span class="pvv-thinking">Soch raha hai…</span>';
    var rep=$('pvVoiceReplay'), again=$('pvVoiceAgain'); rep.classList.add('hidden'); again.classList.add('hidden');
    pvvPcmStop(); PVV.streamDone=false; PVV.audioStarted=false; PVV.pcmDone=null; PVV.speakerOverrideId=null;
    if(PVV.audioEl){ try{ PVV.audioEl.onended=null; PVV.audioEl.onerror=null; PVV.audioEl.pause(); }catch(e){} PVV.audioEl=null; } PVV.audioUrl='';
    pvvStatus(heardName+' sun raha hai');
    pvvHeard('“'+question+'”'+(correctedFrom?' · '+correctedFrom+' → '+heardName:'')+(vm.gender?' · '+(vm.gender==='male'?'Male voice':'Female voice')+(vm.voice?' ('+vm.voice+')':''):''));
    try{
      var res=await fetch('/api/agents/'+id+'/ask/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:question,language:PVV.lang==='hi-IN'?'hi':(PVV.lang==='en-IN'?'en':''),history:prevHist})});
      if(!res.ok){ var errData=await res.json().catch(function(){return {};}); throw new Error(pvvErr(errData.detail)||('HTTP '+res.status)); }
      var reader=res.body && res.body.getReader ? res.body.getReader() : null;
      if(!reader) throw new Error('Is browser me stream support nahi hai');
      var decoder=new TextDecoder(); var buf=''; var liveTxt=''; var doneTxt=''; var streamErr=''; var sawAudio=false; var doneSeen=false;
      function applyText(t){ ans.innerHTML='<span class="pvv-who">'+esc(heardName)+'</span><span class="pvv-text">'+esc(t)+'</span>'; }
      function handle(ev){
        if(!ev||!ev.type||mine!==PVV.seq) return;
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
    pvvConfirmClear();
    if(!allEmployees().length){ pvvStatus('Roster abhi load ho raha hai - ek second baad phir try karo.'); $('pvVoiceAgain').classList.remove('hidden'); return; }
    var toks=pvvTokens(q); var first=(toks[0]&&toks[0].lat)||'';
    var headHit=first?findAgentByName(first):null;
    var anyHit=headHit||findAgentByName(q);
    var active=pvvActiveAgent();
    var hit=headHit||(anyHit && !active ? anyHit : null);
    if(hit){
      var alias=pvvHeardAlias(hit,hit.name);
      if(pvvNeedsConfirm(hit)){ pvvConfirmShow({agent:hit.agent,name:hit.name,heard:alias,text:q,mode:'route'}); return; }
      pvvSetActive(hit.agent); pvvAsk(hit.agent,q,hit.name,alias); return;
    }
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
    PVV.speaking=false; PVV.speakerOverrideId=null; PVV.pcmDone=null;
    if(window.PVAvatarStage && window.PVAvatarStage.setAnalyser) window.PVAvatarStage.setAnalyser(null);
    if(MEET && MEET.el) meetSetSpeak(null);
    meetBanterResume();
    if(PVV.handsfree){ clearTimeout(PVV.hfTimer); PVV.hfTimer=setTimeout(pvvHfListen, 420); }
  }
  function pvvHfStart(){
    PVV.SR=PVV.SR||window.SpeechRecognition||window.webkitSpeechRecognition||null;
    if(!PVV.SR){ pvvHfToast('Is browser me voice sunna supported nahi hai'); return; }
    if(PVV.handsfree) return;
    PVV.handsfree=true; pvvHfPaint(); pvvHfPaintMute(); pvvStatus('Sun rahi hoon - naam bolo, jaise Amit, aaj kitna kaam hua?'); if(PVV.confirm) pvvConfirmListen(); else pvvHfListen();
  }
  function pvvHfStop(){ PVV.handsfree=false; pvvHfHold(); pvvConfirmHold(); pvvHfPaint(); }
  function pvvHfPaintMute(){ var b=document.getElementById('pvVoiceMute'); if(!b) return; b.textContent=PVV.handsfree?'Listening - tap to mute':(PVV.hfMuted?'Muted - tap to talk':'Tap to talk'); b.setAttribute('aria-pressed', PVV.handsfree?'true':'false'); b.classList.toggle('muted', !PVV.handsfree); }
  function pvvHfToggleMute(){ if(PVV.handsfree){ PVV.hfMuted=true; pvvHfStop(); pvvStatus('Mic muted - tap the pill to talk again'); } else { PVV.hfMuted=false; pvvHfStart(); } pvvHfPaintMute(); }
  function pvvHfListen(){
    if(!PVV.handsfree || !PVV.SR || PVV.listening || PVV.speaking) return;
    var rec; try{ rec=new PVV.SR(); }catch(e){ return; }
    PVV.hfRec=rec; rec.lang='hi-IN'; rec.continuous=true; rec.interimResults=true; rec.maxAlternatives=3;
    var handled=false;
    rec.onresult=function(ev){
      if(rec!==PVV.hfRec || handled) return;
      var fin='', mid=''; for(var i=ev.resultIndex;i<ev.results.length;i++){ var r=ev.results[i]; if(r.isFinal){ var pick=pvvBestAlt(r); fin+=pick.text+' '; } else { try{ mid+=pvvBestAlt(r).text+' '; }catch(e){} } }
      fin=fin.trim(); mid=mid.trim();
      if(!fin){
        if(mid && MEET && MEET.el && !MEET.el.classList.contains('hidden') && MEET.banter.on && !MEET.banter.paused){ meetBanterPause(); if(MEET.soundOn!==false){ meetCaption('Aap \\u00b7 Host','Boss bol rahe hain \u2026 sab sun rahe hain'); } }
        return;
      }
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
  function pvvQuestionFor(text, name, variant){
    var raw=String(text||'').trim();
    var drop={}; var dn=pvvLatin(name); if(dn) drop[dn]=1;
    var dv=pvvLatin(variant); if(dv) drop[dv]=1;
    var parts=raw.split(/([^A-Za-z\u0900-\u097F]+)/); var out=[];
    for(var i=0;i<parts.length;i+=2){
      var tok=parts[i]||''; var sep=parts[i+1]||''; var lat=pvvLatin(tok);
      if(tok && lat && drop[lat]) continue;
      out.push(tok+sep);
    }
    var rest=out.join('').replace(/[\s,.;:!?।]+/g,' ').trim();
    if(rest.length<3) return (name||raw)+' aaj ka update do';
    return rest;
  }
  function pvvHfOnHeard(text, mark){
    var mode=pvvMeetingCommand(text);
    if(mode){ mark(); pvvMeetingRun(mode); return; }
    meetHeard(text);
    if(pvvHushCommand(text)){ mark(); meetBossSilence(); return; }
    var proceed=function(){
      var toks=pvvTokens(text); var first=(toks[0]&&toks[0].lat)||'';
      var headHit=first?findAgentByName(first):null;
      var anyHit=headHit||findAgentByName(text);
      var active=pvvActiveAgent();
      var hit=headHit||(anyHit && !active ? anyHit : null);
      if(hit){
        var nm=hit.name, alias=pvvHeardAlias(hit,nm);
        if(pvvNeedsConfirm(hit)){
          mark(); pvvHfHold();
          pvvConfirmShow({agent:hit.agent,name:nm,heard:alias,text:text,mode:'hf'});
          return;
        }
        pvvSetActive(hit.agent); mark();
        pvvHfAsk(hit.agent, nm, text, alias);
        return;
      }
      if(active){ var anm=pvvFirstName(active)||active.name; pvvSetActive(active); mark(); pvvHfAsk(active, anm, text, ''); return; }
      pvvStatus('Naam bolkar shuru karo - Amit, Neha...');
    };
    var inMeet=!!(MEET && MEET.el && !MEET.el.classList.contains('hidden'));
    if(inMeet && MEET.banter.on && !MEET.banter.silenced && !PVV.confirm){ meetBossAnnounce(proceed); }
    else proceed();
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
  function pvvHfAsk(agent, name, text, correctedFrom){
    pvvHfHold(); PVV.speaking=true;
    pvvShowPanel();
    var ans=$('pvVoiceAnswer'); if(ans){ ans.innerHTML=''; }
    var rep=$('pvVoiceReplay'), again=$('pvVoiceAgain'); if(rep) rep.classList.add('hidden'); if(again) again.classList.add('hidden');
    pvvHeard('“'+text+'”');
    if(window.PVHERO3D && window.PVHERO3D.talk){ try{ window.PVHERO3D.talk(name); }catch(e){} }
    pvvAsk(agent, pvvQuestionFor(text, name, correctedFrom), name, correctedFrom);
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
  var MEET={el:null,stream:null,camOn:true,captions:(function(){ try{ var v=localStorage.getItem('pvMeetCaptions'); return v===null?true:v==='1'; }catch(e){ return true; } })(),soundOn:true,timer:null,t0:0,speakingId:null,agents:[],facing:'user',camToken:0,banter:{turns:[],i:0,source:'',roster:0,on:false,paused:false,tok:0,timer:null,cur:null,voiceTok:0,voicePlaying:false,voiceAbort:null,voiceDone:null,voiceSafety:null,growing:false,batches:0,turnSeq:0,reactionTimer:null,lastReactions:[],bossLines:[],silenced:false}};
  var MEET_COLORS=['#3b82f6','#22c55e','#f97316','#eab308','#a855f7','#ec4899'];
  /* Audited: team surfaces use original procedural Canvas2D busts or neutral initials; no raster character assets. */
  function meetAgentPool(){
    var all=allEmployees(), out=[], used={};
    all.forEach(function(a){ if(out.length<1 && /senior|head/i.test(String(a.role||''))){ out.push(a); used[String(a.id)]=1; } });
    ['leads','calling','followup','outreach','content','crm'].forEach(function(d){ var list=agentsFor(d)||[]; for(var i=0;i<list.length;i++){ var a=list[i]; if(out.length<6 && !used[String(a.id)]){ out.push(a); used[String(a.id)]=1; break; } } });
    all.forEach(function(a){ if(out.length<6 && !used[String(a.id)]){ out.push(a); used[String(a.id)]=1; } });
    return out.slice(0,6);
  }
  function meetEnsure(){
    if(MEET.el) return MEET.el;
    pvvEnsure();
    var d=document.createElement('div'); d.id='pvMeet'; d.className='pvm hidden';
    d.setAttribute('role','dialog'); d.setAttribute('aria-modal','true'); d.setAttribute('aria-label','Team update meeting');
    d.innerHTML=''
      +'<div class="pvm-sheet">'
      +'<div class="pvm-head"><button type="button" id="pvMeetBack" class="pvm-back" aria-label="Back"><svg viewBox="0 0 24 24"><path d="M15 5l-7 7 7 7"/></svg></button><div class="pvm-title"><b>Team update meeting</b><i class="pvm-dot"></i><span class="pvm-time" id="pvMeetTimer">00:00</span></div>'
      +'<div class="pvm-headbtns"><button type="button" id="pvMeetSpk" aria-label="Mute meeting audio" aria-pressed="false"><svg viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9H4Z"/><path d="M16.5 8.5a5 5 0 0 1 0 7"/><path class="pvm-spkx" d="M17 9l5 6M22 9l-5 6"/></svg></button>'
      +'<button type="button" id="pvMeetSwap" aria-label="Switch camera"><svg viewBox="0 0 24 24"><path d="M4 8h3l2-2h6l2 2h3v11H4V8Z"/><path d="M9 13a3 3 0 0 1 5-2M15 14a3 3 0 0 1-5 2"/></svg></button></div></div>'
      +'<div class="pvm-host" id="pvMeetHost"><video id="pvMeetVideo" autoplay muted playsinline></video>'
      +'<div class="pvm-hostph" id="pvMeetHostPh"><span class="pvm-av big" id="pvMeetHostAv">A</span><b>Aap (Host)</b><span class="pvm-sub" id="pvMeetHostMsg">Camera off</span><button type="button" id="pvMeetCamRetry" class="pvm-sub hidden" style="margin-top:8px;border:0;border-radius:999px;padding:8px 14px;background:#f97316;color:#111827;font:700 12px/1.2 system-ui,sans-serif;cursor:pointer">Camera retry</button></div>'
      +'<span class="pvm-tag">Aap \u00b7 Host</span></div>'
      +'<div class="pvm-grid" id="pvMeetGrid"></div>'
      +'<div class="pvm-caption" id="pvMeetCaption"><span class="pvm-chip" id="pvMeetChip">Aap \u00b7 Host</span><span class="pvm-text" id="pvMeetText">Naam bolo, jaise Amit, aaj kitna kaam hua?</span><span class="pvm-int hidden" id="pvMeetInt">\u26a1 Interrupt</span><div class="pvm-confirm hidden" id="pvMeetConfirm"><button type="button" id="pvMeetYes">Haan</button><button type="button" id="pvMeetNo">Nahi</button></div></div>'
      +'<form class="pvm-ask hidden" id="pvMeetForm" autocomplete="off"><input id="pvMeetInput" type="text" placeholder="Amit, aaj kitna kaam hua?" aria-label="Type a question"/><button type="submit">Ask</button></form>'
      +'<div class="pvm-controls">'
      +'<button type="button" id="pvMeetCam" aria-label="Camera" aria-pressed="true"><svg viewBox="0 0 24 24"><rect x="3" y="6" width="12" height="12" rx="2"/><path d="M15 10l5-3v10l-5-3"/></svg></button>'
      +'<button type="button" id="pvMeetMic" aria-label="Mute microphone" aria-pressed="false"><svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8"/></svg></button>'
      +'<button type="button" id="pvMeetCc" class="pvm-cc" aria-label="Captions on - tap to hide" aria-pressed="true">CC</button>'
      +'<button type="button" id="pvMeetReact" aria-label="Send a smile"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8.5 14.5a4.5 4.5 0 0 0 7 0M9 9.6h.01M15 9.6h.01"/></svg></button>'
      +'<button type="button" id="pvMeetMore" aria-label="More options"><svg viewBox="0 0 24 24"><circle cx="5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="19" cy="12" r="1.4"/></svg></button>'
      +'<button type="button" id="pvMeetEnd" class="pvm-end" aria-label="End call"><svg viewBox="0 0 24 24"><path d="M4 14c4-4 12-4 16 0l-2 3-3-1v-2a10 10 0 0 0-6 0v2l-3 1-2-3Z"/></svg><span>End call</span></button>'
      +'</div></div>';
    document.body.appendChild(d);
    MEET.el=d;
    $('pvMeetEnd').onclick=closeMeeting;
    $('pvMeetYes').onclick=pvvConfirmYes; $('pvMeetNo').onclick=pvvConfirmNo;
    $('pvMeetMic').onclick=meetToggleMic;
    $('pvMeetCam').onclick=meetToggleCam;
    $('pvMeetSpk').onclick=meetToggleSpk;
    var ccb=$('pvMeetCc'); if(ccb) ccb.onclick=meetToggleCc;
    var mr=$('pvMeetCamRetry'); if(mr) mr.onclick=function(ev){ if(ev&&ev.stopPropagation) ev.stopPropagation(); MEET.camOn=true; meetStartCam(); };
    var ms=$('pvMeetSwap'); if(ms) ms.onclick=meetSwitchCam;
    $('pvMeetBack').onclick=closeMeeting;
    $('pvMeetReact').onclick=meetReact;
    $('pvMeetMore').onclick=meetToggleAsk;
    $('pvMeetForm').addEventListener('submit',function(ev){ ev.preventDefault(); var inp=$('pvMeetInput'); var q=(inp.value||'').trim(); if(!q) return; inp.value=''; var go=function(){ PVV.lang=''; pvvRoute(q); }; if(MEET.banter.on && !MEET.banter.silenced && !PVV.confirm){ meetBossAnnounce(go); } else { go(); } });
    $('pvMeetGrid').addEventListener('click',function(ev){ var t=ev.target.closest?ev.target.closest('.pvm-tile'):null; if(!t) return; var ag=findAgent(t.getAttribute('data-agent')); if(ag) pvvSetActive(ag); var f=$('pvMeetForm'), i=$('pvMeetInput'); if(f) f.classList.remove('hidden'); if(i){ i.value=t.getAttribute('data-name')+', '; try{ i.focus(); }catch(e){} } });
    return d;
  }
  function meetFillTiles(list){
    var g=$('pvMeetGrid'); if(!g) return;
    MEET.agents=list||meetAgentPool();
    g.setAttribute('data-count', String(MEET.agents.length));
    g.innerHTML=MEET.agents.map(function(a,i){ var nm=pvvFirstName(a)||a.name; var c=MEET_COLORS[i%MEET_COLORS.length]; return '<button class="pvm-tile" type="button" style="--c:'+c+'" data-agent="'+esc(a.id)+'" data-name="'+esc(nm)+'">'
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
    else { var nmc=String(chip||'').split(' ')[0]||''; c.innerHTML='<span class="pvm-chip-init" style="background:'+MEET_COLORS[idx%MEET_COLORS.length]+'">'+esc(nmc.charAt(0).toUpperCase())+'</span>'; var sp=document.createElement('span'); sp.textContent=chip; c.appendChild(sp); c.style.color=MEET_COLORS[idx%MEET_COLORS.length]; }
    if(t) t.textContent=text||'';
  }
  function meetHeard(text){ if(MEET && MEET.el && !MEET.el.classList.contains('hidden')){ meetCaption('Aap \u00b7 Host','\u201c'+text+'\u201d'); } }
  function pvvHushCommand(text){
    var raw=String(text||''); var t=' '+pvvToLatin(raw).toLowerCase().replace(/[^a-z]+/g,' ')+' ';
    if(/(\u091a\u0941\u092a|\u0936\u093e\u0902\u0924|\u0936\u093e\u0928\u094d\u0924|\u091a\u0941\u092a\u094d\u092a\u0940)/.test(raw)) return true;
    return /\b(chup|chupp|chupcho|chuppi|shant|shaant|quiet|silence|silent|mute)\b/.test(t);
  }
  function meetBossLines(){
    var B=MEET.banter; if(B.bossLines && B.bossLines.length) return B.bossLines;
    return ['Boss kuch bol rahe hain, sab shaant baith jao!','Arre chup chup, Boss bol rahe hain!','Sab shaant baith jao, Boss ka signal aa gaya!','Oye sab ruk jao, Boss kuch bol rahe hain!','Ek minute sab chup, Boss sunna chahte hain!','Boss ki baat pe sab quiet, chalo suno!','Sab log shanti se baith jao, Boss bol rahe hain!','Arey sab chup ho jao, Boss ki baat pehle!'];
  }
  function meetBossAnnounce(next){
    var B=MEET.banter;
    if(!MEET.el || MEET.el.classList.contains('hidden') || !B.on || B.silenced || PVV.confirm){ if(next) next(); return; }
    meetBanterPause();
    var pool=(MEET.agents&&MEET.agents.length)?MEET.agents:allEmployees();
    if(!pool || !pool.length){ if(next) next(); return; }
    var a=pool[Math.floor(Math.random()*pool.length)];
    var lines=meetBossLines(); var line=String(lines[Math.floor(Math.random()*lines.length)]||'').trim();
    if(!line){ if(next) next(); return; }
    var turn={agent_id:agentIdNum(a), name:a.name||pvvFirstName(a)||'', department:a.department||'', role:a.role||'AI specialist', text:line, mood:'calm', interrupt:false};
    meetBanterShow(turn);
    var called=false;
    function go(){ if(called) return; called=true; if(next) next(); }
    if(MEET.soundOn===false){ setTimeout(go, 1300); return; }
    var safety=setTimeout(go, 3600);
    try{ meetBanterSpeak(turn, function(){ clearTimeout(safety); go(); }); }catch(e){ clearTimeout(safety); setTimeout(go, 300); }
  }
  function meetBossSilence(){
    var B=MEET.banter; B.silenced=true;
    meetBanterPause();
    if(MEET.el){
      var tiles=MEET.el.querySelectorAll('.pvm-tile');
      for(var i=0;i<tiles.length;i++){ tiles[i].classList.remove('speaking'); tiles[i].classList.remove('interrupting'); }
    }
    if(window.PVAvatarStage && window.PVAvatarStage.setSpeaker) window.PVAvatarStage.setSpeaker(null);
    if(window.PVAvatarStage && window.PVAvatarStage.setBanterSpeaker) window.PVAvatarStage.setBanterSpeaker(null);
    MEET.speakingId='';
    if(MEET.el && !MEET.el.classList.contains('hidden')) meetCaption('Aap \u00b7 Host','Ji Boss \u2014 sab chup ho gaye. Ab koi nahi bolega jab tak aap nahi bolenge.');
    pvvStatus('Sab chup ho gaye \u2014 Boss boliye');
  }
  function meetSetSpeak(agent){
    if(!MEET || !MEET.el) return;
    var id=agent?String(agent.id):''; MEET.speakingId=id;
    if(agent && meetIdx(agent)<0 && MEET.agents.length){ if(MEET.agents.length<6){ MEET.agents=MEET.agents.concat([agent]); } else { MEET.agents[MEET.agents.length-1]=agent; } meetFillTiles(MEET.agents.slice()); }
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
    var pool=allEmployees(), out=(MEET.agents||[]).slice(), seen={}, i;
    for(i=0;i<out.length;i++) seen[String(out[i].id)]=1;
    for(i=0;i<turns.length && out.length<6;i++){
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
    if(idx<0 && a && a.id && MEET.agents.length && MEET.agents.length<6){ MEET.agents=MEET.agents.concat([a]); meetFillTiles(MEET.agents.slice()); idx=meetIdx(a); }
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
    meetBanterReact(turn, idx);
  }
  function meetBanterKey(t){ return pvvLatin(t&&t.name)+'|'+pvvLatin(t&&t.text); }
  function meetBanterGrow(tok, target, maxBatches){
    var B=MEET.banter; var tries=0;
    function one(){
      if(tok!==B.tok || B.turns.length>=target || tries>=maxBatches) return Promise.resolve(B.turns.length);
      tries++;
      var seed='meet-'+Date.now().toString(36)+'-'+Math.floor(Math.random()*1e9).toString(36);
      return fetch('/api/meetings/banter?seed='+encodeURIComponent(seed),{headers:{'Accept':'application/json'}}).then(function(r){
        if(!r.ok) throw new Error('HTTP '+r.status); return r.json();
      }).then(function(data){
        if(tok!==B.tok) return B.turns.length;
        var add=meetBanterClean(data), seen={}, i;
        for(i=0;i<B.turns.length;i++){ seen[meetBanterKey(B.turns[i])]=1; }
        for(i=0;i<add.length;i++){ var k=meetBanterKey(add[i]); if(!seen[k]){ seen[k]=1; B.turns.push(add[i]); } }
        B.batches=(B.batches||0)+1;
        if(!B.source && data && data.source) B.source=String(data.source);
        return B.turns.length;
      }).catch(function(){ return B.turns.length; });
    }
    function loop(){
      return one().then(function(n){
        if(tok!==B.tok) return n;
        if(B.turns.length>=target || tries>=maxBatches) return B.turns.length;
        return loop();
      });
    }
    return loop();
  }
  function meetBanterVoiceStop(){
    var B=MEET.banter; B.voiceTok++;
    if(B.voiceAbort){ try{ B.voiceAbort.abort(); }catch(e){} B.voiceAbort=null; }
    if(B.voiceSafety){ clearTimeout(B.voiceSafety); B.voiceSafety=null; }
    if(B.voicePlaying){
      try{ pvvPcmStop(); }catch(e){}
      if(PVV.audioEl){ try{ PVV.audioEl.onended=null; PVV.audioEl.onerror=null; PVV.audioEl.pause(); }catch(e){} PVV.audioEl=null; }
      PVV.speaking=false; PVV.speakerOverrideId=null; PVV.pcmDone=null; PVV.streamDone=true;
      if(window.PVAvatarStage && window.PVAvatarStage.setAnalyser) window.PVAvatarStage.setAnalyser(null);
      B.voicePlaying=false;
    }
    B.voiceDone=null;
  }
  function meetBanterVoiceEnded(tok){
    var B=MEET.banter; if(tok!==B.voiceTok) return;
    if(!B.voicePlaying) return;
    B.voicePlaying=false; B.voiceAbort=null;
    if(B.voiceSafety){ clearTimeout(B.voiceSafety); B.voiceSafety=null; }
    PVV.speaking=false; PVV.speakerOverrideId=null; PVV.pcmDone=null;
    if(window.PVAvatarStage && window.PVAvatarStage.setAnalyser) window.PVAvatarStage.setAnalyser(null);
    if(PVV.handsfree){ clearTimeout(PVV.hfTimer); PVV.hfTimer=setTimeout(pvvHfListen,420); }
    var cb=B.voiceDone; B.voiceDone=null; if(cb){ try{ cb(true); }catch(e){} }
  }
  /* Banter lines are spoken through the same Gemini Live / PCM playback path as agent answers.
     The agent is asked to repeat the caption line; captions keep the original script line. */
  function meetBanterSpeak(turn, done){
    var B=MEET.banter;
    var a=meetBanterLocalAgent(turn, allEmployees()) || {id:turn.agent_id,name:turn.name,role:turn.role||'AI specialist',department:turn.department||''};
    var id=agentIdNum(a);
    if(!id || MEET.soundOn===false){ if(done) done(false); return; }
    var tok=++B.voiceTok;
    B.voiceAbort=(typeof AbortController!=='undefined')?new AbortController():null;
    B.voicePlaying=true;
    PVV.speakerOverrideId=String(a.id);
    PVV.speaking=true;
    try{ pvvAudioGraph(); }catch(e){}
    pvvPcmStop(); PVV.streamDone=false; PVV.audioStarted=false;
    PVV.pcmDone=function(){ meetBanterVoiceEnded(tok); };
    if(PVV.audioEl){ try{ PVV.audioEl.onended=null; PVV.audioEl.onerror=null; PVV.audioEl.pause(); }catch(e){} PVV.audioEl=null; }
    pvvHfHold();
    var prompt='Sirf yeh line bolo, bilkul waise hi jaise likhi hai. Kuch add ya badlo mat, koi sawaal ka jawab mat do: "'+turn.text+'"';
    var sawAudio=false, doneSeen=false, finished=false;
    function finish(ok){
      if(finished) return; finished=true;
      clearTimeout(noAudio);
      if(tok!==B.voiceTok) return;
      if(ok){ meetBanterVoiceEnded(tok); return; }
      if(!B.voicePlaying) return;
      B.voicePlaying=false; B.voiceAbort=null;
      if(B.voiceSafety){ clearTimeout(B.voiceSafety); B.voiceSafety=null; }
      PVV.speaking=false; PVV.speakerOverrideId=null; PVV.pcmDone=null;
      if(window.PVAvatarStage && window.PVAvatarStage.setAnalyser) window.PVAvatarStage.setAnalyser(null);
      if(PVV.handsfree){ clearTimeout(PVV.hfTimer); PVV.hfTimer=setTimeout(pvvHfListen,420); }
      var cb=B.voiceDone; B.voiceDone=null; if(cb){ try{ cb(false); }catch(e){} }
    }
    var noAudio=setTimeout(function(){
      if(tok===B.voiceTok && B.voicePlaying && !sawAudio){ try{ if(B.voiceAbort) B.voiceAbort.abort(); }catch(e){} finish(false); }
    }, 12000);
    var opts={method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:prompt,language:'',history:[]})};
    if(B.voiceAbort) opts.signal=B.voiceAbort.signal;
    fetch('/api/agents/'+id+'/ask/stream',opts).then(function(res){
      if(!res.ok) throw new Error('HTTP '+res.status);
      var reader=res.body && res.body.getReader ? res.body.getReader() : null;
      if(!reader) throw new Error('no stream');
      var dec=new TextDecoder(); var buf='';
      function handle(ev){
        if(tok!==B.voiceTok || !B.voicePlaying || finished) return;
        if(!ev || !ev.type) return;
        if(ev.type==='audio'){
          if(ev.format==='pcm16' || String(ev.audio_mime||ev.mime||'').indexOf('pcm')>=0){ if(pvvPcmChunk(ev.audio_base64)) sawAudio=true; }
          else if(ev.audio_base64){
            sawAudio=true; pvvPcmStop();
            PVV.audioUrl='data:'+(ev.audio_mime||ev.mime||'audio/wav')+';base64,'+ev.audio_base64;
            pvvPlay(PVV.audioUrl);
            if(PVV.audioEl){ PVV.audioEl.onended=function(){ meetBanterVoiceEnded(tok); }; PVV.audioEl.onerror=function(){ finish(false); }; }
          }
        } else if(ev.type==='done'){ doneSeen=true; PVV.streamDone=true; }
      }
      function pump(){
        return reader.read().then(function(rd){
          if(rd.done) return;
          buf+=dec.decode(rd.value,{stream:true}); var nl;
          while((nl=buf.indexOf('\n'))>=0){ var line=buf.slice(0,nl).trim(); buf=buf.slice(nl+1); if(line){ var ev=null; try{ ev=JSON.parse(line); }catch(e){} handle(ev); } }
          return pump();
        });
      }
      return pump().then(function(){
        buf+=dec.decode(); if(buf.trim()){ try{ handle(JSON.parse(buf.trim())); }catch(e){} }
        if(tok!==B.voiceTok || finished) return;
        if(!doneSeen) PVV.streamDone=true;
        var playing=(PVV.pcmCount||0)>0 || (PVV.audioEl && !PVV.audioEl.paused && !PVV.audioEl.ended);
        if(!sawAudio){ finish(false); }
        else if(!playing){ meetBanterVoiceEnded(tok); }
      });
    }).catch(function(){ if(tok!==B.voiceTok) return; finish(false); });
  }
  function meetBanterNext(){
    var B=MEET.banter; if(!B.on || B.paused || !B.turns.length) return;
    if(!MEET.el || MEET.el.classList.contains('hidden')) return;
    if(PVV.speaking){ B.paused=true; return; }
    var tok=B.tok;
    if(B.i>=B.turns.length){
      if(B.growing){ clearTimeout(B.timer); B.timer=setTimeout(meetBanterNext, 1200); return; }
      B.growing=true;
      meetBanterGrow(tok, B.turns.length+6, 2).then(function(n){
        B.growing=false;
        if(tok!==B.tok || !B.on || B.paused) return;
        if(B.i>=B.turns.length){ B.i=0; clearTimeout(B.timer); B.timer=setTimeout(meetBanterNext, 30000); }
        else { clearTimeout(B.timer); B.timer=setTimeout(meetBanterNext, 1200); }
      });
      return;
    }
    var turn=B.turns[B.i]; B.i++;
    meetBanterShow(turn);
    var wait=meetBanterDwell(turn.text);
    var shown=Date.now();
    var turnSeq=(B.turnSeq=(B.turnSeq||0)+1);
    var finished=false;
    function schedule(delay){
      if(tok!==B.tok || turnSeq!==B.turnSeq || !B.on || B.paused) return;
      clearTimeout(B.timer); B.timer=setTimeout(meetBanterNext, Math.max(300,delay));
    }
    function done(spoke){
      if(finished) return; finished=true;
      if(B.voiceSafety){ clearTimeout(B.voiceSafety); B.voiceSafety=null; }
      if(tok!==B.tok || turnSeq!==B.turnSeq) return;
      schedule(Math.max(wait-(Date.now()-shown), spoke?700:300));
    }
    if(MEET.soundOn===false){ schedule(wait); return; }
    B.voiceDone=done;
    B.voiceSafety=setTimeout(function(){
      if(finished) return; finished=true;
      if(tok!==B.tok || turnSeq!==B.turnSeq) return;
      meetBanterVoiceStop();
      schedule(Math.max(600, wait-(Date.now()-shown)));
    }, Math.max(wait+14000,18000));
    meetBanterSpeak(turn, done);
  }
  function meetBanterPause(){
    var B=MEET.banter; if(!B.on) return;
    B.paused=true; clearTimeout(B.timer); B.timer=null;
    meetBanterVoiceStop();
  }
  function meetBanterResume(){
    var B=MEET.banter; if(!B.on || !B.paused || B.silenced) return;
    if(!MEET.el || MEET.el.classList.contains('hidden') || PVV.speaking) return;
    B.paused=false; clearTimeout(B.timer); B.timer=setTimeout(meetBanterNext, 1400);
  }
  function meetBanterClearReactions(){
    var B=MEET.banter; if(B.reactionTimer){ clearTimeout(B.reactionTimer); B.reactionTimer=null; }
    if(!MEET.el) return;
    var chips=MEET.el.querySelectorAll('.pvm-rx');
    for(var i=chips.length-1;i>=0;i--){ try{ if(chips[i].parentNode) chips[i].parentNode.removeChild(chips[i]); else if(chips[i].remove) chips[i].remove(); }catch(e){} }
  }
  function meetBanterReact(turn, idx){
    meetBanterClearReactions();
    if(!MEET.el) return;
    var emap={proud:['\ud83d\udc4f','\ud83d\udd25'],teasing:['\ud83d\ude02','\ud83d\ude0f'],sassy:['\ud83d\ude05','\ud83d\udd25'],savage:['\ud83d\udd25','\ud83d\ude02'],peacemaker:['\ud83d\ude4f','\u2764\ufe0f'],calm:['\ud83d\udc4d','\u2705'],defensive:['\ud83d\ude2c','\ud83d\ude02'],amused:['\ud83d\ude02','\ud83d\udc4f'],neutral:['\ud83d\udc4d']};
    var pool=emap[turn.mood]||emap.neutral;
    var tiles=MEET.el.querySelectorAll('.pvm-tile'); if(!tiles.length) return;
    var n=(turn.interrupt||turn.mood==='savage'||turn.mood==='teasing'||turn.mood==='amused')?2:1;
    if(tiles.length<2) n=0;
    var out=[], base=(MEET.banter.i||0);
    for(var k=0;k<n;k++){
      var ti=((idx<0?0:idx)+k+1)%tiles.length; if(ti===idx) ti=(ti+1)%tiles.length;
      var em=pool[k%pool.length];
      var chip=document.createElement('span'); chip.className='pvm-rx'; chip.textContent=em; chip.setAttribute('aria-hidden','true');
      try{ tiles[ti].appendChild(chip); }catch(e){}
      out.push({agent:tiles[ti].getAttribute('data-name')||'',emoji:em});
    }
    MEET.banter.lastReactions=out;
    MEET.banter.reactionTimer=setTimeout(function(){ meetBanterClearReactions(); }, 2800);
  }
  function meetBanterStop(){
    var B=MEET.banter; B.tok++; clearTimeout(B.timer); B.timer=null;
    meetBanterVoiceStop(); meetBanterClearReactions();
    B.turns=[]; B.i=0; B.source=''; B.roster=0; B.on=false; B.paused=false; B.cur=null; B.growing=false; B.batches=0; B.lastReactions=[]; B.silenced=false;
    meetBanterClearStyle(); var cap=$('pvMeetCaption'); if(cap) cap.classList.remove('banter');
  }
  function meetBanterStart(){
    var B=MEET.banter; B.tok++; var tok=B.tok; clearTimeout(B.timer); B.timer=null;
    meetBanterVoiceStop(); meetBanterClearReactions();
    B.turns=[]; B.i=0; B.source=''; B.roster=0; B.on=false; B.paused=false; B.cur=null; B.growing=false; B.batches=0; B.lastReactions=[]; B.silenced=false;
    var seed='meet-'+Date.now().toString(36)+'-'+Math.floor(Math.random()*1e9).toString(36);
    fetch('/api/meetings/banter?seed='+encodeURIComponent(seed),{headers:{'Accept':'application/json'}}).then(function(r){
      if(!r.ok) throw new Error('HTTP '+r.status); return r.json();
    }).then(function(data){
      if(tok!==B.tok || !MEET.el || MEET.el.classList.contains('hidden')) return;
      var turns=meetBanterClean(data); if(!turns.length) return;
      B.source=String((data&&data.source)||''); B.roster=Number((data&&data.roster_size)||0)||0;
      B.bossLines=(data&&Array.isArray(data.boss_lines))?data.boss_lines.map(String).slice(0,60):[];
      B.turns=turns; B.i=0; B.on=true; B.batches=1;
      meetBanterRoster(turns);
      meetBanterGrow(tok, 12, 4);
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
    if(!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia){ MEET.camOn=false; meetPaintCam(); meetHostFallback(); meetHostMsg(meetCamErr()); meetRetryShow(true); return; }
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
      try{ st.getVideoTracks().forEach(function(track){ track.addEventListener('ended', function(){ if(MEET.stream===st){ MEET.stream=null; MEET.camOn=false; meetPaintCam(); meetHostFallback(); meetHostMsg('Camera band ho gaya - retry dabayein'); meetRetryShow(true); } }); }); }catch(e){}
      var ph=$('pvMeetHostPh'); if(ph) ph.classList.add('hidden');
    }).catch(function(err){
      if(token!==MEET.camToken) return;
      MEET.stream=null; MEET.camOn=false; meetPaintCam(); meetHostFallback(); meetHostMsg(meetCamErr(err)); meetRetryShow(true);
    });
  }
  function meetStopCam(){ MEET.camToken++; meetStopStream(); meetHostFallback(); meetHostMsg('Camera off'); meetRetryShow(false); }
  function meetToggleCam(){ MEET.camOn=!MEET.camOn; if(MEET.camOn){ meetStartCam(); } else { meetStopCam(); meetPaintCam(); } }
  function meetSwitchCam(){ if(!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia){ MEET.camOn=false; meetPaintCam(); meetHostFallback(); meetHostMsg(meetCamErr()); meetRetryShow(true); return; } MEET.facing=(MEET.facing==='user'?'environment':'user'); MEET.camOn=true; meetPaintCam(); meetStopCam(); meetHostMsg('Camera switch ho raha hai...'); meetRetryShow(false); meetStartCam(); }
  function meetToggleMic(){ PVV.hfMuted=!PVV.hfMuted; if(PVV.hfMuted){ pvvHfStop(); } else { pvvHfStart(); } var b=$('pvMeetMic'); if(b){ b.classList.toggle('off',PVV.hfMuted); b.setAttribute('aria-pressed', PVV.hfMuted?'true':'false'); } pvvHfPaintMute(); }
  function meetApplyCaptions(){
    var b=$('pvMeetCc'); if(b){ b.classList.toggle('off',!MEET.captions); b.setAttribute('aria-pressed', MEET.captions?'true':'false'); b.setAttribute('aria-label', MEET.captions?'Captions on - tap to hide':'Captions off - tap to show'); }
    var cap=$('pvMeetCaption'); if(cap){
      var cf=$('pvMeetConfirm'); var force=!!(cf && !cf.classList.contains('hidden'));
      cap.classList.toggle('hidden', !MEET.captions && !force);
    }
  }
  function meetSaveCaptions(){ try{ localStorage.setItem('pvMeetCaptions', MEET.captions?'1':'0'); }catch(e){} }
  function meetToggleCc(){ MEET.captions=!MEET.captions; meetSaveCaptions(); meetApplyCaptions(); }
  function meetApplySound(){
    var b=$('pvMeetSpk'); if(b){ b.classList.toggle('off',!MEET.soundOn); b.setAttribute('aria-pressed', MEET.soundOn?'false':'true'); b.setAttribute('aria-label','Mute meeting audio'); }
    if(PVV && PVV.master){ try{ PVV.master.gain.value=MEET.soundOn?1:0; }catch(e){} }
    if(PVV && PVV.audioEl){ try{ PVV.audioEl.muted=!MEET.soundOn; }catch(e){} }
  }
  function meetToggleSpk(){ MEET.soundOn=!MEET.soundOn; meetApplySound(); }
  function meetToggleAsk(){ var f=$('pvMeetForm'); if(!f) return; f.classList.toggle('hidden'); var i=$('pvMeetInput'); if(i && !f.classList.contains('hidden')){ try{ i.focus(); }catch(e){} } }
  function meetOpen(){
    pvvConfirmClear();
    PVV.activeAgentId=null; PVV.historyByAgent={}; pvvPaintActive();
    var m=meetEnsure(); meetFillTiles();
    MEET.soundOn=true; meetApplySound(); meetApplyCaptions();
    MEET.camOn=true; meetPaintCam();
    var av=$('pvMeetHostAv'); if(av){ var on=(S.company&&S.company.owner_name)||''; av.textContent=(on.trim().charAt(0)||'A').toUpperCase(); }
    m.classList.remove('hidden'); document.body.classList.add('pvm-open');
    MEET.t0=Date.now(); if(MEET.timer) clearInterval(MEET.timer); MEET.timer=setInterval(meetClock,500); meetClock();
    var fn0=pvvFirstName(MEET.agents[0])||'Amit'; meetCaption('Aap \u00b7 Host','Naam bolo, jaise '+fn0+', aaj kitna kaam hua?');
    PVV.hfMuted=false; if(!PVV.SR){ PVV.SR=window.SpeechRecognition||window.webkitSpeechRecognition||null; }
    if(PVV.SR && !PVV.handsfree){ pvvHfStart(); }
    meetStartCam();
    meetBanterStart();
  }
  function closeMeeting(){ var m=MEET.el; if(!m) return; m.classList.add('hidden'); document.body.classList.remove('pvm-open'); if(MEET.timer){ clearInterval(MEET.timer); MEET.timer=null; } meetBanterStop(); pvvClose(); meetStopCam(); meetSetSpeak(null); if(window.PVAvatarStage && window.PVAvatarStage.setAnalyser) window.PVAvatarStage.setAnalyser(null); }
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
      +'<div class="pvv-confirm hidden" id="pvVoiceConfirm"><b id="pvVoiceConfirmText"></b><span class="pvv-confirm-btns"><button type="button" id="pvConfirmYes">Haan</button><button type="button" id="pvConfirmNo">Nahi</button></span></div>'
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
    $('pvConfirmYes').onclick=pvvConfirmYes; $('pvConfirmNo').onclick=pvvConfirmNo;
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
    pvvConfirmClear();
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
    var c=S.company; openDrawer('<div><h3>Settings</h3><p>Company profile &amp; workspace</p></div>','<div class="pv-detail-top"><div class="pv-detail-avatar" style="background:#2563eb">'+esc((c.initials||initials(c.name||packName())).slice(0,3))+'</div><div><h3>'+esc(c.name)+'</h3><p>'+esc(c.industry_label||packName())+'</p></div></div><dl class="pv-kv"><dt>Brand</dt><dd>'+esc(c.brand_name)+'</dd><dt>Tagline</dt><dd>'+esc(c.tagline)+'</dd><dt>Owner</dt><dd>'+esc(c.owner_name||'')+'</dd><dt>Location</dt><dd>'+esc(c.location||'—')+'</dd><dt>Industry pack</dt><dd>'+esc(c.pack_key||'—')+'</dd></dl><p class="pv-form-note">Brand and owner profile come from the backend tenant. API keys are stored only in secure server-side storage, never in chat.</p><div class="pv-row-actions"><a class="pv-btn" href="/settings-connectors.html">Settings → Connectors</a></div>');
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
    window.__pvVoiceState=function(){ return {activeAgentId:PVV.activeAgentId,historyByAgent:PVV.historyByAgent,confirm:PVV.confirm?{agentId:PVV.confirm.agent&&PVV.confirm.agent.id,name:PVV.confirm.name,heard:PVV.confirm.heard,text:PVV.confirm.text,mode:PVV.confirm.mode}:null,lastAlternatives:PVV.lastAlternatives||null}; };
    window.__pvMeetBanterState=function(){ var B=MEET.banter; return {on:B.on,paused:B.paused,source:B.source,roster:B.roster,index:B.i,total:B.turns.length,current:B.cur?{agent_id:B.cur.agent_id,name:B.cur.name,mood:B.cur.mood,interrupt:B.cur.interrupt,text:B.cur.text}:null}; };
    window.__pvMeetState=function(){ return {captions:MEET.captions,soundOn:MEET.soundOn,agents:MEET.agents.map(function(a){ return String(a.id); }),tiles:(MEET.el&&MEET.el.querySelectorAll?MEET.el.querySelectorAll('.pvm-tile').length:0),voicePlaying:!!MEET.banter.voicePlaying,voiceTok:MEET.banter.voiceTok||0,batches:MEET.banter.batches||0,lastReactions:(MEET.banter.lastReactions||[]).slice()}; };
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
  var PVV_AUDIO_UNLOCKED=false;
  function pvvUnlockAudio(){
    try{
      var c=pvvAudioGraph(); if(!c) return;
      if(c.state==='suspended'){ var pr=c.resume(); if(pr&&pr.catch) pr.catch(function(){}); }
      if(!PVV_AUDIO_UNLOCKED){ PVV_AUDIO_UNLOCKED=true; try{ var bb=c.createBuffer(1,1,22050); var ss=c.createBufferSource(); ss.buffer=bb; ss.connect(c.destination); ss.start(0); }catch(e){} }
    }catch(e){}
  }
  try{
    document.addEventListener('pointerdown',pvvUnlockAudio,{capture:true,passive:true});
    document.addEventListener('touchstart',pvvUnlockAudio,{capture:true,passive:true});
    document.addEventListener('click',pvvUnlockAudio,{capture:true,passive:true});
    document.addEventListener('keydown',pvvUnlockAudio,{capture:true});
    document.addEventListener('visibilitychange',function(){ if(!document.hidden && PVV.audioCtx && PVV.audioCtx.state==='suspended'){ try{ var pr2=PVV.audioCtx.resume(); if(pr2&&pr2.catch) pr2.catch(function(){}); }catch(e){} } });
  }catch(e){}
  document.addEventListener('DOMContentLoaded',function(){ wire(); boot().catch(function(e){ toast('Could not load dashboard data'); console.error(e); }); });
})();