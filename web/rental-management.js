/* Rental & property management — live property rows only; tenant, rent and ticket APIs are backend pending. No device-local state, no demo tenants/tickets. */
(function () {
  'use strict';
  var R = window.RES;
  if (!R) return;
  var state = { properties: [], propsOk: false };

  function statusChip(status) {
    var s = String(status || 'active').toLowerCase();
    var cls = s === 'active' ? 'green' : (s === 'sold' ? 'red' : 'muted');
    return '<span class="res-chip ' + cls + '">' + R.esc(s) + '</span>';
  }
  function renderPending() {
    R.$('#tenantList').innerHTML = R.pending('Tenant verification API pending', 'No tenant records, documents or verification scores exist in the backend yet. This page will not show sample tenants.');
    R.$('#rentList').innerHTML = R.pending('Rent ledger API pending', 'No rent schedule, payment status or reminder endpoint exists yet. Nothing is computed from mock rents.');
    R.$('#ticketBoard').innerHTML = R.pending('Maintenance ticket API pending', 'No ticket create/list/update endpoint exists yet. Tickets are not saved on this device anymore.');
    R.$('#kpiOccupancy').textContent = '—';
    R.$('#kpiRent').textContent = '—';
    R.$('#kpiPending').textContent = '—';
    R.$('#kpiTickets').textContent = '—';
    R.$('#verifyChip').textContent = 'Backend pending';
    R.$('#rentChip').textContent = 'Backend pending';
    R.$('#ticketChip').textContent = 'Backend pending';
  }
  function renderProperties() {
    var box = R.$('#rentalProperties');
    var chip = R.$('#rentalSource');
    if (!state.propsOk) {
      R.setSource(chip, false, 'Property API unavailable');
      box.innerHTML = R.errorBox('Property API did not answer', 'GET /api/properties failed. Sign in with a tenant token or check the backend.');
      return;
    }
    R.setSource(chip, true, 'Live API · ' + state.properties.length + ' propert' + (state.properties.length === 1 ? 'y' : 'ies'));
    if (!state.properties.length) {
      box.innerHTML = '<div class="res-listing-skel">No properties in the backend yet.</div>';
      return;
    }
    box.innerHTML = '<div class="res-booked-list">' + state.properties.map(function (p) {
      var rental = /rent|lease|rental/i.test(String(p.property_type || '') + ' ' + String(p.title || '') + ' ' + String(p.description || ''));
      return '<div class="res-booked"><div><b>' + R.esc(p.title || ('Property #' + p.id)) + '</b> · ' + R.esc([p.area || p.locality, p.city].filter(Boolean).join(', ')) +
        '<span style="display:block;margin-left:0;color:#8fbca8">' + R.esc(p.property_type || 'Property') + ' · ' + R.esc(p.bhk) + ' BHK · ' + R.fmtINR(p.price) + (rental ? ' · rental keyword' : '') + '</span></div>' + statusChip(p.status) + '</div>';
    }).join('') + '</div>';
  }
  renderPending();
  R.api('/api/properties?limit=100').then(function (data) {
    state.properties = data && Array.isArray(data.properties) ? data.properties : [];
    state.propsOk = true;
    renderProperties();
  }).catch(function () {
    state.properties = []; state.propsOk = false;
    renderProperties();
  });
})();
