/*
 * ridge3d.js - interactive 3D ridge chart of the Generated report (light theme).
 *
 * "Generate report & chart" (POST /api/report) answers "ridge" (app/services/ridge_data.py): one ridge per
 * sensor - daily (or hourly / weekly) average, highest, lowest and extreme readings - and the outside
 * temperature when the file has it. This draws them as 3D ridges above the picture of the report:
 *   - drag to turn, mouse wheel to zoom, double-click to reset
 *   - point at a day: a guide line across every sensor and the values of that day; click to keep it
 *   - Average / Highest / Lowest / Extremes; last 30 / 90 days / all; outside temperature on / off
 *   - the legend and the tiles below turn sensors on and off; Save PNG saves what is on screen
 * "Picture (PNG)" shows the report's picture as before (it stays the one in the Word / Excel reports).
 * No library: a small perspective projection on a 2D canvas.
 */
(function () {
  'use strict';
  if (window.__ridge3dLoaded) return;
  window.__ridge3dLoaded = true;

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const VIEW0 = { yaw: 0.42, pitch: 0.5, zoom: 1 };
  const METRICS = { avg: 'Average', max: 'Highest', min: 'Lowest', ext: 'Extremes' };

  let R = null;                 // ridge data from /api/report
  let base = '';                // file base for Save PNG
  let host = null, canvas = null, ctx = null, tip = null;
  const st = { metric: 'avg', range: 'all', outside: true, hidden: new Set(), view: { ...VIEW0 },
               hover: -1, pinned: -1, grow: 1, solo: -1 };

  function css() {
    if (document.getElementById('rdCss')) return;
    const s = document.createElement('style');
    s.id = 'rdCss';
    s.textContent = `
      #ridge3d { margin:14px 0; }
      #ridge3d .rd-tabs { display:flex; gap:6px; margin:0 0 10px; }
      #ridge3d .rd-tabs button, #ridge3d .rd-seg button { background:#fff; color:#3a4753; border:1px solid #d5dbe1;
        padding:6px 12px; border-radius:7px; font-weight:600; font-size:13px; cursor:pointer; min-width:0; }
      #ridge3d .rd-tabs button[aria-pressed=true], #ridge3d .rd-seg button[aria-pressed=true] { background:#1f3a5f; color:#fff; border-color:#1f3a5f; }
      #ridge3d .rd-card { background:linear-gradient(135deg,#ffffff 0%,#f4f7fc 55%,#eef3fb 100%); border:1px solid #dfe6ef;
        border-radius:16px; padding:14px 16px 10px; box-shadow:0 2px 10px rgba(31,58,95,.06); }
      #ridge3d .rd-head { display:flex; flex-wrap:wrap; justify-content:space-between; gap:10px; align-items:flex-start; }
      #ridge3d .rd-title { font-weight:800; font-size:16px; color:#1f2a33; margin:0; }
      #ridge3d .rd-sub { color:#5d6975; font-size:12.5px; margin:2px 0 0; }
      #ridge3d .rd-ctl { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
      #ridge3d .rd-seg { display:inline-flex; gap:2px; background:#eef2f7; border-radius:9px; padding:3px; }
      #ridge3d .rd-seg button { border:none; background:transparent; padding:5px 10px; }
      #ridge3d .rd-ctl label { white-space:nowrap; display:inline-flex; align-items:center; gap:5px; font-size:12.5px; color:#3a4753; font-weight:600; margin:0; }
      #ridge3d .rd-ctl .lnk { background:none; border:none; color:#0b5cad; font-size:12.5px; font-weight:600; cursor:pointer; padding:4px 6px; min-width:0; }
      #ridge3d .rd-body { position:relative; display:flex; gap:8px; }
      #ridge3d canvas { flex:1 1 auto; min-width:0; height:470px; cursor:grab; touch-action:none; display:block; }
      #ridge3d canvas.drag { cursor:grabbing; }
      #ridge3d .rd-legend { flex:0 0 190px; max-height:470px; overflow:auto; padding-top:30px; }
      #ridge3d .rd-legend button { display:flex; align-items:center; gap:7px; width:100%; text-align:left; background:none; border:none;
        padding:4px 2px; font-size:12px; color:#1f2a33; cursor:pointer; border-radius:5px; min-width:0; font-weight:600; }
      #ridge3d .rd-legend button:hover { background:#eef2f7; }
      #ridge3d .rd-legend button.off { opacity:.35; text-decoration:line-through; }
      #ridge3d .rd-legend i { width:10px; height:10px; border-radius:3px; flex:0 0 10px; }
      #ridge3d .rd-hint { text-align:center; color:#7b8794; font-size:12px; margin:2px 0 0; }
      #ridge3d .rd-tip { position:absolute; pointer-events:none; background:rgba(255,255,255,.97); border:1px solid #d5dbe1;
        border-radius:9px; box-shadow:0 6px 18px rgba(31,42,51,.14); padding:8px 10px; font-size:12px; color:#1f2a33; min-width:190px; z-index:5; }
      #ridge3d .rd-tip b { display:block; margin-bottom:4px; }
      #ridge3d .rd-tip div { display:flex; gap:6px; align-items:center; justify-content:space-between; white-space:nowrap; }
      #ridge3d .rd-tip i { width:8px; height:8px; border-radius:2px; display:inline-block; margin-right:4px; }
      #ridge3d .rd-tiles { display:grid; grid-template-columns:repeat(auto-fill,minmax(175px,1fr)); gap:8px; margin-top:10px; }
      #ridge3d .rd-tile { display:block; height:auto; line-height:1.25; background:#fff; border:1px solid #dfe6ef; border-radius:11px; padding:8px 11px; cursor:pointer; text-align:left;
        color:#1f2a33; font:inherit; min-width:0; }
      #ridge3d .rd-tile:hover { border-color:#9fb4d3; } #ridge3d .rd-tile.sel { box-shadow:0 0 0 2px #1f3a5f inset; }
      #ridge3d .rd-tile.off { opacity:.45; }
      #ridge3d .rd-tile .n { display:flex; align-items:center; gap:6px; font-size:12px; font-weight:700; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
      #ridge3d .rd-tile .n i { width:9px; height:9px; border-radius:2px; flex:0 0 9px; }
      #ridge3d .rd-tile .v { font-size:19px; font-weight:800; margin:3px 0 2px; font-variant-numeric:tabular-nums; }
      #ridge3d .rd-tile .m { font-size:11.5px; color:#5d6975; display:flex; gap:6px; align-items:center; flex-wrap:wrap; }
      #ridge3d .rd-tile .bd { font-weight:700; border-radius:5px; padding:1px 5px; font-size:11px; }
      #ridge3d .rd-tile .up { background:#fdecea; color:#a12a1c; } #ridge3d .rd-tile .dn { background:#e3f4ea; color:#1e6b3e; }
      #ridge3d .rd-tile .eq { background:#eef2f7; color:#5d6975; }
      #ridge3d .rd-note { font-size:12px; color:#7b8794; font-style:italic; margin:6px 0 0; }
    `;
    document.head.appendChild(s);
  }

  // --------------------------------------------------------------------------------- data in range
  function rangeIdx() {
    const n = R.days.length;
    const per = R.bucket === 'hour' ? { r1: 24, r2: 72 } : R.bucket === 'week' ? { r1: 26, r2: 52 } : { r1: 30, r2: 90 };
    const k = st.range === 'r1' ? per.r1 : st.range === 'r2' ? per.r2 : n;
    return [Math.max(0, n - k), n - 1];
  }
  const lanesOn = () => R.lanes.map((l, k) => k).filter((k) => !st.hidden.has(k));
  const val = (l, i) => (st.metric === 'ext' ? l.ext[i] : l[st.metric][i]);
  const fmt = (v, d) => (v == null ? '-' : Number(v).toLocaleString(undefined, { maximumFractionDigits: d == null ? 1 : d }));
  function dayLabel(s, long) {
    const d = new Date(s.replace(' ', 'T'));
    if (isNaN(d)) return s;
    const t = `${MON[d.getMonth()]} ${d.getDate()}`;
    if (R.bucket === 'hour') return `${t} ${String(d.getHours()).padStart(2, '0')}:00`;
    return long ? `${t}, ${d.getFullYear()}` : t;
  }

  // --------------------------------------------------------------------------------- 3D projection
  const W3 = 16, H3 = 3.4;              // world: time 0..W3, value 0..H3, lanes 1.3 apart
  function dz() { return 1.3; }
  function geom() {
    const [a, b] = rangeIdx();
    const on = lanesOn();
    const L = Math.max(1, R.lanes.length);
    let lo = Infinity, hi = -Infinity;
    on.forEach((k) => { for (let i = a; i <= b; i++) { const v = val(R.lanes[k], i); if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } } });
    if (showOutside()) for (let i = a; i <= b; i++) { const v = R.outside[i]; if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }
    if (!isFinite(lo)) { lo = 0; hi = 1; }
    if (st.metric === 'ext') lo = 0;
    else { const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad * 0.5; }
    if (hi === lo) hi = lo + 1;
    return { a, b, on, L, lo, hi, Z: (L - 1) * dz() + (showOutside() ? dz() : 0) };
  }
  const showOutside = () => st.outside && R.outside && st.metric !== 'ext';

  function projector(g, w, h) {
    const { yaw, pitch, zoom } = st.view;
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    const Xc = W3 / 2, Zc = g.Z / 2, Yc = H3 / 2;
    const scale = Math.min(w / 20, h / (6 + g.Z * 0.55)) * zoom;
    const F = 30;
    return (x, y, z) => {
      const X = x - Xc, Z = z - Zc, Y = y - Yc;
      const x1 = X * cy - Z * sy, z1 = X * sy + Z * cy;
      const y2 = Y * cp + z1 * sp, z2 = z1 * cp - Y * sp;     // tilted down: farther lanes higher on screen
      const p = F / (F + z2);
      return [w * 0.53 + x1 * scale * p, h * 0.48 - y2 * scale * p, z2];
    };
  }

  // --------------------------------------------------------------------------------- drawing
  function draw() {
    if (!R || !canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const g = geom();
    const P = projector(g, w, h);
    const n = g.b - g.a;
    const X = (i) => (n > 0 ? ((i - g.a) / n) * W3 : W3 / 2);
    const Y = (v) => ((v - g.lo) / (g.hi - g.lo)) * H3 * st.grow;
    const laneZ = (k) => k * dz();
    const z0 = -dz() * 0.6, z1 = g.Z + dz() * 0.6;

    // floor
    const corners = [[0, 0, z0], [W3, 0, z0], [W3, 0, z1], [0, 0, z1]].map((c) => P(...c));
    ctx.beginPath(); corners.forEach((c, i) => (i ? ctx.lineTo(c[0], c[1]) : ctx.moveTo(c[0], c[1]))); ctx.closePath();
    const fg = ctx.createLinearGradient(0, Math.min(...corners.map((c) => c[1])), 0, Math.max(...corners.map((c) => c[1])));
    fg.addColorStop(0, '#e9eef6'); fg.addColorStop(1, '#f7f9fc');
    ctx.fillStyle = fg; ctx.fill();
    ctx.strokeStyle = '#d3dbe6'; ctx.lineWidth = 1; ctx.stroke();

    // back wall: the far edge in depth carries the value grid
    const farZ = P(W3 / 2, 0, z1)[2] > P(W3 / 2, 0, z0)[2] ? z1 : z0;
    const farX = P(0, 0, g.Z / 2)[2] > P(W3, 0, g.Z / 2)[2] ? 0 : W3;
    const ticks = niceTicks(g.lo, g.hi, 5);
    ctx.font = '11px system-ui, Segoe UI, Arial'; ctx.fillStyle = '#7b8794';
    ticks.forEach((tv) => {
      const yy = Y(tv) / (st.grow || 1);
      const p1 = P(0, yy, farZ), p2 = P(W3, yy, farZ), p3 = P(farX, yy, farZ === z1 ? z0 : z1);
      ctx.strokeStyle = 'rgba(120,135,155,.22)'; ctx.setLineDash([3, 4]);
      ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(P(farX, yy, farZ)[0], P(farX, yy, farZ)[1]); ctx.lineTo(p3[0], p3[1]); ctx.stroke();
      ctx.setLineDash([]);
      const lp = p1[0] < p2[0] ? p1 : p2;                     // labels at the left end of the back wall
      ctx.textAlign = 'right';
      ctx.fillText(`${fmt(tv, st.metric === 'ext' ? 0 : 1)}${st.metric === 'ext' ? '' : R.units ? ' ' + R.units : ''}`, lp[0] - 6, lp[1] + 4);
    });
    // date ticks on the front edge
    const nearZ = farZ === z1 ? z0 : z1;
    const nt = Math.min(6, n + 1);
    ctx.textAlign = 'center'; ctx.fillStyle = '#5d6975';
    for (let t = 0; t < nt; t++) {
      const i = g.a + Math.round((t / Math.max(1, nt - 1)) * n);
      const p = P(X(i), 0, nearZ);
      const q = P(X(i), 0, farZ);
      ctx.strokeStyle = 'rgba(120,135,155,.16)'; ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke();
      ctx.fillText(dayLabel(R.days[i]), p[0], p[1] + (nearZ === z0 ? 16 : -8));
    }

    // ridges, far to near
    const items = g.on.map((k) => ({ k, z: laneZ(k) }));
    if (showOutside()) items.push({ k: -1, z: g.Z });
    items.forEach((it) => { it.d = P(W3 / 2, 0, it.z)[2]; });
    items.sort((p, q) => q.d - p.d);
    const sel = st.pinned >= 0 ? st.pinned : st.hover;
    items.forEach((it) => drawLane(it, g, P, X, Y));
    // guide line at the chosen day
    if (sel >= g.a && sel <= g.b) {
      const p = P(X(sel), 0, z0), q = P(X(sel), 0, z1);
      ctx.strokeStyle = 'rgba(31,58,95,.55)'; ctx.lineWidth = 1.2; ctx.setLineDash([4, 3]);
      ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke(); ctx.setLineDash([]);
      g.on.forEach((k) => {
        const v = val(R.lanes[k], sel);
        if (v == null) return;
        const a = P(X(sel), Y(v), laneZ(k));
        ctx.fillStyle = '#fff'; ctx.strokeStyle = R.lanes[k].color; ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(a[0], a[1], 4, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      });
    }
    canvas._geom = { g, P, X, Y, laneZ };
  }

  function drawLane(it, g, P, X, Y) {
    const outside = it.k === -1;
    const lane = outside ? null : R.lanes[it.k];
    const color = outside ? '#e03131' : lane.color;
    const pts = [];
    for (let i = g.a; i <= g.b; i++) {
      const v = outside ? R.outside[i] : val(lane, i);
      pts.push(v == null ? null : { i, v, p: P(X(i), Y(v), it.z), b: P(X(i), 0, it.z) });
    }
    // contiguous runs
    const runs = [];
    let cur = [];
    pts.forEach((q) => { if (q) cur.push(q); else if (cur.length) { runs.push(cur); cur = []; } });
    if (cur.length) runs.push(cur);
    const dim = st.solo >= 0 && st.solo !== it.k && !outside;
    runs.forEach((run) => {
      if (!outside) {                                   // filled ridge
        const top = Math.min(...run.map((q) => q.p[1])), bot = Math.max(...run.map((q) => q.b[1]));
        const gr = ctx.createLinearGradient(0, top, 0, bot);
        gr.addColorStop(0, hexA(color, dim ? 0.08 : 0.34)); gr.addColorStop(1, hexA(color, dim ? 0.01 : 0.03));
        ctx.beginPath();
        ctx.moveTo(run[0].b[0], run[0].b[1]);
        curve(run.map((q) => q.p), true);
        ctx.lineTo(run[run.length - 1].b[0], run[run.length - 1].b[1]);
        ctx.closePath(); ctx.fillStyle = gr; ctx.fill();
      }
      ctx.beginPath(); ctx.moveTo(run[0].p[0], run[0].p[1]); curve(run.map((q) => q.p), false);
      ctx.strokeStyle = hexA(color, dim ? 0.25 : 1); ctx.lineWidth = outside ? 1.6 : 2;
      if (outside) ctx.setLineDash([6, 4]);
      ctx.stroke(); ctx.setLineDash([]);
    });
    // base line of the lane
    const b0 = P(0, 0, it.z), b1 = P(W3, 0, it.z);
    ctx.strokeStyle = hexA(color, 0.28); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(b0[0], b0[1]); ctx.lineTo(b1[0], b1[1]); ctx.stroke();
    // extremes
    if (!outside && !dim && st.metric !== 'ext') {
      const pos = pts.filter((q) => q && lane.ext[q.i] > 0).map((q) => lane.ext[q.i]).sort((x, y) => x - y);
      const cut = pos.length ? pos[Math.floor(pos.length * 0.8)] : Infinity;     // the busiest 20% of the days
      pts.forEach((q) => {
        if (!q || !lane.ext[q.i] || lane.ext[q.i] < cut) return;
        const r = 1.8 + Math.min(2.6, Math.log2(1 + lane.ext[q.i]) * 0.6);
        ctx.fillStyle = 'rgba(201,42,42,.85)'; ctx.strokeStyle = 'rgba(255,255,255,.9)'; ctx.lineWidth = 0.8;
        ctx.beginPath(); ctx.arc(q.p[0], q.p[1], r, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      });
    }
  }

  function curve(ps, cont) {               // smooth line through screen points (midpoint quadratics)
    if (ps.length === 1) { ctx.lineTo(ps[0][0], ps[0][1]); return; }
    if (cont) ctx.lineTo(ps[0][0], ps[0][1]);
    for (let i = 1; i < ps.length - 1; i++) {
      const mx = (ps[i][0] + ps[i + 1][0]) / 2, my = (ps[i][1] + ps[i + 1][1]) / 2;
      ctx.quadraticCurveTo(ps[i][0], ps[i][1], mx, my);
    }
    const l = ps[ps.length - 1];
    ctx.lineTo(l[0], l[1]);
  }
  function hexA(hex, a) {
    const h = hex.replace('#', '');
    const n = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h, 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }
  function niceTicks(lo, hi, n) {
    const span = hi - lo, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) || 10 * mag;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
    return out;
  }

  // --------------------------------------------------------------------------------- hover tooltip
  function nearestDay(mx, my) {
    const G = canvas._geom;
    if (!G) return -1;
    let best = -1, bd = 26 * 26;
    G.g.on.forEach((k) => {
      for (let i = G.g.a; i <= G.g.b; i++) {
        const v = val(R.lanes[k], i);
        if (v == null) continue;
        const p = G.P(G.X(i), G.Y(v), G.laneZ(k));
        const d = (p[0] - mx) ** 2 + (p[1] - my) ** 2;
        if (d < bd) { bd = d; best = i; }
      }
      for (let i = G.g.a; i <= G.g.b; i++) {               // the floor under a lane counts too
        const p = G.P(G.X(i), 0, G.laneZ(k));
        const d = (p[0] - mx) ** 2 + (p[1] - my) ** 2;
        if (d < bd) { bd = d; best = i; }
      }
    });
    return best;
  }
  function showTip(i, mx, my) {
    if (i < 0) { tip.hidden = true; return; }
    const rows = lanesOn().map((k) => {
      const l = R.lanes[k], v = val(l, i);
      return `<div><span><i style="background:${l.color}"></i>${esc(l.label.length > 28 ? l.label.slice(0, 27) + '…' : l.label)}</span>
        <b style="margin:0">${v == null ? '-' : fmt(v, st.metric === 'ext' ? 0 : 1)}${l.ext[i] && st.metric !== 'ext' ? ` <span style="color:#d6336c">● ${l.ext[i]}</span>` : ''}</b></div>`;
    }).join('');
    const out = showOutside() && R.outside[i] != null
      ? `<div><span><i style="background:#e03131"></i>${esc(R.outside_label || 'Outside')}</span><b style="margin:0">${fmt(R.outside[i])}</b></div>` : '';
    tip.innerHTML = `<b>${esc(dayLabel(R.days[i], true))} · ${METRICS[st.metric]}${st.metric !== 'ext' && R.units ? ' (' + esc(R.units) + ')' : ''}</b>${rows}${out}
      <div style="color:#7b8794;margin-top:4px;white-space:normal">● = extreme readings that ${R.bucket}${st.pinned >= 0 ? ' · click to release' : ' · click to keep'}</div>`;
    tip.hidden = false;
    const bw = host.querySelector('.rd-body').clientWidth;
    tip.style.left = `${Math.min(mx + 16, bw - tip.offsetWidth - 8)}px`;
    tip.style.top = `${Math.max(4, my - tip.offsetHeight - 10)}px`;
  }

  // --------------------------------------------------------------------------------- tiles + legend
  function tiles() {
    const [a, b] = rangeIdx();
    const mid = Math.floor((a + b) / 2);
    const stat = (l) => {
      let s = 0, c = 0, s1 = 0, c1 = 0, s2 = 0, c2 = 0, e = 0;
      for (let i = a; i <= b; i++) {
        const v = l.avg[i];
        e += l.ext[i] || 0;
        if (v == null) continue;
        s += v; c++;
        if (i <= mid) { s1 += v; c1++; } else { s2 += v; c2++; }
      }
      const m1 = c1 ? s1 / c1 : null, m2 = c2 ? s2 / c2 : null;
      return { mean: c ? s / c : null, ch: m1 != null && m2 != null && Math.abs(m1) > 1e-6 ? ((m2 - m1) / Math.abs(m1)) * 100 : null, e };
    };
    const badge = (ch) => (ch == null || !isFinite(ch) || Math.abs(ch) > 999 ? '' : `<span class="bd ${Math.abs(ch) < 0.5 ? 'eq' : ch > 0 ? 'up' : 'dn'}">${ch > 0 ? '+' : ''}${ch.toFixed(1)}%</span>`);
    const all = R.lanes.map(stat);
    const on = lanesOn();
    const allMean = on.length ? on.reduce((t, k) => t + (all[k].mean || 0), 0) / on.length : null;
    const allExt = on.reduce((t, k) => t + all[k].e, 0);
    const u = R.units ? ` ${R.units}` : '';
    host.querySelector('[data-rd=tiles]').innerHTML =
      `<div role="button" tabindex="0" class="rd-tile ${st.solo < 0 ? 'sel' : ''}" data-solo="-1"><div class="n"><i style="background:#1f3a5f"></i>All sensors</div>
        <div class="v">${fmt(allMean)}${u}</div><div class="m">average · ${fmt(allExt, 0)} extremes</div></div>` +
      R.lanes.map((l, k) => {
        const s = all[k];
        return `<div role="button" tabindex="0" class="rd-tile ${st.solo === k ? 'sel' : ''} ${st.hidden.has(k) ? 'off' : ''}" data-solo="${k}" title="${esc(l.label)}${l.category ? ' · ' + esc(l.category) : ''}">
          <div class="n"><i style="background:${l.color}"></i>${esc(l.label)}</div>
          <div class="v">${fmt(s.mean)}${u}</div>
          <div class="m">${badge(s.ch)}<span>${fmt(s.e, 0)} extremes</span><span>${fmt(l.low)}–${fmt(l.high)}</span></div></div>`;
      }).join('');
    host.querySelectorAll('[data-solo]').forEach((t) => {
      t.onclick = () => { const k = +t.dataset.solo; st.solo = st.solo === k ? -1 : k; if (k >= 0) st.hidden.delete(k); tiles(); legend(); draw(); };
    });
  }
  function legend() {
    const lg = host.querySelector('[data-rd=legend]');
    lg.innerHTML = R.lanes.map((l, k) => `<button type="button" data-k="${k}" class="${st.hidden.has(k) ? 'off' : ''}" title="${esc(l.label)}">
        <i style="background:${l.color}"></i>${esc(l.label)}</button>`).join('') +
      (R.outside ? `<button type="button" data-k="out" class="${st.outside ? '' : 'off'}"><i style="background:#e03131"></i>${esc(R.outside_label || 'Outside temperature')}</button>` : '');
    lg.querySelectorAll('button').forEach((b) => {
      b.onclick = () => {
        if (b.dataset.k === 'out') { st.outside = !st.outside; const c = host.querySelector('[data-rd=out]'); if (c) c.checked = st.outside; }
        else { const k = +b.dataset.k; if (st.hidden.has(k)) st.hidden.delete(k); else st.hidden.add(k); if (st.solo === k) st.solo = -1; }
        legend(); tiles(); draw();
      };
    });
  }

  // --------------------------------------------------------------------------------- build
  function build(panel, data, fileBase) {               // the Generated report on the page
    const img = panel.querySelector('#reportChartImg');
    let h = panel.querySelector('#ridge3d');
    if (!h) { h = document.createElement('div'); h.id = 'ridge3d'; img.parentNode.insertBefore(h, img); }
    mount(h, data, fileBase, img);
  }

  // the chart in any element: img = the report picture to switch to with the tabs, or null (no tabs)
  function mount(el, data, fileBase, img) {
    R = data; base = fileBase || '';
    st.hidden.clear(); st.solo = -1; st.hover = -1; st.pinned = -1; st.view = { ...VIEW0 };
    st.range = R.days.length > (R.bucket === 'hour' ? 72 : R.bucket === 'week' ? 52 : 90) ? 'r2' : 'all';
    css();
    host = el;
    if (host.id !== 'ridge3d') host.id = 'ridge3d';
    const r = R.bucket === 'hour' ? ['24 hours', '3 days'] : R.bucket === 'week' ? ['6 months', '1 year'] : ['30 days', '90 days'];
    host.innerHTML = `${img ? `<div class="rd-tabs" role="group" aria-label="Chart view">
        <button type="button" data-tab="3d" aria-pressed="true">Interactive 3D</button>
        <button type="button" data-tab="png" aria-pressed="false">Picture (PNG)</button></div>` : ''}
      <div class="rd-card" data-rd="card">
        <div class="rd-head"><div><p class="rd-title">${esc(R.value_label)}, ${R.bucket} by ${R.bucket}</p>
          <p class="rd-sub">A ridge for each sensor: the taller, the higher the reading · <span style="color:#c92a2a">●</span> the days with the most extreme readings</p></div>
          <div class="rd-ctl">
            <span class="rd-seg" data-rd="metric">${Object.entries(METRICS).map(([k, v]) => `<button type="button" data-v="${k}">${v}</button>`).join('')}</span>
            <span class="rd-seg" data-rd="range"><button type="button" data-v="r1">${r[0]}</button><button type="button" data-v="r2">${r[1]}</button><button type="button" data-v="all">All</button></span>
            ${R.outside ? `<label><input type="checkbox" data-rd="out" ${st.outside ? 'checked' : ''}> Outside temp</label>` : ''}
            <button type="button" class="lnk" data-rd="reset">Reset view</button>
            <button type="button" class="lnk" data-rd="png">Save PNG</button>
          </div></div>
        <div class="rd-body"><canvas aria-label="3D ridge chart of the readings per sensor"></canvas>
          <div class="rd-legend" data-rd="legend"></div><div class="rd-tip" hidden></div></div>
        <p class="rd-hint">Point at a ${R.bucket} · click to keep it · drag to turn · wheel to zoom · double-click to reset</p>
        <div class="rd-tiles" data-rd="tiles"></div>
        ${R.note ? `<p class="rd-note">${esc(R.note)}</p>` : ''}
      </div>`;
    canvas = host.querySelector('canvas');
    ctx = canvas.getContext('2d');
    tip = host.querySelector('.rd-tip');
    const tabs = (which) => {
      host.querySelectorAll('[data-tab]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.tab === which)));
      host.querySelector('[data-rd=card]').hidden = which !== '3d';
      if (img) img.style.display = which === 'png' ? '' : 'none';
      if (which === '3d') draw();
    };
    host.querySelectorAll('[data-tab]').forEach((b) => { b.onclick = () => tabs(b.dataset.tab); });
    const seg = (name, key) => {
      const el = host.querySelector(`[data-rd=${name}]`);
      const mark = () => el.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === st[key])));
      el.querySelectorAll('button').forEach((b) => { b.onclick = () => { st[key] = b.dataset.v; st.pinned = -1; mark(); tiles(); animate(); }; });
      mark();
    };
    seg('metric', 'metric'); seg('range', 'range');
    const oc = host.querySelector('[data-rd=out]');
    if (oc) oc.onchange = () => { st.outside = oc.checked; legend(); draw(); };
    host.querySelector('[data-rd=reset]').onclick = () => { st.view = { ...VIEW0 }; st.pinned = -1; draw(); };
    host.querySelector('[data-rd=png]').onclick = savePng;
    interact();
    legend(); tiles();
    tabs('3d');
    animate();
    if (!host._ro && window.ResizeObserver) { host._ro = new ResizeObserver(() => draw()); host._ro.observe(host); }
  }

  function animate() {
    const t0 = performance.now();
    const step = (t) => { st.grow = Math.min(1, (t - t0) / 650); st.grow = 1 - Math.pow(1 - st.grow, 3); draw(); if (st.grow < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  }

  function interact() {
    let drag = null, moved = false;
    const pos = (e) => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    canvas.onpointerdown = (e) => { drag = { x: e.clientX, y: e.clientY, v: { ...st.view } }; moved = false; canvas.setPointerCapture(e.pointerId); canvas.classList.add('drag'); };
    canvas.onpointermove = (e) => {
      const [mx, my] = pos(e);
      if (drag) {
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
        st.view.yaw = drag.v.yaw + dx * 0.008;
        st.view.pitch = Math.max(0.05, Math.min(1.35, drag.v.pitch + dy * 0.006));
        tip.hidden = true; draw(); return;
      }
      if (st.pinned >= 0) return;
      const i = nearestDay(mx, my);
      if (i !== st.hover) { st.hover = i; draw(); }
      showTip(i, mx, my);
    };
    canvas.onpointerup = (e) => {
      canvas.classList.remove('drag');
      const wasDrag = moved; drag = null;
      if (wasDrag) return;
      const [mx, my] = pos(e);
      if (st.pinned >= 0) { st.pinned = -1; st.hover = nearestDay(mx, my); showTip(st.hover, mx, my); draw(); return; }
      const i = nearestDay(mx, my);
      if (i >= 0) { st.pinned = i; showTip(i, mx, my); draw(); }
    };
    canvas.onpointerleave = () => { if (st.pinned < 0) { st.hover = -1; tip.hidden = true; draw(); } };
    canvas.onwheel = (e) => { e.preventDefault(); st.view.zoom = Math.max(0.5, Math.min(2.6, st.view.zoom * (e.deltaY < 0 ? 1.08 : 0.93))); draw(); };
    canvas.ondblclick = () => { st.view = { ...VIEW0 }; st.pinned = -1; draw(); };
  }

  function savePng() {
    const out = document.createElement('canvas');
    out.width = canvas.width; out.height = canvas.height;
    const c = out.getContext('2d');
    c.fillStyle = '#ffffff'; c.fillRect(0, 0, out.width, out.height);
    c.drawImage(canvas, 0, 0);
    out.toBlob((blob) => {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `${base || 'report'}_3d_ridges.png`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    }, 'image/png');
  }

  // --------------------------------------------------------------------------------- hook: /api/report
  if (window.TAL_STANDALONE) { window.TAL_ridge3d = { build, mount: (el, data, fileBase) => mount(el, data, fileBase, null) }; return; }
  const originalFetch = window.fetch.bind(window);
  window.fetch = function (url, opts) {
    const p = originalFetch(url, opts);
    const u = typeof url === 'string' ? url : (url && url.url) || '';
    if (/\/api\/report$/.test(u.split('?')[0])) {
      p.then((res) => (res.ok ? res.clone().json() : null)).then((d) => {
        if (!d || !d.ridge || !d.ridge.lanes || !d.ridge.lanes.length) return;
        const panel = document.getElementById('reportPanel');
        if (!panel) return;
        setTimeout(() => { try { build(panel, d.ridge, (d.base_name || '').replace(/_report_/, '_')); } catch (e) { /* the picture stays */ } }, 50);
      }).catch(() => {});
    }
    return p;
  };
  window.TAL_ridge3d = { build, mount: (el, data, fileBase) => mount(el, data, fileBase, null) };
})();
