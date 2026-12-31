/* Simplified onboarding wizard — industry → company name → create → 3D office/team preview → Start Day. Live backend only. */
(function () {
  'use strict';
  var STEPS = ['Industry', 'Company', 'Create', 'Preview'];
  var HERO = [
    { title: 'Apni <span>industry</span> chuno', sub: 'List live /api/industries se aati hai. Industry se aapke departments, agents aur 3D office ka look decide hota hai.' },
    { title: 'Sirf <span>company</span> ka naam batao', sub: 'Bas company ka naam zaroori hai. Brand, WhatsApp, team size aur tools ke liye koi extra field nahi — backend defaults le lega.' },
    { title: 'Apni <span>company</span> create karo', sub: 'Company create karte hi us industry ke departments aur agents seed ho jate hain. Login ya naya account sirf create ke liye chahiye.' },
    { title: 'Aapka <span>3D office</span> aur team', sub: 'Ye aapki chuni hui industry ka office preview hai. Team backend se aa rahi hai; Start Day daba kar aaj ka kaam queue karo.' }
  ];
  var TASKS = {
    leads: 'Reply to new property enquiries and capture budget, area and BHK.',
    calling: 'Call new leads and confirm budget, area and site-visit intent.',
    followup: 'Follow up on site visits and nudge warm buyers.',
    crm: 'Keep lead records, property matches and visit notes up to date.',
    outreach: 'Draft personalised outreach for fresh property matches.',
    content: 'Create property highlights and area guides for social.'
  };
  var TOKEN_KEYS = ['api_token', 'token', 'access_token', 'auth_token'];
  var state = {
    step: 0, industries: [], indState: 'loading', indError: '', query: '', industry: null,
    company: '', companyError: '', creating: false, createError: '', activation: null,
    authVisible: false, authMode: 'register', authEmail: '', authPassword: '', authName: '', authBusy: false, authError: '',
    preview: null, previewState: 'idle', previewError: '', starting: false, startNote: '', startError: ''
  };

  function q(sel) { return document.querySelector(sel); }
  function esc(value) { return String(value == null ? '' : value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;'); }
  function titleCase(v) { return String(v || '').replace(/[-_]/g, ' ').replace(/\b\w/g, function (c) { return c.toUpperCase(); }); }
  function initials(name) { return String(name || 'AI').trim().split(/\s+/).slice(0, 2).map(function (p) { return p.charAt(0); }).join('').toUpperCase() || 'AI'; }
  function errText(e) { return e && e.message ? e.message : String(e || 'Request failed'); }

  function getToken() {
    try {
      for (var i = 0; i < TOKEN_KEYS.length; i += 1) {
        var v = localStorage.getItem(TOKEN_KEYS[i]) || sessionStorage.getItem(TOKEN_KEYS[i]);
        if (v && String(v).trim()) return String(v).trim().replace(/^Bearer\s+/i, '');
      }
    } catch (e) { /* storage unavailable */ }
    return null;
  }
  function saveToken(token) {
    try { localStorage.setItem('api_token', token); } catch (e) { try { sessionStorage.setItem('api_token', token); } catch (e2) {} }
  }
  function clearTokens() {
    TOKEN_KEYS.forEach(function (key) {
      try { localStorage.removeItem(key); } catch (e) {}
      try { sessionStorage.removeItem(key); } catch (e2) {}
    });
  }

  function api(path, opts) {
    opts = opts || {};
    var headers = { Accept: 'application/json' };
    var token = getToken();
    if (token) headers.Authorization = 'Bearer ' + token;
    if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
    return fetch(path, {
      method: opts.method || 'GET', headers: headers, cache: 'no-store', credentials: 'same-origin',
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined
    }).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
        if (!res.ok) {
          var detail = data && data.detail ? data.detail : (data && data.message ? data.message : 'HTTP ' + res.status);
          if (Array.isArray(detail)) detail = detail.map(function (d) { return d.msg || ''; }).join('; ');
          var err = new Error(typeof detail === 'string' ? detail : 'HTTP ' + res.status);
          err.status = res.status;
          throw err;
        }
        return data;
      });
    });
  }

  function industryName() { return state.industry ? (state.industry.name || titleCase(state.industry.slug)) : ''; }
  function teams() {
    if (state.activation && Array.isArray(state.activation.departments) && state.activation.departments.length) {
      return state.activation.departments.map(function (d) {
        return { key: d.key, name: d.name || titleCase(d.key), agents: d.agents || 0, names: Array.isArray(d.agent_names) ? d.agent_names : [] };
      });
    }
    var deps = state.preview && Array.isArray(state.preview.departments) ? state.preview.departments : [];
    return deps.map(function (d) {
      return {
        key: d.slug || d.name || 'department', name: d.name || titleCase(d.slug || ''), agents: d.headcount_hint || 0,
        names: Array.isArray(d.roles) ? d.roles.map(function (r) { return r.title || r.slug || ''; }).filter(Boolean) : []
      };
    });
  }

  function renderHeader() {
    var hero = HERO[state.step] || HERO[0];
    q('#obKick').textContent = 'Onboarding · Step ' + (state.step + 1) + ' of ' + STEPS.length;
    q('#obHeroTitle').innerHTML = hero.title;
    q('#obHeroSub').textContent = hero.sub;
    q('#obBarFill').style.width = (((state.step + 1) / STEPS.length) * 100) + '%';
    var bar = q('.ob-bar'); if (bar) bar.setAttribute('aria-valuenow', String(state.step + 1));
    q('#obSteps').innerHTML = STEPS.map(function (label, i) {
      var cls = i === state.step ? 'on' : (i < state.step ? 'seen' : '');
      return '<li class="' + cls + '"><button type="button" data-action="step" data-step="' + i + '"' + (i < state.step ? '' : ' disabled') + ' aria-current="' + (i === state.step ? 'step' : 'false') + '"><i>' + (i < state.step ? '✓' : (i + 1)) + '</i><span>' + esc(label) + '</span></button></li>';
    }).join('');
  }

  function renderIndustry() {
    var list = state.industries;
    var search = state.query.trim().toLowerCase();
    if (search) list = list.filter(function (it) { return [it.name, it.slug, it.summary || ''].join(' ').toLowerCase().indexOf(search) >= 0; });
    var html = '<section class="ob-panel" aria-label="Industry select">' +
      '<label class="ob-search"><svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="11" cy="11" r="7" fill="none" stroke="currentColor" stroke-width="2"/><path d="M20 20l-3.5-3.5" fill="none" stroke="currentColor" stroke-width="2"/></svg><input id="obSearch" type="search" placeholder="Industry dhundo — jaise real estate, clinic, retail" autocomplete="off" value="' + esc(state.query) + '"/></label>';
    if (state.indState === 'loading') {
      html += '<div class="skel-wrap" aria-busy="true">' + [1,2,3,4,5,6].map(function () { return '<div class="skel"></div>'; }).join('') + '</div>';
    } else if (state.indState === 'error') {
      html += '<div class="ob-state err" role="alert"><b>Industry list load nahi hui.</b> ' + esc(state.indError) + '<div style="margin-top:10px"><button type="button" data-action="retry-industries">Dobara try karo</button></div></div>';
    } else if (!state.industries.length) {
      html += '<div class="ob-state"><b>Backend se /api/industries khaali aaya.</b></div>';
    } else if (!list.length) {
      html += '<div class="ob-state">Is search se koi industry match nahi hui.</div>';
    } else {
      html += '<div class="ind-meta"><span>' + list.length + ' industries</span><span>Tap karke select karo</span></div><div class="ind-grid">' + list.map(function (it) {
        var name = it.name || titleCase(it.slug);
        return '<button type="button" class="ind-card' + (state.industry && state.industry.slug === it.slug ? ' on' : '') + '" data-action="pick-industry" data-slug="' + esc(it.slug) + '" aria-pressed="' + (state.industry && state.industry.slug === it.slug ? 'true' : 'false') + '"><span class="ind-ini" aria-hidden="true">' + esc(initials(name)) + '</span><h3>' + esc(name) + '</h3><p>' + esc(it.summary || 'Apna AI office aur live team.') + '</p><span class="ind-tick" aria-hidden="true">✓</span></button>';
      }).join('') + '</div>';
    }
    html += '</section>';
    return html;
  }

  function renderCompany() {
    return '<section class="ob-panel" aria-label="Company name">' +
      '<div class="ob-pv-ind"><span class="ind-ini" aria-hidden="true">' + esc(initials(industryName())) + '</span><div><h2>' + esc(industryName()) + '</h2><p>Industry selected hai. Sirf company ka naam chahiye.</p></div></div>' +
      '<div class="ob-field"><label class="ob-label" for="obCompany"><span>Company name</span><span class="ob-req">Zaroori</span></label>' +
      '<input class="ob-input" id="obCompany" name="company" type="text" maxlength="120" autocomplete="organization" placeholder="Jaise: Sharma Estate Agency" value="' + esc(state.company) + '" aria-required="true"/>' +
      '<div class="ob-hint ob-err" id="obCompanyErr" role="alert" style="' + (state.companyError ? '' : 'display:none') + '">' + esc(state.companyError) + '</div>' +
      '<div class="ob-hint">Kam se kam 2 letters. Baaki sab optional details backend default se aa jayengi.</div></div></section>';
  }

  function renderCreate() {
    var html = '<section class="ob-panel" aria-label="Company create"><div class="ob-summary-card"><div><span>Industry</span><b>' + esc(industryName()) + '</b></div><div><span>Company</span><b>' + esc(state.company.trim() || '—') + '</b></div></div>';
    if (state.activation) {
      html += '<div class="alert ok" role="status"><i aria-hidden="true">✓</i><div><b>' + (state.activation.status === 'already_active' ? 'Company pehle se active hai' : 'Company create ho gayi!') + '</b><div>' + esc(state.activation.agents_total) + ' agents · ' + esc(state.activation.departments_seeded) + ' departments · pack ' + esc(state.activation.pack_key) + '</div></div></div>';
    } else if (state.creating) {
      html += '<div class="ob-state" aria-busy="true"><span>Company create ho rahi hai… backend departments aur agents seed kar raha hai.</span></div>';
    } else {
      if (state.createError) html += '<div class="alert" role="alert"><i aria-hidden="true">!</i><div>' + esc(state.createError) + '</div></div>';
      if (!state.authVisible) {
        html += '<p style="margin:0 0 10px;color:var(--mut);font-size:13.5px;line-height:1.55">Company create karte hi us industry ke departments aur AI agents aapke office me aa jayenge.</p>' +
          '<div class="actions"><button class="ob-btn" type="button" data-action="create-company">Create company →</button><button class="btn ghost" type="button" data-action="show-auth">Already have account?</button></div>';
      } else {
        var reg = state.authMode === 'register';
        html += '<div class="ob-auth-panel"><div class="ob-auth-tabs" role="tablist"><button type="button" class="' + (reg ? 'on' : '') + '" data-action="auth-tab" data-mode="register">Naya account</button><button type="button" class="' + (!reg ? 'on' : '') + '" data-action="auth-tab" data-mode="login">Login</button></div>' +
          '<form id="obAuthForm" novalidate>' +
          '<div class="ob-field"><label class="ob-label" for="obAuthEmail"><span>Email</span><span class="ob-req">Zaroori</span></label><input class="ob-input" id="obAuthEmail" type="email" autocomplete="username" placeholder="aap@company.com" value="' + esc(state.authEmail) + '"/></div>' +
          '<div class="ob-field"><label class="ob-label" for="obAuthPassword"><span>Password</span><span class="ob-req">Zaroori</span></label><input class="ob-input" id="obAuthPassword" type="password" autocomplete="' + (reg ? 'new-password' : 'current-password') + '" placeholder="' + (reg ? 'Naya password' : 'Aapka password') + '" value="' + esc(state.authPassword) + '"/></div>' +
          (reg ? '<div class="ob-field"><label class="ob-label" for="obAuthName"><span>Aapka naam</span><span class="ob-opt">Optional</span></label><input class="ob-input" id="obAuthName" type="text" autocomplete="name" placeholder="Aapka naam" value="' + esc(state.authName) + '"/></div>' : '') +
          (state.authError ? '<div class="alert" role="alert"><i aria-hidden="true">!</i><div>' + esc(state.authError) + '</div></div>' : '') +
          '<div class="actions"><button class="ob-btn" type="submit"' + (state.authBusy || state.creating ? ' disabled' : '') + '>' + (state.authBusy || state.creating ? 'Company create ho rahi hai…' : (reg ? 'Account banao aur company create karo' : 'Login aur company create karo')) + '</button><button class="btn ghost" type="button" data-action="cancel-auth"' + (state.authBusy ? ' disabled' : '') + '>Cancel</button></div></form></div>';
      }
    }
    html += '</section>';
    return html;
  }

  function renderPreview() {
    var list = teams();
    var html = '<div class="ob-preview"><div class="office-stage"><img src="/assets/real-estate-office-3d.jpg" alt="' + esc((industryName() || 'Industry') + ' 3D office preview') + '"/><div class="office-shade" aria-hidden="true"></div><div class="office-top"><span>3D office preview</span><b>' + esc(industryName()) + '</b></div><div class="office-team" aria-label="Office team hotspots">' + list.slice(0, 6).map(function (t) { return '<div class="office-hot"><b>' + esc(t.name) + '</b><span>' + esc(t.agents ? t.agents + ' agents' : 'team') + '</span></div>'; }).join('') + '</div></div>' +
      '<section class="sec"><div class="sec-head"><h2>Team preview</h2><span>' + (state.activation ? esc(state.activation.agents_total) + ' live agents seeded' : 'backend preview') + '</span></div>';
    if (state.previewState === 'loading') {
      html += '<div class="skel-wrap" aria-busy="true">' + [1,2,3,4].map(function () { return '<div class="skel"></div>'; }).join('') + '</div>';
    } else if (state.previewState === 'error') {
      html += '<div class="ob-state err" role="alert"><b>Preview API did not answer.</b> ' + esc(state.previewError) + '<div style="margin-top:10px"><button type="button" data-action="retry-preview">Dobara try karo</button></div></div>';
    } else if (state.previewState === 'ok' && !list.length) {
      html += '<div class="ob-state"><b>Kuch nahi mila.</b> Is industry ke liye backend preview me koi department nahi aaya.</div>';
    } else if (list.length) {
      html += '<div class="team-grid">' + list.map(function (t) {
        return '<div class="team-card"><div class="team-head"><b>' + esc(t.name) + '</b><span>' + esc(t.agents ? t.agents + ' agents' : '—') + '</span></div>' + (t.names.length ? '<p>' + esc(t.names.join(' · ')) + '</p>' : '<p style="font-style:italic">Agent names backend se abhi nahi aaye.</p>') + '</div>';
      }).join('') + '</div>';
    }
    html += '</section>';
    if (state.startNote) html += '<div class="alert ok" role="status" style="margin-top:16px"><i aria-hidden="true">✓</i><div><b>Start Day queued.</b><div>' + esc(state.startNote) + '</div></div></div>';
    if (state.startError) html += '<div class="alert" role="alert" style="margin-top:16px"><i aria-hidden="true">!</i><div>' + esc(state.startError) + '</div></div>';
    if (state.startNote && !state.starting) html += '<p style="margin-top:12px"><a style="color:var(--org2);font-weight:700" href="/">Open live office →</a></p>';
    html += '</div>';
    return html;
  }

  function renderNav() {
    var html = '';
    if (state.step === 0) html = '<button class="ob-btn" type="button" data-action="next-industry"' + (state.industry ? '' : ' disabled') + '>Aage badho →</button>';
    else if (state.step === 1) html = '<button class="ob-btn ghost" type="button" data-action="back-to-industry">← Peeche</button><button class="ob-btn" type="button" data-action="next-company"' + (state.company.trim().length >= 2 ? '' : ' disabled') + '>Aage badho →</button>';
    else if (state.step === 2) html = '<button class="ob-btn ghost" type="button" data-action="back-to-company"' + (state.creating || state.authBusy ? ' disabled' : '') + '>← Peeche</button>' + (state.activation ? '<button class="ob-btn" type="button" data-action="go-preview">3D office dekho →</button>' : '');
    else html = '<button class="ob-btn ghost" type="button" data-action="back-to-create"' + (state.starting ? ' disabled' : '') + '>← Peeche</button><button class="ob-btn" type="button" data-action="start-day"' + (state.starting || state.previewState === 'loading' ? ' disabled' : '') + '>' + (state.starting ? 'Start Day chal raha hai…' : 'Start Day') + '</button>';
    q('#obNavInner').innerHTML = html;
  }

  function render() {
    renderHeader();
    var main = q('#obMain');
    if (state.step === 0) main.innerHTML = renderIndustry();
    else if (state.step === 1) main.innerHTML = renderCompany();
    else if (state.step === 2) main.innerHTML = renderCreate();
    else main.innerHTML = renderPreview();
    renderNav();
  }

  function loadIndustries() {
    state.indState = 'loading'; state.indError = ''; render();
    api('/api/industries').then(function (rows) {
      var list = (Array.isArray(rows) ? rows : (rows && Array.isArray(rows.industries) ? rows.industries : [])).filter(function (r) { return r && r.slug; });
      list.sort(function (a, b) { return String(a.name || a.slug).localeCompare(String(b.name || b.slug)); });
      state.industries = list; state.indState = 'ok';
      try {
        var params = new URLSearchParams(window.location.search);
        var wanted = params.get('pack') || params.get('industry') || '';
        if (wanted && !state.industry) {
          var found = list.filter(function (r) { return r.slug === wanted || r.pack_key === wanted; })[0];
          if (found) state.industry = found;
        }
      } catch (e) {}
      render();
    }).catch(function (e) {
      state.industries = []; state.indState = 'error'; state.indError = errText(e); render();
    });
  }

  function nextFromCompany() {
    var input = q('#obCompany');
    if (input) state.company = input.value;
    var name = state.company.trim();
    if (name.length < 2) {
      state.companyError = 'Company ka naam kam se kam 2 letters ka hona chahiye.';
      render();
      var err = q('#obCompanyErr'); if (err) err.style.display = 'block';
      return;
    }
    state.companyError = ''; state.step = 2; render();
  }

  function buildPayload() {
    var ind = state.industry;
    return {
      pack_key: ind.pack_key || ind.slug, industry: ind.slug, organization_name: state.company.trim(),
      brand_name: state.company.trim(), whatsapp_number: null, category: '', activities: [], tools: [], team_size: 1,
      defaults_used: { brand: true, category: true, activities: true, tools: true, team_size: true }
    };
  }

  function authMessage(e) {
    var status = e && e.status ? e.status : 0;
    if (status === 409) return 'Ye email pehle se registered hai — login tab use karo.';
    if (status === 401) return 'Email ya password galat hai.';
    if (status === 422) return 'Email/password ka format check karo.';
    return errText(e) || 'Auth request fail hui — dobara try karo.';
  }

  function activateCompany() {
    if (!state.industry) { state.createError = 'Pehle industry select karo.'; render(); return; }
    if (state.company.trim().length < 2) { state.createError = 'Company ka naam kam se kam 2 letters ka hona chahiye.'; render(); return; }
    state.creating = true; state.createError = ''; render();
    return api('/api/tenants/me/onboarding/activate', { method: 'POST', body: buildPayload() }).then(function (data) {
      state.creating = false;
      if (data && (data.status === 'activated' || data.status === 'already_active')) {
        state.activation = data; state.authVisible = false; state.authError = ''; state.preview = null; state.previewState = 'idle'; state.step = 3;
        render(); loadPreview();
      } else {
        state.createError = 'Activation response samajh nahi aaya — dobara try karo.'; render();
      }
    }).catch(function (e) {
      state.creating = false;
      if (e && e.status === 401) {
        clearTokens(); state.authVisible = true; state.authMode = 'register';
        state.createError = 'Company create karne ke liye pehle login karo ya naya account banao.';
      } else {
        state.createError = errText(e) || 'Company create nahi ho payi — dobara try karo.';
      }
      render();
    });
  }

  function handleCreateClick() {
    state.createError = '';
    if (!getToken()) {
      state.authVisible = true; state.authMode = 'register';
      state.createError = 'Company create karne ke liye account banao ya login karo.';
      render(); return;
    }
    activateCompany();
  }

  function handleAuthSubmit() {
    var emailEl = q('#obAuthEmail'), passEl = q('#obAuthPassword'), nameEl = q('#obAuthName');
    state.authEmail = emailEl ? emailEl.value : state.authEmail;
    state.authPassword = passEl ? passEl.value : state.authPassword;
    state.authName = nameEl ? nameEl.value : state.authName;
    state.authError = '';
    if (!state.authEmail.trim() || !state.authPassword) { state.authError = 'Email aur password dono chahiye.'; render(); return; }
    state.authBusy = true; render();
    var req;
    if (state.authMode === 'register') {
      req = api('/api/auth/register', { method: 'POST', body: { email: state.authEmail.trim(), password: state.authPassword, name: state.authName.trim(), company: state.company.trim(), industry: state.industry ? state.industry.slug : '' } });
    } else {
      req = api('/api/auth/login', { method: 'POST', body: { email: state.authEmail.trim(), password: state.authPassword } });
    }
    req.then(function (res) {
      if (!res || !res.token) throw new Error('Auth response me token nahi aaya.');
      saveToken(res.token); state.authBusy = false; state.authError = '';
      return activateCompany();
    }).catch(function (e) {
      state.authBusy = false; state.authError = authMessage(e); render();
    });
  }

  function loadPreview() {
    if (!state.industry) return;
    state.previewState = 'loading'; state.previewError = ''; render();
    api('/api/onboarding/preview', { method: 'POST', body: { industry: state.industry.slug, activities: [] } }).then(function (data) {
      state.preview = data; state.previewState = 'ok'; render();
    }).catch(function (e) {
      state.preview = null; state.previewState = 'error'; state.previewError = errText(e); render();
    });
  }

  function startDay() {
    state.startError = ''; state.startNote = '';
    var list = teams();
    if (!list.length) { state.startError = 'Koi department preview nahi mila — Start Day ke liye team zaroori hai.'; render(); return; }
    state.starting = true; render();
    Promise.all(list.map(function (team) {
      var task = TASKS[team.key] || ("Start today's work for " + team.name);
      return api('/api/company/workforce/dispatch', { method: 'POST', body: { department: team.key, instruction: task } }).then(function (res) {
        return { ok: true, team: team, res: res };
      }, function (err) {
        return { ok: false, team: team, err: err };
      });
    })).then(function (results) {
      var queued = [], failed = [];
      results.forEach(function (r) {
        if (r.ok) queued.push(r.team.name + ' #' + r.res.run_id);
        else failed.push(r.team.name + ': ' + errText(r.err));
      });
      if (queued.length) state.startNote = 'Start Day queued: ' + queued.join(', ') + (failed.length ? ' · not queued: ' + failed.join('; ') : '');
      if (failed.length) state.startError = (queued.length ? 'Kuch departments queue nahi hue: ' : 'Start Day fail hua: ') + failed.join('; ');
      state.starting = false; render();
    });
  }

  document.addEventListener('click', function (event) {
    var target = event.target.closest ? event.target.closest('[data-action]') : null;
    if (!target) return;
    var action = target.getAttribute('data-action');
    if (action === 'retry-industries') loadIndustries();
    else if (action === 'pick-industry') {
      var slug = target.getAttribute('data-slug');
      var found = state.industries.filter(function (x) { return x.slug === slug; })[0];
      if (found) { state.industry = found; render(); }
    } else if (action === 'next-industry') { if (state.industry) { state.step = 1; render(); } }
    else if (action === 'back-to-industry') { state.step = 0; render(); }
    else if (action === 'next-company') nextFromCompany();
    else if (action === 'back-to-company') { if (!state.creating && !state.authBusy) { state.step = 1; render(); } }
    else if (action === 'back-to-create') { if (!state.starting) { state.step = 2; render(); } }
    else if (action === 'step') { var step = Number(target.getAttribute('data-step')); if (step >= 0 && step < state.step) { state.step = step; render(); } }
    else if (action === 'create-company') handleCreateClick();
    else if (action === 'show-auth') { state.authVisible = true; state.authMode = 'login'; render(); }
    else if (action === 'cancel-auth') { state.authVisible = false; render(); }
    else if (action === 'auth-tab') { state.authMode = target.getAttribute('data-mode') === 'login' ? 'login' : 'register'; state.authError = ''; render(); }
    else if (action === 'go-preview') { state.step = 3; render(); if (state.previewState === 'idle') loadPreview(); }
    else if (action === 'retry-preview') loadPreview();
    else if (action === 'start-day') startDay();
  });

  document.addEventListener('input', function (event) {
    var id = event.target && event.target.id;
    if (id === 'obSearch') {
      state.query = event.target.value;
      render();
      var input = q('#obSearch');
      if (input) { input.focus(); var pos = input.value.length; try { input.setSelectionRange(pos, pos); } catch (e) {} }
    } else if (id === 'obCompany') {
      state.company = event.target.value;
      if (state.companyError) {
        state.companyError = '';
        var err = q('#obCompanyErr'); if (err) { err.textContent = ''; err.style.display = 'none'; }
      }
      var btn = q('[data-action="next-company"]');
      if (btn) btn.disabled = state.company.trim().length < 2;
    } else if (id === 'obAuthEmail') state.authEmail = event.target.value;
    else if (id === 'obAuthPassword') state.authPassword = event.target.value;
    else if (id === 'obAuthName') state.authName = event.target.value;
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && event.target && event.target.id === 'obCompany') { event.preventDefault(); nextFromCompany(); }
  });

  document.addEventListener('submit', function (event) {
    if (event.target && event.target.id === 'obAuthForm') { event.preventDefault(); handleAuthSubmit(); }
  });

  render();
  loadIndustries();
})();
