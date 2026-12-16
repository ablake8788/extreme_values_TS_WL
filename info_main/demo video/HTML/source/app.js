/* app.js - Titanium Analytics TS & WL interactive demo (illustrative data, nothing is sent anywhere). */
(function () {
  'use strict';
  const TA = window.TA, IL = window.TAIllus;
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const usd = (v, d = 0) => (v < 0 ? '-' : '') + '$' + Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  const num = (v, d = 0) => Number(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = v => (v * 100).toFixed(0) + '%';
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const dateOf = h => new Date(TA.T0 + h * 3600000);
  const ymd = d => d.toISOString().slice(0, 10);
  const MARK = (id) => `<svg viewBox="0 0 64 64" aria-hidden="true"><defs><linearGradient id="${id}g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#5b6875"/><stop offset="1" stop-color="#1f2a33"/></linearGradient><linearGradient id="${id}b" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#2f6fed"/><stop offset="1" stop-color="#38bdf8"/></linearGradient></defs><path d="M32 3.5 56.7 17.75v28.5L32 60.5 7.3 46.25v-28.5z" fill="url(#${id}g)"/><path d="M32 9.6 51.4 20.8v22.4L32 54.4 12.6 43.2V20.8z" fill="none" stroke="#fff" stroke-opacity=".16" stroke-width="1.2"/><path d="M12.8 37.5h9.2l3.4-6.2 4.4 13.2 5.9-26.5 4.2 19.5h11.3" fill="none" stroke="url(#${id}b)" stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="35.7" cy="17.6" r="3.6" fill="#f5a524" stroke="#1f2a33" stroke-width="1.2"/></svg>`;

  // ------------------------------------------------------------------ data (fixed seed)
  const WLD = TA.wlData();
  const DEF = Object.assign({}, TA.RATES);
  let rates = Object.assign({}, DEF);
  let WL = TA.wlCosts(WLD, rates);
  const SERIES = TA.TS_SENSORS.map((_, i) => TA.tsSeries(i));
  const TSDEF = SERIES.map(s => TA.tsAnalyze(s));

  // ------------------------------------------------------------------ chrome: tabs, guide, toast
  $('#markTop').innerHTML = MARK('mt');
  function show(tab, push = true) {
    if (!$('#' + tab)) tab = 'overview';
    $$('nav.tabs button').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === tab)));
    $$('section.view').forEach(s => s.classList.toggle('on', s.id === tab));
    if (push) history.replaceState(null, '', '#' + tab);
    window.scrollTo({ top: 0 });
    requestAnimationFrame(() => { draw[tab] && draw[tab](); countUp($('#' + tab)); });
  }
  // numbers count up when a tab opens
  const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
  function countUp(root) {
    if (REDUCED || !root) return;
    $$('.kpi b, .stats b, .exec b, .big', root).forEach(el => {
      const m = el.textContent.match(/^([^0-9]*)([0-9][0-9,]*(?:\.[0-9]+)?)(.*)$/);
      if (!m) return;
      const target = parseFloat(m[2].replace(/,/g, '')), dec = (m[2].split('.')[1] || '').length, t0 = performance.now(), D = 900;
      if (!target) return;
      const step = now => { const k = Math.min(1, (now - t0) / D), e = 1 - Math.pow(1 - k, 3);
        el.textContent = m[1] + (target * e).toLocaleString('en-US', { minimumFractionDigits: dec, maximumFractionDigits: dec }) + m[3];
        if (k < 1) requestAnimationFrame(step); };
      requestAnimationFrame(step);
    });
  }
  $$('nav.tabs button').forEach(b => b.addEventListener('click', () => show(b.dataset.tab)));
  document.addEventListener('click', e => { const g = e.target.closest('[data-go]'); if (g) { e.preventDefault(); show(g.dataset.go); } });
  $('#guideBtn').onclick = () => $('#guide').showModal();
  $('#guideClose').onclick = () => $('#guide').close();
  let tt;
  function toast(msg) { const t = $('#toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(tt); tt = setTimeout(() => t.classList.remove('on'), 3400); }
  const draw = {};
  let rz; window.addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(() => { const on = $('section.view.on'); on && draw[on.id] && draw[on.id](); }, 120); });

  function canvas(cv) {                          // size a canvas to its box, return ctx + size in CSS px
    const w = cv.clientWidth || cv.parentElement.clientWidth, h = +cv.getAttribute('height');
    const r = window.devicePixelRatio || 1;
    cv.width = Math.round(w * r); cv.height = Math.round(h * r); cv.style.height = h + 'px';
    const c = cv.getContext('2d'); c.setTransform(r, 0, 0, r, 0, 0); c.clearRect(0, 0, w, h);
    c.font = '12px Inter, Segoe UI, sans-serif';
    return { c, w, h };
  }

  // ================================================================== OVERVIEW
  $('#heroArt').innerHTML = IL.tower({ id: 'hero', t: 0.35 });
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
    let t0 = performance.now(), last = 0;
    const loop = now => {
      if ($('#overview').classList.contains('on') && now - last > 60) { last = now; $('#heroArt').innerHTML = IL.tower({ id: 'hero', t: (now - t0) / 1000 }); }
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }
  function calc() {
    const resp = +$('#c1').value, mins = +$('#c2').value, n = +$('#c3').value;
    const water = mins * DEF.leak_flow_gpm / 1000 * DEF.water_price_per_kgal;
    const one = resp + water, year = one * n;
    $('#c1o').textContent = usd(resp); $('#c2o').textContent = mins >= 120 ? num(mins / 60, 1) + ' h' : mins + ' min'; $('#c3o').textContent = n;
    $('#cOne').textContent = usd(one, 2); $('#cResp').textContent = usd(resp, 2);
    $('#cWaterL').textContent = `Water (${num(mins * DEF.leak_flow_gpm, 1)} gal)`; $('#cWater').textContent = usd(water, 2);
    $('#cYear').textContent = usd(year);
    const s = $$('#cSplit i'); const tot = one || 1; s[0].style.width = (resp / tot * 100) + '%'; s[1].style.width = (water / tot * 100) + '%';
    $('#cMsg').innerHTML = n >= DEF.repeat_incidents
      ? `With ${n} alerts a year this is a <b>repeat leaker</b>. Repairing it avoids about ${usd(year * DEF.wl_avoided_share)} a year (80%).`
      : `Fewer than ${DEF.repeat_incidents} alerts a year: not counted as a repeat leaker, so no repair saving is claimed.`;
  }
  ['#c1', '#c2', '#c3'].forEach(s => $(s).addEventListener('input', calc));
  function stats() {
    const T = TA.tsCosts(TSDEF, rates), Bw = WL.basis;
    $('#stats').innerHTML = [[num(T.readings + WLD.sensors.length * 365), 'readings analyzed in 2025'], [num(WL.events), 'leak alerts, ' + Bw.repeat_sensors + ' repeat leakers'],
      [usd(Bw.per_year + T.per_year), 'estimated cost a year (as is)'], [usd(Bw.savings_per_year + T.savings_per_year), 'estimated savings a year']]
      .map(([v, l]) => `<div><b>${v}</b><small>${l}</small></div>`).join('');
    $('#chipSave').innerHTML = `${usd(Bw.savings_per_year + T.savings_per_year)} a year<small>possible savings</small>`;
  }
  $('#cReset').onclick = () => { $('#c1').value = 250; $('#c2').value = 45; $('#c3').value = 12; calc(); };
  calc();

  // ================================================================== TS
  TA.TS_SENSORS.forEach((s, i) => $('#tsSensor').insertAdjacentHTML('beforeend', `<option value="${i}" ${i === 1 ? 'selected' : ''}>${esc(s.id)}</option>`));
  let tsRes = null, tsView = null;
  function tsRun() {
    const i = +$('#tsSensor').value;
    const p = { threshold: +$('#tsThr').value, minRun: +$('#tsRun').value, adjustOutside: $('#tsAdj').checked };
    $('#tsThrO').textContent = p.threshold.toFixed(1); $('#tsRunO').textContent = p.minRun + ' h';
    tsRes = TA.tsAnalyze(SERIES[i], p);
    const per = { year: [0, 365], q1: [0, 90], q2: [90, 181], q3: [181, 273], q4: [273, 365] }[$('#tsPeriod').value];
    tsView = { i, a: per[0] * 24, b: per[1] * 24 };
    const st = tsRes.state.slice(tsView.a, tsView.b), cnt = k => st.filter(x => x === k).length;
    const ab = cnt('Extreme') + cnt('Persistent') + cnt('Confirmed shift');
    $('#tsKpis').innerHTML = [
      ['Readings', num(tsView.b - tsView.a), 'hourly', ''], ['Extreme', num(cnt('Extreme')), 'hours', 'warn'],
      ['Persistent', num(cnt('Persistent')), 'hours', 'bad'], ['Confirmed shift', num(cnt('Confirmed shift')), 'hours', 'accent'],
      ['Abnormal share', (ab / (tsView.b - tsView.a) * 100).toFixed(1) + '%', 'of the time', ''],
    ].map(([l, v, e, c]) => `<div class="kpi ${c}"><small>${l}</small><b>${v}</b><em>${e}</em></div>`).join('');
    const s = SERIES[i].sensor;
    $('#tsTitle').textContent = `${s.id} · setpoint ${s.setpoint} ${s.unit}`;
    $('#tsSub').textContent = `${ymd(dateOf(tsView.a))} to ${ymd(dateOf(tsView.b - 1))}`;
    const f = [];
    for (const sh of tsRes.shifts) f.push(`<li><span class="badge b-info">Confirmed shift</span> from ${ymd(dateOf(sh.day * 24))}: level ${sh.from.toFixed(1)} → ${sh.to.toFixed(1)} ${s.unit} (weather-adjusted). Check the setpoint or schedule.</li>`);
    const runs = []; let k = 0;
    while (k < tsRes.state.length) { if (tsRes.state[k] === 'Persistent') { let j = k; while (j < tsRes.state.length && tsRes.state[j] === 'Persistent') j++; runs.push([k, j]); k = j; } else k++; }
    runs.sort((x, y) => (y[1] - y[0]) - (x[1] - x[0])).slice(0, 2).forEach(([a, b]) => f.push(`<li><span class="badge b-bad">Persistent</span> ${b - a} hours from ${dateOf(a).toISOString().slice(0, 16).replace('T', ' ')}: up to ${num(Math.max(...SERIES[i].values.slice(a, b)), 1)} ${s.unit}. Inspect the equipment (damper, valve).</li>`));
    f.push(`<li><span class="badge b-warn">Extreme</span> ${num(tsRes.extreme)} single hours this year, mostly short spikes. Tune the control loop if they repeat.</li>`);
    $('#tsFind').innerHTML = `<ul style="padding-left:18px;margin:8px 0 0;font-size:14px">${f.join('')}</ul>`;
    $('#tsAll').innerHTML = '<tr><th>Sensor</th><th class="n">Extreme</th><th class="n">Persistent</th><th class="n">Shift</th></tr>' +
      SERIES.map((sr, j) => { const r = j === i ? tsRes : TSDEF[j]; return `<tr class="click ${j === i ? 'sel' : ''}" data-i="${j}"><td>${esc(sr.sensor.id)}</td><td class="n">${r.extreme}</td><td class="n">${r.persistent}</td><td class="n">${r.shift ? r.shift + ' h' : '–'}</td></tr>`; }).join('');
    $$('#tsAll tr.click').forEach(tr => tr.onclick = () => { $('#tsSensor').value = tr.dataset.i; tsRun(); });
    $('#tsOutLeg').hidden = !$('#tsOut').checked;
    tsDraw();
  }
  const COL = { Extreme: '#d9861c', Persistent: '#c9372c', 'Confirmed shift': '#0f766e' };
  let tsGeom = null;
  function tsDraw() {
    if (!tsRes || !$('#ts').classList.contains('on')) return;
    const { c, w, h } = canvas($('#tsChart'));
    const S = SERIES[tsView.i], a = tsView.a, b = tsView.b, out = $('#tsOut').checked;
    const L = 44, R = out ? 44 : 12, T = 10, B = 26, pw = w - L - R, ph = h - T - B;
    let lo = Infinity, hi = -Infinity;
    for (let k = a; k < b; k++) { lo = Math.min(lo, S.values[k], tsRes.base[k]); hi = Math.max(hi, S.values[k], tsRes.base[k]); }
    lo = Math.floor(lo - 1); hi = Math.ceil(hi + 1);
    const X = k => L + (k - a) / (b - a - 1) * pw, Y = v => T + (hi - v) / (hi - lo) * ph;
    c.strokeStyle = '#edf1f5'; c.fillStyle = '#8a96a3'; c.lineWidth = 1; c.textAlign = 'right';
    for (let g = 0; g <= 5; g++) { const v = lo + (hi - lo) * g / 5, y = Y(v); c.beginPath(); c.moveTo(L, y); c.lineTo(w - R, y); c.stroke(); c.fillText(v.toFixed(0), L - 6, y + 4); }
    c.textAlign = 'center';
    const days = (b - a) / 24, step = days > 120 ? 30 : 15;
    for (let d = 0; d < days; d += step) { const x = X(a + d * 24); c.fillText(dateOf(a + d * 24).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }), x, h - 8); }
    if (out) {
      let olo = Infinity, ohi = -Infinity; for (let k = a; k < b; k++) { olo = Math.min(olo, S.outside[k]); ohi = Math.max(ohi, S.outside[k]); }
      const YO = v => T + (ohi - v) / (ohi - olo) * ph;
      c.strokeStyle = '#b9d3c4'; c.lineWidth = 1; c.beginPath();
      for (let k = a; k < b; k++) { const x = X(k), y = YO(S.outside[k]); k === a ? c.moveTo(x, y) : c.lineTo(x, y); } c.stroke();
      c.fillStyle = '#7fa58e'; c.textAlign = 'left'; c.fillText(ohi.toFixed(0) + ' °F out', w - R + 4, T + 8); c.fillText(olo.toFixed(0), w - R + 4, T + ph);
    }
    // shaded shift periods
    c.fillStyle = 'rgba(15,118,110,.08)';
    for (let k = a; k < b; k++) if (tsRes.state[k] === 'Confirmed shift') { const x0 = X(k); let j = k; while (j < b && tsRes.state[j] === 'Confirmed shift') j++; c.fillRect(x0, T, X(j - 1) - x0 + 1, ph); k = j; }
    const line = (arr, col, lw) => { c.strokeStyle = col; c.lineWidth = lw; c.beginPath(); for (let k = a; k < b; k++) { const x = X(k), y = Y(arr[k]); k === a ? c.moveTo(x, y) : c.lineTo(x, y); } c.stroke(); };
    line(S.values, 'rgba(47,111,237,.85)', 1); line(tsRes.base, '#9aaec8', 1.6);
    for (let k = a; k < b; k++) { const st = tsRes.state[k]; if (st === 'Extreme' || st === 'Persistent') { c.fillStyle = COL[st]; c.beginPath(); c.arc(X(k), Y(S.values[k]), 3.2, 0, 7); c.fill(); } }
    tsGeom = { X, Y, a, b, L, pw };
  }
  $('#tsChart').addEventListener('mousemove', e => {
    if (!tsGeom) return; const r = e.target.getBoundingClientRect(), x = e.clientX - r.left;
    const k = Math.round(tsGeom.a + (x - tsGeom.L) / tsGeom.pw * (tsGeom.b - tsGeom.a - 1));
    const tip = $('#tsTip'); if (k < tsGeom.a || k >= tsGeom.b) { tip.style.opacity = 0; return; }
    const S = SERIES[tsView.i];
    tip.innerHTML = `${dateOf(k).toISOString().slice(0, 16).replace('T', ' ')} · <b>${S.values[k].toFixed(1)} °F</b> · baseline ${tsRes.base[k].toFixed(1)} · out ${S.outside[k].toFixed(0)} °F · ${tsRes.state[k]}`;
    tip.style.left = tsGeom.X(k) + 'px'; tip.style.top = tsGeom.Y(S.values[k]) + 'px'; tip.style.opacity = 1;
  });
  $('#tsChart').addEventListener('mouseleave', () => { $('#tsTip').style.opacity = 0; });
  ['#tsSensor', '#tsPeriod', '#tsThr', '#tsRun', '#tsAdj', '#tsOut'].forEach(s => $(s).addEventListener('input', tsRun));
  draw.ts = tsDraw;
  tsRun();

  // ================================================================== WL
  let wlMetric = 'incidents', wlSel = '1703';
  const UNITS = new Map();
  function wlUnits() {
    UNITS.clear();
    for (const r of WL.rows) {
      const s = WLD.sensors.find(x => x.id === r.sensor); const key = s.unit || s.id;
      const u = UNITS.get(key) || { key, floor: s.floor, sensors: [], incidents: 0, hours: 0, cost: 0 };
      u.sensors.push(r); u.incidents += r.incidents; u.hours += r.minutes / 60; u.cost += r.perYear; UNITS.set(key, u);
    }
  }
  function wlRender() {
    wlUnits();
    const B = WL.basis, long = WL.rows.filter(r => r.longest > 1440).length;
    $('#wlKpis').innerHTML = [
      ['Leak sensors', num(WLD.sensors.length), `${WL.rows.filter(r => r.incidents).length} with alerts`, ''],
      ['Alerts', num(WL.events), `${num(B.alerts)} sensor alerts`, 'warn'],
      ['Leak hours', num(B.leak_minutes / 60), `${num(B.gallons)} gal`, ''],
      ['Repeat leakers', num(B.repeat_sensors), `${B.repeat_incidents} alerts or more`, 'bad'],
      ['Wet over 24 h', num(long), 'sensors', ''],
    ].map(([l, v, e, c]) => `<div class="kpi ${c}"><small>${l}</small><b>${v}</b><em>${e}</em></div>`).join('');
    const vals = [...UNITS.values()].map(u => u[wlMetric]), max = Math.max(...vals) || 1;
    const color = v => { if (!v) return '#f1f4f8'; const k = Math.pow(v / max, 0.55); const c1 = [219, 232, 252], c2 = [59, 130, 246], c3 = [30, 58, 138], c4 = [185, 28, 28];
      if (k >= 0.85) return 'rgb(185,28,28)';
      const m = k < 0.45 ? [c1, c2, k / 0.45] : [c2, c3, (k - 0.45) / 0.4]; return `rgb(${m[0].map((x, i) => Math.round(x + (m[1][i] - x) * m[2])).join(',')})`; };
    const fmtv = v => wlMetric === 'cost' ? usd(v / 1000) + 'k' : num(v);
    let g = '<div></div>' + [1, 2, 3, 4, 5, 6].map(u => `<div class="hd">0${u}</div>`).join('');
    for (const f of [...TA.FLOORS].reverse()) {
      g += `<div class="fl">Floor ${f}</div>`;
      for (let u = 1; u <= 6; u++) {
        const key = `${f}${String(u).padStart(2, '0')}`, U = UNITS.get(key), v = U ? U[wlMetric] : 0;
        const dark = v / max > 0.35;
        g += `<button type="button" data-u="${key}" class="${key === wlSel ? 'sel' : ''}" style="background:${color(v)};color:${dark ? '#fff' : '#2b3843'}" title="Unit ${key}: ${U ? U.incidents : 0} alerts, ${num(U ? U.hours : 0, 1)} leak hours, ${usd(U ? U.cost : 0)} a year">${v ? fmtv(v) : ''}</button>`;
      }
    }
    const mech = UNITS.get('Roof-AHU-pan') ? [...UNITS.values()].filter(u => u.floor === 0) : [];
    g += `<div class="fl">Mechanical</div>` + mech.map(U => `<button type="button" data-u="${U.key}" class="${U.key === wlSel ? 'sel' : ''}" style="background:${color(U[wlMetric])};color:${U[wlMetric] / max > .35 ? '#fff' : '#2b3843'}" title="${U.key}">${U[wlMetric] ? fmtv(U[wlMetric]) : ''}</button>`).join('');
    $('#wlFloors').innerHTML = g;
    $$('#wlFloors button').forEach(b => b.onclick = () => { wlSel = b.dataset.u; wlRender(); });
    $('#wlScaleL').textContent = { incidents: 'Sensor alerts per unit', hours: 'Leak hours per unit', cost: 'Cost a year per unit' }[wlMetric];
    $('#wlScale').innerHTML = 'Low ' + [0.05, 0.2, 0.4, 0.6, 0.8, 1].map(k => `<i style="background:${color(k * max)}"></i>`).join('') + ' High';
    // unit panel
    const U = UNITS.get(wlSel);
    if (U) {
      $('#wlUnit').innerHTML = `<div class="row space"><h3>${U.floor ? 'Unit ' + U.key + ' · Floor ' + U.floor : esc(U.key)}</h3><b>${usd(U.cost)} a year</b></div>
        <table class="t" style="margin-top:8px"><tr><th>Sensor</th><th class="n">Alerts</th><th class="n">Leak h</th><th class="n">Longest</th><th class="n">A year</th></tr>
        ${U.sensors.map(r => `<tr><td>${esc(r.sensor)} ${r.incidents >= rates.repeat_incidents ? '<span class="badge b-bad">repeat</span>' : ''}</td><td class="n">${r.incidents}</td><td class="n">${num(r.minutes / 60, 1)}</td><td class="n">${r.longest >= 1440 ? num(r.longest / 1440, 1) + ' d' : r.longest >= 60 ? num(r.longest / 60, 1) + ' h' : Math.round(r.longest) + ' min'}</td><td class="n">${usd(r.perYear)}</td></tr>`).join('')}</table>
        <div class="callout">${U.sensors.some(r => r.incidents >= rates.repeat_incidents) ? `Repairing the repeat leakers here avoids about <b>${usd(U.sensors.filter(r => r.incidents >= rates.repeat_incidents).reduce((t, r) => t + r.perYear, 0) * rates.wl_avoided_share)}</b> a year.` : 'No repeat leaker in this unit.'}</div>`;
    } else $('#wlUnit').innerHTML = '<p class="muted">Select a unit on the floor map.</p>';
    // repeat table
    const rep = WL.repeat.slice(0, 10), m2 = rep.length ? rep[0].perYear : 1;
    $('#wlRepN').textContent = `${WL.repeat.length} sensors · ${usd(B.repeat_per_year)} a year`;
    $('#wlRep').innerHTML = '<tr><th>#</th><th>Sensor</th><th>Floor</th><th class="n">Alerts</th><th class="n">Leak hours</th><th class="n">Longest</th><th style="width:34%">Cost a year</th></tr>' +
      rep.map((r, i) => `<tr class="click" data-u="${esc(WLD.sensors.find(s => s.id === r.sensor).unit || r.sensor)}"><td>${i + 1}</td><td><b>${esc(r.sensor)}</b></td><td>${esc(r.group)}</td><td class="n">${r.incidents}</td><td class="n">${num(r.minutes / 60, 1)}</td><td class="n">${r.longest >= 1440 ? num(r.longest / 1440, 1) + ' d' : num(r.longest / 60, 1) + ' h'}</td><td class="barcell"><i style="width:${r.perYear / m2 * 100}%"></i><span>${usd(r.perYear)}</span></td></tr>`).join('');
    $$('#wlRep tr.click').forEach(tr => tr.onclick = () => { wlSel = tr.dataset.u; wlRender(); window.scrollTo({ top: 0, behavior: 'smooth' }); });
    wlHist();
  }
  function wlHist() {
    if (!$('#wl').classList.contains('on')) return;
    const { c, w, h } = canvas($('#wlHist'));
    const bins = [['< 15 min', 0, 15], ['15–60 min', 15, 60], ['1–4 h', 60, 240], ['4–24 h', 240, 1440], ['> 24 h', 1440, 1e9]];
    const ev = new Map(); for (const a of WLD.alerts) { const e = ev.get(a.alert); if (!e || a.minutes > e) ev.set(a.alert, a.minutes); }
    const counts = bins.map(([, lo, hi]) => [...ev.values()].filter(m => m >= lo && m < hi).length), max = Math.max(...counts);
    const bw = (w - 20) / bins.length;
    counts.forEach((n, i) => {
      const bh = n / max * (h - 46), x = 10 + i * bw + 8, y = h - 24 - bh;
      c.fillStyle = i === 0 ? '#c3cfdc' : i === 4 ? '#d9861c' : '#2f6fed'; c.beginPath(); c.roundRect ? c.roundRect(x, y, bw - 16, bh, 5) : c.rect(x, y, bw - 16, bh); c.fill();
      c.fillStyle = '#142033'; c.textAlign = 'center'; c.font = '600 12px Inter, sans-serif'; c.fillText(num(n), x + (bw - 16) / 2, y - 6);
      c.fillStyle = '#5d6975'; c.font = '12px Inter, sans-serif'; c.fillText(bins[i][0], x + (bw - 16) / 2, h - 6);
    });
    $('#wlHistNote').textContent = `${counts[0]} of ${num(ev.size)} alerts were shorter than 15 minutes; ${counts[4]} stayed wet for more than a day (often a sensor left wet).`;
  }
  $$('#wlMetric button').forEach(b => b.onclick = () => { wlMetric = b.dataset.m; $$('#wlMetric button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); wlRender(); });
  draw.wl = wlRender;
  wlRender();

  // ================================================================== COST
  const RATE_UI = [['r1', 'incident_cost', v => usd(v)], ['r2', 'leak_flow_gpm', v => v.toFixed(1) + ' gal/min'], ['r3', 'water_price_per_kgal', v => usd(v, 2)],
                   ['r4', 'repeat_incidents', v => v + ' alerts'], ['r5', 'wl_avoided_share', v => pct(v)], ['r6', 'equipment_kw', v => v + ' kW'],
                   ['r7', 'waste_share', v => pct(v)], ['r8', 'energy_price_kwh', v => usd(v, 2) + '/kWh']];
  function costRun() {
    RATE_UI.forEach(([id, k, f]) => { rates[k] = +$('#' + id).value; $('#' + id + 'o').textContent = f(rates[k]); });
    WL = TA.wlCosts(WLD, rates);
    const TS = TA.tsCosts(TSDEF, rates), B = WL.basis;
    $('#costKpis').innerHTML = [
      ['Cost a year (as is)', usd(B.per_year + TS.per_year), 'WL + TS', ''], ['Estimated savings a year', usd(B.savings_per_year + TS.savings_per_year), 'by fixing the causes', 'good'],
      ['Water leaks', usd(B.per_year), `${num(B.alerts)} sensor alerts`, 'warn'], ['Temperature (energy)', usd(TS.per_year), `${num(TS.abnormal_hours)} abnormal hours`, 'accent'],
    ].map(([l, v, e, c]) => `<div class="kpi ${c}"><small>${l}</small><b>${v}</b><em>${e}</em></div>`).join('');
    $('#basisWl').innerHTML = [
      `Period: 2025-01-01 to 2025-12-31, 365 days. Yearly figures = the period × 365 / 365 = × 1.000.`,
      `Alerts: ${num(B.alerts)} (each sensor in each alert) × ${usd(B.incident_cost)} per alert = <b>${usd(B.alert_cost)}</b>.`,
      `Water: ${num(B.leak_minutes)} leak minutes × ${B.gpm} gal/min = ${num(B.gallons)} gal × ${usd(B.price_kgal, 2)} per 1,000 gal = <b>${usd(B.water_cost)}</b>.`,
      `Cost: ${usd(B.alert_cost)} + ${usd(B.water_cost)} = <b>${usd(B.per_year)} a year</b>.`,
      `Savings: the ${B.repeat_sensors} repeat leakers (${B.repeat_incidents} alerts or more) cost ${usd(B.repeat_per_year)} a year; ${pct(B.avoided)} avoided by repairing them = <b>${usd(B.savings_per_year)} a year</b>.`,
    ].map(x => `<li>${x}</li>`).join('');
    $('#basisTs').innerHTML = [
      `Period: 2025, six sensors, ${num(TS.readings)} hourly readings.`,
      `Abnormal time: ${num(TS.abnormal_hours)} hours were Extreme, Persistent or Confirmed shift.`,
      `Wasted energy: ${num(TS.abnormal_hours)} h × ${rates.equipment_kw} kW × ${pct(rates.waste_share)} wasted = ${num(TS.kwh)} kWh.`,
      `Cost: ${num(TS.kwh)} kWh × ${usd(rates.energy_price_kwh, 2)} per kWh = <b>${usd(TS.per_year)} a year</b>.`,
      `Savings: ${pct(rates.ts_avoided_share)} of the yearly cost avoided by fixing the causes = <b>${usd(TS.savings_per_year)} a year</b>.`,
    ].map(x => `<li>${x}</li>`).join('');
    const now = WL.rules[0].perYear, mx = Math.max(...WL.rules.map(r => r.perYear)) || 1;
    $('#rulesT').innerHTML = '<tr><th style="width:36%">Counting rule</th><th class="n">Alerts charged</th><th class="n">Alert cost</th><th class="n">Water cost</th><th class="n">Cost a year</th><th style="width:11%"></th><th class="n">Change</th></tr>' +
      WL.rules.map(r => `<tr><td>${esc(r.label)}</td><td class="n">${num(r.alerts)}</td><td class="n">${usd(r.alertCost)}</td><td class="n">${usd(r.water)}</td><td class="n"><b>${usd(r.perYear)}</b></td><td><div class="rb" style="width:${r.perYear / mx * 100}%"></div></td><td class="n">${r.key === 'now' ? '–' : (r.perYear - now < 0 ? '−' : '+') + usd(Math.abs(r.perYear - now)) + ` (${now ? Math.round((r.perYear - now) / now * 100) : 0}%)`}</td></tr>`).join('');
    $('#recT').innerHTML = '<tr><th>#</th><th>Recommendation</th><th>Why</th><th class="n">Saving a year</th></tr>' +
      WL.recs.map(r => `<tr><td>${r.rank}</td><td><b>${esc(r.action)}</b> · ${esc(r.sensor)}</td><td>${esc(r.why)}</td><td class="n">${usd(r.saving)}</td></tr>`).join('') +
      (TS.savings_per_year > 0 ? `<tr><td>${WL.recs.length + 1}</td><td><b>Check the AHU-2 and CHW supply setpoints</b></td><td>Confirmed shift in August, plus persistent extremes</td><td class="n">${usd(TS.savings_per_year)}</td></tr>` : '');
    if ($('#wl').classList.contains('on')) wlRender();
  }
  RATE_UI.forEach(([id]) => $('#' + id).addEventListener('input', () => { costRun(); summaryRun(); stats(); }));
  $('#rReset').onclick = () => { RATE_UI.forEach(([id, k]) => { $('#' + id).value = DEF[k]; }); costRun(); summaryRun(); stats(); };
  costRun(); stats();

  // ================================================================== HISTORY
  function historyRun() {
    const runs = TA.history(WL), TSy = TA.tsCosts(TSDEF, rates);
    $('#runsT').innerHTML = '<tr><th>Run</th><th>Kind</th><th>Saved</th><th>By</th><th>Period</th><th>Scope</th><th class="n">Cost</th><th></th></tr>' +
      runs.map(r => `<tr><td>#${r.id}</td><td><span class="badge ${r.kind === 'WL' ? 'b-info' : 'b-grey'}">${r.kind}</span></td><td>${r.when}</td><td>${r.by}</td><td>${r.period}</td><td>${r.scope}</td><td class="n">${r.kind === 'WL' ? usd(r.cost) : usd(TSy.per_year / 4)}</td><td><button class="btn small" data-run="${r.id}" type="button">Report</button></td></tr>`).join('');
    $$('#runsT [data-run]').forEach(b => b.onclick = () => toast(`In the app, run #${b.dataset.run} rebuilds its Word and Excel reports from the database, with the cost section.`));
    const { c, w, h } = canvas($('#monthChart'));
    const wpm = rates.leak_flow_gpm / 1000 * rates.water_price_per_kgal;
    const tsM = Array.from({ length: 12 }, (_, m) => { let hrs = 0; for (const r of TSDEF) for (let k = m * 730; k < (m + 1) * 730 && k < r.state.length; k++) if (r.state[k] !== 'Normal') hrs++; return hrs * rates.equipment_kw * rates.waste_share * rates.energy_price_kwh; });
    const data = WL.months.map((m, i) => [m.incidents * rates.incident_cost, m.minutes * wpm, tsM[i]]);
    const max = Math.max(...data.map(d => d[0] + d[1] + d[2])) * 1.1, L = 46, B = 24, bw = (w - L - 10) / 12;
    c.fillStyle = '#8a96a3'; c.textAlign = 'right'; c.strokeStyle = '#edf1f5';
    for (let g = 0; g <= 4; g++) { const v = max * g / 4, y = h - B - (h - B - 10) * g / 4; c.beginPath(); c.moveTo(L, y); c.lineTo(w, y); c.stroke(); c.fillText('$' + Math.round(v / 1000) + 'k', L - 6, y + 4); }
    data.forEach((d, i) => {
      let y = h - B; const x = L + i * bw + 6;
      [['#2f6fed', d[0]], ['#93b4f5', d[1]], ['#0f766e', d[2]]].forEach(([col, v]) => { const bh = v / max * (h - B - 10); c.fillStyle = col; c.fillRect(x, y - bh, bw - 12, bh); y -= bh; });
      c.fillStyle = '#5d6975'; c.textAlign = 'center'; c.fillText(new Date(Date.UTC(2025, i, 1)).toLocaleString('en-US', { month: 'short', timeZone: 'UTC' }), x + (bw - 12) / 2, h - 6);
    });
    $('#pbiT').innerHTML = '<tr><th>Customer</th><th>Site</th><th>Kind</th><th>MonthStart</th><th class="n">Incidents</th><th class="n">Gallons</th><th class="n">TotalCost</th><th class="n">Savings</th></tr>' +
      WL.months.slice(-6).reverse().map(m => `<tr><td>${TA.SITE.customer}</td><td>${TA.SITE.site}</td><td>WL</td><td>${m.month}-01</td><td class="n">${m.incidents}</td><td class="n">${num(m.minutes * rates.leak_flow_gpm)}</td><td class="n">${usd(m.cost, 2)}</td><td class="n">${usd(m.cost * WL.basis.savings_per_year / (WL.basis.per_year || 1), 2)}</td></tr>`).join('');
  }
  draw.history = historyRun;

  // ================================================================== SUMMARY
  function summaryRun() {
    const B = WL.basis, TS = TA.tsCosts(TSDEF, rates);
    const areas = [
      ['Data quality', 'Good', 'b-ok', 'One year of hourly TS readings and the full leak export; no gaps over a day.'],
      ['Extreme values (TS)', 'Needs attention', 'b-warn', `${num(TSDEF.reduce((t, r) => t + r.extreme, 0))} extreme and ${num(TSDEF.reduce((t, r) => t + r.persistent, 0))} persistent hours across six sensors.`],
      ['Change detection (TS)', 'Action needed', 'b-bad', 'AHU-2 and CHW supply shifted up 3 to 4 °F on 2025-08-19 and stayed there.'],
      ['Water leaks (WL)', 'Action needed', 'b-bad', `${num(WL.events)} alerts; ${B.repeat_sensors} repeat leakers cause ${pct(B.repeat_per_year / (B.per_year || 1))} of the leak cost.`],
      ['Cost and savings', 'Action needed', 'b-bad', `${usd(B.per_year + TS.per_year)} a year as is; ${usd(B.savings_per_year + TS.savings_per_year)} could be saved.`],
      ['Reliability and security', 'Good', 'b-ok', 'Runs on the owner\'s server; history in SQL Server with Windows sign-in.'],
      ['Reporting and history', 'Good', 'b-ok', 'Eight saved runs this year; cost by month published for Power BI.'],
    ];
    const act = areas.filter(a => a[1] !== 'Good').length;
    $('#paper').innerHTML = `<div class="rh"><span class="row" style="gap:8px"><span style="width:26px;display:inline-block">${MARK('mp')}</span><b style="color:#142033">Titanium Analytics</b></span><span>Analytics TS &amp; WL Summary · ${TA.SITE.customer}, ${TA.SITE.site} · 2025</span></div>
      <h2>Executive summary</h2>
      <p style="margin:8px 0 0;color:#2b3843">TS and WL analytics need attention in <b>${act} of ${areas.length}</b> areas. The largest cost is a small group of repeat leakers; two temperature sensors show a lasting setpoint shift.</p>
      <div class="exec"><div class="rate"><b>Action needed</b><small>Overall rating</small></div><div><b style="color:#1e8e4f">${usd(B.savings_per_year + TS.savings_per_year)}</b><small>Estimated savings a year</small></div><div><b>${usd(B.per_year + TS.per_year)}</b><small>Estimated cost a year (as is)</small></div>
        <div><b>${num(TS.readings + WLD.sensors.length * 365)}</b><small>Readings analyzed</small></div><div><b>${WLD.sensors.length + 6}</b><small>Sensor series</small></div><div><b>${act} of ${areas.length}</b><small>Areas needing action</small></div></div>
      <h3>Areas reviewed</h3>
      <table class="t" style="margin:8px 0 20px"><tr><th>Area</th><th>Rating</th><th>Finding</th></tr>${areas.map(a => `<tr><td><b>${a[0]}</b></td><td><span class="badge ${a[2]}">${a[1]}</span></td><td>${a[3]}</td></tr>`).join('')}</table>
      <h3>Recommendations</h3>
      <ol style="font-size:14px;margin:8px 0 18px">${WL.recs.slice(0, 3).map(r => `<li>${esc(r.action)} at <b>${esc(r.sensor)}</b> (${esc(r.why)}): about ${usd(r.saving)} a year.</li>`).join('')}<li>Reset the AHU-2 and CHW supply setpoints and confirm the schedule (${usd(TS.savings_per_year)} a year in energy).</li></ol>
      <h3>How the yearly cost is calculated</h3>
      <ul style="font-size:13.5px;color:#2b3843;margin:8px 0 18px"><li>Water leaks: ${num(B.alerts)} sensor alerts × ${usd(B.incident_cost)} + ${num(B.gallons)} gal × ${usd(B.price_kgal, 2)} per 1,000 gal = ${usd(B.per_year)} a year; savings ${pct(B.avoided)} of the repeat leakers' ${usd(B.repeat_per_year)}.</li>
        <li>Temperature: ${num(TS.abnormal_hours)} abnormal hours × ${rates.equipment_kw} kW × ${pct(rates.waste_share)} × ${usd(rates.energy_price_kwh, 2)}/kWh = ${usd(TS.per_year)} a year.</li>
        <li>Charged once per alert and only for alerts of 15 minutes or more, the leak cost would be ${usd(WL.rules.find(r => r.key === 'min15').perYear)} a year.</li></ul>
      <h3>What was tested and how</h3>
      <p style="font-size:13.5px;color:#2b3843;margin:8px 0 0">Six temperature series (hourly, 2025) against a weather-adjusted weekly baseline with |z| ≥ ${TSDEF[0].params.threshold}, persistence ≥ ${TSDEF[0].params.minRun} h and a 7-day shift test; ${WLD.sensors.length} leak sensors from the alert export, counted per sensor and day. Rates are the app's defaults.</p>
      <p class="note" style="margin-top:24px">Illustrative data. Harbor Point Tower and Northwind Properties are fictional.</p>`;
  }
  summaryRun();
  $('#printRep').onclick = () => window.print();
  $('#printSample').onclick = () => window.print();
  // the sample report is inlined by build.py; in the source folder (served over http) it is read from sample/
  if (!$('#report').textContent.trim() && location.protocol.startsWith('http')) {
    fetch('./sample/report.html').then(r => r.text()).then(h => { $('#report').innerHTML = h; }).catch(() => {});
  }
  $('#saveRep').onclick = () => toast('In the app, the report is saved to ta.SummaryReport with its Word and Excel files, and listed under Saved reports.');

  // ------------------------------------------------------------------ start
  window.addEventListener('hashchange', () => { const h = location.hash.slice(1); if (h && $('#' + h) && $('#' + h).matches('section.view')) show(h, false); });
  const first = (location.hash || '').slice(1);
  show(first && $('#' + first) ? first : 'overview', false);
})();
