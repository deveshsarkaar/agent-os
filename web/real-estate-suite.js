/* Ghar Leads — Real Estate Suite shared front-end helpers */
(function () {
  'use strict';
  var RES = window.RES = window.RES || {};
  var memStore = {};

  RES.$ = function (sel, root) { return (root || document).querySelector(sel); };
  RES.$$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  RES.esc = function (value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };
  RES.num = function (value) {
    var n = Number(value);
    return isFinite(n) ? n : 0;
  };
  RES.fmtINR = function (value) {
    var n = RES.num(value);
    return '\u20b9' + n.toLocaleString('en-IN');
  };
  RES.shortINR = function (value) {
    var n = RES.num(value);
    if (n >= 10000000) return '\u20b9' + (n / 10000000).toFixed(2).replace(/\.00$/, '') + ' Cr';
    if (n >= 100000) return '\u20b9' + (n / 100000).toFixed(1).replace(/\.0$/, '') + ' L';
    if (n >= 1000) return '\u20b9' + Math.round(n / 1000) + 'K';
    return '\u20b9' + n;
  };
  RES.toast = function (message) {
    var el = document.getElementById('resToast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'resToast';
      el.className = 'res-toast';
      el.setAttribute('role', 'status');
      document.body.appendChild(el);
    }
    el.textContent = message;
    el.classList.add('show');
    clearTimeout(RES._toastTimer);
    RES._toastTimer = setTimeout(function () { el.classList.remove('show'); }, 2800);
  };

  /* Page state is held in memory only. Business data must come from the backend API. */
  RES.store = {
    get: function (key, fallback) {
      return Object.prototype.hasOwnProperty.call(memStore, key) ? memStore[key] : fallback;
    },
    set: function (key, value) { memStore[key] = value; }
  };

  function authToken() {
    if (typeof window === 'undefined') return '';
    try {
      if (typeof window.apiToken === 'function') {
        var v = window.apiToken();
        if (v) return String(v).replace(/^Bearer\s+/i, '').trim();
      }
    } catch (e) {}
    try {
      var keys = ['api_token', 'token', 'access_token', 'auth_token'];
      for (var i = 0; i < keys.length; i++) {
        var found = window.localStorage.getItem(keys[i]) || window.sessionStorage.getItem(keys[i]);
        if (found) return String(found).replace(/^Bearer\s+/i, '').trim();
      }
    } catch (e2) {}
    return '';
  }

  RES.api = async function (path, options) {
    var opts = options || {};
    var headers = { 'Accept': 'application/json' };
    var token = authToken();
    if (token) headers['Authorization'] = 'Bearer ' + token;
    var init = { method: opts.method || 'GET', headers: headers };
    if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    var res = await fetch(path, init);
    var data = null;
    try { data = await res.json(); } catch (e) {}
    if (!res.ok) {
      var detail = data && (data.detail || data.message);
      if (detail && typeof detail !== 'string') detail = JSON.stringify(detail);
      var err = new Error(detail || ('HTTP ' + res.status));
      err.status = res.status;
      throw err;
    }
    return data;
  };

  RES.pending = function (title, detail) {
    return '<div class="res-pending" role="status"><span class="res-chip gold">Backend pending</span>' +
      '<b>' + RES.esc(title || 'Backend pending') + '</b>' +
      (detail ? '<p>' + RES.esc(detail) + '</p>' : '') + '</div>';
  };
  RES.errorBox = function (title, detail) {
    return '<div class="res-pending res-pending-error" role="alert"><span class="res-chip red">API error</span>' +
      '<b>' + RES.esc(title || 'Backend did not answer') + '</b>' +
      (detail ? '<p>' + RES.esc(detail) + '</p>' : '') + '</div>';
  };

  RES.pad = function (n) { return String(n).padStart(2, '0'); };
  RES.dateISO = function (date) {
    return date.getFullYear() + '-' + RES.pad(date.getMonth() + 1) + '-' + RES.pad(date.getDate());
  };
  RES.dayStart = function (date) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate());
  };
  RES.addDays = function (date, days) {
    var d = new Date(date.getTime());
    d.setDate(d.getDate() + days);
    return d;
  };
  RES.nextDays = function (count, startOffset) {
    var out = [];
    var base = RES.dayStart(new Date());
    for (var i = 0; i < count; i++) out.push(RES.addDays(base, (startOffset == null ? 1 : startOffset) + i));
    return out;
  };
  RES.dayShort = function (date) {
    try { return date.toLocaleDateString('en-IN', { weekday: 'short' }); }
    catch (e) { return ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'][date.getDay()]; }
  };
  RES.monthShort = function (date) {
    try { return date.toLocaleDateString('en-IN', { month: 'short' }); }
    catch (e) { return ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][date.getMonth()]; }
  };
  RES.fmtDate = function (iso) {
    if (!iso) return '';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
  };
  RES.fmtDateTime = function (iso) {
    if (!iso) return '';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' }) + ', ' +
      d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
  };
  RES.slotISO = function (date, timeLabel) {
    var parts = String(timeLabel).replace(/\s+/g, '').match(/^(\d{1,2}):(\d{2})(am|pm)?$/i);
    if (!parts) return null;
    var h = Number(parts[1]);
    var m = Number(parts[2]);
    var mer = parts[3] ? parts[3].toLowerCase() : '';
    if (mer === 'pm' && h < 12) h += 12;
    if (mer === 'am' && h === 12) h = 0;
    var local = new Date(date.getFullYear(), date.getMonth(), date.getDate(), h, m, 0, 0);
    return local.toISOString();
  };

  RES.downloadCSV = function (filename, rows) {
    var csv = rows.map(function (row) {
      return row.map(function (cell) {
        var s = String(cell == null ? '' : cell);
        return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
      }).join(',');
    }).join('\n');
    var blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
  };

  RES.setSource = function (el, live, label) {
    if (!el) return;
    el.textContent = label || (live ? 'Live API' : 'Backend pending');
    el.classList.remove('green', 'orange', 'muted', 'red');
    el.classList.add(live ? 'green' : 'orange');
  };

  RES.initChrome = function () {
    var btn = document.getElementById('resBurger');
    var menu = document.getElementById('resMnav');
    if (!btn || !menu) return;
    btn.addEventListener('click', function () {
      var open = menu.classList.toggle('open');
      btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    document.addEventListener('click', function (e) {
      if (!menu.contains(e.target) && !btn.contains(e.target)) {
        menu.classList.remove('open');
        btn.setAttribute('aria-expanded', 'false');
      }
    });
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', RES.initChrome);
  else RES.initChrome();
})();
