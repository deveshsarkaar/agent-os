/* Channel partner desk — real leads only; broker, routing and commission APIs are backend pending. No device-local state, no demo rows. */
(function () {
  'use strict';
  var R = window.RES;
  if (!R) return;
  var state = { leads: [], leadsOk: false, query: '', tier: 'all', loading: true };

  function initials(name) {
    return String(name || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(function (x) { return x.charAt(0); }).join('').toUpperCase() || '?';
  }
  function renderBrokers() {
    var grid = R.$('#brokerGrid');
    if (!grid) return;
    grid.innerHTML = R.pending('Broker roster API pending', 'No broker records, tiers, RERA numbers or conversion stats exist in the backend yet. This page will not invent them.');
    R.$('#brokerCount').textContent = 'Backend pending';
    R.$('#kpiBrokers').textContent = '—';
    R.$('#kpiConversion').textContent = '—';
    R.$('#commissionList').innerHTML = R.pending('Commission ledger API pending', 'Commission amounts, due dates and reminders need a backend ledger. Nothing is calculated from sample deals.');
    R.$('#commissionChip').textContent = 'Backend pending';
    R.$('#kpiCommission').textContent = '—';
  }
  function renderLeads() {
    var box = R.$('#leadList');
    var chip = R.$('#leadSource');
    if (!state.leadsOk) {
      R.setSource(chip, false, 'Leads API unavailable');
      box.innerHTML = R.errorBox('Leads API did not answer', 'GET /api/leads failed. Sign in with a tenant token or check the backend.');
      R.$('#kpiLeads').textContent = '—';
      R.$('#kpiLeadsNote').textContent = 'API unavailable';
      return;
    }
    var list = state.leads.filter(function (l) {
      if (!state.query) return true;
      var q = state.query.trim().toLowerCase();
      return [l.name, l.phone, l.source, l.message].join(' ').toLowerCase().indexOf(q) >= 0;
    });
    R.$('#kpiLeads').textContent = String(state.leads.length);
    R.$('#kpiLeadsNote').textContent = 'Live /api/leads';
    R.setSource(chip, true, 'Live API · ' + state.leads.length + ' lead' + (state.leads.length === 1 ? '' : 's'));
    if (!list.length) {
      box.innerHTML = '<div class="res-listing-skel">' + (state.leads.length ? 'No lead matches that search.' : 'No leads in the backend yet.') + '</div>';
      return;
    }
    box.innerHTML = list.map(function (l) {
      var budget = l.budget ? R.shortINR(l.budget) : 'Budget n/a';
      var created = l.created_at ? R.fmtDate(l.created_at) : 'Date n/a';
      return '<div class="res-lead"><span class="res-lead-mark">' + R.esc(initials(l.name)) + '</span><div><b>' + R.esc(l.name || ('Lead #' + l.id)) + '</b><span>' + R.esc(l.message || l.source || 'CRM lead') + ' · ' + R.esc(budget) + '</span></div><div><span style="font-size:10.5px;color:#8ca5c4">' + R.esc(l.source || 'Lead') + '</span><b style="font-size:11.5px;color:#d9e8fb">' + R.esc(created) + '</b></div><span class="res-chip muted">Routing pending</span></div>';
    }).join('');
  }
  function load() {
    renderBrokers();
    R.api('/api/leads?limit=100').then(function (data) {
      state.leads = data && Array.isArray(data.leads) ? data.leads : [];
      state.leadsOk = true;
      renderLeads();
    }).catch(function () {
      state.leads = []; state.leadsOk = false; state.loading = false;
      renderLeads();
    });
  }
  R.$$('#brokerTabs .res-tab').forEach(function (tab) {
    tab.addEventListener('click', function () {
      R.$$('#brokerTabs .res-tab').forEach(function (t) { t.classList.remove('on'); });
      tab.classList.add('on');
      state.tier = tab.getAttribute('data-tier') || 'all';
      renderBrokers();
    });
  });
  var search = R.$('#brokerSearch');
  if (search) search.addEventListener('input', function (e) { state.query = e.target.value; renderLeads(); });
  var auto = R.$('#autoAssignBtn');
  if (auto) auto.addEventListener('click', function () { R.toast('Auto-assign backend pending'); });
  load();
})();
