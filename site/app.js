/* AI Trainer Jobs: draws the three pages from data/jobs.json.
   No build step and no framework. Job text comes from other websites, so
   everything taken from the data goes through esc() before it reaches HTML. */
(function () {
  'use strict';

  var CONFIG = Object.assign({ siteName: 'AI Trainer Jobs', telegramUrl: '', perPage: 20 }, window.SITE_CONFIG || {});
  var I18N = window.I18N;
  var COUNTRIES = ['ID', 'MY', 'PH', 'VN', 'TH', 'SG', 'IN', 'GB', 'US', 'OTHER'];
  var FIELDS = ['coding', 'finance', 'law', 'languages', 'audio', 'stem', 'design', 'generalist'];
  var PLATFORMS = { mercor: 'Mercor', meridial: 'Meridial', micro1: 'micro1', turing: 'Turing', dataannotation: 'DataAnnotation' };
  var COMING = ['micro1', 'turing', 'dataannotation'];  // platform keys; a card disappears once that platform has jobs
  var ICONS = {
    coding: 'M8 8l-4 4 4 4M16 8l4 4-4 4', finance: 'M4 19h16M7 16V9M12 16V5M17 16v-4',
    law: 'M12 4v16M7 20h10M5 8h14M5 8l-2.5 5h5zM19 8l-2.5 5h5z',
    languages: 'M4 6h10M9 4v2c0 4-2.5 7-5 8M6 10c1.5 2.5 4 4 7 4.5M14 20l4-9 4 9M15.5 17h5',
    audio: 'M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2',
    stem: 'M9 3h6M10 3v6L5 19a1.5 1.5 0 0 0 1.3 2h11.4a1.5 1.5 0 0 0 1.3-2L14 9V3',
    design: 'M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3zM4 7.5l8 4.5 8-4.5M12 12v9',
    generalist: 'M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z'
  };
  var LOGO = '<svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true"><rect width="30" height="30" rx="8" fill="#2F5BFF"/><path d="M15 7l2.2 5.8L23 15l-5.8 2.2L15 23l-2.2-5.8L7 15l5.8-2.2z" fill="#fff"/></svg>';
  var SEND = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4 20-7z"/></svg>';
  var BOOKMARK = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M6 3h12v18l-6-4-6 4z"/></svg>';
  var ARROW = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>';
  var SEARCH = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>';
  var SHIELD = '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z"/><path d="M8.5 12l2.5 2.5 4.5-5"/></svg>';
  var CHECK = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5 9-10"/></svg>';
  var ALERT = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M12 7v6M12 17h.01"/></svg>';

  // ---------- small helpers ----------
  var store = {
    get: function (k, d) { try { var v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode: fine */ } }
  };
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function safeUrl(u) { return /^https?:\/\//i.test(u || '') ? u : '#'; }
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  var lang = store.get('lang', /^id/i.test(navigator.language || '') ? 'id' : 'en');
  if (!I18N[lang]) lang = 'en';
  function t(key, vars) {
    var s = (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
    if (vars) Object.keys(vars).forEach(function (k) { s = s.split('{' + k + '}').join(vars[k]); });
    return s;
  }
  function locale() { return lang === 'id' ? 'id-ID' : 'en-GB'; }
  function num(n) { return Number(n).toLocaleString(locale()); }

  function country() { var c = store.get('country', 'ID'); return COUNTRIES.indexOf(c) >= 0 ? c : 'ID'; }
  function setCountry(c) { if (COUNTRIES.indexOf(c) >= 0) store.set('country', c); }
  function countryOptions(selected) {
    return COUNTRIES.map(function (c) {
      return '<option value="' + c + '"' + (c === selected ? ' selected' : '') + '>' + esc(t('cname.' + c)) + '</option>';
    }).join('');
  }
  function platformName(p) { return PLATFORMS[p] || p; }
  function fieldName(f) { return t('field.' + (FIELDS.indexOf(f) >= 0 ? f : 'other')); }

  var saved = (function () { try { return JSON.parse(store.get('saved', '[]')) || []; } catch (e) { return []; } })();
  function isSaved(id) { return saved.indexOf(id) >= 0; }
  function toggleSaved(id) {
    var i = saved.indexOf(id);
    if (i >= 0) saved.splice(i, 1); else saved.push(id);
    store.set('saved', JSON.stringify(saved));
    return i < 0;
  }

  // ---------- job helpers ----------
  function daysSince(iso) {
    if (!iso) return null;
    var ms = Date.now() - new Date(iso).getTime();
    return isNaN(ms) ? null : Math.floor(ms / 86400000);
  }
  function postedLabel(iso) {
    var d = daysSince(iso);
    if (d === null) return t('date.unknown');
    if (d < 1) return t('date.today');
    if (d < 2) return t('date.yesterday');
    if (d < 7) return t('date.days', { n: d });
    var dt = new Date(iso);
    var opts = { day: 'numeric', month: 'short' };
    if (dt.getFullYear() !== new Date().getFullYear()) opts.year = 'numeric';
    return dt.toLocaleDateString(locale(), opts);
  }
  function timeLabel(iso) {
    if (!iso) return '';
    var dt = new Date(iso);
    var day = daysSince(iso) < 1 ? t('date.today') : dt.toLocaleDateString(locale(), { day: 'numeric', month: 'short' });
    return day + ', ' + dt.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit', timeZone: 'UTC', hour12: false }) + ' UTC';
  }
  function payLabel(j) {
    if (j.pay_min == null && j.pay_max == null) return j.pay_hidden ? t('pay.signin') : (j.pay_text || t('pay.none'));
    var cur = (!j.currency || j.currency === 'USD') ? '$' : j.currency + ' ';
    var lo = j.pay_min != null ? j.pay_min : j.pay_max, hi = j.pay_max != null ? j.pay_max : j.pay_min;
    var amount = lo === hi ? cur + num(lo) : cur + num(lo) + '–' + num(hi);
    return amount + (j.unit ? ' / ' + t('unit.' + j.unit) : '');
  }
  function hourly(j) { return j.unit === 'hour' ? (j.pay_max != null ? j.pay_max : j.pay_min) : null; }
  function eligibility(j, c) {
    if (j.anywhere) return 'any';
    var limited = (j.countries && j.countries.length) || (j.restricted_to && j.restricted_to.length);
    if (!limited || c === 'OTHER') return 'unknown';
    return j.countries.indexOf(c) >= 0 ? 'ok' : 'no';
  }
  function eligBadge(j, c) {
    var e = eligibility(j, c);
    if (e === 'any') return '<span class="badge b-ok">✓ ' + esc(t('elig.anywhere')) + '</span>';
    if (e === 'ok') return '<span class="badge b-ok">✓ ' + esc(t('elig.open', { c: t('cname.' + c) })) + '</span>';
    if (e === 'no') return '<span class="badge b-no">' + esc(t('elig.only', { list: j.restricted_to.join(', ') })) + '</span>';
    return '<span class="badge b-na">' + esc(t('elig.unknown')) + '</span>';
  }
  function signalBadges(j) {
    var out = '', d = daysSince(j.posted);
    if (d !== null && d <= 7) out += '<span class="badge b-sig">' + esc(t('sig.new')) + '</span>';
    if (j.no_exp) out += '<span class="badge b-sig">' + esc(t('sig.noExp')) + '</span>';
    if (d !== null && d > 60) out += '<span class="badge b-na">' + esc(t('sig.old')) + '</span>';
    return out;
  }
  function jobHref(j) { return 'job.html?id=' + encodeURIComponent(j.id); }
  function applyHref(j) { return safeUrl(j.ref || j.url); }
  function byNewest(a, b) { return (b.posted || '').localeCompare(a.posted || ''); }

  // ---------- shared chrome ----------
  function header(active) {
    return '<header class="site-header"><div class="wrap bar' + (active === 'home' ? '' : ' wide') + '">' +
      '<a class="brand" href="index.html">' + LOGO + '<span>' + esc(CONFIG.siteName) + '</span></a>' +
      '<nav class="mainnav" aria-label="' + esc(t('nav.label')) + '">' +
      '<a href="jobs.html"' + (active === 'jobs' ? ' class="on" aria-current="page"' : '') + '>' + esc(t('nav.jobs')) + '</a>' +
      '<a href="index.html#guides">' + esc(t('nav.guides')) + '</a>' +
      '<a href="index.html#scam">' + esc(t('nav.scam')) + '</a></nav>' +
      '<div class="bar-end"><div class="lang" role="group" aria-label="' + esc(t('lang.label')) + '">' +
      '<button type="button" data-lang="en" aria-pressed="' + (lang === 'en') + '">EN</button>' +
      '<button type="button" data-lang="id" aria-pressed="' + (lang === 'id') + '">ID</button></div>' +
      '<a class="btn btn-primary btn-sm" href="index.html#alerts">' + SEND + esc(t('nav.alerts')) + '</a></div>' +
      '</div></header>';
  }
  function footer() {
    return '<footer class="site-footer"><div class="wrap">' +
      '<p><strong>' + esc(t('footer.refTitle')) + '</strong></p><p>' + esc(t('footer.ref')) + '</p>' +
      (DATA && DATA.checked_at ? '<p>' + esc(t('footer.updated', { t: timeLabel(DATA.checked_at) })) + '</p>' : '') +
      '</div></footer>';
  }

  // ---------- data ----------
  var DATA = null, PAGE = null, ERROR = false;
  function load() {
    return fetch('data/jobs.json', { cache: 'no-cache' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { DATA = d; })
      .catch(function () { ERROR = true; });
  }
  function platformCounts() {
    var counts = {};
    DATA.jobs.forEach(function (j) { counts[j.platform] = (counts[j.platform] || 0) + 1; });
    return counts;
  }

  // ---------- page: home ----------
  function renderHome(root) {
    var c = country(), jobs = DATA.jobs, counts = platformCounts();
    var fieldCounts = {};
    jobs.forEach(function (j) { fieldCounts[j.field] = (fieldCounts[j.field] || 0) + 1; });
    var newest = jobs.slice().sort(byNewest).slice(0, 6);
    var html = '';
    html += '<section class="hero"><div class="wrap">' +
      '<p class="eyebrow">' + esc(t('hero.eyebrow')) + '</p>' +
      '<h1>' + esc(t('hero.title')) + '</h1>' +
      '<p class="lead">' + esc(t('hero.lead')) + '</p>' +
      '<form class="search" action="jobs.html" method="get" role="search">' +
      '<label class="grow2">' + esc(t('search.what')) + '<input class="input" type="search" name="q" placeholder="' + esc(t('search.placeholder')) + '"></label>' +
      '<label class="grow1">' + esc(t('search.country')) + '<select class="input" id="home-country">' + countryOptions(c) + '</select></label>' +
      '<label class="grow1">' + esc(t('search.field')) + '<select class="input" name="field"><option value="">' + esc(t('search.anyField')) + '</option>' +
      FIELDS.map(function (f) { return '<option value="' + f + '">' + esc(fieldName(f)) + '</option>'; }).join('') + '</select></label>' +
      '<button class="btn btn-primary" type="submit">' + SEARCH + esc(t('search.go')) + '</button></form>' +
      '<p class="stats">' + t('stats', { n: esc(num(DATA.total)), p: esc(Object.keys(counts).length), t: esc(timeLabel(DATA.checked_at)) }) + '</p>' +
      '</div></section>';

    html += '<section class="wrap section"><h2>' + esc(t('browse.title')) + '</h2><p class="sub">' + esc(t('browse.sub')) + '</p><div class="grid grid-fields">' +
      FIELDS.map(function (f) {
        return '<a class="card field-card" href="jobs.html?field=' + f + '"><span class="field-icon"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="' + ICONS[f] + '"/></svg></span>' +
          '<span><b>' + esc(fieldName(f)) + '</b><span>' + esc(t('fdesc.' + f)) + ' · ' + esc(t('browse.count', { n: num(fieldCounts[f] || 0) })) + '</span></span></a>';
      }).join('') + '</div></section>';

    html += '<section class="wrap section"><div class="section-head"><h2>' + esc(t('new.title')) + '</h2><a href="jobs.html"><b>' + esc(t('new.viewAll', { n: num(DATA.total) })) + '</b></a></div><div class="grid grid-jobs">' +
      newest.map(function (j) {
        return '<article class="card job-card"><div class="job-meta"><b>' + esc(platformName(j.platform)) + '</b><span>' + esc(postedLabel(j.posted)) + '</span></div>' +
          '<a class="job-title" href="' + jobHref(j) + '">' + esc(j.title) + '</a><div class="pay">' + esc(payLabel(j)) + '</div>' +
          '<div class="badges">' + eligBadge(j, c) + signalBadges(j) + '</div></article>';
      }).join('') + '</div></section>';

    html += '<section class="wrap section"><h2 style="margin-bottom:20px">' + esc(t('platforms.title')) + '</h2><div class="grid grid-platforms">' +
      Object.keys(counts).sort(function (a, b) { return counts[b] - counts[a]; }).map(function (p) {
        return '<a class="card platform-card" href="jobs.html?platform=' + encodeURIComponent(p) + '"><b style="color:var(--ink)">' + esc(platformName(p)) + '</b><span>' + esc(t('platforms.open', { n: num(counts[p]) })) + '</span></a>';
      }).join('') +
      COMING.filter(function (p) { return !counts[p]; }).map(function (p) { return '<div class="card platform-card"><b>' + esc(platformName(p)) + '</b><span>' + esc(t('soon')) + '</span></div>'; }).join('') +
      '</div></section>';

    var bot = CONFIG.telegramUrl
      ? '<a class="btn btn-light" href="' + esc(safeUrl(CONFIG.telegramUrl)) + '" rel="noopener">' + esc(t('alerts.open')) + ' →</a>'
      : '<button class="btn btn-light" type="button" disabled>' + esc(t('soon')) + '</button>';
    html += '<section id="alerts" class="wrap section"><div class="alerts"><div><h2>' + esc(t('alerts.title')) + '</h2><p>' + esc(t('alerts.sub')) + '</p>' +
      '<code class="code">/subscribe field=coding country=' + esc(c === 'OTHER' ? 'ID' : c) + ' minpay=25</code></div>' + bot + '</div></section>';

    html += '<section id="guides" class="wrap section"><h2>' + esc(t('guides.title')) + '</h2><p class="sub">' + esc(t('guides.sub')) + '</p><div class="grid grid-guides">' +
      [['Mercor', 'guide.1'], ['DataAnnotation', 'guide.2'], [t('guide.payments'), 'guide.3']].map(function (g) {
        return '<div class="card guide-card"><span class="kicker">' + esc(g[0]) + '</span><b>' + esc(t(g[1])) + '</b><span><span class="soon">' + esc(t('soon')) + '</span></span></div>';
      }).join('') + '</div></section>';

    html += '<section id="scam" class="wrap section"><div class="card scam"><span class="scam-icon">' + SHIELD + '</span><div><strong style="font-size:18px">' + esc(t('scam.title')) + '</strong><span class="muted">' + esc(t('scam.sub')) + '</span></div><span class="soon">' + esc(t('soon')) + '</span></div></section>';

    root.innerHTML = html;
    $('#home-country', root).addEventListener('change', function (e) { setCountry(e.target.value); render(); });
  }

  // ---------- page: job list ----------
  var LIST_DEFAULTS = { q: '', field: '', platform: '', minpay: '', nopay: '', posted: '', noexp: '', hideold: '', all: '', sort: 'newest', page: '1' };
  function readState() {
    var p = new URLSearchParams(location.search), s = {};
    Object.keys(LIST_DEFAULTS).forEach(function (k) { s[k] = p.get(k) || LIST_DEFAULTS[k]; });
    return s;
  }
  function writeState(s) {
    var p = new URLSearchParams();
    Object.keys(s).forEach(function (k) { if (s[k] && s[k] !== LIST_DEFAULTS[k]) p.set(k, s[k]); });
    var qs = p.toString();
    history.replaceState(null, '', location.pathname + (qs ? '?' + qs : ''));
  }
  function list(s, key) { return s[key] ? s[key].split(',') : []; }
  function filterJobs(s, c, ignoreEligibility) {
    var q = s.q.trim().toLowerCase(), fields = list(s, 'field'), plats = list(s, 'platform');
    var minpay = parseFloat(s.minpay), maxAge = parseInt(s.posted, 10);
    return DATA.jobs.filter(function (j) {
      if (q && (j.title + ' ' + j.excerpt + ' ' + platformName(j.platform)).toLowerCase().indexOf(q) < 0) return false;
      if (fields.length && fields.indexOf(j.field) < 0) return false;
      if (plats.length && plats.indexOf(j.platform) < 0) return false;
      if (s.nopay && j.pay_min == null && j.pay_max == null) return false;
      if (!isNaN(minpay)) { var h = hourly(j); if (h === null || h < minpay) return false; }
      var d = daysSince(j.posted);
      if (!isNaN(maxAge) && (d === null || d >= maxAge)) return false;
      if (s.noexp && !j.no_exp) return false;
      if (s.hideold && d !== null && d > 60) return false;
      if (!ignoreEligibility && !s.all && eligibility(j, c) === 'no') return false;
      return true;
    });
  }
  function renderList(root) {
    var s = readState(), c = country(), counts = platformCounts();
    var fieldCounts = {};
    DATA.jobs.forEach(function (j) { fieldCounts[j.field] = (fieldCounts[j.field] || 0) + 1; });
    function check(name, value, label, count, on) {
      return '<label class="check"><input type="checkbox" data-multi="' + name + '" value="' + esc(value) + '"' + (on ? ' checked' : '') + '>' + esc(label) +
        (count != null ? '<span class="count">' + esc(num(count)) + '</span>' : '') + '</label>';
    }
    function flag(name, label) {
      return '<label class="check"><input type="checkbox" data-flag="' + name + '"' + (s[name] ? ' checked' : '') + '>' + esc(label) + '</label>';
    }
    function radio(value, label) {
      return '<label class="check"><input type="radio" name="posted" value="' + value + '"' + (s.posted === value ? ' checked' : '') + '>' + esc(label) + '</label>';
    }
    var fields = list(s, 'field'), plats = list(s, 'platform');
    root.innerHTML = '<div class="wrap wide">' +
      '<div class="page-head"><div><h1>' + esc(t('list.title')) + '</h1><p class="muted" style="margin:6px 0 0" id="list-count"></p></div>' +
      '<label class="sortlabel">' + esc(t('sort.label')) + '<select class="input input-sm" id="sort" style="width:auto">' +
      '<option value="newest"' + (s.sort === 'newest' ? ' selected' : '') + '>' + esc(t('sort.newest')) + '</option>' +
      '<option value="pay"' + (s.sort === 'pay' ? ' selected' : '') + '>' + esc(t('sort.pay')) + '</option></select></label></div>' +
      '<div class="layout">' +
      '<details class="card filters-box"' + (window.matchMedia('(min-width: 641px)').matches ? ' open' : '') + '><summary>' + esc(t('f.title')) + '</summary>' +
      '<form class="card filters" id="filters" aria-label="' + esc(t('f.title')) + '" onsubmit="return false">' +
      '<div style="display:flex;justify-content:space-between;align-items:center"><strong>' + esc(t('f.title')) + '</strong><button type="button" class="linkbtn" id="clear" style="min-height:44px">' + esc(t('f.clear')) + '</button></div>' +
      '<label class="stack">' + esc(t('f.keyword')) + '<input class="input input-sm" type="search" id="q" value="' + esc(s.q) + '" placeholder="' + esc(t('f.keywordPh')) + '"></label>' +
      '<fieldset class="can-apply"><legend>' + esc(t('f.canApply')) + '</legend>' +
      '<label class="stack" style="color:#3A4660">' + esc(t('search.country')) + '<select class="input input-sm" id="country">' + countryOptions(c) + '</select></label>' +
      '<label class="check"><input type="checkbox" id="hide"' + (s.all ? '' : ' checked') + '>' + esc(t('f.hide')) + '</label></fieldset>' +
      '<fieldset><legend>' + esc(t('f.platform')) + '</legend>' + Object.keys(counts).map(function (p) { return check('platform', p, platformName(p), counts[p], plats.indexOf(p) >= 0); }).join('') + '</fieldset>' +
      '<fieldset><legend>' + esc(t('f.field')) + '</legend>' + FIELDS.concat(['other']).map(function (f) { return check('field', f, fieldName(f), fieldCounts[f] || 0, fields.indexOf(f) >= 0); }).join('') + '</fieldset>' +
      '<fieldset><legend>' + esc(t('f.pay')) + '</legend><label class="stack" style="font-weight:500">' + esc(t('f.minPay')) + '<input class="input input-sm" type="number" min="0" step="5" id="minpay" value="' + esc(s.minpay) + '" placeholder="25"></label>' + flag('nopay', t('f.hideNoPay')) + '</fieldset>' +
      '<fieldset><legend>' + esc(t('f.posted')) + '</legend>' + radio('', t('f.any')) + radio('1', t('f.d1')) + radio('7', t('f.d7')) + radio('30', t('f.d30')) + '</fieldset>' +
      '<fieldset><legend>' + esc(t('f.other')) + '</legend>' + flag('noexp', t('f.noExp')) + flag('hideold', t('f.hideOld')) + '</fieldset>' +
      '</form></details><div class="results" id="results" aria-live="polite"></div></div></div>';

    function update(resetPage) {
      if (resetPage) s.page = '1';
      writeState(s);
      renderResults(s);
    }
    var form = $('#filters', root);
    var qTimer;
    $('#q', root).addEventListener('input', function (e) { clearTimeout(qTimer); qTimer = setTimeout(function () { s.q = e.target.value; update(true); }, 200); });
    $('#minpay', root).addEventListener('input', function (e) { s.minpay = e.target.value; update(true); });
    $('#country', root).addEventListener('change', function (e) { setCountry(e.target.value); update(true); });
    $('#hide', root).addEventListener('change', function (e) { s.all = e.target.checked ? '' : '1'; update(true); });
    $('#sort', root).addEventListener('change', function (e) { s.sort = e.target.value; update(true); });
    form.addEventListener('change', function (e) {
      var el = e.target;
      if (el.dataset.multi) {
        s[el.dataset.multi] = $$('input[data-multi="' + el.dataset.multi + '"]:checked', form).map(function (x) { return x.value; }).join(',');
        update(true);
      } else if (el.dataset.flag) { s[el.dataset.flag] = el.checked ? '1' : ''; update(true); }
      else if (el.name === 'posted') { s.posted = el.value; update(true); }
    });
    $('#clear', root).addEventListener('click', function () {
      var keep = s.sort; s = Object.assign({}, LIST_DEFAULTS, { sort: keep });
      writeState(s); render();
    });
    renderResults(s);
  }
  function renderResults(s) {
    var c = country(), box = $('#results');
    var shown = filterJobs(s, c, false), withIneligible = filterJobs(s, c, true);
    var hidden = withIneligible.length - shown.length;
    shown.sort(s.sort === 'pay'
      ? function (a, b) { var x = hourly(a), y = hourly(b); return (y === null ? -1 : y) - (x === null ? -1 : x) || byNewest(a, b); }
      : byNewest);
    var per = CONFIG.perPage, pages = Math.max(1, Math.ceil(shown.length / per));
    var page = Math.min(Math.max(1, parseInt(s.page, 10) || 1), pages);
    var slice = shown.slice((page - 1) * per, page * per);
    var filtered = shown.length !== DATA.total;
    $('#list-count').innerHTML = '<strong style="color:var(--ink)">' + esc(filtered ? t('list.match', { n: num(shown.length), t: num(DATA.total) }) : t('list.count', { n: num(DATA.total) })) + '</strong> · ' + esc(t('list.checked', { t: timeLabel(DATA.checked_at) }));

    var chips = [];
    if (s.q) chips.push(['q', '“' + s.q + '”']);
    list(s, 'platform').forEach(function (p) { chips.push(['platform:' + p, platformName(p)]); });
    list(s, 'field').forEach(function (f) { chips.push(['field:' + f, fieldName(f)]); });
    if (s.minpay) chips.push(['minpay', t('chip.minPay', { n: s.minpay })]);
    if (!s.all) chips.push(['all', t('chip.hide')]);
    var html = '';
    if (chips.length) {
      html += '<div class="chips"><span class="muted" style="font-size:13px;font-weight:600">' + esc(t('f.active')) + '</span>' + chips.map(function (ch) {
        return '<span class="chip">' + esc(ch[1]) + '<button type="button" data-chip="' + esc(ch[0]) + '" aria-label="' + esc(t('f.remove', { x: ch[1] })) + '">×</button></span>';
      }).join('') + '</div>';
    }
    if (!slice.length) html += '<div class="card empty">' + esc(t('list.empty')) + '</div>';
    html += slice.map(function (j) {
      var on = isSaved(j.id);
      return '<article class="card row"><div class="main"><div class="meta"><b>' + esc(platformName(j.platform)) + '</b><span>' + esc(fieldName(j.field)) + '</span><span>· ' + esc(postedLabel(j.posted)) + '</span></div>' +
        '<a class="job-title" href="' + jobHref(j) + '">' + esc(j.title) + '</a>' +
        '<div class="badges"><span class="pay">' + esc(payLabel(j)) + '</span>' + eligBadge(j, c) + signalBadges(j) + '</div></div>' +
        '<div class="actions"><button type="button" class="icon-btn" data-save="' + esc(j.id) + '" aria-pressed="' + on + '" aria-label="' + esc(on ? t('list.saved') : t('list.save')) + '" title="' + esc(on ? t('list.saved') : t('list.save')) + '">' + BOOKMARK + '</button>' +
        '<a class="btn btn-primary btn-sm" href="' + jobHref(j) + '">' + esc(t('list.view')) + '</a></div></article>';
    }).join('');
    if (hidden > 0) html += '<p class="note" style="font-size:14px">' + esc(t('list.hidden', { n: num(hidden) })) + ' <button type="button" class="linkbtn" data-chip="all">' + esc(t('list.showAll')) + '</button></p>';
    if (pages > 1) {
      var nums = [];
      for (var i = 1; i <= pages; i++) if (i === 1 || i === pages || Math.abs(i - page) <= 1) nums.push(i);
      html += '<nav class="pager" aria-label="' + esc(t('pager.label')) + '"><button type="button" data-page="' + (page - 1) + '"' + (page === 1 ? ' disabled' : '') + '>' + esc(t('pager.prev')) + '</button>';
      var last = 0;
      nums.forEach(function (n) {
        if (n - last > 1) html += '<span class="muted">…</span>';
        html += '<button type="button" data-page="' + n + '"' + (n === page ? ' aria-current="page"' : '') + '>' + n + '</button>';
        last = n;
      });
      html += '<button type="button" data-page="' + (page + 1) + '"' + (page === pages ? ' disabled' : '') + '>' + esc(t('pager.next')) + '</button></nav>';
    }
    var alertLink = CONFIG.telegramUrl ? '<a class="btn btn-primary btn-sm" href="' + esc(safeUrl(CONFIG.telegramUrl)) + '" rel="noopener">' + esc(t('nudge.button')) + '</a>'
      : '<span class="soon">' + esc(t('soon')) + '</span>';
    html += '<div class="nudge"><span>' + t('nudge.text') + '</span>' + alertLink + '</div>';
    html += '<p class="note">' + esc(t('refNote')) + '</p>';
    box.innerHTML = html;

    $$('[data-chip]', box).forEach(function (b) {
      b.addEventListener('click', function () {
        var key = b.dataset.chip, parts = key.split(':');
        if (parts.length === 2) s[parts[0]] = list(s, parts[0]).filter(function (v) { return v !== parts[1]; }).join(',');
        else if (key === 'all') s.all = s.all ? '' : '1';
        else s[key] = '';
        s.page = '1'; writeState(s); render();
      });
    });
    $$('[data-page]', box).forEach(function (b) {
      b.addEventListener('click', function () { s.page = b.dataset.page; writeState(s); renderResults(s); window.scrollTo(0, 0); });
    });
    $$('[data-save]', box).forEach(function (b) {
      b.addEventListener('click', function () {
        var on = toggleSaved(b.dataset.save);
        b.setAttribute('aria-pressed', on); b.setAttribute('aria-label', on ? t('list.saved') : t('list.save')); b.title = on ? t('list.saved') : t('list.save');
      });
    });
  }

  // ---------- page: job detail ----------
  function renderDetail(root) {
    var id = new URLSearchParams(location.search).get('id'), c = country();
    var j = DATA.jobs.filter(function (x) { return x.id === id; })[0];
    if (!j) {
      root.innerHTML = '<div class="wrap wide"><div class="card empty" style="margin-top:40px"><p>' + esc(t('d.notFound')) + '</p><a class="btn btn-primary btn-sm" href="jobs.html">' + esc(t('d.back')) + '</a></div></div>';
      document.title = t('meta.jobs');
      return;
    }
    document.title = t('meta.job', { title: j.title });
    var p = platformName(j.platform), e = eligibility(j, c), cn = t('country.' + c);
    var eligPanel = {
      ok: ['elig-ok', CHECK, t('d.okTitle', { c: cn }), t('d.okBody', { c: cn })],
      any: ['elig-ok', CHECK, t('d.anyTitle'), t('d.anyBody')],
      no: ['elig-no', ALERT, t('d.noTitle', { c: cn }), t('d.noBody', { list: (j.restricted_to || []).join(', ') })],
      unknown: ['elig-na', ALERT, t('d.naTitle'), t('d.naBody', { p: p })]
    }[e];
    var similar = DATA.jobs.filter(function (x) { return x.id !== j.id && x.field === j.field && eligibility(x, c) !== 'no'; })
      .sort(byNewest).slice(0, 4);
    var on = isSaved(j.id);
    var bot = CONFIG.telegramUrl ? '<a class="btn btn-primary btn-sm" href="' + esc(safeUrl(CONFIG.telegramUrl)) + '" rel="noopener">' + esc(t('alerts.open')) + '</a>' : '<span class="soon" style="align-self:flex-start">' + esc(t('soon')) + '</span>';

    root.innerHTML = '<div class="wrap wide">' +
      '<nav class="crumbs" aria-label="Breadcrumb"><a href="jobs.html">' + esc(t('d.jobs')) + '</a><span aria-hidden="true">›</span><a href="jobs.html?field=' + esc(j.field) + '">' + esc(fieldName(j.field)) + '</a><span aria-hidden="true">›</span><span aria-current="page">' + esc(j.title) + '</span></nav>' +
      '<div class="layout"><div class="detail-main">' +
      '<section class="card panel"><div class="muted" style="font-size:14px"><b style="color:var(--ink)">' + esc(p) + '</b> · ' + esc(t('d.listedOn', { p: p })) + '</div>' +
      '<h1>' + esc(j.title) + '</h1><div class="badges" style="font-size:13px">' + eligBadge(j, c) + (j.type ? '<span class="badge b-na">' + esc(j.type) + '</span>' : '') + signalBadges(j) + '</div>' +
      '<dl class="facts"><div><dt>' + esc(t('d.pay')) + '</dt><dd class="big">' + esc(payLabel(j)) + '</dd></div>' +
      '<div><dt>' + esc(t('d.location')) + '</dt><dd>' + esc(j.location || t('d.notStated')) + '</dd></div>' +
      '<div><dt>' + esc(t('d.posted')) + '</dt><dd>' + esc(postedLabel(j.posted)) + '</dd></div>' +
      '<div><dt>' + esc(t('d.checked')) + '</dt><dd>' + esc(timeLabel(DATA.checked_at)) + '</dd></div></dl></section>' +
      '<section class="elig ' + eligPanel[0] + '"><span class="dot">' + eligPanel[1] + '</span><div><strong>' + esc(eligPanel[2]) + '</strong><span>' + esc(eligPanel[3]) + ' </span>' +
      '<label class="sr-only" for="d-country">' + esc(t('search.country')) + '</label><select id="d-country" class="input input-sm" style="width:auto;margin-top:10px;display:block">' + countryOptions(c) + '</select></div></section>' +
      '<section class="card panel"><h2>' + esc(t('d.about')) + '</h2>' +
      (j.excerpt ? '<p class="prose">' + esc(j.excerpt) + '</p><p class="note" style="margin:0">' + esc(t('d.excerpt')) + ' <a href="' + esc(applyHref(j)) + '" rel="noopener sponsored">' + esc(t('d.readFull', { p: p })) + '</a></p>'
        : '<p class="prose muted">' + esc(t('d.noDesc', { p: p })) + '</p><p class="note" style="margin:0"><a href="' + esc(applyHref(j)) + '" rel="noopener sponsored">' + esc(t('d.readFull', { p: p })) + '</a></p>') +
      '</section></div>' +
      '<aside class="detail-side"><section class="card apply-card"><div class="price">' + esc(payLabel(j)) + '</div>' +
      '<a class="btn btn-primary" href="' + esc(applyHref(j)) + '" rel="noopener sponsored">' + esc(t('d.apply', { p: p })) + ARROW + '</a>' +
      '<button type="button" class="btn btn-ghost btn-sm" id="save" aria-pressed="' + on + '">' + BOOKMARK + '<span>' + esc(on ? t('list.saved') : t('list.save')) + '</span></button>' +
      (j.ref ? '<p class="note" style="margin:0;font-size:12px">' + esc(t('d.refNote', { p: p })) + '</p>' : '') + '</section>' +
      '<section class="dark-card"><strong>' + esc(t('d.alertTitle')) + '</strong><span>' + esc(t('d.alertBody', { f: fieldName(j.field).toLowerCase(), c: cn })) + '</span>' +
      '<code class="code">/subscribe field=' + esc(j.field) + ' country=' + esc(c === 'OTHER' ? 'ID' : c) + '</code>' + bot + '</section>' +
      (similar.length ? '<section class="card similar" style="padding:20px 22px"><strong style="display:block;margin-bottom:6px">' + esc(t('d.similar')) + '</strong>' + similar.map(function (x) {
        return '<a href="' + jobHref(x) + '"><b style="font-size:15px;line-height:1.4">' + esc(x.title) + '</b><span>' + esc(platformName(x.platform)) + ' · ' + esc(payLabel(x)) + '</span></a>';
      }).join('') + '</section>' : '') +
      '<section class="warn-card"><strong>' + esc(t('d.warnTitle')) + '</strong><span>' + esc(t('d.warnBody', { p: p })) + '</span><a href="index.html#scam" style="color:inherit;font-weight:600;text-decoration:underline">' + esc(t('nav.scam')) + '</a></section>' +
      '</aside></div></div>';

    $('#d-country', root).addEventListener('change', function (ev) { setCountry(ev.target.value); render(); });
    $('#save', root).addEventListener('click', function (ev) {
      var b = ev.currentTarget, now = toggleSaved(j.id);
      b.setAttribute('aria-pressed', now); $('span', b).textContent = now ? t('list.saved') : t('list.save');
    });
  }

  // ---------- boot ----------
  function render() {
    document.documentElement.lang = lang;
    var app = $('#app');
    $('#site-header').innerHTML = header(PAGE);
    $$('#site-header [data-lang]').forEach(function (b) {
      b.addEventListener('click', function () { lang = b.dataset.lang; store.set('lang', lang); render(); });
    });
    if (ERROR || !DATA) {
      app.innerHTML = '<div class="wrap"><div class="card empty" style="margin-top:40px">' + esc(ERROR ? t('loadError') : t('loading')) + '</div></div>';
    } else if (PAGE === 'home') { document.title = t('meta.home'); renderHome(app); }
    else if (PAGE === 'jobs') { document.title = t('meta.jobs'); renderList(app); }
    else if (PAGE === 'job') { renderDetail(app); }
    $('#site-footer').innerHTML = footer();
  }
  window.App = {
    start: function (page) {
      PAGE = page;
      render();
      load().then(render);
    }
  };
})();
