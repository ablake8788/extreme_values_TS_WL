/*
 * summary.js - the "Analytics Summary" tab (after the TS and WL tabs): a self-contained report
 * generator for management, and the list of saved summary reports.
 *
 *   1. Report settings   From / To (data period of the report, and the dates of the saved-reports list),
 *                        Description, Generate report (Word + Excel / Word only / Excel only)
 *   2. What to include   - the TS Analysis / WL Analysis already run in this app (their last Run analysis)
 *                        - a TS or WL file uploaded right here (date/time column, value column, sensor)
 *                        - saved runs from the history database (TS and WL)
 *   3. The report        verdict, key figures, ratings, top actions; each file: Open - Save as... - Download -
 *                        Print - Email - Save copy to reports folder - Save to history (ta.SummaryReport)
 *   4. Saved summary reports   From / To + customer / site / Network Id / text; columns Date (time stamp),
 *                        Customer, Site, Network Id, Report Description, Summary, What was tested and how;
 *                        Word / Excel of each, and Similar (same customer, site or Network Id)
 *
 * Server: routes/summary.py (/api/summary/...), services/analytics_summary.py, summary_report.py, summary_store.py.
 * The browser's page-loading figures (LCP, CLS, slowest click, longest freeze) are measured here and sent along.
 */
