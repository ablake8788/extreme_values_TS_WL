/*
 * wl_utility.js - the WL Utility page (/wl?view=utility, shown inside the WL Utility tab).
 *
 *   Water leak file converter   converter.js in water leak mode: upstream export -> water leak
 *                               template (standard template built in, sensor list rule, one row
 *                               per incident), Convert and save, Open in WL Analysis
 * Below it, "Check a water leak file":
 *   1. Check a water leak export   POST /api/wl/inspect: columns found, checks (rows skipped,
 *                                  open incidents, end before start, duplicates, very long
 *                                  leaks), totals and one row per sensor
 *   2. Download                    GET /api/wl/export/<token>: the readings WL Analysis builds
 *                                  (one per sensor and hour / day / week) or the incident list
 *                                  (one row per sensor and incident), as Excel or CSV - for Excel,
 *                                  another reporting tool
 * Loaded on /wl only; does nothing on the other views.
 */
(function () {
  'use strict';
  if (!document.body || document.body.dataset.view !== 'utility' || window.__wlUtility) return;
  window.__wlUtility = true;

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const n0 = (v) => Math.round(Number(v || 0)).toLocaleString();
  let panel = null, current = null, sortKey = 'incidents', sortDir = -1;
  const $ = (sel) => panel.querySelector(sel);

  function css() {
    const st = document.createElement('style');
    st.textContent = `
      body[data-view=utility] main > *:not(#wlUtilityPage):not(#utilityPanel) { display: none !important; }
      body[data-view=utility] .ti-rail { display: none !important; }
      body[data-view=utility] .ti-shell { display: block !important; }
      #wlUtilityPage h3 { font-size: 16px; margin: 0 0 8px; }
      #wlUtilityPage .wu-step { border: 1px solid var(--ti-line, #d5dbe1); border-radius: var(--ti-radius, 6px); padding: 12px 14px; margin: 0 0 14px; background: #fff; }
      #wlUtilityPage .wu-step[aria-disabled=true] { opacity: .55; pointer-events: none; }
      #wlUtilityPage .wu-row { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: flex-end; }
      #wlUtilityPage .wu-row label { display: flex; flex-direction: column; gap: 3px; font-size: 12.5px; color: var(--ti-muted, #5d6975); font-weight: 600; margin: 0; }
      #wlUtilityPage .wu-row select { height: 34px; min-width: 120px; }
      #wlUtilityPage .wu-msg { min-height: 1.3em; margin: 8px 0 0; font-size: 13.5px; }
      #wlUtilityPage .wu-msg.error { color: #a12a1c; } #wlUtilityPage .wu-msg.ok { color: var(--ti-good, #1e8e4f); }
      #wlUtilityPage .wu-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; margin: 10px 0; }
      #wlUtilityPage .wu-card { border: 1px solid var(--ti-line, #d5dbe1); border-radius: 6px; padding: 7px 10px; }
      #wlUtilityPage .wu-card .l { font-size: 12px; color: var(--ti-muted, #5d6975); } #wlUtilityPage .wu-card .v { font-size: 17px; font-weight: 700; }
      #wlUtilityPage ul.wu-issues { margin: 6px 0 0; padding-left: 0; list-style: none; }
      #wlUtilityPage ul.wu-issues li { padding: 5px 10px; margin: 0 0 4px; border-radius: 5px; font-size: 13.5px; border-left: 4px solid #9aa5b1; background: #f6f8f9; }
      #wlUtilityPage ul.wu-issues li.warn { border-left-color: #d9822b; background: #fff8ef; }
      #wlUtilityPage ul.wu-issues li.ok { border-left-color: #1e8e4f; background: #f3fbf6; }
      #wlUtilityPage .wu-cols { font-size: 12.5px; color: #3a4753; margin: 8px 0 0; }
      #wlUtilityPage .wu-cols code { background: #eef2f6; padding: 1px 5px; border-radius: 4px; }
      #wlUtilityPage .wu-wrap { max-height: 460px; overflow: auto; border: 1px solid var(--ti-line, #d5dbe1); border-radius: 6px; margin-top: 8px; }
      #wlUtilityPage table { width: 100%; border-collapse: collapse; font-size: 13px; }
      #wlUtilityPage th { position: sticky; top: 0; background: #f3f5f7; text-align: left; padding: 6px 8px; cursor: pointer; white-space: nowrap; border-bottom: 1px solid var(--ti-line, #d5dbe1); }
      #wlUtilityPage td { padding: 5px 8px; border-bottom: 1px solid var(--ti-line-soft, #eef1f4); }
      #wlUtilityPage td.num, #wlUtilityPage th.num { text-align: right; font-variant-numeric: tabular-nums; }
      #wlUtilityPage .wu-filter { height: 32px; min-width: 260px; }
    `;
    document.head.appendChild(st);
  }

  function msg(sel, t, k) { const m = $(sel); m.className = 'wu-msg ' + (k || ''); m.innerHTML = t || ''; }

  function build() {
    css();
    const main = document.querySelector('main');
    if (window.TAL_converter) window.TAL_converter.build();     // 1. the converter (converter.js, water leak mode)
    panel = document.createElement('section');
    panel.className = 'panel';
    panel.id = 'wlUtilityPage';
    panel.innerHTML = `
      <h2>Check a water leak file</h2>
      <p class="muted" style="margin:0 0 10px">Before WL Analysis: check a file in the water leak template (for example the converter's result)
        and download its readings or incident list for Excel or another reporting tool.</p>
      <div class="wu-step">
        <h3>1. Check the file</h3>
        <p class="muted" style="margin:0 0 8px">A file in the water leak template (.xlsx, .csv or .json): Incident - Start, Incident - End,
          Status - Sensor Groups and Status - Sensors, e.g. Ladd_water_leaks_raw_template.xlsx. Nothing is saved.</p>
        <div class="wu-row"><input type="file" data-wu="file" accept=".csv,.xlsx,.xlsm,.json"><button type="button" data-wu="check">Check file</button></div>
        <p class="wu-msg" data-wu="m1" role="status"></p>
        <div data-wu="result"></div>
      </div>
      <div class="wu-step" data-wu="s2" aria-disabled="true">
        <h3>2. Download for Excel or another reporting tool</h3>
        <div class="wu-row">
          <label>Readings time step<select data-wu="step"><option value="hour">Hour</option><option value="day" selected>Day</option><option value="week">Week</option></select></label>
          <label>Format<select data-wu="fmt"><option value="xlsx">Excel (.xlsx)</option><option value="csv">CSV (.csv)</option></select></label>
          <button type="button" data-wu="readings" title="One row per sensor and time step: leak minutes, incidents, longest leak, open leaks - what WL Analysis analyses">Download readings</button>
          <button type="button" class="secondary" data-wu="incidents" title="One row per sensor and incident: start, end, minutes, open at export">Download incident list</button>
        </div>
        <p class="wu-msg" data-wu="m2" role="status"></p>
        <p class="muted" style="margin:6px 0 0;font-size:12.5px">To analyze the file, upload the same export on <b>WL Analysis</b>: it builds the same readings.</p>
      </div>`;
    main.appendChild(panel);
    $('[data-wu=check]').onclick = check;
    $('[data-wu=readings]').onclick = () => exportFile('readings');
    $('[data-wu=incidents]').onclick = () => exportFile('incidents');
  }

  async function check() {
    const f = $('[data-wu=file]').files[0];
    if (!f) { msg('[data-wu=m1]', 'Choose a file first.', 'error'); return; }
    const btn = $('[data-wu=check]');
    btn.disabled = true; msg('[data-wu=m1]', 'Checking the file...');
    $('[data-wu=result]').innerHTML = '';
    try {
      const fd = new FormData(); fd.append('file', f);
      const res = await fetch('/api/wl/inspect', { method: 'POST', body: fd });
      const d = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
      current = d;
      show(d);
      $('[data-wu=s2]').setAttribute('aria-disabled', 'false');
      msg('[data-wu=m1]', `Checked <b>${esc(d.filename)}</b>: ${n0(d.rows)} rows.`, 'ok');
    } catch (e) {
      current = null; $('[data-wu=s2]').setAttribute('aria-disabled', 'true');
      msg('[data-wu=m1]', `Not a usable water leak file: ${esc(e.message || e)}`, 'error');
    } finally { btn.disabled = false; }
  }

  function card(l, v) { return `<div class="wu-card"><div class="l">${l}</div><div class="v">${v}</div></div>`; }

  function show(d) {
    const i = d.info;
    const cols = Object.entries(d.columns).map(([k, v]) => `${esc(k)}: ${v ? `<code>${esc(v)}</code>` : '<i>not found</i>'}`).join(' &nbsp;·&nbsp; ');
    $('[data-wu=result]').innerHTML = `
      <div class="wu-cards">${[card('Incidents', n0(i.incidents)), card('Sensors', n0(i.sensors)), card('Sensor groups', n0(i.sensor_groups)),
        card('Sensor incidents', n0(i.sensor_incidents)), card('Open at export', n0(i.open_incidents)),
        card('From', esc(String(i.first).slice(0, 10))), card('To', esc(String(i.last).slice(0, 10)))].join('')}</div>
      <b>Checks</b>
      <ul class="wu-issues">${d.issues.map((x) => `<li class="${esc(x.level)}">${esc(x.text)}</li>`).join('')}</ul>
      <p class="wu-cols"><b>Columns used</b> - ${cols}</p>
      <div class="wu-row" style="margin-top:10px"><b style="align-self:center">Sensors</b>
        <input type="search" class="wu-filter" data-wu="filter" placeholder="Filter sensors or groups..."></div>
      <div class="wu-wrap"><table><thead><tr>
        ${[['group', 'Sensor group'], ['sensor', 'Sensor'], ['incidents', 'Incidents', 1], ['leak_hours', 'Leak hours', 1], ['longest_hours', 'Longest (h)', 1],
           ['first', 'First incident'], ['last', 'Last incident'], ['open', 'Open', 1]]
          .map(([k, l, num]) => `<th data-k="${k}" class="${num ? 'num' : ''}">${l}</th>`).join('')}
      </tr></thead><tbody data-wu="rows"></tbody></table></div>`;
    $('[data-wu=filter]').oninput = rows;
    panel.querySelectorAll('th[data-k]').forEach((th) => {
      th.onclick = () => { sortDir = sortKey === th.dataset.k ? -sortDir : -1; sortKey = th.dataset.k; rows(); };
    });
    rows();
  }

  function rows() {
    const q = ($('[data-wu=filter]').value || '').toLowerCase();
    const list = current.sensors.filter((s) => !q || `${s.group} ${s.sensor}`.toLowerCase().includes(q))
      .sort((a, b) => (a[sortKey] > b[sortKey] ? 1 : a[sortKey] < b[sortKey] ? -1 : 0) * sortDir);
    $('[data-wu=rows]').innerHTML = list.map((s) => `<tr><td>${esc(s.group)}</td><td>${esc(s.sensor)}</td>
      <td class="num">${n0(s.incidents)}</td><td class="num">${s.leak_hours.toLocaleString()}</td><td class="num">${s.longest_hours.toLocaleString()}</td>
      <td>${esc(s.first)}</td><td>${esc(s.last)}</td><td class="num">${s.open || ''}</td></tr>`).join('') ||
      '<tr><td colspan="8">No sensor matches.</td></tr>';
  }

  async function exportFile(what) {
    if (!current) return;
    const step = $('[data-wu=step]').value, fmt = $('[data-wu=fmt]').value;
    const btn = $(`[data-wu=${what}]`);
    btn.disabled = true;
    msg('[data-wu=m2]', what === 'readings' ? `Building the readings (one per sensor per ${step})...` : 'Building the incident list...');
    try {
      const res = await fetch(`/api/wl/export/${current.token}?what=${what}&step=${step}&format=${fmt}`);
      if (!res.ok) { const d = await res.json().catch(() => ({})); throw new Error(d.error || `HTTP ${res.status}`); }
      const cd = res.headers.get('Content-Disposition') || '';
      const name = (cd.match(/filename="?([^";]+)"?/) || [])[1] || `water_leaks_${what}.${fmt}`;
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a'); a.href = url; a.download = name;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      msg('[data-wu=m2]', `<b>${esc(name)}</b> (${Math.max(1, Math.round(blob.size / 1024)).toLocaleString()} KB) is in your Downloads folder.`, 'ok');
    } catch (e) { msg('[data-wu=m2]', `Download failed: ${esc(e.message || e)}`, 'error'); }
    finally { btn.disabled = false; }
  }

  // after theme.js has laid out the page (it moves the sections into its shell)
  if (document.readyState === 'complete') build(); else window.addEventListener('load', build);
})();
