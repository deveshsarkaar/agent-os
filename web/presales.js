/* Real Estate Presales Command Centre — legacy web/ screens. Live API reads only; missing contracts show Backend pending. */
(function () {
  'use strict';
  var R = window.RES;
  if (!R) return;

  function esc(v) { return R.esc(v); }
  function errText(e) {
    var m = (e && e.message) ? e.message : String(e || 'Request failed');
    if (e && e.status === 401) return 'HTTP 401 — sign in with a workspace session, then reload. ' + m;
    return m;
  }
  function setSource(el, live, label, isErr) {
    if (!el) return;
    R.setSource(el, live, label || (live ? 'Live API' : 'API unavailable'));
    if (isErr) { el.classList.remove('green', 'orange'); el.classList.add('red'); }
  }
  function toneFor(status) {
    var s = String(status || '').toLowerCase();
    if (s === 'completed' || s === 'won' || s === 'ok' || s === 'ready' || s === 'configured' || s === 'connected' || s === 'active' || s === 'working' || s === 'busy' || s === 'running') return 'green';
    if (s === 'cancelled' || s === 'no_show' || s === 'failed' || s === 'lost' || s === 'not_available' || s === 'not_configured' || s === 'disabled' || s === 'offline' || s === 'missing') return 'red';
    if (s === 'scheduled' || s === 'pending' || s === 'due' || s === 'queued') return 'orange';
    return 'muted';
  }
  function chip(status, label) {
    return '<span class="res-chip ' + toneFor(status) + '">' + esc(label || status || 'unknown') + '</span>';
  }
  function pretty(v) { return String(v == null ? '' : v).replace(/_/g, ' '); }
  function text(v) { return (v === null || v === undefined || v === '') ? '—' : String(v); }
  function pendingBox(title, detail) { return R.pending(title, detail); }
  function errorBox(title, detail) { return R.errorBox(title, detail); }
  function emptyBox(msg) { return '<div class="ps-empty">' + esc(msg) + '</div>'; }
  function value(v) { return typeof v === 'number' && isFinite(v) ? String(v) : '—'; }
  function readErr(reason) { return errText(reason && reason.reason ? reason.reason : reason); }

  /* ---------------------------------------------------------------- hub */
  async function initHub() {
    var src = R.$('#hubSource');
    var today = R.dateISO(new Date());
    var out = await Promise.allSettled([
      R.api('/api/reports/digest'),
      R.api('/api/reports/daily?day=' + encodeURIComponent(today))
    ]);
    var digest = out[0].status === 'fulfilled' ? out[0].value : null;
    var daily = out[1].status === 'fulfilled' ? out[1].value : null;
    var any = Boolean(digest || daily);
    setSource(src, any, any ? 'Live APIs connected' : 'APIs unavailable', !any);
    R.$('#hubLeadsToday').textContent = digest ? value(digest.leads_today) : '—';
    R.$('#hubVisitsToday').textContent = digest ? value(digest.visits_booked_today) : '—';
    R.$('#hubFollowupsDue').textContent = digest ? value(digest.followups_due) : '—';
    var median = daily && typeof daily.median_first_reply_seconds === 'number' ? (Math.round(daily.median_first_reply_seconds * 10) / 10 + 's') : '—';
    R.$('#hubFirstReply').textContent = median;
    R.$('#hubLeadsTodayNote').textContent = digest ? 'from /api/reports/digest' : 'digest API did not answer';
    R.$('#hubVisitsTodayNote').textContent = digest ? ('completed ' + text(digest.visits_completed_today) + ' · no-show ' + text(digest.visits_no_show_today)) : 'digest API did not answer';
    R.$('#hubFollowupsDueNote').textContent = digest ? 'open tasks due now' : 'digest API did not answer';
    R.$('#hubFirstReplyNote').textContent = daily ? (median === '—' ? 'not tracked for today' : 'today · /api/reports/daily') : 'daily report API did not answer';
  }

  /* ---------------------------------------------------------- lead detail */
  var ld = { leads: null, error: '', leadId: null, seq: 0, visits: null, visitsError: '', followups: null, followupsError: '' };

  function findLead(id) {
    if (!ld.leads) return null;
    for (var i = 0; i < ld.leads.length; i++) if (String(ld.leads[i].id) === String(id)) return ld.leads[i];
    return null;
  }

  function leadPickerHtml(selected, placeholder) {
    var opts = '';
    if (!selected) opts += '<option value="">' + esc(placeholder || 'Select a lead') + '</option>';
    (ld.leads || []).forEach(function (l) {
      opts += '<option value="' + esc(l.id) + '"' + (selected && String(selected.id) === String(l.id) ? ' selected' : '') + '>' +
        esc(l.name + ' · ' + l.source + ' · #' + l.id) + '</option>';
    });
    return '<div class="res-panel ps-picker-panel"><div class="ps-picker"><label for="ldLeadSelect">Choose a lead</label>' +
      '<select class="res-select" id="ldLeadSelect">' + opts + '</select></div>' +
      '<a class="res-btn res-btn-ghost res-btn-sm" href="/presales.html">Back to presales hub</a></div>';
  }

  function bindLeadPicker() {
    var sel = R.$('#ldLeadSelect');
    if (!sel) return;
    sel.addEventListener('change', function () {
      var id = Number(sel.value);
      if (!id) return;
      ld.leadId = id;
      ld.visits = null; ld.followups = null; ld.visitsError = ''; ld.followupsError = '';
      try { history.replaceState(null, '', '?id=' + encodeURIComponent(String(id))); } catch (e) {}
      renderLeadDetail();
      loadLeadRelated(id);
    });
  }

  function renderLeadVisits() {
    var box = R.$('#ldVisits');
    if (!box) return;
    if (ld.visitsError) { box.innerHTML = errorBox('Visits API did not answer', ld.visitsError); return; }
    if (ld.visits === null) { box.innerHTML = '<div class="ps-empty">Loading visits…</div>'; return; }
    if (!ld.visits.length) { box.innerHTML = emptyBox('No site visits booked for this lead yet.'); return; }
    box.innerHTML = '<div class="ps-list">' + ld.visits.map(function (v) {
      return '<div class="ps-item"><div class="ps-item-main"><b>Visit #' + esc(v.id) + ' · Property #' + esc(v.property_id) + '</b>' +
        '<span>' + esc(R.fmtDateTime(v.slot_at) || '—') + '</span></div>' + chip(v.status || 'scheduled', pretty(v.status || 'scheduled')) + '</div>';
    }).join('') + '</div>';
  }

  function renderLeadFollowups() {
    var box = R.$('#ldFollowups');
    if (!box) return;
    if (ld.followupsError) { box.innerHTML = errorBox('Follow-ups API did not answer', ld.followupsError); return; }
    if (ld.followups === null) { box.innerHTML = '<div class="ps-empty">Loading follow-ups…</div>'; return; }
    if (!ld.followups.length) { box.innerHTML = emptyBox('No follow-up tasks stored for this lead yet.'); return; }
    box.innerHTML = '<div class="ps-list">' + ld.followups.map(function (t) {
      return '<div class="ps-item"><div class="ps-item-main"><b>' + esc(t.title) + '</b>' +
        '<span>Due ' + esc(R.fmtDateTime(t.due_at) || '—') + ' · ' + esc(t.channel) + (t.visit_id ? ' · Visit #' + esc(t.visit_id) : '') + '</span></div>' +
        chip(t.status, pretty(t.status)) + '</div>';
    }).join('') + '</div>';
  }

  function renderLeadDetail() {
    var root = R.$('#ldRoot');
    if (!root) return;
    if (ld.error) { root.innerHTML = errorBox('Leads API did not answer', ld.error); return; }
    if (ld.leads === null) { root.innerHTML = '<div class="ps-empty">Loading leads…</div>'; return; }
    if (!ld.leads.length) { root.innerHTML = '<div class="res-panel">' + emptyBox('No leads yet. New enquiries will appear here as soon as they land.') + '</div>'; return; }
    var id = Number(ld.leadId);
    var lead = findLead(id);
    var picker = leadPickerHtml(lead, lead ? '' : 'Lead #' + (isFinite(id) ? id : '') + ' not in the latest ' + ld.leads.length + ' leads');
    if (!lead) {
      root.innerHTML = picker + '<div class="res-panel">' + errorBox('Lead not found', 'That lead id is not in the latest ' + ld.leads.length + ' rows returned by /api/leads. Pick a lead above.') + '</div>';
      bindLeadPicker();
      return;
    }
    var budget = (typeof lead.budget === 'number') ? R.fmtINR(lead.budget) : 'Not shared';
    var statusChip = lead.status ? chip(lead.status, pretty(lead.status)) : '<span class="res-chip gold">Not returned by leads API</span>';
    var html = picker;
    html += '<div class="ps-two">';
    html += '<section class="res-panel"><div class="res-panel-head"><div><h3>Lead profile</h3><p>Live row from GET /api/leads.</p></div><span class="res-chip green">Live API</span></div>' +
      '<div class="ps-kv">' +
      '<div class="ps-kv-item"><span>Phone</span><b>' + esc(text(lead.phone)) + '</b></div>' +
      '<div class="ps-kv-item"><span>Source</span><b>' + esc(text(lead.source)) + '</b></div>' +
      '<div class="ps-kv-item"><span>Budget</span><b>' + esc(budget) + '</b></div>' +
      '<div class="ps-kv-item"><span>Status</span><b>' + statusChip + '</b></div>' +
      '<div class="ps-kv-item"><span>Received</span><b>' + esc(R.fmtDateTime(lead.created_at) || '—') + '</b></div>' +
      '<div class="ps-kv-item"><span>Lead ID</span><b>#' + esc(lead.id) + '</b></div>' +
      '</div><div class="ps-message"><span>Message</span><p>' + esc(lead.message || '—') + '</p></div></section>';
    html += '<section class="res-panel"><div class="res-panel-head"><div><h3>Qualification signals</h3><p>Score, grade, location, intent aur next best action ke liye backend read contract abhi nahi hai.</p></div><span class="res-chip gold">Backend pending</span></div>' +
      '<div class="ps-signals">' +
      '<div class="ps-signal"><span>Lead score</span><b><span class="res-chip gold">Backend pending</span></b></div>' +
      '<div class="ps-signal"><span>Grade</span><b><span class="res-chip gold">Backend pending</span></b></div>' +
      '<div class="ps-signal"><span>Location</span><b><span class="res-chip gold">Backend pending</span></b></div>' +
      '<div class="ps-signal"><span>Intent</span><b><span class="res-chip gold">Backend pending</span></b></div>' +
      '</div>' +
      pendingBox('Next best action', 'Next best action needs score, stage and intent, which no API returns yet. No recommended action is generated or stored on this device.') +
      '</section></div>';
    html += '<div class="ps-two" style="margin-top:16px">' +
      '<section class="res-panel"><div class="res-panel-head"><div><h3>Site visits for this lead</h3><p>Live from GET /api/visits?lead_id=' + esc(lead.id) + '.</p></div><span class="res-chip green">Live API</span></div><div id="ldVisits"></div></section>' +
      '<section class="res-panel"><div class="res-panel-head"><div><h3>Follow-up tasks for this lead</h3><p>Live from GET /api/followups?lead_id=' + esc(lead.id) + '.</p></div><span class="res-chip green">Live API</span></div><div id="ldFollowups"></div></section>' +
      '</div>';
    root.innerHTML = html;
    bindLeadPicker();
    renderLeadVisits();
    renderLeadFollowups();
  }

  async function loadLeadRelated(id) {
    var seq = ++ld.seq;
    var out = await Promise.allSettled([
      R.api('/api/visits?lead_id=' + encodeURIComponent(String(id)) + '&limit=50'),
      R.api('/api/followups?lead_id=' + encodeURIComponent(String(id)) + '&limit=50')
    ]);
    if (seq !== ld.seq) return;
    if (out[0].status === 'fulfilled') ld.visits = Array.isArray(out[0].value.visits) ? out[0].value.visits : []; else { ld.visits = []; ld.visitsError = errText(out[0].reason); }
    if (out[1].status === 'fulfilled') ld.followups = Array.isArray(out[1].value.followups) ? out[1].value.followups : []; else { ld.followups = []; ld.followupsError = errText(out[1].reason); }
    renderLeadVisits();
    renderLeadFollowups();
  }

  async function initLeadDetail() {
    var params = new URLSearchParams(location.search);
    ld.leadId = Number(params.get('id') || '');
    var src = R.$('#ldSource');
    try {
      var data = await R.api('/api/leads?limit=200');
      ld.leads = Array.isArray(data.leads) ? data.leads : [];
      ld.error = '';
      setSource(src, true, 'Live · ' + ld.leads.length + ' leads');
    } catch (e) {
      ld.leads = [];
      ld.error = errText(e);
      setSource(src, false, 'API unavailable', true);
      renderLeadDetail();
      return;
    }
    if (!ld.leadId && ld.leads.length) ld.leadId = ld.leads[0].id;
    renderLeadDetail();
    if (findLead(ld.leadId)) loadLeadRelated(ld.leadId);
  }

  /* ------------------------------------------------------- cold outreach */
  async function initColdOutreach() {
    var out = await Promise.allSettled([
      R.api('/api/company/overview?days=90'),
      R.api('/api/outreach/status'),
      R.api('/api/outreach/sends?limit=25')
    ]);
    var overview = out[0].status === 'fulfilled' ? out[0].value : null;
    var status = out[1].status === 'fulfilled' ? out[1].value : null;
    var sendsData = out[2].status === 'fulfilled' ? out[2].value : null;
    var sends = sendsData && Array.isArray(sendsData.sends) ? sendsData.sends : null;
    var src = R.$('#coSource');
    var any = Boolean(overview || status || sendsData);
    setSource(src, any, any ? 'Live APIs connected' : 'APIs unavailable', !any);
    R.$('#coPending').innerHTML = pendingBox('Cold-lead audience, segments and campaign builder', 'No API selects old or dormant leads, scores last-contact age or creates a cold-outreach audience. Those controls stay disabled here; only real outreach workflow runs and send records are shown below, with no mock contacts.');

    var items = overview && overview.campaigns && Array.isArray(overview.campaigns.items) ? overview.campaigns.items : [];
    var sentTotal = items.reduce(function (sum, it) { return sum + (typeof it.sent === 'number' ? it.sent : 0); }, 0);
    R.$('#coSent').textContent = overview ? String(sentTotal) : '—';
    R.$('#coSentNote').textContent = overview ? 'workflow runs grouped by overview' : 'overview API did not answer';
    R.$('#coActive').textContent = overview ? value(overview.campaigns.active_count) : '—';
    R.$('#coActiveNote').textContent = overview ? ('running ' + text(overview.campaigns.running_count) + ' · queued or running') : 'overview API did not answer';
    R.$('#coSends').textContent = sends ? String(sends.length) : '—';
    R.$('#coSendsNote').textContent = sends ? 'latest rows from /api/outreach/sends' : 'outreach sends API did not answer';
    R.$('#coChannel').textContent = status ? (status.configured_channel || 'None') : '—';
    R.$('#coChannelNote').textContent = status ? 'from /api/outreach/status · names only' : 'outreach status API did not answer';

    var campBox = R.$('#coCampaigns');
    if (!overview) campBox.innerHTML = errorBox('Overview API did not answer', errText(out[0].reason));
    else if (!items.length) campBox.innerHTML = emptyBox('No campaign or outreach workflow runs were recorded in the last 90 days.');
    else campBox.innerHTML = '<div class="res-table-wrap"><table class="res-table"><thead><tr><th>Campaign / workflow</th><th>Status</th><th>Channel</th><th>Runs</th><th>Replied</th></tr></thead><tbody>' +
      items.map(function (item) {
        return '<tr><td><b>' + esc(item.name) + '</b></td><td>' + chip(item.status, item.status) + '</td><td>' + esc(item.channel || '—') + '</td><td>' + esc(value(item.sent)) + '</td><td>' + (item.replied === null || item.replied === undefined ? '—' : esc(String(item.replied))) + '</td></tr>';
      }).join('') + '</tbody></table></div>';

    var chBox = R.$('#coChannels');
    if (!status) chBox.innerHTML = errorBox('Outreach status API did not answer', errText(out[1].reason));
    else {
      var keys = status.channels ? Object.keys(status.channels) : [];
      if (!keys.length) chBox.innerHTML = emptyBox('No channel capability rows were returned.');
      else chBox.innerHTML = '<div class="ps-list">' + keys.map(function (key) {
        var ch = status.channels[key] || {};
        return '<div class="ps-item ps-channel"><div class="ps-item-main"><b>' + esc(key) + '</b><small>' +
          (ch.provider ? 'Provider: ' + esc(ch.provider) : 'Provider not named') + (ch.reason ? ' · ' + esc(ch.reason) : '') +
          '</small></div>' + chip(ch.status, ch.status || 'unknown') + '</div>';
      }).join('') + '</div>';
    }

    var sendBox = R.$('#coSendsTable');
    if (!sendsData) sendBox.innerHTML = errorBox('Outreach sends API did not answer', errText(out[2].reason));
    else if (!sends || !sends.length) sendBox.innerHTML = emptyBox('No outreach send records stored for this workspace yet.');
    else sendBox.innerHTML = '<div class="res-table-wrap"><table class="res-table"><thead><tr><th>Time</th><th>Channel</th><th>Recipient</th><th>Status</th><th>Tries</th></tr></thead><tbody>' +
      sends.map(function (s) {
        return '<tr><td>' + esc(R.fmtDateTime(s.created_at) || '—') + '</td><td>' + esc(s.channel || '—') + '</td><td class="ps-recipient">' + esc(s.recipient || '—') + '</td><td>' + chip(s.status, s.status || 'unknown') + ((s.error_code || s.error) ? '<small class="ps-sub">' + esc(s.error_code || s.error) + '</small>' : '') + '</td><td>' + esc(text(s.attempts)) + '</td></tr>';
      }).join('') + '</tbody></table></div>';
  }

  /* ------------------------------------------------------- lead recycling */
  async function initLeadRecycling() {
    var out = await Promise.allSettled([
      R.api('/api/reports/summary?days=30'),
      R.api('/api/followups?view=due&limit=100')
    ]);
    var summary = out[0].status === 'fulfilled' ? out[0].value : null;
    var queueData = out[1].status === 'fulfilled' ? out[1].value : null;
    var queue = queueData && Array.isArray(queueData.followups) ? queueData.followups : null;
    var any = Boolean(summary || queueData);
    setSource(R.$('#lrSource'), any, any ? 'Live APIs connected' : 'APIs unavailable', !any);
    R.$('#lrPending').innerHTML = pendingBox('Lost and no-response recycling segment', 'No API returns leads whose status is lost, their last outcome or whether they are eligible for re-engagement. The lead list does not include a status field, so no recycling audience or win-back sequence is shown here. Nothing is mocked or stored on the device.');
    var t = summary && summary.totals ? summary.totals : null;
    R.$('#lrLeads').textContent = summary ? value(t && t.leads) : '—';
    R.$('#lrLeadsNote').textContent = summary ? 'new leads counted by summary · 30d' : 'summary API did not answer';
    var replies = t ? t.replies : null;
    R.$('#lrReplies').textContent = summary ? value(replies) : '—';
    R.$('#lrRepliesNote').textContent = summary ? (typeof replies === 'number' ? 'latest reply per lead in window' : 'reply tracking not enabled yet') : 'summary API did not answer';
    R.$('#lrDue').textContent = summary ? value(t && t.followups_due) : '—';
    R.$('#lrDueNote').textContent = summary ? 'open tasks due at or before now' : 'summary API did not answer';
    R.$('#lrCompleted').textContent = summary ? value(t && t.followups_completed) : '—';
    R.$('#lrCompletedNote').textContent = summary ? 'tasks completed · 30d' : 'summary API did not answer';
    var box = R.$('#lrQueue');
    if (!queueData) box.innerHTML = errorBox('Follow-ups API did not answer', errText(out[1].reason));
    else if (!queue || !queue.length) box.innerHTML = emptyBox('No follow-up tasks are due right now.');
    else box.innerHTML = '<div class="res-table-wrap"><table class="res-table"><thead><tr><th>Task</th><th>Lead</th><th>Due</th><th>Channel</th><th>Status</th></tr></thead><tbody>' +
      queue.map(function (task) {
        return '<tr><td><b>' + esc(task.title) + '</b>' + (task.note ? '<small class="ps-sub">' + esc(task.note) + '</small>' : '') + '</td><td><a class="ps-lead-link" href="/lead-detail.html?id=' + esc(task.lead_id) + '">Lead #' + esc(task.lead_id) + '</a></td><td>' + esc(R.fmtDateTime(task.due_at) || '—') + '</td><td>' + esc(task.channel) + '</td><td>' + chip(task.status, task.status) + '</td></tr>';
      }).join('') + '</tbody></table></div>';
  }

  /* -------------------------------------------------- site visit reminders */
  async function initSiteVisitReminders() {
    var out = await Promise.allSettled([
      R.api('/api/visits?limit=200'),
      R.api('/api/followups?limit=200'),
      R.api('/api/leads?limit=200'),
      R.api('/api/properties?limit=200'),
      R.api('/api/reports/digest')
    ]);
    var visits = out[0].status === 'fulfilled' && Array.isArray(out[0].value.visits) ? out[0].value.visits : null;
    var followups = out[1].status === 'fulfilled' && Array.isArray(out[1].value.followups) ? out[1].value.followups : null;
    var leads = out[2].status === 'fulfilled' && Array.isArray(out[2].value.leads) ? out[2].value.leads : [];
    var props = out[3].status === 'fulfilled' && Array.isArray(out[3].value.properties) ? out[3].value.properties : [];
    var digest = out[4].status === 'fulfilled' ? out[4].value : null;
    var visitsOk = out[0].status === 'fulfilled';
    var followupsOk = out[1].status === 'fulfilled';
    setSource(R.$('#svSource'), visitsOk, visitsOk ? ('Live · ' + visits.length + ' visits') : 'Visits API unavailable', !visitsOk);
    R.$('#svPending').innerHTML = pendingBox('Reminder delivery log and template status', 'No endpoint exposes whether the 24-hour WhatsApp reminder was actually sent, delivered, read or failed. This timeline only combines live visit rows with real follow-up task rows; computed windows are labelled as such.');

    function leadName(id) {
      for (var i = 0; i < leads.length; i++) if (String(leads[i].id) === String(id)) return leads[i].name;
      return 'Lead #' + id;
    }
    function propName(id) {
      for (var i = 0; i < props.length; i++) if (String(props[i].id) === String(id)) return props[i].title || ('Property #' + id);
      return 'Property #' + id;
    }
    var counts = { scheduled: 0, completed: 0, no_show: 0, cancelled: 0 };
    (visits || []).forEach(function (v) { var k = String(v.status || 'scheduled'); counts[k] = (counts[k] || 0) + 1; });
    R.$('#svScheduled').textContent = visits ? value(counts.scheduled) : '—';
    R.$('#svCompleted').textContent = visits ? value(counts.completed) : '—';
    R.$('#svNoShow').textContent = visits ? value(counts.no_show) : '—';
    R.$('#svCancelled').textContent = visits ? value(counts.cancelled) : '—';
    R.$('#svTasksDue').textContent = digest ? value(digest.followups_due) : '—';
    R.$('#svScheduledNote').textContent = visits ? 'latest 200 from /api/visits' : 'visits API did not answer';
    R.$('#svCompletedNote').textContent = visits ? 'status = completed' : 'visits API did not answer';
    R.$('#svNoShowNote').textContent = visits ? 'status = no_show' : 'visits API did not answer';
    R.$('#svCancelledNote').textContent = visits ? 'status = cancelled' : 'visits API did not answer';
    R.$('#svTasksDueNote').textContent = digest ? 'from /api/reports/digest' : 'digest API did not answer';

    var box = R.$('#svTimeline');
    if (!visitsOk || !visits) { box.innerHTML = errorBox('Visits API did not answer', errText(out[0].reason)); return; }
    if (!followupsOk) {
      box.innerHTML = '';
      // keep rendering from visits; append follow-up error below
    }
    var now = Date.now();
    var DAY = 24 * 60 * 60 * 1000;
    var active = visits.filter(function (v) { return String(v.status || 'scheduled') === 'scheduled' && new Date(v.slot_at).getTime() >= now - DAY; });
    var byId = {};
    var events = [];
    active.forEach(function (v) {
      byId[String(v.id)] = v;
      var slot = new Date(v.slot_at).getTime();
      if (isNaN(slot)) return;
      events.push({ at: slot - DAY, kind: 'window', visit: v });
      events.push({ at: slot, kind: 'visit', visit: v });
    });
    var taskCount = {};
    (followups || []).forEach(function (t) {
      if (t.visit_id === null || t.visit_id === undefined) return;
      taskCount[String(t.visit_id)] = (taskCount[String(t.visit_id)] || 0) + 1;
      var v = byId[String(t.visit_id)];
      if (!v) return;
      var at = new Date(t.due_at || '').getTime();
      if (isNaN(at)) return;
      events.push({ at: at, kind: 'task', visit: v, task: t });
    });
    events.sort(function (a, b) { return a.at - b.at; });
    if (!events.length) {
      box.innerHTML = emptyBox('No scheduled visits in the active reminder timeline. Scheduled visits will appear here as soon as /api/visits returns them.');
    } else {
      box.innerHTML = '<ol class="ps-timeline">' + events.map(function (ev) {
        var v = ev.visit;
        var when = R.fmtDateTime(new Date(ev.at).toISOString()) || '—';
        if (ev.kind === 'window') {
          return '<li class="ps-ev"><span class="ps-dot window"></span><div class="ps-ev-card"><div class="ps-ev-top"><span class="ps-ev-time">' + esc(when) + '</span><span class="res-chip muted">Reminder window</span></div><b>Reminder window opens — ' + esc(leadName(v.lead_id)) + '</b><p>24 hours before the site visit. Computed from the live slot, not a send record.</p></div></li>';
        }
        if (ev.kind === 'visit') {
          var linked = taskCount[String(v.id)] || 0;
          return '<li class="ps-ev"><span class="ps-dot visit"></span><div class="ps-ev-card"><div class="ps-ev-top"><span class="ps-ev-time">' + esc(when) + '</span>' + chip(v.status || 'scheduled', pretty(v.status || 'scheduled')) + '</div><b>Site visit — ' + esc(leadName(v.lead_id)) + '</b><p>' + esc(propName(v.property_id)) + ' · Visit #' + esc(v.id) + ' · ' + (linked === 0 ? 'No linked follow-up task' : linked + ' linked follow-up task' + (linked === 1 ? '' : 's')) + '</p></div></li>';
        }
        var t = ev.task;
        return '<li class="ps-ev"><span class="ps-dot task"></span><div class="ps-ev-card"><div class="ps-ev-top"><span class="ps-ev-time">' + esc(when) + '</span>' + chip(t.status, pretty(t.status)) + '</div><b>Reminder task — ' + esc(t.title) + '</b><p>' + esc(leadName(v.lead_id)) + ' · Channel ' + esc(t.channel) + ' · Visit #' + esc(v.id) + (t.note ? ' · ' + esc(t.note) : '') + '</p></div></li>';
      }).join('') + '</ol>';
    }
    if (!followupsOk) box.innerHTML += errorBox('Follow-ups API did not answer', errText(out[1].reason) + ' Linked reminder tasks are missing from this timeline.');
  }

  /* ----------------------------------------------------- sales dashboard */
  var sd = { days: 30, loading: false };
  async function loadSalesDashboard() {
    if (sd.loading) return;
    sd.loading = true;
    var out = await Promise.allSettled([
      R.api('/api/reports/summary?days=' + sd.days),
      R.api('/api/reports/digest'),
      R.api('/api/visits?limit=200'),
      R.api('/api/company/workforce?limit=200'),
      R.api('/api/leads?limit=200')
    ]);
    sd.loading = false;
    var summary = out[0].status === 'fulfilled' ? out[0].value : null;
    var digest = out[1].status === 'fulfilled' ? out[1].value : null;
    var visits = out[2].status === 'fulfilled' && Array.isArray(out[2].value.visits) ? out[2].value.visits : null;
    var workforce = out[3].status === 'fulfilled' ? out[3].value : null;
    var leads = out[4].status === 'fulfilled' && Array.isArray(out[4].value.leads) ? out[4].value.leads : [];
    var any = Boolean(summary || digest || visits || workforce);
    setSource(R.$('#sdSource'), any, any ? 'Live APIs connected' : 'APIs unavailable', !any);
    var t = summary && summary.totals ? summary.totals : null;
    R.$('#sdLeads').textContent = summary ? value(t && t.leads) : '—';
    R.$('#sdVisitsBooked').textContent = summary ? value(t && t.visits_booked) : '—';
    R.$('#sdCompleted').textContent = summary ? value(t && t.visits_completed) : '—';
    R.$('#sdNoShow').textContent = summary ? value(t && t.visits_no_show) : '—';
    R.$('#sdDue').textContent = summary ? value(t && t.followups_due) : '—';
    var rate = t && typeof t.visit_completion_rate === 'number' ? Math.round(t.visit_completion_rate * 100) + '%' : '—';
    R.$('#sdRate').textContent = summary ? rate : '—';
    R.$('#sdLeadsNote').textContent = summary ? 'new leads · last ' + sd.days + ' days' : 'summary API did not answer';
    R.$('#sdVisitsBookedNote').textContent = summary ? 'visits created in window' : 'summary API did not answer';
    R.$('#sdCompletedNote').textContent = summary ? 'counted by slot day' : 'summary API did not answer';
    R.$('#sdNoShowNote').textContent = summary ? 'counted by slot day' : 'summary API did not answer';
    R.$('#sdDueNote').textContent = summary ? 'current snapshot' : 'summary API did not answer';
    R.$('#sdRateNote').textContent = summary ? 'completed ÷ (completed + no-show)' : 'summary API did not answer';
    R.$('#sdPipeline').innerHTML = pendingBox('Lead pipeline stage counts', 'No endpoint returns how many leads sit in each stage, and the lead list does not include the status field. Counts for new, contacted, qualified, visit booked, negotiation, won and lost stay hidden rather than guessed.');
    R.$('#sdPerfPending').innerHTML = pendingBox('Per-agent performance scorecard', 'Calls made, leads handled, visits converted and average response time per agent are not exposed by any API. Workforce data gives live presence only, shown below as status, current task and last active.');

    function leadName(id) { for (var i = 0; i < leads.length; i++) if (String(leads[i].id) === String(id)) return leads[i].name; return 'Lead #' + id; }
    var vBox = R.$('#sdVisits');
    if (!visits) vBox.innerHTML = errorBox('Visits API did not answer', errText(out[2].reason));
    else {
      var c = { scheduled: 0, completed: 0, no_show: 0, cancelled: 0 };
      visits.forEach(function (v) { var k = String(v.status || 'scheduled'); c[k] = (c[k] || 0) + 1; });
      var upcoming = visits.filter(function (v) { return String(v.status || 'scheduled') === 'scheduled'; }).sort(function (a, b) { return new Date(a.slot_at).getTime() - new Date(b.slot_at).getTime(); }).slice(0, 8);
      var vh = '<div class="ps-signals" style="margin-bottom:12px">' +
        '<div class="ps-signal"><span>Scheduled</span><b>' + (c.scheduled || 0) + '</b></div>' +
        '<div class="ps-signal"><span>Completed</span><b>' + (c.completed || 0) + '</b></div>' +
        '<div class="ps-signal"><span>No-show</span><b>' + (c.no_show || 0) + '</b></div>' +
        '<div class="ps-signal"><span>Cancelled</span><b>' + (c.cancelled || 0) + '</b></div></div>';
      if (digest) vh += '<p class="ps-sub" style="margin-bottom:8px">Today: ' + esc(text(digest.visits_booked_today)) + ' booked · ' + esc(text(digest.visits_completed_today)) + ' completed · ' + esc(text(digest.visits_no_show_today)) + ' no-show · ' + esc(text(digest.followups_due)) + ' follow-ups due</p>';
      vh += '<div class="ps-item-main" style="margin:4px 0 6px"><b>Next scheduled visits</b></div>';
      if (!upcoming.length) vh += emptyBox('No scheduled visits in the latest visits response.');
      else vh += '<div class="ps-list">' + upcoming.map(function (v) {
        return '<div class="ps-item"><div class="ps-item-main"><b>' + esc(leadName(v.lead_id)) + ' · Property #' + esc(v.property_id) + '</b><span>' + esc(R.fmtDateTime(v.slot_at) || '—') + '</span></div>' + chip(v.status || 'scheduled', pretty(v.status || 'scheduled')) + '</div>';
      }).join('') + '</div>';
      vBox.innerHTML = vh;
    }

    var aBox = R.$('#sdAgents');
    if (!workforce) aBox.innerHTML = errorBox('Workforce API did not answer', errText(out[3].reason));
    else {
      var sum = workforce.summary || {};
      var emps = Array.isArray(workforce.employees) ? workforce.employees : [];
      var ah = '<div class="ps-signals" style="margin-bottom:12px">' +
        '<div class="ps-signal"><span>Team members</span><b>' + esc(value(sum.total)) + '</b><small>roster rows</small></div>' +
        '<div class="ps-signal"><span>Working</span><b>' + esc(value(sum.working)) + '</b><small>live status</small></div>' +
        '<div class="ps-signal"><span>Ready / idle</span><b>' + esc(value(sum.idle)) + '</b><small>live status</small></div>' +
        '<div class="ps-signal"><span>Online</span><b>' + esc(value(sum.online)) + '</b><small>live status</small></div></div>';
      if (!emps.length) ah += emptyBox('No agents are on this workspace roster yet.');
      else ah += '<div class="res-table-wrap"><table class="res-table"><thead><tr><th>Agent</th><th>Department</th><th>Live status</th><th>Current task</th><th>Last active</th></tr></thead><tbody>' +
        emps.map(function (e) {
          return '<tr><td><b>' + esc(e.name) + '</b>' + (e.role ? '<small class="ps-sub">' + esc(e.role) + '</small>' : '') + '</td><td>' + esc(pretty(e.department)) + '</td><td>' + chip(e.status, pretty(e.status)) + '</td><td>' + esc(e.current_task || '—') + '</td><td>' + esc(R.fmtDateTime(e.last_active) || '—') + '</td></tr>';
        }).join('') + '</tbody></table></div>';
      aBox.innerHTML = ah;
    }
    var errs = [];
    if (!summary) errs.push('Summary: ' + errText(out[0].reason));
    if (!digest) errs.push('Digest: ' + errText(out[1].reason));
    if (!visits) errs.push('Visits: ' + errText(out[2].reason));
    if (!workforce) errs.push('Workforce: ' + errText(out[3].reason));
    R.$('#sdErrors').innerHTML = errs.length ? errorBox('Some live APIs did not answer', errs.join(' · ')) : '';
  }

  async function initSalesDashboard() {
    var tabs = R.$$('[data-sd-days]');
    tabs.forEach(function (btn) {
      btn.addEventListener('click', function () {
        sd.days = Number(btn.getAttribute('data-sd-days')) === 7 ? 7 : 30;
        tabs.forEach(function (b) { b.classList.toggle('on', b === btn); });
        loadSalesDashboard();
      });
    });
    await loadSalesDashboard();
  }

  /* --------------------------------------------------------- speed to lead */
  var stl = { day: '' };
  async function loadSpeedDaily() {
    var day = stl.day;
    if (!day) return;
    var box = R.$('#stlMedian');
    try {
      var daily = await R.api('/api/reports/daily?day=' + encodeURIComponent(day));
      var m = daily && typeof daily.median_first_reply_seconds === 'number' ? (Math.round(daily.median_first_reply_seconds * 10) / 10 + 's') : '—';
      box.textContent = m;
      R.$('#stlMedianNote').textContent = m === '—' ? 'not tracked for ' + day : 'selected day · /api/reports/daily';
    } catch (e) {
      box.textContent = '—';
      R.$('#stlMedianNote').textContent = 'daily report API did not answer';
    }
  }
  async function initSpeedToLead() {
    var input = R.$('#stlDay');
    if (input) {
      if (!input.value) input.value = R.dateISO(new Date());
      stl.day = input.value;
      input.addEventListener('change', function () { stl.day = input.value; loadSpeedDaily(); });
    }
    R.$('#stlPending').innerHTML = pendingBox('Per-enquiry call status, seconds to call and call language', 'No read API returns call attempts per lead. The voice endpoints only accept worker records, and the lead list carries no call fields. Call status, seconds-to-call and language columns stay Backend pending until that contract exists; no call outcome is mocked.');
    var out = await Promise.allSettled([
      loadSpeedDaily(),
      R.api('/api/reports/summary?days=7'),
      R.api('/api/leads?limit=200')
    ]);
    var summary = out[1].status === 'fulfilled' ? out[1].value : null;
    var leadsData = out[2].status === 'fulfilled' ? out[2].value : null;
    var leads = leadsData && Array.isArray(leadsData.leads) ? leadsData.leads : null;
    var any = Boolean(summary || leadsData);
    setSource(R.$('#stlSource'), any, any ? 'Live metrics + pending call log' : 'APIs unavailable', !any);
    var replies = summary && summary.totals ? summary.totals.replies : null;
    R.$('#stlReplies').textContent = summary ? value(replies) : '—';
    R.$('#stlRepliesNote').textContent = summary ? (typeof replies === 'number' ? 'latest reply per lead in window' : 'reply tracking not enabled yet') : 'summary API did not answer';
    R.$('#stlLeads').textContent = leads ? String(leads.length) : '—';
    R.$('#stlLeadsNote').textContent = leads ? 'latest ' + leads.length + ' rows from /api/leads' : 'leads API did not answer';
    var box = R.$('#stlTable');
    if (!leadsData) box.innerHTML = errorBox('Leads API did not answer', errText(out[2].reason));
    else if (!leads || !leads.length) box.innerHTML = emptyBox('No enquiries yet. New leads will appear here as soon as they land.');
    else box.innerHTML = '<div class="res-table-wrap"><table class="res-table"><thead><tr><th>Enquiry</th><th>Source</th><th>Received</th><th>Call status</th><th>Seconds to call</th><th>Language</th></tr></thead><tbody>' +
      leads.map(function (l) {
        return '<tr><td><a class="ps-lead-link" href="/lead-detail.html?id=' + esc(l.id) + '"><b>' + esc(l.name) + '</b></a></td><td>' + chip('pending', l.source) + '</td><td>' + esc(R.fmtDateTime(l.created_at) || '—') + '</td><td><span class="res-chip gold">Backend pending</span></td><td>—</td><td>—</td></tr>';
      }).join('') + '</tbody></table></div>';
  }

  var page = document.body ? document.body.getAttribute('data-ps-page') : '';
  function boot() {
    if (page === 'hub') return initHub();
    if (page === 'lead-detail') return initLeadDetail();
    if (page === 'cold-outreach') return initColdOutreach();
    if (page === 'lead-recycling') return initLeadRecycling();
    if (page === 'site-visit-reminders') return initSiteVisitReminders();
    if (page === 'sales-dashboard') return initSalesDashboard();
    if (page === 'speed-to-lead') return initSpeedToLead();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
