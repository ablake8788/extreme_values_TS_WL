/*
 * source.js - step 1 "API": the same, from an API that sends JSON (TS and WL pages;
 * /api/source/api/...), and step 1 "Live system": pick a site and point (metadata from
 * ScyllaDB), a date range, and load the readings from InfluxDB. The server
 * saves them like an uploaded file, so steps 2-6 work exactly the same.
 * Endpoints: /api/source/status, /sites, /points, /load (routes/source.py).
 */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const KIND = ($('apiLoadBtn') && $('apiLoadBtn').dataset.kind) || 'ts';
  const LS = KIND === 'wl' ? 'tal_live_source_wl' : 'tal_live_source';      // TS and WL remember their own choice
  let status = null, loadedSites = false, loadedApi = false;

  function remember(k, v) { try { const o = JSON.parse(localStorage.getItem(LS) || '{}'); o[k] = v; localStorage.setItem(LS, JSON.stringify(o)); } catch (e) { /* storage blocked */ } }
  function recall(k) { try { return (JSON.parse(localStorage.getItem(LS) || '{}'))[k] || ''; } catch (e) { return ''; } }
  function say(msg, err, id) { const p = $(id || 'liveStatus'); p.textContent = msg; p.classList.toggle('live-error', !!err); }
  async function getJSON(url, opts) {
    const r = await fetch(url, opts);
    let d = {};
    try { d = await r.json(); } catch (e) { /* not JSON */ }
    if (!r.ok) throw new Error(d.error || `Request failed (${r.status})`);
    return d;
  }
  const ymd = (d) => d.toISOString().slice(0, 10);

  function fillSelect(sel, items, value, label) {
    sel.innerHTML = items.map((it) => `<option value="${String(it.value).replace(/"/g, '&quot;')}">${label(it)}</option>`).join('');
    if (value && items.some((it) => it.value === value)) sel.value = value;
  }
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));

  async function loadSites() {
    if (loadedSites) return;
    try {
      status = status || await getJSON('/api/source/status');
      if (!status.configured) {
        $('liveSite').innerHTML = '<option value="">Not configured</option>';
        $('liveLoadBtn').disabled = true;
        say('Live system is not set up on this computer yet. Add ' + status.missing.join(', ') +
            ' to config.local.ini (see info_main\\data_interface), then restart the app.', true);
        return;
      }
      const d = await getJSON('/api/source/sites');
      const items = d.sites.map((s) => ({ value: s.site_id, s }));
      if (!items.length) { $('liveSite').innerHTML = '<option value="">No sites</option>'; say('ScyllaDB has no active sites.', true); return; }
      fillSelect($('liveSite'), items, recall('site'), (it) => esc(it.s.site_name + (it.s.city ? ' — ' + it.s.city : '')));
      loadedSites = true;
      say('');
      await loadPoints();
    } catch (e) {
      $('liveSite').innerHTML = '<option value="">Unavailable</option>';
      say(e.message, true);
    }
  }

  async function loadPoints() {
    const site = $('liveSite').value;
    $('livePoint').innerHTML = '<option value="">Loading…</option>';
    if (!site) return;
    remember('site', site);
    try {
      const d = await getJSON('/api/source/points?site_id=' + encodeURIComponent(site));
      const items = d.points.map((p) => ({ value: p.point_id, p }));
      if (!items.length) { $('livePoint').innerHTML = '<option value="">No points</option>'; return; }
      fillSelect($('livePoint'), items, recall('point'), (it) => esc(it.p.point_name + (it.p.units ? ' [' + it.p.units + ']' : '')));
    } catch (e) {
      $('livePoint').innerHTML = '<option value="">Unavailable</option>';
      say(e.message, true);
    }
  }

  async function load() {
    const body = { site_id: $('liveSite').value, point_id: $('livePoint').value,
                   date_from: $('liveFrom').value, date_to: $('liveTo').value };
    if (!body.site_id || !body.point_id) { say('Choose a site and a point.', true); return; }
    if (!body.date_from || !body.date_to) { say('Choose the From and To dates.', true); return; }
    remember('point', body.point_id); remember('from', body.date_from); remember('to', body.date_to);
    const btn = $('liveLoadBtn');
    btn.disabled = true; say('Loading readings from InfluxDB…');
    try {
      const d = await getJSON('/api/source/load', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const fi = $('fileInput'); if (fi) fi.value = '';          // the AI report now names the live point, not an old file
      window.TAL_SOURCE_LABEL = d.source ? `${d.source.site_name}, ${d.source.point_name}` : '';
      window.onDataLoaded(d, $('liveStatus'));
      $('liveStatus').classList.remove('live-error');
    } catch (e) {
      say(e.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  // ---- API (JSON)
  const sayApi = (msg, err) => say(msg, err, 'apiStatus');

  // the days with data (when the API says) for the chosen site, or for all sites together
  let apiSites = [], apiMaxDays = 731;
  function apiRange() {
    const id = $('apiSite').value;
    const s = apiSites.filter((x) => (!id || x.site_id === id) && x.data_from && x.data_to);
    if (!s.length) return null;
    const to = s.map((x) => x.data_to).sort().pop();
    const first = new Date(to + 'T12:00:00'); first.setDate(first.getDate() - (apiMaxDays - 1));
    const from = [s.map((x) => x.data_from).sort()[0], ymd(first)].sort().pop();
    return { from, to };
  }
  // dates without any data are changed to the days that have data
  function fitApiDates() {
    const r = apiRange();
    if (!r) { sayApi(''); return; }
    const a = $('apiFrom').value, b = $('apiTo').value;
    if (!a || !b || a > r.to || b < r.from) { $('apiFrom').value = r.from; $('apiTo').value = r.to; }
    sayApi(`Data available: ${r.from} to ${r.to}.`);
  }

  async function loadApiSites() {
    if (loadedApi) return;
    try {
      const st = await getJSON('/api/source/api/status');
      if (!st.configured) {
        $('apiSite').innerHTML = '<option value="">Not configured</option>';
        $('apiLoadBtn').disabled = true;
        sayApi(window.TAL_ROLE === 'client' ? st.problem :
          (st.problem || 'The API is not set up yet: add ' + st.missing.join(' and ') + ' to config.local.ini') +
          ' (see upstream\\api_contract.md), then restart the app.', true);
        return;
      }
      const d = await getJSON('/api/source/api/sites?kind=' + KIND);
      if (!d.sites.length) { $('apiSite').innerHTML = '<option value="">No sites</option>'; sayApi(d.note || (window.TAL_ROLE === 'client' ? 'The API has no sites for your account.' : 'The API has no sites.'), true); return; }
      const items = [{ value: '', s: { site_name: 'All sites' } }].concat(d.sites.map((s) => ({ value: s.site_id, s })));
      fillSelect($('apiSite'), items, recall('apiSite'), (it) => esc(it.s.site_name));
      apiSites = d.sites; apiMaxDays = st.max_days || apiMaxDays;
      loadedApi = true;
      fitApiDates();
    } catch (e) {
      $('apiSite').innerHTML = '<option value="">Unavailable</option>';
      sayApi(e.message, true);
    }
  }

  async function loadApi() {
    if (!loadedApi) { await loadApiSites(); if (!loadedApi) return; }      // e.g. the API was down before
    const body = { site_id: $('apiSite').value, date_from: $('apiFrom').value, date_to: $('apiTo').value };
    if ($('apiStep')) body.step = $('apiStep').value;
    if (!body.date_from || !body.date_to) { sayApi('Choose the From and To dates.', true); return; }
    remember('apiSite', body.site_id); remember('apiFrom', body.date_from); remember('apiTo', body.date_to);
    const btn = $('apiLoadBtn');
    btn.disabled = true; sayApi('Loading from the API…');
    try {
      const d = await getJSON('/api/source/api/load/' + KIND, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const fi = $('fileInput'); if (fi) fi.value = '';
      window.TAL_SOURCE_LABEL = d.source ? d.source.label : '';
      $('apiStatus').classList.remove('live-error');
      window.onDataLoaded(d, $('apiStatus'));
    } catch (e) {
      sayApi(e.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  // a JSON file chosen from any folder: the same upload as "Upload file"
  async function loadApiFile() {
    const f = $('apiFile').files[0], tell = (m, err) => say(m, err, 'apiFileStatus');
    if (!f) { tell('Choose a JSON file first.', true); return; }
    if (!/\.json$/i.test(f.name)) { tell('Choose a .json file here. Excel and CSV files go to "Upload file".', true); return; }
    const fd = new FormData();
    fd.append('file', f);
    if ($('apiStep')) fd.append('step', $('apiStep').value);
    const btn = $('apiFileBtn');
    btn.disabled = true; tell('Loading the JSON file…');
    try {
      const d = await getJSON(KIND === 'wl' ? '/api/wl/upload' : '/api/upload', { method: 'POST', body: fd });
      const fi = $('fileInput'); if (fi) fi.value = '';
      window.TAL_SOURCE_LABEL = '';
      $('apiFileStatus').classList.remove('live-error');
      window.onDataLoaded(d, $('apiFileStatus'));
    } catch (e) {
      tell(e.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  function show(mode) {
    $('fileSource').style.display = mode === 'file' ? '' : 'none';
    $('liveSource').style.display = mode === 'live' ? '' : 'none';
    $('apiSource').style.display = mode === 'api' ? '' : 'none';
    const reset = $('resetBtn');                                 // keep Reset next to the active button
    const anchor = $({ live: 'liveLoadBtn', api: 'apiLoadBtn' }[mode] || 'uploadBtn');
    if (reset && anchor) anchor.insertAdjacentElement('afterend', reset);
    remember('mode', mode);
    if (mode === 'live') loadSites();
    if (mode === 'api') loadApiSites();
  }

  function init() {
    if (!$('liveSource')) return;
    const to = new Date(), from = new Date(Date.now() - 30 * 864e5);
    $('liveFrom').value = recall('from') || ymd(from);
    $('liveTo').value = recall('to') || ymd(to);
    $('liveSite').addEventListener('change', loadPoints);
    $('livePoint').addEventListener('change', () => remember('point', $('livePoint').value));
    $('liveLoadBtn').addEventListener('click', load);
    $('apiFrom').value = recall('apiFrom') || ymd(from);
    $('apiTo').value = recall('apiTo') || ymd(to);
    $('apiLoadBtn').addEventListener('click', loadApi);
    $('apiFileBtn').addEventListener('click', loadApiFile);
    $('apiSite').addEventListener('change', fitApiDates);
    document.querySelectorAll('input[name=dataSource]').forEach((r) => r.addEventListener('change', () => show(r.value)));
    const st = document.createElement('style');
    st.textContent = `
      .source-toggle { display: flex; gap: 22px; flex-wrap: wrap; margin: 2px 0 14px; font-size: 14px; }
      .source-toggle label { display: flex; align-items: center; gap: 7px; color: var(--text); font-size: 14px; font-weight: 600; margin: 0; cursor: pointer; }
      .source-toggle input { width: auto; margin: 0; }
      .muted-inline { color: var(--muted); font-weight: 400; font-size: 12.5px; }
      #liveSource input[type=date], #apiSource input[type=date] { width: 100%; }
      #liveSource select, #apiSource select { width: 100%; }
    .api-way { margin: 14px 0 6px; } #apiSource > .api-way:first-child { margin-top: 0; }
      .live-error { color: #c62828; }`;
    document.head.appendChild(st);
    let mode = recall('mode');
    if (window.TAL_ROLE === 'client' && (mode === 'live' || getComputedStyle($('apiSource').parentNode.querySelector('.source-toggle')).display === 'none')) mode = 'file';           // the same browser, used by an admin before
    if (mode === 'live' || mode === 'api') {
      const r = document.querySelector(`input[name=dataSource][value=${mode}]`);
      if (r) { r.checked = true; setTimeout(() => show(mode), 0); }   // after reset.js placed its button
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