(function () {
  'use strict';
  if (window.TAL_summary) return;

  // ---------------------------------------------------------------- browser figures (Core Web Vitals)
  const vitals = { lcp: null, cls: 0, inp: null, longest: 0 };
  try {
    new PerformanceObserver((l) => { for (const e of l.getEntries()) vitals.lcp = e.startTime; })
      .observe({ type: 'largest-contentful-paint', buffered: true });
  } catch (e) { /* not supported */ }
  try {
    new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) vitals.cls += e.value; })
      .observe({ type: 'layout-shift', buffered: true });
  } catch (e) { /* not supported */ }
  try {
    new PerformanceObserver((l) => { for (const e of l.getEntries()) vitals.longest = Math.max(vitals.longest, e.duration); })
      .observe({ type: 'longtask', buffered: true });
  } catch (e) { /* not supported */ }
  try {
    new PerformanceObserver((l) => {
      for (const e of l.getEntries()) if (e.interactionId) vitals.inp = Math.max(vitals.inp || 0, e.duration);
    }).observe({ type: 'event', buffered: true, durationThreshold: 16 });
  } catch (e) { /* not supported */ }

  function clientFigures() {
    const out = {};
    if (vitals.lcp != null) out.lcp_ms = Math.round(vitals.lcp);
    out.cls = Math.round(vitals.cls * 1000) / 1000;
    if (vitals.inp != null) out.inp_ms = Math.round(vitals.inp);
    if (vitals.longest) out.longest_task_ms = Math.round(vitals.longest);
    try {
      const res = performance.getEntriesByType('resource');
      const nav = performance.getEntriesByType('navigation')[0];
      const bytes = res.reduce((s, r) => s + (r.encodedBodySize || r.transferSize || 0), 0) + (nav ? nav.encodedBodySize || 0 : 0);
      out.page_kb = Math.round(bytes / 1024);
      out.requests = res.length + 1;
    } catch (e) { /* no timing */ }
    return out;
  }

  const APP = { docx: 'Word', xlsx: 'Excel' };
  const canPick = typeof window.showSaveFilePicker === 'function';
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = (v) => (v == null || v === '' ? '-' : Number(v).toLocaleString());
  let panel = null;
  let built = false;
  const uploads = [];      // [{kind, token, filename, columns, groups, body}]
  let runs = [];
  const picked = new Set();

  async function post(url, body) {
    const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    return d;
  }
  async function get(url) {
    const res = await fetch(url);
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    return d;
  }

  function css() {
    if (document.getElementById('summaryCss')) return;
    const st = document.createElement('style');
    st.id = 'summaryCss';
    st.textContent = `
      body.tal-tab-summary main > *:not(#talTabs):not(#summaryPanel) { display: none !important; }
      body:not(.tal-tab-summary) #summaryPanel { display: none !important; }
      #summaryPanel .su-intro { color: var(--ti-muted, #5d6975); margin: 0 0 14px; max-width: 980px; }
      #summaryPanel .su-card { border: 1px solid var(--ti-line, #d5dbe1); border-radius: var(--ti-radius, 6px); background: #fff;
        padding: 12px 14px; margin: 0 0 14px; }
      #summaryPanel .su-card > h3 { margin: 0 0 10px; font-size: 16px; color: var(--ti-text, #1f2a33); }
      #summaryPanel .su-card > h3 .n { display: inline-block; width: 22px; height: 22px; line-height: 22px; text-align: center;
        border-radius: 50%; background: #1f3a5f; color: #fff; font-size: 12.5px; margin-right: 8px; }
      #summaryPanel .su-bar { display: flex; flex-wrap: wrap; gap: 10px 16px; align-items: flex-end; background: #f6f8f9;
        border: 1px solid var(--ti-line-soft, #e6eaee); border-radius: var(--ti-radius, 6px); padding: 10px 12px; margin: 0 0 10px; }
      #summaryPanel .su-f { display: flex; flex-direction: column; gap: 4px; font-size: 12.5px; color: var(--ti-muted, #5d6975); font-weight: 600; margin: 0; }
      #summaryPanel .su-f input, #summaryPanel .su-f select { height: 32px; min-width: 150px; }
      #summaryPanel .su-f input[type=file] { height: auto !important; min-height: 44px; padding: 5px 8px; box-sizing: border-box; overflow: visible; line-height: normal; }
      #summaryPanel .su-f input.wide { min-width: 360px; }
      #summaryPanel .su-btns { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
      #summaryPanel .su-msg { min-height: 1.3em; font-size: 13.5px; margin: 6px 0; }
      #summaryPanel .su-msg.error { color: #a12a1c; } #summaryPanel .su-msg.ok { color: #1e6b3e; }
      #summaryPanel .su-src { border: 1px solid var(--ti-line-soft, #e6eaee); border-radius: 6px; padding: 10px 12px; margin: 0 0 10px; }
      #summaryPanel .su-src h4 { margin: 0 0 8px; font-size: 14px; }
      #summaryPanel .su-check { display: flex !important; justify-content: flex-start; gap: 8px; align-items: center;
        margin: 4px 0; font-size: 13.5px; font-weight: 400; color: var(--ti-text, #1f2a33); }
      #summaryPanel .su-check > * { flex: 0 0 auto; }
      #summaryPanel .su-check input[type=checkbox] { width: 16px; height: 16px; margin: 0; }
      #summaryPanel input[type=checkbox] { width: 16px; height: 16px; }
      #summaryPanel input[type=date] { height: 36px; padding: 0 10px; border: 1px solid var(--ti-line, #d5dbe1); border-radius: 6px; font: inherit; }
      #summaryPanel .su-check .muted, #summaryPanel .muted { color: var(--ti-muted, #5d6975); }
      #summaryPanel table { width: 100%; min-width: 0; border-collapse: collapse; font-size: 13px; }
      #summaryPanel .su-wrap { overflow-x: auto; }
      #summaryPanel table.su-score { table-layout: fixed; }
      #summaryPanel table.su-score th:nth-child(1) { width: 20%; } #summaryPanel table.su-score th:nth-child(2) { width: 27%; }
      #summaryPanel table.su-score th:nth-child(4) { width: 100px; }
      #summaryPanel th { background: #f3f5f7; color: #3a4753; font-weight: 600; text-align: left; padding: 6px 8px;
        border-bottom: 1px solid var(--ti-line, #d5dbe1); position: sticky; top: 0; }
      #summaryPanel td { padding: 6px 8px; border-bottom: 1px solid var(--ti-line-soft, #eef1f4); vertical-align: top;
        white-space: normal; overflow-wrap: break-word; }
      #summaryPanel th { white-space: normal; }
      #summaryPanel td.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
      #summaryPanel .su-scroll { max-height: 360px; overflow: auto; border: 1px solid var(--ti-line-soft, #eef1f4); border-radius: 6px; }
      #summaryPanel .su-kind { font: 600 10.5px/1 Arial; color: #fff; padding: 3px 6px; border-radius: 4px; }
      #summaryPanel .su-kind.ts { background: #2f6fed; } #summaryPanel .su-kind.wl { background: #0f8b8d; }
      #summaryPanel .su-included { font-size: 13.5px; background: #f3f7ff; border: 1px solid #c9d8f6; border-radius: 6px; padding: 8px 12px; margin: 6px 0 0; }
      #summaryPanel .su-verdict { display: flex; gap: 14px; align-items: center; padding: 12px 14px; border-radius: 6px; margin: 0 0 12px; }
      #summaryPanel .su-verdict .v { font-size: 20px; font-weight: 700; }
      #summaryPanel .su-verdict.Meets { background: #e3f2e8; } #summaryPanel .su-verdict.Close { background: #fff4d6; }
      #summaryPanel .su-verdict.Below { background: #fbe3e1; }
      #summaryPanel .su-kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 8px; margin: 0 0 12px; }
      #summaryPanel .su-kpi { border: 1px solid var(--ti-line, #d5dbe1); border-radius: 6px; padding: 8px 10px; }
      #summaryPanel .su-kpi .v { font-size: 18px; font-weight: 700; color: #1f3a5f; font-variant-numeric: tabular-nums; }
      #summaryPanel .su-kpi .l { font-size: 12px; color: var(--ti-muted, #5d6975); }
      #summaryPanel .rt { font-weight: 700; padding: 2px 8px; border-radius: 10px; font-size: 12px; white-space: nowrap; }
      #summaryPanel .rt.Meets { background: #e3f2e8; color: #1e6b3e; } #summaryPanel .rt.Close { background: #fff4d6; color: #7a5a00; }
      #summaryPanel .rt.Below { background: #fbe3e1; color: #a12a1c; }
      #summaryPanel .su-actions li { margin: 0 0 6px; }
      #summaryPanel .sr-files { margin: 14px 0 4px; padding: 8px 12px; background: #f3f7ff; border: 1px solid #c9d8f6; border-radius: 6px; }
      #summaryPanel .sr-files .sr-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 6px 0; border-top: 1px solid #dbe5f7; }
      #summaryPanel .sr-files .sr-row:first-child { border-top: 0; }
      #summaryPanel .sr-files .sr-name { font-weight: 600; margin-right: auto; }
      #summaryPanel .sr-files button.sr-secondary { background: #fff; color: #1f2a33; border: 1px solid #d5dbe1; }
      #summaryPanel .sr-files button.sr-secondary:hover { background: #e8f0fe; }
      #summaryPanel .sr-kind { font: 600 10.5px/1 Arial; letter-spacing: .04em; color: #fff; padding: 4px 6px; border-radius: 4px; }
      #summaryPanel .sr-kind-docx { background: #2a78d6; } #summaryPanel .sr-kind-xlsx { background: #1d7a46; }
      #summaryPanel code { font-size: 12px; background: #fff; padding: 1px 5px; border-radius: 4px; }
      #summaryPanel .su-list td.txt { max-width: 340px; font-size: 12.5px; }
      #summaryPanel .su-list td.txt div { max-height: 5.4em; overflow: hidden; }
      #summaryPanel .su-list button { padding: 3px 9px; font-size: 12.5px; margin: 0 4px 4px 0; }
    `;
    document.head.appendChild(st);
  }

  const q = (sel) => panel.querySelector(sel);
  function msg(where, t, kind) {
    const m = q(`[data-su=${where}]`);
    if (!m) return;
    m.className = 'su-msg ' + (kind || '');
    m.innerHTML = t || '';
  }

  // ---------------------------------------------------------------- the panel
  function build() {
    if (built) { refreshCurrent(); return; }
    const main = document.querySelector('main');
    if (!main) return;
    built = true;
    css();
    panel = document.createElement('section');
    panel.className = 'panel';
    panel.id = 'summaryPanel';
    main.appendChild(panel);
    panel.innerHTML = `
      <h2>Analytics Summary</h2>
      <p class="su-intro">A management report on the time series (TS) and water leak (WL) analytics: speed, page loading,
        scale, calculation accuracy, detection quality, cost and savings, and security, rated against industry references,
        with an executive summary and recommendations. Build it from the analyses already run in this app, from a file
        uploaded here, or from saved runs in the database, then save it to the database to compare with later reports.</p>

      <div class="su-card">
        <h3><span class="n">1</span>Report settings</h3>
        <div class="su-bar">
          <label class="su-f">From <input type="date" data-su="start" value=""></label>
          <label class="su-f">To <input type="date" data-su="end" value=""></label>
          <label class="su-f">Report description <input type="text" class="wide" data-su="desc" maxlength="500"
            placeholder="e.g. Q4 review for the owner"></label>
        </div>
        <p class="muted" style="margin:0 0 6px;font-size:12.5px">From / To: the data period of the report, and the dates
          used by <b>List saved reports</b> below. Leave both empty for all data (each analysis keeps its own dates).</p>
      </div>

      <div class="su-card">
        <h3><span class="n">2</span>What to include</h3>
        <div class="su-src">
          <h4>Analyses already run in this app</h4>
          <div data-su="current"></div>
        </div>
        <div class="su-src">
          <h4>Upload a file here</h4>
          <div class="su-bar" style="margin:0">
            <label class="su-f">Kind <select data-su="upkind"><option value="ts">Time series (TS)</option>
              <option value="wl">Water leak incidents (WL)</option></select></label>
            <label class="su-f">File <input type="file" data-su="upfile" accept=".csv,.xlsx,.xlsm,.xls"></label>
            <button type="button" data-su="upload">Upload</button>
          </div>
          <div data-su="upcols"></div>
          <div data-su="upmsg" class="su-msg"></div>
          <div data-su="uplist"></div>
        </div>
        <div class="su-src">
          <h4>Saved runs from the database</h4>
          <div class="su-bar">
            <label class="su-f">Customer <input type="text" data-su="rcust" placeholder="any"></label>
            <label class="su-f">Site <input type="text" data-su="rsite" placeholder="any"></label>
            <button type="button" data-su="loadruns">Load saved runs</button>
            <button type="button" class="secondary" data-su="tickts">Select all TS</button>
            <button type="button" class="secondary" data-su="tickwl">Select all WL</button>
            <button type="button" class="secondary" data-su="untick">Clear selection</button>
          </div>
          <div data-su="runmsg" class="su-msg"></div>
          <div data-su="runs"></div>
          <div class="su-btns" style="margin-top:8px">
            <button type="button" class="secondary" data-su="costfill"
              title="Cost and savings of each saved run in ta.CostResult (reporting view: ta.vw_CostBySiteMonth)">Update cost results</button>
            <label class="su-check" style="margin:0"><input type="checkbox" data-su="costall"> recalculate all runs (after the cost rates changed)</label>
          </div>
          <div data-su="costmsg" class="su-msg"></div>
        </div>
        <div class="su-included" data-su="included"></div>
        <div class="su-btns" style="margin-top:10px">
          <button type="button" data-su="gen" data-fmt="both">Generate report (Word + Excel)</button>
          <button type="button" class="secondary" data-su="gen" data-fmt="docx">Word only</button>
          <button type="button" class="secondary" data-su="gen" data-fmt="xlsx">Excel only</button>
        </div>
        <div data-su="genmsg" class="su-msg"></div>
      </div>

      <div class="su-card" data-su="resultcard" hidden>
        <h3><span class="n">3</span>The report</h3>
        <div data-su="result"></div>
        <div class="sr-files" data-su="files"></div>
        <div data-su="fmsg" class="su-msg"></div>
      </div>

      <div class="su-card">
        <h3><span class="n">4</span>Saved summary reports</h3>
        <div class="su-bar">
          <label class="su-f">Customer <input type="text" data-su="lcust" placeholder="any"></label>
          <label class="su-f">Site <input type="text" data-su="lsite" placeholder="any"></label>
          <label class="su-f">Network Id <input type="text" data-su="lnet" placeholder="any"></label>
          <label class="su-f">Text <input type="text" data-su="ltext" placeholder="description or summary"></label>
          <button type="button" data-su="list">List saved reports</button>
        </div>
        <div data-su="listmsg" class="su-msg"></div>
        <div data-su="listbox"></div>
        <div class="sr-files" data-su="savedfiles" hidden></div>
        <div data-su="sfmsg" class="su-msg"></div>
      </div>`;
    q('[data-su=upload]').onclick = upload;
    q('[data-su=loadruns]').onclick = loadRuns;
    q('[data-su=tickts]').onclick = () => tickKind('ts');
    q('[data-su=tickwl]').onclick = () => tickKind('wl');
    q('[data-su=untick]').onclick = () => { picked.clear(); drawRuns(); };
    panel.querySelectorAll('[data-su=gen]').forEach((b) => { b.onclick = () => generate(b.dataset.fmt); });
    q('[data-su=list]').onclick = () => listSaved();
    q('[data-su=costfill]').onclick = costFill;
    refreshCurrent();
  }

  // ---------------------------------------------------------------- sources: current analyses
  function wlFrameAnalysis() {
    const f = document.querySelector('#wlAnalysisPanel iframe');
    try { return f && f.contentWindow && f.contentWindow.TAL_lastAnalyze; } catch (e) { return null; }
  }
  function describeBody(b) {
    const f = Object.entries(b.filters || {}).filter(([, v]) => v && v !== '__all__')
      .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(' / ') : v}`);
    return `${esc(b.value_column || '')}${f.length ? ' - ' + esc(f.join(', ')) : ' - all sensors'}`;
  }
  function refreshCurrent() {
    if (!panel) return;
    const box = q('[data-su=current]');
    const ts = window.TAL_lastAnalyze;
    const wl = wlFrameAnalysis();
    const row = (id, kind, a, label) => a
      ? `<label class="su-check"><input type="checkbox" data-su-cur="${kind}" ${box.querySelector(`[data-su-cur=${kind}]`) && !box.querySelector(`[data-su-cur=${kind}]`).checked ? '' : 'checked'}>
          <span class="su-kind ${kind}">${kind.toUpperCase()}</span> ${label}: ${describeBody(a.body)}
          <span class="muted">(run ${new Date(a.at).toLocaleTimeString()})</span></label>`
      : `<div class="su-check muted"><span class="su-kind ${kind}">${kind.toUpperCase()}</span> No ${label} run yet in this session.</div>`;
    box.innerHTML = row('ts', 'ts', ts, 'TS Analysis') + row('wl', 'wl', wl, 'WL Analysis');
    box.querySelectorAll('input').forEach((i) => { i.onchange = included; });
    included();
  }

  // ---------------------------------------------------------------- sources: upload here
  async function upload() {
    const kind = q('[data-su=upkind]').value;
    const f = q('[data-su=upfile]').files[0];
    if (!f) { msg('upmsg', 'Choose a file first.', 'error'); return; }
    msg('upmsg', `Uploading ${esc(f.name)}...`);
    const fd = new FormData();
    fd.append('file', f);
    try {
      const res = await fetch(kind === 'wl' ? '/api/wl/upload' : '/api/upload', { method: 'POST', body: fd });
      const d = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
      showColumns(kind, d, f.name);
      msg('upmsg', `${esc(f.name)}: ${num(d.row_count)} rows. ${d.wl && d.wl.step_asked ? `One reading per ${esc(d.wl.step)} (one per ${esc(d.wl.step_asked)} would be too many). ` : ''}Choose the columns, then <b>Add to report</b>.`, 'ok');
    } catch (e) { msg('upmsg', `Upload failed: ${esc(e.message || e)}`, 'error'); }
  }
  function showColumns(kind, d, name) {
    const cols = d.columns || [];
    const groups = window.TAL_wideToNarrow ? window.TAL_wideToNarrow(d.groups || [], (g) => g.column) : d.groups || [];
    const tsGuess = cols.find((c) => /date|time/i.test(c)) || cols[0];
    const skip = new Set([tsGuess, ...groups.map((g) => g.column), 'Customer', 'Address', 'Network Id', 'SensorID']);
    const valGuess = kind === 'wl' ? 'Leak minutes' : (cols.filter((c) => !skip.has(c)).slice(-1)[0] || cols[0]);
    const opt = (c, sel) => `<option ${c === sel ? 'selected' : ''}>${esc(c)}</option>`;
    const grpSel = groups.map((g) => `<label class="su-f">${esc(g.column)}
        <select data-su-grp="${esc(g.column)}"><option value="__all__">All</option>
        ${(g.values || []).slice(0, 500).map((v) => `<option>${esc(v.value)}</option>`).join('')}</select></label>`).join('');
    q('[data-su=upcols]').innerHTML = `<div class="su-bar" style="margin:8px 0 0">
        <label class="su-f">Date / time column <select data-su="uts">${cols.map((c) => opt(c, tsGuess)).join('')}</select></label>
        <label class="su-f">Value column <select data-su="uval">${cols.map((c) => opt(c, valGuess)).join('')}</select></label>
        ${grpSel}
        <button type="button" data-su="addup">Add to report</button></div>`;
    const M = window.TAL_multi;
    if (M) {                                         // several sites / sensors / value columns per source
      panel.querySelectorAll('[data-su-grp]').forEach((s) => M.enhance(s, { all: '__all__' }));
      M.enhance(q('[data-su=uval]'), { min: 1 });
    }
    // linked lists, wide to narrow as on the Analysis page: each list offers what fits the lists before it
    // (ticking a site or group leaves its sensors in the sensor list; a sensor never changes the group)
    const combos = d.group_combos || [];
    const grpSels = [...panel.querySelectorAll('[data-su-grp]')];
    const ticked = (sel) => {
      const v = M ? M.values(sel) : [sel.value];
      return v.includes('__all__') ? null : v;
    };
    function relink() {
      if (!combos.length) return;
      const want = grpSels.map(ticked);
      let fit = combos;
      grpSels.forEach((sel, i) => {
        const col = sel.dataset.suGrp;
        const counts = new Map();
        fit.forEach((c) => counts.set(c.values[col], (counts.get(c.values[col]) || 0) + c.count));
        const keep = (want[i] || []).filter((v) => counts.has(v));
        if (keep.length) fit = fit.filter((c) => keep.includes(c.values[col]));
        sel.innerHTML = `<option value="__all__"${keep.length ? '' : ' selected'}>All</option>` +
          [...counts.keys()].map((v) => `<option value="${esc(v)}"${keep.includes(v) ? ' selected' : ''}>${esc(v)}</option>`).join('');
      });
    }
    grpSels.forEach((sel) => sel.addEventListener('change', relink));
    relink();                                        // every value, also of long lists
    q('[data-su=addup]').onclick = () => {
      const filters = {};
      panel.querySelectorAll('[data-su-grp]').forEach((s) => {
        const v = M ? M.values(s) : [s.value];
        filters[s.dataset.suGrp] = v.length === 1 ? v[0] : v;
      });
      const vals = M ? M.values(q('[data-su=uval]')) : [q('[data-su=uval]').value];
      const body = { token: d.token, timestamp_column: q('[data-su=uts]').value, value_column: vals.join(' + '),
        filters, original_name: name };
      uploads.push({ kind, filename: name, body, on: true });
      q('[data-su=upcols]').innerHTML = '';
      q('[data-su=upfile]').value = '';
      msg('upmsg', `${esc(name)} added.`, 'ok');
      drawUploads();
    };
  }
  function drawUploads() {
    const box = q('[data-su=uplist]');
    box.innerHTML = uploads.map((u, i) => `<label class="su-check"><input type="checkbox" data-su-up="${i}" ${u.on ? 'checked' : ''}>
        <span class="su-kind ${u.kind}">${u.kind.toUpperCase()}</span> ${esc(u.filename)}: ${describeBody(u.body)}</label>`).join('');
    box.querySelectorAll('input').forEach((i) => { i.onchange = () => { uploads[+i.dataset.suUp].on = i.checked; included(); }; });
    included();
  }

  // ---------------------------------------------------------------- sources: saved runs
  async function loadRuns() {
    msg('runmsg', 'Reading the saved runs...');
    try {
      const p = new URLSearchParams({ customer: q('[data-su=rcust]').value, site: q('[data-su=rsite]').value });
      runs = (await get(`/api/summary/runs?${p}`)).runs || [];
      msg('runmsg', runs.length ? `${runs.length.toLocaleString()} saved runs. Check the box of each run to include.` : 'No saved runs match.', runs.length ? 'ok' : '');
      drawRuns();
    } catch (e) { msg('runmsg', `Could not read the saved runs: ${esc(e.message || e)}`, 'error'); }
  }
  function tickKind(kind) { runs.filter((r) => r.kind === kind).forEach((r) => picked.add(r.AnalysisRunId)); drawRuns(); }
  function drawRuns() {
    const box = q('[data-su=runs]');
    if (!runs.length) { box.innerHTML = ''; included(); return; }
    box.innerHTML = `<div class="su-scroll"><table data-pager-keep="summary-runs"><thead><tr><th></th><th>Kind</th><th>Saved</th><th>Customer</th><th>Site</th>
        <th>Sensor</th><th>Network Id</th><th>Value</th><th class="num">Readings</th><th>Data from</th><th>Data to</th></tr></thead><tbody>
        ${runs.map((r) => `<tr><td><input type="checkbox" data-run="${r.AnalysisRunId}" ${picked.has(r.AnalysisRunId) ? 'checked' : ''}></td>
          <td><span class="su-kind ${r.kind}">${r.kind.toUpperCase()}</span></td><td>${esc(r.RunAt || '')}</td>
          <td>${esc(r.Customer || '')}</td><td>${esc(r.SiteName || '')}</td><td>${esc(r.SensorExternalId || r.ChannelName || '')}</td>
          <td>${esc(r.NetworkId || '')}</td><td>${esc(r.ValueColumn || '')}</td><td class="num">${num(r.Readings)}</td>
          <td style="white-space:nowrap">${esc(String(r.FirstReading || '').slice(0, 10))}</td><td style="white-space:nowrap">${esc(String(r.LastReading || '').slice(0, 10))}</td></tr>`).join('')}
        </tbody></table></div>`;
    box.querySelectorAll('[data-run]').forEach((c) => {
      c.onchange = () => { const id = +c.dataset.run; if (c.checked) picked.add(id); else picked.delete(id); included(); };
    });
    included();
  }

  function chosen() {
    const current = [];
    const ts = window.TAL_lastAnalyze;
    const wl = wlFrameAnalysis();
    const on = (k) => { const i = q(`[data-su-cur=${k}]`); return i && i.checked; };
    if (ts && on('ts')) current.push({ kind: 'ts', body: ts.body });
    if (wl && on('wl')) current.push({ kind: 'wl', body: wl.body });
    uploads.filter((u) => u.on).forEach((u) => current.push({ kind: u.kind, body: u.body }));
    return { current, runs: [...picked] };
  }
  function included() {
    if (!panel) return;
    const c = chosen();
    const parts = c.current.map((x) => `${x.kind.toUpperCase()} ${esc(x.body.original_name || 'Analysis tab')}`);
    if (c.runs.length) parts.push(`${c.runs.length} saved run${c.runs.length === 1 ? '' : 's'}`);
    q('[data-su=included]').innerHTML = parts.length ? `<b>In the report:</b> ${parts.join(' · ')}`
      : '<b>In the report:</b> nothing yet - check an analysis above, upload a file, or check saved runs.';
  }

  async function costFill() {
    const all = q('[data-su=costall]').checked;
    const btn = q('[data-su=costfill]');
    btn.disabled = true;
    msg('costmsg', all ? 'Recalculating the cost results of every saved run...' : 'Filling the cost results of saved runs that have none yet...');
    try {
      const d = await post('/api/history/cost-results/refresh', { all });
      msg('costmsg', `Cost results: ${d.done.toLocaleString()} run${d.done === 1 ? '' : 's'} updated (${d.rows.toLocaleString()} rows in ta.CostResult)`
        + (d.skipped ? `, ${d.skipped} without cost figures` : '') + (d.failed ? `, ${d.failed} failed: ${esc(d.errors.join('; '))}` : '')
        + '. Reporting view: ta.vw_CostBySiteMonth.', d.failed ? 'error' : 'ok');
    } catch (e) { msg('costmsg', `Cost results not updated: ${esc(e.message || e)}`, 'error'); }
    finally { btn.disabled = false; }
  }

  // ---------------------------------------------------------------- generate
  async function generate(fmt) {
    const c = chosen();
    if (!c.current.length && !c.runs.length) { msg('genmsg', 'Choose at least one analysis, file or saved run.', 'error'); return; }
    const btns = panel.querySelectorAll('[data-su=gen]');
    btns.forEach((b) => { b.disabled = true; });
    msg('genmsg', 'Generating the report: re-running and timing each analysis, checking the results, costs and settings...');
    const t0 = performance.now();
    try {
      const d = await post('/api/summary/generate', {
        start: q('[data-su=start]').value || null, end: q('[data-su=end]').value || null,
        description: q('[data-su=desc]').value, current: c.current, runs: c.runs, client: clientFigures(), format: fmt,
      });
      showResult(d);
      msg('genmsg', `Report ready in ${((performance.now() - t0) / 1000).toFixed(1)} s.`, 'ok');
      q('[data-su=resultcard]').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) { msg('genmsg', `Report not generated: ${esc(e.message || e)}`, 'error'); }
    finally { btns.forEach((b) => { b.disabled = false; }); }
  }

  function showResult(d) {
    const s = d.summary || {};
    const ex = s.exec || {};
    q('[data-su=resultcard]').hidden = false;
    q('[data-su=result]').innerHTML = `
      <div class="su-verdict ${esc(ex.verdict_level || '')}"><div class="v">${esc(ex.verdict || '')}</div>
        <div>${esc(ex.headline || '')}</div></div>
      <div class="su-kpis">${(ex.kpis || []).slice(1).map((k) => `<div class="su-kpi"><div class="v">${esc(k.value)}</div>
        <div class="l">${esc(k.label)}</div></div>`).join('')}</div>
      ${(s.left_out || []).length ? `<div class="su-msg error" style="margin:0 0 10px">Left out of this report:<br>${s.left_out.map(esc).join('<br>')}</div>` : ''}
      <p>${esc(s.lead || '')}</p>
      <div class="su-wrap"><table class="su-score"><thead><tr><th>Area</th><th>Industry reference</th><th>This report (measured)</th><th>Rating</th></tr></thead><tbody>
        ${(s.scorecard || []).map((x) => `<tr><td>${esc(x.area)}</td><td>${esc(x.reference)}</td><td>${esc(x.measured)}</td>
          <td><span class="rt ${esc(x.rating)}">${esc(x.rating)}</span></td></tr>`).join('')}</tbody></table></div>
      ${(ex.actions || []).length ? `<h4 style="margin:14px 0 6px">Top actions</h4><ol class="su-actions">
        ${ex.actions.map((a) => `<li><b>${esc(a.title)}.</b> ${esc(a.text)}</li>`).join('')}</ol>` : ''}`;
    fileRows(q('[data-su=files]'), d.reports || [], d, true, 'fmsg');
  }

  // ---------------------------------------------------------------- file rows (the same buttons as the other reports)
  function fileRows(box, reports, where, history, msgKey) {
    box.hidden = false;
    box.innerHTML = '';
    reports.forEach((r) => {
      const row = document.createElement('div');
      row.className = 'sr-row';
      row.innerHTML = `
        <span class="sr-kind sr-kind-${r.kind}">${r.kind === 'xlsx' ? 'XLSX' : 'DOCX'}</span>
        <span class="sr-name">${esc(r.filename)} <span class="muted">(${Math.max(1, Math.round(r.size / 1024)).toLocaleString()} KB)</span></span>
        <button type="button" class="sr-secondary" data-act="open">${where.can_open ? `Open in ${APP[r.kind]}` : 'Open (download)'}</button>
        <button type="button" data-act="saveas">Save as...</button>
        <button type="button" class="sr-secondary" data-act="download">Download</button>
        <button type="button" class="sr-secondary" data-act="print">Print</button>
        <button type="button" class="sr-secondary" data-act="email" title="Email this file to people on the recipients list">Email</button>
        ${where.can_open && where.folder ? '<button type="button" class="sr-secondary" data-act="copy">Save copy to reports folder</button>' : ''}`;
      const m = (t, k) => msg(msgKey, t, k);
      row.querySelector('[data-act=open]').onclick = () => fileAct(r, 'open', where, m);
      row.querySelector('[data-act=saveas]').onclick = () => fileAct(r, 'saveas', where, m);
      row.querySelector('[data-act=download]').onclick = () => fileAct(r, 'download', where, m);
      row.querySelector('[data-act=print]').onclick = () => window.open(`/api/ai-report/print/${r.token}`, '_blank');
      row.querySelector('[data-act=email]').onclick = () => window.TAL_email && window.TAL_email.open({ token: r.token, filename: r.filename });
      const cp = row.querySelector('[data-act=copy]');
      if (cp) {
        cp.onclick = async () => {
          try { const d = await post(`/api/ai-report/copy/${r.token}`, {}); m(`Saved a copy: <code>${esc(d.saved_to)}</code>`, 'ok'); }
          catch (e) { m(`Copy not saved: ${esc(e.message || e)}`, 'error'); }
        };
      }
      if (history) historyButton(row, r, m);
      box.appendChild(row);
    });
    const saved = reports.filter((r) => r.saved_to).map((r) => `<code>${esc(r.saved_to)}</code>`);
    if (reports.length) {
      msg(msgKey, 'Click <b>Open</b> to view, <b>Save as...</b> to choose the folder and name, or <b>Download</b>.'
        + (saved.length ? `<br>Copy in the reports folder: ${saved.join(', ')}` : ''), 'ok');
    }
  }
  function historyButton(row, r, m) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'sr-secondary';
    btn.textContent = 'Save to history';
    const hs = window.TAL_HISTORY_STATUS || {};
    if (!hs.enabled) { btn.disabled = true; btn.title = 'The history database is off ([history] enabled = true turns it on).'; }
    btn.onclick = async () => {
      btn.disabled = true; btn.textContent = 'Saving...';
      try {
        const d = await post('/api/summary/save', { token: r.token });
        btn.textContent = `Saved to history (summary #${d.summary_id})`;
        m(`Saved <b>${esc(r.filename)}</b> to the database as summary report #${d.summary_id}.`, 'ok');
      } catch (e) {
        btn.disabled = false; btn.textContent = 'Save to history';
        m(`Could not save to the history: ${esc(e.message || e)}`, 'error');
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
  async function fileAct(r, a, where, m) {
    try {
      if (a === 'open' && where.can_open) {
        await post(`/api/ai-report/open/${r.token}`, {});
        m(`Opened <b>${esc(r.filename)}</b> in ${APP[r.kind]}.`, 'ok'); return;
      }
      if (a === 'saveas' && canPick) {
        const types = r.kind === 'docx'
          ? [{ description: 'Word document', accept: { 'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'] } }]
          : [{ description: 'Excel workbook', accept: { 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'] } }];
        let handle = null;
        try { handle = await window.showSaveFilePicker({ suggestedName: r.filename, id: `summary-${r.kind}`, startIn: 'documents', types }); }
        catch (e) { if (e && e.name === 'AbortError') { m('Save canceled. The report is still ready.'); return; } }
        if (handle) {
          const w = await handle.createWritable(); await w.write(await blobOf(r)); await w.close();
          m(`Saved <b>${esc(handle.name)}</b>.`, 'ok'); return;
        }
      }
      download(await blobOf(r), r.filename);
      m(a === 'open' ? `Downloaded <b>${esc(r.filename)}</b> - open it from your Downloads.`
        : `<b>${esc(r.filename)}</b> is in your Downloads folder.`, 'ok');
    } catch (e) { m(`Could not ${a === 'saveas' ? 'save' : a} the report: ${esc(e.message || e)}`, 'error'); }
  }

  // ---------------------------------------------------------------- saved summary reports
  async function listSaved(similarTo) {
    msg('listmsg', 'Reading the saved summary reports...');
    try {
      const p = new URLSearchParams(similarTo ? { similar_to: similarTo } : {
        start: q('[data-su=start]').value, end: q('[data-su=end]').value, customer: q('[data-su=lcust]').value,
        site: q('[data-su=lsite]').value, network: q('[data-su=lnet]').value, q: q('[data-su=ltext]').value,
      });
      const rows = (await get(`/api/summary/list?${p}`)).reports || [];
      msg('listmsg', rows.length
        ? `${rows.length.toLocaleString()} saved report${rows.length === 1 ? '' : 's'}${similarTo ? ` similar to #${similarTo} (same customer, site or Network Id)` : ''}.`
        : 'No saved summary reports match.', rows.length ? 'ok' : '');
      drawList(rows);
    } catch (e) { msg('listmsg', `Could not read the saved reports: ${esc(e.message || e)}`, 'error'); }
  }
  function drawList(rows) {
    const box = q('[data-su=listbox]');
    if (!rows.length) { box.innerHTML = ''; return; }
    box.innerHTML = `<div class="su-scroll" style="max-height:520px"><table class="su-list"><thead><tr>
        <th>#</th><th>Date (time stamp)</th><th>Customer</th><th>Site</th><th>Network Id</th><th>Report Description</th>
        <th>Summary</th><th>What was tested and how</th><th>Rating</th><th></th></tr></thead><tbody>
      ${rows.map((r) => `<tr>
        <td class="num">${r.SummaryReportId}</td><td style="white-space:nowrap">${esc(String(r.Date || '').slice(0, 16))}</td>
        <td>${esc(r.Customer || '')}</td><td>${esc(r.SiteName || '')}</td><td>${esc(r.NetworkId || '')}</td>
        <td class="txt"><div>${esc(r.Description || '')}</div></td><td class="txt"><div>${esc(r.SummaryText || '')}</div></td>
        <td class="txt"><div>${esc(r.TestedText || '')}</div></td><td>${esc(r.OverallRating || '')}</td>
        <td style="white-space:nowrap">
          ${r.WordFileName ? `<button type="button" data-get="docx" data-id="${r.SummaryReportId}">Word</button>` : ''}
          ${r.ExcelFileName ? `<button type="button" data-get="xlsx" data-id="${r.SummaryReportId}">Excel</button>` : ''}
          <button type="button" class="secondary" data-sim="${r.SummaryReportId}" title="Reports for the same customer, site or Network Id">Similar</button>
        </td></tr>`).join('')}</tbody></table></div>`;
    box.querySelectorAll('[data-get]').forEach((b) => { b.onclick = () => openSaved(+b.dataset.id, b.dataset.get); });
    box.querySelectorAll('[data-sim]').forEach((b) => { b.onclick = () => listSaved(+b.dataset.sim); });
  }
  async function openSaved(id, kind) {
    msg('sfmsg', `Reading ${APP[kind]} file of summary #${id}...`);
    try {
      const d = await post(`/api/summary/${id}/file/${kind}`, {});
      fileRows(q('[data-su=savedfiles]'), [d], d, false, 'sfmsg');
    } catch (e) { msg('sfmsg', `Could not read the file: ${esc(e.message || e)}`, 'error'); }
  }

  window.TAL_summary = { build, refresh: refreshCurrent, clientFigures };
})();
