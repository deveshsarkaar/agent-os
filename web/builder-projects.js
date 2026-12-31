/* Builder / developer desk — live backend reads only, honest backend-pending panels. No device-local state, no demo data. */
(function () {
  'use strict';
  var R = window.RES;
  if (!R) return;
  var state = { properties: [], leads: [], visits: [], selectedId: null, propertiesOk: false, leadsOk: false, visitsOk: false };

  function propById(id) {
    return state.properties.filter(function (p) { return String(p.id) === String(id); })[0] || null;
  }
  function leadById(id) {
    return state.leads.filter(function (l) { return String(l.id) === String(id); })[0] || null;
  }
  function statusChip(status) {
    var s = String(status || 'active').toLowerCase();
    var cls = s === 'active' ? 'green' : (s === 'sold' ? 'red' : 'muted');
    return '<span class="res-chip ' + cls + '">' + R.esc(s) + '</span>';
  }
  function optionsFrom(list, labelFn) {
    return list.map(function (item) {
      return '<option value="' + R.esc(item.id) + '">' + R.esc(labelFn(item)) + '</option>';
    }).join('');
  }
  function renderProperties() {
    var box = R.$('#builderInventory');
    var switchBox = R.$('#projectSwitch');
    var meta = R.$('#projectMeta');
    if (!state.propertiesOk) {
      R.setSource(R.$('#builderSource'), false, 'API unavailable');
      R.$('#builderPending').innerHTML = R.errorBox('Property API did not answer', 'GET /api/properties failed. Sign in with a tenant token or check the backend.');
      switchBox.innerHTML = ''; meta.innerHTML = ''; box.innerHTML = '';
      R.$('#kpiAvailable').textContent = '—'; R.$('#kpiSold').textContent = '—'; R.$('#kpiBlocked').textContent = '—'; R.$('#kpiValue').textContent = '—';
      R.$('#kpiAvailableNote').textContent = 'API unavailable'; R.$('#kpiSoldNote').textContent = 'API unavailable'; R.$('#kpiBlockedNote').textContent = 'API unavailable'; R.$('#kpiValueNote').textContent = 'API unavailable';
      return;
    }
    var props = state.properties;
    var active = props.filter(function (p) { return String(p.status || 'active').toLowerCase() === 'active'; });
    var sold = props.filter(function (p) { return String(p.status || '').toLowerCase() === 'sold'; });
    var archived = props.filter(function (p) { return String(p.status || '').toLowerCase() === 'archived'; });
    var value = active.reduce(function (sum, p) { return sum + R.num(p.price); }, 0);
    R.$('#kpiAvailable').textContent = String(active.length);
    R.$('#kpiSold').textContent = String(sold.length);
    R.$('#kpiBlocked').textContent = String(archived.length);
    R.$('#kpiValue').textContent = R.shortINR(value);
    R.setSource(R.$('#builderSource'), true, 'Live API · ' + props.length + ' propert' + (props.length === 1 ? 'y' : 'ies'));
    R.$('#builderPending').innerHTML = R.pending('Builder projects, towers and units API', 'The backend currently exposes /api/properties only. Project inventory, tower grids and unit-level status stay disabled until builder endpoints exist.');
    if (!props.length) {
      switchBox.innerHTML = '';
      meta.innerHTML = '';
      box.innerHTML = '<div class="res-listing-skel">No properties yet for this workspace. Add inventory in Listings first.</div>';
      return;
    }
    if (state.selectedId == null || !propById(state.selectedId)) state.selectedId = props[0].id;
    switchBox.innerHTML = props.map(function (p) {
      return '<button class="res-project-btn' + (String(p.id) === String(state.selectedId) ? ' on' : '') + '" type="button" data-id="' + R.esc(p.id) + '">' + R.esc(p.title || ('Property #' + p.id)) + '</button>';
    }).join('');
    R.$$('#projectSwitch .res-project-btn').forEach(function (btn) {
      btn.addEventListener('click', function () { state.selectedId = btn.getAttribute('data-id'); renderProperties(); });
    });
    var selected = propById(state.selectedId);
    meta.innerHTML = '<div><span>Title</span><b>' + R.esc(selected.title || '—') + '</b></div>' +
      '<div><span>Locality</span><b>' + R.esc([selected.area || selected.locality, selected.city].filter(Boolean).join(', ') || '—') + '</b></div>' +
      '<div><span>Configuration</span><b>' + R.esc(selected.bhk || '—') + ' BHK' + (selected.area_sqft ? ' · ' + R.num(selected.area_sqft).toLocaleString('en-IN') + ' sq ft' : '') + '</b></div>' +
      '<div><span>Price</span><b>' + R.fmtINR(selected.price) + '</b></div>' +
      '<div><span>Status</span><b>' + statusChip(selected.status) + '</b></div>';
    box.innerHTML = '<div class="res-booked-list">' + props.map(function (p) {
      return '<div class="res-booked"><div><b>' + R.esc(p.title || ('Property #' + p.id)) + '</b> · ' + R.esc([p.area || p.locality, p.city].filter(Boolean).join(', ')) +
        '<span style="display:block;margin-left:0;color:#8fbca8">' + R.esc(p.property_type || 'Property') + ' · ' + R.esc(p.bhk) + ' BHK · ' + R.fmtINR(p.price) + '</span></div>' + statusChip(p.status) + '</div>';
    }).join('') + '</div>';
  }
  function renderVisitOptions() {
    var leadSel = R.$('#bvLead'), propSel = R.$('#bvProperty');
    if (!leadSel || !propSel) return;
    if (!state.leadsOk) leadSel.innerHTML = '<option value="">Leads API unavailable</option>';
    else if (!state.leads.length) leadSel.innerHTML = '<option value="">No leads in CRM yet</option>';
    else leadSel.innerHTML = '<option value="">Choose a lead</option>' + optionsFrom(state.leads, function (l) {
      return (l.name || ('Lead #' + l.id)) + ' · ' + (l.phone || l.source || '');
    });
    var activeProps = state.properties.filter(function (p) { return String(p.status || 'active').toLowerCase() === 'active'; });
    if (!state.propertiesOk) propSel.innerHTML = '<option value="">Properties API unavailable</option>';
    else if (!activeProps.length) propSel.innerHTML = '<option value="">No active listing</option>';
    else propSel.innerHTML = '<option value="">Choose an active listing</option>' + optionsFrom(activeProps, function (p) {
      return (p.title || ('Property #' + p.id)) + ' · ' + R.fmtINR(p.price);
    });
  }
  function renderVisits() {
    var box = R.$('#builderBookings');
    var chip = R.$('#builderBookingCount');
    if (!state.visitsOk) {
      chip.textContent = 'API unavailable';
      box.innerHTML = R.errorBox('Visits API did not answer', 'GET /api/visits failed. No local booking list is shown.');
      return;
    }
    chip.textContent = state.visits.length + ' visit' + (state.visits.length === 1 ? '' : 's');
    if (!state.visits.length) {
      box.innerHTML = '<div class="res-listing-skel">No site visits booked yet. Use the form to create a real one.</div>';
      return;
    }
    box.innerHTML = state.visits.map(function (v) {
      var p = propById(v.property_id);
      var l = leadById(v.lead_id);
      var title = p ? (p.title || ('Property #' + p.id)) : ('Property #' + v.property_id);
      var name = l ? (l.name || ('Lead #' + l.id)) : ('Lead #' + v.lead_id);
      return '<div class="res-booked"><div><b>' + R.esc(title) + '</b> · ' + R.esc(name) +
        '<span style="display:block;margin-left:0;color:#8fbca8">' + R.esc(R.fmtDateTime(v.slot_at)) + '</span></div><span>VISIT-' + R.esc(v.id) + ' · ' + R.esc(v.status || 'scheduled') + '</span></div>';
    }).join('');
  }
  function refreshVisits() {
    return R.api('/api/visits?limit=100').then(function (data) {
      state.visits = data && Array.isArray(data.visits) ? data.visits : [];
      state.visitsOk = true;
    }).catch(function () { state.visits = []; state.visitsOk = false; }).then(renderVisits);
  }
  function setDefaultDate() {
    var input = R.$('#bvDate');
    if (!input || input.value) return;
    var d = R.addDays(R.dayStart(new Date()), 1);
    input.value = R.dateISO(d);
  }
  function submitVisit(ev) {
    if (ev) ev.preventDefault();
    var leadId = R.$('#bvLead').value;
    var propertyId = R.$('#bvProperty').value;
    var date = R.$('#bvDate').value;
    var time = R.$('#bvTime').value;
    var err = R.$('#bvError');
    err.classList.remove('show');
    if (!leadId || !propertyId || !date || !time) {
      err.textContent = 'Pick an existing lead, active listing, date and time.';
      err.classList.add('show');
      return;
    }
    var local = new Date(date + 'T' + time + ':00');
    if (isNaN(local.getTime())) { err.textContent = 'Invalid date/time.'; err.classList.add('show'); return; }
    var btn = R.$('#bookVisitBtn'); btn.disabled = true; var old = btn.textContent; btn.textContent = 'Booking…';
    R.api('/api/visits', { method: 'POST', body: { lead_id: Number(leadId), property_id: Number(propertyId), slot_at: local.toISOString() } })
      .then(function (visit) {
        var p = propById(propertyId); var l = leadById(leadId);
        R.$('#bvSuccessText').textContent = (l ? l.name : 'Lead') + ' · ' + (p ? p.title : 'Property') + ' · ' + R.fmtDateTime(visit.slot_at);
        R.$('#bvRef').textContent = 'VISIT-' + visit.id + ' · ' + (visit.status || 'scheduled');
        R.$('#bvSuccess').classList.add('show');
        R.toast('Site visit booked');
        return refreshVisits();
      })
      .catch(function (e) {
        err.textContent = e && e.message ? e.message : 'Booking failed';
        err.classList.add('show');
      })
      .then(function () { btn.disabled = false; btn.textContent = old; });
  }

  function load() {
    setDefaultDate();
    R.$('#builderPending').innerHTML = R.pending('Builder projects API', 'Loading live property rows…');
    R.$('#invGrid').innerHTML = R.pending('Unit map API pending', 'No tower or unit records are invented.');
    R.$('#priceSheetBody').innerHTML = '<tr><td colspan="4">Backend pending — no price sheet data is mocked.</td></tr>';
    Promise.allSettled([
      R.api('/api/properties?limit=100'),
      R.api('/api/leads?limit=100'),
      R.api('/api/visits?limit=100')
    ]).then(function (res) {
      if (res[0].status === 'fulfilled' && res[0].value && Array.isArray(res[0].value.properties)) {
        state.properties = res[0].value.properties; state.propertiesOk = true;
      } else { state.properties = []; state.propertiesOk = false; }
      if (res[1].status === 'fulfilled' && res[1].value && Array.isArray(res[1].value.leads)) {
        state.leads = res[1].value.leads; state.leadsOk = true;
      } else { state.leads = []; state.leadsOk = false; }
      if (res[2].status === 'fulfilled' && res[2].value && Array.isArray(res[2].value.visits)) {
        state.visits = res[2].value.visits; state.visitsOk = true;
      } else { state.visits = []; state.visitsOk = false; }
      renderProperties(); renderVisitOptions(); renderVisits();
    });
  }
  var form = R.$('#builderVisitForm');
  if (form) form.addEventListener('submit', submitVisit);
  load();
})();
