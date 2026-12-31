/* Listings + site-visit booking — live Muse API with local fallback */
(function () {
  'use strict';
  var R = window.RES;
  if (!R) return;

  var FALLBACK = [
    { id: 'demo-1', title: 'Ghar Vatika · 3 BHK + Study', location: 'Sector 84, Gurugram', price: 21200000, category: 'buy', property_type: 'Apartment', bhk: 3, bathrooms: 3, area_sqft: 1810, status: 'active', description: 'Corner home with park view and a dedicated study.', badges: ['Ready to move', 'RERA approved'], art: 0, createdAt: '2026-12-24T09:00:00Z', featured: 10 },
    { id: 'demo-2', title: 'Vatika Heights · 2 BHK Compact', location: 'Sector 92, Gurugram', price: 12800000, category: 'buy', property_type: 'Apartment', bhk: 2, bathrooms: 2, area_sqft: 1090, status: 'active', description: 'Efficient 2 BHK close to the metro and expressway.', badges: ['New launch'], art: 1, createdAt: '2026-12-18T09:00:00Z', featured: 8 },
    { id: 'demo-3', title: 'Riverfront Residences · 4 BHK Duplex', location: 'Sohna Road, Gurugram', price: 33200000, category: 'buy', property_type: 'Penthouse', bhk: 4, bathrooms: 5, area_sqft: 2780, status: 'active', description: 'Double-height living room with a private terrace and river view.', badges: ['Premium', 'Corner unit'], art: 2, createdAt: '2026-12-26T09:00:00Z', featured: 9 },
    { id: 'demo-4', title: 'Sector 57 · 2 BHK Designer Rental', location: 'Sector 57, Gurugram', price: 45000, category: 'rent', property_type: 'Apartment', bhk: 2, bathrooms: 2, area_sqft: 1150, status: 'active', description: 'Fully furnished rental with society amenities and covered parking.', badges: ['Furnished'], art: 3, createdAt: '2026-12-20T09:00:00Z', featured: 7, deposit: 135000 },
    { id: 'demo-5', title: 'Ghar Vatika · 3 BHK + 3T', location: 'Sector 84, Gurugram', price: 18500000, category: 'buy', property_type: 'Apartment', bhk: 3, bathrooms: 3, area_sqft: 1580, status: 'active', description: 'Efficient 3 BHK in Tower A with clubhouse and pool access.', badges: ['RERA approved'], art: 4, createdAt: '2026-12-12T09:00:00Z', featured: 6 },
    { id: 'demo-6', title: 'Riverfront · 3 BHK River View Rental', location: 'Sohna Road, Gurugram', price: 58000, category: 'rent', property_type: 'Apartment', bhk: 3, bathrooms: 3, area_sqft: 1650, status: 'active', description: 'Semi-furnished river-facing home in a gated tower.', badges: ['River view'], art: 5, createdAt: '2026-12-22T09:00:00Z', featured: 5, deposit: 174000 }
  ];
  var TIMES = ['10:00 AM', '11:30 AM', '1:00 PM', '3:00 PM', '5:00 PM', '6:30 PM'];
  var state = {
    listings: FALLBACK.slice(),
    live: false,
    filter: 'all', query: '', sort: 'featured',
    favs: R.store.get('listingFavs', []),
    liveLeads: [], leadMap: {},
    selected: null, dateIndex: 0, time: null
  };
  var modalDates = R.nextDays(7, 1);
  var artSeq = 0;

  function hostPct(n) { return Math.abs(Math.sin(n * 12.9898) * 43758.5453) % 1; }
  function inrPlain(value) { return '\u20b9' + R.num(value).toLocaleString('en-IN'); }
  function cardPrice(l) {
    if (l.category === 'rent') {
      var deposit = l.deposit || Math.round(l.price * 3);
      return { main: R.fmtINR(l.price), sub: '/ month · deposit ' + R.shortINR(deposit) };
    }
    return { main: R.shortINR(l.price), sub: inrPlain(l.price) };
  }
  function emiText(l) {
    if (l.category === 'rent') return '<span class="res-emi">Security deposit<b>' + R.shortINR(l.deposit || l.price * 3) + '</b></span>';
    var principal = l.price * 0.8;
    var r = 0.085 / 12, n = 240;
    var emi = principal * r * Math.pow(1 + r, n) / (Math.pow(1 + r, n) - 1);
    return '<span class="res-emi">Est. EMI · 20 yr<b>' + R.shortINR(Math.round(emi)) + '/mo</b></span>';
  }
  function artSvg(l) {
    var seq = ++artSeq;
    var palettes = [
      ['#16356c', '#6bb8ff', '#0b2148', '#25529c', '#ffd38a', '#ff8a1f'],
      ['#3a2a6b', '#f39a6b', '#1a1640', '#3754a8', '#ffe0a8', '#ff9f5a'],
      ['#0b3b52', '#5fd0d9', '#08263b', '#16607d', '#fff0b8', '#2bd67b'],
      ['#3b2350', '#d776ba', '#1d1430', '#53408c', '#ffe4bd', '#ff8a1f'],
      ['#13335a', '#7dc1ff', '#0b203f', '#2a568b', '#ffe1a9', '#65d6ff'],
      ['#1c3c47', '#84d6b4', '#0c2830', '#276070', '#fff2bf', '#f6c15b']
    ];
    var p = palettes[l.art % palettes.length];
    var h1 = 88 + (l.art * 13) % 40;
    var h2 = 118 + (l.art * 17) % 36;
    var h3 = 76 + (l.art * 11) % 42;
    return '<svg viewBox="0 0 400 220" preserveAspectRatio="xMidYMid slice" role="img" aria-label="Artwork for ' + R.esc(l.title) + '">' +
      '<defs><linearGradient id="sky' + seq + '" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="' + p[0] + '"/><stop offset="1" stop-color="' + p[1] + '"/></linearGradient>' +
      '<linearGradient id="bld' + seq + '" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="' + p[3] + '"/><stop offset="1" stop-color="' + p[2] + '"/></linearGradient>' +
      '<pattern id="win' + seq + '" width="11" height="13" patternUnits="userSpaceOnUse"><rect width="6" height="7" rx="1.2" fill="' + p[4] + '" opacity=".78"/></pattern></defs>' +
      '<rect width="400" height="220" fill="url(#sky' + seq + ')"/>' +
      '<circle cx="' + (315 - l.art * 13 % 80) + '" cy="48" r="26" fill="' + p[4] + '" opacity=".75"/>' +
      '<path d="M0 154 L45 132 L82 149 L130 116 L177 142 L220 120 L270 146 L320 125 L365 145 L400 130 L400 220 L0 220 Z" fill="' + p[2] + '" opacity=".45"/>' +
      '<rect y="176" width="400" height="44" fill="#061326" opacity=".82"/>' +
      '<rect x="42" y="' + (178 - h1) + '" width="78" height="' + h1 + '" rx="5" fill="url(#bld' + seq + ')"/><rect x="49" y="' + (184 - h1) + '" width="64" height="' + (h1 - 13) + '" fill="url(#win' + seq + ')"/>' +
      '<rect x="160" y="' + (178 - h2) + '" width="98" height="' + h2 + '" rx="5" fill="url(#bld' + seq + ')"/><rect x="168" y="' + (185 - h2) + '" width="82" height="' + (h2 - 14) + '" fill="url(#win' + seq + ')"/><rect x="203" y="' + (163 - h2) + '" width="12" height="15" fill="' + p[5] + '" opacity=".85"/>' +
      '<rect x="285" y="' + (178 - h3) + '" width="72" height="' + h3 + '" rx="5" fill="url(#bld' + seq + ')"/><rect x="292" y="' + (184 - h3) + '" width="58" height="' + (h3 - 13) + '" fill="url(#win' + seq + ')"/>' +
      '<rect y="178" width="400" height="3" fill="' + p[5] + '" opacity=".55"/>' +
      '<circle cx="28" cy="170" r="14" fill="#1c7a55" opacity=".85"/><circle cx="374" cy="168" r="16" fill="#1c7a55" opacity=".85"/></svg>';
  }

  function sortListings(list) {
    var out = list.slice();
    if (state.sort === 'priceAsc') out.sort(function (a, b) { return a.price - b.price; });
    else if (state.sort === 'priceDesc') out.sort(function (a, b) { return b.price - a.price; });
    else if (state.sort === 'newest') out.sort(function (a, b) { return new Date(b.createdAt || 0) - new Date(a.createdAt || 0); });
    else out.sort(function (a, b) { return (b.featured || 0) - (a.featured || 0); });
    return out;
  }

  function renderListings() {
    var q = state.query.trim().toLowerCase();
    var list = state.listings.filter(function (l) {
      if (state.filter === 'buy' && l.category !== 'buy') return false;
      if (state.filter === 'rent' && l.category !== 'rent') return false;
      if (state.filter === 'favourites' && state.favs.indexOf(l.id) < 0) return false;
      if (q) {
        var hay = [l.title, l.location, l.property_type, l.bhk + ' bhk', l.description].join(' ').toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      return true;
    });
    list = sortListings(list);
    R.$('#listingCount').textContent = list.length + ' home' + (list.length === 1 ? '' : 's');
    var grid = R.$('#listingGrid');
    if (!list.length) {
      grid.innerHTML = '<div class="res-listing-skel">No homes match this filter. Try “all homes” or clear the search.</div>';
      return;
    }
    grid.innerHTML = list.map(function (l) {
      var price = cardPrice(l);
      var fav = state.favs.indexOf(l.id) >= 0;
      var chips = [];
      if (l.live) chips.push('<span class="res-chip green">Muse live</span>');
      chips.push('<span class="res-chip ' + (l.category === 'rent' ? 'orange' : '') + '">' + (l.category === 'rent' ? 'For rent' : 'For sale') + '</span>');
      (l.badges || []).slice(0, 1).forEach(function (b) { chips.push('<span class="res-chip muted">' + R.esc(b) + '</span>'); });
      return '<article class="res-listing" data-card="' + R.esc(l.id) + '"><div class="res-listing-art">' + artSvg(l) + '<div class="res-listing-top">' + chips.join('') + '</div><button class="res-fav' + (fav ? ' on' : '') + '" type="button" data-fav="' + R.esc(l.id) + '" aria-label="' + (fav ? 'Remove from favourites' : 'Add to favourites') + '">♥</button><div class="res-listing-price"><b>' + price.main + '</b><span>' + R.esc(price.sub) + '</span></div></div>' +
        '<div class="res-listing-body"><h3>' + R.esc(l.title) + '</h3><div class="res-listing-addr">⌖ ' + R.esc(l.location) + '</div><div class="res-specs"><span class="res-spec"><b>' + R.esc(l.bhk) + '</b> BHK</span><span class="res-spec"><b>' + R.esc(l.bathrooms || l.bhk) + '</b> Bath</span>' + (l.area_sqft ? '<span class="res-spec"><b>' + R.num(l.area_sqft).toLocaleString('en-IN') + '</b> sq ft</span>' : '') + '<span class="res-spec"><b>' + R.esc(l.property_type || 'Home') + '</b></span></div><div class="res-listing-foot">' + emiText(l) + '<button class="res-btn res-btn-primary res-btn-sm" type="button" data-book="' + R.esc(l.id) + '">Book visit →</button></div></div></article>';
    }).join('');
    R.$$('#listingGrid [data-fav]').forEach(function (btn) {
      btn.addEventListener('click', function (e) {
        e.stopPropagation();
        var id = btn.getAttribute('data-fav');
        var i = state.favs.indexOf(id);
        if (i >= 0) state.favs.splice(i, 1); else state.favs.push(id);
        R.store.set('listingFavs', state.favs);
        renderListings();
        R.toast(i >= 0 ? 'Removed from favourites' : 'Saved to favourites');
      });
    });
    R.$$('#listingGrid [data-book]').forEach(function (btn) {
      btn.addEventListener('click', function () { openModal(btn.getAttribute('data-book')); });
    });
  }

  function renderDates() {
    R.$$('#listingTabs .res-tab').forEach(function (t) { t.classList.toggle('on', t.getAttribute('data-filter') === state.filter); });
  }

  function openModal(id) {
    var listing = state.listings.filter(function (l) { return l.id === id; })[0];
    if (!listing) return;
    state.selected = listing; state.dateIndex = 0; state.time = null;
    var price = cardPrice(listing);
    R.$('#modalListing').innerHTML = '<div><b>' + R.esc(listing.title) + '</b><span>' + R.esc(listing.location) + ' · ' + listing.bhk + ' BHK</span></div><strong>' + price.main + '</strong>';
    R.$('#visitFormWrap').style.display = '';
    R.$('#visitSuccess').classList.remove('show');
    R.$('#visitError').classList.remove('show');
    R.$('#visitName').value = '';
    R.$('#visitPhone').value = '';
    renderModalDates(); renderModalTimes();
    R.$('#visitModal').classList.add('open');
    document.body.style.overflow = 'hidden';
    setTimeout(function () { try { R.$('#visitName').focus(); } catch (e) {} }, 60);
  }
  function closeModal() {
    R.$('#visitModal').classList.remove('open');
    document.body.style.overflow = '';
    state.selected = null;
  }
  function modalSlotFull(i) {
    if (!state.selected) return false;
    return hostPct(state.selected.id.length + state.dateIndex * 7 + i * 13 + state.selected.price % 97) > 0.88;
  }
  function renderModalDates() {
    R.$('#modalDates').innerHTML = modalDates.map(function (d, i) {
      return '<button class="res-date' + (i === state.dateIndex ? ' on' : '') + '" type="button" data-mi="' + i + '"><b>' + d.getDate() + '</b><span>' + R.dayShort(d) + '</span></button>';
    }).join('');
    R.$$('#modalDates .res-date').forEach(function (btn) {
      btn.addEventListener('click', function () { state.dateIndex = Number(btn.getAttribute('data-mi')); state.time = null; renderModalDates(); renderModalTimes(); R.$('#visitError').classList.remove('show'); });
    });
  }
  function renderModalTimes() {
    R.$('#modalTimes').innerHTML = TIMES.map(function (label, i) {
      var full = modalSlotFull(i);
      return '<button class="res-time' + (state.time === label && !full ? ' on' : '') + '" type="button" data-mt="' + label + '"' + (full ? ' disabled style="opacity:.4;text-decoration:line-through"' : '') + '>' + label + '</button>';
    }).join('');
    R.$$('#modalTimes .res-time').forEach(function (btn) {
      btn.addEventListener('click', function () { state.time = btn.getAttribute('data-mt'); renderModalTimes(); R.$('#visitError').classList.remove('show'); });
    });
  }

  async function submitVisit() {
    var name = R.$('#visitName').value.trim();
    var phone = R.$('#visitPhone').value.replace(/\D/g, '');
    var err = R.$('#visitError');
    if (!state.time) { err.textContent = 'Choose a time slot for your visit.'; err.classList.add('show'); return; }
    if (name.length < 2) { err.textContent = 'Please enter your name.'; err.classList.add('show'); return; }
    if (phone.length < 10 || phone.length > 15) { err.textContent = 'Enter a valid 10-digit mobile number.'; err.classList.add('show'); return; }
    err.classList.remove('show');
    var l = state.selected;
    var d = modalDates[state.dateIndex];
    var iso = R.slotISO(d, state.time);
    var ref = 'GL-' + R.pad(d.getDate()) + R.pad(d.getMonth() + 1) + '-' + String(Date.now()).slice(-4);
    var synced = false;
    var apiVisitId = null;
    if (l.live && l.apiId) {
      var matched = state.liveLeads.filter(function (lead) {
        var digits = String(lead.phone || '').replace(/\D/g, '');
        return digits.length >= 4 && (digits === phone || digits.slice(-4) === phone.slice(-4));
      })[0];
      if (matched) {
        try {
          var created = await R.api('/api/visits', { method: 'POST', body: { lead_id: matched.id, property_id: l.apiId, slot_at: iso } });
          synced = true; apiVisitId = created && created.id;
          if (apiVisitId) ref = 'VISIT-' + apiVisitId;
        } catch (e) { synced = false; }
      }
    }
    var booking = { ref: ref, listingId: l.id, apiPropertyId: l.apiId || null, title: l.title, location: l.location, name: name, phone: phone, slot_at: iso, status: synced ? 'scheduled' : 'requested', created_at: new Date().toISOString() };
    var list = R.store.get('listingBookings', []);
    list.unshift(booking);
    R.store.set('listingBookings', list);
    R.$('#visitSuccessText').textContent = name + ', your visit to ' + l.title + ' is ' + (synced ? 'confirmed' : 'held') + ' for ' + R.dayShort(d) + ', ' + d.getDate() + ' ' + R.monthShort(d) + ' at ' + state.time + '.';
    R.$('#visitBookingRef').textContent = ref + (synced ? ' · Muse visit desk' : ' · saved on this device');
    R.$('#visitFormWrap').style.display = 'none';
    R.$('#visitSuccess').classList.add('show');
    R.toast(synced ? 'Site visit booked in Muse' : 'Site-visit request saved');
    renderVisitList();
  }

  async function renderVisitList() {
    var box = R.$('#visitList');
    var local = R.store.get('listingBookings', []);
    var apiVisits = [];
    var live = false;
    try {
      var data = await R.api('/api/visits?limit=20');
      if (data && Array.isArray(data.visits)) { apiVisits = data.visits; live = true; }
    } catch (e) {}
    var rows = [];
    if (apiVisits.length) {
      rows = apiVisits.map(function (v) {
        var prop = state.listings.filter(function (l) { return l.live && l.apiId === v.property_id; })[0];
        var title = prop ? prop.title : ('Property #' + v.property_id);
        var leadName = state.leadMap[v.lead_id] || ('Lead #' + v.lead_id);
        return { ref: 'VISIT-' + v.id, title: title, name: leadName, slot_at: v.slot_at, status: v.status || 'scheduled' };
      });
      R.setSource(R.$('#visitSource'), true, 'Live Muse API · ' + apiVisits.length + ' visit' + (apiVisits.length === 1 ? '' : 's'));
    } else if (local.length) {
      rows = local;
      R.setSource(R.$('#visitSource'), live, live ? 'Muse API live · device-held requests' : 'Device bookings · API unavailable');
    } else {
      box.innerHTML = '<div class="res-listing-skel" style="padding:18px">No site visits booked yet. Pick a home above and reserve a slot.</div>';
      R.setSource(R.$('#visitSource'), live, live ? 'Live Muse API · 0 visits' : 'Muse API unavailable');
      return;
    }
    box.innerHTML = rows.map(function (v) {
      return '<div class="res-booked"><div><b>' + R.esc(v.title) + '</b> · ' + R.esc(v.name || 'Visitor') + '<span style="display:block;margin-left:0;color:#8fbca8">' + R.fmtDateTime(v.slot_at) + '</span></div><span>' + R.esc(v.ref) + ' · ' + R.esc(v.status || 'scheduled') + '</span></div>';
    }).join('');
  }

  R.$$('#listingTabs .res-tab').forEach(function (tab) {
    tab.addEventListener('click', function () { state.filter = tab.getAttribute('data-filter'); renderDates(); renderListings(); });
  });
  R.$('#listingSearch').addEventListener('input', function (e) { state.query = e.target.value; renderListings(); });
  R.$('#listingSort').addEventListener('change', function (e) { state.sort = e.target.value; renderListings(); });
  R.$('#visitClose').addEventListener('click', closeModal);
  R.$('#visitAnother').addEventListener('click', function () { if (state.selected) { var l = state.selected; openModal(l.id); } else closeModal(); });
  R.$('#visitSubmit').addEventListener('click', submitVisit);
  R.$('#visitModal').addEventListener('click', function (e) { if (e.target === R.$('#visitModal')) closeModal(); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && R.$('#visitModal').classList.contains('open')) closeModal(); });

  async function load() {
    renderDates(); renderListings(); renderVisitList();
    var live = false;
    try {
      var [propsRes, leadsRes] = await Promise.all([
        R.api('/api/properties?limit=50&status=active').catch(function () { return null; }),
        R.api('/api/leads?limit=50').catch(function () { return null; })
      ]);
      if (leadsRes && Array.isArray(leadsRes.leads)) {
        state.liveLeads = leadsRes.leads;
        state.liveLeads.forEach(function (l) { state.leadMap[l.id] = l.name; });
      }
      if (propsRes && Array.isArray(propsRes.properties)) {
        live = true;
        if (propsRes.properties.length) {
          state.listings = propsRes.properties.map(function (p, i) {
            var isRent = /rent|lease/i.test(String(p.property_type || '') + ' ' + String(p.description || ''));
            var created = p.created_at || new Date().toISOString();
            return {
              id: 'live-' + p.id, apiId: p.id, live: true,
              title: p.title || ('Property #' + p.id),
              location: [p.area || p.locality, p.city].filter(Boolean).join(', ') || 'Location on request',
              price: R.num(p.price), category: isRent ? 'rent' : 'buy', property_type: p.property_type || 'Home',
              bhk: p.bhk || 1, bathrooms: p.bathrooms || p.bhk || 1, area_sqft: p.area_sqft || null,
              status: p.status || 'active', description: p.description || '',
              badges: ['Muse listing'], art: R.num(p.id) % 6, createdAt: created,
              featured: 100 - i, deposit: isRent ? R.num(p.price) * 3 : null
            };
          });
          R.setSource(R.$('#listingSource'), true, 'Live Muse API · ' + propsRes.properties.length + ' active listing' + (propsRes.properties.length === 1 ? '' : 's'));
        } else {
          R.setSource(R.$('#listingSource'), false, 'Muse API live · 0 active listings · sample homes shown');
        }
      } else {
        R.setSource(R.$('#listingSource'), false, 'Sample homes · Muse API unavailable');
      }
    } catch (e) {
      R.setSource(R.$('#listingSource'), false, 'Sample homes · Muse API unavailable');
    }
    renderListings();
    renderVisitList();
  }
  load();
})();
