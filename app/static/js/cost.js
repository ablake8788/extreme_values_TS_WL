/*
 * cost.js - "Cost and savings" panel, under the Trends, forecast and questions panel.
 *
 * After Run analysis (TS Analysis and WL Analysis):
 *   Calculate costs     -> POST /api/costs        key figures, recommendations ranked by savings,
 *                                                 highest-cost sensors (services/cost_savings.py)
 *   Word only / Excel only / Make Word + Excel  -> POST /api/costs/files  <file>_costs_<period>.docx / .xlsx
 *                          each file: Open - Save as... - Download - Print - Email - Save copy to reports
 *                          folder (PC) - Save to history (history database on), as the other reports
 *                          (served by /api/ai-report/open|file|print|copy/<token>, email.js, /api/history/save-report)
 * The same box is under each saved run's report on TS History / WL History (TAL_costs.forRun,
 * POST /api/history/runs/<id>/costs). The rates (water price, leak flow, kW, $/kWh ...) come from config.ini [costs] and can be
 * changed here for this report. Water leak runs (value Leak minutes ...) get the water leak
 * rates, every other run the energy rates.
 */
(function () {
  'use strict';
  if (window.__costLoaded) return;
  window.__costLoaded = true;

  const WL_COLS = ['Leak minutes', 'Leak incidents', 'Longest leak (min)', 'Open leaks'];
  const RATES = {
    wl: [['leak_flow_gpm', 'Leak flow (gal/min)', 0.1], ['water_price_per_kgal', 'Water + sewer ($ / 1,000 gal)', 0.5],
         ['incident_cost', 'Cost per incident ($)', 10], ['repeat_incidents', 'Repeat leaker (incidents)', 1],
         ['wl_avoided_share', 'Avoided once repaired (0-1)', 0.05]],
    ts: [['equipment_kw', 'Equipment power (kW)', 0.5], ['energy_price_kwh', 'Energy price ($/kWh)', 0.01],
         ['waste_share', 'Power wasted when abnormal (0-1)', 0.05], ['ts_avoided_share', 'Avoided once fixed (0-1)', 0.05]],
  };
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const usd = (v) => { v = Number(v || 0); return '$' + (Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : v.toFixed(2)); };
  const n0 = (v) => Math.round(Number(v || 0)).toLocaleString();
  const canPick = typeof window.showSaveFilePicker === 'function';
  let payload = null, defaults = null, main = null;
  const kindOf = (valueColumn) => (WL_COLS.includes(String(valueColumn || '').split(' + ')[0]) ? 'wl' : 'ts');

  function css() {
    if (document.getElementById('costCss')) return;
    const st = document.createElement('style');
    st.id = 'costCss';
    st.textContent = `
      .co-box.co-run { border: 1px solid var(--ti-line, #d5dbe1); border-radius: var(--ti-radius, 6px); padding: 12px 14px; margin: 16px 0 6px; background: #fff; }
      .co-box .co-intro { color: var(--ti-muted, #5d6975); margin: 0 0 10px; }
      .co-box .co-rates { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: flex-end; background: #f6f8f9;
        border: 1px solid var(--ti-line-soft, #e6eaee); border-radius: var(--ti-radius, 6px); padding: 10px 12px; margin: 0 0 10px; }
      .co-box .co-rates label { display: flex; flex-direction: column; gap: 3px; font-size: 12.5px; color: var(--ti-muted, #5d6975); font-weight: 600; margin: 0; }
      .co-box .co-rates input { width: 150px; height: 32px; }
      .co-box .co-bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 0 0 8px; }
      .co-box .co-msg { min-height: 1.3em; font-size: 13.5px; margin: 4px 0 8px; }
      .co-box .co-msg.error { color: #a12a1c; } .co-box .co-msg.ok { color: var(--ti-good, #1e8e4f); }
      .co-box .co-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(165px, 1fr)); gap: 8px; margin: 6px 0 12px; }
      .co-box .co-card { border: 1px solid var(--ti-line, #d5dbe1); border-radius: var(--ti-radius, 6px); padding: 8px 10px; background: #fff; }
      .co-box .co-card .l { font-size: 12px; color: var(--ti-muted, #5d6975); }
      .co-box .co-card .v { font-size: 18px; font-weight: 700; color: var(--ti-text, #1f2a33); font-variant-numeric: tabular-nums; }
      .co-box .co-card.save { border-color: #9fd3b4; background: #f3fbf6; } .co-box .co-card.save .v { color: #1e6b3e; }
      .co-box h4 { margin: 14px 0 6px; font-size: 15px; }
      .co-box table { width: 100%; min-width: 0; border-collapse: collapse; font-size: 13px; }
      .co-box table.co-recs { table-layout: fixed; }
      .co-box table.co-recs th:nth-child(1) { width: 34px; } .co-box table.co-recs th:nth-child(2) { width: 48%; }
      .co-box table.co-recs th:nth-child(4) { width: 110px; }
      .co-box th { background: #f3f5f7; color: #3a4753; font-weight: 600; text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--ti-line, #d5dbe1); }
      .co-box td { padding: 6px 8px; border-bottom: 1px solid var(--ti-line-soft, #eef1f4); vertical-align: top;
        white-space: normal; overflow-wrap: break-word; }
      .co-box td.num, .co-box th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
      .co-box .co-note { font-size: 12px; color: var(--ti-muted, #5d6975); font-style: italic; margin: 8px 0 0; }
      .co-box .sr-files { margin:14px 0 4px; padding:8px 12px; background:#f3f7ff; border:1px solid #c9d8f6; border-radius:6px; }
      .co-box .sr-files .sr-head { display:flex; flex-wrap:wrap; align-items:center; gap:8px 14px; padding:2px 0 6px; }
      .co-box .sr-files .sr-btns { display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin-left:auto; }
      .co-box .sr-files .sr-row { display:flex; flex-wrap:wrap; align-items:center; gap:8px; padding:6px 0; border-top:1px solid #dbe5f7; }
      .co-box .sr-files .sr-name { font-weight:600; margin-right:auto; }
      .co-box .sr-files button.sr-secondary { background:#fff; color:#1f2a33; border:1px solid #d5dbe1; }
      .co-box .sr-files button.sr-secondary:hover { background:#e8f0fe; }
      .co-box .sr-files .sr-kind { font:600 10.5px/1 Arial; letter-spacing:.04em; color:#fff; padding:4px 6px; border-radius:4px; }
      .co-box .sr-files .sr-kind-docx { background:#2a78d6; } .co-box .sr-files .sr-kind-xlsx { background:#1d7a46; }
      .co-box .sr-files code { font-size:12px; background:#fff; padding:1px 5px; border-radius:4px; }
    `;
    document.head.appendChild(st);
  }

  // ---------------------------------------------------------------- one Cost and savings box
  // opts: kind() 'wl' | 'ts', ready() bool, calc(rates) -> analysis, files(rates, format) -> report files,
  //       title, id, className, host (element to append to), history (Save to history button, default on)
  function makeCost(opts) {
    let root = null, last = null, batch = null;
    const $ = (sel) => root.querySelector(sel);
    function msg(t, k) { const m = $('[data-co=msg]'); m.className = 'co-msg ' + (k || ''); m.innerHTML = t || ''; }

    function build() {
      css();
      root = document.createElement('section');
      root.className = 'co-box ' + (opts.className || 'panel');
      if (opts.id) root.id = opts.id;
      root.innerHTML = `
        <h3 class="co-title" style="margin-top:0">${opts.title || 'Cost and savings'}</h3>
        <p class="co-intro" data-co="intro"></p>
        <div class="co-rates" data-co="rates"></div>
        <div class="co-bar">
          <button type="button" data-co="calc">Calculate costs</button>
          <button type="button" class="secondary" data-co="reset" title="Back to the rates in config.ini [costs]">Default rates</button>
        </div>
        <p class="co-msg" data-co="msg" role="status"></p>
        <div data-co="out"></div>
        <div class="sr-files" data-co="filebox" hidden>
          <div class="sr-head"><b>Report files</b>
            <span class="sr-btns">
              <button type="button" class="sr-secondary" data-mk="docx">Word only</button>
              <button type="button" class="sr-secondary" data-mk="xlsx">Excel only</button>
              <button type="button" data-mk="both">Make Word + Excel</button>
            </span></div>
          <div data-co="filelist"></div>
          <p class="co-fmsg" data-co="fmsg" role="status" style="margin:6px 0 0;font-size:13px;line-height:1.5"></p>
        </div>`;
      $('[data-co=calc]').onclick = calc;
      root.querySelectorAll('[data-mk]').forEach((b) => { b.onclick = () => makeFiles(b.dataset.mk); });
      $('[data-co=reset]').onclick = () => { fillRates(true); msg('Default rates from config.ini.'); };
      if (opts.host) opts.host.appendChild(root);
      return root;
    }


    async function fillRates(reset) {
      const d = await loadDefaults();
      const k = opts.kind();
      const box = $('[data-co=rates]');
      const keep = {};
      if (!reset) box.querySelectorAll('input').forEach((i) => { keep[i.dataset.k] = i.value; });
      box.innerHTML = RATES[k].map(([key, label, step]) =>
        `<label>${esc(label)}<input type="number" min="0" step="${step}" data-k="${key}" value="${esc(keep[key] != null && box.dataset.kind === k ? keep[key] : (d[key] != null ? d[key] : ''))}"></label>`).join('');
      box.dataset.kind = k;
      $('[data-co=intro]').innerHTML = k === 'wl'
        ? 'Water lost, water cost and incident cost of the leaks in this analysis, per sensor, floor and month, with repairs ranked by the money they save. <b>The rates are estimates</b> - put in the site\'s own figures.'
        : 'Energy wasted while the readings are abnormal (Extreme, Persistent, Confirmed shift), per sensor and month, with fixes ranked by the money they save. <b>The rates are estimates</b> - put in the equipment\'s own figures.';
    }

    function rates() {
      const r = {};
      $('[data-co=rates]').querySelectorAll('input').forEach((i) => { if (i.value !== '') r[i.dataset.k] = Number(i.value); });
      return r;
    }


    async function calc() {
      if (!opts.ready()) { msg('Run the analysis first.', 'error'); return; }
      const btn = $('[data-co=calc]');
      btn.disabled = true; msg('Calculating costs...');
      try {
        last = await opts.calc(rates());
        show(last);
        $('[data-co=filebox]').hidden = false;
        batch = null; $('[data-co=filelist]').innerHTML = ''; fmsg('');
        msg(`Costs for ${esc(last.period_start)} to ${esc(last.period_end)} (${n0(last.days)} days).`, 'ok');
      } catch (e) { msg(`Costs not calculated: ${esc(e.message || e)}`, 'error'); }
      finally { btn.disabled = false; }
    }

    function card(label, value, cls) { return `<div class="co-card ${cls || ''}"><div class="l">${label}</div><div class="v">${value}</div></div>`; }

    function show(r) {
      const T = r.totals, wl = r.kind === 'wl';
      const cards = wl
        ? [card('Leak incidents', n0(T.incidents)), card('Leak hours', n0(T.leak_hours)), card('Water lost', n0(T.gallons) + ' gal'),
           card('Cost in the period', usd(T.total)), card('Cost per year', usd(T.per_year)),
           card('Savings per year (estimate)', usd(T.savings_per_year), 'save')]
        : [card('Abnormal hours', `${n0(T.abnormal_hours)} <small>(${(100 * T.abnormal_share).toFixed(1)}%)</small>`),
           card('Wasted energy', n0(T.kwh) + ' kWh'), card('Cost in the period', usd(T.total)),
           card('Cost per year', usd(T.per_year)), card('Savings per year (estimate)', usd(T.savings_per_year), 'save')];
      const recs = (r.recommendations || []).slice(0, 10);
      const top = (r.by_sensor || []).slice(0, 10);
      $('[data-co=out]').innerHTML = `
        <div class="co-cards">${cards.join('')}</div>
        <h4>Recommendations, ranked by savings</h4>
        ${recs.length ? `<table class="co-recs"><thead><tr><th>#</th><th>Recommendation</th><th>Why</th><th class="num">Saving / year</th></tr></thead><tbody>
          ${recs.map((x) => `<tr><td>${x.priority}</td><td><b>${esc(x.title)}</b><br><span style="color:#5d6975">${esc(x.action)}</span></td>
            <td>${esc(x.why)}</td><td class="num">${x.saving_per_year ? usd(x.saving_per_year) : '-'}</td></tr>`).join('')}</tbody></table>`
          : '<p>No cost-relevant findings in this period.</p>'}
        ${(r.recommendations || []).length > 10 ? `<p class="co-note">The 10 largest of ${r.recommendations.length}; all are in the Excel report.</p>` : ''}
        <h4>Highest-cost sensors</h4>
        <table><thead><tr>${wl ? '<th>Sensor group</th><th>Sensor</th><th class="num">Incidents</th><th class="num">Leak hours</th><th class="num">Gallons</th>'
          : '<th>Sensor</th><th class="num">Abnormal hours</th><th class="num">Share</th><th class="num">kWh</th>'}<th class="num">Cost</th><th class="num">Per year</th></tr></thead><tbody>
          ${top.map((s) => (wl
            ? `<tr><td>${esc(s['Sensor group'])}</td><td>${esc(s['Sensor name'])}</td><td class="num">${n0(s.incidents)}</td><td class="num">${(s.leak_minutes / 60).toFixed(1)}</td><td class="num">${n0(s.gallons)}</td><td class="num">${usd(s.total)}</td><td class="num">${usd(s.per_year)}</td></tr>`
            : `<tr><td>${esc(s.sensor)}</td><td class="num">${n0(s.abnormal_hours)}</td><td class="num">${(100 * (s.abnormal_share || 0)).toFixed(1)}%</td><td class="num">${n0(s.kwh)}</td><td class="num">${usd(s.cost)}</td><td class="num">${usd(s.per_year)}</td></tr>`)).join('')}
        </tbody></table>
        <p class="co-note">Estimates from the rates above. Per year = cost in the period x 365 / days covered. The Word and Excel reports add the costs by ${wl ? 'sensor group, ' : ''}month, charts and the method.</p>`;
    }

    // ---------------------------------------------------------------- files (as the Generated report's)
    const APP = { docx: 'Word', xlsx: 'Excel' };
    function fmsg(t, k) {
      const m = $('[data-co=fmsg]');
      m.innerHTML = t || '';
      m.style.color = k === 'error' ? '#a1261c' : k === 'ok' ? '#1e6b3e' : '#5d6975';
    }

    async function makeFiles(format) {
      if (!opts.ready()) return;
      const btns = $('[data-co=filebox]').querySelectorAll('button');
      btns.forEach((x) => { x.disabled = true; });
      $('[data-co=filelist]').innerHTML = '';
      fmsg(format === 'both' ? 'Creating the Word and Excel cost reports...' : `Creating the ${APP[format]} cost report...`);
      try {
        batch = await opts.files(rates(), format);
        batch.analysisSeq = window.TAL_ANALYSIS_SEQ;
        showFiles();
      } catch (e) { fmsg(`Cost reports not created: ${esc(e.message || e)}`, 'error'); }
      finally { btns.forEach((x) => { x.disabled = false; }); }
    }

    function showFiles() {
      const b = batch;
      const list = $('[data-co=filelist]');
      list.innerHTML = '';
      b.reports.forEach((r) => {
        const row = document.createElement('div');
        row.className = 'sr-row';
        row.innerHTML = `
          <span class="sr-kind sr-kind-${r.kind}">${r.kind === 'xlsx' ? 'XLSX' : 'DOCX'}</span>
          <span class="sr-name">${esc(r.filename)} <span class="muted">(${Math.max(1, Math.round(r.size / 1024)).toLocaleString()} KB)</span></span>
          <button type="button" class="sr-secondary" data-act="open">${b.can_open ? `Open in ${APP[r.kind]}` : 'Open (download)'}</button>
          <button type="button" data-act="saveas">Save as...</button>
          <button type="button" class="sr-secondary" data-act="download">Download</button>
          <button type="button" class="sr-secondary" data-act="print">Print</button>
          <button type="button" class="sr-secondary" data-act="email" title="Email this file to people on the recipients list">Email</button>
          ${b.can_open && b.folder ? '<button type="button" class="sr-secondary" data-act="copy">Save copy to reports folder</button>' : ''}`;
        row.querySelector('[data-act=open]').onclick = () => fileAct(r, 'open');
        row.querySelector('[data-act=saveas]').onclick = () => fileAct(r, 'saveas');
        row.querySelector('[data-act=download]').onclick = () => fileAct(r, 'download');
        row.querySelector('[data-act=print]').onclick = () => window.open(`/api/ai-report/print/${r.token}`, '_blank');
        row.querySelector('[data-act=email]').onclick = () => window.TAL_email && window.TAL_email.open({ token: r.token, filename: r.filename });
        const cp = row.querySelector('[data-act=copy]');
        if (cp) cp.onclick = () => copy(r);
        if (opts.history !== false) historyButton(row, r, b);
        list.appendChild(row);
      });
      const saved = b.reports.filter((r) => r.saved_to).map((r) => `<code>${esc(r.saved_to)}</code>`);
      fmsg('Cost reports ready. Click <b>Open</b> to view, <b>Save as...</b> to choose the folder and name, or <b>Download</b>.' +
           (saved.length ? `<br>Copy in the reports folder: ${saved.join(', ')}` : ''), 'ok');
    }

    async function copy(r) {
      try {
        const d = await post(`/api/ai-report/copy/${r.token}`, {});
        fmsg(`Saved a copy: <code>${esc(d.saved_to)}</code>`, 'ok');
      } catch (e) { fmsg(`Copy not saved: ${esc(e.message || e)}`, 'error'); }
    }

    function historyButton(row, r, b) {
      const hs = window.TAL_HISTORY_STATUS || {};
      if (!hs.enabled) return;
      const btn = document.createElement('button');
      btn.type = 'button'; btn.className = 'sr-secondary'; btn.textContent = 'Save to history';
      const done = (id) => { btn.textContent = `Saved to history (report #${id})`; btn.disabled = true; };
      if (r.historyId) done(r.historyId);
      btn.onclick = async () => {
        if (b.analysisSeq !== window.TAL_ANALYSIS_SEQ) {
          fmsg('This report belongs to an earlier analysis - make it again to save it to the history.', 'error');
          return;
        }
        btn.disabled = true; btn.textContent = 'Saving...';
        try {
          const runId = window.TAL_HISTORY_RUN_ID || await window.saveAnalysisToHistory();
          const d = await post('/api/history/save-report', { token: r.token, run_id: runId });
          if (!d.history) throw new Error('not saved');
          r.historyId = d.history.report_ids[0];
          done(r.historyId);
          fmsg(`Saved <b>${esc(r.filename)}</b> to the history database (analysis run #${runId}).`, 'ok');
        } catch (e) {
          btn.disabled = false; btn.textContent = 'Save to history';
          fmsg(`Could not save to the history: ${esc(e.message || e)}`, 'error');
        }
      };
      row.appendChild(btn);
    }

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
    async function fileAct(r, a) {
      try {
        if (a === 'open' && batch.can_open) {
          await post(`/api/ai-report/open/${r.token}`, {});
          fmsg(`Opened <b>${esc(r.filename)}</b> in ${APP[r.kind]}.`, 'ok'); return;
        }
        if (a === 'saveas' && canPick) {
          const types = r.kind === 'docx'
            ? [{ description: 'Word document', accept: { 'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'] } }]
            : [{ description: 'Excel workbook', accept: { 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'] } }];
          let handle = null;
          try { handle = await window.showSaveFilePicker({ suggestedName: r.filename, id: `extreme-${r.kind}`, startIn: 'documents', types }); }
          catch (e) { if (e && e.name === 'AbortError') { fmsg('Save canceled. The report is still ready.'); return; } }
          if (handle) {
            const w = await handle.createWritable(); await w.write(await blobOf(r)); await w.close();
            fmsg(`Saved <b>${esc(handle.name)}</b>.`, 'ok'); return;
          }
        }
        download(await blobOf(r), r.filename);
        fmsg(a === 'open' ? `Downloaded <b>${esc(r.filename)}</b> - open it from your Downloads.`
          : `<b>${esc(r.filename)}</b> is in your Downloads folder.`, 'ok');
      } catch (e) { fmsg(`Could not ${a === 'saveas' ? 'save' : a} the report: ${esc(e.message || e)}`, 'error'); }
    }


    function reset() {
      fillRates(false);
      last = null; batch = null;
      $('[data-co=out]').innerHTML = ''; $('[data-co=filelist]').innerHTML = '';
      $('[data-co=filebox]').hidden = true; fmsg('');
      msg('');
    }
    build();
    fillRates(false);
    return { root, reset };
  }

  async function loadDefaults() {
    if (defaults) return defaults;
    try { defaults = await (await fetch('/api/costs/rates')).json(); } catch (e) { defaults = {}; }
    return defaults;
  }

  async function post(url, body) {
    const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    return d;
  }

  // ---------------------------------------------------------------- the panel under the results
  function mainBox() {
    if (main) return main;
    main = makeCost({
      id: 'costPanel',
      kind: () => kindOf(payload && payload.value_column),
      ready: () => !!payload,
      calc: (rates) => post('/api/costs', Object.assign({}, payload, { rates })),
      files: (rates, format) => {
        const loc = document.querySelector('#aiReportPanel [data-ar=location]');
        return post('/api/costs/files', Object.assign({}, payload, { rates, format, location: loc ? loc.value.trim() : '' }));
      },
    });
    return main;
  }

  function place() {
    const root = main && main.root;
    if (!root) return;
    const after = document.getElementById('insightsPanel') || document.getElementById('evaluationPanel') ||
      document.getElementById('dueDiligencePanel') || document.getElementById('aiReportPanel');
    if (after && after.parentNode) {
      if (after.nextElementSibling !== root) after.parentNode.insertBefore(root, after.nextElementSibling);
      return;
    }
    const res = document.getElementById('reportPanel') || document.getElementById('resultsPanel');
    if (res && res.parentNode && res.nextElementSibling !== root) res.parentNode.insertBefore(root, res.nextElementSibling);
  }

  // ---------------------------------------------------------------- after Run analysis
  const originalFetch = window.fetch.bind(window);
  window.fetch = function (url, opts) {
    const p = originalFetch(url, opts);
    const u = typeof url === 'string' ? url : (url && url.url) || '';
    if (u.indexOf('/api/analyze') !== -1 && opts && typeof opts.body === 'string') {
      let body = null;
      try { body = JSON.parse(opts.body); } catch (e) { body = null; }
      p.then((res) => {
        if (!res.ok || !body) return;
        payload = body;
        window.TAL_lastAnalyze = { body, at: Date.now() };   // the Analytics TS & WL Summary tab (summary.js) reads it
        setTimeout(() => {
          mainBox();
          place();
          main.reset();
        }, 350);
      }).catch(() => {});
    }
    return p;
  };
  new MutationObserver(() => { if (main) place(); }).observe(document.body, { childList: true, subtree: true });

  // TS History / WL History: the same box under "Show report & chart" of a saved run (history.js)
  window.TAL_costs = {
    forRun(host, run, period) {
      return makeCost({
        host, className: 'co-run', history: false,
        kind: () => kindOf(run.value_column),
        ready: () => true,
        calc: (rates) => post(`/api/history/runs/${run.id}/costs`, Object.assign({ rates }, period || {})),
        files: (rates, format) => post(`/api/history/runs/${run.id}/costs`, Object.assign({ rates, format }, period || {})),
      });
    },
  };
})();
