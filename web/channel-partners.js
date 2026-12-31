/* Channel partner desk — broker roster, lead distribution, commission reminders */
(function () {
  'use strict';
  var R = window.RES;
  if (!R) return;

  var BROKERS = [
    { id: 'b1', name: 'Kavita Malhotra', firm: 'Prime Realty Advisors', city: 'Gurugram', tier: 'Gold', rera: 'HRERA-AG-1182', verified: true, rating: 4.9, deals: 28, conversion: 24, baseLeads: 7, payout: 245000, a: '#ffc37a', b: '#ff7a1f' },
    { id: 'b2', name: 'Rohit Bansal', firm: 'Bansal Estates', city: 'Noida', tier: 'Gold', rera: 'UP-RERA-6641', verified: true, rating: 4.8, deals: 22, conversion: 21, baseLeads: 5, payout: 180000, a: '#8fd0ff', b: '#2f80ff' },
    { id: 'b3', name: 'Sneha Iyer', firm: 'Urban Nest Partners', city: 'Bengaluru', tier: 'Silver', rera: 'K-RERA-2209', verified: false, rating: 4.7, deals: 16, conversion: 18, baseLeads: 4, payout: 96000, a: '#9af1c2', b: '#1fa865' },
    { id: 'b4', name: 'Imran Qureshi', firm: 'Crescent Homes', city: 'Mumbai', tier: 'Gold', rera: 'MahaRERA-A-3912', verified: true, rating: 4.9, deals: 31, conversion: 26, baseLeads: 8, payout: 310000, a: '#cfc7ff', b: '#6d55e8' },
    { id: 'b5', name: 'Priya Nair', firm: 'Nair & Co. Realty', city: 'Pune', tier: 'Silver', rera: 'MahaRERA-A-5177', verified: true, rating: 4.6, deals: 13, conversion: 17, baseLeads: 3, payout: 72000, a: '#ffd3a4', b: '#e08b2d' },
    { id: 'b6', name: 'Harpreet Singh', firm: 'Singh Property Hub', city: 'Chandigarh', tier: 'Silver', rera: 'PB-RERA-1188', verified: true, rating: 4.8, deals: 19, conversion: 20, baseLeads: 4, payout: 125000, a: '#8fe6ff', b: '#1d9abf' },
    { id: 'b7', name: 'Meenakshi Rao', firm: 'Rao Homes', city: 'Hyderabad', tier: 'Gold', rera: 'TS-RERA-2044', verified: true, rating: 4.7, deals: 24, conversion: 22, baseLeads: 6, payout: 205000, a: '#ffc0d9', b: '#d64f89' },
    { id: 'b8', name: 'Aditya Verma', firm: 'Verma Realtors', city: 'Lucknow', tier: 'Silver', rera: 'UP-RERA-7158', verified: false, rating: 4.5, deals: 11, conversion: 15, baseLeads: 2, payout: 58000, a: '#cfe0ff', b: '#4e6fd8' }
  ];
  var FALLBACK_LEADS = [
    { id: 'l1', name: 'Aarav Khanna', phone: '98•••••210', requirement: '3 BHK in Ghar Vatika', budget: 19000000, source: 'Website', age: '12 min ago' },
    { id: 'l2', name: 'Nisha Gill', phone: '99•••••447', requirement: '4 BHK sky apartment, Gurugram', budget: 30000000, source: 'WhatsApp', age: '35 min ago' },
    { id: 'l3', name: 'Vikram Sethi', phone: '98•••••803', requirement: '2 BHK rental, Sector 57', budget: 45000, source: 'Portal', age: '1 hr ago' },
    { id: 'l4', name: 'Farah Khan', phone: '97•••••115', requirement: '3 BHK near Sohna Road', budget: 20500000, source: 'Referral', age: '2 hrs ago' },
    { id: 'l5', name: 'Rahul Deswal', phone: '89•••••660', requirement: 'Builder floor, ready to move', budget: 13500000, source: 'Walk-in', age: '3 hrs ago' }
  ];
  var COMMISSIONS = [
    { id: 'c1', brokerId: 'b1', project: 'Ghar Vatika', deal: '3 BHK + Study · A-302', amount: 185000, dueDays: -2 },
    { id: 'c2', brokerId: 'b4', project: 'Riverfront Residences', deal: '4 BHK Duplex · C-501', amount: 320000, dueDays: 3 },
    { id: 'c3', brokerId: 'b2', project: 'Vatika Heights', deal: '3 BHK + 2T · B-204', amount: 142000, dueDays: 6 },
    { id: 'c4', brokerId: 'b7', project: 'Ghar Vatika', deal: '4 BHK Sky · C-402', amount: 260000, dueDays: 9 },
    { id: 'c5', brokerId: 'b6', project: 'Vatika Heights', deal: '2 BHK Compact · A-103', amount: 96000, dueDays: 12 },
    { id: 'c6', brokerId: 'b3', project: 'Riverfront Residences', deal: '3 BHK River View · B-301', amount: 118000, dueDays: 18 }
  ];
  var state = {
    tier: 'all', query: '',
    assignments: R.store.get('partnerAssignments', {}),
    commissionStatus: R.store.get('partnerCommissionStatus', {}),
    leads: FALLBACK_LEADS.slice()
  };

  function initials(name) { return String(name).split(/\s+/).slice(0, 2).map(function (x) { return x[0]; }).join('').toUpperCase(); }
  function brokerById(id) { return BROKERS.filter(function (b) { return b.id === id; })[0]; }
  function avatar(b) { return '<span class="res-av" style="--a:' + b.a + ';--b:' + b.b + '">' + R.esc(initials(b.name)) + '</span>'; }
  function assignedCount(b) {
    return b.baseLeads + Object.keys(state.assignments).filter(function (k) { return state.assignments[k] === b.id; }).length;
  }

  function renderBrokers() {
    var q = state.query.trim().toLowerCase();
    var list = BROKERS.filter(function (b) {
      var tierOk = state.tier === 'all' || b.tier === state.tier || (state.tier === 'RERA' && b.verified);
      var qOk = !q || [b.name, b.firm, b.city, b.rera].join(' ').toLowerCase().indexOf(q) >= 0;
      return tierOk && qOk;
    });
    R.$('#brokerCount').textContent = list.length + ' of ' + BROKERS.length + ' brokers';
    var grid = R.$('#brokerGrid');
    if (!list.length) { grid.innerHTML = '<div class="res-listing-skel" style="grid-column:1/-1">No brokers match that filter.</div>'; return; }
    grid.innerHTML = list.map(function (b) {
      return '<article class="res-broker"><div class="res-broker-head">' + avatar(b) + '<div><b>' + R.esc(b.name) + '</b><span>' + R.esc(b.firm) + ' · ' + R.esc(b.city) + '</span></div><span class="res-stars">★ ' + b.rating.toFixed(1) + '</span></div>' +
        '<div class="res-broker-stats"><div><span>Leads this month</span><b>' + assignedCount(b) + '</b></div><div><span>Closed deals</span><b>' + b.deals + '</b></div><div><span>Conversion</span><b>' + b.conversion + '%</b></div></div>' +
        '<div class="res-broker-foot"><span>' + (b.verified ? '<span class="res-chip green">RERA ✓</span> ' : '') + '<span class="res-chip ' + (b.tier === 'Gold' ? 'gold' : 'muted') + '">' + R.esc(b.tier) + '</span></span><span>' + R.esc(b.rera) + '</span></div></article>';
    }).join('');
  }

  function renderLeads() {
    var list = state.leads;
    var open = list.filter(function (l) { return !state.assignments[l.id]; }).length;
    R.$('#kpiLeads').textContent = String(open);
    if (!list.length) {
      R.$('#leadList').innerHTML = '<div class="res-listing-skel">No leads right now.</div>';
      return;
    }
    R.$('#leadList').innerHTML = list.map(function (l) {
      var assigned = state.assignments[l.id] || '';
      var options = '<option value="">Unassigned</option>' + BROKERS.map(function (b) {
        return '<option value="' + b.id + '"' + (assigned === b.id ? ' selected' : '') + '>' + R.esc(b.name) + '</option>';
      }).join('');
      var budget = l.budget ? R.shortINR(l.budget) : 'Budget n/a';
      return '<div class="res-lead"><span class="res-lead-mark">' + R.esc(initials(l.name)) + '</span><div><b>' + R.esc(l.name) + '</b><span>' + R.esc(l.requirement) + ' · ' + R.esc(budget) + '</span></div><div><span style="font-size:10.5px;color:#8ca5c4">' + R.esc(l.source || 'Lead') + '</span><b style="font-size:11.5px;color:#d9e8fb">' + R.esc(l.age || l.phone || '') + '</b></div><select class="res-select" data-lead="' + R.esc(l.id) + '" aria-label="Assign lead to broker">' + options + '</select></div>';
    }).join('');
    R.$$('#leadList select').forEach(function (sel) {
      sel.addEventListener('change', function () {
        var id = sel.getAttribute('data-lead');
        var val = sel.value;
        if (val) state.assignments[id] = val; else delete state.assignments[id];
        R.store.set('partnerAssignments', state.assignments);
        renderBrokers(); renderLeads();
        if (val) R.toast('Lead assigned to ' + brokerById(val).name); else R.toast('Lead moved back to unassigned');
      });
    });
  }

  function dueInfo(rec) {
    var due = R.addDays(R.dayStart(new Date()), rec.dueDays);
    if (rec.dueDays < 0) return { text: 'Overdue by ' + Math.abs(rec.dueDays) + ' day' + (Math.abs(rec.dueDays) === 1 ? '' : 's'), cls: 'red', label: 'Overdue' };
    if (rec.dueDays === 0) return { text: 'Due today', cls: 'orange', label: 'Due today' };
    return { text: 'Due ' + R.fmtDate(R.dateISO(due)), cls: rec.dueDays <= 5 ? 'orange' : 'muted', label: 'Due in ' + rec.dueDays + 'd' };
  }

  function renderCommissions() {
    var totalDue = 0, remindCount = 0;
    R.$('#commissionList').innerHTML = COMMISSIONS.map(function (c) {
      var b = brokerById(c.brokerId);
      var status = state.commissionStatus[c.id] || 'due';
      if (status !== 'paid') totalDue += c.amount;
      if (status === 'due') remindCount++;
      var d = dueInfo(c);
      var chip = status === 'paid' ? '<span class="res-chip green">Paid</span>' : (status === 'reminded' ? '<span class="res-chip blue">Reminded</span>' : '<span class="res-chip ' + d.cls + '">' + R.esc(d.label) + '</span>');
      var action = status === 'paid' ? '' : '<button class="res-btn res-btn-ghost res-btn-sm" type="button" data-remind="' + c.id + '">' + (status === 'reminded' ? 'Remind again' : 'Send reminder') + '</button>';
      return '<div class="res-commission">' + avatar(b) + '<div class="res-commission-info"><b>' + R.esc(b.name) + ' · ' + R.esc(c.project) + '</b><span>' + R.esc(c.deal) + ' · ' + d.text + '</span><div style="margin-top:6px">' + chip + '</div></div><div class="res-commission-amt">' + R.shortINR(c.amount) + '<small>' + R.fmtINR(c.amount) + '</small></div>' + action + '</div>';
    }).join('');
    R.$('#kpiCommission').textContent = R.shortINR(totalDue);
    R.$('#commissionChip').textContent = remindCount + ' to remind';
    R.$$('#commissionList [data-remind]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var id = btn.getAttribute('data-remind');
        state.commissionStatus[id] = 'reminded';
        R.store.set('partnerCommissionStatus', state.commissionStatus);
        renderCommissions();
        R.toast('Commission reminder queued for ' + brokerById(COMMISSIONS.filter(function (c) { return c.id === id; })[0].brokerId).name);
      });
    });
  }

  R.$$('#brokerTabs .res-tab').forEach(function (tab) {
    tab.addEventListener('click', function () {
      R.$$('#brokerTabs .res-tab').forEach(function (t) { t.classList.remove('on'); });
      tab.classList.add('on');
      state.tier = tab.getAttribute('data-tier');
      renderBrokers();
    });
  });
  R.$('#brokerSearch').addEventListener('input', function (e) { state.query = e.target.value; renderBrokers(); });
  R.$('#autoAssignBtn').addEventListener('click', function () {
    var open = state.leads.filter(function (l) { return !state.assignments[l.id]; });
    if (!open.length) { R.toast('Every open lead is already assigned'); return; }
    var order = ['b1', 'b4', 'b2', 'b7', 'b6', 'b3', 'b5', 'b8'];
    open.forEach(function (l, i) {
      var existingCounts = {};
      BROKERS.forEach(function (b) { existingCounts[b.id] = assignedCount(b); });
      order.sort(function (a, b) { return existingCounts[a] - existingCounts[b]; });
      state.assignments[l.id] = order[0];
      existingCounts[order[0]] = existingCounts[order[0]] + 1;
    });
    R.store.set('partnerAssignments', state.assignments);
    renderBrokers(); renderLeads();
    R.toast(open.length + ' lead' + (open.length === 1 ? '' : 's') + ' auto-assigned');
  });

  R.$('#kpiBrokers').textContent = String(BROKERS.length);
  var top = BROKERS.slice().sort(function (a, b) { return b.conversion - a.conversion; })[0];
  R.$('#kpiConversion').textContent = top.conversion + '%';

  renderBrokers(); renderLeads(); renderCommissions();

  // Try the existing Muse leads API; keep sample rows if it is empty or unavailable.
  R.api('/api/leads?limit=10').then(function (data) {
    var rows = data && Array.isArray(data.leads) ? data.leads : [];
    if (rows.length) {
      state.leads = rows.map(function (l) {
        return {
          id: 'live-' + l.id,
          name: l.name || 'Unnamed lead',
          phone: l.phone || '',
          requirement: l.message || ('Enquiry via ' + (l.source || 'Muse')),
          budget: l.budget || null,
          source: l.source || 'Muse lead',
          age: R.fmtDate(l.created_at)
        };
      });
      renderLeads();
      R.setSource(R.$('#leadSource'), true, 'Live Muse API · ' + rows.length + ' lead' + (rows.length === 1 ? '' : 's'));
    } else {
      R.setSource(R.$('#leadSource'), false, 'Muse API live · sample leads shown');
    }
  }).catch(function () {
    R.setSource(R.$('#leadSource'), false, 'Sample leads · Muse API unavailable');
  });
})();
