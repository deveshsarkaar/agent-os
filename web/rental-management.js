/* Rental & property management — tenant verification, rent reminders, maintenance board */
(function () {
  'use strict';
  var R = window.RES;
  if (!R) return;

  var TENANTS = [
    { id: 't1', name: 'Rohan & Ananya Mehta', property: 'Ghar Vatika · B-402', rent: 42000, score: 92, docs: 'Aadhaar, PAN, payslips, agreement', status: 'verified', ref: 'VER-2041', color: ['#ffc37a', '#ff7a1f'] },
    { id: 't2', name: 'Priya Sharma', property: 'Rental Pool · Sector 57', rent: 28500, score: 68, docs: 'Aadhaar done · payslips pending', status: 'pending', ref: 'VER-2042', color: ['#9af1c2', '#1fa865'] },
    { id: 't3', name: 'Arjun Nair', property: 'Vatika Heights · A-1203', rent: 46500, score: 88, docs: 'ID, employment, previous landlord reference', status: 'verified', ref: 'VER-2043', color: ['#8fd0ff', '#2f80ff'] },
    { id: 't4', name: 'Farah Ansari', property: 'Riverfront Residences · C-708', rent: 58000, score: 41, docs: 'Employer letter and bank statement missing', status: 'risk', ref: 'VER-2044', color: ['#ffc0d9', '#d64f89'] },
    { id: 't5', name: 'Karan Bedi', property: 'Rental Pool · Sector 57', rent: 31000, score: 74, docs: 'Reference check in progress', status: 'pending', ref: 'VER-2045', color: ['#cfc7ff', '#6d55e8'] },
    { id: 't6', name: 'Sneha & Nikhil Rao', property: 'Ghar Vatika · C-201', rent: 52000, score: 95, docs: 'All documents verified', status: 'verified', ref: 'VER-2046', color: ['#8fe6ff', '#1d9abf'] }
  ];
  var RENTS = [
    { id: 'r1', tenantId: 't1', amount: 42000, dueDays: 0 },
    { id: 'r2', tenantId: 't4', amount: 58000, dueDays: -3 },
    { id: 'r3', tenantId: 't2', amount: 28500, dueDays: 2 },
    { id: 'r4', tenantId: 't3', amount: 46500, dueDays: 5 },
    { id: 'r5', tenantId: 't6', amount: 52000, dueDays: -8, initial: 'paid' },
    { id: 'r6', tenantId: 't5', amount: 31000, dueDays: 4 }
  ];
  var INITIAL_TICKETS = [
    { id: 'mt1', title: 'Bathroom tap leaking', property: 'Ghar Vatika · B-402', category: 'Plumbing', priority: 'high', status: 'open', age: 'Today' },
    { id: 'mt2', title: 'Smart lock battery replacement', property: 'Vatika Heights · A-1203', category: 'Electrical', priority: 'normal', status: 'open', age: 'Today' },
    { id: 'mt3', title: 'AC not cooling — master bedroom', property: 'Riverfront Residences · C-708', category: 'HVAC', priority: 'urgent', status: 'progress', age: '1 day ago' },
    { id: 'mt4', title: 'Society parking sticker pending', property: 'Rental Pool · Sector 57', category: 'Admin', priority: 'low', status: 'open', age: '2 days ago' },
    { id: 'mt5', title: 'Kitchen chimney deep service', property: 'Ghar Vatika · C-201', category: 'Appliance', priority: 'normal', status: 'done', age: '3 days ago' },
    { id: 'mt6', title: 'Water seepage near balcony', property: 'Vatika Heights · B-801', category: 'Civil', priority: 'high', status: 'progress', age: '5 days ago' }
  ];
  var state = {
    tenantStates: R.store.get('rentalTenantState', {}),
    rentStates: R.store.get('rentalRentState', {}),
    tickets: R.store.get('rentalTickets', INITIAL_TICKETS)
  };

  function tenantById(id) { return TENANTS.filter(function (t) { return t.id === id; })[0]; }
  function initials(name) { return String(name).split(/[\s&]+/).filter(Boolean).slice(0, 2).map(function (x) { return x[0]; }).join('').toUpperCase(); }
  function tenantStatus(t) { return state.tenantStates[t.id] || t.status; }
  function tenantClass(status) { return status === 'verified' ? '' : (status === 'pending' ? ' pending' : ' risk'); }
  function tenantChip(status) { return status === 'verified' ? '<span class="res-chip green">Verified</span>' : (status === 'pending' ? '<span class="res-chip orange">Pending</span>' : '<span class="res-chip red">Risk flag</span>'); }

  function renderTenants() {
    var pending = 0;
    R.$('#tenantList').innerHTML = TENANTS.map(function (t) {
      var status = tenantStatus(t);
      if (status !== 'verified') pending++;
      var score = status === 'verified' ? Math.max(t.score, 86) : t.score;
      var action = status === 'verified'
        ? '<button class="res-btn res-btn-dark res-btn-sm" type="button" data-view-tenant="' + t.id + '">View file</button>'
        : '<button class="res-btn res-btn-primary res-btn-sm" type="button" data-verify-tenant="' + t.id + '">Verify now</button>';
      return '<div class="res-tenant' + tenantClass(status) + '"><span class="res-av" style="--a:' + t.color[0] + ';--b:' + t.color[1] + '">' + R.esc(initials(t.name)) + '</span><div class="res-tenant-info"><b>' + R.esc(t.name) + '</b><span>' + R.esc(t.property) + ' · ' + R.esc(t.docs) + '</span><div class="res-mini-progress"><i style="width:' + Math.min(100, score) + '%"></i></div></div>' + tenantChip(status) + '<div class="res-tenant-actions">' + action + '</div></div>';
    }).join('');
    R.$('#kpiPending').textContent = String(pending);
    R.$('#verifyChip').textContent = TENANTS.length + ' tenants · ' + (TENANTS.length - pending) + ' verified';
    R.$$('#tenantList [data-verify-tenant]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var id = btn.getAttribute('data-verify-tenant');
        state.tenantStates[id] = 'verified';
        R.store.set('rentalTenantState', state.tenantStates);
        renderTenants(); renderRents();
        R.toast(tenantById(id).name + ' marked verified');
      });
    });
    R.$$('#tenantList [data-view-tenant]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var t = tenantById(btn.getAttribute('data-view-tenant'));
        R.toast(t.name + ' · file ' + t.ref + ' · ' + t.docs);
      });
    });
  }

  function rentStatus(r) { return state.rentStates[r.id] || r.initial || 'due'; }
  function dueText(r) {
    if (r.dueDays < 0) return { text: 'Overdue by ' + Math.abs(r.dueDays) + ' day' + (Math.abs(r.dueDays) === 1 ? '' : 's'), cls: 'red', label: 'Overdue' };
    if (r.dueDays === 0) return { text: 'Due today', cls: 'orange', label: 'Due today' };
    var d = R.addDays(R.dayStart(new Date()), r.dueDays);
    return { text: 'Due ' + R.fmtDate(R.dateISO(d)), cls: r.dueDays <= 2 ? 'orange' : 'muted', label: 'Due in ' + r.dueDays + 'd' };
  }

  function renderRents() {
    var paid = 0;
    R.$('#rentList').innerHTML = RENTS.map(function (r) {
      var t = tenantById(r.tenantId);
      var status = rentStatus(r);
      if (status === 'paid') paid++;
      var d = dueText(r);
      var chip = status === 'paid' ? '<span class="res-chip green">Paid</span>' : (status === 'reminded' ? '<span class="res-chip blue">Reminded</span>' : '<span class="res-chip ' + d.cls + '">' + d.label + '</span>');
      var action = status === 'paid'
        ? '<button class="res-btn res-btn-dark res-btn-sm" type="button" data-receipt="' + r.id + '">Receipt</button>'
        : '<button class="res-btn res-btn-ghost res-btn-sm" type="button" data-remind-rent="' + r.id + '">' + (status === 'reminded' ? 'Remind again' : 'Send reminder') + '</button>';
      return '<div class="res-rent-row"><span class="res-rent-ico">₹</span><div class="res-rent-info"><b>' + R.esc(t.name) + '</b><span>' + R.esc(t.property) + ' · ' + d.text + '</span><div style="margin-top:6px">' + chip + '</div></div><div class="res-rent-amt">' + R.fmtINR(r.amount) + '<small>/ month</small></div>' + action + '</div>';
    }).join('');
    var pct = Math.round((paid / RENTS.length) * 100);
    R.$('#kpiRent').textContent = pct + '%';
    R.$('#rentChip').textContent = paid + ' of ' + RENTS.length + ' paid';
    R.$$('#rentList [data-remind-rent]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var id = btn.getAttribute('data-remind-rent');
        state.rentStates[id] = 'reminded';
        R.store.set('rentalRentState', state.rentStates);
        renderRents();
        var r = RENTS.filter(function (x) { return x.id === id; })[0];
        R.toast('Rent reminder queued for ' + tenantById(r.tenantId).name);
      });
    });
    R.$$('#rentList [data-receipt]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var r = RENTS.filter(function (x) { return x.id === btn.getAttribute('data-receipt'); })[0];
        R.toast('Receipt ready · ' + R.fmtINR(r.amount) + ' · ' + tenantById(r.tenantId).name);
      });
    });
  }

  function priorityChip(priority) {
    var cls = priority === 'urgent' ? 'red' : (priority === 'high' ? 'orange' : (priority === 'low' ? 'muted' : 'gold'));
    return '<span class="res-chip ' + cls + '">' + R.esc(priority) + '</span>';
  }

  function ticketCard(t, nextLabel) {
    return '<div class="res-ticket"><div class="res-ticket-top">' + priorityChip(t.priority) + '<small style="color:#829bbd;font-size:9.5px">' + R.esc(t.age || 'New') + '</small></div><b>' + R.esc(t.title) + '</b><p>' + R.esc(t.property) + ' · ' + R.esc(t.category) + '</p><div class="res-ticket-foot"><small>' + R.esc(t.id) + '</small>' + (nextLabel ? '<button class="res-btn res-btn-dark res-btn-sm" type="button" data-move="' + t.id + '">' + nextLabel + '</button>' : '') + '</div></div>';
  }

  function renderTickets() {
    var open = state.tickets.filter(function (t) { return t.status === 'open'; });
    var progress = state.tickets.filter(function (t) { return t.status === 'progress'; });
    var done = state.tickets.filter(function (t) { return t.status === 'done'; });
    R.$('#countOpen').textContent = String(open.length);
    R.$('#countProgress').textContent = String(progress.length);
    R.$('#countDone').textContent = String(done.length);
    R.$('#boardOpen').innerHTML = open.length ? open.map(function (t) { return ticketCard(t, 'Start work'); }).join('') : '<div style="color:#7189ac;font-size:11.5px">Nothing reported.</div>';
    R.$('#boardProgress').innerHTML = progress.length ? progress.map(function (t) { return ticketCard(t, 'Mark resolved'); }).join('') : '<div style="color:#7189ac;font-size:11.5px">No active repairs.</div>';
    R.$('#boardDone').innerHTML = done.length ? done.map(function (t) { return ticketCard(t, 'Reopen'); }).join('') : '<div style="color:#7189ac;font-size:11.5px">Nothing resolved yet.</div>';
    R.$('#kpiTickets').textContent = String(open.length + progress.length);
    R.$('#ticketChip').textContent = state.tickets.length + ' tickets · ' + (open.length + progress.length) + ' open';
    R.$$('#boardOpen [data-move], #boardProgress [data-move], #boardDone [data-move]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var id = btn.getAttribute('data-move');
        var t = state.tickets.filter(function (x) { return x.id === id; })[0];
        if (!t) return;
        t.status = t.status === 'open' ? 'progress' : (t.status === 'progress' ? 'done' : 'progress');
        R.store.set('rentalTickets', state.tickets);
        renderTickets();
        R.toast(t.title + ' → ' + (t.status === 'progress' ? 'In progress' : (t.status === 'done' ? 'Resolved' : 'Reopened')));
      });
    });
  }

  R.$('#ticketForm').addEventListener('submit', function (e) {
    e.preventDefault();
    var title = R.$('#ticketTitle').value.trim();
    if (title.length < 3) { R.toast('Add a short issue description'); return; }
    var ticket = {
      id: 'MT-' + String(Date.now()).slice(-5),
      title: title,
      property: R.$('#ticketProperty').value,
      category: 'General',
      priority: R.$('#ticketPriority').value,
      status: 'open',
      age: 'Just now'
    };
    state.tickets.unshift(ticket);
    R.store.set('rentalTickets', state.tickets);
    R.$('#ticketTitle').value = '';
    renderTickets();
    R.toast('Ticket ' + ticket.id + ' added');
  });

  R.$('#kpiOccupancy').textContent = '86%';
  renderTenants(); renderRents(); renderTickets();
})();
