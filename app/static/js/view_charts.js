/*
 * view_charts.js - small interactive charts (SVG, no library) for the interactive report pages
 * (app/services/interactive_view.py): window.TAL_viewCharts.line(el, spec) / .bar(el, spec).
 *
 *  line  {title, subtitle, x: [labels], unit, series: [{name, color, values, dash}], marker: {index, label}, fill_between: [a, b]}
 *        point at the chart: a guide line and every series' value; click a legend name to hide / show it
 *  bar   {title, subtitle, unit, items: [{label, value, color, note}], max}
 *        point at a bar for its value and note
 */
(function () {
  'use strict';
  const NS = 'http://www.w3.org/2000/svg';
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const fmt = (v, d) => (v == null || !isFinite(v) ? '-' : Number(v).toLocaleString(undefined, { maximumFractionDigits: d == null ? 2 : d }));
  const mk = (tag, attrs, parent) => {
    const e = document.createElementNS(NS, tag);
    Object.entries(attrs || {}).forEach(([k, v]) => e.setAttribute(k, v));
    if (parent) parent.appendChild(e);
    return e;
  };
  function ticks(lo, hi, n) {
    const span = hi - lo || 1, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) || 10 * mag;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
    return out;
  }
  function frame(el, spec) {
    el.classList.add('vc-card');
    el.innerHTML = `<p class="vc-title">${esc(spec.title || '')}</p>${spec.subtitle ? `<p class="vc-sub">${esc(spec.subtitle)}</p>` : ''}
      <div class="vc-legend"></div><div class="vc-plot" style="position:relative"></div>`;
    return { legend: el.querySelector('.vc-legend'), plot: el.querySelector('.vc-plot') };
  }

  function line(el, spec) {
    const { legend, plot } = frame(el, spec);
    const hidden = new Set();
    const tip = document.createElement('div');
    tip.className = 'vc-tip'; tip.hidden = true;
    const draw = () => {
      plot.querySelectorAll('svg').forEach((s) => s.remove());
      const W = plot.clientWidth || 800, H = 300, L = 56, Rm = 14, T = 12, B = 34;
      const svg = mk('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}` });
      plot.insertBefore(svg, tip);
      const on = spec.series.filter((s, k) => !hidden.has(k));
      let lo = Infinity, hi = -Infinity;
      on.forEach((s) => s.values.forEach((v) => { if (v != null && isFinite(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }));
      if (!isFinite(lo)) { lo = 0; hi = 1; }
      if (spec.zero !== false && lo > 0) lo = 0;
      const pad = (hi - lo) * 0.06 || 1; hi += pad;
      const n = spec.x.length;
      const X = (i) => L + (n > 1 ? (i / (n - 1)) * (W - L - Rm) : (W - L - Rm) / 2);
      const Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
      ticks(lo, hi, 5).forEach((tv) => {
        mk('line', { x1: L, x2: W - Rm, y1: Y(tv), y2: Y(tv), stroke: '#e3e8ef' }, svg);
        const t = mk('text', { x: L - 6, y: Y(tv) + 4, 'text-anchor': 'end', class: 'vc-ax' }, svg); t.textContent = fmt(tv, 1);
      });
      const nt = Math.min(7, n);
      for (let k = 0; k < nt; k++) {
        const i = Math.round((k / Math.max(1, nt - 1)) * (n - 1));
        const t = mk('text', { x: X(i), y: H - 12, 'text-anchor': 'middle', class: 'vc-ax' }, svg); t.textContent = String(spec.x[i]).slice(0, 10);
      }
      if (spec.fill_between && spec.marker) {           // area between two series after the marker (e.g. avoided)
        const [a, b] = spec.fill_between.map((k) => spec.series[k]);
        if (a && b && !hidden.has(spec.fill_between[0]) && !hidden.has(spec.fill_between[1])) {
          let d = '', back = '';
          for (let i = spec.marker.index; i < n; i++) {
            if (a.values[i] == null || b.values[i] == null) continue;
            d += `${d ? 'L' : 'M'}${X(i)},${Y(b.values[i])}`;
            back = `L${X(i)},${Y(a.values[i])}` + back;
          }
          if (d) mk('path', { d: d + back + 'Z', fill: 'rgba(46,139,87,.16)', stroke: 'none' }, svg);
        }
      }
      spec.series.forEach((s, k) => {
        if (hidden.has(k)) return;
        let d = '', pen = false;
        s.values.forEach((v, i) => {
          if (v == null || !isFinite(v)) { pen = false; return; }
          d += `${pen ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; pen = true;
        });
        mk('path', { d, fill: 'none', stroke: s.color || '#2f6fed', 'stroke-width': 1.8, 'stroke-dasharray': s.dash ? '6 4' : 'none' }, svg);
      });
      if (spec.marker && spec.marker.index >= 0 && spec.marker.index < n) {
        const x = X(spec.marker.index);
        mk('line', { x1: x, x2: x, y1: T, y2: H - B, stroke: '#555', 'stroke-dasharray': '3 3' }, svg);
        const t = mk('text', { x: x + 4, y: T + 12, class: 'vc-ax' }, svg); t.textContent = spec.marker.label || '';
      }
      const guide = mk('line', { x1: 0, x2: 0, y1: T, y2: H - B, stroke: '#1f3a5f', 'stroke-opacity': 0, 'stroke-width': 1 }, svg);
      svg.addEventListener('mousemove', (e) => {
        const r = svg.getBoundingClientRect();
        const i = Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left - L) / (W - L - Rm)) * (n - 1))));
        guide.setAttribute('x1', X(i)); guide.setAttribute('x2', X(i)); guide.setAttribute('stroke-opacity', 0.5);
        tip.innerHTML = `<b>${esc(spec.x[i])}</b>` + spec.series.map((s, k) => (hidden.has(k) ? '' :
          `<div><span><i style="background:${s.color}"></i>${esc(s.name)}</span><b>${fmt(s.values[i])}${spec.unit ? ' ' + esc(spec.unit) : ''}</b></div>`)).join('');
        tip.hidden = false;
        tip.style.left = `${Math.min(X(i) + 14, W - tip.offsetWidth - 4)}px`; tip.style.top = '8px';
      });
      svg.addEventListener('mouseleave', () => { tip.hidden = true; guide.setAttribute('stroke-opacity', 0); });
    };
    plot.appendChild(tip);
    legend.innerHTML = spec.series.map((s, k) => `<button type="button" data-k="${k}"><i style="background:${s.color}${s.dash ? ';opacity:.6' : ''}"></i>${esc(s.name)}</button>`).join('');
    legend.querySelectorAll('button').forEach((b) => {
      b.onclick = () => { const k = +b.dataset.k; if (hidden.has(k)) hidden.delete(k); else hidden.add(k); b.classList.toggle('off'); draw(); };
    });
    draw();
    if (window.ResizeObserver) new ResizeObserver(draw).observe(plot);
  }

  function bar(el, spec) {
    const { legend, plot } = frame(el, spec);
    legend.remove();
    const max = spec.max || Math.max(1, ...spec.items.map((i) => Math.abs(i.value || 0)));
    plot.innerHTML = spec.items.map((it) => `<div class="vc-bar" title="${esc(it.note || '')}">
        <span class="lb">${esc(it.label)}</span>
        <span class="tr"><span class="fl" style="width:${Math.max(0.5, (100 * Math.abs(it.value || 0)) / max)}%;background:${it.color || '#2f6fed'}"></span></span>
        <span class="vl">${fmt(it.value, 1)}${spec.unit ? ' ' + esc(spec.unit) : ''}</span>
        ${it.note ? `<span class="nt">${esc(it.note)}</span>` : ''}</div>`).join('');
  }

  window.TAL_viewCharts = { line, bar };
})();
