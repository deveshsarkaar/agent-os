/* Builder / developer desk — project inventory, price sheet, site-visit slots */
(function () {
  'use strict';
  var R = window.RES;
  if (!R) return;

  var PROJECTS = [
    {
      id: 'ghar-vatika', name: 'Ghar Vatika', location: 'Sector 84, Gurugram', rera: 'HRERA-GGM-2481-2026', possession: 'Dec 2027',
      towers: ['A', 'B', 'C'], floors: 4, perFloor: 4, seed: 1,
      configs: [
        { type: '3 BHK + 3T', bhk: 3, carpet: 1580, base: 18500000, booking: 1000000 },
        { type: '3 BHK + Study', bhk: 3, carpet: 1810, base: 21200000, booking: 1200000 },
        { type: '4 BHK Sky', bhk: 4, carpet: 2360, base: 28500000, booking: 1500000 }
      ]
    },
    {
      id: 'vatika-heights', name: 'Vatika Heights', location: 'Sector 92, Gurugram', rera: 'HRERA-GGM-2610-2026', possession: 'Jun 2028',
      towers: ['A', 'B'], floors: 3, perFloor: 4, seed: 2,
      configs: [
        { type: '2 BHK Compact', bhk: 2, carpet: 1090, base: 12800000, booking: 750000 },
        { type: '3 BHK + 2T', bhk: 3, carpet: 1520, base: 17400000, booking: 1000000 }
      ]
    },
    {
      id: 'riverfront', name: 'Riverfront Residences', location: 'Sohna Road, Gurugram', rera: 'HRERA-GGM-2744-2026', possession: 'Mar 2029',
      towers: ['A', 'B', 'C'], floors: 3, perFloor: 3, seed: 3,
      configs: [
        { type: '3 BHK River View', bhk: 3, carpet: 1650, base: 19600000, booking: 1100000 },
        { type: '4 BHK Duplex', bhk: 4, carpet: 2780, base: 33200000, booking: 1800000 }
      ]
    }
  ];
  var SLOT_LABELS = ['10:00 AM', '11:30 AM', '1:00 PM', '3:00 PM', '5:00 PM', '6:30 PM'];
  var state = { projectIndex: 0, selectedUnit: null, dateIndex: 0, time: null, overrides: R.store.get('builderUnitState', {}) };
  var dates = R.nextDays(5, 1);

  function hostPct(n) { return Math.abs(Math.sin(n * 12.9898) * 43758.5453) % 1; }
  function makeUnits(project) {
    var units = [];
    project.towers.forEach(function (tower, ti) {
      for (var floor = 1; floor <= project.floors; floor++) {
        for (var pos = 1; pos <= project.perFloor; pos++) {
          var index = units.length;
          var config = project.configs[(index + ti) % project.configs.length];
          var id = project.id + ':' + tower + '-' + floor + String(pos).padStart(2, '0');
          var bucket = Math.floor(hostPct(index + project.seed * 7) * 10);
          var status = bucket <= 5 ? 'available' : (bucket <= 7 ? 'blocked' : 'sold');
          if (state.overrides[id]) status = state.overrides[id];
          var towerPremium = ti * 250000;
          var floorPremium = (floor - 1) * 75000;
          units.push({
            id: id, code: tower + '-' + floor + String(pos).padStart(2, '0'), tower: tower, floor: floor,
            config: config, price: config.base + towerPremium + floorPremium, status: status
          });
        }
      }
    });
    return units;
  }

  function current() { return PROJECTS[state.projectIndex]; }
  function unitsNow() { return makeUnits(current()); }

  function statusLabel(status) {
    return status === 'available' ? 'Available' : (status === 'blocked' ? 'Blocked' : 'Sold');
  }
  function statusChip(status) {
    var cls = status === 'available' ? 'green' : (status === 'blocked' ? 'gold' : 'red');
    return '<span class="res-chip ' + cls + '">' + statusLabel(status) + '</span>';
  }

  function renderProjects() {
    var p = current();
    R.$('#projectSwitch').innerHTML = PROJECTS.map(function (x, i) {
      return '<button class="res-project-btn' + (i === state.projectIndex ? ' on' : '') + '" type="button" data-i="' + i + '">' + R.esc(x.name) + '</button>';
    }).join('');
    R.$$('#projectSwitch .res-project-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.projectIndex = Number(btn.getAttribute('data-i'));
        state.selectedUnit = null; state.time = null;
        renderAll();
      });
    });
    var totalUnits = p.towers.length * p.floors * p.perFloor;
    R.$('#projectMeta').innerHTML =
      '<div><span>Location</span><b>' + R.esc(p.location) + '</b></div>' +
      '<div><span>RERA</span><b>' + R.esc(p.rera) + '</b></div>' +
      '<div><span>Possession</span><b>' + R.esc(p.possession) + '</b></div>' +
      '<div><span>Inventory</span><b>' + p.towers.length + ' towers · ' + totalUnits + ' units</b></div>';
    R.$('#unitMapHint').textContent = totalUnits + ' units across ' + p.towers.length + ' towers — ' + p.configs.length + ' configurations.';
    R.$('#unitProjectChip').textContent = p.name;
  }

  function renderKpis(units) {
    var available = units.filter(function (u) { return u.status === 'available'; });
    var blocked = units.filter(function (u) { return u.status === 'blocked'; });
    var sold = units.filter(function (u) { return u.status === 'sold'; });
    var unsoldValue = available.concat(blocked).reduce(function (sum, u) { return sum + u.price; }, 0);
    R.$('#kpiAvailable').textContent = String(available.length);
    R.$('#kpiSold').textContent = String(sold.length);
    R.$('#kpiBlocked').textContent = String(blocked.length);
    R.$('#kpiValue').textContent = R.shortINR(unsoldValue);
  }

  function renderInventory(units) {
    var grid = R.$('#invGrid');
    grid.innerHTML = units.map(function (u, i) {
      return '<button class="res-unit ' + u.status + (state.selectedUnit === u.id ? ' sel' : '') + '" type="button" data-id="' + R.esc(u.id) + '" title="' + R.esc(u.code + ' · ' + u.config.type + ' · ' + R.fmtINR(u.price)) + '"><b>' + R.esc(u.code) + '</b><small>' + R.esc(u.config.type.split(' ').slice(0, 2).join(' ')) + '</small></button>';
    }).join('');
    R.$$('#invGrid .res-unit').forEach(function (btn) {
      btn.addEventListener('click', function () { state.selectedUnit = btn.getAttribute('data-id'); renderInventory(units); });
    });
    var detail = R.$('#unitDetail');
    var chosen = units.filter(function (u) { return u.id === state.selectedUnit; })[0];
    if (!chosen) {
      detail.innerHTML = '<span>Tap any unit to see its configuration, floor, price and status.</span>';
      return;
    }
    detail.innerHTML = '<div><b>' + R.esc(chosen.code) + '</b> · ' + R.esc(chosen.config.type) + ' · Floor ' + chosen.floor + ' · ' + R.fmtINR(chosen.price) + ' ' + statusChip(chosen.status) + '</div>' +
      (chosen.status === 'available' ? '<button class="res-btn res-btn-ghost res-btn-sm" id="blockUnitBtn" type="button">Block this unit</button>' : '');
    var blockBtn = R.$('#blockUnitBtn');
    if (blockBtn) blockBtn.addEventListener('click', function () {
      state.overrides[chosen.id] = 'blocked';
      R.store.set('builderUnitState', state.overrides);
      R.toast(chosen.code + ' marked blocked for this project');
      renderAll();
    });
  }

  function renderPriceSheet() {
    var p = current();
    R.$('#priceSheetBody').innerHTML = p.configs.map(function (c) {
      return '<tr><td><b>' + R.esc(c.type) + '</b><span class="res-sub">' + c.bhk + ' BHK · corner / park facing options</span></td><td>' + c.carpet.toLocaleString('en-IN') + ' sq ft</td><td class="res-num"><b>' + R.fmtINR(c.base) + '</b></td><td class="res-num">' + R.fmtINR(c.booking) + '</td></tr>';
    }).join('');
  }

  function renderDates() {
    R.$('#builderDates').innerHTML = dates.map(function (d, i) {
      return '<button class="res-date' + (i === state.dateIndex ? ' on' : '') + '" type="button" data-i="' + i + '"><b>' + d.getDate() + '</b><span>' + R.dayShort(d) + '</span></button>';
    }).join('');
    R.$$('#builderDates .res-date').forEach(function (btn) {
      btn.addEventListener('click', function () { state.dateIndex = Number(btn.getAttribute('data-i')); state.time = null; hideVisitSuccess(); renderDates(); renderSlots(); updateVisitSummary(); });
    });
  }

  function isSlotFull(timeIndex) {
    var key = current().id + ':' + state.dateIndex + ':' + timeIndex;
    return hostPct(key.length + state.projectIndex + state.dateIndex * 3 + timeIndex * 11) > 0.86;
  }

  function renderSlots() {
    R.$('#builderSlots').innerHTML = SLOT_LABELS.map(function (label, i) {
      var full = isSlotFull(i);
      var on = state.time === label && !full;
      return '<button class="res-slot' + (on ? ' on' : '') + (full ? ' full' : '') + '" type="button" data-time="' + label + '"' + (full ? ' disabled' : '') + '><b>' + label + '</b><span>' + (full ? 'Booked' : '60-min slot') + '</span></button>';
    }).join('');
    R.$$('#builderSlots .res-slot').forEach(function (btn) {
      btn.addEventListener('click', function () { state.time = btn.getAttribute('data-time'); hideVisitSuccess(); renderSlots(); updateVisitSummary(); });
    });
  }

  function updateVisitSummary() {
    var p = current();
    var d = dates[state.dateIndex];
    var text = state.time ? 'Selected: ' + p.name + ' · ' + R.dayShort(d) + ', ' + d.getDate() + ' ' + R.monthShort(d) + ' at ' + state.time : 'Pick a slot to reserve your project visit.';
    var box = R.$('#bvSuccessText').previousElementSibling; // not used, summary lives in placeholder before button
    var summary = R.$('#visitSummary');
    if (!summary) {
      summary = document.createElement('p');
      summary.id = 'visitSummary';
      summary.style.cssText = 'margin:14px 0 0;color:#9ab0d1;font-size:12px';
      R.$('#bookVisitBtn').parentNode.insertBefore(summary, R.$('#bookVisitBtn'));
    }
    summary.textContent = text;
  }

  function hideVisitSuccess() {
    R.$('#bvSuccess').classList.remove('show');
    R.$('#bvError').classList.remove('show');
    R.$('#bookVisitBtn').style.display = '';
  }

  function renderBookings() {
    var list = R.store.get('builderBookings', []);
    var box = R.$('#builderBookings');
    R.$('#builderBookingCount').textContent = list.length + ' booked';
    if (!list.length) {
      box.innerHTML = '<div class="res-listing-skel">No site visits booked yet for this project.</div>';
      return;
    }
    box.innerHTML = list.map(function (b) {
      return '<div class="res-booked"><div><b>' + R.esc(b.name) + '</b> · ' + R.esc(b.project) + '<span style="display:block;margin-left:0;color:#8fbca8">' + R.fmtDateTime(b.slot_at) + '</span></div><span>' + R.esc(b.ref) + '</span></div>';
    }).join('');
  }

  R.$('#bookVisitBtn').addEventListener('click', function () {
    var name = R.$('#bvName').value.trim();
    var phone = R.$('#bvPhone').value.replace(/\D/g, '');
    var err = R.$('#bvError');
    if (!state.time) { err.textContent = 'Please choose a site-visit slot first.'; err.classList.add('show'); return; }
    if (name.length < 2) { err.textContent = 'Please enter the visitor name.'; err.classList.add('show'); return; }
    if (phone.length < 10 || phone.length > 15) { err.textContent = 'Enter a valid 10-digit mobile number.'; err.classList.add('show'); return; }
    err.classList.remove('show');
    var d = dates[state.dateIndex];
    var iso = R.slotISO(d, state.time);
    var ref = 'SV-' + R.pad(d.getDate()) + R.pad(d.getMonth() + 1) + '-' + String(Date.now()).slice(-4);
    var list = R.store.get('builderBookings', []);
    list.unshift({ ref: ref, name: name, phone: phone, project: current().name, slot_at: iso, created_at: new Date().toISOString() });
    R.store.set('builderBookings', list);
    R.$('#bvSuccessText').textContent = name + ', your visit to ' + current().name + ' is reserved for ' + R.dayShort(d) + ', ' + d.getDate() + ' ' + R.monthShort(d) + ' at ' + state.time + '.';
    R.$('#bvRef').textContent = ref;
    R.$('#bvSuccess').classList.add('show');
    R.$('#bookVisitBtn').style.display = 'none';
    renderBookings();
    R.toast('Site visit ' + ref + ' reserved');
  });

  R.$('#downloadPriceSheet').addEventListener('click', function () {
    var p = current();
    var rows = [['Project', 'Configuration', 'BHK', 'Carpet area (sq ft)', 'Base price (INR)', 'Booking amount (INR)']];
    p.configs.forEach(function (c) { rows.push([p.name, c.type, c.bhk, c.carpet, c.base, c.booking]); });
    R.downloadCSV(p.id + '-price-sheet.csv', rows);
    R.toast('Price sheet downloaded');
  });

  function renderAll() {
    var units = unitsNow();
    renderProjects(); renderKpis(units); renderInventory(units); renderPriceSheet(); renderDates(); renderSlots(); updateVisitSummary(); renderBookings();
  }
  renderAll();
  // Read-only health check so the badge tells the truth about Muse.
  R.api('/api/health').then(function () {
    var chip = R.$('#builderSource');
    chip.textContent = 'Demo projects · Muse API live'; chip.classList.remove('orange','muted'); chip.classList.add('green');
  }).catch(function () {});
})();
