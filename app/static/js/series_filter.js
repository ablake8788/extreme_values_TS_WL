/*
 * series_filter.js - files that stack several sites / sensors, e.g.
 *
 *   Site | SensorCategory | SensorID | Date | Time | Timezone | Timestamp (UTC) | Day/Night | AHU 1 (channel 0)
 *
 * Step 2 gets one dropdown per column that splits the file (Customer, Site, Address, Network Id,
 * SensorCategory, Sensor location, SensorID - whichever the file has), with the values found in it:
 * each analysis - and every report, listing, export and history save made from it -
 * uses only the readings of the chosen site, sensor category and sensor, never a mix.
 * The choice is sent as "filters": {"Site": "...", "SensorCategory": "...", "SensorID": "..."}
 * with every request that carries value_column. SensorID gets a dropdown (one sensor or
 * All sensors) when it names sensors; a per-reading ID column is only shown.
 * "All sites" (value "__all__") keeps every site: the server analyses each site on its
 * own and joins the results (the listing then has a Site filter).
 * Multi-select: each list has check boxes - tick several sites / sensors and the choice is sent as
 * a list ({"Site": ["A", "B"]}); the server analyses each ticked one on its own, as with All.
 * Files without these columns see nothing new.
 */
(function () {
  'use strict';
  if (window.TAL_seriesFilters) return;

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const ALL = '__all__';
  let groups = [], combos = [], choice = {}, box = null, lastKey = '';
  const opts = [];                                 // the options of each list: [{v, text}]
  const norm = (col) => String(col).toLowerCase().replace(/[^a-z0-9]/g, '');
  // wide to narrow, whatever the order of the columns in the file (equal ranks keep the file's order)
  const RANK = { customer: 0, customername: 0, site: 1, sitename: 1, location: 1, address: 1, networkid: 2, sensorcategory: 3,
    sensorlocation: 3, sensorgroup: 4, sensorname: 5, sensorid: 6 };
  const rank = (col) => (norm(col) in RANK ? RANK[norm(col)] : 3);
  window.TAL_wideToNarrow = (list, name) => list.map((x, i) => [x, i])
    .sort((a, b) => rank(name(a[0])) - rank(name(b[0])) || a[1] - b[1]).map((x) => x[0]);
  const isId = (col) => norm(col) === 'sensorid';
  // only Site / SensorCategory go in report titles; Customer, Address, Sensor location, IDs only narrow the choice
  const isName = (col) => ['site', 'sitename', 'sensorcategory', 'sensorname', 'sensorgroup'].includes(norm(col));
  const ALL_LABELS = { site: 'All sites', sitename: 'All sites', sensorid: 'All sensors', customer: 'All customers',
    customername: 'All customers', address: 'All addresses', networkid: 'All network IDs',
    sensorlocation: 'All locations', location: 'All locations',
    sensorgroup: 'All sensor groups', sensorname: 'All sensors' };
  const allLabel = (col) => ALL_LABELS[norm(col)] || `All (${col})`;

  function token() { try { return currentToken; } catch (e) { return null; } }   // app.js
  // a list's choice: ALL, one value, or several ticked ([..]); does value v pass it?
  const passes = (want, v) => !want || want === ALL || (Array.isArray(want) ? want.includes(v) : v === want);
  const isAll = (want) => !want || want === ALL;
  const several = (want) => Array.isArray(want) && want.length > 1;

  // the dropdown box, under the Timestamp / Value columns of step 2
  function ensureBox() {
    if (box) return box;
    const panel = document.getElementById('columnsPanel');
    if (!panel) return null;
    box = document.createElement('div');
    box.id = 'seriesFilter';
    box.hidden = true;
    const first = panel.querySelector('.controls');
    if (first) first.after(box); else panel.appendChild(box);
    return box;
  }

  // rows matching the choices made in the dropdowns before column i
  function matching(i) {
    return combos.filter((c) => groups.slice(0, i).every((g) => passes(choice[g.column], c.values[g.column])));
  }
  // The lists go from wide to narrow (Site > Network Id > Sensor location > SensorID, Sensor group >
  // Sensor name). A list offers what fits the lists BEFORE it, so a wider choice narrows the ones after
  // it; choosing a sensor never changes or shortens the site, network, location or group list.
  const inFile = (col) => new Set(combos.map((c) => c.values[col])).size;

  // the values list i offers, with their rows; its choice is kept as far as it fits the wider lists
  function settle(g, i) {
    const avail = matching(i), rows = new Map();
    avail.forEach((c) => rows.set(c.values[g.column], (rows.get(c.values[g.column]) || 0) + c.count));
    const total = avail.reduce((n, c) => n + c.count, 0);
    const vals = [...rows.keys()];
    const many = inFile(g.column) > 1;
    if (many) vals.unshift(ALL);                                   // "All sites", always there to go back to
    if (Array.isArray(choice[g.column])) {                       // ticked values that do not fit a wider list drop out
      const left = choice[g.column].filter((v) => rows.has(v));
      choice[g.column] = left.length > 1 ? left : (left[0] || vals[0]);
    } else if (choice[g.column] === ALL ? !many : !rows.has(choice[g.column])) choice[g.column] = vals[0];      // several: All first
    const count = (v) => (v === ALL ? total : rows.get(v) || 0);
    const label = (v) => (v === ALL ? allLabel(g.column) : v);
    opts[i] = vals.map((v) => ({ v, text: `${label(v)} (${count(v).toLocaleString()} rows)` }));
    return { many, count };
  }

  function render() {
    addStyle();
    const b = ensureBox();
    if (!b) return;
    if (!groups.length) { b.hidden = true; b.innerHTML = ''; return; }
    const sites = groups[0] ? groups[0].values.length : 0;
    const manyCombos = combos.length > 1;
    b.hidden = false;
    const lists = groups.map((g, i) => settle(g, i));
    const hit = matching(groups.length);
    b.innerHTML = `
      <div class="group-title" style="margin-top:6px">Site and sensor</div>
      <div class="controls" style="grid-template-columns:repeat(auto-fill,minmax(340px,1fr))">${groups.map((g, i) => {
        const { many, count } = lists[i];
        const want = choice[g.column];
        let now = several(want)
          ? { text: `${want.length} ticked: ${want.join(', ')} (${want.reduce((n, v) => n + count(v), 0).toLocaleString()} rows)` }
          : opts[i].find((o) => o.v === want);
        if (isAll(want) && many && hit.length) {                     // All, but the other lists leave one value: name it
          const left = [...new Set(hit.map((c) => c.values[g.column]))];
          if (left.length === 1) now = { text: `${allLabel(g.column)}: ${left[0]}` };
        }
        const off = !many;
        return `<div><label for="sf_${i}">${esc(g.column)}</label>
          <div class="sf-combo${several(want) ? ' multi' : ''}" data-i="${i}" data-col="${esc(g.column)}" title="${esc(several(want) ? want.join('\n') : '')}">
            <input id="sf_${i}" type="text" autocomplete="off" spellcheck="false" role="combobox" aria-expanded="false"
              aria-controls="sf_list_${i}" value="${esc(now ? now.text : '')}"${off ? ' disabled' : ' title="Type to search - tick one or several"'}>
            <span class="sf-caret" aria-hidden="true">&#9662;</span>
            <ul class="sf-list" id="sf_list_${i}" role="listbox" hidden></ul>
          </div></div>`;
      }).join('')}</div>
      <p class="muted" style="margin-top:-8px">${groups.some((g) => inFile(g.column) > 1 && !isAll(choice[g.column]))
        ? '<button type="button" class="secondary" data-sf="reset" style="padding:3px 10px;margin-right:8px">Show all</button>' : ''}${manyCombos ? `<b>Chosen: ${hit.length.toLocaleString()} of ${combos.length.toLocaleString()} site / sensor combinations, ${hit.reduce((n, c) => n + c.count, 0).toLocaleString()} rows.</b> ` : ''}${!manyCombos ? 'Every row of this file belongs to this site and sensor.'
        : hit.length > 1
          ? 'Several chosen: each site / sensor is analyzed on its own (its own limits and extremes) and the results are shown together. Save to history saves one run per sensor.'
          : `This file holds ${combos.length} site / sensor combinations${sites > 1 ? ` across ${sites} sites` : ''} - tick one or several, or All to see them together.`}</p>`;
    b.querySelectorAll('.sf-combo').forEach(wire);
    const reset = b.querySelector('[data-sf=reset]');
    if (reset) reset.onclick = () => {
      groups.forEach((g) => { if (inFile(g.column) > 1) choice[g.column] = ALL; });
      render();
      if (window.TAL_reloadTimeRange) window.TAL_reloadTimeRange();
    };
  }

  // ---- type-to-search lists: click shows every value, typing narrows it (values come from the file)
  function pick(col, v) {
    if (choice[col] === v) { render(); return; }
    choice[col] = v;
    render();                                            // later lists follow the earlier choice
    if (window.TAL_reloadTimeRange) window.TAL_reloadTimeRange();
  }

  // each tick is applied at once: the other lists follow it straight away (tick a site and the
  // sensor list keeps only that site's sensors); the list stays open for more ticks
  const reopen = {};                                  // {col: {on, q}} - the list to open again after a tick

  function wire(box) {
    const i = +box.dataset.i, col = box.dataset.col;
    const input = box.querySelector('input'), list = box.querySelector('.sf-list');
    if (input.disabled) return;
    const saved = input.value;
    input.placeholder = saved;                          // the choice stays readable while the box is used to search
    let shown = [], on = 0;
    const cur = () => { const w = choice[col]; return isAll(w) ? [] : (Array.isArray(w) ? w : [w]); };
    const ticked = (v) => (v === ALL ? cur().length === 0 : cur().includes(v));
    const draw = (q) => {
      const words = String(q || '').toLowerCase().split(/\s+/).filter(Boolean);
      shown = opts[i].filter((o) => words.every((w) => o.text.toLowerCase().includes(w)));
      on = Math.max(0, Math.min(on, shown.length - 1));
      list.innerHTML = (shown.length
        ? shown.map((o, k) => `<li role="option" data-k="${k}" class="${k === on ? 'on' : ''}${ticked(o.v) ? ' now' : ''}${o.v === ALL ? ' all' : ''}">` +
          `<input type="checkbox" tabindex="-1" ${ticked(o.v) ? 'checked' : ''}> ${esc(o.text)}</li>`).join('')
        : '<li class="none">No match</li>') +
        '<li class="sf-done"><button type="button" data-done>Done</button><span>tick one or several - the lists after this one follow</span></li>';
      list.hidden = false;
      input.setAttribute('aria-expanded', 'true');
      const li = list.querySelector('li.on');
      if (li) li.scrollIntoView({ block: 'nearest' });
    };
    const close = () => {
      list.hidden = true;
      input.setAttribute('aria-expanded', 'false');
      input.value = saved;
    };
    const toggle = (o) => {
      let vals = cur();
      if (o.v === ALL) vals = [];
      else vals = vals.includes(o.v) ? vals.filter((v) => v !== o.v) : vals.concat(o.v);
      const hasAll = opts[i].some((x) => x.v === ALL);
      const next = !vals.length ? (hasAll ? ALL : choice[col]) : vals.length === 1 ? vals[0] : vals;
      reopen[col] = { on, q: input.value === saved ? '' : input.value };
      pick(col, next);                                 // re-draws every list from the new choice
      const again = document.querySelector(`#seriesFilter .sf-combo[data-col="${CSS.escape(col)}"] input`);
      if (again && !again.disabled) again.focus();       // ... and opens this one again
    };
    const move = (d) => {
      if (!shown.length) return;
      on = (on + d + shown.length) % shown.length;
      list.querySelectorAll('li[data-k]').forEach((li, k) => li.classList.toggle('on', k === on));
      list.querySelector('li.on')?.scrollIntoView({ block: 'nearest' });
    };
    input.addEventListener('focus', () => {
      const r = reopen[col];
      delete reopen[col];
      if (r) { on = r.on; input.value = r.q; draw(r.q); } else { input.select(); draw(''); }
    });
    input.addEventListener('click', () => { if (list.hidden) draw(''); });
    input.addEventListener('input', () => draw(input.value));
    input.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') { e.preventDefault(); if (list.hidden) draw(''); else move(1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1); }
      else if ((e.key === ' ' && input.value === saved) || e.key === 'Enter') {
        if (list.hidden || !shown[on]) return;
        e.preventDefault(); toggle(shown[on]);
      }
      else if (e.key === 'Escape' || e.key === 'Tab') { close(); if (e.key === 'Escape') input.blur(); }
    });
    input.addEventListener('blur', () => setTimeout(() => { if (input.isConnected && document.activeElement !== input) close(); }, 150));
    list.addEventListener('mousedown', (e) => {
      e.preventDefault();                                  // keep the focus (and the list) while ticking
      if (e.target.closest('[data-done]')) { close(); input.blur(); return; }
      const li = e.target.closest('li[data-k]');
      if (li) { on = +li.dataset.k; toggle(shown[on]); }
    });
  }

  function addStyle() {
    if (document.getElementById('sfStyle')) return;
    const st = document.createElement('style');
    st.id = 'sfStyle';
    st.textContent = `
      #seriesFilter .sf-combo { position: relative; }
      #seriesFilter .sf-combo input { width: 100%; padding-right: 28px; cursor: pointer; text-overflow: ellipsis; }
      #seriesFilter .sf-combo input:focus { cursor: text; }
      #seriesFilter .sf-caret { position: absolute; right: 10px; top: 50%; transform: translateY(-50%); pointer-events: none; color: #52606d; font-size: 12px; }
      #seriesFilter .sf-list { position: absolute; z-index: 60; left: 0; right: 0; top: calc(100% + 2px); margin: 0; padding: 4px 0;
        list-style: none; max-height: 280px; overflow: auto; background: #fff; border: 1px solid #c9d1d9; border-radius: 8px;
        box-shadow: 0 8px 24px rgba(31,41,51,.14); }
      #seriesFilter .sf-list li { padding: 7px 12px; cursor: pointer; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 14px; }
      #seriesFilter .sf-list li.on { background: #eef4ff; }
      #seriesFilter .sf-list li.now { font-weight: 600; }
      #seriesFilter .sf-list li.none { color: #8a94a0; cursor: default; }
      #seriesFilter .sf-list li input[type=checkbox] { margin: 0 8px 0 0; width: 16px; min-width: 16px; height: 16px; padding: 0; vertical-align: -3px; pointer-events: none; }
      #seriesFilter .sf-list li.all { border-bottom: 1px solid #e6eaee; }
      #seriesFilter .sf-list li.sf-done { position: sticky; bottom: -4px; background: #fff; border-top: 1px solid #e6eaee;
        display: flex; align-items: center; gap: 10px; cursor: default; padding: 6px 10px; }
      #seriesFilter .sf-list li.sf-done button { padding: 3px 14px; font-size: 13px; }
      #seriesFilter .sf-list li.sf-done span { color: #8a94a0; font-size: 12px; }
      #seriesFilter .sf-combo.multi input { font-weight: 600; }`;
    document.head.appendChild(st);
  }

  async function load(force) {
    const t = token();
    if (!t) return;
    const sheet = document.getElementById('sheetSelect')?.value || '';
    const key = t + '|' + sheet;
    if (!force && key === lastKey) return;
    lastKey = key;
    try {
      const res = await fetch(`/api/groups?token=${encodeURIComponent(t)}&sheet=${encodeURIComponent(sheet)}`);
      const d = await res.json();
      if (!res.ok) throw new Error(d.error);
      groups = window.TAL_wideToNarrow(d.groups || [], (g) => g.column); combos = d.group_combos || [];
    } catch (e) {
      groups = []; combos = [];
    }
    choice = {};
    render();
    if (groups.length && window.TAL_reloadTimeRange) window.TAL_reloadTimeRange();
  }

  // {column: value} for the requests, or null when the file has no such columns
  window.TAL_seriesFilters = () => (groups.length ? Object.assign({}, choice) : null);
  // "Site - Sensor category" of the chosen series (report titles / locations)
  // (the SensorID itself is left out: it is long, and the reports name it next to the site)
  // ("All sites" + one SensorID names that sensor's own site)
  window.TAL_seriesLabel = () => {
    if (!groups.length) return '';
    const hit = matching(groups.length);
    return groups.filter((g) => isName(g.column)).map((g) => {
      const want = choice[g.column];
      if (several(want)) return want.length <= 3 ? want.join(' / ') : `${want.length} ${g.column.toLowerCase()} values`;
      if (!isAll(want)) return Array.isArray(want) ? want[0] : want;
      const vals = [...new Set(hit.map((c) => c.values[g.column]))];
      return vals.length === 1 ? vals[0] : allLabel(g.column);
    }).filter(Boolean).join(' - ');
  };

  // new upload or sheet: the Value column list is filled again
  function watch() {
    const val = document.getElementById('valueColumn');
    if (val) new MutationObserver(() => load(false)).observe(val, { childList: true });
    document.getElementById('sheetSelect')?.addEventListener('change', () => setTimeout(() => load(true), 300));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', watch); else watch();

  // send the choice with every analysis / report / export request
  const originalFetch = window.fetch.bind(window);
  window.fetch = function (url, opts) {
    try {
      const u = typeof url === 'string' ? url : (url && url.url) || '';
      if (groups.length && opts && String(opts.method || '').toUpperCase() === 'POST' &&
          u.indexOf('/api/') !== -1 && typeof opts.body === 'string') {
        const body = JSON.parse(opts.body);
        if (body && typeof body === 'object' && 'value_column' in body && !body.filters) {
          body.filters = Object.assign({}, choice);
          opts = Object.assign({}, opts, { body: JSON.stringify(body) });
        }
      }
    } catch (e) { /* not JSON - leave the request unchanged */ }
    return originalFetch(url, opts);
  };
})();
