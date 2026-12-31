/* Settings · Connectors — live status from /api/integrations, secure API-key form, industry-wise recommendations. No keys stored in browser. */
(function () {
  'use strict';
  var R = window.RES;
  if (!R) return;
  var state = { items: [], departments: {}, catalogOk: false, industries: [], selectedIndustry: 'real-estate' };
  var KEY_ROUTES = {
    gemini: {
      label: 'Gemini (AI provider)', endpoint: '/api/setup/gemini',
      note: 'Gemini key route: POST /api/setup/gemini. Key is validated by Google, written to server .env (0600), never echoed.',
      fields: [{ id: 'connKey', label: 'Gemini API key', type: 'password', placeholder: 'Paste API key', required: true }],
      build: function (get) { return { token: get('connToken'), key: get('connKey') }; },
      clear: ['connKey']
    },
    livekit: {
      label: 'LiveKit (calling)', endpoint: '/api/setup/livekit',
      note: 'LiveKit key route: POST /api/setup/livekit. Requires wss:// URL, API key and secret.',
      fields: [
        { id: 'connLkUrl', label: 'LiveKit URL', type: 'text', placeholder: 'wss://project.livekit.cloud', required: true },
        { id: 'connLkKey', label: 'API key', type: 'text', placeholder: 'API...', required: true },
        { id: 'connLkSecret', label: 'API secret', type: 'password', placeholder: 'API secret', required: true }
      ],
      build: function (get) { return { token: get('connToken'), url: get('connLkUrl'), api_key: get('connLkKey'), api_secret: get('connLkSecret') }; },
      clear: ['connLkUrl', 'connLkKey', 'connLkSecret']
    },
    wabridge: {
      label: 'Wabridge (WhatsApp)', endpoint: '/api/setup/wabridge',
      note: 'Wabridge key route: POST /api/setup/wabridge. Requires App Key, Auth Key and Device ID.',
      fields: [
        { id: 'connWbApp', label: 'App Key', type: 'text', placeholder: 'App key', required: true },
        { id: 'connWbAuth', label: 'Auth Key', type: 'password', placeholder: 'Auth key', required: true },
        { id: 'connWbDevice', label: 'Device ID', type: 'text', placeholder: 'Device ID', required: true },
        { id: 'connWbTemplate', label: 'Template ID (optional)', type: 'text', placeholder: 'Optional', required: false }
      ],
      build: function (get) { return { token: get('connToken'), app_key: get('connWbApp'), auth_key: get('connWbAuth'), device_id: get('connWbDevice'), template_id: get('connWbTemplate') }; },
      clear: ['connWbApp', 'connWbAuth', 'connWbDevice', 'connWbTemplate']
    }
  };
  var DEPT_NAMES = { lead_research: 'Lead research', outreach: 'Outreach', calling: 'Calling', sales: 'Sales & CRM', content: 'Content' };
  var RECOMMENDED = {
    'real-estate': ['whatsapp_cloud_api', 'wabridge', 'gmail', 'google_maps_places', 'razorpay', 'hubspot', 'exotel', 'vapi'],
    healthcare: ['whatsapp_cloud_api', 'gmail', 'exotel', 'vapi', 'google_maps_places', 'razorpay', 'hubspot'],
    education: ['whatsapp_cloud_api', 'gmail', 'razorpay', 'hubspot', 'telegram'],
    manufacturing: ['gmail', 'zoho_crm', 'hubspot', 'razorpay', 'sendgrid', 'whatsapp_cloud_api'],
    ecommerce: ['whatsapp_cloud_api', 'gmail', 'sendgrid', 'razorpay', 'stripe', 'meta_graph', 'instagram_graph', 'hubspot'],
    'marketing-agency': ['instagram_graph', 'linkedin', 'buffer', 'publer', 'canva', 'heygen', 'elevenlabs', 'google_maps_places', 'serper', 'firecrawl', 'hubspot'],
    'finance-accounting': ['gmail', 'zoho_books', 'zoho_crm', 'hubspot', 'razorpay', 'stripe', 'whatsapp_cloud_api'],
    hospitality: ['whatsapp_cloud_api', 'google_maps_places', 'razorpay', 'instagram_graph', 'gmail', 'hubspot'],
    recruitment: ['linkedin', 'gmail', 'hunter_io', 'apollo', 'telegram', 'whatsapp_cloud_api'],
    'professional-services': ['gmail', 'hubspot', 'razorpay', 'google_maps_places', 'zoho_crm', 'whatsapp_cloud_api'],
    saas: ['hubspot', 'pipedrive', 'zoho_crm', 'stripe', 'razorpay', 'resend', 'gmail', 'apollo', 'hunter_io'],
    logistics: ['whatsapp_cloud_api', 'gmail', 'google_maps_places', 'razorpay', 'zoho_crm'],
    'automotive-dealership': ['whatsapp_cloud_api', 'gmail', 'google_maps_places', 'razorpay', 'hubspot'],
    legal: ['gmail', 'zoho_crm', 'hubspot', 'whatsapp_cloud_api', 'razorpay'],
    travel: ['whatsapp_cloud_api', 'gmail', 'google_maps_places', 'razorpay', 'stripe', 'instagram_graph'],
    construction: ['whatsapp_cloud_api', 'gmail', 'google_maps_places', 'razorpay', 'zoho_crm'],
    fmcg: ['whatsapp_cloud_api', 'gmail', 'sendgrid', 'zoho_crm', 'hubspot', 'razorpay'],
    'media-entertainment': ['instagram_graph', 'youtube_data', 'linkedin', 'buffer', 'canva', 'heygen', 'elevenlabs'],
    agriculture: ['whatsapp_cloud_api', 'gmail', 'google_maps_places', 'razorpay'],
    telecom: ['whatsapp_cloud_api', 'gmail', 'sendgrid', 'razorpay', 'hubspot', 'zoho_crm'],
    'beauty-wellness': ['whatsapp_cloud_api', 'instagram_graph', 'google_maps_places', 'razorpay', 'gmail'],
    insurance: ['whatsapp_cloud_api', 'gmail', 'zoho_crm', 'hubspot', 'razorpay', 'apollo'],
    retail: ['whatsapp_cloud_api', 'instagram_graph', 'google_maps_places', 'razorpay', 'stripe', 'gmail'],
    events: ['whatsapp_cloud_api', 'gmail', 'instagram_graph', 'razorpay', 'google_maps_places'],
    nonprofit: ['gmail', 'whatsapp_cloud_api', 'sendgrid', 'razorpay'],
    'search-visibility-agency': ['serper', 'firecrawl', 'google_maps_places', 'hubspot', 'gmail'],
    'energy-utilities': ['whatsapp_cloud_api', 'gmail', 'zoho_crm', 'razorpay', 'hubspot']
  };

  function statusOf(it) {
    if (it && it.connected) return { label: 'Connected', cls: 'green' };
    if (it && it.implemented) return { label: 'Key needed', cls: 'gold' };
    return { label: 'Not configured', cls: 'muted' };
  }
  function chip(it) {
    var s = statusOf(it);
    return '<span class="res-chip ' + s.cls + '">' + s.label + '</span>';
  }
  function itemsList(data) {
    if (!data) return [];
    if (Array.isArray(data.integrations)) return data.integrations;
    if (Array.isArray(data)) return data;
    return [];
  }
  function renderSummary() {
    var connected = state.items.filter(function (x) { return statusOf(x).label === 'Connected'; }).length;
    var needed = state.items.filter(function (x) { return statusOf(x).label === 'Key needed'; }).length;
    var unconfigured = state.items.filter(function (x) { return statusOf(x).label === 'Not configured'; }).length;
    R.$('#connKpiConnected').textContent = state.catalogOk ? String(connected) : '—';
    R.$('#connKpiNeeded').textContent = state.catalogOk ? String(needed) : '—';
    R.$('#connKpiUnconfigured').textContent = state.catalogOk ? String(unconfigured) : '—';
  }
  function renderCatalog() {
    var box = R.$('#connList');
    var src = R.$('#connSource');
    if (!state.catalogOk) {
      R.setSource(src, false, 'Catalog unavailable');
      box.innerHTML = R.errorBox('Connector catalog did not answer', 'GET /api/integrations failed. No connector status is invented.');
      renderSummary();
      return;
    }
    R.setSource(src, true, 'Live API · ' + state.items.length + ' connector' + (state.items.length === 1 ? '' : 's'));
    renderSummary();
    if (!state.items.length) { box.innerHTML = '<div class="res-listing-skel">Catalog is empty in the backend.</div>'; return; }
    var groups = {};
    state.items.forEach(function (it) {
      var d = it.department || 'other';
      (groups[d] = groups[d] || []).push(it);
    });
    var order = ['lead_research', 'outreach', 'calling', 'sales', 'content', 'other'];
    Object.keys(groups).forEach(function (k) { if (order.indexOf(k) < 0) order.push(k); });
    box.innerHTML = order.map(function (dept) {
      var arr = groups[dept];
      if (!arr || !arr.length) return '';
      return '<h4 class="conn-group-title">' + R.esc(DEPT_NAMES[dept] || dept) + ' · ' + arr.length + '</h4><div class="conn-list">' +
        arr.map(function (it) {
          var detail = String(it.kind || 'connector') + (it.website ? ' · ' + it.website : '') + (it.implemented ? ' · adapter ready' : ' · no adapter yet');
          return '<div class="conn-item" data-connector="' + R.esc(it.key || it.name) + '" data-status="' + R.esc(statusOf(it).label) + '"><div class="conn-item-info"><b>' + R.esc(it.name || it.key) + '</b><span>' + R.esc(detail) + '</span></div>' + chip(it) + '</div>';
        }).join('') + '</div>';
    }).join('');
  }
  function renderRecommendations() {
    var box = R.$('#connRecommended');
    if (!state.catalogOk) { box.innerHTML = R.errorBox('Recommendations need catalog', 'Status and names come from /api/integrations.'); return; }
    var keys = RECOMMENDED[state.selectedIndustry] || RECOMMENDED['real-estate'];
    var byKey = {};
    state.items.forEach(function (it) { byKey[it.key] = it; });
    var list = keys.map(function (k) { return byKey[k]; }).filter(Boolean);
    if (!list.length) { box.innerHTML = '<div class="res-listing-skel">No recommended connector from the live catalog for this industry.</div>'; return; }
    box.innerHTML = list.map(function (it) {
      return '<div class="conn-rec"><div class="conn-rec-top"><b>' + R.esc(it.name || it.key) + '</b>' + chip(it) + '</div><p>' + R.esc(DEPT_NAMES[it.department] || it.department || 'connector') + ' · ' + R.esc(it.kind || 'connector') + '</p></div>';
    }).join('');
  }
  function renderIndustryOptions() {
    var sel = R.$('#connIndustry');
    if (!sel) return;
    var opts = state.industries.length ? state.industries : [{ slug: 'real-estate', name: 'Real Estate' }];
    if (!opts.some(function (x) { return x.slug === state.selectedIndustry; })) state.selectedIndustry = opts[0].slug;
    sel.innerHTML = opts.map(function (x) {
      return '<option value="' + R.esc(x.slug) + '"' + (x.slug === state.selectedIndustry ? ' selected' : '') + '>' + R.esc(x.name || x.slug) + '</option>';
    }).join('');
    sel.value = state.selectedIndustry;
  }
  function loadIndustries() {
    return Promise.allSettled([R.api('/api/industries'), R.api('/api/bootstrap')]).then(function (res) {
      var data = res[0].status === 'fulfilled' ? res[0].value : null;
      var list = Array.isArray(data) ? data : (data && Array.isArray(data.industries) ? data.industries : []);
      state.industries = list.filter(function (x) { return x && x.slug; });
      var params = new URLSearchParams(location.search);
      var wanted = params.get('industry') || '';
      if (!wanted && res[1].status === 'fulfilled' && res[1].value && res[1].value.company) {
        wanted = String(res[1].value.company.pack_key || '').replace(/_/g, '-');
      }
      if (wanted) state.selectedIndustry = wanted;
      renderIndustryOptions(); renderRecommendations();
    });
  }
  function renderKeyFields() {
    var routeKey = R.$('#connSelect').value;
    var route = KEY_ROUTES[routeKey] || KEY_ROUTES.gemini;
    var tokenVal = R.$('#connToken') ? R.$('#connToken').value : '';
    R.$('#connFields').innerHTML = route.fields.map(function (f) {
      return '<div class="res-field" style="margin-top:10px"><label for="' + f.id + '">' + R.esc(f.label) + '</label><input class="res-input" id="' + f.id + '" type="' + f.type + '" autocomplete="off" placeholder="' + R.esc(f.placeholder || '') + '"' + (f.required ? ' required' : '') + '></div>';
    }).join('');
    if (R.$('#connToken')) R.$('#connToken').value = tokenVal;
    R.$('#connRouteNote').textContent = route.note;
    R.$('#connError').classList.remove('show');
    R.$('#connSuccess').classList.remove('show');
  }
  function submitKey(ev) {
    if (ev) ev.preventDefault();
    var routeKey = R.$('#connSelect').value;
    var route = KEY_ROUTES[routeKey] || KEY_ROUTES.gemini;
    var err = R.$('#connError'); var ok = R.$('#connSuccess');
    err.classList.remove('show'); ok.classList.remove('show');
    var get = function (id) { var el = document.getElementById(id); return el ? String(el.value || '').trim() : ''; };
    if (!get('connToken')) { err.textContent = 'Server setup code is required (from the secure /setup link).'; err.classList.add('show'); return; }
    for (var i = 0; i < route.fields.length; i++) {
      if (route.fields[i].required && !get(route.fields[i].id)) { err.textContent = route.fields[i].label + ' is required.'; err.classList.add('show'); return; }
    }
    var btn = R.$('#connSubmit'); btn.disabled = true; var old = btn.textContent; btn.textContent = 'Saving on server…';
    fetch(route.endpoint, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' }, body: JSON.stringify(route.build(get)) })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { return { ok: r.ok, status: r.status, data: d }; }); })
      .then(function (res) {
        if (!res.ok) throw new Error((res.data && (res.data.detail || res.data.message)) || ('HTTP ' + res.status));
        ok.textContent = 'Saved on server. Key cleared from this form; connector status will refresh from /api/integrations.';
        ok.classList.add('show');
        route.clear.forEach(function (id) { var el = document.getElementById(id); if (el) el.value = ''; });
        var tokenEl = R.$('#connToken'); if (tokenEl) tokenEl.value = '';
        R.toast('Connector key saved on server');
        loadCatalog();
      })
      .catch(function (e) { err.textContent = e && e.message ? e.message : 'Could not save key'; err.classList.add('show'); })
      .then(function () { btn.disabled = false; btn.textContent = old; });
  }
  function loadCatalog() {
    return R.api('/api/integrations').then(function (data) {
      state.items = itemsList(data);
      state.catalogOk = true;
      renderCatalog(); renderRecommendations();
    }).catch(function () {
      state.items = []; state.catalogOk = false;
      renderCatalog(); renderRecommendations();
    });
  }
  function init() {
    var tokenParam = new URLSearchParams(location.search).get('t');
    if (tokenParam && R.$('#connToken')) R.$('#connToken').value = tokenParam;
    var sel = R.$('#connSelect');
    if (sel) sel.addEventListener('change', renderKeyFields);
    var form = R.$('#connForm');
    if (form) form.addEventListener('submit', submitKey);
    var ind = R.$('#connIndustry');
    if (ind) ind.addEventListener('change', function () { state.selectedIndustry = ind.value; renderRecommendations(); });
    renderKeyFields();
    loadIndustries();
    loadCatalog();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
