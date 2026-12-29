/* Onboarding wizard (FE-PROD-03 / FE-PROD-09 / FE-PROD-14 / FE-PROD-16).
   Talks to these backend routes:
     GET  /api/industries            -> [{ slug, name, summary }]
     POST /api/onboarding/preview    -> { industry, departments:[{slug,name,headcount_hint,roles:[...]}], capabilities:[] }
     POST /api/auth/login            -> { token }
     POST /api/auth/register         -> { token, tenant_id }
     GET  /api/me                    -> { id, email, name, tenant_id }
     POST /api/auth/logout           -> { ok, revoked }
     POST /api/tenants/me/onboarding/activate -> saves the signed-in tenant's office
   Activation and auth are same-origin /api/*; token is stored only in this origin's storage. */
(function () {
  'use strict';

  var STEPS = ['Industry', 'Business', 'Kaam', 'Team', 'Preview'];
  var HERO = [
    {
      title: 'Apni <span>industry</span> chuno',
      sub: 'Isi se aapke departments, agents aur office ka look decide hota hai. List live backend se aa rahi hai.'
    },
    {
      title: 'Apne business ka <span>naam</span> batao',
      sub: 'Sirf organisation ya company ka naam zaroori hai. Brand aur WhatsApp number optional hain, khaali chhod sakte ho.'
    },
    {
      title: 'Aapka <span>kaam</span> kaisa hai?',
      sub: 'Category aur activities optional hain. Skip karoge to industry ka default category aur sabhi standard activities use honge.'
    },
    {
      title: 'Aapki <span>team</span> aur tools',
      sub: 'Kitne log hain aur kaunse tools use karte hain, dono optional. Skip par team size 1 aur koi tool nahi maan liya jayega.'
    },
    {
      title: 'Aapka AI office <span>preview</span>',
      sub: 'Ye wahi hai jo aapne chuna. Neeche is industry ke standard departments bhi hain, jo backend preview se aa rahe hain.'
    }
  ];
  var ACTIVATION_GENERIC_ERROR = 'Activation request fail hui \u2014 aapki details save nahi hui. Dobara try karo.';
  var AUTH_TOKEN_KEYS = ['api_token', 'token', 'access_token', 'auth_token'];

  /* FE-PROD-11: link se aaya ?pack=<slug> sirf tab apply hota hai jab wahi slug /api/industries list me ho. */
  function readRequestedPack() {
    try {
      var m = /[?&]pack=([^&#]*)/.exec(String(window.location.search || ''));
      var slug = m ? decodeURIComponent(m[1].replace(/\+/g, ' ')).trim().toLowerCase() : '';
      return /^[a-z0-9][a-z0-9_-]{0,63}$/.test(slug) ? slug : '';
    } catch (e) { return ''; }
  }
  var REQUESTED_PACK = readRequestedPack();

  var state = {
    step: 0,
    maxStep: 0,
    industries: [],
    industriesStatus: 'loading',
    industriesError: '',
    query: '',
    industry: null,
    packPreset: '',
    otherName: '',
    company: '',
    brand: '',
    whatsapp: '',
    category: '',
    categoryEdited: false,
    activities: '',
    teamSize: '1',
    tools: '',
    dept: null,
    activating: false,
    notice: '',
    activation: null,
    auth: {
      visible: false,
      mode: 'login',
      email: '',
      password: '',
      name: '',
      company: '',
      busy: false,
      error: '',
      session: null
    }
  };

  function $(id) { return document.getElementById(id); }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function normalizeSpace(s) { return String(s == null ? '' : s).replace(/\s+/g, ' ').trim(); }

  function activationErrorData(data) {
    var d = data && data.detail !== undefined ? data.detail : data;
    var msgs = [], fields = [];
    if (typeof d === 'string') msgs.push(d);
    else if (Array.isArray(d)) {
      d.forEach(function (item) {
        if (typeof item === 'string') { msgs.push(item); return; }
        if (!item || typeof item !== 'object') return;
        var msg = String(item.msg || item.message || '').trim();
        if (msg) msgs.push(msg);
        if (Array.isArray(item.loc)) fields.push(item.loc.join('.'));
      });
    } else if (d && typeof d === 'object') {
      if (typeof d.message === 'string') msgs.push(d.message);
      if (typeof d.msg === 'string') msgs.push(d.msg);
    }
    return { text: msgs.join('; ').trim(), fields: fields.join(' ').toLowerCase() };
  }

  function activationErrorMessage(status, data) {
    var e = activationErrorData(data), low = e.text.toLowerCase(), fields = e.fields;
    if (status === 401) return 'Activate karne ke liye pehle login karo \u2014 aapki details save nahi hui.';
    if (status === 403) {
      if (low.indexOf('demo tenant') >= 0) return 'Demo tenant activate nahi ho sakta \u2014 apna real account banao. Aapki details save nahi hui.';
      if (low.indexOf('another tenant') >= 0) return 'Ye activation aapke account ke liye nahi hai \u2014 aapki details save nahi hui.';
      return 'Aapko ye office activate karne ki permission nahi hai \u2014 aapki details save nahi hui.';
    }
    if (status === 404) {
      if (low.indexOf('unknown pack') >= 0) return 'Chuni hui industry backend me nahi mili \u2014 Peeche jaake doosri industry chuno aur dobara try karo. Aapki details save nahi hui.';
      return 'Activation ke liye zaroori record nahi mila \u2014 aapki details save nahi hui. Dobara try karo.';
    }
    if (status === 422) {
      if (fields.indexOf('whatsapp_number') >= 0 || low.indexOf('whatsapp') >= 0) return 'WhatsApp number sahi format me daalo (jaise +91 98765 43210) \u2014 aapki details save nahi hui.';
      if (fields.indexOf('organization_name') >= 0 || low.indexOf('organization_name') >= 0) return 'Company/organisation ka naam zaroori hai \u2014 aapki details save nahi hui.';
      if (fields.indexOf('team_size') >= 0 || fields.indexOf('broker_count') >= 0 || low.indexOf('team_size') >= 0 || low.indexOf('broker_count') >= 0) return 'Team size 1 se kam nahi ho sakta \u2014 aapki details save nahi hui.';
      if (fields.indexOf('industry') >= 0 || fields.indexOf('pack_key') >= 0 || low.indexOf('pack') >= 0 || low.indexOf('industry') >= 0) return 'Chuni hui industry backend me nahi mili \u2014 Peeche jaake doosri industry chuno aur dobara try karo.';
      return 'Kuch details backend validation me pass nahi hui' + (e.text ? ' (' + e.text + ')' : '') + ' \u2014 aapki details save nahi hui.';
    }
    return ACTIVATION_GENERIC_ERROR;
  }

  function readActivationToken() {
    function clean(v) { v = String(v == null ? '' : v).trim(); return v ? v.replace(/^Bearer\s+/i, '') : ''; }
    try {
      if (window && typeof window.apiToken === 'function') {
        var got = window.apiToken();
        if (got && typeof got.then === 'function') return got.then(clean, function () { return ''; });
        return Promise.resolve(clean(got));
      }
    } catch (e) {}
    try {
      var keys = ['api_token', 'token', 'access_token', 'auth_token'];
      for (var i = 0; i < keys.length; i++) {
        var v = localStorage.getItem(keys[i]) || sessionStorage.getItem(keys[i]);
        if (v) return Promise.resolve(clean(v));
      }
    } catch (e2) {}
    return Promise.resolve('');
  }

  function saveAuthToken(token) {
    var clean = String(token == null ? '' : token).trim().replace(/^Bearer\s+/i, '');
    if (!clean) return false;
    try { localStorage.setItem('api_token', clean); return true; } catch (e) {}
    try { sessionStorage.setItem('api_token', clean); return true; } catch (e2) {}
    return false;
  }

  function clearAuthTokens() {
    try {
      for (var i = 0; i < AUTH_TOKEN_KEYS.length; i++) {
        localStorage.removeItem(AUTH_TOKEN_KEYS[i]);
        sessionStorage.removeItem(AUTH_TOKEN_KEYS[i]);
      }
    } catch (e) {}
  }

  function authErrorMessage(status, data, mode) {
    var e = activationErrorData(data), low = e.text.toLowerCase();
    if (mode === 'login') {
      if (status === 401) return 'Email ya password galat.';
      if (status === 422) return 'Email ya password sahi format me daalo.';
      return 'Login nahi ho paya \u2014 internet check karke dobara try karo.';
    }
    if (status === 409) return 'Ye email pehle se registered hai \u2014 login karo.';
    if (status === 400) {
      if (low.indexOf('unknown industry') >= 0) return 'Chuni hui industry register ke liye valid nahi \u2014 Peeche jaake listed industry chuno.';
      return 'Register request valid nahi hai \u2014 details check karo.';
    }
    if (status === 422) return 'Register details validation me pass nahi hui \u2014 email, password aur company check karo.';
    return 'Account nahi ban paya \u2014 internet check karke dobara try karo.';
  }

  function authRequest(path, payload) {
    return fetch(path, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json', 'Content-Type': 'application/json' },
      body: JSON.stringify(payload || {})
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) {
        return { ok: res.ok, status: res.status, data: data };
      });
    });
  }

  function restoreAuthSession() {
    readActivationToken().then(function (token) {
      if (!token) return null;
      return fetch('/api/me', {
        method: 'GET',
        credentials: 'same-origin',
        headers: { 'Accept': 'application/json', 'Authorization': 'Bearer ' + token }
      }).then(function (res) {
        if (!res.ok) { if (res.status === 401) clearAuthTokens(); return null; }
        return res.json().catch(function () { return null; });
      });
    }).then(function (me) {
      if (me && me.email) {
        state.auth.session = { email: me.email, name: normalizeSpace(me.name), tenantId: (typeof me.tenant_id === 'number' ? me.tenant_id : null) };
        if (state.step === 4) renderAll({ focus: false, noScroll: true });
      }
    }).catch(function () {});
  }

  function openAuthPanel(mode) {
    var a = state.auth;
    a.visible = true;
    a.mode = mode === 'register' ? 'register' : 'login';
    a.busy = false;
    a.error = '';
    if (!a.company) a.company = normalizeSpace(state.company);
  }

  function authSessionHtml() {
    var s = state.auth.session;
    if (!s || !s.email) return '';
    return '<div class="auth-session" role="status"><span><span aria-hidden="true">\u2713</span> Logged in as <b>' + esc(s.email) + '</b></span><button type="button" data-action="auth-logout" ' + (state.auth.busy ? 'disabled' : '') + '>' + (state.auth.busy ? 'Logout...' : 'Logout') + '</button></div>';
  }

  function authPanelHtml() {
    var a = state.auth;
    var reg = a.mode === 'register';
    var industry = state.industry && state.industry.slug && state.industry.slug !== '__other__' ? state.industry.slug : '';
    var html = '<section class="auth-panel" aria-labelledby="obAuthH">';
    html += '<h2 id="obAuthH">' + (reg ? 'Naya account banao' : 'Activate karne ke liye login karo') + '</h2>';
    html += '<p class="auth-sub">' + (reg ? 'Register karte hi activation apne aap chalega.' : 'Login karte hi activation apne aap chalega.') + '</p>';
    html += '<form id="obAuthForm" data-auth-form="' + (reg ? 'register' : 'login') + '" novalidate>';
    html += '<div class="field"><label for="obAuthEmail"><span>Email</span><span class="req">Zaroori</span></label><input class="input" id="obAuthEmail" name="email" type="email" inputmode="email" autocomplete="username" maxlength="254" placeholder="aap@company.com" value="' + esc(a.email) + '" data-auth-field="email"/></div>';
    html += '<div class="field"><label for="obAuthPassword"><span>Password</span><span class="req">Zaroori</span></label><input class="input" id="obAuthPassword" name="password" type="password" autocomplete="' + (reg ? 'new-password' : 'current-password') + '" placeholder="' + (reg ? 'Naya password' : 'Aapka password') + '" value="' + esc(a.password) + '" data-auth-field="password"/></div>';
    if (reg) {
      html += '<div class="field"><label for="obAuthName"><span>Aapka naam</span><span class="opt">Optional</span></label><input class="input" id="obAuthName" name="name" type="text" autocomplete="name" maxlength="120" placeholder="Aapka naam" value="' + esc(a.name) + '" data-auth-field="name"/></div>';
      html += '<div class="field"><label for="obAuthCompany"><span>Company / organisation name</span><span class="req">Zaroori</span></label><input class="input" id="obAuthCompany" name="company" type="text" autocomplete="organization" maxlength="120" placeholder="Company ka naam" value="' + esc(a.company) + '" data-auth-field="company"/></div>';
      html += '<div class="field"><label for="obAuthIndustry"><span>Industry</span><span class="req">Zaroori</span></label><input class="input" id="obAuthIndustry" name="industry" type="text" readonly value="' + esc(industry || 'Other (listed nahi)') + '"/><div class="hint">' + (industry ? 'Account isi industry ke saath banega: <b>' + esc(industry) + '</b>.' : 'Custom Other industry se naya account nahi ban sakta \u2014 <b>Peeche</b> jaake list me se koi industry chuno.') + '</div></div>';
    }
    if (a.error) html += '<div class="auth-error" id="obAuthError" role="alert" tabindex="-1">' + esc(a.error) + '</div>';
    html += '<button type="submit" class="btn primary auth-submit" id="obAuthSubmit" ' + (a.busy ? 'disabled' : '') + '>' + (a.busy ? (reg ? 'Account ban raha hai...' : 'Logging in...') : (reg ? 'Account banao aur Activate karo' : 'Login aur Activate karo')) + '</button>';
    html += '</form>';
    html += '<div class="auth-switch">' + (reg ? 'Pehle se account hai?' : 'Naya account chahiye?') + ' <button type="button" data-action="auth-mode" data-mode="' + (reg ? 'login' : 'register') + '" ' + (a.busy ? 'disabled' : '') + '>' + (reg ? 'Login karo' : 'Naya account banao') + '</button></div>';
    html += '<p class="auth-note">Token sirf isi site (same-origin) ke liye browser me save hota hai; password save nahi hota. Bina login koi &quot;saved&quot; claim nahi.</p>';
    html += '</section>';
    return html;
  }

  function focusAuthError() {
    var n = $('obAuthError');
    if (!n) return;
    try { n.focus({ preventScroll: true }); } catch (e) { try { n.focus(); } catch (e2) {} }
    if (n.scrollIntoView) n.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }

  function activationSummaryHtml(res) {
    var d = res || {}, t = d.tenant || {};
    var tenantName = normalizeSpace(t.name || d.name) || normalizeSpace(state.company) || 'Aapka office';
    var packName = (d.pack && (d.pack.name || d.pack.key)) || d.pack_key || '';
    var depts = typeof d.departments_seeded === 'number' ? d.departments_seeded : (Array.isArray(d.departments) ? d.departments.length : 0);
    var agents = typeof d.agents_seeded === 'number' ? d.agents_seeded : 0;
    var total = typeof d.agents_total === 'number' ? d.agents_total : agents;
    var title = d.status === 'already_active' ? 'Office pehle se active hai' : 'Office activate ho gaya!';
    var body = d.status === 'already_active'
      ? esc(tenantName) + (packName ? ' \u00b7 ' + esc(packName) : '') + ' pehle se active hai. Koi naya agent duplicate nahi hua; total ' + esc(total) + ' agents hain.'
      : esc(tenantName) + (packName ? ' \u00b7 ' + esc(packName) : '') + ' activate ho gaya \u2014 ' + esc(depts) + ' departments aur ' + esc(agents) + ' agents ready. Total ' + esc(total) + ' agents.';
    return '<div class="alert ok" id="obNotice" role="status" tabindex="-1"><span class="ic" aria-hidden="true">\u2713</span><div><b>' + esc(title) + '</b><br/>' + body + '</div></div>';
  }

  function initials(name) {
    var parts = String(name || '').split(/\s+/).filter(Boolean);
    var out = '';
    for (var i = 0; i < parts.length && out.length < 2; i++) out += parts[i].charAt(0);
    return out.toUpperCase() || 'AI';
  }

  function titleCase(slug) {
    return String(slug || '').replace(/[-_]+/g, ' ').replace(/\b[a-z]/g, function (c) { return c.toUpperCase(); });
  }

  function parseList(text) {
    var seen = {};
    var out = [];
    String(text || '').split(/[,;\n]+/).forEach(function (part) {
      var item = normalizeSpace(part);
      if (!item) return;
      var key = item.toLowerCase();
      if (seen[key]) return;
      seen[key] = true;
      out.push(item);
    });
    return out;
  }

  function isRealEstate() {
    return !!(state.industry && state.industry.slug === 'real-estate');
  }

  function teamLabel() { return isRealEstate() ? 'Broker count' : 'Team size'; }

  function effectiveTeamSize() {
    var n = parseInt(state.teamSize, 10);
    if (!isFinite(n) || isNaN(n) || n < 1) return 1;
    if (n > 999) return 999;
    return n;
  }

  function currentIndustryName() {
    if (!state.industry) return '';
    if (state.industry.slug === '__other__') return normalizeSpace(state.otherName) || 'Other';
    return state.industry.name || titleCase(state.industry.slug);
  }

  function industrySummary() {
    if (!state.industry) return '';
    if (state.industry.slug === '__other__') {
      return 'Custom industry: backend ke industry packs me abhi nahi hai, isliye iska department preview nahi mil sakta.';
    }
    return state.industry.summary || 'Is industry ka summary backend se nahi aaya.';
  }

  function defaultCategory() { return currentIndustryName() || 'Other'; }

  function effectiveCategory() {
    var c = normalizeSpace(state.category);
    return c || defaultCategory();
  }

  function categoryIsDefault() { return normalizeSpace(state.category) === '' || normalizeSpace(state.category) === defaultCategory(); }

  function canContinue(step) {
    if (step === 0) {
      if (!state.industry) return false;
      if (state.industry.slug === '__other__') return normalizeSpace(state.otherName).length >= 2;
      return true;
    }
    if (step === 1) {
      var n = normalizeSpace(state.company);
      return n.length >= 2 && n.length <= 120;
    }
    return true;
  }

  // ---------------------------------------------------------------- top: hero + progress

  function renderTop() {
    var top = $('obTop');
    if (!top) return;
    var s = state.step;
    var h = HERO[s] || HERO[0];
    var pct = Math.round(((s + 1) / STEPS.length) * 100);
    var stepsHtml = STEPS.map(function (label, i) {
      var cls = i === s ? 'on' : (i !== s && i <= state.maxStep ? 'seen' : '');
      var clickable = cls === 'seen' && (i < s || canContinue(s));
      var attrs = 'type="button" aria-label="Step ' + (i + 1) + ': ' + esc(label) + (i === s ? ' (abhi yahan ho)' : (cls === 'seen' ? ' (dekh liya)' : '')) + '"';
      if (i === s) attrs += ' aria-current="step"';
      if (clickable) attrs += ' data-goto="' + i + '"';
      else attrs += ' disabled';
      return '<li class="' + cls + '"><button ' + attrs + '><i>' + (cls === 'seen' ? '&#10003;' : (i + 1)) + '</i><span>' + esc(label) + '</span></button></li>';
    }).join('');
    top.innerHTML = '<div class="ob-kick">Onboarding <span class="sep" aria-hidden="true"></span> Step ' + (s + 1) + ' of ' + STEPS.length + '</div>'
      + '<div class="ob-hero"><h1>' + h.title + '</h1><p>' + h.sub + '</p></div>'
      + '<div class="ob-bar" role="progressbar" aria-valuemin="1" aria-valuemax="' + STEPS.length + '" aria-valuenow="' + (s + 1) + '" aria-label="Onboarding progress"><i style="width:' + pct + '%"></i></div>'
      + '<ol class="ob-steps" aria-label="Onboarding steps">' + stepsHtml + '</ol>';
  }

  // ---------------------------------------------------------------- step 1: industry picker

  function industryAreaHtml() {
    if (state.industriesStatus === 'loading') {
      return '<div class="state"><span class="spinner" aria-hidden="true"></span><span>Industry list load ho rahi hai...</span></div>';
    }
    if (state.industriesStatus === 'error') {
      return '<div class="state err"><b>Industry list load nahi hui.</b> ' + esc(state.industriesError || 'Network error')
        + '<br/><button type="button" data-action="retry-industries">Dobara try karo</button></div>';
    }
    var q = String(state.query || '').trim().toLowerCase();
    var list = state.industries.filter(function (it) {
      if (!q) return true;
      return (it.name + ' ' + it.slug + ' ' + (it.summary || '')).toLowerCase().indexOf(q) >= 0;
    });
    var selectedSlug = state.industry && state.industry.slug;
    var countText = q ? (list.length + (list.length === 1 ? ' match' : ' matches')) : (state.industries.length + ' industries');
    var html = '<div class="ind-meta"><span id="indCount" aria-live="polite">' + countText + '</span><span>Tap karke select karo</span></div>';
    if (!state.industries.length) {
      html += '<div class="state" style="margin-bottom:10px">Abhi backend se koi industry list nahi aayi.</div>';
    } else if (!list.length) {
      html += '<div class="state" style="margin-bottom:10px"><b>Koi industry match nahi.</b> Doosra naam try karo ya neeche Other chuno.</div>';
    }
    html += '<div class="ind-grid">' + list.map(function (it) {
      var name = it.name || titleCase(it.slug);
      var sel = selectedSlug === it.slug;
      return '<button type="button" class="ind-card" data-slug="' + esc(it.slug) + '" aria-pressed="' + (sel ? 'true' : 'false') + '">'
        + '<span class="ini" aria-hidden="true">' + esc(initials(name)) + '</span>'
        + '<h3>' + esc(name) + '</h3>'
        + '<p>' + esc(it.summary || 'Apna AI office aur live team.') + '</p>'
        + '<span class="tick" aria-hidden="true">&#10003;</span></button>';
    }).join('');
    var otherSel = selectedSlug === '__other__';
    html += '<button type="button" class="ind-card other" data-slug="__other__" aria-pressed="' + (otherSel ? 'true' : 'false') + '">'
      + '<span class="ini" aria-hidden="true">+</span><h3>Other</h3>'
      + '<p>Apni industry list me nahi mili? Yahan naam likho aur aage badho.</p>'
      + '<span class="tick" aria-hidden="true">&#10003;</span></button></div>';
    if (otherSel) {
      html += '<div class="other-box"><div class="field"><label for="fOther"><span>Apni industry ka naam</span><span class="req">Zaroori</span></label>'
        + '<input class="input" id="fOther" type="text" data-field="otherName" maxlength="80" autocomplete="off" placeholder="Jaise: Pet care, Astrology, Sports academy" value="' + esc(state.otherName) + '" aria-describedby="otherHint"/>'
        + '<div class="hint" id="otherHint">Kam se kam 2 letters. Backend me is industry ka pack abhi nahi hai, isliye departments preview nahi milega.</div></div></div>';
    }
    return html;
  }

  function paintIndustries() {
    if (state.step !== 0) return;
    var area = $('indArea');
    if (!area) return;
    area.innerHTML = industryAreaHtml();
  }

  function stepZeroHtml() {
    return '<section aria-label="Industry chuno">'
      + '<label class="search" for="indSearch">'
      + '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>'
      + '<input id="indSearch" type="search" data-field="query" placeholder="Industry dhundo - jaise clinic, retail, legal" autocomplete="off" aria-label="Search industry" value="' + esc(state.query) + '"/>'
      + '</label><div id="indArea"></div></section>';
  }

  // ---------------------------------------------------------------- steps 2-4: optional form

  function businessHtml() {
    var presetBanner = state.packPreset
      ? '<div class="opt-banner"><span aria-hidden="true">&#10003;</span><span>Industry pehle se chuni hai: <b>' + esc(currentIndustryName()) + '</b>. Badalna ho to <b>Peeche</b> jaake doosri card chuno.</span></div>'
      : '';
    return '<section class="panel" aria-label="Business details">'
      + presetBanner
      + '<div class="field"><label for="fCompany"><span>Organisation / company name</span><span class="req">Zaroori</span></label>'
      + '<input class="input" id="fCompany" name="organization" type="text" data-field="company" maxlength="120" autocomplete="organization" placeholder="Jaise: Sharma Estate Agency" value="' + esc(state.company) + '" aria-required="true" aria-describedby="companyHint"/>'
      + '<div class="hint" id="companyHint">Kam se kam 2 letters. Baaki sab fields optional hain &mdash; aap khaali chhod sakte ho.</div></div>'
      + '<div class="field"><label for="fBrand"><span>Brand name</span><span class="opt">Optional</span></label>'
      + '<input class="input" id="fBrand" name="brand" type="text" data-field="brand" maxlength="120" autocomplete="off" placeholder="Khaali chhodo to company ka naam hi brand banega" value="' + esc(state.brand) + '"/>'
      + '<div class="hint">Default: <b>aapka company name</b>.</div></div>'
      + '<div class="field"><label for="fWhats"><span>WhatsApp number</span><span class="opt">Optional</span></label>'
      + '<input class="input" id="fWhats" name="whatsapp" type="tel" inputmode="tel" data-field="whatsapp" maxlength="20" autocomplete="tel" placeholder="Jaise: +91 98xxxxxx" value="' + esc(state.whatsapp) + '"/>'
      + '<div class="hint">Khaali chhodo to baad me settings se add kar sakte ho.</div></div>'
      + '</section>';
  }

  function workHtml() {
    return '<section class="panel" aria-label="Kaam ki details">'
      + '<div class="opt-banner"><span aria-hidden="true">&#9998;</span><span>Ye step optional hai. Kuch bharo ya <b>Skip</b> karo &mdash; default use ho jayega.</span></div>'
      + '<div class="field"><label for="fCategory"><span>Business category</span><span class="opt">Optional</span></label>'
      + '<input class="input" id="fCategory" type="text" data-field="category" maxlength="80" autocomplete="off" placeholder="' + esc(defaultCategory()) + '" value="' + esc(effectiveCategory()) + '"/>'
      + '<div class="hint">Default: <b>' + esc(defaultCategory()) + '</b>. Skip karoge to yahi rahega.</div></div>'
      + '<div class="field"><label for="fActivities"><span>Activities / kaam</span><span class="opt">Optional</span></label>'
      + '<textarea class="textarea" id="fActivities" data-field="activities" maxlength="500" placeholder="Jaise: lead follow-up, site visit booking, WhatsApp replies">' + esc(state.activities) + '</textarea>'
      + '<div class="hint">Comma ya nayi line se alag karo. Khaali chhodo to default: <b>sabhi standard activities</b>.</div></div>'
      + '</section>';
  }

  function teamHtml() {
    var real = isRealEstate();
    var hint = real ? 'Aapke paas kitne brokers hain? Default 1.' : 'Aapki team me kitne log hain? Default 1.';
    return '<section class="panel" aria-label="Team aur tools">'
      + '<div class="opt-banner"><span aria-hidden="true">&#9998;</span><span>Ye step optional hai. Kuch bharo ya <b>Skip</b> karo &mdash; default use ho jayega.</span></div>'
      + '<div class="field"><label for="fTeam"><span>' + esc(teamLabel()) + '</span><span class="opt">Optional</span></label>'
      + '<input class="input num" id="fTeam" type="number" inputmode="numeric" min="1" max="999" step="1" data-field="teamSize" value="' + esc(state.teamSize === '' ? '1' : state.teamSize) + '"/>'
      + '<div class="hint">' + esc(hint) + ' Skip karoge to <b>1</b> maan liya jayega.</div></div>'
      + '<div class="field"><label for="fTools"><span>Tools jo aap use karte ho</span><span class="opt">Optional</span></label>'
      + '<input class="input" id="fTools" type="text" data-field="tools" maxlength="200" autocomplete="off" placeholder="Jaise: WhatsApp, Excel, HubSpot, Tally" value="' + esc(state.tools) + '"/>'
      + '<div class="hint">Comma se alag karo. Khaali chhodo to default: <b>koi tool nahi</b> (baad me connect kar sakte ho).</div></div>'
      + '</section>';
  }

  // ---------------------------------------------------------------- step 5: preview

  function summaryRowsHtml() {
    var org = normalizeSpace(state.company);
    var brand = normalizeSpace(state.brand);
    var rows = [];
    rows.push('<div class="row"><dt>Company</dt><dd>' + (org ? esc(org) : '&mdash;') + '</dd></div>');
    rows.push('<div class="row"><dt>Brand</dt><dd>' + esc(brand || org || 'Company name') + (brand ? '' : '<span class="tag">default</span>') + '</dd></div>');
    var wa = normalizeSpace(state.whatsapp);
    if (wa) rows.push('<div class="row"><dt>WhatsApp</dt><dd>' + esc(wa) + '</dd></div>');
    rows.push('<div class="row"><dt>Category</dt><dd>' + esc(effectiveCategory()) + (categoryIsDefault() ? '<span class="tag">default</span>' : '') + '</dd></div>');
    var acts = parseList(state.activities);
    if (acts.length) {
      rows.push('<div class="row"><dt>Activities</dt><dd><div class="chips">' + acts.map(function (a) { return '<span class="chip">' + esc(a) + '</span>'; }).join('') + '</div></dd></div>');
    } else {
      rows.push('<div class="row"><dt>Activities</dt><dd>Sabhi standard activities<span class="tag">default</span></dd></div>');
    }
    var team = effectiveTeamSize();
    rows.push('<div class="row"><dt>' + esc(teamLabel()) + '</dt><dd>' + team + (team === 1 ? '<span class="tag">default</span>' : '') + '</dd></div>');
    var tools = parseList(state.tools);
    if (tools.length) {
      rows.push('<div class="row"><dt>Tools</dt><dd><div class="chips">' + tools.map(function (t) { return '<span class="chip">' + esc(t) + '</span>'; }).join('') + '</div></dd></div>');
    } else {
      rows.push('<div class="row"><dt>Tools</dt><dd>Koi tool nahi<span class="tag">default</span></dd></div>');
    }
    return rows.join('');
  }

  function deptCardHtml(d) {
    var roles = Array.isArray(d.roles) ? d.roles : [];
    var hc = (d.headcount_hint !== null && d.headcount_hint !== undefined) ? '<span class="hc">~' + esc(d.headcount_hint) + ' log</span>' : '';
    var body = roles.length
      ? '<ul class="roles">' + roles.map(function (r) {
          return '<li><b>' + esc(r.title || r.slug || 'Role') + '</b>' + (r.purpose ? '<span>' + esc(r.purpose) + '</span>' : '') + '</li>';
        }).join('') + '</ul>'
      : '<div class="hint">Is department ke liye koi role nahi bataya gaya.</div>';
    return '<article class="dept"><div class="dept-head"><h3>' + esc(d.name || d.slug || 'Department') + '</h3>' + hc + '</div>' + body + '</article>';
  }

  function deptSectionHtml() {
    var head = '<div class="sec-head"><h2 id="deptH">Is industry ke departments</h2><span>backend preview</span></div>';
    var body;
    if (!state.industry) {
      body = '<div class="state">Pehle industry chuno.</div>';
    } else if (state.industry.slug === '__other__') {
      body = '<div class="state">Other industry ke liye backend me koi pack nahi hai, isliye departments preview abhi nahi milta. Upar aapka industry naam aur summary dikh raha hai.</div>';
    } else if (!state.dept || state.dept.slug !== state.industry.slug || state.dept.status === 'loading') {
      body = '<div class="state"><span class="spinner" aria-hidden="true"></span><span>Departments backend se aa rahe hain...</span></div>';
    } else if (state.dept.status === 'error') {
      body = '<div class="state err"><b>Departments load nahi hue.</b> ' + esc(state.dept.error || 'Network error')
        + ' <br/><button type="button" data-action="retry-dept">Dobara try karo</button></div>';
    } else {
      var d = state.dept.data || {};
      var deps = Array.isArray(d.departments) ? d.departments : [];
      if (!deps.length) {
        body = '<div class="state">Backend ne is industry ke liye koi department nahi bataya.</div>';
      } else {
        var roles = 0;
        deps.forEach(function (x) { roles += (x.roles || []).length; });
        head = '<div class="sec-head"><h2 id="deptH">Is industry ke departments</h2><span>' + deps.length + (deps.length === 1 ? ' department' : ' departments') + ' &middot; ' + roles + (roles === 1 ? ' role' : ' roles') + '</span></div>';
        body = '<div class="dept-grid">' + deps.map(deptCardHtml).join('') + '</div>';
      }
    }
    return '<section class="sec" aria-labelledby="deptH">' + head + body + '</section>';
  }

  function previewHtml() {
    var name = currentIndustryName() || 'Industry';
    var summary = industrySummary();
    var html = '';
    if (state.auth.session) html += authSessionHtml();
    if (state.activation) {
      html += activationSummaryHtml(state.activation);
    } else if (state.notice) {
      html += '<div class="alert" id="obNotice" role="alert" tabindex="-1"><span class="ic" aria-hidden="true">!</span><div>' + esc(state.notice) + '</div></div>';
    }
    if (state.auth.visible && !state.activation) html += authPanelHtml();
    html += '<div class="pv-ind"><span class="ini" aria-hidden="true">' + esc(initials(name)) + '</span><div><h2>' + esc(name) + '</h2><p>' + esc(summary) + '</p></div></div>';
    html += '<section class="sec" aria-labelledby="detH"><div class="sec-head"><h2 id="detH">Aapki details</h2><span>aapke jawab aur defaults</span></div>'
      + '<div class="panel tight"><dl class="summary">' + summaryRowsHtml() + '</dl></div></section>';
    html += deptSectionHtml();
    return html;
  }

  // ---------------------------------------------------------------- render / navigation

  function renderMain() {
    var main = $('obMain');
    if (!main) return;
    if (state.step === 0) {
      main.innerHTML = stepZeroHtml();
      paintIndustries();
    } else if (state.step === 1) {
      main.innerHTML = businessHtml();
    } else if (state.step === 2) {
      main.innerHTML = workHtml();
    } else if (state.step === 3) {
      main.innerHTML = teamHtml();
    } else {
      main.innerHTML = previewHtml();
    }
  }

  function renderNav() {
    var nav = $('obNav');
    if (!nav) return;
    var s = state.step;
    var html = '';
    if (s === 0) {
      html = '<button type="button" class="btn primary" data-action="next" ' + (canContinue(0) ? '' : 'disabled') + '>Aage badho &rarr;</button>';
    } else if (s === 1) {
      html = '<button type="button" class="btn ghost" data-action="back">&larr; Peeche</button>'
        + '<button type="button" class="btn primary" data-action="next" ' + (canContinue(1) ? '' : 'disabled') + '>Aage badho &rarr;</button>';
    } else if (s === 2 || s === 3) {
      html = '<button type="button" class="btn ghost" data-action="back">&larr; Peeche</button>'
        + '<button type="button" class="btn skip" data-action="skip">Skip</button>'
        + '<button type="button" class="btn primary" data-action="next">Aage badho &rarr;</button>';
    } else {
      var actDone = !!state.activation;
      var actLabel = state.activating ? 'Activate ho raha hai...' : (actDone ? (state.activation.status === 'already_active' ? 'Already active' : 'Activated \u2713') : 'Activate karo');
      html = '<button type="button" class="btn ghost" data-action="back" ' + ((state.activating || state.auth.busy) ? 'disabled' : '') + '>&larr; Peeche</button>'
        + '<button type="button" class="btn primary" data-action="activate" ' + ((state.activating || state.auth.busy || actDone) ? 'disabled' : '') + '>' + actLabel + '</button>';
    }
    nav.innerHTML = html;
  }

  function updateChrome() {
    renderTop();
    renderNav();
  }

  function renderAll(opts) {
    opts = opts || {};
    renderTop();
    renderMain();
    renderNav();
    if (opts.focus !== false) {
      var main = $('obMain');
      if (main) { try { main.focus({ preventScroll: true }); } catch (e) { try { main.focus(); } catch (e2) {} } }
    }
    if (!opts.noScroll) window.scrollTo(0, 0);
    ensureDepartments();
  }

  function goTo(n) {
    if (n < 0 || n >= STEPS.length || n === state.step) return;
    if (state.activating || state.auth.busy) return;
    if (n > state.step && !canContinue(state.step)) return;
    state.notice = '';
    state.activation = null;
    state.auth.visible = false;
    state.auth.error = '';
    state.step = n;
    if (n > state.maxStep) state.maxStep = n;
    renderAll();
  }

  function nextStep() {
    var s = state.step;
    if (!canContinue(s)) {
      var el = s === 0 ? $('fOther') : (s === 1 ? $('fCompany') : null);
      if (el) el.focus();
      return;
    }
    if (s === 1) {
      state.company = normalizeSpace(state.company);
      state.brand = normalizeSpace(state.brand);
      state.whatsapp = normalizeSpace(state.whatsapp);
    }
    if (s === 2) {
      var c = normalizeSpace(state.category);
      state.categoryEdited = c !== '' && c !== defaultCategory();
      state.category = c || defaultCategory();
      state.activities = String(state.activities || '').trim();
    }
    if (s === 3) {
      state.teamSize = String(effectiveTeamSize());
      state.tools = normalizeSpace(state.tools);
    }
    goTo(s + 1);
  }

  function skipStep(s) {
    if (s === 2) {
      state.categoryEdited = false;
      state.category = defaultCategory();
      state.activities = '';
    }
    if (s === 3) {
      state.teamSize = '1';
      state.tools = '';
    }
    goTo(s + 1);
  }

  // ---------------------------------------------------------------- backend: industries + departments

  function loadIndustries() {
    state.industriesStatus = 'loading';
    state.industriesError = '';
    if (state.step === 0) paintIndustries();
    fetch('/api/industries', { headers: { 'Accept': 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (data) {
        var arr = (Array.isArray(data) ? data : (data && data.industries) || []).filter(function (x) {
          return x && x.slug && x.slug !== '__other__';
        });
        arr.sort(function (a, b) { return String(a.name || a.slug).localeCompare(String(b.name || b.slug)); });
        state.industries = arr;
        state.industriesStatus = 'ready';
        var packApplied = false;
        if (REQUESTED_PACK && !state.industry && state.step === 0) {
          var wantPack = REQUESTED_PACK;
          REQUESTED_PACK = '';
          for (var pk = 0; pk < arr.length; pk++) {
            if (String(arr[pk].slug).toLowerCase() === wantPack) {
              state.industry = arr[pk];
              state.packPreset = arr[pk].slug;
              state.categoryEdited = false;
              state.category = defaultCategory();
              state.maxStep = Math.max(state.maxStep, 1);
              state.step = 1;
              packApplied = true;
              break;
            }
          }
        }
        if (state.industry && state.industry.slug !== '__other__') {
          var same = null;
          for (var i = 0; i < arr.length; i++) { if (arr[i].slug === state.industry.slug) { same = arr[i]; break; } }
          if (same) state.industry = same;
          else { state.industry = null; state.dept = null; }
        }
        if (packApplied) renderAll({ focus: false, noScroll: true });
        else if (state.step === 0) paintIndustries();
        else renderAll({ noScroll: true, focus: false });
      })
      .catch(function (e) {
        state.industriesStatus = 'error';
        state.industriesError = e && e.message ? e.message : 'Network error';
        if (state.step === 0) paintIndustries();
      });
  }

  function ensureDepartments() {
    if (state.step !== 4) return;
    if (!state.industry || state.industry.slug === '__other__') return;
    var slug = state.industry.slug;
    if (state.dept && state.dept.slug === slug && (state.dept.status === 'loading' || state.dept.status === 'ok')) return;
    loadDepartments(slug);
  }

  function loadDepartments(slug) {
    var mine = { slug: slug, status: 'loading', data: null, error: '' };
    state.dept = mine;
    if (state.step === 4) renderMain();
    fetch('/api/onboarding/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify({ industry: slug, activities: [] })
    })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (data) {
        if (state.dept !== mine) return;
        if (!data || data.industry == null) throw new Error('Preview response khaali aaya');
        state.dept = { slug: slug, status: 'ok', data: data, error: '' };
        if (state.step === 4 && state.industry && state.industry.slug === slug) renderMain();
      })
      .catch(function (e) {
        if (state.dept !== mine) return;
        state.dept = { slug: slug, status: 'error', data: null, error: e && e.message ? e.message : 'Network error' };
        if (state.step === 4 && state.industry && state.industry.slug === slug) renderMain();
      });
  }

  // ---------------------------------------------------------------- activation boundary

  function buildActivationPayload() {
    var other = !!(state.industry && state.industry.slug === '__other__');
    var acts = parseList(state.activities);
    var tools = parseList(state.tools);
    var org = normalizeSpace(state.company);
    return {
      industry: other ? 'other' : (state.industry ? state.industry.slug : ''),
      custom_industry_name: other ? normalizeSpace(state.otherName) : undefined,
      organization_name: org,
      brand_name: normalizeSpace(state.brand) || org,
      whatsapp_number: normalizeSpace(state.whatsapp) || null,
      category: effectiveCategory(),
      activities: acts,
      tools: tools,
      broker_count: isRealEstate() ? effectiveTeamSize() : undefined,
      team_size: isRealEstate() ? undefined : effectiveTeamSize(),
      defaults_used: {
        brand: !normalizeSpace(state.brand),
        category: categoryIsDefault(),
        activities: acts.length === 0,
        tools: tools.length === 0,
        team_size: effectiveTeamSize() === 1
      }
    };
  }

  /* The ONLY place that calls the activation API. Bearer token is required by the backend;
     without one the server returns 401 and the UI says so instead of claiming a save. */
  function activateOffice(payload) {
    return readActivationToken().then(function (token) {
      var headers = { 'Accept': 'application/json', 'Content-Type': 'application/json' };
      if (token) headers.Authorization = 'Bearer ' + token;
      return fetch('/api/tenants/me/onboarding/activate', {
        method: 'POST',
        credentials: 'same-origin',
        headers: headers,
        body: JSON.stringify(payload || {})
      });
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) {
        if (res.ok && data && (data.status === 'activated' || data.status === 'already_active')) {
          return { ok: true, status: data.status, data: data };
        }
        if (res.ok) {
          return { ok: false, status: res.status, code: 'bad_response', message: 'Activation response samajh nahi aaya \u2014 details save hui ya nahi confirm nahi. Dobara try karo.' };
        }
        return { ok: false, status: res.status, code: 'http_' + res.status, message: activationErrorMessage(res.status, data) };
      });
    });
  }

  function handleActivate() {
    if (state.activating || state.activation) return;
    state.activating = true;
    state.notice = '';
    state.activation = null;
    renderAll({ focus: false, noScroll: true });
    var payload = buildActivationPayload();
    Promise.resolve().then(function () { return activateOffice(payload); })
      .then(function (res) {
        state.activating = false;
        if (res && res.ok) {
          state.notice = '';
          state.activation = res.data || {};
          state.auth.visible = false;
          state.auth.busy = false;
          state.auth.error = '';
        } else {
          state.activation = null;
          state.notice = (res && res.message) ? res.message : ACTIVATION_GENERIC_ERROR;
          if (res && res.status === 401) {
            clearAuthTokens();
            state.auth.session = null;
            openAuthPanel('login');
          }
        }
        renderAll({ focus: false, noScroll: true });
        var n = $('obNotice');
        if (n) {
          try { n.focus({ preventScroll: true }); } catch (e) { try { n.focus(); } catch (e2) {} }
          if (n.scrollIntoView) n.scrollIntoView({ block: 'center', behavior: 'smooth' });
        }
      })
      .catch(function () {
        state.activating = false;
        state.activation = null;
        state.notice = ACTIVATION_GENERIC_ERROR;
        renderAll({ focus: false, noScroll: true });
        var n = $('obNotice');
        if (n) {
          try { n.focus({ preventScroll: true }); } catch (e) { try { n.focus(); } catch (e2) {} }
          if (n.scrollIntoView) n.scrollIntoView({ block: 'center', behavior: 'smooth' });
        }
      });
  }

  function handleAuthMode(mode) {
    if (state.auth.busy || state.activating) return;
    state.auth.mode = mode === 'register' ? 'register' : 'login';
    state.auth.error = '';
    if (!state.auth.company) state.auth.company = normalizeSpace(state.company);
    renderAll({ focus: false, noScroll: true });
  }

  function handleAuthSubmit() {
    var a = state.auth;
    if (a.busy || state.activating) return;
    var mode = a.mode === 'register' ? 'register' : 'login';
    var email = normalizeSpace(a.email);
    var password = String(a.password || '');
    var company = normalizeSpace(a.company || state.company);
    var name = normalizeSpace(a.name);
    var industry = state.industry && state.industry.slug && state.industry.slug !== '__other__' ? state.industry.slug : '';
    var problem = '';
    if (!email) problem = 'Email daalo.';
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) problem = 'Email sahi format me daalo.';
    else if (!password) problem = 'Password daalo.';
    else if (mode === 'register' && (company.length < 2 || company.length > 120)) problem = 'Company ka naam 2 se 120 letters ke beech chahiye.';
    else if (mode === 'register' && !industry) problem = 'Naya account banane ke liye Peeche jaake list me se koi industry chuno \u2014 custom Other se register nahi hota.';
    if (problem) {
      a.error = problem;
      renderAll({ focus: false, noScroll: true });
      focusAuthError();
      return;
    }
    a.busy = true;
    a.error = '';
    state.notice = '';
    state.activation = null;
    renderAll({ focus: false, noScroll: true });
    var path = mode === 'login' ? '/api/auth/login' : '/api/auth/register';
    var payload = mode === 'login' ? { email: email, password: password } : { email: email, password: password, name: name, company: company, industry: industry };
    authRequest(path, payload).then(function (res) {
      if (!res.ok) {
        a.busy = false;
        a.error = authErrorMessage(res.status, res.data, mode);
        renderAll({ focus: false, noScroll: true });
        focusAuthError();
        return;
      }
      var token = res.data && typeof res.data.token === 'string' ? res.data.token.trim() : '';
      if (!token) {
        a.busy = false;
        a.error = 'Auth response samajh nahi aaya \u2014 dobara try karo.';
        renderAll({ focus: false, noScroll: true });
        focusAuthError();
        return;
      }
      if (!saveAuthToken(token)) {
        a.busy = false;
        a.error = 'Browser me session save nahi ho paya \u2014 storage allow karke dobara try karo.';
        renderAll({ focus: false, noScroll: true });
        focusAuthError();
        return;
      }
      a.busy = false;
      a.error = '';
      a.visible = false;
      a.password = '';
      a.session = { email: email, name: name, tenantId: (typeof res.data.tenant_id === 'number' ? res.data.tenant_id : null) };
      if (mode === 'register') { state.company = company; a.company = company; }
      handleActivate();
    }).catch(function () {
      a.busy = false;
      a.error = mode === 'login' ? 'Login request fail hui \u2014 internet check karke dobara try karo.' : 'Register request fail hui \u2014 internet check karke dobara try karo.';
      renderAll({ focus: false, noScroll: true });
      focusAuthError();
    });
  }

  function handleAuthLogout() {
    var a = state.auth;
    if (a.busy || state.activating) return;
    a.busy = true;
    a.error = '';
    renderAll({ focus: false, noScroll: true });
    readActivationToken().then(function (token) {
      if (!token) return { ok: true, status: 200, data: { ok: true, revoked: false } };
      return fetch('/api/auth/logout', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Accept': 'application/json', 'Authorization': 'Bearer ' + token }
      }).then(function (res) {
        return res.json().catch(function () { return null; }).then(function (data) {
          return { ok: res.ok, status: res.status, data: data };
        });
      });
    }).then(function (res) {
      clearAuthTokens();
      a.busy = false;
      a.session = null;
      a.visible = false;
      a.password = '';
      a.error = '';
      state.activation = null;
      state.notice = (res && (res.ok || res.status === 401)) ? 'Logout ho gaya \u2014 office activate karne ke liye dobara login karo.' : 'Local logout ho gaya, lekin server logout confirm nahi hua \u2014 dobara login karke try karo.';
      renderAll({ focus: false, noScroll: true });
      var n = $('obNotice');
      if (n) {
        try { n.focus({ preventScroll: true }); } catch (e) { try { n.focus(); } catch (e2) {} }
        if (n.scrollIntoView) n.scrollIntoView({ block: 'center', behavior: 'smooth' });
      }
    }).catch(function () {
      clearAuthTokens();
      a.busy = false;
      a.session = null;
      a.visible = false;
      a.password = '';
      a.error = '';
      state.activation = null;
      state.notice = 'Local logout ho gaya, lekin server logout confirm nahi hua \u2014 dobara login karke try karo.';
      renderAll({ focus: false, noScroll: true });
      var n = $('obNotice');
      if (n) {
        try { n.focus({ preventScroll: true }); } catch (e) { try { n.focus(); } catch (e2) {} }
        if (n.scrollIntoView) n.scrollIntoView({ block: 'center', behavior: 'smooth' });
      }
    });
  }

  // ---------------------------------------------------------------- events

  document.addEventListener('click', function (e) {
    var t = e.target;
    if (!t || !t.closest) return;
    var actionEl = t.closest('[data-action]');
    if (actionEl) {
      var action = actionEl.getAttribute('data-action');
      if (action === 'next') { nextStep(); return; }
      if (action === 'back') { goTo(state.step - 1); return; }
      if (action === 'skip') { skipStep(state.step); return; }
      if (action === 'activate') { handleActivate(); return; }
      if (action === 'auth-mode') { handleAuthMode(actionEl.getAttribute('data-mode')); return; }
      if (action === 'auth-logout') { handleAuthLogout(); return; }
      if (action === 'retry-industries') { loadIndustries(); return; }
      if (action === 'retry-dept') { if (state.industry && state.industry.slug !== '__other__') loadDepartments(state.industry.slug); return; }
      return;
    }
    var cardEl = t.closest('[data-slug]');
    if (cardEl) { selectIndustry(cardEl.getAttribute('data-slug')); return; }
    var gotoEl = t.closest('[data-goto]');
    if (gotoEl) { goTo(parseInt(gotoEl.getAttribute('data-goto'), 10)); }
  });

  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f || !f.getAttribute || f.getAttribute('data-auth-form') === null) return;
    e.preventDefault();
    handleAuthSubmit();
  });

  document.addEventListener('input', function (e) {
    var el = e.target;
    if (!el || !el.getAttribute) return;
    var authField = el.getAttribute('data-auth-field');
    if (authField) {
      if (authField === 'email' || authField === 'password' || authField === 'name' || authField === 'company') state.auth[authField] = el.value;
      return;
    }
    var field = el.getAttribute('data-field');
    if (!field) return;
    if (field === 'query') { state.query = el.value; paintIndustries(); return; }
    if (field === 'otherName') {
      state.otherName = el.value;
      if (!state.categoryEdited) state.category = defaultCategory();
      renderNav();
      return;
    }
    if (field === 'teamSize') { state.teamSize = el.value; renderNav(); return; }
    state[field] = el.value;
    if (field === 'category') {
      var c = normalizeSpace(el.value);
      state.categoryEdited = c !== '' && c !== defaultCategory();
    }
    renderNav();
  });

  function selectIndustry(slug) {
    var prev = state.industry && state.industry.slug;
    var found = null;
    if (slug === '__other__') {
      found = { slug: '__other__', name: 'Other', summary: '' };
    } else {
      for (var i = 0; i < state.industries.length; i++) {
        if (state.industries[i].slug === slug) { found = state.industries[i]; break; }
      }
    }
    if (!found) return;
    state.industry = found;
    state.packPreset = '';
    if (slug === '__other__' && prev !== '__other__') state.otherName = '';
    if (prev !== slug) {
      state.categoryEdited = false;
      state.category = defaultCategory();
      if (state.dept && state.dept.slug !== slug) state.dept = null;
    } else if (!state.categoryEdited) {
      state.category = defaultCategory();
    }
    paintIndustries();
    updateChrome();
  }

  function init() {
    renderAll({ focus: false });
    loadIndustries();
    restoreAuthSession();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();