// Codavibe one-click refresh: reads micro1 or AfterQuery jobs in Abdul's own browser
// (both block cloud servers) and uploads them to n8n, which starts the normal crawler.
// Click the bookmark on a jobs.micro1.ai/post/ page or on experts.afterquery.com.
(async function () {
  var WEBHOOK = '__WEBHOOK__';
  var KEY = '__KEY__';
  var DRY = typeof window.__codavibeDry !== 'undefined' && window.__codavibeDry;

  var box = document.getElementById('codavibe-refresh') || document.createElement('div');
  box.id = 'codavibe-refresh';
  box.style.cssText = 'position:fixed;z-index:2147483647;right:16px;bottom:16px;max-width:360px;padding:14px 16px;' +
    'background:#14112b;color:#fff;font:14px/1.45 system-ui,sans-serif;border-radius:12px;box-shadow:0 8px 30px rgba(0,0,0,.35)';
  var shown = !!document.body;
  if (shown) document.body.appendChild(box);
  function say(text, done) {
    if (!shown) { if (done) alert('Codavibe refresh\n\n' + text.replace(/<br>/g, '\n').replace(/<[^>]+>/g, '')); return; }
    box.innerHTML = '<b>Codavibe refresh</b><br>' + text + (done ? '<br><a href="#" style="color:#a99cff" ' +
      'onclick="this.parentNode.remove();return false">Close</a>' : '');
  }

  // ---- micro1: the same pages and data the sitemap crawler reads ----
  function flightText(html) {
    var out = '', re = /self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)/g, m;
    while ((m = re.exec(html))) { try { out += JSON.parse(m[1]); } catch (e) {} }
    return out;
  }
  function postingsIn(obj) {
    var found = [];
    (function walk(o) {
      if (Array.isArray(o)) { o.forEach(walk); return; }
      if (!o || typeof o !== 'object') return;
      var t = o['@type'];
      if (t === 'JobPosting' || (Array.isArray(t) && t.indexOf('JobPosting') >= 0)) { found.push(o); return; }
      if (o['@graph']) walk(o['@graph']);
    })(obj);
    return found;
  }
  // The JSON object around a marker: walk back to each '{' and try to read a balanced object.
  function objectAt(text, start) {
    var depth = 0, inStr = false, esc = false;
    for (var i = start; i < text.length; i++) {
      var c = text[i];
      if (inStr) { if (esc) esc = false; else if (c === '\\') esc = true; else if (c === '"') inStr = false; continue; }
      if (c === '"') inStr = true;
      else if (c === '{') depth++;
      else if (c === '}') { depth--; if (depth === 0) { try { return JSON.parse(text.slice(start, i + 1)); } catch (e) { return null; } } }
    }
    return null;
  }
  function findObject(text, marker, accept) {
    var from = 0, hit;
    while ((hit = text.indexOf(marker, from)) >= 0) {
      var start = hit;
      for (var n = 0; n < 60; n++) {
        start = text.lastIndexOf('{', start - 1);
        if (start < 0) break;
        var o = objectAt(text, start);
        if (o && accept(o)) return o;
      }
      from = hit + marker.length;
    }
    return null;
  }
  function readMicro1Page(html) {
    var posting = null, m, ld = /<script[^>]*type=["']application\/ld\+json["'][^>]*>([\s\S]*?)<\/script>/gi;
    while (!posting && (m = ld.exec(html))) {
      try { posting = postingsIn(JSON.parse(m[1].trim()))[0] || null; } catch (e) {}
    }
    var flight = flightText(html);
    if (!posting) {
      var re = /"__html"\s*:\s*("(?:[^"\\]|\\.)*")/g;
      while (!posting && (m = re.exec(flight))) {
        try { posting = postingsIn(JSON.parse(JSON.parse(m[1])))[0] || null; } catch (e) {}
      }
    }
    if (!posting) {
      var obj = findObject(flight, '"JobPosting"', function (o) { return postingsIn(o).length > 0; });
      posting = obj ? postingsIn(obj)[0] : null;
    }
    var record = findObject(flight, '"client_job_id"', function (o) { return o && typeof o === 'object' && 'job_status' in o; });
    var keep = null;  // only what the crawler reads: status and pay
    if (record) {
      keep = {};
      ['job_status', 'ideal_hourly_rate', 'ideal_monthly_salary_min', 'ideal_monthly_salary_max',
       'ideal_yearly_compensation'].forEach(function (k) { keep[k] = record[k] === undefined ? null : record[k]; });
    }
    return { posting: posting, record: keep };
  }
  async function micro1() {
    say('Reading the micro1 job list…');
    var xml = await (await fetch('/sitemap.xml', { cache: 'no-store' })).text();
    var urls = [], re = /<loc>\s*([^<]*?)\s*<\/loc>/g, m;
    while ((m = re.exec(xml))) if (m[1].indexOf('/post/') >= 0 && urls.indexOf(m[1]) < 0) urls.push(m[1]);
    urls = urls.slice(0, 800);
    var items = [], failed = 0, done = 0, next = 0;
    async function worker() {
      while (next < urls.length) {
        var url = urls[next++];
        try {
          var r = await fetch(url, { cache: 'no-store' });
          if (r.ok) {
            var got = readMicro1Page(await r.text());
            if (got.posting) items.push({ url: url, posting: got.posting, record: got.record });
          } else failed++;
        } catch (e) { failed++; }
        done++;
        if (done % 10 === 0 || done === urls.length) say('Reading micro1 jobs: ' + done + ' / ' + urls.length + ' pages');
        await new Promise(function (res) { setTimeout(res, 150); });
      }
    }
    await Promise.all([worker(), worker(), worker(), worker()]);
    return { site: 'micro1', items: items, pages: urls.length, failed: failed };
  }

  // ---- AfterQuery: the public listing behind experts.afterquery.com/apply ----
  async function afterquery() {
    say('Reading the AfterQuery job list…');
    var r = await fetch('/api/jobs/listings', { cache: 'no-store', headers: { accept: 'application/json' } });
    if (!r.ok) throw new Error('AfterQuery answered ' + r.status + '. Reload the page, then click the bookmark again.');
    var data = await r.json();
    var n = ((data.jobs || []).length) + ((data.pools || []).length);
    return { site: 'afterquery', items: data, pages: n, failed: 0 };
  }

  // ---- Turing: your own referral link for each job (needs you logged in to work.turing.com) ----
  async function send(body) {
    body.key = KEY;
    var r = await fetch(WEBHOOK, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
    var answer = {};
    try { answer = await r.json(); } catch (e) {}
    if (!r.ok || !answer.ok) throw new Error((answer && answer.error) || ('n8n answered ' + r.status));
    return answer;
  }
  async function turing() {
    say('Reading the Turing job list…');
    var list = await (await fetch('/api/jobs/all', { method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ pageNumber: 1, pageSize: 1000 }) })).json();
    var ids = (list.jobs || []).map(function (j) { return j.id; }).filter(Boolean);
    if (!ids.length) throw new Error('No Turing jobs found. Nothing was sent.');
    say('Checking which jobs already have your link…');
    var known = (await send({ site: 'turing', action: 'known' })).known || [];
    var missing = ids.filter(function (id) { return known.indexOf('turing:' + id) < 0; });
    if (!missing.length) return 'All ' + ids.length + ' Turing jobs already have your referral link.';
    if (DRY) { window.__codavibeResult = { ids: ids, missing: missing }; return 'Test only: ' + missing.length + ' of ' + ids.length + ' jobs need a link, nothing fetched.'; }
    var token = localStorage.getItem('token') || '';
    if (!token) throw new Error('Log in to Turing first, then click the bookmark again.');
    var auth = 'Bearer ' + (token.charAt(0) === '"' ? JSON.parse(token) : token);
    var batch = [], saved = 0, failed = 0;
    for (var i = 0; i < missing.length; i++) {
      say('Getting your Turing referral links: ' + (i + 1) + ' / ' + missing.length);
      try {
        // Turing's own pages send your login token (kept in this browser) the same way; it only goes to work.turing.com.
        var r = await fetch('/api/referrals/link?jobId=' + missing[i], { headers: { accept: 'application/json', authorization: auth } });
        if (r.status === 401 || r.status === 403) throw new Error('Log in to Turing first, then click the bookmark again.');
        var url = r.ok ? ((await r.json()).data || {}).referralURL : '';
        if (url) batch.push({ job_key: 'turing:' + missing[i], url: url }); else failed++;
      } catch (e) {
        if (/Log in/.test(e.message)) throw e;
        failed++;
      }
      if (batch.length === 25 || (i === missing.length - 1 && batch.length)) { saved += (await send({ site: 'turing', items: batch })).saved || 0; batch = []; }
      await new Promise(function (res) { setTimeout(res, 800); });
    }
    return 'Done: ' + saved + ' new Turing referral links saved (' + (ids.length - missing.length) + ' already known' +
      (failed ? ', ' + failed + ' could not be made' : '') + ').<br>They show on the site after its next update (every 3 hours).';
  }

  try {
    var host = location.hostname, got;
    if (host === 'work.turing.com') { say(await turing(), true); return; }
    if (host === 'jobs.micro1.ai') got = await micro1();
    else if (host === 'experts.afterquery.com') got = await afterquery();
    else {
      // micro1's other pages end here too: its member area opens jobs in an overlay, with no job page to go to.
      // Every jobs.micro1.ai/post/ address works, even after that job closes (checked 27 Dec 2026).
      say('Open a <a style="color:#a99cff" href="https://jobs.micro1.ai/post/10fde824-3183-472a-b5e7-e226b783bece">micro1 job</a>, ' +
          '<a style="color:#a99cff" href="https://experts.afterquery.com/apply">AfterQuery</a> or ' +
          '<a style="color:#a99cff" href="https://work.turing.com/jobs">Turing jobs</a>, then click the bookmark there.', true);
      return;
    }
    var count = got.site === 'micro1' ? got.items.length : got.pages;
    if (!count) throw new Error('No jobs found on this page. Nothing was sent.');
    if (DRY) { window.__codavibeResult = got; say('Test only: ' + count + ' jobs read, nothing sent.', true); return; }
    say('Sending ' + count + ' jobs to Codavibe…');
    var r = await fetch(WEBHOOK, {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ key: KEY, site: got.site, items: got.items, pages: got.pages, failed: got.failed })
    });
    var answer = {};
    try { answer = await r.json(); } catch (e) {}
    if (!r.ok || !answer.ok) throw new Error((answer && answer.error) || ('n8n answered ' + r.status));
    say('Done: ' + count + ' ' + (got.site === 'micro1' ? 'micro1' : 'AfterQuery') + ' jobs uploaded' +
        (got.failed ? ' (' + got.failed + ' pages could not be read)' : '') +
        '.<br>The crawler is saving them now; they show on the site after the next update (every 3 hours).', true);
  } catch (e) {
    say('Stopped: ' + (e && e.message ? e.message : e), true);
  }
})();
