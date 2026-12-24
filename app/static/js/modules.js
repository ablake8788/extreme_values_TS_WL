/*
 * modules.js - the "Diagnostic" panel (add-on modules) under the Cost and savings panel (TS Analysis and WL Analysis).
 *
 * One tab per module switched on in config.ini [modules] (GET /api/modules), shown for the kind of data
 * analyzed (TS: temperature, WL: water leaks):
 *   Fault diagnosis       POST /api/modules/fdd             (+ /files: Word / Excel)
 *   Verified savings      POST /api/modules/mv              (+ /files) - fix date, weather-adjusted baseline
 *   Alerts + work orders  POST /api/modules/alerts          (+ /workorders: CSV / Excel, /notify: Teams / webhook)
 *   Water-risk record     POST /api/modules/wl_risk         (+ /files)
 * Every call sends the same payload as Run analysis (file, value column, filters, dates) and the rates of the
 * Cost and savings panel. Report files: Open (PC) / Download / Email, served by /api/ai-report/... as the
 * other reports. A module that fails shows its message in its own tab only.
 * Available to every user, admin and client alike (nothing here is in security.CLIENT_BLOCKED).
 */
(function () {
  'use strict';
  if (window.__modulesLoaded) return;
  window.__modulesLoaded = true;

  const WL_COLS = ['Leak minutes', 'Leak incidents', 'Longest leak (min)', 'Open leaks'];
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const usd = (v) => { v = Number(v || 0); const a = Math.abs(v); return (v < 0 ? '-$' : '$') + (a >= 100 ? Math.round(a).toLocaleString() : a.toFixed(2)); };
  const n0 = (v) => (v == null ? '-' : Math.round(Number(v)).toLocaleString());
  const kindOf = (vc) => (WL_COLS.includes(String(Array.isArray(vc) ? vc[0] : vc || '').split(' + ')[0]) ? 'wl' : 'ts');
  const SEV = { Critical: '#a12a1c', High: '#c0392b', Medium: '#b9770e', Low: '#5d6975' };
  let payload = null, panel = null, mods = null, current = null, chart = null, mvSync = null;

  async function post(url, body) {
    const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const d = await res.json().catch(() => ({}));
    if (!res.ok || d.error) throw new Error(d.error || `HTTP ${res.status}`);
    return d;
  }
  function rates() {
    const r = {};
    document.querySelectorAll('#costPanel [data-co=rates] input').forEach((i) => { if (i.value !== '') r[i.dataset.k] = Number(i.value); });
    return r;
  }
  const body = (extra) => Object.assign({}, payload, { rates: rates() }, extra || {});

  function css() {
    if (document.getElementById('modCss')) return;
    const st = document.createElement('style');
    st.id = 'modCss';
    st.textContent = `
      #modulesPanel .md-tabs { display:flex; flex-wrap:wrap; gap:6px; border-bottom:1px solid var(--ti-line,#d5dbe1); margin:4px 0 12px; }
      #modulesPanel .md-tab { background:#f3f5f7; color:#1f2a33; border:1px solid var(--ti-line,#d5dbe1); border-bottom:none;
        border-radius:6px 6px 0 0; padding:7px 14px; font-weight:600; cursor:pointer; margin-bottom:-1px; }
      #modulesPanel .md-tab[aria-selected=true] { background:#fff; color:#0b5cad; }
      #modulesPanel .md-intro { color:var(--ti-muted,#5d6975); margin:0 0 10px; }
      #modulesPanel .md-bar { display:flex; flex-wrap:wrap; gap:8px 14px; align-items:flex-end; margin:0 0 10px; }
      #modulesPanel .md-bar label { display:flex; flex-direction:column; gap:3px; font-size:12.5px; color:var(--ti-muted,#5d6975); font-weight:600; margin:0; }
      #modulesPanel .md-bar label.inl { flex-direction:row; align-items:center; gap:6px; }
      #modulesPanel .md-bar input[type=date], #modulesPanel .md-bar select { height:32px; }
      #modulesPanel .md-msg { min-height:1.3em; font-size:13.5px; margin:4px 0 8px; }
      #modulesPanel .md-msg.error { color:#a12a1c; } #modulesPanel .md-msg.ok { color:var(--ti-good,#1e8e4f); }
      #modulesPanel .md-cards { display:grid; grid-template-columns:repeat(auto-fill,minmax(160px,1fr)); gap:8px; margin:6px 0 12px; }
      #modulesPanel .md-card { border:1px solid var(--ti-line,#d5dbe1); border-radius:6px; padding:8px 10px; background:#fff; }
      #modulesPanel .md-card .l { font-size:12px; color:var(--ti-muted,#5d6975); }
      #modulesPanel .md-card .v { font-size:18px; font-weight:700; font-variant-numeric:tabular-nums; }
      #modulesPanel .md-card.good { border-color:#9fd3b4; background:#f3fbf6; } #modulesPanel .md-card.good .v { color:#1e6b3e; }
      #modulesPanel .md-card.bad { border-color:#efb3ab; background:#fdf4f3; } #modulesPanel .md-card.bad .v { color:#a12a1c; }
      #modulesPanel h4 { margin:14px 0 6px; font-size:15px; }
      #modulesPanel table { width:100%; min-width:0; border-collapse:collapse; font-size:13px; }
      #modulesPanel th { background:#f3f5f7; color:#3a4753; font-weight:600; text-align:left; padding:6px 8px; border-bottom:1px solid var(--ti-line,#d5dbe1); }
      #modulesPanel td { padding:6px 8px; border-bottom:1px solid #eef1f4; vertical-align:top; white-space:normal; overflow-wrap:anywhere; }
      #modulesPanel td.num, #modulesPanel th.num { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
      #modulesPanel .sev { display:inline-block; color:#fff; font:600 11px/1 Arial; padding:4px 6px; border-radius:4px; }
      #modulesPanel details { border:none !important; padding:0 !important; background:none !important; margin:2px 0 0 !important; box-shadow:none !important; }
      #modulesPanel details summary { cursor:pointer; color:#0b5cad; font-size:12.5px; padding:0 !important; }
      #modulesPanel details p { margin:4px 0; font-size:12.5px; }
      #modulesPanel .md-note { font-size:12px; color:var(--ti-muted,#5d6975); font-style:italic; margin:8px 0 0; }
      #modulesPanel .md-files { margin:12px 0 4px; padding:8px 12px; background:#f3f7ff; border:1px solid #c9d8f6; border-radius:6px; }
      #modulesPanel .md-files .row { display:flex; flex-wrap:wrap; align-items:center; gap:8px; padding:5px 0; border-top:1px solid #dbe5f7; }
      #modulesPanel .md-files .row:first-child { border-top:none; }
      #modulesPanel .md-files .nm { font-weight:600; margin-right:auto; overflow-wrap:anywhere; }
      #modulesPanel button.sec { background:#fff; color:#1f2a33; border:1px solid #d5dbe1; }
      #modulesPanel .md-files .kd { font:600 10.5px/1 Arial; letter-spacing:.04em; color:#fff; padding:4px 6px; border-radius:4px; background:#5d6975; }
      #modulesPanel .md-files .kd-docx { background:#2a78d6; } #modulesPanel .md-files .kd-xlsx, #modulesPanel .md-files .kd-csv { background:#1d7a46; }
      #modulesPanel button.sec:hover { background:#e8f0fe; }
      #modulesPanel .md-chart { position:relative; height:260px; margin:6px 0 10px; }
      #modulesPanel .md-explain { margin:12px 0 4px; padding:8px 12px; background:#f6fbf7; border:1px solid #bfe0cb; border-radius:6px; }
      #modulesPanel .md-explain .row { display:flex; align-items:center; gap:10px; justify-content:space-between; }
      #modulesPanel .md-explain .md-head { font-weight:700; font-size:14.5px; margin:8px 0 4px; }
      #modulesPanel .md-explain ul { margin:2px 0 6px 18px; padding:0; } #modulesPanel .md-explain li { margin:2px 0; font-size:13.5px; }
      #modulesPanel .md-explain p { margin:4px 0; font-size:13.5px; }
    `;
    document.head.appendChild(st);
  }

  // ------------------------------------------------------------------------------------- shared bits
  const card = (l, v, cls) => `<div class="md-card ${cls || ''}"><div class="l">${l}</div><div class="v">${v}</div></div>`;
  const sev = (s) => `<span class="sev" style="background:${SEV[s] || '#5d6975'}">${esc(s)}</span>`;
  function msg(root, t, k) { const m = root.querySelector('[data-md=msg]'); m.className = 'md-msg ' + (k || ''); m.innerHTML = t || ''; }

  function filesBox(root, url, extra, label) {
    const box = document.createElement('div');
    box.className = 'md-files';
    box.innerHTML = `<div class="row"><b class="nm">${esc(label || 'Report files')}</b>
        <button type="button" class="sec" data-f="docx">Word</button>
        <button type="button" class="sec" data-f="xlsx">Excel</button>
        <button type="button" data-f="both">Word + Excel</button></div><div data-md=list></div>`;
    box.querySelectorAll('[data-f]').forEach((b) => {
      b.onclick = async () => {
        b.disabled = true; msg(root, 'Making the report...');
        try {
          const d = await post(url, body(Object.assign({ format: b.dataset.f }, extra ? extra() : {})));
          listFiles(box.querySelector('[data-md=list]'), d, root);
          msg(root, 'Report ready.' + (d.reports.some((r) => r.saved_to) ? ' A copy is in the reports folder.' : ''), 'ok');
        } catch (e) { msg(root, `Report not made: ${esc(e.message || e)}`, 'error'); }
        finally { b.disabled = false; }
      };
    });
    return box;
  }

  // the same file row as the other reports: Open in Word / Excel, Save as..., Download, Print, Email
  const APP = { docx: 'Word', xlsx: 'Excel', csv: 'Excel' };
  const MIME = { docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                 xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', csv: 'text/csv' };
  const canPick = typeof window.showSaveFilePicker === 'function';
  async function blobOf(r) {
    const res = await fetch(`/api/ai-report/file/${r.token}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.blob();
  }
  function download(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  }
  async function fileAct(r, act, canOpen, root) {
    try {
      if (act === 'open' && canOpen) {
        await post(`/api/ai-report/open/${r.token}`, {});
        msg(root, `Opened <b>${esc(r.filename)}</b> in ${APP[r.kind]}.`, 'ok'); return;
      }
      if (act === 'saveas' && canPick) {
        let handle = null;
        try {
          handle = await window.showSaveFilePicker({ suggestedName: r.filename, id: `extreme-${r.kind}`, startIn: 'documents',
            types: [{ description: `${APP[r.kind]} file`, accept: { [MIME[r.kind]]: ['.' + r.kind] } }] });
        } catch (e) { if (e && e.name === 'AbortError') { msg(root, 'Save canceled. The report is still ready.'); return; } }
        if (handle) {
          const w = await handle.createWritable(); await w.write(await blobOf(r)); await w.close();
          msg(root, `Saved <b>${esc(handle.name)}</b>.`, 'ok'); return;
        }
      }
      download(await blobOf(r), r.filename);
      msg(root, act === 'open' ? `Downloaded <b>${esc(r.filename)}</b> - open it from your Downloads.`
        : `<b>${esc(r.filename)}</b> is in your Downloads folder.`, 'ok');
    } catch (e) { msg(root, `Could not ${act === 'saveas' ? 'save' : act} the report: ${esc(e.message || e)}`, 'error'); }
  }

  function listFiles(list, d, root) {
    list.innerHTML = '';
    (d.reports || []).forEach((r) => {
      const row = document.createElement('div');
      row.className = 'row';
      row.innerHTML = `<span class="kd kd-${esc(r.kind)}">${esc(String(r.kind).toUpperCase())}</span>
        <span class="nm">${esc(r.filename)} <span style="color:#5d6975;font-weight:400">(${Math.max(1, Math.round((r.size || 0) / 1024)).toLocaleString()} KB)</span></span>
        <button type="button" class="sec" data-a="open">${d.can_open ? `Open in ${APP[r.kind]}` : 'Open (download)'}</button>
        <button type="button" data-a="saveas">Save as...</button>
        <button type="button" class="sec" data-a="dl">Download</button>
        ${r.kind === 'csv' ? '' : '<button type="button" class="sec" data-a="print">Print</button>'}
        <button type="button" class="sec" data-a="mail" title="Email this file to people on the recipients list">Email</button>`;
      row.querySelector('[data-a=open]').onclick = () => fileAct(r, 'open', d.can_open, root);
      row.querySelector('[data-a=saveas]').onclick = () => fileAct(r, 'saveas', d.can_open, root);
      row.querySelector('[data-a=dl]').onclick = () => fileAct(r, 'download', d.can_open, root);
      const pr = row.querySelector('[data-a=print]');
      if (pr) pr.onclick = () => window.open(`/api/ai-report/print/${r.token}`, '_blank');
      row.querySelector('[data-a=mail]').onclick = () => (window.TAL_email
        ? window.TAL_email.open({ token: r.token, filename: r.filename }) : msg(root, 'Email is not available on this page.', 'error'));
      list.appendChild(row);
    });
  }

  // "What this means": the result in plain words (POST <module>/explain - OpenAI with the AI report's key, or built-in)
  function explainBox(root, url, extra) {
    root._explain = null;
    const box = document.createElement('div');
    box.className = 'md-explain';
    box.innerHTML = `<div class="row"><b>What this means</b>
        <button type="button" class="sec" data-md=explain>Explain in plain words</button></div><div data-md=etext></div>`;
    box.querySelector('[data-md=explain]').onclick = async (ev) => {
      ev.target.disabled = true;
      const out = box.querySelector('[data-md=etext]');
      out.innerHTML = '<p class="md-note">Writing the explanation...</p>';
      try {
        const d = await post(url, body(extra ? extra() : {}));
        const e = d.explain;
        root._explain = e;
        const ul = (t, xs) => (xs && xs.length ? `<p><b>${t}</b></p><ul>${xs.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '');
        out.innerHTML = `<p class="md-head">${esc(e.headline)}</p>${ul('What it means', e.what_it_means)}
          ${ul('Measured and estimated', e.measured_vs_estimated)}
          ${e.reliability ? `<p><b>How far to trust it:</b> ${esc(e.reliability)}</p>` : ''}${ul('Next steps', e.next_steps)}
          <p class="md-note">${esc(e.note || '')} The Word / Excel report made now includes this explanation.</p>`;
      } catch (err) { out.innerHTML = `<p class="md-msg error">Not explained: ${esc(err.message || err)}</p>`; }
      finally { ev.target.disabled = false; }
    };
    return box;
  }
  const withExplain = (root, extra) => () => Object.assign({}, extra ? extra() : {}, root._explain ? { explanation: root._explain } : {});

  // ------------------------------------------------------------------------------------- Fault diagnosis
  function fdd(root) {
    root.innerHTML = `<p class="md-intro">Finds <b>what is probably wrong</b> with each sensor's equipment - not only that readings are unusual -
      with how sure it is, what to do and what the fault costs a year (rates of the Cost and savings panel). Thresholds: config.ini [fdd].</p>
      <div class="md-bar"><button type="button" data-md=go>Diagnose faults</button></div>
      <p class="md-msg" data-md=msg role="status"></p><div data-md=out></div>`;
    root.querySelector('[data-md=go]').onclick = async (ev) => {
      ev.target.disabled = true; msg(root, 'Checking every sensor against the fault rules...');
      try {
        const r = await post('/api/modules/fdd', body());
        if (!r.available) { msg(root, esc(r.reason), 'error'); return; }
        const T = r.totals;
        const out = root.querySelector('[data-md=out]');
        out.innerHTML = `<div class="md-cards">${card('Sensors checked', n0(T.sensors))}${card('Faults', n0(T.faults), T.faults ? 'bad' : 'good')}
          ${card('High priority', n0(T.high), T.high ? 'bad' : '')}${card('Cost of faults / year', usd(T.annual_cost), T.annual_cost ? 'bad' : '')}
          ${card('Health (grade)', `${T.health == null ? '-' : T.health} <small>(${esc(T.grade)})</small>`, T.health >= 75 ? 'good' : '')}</div>
          <h4>Faults, most urgent first</h4>
          ${r.faults.length ? `<table><thead><tr><th>Priority</th><th>Fault and fix</th><th>Sensor</th><th class="num">Confidence</th><th class="num">Cost / year</th></tr></thead><tbody>
            ${r.faults.map((f) => `<tr><td>${sev(f.severity)}</td><td><b>${esc(f.title)}</b> <span style="color:#5d6975">· ${esc(f.category)}</span>
              <details><summary>Evidence, causes and actions</summary><p>${esc(f.evidence)}</p>
              <p><b>Probable causes:</b> ${esc(f.causes.join('; '))}.</p><p><b>Do:</b> ${esc(f.actions.join('; '))}.</p></details></td>
              <td>${esc(f.sensor)}</td><td class="num">${Math.round(100 * f.confidence)}%</td><td class="num">${usd(f.annual_cost)}</td></tr>`).join('')}
          </tbody></table>` : '<p>No faults found for these sensors and dates.</p>'}
          <h4>Sensor health</h4>
          <table><thead><tr><th>Sensor</th><th class="num">Readings</th><th class="num">Health</th><th>Grade</th><th class="num">Faults</th></tr></thead><tbody>
          ${r.sensors.map((x) => `<tr><td>${esc(x.label)}${x.note ? `<br><small>${esc(x.note)}</small>` : ''}</td><td class="num">${n0(x.readings)}</td>
            <td class="num">${x.health == null ? '-' : x.health}</td><td>${esc(x.grade)}</td><td class="num">${x.faults.length}</td></tr>`).join('')}</tbody></table>
          <p class="md-note">${esc(r.method)}</p>`;
        out.appendChild(explainBox(root, '/api/modules/fdd/explain'));
        out.appendChild(filesBox(root, '/api/modules/fdd/files', withExplain(root), 'Fault diagnosis report'));
        msg(root, `${T.faults} fault(s) on ${T.sensors} sensor(s), ${esc(r.period_start.slice(0, 10))} to ${esc(r.period_end.slice(0, 10))}.`, 'ok');
      } catch (e) { msg(root, `Not diagnosed: ${esc(e.message || e)}`, 'error'); }
      finally { ev.target.disabled = false; }
    };
  }

  // ------------------------------------------------------------------------------------- Verified savings
  function mv(root) {
    root.innerHTML = `<p class="md-intro">Proves what a fix <b>actually saved</b>: a baseline fitted on the days before the fix date
      (adjusted for the weather when the file has the outside temperature) predicts what would have happened without it.
      Statistics as ASHRAE Guideline 14 (IPMVP avoided-cost method). <b>Date from</b> and <b>Date to</b> come from the Time period of Select columns (change them here for this check); leave the fix date blank to have the app set it.</p>
      <div class="md-bar"><label title="First day of the baseline (blank: start of the data)">Date from<input type="date" data-md=from></label>
        <label title="The day the fix was made: days before it are the baseline, days from it on are the reporting period">Fix date<input type="date" data-md=date></label>
        <label title="Last day of the reporting period (blank: end of the data)">Date to<input type="date" data-md=to></label>
        <button type="button" data-md=go>Verify savings</button>
        <button type="button" class="sec" data-md=clear title="Blank the three dates: the whole period and a suggested fix date">Clear dates</button></div>
      <p class="md-msg" data-md=msg role="status"></p><div data-md=out></div>`;
    // Date from / Date to start as Step 2's Time period (Select columns); typing here keeps your own dates
    const step2 = () => {
      if (root.dataset.own) return;
      const f = document.getElementById('dateFrom'), t = document.getElementById('dateTo');
      root.querySelector('[data-md=from]').value = f && f.value ? f.value.slice(0, 10) : '';
      root.querySelector('[data-md=to]').value = t && t.value ? t.value.slice(0, 10) : '';
    };
    step2();
    ['dateFrom', 'dateTo', 'dateFullRange'].forEach((id) => {
      const el = document.getElementById(id);
      if (el && !el.dataset.mvHook) { el.dataset.mvHook = '1'; ['change', 'click'].forEach((e) => el.addEventListener(e, () => setTimeout(() => window.TAL_modules && window.TAL_modules.syncDates(), 50))); }
    });
    mvSync = step2;
    ['from', 'to'].forEach((k) => root.querySelector(`[data-md=${k}]`).addEventListener('input', () => { root.dataset.own = '1'; }));
    root.querySelector('[data-md=date]').addEventListener('input', () => { root.dataset.autoFix = ''; });
    root.querySelector('[data-md=clear]').onclick = () => {
      delete root.dataset.own;
      root.querySelector('[data-md=date]').value = '';
      step2();
      msg(root, 'Dates back to the Time period of Select columns; the fix date will be set by the app.');
    };
    root.querySelector('[data-md=go]').onclick = async (ev) => {
      ev.target.disabled = true; msg(root, 'Fitting the baseline...');
      const v = (k) => root.querySelector(`[data-md=${k}]`).value || '';
      const date = () => {
        const o = { fix_date: v('date') === root.dataset.autoFix ? '' : v('date') };
        if (v('from')) o.mv_from = v('from');      // (app.js overwrites date_from / date_to with Step 2's period)
        if (v('to')) o.mv_to = v('to');
        return o;
      };
      if (v('from') && v('to') && v('from') > v('to')) { msg(root, 'Date from is after Date to.', 'error'); ev.target.disabled = false; return; }
      if (v('date') && v('date') !== root.dataset.autoFix && ((v('from') && v('date') <= v('from')) || (v('to') && v('date') > v('to')))) {
        msg(root, 'The fix date must be after Date from and not after Date to.', 'error'); ev.target.disabled = false; return;
      }
      try {
        const r = await post('/api/modules/mv', body(date()));
        if (!r.available) { msg(root, esc(r.reason), 'error'); return; }
        if (r.fix_date_suggested) root.querySelector('[data-md=date]').value = r.fix_date;
        if (!v('from') && r.period_start) root.querySelector('[data-md=from]').value = r.period_start.slice(0, 10);
        if (!v('to') && r.period_end) root.querySelector('[data-md=to]').value = r.period_end.slice(0, 10);
        root.dataset.autoFix = r.fix_date_suggested ? r.fix_date : '';     // a date the app set is set again on the next run
        const t = r.total, up = (t.avoided || 0) >= 0;
        const out = root.querySelector('[data-md=out]');
        out.innerHTML = `<div class="md-cards">${card(up ? 'Avoided' : 'More than expected', `${n0(Math.abs(t.avoided))} <small>${esc(r.metric)}</small>`, up ? 'good' : 'bad')}
          ${card('Avoided %', t.avoided_pct == null ? '-' : t.avoided_pct + '%', up ? 'good' : 'bad')}
          ${card('Savings (reporting period)', usd(t.savings), up ? 'good' : 'bad')}${card('Savings / year', usd(t.savings_per_year), up ? 'good' : 'bad')}
          ${card('CV(RMSE)', t.cv_rmse_pct == null ? '-' : t.cv_rmse_pct + '%', t.meets_g14 ? 'good' : 'bad')}
          ${card('Uncertainty (90%)', t.uncertainty_pct == null ? '-' : '±' + t.uncertainty_pct + '%', t.significant ? 'good' : '')}</div>
          <p>${t.meets_g14 ? 'The baseline model meets ASHRAE Guideline 14.' : '<b>The baseline model does not meet ASHRAE Guideline 14</b> (CV(RMSE) above 25%) - treat the result as indicative.'}
            ${t.uncertainty_pct == null ? '' : t.significant ? ' The savings are statistically meaningful.' : ' The savings are too uncertain to claim yet - wait for more days after the fix.'}
            ${r.fix_date_suggested ? ` <b>Fix date ${esc(r.fix_date)} was set by the app.</b> ${esc(r.fix_date_note || '')}` : ''}</p>
          <div class="md-chart"><canvas data-md=chart></canvas></div>
          <h4>Per sensor</h4><table><thead><tr><th>Sensor</th><th class="num">Avoided</th><th class="num">%</th><th class="num">Savings / year</th><th class="num">CV(RMSE)</th></tr></thead><tbody>
          ${r.sensors.map((x) => `<tr><td>${esc(x.label)}${x.reason ? `<br><small>${esc(x.reason)}</small>` : ''}</td><td class="num">${x.avoided == null ? '-' : n0(x.avoided)}</td>
            <td class="num">${x.avoided_pct == null ? '-' : x.avoided_pct + '%'}</td><td class="num">${x.savings_per_year == null ? '-' : usd(x.savings_per_year)}</td>
            <td class="num">${x.cv_rmse_pct == null ? '-' : x.cv_rmse_pct + '%'}</td></tr>`).join('')}</tbody></table>
          <p class="md-note">${esc(r.method)}</p>`;
        drawChart(out.querySelector('[data-md=chart]'), r);
        out.appendChild(explainBox(root, '/api/modules/mv/explain', date));
        out.appendChild(filesBox(root, '/api/modules/mv/files', withExplain(root, date), 'Verified savings report'));
        msg(root, `Baseline ${t.baseline_days} days (${esc(r.period_start.slice(0, 10))} to the day before ${esc(r.fix_date)}), `
          + `reporting ${t.reporting_days} days (${esc(r.fix_date)} to ${esc(r.period_end.slice(0, 10))}).`, 'ok');
      } catch (e) { msg(root, `Not verified: ${esc(e.message || e)}`, 'error'); }
      finally { ev.target.disabled = false; }
    };
  }

  function drawChart(canvas, r) {
    if (!window.Chart || !r.series) return;
    if (chart) { try { chart.destroy(); } catch (e) { /* gone */ } }
    const s = r.series, k = s.fix_index;
    chart = new window.Chart(canvas.getContext('2d'), {
      type: 'line',
      data: { labels: s.dates, datasets: [
        { label: 'Actual', data: s.actual, borderColor: '#1f4e79', borderWidth: 1.4, pointRadius: 0, tension: 0.15 },
        { label: 'Baseline (adjusted after the fix)', data: s.baseline, borderColor: '#d9822b', borderDash: [5, 4], borderWidth: 1.4, pointRadius: 0, tension: 0.15 }] },
      options: { responsive: true, maintainAspectRatio: false, animation: false, interaction: { mode: 'index', intersect: false },
        plugins: { legend: { position: 'bottom' }, title: { display: true, text: `${r.metric} per day - fix date ${r.fix_date}` } },
        scales: { x: { ticks: { maxTicksLimit: 10 } }, y: { beginAtZero: true } } },
      plugins: [{ id: 'fixLine', afterDraw(c) {
        const x = c.scales.x.getPixelForValue(k); const { top, bottom } = c.chartArea;
        const g = c.ctx; g.save(); g.strokeStyle = '#555'; g.setLineDash([3, 3]); g.beginPath(); g.moveTo(x, top); g.lineTo(x, bottom); g.stroke();
        g.fillStyle = '#555'; g.font = '11px Arial'; g.fillText('fix', x + 4, top + 12); g.restore(); } }],
    });
  }

  // ------------------------------------------------------------------------------------- Alerts + work orders
  function alerts(root) {
    root.innerHTML = `<p class="md-intro">Turns the analysis into <b>alerts with a priority, a respond-by time and a cost</b>, and sends them where
      the work gets done: work-order files ready to import into your maintenance system, Email, or Teams / a webhook (addresses in config.local.ini [alerts]).</p>
      <div class="md-bar"><label>Lowest priority<select data-md=min><option>Low</option><option>Medium</option><option>High</option><option>Critical</option></select></label>
        <button type="button" data-md=go>Build alerts</button></div>
      <p class="md-msg" data-md=msg role="status"></p><div data-md=out></div>`;
    root.querySelector('[data-md=go]').onclick = async (ev) => {
      ev.target.disabled = true; msg(root, 'Building the alert list...');
      try {
        const min = root.querySelector('[data-md=min]').value;
        const r = await post('/api/modules/alerts', body({ min_severity: min }));
        const C = r.counts;
        const out = root.querySelector('[data-md=out]');
        out.innerHTML = `<div class="md-cards">${card('Critical', n0(C.Critical), C.Critical ? 'bad' : '')}${card('High', n0(C.High), C.High ? 'bad' : '')}
          ${card('Medium', n0(C.Medium))}${card('Low', n0(C.Low))}${card('Cost if not fixed / year', usd(r.annual_cost), r.annual_cost ? 'bad' : '')}</div>
          ${r.alerts.length ? `<table><thead><tr><th><input type="checkbox" data-md=all checked title="All"></th><th>Priority</th><th>Alert</th><th>Sensor</th><th>Respond by</th><th class="num">Cost / year</th></tr></thead><tbody>
            ${r.alerts.map((a) => `<tr><td><input type="checkbox" data-id="${esc(a.id)}" checked></td><td>${sev(a.severity)}</td>
              <td><b>${esc(a.title)}</b>${a.sent ? ' <small style="color:#1e8e4f">(sent before)</small>' : ''}<details><summary>Details and action</summary>
              <p>${esc(a.detail)}</p><p><b>Do:</b> ${esc(a.action)}</p><p><small>${esc(a.id)} · ${esc(a.source)}</small></p></details></td>
              <td>${esc(a.sensor)}</td><td>${esc(a.respond_by)}</td><td class="num">${usd(a.annual_cost)}</td></tr>`).join('')}</tbody></table>` : '<p>No alerts at this priority.</p>'}
          <div class="md-files" data-md=send ${r.alerts.length ? '' : 'hidden'}>
            <div class="row"><b class="nm">Send the ticked alerts</b>
              <label class="inl" style="font-size:12.5px">Work-order layout <select data-md=profile>${Object.entries(r.profiles).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
              <button type="button" class="sec" data-wo="csv">Work orders CSV</button><button type="button" class="sec" data-wo="xlsx">Work orders Excel</button>
              <button type="button" class="sec" data-md=mail>Email</button>
              <button type="button" data-ch="teams" ${r.channels.teams ? '' : 'disabled title="Set [alerts] teams_webhook_url in config.local.ini"'}>Send to Teams</button>
              <button type="button" data-ch="webhook" ${r.channels.webhook ? '' : 'disabled title="Set [alerts] webhook_url in config.local.ini"'}>Send to webhook</button>
              <label class="inl" style="font-size:12.5px"><input type="checkbox" data-md=resend> Send again</label></div>
            <div data-md=list></div></div>`;
        const ids = () => [...out.querySelectorAll('input[data-id]:checked')].map((i) => i.dataset.id);
        const all = out.querySelector('[data-md=all]');
        if (all) all.onchange = () => out.querySelectorAll('input[data-id]').forEach((i) => { i.checked = all.checked; });
        const wo = async (fmt) => {
          const d = await post('/api/modules/alerts/workorders', body({ min_severity: min, ids: ids(), format: fmt, profile: out.querySelector('[data-md=profile]').value }));
          listFiles(out.querySelector('[data-md=list]'), d, root);
          return d;
        };
        out.querySelectorAll('[data-wo]').forEach((b) => {
          b.onclick = async () => {
            if (!ids().length) { msg(root, 'Tick at least one alert.', 'error'); return; }
            try { const d = await wo(b.dataset.wo); msg(root, `${d.count} work order(s) ready.`, 'ok'); }
            catch (e) { msg(root, `Work orders not made: ${esc(e.message || e)}`, 'error'); }
          };
        });
        const mail = out.querySelector('[data-md=mail]');
        if (mail) mail.onclick = async () => {
          if (!ids().length) { msg(root, 'Tick at least one alert.', 'error'); return; }
          try { const d = await wo('xlsx'); const f = d.reports[0]; if (window.TAL_email) window.TAL_email.open({ token: f.token, filename: f.filename }); }
          catch (e) { msg(root, `Not emailed: ${esc(e.message || e)}`, 'error'); }
        };
        out.querySelectorAll('[data-ch]').forEach((b) => {
          b.onclick = async () => {
            if (!ids().length) { msg(root, 'Tick at least one alert.', 'error'); return; }
            b.disabled = true;
            try {
              const d = await post('/api/modules/alerts/notify', body({ min_severity: min, ids: ids(), channel: b.dataset.ch, resend: out.querySelector('[data-md=resend]').checked }));
              msg(root, esc(d.message), 'ok');
            } catch (e) { msg(root, `Not sent: ${esc(e.message || e)}`, 'error'); }
            finally { b.disabled = false; }
          };
        });
        msg(root, `${r.alerts.length} alert(s) at ${esc(min)} priority or higher.`, 'ok');
      } catch (e) { msg(root, `Alerts not built: ${esc(e.message || e)}`, 'error'); }
      finally { ev.target.disabled = false; }
    };
  }

  // ------------------------------------------------------------------------------------- Water-risk record
  function wlRisk(root) {
    root.innerHTML = `<p class="md-intro">A <b>leak-risk score per building</b> (0 = no risk, 100 = highest) and an auditable record of monitoring,
      incidents and response times - the evidence insurers and brokers ask for. Loss-avoided figures are estimates (config.ini [wl_risk]).</p>
      <div class="md-bar"><button type="button" data-md=go>Score buildings</button></div>
      <p class="md-msg" data-md=msg role="status"></p><div data-md=out></div>`;
    root.querySelector('[data-md=go]').onclick = async (ev) => {
      ev.target.disabled = true; msg(root, 'Scoring...');
      try {
        const r = await post('/api/modules/wl_risk', body());
        if (!r.available) { msg(root, esc(r.reason), 'error'); return; }
        const P = r.portfolio;
        const out = root.querySelector('[data-md=out]');
        const label = { frequency: 'Frequency', severity: 'Severity', repeat: 'Repeat', response: 'Response', monitoring: 'Monitoring' };
        out.innerHTML = `<div class="md-cards">${card('Risk score (grade)', `${P.score} <small>(${esc(P.grade)})</small>`, P.score < 40 ? 'good' : 'bad')}
          ${card('Buildings / sensors', `${n0(P.buildings)} / ${n0(P.sensors)}`)}${card('Incidents', n0(P.incidents))}
          ${card('Water released', n0(P.gallons) + ' gal')}${card('Open leaks now', n0(P.open_leaks_now), P.open_leaks_now ? 'bad' : 'good')}
          ${card('Loss avoided (estimate)', usd(P.loss_avoided_est), 'good')}</div>
          <h4>Buildings, highest risk first</h4>
          <table><thead><tr><th>Building</th><th class="num">Score</th><th>Grade</th>${Object.keys(r.weights).map((k) => `<th class="num">${label[k]} (${r.weights[k]})</th>`).join('')}
            <th class="num">Coverage</th><th class="num">Repeat leakers</th></tr></thead><tbody>
          ${r.buildings.map((b) => `<tr><td><b>${esc(b.building)}</b><br><small>${esc(b.address || '')}</small></td><td class="num">${b.score}</td><td>${esc(b.grade)}</td>
            ${Object.keys(r.weights).map((k) => `<td class="num">${b.parts[k]}</td>`).join('')}
            <td class="num">${b.coverage_pct}%</td><td class="num">${b.repeat_leakers}</td></tr>`).join('')}</tbody></table>
          <p class="md-note">Integrity: source file SHA-256 ${esc((r.integrity.file_sha256 || '').slice(0, 16))}..., incident log
            (${n0(r.incident_log.count)} rows) SHA-256 ${esc(r.integrity.incident_log_sha256.slice(0, 16))}... - the full hashes are in the record.</p>`;
        out.appendChild(explainBox(root, '/api/modules/wl_risk/explain'));
        out.appendChild(filesBox(root, '/api/modules/wl_risk/files', withExplain(root), 'Water-risk record'));
        msg(root, `${P.buildings} building(s), ${esc(r.period_start)} to ${esc(r.period_end)}.`, 'ok');
      } catch (e) { msg(root, `Not scored: ${esc(e.message || e)}`, 'error'); }
      finally { ev.target.disabled = false; }
    };
  }

  const BUILD = { fdd, mv, alerts, wl_risk: wlRisk };

  // ------------------------------------------------------------------------------------- the panel
  async function loadMods() {
    if (mods) return mods;
    try { mods = (await (await fetch('/api/modules')).json()).modules || []; } catch (e) { mods = []; }
    return mods;
  }

  async function show() {
    const list = (await loadMods()).filter((m) => m.kinds.includes(kindOf(payload && payload.value_column)) && BUILD[m.key]);
    if (!list.length) { if (panel) panel.hidden = true; return; }
    css();
    if (!panel) {
      panel = document.createElement('section');
      panel.id = 'modulesPanel';
      panel.className = 'panel';
    }
    panel.hidden = false;
    panel.innerHTML = `<h3 style="margin-top:0">Diagnostic</h3>
      <div class="md-tabs" role="tablist">${list.map((m) => `<button type="button" class="md-tab" role="tab" data-key="${m.key}" title="${esc(m.description)}">${esc(m.title)}</button>`).join('')}</div>
      ${list.map((m) => `<div data-pane="${m.key}" role="tabpanel" hidden></div>`).join('')}`;
    list.forEach((m) => BUILD[m.key](panel.querySelector(`[data-pane="${m.key}"]`)));
    const pick = (key) => {
      current = key;
      panel.querySelectorAll('.md-tab').forEach((t) => t.setAttribute('aria-selected', String(t.dataset.key === key)));
      panel.querySelectorAll('[data-pane]').forEach((p) => { p.hidden = p.dataset.pane !== key; });
    };
    panel.querySelectorAll('.md-tab').forEach((t) => { t.onclick = () => pick(t.dataset.key); });
    pick(list.some((m) => m.key === current) ? current : list[0].key);
    place();
  }

  function place() {
    if (!panel || panel.hidden) return;
    const after = document.getElementById('costPanel') || document.getElementById('insightsPanel') ||
      document.getElementById('aiReportPanel') || document.getElementById('reportPanel') || document.getElementById('resultsPanel');
    if (after && after.parentNode && after.nextElementSibling !== panel) after.parentNode.insertBefore(panel, after.nextElementSibling);
  }

  const originalFetch = window.fetch.bind(window);
  window.fetch = function (url, opts) {
    const p = originalFetch(url, opts);
    const u = typeof url === 'string' ? url : (url && url.url) || '';
    if (/\/api\/analyze$/.test(u.split('?')[0]) && opts && typeof opts.body === 'string') {
      let b = null;
      try { b = JSON.parse(opts.body); } catch (e) { b = null; }
      p.then((res) => {
        if (!res.ok || !b) return;
        payload = b;
        setTimeout(() => { show().catch(() => {}); }, 500);
      }).catch(() => {});
    }
    return p;
  };
  new MutationObserver(() => { if (panel) place(); }).observe(document.body, { childList: true, subtree: true });
  window.TAL_modules = { refresh: () => payload && show(), syncDates: () => mvSync && mvSync() };
})();
