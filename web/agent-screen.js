/* Ghar Leads — Agent work screen (FE-PROD-10). Live API fields only, never invented numbers. */
(function(){
  'use strict';

  var STYLE_ID = 'as-work-style';
  var POLL_MS = 10000;
  var state = { gen: 0, agent: null, timer: null, activity: [], digest: null, status: 'loading', lastUpdated: 0, events: [], eventSource: null };

  function esc(v){
    return String(v == null ? '' : v).replace(/[&<>"']/g, function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }
  function clean(v){ return String(v == null ? '' : v).replace(/\s+/g, ' ').trim(); }
  function metric(v){
    if(v === null || v === undefined || v === '') return '—';
    if(typeof v === 'number') return isFinite(v) ? String(v) : '—';
    var s = clean(v);
    if(!s || s === 'null' || s === 'undefined' || s === 'NaN') return '—';
    return s;
  }
  function taskMeta(v){
    var t = clean(v);
    if(!t || /^waiting for work$/i.test(t) || /^no current task$/i.test(t) || /^no task$/i.test(t)){
      return {text:'abhi koi task nahi', empty:true};
    }
    return {text:t, empty:false};
  }
  function statusMeta(v){
    var s = clean(v).toLowerCase();
    if(!s) return {label:'—', cls:'neutral'};
    if(['working','busy','running'].indexOf(s) >= 0) return {label:'Kaam chal raha hai', cls:'work'};
    if(s === 'idle' || s === 'online' || s === 'ready') return {label:'Online · ready', cls:'on'};
    if(s === 'offline') return {label:'Offline', cls:'off'};
    return {label:clean(v), cls:'neutral'};
  }
  function deptName(v){
    var map = {leads:'Leads', calling:'Calling', followup:'Follow-up', crm:'CRM', outreach:'Outreach', content:'Content'};
    var k = clean(v).toLowerCase();
    return map[k] || clean(v) || '—';
  }
  function timeAgo(v){
    if(v === null || v === undefined || v === '') return '—';
    var d = v instanceof Date ? v : new Date(typeof v === 'number' ? (v < 1e12 ? v * 1000 : v) : String(v));
    if(isNaN(d.getTime())) return '—';
    var mins = Math.max(0, Math.round((Date.now() - d.getTime()) / 60000));
    if(mins < 1) return 'abhi';
    if(mins < 60) return mins + ' min pehle';
    if(mins < 1440) return Math.round(mins / 60) + ' ghante pehle';
    return Math.round(mins / 1440) + ' din pehle';
  }
  function agoText(item){
    if(!item) return '';
    if(typeof item.ago_minutes === 'number' && isFinite(item.ago_minutes)){
      var m = Math.max(0, Math.round(item.ago_minutes));
      if(m < 1) return 'abhi';
      if(m < 60) return m + ' min pehle';
      if(m < 1440) return Math.round(m / 60) + ' ghante pehle';
      return Math.round(m / 1440) + ' din pehle';
    }
    return timeAgo(item.created_at);
  }
  function lastActiveText(v){
    if(v === null || v === undefined || v === '') return '—';
    var d = v instanceof Date ? v : new Date(typeof v === 'number' ? (v < 1e12 ? v * 1000 : v) : String(v));
    if(isNaN(d.getTime())) return '—';
    try{
      return d.toLocaleString('en-IN', {day:'2-digit', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit'});
    }catch(e){ return d.toISOString().slice(0,16).replace('T',' '); }
  }
  function injectStyle(){
    if(document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      '.as-work{margin:8px 0 6px;padding:12px;border-radius:16px;border:1px solid rgba(255,142,44,.30);background:linear-gradient(160deg,rgba(255,122,20,.11),rgba(5,18,42,.72));overflow:hidden;box-sizing:border-box}',
      '.as-work *{box-sizing:border-box;min-width:0}',
      '.as-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px}',
      '.as-title{font:700 10.5px Sora,Inter,sans-serif;letter-spacing:.75px;text-transform:uppercase;color:#ffb066}',
      '.as-live{display:inline-flex;align-items:center;gap:5px;font-size:9.5px;line-height:1.25;color:#a8bfdd;text-align:right}',
      '.as-live i{display:block;width:6px;height:6px;border-radius:50%;background:#38d98a;box-shadow:0 0 0 3px rgba(56,217,138,.14);flex:none}',
      '.as-live.loading i{background:#ffb066;box-shadow:0 0 0 3px rgba(255,176,102,.14)}',
      '.as-live.err i{background:#ff7a7a;box-shadow:0 0 0 3px rgba(255,122,122,.14)}',
      '.as-task{padding:10px 11px;border-radius:12px;background:rgba(3,13,32,.58);border:1px solid rgba(130,170,240,.16)}',
      '.as-task-top{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:5px}',
      '.as-status{display:inline-flex;align-items:center;gap:5px;font-size:9.5px;font-weight:700;padding:3px 8px;border-radius:999px;background:rgba(255,255,255,.05);border:1px solid rgba(150,180,225,.18);color:#c5d6ee}',
      '.as-status.on{color:#9af1bb;border-color:rgba(80,210,140,.24);background:rgba(30,140,85,.16)}',
      '.as-status.work{color:#ffd0a0;border-color:rgba(255,150,60,.3);background:rgba(255,122,20,.16)}',
      '.as-status.off{color:#b7c5db;border-color:rgba(150,170,200,.18);background:rgba(120,140,170,.12)}',
      '.as-task-label{font-size:9px;text-transform:uppercase;letter-spacing:.55px;color:#8fa9cc}',
      '.as-task-value{margin-top:2px;font:700 13.5px Inter,sans-serif;line-height:1.35;color:#fff;overflow-wrap:anywhere}',
      '.as-task-value.empty{font-weight:600;color:#d1ddee}',
      '.as-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin-top:9px}',
      '.as-stat{padding:8px 5px;text-align:center;border-radius:11px;background:rgba(3,13,32,.50);border:1px solid rgba(130,170,240,.13)}',
      '.as-stat b{display:block;font:700 17px Sora,Inter,sans-serif;line-height:1.1;color:#fff;overflow-wrap:anywhere}',
      '.as-stat span{display:block;margin-top:3px;font-size:8.5px;line-height:1.25;letter-spacing:.25px;text-transform:uppercase;color:#91a9cd}',
      '.as-team{margin-top:7px;font-size:9.5px;line-height:1.4;color:#91a9cd;overflow-wrap:anywhere}',
      '.as-team b{color:#dbe8fa;font-weight:600}',
      '.as-sec{margin-top:12px}',
      '.as-sec h5{margin:0 0 6px;font-size:9.5px;letter-spacing:.65px;text-transform:uppercase;color:#8fb4e8;display:flex;align-items:center;justify-content:space-between;gap:8px}',
      '.as-sec h5 em{font-style:normal;font-size:8.5px;letter-spacing:0;text-transform:none;color:#7f97ba}',
      '.as-chips{display:flex;flex-wrap:wrap;gap:6px}',
      '.as-chip{max-width:100%;padding:5px 9px;border-radius:999px;font-size:10px;line-height:1.25;color:#d9e7fa;background:rgba(255,122,20,.12);border:1px solid rgba(255,150,60,.26);overflow-wrap:anywhere}',
      '.as-empty{padding:9px 10px;border-radius:11px;background:rgba(3,13,32,.42);border:1px dashed rgba(130,170,240,.18);font-size:10.5px;line-height:1.45;color:#9fb6d6;overflow-wrap:anywhere}',
      '.as-empty b{color:#dbe8fa;font-weight:600}',
      '.as-rows{display:grid;grid-template-columns:minmax(0,1fr);gap:6px}',
      '.as-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border-radius:10px;background:rgba(3,13,32,.42);border:1px solid rgba(130,170,240,.11)}',
      '.as-row span{font-size:9.5px;text-transform:uppercase;letter-spacing:.4px;color:#91a9cd}',
      '.as-row b{font-size:10.5px;font-weight:600;line-height:1.3;color:#e4eefc;text-align:right;overflow-wrap:anywhere}',
      '.as-acts{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}',
      '.as-acts li{display:flex;align-items:flex-start;gap:8px;padding:8px 9px;border-radius:10px;background:rgba(3,13,32,.42);border:1px solid rgba(130,170,240,.10)}',
      '.as-acts li>i{display:block;width:5px;height:5px;margin-top:4px;border-radius:50%;background:#ff9a3d;flex:none;box-shadow:0 0 0 3px rgba(255,154,61,.12)}',
      '.as-acts div{min-width:0;display:flex;flex-direction:column;gap:2px}',
      '.as-acts b{font-size:10.5px;font-weight:600;line-height:1.35;color:#e4eefc;overflow-wrap:anywhere}',
      '.as-acts span{font-size:8.5px;line-height:1.25;color:#8fa9cc}',
      '@media(max-width:360px){.as-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}',
      '@media(prefers-reduced-motion:reduce){.as-live i{box-shadow:none}}'
    ].join('');
    document.head.appendChild(st);
  }

  function getJSON(url){
    return fetch(url, {headers:{'Accept':'application/json'}, cache:'no-store'}).then(function(r){
      if(!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
  }
  function idKey(v){ return String(v == null ? '' : v).replace(/[^0-9a-zA-Z]/g, '').toLowerCase(); }
  function eventTitle(ev){
    if(!ev) return 'Event';
    var p = ev.payload && typeof ev.payload === 'object' ? ev.payload : {};
    var kind = clean(ev.kind) || 'event';
    if(p.title) return kind + ' · ' + clean(p.title);
    if(p.step) return kind + ' · ' + clean(p.step);
    if(p.workflow) return kind + ' · ' + clean(p.workflow);
    if(p.agent) return kind + ' · ' + clean(p.agent);
    if(p.property_id) return kind + ' · property #' + clean(p.property_id);
    if(p.visit_id) return kind + ' · visit #' + clean(p.visit_id);
    if(p.run_id) return kind + ' · run #' + clean(p.run_id);
    if(p.reason) return kind + ' · ' + clean(p.reason);
    return kind;
  }
  function eventMatchesAgent(ev, agent){
    if(!ev || !agent) return false;
    var p = ev.payload && typeof ev.payload === 'object' ? ev.payload : {};
    if(p.agent_id && (String(p.agent_id) === String(agent.id) || idKey(p.agent_id) === idKey(agent.id) || idKey(p.agent_id).replace(/^ag/, '') === idKey(agent.id).replace(/^ag/, ''))) return true;
    if(p.agent && clean(p.agent).toLowerCase() === clean(agent.name).toLowerCase()) return true;
    return false;
  }
  function eventTime(ev){
    if(!ev) return '—';
    if(typeof ev.ts === 'number') return timeAgo(ev.ts);
    return timeAgo(ev.created_at);
  }
  function sameAgent(a, ref){
    if(!a || !ref) return false;
    if(String(a.id) === String(ref.id)) return true;
    var ak = idKey(a.id), rk = idKey(ref.id);
    if(ak && ak === rk) return true;
    if(ak && rk && ak.replace(/^ag/, '') === rk.replace(/^ag/, '')) return true;
    return false;
  }
  function findAgent(list, ref){
    if(!Array.isArray(list) || !ref) return null;
    for(var i=0;i<list.length;i++){ if(sameAgent(list[i], ref)) return list[i]; }
    var rn = clean(ref.name).toLowerCase(), rd = clean(ref.department).toLowerCase();
    if(rn){
      for(var j=0;j<list.length;j++){
        if(clean(list[j].name).toLowerCase() === rn && (!rd || clean(list[j].department).toLowerCase() === rd)) return list[j];
      }
    }
    return null;
  }

  function render(panel, agent, ctx){
    if(!panel || !agent) return;
    var tm = taskMeta(agent.current_task);
    var sm = statusMeta(agent.status);
    var stats = agent.stats && typeof agent.stats === 'object' ? agent.stats : {};
    var runs = stats.runs_today !== undefined ? stats.runs_today : agent.runs_today;
    var tools = Array.isArray(agent.tools) ? agent.tools.map(clean).filter(Boolean) : [];
    var digest = ctx && ctx.digest ? ctx.digest : null;
    var teamRuns = digest ? metric(digest.runs_today) : '—';
    var teamLeads = digest ? metric(digest.leads_today) : '—';
    var status = ctx && ctx.status ? ctx.status : 'loading';
    var liveLabel = status === 'ok' ? 'Live · ' + (ctx.lastUpdated ? timeAgo(ctx.lastUpdated) : 'abhi update hua') : (status === 'err' ? 'Live update nahi mila' : 'Sync ho raha hai…');
    var acts = ctx && Array.isArray(ctx.activity) ? ctx.activity : [];
    var dept = deptName(agent.department);

    var html = ''
      + '<div class="as-head"><span class="as-title">Kaam ki live jankari</span><span class="as-live ' + esc(status === 'ok' ? '' : status) + '"><i></i>' + esc(liveLabel) + '</span></div>'
      + '<div class="as-task">'
      +   '<div class="as-task-top"><span class="as-status ' + esc(sm.cls) + '">' + esc(sm.label) + '</span><span class="as-task-label">Current task</span></div>'
      +   '<div class="as-task-value' + (tm.empty ? ' empty' : '') + '">' + esc(tm.text) + '</div>'
      + '</div>'
      + '<div class="as-grid">'
      +   '<div class="as-stat"><b>' + esc(metric(stats.done_today)) + '</b><span>Tasks done</span></div>'
      +   '<div class="as-stat"><b>' + esc(metric(stats.failed_today)) + '</b><span>Tasks failed</span></div>'
      +   '<div class="as-stat"><b>' + esc(metric(runs)) + '</b><span>Runs aaj</span></div>'
      + '</div>'
      + '<div class="as-team">Team aaj: <b>' + esc(teamRuns) + '</b> runs · <b>' + esc(teamLeads) + '</b> naye leads <span>(company-wide)</span></div>'
      + '<div class="as-sec"><h5>Tools &amp; permissions <em>agent row se live</em></h5>'
      +   (tools.length
            ? '<div class="as-chips">' + tools.map(function(t){ return '<span class="as-chip">' + esc(t) + '</span>'; }).join('') + '</div>'
            : '<div class="as-empty"><b>—</b> Is teammate ko abhi koi tool/permission nahi mili.</div>')
      + '</div>'
      + '<div class="as-sec"><h5>Live activity</h5><div class="as-rows">'
      +   '<div class="as-row"><span>Last activity</span><b>' + esc(lastActiveText(agent.last_active)) + '</b></div>'
      + '</div></div>'
      + (function(){
          var allEvents = ctx && Array.isArray(ctx.events) ? ctx.events : [];
          var own = allEvents.filter(function(ev){ return eventMatchesAgent(ev, agent); }).slice(0, 4);
          var feed = own.length ? own : allEvents.slice(0, 3);
          return '<div class="as-sec"><h5>Live events <em>SSE /api/events</em></h5>' +
            (feed.length
              ? '<ul class="as-acts">' + feed.map(function(ev){
                  return '<li><i></i><div><b>' + esc(eventTitle(ev)) + '</b><span>' + esc(eventTime(ev)) + (own.length ? ' · is agent ka event' : ' · company event') + '</span></div></li>';
                }).join('') + '</ul>'
              : '<div class="as-empty"><b>—</b> Abhi koi live backend event nahi aaya.</div>') + '</div>';
        })()
      + '<div class="as-sec"><h5>Department activity <em>' + esc(dept) + ' team se</em></h5>'
      +   (acts.length
            ? '<ul class="as-acts">' + acts.slice(0, 3).map(function(a){
                return '<li><i></i><div><b>' + esc(a.title || a.kind || 'Activity') + '</b><span>' + esc(agoText(a)) + '</span></div></li>';
              }).join('') + '</ul>'
            : '<div class="as-empty"><b>—</b> Is department ki abhi koi activity record nahi hai.</div>')
      + '</div>';
    panel.innerHTML = html;
  }

  function connectEvents(){
    if(typeof EventSource === 'undefined') return;
    if(state.eventSource){ try{ state.eventSource.close(); }catch(e){} state.eventSource = null; }
    try{
      var src = new EventSource('/api/events');
      state.eventSource = src;
      src.onmessage = function(msg){
        if(!msg || !msg.data) return;
        var ev; try{ ev = JSON.parse(msg.data); }catch(e){ return; }
        state.events.unshift(ev);
        state.events = state.events.slice(0, 40);
        var panel = document.getElementById('pcAgentWork');
        if(!panel || !panel.isConnected || !state.agent) return;
        if(eventMatchesAgent(ev, state.agent)){
          refresh();
          return;
        }
        render(panel, state.agent, {status: state.status || 'loading', activity: state.activity, digest: state.digest, lastUpdated: state.lastUpdated, events: state.events});
      };
      src.onerror = function(){ /* polling fallback already runs every 10s */ };
    }catch(e){}
  }

  function refresh(){
    var panel = document.getElementById('pcAgentWork');
    if(!panel || !state.agent) return;
    var myGen = state.gen;
    var ref = state.agent;
    Promise.allSettled([
      getJSON('/api/agents'),
      getJSON('/api/company/workforce?limit=200'),
      getJSON('/api/reports/digest')
    ]).then(function(res){
      if(myGen !== state.gen) return;
      panel = document.getElementById('pcAgentWork');
      if(!panel || !panel.isConnected) return;

      var agentsRes = res[0], wfRes = res[1], digestRes = res[2];
      var agents = agentsRes.status === 'fulfilled' && Array.isArray(agentsRes.value) ? agentsRes.value : null;
      var wf = wfRes.status === 'fulfilled' && wfRes.value ? wfRes.value : null;
      var digest = digestRes.status === 'fulfilled' && digestRes.value ? digestRes.value : null;
      var live = agents ? findAgent(agents, ref) : null;
      var emp = wf && Array.isArray(wf.employees) ? findAgent(wf.employees, ref) : null;
      var merged = Object.assign({}, ref);
      if(live){
        Object.keys(live).forEach(function(k){ if(live[k] !== undefined) merged[k] = live[k]; });
      }
      if(emp){
        if(emp.status !== undefined) merged.status = emp.status;
        if(emp.current_task !== undefined && !live) merged.current_task = emp.current_task;
        if(emp.last_active !== undefined) merged.last_active = emp.last_active;
      }
      if(!live && !emp && agentsRes.status === 'rejected' && wfRes.status === 'rejected'){
        state.status = 'err';
        render(panel, state.agent, {status:'err', activity:state.activity, digest:state.digest, lastUpdated:state.lastUpdated, events:state.events});
        return;
      }
      if(live || emp) state.agent = merged;

      var dept = clean((live || emp || ref).department).toLowerCase();
      var acts = wf && Array.isArray(wf.recent_activity) && dept
        ? wf.recent_activity.filter(function(a){ return clean(a && a.department).toLowerCase() === dept; })
        : state.activity;
      if(digest) state.digest = digest;
      if(wf && Array.isArray(wf.recent_activity)) state.activity = acts;
      state.status = 'ok';
      state.lastUpdated = Date.now();
      render(panel, state.agent, {status:'ok', activity:state.activity, digest:state.digest, lastUpdated:state.lastUpdated, events:state.events});
    }).catch(function(){
      if(myGen !== state.gen) return;
      panel = document.getElementById('pcAgentWork');
      if(!panel) return;
      state.status = 'err';
      render(panel, state.agent, {status:'err', activity:state.activity, digest:state.digest, lastUpdated:state.lastUpdated, events:state.events});
    });
  }

  function mount(agent){
    if(!agent) return;
    injectStyle();
    state.gen += 1;
    state.agent = Object.assign({}, agent);
    state.activity = [];
    state.digest = null;
    state.events = [];
    state.status = 'loading';
    state.lastUpdated = 0;
    if(state.timer){ clearInterval(state.timer); state.timer = null; }
    var panel = document.getElementById('pcAgentWork');
    if(!panel) return;
    panel.setAttribute('data-agent-id', String(agent.id == null ? '' : agent.id));
    render(panel, state.agent, {status:'loading', activity:[], digest:null, lastUpdated:0, events:[]});
    connectEvents();
    refresh();
    state.timer = setInterval(function(){
      var p = document.getElementById('pcAgentWork');
      var drawer = document.getElementById('pcDrawer');
      if(!p || !p.isConnected || !drawer || drawer.classList.contains('hidden')){
        clearInterval(state.timer); state.timer = null; return;
      }
      if(!document.hidden) refresh();
    }, POLL_MS);
  }

  document.addEventListener('visibilitychange', function(){
    if(document.hidden) return;
    var panel = document.getElementById('pcAgentWork');
    var drawer = document.getElementById('pcDrawer');
    if(panel && panel.isConnected && drawer && !drawer.classList.contains('hidden')) refresh();
  });

  window.AgentScreen = { mount: mount, version: '1.0' };
})();
